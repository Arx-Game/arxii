"""Tests for world.magic.narration — shared power-ledger narration helpers.

Covers:
- power_outcome_clause: pure unit tests over constructed PowerLedgers.
- render_cast_outcome_narration: deterministic one-line scene-cast narration.
"""

from django.test import SimpleTestCase

from world.magic.constants import PowerStage
from world.magic.narration import power_outcome_clause, render_cast_outcome_narration
from world.magic.types.power_ledger import PowerLedger, PowerLedgerBuilder

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _base_ledger(power: int = 100) -> PowerLedger:
    """Plain base-only ledger — no environment stage."""
    return PowerLedgerBuilder(base=power).build()


def _environment_ledger() -> PowerLedger:
    """Environment amplification: ENVIRONMENT ADD positive."""
    return (
        PowerLedgerBuilder(base=100)
        .add(PowerStage.ENVIRONMENT, "resonance environment", 30)
        .build()
    )


# ---------------------------------------------------------------------------
# power_outcome_clause unit tests
# ---------------------------------------------------------------------------


class PowerOutcomeClauseTest(SimpleTestCase):
    def test_none_ledger_returns_empty(self) -> None:
        assert power_outcome_clause(None) == ""

    def test_base_only_ledger_returns_empty(self) -> None:
        """A ledger with only a BASE stage produces no dramatic clause."""
        assert power_outcome_clause(_base_ledger()) == ""

    def test_environment_add_returns_resonance_clause(self) -> None:
        clause = power_outcome_clause(_environment_ledger())
        assert "resonance" in clause or "place" in clause

    def test_environment_negative_add_not_surfaced(self) -> None:
        """A negative ENVIRONMENT ADD (hostile environment) produces no clause."""
        ledger = (
            PowerLedgerBuilder(base=100)
            .add(PowerStage.ENVIRONMENT, "resonance environment", -20)
            .build()
        )
        assert power_outcome_clause(ledger) == ""


# ---------------------------------------------------------------------------
# render_cast_outcome_narration unit tests
# ---------------------------------------------------------------------------


class RenderCastOutcomeNarrationTest(SimpleTestCase):
    def test_self_no_target_no_ledger(self) -> None:
        """Self/no-target cast with no ledger: plain outcome sentence."""
        result = render_cast_outcome_narration(
            actor_label="Kira",
            technique_name="Inner Light",
            target_label=None,
            outcome_label="Decisive Success",
            success_level=2,
            power_ledger=None,
        )
        assert result == "Kira casts Inner Light: Decisive Success."

    def test_targeted_with_bounce_ledger(self) -> None:
        """Targeted cast with an environment ledger appends the place's resonance clause."""
        ledger = _environment_ledger()
        result = render_cast_outcome_narration(
            actor_label="Kira",
            technique_name="Frost Bolt",
            target_label="Davos",
            outcome_label="Failure",
            success_level=0,
            power_ledger=ledger,
        )
        assert result == (
            "Kira casts Frost Bolt at Davos: Failure — the place's resonance swells the working."
        )

    def test_targeted_no_ledger(self) -> None:
        """Targeted cast with no ledger: plain outcome sentence with target."""
        result = render_cast_outcome_narration(
            actor_label="Kira",
            technique_name="Frost Bolt",
            target_label="Davos",
            outcome_label="Success",
            success_level=1,
            power_ledger=None,
        )
        assert result == "Kira casts Frost Bolt at Davos: Success."
