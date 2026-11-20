"""Tests for charged rooms (#3771) that no journey reaches.

The tier form's refusals, the matched-power cap and thread rule, and the proof that every
scene-round advance path runs the lingering-corruption tick. The journeys that play the four
parts through the game are in ``integration_tests/test_charged_rooms_journeys.py``.
"""

from __future__ import annotations

import ast
from pathlib import Path

from django.core.exceptions import ValidationError
from django.test import TestCase

from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.magic.constants import (
    AffinityInteractionAggressor,
    AffinityInteractionKind,
    ResonanceValence,
    TargetKind,
)
from world.magic.factories import (
    AffinityFactory,
    AffinityInteractionFactory,
    GiftFactory,
    ResonanceChargeStepFactory,
    ResonanceFactory,
    TechniqueFactory,
    ThreadFactory,
)
from world.magic.models.resonance_environment import ResonanceAlignmentBoonTier
from world.magic.services.gain import tag_room_resonance
from world.magic.services.resonance_environment import get_resonance_environment_config
from world.magic.services.resonance_match import resonance_match_lines
from world.magic.tests._cache_isolation import ResonanceCacheIsolationMixin

SRC = Path(__file__).resolve().parents[3]


class TierRefusalTest(ResonanceCacheIsolationMixin, TestCase):
    """A tier row never takes control from a player."""

    def tier(self, *, valence, aggressor, template) -> ResonanceAlignmentBoonTier:
        return ResonanceAlignmentBoonTier(
            affinity_interaction=AffinityInteractionFactory(
                valence=valence,
                kind=AffinityInteractionKind.REJECT,
                aggressor=aggressor,
            ),
            min_magnitude=1,
            condition_template=template,
        )

    def test_an_opposed_pairing_where_the_place_acts_is_accepted(self) -> None:
        self.tier(
            valence=ResonanceValence.OPPOSED,
            aggressor=AffinityInteractionAggressor.ENVIRONMENT,
            template=ConditionTemplateFactory(),
        ).full_clean()

    def test_a_hindrance_that_takes_control_from_a_player_is_refused(self) -> None:
        controlling = ConditionTemplateFactory(
            category=ConditionCategoryFactory(name="Compulsion", alters_behavior=True)
        )
        with self.assertRaises(ValidationError) as caught:
            self.tier(
                valence=ResonanceValence.OPPOSED,
                aggressor=AffinityInteractionAggressor.ENVIRONMENT,
                template=controlling,
            ).full_clean()
        self.assertIn("condition_template", caught.exception.message_dict)


class OpposedArrivalHindranceProbeTest(ResonanceCacheIsolationMixin, TestCase):
    """The Required content page lists an opposed pairing the place acts on that has no tier."""

    def test_a_pairing_with_no_tier_is_listed_until_one_is_authored(self) -> None:
        from web.admin.tuning.required_content import _probe_opposed_arrival_hindrances

        pairing = AffinityInteractionFactory(
            valence=ResonanceValence.OPPOSED,
            kind=AffinityInteractionKind.REJECT,
            aggressor=AffinityInteractionAggressor.ENVIRONMENT,
        )
        AffinityInteractionFactory(
            valence=ResonanceValence.OPPOSED,
            kind=AffinityInteractionKind.CORRUPT,
            aggressor=AffinityInteractionAggressor.CASTER,
        )
        label = f"{pairing.source_affinity.name} in {pairing.environment_affinity.name}"

        self.assertEqual(_probe_opposed_arrival_hindrances().missing, (label,))

        ResonanceAlignmentBoonTier.objects.create(
            affinity_interaction=pairing,
            min_magnitude=1,
            condition_template=ConditionTemplateFactory(),
        )
        self.assertTrue(_probe_opposed_arrival_hindrances().present)


class TierConditionClearingTest(ResonanceCacheIsolationMixin, TestCase):
    """A tier's condition is cleared by where it came from, and a hindrance never takes control."""

    def test_a_condition_this_module_applied_is_cleared_even_when_no_tier_names_it(self) -> None:
        from world.conditions.services import apply_condition
        from world.magic.services.resonance_environment import (
            RESONANCE_ALIGNMENT_SOURCE,
            clear_resonance_alignment,
        )

        sheet = CharacterSheetFactory()
        stale = ConditionTemplateFactory(name="Left behind by a tier edit")
        apply_condition(sheet.character, stale, source_description=RESONANCE_ALIGNMENT_SOURCE)
        other = ConditionTemplateFactory(name="From a spell")
        apply_condition(sheet.character, other, source_description="a spell")

        clear_resonance_alignment(character_sheet=sheet)

        left = {i.condition.name for i in sheet.character.conditions.active()}
        self.assertEqual(left, {"From a spell"})

    def test_a_hindrance_with_a_loss_of_control_trigger_is_refused(self) -> None:
        from world.conditions.factories import ControlLossTriggerFactory

        template = ConditionTemplateFactory()
        ControlLossTriggerFactory(vulnerability=template)
        with self.assertRaises(ValidationError) as caught:
            ResonanceAlignmentBoonTier(
                affinity_interaction=AffinityInteractionFactory(
                    valence=ResonanceValence.OPPOSED,
                    kind=AffinityInteractionKind.REJECT,
                    aggressor=AffinityInteractionAggressor.ENVIRONMENT,
                ),
                min_magnitude=1,
                condition_template=template,
            ).full_clean()
        self.assertIn("condition_template", caught.exception.message_dict)


