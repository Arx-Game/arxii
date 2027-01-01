"""Tests for CombatRoundContext.get_cover_for resolving + caching Succor (#1744)."""

from unittest.mock import patch

from django.test import TestCase, tag

from world.combat.constants import CombatManeuver
from world.combat.models import CombatRoundAction
from world.combat.round_context import CombatRoundContext
from world.combat.test_helpers import make_fight
from world.combat.tests.test_capability_gating import _make_unconscious_condition
from world.conditions.services import apply_condition
from world.scenes.constants import RoundStatus


class CombatGetCoverForTests(TestCase):
    def test_no_succor_declared_returns_no_cover(self) -> None:
        target = make_fight(status=RoundStatus.RESOLVING, opponents=0).participant
        ctx = CombatRoundContext(target)
        result = ctx.get_cover_for(target.character_sheet, damage_type=None)
        self.assertEqual(result, 1.0)

    def test_succor_resolution_is_cached_across_calls(self) -> None:
        fight = make_fight(pcs=2, status=RoundStatus.RESOLVING, opponents=0)
        encounter = fight.encounter
        succorer, target = fight.participants
        # Declared while DECLARING in a real flow; test writes the row directly at RESOLVING
        # since declare_succor requires DECLARING status — mirrors how interpose tests
        # construct their fixture.
        action = CombatRoundAction.objects.create(
            participant=succorer,
            round_number=encounter.round_number,
            maneuver=CombatManeuver.SUCCOR,
            focused_ally_target=target,
            is_ready=True,
        )
        ctx = CombatRoundContext(target)
        first = ctx.get_cover_for(target.character_sheet, damage_type=None)

        # The multiplier must now be cached on the CombatRoundAction row (#1744) —
        # this is what actually distinguishes the override from the base's
        # unconditional 1.0 default (a bare equality check on two calls would
        # pass trivially even without a real cache).
        action.refresh_from_db()
        self.assertIsNotNone(action.succor_resolution)
        self.assertEqual(action.succor_resolution, first)

        second = ctx.get_cover_for(target.character_sheet, damage_type=None)
        self.assertEqual(first, second)

    @tag("regression")
    def test_a_knocked_out_succorer_gives_no_cover(self) -> None:
        """Regression for #ISSUE_TBD. She still rolled to shelter her ally while out cold."""
        fight = make_fight(pcs=2, status=RoundStatus.RESOLVING, opponents=0)
        succorer, target = fight.participants
        action = CombatRoundAction.objects.create(
            participant=succorer,
            round_number=fight.encounter.round_number,
            maneuver=CombatManeuver.SUCCOR,
            focused_ally_target=target,
            is_ready=True,
        )
        apply_condition(succorer.character_sheet.character, _make_unconscious_condition())

        with patch("world.combat.services.dispatch_succor", return_value=0.0) as dispatch:
            cover = CombatRoundContext(target).get_cover_for(target.character_sheet, None)

        # 1.0 is "no cover" (get_cover_for's docstring); 0.0 would be a full block.
        self.assertEqual(cover, 1.0)
        dispatch.assert_not_called()
        action.refresh_from_db()
        self.assertIsNone(action.succor_resolution)
