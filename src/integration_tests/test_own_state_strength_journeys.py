"""Journeys for a bonus that comes from the roller's own state (#6099).

How hard she tries, how tired she is and the goal she names used to change a roll by a typed
number of points, which was half a rank for a level 1 character and nothing for a level 15 one.
Each is now a share of a rank at the roller's own level (ruled 2026-12-30), so it is worth the
same to everyone.

The ladder is ``seed_doubling_ladder``: from level 1 the next rank is 20 points up and the one
below 10 down; from level 4 they are 160 up and 80 down.

A bonus that something else gives her counts at the level of what gives it, never at hers: a
briefing at the handler's, a woven thread at the thread's, an accent at the quality of the
garment, a lesson at the level of the technique taught.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from django.test import tag
from evennia.objects.models import ObjectDB

from commands import pending_actions
from integration_tests.test_condition_strength_journeys import ConditionStrengthCase
from world.achievements.constants import AccessChangeSource
from world.assets.factories import NPCAssetFactory
from world.checks import services as check_services
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.events.factories import EventFactory
from world.fatigue.constants import EffortLevel
from world.fatigue.services import get_fatigue_capacity, get_or_create_fatigue_pool
from world.goals.factories import CharacterGoalFactory
from world.items.constants import (
    FASHION_PRESENTATION_CHECK_TYPE_NAME,
    FASHION_PRESENTATION_MODIFIER_TARGET_NAME,
)
from world.items.crafting.models import ItemAccent
from world.items.crafting.services import _thread_check_contributions
from world.items.factories import (
    ItemInstanceFactory,
    QualityTierFactory,
    wire_enchanting_crafting,
)
from world.items.models import AccentLevel, EquippedItem
from world.items.services.fashion_presentation import present_outfit
from world.magic.factories import TechniqueFactory, ThreadFactory
from world.magic.models import TechniqueProgress
from world.magic.services.technique_training import (
    TECHNIQUE_TRAINING_CHECK_TYPE_NAME,
    resolve_training_check,
)
from world.mechanics.factories import ModifierTargetFactory
from world.quirks.tests.roll_setup import outcome_tiers
from world.seeds.game_content.social import SocialContent
from world.seeds.modifier_values import seed_effort_check_modifiers
from world.societies.factories import (
    LegendEntryFactory,
    OrganizationMembershipFactory,
    SocietyFactory,
)
from world.tasking.factories import OrgTaskFactory
from world.tasking.models import NpcTaskAptitude
from world.tasking.services import assign_agent, resolve_task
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


@tag("regression")
class WhatHelpsHerKeepsItsOwnLevel(ConditionStrengthCase):
    """Corin (level 1) and Maren (level 4) are each helped by a level 1 and a level 4 source."""

    def setUp(self) -> None:
        super().setUp()
        self.maren = self.player("Maren", level=4)
        self.passed = outcome_tiers()["Success"]

    def test_a_briefing_counts_at_the_handlers_level(self) -> None:
        """Regression for #6151. It counted at the agent's level."""
        # Half a rank for the briefing, and half a rank at the agent's own level for a knack.
        for handler, agent, points in (
            (self.corin, self.maren, 10 + 80),
            (self.maren, self.corin, 80 + 10),
            (self.corin, self.corin, 10 + 10),
        ):
            with self.subTest(handler=handler.key, agent=agent.key):
                briefer = handler.sheet_data.primary_persona
                task = OrgTaskFactory(issued_by=briefer)
                OrganizationMembershipFactory(organization=task.org, persona=briefer)
                persona = agent.sheet_data.primary_persona
                asset = NPCAssetFactory(promoter_persona=briefer, asset_persona=persona)
                NpcTaskAptitude.objects.get_or_create(
                    persona=persona, category=task.template.category, defaults={"band": 1}
                )
                with force_check_outcome(self.passed) as capture:
                    assign_agent(task, asset, handler=briefer)
                    resolve_task(task)
                self.assertEqual(capture.extra_modifiers, points)

    def test_a_woven_thread_counts_at_the_threads_level(self) -> None:
        """Regression for #6151. It counted at the crafter's level."""
        recipe = wire_enchanting_crafting(base_difficulty_level=0)
        for crafter, stored, fifth_of_a_rank in ((self.maren, 5, 4), (self.corin, 40, 32)):
            with self.subTest(crafter=crafter.key):
                ThreadFactory(
                    owner=crafter.sheet_data, target_trait=recipe.skill_trait, level=stored
                )
                (edge,) = _thread_check_contributions(crafter, recipe)
                self.assertEqual(edge.value, fifth_of_a_rank)

    def test_an_accent_counts_at_the_level_of_the_garments_quality(self) -> None:
        """Regression for #6151. It counted at the wearer's level."""
        CheckTypeFactory(name=FASHION_PRESENTATION_CHECK_TYPE_NAME)
        ModifierTargetFactory(name=FASHION_PRESENTATION_MODIFIER_TARGET_NAME)
        menace = ModifierTargetFactory(name="menace", is_styleable=True)
        rung, _ = AccentLevel.objects.get_or_create(level=3, defaults={"name": "quite"})
        gown = ItemInstanceFactory(holder_character_sheet=self.maren.sheet_data)
        EquippedItem.objects.create(character=self.maren.sheet_data, item_instance=gown)
        ItemAccent.objects.create(item_instance=gown, target=menace, level=rung)
        self.set_scene_level(2)
        # Three tenths of a rank. A quality with no level counts at the scene's.
        for quality_level, points in ((1, 6), (4, 48), (None, 12)):
            with self.subTest(quality_level=quality_level):
                gown.quality_tier = QualityTierFactory(modifier_level=quality_level)
                gown.save(update_fields=["quality_tier"])
                self.maren.equipped_items.invalidate()
                with force_check_outcome(self.passed) as capture:
                    present_outfit(
                        self.maren.sheet_data, EventFactory(host_society=SocietyFactory())
                    )
                self.assertEqual(capture.extra_modifiers, points)

    def test_academy_instruction_counts_at_the_level_of_what_is_taught(self) -> None:
        """Regression for #6151. It counted at the learner's level."""
        CheckTypeFactory(name=TECHNIQUE_TRAINING_CHECK_TYPE_NAME)
        for learner, taught, half_a_rank in ((self.maren, 1, 10), (self.corin, 4, 80)):
            with self.subTest(learner=learner.key):
                meter = TechniqueProgress.objects.create(
                    character_sheet=learner.sheet_data,
                    technique=TechniqueFactory(level=taught),
                    total_required=10,
                    source=AccessChangeSource.ACADEMY_TRAINING,
                    instruction_bonus=5,
                )
                with force_check_outcome(self.passed) as capture:
                    resolve_training_check(learner.sheet_data, meter, ap_to_invest=1)
                self.assertEqual(capture.extra_modifiers, half_a_rank)