class MatchPowerTest(ResonanceCacheIsolationMixin, TestCase):
    """The summed match power is capped, and only a resonance her gift thread holds counts."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character
        primal = AffinityFactory(name="Primal")
        cls.ember = ResonanceFactory(name="Ember", affinity=primal)
        cls.gale = ResonanceFactory(name="Gale", affinity=primal)
        cls.room_profile = RoomProfileFactory()
        for resonance in (cls.ember, cls.gale):
            row = tag_room_resonance(cls.room_profile, resonance)
            row.value = 100
            row.save(update_fields=["value"])
        for rank in (1, 2, 3, 4):
            ResonanceChargeStepFactory(rank=rank, starts_at=rank * 25 - 24, match_power=rank * 3)
        cls.gift = GiftFactory(name="Stormcraft")
        cls.technique = TechniqueFactory(gift=cls.gift)

    def thread(self, *resonances, imbued: int = 100) -> None:
        thread = ThreadFactory(
            owner=self.sheet,
            target_kind=TargetKind.GIFT,
            target_trait=None,
            target_gift=self.gift,
            resonance=resonances[0],
            level=100,
            developed_points=imbued,
        )
        from world.magic.factories import ThreadResonanceFactory

        for extra in resonances[1:]:
            ThreadResonanceFactory(thread=thread, resonance=extra, amount=imbued)
        self.character.threads.invalidate()

    def lines(self) -> list[tuple[str, int]]:
        return resonance_match_lines(self.character, self.technique, self.room_profile.objectdb)

    def test_the_sum_over_resonances_is_capped(self) -> None:
        self.thread(self.ember, self.gale)
        # Each is worth 12 at the top band; the cap is 6.
        self.assertEqual(
            self.lines(),
            [("Your Ember answers the place", 6)],
        )

    def test_a_cap_above_the_sum_leaves_each_line_whole(self) -> None:
        config = get_resonance_environment_config()
        config.resonance_match_power_cap = 30
        config.save(update_fields=["resonance_match_power_cap"])
        self.thread(self.ember, self.gale)

        self.assertEqual(
            self.lines(),
            # A second resonance on the thread reads a step lower (payer_level_read): 0.9 of 12.
            [("Your Ember answers the place", 12), ("Your Gale answers the place", 11)],
        )

    def test_a_resonance_her_thread_holds_none_of_is_no_match(self) -> None:
        self.thread(self.ember, imbued=100)

        self.assertEqual([label for label, _ in self.lines()], ["Your Ember answers the place"])

    def test_no_thread_and_no_imbued_amount_read_as_no_match(self) -> None:
        self.assertEqual(self.lines(), [])
        self.thread(self.ember, imbued=0)
        self.assertEqual(self.lines(), [])

    def test_a_shallower_thread_scales_the_power_down(self) -> None:
        thread = ThreadFactory(
            owner=self.sheet,
            target_kind=TargetKind.GIFT,
            target_trait=None,
            target_gift=self.gift,
            resonance=self.ember,
            level=20,
            developed_points=20,
        )
        self.character.threads.invalidate()

        # Rung 2 of 10 is 0.2 of the top band's 12 power, rounded.
        self.assertEqual(self.lines(), [("Your Ember answers the place", 2)])
        self.assertEqual(thread.level, 20)


class EveryRoundAdvanceRunsTheDwellTickTest(TestCase):
    """The lingering tick is armed on every path a non-combat scene round advances."""

    @staticmethod
    def functions(path: str) -> dict[str, ast.FunctionDef]:
        tree = ast.parse((SRC / path).read_text())
        return {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}

    @staticmethod
    def calls(node: ast.FunctionDef) -> set[str]:
        return {
            call.func.id
            for call in ast.walk(node)
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
        }

    def test_the_end_of_round_tick_is_the_only_caller_of_the_condition_tick_and_runs_dwell(
        self,
    ) -> None:
        functions = self.functions("world/scenes/round_services.py")

        callers = [
            name for name, node in functions.items() if "tick_round_for_targets" in self.calls(node)
        ]

        self.assertEqual(callers, ["_tick_end_of_round"])
        dwell = [
            call
            for call in ast.walk(functions["_tick_end_of_round"])
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "tick_place_dwell"
        ]
        self.assertEqual(len(dwell), 1)

    def test_every_function_that_resolves_a_round_ends_through_it(self) -> None:
        functions = self.functions("world/scenes/round_services.py")

        resolving = [
            name
            for name, node in functions.items()
            if any(
                isinstance(attr, ast.Attribute) and attr.attr == "RESOLVING"
                for attr in ast.walk(node)
            )
        ]

        # The two advance paths today; a new function that moves a round into RESOLVING
        # without the end-of-round tick fails here.
        self.assertCountEqual(resolving, ["advance_scene_round", "resolve_scene_round"])
        for name in resolving:
            self.assertIn("_tick_end_of_round", self.calls(functions[name]), name)

    def test_a_combat_round_never_runs_the_tick(self) -> None:
        for path in (SRC / "world" / "combat").rglob("*.py"):
            if "tests" in path.parts:
                continue
            self.assertNotIn("place_dwell", path.read_text(), str(path))
