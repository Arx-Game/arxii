"""Tests for progression-reward actions."""

from unittest.mock import patch

from django.test import TestCase

from actions.definitions.progression_rewards import (
    ClaimKudosAction,
    ClaimRandomSceneAction,
    ClearPathIntentAction,
    NominateAction,
    RerollRandomSceneAction,
    SetPathIntentAction,
    WithdrawNominationAction,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import PathFactory
from world.game_clock.week_services import get_current_game_week
from world.progression.constants import NominationTargetType
from world.progression.factories import (
    CharacterPathHistoryFactory,
    KudosClaimCategoryFactory,
    KudosPointsDataFactory,
    RandomSceneTargetFactory,
)
from world.progression.models import RandomSceneTarget
from world.progression.models.path_intent import PathIntent
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import InteractionFactory, PersonaFactory


def _actor_with_account():
    sheet = CharacterSheetFactory()
    entry = RosterEntryFactory(character_sheet=sheet)
    tenure = RosterTenureFactory(roster_entry=entry)
    return sheet.character, tenure.player_data.account


class ClaimKudosActionTests(TestCase):
    def test_claim_success_returns_success_result(self) -> None:
        actor, account = _actor_with_account()
        KudosPointsDataFactory(account=account, total_earned=100, total_claimed=0)
        category = KudosClaimCategoryFactory(kudos_cost=10, reward_amount=1, is_active=True)
        result = ClaimKudosAction().run(
            actor=actor,
            claim_category_id=category.pk,
            amount=50,
        )
        self.assertTrue(result.success)

    def test_insufficient_kudos_returns_failure(self) -> None:
        actor, account = _actor_with_account()
        KudosPointsDataFactory(account=account, total_earned=5, total_claimed=0)
        category = KudosClaimCategoryFactory(kudos_cost=10, reward_amount=1, is_active=True)
        result = ClaimKudosAction().run(
            actor=actor,
            claim_category_id=category.pk,
            amount=50,
        )
        self.assertFalse(result.success)

    def test_no_account_returns_failure(self) -> None:
        sheet = CharacterSheetFactory()  # no roster tenure → no account
        result = ClaimKudosAction().run(
            actor=sheet.character,
            claim_category_id=1,
            amount=10,
        )
        self.assertFalse(result.success)


class NominationActionTests(TestCase):
    def setUp(self) -> None:
        from world.game_clock.week_services import get_current_game_week

        get_current_game_week()  # the week must exist before the prose it will contain

    def test_nominate_then_withdraw(self) -> None:
        nominator, _ = _actor_with_account()
        author_persona = PersonaFactory()
        a_entry = RosterEntryFactory(character_sheet=author_persona.character_sheet)
        RosterTenureFactory(roster_entry=a_entry)
        interaction = InteractionFactory(persona=author_persona)

        nominated = NominateAction().run(
            actor=nominator,
            target_type=NominationTargetType.INTERACTION,
            target_id=interaction.pk,
        )
        self.assertTrue(nominated.success, nominated.message)
        self.assertIn("nomination_id", nominated.data)
        withdrawn = WithdrawNominationAction().run(
            actor=nominator,
            target_type=NominationTargetType.INTERACTION,
            target_id=interaction.pk,
        )
        self.assertTrue(withdrawn.success)

    def test_self_nomination_returns_failure(self) -> None:
        nominator, _account = _actor_with_account()
        persona = PersonaFactory(character_sheet=nominator.sheet_data)
        interaction = InteractionFactory(persona=persona)
        result = NominateAction().run(
            actor=nominator,
            target_type=NominationTargetType.INTERACTION,
            target_id=interaction.pk,
        )
        self.assertFalse(result.success)


class RandomSceneActionTests(TestCase):
    def setUp(self) -> None:
        RandomSceneTarget.flush_instance_cache()

    @patch("world.progression.services.random_scene.validate_random_scene_claim", return_value=True)
    def test_claim_success(self, mock_validate) -> None:
        claimer, account = _actor_with_account()
        target_persona = PersonaFactory()
        t_entry = RosterEntryFactory(character_sheet=target_persona.character_sheet)
        RosterTenureFactory(roster_entry=t_entry)
        target = RandomSceneTargetFactory(account=account, target_persona=target_persona)
        result = ClaimRandomSceneAction().run(actor=claimer, target_id=target.pk)
        self.assertTrue(result.success)
        target.refresh_from_db()
        self.assertTrue(target.claimed)

    def test_reroll_target_not_found(self) -> None:
        """Rerolling a target owned by a different account returns failure (account-scoping)."""
        claimer, _claimer_account = _actor_with_account()
        # Create a target owned by a DIFFERENT account — claimer must not be able to reroll it.
        _other_actor, other_account = _actor_with_account()
        other_target = RandomSceneTargetFactory(account=other_account, slot_number=1)
        result = RerollRandomSceneAction().run(actor=claimer, target_id=other_target.pk)
        self.assertFalse(result.success)

    def test_reroll_success(self) -> None:
        """Rerolling an unclaimed, un-rerolled target succeeds when a candidate is available."""
        claimer, account = _actor_with_account()
        game_week = get_current_game_week()

        # Create the original target persona — an active character with a roster tenure.
        original_sheet = CharacterSheetFactory()
        original_entry = RosterEntryFactory(character_sheet=original_sheet)
        RosterTenureFactory(roster_entry=original_entry)
        original_persona = original_sheet.primary_persona

        # Create a candidate persona — active, not owned by claimer, not in current targets.
        # _get_active_persona_ids() requires an active tenure (end_date=None) + PRIMARY persona.
        candidate_sheet = CharacterSheetFactory()
        candidate_entry = RosterEntryFactory(character_sheet=candidate_sheet)
        RosterTenureFactory(roster_entry=candidate_entry)

        target = RandomSceneTargetFactory(
            account=account,
            target_persona=original_persona,
            game_week=game_week,
            slot_number=1,
            claimed=False,
            rerolled=False,
        )

        result = RerollRandomSceneAction().run(actor=claimer, target_id=target.pk)

        self.assertTrue(result.success)
        target.refresh_from_db()
        self.assertTrue(target.rerolled)
        # The original persona is excluded from the candidate pool (it's a current target),
        # so the reroll must have picked the candidate persona.
        self.assertNotEqual(target.target_persona_id, original_persona.pk)


class PathIntentActionTests(TestCase):
    def setUp(self) -> None:
        PathIntent.flush_instance_cache()

    def test_set_then_clear(self) -> None:
        actor, _ = _actor_with_account()
        path = PathFactory(name="Champion")
        current = PathFactory()
        current.child_paths.add(path)
        CharacterPathHistoryFactory(character=actor.sheet_data, path=current)
        result = SetPathIntentAction().run(actor=actor, path_id=path.pk)
        self.assertTrue(result.success)
        self.assertTrue(PathIntent.objects.filter(character_sheet=actor.sheet_data).exists())
        cleared = ClearPathIntentAction().run(actor=actor)
        self.assertTrue(cleared.success)
        self.assertFalse(PathIntent.objects.filter(character_sheet=actor.sheet_data).exists())

    def test_a_path_that_is_not_a_next_option_is_refused(self) -> None:
        """Only the character's own next-stage paths may be declared, by number or by name."""
        actor, _ = _actor_with_account()
        elsewhere = PathFactory(name="Elsewhere")
        CharacterPathHistoryFactory(character=actor.sheet_data, path=PathFactory())
        by_id = SetPathIntentAction().run(actor=actor, path_id=elsewhere.pk)
        by_name = SetPathIntentAction().run(actor=actor, path="Elsewhere")
        self.assertFalse(by_id.success)
        # A web id with no label is quoted back as the id the client chose (shared binding).
        self.assertEqual(by_id.message, f"'{elsewhere.pk}' not found.")
        self.assertFalse(by_name.success)
        self.assertEqual(by_name.message, "'Elsewhere' not found.")
        self.assertFalse(PathIntent.objects.filter(character_sheet=actor.sheet_data).exists())
