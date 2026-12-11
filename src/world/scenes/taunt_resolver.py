"""The scene Taunt leaves Taunted on its target (#5328).

A taunt asked of a player character or resolved at once on an NPC rolls through the
scene request flow, which never reaches ``TauntAction.execute``. The resolver registered
here runs after that roll, on every path that resolves the request: a player character's
answer, and an NPC resolved at once. The fight's Taunt lays the same condition through
``world.combat.services.declarations.taunt.apply_taunted``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.scenes.action_resolvers import register_resolver

if TYPE_CHECKING:
    from world.scenes.action_models import SceneActionRequest
    from world.scenes.types import EnhancedSceneActionResult

TAUNT_ACTION_KEY = "taunt"


def _resolve_taunt(request: SceneActionRequest, result: EnhancedSceneActionResult) -> None:
    """After the roll, leave Taunted on the target at the taunter's success level.

    The level is read off the main check. When an NPC taunts a player character it is the
    mirrored level the request flow already worked out for the NPC's side, so one rule
    covers every pairing. A Failure or Partial Success leaves nothing.
    """
    from world.combat.services import apply_taunted  # noqa: PLC0415

    main = result.action_resolution.main_result
    if main is None or request.target_persona is None:
        return
    level = main.check_result.success_level
    if level < 1:
        return
    target_sheet = request.target_persona.character_sheet
    source_sheet = request.initiator_persona.character_sheet
    if target_sheet is None:
        return
    apply_taunted(
        target_sheet.character,
        source_character=None if source_sheet is None else source_sheet.character,
        severity=level,
    )


register_resolver(TAUNT_ACTION_KEY, _resolve_taunt)
