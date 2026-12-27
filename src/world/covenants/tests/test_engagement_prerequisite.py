"""Tests for can_engage_membership shared prerequisite helper."""

from __future__ import annotations

from django.test import TestCase, tag

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.covenants.constants import CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CombatStyleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.covenants.models import CharacterCovenantRole
from world.covenants.services import set_engaged_membership, settle_vows
from world.scenes.factories import SceneFactory


def _make_room(key: str = "TestRoom"):
    """Create a Room typeclass instance for use as a scene location."""
    return ObjectDBFactory(
        db_key=key,
        db_typeclass_path="typeclasses.rooms.Room",
    )


class EngagementPrerequisiteBranchesTests(TestCase):
    """Cover all branches of can_engage_membership."""

    def setUp(self) -> None:
        # Per-test setup (not setUpTestData): Evennia's ObjectDB carries a
        # DbHolder that doesn't survive the inter-test deepcopy Django performs
        # on class-scoped fixtures. Use setUp to avoid the deepcopy.
        self.cov_durance = CovenantFactory(
            name="DuranceCov",
            covenant_type=CovenantType.DURANCE,
        )
        self.role_durance = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)

        self.sheet_a = CharacterSheetFactory()
        self.sheet_b = CharacterSheetFactory()

        self.mem_a_durance = CharacterCovenantRoleFactory(
            character_sheet=self.sheet_a,
            covenant=self.cov_durance,
            covenant_role=self.role_durance,
        )
        self.mem_b_durance = CharacterCovenantRoleFactory(
            character_sheet=self.sheet_b,
            covenant=self.cov_durance,
            covenant_role=self.role_durance,
        )

        # BATTLE covenant with sheet_a as a member
        self.cov_battle = CovenantFactory(name="BattleCov", covenant_type=CovenantType.BATTLE)
        self.role_battle = CovenantRoleFactory(covenant_type=CovenantType.BATTLE)
        self.mem_a_battle = CharacterCovenantRoleFactory(
            character_sheet=self.sheet_a,
            covenant=self.cov_battle,
            covenant_role=self.role_battle,
        )

    def test_battle_short_circuits_true(self) -> None:
        """Battle membership with a risen covenant is engageable (no co-presence gate).

        The dormancy gate added in Slice E only blocks engagement when the
        battle covenant is dormant; a risen covenant short-circuits to True.
        """
        from world.covenants.handlers import can_engage_membership

        self.assertTrue(can_engage_membership(self.mem_a_battle))

    @tag("regression")
    def test_a_vow_her_style_does_not_list_never_lights(self) -> None:
        """Regression for #5967. With a style the vow does not list she gets "no bonuses at
        *all*" (owner, 2026-12-27), so the vow stays dark, and a lit one goes dark when she
        next changes rooms. With no style, or once the style lists it, it lights."""
        from world.covenants.handlers import STYLE_REFUSAL, can_engage_membership, engage_refusal

        vow = self.mem_a_battle
        set_engaged_membership(membership=vow)
        style = CombatStyleFactory()
        self.sheet_a.combat_style = style
        self.sheet_a.save(update_fields=["combat_style"])

        self.assertEqual(engage_refusal(vow), STYLE_REFUSAL)
        self.sheet_a.character.location = _make_room("Yard")
        settle_vows(self.sheet_a.character, None)
        self.assertFalse(CharacterCovenantRole.objects.get(pk=vow.pk).engaged)
        self.assertEqual(self.sheet_a.character.covenant_roles.currently_engaged_roles(), [])

        style.compatible_roles.add(self.role_battle)
        self.assertTrue(can_engage_membership(vow))
        self.assertIsNone(engage_refusal(vow))

    def test_no_location_returns_false(self) -> None:
        """Character has no location: returns False."""
        from world.covenants.handlers import can_engage_membership

        # CharacterFactory creates character with no location by default (nohome=True)
        # sheet_a's character should have no location at this point in setUpTestData
        char_a = self.sheet_a.character
        # Ensure no location is set
        char_a.db_location = None
        char_a.save(update_fields=["db_location"])

        self.assertFalse(can_engage_membership(self.mem_a_durance))

    def test_no_active_scene_returns_false(self) -> None:
        """Character is in a room but no active scene: returns False."""
        from world.covenants.handlers import can_engage_membership

        room = _make_room("ScenelessRoom")
        char_a = self.sheet_a.character
        char_a.db_location = room
        char_a.save(update_fields=["db_location"])
        # Invalidate the scene cache if any
        if hasattr(room, "_active_scene_cache"):
            del room._active_scene_cache

        # No Scene created at this room → get_active_scene returns None
        self.assertFalse(can_engage_membership(self.mem_a_durance))

        # Cleanup location so other tests start fresh
        char_a.db_location = None
        char_a.save(update_fields=["db_location"])

    def test_no_co_present_members_returns_false(self) -> None:
        """Character alone in scene (no other covenant members present): returns False."""
        from world.covenants.handlers import can_engage_membership

        room = _make_room("SoloRoom")
        char_a = self.sheet_a.character
        char_a.db_location = room
        char_a.save(update_fields=["db_location"])
        if hasattr(room, "_active_scene_cache"):
            del room._active_scene_cache

        # Active scene at room, but char_b is not in this room
        SceneFactory(room=room, is_active=True)

        self.assertFalse(can_engage_membership(self.mem_a_durance))

        char_a.db_location = None
        char_a.save(update_fields=["db_location"])

    def test_with_co_present_member_returns_true(self) -> None:
        """Two characters in same room with active scene, both in same Durance covenant → True."""
        from world.covenants.handlers import can_engage_membership

        room = _make_room("SharedRoom")
        char_a = self.sheet_a.character
        char_b = self.sheet_b.character
        char_a.db_location = room
        char_b.db_location = room
        char_a.save(update_fields=["db_location"])
        char_b.save(update_fields=["db_location"])
        if hasattr(room, "_active_scene_cache"):
            del room._active_scene_cache

        SceneFactory(room=room, is_active=True)

        self.assertTrue(can_engage_membership(self.mem_a_durance))

        char_a.db_location = None
        char_b.db_location = None
        char_a.save(update_fields=["db_location"])
        char_b.save(update_fields=["db_location"])

    def test_excludes_self_from_co_presence(self) -> None:
        """Helper must NOT count the character themselves as co-present.

        Confirms the exclusion by placing only the target character in the room,
        with no other covenant members — same as the no_co_present case.
        """
        from world.covenants.handlers import can_engage_membership

        room = _make_room("SelfOnlyRoom")
        char_a = self.sheet_a.character
        char_a.db_location = room
        char_a.save(update_fields=["db_location"])
        if hasattr(room, "_active_scene_cache"):
            del room._active_scene_cache

        SceneFactory(room=room, is_active=True)

        # Only char_a is in the room — self must not be counted
        self.assertFalse(can_engage_membership(self.mem_a_durance))

        char_a.db_location = None
        char_a.save(update_fields=["db_location"])
