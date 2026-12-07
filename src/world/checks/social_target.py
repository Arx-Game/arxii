"""One difficulty function for a character acting socially on a character (#4145).

Every social check against a character resolves here: scene social actions, the combat
social verbs and standoffs. Terms: the defender's resist increment (Composure plus level;
never combined with level_opposition), a caller-supplied base (the affection band in scenes),
mindless resistance, drive easing in difficulty bands, the difficulty tiers the target's own
cards add (#5381, ``social_defense_tiers``), and actor-side contributions: the approach's sway
modifier counted once plus once per strength step of each hit drive, and relationship-gated
contributions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from world.checks.constants import ModifierSourceKind
from world.checks.services import compute_resist_increment
from world.checks.types import ModifierContribution
from world.fatigue.constants import EffortLevel
from world.mechanics.constants import (
    SOCIAL_DEFENSE_CATEGORY_NAME,
    SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME,
    SOCIAL_DEFENSE_TARGET_NAMES,
    SOCIAL_DEFENSE_TIER_TARGET_NAME,
    SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME,
)
from world.mechanics.services import get_modifier_total
from world.scenes.action_constants import DIFFICULTY_BAND_STEP

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.mechanics.models import ModifierTarget


@dataclass(frozen=True)
class DriveHit:
    """A drive of the target the actor's approach touches."""

    label: str  # property name, for display only
    strength: int  # DriveStrength value 1..3


@dataclass(frozen=True)
class SocialDifficulty:
    """Graded difficulty plus the actor-side contributions to pass as extra_contributions.

    ``difficulty`` can be below 0: an easy word at a low level is (#5405). A caller that
    wants a floor applies it (``floored``).
    """

    difficulty: int
    contributions: list[ModifierContribution] = field(default_factory=list)
    eased_bands: int = 0

    def floored(self) -> SocialDifficulty:
        """The same grade with the difficulty held at 0 or more."""
        return replace(self, difficulty=max(0, self.difficulty))


def social_defense_tiers(
    target_character: ObjectDB | None,
    actor_sheet: CharacterSheet | None,
    *,
    subtle: bool,
) -> int:
    """Difficulty tiers the TARGET's cards add to a social check made against them (#5381).

    The one reader of the ``social_defense`` levers, read from the target's sheet (a
    sheet shares its character object's key). Three terms add:

    - ``tier``: every social check against the holder (Painfully Naive -1, Cynical +1).
    - ``subtle_tier``: only when ``subtle`` (Oblivious +1).
    - ``trusted_tier``: only when the target holds a live thread anchored on their own
      relationship toward the actor (Trusting -2; ``holds_relationship_thread_toward``,
      asked only when the lever is not 0 and there is an actor).

    A negative total makes the check easier. No target (a preview, an opponent with no
    object) returns 0 with no query, and a target whose object has no sheet reads no
    lever after the one lookup that finds that out. A sheeted target costs one query to
    find the three targets, and nothing more while staff have authored none.
    """
    if target_character is None:
        return 0
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.checks.services import _sheet_or_none  # noqa: PLC0415
    from world.mechanics.levers import lever_totals  # noqa: PLC0415

    target_sheet = _sheet_or_none(target_character)
    if not isinstance(target_sheet, CharacterSheet):
        return 0
    totals = lever_totals(target_sheet, SOCIAL_DEFENSE_CATEGORY_NAME, SOCIAL_DEFENSE_TARGET_NAMES)
    tiers = totals[SOCIAL_DEFENSE_TIER_TARGET_NAME]
    if subtle:
        tiers += totals[SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME]
    trusted = totals[SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME]
    if trusted and actor_sheet is not None:
        from world.magic.services.pull_modulation_relationship import (  # noqa: PLC0415
            holds_relationship_thread_toward,
        )

        if holds_relationship_thread_toward(target_sheet, actor_sheet):
            tiers += trusted
    return tiers


def social_target_difficulty(  # noqa: PLR0913
    *,
    actor_sheet: CharacterSheet | None,
    target_character: ObjectDB | None,
    check_type: CheckType | None,  # noqa: ARG001 - part of the shared signature; reserved for check-aware terms
    base_difficulty: int = 0,
    target_level: int | None = None,
    resist_effort: str = EffortLevel.MEDIUM,
    drive_hits: Sequence[DriveHit] = (),
    sway_target: ModifierTarget | None = None,
    mindless_resistance: int = 0,
    extra_bands: int = 0,
    perceiver_sheet: CharacterSheet | None = None,
    resist_increment: int | None = None,
    subtle: bool = False,
) -> SocialDifficulty:
    """Grade a social check on a character. See the module docstring for the terms.

    ``resist_increment`` lets a caller grading many checks against one target compute
    the defender's resist once (``compute_resist_increment``) and pass it in.
    ``actor_sheet`` may be None only for a preview with no actor (the Standoff Profile
    Builder's example character, #4354): the actor-side contributions are then skipped.

    ``subtle`` (#5381) says the action relies on subtlety, which only the target's
    ``subtle_tier`` card term reads (``social_defense_tiers``). The scene path passes it
    for an action whose template defaults to a whisper, and combat for Demoralize and
    Taunt; every other caller leaves it False.

    The target's card terms are part of the grade a caller floors (``floored``).
    """
    eased_bands = sum(hit.strength for hit in drive_hits)
    resist = 0
    if resist_increment is not None:
        resist = resist_increment
    elif target_character is not None:
        resist = compute_resist_increment(
            target_character, resist_effort, level_override=target_level
        )
    card_bands = social_defense_tiers(target_character, actor_sheet, subtle=subtle)
    difficulty = (
        base_difficulty
        + resist
        + mindless_resistance
        + DIFFICULTY_BAND_STEP * (extra_bands + card_bands - eased_bands)
    )
    contributions: list[ModifierContribution] = []
    if sway_target is not None and actor_sheet is not None:
        per_count = get_modifier_total(actor_sheet, sway_target)
        if per_count:
            contributions.append(
                ModifierContribution(
                    source_kind=ModifierSourceKind.CHARACTER,
                    source_label=sway_target.name,
                    value=per_count * (1 + eased_bands),
                )
            )
    if perceiver_sheet is not None and actor_sheet is not None:
        from world.relationships.services import (  # noqa: PLC0415
            relationship_gated_contributions,
        )

        contributions.extend(
            relationship_gated_contributions(perceiver=perceiver_sheet, perceived=actor_sheet)
        )
    return SocialDifficulty(
        difficulty=difficulty,
        contributions=contributions,
        eased_bands=eased_bands,
    )
