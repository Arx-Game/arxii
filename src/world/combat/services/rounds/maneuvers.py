"""Standalone maneuver resolver table."""

from __future__ import annotations

from collections.abc import Callable

from world.combat.constants import CombatManeuver
from world.combat.models import CombatParticipant, CombatRoundAction
from world.combat.services.declarations.await_opening import _resolve_await_opening
from world.combat.services.declarations.demoralize import _resolve_demoralize
from world.combat.services.declarations.flee import _resolve_flee
from world.combat.services.declarations.joust import _resolve_joust
from world.combat.services.declarations.parley import _resolve_parley
from world.combat.services.declarations.strike import _resolve_strike
from world.combat.services.declarations.taunt import _resolve_taunt
from world.combat.services.declarations.use_item import _resolve_use_item
from world.combat.types import ActionOutcome

#: Maneuvers that resolve wholly on their own, short-circuiting the technique
#: pipeline in :func:`_resolve_pc_action`. COVER is deliberately absent — it
#: falls through to the passives-only return, since its effect is the
#: Cover escape bonus it contributes to the sheltered ally's flee check. A Rally
#: is absent too: it takes only the social action (``rally_survives``). The declaration of
#: every maneuver listed here clears ``rally_target`` (#3771); a new entry must do the same.
_STANDALONE_MANEUVER_RESOLVERS: dict[
    str, Callable[[CombatParticipant, CombatRoundAction], ActionOutcome]
] = {
    CombatManeuver.FLEE: _resolve_flee,
    # Social/mental combat verbs (#2015): resolve as checks at round-tick.
    CombatManeuver.DEMORALIZE: _resolve_demoralize,
    CombatManeuver.TAUNT: _resolve_taunt,
    CombatManeuver.PARLEY: _resolve_parley,
    # On-use items as a combat maneuver (#2023): dispatches the existing
    # UseItemAction as a primary maneuver (mutually exclusive with the focused
    # technique, like FLEE/COVER). Using an item costs the round's focused action.
    CombatManeuver.USE_ITEM: _resolve_use_item,
    # JOUST (#1843): a bilateral opposed pass between two mounted, lance-armed
    # duelists — resolved directly against the loser's mirror CombatOpponent,
    # not through the normal per-target technique pipeline (there is no single
    # "attacker vs one opponent" shape here).
    CombatManeuver.JOUST: _resolve_joust,
    # The waiting strike (#4608) fires from fire_waiting_strikes when an enemy
    # arrives in reach or attacks; its own slot is a no-op.
    CombatManeuver.AWAIT_OPENING: _resolve_await_opening,
    # The basic Strike (#4858): a hit roll and a damage roll with a chosen weapon or bare
    # hands, no technique. Its attack still draws waiting strikes (_pc_attack_defenders).
    CombatManeuver.STRIKE: _resolve_strike,
}
