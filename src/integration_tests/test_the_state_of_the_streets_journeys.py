"""Journeys: the neighborhood Ysmay holds, kept up and raised a rank (#696, #1889).

Ropewalk Row is a neighborhood with a yard, two houses that are Ysmay's and one that is
Hobb's. What state its streets are in shows on ``look``: neighbors pay for a cleanup, crime
wears it down, and left alone it drifts back to ordinary. Once Ysmay holds enough of it and it
is orderly enough, Ysmay declares it a ward and pays for that.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.cleanup_services import cleanup_quality_decay_tick, start_cleanup_project
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.models import Area, AreaElevationRequirement, AreaQuality
from world.currency.services import get_or_create_purse
from world.justice.factories import AreaLawFactory, CrimeKindFactory
from world.justice.services import accrue_heat
from world.locations.constants import StatKey
from world.locations.factories import LocationOwnershipFactory, LocationValueModifierFactory
from world.locations.models import LocationValueModifier
from world.projects.constants import ProjectStatus
from world.projects.models import Project
from world.projects.services import scan_active_projects
from world.societies.factories import SocietyFactory
from world.traits.services import ensure_canonical_check_outcome

#: What ``look`` adds for each quality from 0 to 5; an ordinary street gets no line.
STREETS = {
    0: "The area is blighted",
    1: "Trash litters the gutters and the buildings look neglected.",
    2: "The streets here are rundown and in need of repair.",
    4: "The streets here are tidy and well-maintained.",
    5: "The area is pristine",
}


class RopewalkRow(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        row = AreaFactory(name="Ropewalk Row", level=AreaLevel.NEIGHBORHOOD)
        yard = cls.make_room("The Ropewalk")
        RoomProfileFactory(objectdb=yard, area=row)
        ysmay, hobb = (cls.make_player(name, room=yard) for name in ("Ysmay", "Hobb"))
        for name, holder in (("Loft", ysmay), ("Forge", ysmay), ("Inn", hobb)):
            LocationOwnershipFactory(
                area=AreaFactory(name=name, level=AreaLevel.BUILDING, parent=row),
                holder_persona=holder.sheet_data.primary_persona,
            )
        cls.row_id, cls.ysmay_id, cls.hobb_id = row.pk, ysmay.pk, hobb.pk
        cls.build_more()
        flush_cache()

    @classmethod
    def build_more(cls) -> None:
        """What a subclass adds to the world before the identity map is emptied."""

    def setUp(self) -> None:
        super().setUp()
        self.row = Area.objects.get(pk=self.row_id)
        self.ysmay, self.hobb = (
            ObjectDB.objects.get(pk=pk) for pk in (self.ysmay_id, self.hobb_id)
        )

    def purse(self, who, balance: int | None = None) -> int:
        purse = get_or_create_purse(who.sheet_data)
        if balance is not None:
            purse.balance = balance
            purse.save(update_fields=["balance"])
        purse.refresh_from_db()
        return purse.balance


class TheStateOfTheStreets(RopewalkRow):
    @classmethod
    def build_more(cls) -> None:
        for outcome in ("Failure", "Partial Success", "Success", "Critical Success"):
            ensure_canonical_check_outcome(outcome)

    def assert_streets(self, quality: int) -> None:
        self.assertEqual(AreaQuality.objects.get(area=self.row).quality, quality)
        seen = strip_ansi(self.telnet(self.hobb, "look"))
        for level, line in STREETS.items():
            (self.assertIn if level == quality else self.assertNotIn)(line, seen)

    def set_streets(self, quality: int, *, for_days: int = 0) -> None:
        AreaQuality.objects.update_or_create(
            area=self.row,
            defaults={
                "quality": quality,
                "condition_since": timezone.now() - timedelta(days=for_days),
            },
        )

    def run_cleanup(self, coppers: int) -> Project:
        project = start_cleanup_project(
            area=self.row, owner_persona=self.ysmay.sheet_data.primary_persona
        )
        self.purse(self.hobb, 20_000)
        if coppers:
            self.assertIn(
                f"to project #{project.pk}.",
                self.telnet(self.hobb, f"project/donate {project.pk}={coppers}"),
            )
        self.assertEqual(self.purse(self.hobb), 20_000 - coppers)
        project.time_limit = timezone.now() - timedelta(days=1)
        project.save(update_fields=["time_limit"])
        scan_active_projects()
        project.refresh_from_db()
        return project

    def test_neighbors_pay_for_a_cleanup_and_the_streets_show_it(self) -> None:
        # Nobody has tended or harmed the Row yet: no line at all.
        seen = strip_ansi(self.telnet(self.hobb, "look"))
        for line in STREETS.values():
            self.assertNotIn(line, seen)

        self.set_streets(3)
        self.assertEqual(self.run_cleanup(0).status, ProjectStatus.FAILED)
        self.assert_streets(3)
        self.assertEqual(self.run_cleanup(5000).status, ProjectStatus.COMPLETED)
        self.assert_streets(4)
        # A great cleanup is worth two steps, and pristine is as good as it gets.
        self.assertEqual(self.run_cleanup(10_000).status, ProjectStatus.COMPLETED)
        self.assert_streets(5)

        ward = AreaFactory(name="Harbor Ward", level=AreaLevel.WARD)
        with self.assertRaises(ValueError):
            start_cleanup_project(area=ward, owner_persona=self.ysmay.sheet_data.primary_persona)

    def test_crime_wears_the_streets_down_to_blight_and_no_further(self) -> None:
        city = AreaFactory(name="Arx", level=AreaLevel.BARONY, dominant_society=SocietyFactory())
        self.row.parent = city
        self.row.save()
        theft, gossip = CrimeKindFactory(), CrimeKindFactory()
        AreaLawFactory(area=city, crime_kind=theft, heat_weight=5)
        thief = self.hobb.sheet_data.primary_persona
        # Streets nobody has tended have no good state to lose.
        accrue_heat(persona=thief, crime_kind=theft, area=self.row)
        self.assertFalse(AreaQuality.objects.exists())

        self.set_streets(1)
        # What no law here forbids harms nothing.
        accrue_heat(persona=thief, crime_kind=gossip, area=self.row)
        self.assert_streets(1)
        for _ in range(2):
            accrue_heat(persona=thief, crime_kind=theft, area=self.row)
            self.assert_streets(0)

    def test_left_alone_the_streets_drift_back_to_ordinary(self) -> None:
        # Better than ordinary slips after a week; worse mends after two.
        for start, days, end in (
            (5, 8, 4),
            (5, 6, 5),
            (1, 15, 2),
            (1, 13, 1),
            (3, 365, 3),
        ):
            with self.subTest(start=start, days=days):
                self.set_streets(start, for_days=days)
                cleanup_quality_decay_tick()
                self.assert_streets(end)
                # The clock starts again at each step.
                cleanup_quality_decay_tick()
                self.assert_streets(end)


class RaisingTheRowToAWard(RopewalkRow):
    @classmethod
    def build_more(cls) -> None:
        AreaElevationRequirement.objects.create(
            to_level=AreaLevel.WARD, min_held_buildings=2, min_order_stat=10, cost_coppers=500
        )
        LocationOwnershipFactory(
            area=Area.objects.get(pk=cls.row_id),
            holder_persona=ObjectDB.objects.get(pk=cls.ysmay_id).sheet_data.primary_persona,
        )

    def setUp(self) -> None:
        super().setUp()
        self.set_order(10)
        self.purse(self.ysmay, 10_000)

    def set_order(self, value: int) -> None:
        LocationValueModifier.objects.filter(area=self.row).delete()
        LocationValueModifierFactory(area=self.row, stat_key=StatKey.ORDER, value=value)

    def declare(self, who, **kwargs):
        details = {"area_id": self.row.pk} | kwargs
        return self.web(who, "declare_elevation", **details).detail

    def assert_level(self, level: AreaLevel) -> None:
        self.assertEqual(Area.objects.values_list("level", flat=True).get(pk=self.row.pk), level)

    def test_the_holder_declares_it_and_pays(self) -> None:
        result = self.declare(self.ysmay)
        self.assertTrue(result.success, result.message)
        self.assertEqual(result.message, "Ropewalk Row is elevated to Ward.")
        self.assert_level(AreaLevel.WARD)
        self.assertEqual(self.purse(self.ysmay), 9500)

        # The next rank asks for its own requirement, and nobody has set one.
        result = self.declare(self.ysmay)
        self.assertFalse(result.success)
        self.assertIn("No elevation requirement is configured", result.message)
        self.assert_level(AreaLevel.WARD)
        self.assertEqual(self.purse(self.ysmay), 9500)

    def test_what_is_missing_is_named_and_nothing_is_paid(self) -> None:
        self.set_order(3)
        result = self.declare(self.ysmay)
        self.assertFalse(result.success)
        self.assertEqual(result.message, "This area's order must be at least 10; it is 3.")

        self.set_order(10)
        AreaElevationRequirement.objects.get().delete()
        AreaElevationRequirement.objects.create(
            to_level=AreaLevel.WARD, min_held_buildings=3, min_order_stat=10, cost_coppers=500
        )
        result = self.declare(self.ysmay)
        self.assertFalse(result.success)
        # Hobb's inn is in the Row and does not count for Ysmay.
        self.assertEqual(result.message, "Hold 3 buildings here; you hold 2.")

        self.assert_level(AreaLevel.NEIGHBORHOOD)
        self.assertEqual(self.purse(self.ysmay), 10_000)

    def test_a_neighbor_and_an_unknown_area_are_refused(self) -> None:
        self.assertEqual(
            self.declare(self.hobb).message, "You are not this area's effective owner."
        )
        self.assertEqual(self.declare(self.ysmay, area_id=999_999).message, "No such area.")
        self.assert_level(AreaLevel.NEIGHBORHOOD)

    def test_there_is_nothing_above_a_plane(self) -> None:
        plane = AreaFactory(name="Arvum", level=AreaLevel.PLANE)
        LocationOwnershipFactory(area=plane, holder_persona=self.ysmay.sheet_data.primary_persona)
        self.assertEqual(
            self.declare(self.ysmay, area_id=plane.pk).message,
            "This area is already at the highest level.",
        )
