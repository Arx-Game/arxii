"""Journeys for a bonus that comes from the roller's own state (#6099).

How hard she tries, how tired she is and the goal she names used to change a roll by a typed
number of points, which was half a rank for a level 1 character and nothing for a level 15 one.
Each is now a share of a rank at the roller's own level (ruled 2026-12-30), so it is worth the
same to everyone.

The ladder is ``seed_doubling_ladder``: from level 1 the next rank is 20 points up and the one
below 10 down; from level 4 they are 160 up and 80 down.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from evennia.objects.models import ObjectDB

from commands import pending_actions
from integration_tests.test_condition_strength_journeys import ConditionStrengthCase
from world.checks import services as check_services
from world.checks.test_helpers import force_check_outcome
from world.fatigue.constants import EffortLevel
from world.fatigue.services import get_fatigue_capacity, get_or_create_fatigue_pool
from world.goals.factories import CharacterGoalFactory
from world.quirks.tests.roll_setup import outcome_tiers
from world.seeds.game_content.social import SocialContent
from world.seeds.modifier_values import seed_effort_check_modifiers
from world.societies.factories import LegendEntryFactory
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory


class HowHardAndHowTired(ConditionStrengthCase):
    """Corin (level 1) and Maren (level 4) each tell the tale of a deed of their own."""

    def seed_checks(self) -> None:
        SocialContent.create_all()

    def setUp(self) -> None:
        super().setUp()
        seed_effort_check_modifiers()
        self.maren = self.player("Maren", level=4)
        self.scene.participants.add(self.account_of(self.maren))
        composure = StatTraitFactory(name="composure")
        for teller in (self.corin, self.maren):
            CharacterTraitValueFactory(character=teller.sheet_data, trait=composure, value=50)
            teller.traits.clear_cache()
            LegendEntryFactory(
                persona=teller.sheet_data.primary_persona, title=f"The Deed of {teller.key}"
            )

    def rolled(
        self, roller: ObjectDB, lines: tuple[tuple[ObjectDB, str], ...], *, tired_percent: int = 0
    ) -> int:
        """The points in the roll ``lines`` end in, without the skill that using it trains."""
        # Each try is one she could make another day.
        pending_actions._LAST_ACTED.clear()
        self.addCleanup(pending_actions._LAST_ACTED.clear)
        sheet = roller.sheet_data
        pool = get_or_create_fatigue_pool(sheet)
        pool.social_current = get_fatigue_capacity(sheet, "social") * tired_percent // 100
        pool.save(update_fields=["social_current"])
        totals: list[int] = []
        count = check_services._compute_check_breakdown

        def counting(character: ObjectDB, *args: Any, **kwargs: Any) -> Any:
            breakdown = count(character, *args, **kwargs)
            if character == roller:
                totals.append(breakdown.total_points - breakdown.trait_points)
            return breakdown

        with patch.object(check_services, "_compute_check_breakdown", side_effect=counting):
            told = [self.telnet(typist, line) for typist, line in lines]
        self.assertTrue(totals, told)
        return totals[-1]

    def tale(self, teller: ObjectDB, effort: str) -> int:
        line = f"deed spread The Deed of {teller.key} effort={effort}"
        return self.rolled(teller, ((teller, line),))

    def test_effort_is_a_share_of_the_tellers_own_rank(self) -> None:
        for teller, extreme, very_low in ((self.corin, 8, -3), (self.maren, 64, -24)):
            with self.subTest(teller=teller.key):
                plain = self.tale(teller, EffortLevel.MEDIUM)
                # 40 percent of the rank above, 30 percent of the rank below.
                self.assertEqual(self.tale(teller, EffortLevel.EXTREME) - plain, extreme)
                self.assertEqual(self.tale(teller, EffortLevel.VERY_LOW) - plain, very_low)

    def test_tiredness_costs_a_share_of_the_rollers_own_rank(self) -> None:
        self.seed_social_engagement()
        for bully, victim, tired in ((self.corin, self.maren, -2), (self.maren, self.corin, -16)):
            with self.subTest(bully=bully.key):
                lines = ((bully, f"intimidate {victim.key}"), (victim, "accept"))
                fresh = self.rolled(bully, lines)
                # Tired starts at 61 percent of what she can take: 20 percent of the rank below.
                self.assertEqual(self.rolled(bully, lines, tired_percent=70) - fresh, tired)

    def test_a_goal_is_a_percent_of_the_rollers_own_rank(self) -> None:
        tiers = outcome_tiers()
        for roller, points in ((self.corin, 6), (self.maren, 48)):
            with self.subTest(roller=roller.key):
                # All 30 of her goal points on one goal: 30 percent of the rank above her.
                goal = CharacterGoalFactory(character=roller.sheet_data, points=30)
                added = []
                for tag in ({}, {"tag_goal_id": goal.pk}):
                    with force_check_outcome(tiers["Success"]) as capture:
                        result = self.web(
                            roller,
                            "scene_self_check",
                            check_type_ref=self.nerve_check.pk,
                            difficulty="normal",
                            **tag,
                        )
                    self.assertTrue(result.detail.success, result.detail.message)
                    added.append(capture.extra_modifiers)
                self.assertEqual(added[1] - added[0], points)
