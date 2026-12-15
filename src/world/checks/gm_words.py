"""A GM's difficulty word as a rank gap from the level a story is measured at (#5373).

A GM picks one of six words. Each word stands for one rank gap
(``GM_WORD_RANK_GAPS``). The difficulty rolled against is where the rank that many ranks
from the measuring level's own rank starts. For a called check the measuring level is the
scene's level (``world.scenes.level_services.scene_level``, #5405).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from world.checks.display import describe_check, difficulty_word
from world.checks.exceptions import ModifierConfigError
from world.checks.services import (
    DifficultyTables,
    difficulty_step_points,
    level_strength,
    load_difficulty_tables,
)
from world.checks.slide import load_ranks
from world.progression.services.skill_development import get_character_path_level
from world.scenes.action_constants import GM_WORD_RANK_GAPS, DifficultyChoice
from world.scenes.level_services import scene_level

if TYPE_CHECKING:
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

    The word and gap are measured from the scene's level, so ``level`` is the roller's, not
    the level the word is measured at.
    """

    sheet_id: int
    name: str
    level: int
    difficulty_word: str | None
    rank_gap: int | None


@dataclass(frozen=True)
class CheckCallPreview:
    """A called check as each named roller will see it.

    ``story_level`` is the scene's level, which every roller is measured from (#5405).
    """

    story_level: int
    rollers: list[RollerPreview]


def gm_word_difficulty(word: str, level: int, tables: DifficultyTables | None = None) -> int:
    """The points ``word`` asks of a roller measured from ``level``.

    This is the only resolver from a difficulty word and a level to points (#5405). The gap
    is counted in ranks, not levels: a level that has reached a tier sits several ranks above
    the level before it. The difficulty is where the rank ``GM_WORD_RANK_GAPS[word]`` below
    the rank of ``level``'s own strength starts, so a roller as strong as ``level`` reads the
    word that was picked at every level. The points are negative for an easy word at a low
    level. A level below 1 reads as 1. The ladder is exactly the authored levels and their
    mirror (``load_ranks``), so a word whose rank has no step raises ``ModifierConfigError``
    (#5350): nothing reads the nearest rung in its place. A database with no ranks or baseline
    rows has nothing to scale against and reads 0.
    """
    tables = load_difficulty_tables() if tables is None else tables
    level = max(level, 1)
    ranks = load_ranks(tables.baselines, tables.tiers)
    if not ranks:
        return 0
    strength = level_strength(level, tables)
    measured_rank = max(step.rank for step in ranks if step.min_points <= strength)
    wanted = measured_rank - GM_WORD_RANK_GAPS[word]
    step = next((step for step in ranks if step.rank == wanted), None)
    if step is None:
        msg = (
            f"The {word} word at level {level} needs rank {wanted}, and the CHECK lane's "
            f"level baseline rows give the ladder no step there."
        )
        raise ModifierConfigError(msg)
    return step.min_points


def normal_plus_tenths(tenths: int, level: int, tables: DifficultyTables | None = None) -> int:
    """Normal at ``level``, moved by ``tenths`` of a level's width there (#5405)."""
    tables = load_difficulty_tables() if tables is None else tables
    return gm_word_difficulty(DifficultyChoice.NORMAL, level, tables) + difficulty_step_points(
        tenths, level, tables
    )


def normal_at_own_level(
    own_level: int, else_level: int = 1, tables: DifficultyTables | None = None
) -> int:
    """Normal at a row's ``own_level``, or at ``else_level`` when it declares none (#5405)."""
    return gm_word_difficulty(DifficultyChoice.NORMAL, own_level or else_level, tables)


def held_between_gm_words(points: int, level: int, tables: DifficultyTables | None = None) -> int:
    """``points`` held between Trivial and Harrowing at ``level`` (#5405).

    For a difficulty that a runtime number moves up or down from a word, so that the number
    cannot carry it past the ends of the six words.
    """
    tables = load_difficulty_tables() if tables is None else tables
    low = gm_word_difficulty(DifficultyChoice.TRIVIAL, level, tables)
    high = gm_word_difficulty(DifficultyChoice.HARROWING, level, tables)
    return max(low, min(high, points))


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
    level = scene_level(scene)
    difficulty = gm_word_difficulty(word, level, tables)
    rollers: list[RollerPreview] = []
    for sheet in sheets:
        character = sheet.character
        card = describe_check(character, check_type, difficulty, scene=scene)
        rollers.append(
            RollerPreview(
                sheet_id=sheet.pk,
                name=str(active_persona_for_sheet(sheet).name),
                level=get_character_path_level(character),
                difficulty_word=card.difficulty_word,
                rank_gap=card.rank_gap,
            )
        )
    return CheckCallPreview(story_level=level, rollers=rollers)
