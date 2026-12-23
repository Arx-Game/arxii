"""Dream Peril collapse resolver (#2290).

When a dreamer's mental fatigue collapses while dreamside, this module
resolves the outcome through the Dream Peril consequence pool.

Unlike ``_resolve_peril_via_pool`` (which requires a staged ConditionInstance
with ``resist_check_type``/``resist_difficulty_level``), this resolver calls
``select_consequence`` directly using the ``DreamPerilConfig`` singleton for
the check type and difficulty.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet


@dataclass(frozen=True)
class DreamPerilResult:
    """Result of a Dream Peril collapse resolution.

    ``died`` is whether the dreamer is dead when the resolution ends. The worst result is a
    lethal hit (#5664), so it is usually False with the dreamer dying. ``collapsed`` is True
    when that hit left the dreamer dead, dying or unconscious.
    """

    died: bool
    outcome_label: str
    message: str
    collapsed: bool = False


def _with_line(line: str, message: str) -> str:
    """``message`` after the roll's line, when the roll has one."""
    return f"{line}\n{message}" if line else message


def _after_the_hit(character_sheet: CharacterSheet) -> tuple[str, bool]:
    """What the dreamer reads after the lethal hit, and whether it collapsed them."""
    from world.vitals.constants import DERIVED_STATUS_DEAD, DERIVED_STATUS_DYING  # noqa: PLC0415
    from world.vitals.services import (  # noqa: PLC0415
        derive_status_for_a_page,
        unconscious_instance,
    )

    # The page read: a sleeper who is also knocked out can be past the check ladder's top
    # row, which must not stop the dream from answering.
    status = derive_status_for_a_page(character_sheet, source="dream peril")
    if status == DERIVED_STATUS_DEAD:
        return "Your body fails. The dream takes you forever.", True
    if status == DERIVED_STATUS_DYING:
        return "The dream wounds your body. You are dying.", True
    if unconscious_instance(character_sheet) is not None:
        return "The dream wounds your body. You are unconscious.", True
    return "The dream wounds your body. You wake.", False


def get_dream_peril_config():
    """Lazy-create and return the DreamPerilConfig singleton (pk=1)."""
    from world.dreams.models import DreamPerilConfig  # noqa: PLC0415

    config, _ = DreamPerilConfig.objects.get_or_create(pk=1)
    return config


def resolve_dream_peril_collapse(
    character_sheet: CharacterSheet,
    *,
    source_character=None,
) -> DreamPerilResult:
    """Resolve a dream-side mental fatigue collapse through the Dream Peril pool.

    Args:
        character_sheet: The collapsing dreamer's sheet.
        source_character: The ObjectDB that caused the collapse (PC attacker
            or None for environmental). A PC source cannot kill a PvP-protected
            victim (ADR-0023); it can kill a story NPC (ADR-4418).

    Returns:
        DreamPerilResult with died flag, outcome label, and message.
    """
    from actions.models import ConsequencePool  # noqa: PLC0415
    from world.checks.consequence_resolution import (  # noqa: PLC0415
        apply_resolution,
        resolve_pool_consequences,
        select_consequence,
    )
    from world.checks.services import difficulty_points  # noqa: PLC0415
    from world.checks.text import result_text  # noqa: PLC0415
    from world.checks.types import ResolutionContext  # noqa: PLC0415
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )
    from world.scenes.level_services import level_for_character_scene  # noqa: PLC0415
    from world.vitals.constants import POOL_DREAM_PERIL  # noqa: PLC0415
    from world.vitals.peril_resolution import death_is_permitted  # noqa: PLC0415
    from world.vitals.services import is_dead  # noqa: PLC0415

    # Get the Dream Peril pool
    pool = ConsequencePool.objects.filter(name=POOL_DREAM_PERIL).first()
    if pool is None:
        # Pool not seeded — fall back to a no-op recovery
        return DreamPerilResult(
            died=False,
            outcome_label="wake_shaken",
            message="You wake, shaken but unharmed.",
        )

    authored = resolve_pool_consequences(pool)
    candidates = authored

    # PvP death gate (ADR-0023, ADR-4418): exclude death for a PC source against a
    # PvP-protected victim; a PC source against a story NPC may kill
    if not death_is_permitted(
        victim_sheet=character_sheet,
        source_character=source_character,
    ):
        candidates = [c for c in candidates if not c.character_loss]

    config = get_dream_peril_config()
    character = character_sheet.character

    # Roll the Dream Peril resist check (stability-based, configured on DreamPerilConfig)
    if config.resist_check_type is None:
        # No check configured — return a safe default (wake shaken)
        return DreamPerilResult(
            died=False,
            outcome_label="wake_shaken",
            message="You wake with a gasp, heart pounding. The dream releases you.",
        )

    # Peril is an attack: a character who caused it sets the level, else the dreamer's scene does.
    base_level = (
        get_character_path_level(source_character)
        if source_character is not None
        else level_for_character_scene(character)
    )
    level = base_level + config.resist_difficulty_level
    pending = select_consequence(
        character,
        config.resist_check_type,
        difficulty_points(level),
        candidates,
        extra_traits=activity_skill_terms(MagicActivity.DREAM_PERIL),
        harm_pool=authored,
    )

    apply_resolution(
        pending,
        ResolutionContext(character=character, source_character=source_character, hit_level=level),
    )

    # The dreamer is alone in the dream: the wheel is theirs alone, and the roll's line comes
    # back to them in this message, since no row holds it.
    line = (
        result_text(pending.check_result, who="You")
        if pending.check_result.outcome is not None
        else ""
    )
    selected = pending.selected_consequence
    if selected is not None and selected.character_loss:
        told, collapsed = _after_the_hit(character_sheet)
        return DreamPerilResult(
            died=is_dead(character_sheet),
            outcome_label=selected.label,
            message=_with_line(line, told),
            collapsed=collapsed,
        )

    label = selected.label if selected is not None else "wake_shaken"
    messages = {
        "wake_shaken": "You wake with a gasp, heart pounding. The dream releases you.",
        "nightmares": "Dark dreams cling to you even as you wake, poisoning your mind.",
        "madness": "Something breaks inside your mind. The world will never look the same.",
    }
    return DreamPerilResult(
        died=False,
        outcome_label=label,
        message=_with_line(line, messages.get(label, "You survive the dream.")),
    )
