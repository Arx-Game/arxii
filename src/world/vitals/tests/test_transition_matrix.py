"""A trap's blow can knock a character out, and long-term ticks never advance a bleed-out.

The other damage sources (#523, #1054) are in ``integration_tests``: poison and strain in
``test_dying_and_waking_journeys``, deaths by poison and by trap in
``test_any_damage_can_kill_journeys``.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase, override_settings

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectTarget, EffectType
from world.checks.factories import (
    CheckTypeFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.test_helpers import SeededLevelLadderMixin
from world.checks.types import CheckResult
from world.conditions.factories import (
    BleedingOutConditionFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    DamageTypeFactory,
    UnconsciousConditionFactory,
)
from world.conditions.services import (
    batch_chronic_effect_tick,
    get_active_conditions,
)
from world.room_features.factories import TrapFactory
from world.room_features.trap_services import check_room_traps_on_entry
from world.traits.factories import CheckOutcomeFactory
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.services import (
    get_vitals_consequence_config,
)

_ANNOUNCE_PERFORM_CHECK = "world.checks.announce.perform_check"
_SELECT_PERFORM_CHECK = "world.checks.consequence_resolution.perform_check"
# The death check is rolled by ``roll_death_check`` in the vitals service (#5424), not by the pool.
_DEATH_PERFORM_CHECK = "world.vitals.services.perform_check"


def _wire_knockout_pool(*, failure_outcome):
    """Build a failure-tier Unconscious pool and register it as the global knockout pool."""
    unconscious = UnconsciousConditionFactory()
    consequence = ConsequenceFactory(outcome_tier=failure_outcome, character_loss=False)
    ConsequenceEffectFactory(
        consequence=consequence,
        effect_type=EffectType.APPLY_CONDITION,
        condition_template=unconscious,
        target="self",
    )
    pool = ConsequencePoolFactory()
    ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
    cfg = get_vitals_consequence_config()
    cfg.knockout_pool = pool
    cfg.save(update_fields=["knockout_pool"])
    return unconscious


@override_settings(SEED_SAMPLE_CONTENT=True)  # Endurance/Mortal Resolve CheckType gates on #2698
class TrapHitKnockoutTests(SeededLevelLadderMixin, TestCase):
    """Trap hit crossing the knockout threshold (0–20%) applies Unconscious.

    SQLite-safe: Unconscious is non-progressive.  Both the trap detection check
    and the vitals knockout check are forced to fail by patching perform_check where each
    is called: the announce module (the trap pool roll) and the consequence_resolution
    module (the knockout pool's select_consequence).
    """

    def setUp(self) -> None:
        self.failure_outcome = CheckOutcomeFactory(name="Trap-KO-Failure", success_level=-1)
        self.unconscious_template = _wire_knockout_pool(failure_outcome=self.failure_outcome)

        self.room_profile = RoomProfileFactory()
        self.room = self.room_profile.objectdb
        self.character = CharacterFactory(db_key="trap-victim-ko")
        self.sheet = CharacterSheetFactory(character=self.character)
        # health=50; trap deals 45 → health=5 (5%, in the 0–20% knockout band)
        self.vitals = CharacterVitalsFactory(character_sheet=self.sheet, health=50, max_health=100)

        pool = ConsequencePoolFactory()
        trap_dtype = DamageTypeFactory(name="trap-ko-spikes")
        consequence = ConsequenceFactory(outcome_tier=self.failure_outcome, character_loss=False)
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.DEAL_DAMAGE,
            target=EffectTarget.SELF,
            damage_amount=45,
            damage_type=trap_dtype,
        )
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)

        self.trap = TrapFactory(
            room_profile=self.room_profile,
            consequence_pool=pool,
            detect_check_type=CheckTypeFactory(name="Detect-Trap-KO"),
            detect_difficulty_level=1,
        )

    def _always_fail(
        self, _character, check_type, _target_difficulty, _extra_modifiers=0, **_kwargs
    ):
        return CheckResult(
            check_type=check_type,
            outcome=self.failure_outcome,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )

    def test_trap_hit_crossing_knockout_threshold_applies_unconscious(self) -> None:
        with (
            patch(_ANNOUNCE_PERFORM_CHECK, side_effect=self._always_fail),
            patch(_SELECT_PERFORM_CHECK, side_effect=self._always_fail),
        ):
            check_room_traps_on_entry(self.character, self.room)

        self.vitals.refresh_from_db()
        self.assertLessEqual(
            self.vitals.health, 20, "Trap damage must push health into the knockout band"
        )
        self.assertTrue(
            get_active_conditions(self.character, condition=self.unconscious_template).exists(),
            "Trap hit crossing the knockout threshold must apply Unconscious",
        )
        self.assertEqual(self.vitals.life_state, CharacterLifeState.ALIVE)


class BleedOutViaActiveRoundOnlyTests(SeededLevelLadderMixin, TestCase):
    """Bleed-out never advances via the long-term chronic tier.

    The long-term tier (batch_chronic_effect_tick) uses apply_clamped_chronic_damage,
    which never calls process_damage_consequences and therefore can never seed a
    Bleeding-Out condition.  advance_bleed_out is called only from tick_round_for_targets
    (active-round timing==end), so an existing Bleeding-Out condition is unaffected
    by chronic ticks.

    SQLite-safe: Bleeding-Out is created via ConditionInstanceFactory directly, bypassing
    the PG DISTINCT ON apply_condition path.
    """

    def test_chronic_tier_never_advances_existing_bleed_out(self) -> None:
        """batch_chronic_effect_tick does not advance staged Bleeding-Out conditions."""
        sheet = CharacterSheetFactory()
        character = sheet.character
        CharacterVitalsFactory(character_sheet=sheet, health=50, max_health=100)

        check_type = CheckTypeFactory()
        bleed_out = BleedingOutConditionFactory()
        stage1 = ConditionStageFactory(
            condition=bleed_out,
            stage_order=1,
            name="Bleeding",
            resist_check_type=check_type,
            resist_difficulty_level=1,
            rounds_to_next=None,
        )
        ConditionStageFactory(
            condition=bleed_out,
            stage_order=2,
            name="Dying",
            resist_check_type=check_type,
            resist_difficulty_level=2,
            rounds_to_next=None,
        )
        instance = ConditionInstanceFactory(
            target=character, condition=bleed_out, current_stage=stage1
        )

        # Multiple chronic ticks must not touch the bleed-out advancement.
        for _ in range(3):
            batch_chronic_effect_tick()

        instance.refresh_from_db()
        self.assertEqual(
            instance.current_stage,
            stage1,
            "batch_chronic_effect_tick must not advance Bleeding-Out stages",
        )
