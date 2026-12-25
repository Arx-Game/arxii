"""
Tests for Random Scene service functions.
"""

from django.test import TestCase, tag

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.game_clock.week_services import get_current_game_week
from world.progression.models import RandomSceneCompletion, RandomSceneTarget
from world.progression.services.random_scene import claim_random_scene
from world.roster.factories import RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.factories import SceneFactory
from world.scenes.models import SceneParticipation
from world.stories.tests.played_by import play_as


def _make_active_character(account=None):
    """Helper: create a character with an active roster tenure and PRIMARY persona.

    Returns (persona, entry, tenure).
    """
    from world.roster.factories import PlayerDataFactory

    kwargs = {}
    if account is not None:
        kwargs["player_data"] = PlayerDataFactory(account=account)
    tenure = RosterTenureFactory(**kwargs)
    entry = tenure.roster_entry
    # CharacterSheetFactory auto-creates a PRIMARY persona (no separate
    # CharacterIdentity model anymore — merged into CharacterSheet in the
    # 2026-04 refactor).
    identity = CharacterSheetFactory(character=entry.character_sheet.character)
    persona = identity.primary_persona
    return persona, entry, tenure


class ClaimRandomSceneTest(TestCase):
    """Tests for claim_random_scene."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.game_week = get_current_game_week()
        cls.account = AccountFactory(username="rs_claim_acct")
        cls.own_persona, cls.own_entry, own_tenure = _make_active_character(cls.account)
        set_selected_entry(own_tenure.player_data, cls.own_entry)
        cls.target_persona, cls.target_entry, cls.target_tenure = _make_active_character()
        cls.target_account = cls.target_tenure.player_data.account

    def setUp(self) -> None:
        RandomSceneTarget.flush_instance_cache()
        RandomSceneCompletion.flush_instance_cache()

    @tag("regression")
    def test_claim_credits_the_selected_character_not_the_first_one(self) -> None:
        """Regression for #5288. With no entry passed, the claim credits the character the
        account has selected, not the first character the account plays."""
        from world.progression.models import XPTransaction

        selected_entry = play_as(self.account, CharacterSheetFactory(), select=True)
        target = RandomSceneTarget.objects.create(
            account=self.account,
            target_persona=self.target_persona,
            game_week=self.game_week,
            slot_number=1,
        )
        self._create_shared_scene()

        claim_random_scene(self.account, target.pk)

        claimer_xp = XPTransaction.objects.filter(account=self.account).order_by("-id").first()
        self.assertEqual(claimer_xp.character, selected_entry.character_sheet)

    def _create_shared_scene(self) -> None:
        """Helper to create a shared scene for validation."""
        scene = SceneFactory()
        joined = self.game_week.started_at
        p1 = SceneParticipation.objects.create(
            scene=scene,
            account=self.account,
        )
        p2 = SceneParticipation.objects.create(
            scene=scene,
            account=self.target_account,
        )
        SceneParticipation.objects.filter(pk=p1.pk).update_with_reason(
            reason="test fixture: simulate stale row",
            joined_at=joined,
        )
        SceneParticipation.objects.filter(pk=p2.pk).update_with_reason(
            reason="test fixture: simulate stale row",
            joined_at=joined,
        )
