"""Affection-derived social-action difficulty (#1697).

Social actions derive their **base** difficulty word from how the target feels about the actor -
the directed ``CharacterRelationship(source=target, target=actor)`` affection: warm → easier,
neutral → Normal, hostile → Hard, very hostile → Harrowing. The defender's ``difficulty_choice``
then shifts that base **relatively** (NORMAL = no change / use the derived base; HARD = +1 tier
harder than derived; EASY = −1 tier easier), and a per-template ``difficulty_tier_modifier``
shifts it further (Seduce = +1). Everything is computed in **tier space** (ordinal) so "+1 tier"
is well-defined, then clamped to the available tiers.

Non-social actions keep the defender-chosen word. Affection thresholds are PLACEHOLDER.

The word becomes points at the TARGET's level (#5405): ``gm_word_difficulty(word, level)``, plus
only what the target's resist rating carries above a bare character of that level, because the
word already counts the level. A targetless action's word is read at the scene's level. An action
carried by a technique keeps the six fixed point values and the whole resist rating: what a cast
touches belongs to #5424.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.checks.gm_words import gm_word_difficulty
from world.checks.services import level_strength, load_difficulty_tables
from world.progression.services.skill_development import get_character_path_level
from world.scenes.action_constants import DifficultyChoice
from world.scenes.level_services import scene_level

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.scenes.action_models import SceneActionRequest
    from world.scenes.models import Persona, Scene

_SOCIAL_CATEGORY = "social"

# Ascending difficulty tiers — the ordinal index is the tier rank.
_TIER_ORDER = [
    DifficultyChoice.TRIVIAL,
    DifficultyChoice.EASY,
    DifficultyChoice.NORMAL,
    DifficultyChoice.HARD,
    DifficultyChoice.DAUNTING,
    DifficultyChoice.HARROWING,
]
_NORMAL_INDEX = _TIER_ORDER.index(DifficultyChoice.NORMAL)

# What each word is worth on a technique-carried social action, which no level moves (#5424).
_CAST_CARRIED_POINTS: dict[str, int] = {
    DifficultyChoice.TRIVIAL: 15,
    DifficultyChoice.EASY: 30,
    DifficultyChoice.NORMAL: 45,
    DifficultyChoice.HARD: 60,
    DifficultyChoice.DAUNTING: 75,
    DifficultyChoice.HARROWING: 90,
}

# Fallback affection-band thresholds when the #3957 tier ladder isn't seeded
# (mirrors the relationship_scale seed values). PLACEHOLDER magnitudes.
_FALLBACK_BAND_THRESHOLDS = [25, 100, 500, 2000]


def _affection_band_thresholds(*, positive: bool) -> list[int]:  # noqa: ARG001
    """The ladder's rungs: the single ``RelationshipTier`` ladder's depth thresholds (#3957).

    One ladder serves both signs — positive and negative affection are read off
    the same authored ``depth_threshold`` rungs (kept as a call-site parameter for
    readability at each call, even though the body no longer branches on it), so
    the difficulty ladder and the relationship screen share one scale. Falls back
    to the seed constants when unseeded.
    """
    from world.relationships.models import RelationshipTier  # noqa: PLC0415

    thresholds = list(
        RelationshipTier.objects.order_by("depth_threshold").values_list(
            "depth_threshold", flat=True
        )
    )
    return thresholds or _FALLBACK_BAND_THRESHOLDS


def _affection_base_index(affection: int) -> int:
    """Map affection (target→actor) to a base tier ordinal: one tier per band (#1697).

    Neutral (0 — the stranger/NPC default) = NORMAL. Each positive band the
    affection crosses eases one tier; each negative band crossed hardens one
    tier; clamped to the tier range. Bands come from the seeded 25/100/500/2000
    ``RelationshipTier`` ladder, so "how much they like you" reads off the same
    scale players see on the relationship screen.
    """
    if affection == 0:
        return _NORMAL_INDEX
    thresholds = _affection_band_thresholds(positive=affection > 0)
    magnitude = abs(affection)
    crossed = sum(1 for threshold in thresholds if magnitude >= threshold)
    shifted = _NORMAL_INDEX - crossed if affection > 0 else _NORMAL_INDEX + crossed
    return max(0, min(len(_TIER_ORDER) - 1, shifted))


def _affection_toward(perceiver: CharacterSheet, perceived_face: Persona) -> int:
    """What the target feels toward the face the actor shows (#5403)."""
    from world.relationships.faces import counting_side  # noqa: PLC0415

    relationship = counting_side(
        perceiver,
        perceived_face.character_sheet,
        other_face=perceived_face,
        active_only=False,
    )
    if relationship is None:
        return 0
    return relationship.affection - relationship.conflict


def _exploitable_easing(target_sheet: CharacterSheet) -> int:
    """Max ``exploitable_tiers`` across the target's active conditions (#1697).

    The Smitten seam: an exploitable state on the TARGET eases the roller's
    difficulty by a data-configured tier count (max, not sum — two exploitable
    conditions never stack). 0 when the target bears none or has no character.
    """
    from world.conditions.services import get_active_conditions  # noqa: PLC0415

    character = target_sheet.character
    if character is None:
        return 0
    return max(
        (
            instance.condition.exploitable_tiers
            for instance in get_active_conditions(character).select_related("condition")
        ),
        default=0,
    )


def resolved_difficulty_word(
    *,
    action_request: SceneActionRequest,
    difficulty_choice: str,
    target_sheet: CharacterSheet | None,
    extra_tier_modifier: int = 0,
) -> DifficultyChoice:
    """The difficulty word before resist-effort: affection-derived for social actions.

    For a social action it is ``affection_base + (difficulty_choice relative to NORMAL) +
    difficulty_tier_modifier + extra_tier_modifier`` in tier space, clamped. Callers turn the
    word into points (``points_against_target``) and add the resist increment.
    ``extra_tier_modifier`` is the request-specific shift a caller computes from the ask
    itself - today the boon relative-cost band for NPC targets (#2540); ignored on the
    non-social branch.

    For a non-social targeted action, only ``exploitable_tiers`` easing applies (a
    Smitten target is easier to exploit in ALL ways, not just socially) - the
    affection-derived base and ``difficulty_tier_modifier`` remain social-only.
    """
    chosen = DifficultyChoice(difficulty_choice)
    template = action_request.action_template
    if template is None:
        return chosen
    if template.category != _SOCIAL_CATEGORY:
        # Non-social: apply only exploitable easing (a Smitten target is easier to
        # exploit in ALL ways), not affection base or tier modifier (#2241).
        if target_sheet is None:
            return chosen
        easing = _exploitable_easing(target_sheet)
        if easing == 0:
            return chosen
        return _TIER_ORDER[max(0, _TIER_ORDER.index(chosen) - easing)]

    affection = 0
    exploitable_easing = 0
    if target_sheet is not None:
        affection = _affection_toward(target_sheet, action_request.initiator_persona)
        exploitable_easing = _exploitable_easing(target_sheet)

    base_index = _affection_base_index(affection)
    defender_shift = _TIER_ORDER.index(chosen) - _NORMAL_INDEX
    shifted = (
        base_index
        + defender_shift
        + template.difficulty_tier_modifier
        + extra_tier_modifier
        - exploitable_easing
    )
    return _TIER_ORDER[max(0, min(len(_TIER_ORDER) - 1, shifted))]


def points_against_target(
    action_request: SceneActionRequest,
    word: str,
    target_character: ObjectDB,  # noqa: OBJECTDB_PARAM - a persona's own body
    resist_increment: int,
) -> tuple[int, int]:
    """``(base, increment)`` for ``word`` rolled against ``target_character`` (#5405).

    The base is the word at the target's level. The increment is what the target's resist
    rating carries relative to that level's bare strength, so the level counts once.

    An NPC resists as its level's strength plus what it carries (``compute_obstacle_rating``),
    so the increment is exactly what it carries, and a penalty such as Flustered makes it
    easier to persuade (#4720). A player character's resist is its own rating, so its
    increment is held at 0 or more: a character with few stats is not easier than the word.
    A technique-carried action takes the fixed points and the whole increment.
    """
    if action_request.technique is not None:
        return _CAST_CARRIED_POINTS[word], resist_increment
    from world.roster.services.activity import is_player_character  # noqa: PLC0415

    tables = load_difficulty_tables()
    level = get_character_path_level(target_character)
    relative = resist_increment - level_strength(level, tables)
    # A persona's body always has its sheet.
    sheet = target_character.sheet_data
    if is_player_character(sheet):
        relative = max(0, relative)
    return gm_word_difficulty(word, level, tables), relative


def points_in_scene(action_request: SceneActionRequest, scene: Scene | None) -> int:
    """The request's chosen word as points with no per-target difficulty (#5405).

    Read at the scene's level; the fixed points for a technique-carried action.
    """
    word = action_request.difficulty_choice or DifficultyChoice.NORMAL
    if word not in DifficultyChoice.values:
        word = DifficultyChoice.NORMAL
    if action_request.technique is not None:
        return _CAST_CARRIED_POINTS[word]
    return gm_word_difficulty(word, scene_level(scene))
