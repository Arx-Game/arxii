"""Upgrading an action into a combo and reverting it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.combat.models import CombatEncounter, CombatRoundAction, ComboDefinition
from world.combat.services.combos.combo_detection import (
    _available_combo_for_action,
    _combo_composition_is_eligible,
    _set_up_combo_for_action,
    detect_available_combos,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from world.combat.models import CombatParticipant


def _revalidate_combo_upgrades(
    encounter: CombatEncounter,
    round_number: int,
    actions: dict[int, CombatRoundAction],
) -> None:
    """Clear upgrades whose complete composition is no longer valid.

    This is deliberately done after all declarations and late auto-declarations
    are loaded, rather than trusting the declaration-time upgrade.  Changed
    targets, removed contributors, and lost agency therefore cannot grant a
    combo rider at resolution.
    """
    available = {item.combo.pk: item for item in detect_available_combos(encounter, round_number)}
    for action in actions.values():
        combo_id = action.combo_upgrade_id
        if combo_id is None:
            continue
        candidate = available.get(combo_id)
        valid = False
        if candidate is not None:
            valid = any(match.action.pk == action.pk for match in candidate.slot_matches)
            if valid:
                valid = _combo_composition_is_eligible(candidate)
        if not valid:
            # A set-up for a finisher is not a complete composition (#5424).
            valid = _set_up_combo_for_action(action, action.combo_upgrade)
        if not valid:
            action.combo_upgrade = None
            action.save(update_fields=["combo_upgrade_id"])


def drop_combos_without(fallen: CombatParticipant, actions: Iterable[CombatRoundAction]) -> None:
    """Take back the combos that ``fallen``, stopped before their turn, had a part in (#5770).

    ``actions`` are those of the fighters still to act. The fallen one's part never happened,
    so none of them earns the rider for it.
    """
    upgraded = [action for action in actions if action.combo_upgrade_id is not None]
    if not upgraded:
        return
    broken = {
        available.combo.pk
        for available in detect_available_combos(fallen.encounter, fallen.encounter.round_number)
        if any(match.participant.pk == fallen.pk for match in available.slot_matches)
    }
    for action in upgraded:
        if action.combo_upgrade_id in broken:
            action.combo_upgrade = None
            action.save(update_fields=["combo_upgrade_id"])


def upgrade_action_to_combo(
    action: CombatRoundAction,
    combo: ComboDefinition,
) -> None:
    """Mark a currently eligible PC action as upgraded to a combo.

    The scanner is the authoritative source for slot matching.  Callers get a
    ``ValueError`` instead of being able to persist an arbitrary combo FK. A finisher that
    cannot fire yet accepts any action that fills one of its slots as a set-up (#5424).

    Args:
        action: The CombatRoundAction to upgrade.
        combo: The ComboDefinition being activated.

    Raises:
        ValueError: If the current team declarations do not complete *combo*.
    """
    if _available_combo_for_action(action, combo) is None and not _set_up_combo_for_action(
        action, combo
    ):
        msg = "Combo is not available for this declared action."
        raise ValueError(msg)
    action.combo_upgrade = combo
    action.save(update_fields=["combo_upgrade_id"])


def revert_combo_upgrade(action: CombatRoundAction) -> None:
    """Remove a combo upgrade from a round action, reverting to normal.

    Args:
        action: The CombatRoundAction to revert.
    """
    action.combo_upgrade = None
    action.save(update_fields=["combo_upgrade_id"])
