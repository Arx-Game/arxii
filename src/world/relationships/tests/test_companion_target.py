"""Companion-targeted relationships (#3575): model constraints and services (#3957)."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from world.character_sheets.factories import CharacterSheetFactory
from world.companions.factories import CompanionFactory
from world.relationships.models import CharacterRelationship
from world.relationships.services import companion_target_error, get_or_create_side


class CompanionTargetModelTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner = CharacterSheetFactory()
        cls.companion = CompanionFactory(owner=cls.owner, name="Ash")

    def test_clean_rejects_both_targets(self) -> None:
        other = CharacterSheetFactory()
        rel = CharacterRelationship(
            source=self.owner, target=other, target_companion=self.companion
        )
        with self.assertRaises(ValidationError):
            rel.clean()

    def test_clean_rejects_no_target(self) -> None:
        rel = CharacterRelationship(source=self.owner)
        with self.assertRaises(ValidationError):
            rel.clean()

    def test_db_rejects_both_targets(self) -> None:
        other = CharacterSheetFactory()
        with self.assertRaises(IntegrityError), transaction.atomic():
            CharacterRelationship.objects.create(
                source=self.owner, target=other, target_companion=self.companion
            )

    def test_db_rejects_no_target(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            CharacterRelationship.objects.create(source=self.owner)


class CompanionTargetErrorTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner = CharacterSheetFactory()
        cls.companion = CompanionFactory(owner=cls.owner, name="Ash")

    def test_bonded_active_companion_has_no_error(self) -> None:
        self.assertEqual(companion_target_error(self.owner, self.companion), "")

    def test_non_owner_is_refused(self) -> None:
        stranger = CharacterSheetFactory()
        self.assertEqual(
            companion_target_error(stranger, self.companion), "That companion is not bonded to you."
        )

    def test_released_companion_is_refused(self) -> None:
        released = CompanionFactory(owner=self.owner, released_at=timezone.now())
        self.assertEqual(
            companion_target_error(self.owner, released), "That companion has been released."
        )


class CompanionSideServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner = CharacterSheetFactory()
        cls.companion = CompanionFactory(owner=cls.owner, name="Ash")

    def test_exactly_one_target_required(self) -> None:
        other = CharacterSheetFactory()
        with self.assertRaises(ValueError):
            get_or_create_side(
                source=self.owner.primary_persona,
                target=other.primary_persona,
                target_companion=self.companion,
            )
        with self.assertRaises(ValueError):
            get_or_create_side(source=self.owner.primary_persona)
