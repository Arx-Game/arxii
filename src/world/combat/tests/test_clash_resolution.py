"""Tests for aggregate_clash_round and check_clash_threshold."""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.combat.clash import (
    aggregate_clash_round,
    check_clash_threshold,
)
from world.combat.constants import ClashActionSlot, ClashResolution, LockPcRole
from world.combat.factories import (
    BreakClashFactory,
    ClashConfigFactory,
    ClashFactory,
    LockClashFactory,
    WardClashFactory,
)
from world.combat.models import ClashContribution, ClashRound
from world.combat.types import ClashContributionResult
from world.magic.constants import (
    LedgerOp,
    PowerStage,
)
from world.magic.factories import (
    TechniqueFactory,
)
from world.magic.types.power_ledger import PowerLedger, PowerLedgerEntry
from world.scenes.constants import InteractionMode
from world.scenes.factories import InteractionFactory
from world.traits.factories import CheckOutcomeFactory


class AggregateClashRoundTests(TestCase):
    """Unit tests for aggregate_clash_round — one test per flavor branch and audit invariant."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.check_outcome = CheckOutcomeFactory(name="aggr_success", success_level=1)
        cls.technique = TechniqueFactory()
        cls.character_a = CharacterSheetFactory()
        cls.character_b = CharacterSheetFactory()

    def _make_contribution(
        self,
        *,
        character: object = None,
        progress_delta: int = 1,
        action_slot: str = ClashActionSlot.FOCUSED,
    ) -> ClashContributionResult:
        """Construct a ClashContributionResult directly (no magic pipeline needed)."""
        from unittest.mock import MagicMock

        return ClashContributionResult(
            character=character if character is not None else self.character_a,
            action_slot=action_slot,
            technique=self.technique,
            check_outcome=self.check_outcome,
            progress_delta=progress_delta,
            anima_committed=5,
            was_overburn=False,
            was_audere=False,
            soulfray_severity_accrued=0,
            technique_use_result=MagicMock(power_parts=()),
        )

    # -------------------------------------------------------------------------
    # Sign-convention tests (one per flavor / sub-case)
    # -------------------------------------------------------------------------

    def test_clash_meter_moves_by_the_pc_contributions(self) -> None:
        """CLASH: progress_after = clash.progress + pc_delta_sum; the NPC pushes nothing."""
        clash = ClashFactory(progress=10, pc_win_threshold=20)
        contributions = [self._make_contribution(progress_delta=5)]
        result = aggregate_clash_round(
            clash=clash,
            round_number=1,
            pc_contributions=contributions,
        )
        self.assertEqual(result.progress_after, 15)
        self.assertEqual(result.pc_delta_sum, 5)

    def test_lock_sustaining_pc_pushes_up(self) -> None:
        """LOCK/SUSTAINING: progress_after = clash.progress + pc_delta_sum."""
        clash = LockClashFactory(lock_pc_role=LockPcRole.SUSTAINING, progress=0)
        contributions = [self._make_contribution(progress_delta=4)]
        result = aggregate_clash_round(
            clash=clash,
            round_number=1,
            pc_contributions=contributions,
        )
        self.assertEqual(result.progress_after, 4)

    def test_lock_escaping_pc_pushes_up_like_a_hold(self) -> None:
        """LOCK/ESCAPING builds the meter up like a hold: progress_after = progress + delta."""
        clash = LockClashFactory(lock_pc_role=LockPcRole.ESCAPING, progress=2, pc_win_threshold=10)
        contributions = [self._make_contribution(progress_delta=4)]
        result = aggregate_clash_round(
            clash=clash,
            round_number=1,
            pc_contributions=contributions,
        )
        self.assertEqual(result.progress_after, 6)

    def test_ward_pc_strengthens(self) -> None:
        """WARD: progress_after = clash.progress + pc_delta_sum."""
        clash = WardClashFactory(progress=5, pc_win_threshold=10)
        contributions = [self._make_contribution(progress_delta=2)]
        result = aggregate_clash_round(
            clash=clash,
            round_number=1,
            pc_contributions=contributions,
        )
        self.assertEqual(result.progress_after, 7)

    def test_break_pc_pushes_up(self) -> None:
        """BREAK: progress_after = clash.progress + pc_delta_sum."""
        clash = BreakClashFactory(progress=0)
        contributions = [self._make_contribution(progress_delta=3)]
        result = aggregate_clash_round(
            clash=clash,
            round_number=1,
            pc_contributions=contributions,
        )
        self.assertEqual(result.progress_after, 3)

    # -------------------------------------------------------------------------
    # DB write and audit invariants
    # -------------------------------------------------------------------------

    def test_writes_clash_round_and_contributions(self) -> None:
        """2 PC contributions → 1 ClashRound row and 2 ClashContribution rows."""
        clash = ClashFactory(progress=0)
        contributions = [
            self._make_contribution(character=self.character_a, progress_delta=3),
            self._make_contribution(character=self.character_b, progress_delta=2),
        ]
        result = aggregate_clash_round(
            clash=clash,
            round_number=1,
            pc_contributions=contributions,
        )

        # One ClashRound row.
        self.assertIsNotNone(result.clash_round.pk)
        db_round = ClashRound.objects.get(pk=result.clash_round.pk)
        self.assertEqual(db_round.clash_id, clash.pk)
        self.assertEqual(db_round.round_number, 1)
        self.assertEqual(db_round.pc_progress_delta, 5)  # 3 + 2
        self.assertEqual(db_round.progress_after, 5)  # 0 + 5

        # Two ClashContribution rows.
        self.assertEqual(len(result.contributions), 2)
        db_count = ClashContribution.objects.filter(clash_round=result.clash_round).count()
        self.assertEqual(db_count, 2)

        # Spot-check the first contribution row.
        contrib = ClashContribution.objects.get(
            clash_round=result.clash_round,
            character=self.character_a,
        )
        self.assertEqual(contrib.progress_delta, 3)
        self.assertEqual(contrib.action_slot, ClashActionSlot.FOCUSED)
        self.assertEqual(contrib.anima_committed, 5)
        self.assertFalse(contrib.was_overburn)
        self.assertFalse(contrib.was_audere)
        self.assertEqual(contrib.soulfray_severity_accrued, 0)

    def test_clash_progress_persists(self) -> None:
        """After aggregation, clash.refresh_from_db() reflects the updated progress."""
        clash = ClashFactory(progress=0)
        contributions = [self._make_contribution(progress_delta=7)]
        aggregate_clash_round(
            clash=clash,
            round_number=1,
            pc_contributions=contributions,
        )
        clash.refresh_from_db()
        self.assertEqual(clash.progress, clash.pc_win_threshold)

    def test_empty_contributions_leave_the_meter(self) -> None:
        """Empty PC contributions leave the meter where it was: the NPC pushes nothing."""
        clash = ClashFactory(progress=10, pc_win_threshold=20)
        result = aggregate_clash_round(
            clash=clash,
            round_number=1,
            pc_contributions=[],
        )
        self.assertEqual(result.progress_after, 10)
        self.assertEqual(result.pc_delta_sum, 0)

        # One ClashRound row written.
        self.assertTrue(ClashRound.objects.filter(pk=result.clash_round.pk).exists())

        # Zero ClashContribution rows.
        db_count = ClashContribution.objects.filter(clash_round=result.clash_round).count()
        self.assertEqual(db_count, 0)
        self.assertEqual(len(result.contributions), 0)

    def test_interaction_fk_and_timestamp_set_on_contribution(self) -> None:
        """ClashContributionResult with clash_interaction → ClashContribution.interaction FK set."""
        from unittest.mock import MagicMock

        interaction = InteractionFactory(mode=InteractionMode.ACTION)
        contrib = ClashContributionResult(
            character=self.character_a,
            action_slot=ClashActionSlot.FOCUSED,
            technique=self.technique,
            check_outcome=self.check_outcome,
            progress_delta=2,
            anima_committed=3,
            was_overburn=False,
            was_audere=False,
            soulfray_severity_accrued=0,
            technique_use_result=MagicMock(power_parts=()),
            clash_interaction=interaction,
            power_ledger=None,
        )
        clash = ClashFactory(progress=0)
        result = aggregate_clash_round(
            clash=clash,
            round_number=1,
            pc_contributions=[contrib],
        )
        row = ClashContribution.objects.get(clash_round=result.clash_round)
        self.assertEqual(row.interaction_id, interaction.id)
        self.assertIsNotNone(row.interaction_timestamp)
        self.assertEqual(row.interaction_timestamp, interaction.timestamp)

    def test_power_ledger_persisted_when_interaction_present(self) -> None:
        """A non-None power_ledger with a clash_interaction → InteractionPowerLedgerEntry rows."""
        from unittest.mock import MagicMock

        from world.scenes.models import InteractionPowerLedgerEntry

        interaction = InteractionFactory(mode=InteractionMode.ACTION)
        ledger = PowerLedger(
            entries=(
                PowerLedgerEntry(
                    stage=PowerStage.BASE,
                    source_label="channeled intensity",
                    op=LedgerOp.SET,
                    amount=5,
                    running_total=5,
                ),
            ),
            total=5,
        )
        contrib = ClashContributionResult(
            character=self.character_a,
            action_slot=ClashActionSlot.FOCUSED,
            technique=self.technique,
            check_outcome=self.check_outcome,
            progress_delta=2,
            anima_committed=3,
            was_overburn=False,
            was_audere=False,
            soulfray_severity_accrued=0,
            technique_use_result=MagicMock(power_parts=()),
            clash_interaction=interaction,
            power_ledger=ledger,
        )
        clash = ClashFactory(progress=0)
        aggregate_clash_round(
            clash=clash,
            round_number=1,
            pc_contributions=[contrib],
        )
        self.assertTrue(
            InteractionPowerLedgerEntry.objects.filter(interaction=interaction).exists()
        )

    def test_none_interaction_contribution_aggregates_safely(self) -> None:
        """ClashContributionResult with clash_interaction=None: interaction stays NULL, no crash."""
        from unittest.mock import MagicMock

        contrib = ClashContributionResult(
            character=self.character_a,
            action_slot=ClashActionSlot.FOCUSED,
            technique=self.technique,
            check_outcome=self.check_outcome,
            progress_delta=1,
            anima_committed=0,
            was_overburn=False,
            was_audere=False,
            soulfray_severity_accrued=0,
            technique_use_result=MagicMock(power_parts=()),
            clash_interaction=None,
            power_ledger=None,
        )
        clash = ClashFactory(progress=0)
        result = aggregate_clash_round(
            clash=clash,
            round_number=1,
            pc_contributions=[contrib],
        )
        row = ClashContribution.objects.get(clash_round=result.clash_round)
        self.assertIsNone(row.interaction_id)
        self.assertIsNone(row.interaction_timestamp)


class CheckClashThresholdTests(TestCase):
    """Unit tests for check_clash_threshold — one test per flavor and per branch.

    Each test uses the clash factories with explicit progress/threshold overrides
    and a ClashConfigFactory with explicit decisive_overshoot where needed.
    """

    # -------------------------------------------------------------------------
    # CLASH flavor (8 tests)
    # -------------------------------------------------------------------------

    def test_clash_pc_decisive(self) -> None:
        """CLASH: progress=12, pc_win_threshold=10, decisive_overshoot=2 → PC_DECISIVE.

        Overshoot = 12 - 10 = 2. 2 >= 2 → DECISIVE.
        """
        config = ClashConfigFactory(decisive_overshoot=2, max_round_cap=12)
        clash = ClashFactory(progress=12, pc_win_threshold=10, npc_win_threshold=10)
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertEqual(result, ClashResolution.PC_DECISIVE)

    def test_clash_pc_marginal(self) -> None:
        """CLASH: progress=10, pc_win_threshold=10, decisive_overshoot=3 → PC_MARGINAL.

        Overshoot = 10 - 10 = 0. 0 < 3 → MARGINAL.
        """
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        clash = ClashFactory(progress=10, pc_win_threshold=10, npc_win_threshold=10)
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertEqual(result, ClashResolution.PC_MARGINAL)

    def test_clash_npc_decisive(self) -> None:
        """CLASH: progress=-12, npc_win_threshold=10, decisive_overshoot=2 → NPC_DECISIVE.

        NPC threshold boundary = -10. Overshoot = -10 - (-12) = 2. 2 >= 2 → DECISIVE.
        """
        config = ClashConfigFactory(decisive_overshoot=2, max_round_cap=12)
        clash = ClashFactory(progress=-12, pc_win_threshold=10, npc_win_threshold=10)
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertEqual(result, ClashResolution.NPC_DECISIVE)

    def test_clash_npc_marginal(self) -> None:
        """CLASH: progress=-10, npc_win_threshold=10, decisive_overshoot=3 → NPC_MARGINAL.

        NPC threshold boundary = -10. Overshoot = -10 - (-10) = 0. 0 < 3 → MARGINAL.
        """
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        clash = ClashFactory(progress=-10, pc_win_threshold=10, npc_win_threshold=10)
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertEqual(result, ClashResolution.NPC_MARGINAL)

    def test_clash_mutual_on_round_cap(self) -> None:
        """CLASH: progress=0, round_number > max_round_cap → MUTUAL."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        clash = ClashFactory(progress=0, pc_win_threshold=10, npc_win_threshold=10)
        result = check_clash_threshold(clash=clash, round_number=13, config=config)
        self.assertEqual(result, ClashResolution.MUTUAL)

    def test_clash_ongoing(self) -> None:
        """CLASH: progress within thresholds, round below cap → None (ongoing)."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        clash = ClashFactory(progress=5, pc_win_threshold=10, npc_win_threshold=10)
        result = check_clash_threshold(clash=clash, round_number=6, config=config)
        self.assertIsNone(result)

    def test_clash_mutual_exactly_on_cap_is_ongoing(self) -> None:
        """CLASH: round_number == max_round_cap (not yet exceeded) → None (ongoing)."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        clash = ClashFactory(progress=0, pc_win_threshold=10, npc_win_threshold=10)
        result = check_clash_threshold(clash=clash, round_number=12, config=config)
        self.assertIsNone(result)

    def test_clash_decisive_overshoot_zero_is_always_decisive(self) -> None:
        """CLASH: decisive_overshoot=0 means every crossing is DECISIVE (corner case)."""
        config = ClashConfigFactory(decisive_overshoot=0, max_round_cap=12)
        clash = ClashFactory(progress=10, pc_win_threshold=10, npc_win_threshold=10)
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertEqual(result, ClashResolution.PC_DECISIVE)

    # -------------------------------------------------------------------------
    # LOCK flavor (6 tests)
    # -------------------------------------------------------------------------

    def test_lock_sustaining_pc_decisive(self) -> None:
        """LOCK/SUSTAINING: progress >= threshold + decisive_overshoot → PC_DECISIVE."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        # progress=13, threshold=10 → overshoot=3 >= 3 → DECISIVE
        clash = LockClashFactory(
            lock_pc_role=LockPcRole.SUSTAINING, progress=13, pc_win_threshold=10
        )
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertEqual(result, ClashResolution.PC_DECISIVE)

    def test_lock_sustaining_pc_marginal(self) -> None:
        """LOCK/SUSTAINING: progress == threshold → PC_MARGINAL (overshoot=0 < decisive)."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        clash = LockClashFactory(
            lock_pc_role=LockPcRole.SUSTAINING, progress=10, pc_win_threshold=10
        )
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertEqual(result, ClashResolution.PC_MARGINAL)

    def test_lock_sustaining_npc_wins_decisive(self) -> None:
        """LOCK/SUSTAINING: progress <= 0 with overshoot >= decisive_overshoot → NPC_DECISIVE."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        # progress=-3 → overshoot = -(-3) = 3 >= 3 → NPC_DECISIVE
        clash = LockClashFactory(
            lock_pc_role=LockPcRole.SUSTAINING, progress=-3, pc_win_threshold=10
        )
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertEqual(result, ClashResolution.NPC_DECISIVE)

    def test_lock_sustaining_npc_wins_marginal(self) -> None:
        """LOCK/SUSTAINING: progress == 0 → NPC_MARGINAL (overshoot=0 < decisive)."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        clash = LockClashFactory(
            lock_pc_role=LockPcRole.SUSTAINING, progress=0, pc_win_threshold=10
        )
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertEqual(result, ClashResolution.NPC_MARGINAL)

    def test_lock_escaping_reads_like_a_hold(self) -> None:
        """LOCK/ESCAPING reads the same meter as a hold: the threshold frees the PC, 0 loses."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        for progress, expected in (
            (13, ClashResolution.PC_DECISIVE),
            (10, ClashResolution.PC_MARGINAL),
            (0, ClashResolution.NPC_MARGINAL),
            (-3, ClashResolution.NPC_DECISIVE),
        ):
            clash = LockClashFactory(
                lock_pc_role=LockPcRole.ESCAPING, progress=progress, pc_win_threshold=10
            )
            result = check_clash_threshold(clash=clash, round_number=1, config=config)
            self.assertEqual(result, expected, f"progress {progress}")

    def test_lock_ongoing(self) -> None:
        """LOCK (either role): progress within bounds → None (ongoing)."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        # progress=5, threshold=10: not at 0 or threshold yet
        clash = LockClashFactory(
            lock_pc_role=LockPcRole.SUSTAINING, progress=5, pc_win_threshold=10
        )
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertIsNone(result)

    # -------------------------------------------------------------------------
    # WARD flavor (5 tests)
    # -------------------------------------------------------------------------

    def test_ward_collapsed_early(self) -> None:
        """WARD: progress <= 0 before ward_ends_on_round → NPC_DECISIVE (ward collapsed)."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        # ward_ends_on_round=5, round_number=3 < 5, progress=0 → collapsed early
        clash = WardClashFactory(progress=0, pc_win_threshold=10, ward_ends_on_round=5)
        result = check_clash_threshold(clash=clash, round_number=3, config=config)
        self.assertEqual(result, ClashResolution.NPC_DECISIVE)

    def test_ward_endured_cleanly(self) -> None:
        """WARD: progress >= pc_win_threshold at fire time → PC_DECISIVE (endured cleanly)."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        # ward_ends_on_round=5, round_number=6 > 5, progress=10 >= threshold=10
        clash = WardClashFactory(progress=10, pc_win_threshold=10, ward_ends_on_round=5)
        result = check_clash_threshold(clash=clash, round_number=6, config=config)
        self.assertEqual(result, ClashResolution.PC_DECISIVE)

    def test_ward_barely_held(self) -> None:
        """WARD: progress between half-threshold and threshold at fire time → PC_MARGINAL.

        pc_win_threshold=10, half=5. progress=6 is >= 5 and < 10 → PC_MARGINAL.
        """
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        clash = WardClashFactory(progress=6, pc_win_threshold=10, ward_ends_on_round=5)
        result = check_clash_threshold(clash=clash, round_number=6, config=config)
        self.assertEqual(result, ClashResolution.PC_MARGINAL)

    def test_ward_partial_collapse(self) -> None:
        """WARD: progress between 0 and half-threshold at fire time → NPC_MARGINAL.

        pc_win_threshold=10, half=5. progress=4 is < 5 (and > 0) → NPC_MARGINAL.
        """
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        clash = WardClashFactory(progress=4, pc_win_threshold=10, ward_ends_on_round=5)
        result = check_clash_threshold(clash=clash, round_number=6, config=config)
        self.assertEqual(result, ClashResolution.NPC_MARGINAL)

    def test_ward_ongoing(self) -> None:
        """WARD: round_number <= ward_ends_on_round, progress > 0 → None (still enduring)."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        # round_number=5 is not > 5, progress=7 > 0 → ongoing
        clash = WardClashFactory(progress=7, pc_win_threshold=10, ward_ends_on_round=5)
        result = check_clash_threshold(clash=clash, round_number=5, config=config)
        self.assertIsNone(result)

    # -------------------------------------------------------------------------
    # BREAK flavor (3 tests)
    # -------------------------------------------------------------------------

    def test_break_decisive(self) -> None:
        """BREAK: progress >= threshold + decisive_overshoot → PC_DECISIVE."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        # progress=13, threshold=10 → overshoot=3 >= 3 → DECISIVE
        clash = BreakClashFactory(progress=13, pc_win_threshold=10)
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertEqual(result, ClashResolution.PC_DECISIVE)

    def test_break_marginal(self) -> None:
        """BREAK: progress == threshold → PC_MARGINAL (overshoot=0 < decisive_overshoot)."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        clash = BreakClashFactory(progress=10, pc_win_threshold=10)
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertEqual(result, ClashResolution.PC_MARGINAL)

    def test_break_ongoing(self) -> None:
        """BREAK: progress below threshold → None (ongoing)."""
        config = ClashConfigFactory(decisive_overshoot=3, max_round_cap=12)
        clash = BreakClashFactory(progress=7, pc_win_threshold=10)
        result = check_clash_threshold(clash=clash, round_number=1, config=config)
        self.assertIsNone(result)
