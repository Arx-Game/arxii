"""Combat-agnostic tempo seam for round/turn gating.

The unified action dispatch layer consults ``get_active_round_context`` to
determine whether a player's action should be declaration-gated (a round is
active) or can proceed immediately. Callers never import ``CombatEncounter``
directly — all combat specifics are hidden behind this resolver.

Usage::

    ctx = get_active_round_context(character_sheet)
    if ctx is not None:
        # A round is active; player must declare, not act immediately.
        if ctx.is_declaration_open:
            ctx.record_declaration(character_sheet, player_action, kwargs)
    else:
        # No active round — dispatch immediately.
        ...
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet


class RoundContext(ABC):
    """Abstract base for an active game round that gates player actions.

    Concrete subclasses wrap the relevant round/turn model (e.g.
    ``CombatEncounter``) and expose a narrow interface used by the unified
    dispatch layer. The interface deliberately contains no combat vocabulary
    so that non-combat tempo providers (scene turns, etc.) can implement it
    without friction.
    """

    @property
    @abstractmethod
    def round_id(self) -> tuple[int, int]:
        """Stable identifier for the active round.

        Returns a ``(context_id, round_number)`` tuple.  For combat this is
        ``(encounter.pk, encounter.round_number)``.  The tuple must be
        deterministic and comparable — callers use it to de-duplicate entries
        in the bridge table introduced by the next task.
        """
        ...

    @property
    @abstractmethod
    def is_declaration_open(self) -> bool:
        """True when players may still submit declarations for this round.

        For combat: ``True`` iff the encounter's status is ``DECLARING``.
        """
        ...

    @abstractmethod
    def record_declaration(
        self,
        character: CharacterSheet,
        # player_action: typed as PlayerAction once actions.types defines it (later task)
        player_action: Any,
        kwargs: dict[str, Any],
    ) -> None:
        """Record a player's declared action for this round.

        Raises ``NotImplementedError`` until the bridge model is added in
        the next task (P2T8).  Callers should guard with
        ``is_declaration_open`` before calling this.
        """
        ...

    @abstractmethod
    def is_repeat_blocked(
        self, actor: CharacterSheet, action_ref: Any, target_persona: Any
    ) -> bool:
        """True when *actor* may not act again until the round advances."""
        ...

    def record_immediate_action(  # noqa: B027
        self, actor: CharacterSheet, action_ref: Any, target_persona: Any
    ) -> None:
        """Record that *actor* acted immediately this round (pose-order ledger/quorum).

        Default no-op. Overridden by ``SceneRoundContext`` for POSE_ORDER rounds to
        write a ``SceneActionDeclaration(is_immediate=True)`` row and advance the
        round when quorum is met. Combat and other contexts leave this as a no-op.
        """

    def get_cover_for(self, target: CharacterSheet, damage_type: Any, amount: int = 0) -> float:
        """Return the tick-amount multiplier covering *target* against *damage_type* this round.

        ``amount`` is one tick of the hazard, which sets the level a shelter rolls against.

        ``1.0`` = no active Succor cover (default). ``0.5`` = partial (Succor softened but
        didn't stop the hazard). ``0.0`` = clean block. Grading happens entirely inside each
        concrete implementation — callers (``_apply_round_tick_damage``) only ever see a
        plain float, never a combat/scene-specific challenge-resolution type, so
        ``world.conditions``/``world.vitals`` never depend on combat- or scene-specific
        grading logic (#1744).

        Default no-op (mirrors ``record_immediate_action``'s precedent): a round family that
        doesn't implement Succor (e.g. ``BattleRoundContext``) simply grants no cover, exactly
        as if no Succor declaration existed — no cover is a safe, always-correct default.
        Overridden by ``CombatRoundContext`` and ``SceneRoundContext``.
        """
        return 1.0


def get_active_round_context(character: CharacterSheet) -> RoundContext | None:
    """Return the active ``RoundContext`` for *character*, or ``None``.

    A non-``None`` return means a round is currently in progress and player
    actions must be declaration-gated rather than dispatched immediately.

    Combat is checked first (§6 of the unified-player-action spec): a character
    in both a combat encounter and a scene round is gated by combat. If no
    active combat context exists, the scene-round provider is consulted. Future
    tempo providers would add a branch here without changing callers.

    All resolver imports happen at call-time to keep the top-level ``actions``
    package free of cross-app imports.

    Args:
        character: The ``CharacterSheet`` instance for the acting character.

    Returns:
        A ``RoundContext`` if the character is currently in an active
        (non-completed) round as an ACTIVE participant, else ``None``.
    """
    from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415

    combat_ctx = resolve_combat_round_context(character)
    if combat_ctx is not None:
        return combat_ctx

    from world.battles.round_context import resolve_battle_round_context  # noqa: PLC0415

    battle_ctx = resolve_battle_round_context(character)
    if battle_ctx is not None:
        return battle_ctx

    from world.scenes.round_context import resolve_scene_round_context  # noqa: PLC0415

    return resolve_scene_round_context(character)
