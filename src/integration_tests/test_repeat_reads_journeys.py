"""A repeat ``say`` and a repeat step read nothing from the database (#5557).

Journey row: "A repeat say and step read nothing" in ``docs/testing/journeys.md``. What a
character reads to speak and to walk is kept in memory once it has been read: the second
time the line is typed, the only queries are the one row the act writes and the savepoints
around it. Every other test here changes one thing between two repeats and shows that the
change reaches the next one, so no cached read answers with a row a write has replaced.
"""

from __future__ import annotations

import re

from django.db import connection
from django.test import override_settings, tag
from django.test.utils import CaptureQueriesContext
from evennia.objects.models import ObjectDB
from evennia.utils import create as evennia_create
from evennia.utils.idmapper.models import flush_cache

from integration_tests.harness import JourneyCase
from world.areas.factories import AreaFactory
from world.areas.services import get_room_profile
from world.traits.factories import ensure_level_ladder
from world.vitals.seeds import ensure_foundational_capabilities

SAVEPOINT = "SAVEPOINT"
RELEASE = "RELEASE SAVEPOINT"
#: What a say writes: the line itself, inside the savepoints of the two atomic blocks.
SAY_WRITES = [SAVEPOINT, SAVEPOINT, "INSERT arxii_interaction", RELEASE, RELEASE]
#: What a step writes: the walker's new location, inside one savepoint.
STEP_WRITES = [SAVEPOINT, "UPDATE objects_objectdb", RELEASE]

_TABLE = re.compile(r'(?:FROM|INTO|UPDATE)\s+"(\w+)"')


def statement(sql: str) -> str:
    """A query as its verb and the first table it names: ``SELECT arxii_trap``."""
    if sql.startswith(RELEASE):
        return RELEASE
    if sql.startswith(SAVEPOINT):
        return SAVEPOINT
    verb = sql.split(None, 1)[0].upper()
    table = _TABLE.search(sql)
    return f"{verb} {table.group(1)}" if table else verb


class RepeatReadsCase(JourneyCase):
    """Ysmay and Hobb stand in the Hall, which opens north onto the Yard. Both rooms are in
    one area, as every room on the grid is."""

    maxDiff = None

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ensure_level_ladder()
        with override_settings(SEED_SAMPLE_CONTENT=True):
            ensure_foundational_capabilities()
        hall = cls.make_room("The Hall")
        yard = cls.make_room("The Yard")
        area = AreaFactory(name="The Old Keep")
        for room in (hall, yard):
            profile = get_room_profile(room)
            profile.area = area
            profile.save()
        cls.hall_pk, cls.yard_pk, cls.area_pk = hall.pk, yard.pk, area.pk
        cls.ysmay_pk = cls.make_player("Ysmay", room=hall).pk
        cls.hobb_pk = cls.make_player("Hobb", room=hall).pk
        evennia_create.create_object(
            "typeclasses.exits.Exit", key="north", location=hall, destination=yard
        )
        evennia_create.create_object(
            "typeclasses.exits.Exit", key="south", location=yard, destination=hall
        )
        flush_cache()

    @property
    def hall(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hall_pk)

    @property
    def yard(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.yard_pk)

    @property
    def ysmay(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @property
    def hobb(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hobb_pk)

    def walk_the_loop(self) -> None:
        """Say a line and walk to the Yard and back, twice, so every read has been made."""
        for _ in range(2):
            for line in ("say hello", "north", "south"):
                self.telnet(self.ysmay, line)
        self.assertEqual(self.ysmay.location, self.hall)

    def queries_of(self, line: str) -> list[str]:
        """Every query Ysmay's typed ``line`` runs, each as its verb and table."""
        ysmay = self.ysmay
        with CaptureQueriesContext(connection) as queries:
            self.telnet(ysmay, line)
        return [statement(query["sql"]) for query in queries.captured_queries]


class ARepeatSayAndStepReadNothing(RepeatReadsCase):
    @tag("regression")
    def test_a_repeat_say_writes_its_line_and_reads_nothing(self) -> None:
        """Regression for #5557. A second ``say`` ran 9 reads beside its one insert."""
        self.walk_the_loop()
        self.watch(self.hobb)

        self.assertEqual(self.queries_of("say hello again"), SAY_WRITES)
        self.assertTold(self.hobb, "hello again")

    @tag("regression")
    def test_a_repeat_step_writes_the_new_location_and_reads_nothing(self) -> None:
        """Regression for #5557. A second step through an exit ran 59 reads beside the one
        update of the walker's location, and more in a room that has an area."""
        self.walk_the_loop()

        self.assertEqual(self.queries_of("north"), STEP_WRITES)
        self.assertEqual(self.ysmay.location, self.yard)
        self.assertEqual(self.queries_of("south"), STEP_WRITES)
        self.assertEqual(self.ysmay.location, self.hall)
