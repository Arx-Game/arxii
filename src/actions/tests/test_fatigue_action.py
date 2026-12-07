"""Tests for the fatigue RestAction (#1491)."""

from __future__ import annotations

from django.test import TestCase

from actions.definitions.fatigue import RestAction
from world.action_points.models import ActionPointPool
from world.character_sheets.factories import CharacterSheetFactory
from world.fatigue.models import FatiguePool
from world.fatigue.services import get_or_create_fatigue_pool


class RestActionTests(TestCase):
    def setUp(self) -> None:
        from evennia import create_object

        FatiguePool.flush_instance_cache()
        ActionPointPool.flush_instance_cache()
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        self.room = create_object("typeclasses.rooms.Room", key="RestHomeRoom", nohome=True)
        self.character.location = self.room
        self.character.home = self.room
        self.character.save()

    def _create_ap_pool(self, current: int) -> ActionPointPool:
        return ActionPointPool.objects.create(
            character=self.character.sheet_data,
            current=current,
            maximum=200,
        )

    def test_rest_succeeds(self) -> None:
        """Resting wipes fatigue (#5381 ruling 60)."""
        self._create_ap_pool(200)
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.physical_current = 20
        pool.social_current = 15
        pool.mental_current = 10
        pool.save()

        result = RestAction().run(actor=self.character)

        self.assertTrue(result.success)
        self.assertEqual(result.message, "You rest and feel refreshed.")
        pool.refresh_from_db()
        self.assertEqual(
            (pool.physical_current, pool.social_current, pool.mental_current), (0, 0, 0)
        )

    def test_rest_spends_ap(self) -> None:
        """Resting deducts the configured AP cost."""
        ap_pool = self._create_ap_pool(200)
        RestAction().run(actor=self.character)
        ap_pool.refresh_from_db()
        self.assertEqual(ap_pool.current, 200 - 25)

    def test_rest_twice_is_two_wipes(self) -> None:
        """Rest "has no daily limit" (#5381 ruling 60): two Rests, two wipes, 50 points."""
        ap_pool = self._create_ap_pool(200)
        pool = get_or_create_fatigue_pool(self.sheet)

        for _ in range(2):
            pool.physical_current = 20
            pool.save()
            result = RestAction().run(actor=self.character)
            self.assertTrue(result.success)
            pool.refresh_from_db()
            self.assertEqual(pool.physical_current, 0)

        ap_pool.refresh_from_db()
        self.assertEqual(ap_pool.current, 150)

    def test_rest_fails_with_insufficient_ap(self) -> None:
        """Cannot rest without enough AP."""
        self._create_ap_pool(24)
        result = RestAction().run(actor=self.character)
        self.assertFalse(result.success)
        self.assertIn("action points", result.message.lower())

    def test_rest_fails_when_not_at_home(self) -> None:
        """Resting is only allowed at the character's own home."""
        from evennia import create_object

        self._create_ap_pool(200)
        other_room = create_object("typeclasses.rooms.Room", key="NotHomeRoom", nohome=True)
        self.character.location = other_room
        self.character.save()

        result = RestAction().run(actor=self.character)
        self.assertFalse(result.success)
        self.assertIn("home", result.message.lower())

    def test_rest_fails_when_in_combat(self) -> None:
        """Resting is blocked while in an active combat encounter."""
        from world.combat.factories import CombatParticipantFactory

        self._create_ap_pool(200)
        # Active combat participant in a BETWEEN_ROUNDS encounter (active status).
        CombatParticipantFactory(character_sheet=self.sheet)

        result = RestAction().run(actor=self.character)
        self.assertFalse(result.success)
        self.assertIn("combat", result.message.lower())

    def test_rest_fails_without_sheet(self) -> None:
        """An actor with no character sheet gets a uniform failure."""
        from evennia import create_object

        from evennia_extensions.factories import ObjectDBFactory

        bare_object = ObjectDBFactory(db_key="Bare Object")
        room = create_object("typeclasses.rooms.Room", key="BareRoom", nohome=True)
        bare_object.location = room
        bare_object.home = room
        bare_object.save()
        result = RestAction().run(actor=bare_object)
        self.assertFalse(result.success)
        self.assertIn("active character", result.message.lower())
