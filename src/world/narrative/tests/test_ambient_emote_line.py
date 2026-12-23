"""Model validation tests for AmbientEmoteLine + AmbientEmoteCondition (#2471 v2)."""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.test import TestCase

from evennia_extensions.factories import RoomProfileFactory
from world.locations.constants import LocationParentType
from world.magic.factories import ResonanceFactory
from world.narrative.constants import ConditionType
from world.narrative.models import AmbientEmoteCondition, AmbientEmoteLine


class AmbientEmoteLineTests(TestCase):
    def test_room_parent_requires_room_profile(self) -> None:
        line = AmbientEmoteLine(parent_type=LocationParentType.ROOM, arriver_body="A shadow.")
        with self.assertRaises(ValidationError):
            line.save()

    def test_area_parent_requires_area(self) -> None:
        line = AmbientEmoteLine(parent_type=LocationParentType.AREA, arriver_body="A scent.")
        with self.assertRaises(ValidationError):
            line.save()

    def test_requires_at_least_one_body(self) -> None:
        profile = RoomProfileFactory()
        line = AmbientEmoteLine(parent_type=LocationParentType.ROOM, room_profile=profile)
        with self.assertRaises(ValidationError):
            line.save()

    def test_discriminator_and_body_errors_both_reported(self) -> None:
        line = AmbientEmoteLine(parent_type=LocationParentType.ROOM)
        with self.assertRaises(ValidationError) as ctx:
            line.save()
        message_dict = ctx.exception.message_dict
        self.assertIn("room_profile", message_dict)
        self.assertIn("arriver_body", message_dict)


class AmbientEmoteConditionTests(TestCase):
    def setUp(self) -> None:
        profile = RoomProfileFactory()
        self.line = AmbientEmoteLine.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=profile,
            bystander_body="A murmur runs through the room.",
        )

    def test_species_requires_species(self) -> None:
        condition = AmbientEmoteCondition(line=self.line, condition_type=ConditionType.SPECIES)
        with self.assertRaises(ValidationError):
            condition.save()

    def test_resonance_min_requires_resonance_and_minimum(self) -> None:
        resonance = ResonanceFactory()
        condition = AmbientEmoteCondition(
            line=self.line, condition_type=ConditionType.RESONANCE_MIN, resonance=resonance
        )
        with self.assertRaises(ValidationError):
            condition.save()

    def test_distinction_requires_distinction(self) -> None:
        condition = AmbientEmoteCondition(line=self.line, condition_type=ConditionType.DISTINCTION)
        with self.assertRaises(ValidationError):
            condition.save()

    def test_renown_min_requires_min_fame_tier(self) -> None:
        condition = AmbientEmoteCondition(line=self.line, condition_type=ConditionType.RENOWN_MIN)
        with self.assertRaises(ValidationError):
            condition.save()
