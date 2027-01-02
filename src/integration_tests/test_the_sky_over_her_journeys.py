"""Journeys: the sun on a vampire and the moon on a Cani, through the sweeps that run them.

Sabine holds the sunlight bane and Dorn the sunlight allergy (#2846). The game's own sweep
(``species.sun_reconcile``) looks at each of them where they stand: nobody has to move for the
sun to rise on them. The expected severities are worked from the tuning numbers in
``world.species.sun_constants``, which that module marks as a first pass: the
full sun is 10, each covered region takes 1 off, a bane rides one above what reaches her, an
allergy shrugs off the first 3, and from 6 the sun burns. "Every 2 in-character hours" under
it adds 1, "capped" at 4.

Ulla is Cani (#2845): "the Cani umbrella carries the unease", and "the message fires once, on
application".

Journeys are PostgreSQL-only by construction: applying a condition uses ``DISTINCT ON``.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from unittest.mock import patch

from django.test import tag
from django.utils import timezone

from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.conditions.models import ConditionInstance
from world.distinctions.models import CharacterDistinction
from world.distinctions.services import grant_distinction
from world.distinctions.types import DistinctionOrigin
from world.game_clock.constants import TimePhase
from world.game_clock.factories import GameClockFactory
from world.game_clock.models import GameClock
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import EquippedItemFactory, ItemInstanceFactory, ItemTemplateFactory
from world.mechanics.constants import CONDITION_INTENSITY_PERCENT_CATEGORY_NAME
from world.mechanics.test_helpers import grant_condition_percent
from world.scenes.models import SceneRound
from world.species.factories import (
    SUNLIGHT_EXPOSURE_NAME,
    SUNLIGHT_STAGE_BURNING,
    SUNLIGHT_STAGE_DISCOMFORT,
    SUNLIGHT_STAGE_SEARING,
    SUNLIGHT_STAGE_SICK,
    SpeciesFactory,
    ensure_sunlight_distinctions,
    ensure_sunlight_exposure_content,
)
from world.species.moon_constants import MOONLIT_UNEASE_NAME
from world.species.moon_sensitivity import reconcile_cani_unease
from world.species.tasks import moon_reconcile_tick, sun_reconcile_tick
from world.vitals.factories import CharacterVitalsFactory

if TYPE_CHECKING:
    from collections.abc import Iterator

    from evennia.objects.models import ObjectDB

#: Six regions covered, as much as ordinary clothing counts for.
COVERED = (
    BodyRegion.HEAD,
    BodyRegion.TORSO,
    BodyRegion.LEFT_ARM,
    BodyRegion.RIGHT_ARM,
    BodyRegion.LEFT_LEG,
    BodyRegion.RIGHT_LEG,
)


#: What the maintainer wrote for these stages (#6280).
STRUCK_LINE = "You feel uncomfortable at the exposure to sunlight."
SICK_LINE = "You feel ill from exposure to sunlight."
SEARING_LINE = "The sunlight sears through your skin, causing agonizing harm."


class _UnderTheSky(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.field = self.make_room("The Long Field")
        self.cellar = self.make_room("The Cellar")
        for room, outdoor in ((self.field, True), (self.cellar, False)):
            RoomProfile.objects.update_or_create(objectdb=room, defaults={"is_outdoor": outdoor})

    @contextmanager
    def sky(self, phase: str, *, moon: float = 0.0) -> Iterator[None]:
        with (
            patch("world.species.sun_exposure.get_ic_phase", return_value=phase),
            patch("world.species.moon_pull.get_ic_phase", return_value=phase),
            patch("world.species.moon_pull.get_moon_illumination", return_value=moon),
        ):
            yield

    def condition(self, who: ObjectDB, name: str) -> ConditionInstance | None:
        return ConditionInstance.objects.filter(
            target=who, condition__name=name, resolved_at__isnull=True
        ).first()


class TheSunFindsHerWhereSheStands(_UnderTheSky):
    def setUp(self) -> None:
        super().setUp()
        self.exposure = ensure_sunlight_exposure_content()
        self.bane, self.allergy = ensure_sunlight_distinctions()
        self.sabine = self.make_player("Sabine", room=self.field)
        self.dorn = self.make_player("Dorn", room=self.field)
        self.hobb = self.make_player("Hobb", room=self.field)
        for who, card in ((self.sabine, self.bane), (self.dorn, self.allergy)):
            CharacterVitalsFactory(character_sheet=who.sheet_data, health=1000, max_health=1000)
            grant_distinction(who.sheet_data, card, origin=DistinctionOrigin.SPECIES)

    def sweep(self, phase: str) -> None:
        # A condition tells its line when the change commits, which a test never does.
        with self.sky(phase), self.captureOnCommitCallbacks(execute=True):
            sun_reconcile_tick()

    def sun_on(self, who: ObjectDB) -> tuple[int, str] | None:
        """How badly the sun has ``who``, and the name of that stage; None when it does not."""
        held = self.condition(who, SUNLIGHT_EXPOSURE_NAME)
        return None if held is None else (held.severity, held.current_stage.name)

    def cover(self, who: ObjectDB) -> None:
        for region in COVERED:
            EquippedItemFactory(
                character=who.sheet_data,
                item_instance=ItemInstanceFactory(template=ItemTemplateFactory(is_revealing=False)),
                body_region=region,
                equipment_layer=EquipmentLayer.BASE,
            )
        who.equipped_items.invalidate()

    def test_noon_dressing_dusk_and_shelter(self) -> None:
        self.watch(self.sabine, self.hobb)
        self.sweep(TimePhase.NIGHT)
        self.assertIsNone(self.sun_on(self.sabine))
        self.assertNotTold(self.sabine, "is burning you")

        # A card doubles how fast conditions build on her. The sun is not hurried by it (#5381).
        grant_condition_percent(
            self.sabine.sheet_data, CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, self.exposure, 100
        )

        # Noon, bare: 10 reaches them both. Hobb feels a pleasant day.
        self.sweep(TimePhase.DAY)
        self.assertEqual(self.sun_on(self.sabine), (11, SUNLIGHT_STAGE_SEARING))
        self.assertEqual(self.sun_on(self.dorn), (7, SUNLIGHT_STAGE_BURNING))
        self.assertIsNone(self.sun_on(self.hobb))
        # She is told what is happening and what she can do about it; he is told nothing.
        self.assertTold(self.sabine, f"{SUNLIGHT_EXPOSURE_NAME} is burning you")
        self.assertTold(self.sabine, "hazard retreat")
        # She is told of the stage she is in and none of the milder ones (#6280).
        self.assertTold(self.sabine, SEARING_LINE)
        for line in (STRUCK_LINE, SICK_LINE):
            self.assertNotTold(self.sabine, line)
        self.assertNotTold(self.hobb, "is burning")
        # The burning runs in rounds, so the room is given one.
        self.assertTrue(SceneRound.objects.filter(room=self.field.room_profile).exists())

        # Covered, 4 reaches them: she is sick and no longer burns; he barely feels it.
        self.cover(self.sabine)
        self.cover(self.dorn)
        self.sweep(TimePhase.DAY)
        self.assertEqual(self.sun_on(self.sabine), (5, SUNLIGHT_STAGE_SICK))
        self.assertEqual(self.sun_on(self.dorn), (1, SUNLIGHT_STAGE_DISCOMFORT))

        # At dusk the clothes stop all of it: his is gone and hers never is, short of shadow.
        self.sweep(TimePhase.DUSK)
        self.assertEqual(self.sun_on(self.sabine), (1, SUNLIGHT_STAGE_DISCOMFORT))
        self.assertIsNone(self.sun_on(self.dorn))

        # Noon again, and down into the cellar.
        self.sweep(TimePhase.DAY)
        self.assertEqual(self.sun_on(self.sabine), (5, SUNLIGHT_STAGE_SICK))
        self.sabine.location = self.cellar
        self.sabine.save()
        self.sweep(TimePhase.DAY)
        self.assertIsNone(self.sun_on(self.sabine))

    def test_the_longer_she_stands_in_it_the_worse_it_gets(self) -> None:
        GameClock.objects.flush_singleton_cache()
        self.addCleanup(GameClock.objects.flush_singleton_cache)
        # One in-character hour for each real one, so an hour here is an hour there.
        GameClockFactory(
            anchor_real_time=timezone.now() - timedelta(days=2),
            anchor_ic_time=datetime(1012, 3, 14, 6, 0, tzinfo=UTC),
            time_ratio=1,
        )
        self.cover(self.sabine)
        self.sweep(TimePhase.DAY)
        self.assertEqual(self.sun_on(self.sabine)[0], 5)

        for hours, severity in ((1, 5), (3, 6), (5, 7), (9, 9), (30, 9)):
            held = self.condition(self.sabine, SUNLIGHT_EXPOSURE_NAME)
            held.applied_at = timezone.now() - timedelta(hours=hours)
            held.save(update_fields=["applied_at"])
            self.sweep(TimePhase.DAY)
            self.assertEqual(self.sun_on(self.sabine)[0], severity, f"after {hours} hours")

    def test_she_is_told_once_when_it_makes_her_sick(self) -> None:
        """Covered, she is at 1 at dusk and at 5 at noon (#6280)."""
        self.cover(self.sabine)
        self.watch(self.sabine)
        self.sweep(TimePhase.DUSK)
        self.assertTold(self.sabine, STRUCK_LINE)
        self.assertNotTold(self.sabine, SICK_LINE)

        self.sweep(TimePhase.DAY)
        self.assertEqual(self.sun_on(self.sabine), (5, SUNLIGHT_STAGE_SICK))
        # Nothing more while it stays as it is, and nothing when it eases or ends.
        for phase in (TimePhase.DAY, TimePhase.DUSK, TimePhase.NIGHT):
            self.sweep(phase)
        told = self.said(self.sabine)
        self.assertEqual((told.count(STRUCK_LINE), told.count(SICK_LINE)), (1, 1), told)

    def test_she_burns_where_staff_say_it_burns(self) -> None:
        """Staff start Burning at 5, and covered at noon she is at 5 (#6280)."""
        burning = self.exposure.stages.get(name=SUNLIGHT_STAGE_BURNING)
        burning.severity_threshold = 5
        burning.save()
        self.cover(self.sabine)
        self.watch(self.sabine)
        self.sweep(TimePhase.DAY)
        self.assertEqual(self.sun_on(self.sabine), (5, SUNLIGHT_STAGE_BURNING))
        self.assertTold(self.sabine, "hazard retreat")
        self.assertTrue(SceneRound.objects.filter(room=self.field.room_profile).exists())

    @tag("regression")
    def test_a_round_she_leaves_while_she_burns_stays_left(self) -> None:
        """Regression for a character who left a round in the sun and was put back in it at the
        next sweep, without being told."""
        self.telnet(self.hobb, "scene start")
        for who, key in ((self.hobb, "start_round"), (self.sabine, "join_round")):
            self.assertTrue(self.web(who, key).detail.success)
        self.sweep(TimePhase.DAY)
        self.assertEqual(self.sun_on(self.sabine), (11, SUNLIGHT_STAGE_SEARING))
        self.assertEqual(
            self.web(self.sabine, "leave_round").detail.message, "You leave the round."
        )

        self.sweep(TimePhase.DAY)
        self.assertFalse(self.web(self.sabine, "pass_round").detail.success)

        # Out of the sun and burned anew, she is in the round that is still going.
        self.sweep(TimePhase.NIGHT)
        self.assertIsNone(self.sun_on(self.sabine))
        self.sweep(TimePhase.DAY)
        self.assertEqual(self.web(self.sabine, "pass_round").detail.message, "You pass.")

    def test_a_character_cured_of_the_bane_is_let_go(self) -> None:
        self.cover(self.sabine)
        self.sweep(TimePhase.DAY)
        self.assertIsNotNone(self.sun_on(self.sabine))

        CharacterDistinction.objects.get(
            character=self.sabine.sheet_data, distinction=self.bane
        ).delete()
        self.sweep(TimePhase.DAY)

        self.assertIsNone(self.sun_on(self.sabine))


class TheMoonOnACani(_UnderTheSky):
    def test_the_unease_comes_with_the_moonlight_is_told_once_and_goes(self) -> None:
        cani = SpeciesFactory(name="Cani")
        ulla = self.make_player("Ulla", room=self.field)
        ulla.sheet_data.species = SpeciesFactory(name="Hound", parent=cani)
        ulla.sheet_data.save()
        hobb = self.make_player("Hobb", room=self.field)
        self.watch(ulla, hobb)
        line = "The moonlight prickles along your spine"

        with self.sky(TimePhase.DAY, moon=1.0):
            moon_reconcile_tick()
        self.assertNotTold(ulla, line)

        with self.sky(TimePhase.NIGHT, moon=1.0):
            moon_reconcile_tick()
            moon_reconcile_tick()
            reconcile_cani_unease(hobb)  # looked at one by one, he is still no Cani
        self.assertEqual(self.said(ulla).count(line), 1)
        self.assertIsNotNone(self.condition(ulla, MOONLIT_UNEASE_NAME))
        self.assertNotTold(hobb, line)
        self.assertIsNone(self.condition(hobb, MOONLIT_UNEASE_NAME))

        ulla.location = self.cellar
        ulla.save()
        with self.sky(TimePhase.NIGHT, moon=1.0):
            moon_reconcile_tick()
        self.assertIsNone(self.condition(ulla, MOONLIT_UNEASE_NAME))
