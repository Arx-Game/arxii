"""What a repeat step reads off the walker's own sheet is kept in memory, and a write reaches it
(#5557).

Journey row: "A repeat say and step read nothing" in ``docs/testing/journeys.md``. Each test
walks the loop so the sheet's lists are cached, makes one write through the model or service
the game uses, and shows that the next read answers with the new row, and with the old answer
again once the write is undone.
"""

from __future__ import annotations

from unittest.mock import patch

from evennia.objects.models import ObjectDB

from integration_tests.test_repeat_reads_journeys import RepeatReadsCase
from world.areas.services import get_room_profile
from world.character_sheets.models import CharacterSheet
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.distinctions.models import DistinctionTag
from world.items.services.encumbrance import CARRIED_BODY_WEIGHT, _carried_body_weight
from world.magic.factories import (
    CharacterGiftFactory,
    GiftFactory,
    PrimumConjuringFactory,
    PrimumSightingFactory,
    PrimumStepFactory,
    SubstanceFactory,
)
from world.magic.models import PrimumConjuring, PrimumSighting
from world.magic.services.primum import primum_steps
from world.magic.services.primum_perception import clear_sightings, perceived_substance_ids
from world.species.factories import ensure_sunlight_distinctions
from world.species.sun_constants import SUN_ALLERGY_TAG
from world.species.sun_sensitivity import SunSensitivity, sun_sensitivity_for
from world.stealth.services import (
    CONCEALED_TEMPLATE_NAME,
    SNEAK_SOURCE,
    concealed_template,
    is_sneaking,
)
from world.vitals.carry_services import CarryError, pick_up_body, set_down_body
from world.vitals.models import CarriedBody


def _only_conscious(*sheets: CharacterSheet):
    """``can_act`` is True for the given sheets only, as ``world.vitals.tests.test_carry`` does,
    so no PG-only condition is applied to make Hobb unconscious."""
    pks = {sheet.pk for sheet in sheets}
    return patch(
        "world.vitals.services.can_act",
        side_effect=lambda sheet: sheet is not None and sheet.pk in pks,
    )


def _no_consent_wall():
    return patch("world.vitals.carry_services._consent_blocks_body_handling", return_value=False)


