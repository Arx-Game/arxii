"""The canonical perception-check seam (#2997, ratified amendment).

``resolve_perception_check`` is the ONE perception check every
perceive-the-real mechanic resolves through — noticing an illusion is off,
sensing a dreamside presence, spotting the concealed. AD&D-style: a single
roll, on the PERCEPTION primary stat, through the standard ``perform_check``
pipeline. No elaborate override framework beyond it — mirrors
``resolve_security_check`` (this package's ``security_services.py``), the
existing thin kind-to-CheckType wrapper this one is modeled on.

**ADR-0033 boundary (preserved, not renegotiated here):** a passed check may
reveal that something is amiss — a tell, a wrongness — never WHO is behind
a mask. Identification stays clue-driven (PERSONA_LINK), never an automatic
roll. The pierce *contest* in ``world.forms.services.identification`` is a
separate substrate (TehomCD's) — when it wires up, it should call this seam
for its "something's off" half, never fold identity resolution into it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.checks.gm_words import gm_word_difficulty
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.services import perform_check_with_modifiers
from world.scenes.action_constants import DifficultyChoice

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.types import CheckResult
    from world.scenes.models import Scene
    from world.skills.models import Specialization


def perception_check_type() -> CheckType | None:
    """The active "Perception" CheckType, or None where it has not been set up.

    Read from the cached table, so a repeat look costs no query (#5403).
    """
    from world.checks.models import CheckType  # noqa: PLC0415

    return next(
        (
            check
            for check in CheckType.objects.cached_all()
            if check.name == PERCEPTION_CHECK_TYPE_NAME and check.is_active
        ),
        None,
    )


def resolve_perception_check(  # noqa: PLR0913 - keyword-only options of the one seam
    observer_sheet: CharacterSheet,
    *,
    level: int,
    word: str = DifficultyChoice.NORMAL,
    specialization: Specialization | None = None,
    scene: Scene | None = None,
    ease: int = 0,
    silent: bool = False,
    check_type: CheckType | None = None,
) -> CheckResult:
    """Resolve the canonical perception check for ``observer_sheet``.

    The single AD&D-style perception check (#2997 ratified amendment): every
    perception-gated mechanic (noticing an illusion is off, sensing a
    dreamside presence, spotting the concealed) calls THIS seam rather than
    minting its own roll. Rolls the seeded, stat-only "Perception" CheckType
    (PERCEPTION primary stat) through ``perform_check_with_modifiers``, so a perception
    bonus the observer has (a sight, a condition) counts, at the points ``word`` asks at
    ``level`` (``gm_word_difficulty``, #5405), with ``specialization`` unchanged.

    **ADR-0033 boundary:** a passed check may reveal that something is amiss —
    a tell, a wrongness — never identity. Identification stays clue-driven
    (PERSONA_LINK), never an automatic roll.

    Args:
        observer_sheet: The perceiving character's CharacterSheet.
        level: The level the check is measured at: that of the thing noticed, else the
            scene's. Never the observer's own.
        word: The ``DifficultyChoice`` word asked at that level.
        specialization: Optional owned specialization to fold into the roll
            (e.g. a Perception specialization in "spotting the uncanny").
        scene: The scene whose surroundings may modify the roll.
        ease: Points taken off the difficulty (an eye for disguises, #5337).
        silent: Record no Legend and spend no once-only bonus (#5403).
        check_type: The "Perception" CheckType, from a caller that has already read it.

    Returns:
        CheckResult from ``perform_check_with_modifiers``.

    Raises:
        ValueError: If the "Perception" CheckType is not seeded/active.
    """
    check_type = check_type or perception_check_type()
    if check_type is None:
        msg = (
            f"Perception CheckType '{PERCEPTION_CHECK_TYPE_NAME}' is not seeded or "
            "not active. Run the 'investigation' seed cluster."
        )
        raise ValueError(msg)
    return perform_check_with_modifiers(
        observer_sheet.character,
        check_type,
        target_difficulty=gm_word_difficulty(word, level) - ease,
        specialization=specialization,
        scene=scene,
        silent=silent,
    )
