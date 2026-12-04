"""A GM's difficulty word as a rank gap from the level a story is measured at (#5373).

A GM picks one of six words. Each word stands for one rank gap
(``GM_WORD_RANK_GAPS``). The difficulty rolled against is where the rank that many ranks
from the measuring level's own rank starts. The measuring level is the running story beat's
target level, or the roller's own level when the scene runs no beat or the beat has no
target level.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from world.checks.display import describe_check, difficulty_word
from world.checks.services import (
    DifficultyTables,
    difficulty_points,
    level_strength,
    load_difficulty_tables,
)
from world.checks.slide import load_ranks
from world.progression.services.skill_development import get_character_path_level
from world.scenes.action_constants import GM_WORD_RANK_GAPS, DifficultyChoice
from world.scenes.beat_selectors import running_beat_for_scene

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.scenes.models import Scene


@dataclass(frozen=True)
class GMWord:
    """One word a GM can pick: its stored key, the chart name read at its gap, and the gap."""

    key: str
    word: str
    rank_gap: int


@dataclass(frozen=True)
class RollerPreview:
    """What one roller will see: their own level, and their word and gap.

    The word and gap are measured from the story's level (or the roller's own level when the
    scene runs no beat), so ``level`` is the roller's, not the level the word is measured at.
    """

    sheet_id: int
    name: str
    level: int
    difficulty_word: str | None
    rank_gap: int | None


@dataclass(frozen=True)
class CheckCallPreview:
    """A called check as each named roller will see it.

    ``story_level`` is the running beat's target level, or None when each roller is measured
    from their own level.
    """

    story_level: int | None
    rollers: list[RollerPreview]


def story_level(scene: Scene | None) -> int | None:
    """The target level of the beat ``scene`` is running, or None when there is none."""
    beat = running_beat_for_scene(scene)
    if beat is None or not beat.target_level:
        return None
    return int(beat.target_level)


def measuring_level(scene: Scene | None, roller: ObjectDB) -> int:
    """The level a GM's word is measured from for ``roller`` in ``scene``."""
    level = story_level(scene)
    return level if level is not None else get_character_path_level(roller)


def gm_word_difficulty(word: str, level: int, tables: DifficultyTables | None = None) -> int:
    """The points ``word`` asks of a roller measured from ``level``.

    This is the only resolver from a difficulty word and a level to points (#5405). The gap
    is counted in ranks, not levels: a level that has reached a tier sits several ranks above
    the level before it. The difficulty is where the rank ``GM_WORD_RANK_GAPS[word]`` below
    the rank of ``level``'s own strength starts, so a roller as strong as ``level`` reads the
    word that was picked at every level. The points are negative for an easy word at a low
    level. A level below 1 reads as 1. A ladder with no rung at the wanted rank (too few
    baseline rows to extend it) gives the nearest rung below, else its lowest. With no ranks
    authored the gap is counted in levels.
    """
    tables = load_difficulty_tables() if tables is None else tables
    level = max(level, 1)
    gap = GM_WORD_RANK_GAPS[word]
    ranks = load_ranks(tables.baselines, tables.tiers)
    if not ranks:
        top = max(tables.baselines.levels, default=0)
        return difficulty_points(min(max(level - gap, 0), top), tables)
    strength = level_strength(level, tables)
    reached = [step.rank for step in ranks if step.min_points <= strength]
    measured_rank = reached[-1] if reached else ranks[0].rank
    at_or_below = [step for step in ranks if step.rank <= measured_rank - gap]
    return (at_or_below[-1] if at_or_below else ranks[0]).min_points


def gm_words() -> list[GMWord]:
    """The six words a GM picks from, each named by the result chart at its gap."""
    words: list[GMWord] = []
    for choice in DifficultyChoice:
        gap = GM_WORD_RANK_GAPS[choice]
        words.append(
            GMWord(key=choice.value, word=difficulty_word(gap) or choice.label, rank_gap=gap)
        )
    return words


def gm_word(key: str) -> str:
    """The word a GM reads for the stored difficulty ``key``: the chart name at its gap."""
    return next(entry.word for entry in gm_words() if entry.key == key)


def preview_check_call(
    check_type: CheckType,
    word: str,
    scene: Scene | None,
    sheets: Sequence[CharacterSheet],
) -> CheckCallPreview:
    """``check_type`` called at ``word`` in ``scene``, as each of ``sheets`` will see it."""
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    tables = load_difficulty_tables()
    rollers: list[RollerPreview] = []
    for sheet in sheets:
        character = sheet.character
        card = describe_check(
            character,
            check_type,
            gm_word_difficulty(word, measuring_level(scene, character), tables),
            scene=scene,
        )
        rollers.append(
            RollerPreview(
                sheet_id=sheet.pk,
                name=str(active_persona_for_sheet(sheet).name),
                level=get_character_path_level(character),
                difficulty_word=card.difficulty_word,
                rank_gap=card.rank_gap,
            )
        )
    return CheckCallPreview(story_level=story_level(scene), rollers=rollers)