class ASheetListReadsWhatWasWritten(RepeatReadsCase):
    @property
    def ysmay_sheet(self) -> CharacterSheet:
        return self.ysmay.character_sheet

    @property
    def hobb_sheet(self) -> CharacterSheet:
        return self.hobb.character_sheet

    def test_a_carried_body_is_weighed_and_brought_along_until_set_down(self) -> None:
        self.walk_the_loop()
        self.assertEqual(_carried_body_weight(self.ysmay), 0)

        with _only_conscious(self.ysmay_sheet), _no_consent_wall():
            pick_up_body(self.ysmay, self.hobb)
            self.assertEqual(_carried_body_weight(self.ysmay), CARRIED_BODY_WEIGHT)
            with self.assertRaises(CarryError):
                pick_up_body(self.ysmay, self.hobb)
            self.telnet(self.ysmay, "north")
            self.assertEqual(self.hobb.location, self.yard)

            set_down_body(self.ysmay)
            self.assertEqual(_carried_body_weight(self.ysmay), 0)
            self.telnet(self.ysmay, "south")
        self.assertEqual(self.hobb.location, self.yard)
        self.assertEqual(self.ysmay.location, self.hall)
        self.assertFalse(CarriedBody.objects.filter(carrier=self.ysmay_sheet).exists())

    def test_a_carry_ends_when_the_carried_wakes(self) -> None:
        self.walk_the_loop()
        with _only_conscious(self.ysmay_sheet), _no_consent_wall():
            pick_up_body(self.ysmay, self.hobb)
        self.assertEqual(_carried_body_weight(self.ysmay), CARRIED_BODY_WEIGHT)

        with _only_conscious(self.ysmay_sheet, self.hobb_sheet):
            self.telnet(self.ysmay, "north")
        self.assertEqual(self.hobb.location, self.hall)
        self.assertEqual(_carried_body_weight(self.ysmay), 0)

    def test_a_step_clears_what_was_conjured_and_sensed_elsewhere(self) -> None:
        self.walk_the_loop()
        sheet = self.ysmay_sheet
        hall_profile = get_room_profile(self.hall)
        yard_profile = get_room_profile(self.yard)
        ice = SubstanceFactory(name="Ice")
        self.assertEqual(clear_sightings(sheet), 0)
        self.assertEqual(perceived_substance_ids(self.ysmay, self.hall), frozenset())

        PrimumConjuringFactory(caster=sheet, room_profile=hall_profile, substance=ice)
        PrimumSightingFactory(character_sheet=sheet, room_profile=hall_profile, substance=ice)
        PrimumSightingFactory(
            character_sheet=sheet, room_profile=yard_profile, substance=SubstanceFactory()
        )
        self.assertEqual(perceived_substance_ids(self.ysmay, self.hall), {ice.pk})

        self.telnet(self.ysmay, "north")

        self.assertEqual(PrimumConjuring.objects.filter(caster=sheet).count(), 0)
        self.assertEqual(
            list(
                PrimumSighting.objects.filter(character_sheet=sheet).values_list(
                    "room_profile_id", flat=True
                )
            ),
            [yard_profile.pk],
        )
        self.assertEqual(perceived_substance_ids(self.ysmay, self.hall), frozenset())
        self.assertEqual(clear_sightings(sheet, keep_room=self.yard), 0)

    def test_a_gift_granted_is_perceived_and_a_gift_lost_is_not(self) -> None:
        self.walk_the_loop()
        sheet = self.ysmay_sheet
        ice = SubstanceFactory(name="Ice")
        self.assertEqual(perceived_substance_ids(self.ysmay, self.hall), frozenset())

        held = CharacterGiftFactory(character=sheet, gift=GiftFactory(substance=ice))
        self.assertEqual(perceived_substance_ids(self.ysmay, self.hall), {ice.pk})

        held.delete()
        self.assertEqual(perceived_substance_ids(self.ysmay, self.hall), frozenset())

    def test_a_step_authored_later_is_read(self) -> None:
        self.walk_the_loop()
        before = primum_steps()

        PrimumStepFactory(rank=991, name="Overflowing", starts_at=99_100)

        self.assertEqual([step.rank for step in primum_steps()], [*(s.rank for s in before), 991])

    def test_a_sun_distinction_gained_and_lost_changes_the_tier(self) -> None:
        self.walk_the_loop()
        sheet = self.ysmay_sheet
        bane, _allergy = ensure_sunlight_distinctions()
        self.assertEqual(sun_sensitivity_for(sheet), SunSensitivity.NONE)

        held = CharacterDistinctionFactory(character=sheet, distinction=bane)
        self.assertEqual(sun_sensitivity_for(sheet), SunSensitivity.BANE)

        held.delete()
        self.assertEqual(sun_sensitivity_for(sheet), SunSensitivity.NONE)

    def test_a_sun_tag_put_on_a_held_distinction_changes_the_tier(self) -> None:
        self.walk_the_loop()
        sheet = self.ysmay_sheet
        ensure_sunlight_distinctions()
        allergy_tag = DistinctionTag.objects.get(slug=SUN_ALLERGY_TAG)
        pale = DistinctionFactory(name="Pale as Milk")
        CharacterDistinctionFactory(character=sheet, distinction=pale)
        self.assertEqual(sun_sensitivity_for(sheet), SunSensitivity.NONE)

        pale.add_tag(allergy_tag)

        self.assertEqual(sun_sensitivity_for(sheet), SunSensitivity.ALLERGY)

    def test_sneaking_starts_and_ends_as_the_condition_is_written(self) -> None:
        self.walk_the_loop()
        ysmay: ObjectDB = self.ysmay
        self.assertIsNone(concealed_template())
        self.assertFalse(is_sneaking(ysmay))

        concealed = ConditionTemplateFactory(name=CONCEALED_TEMPLATE_NAME)
        self.assertEqual(concealed_template(), concealed)
        self.assertFalse(is_sneaking(ysmay))

        sneak = ConditionInstanceFactory(
            target=ysmay, condition=concealed, source_description=SNEAK_SOURCE
        )
        self.assertTrue(is_sneaking(ysmay))

        sneak.is_suppressed = True
        sneak.save()
        self.assertFalse(is_sneaking(ysmay))

        sneak.is_suppressed = False
        sneak.save()
        self.assertTrue(is_sneaking(ysmay))

        sneak.delete()
        self.assertFalse(is_sneaking(ysmay))

    def test_magical_concealment_is_not_sneaking(self) -> None:
        self.walk_the_loop()
        concealed = ConditionTemplateFactory(name=CONCEALED_TEMPLATE_NAME)
        self.assertFalse(is_sneaking(self.ysmay))

        ConditionInstanceFactory(
            target=self.ysmay, condition=concealed, source_description="a glamour"
        )

        self.assertFalse(is_sneaking(self.ysmay))
