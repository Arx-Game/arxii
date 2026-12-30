"""Tests for PaceMode.READY early resolution (#2120).

Two duelists who have both declared and readied should resolve immediately in
PaceMode.READY, rather than waiting out a TIMED-mode timer built for
unattended play. ``maybe_resolve_on_ready`` compares the ACTIVE participant
count against this round's ``is_ready=True`` CombatRoundAction count.

Declarations here are passives-only (no maneuver, no focused action) so the
resolution pass is a no-op per participant — the tests stay focused on the
ready-count comparison without needing FleeConfig or a seeded check pipeline.
"""

from __future__ import annotations

from django.test import TestCase, tag

from world.combat.constants import PaceMode
from world.combat.models import CombatRoundAction
from world.combat.services import (
    maybe_resolve_on_ready,
    toggle_action_ready,
    update_encounter_settings,
)
from world.combat.test_helpers import make_fight
from world.scenes.constants import RoundStatus


def _declare_passive(participant, *, ready: bool = True) -> CombatRoundAction:
    """A passives-only declaration — resolves as a no-op at round resolution."""
    return CombatRoundAction.objects.create(
        participant=participant,
        round_number=participant.encounter.round_number,
        is_ready=ready,
    )


class MaybeResolveOnReadyTests(TestCase):
    def test_both_ready_resolves_the_round(self) -> None:
        """Two ACTIVE participants, both is_ready=True -> resolve_round fires."""
        fight = make_fight(pcs=2, pace_mode=PaceMode.READY)
        encounter = fight.encounter
        first, second = fight.participants
        _declare_passive(first)
        _declare_passive(second)

        result = maybe_resolve_on_ready(encounter)

        assert result is not None
        encounter.refresh_from_db()
        assert encounter.status != RoundStatus.DECLARING

    def test_lone_ready_does_not_resolve(self) -> None:
        """One of two ACTIVE participants ready -> no resolution."""
        fight = make_fight(pcs=2, pace_mode=PaceMode.READY)
        encounter = fight.encounter
        first, _never_ready = fight.participants  # the second never declares/readies
        _declare_passive(first)

        result = maybe_resolve_on_ready(encounter)

        assert result is None
        encounter.refresh_from_db()
        assert encounter.status == RoundStatus.DECLARING

    def test_un_readying_never_triggers_resolution(self) -> None:
        """Toggling a participant back to not-ready must never itself resolve the round."""
        fight = make_fight(pcs=2, pace_mode=PaceMode.READY)
        encounter = fight.encounter
        first, second = fight.participants
        action_first = _declare_passive(first)
        _declare_passive(second)
        toggle_action_ready(action_first)  # flips first back to is_ready=False

        result = maybe_resolve_on_ready(encounter)

        assert result is None
        encounter.refresh_from_db()
        assert encounter.status == RoundStatus.DECLARING

    def test_timed_mode_is_a_noop(self) -> None:
        """PaceMode.TIMED encounters never early-resolve here — the game-clock sweep owns them."""
        fight = make_fight(pcs=2, pace_mode=PaceMode.TIMED)
        encounter = fight.encounter
        first, second = fight.participants
        _declare_passive(first)
        _declare_passive(second)

        result = maybe_resolve_on_ready(encounter)

        assert result is None
        encounter.refresh_from_db()
        assert encounter.status == RoundStatus.DECLARING

    def test_manual_mode_is_a_noop(self) -> None:
        fight = make_fight(pcs=2, pace_mode=PaceMode.MANUAL)
        encounter = fight.encounter
        first, second = fight.participants
        _declare_passive(first)
        _declare_passive(second)

        result = maybe_resolve_on_ready(encounter)

        assert result is None
        encounter.refresh_from_db()
        assert encounter.status == RoundStatus.DECLARING

    def test_no_active_participants_is_a_noop(self) -> None:
        encounter = make_fight(pcs=0, pace_mode=PaceMode.READY).encounter

        result = maybe_resolve_on_ready(encounter)

        assert result is None

    def test_not_declaring_is_a_noop(self) -> None:
        encounter = make_fight(
            pcs=0, pace_mode=PaceMode.READY, status=RoundStatus.BETWEEN_ROUNDS
        ).encounter

        result = maybe_resolve_on_ready(encounter)

        assert result is None


class SwitchToReadyTests(TestCase):
    @tag("regression")
    def test_a_choice_made_on_the_timer_counts_as_ready(self) -> None:
        """Regression for #6134. Everybody had declared, the GM changed the pace from Timed to
        Ready, and the round waited for ready marks that no player could still give."""
        fight = make_fight(pcs=2, pace_mode=PaceMode.TIMED)
        for participant in fight.participants:
            _declare_passive(participant, ready=False)

        update_encounter_settings(fight.encounter, pace_mode=PaceMode.READY)

        fight.encounter.refresh_from_db()
        self.assertNotEqual(fight.encounter.status, RoundStatus.DECLARING)

    def test_whoever_has_not_chosen_is_still_waited_for(self) -> None:
        fight = make_fight(pcs=2, pace_mode=PaceMode.TIMED)
        _declare_passive(fight.participants[0], ready=False)

        update_encounter_settings(fight.encounter, pace_mode=PaceMode.READY)

        fight.encounter.refresh_from_db()
        self.assertEqual(fight.encounter.status, RoundStatus.DECLARING)
