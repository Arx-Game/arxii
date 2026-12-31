"""The IC levers a distinction may pull: one reader each, nowhere else.

Five levers scale something (#4394): income at the allowance and asset-collection payouts,
reputation gain where a society's or an organization's regard rises, relationship gain where
affection shifts, comfort where a residence's comfort is read for one character, fatigue cost
where an action's fatigue is charged. Sight through a mask (#4396) eases the identification
check against that kind of disguise (``world.forms.services.identification``; a bonus, never a
reveal, since #5337). Teaching herself magic (#5326, read where weekly training is allocated,
``self_teaching_granted`` below) is yes or no. Four more belong to goals (#5381, read in
``world.goals.services``): the total of goal points, the most one goal may hold, a flat
amount on the bonus a goal gives a check, and the draws of that bonus a day. Four belong to
reveries (#5381, read in ``world.quirks.services``): the most a character holds, and how many
likes, struggles and goals each pay in a game week. Two belong to a check about a like or a
struggle and one to the crashout (#5381, read in ``world.quirks.check_context``): the
difficulty tiers such a check is harder or easier, and the percent of a crashout's fatigue.
Nine belong to one fatigue pool each (#5381, read in ``world.fatigue.services``): the
percent on what an action charges that pool (beside the general fatigue cost lever), the
percent more or less of what the pool gets back, and a flat change to its capacity.
Ten more are the card levers of #5381 step 8, each read in the system it changes: the
percent on what worn gear gives allure and majesty (``world.mechanics.services
.gear_percent_bonus``), three difficulty terms on a social check made against the holder
(``world.checks.social_target.social_defense_tiers``), the percent on growing and the flat
cost on pulling a relationship thread (``world.magic.services.threads``), the percent on
reputation lost and on fame gained (``world.societies.renown``), and the roller's rank on
a social check (``world.checks.services.social_rank_shift``).
Four more pay for a tagged check (#5381 step 8, read in ``world.quirks.rewards``): the
development a successful roll about a struggle, or about a like, pays in the weekly run,
and the resonance added when a roll about a quirk, or about a goal, gives resonance.
Every reader goes through
``get_modifier_total`` (ADR-0278: one walk, never a second), so a distinction effect, an
achievement reward or a condition on the lever's target all count, and the sheet's modifier
breakdown names them.

The rows themselves are content (``ModifierCategory``/``ModifierTarget`` are content-repo
owned, #2698): a lever whose target is not authored reads as 0 and the seam behaves exactly as
it did before the lever existed. ``world.seeds.levers.ensure_lever_targets`` authors them on a
dev or E2E database.

What a lever means to a player lives here too, beside its readers (#5337, ruled 2026-11-28:
a ``ModifierTarget`` is a key-value store, and meaning the code gives it belongs where the
code uses it). The code finds these targets by their exact names, so the names stay code
words; ``lever_reading`` gives the words a player reads and whether the number reads as a
percent or not at all. Botch immunity (#4386) is read the same way: its yes or no is
decided by ``world.checks.services.is_botch_immune``, and a player reads which checks it
covers. Every place a card's effect or a sheet's bonus is written for a player asks
``lever_reading`` first: the distinction list's effect text, the character creation card
and its compact line, the Distinction Builder's preview and the sheet's Bonuses band.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from world.mechanics.constants import (
    BOTCH_IMMUNITY_CATEGORY_NAME,
    CHECK_RANK_CATEGORY_NAME,
    CHECK_RANK_SOCIAL_TARGET_NAME,
    COMFORT_CATEGORY_NAME,
    COMFORT_TARGET_NAME,
    CRASHOUT_CATEGORY_NAME,
    CRASHOUT_FATIGUE_PERCENT_TARGET_NAME,
    DISGUISE_SIGHT_CATEGORY_NAME,
    DISGUISE_SIGHT_TARGET_NAMES,
    FAME_GAIN_CATEGORY_NAME,
    FAME_GAIN_TARGET_NAME,
    FATIGUE_CAPACITY_CATEGORY_NAME,
    FATIGUE_COST_CATEGORY_NAME,
    FATIGUE_COST_TARGET_NAME,
    FATIGUE_POOL_TARGET_NAMES,
    FATIGUE_REGAIN_CATEGORY_NAME,
    FINE_MATERIALS_TARGET_NAME,
    GEAR_PERCENT_CATEGORY_NAME,
    GEAR_PERCENT_TARGET_NAMES,
    GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME,
    GOAL_POINTS_CATEGORY_NAME,
    GOAL_POINTS_FLAT_BONUS_TARGET_NAME,
    GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME,
    GOAL_POINTS_TOTAL_TARGET_NAME,
    INCOME_CATEGORY_NAME,
    INCOME_TARGET_NAME,
    LEVER_TARGETS,
    PERCENT_CATEGORY_NAMES,
    RELATIONSHIP_GAIN_CATEGORY_NAME,
    RELATIONSHIP_GAIN_TARGET_NAME,
    REPUTATION_GAIN_CATEGORY_NAME,
    REPUTATION_GAIN_ORGANIZATION_TARGET_NAME,
    REPUTATION_GAIN_SOCIETY_TARGET_NAME,
    REPUTATION_GAIN_TARGET_NAME,
    REPUTATION_LOSS_CATEGORY_NAME,
    REPUTATION_LOSS_TARGET_NAME,
    REVERIE_CATEGORY_NAME,
    REVERIE_GOALS_PER_WEEK_TARGET_NAME,
    REVERIE_HELD_LIMIT_TARGET_NAME,
    REVERIE_LIKES_PER_WEEK_TARGET_NAME,
    REVERIE_STRUGGLES_PER_WEEK_TARGET_NAME,
    SELF_TEACHING_CATEGORY_NAME,
    SELF_TEACHING_TARGET_NAME,
    SOCIAL_DEFENSE_CATEGORY_NAME,
    SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME,
    SOCIAL_DEFENSE_TIER_TARGET_NAME,
    SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME,
    STUDY_CATEGORY_NAME,
    STUDY_DISCREET_TARGET_NAME,
    STUDY_SENSE_TARGET_NAME,
    TAGGED_CHECK_TIER_CATEGORY_NAME,
    TAGGED_CHECK_TIER_LIKE_TARGET_NAME,
    TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME,
    TAGGED_DEVELOPMENT_CATEGORY_NAME,
    TAGGED_DEVELOPMENT_LIKE_TARGET_NAME,
    TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME,
    TAGGED_RESONANCE_CATEGORY_NAME,
    TAGGED_RESONANCE_GOAL_TARGET_NAME,
    TAGGED_RESONANCE_QUIRK_TARGET_NAME,
    THREAD_COST_CATEGORY_NAME,
    THREAD_COST_RELATIONSHIP_IMBUE_PERCENT_TARGET_NAME,
    THREAD_COST_RELATIONSHIP_PULL_FLAT_TARGET_NAME,
    ReadsAs,
)
from world.mechanics.types import LeverReading
from world.secrets.constants import (
    GOAL_ENTRY_NAMES,
    LIKE_ENTRY_NAMES,
    STRUGGLE_ENTRY_NAMES,
    one_of_entries,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.mechanics.models import ModifierTarget

_MUNDANE_SIGHT, _MAGICAL_SIGHT = DISGUISE_SIGHT_TARGET_NAMES

#: The relations ``lever_reading`` reads on a target; a caller reading many targets selects
#: them (prefixed with its own path to the target) so the reading runs no query.
LEVER_READING_RELATIONS = ("category", "target_scope_check_type", "target_check_category")


def _build_readings() -> dict[tuple[str, str], LeverReading]:
    """The words a player reads for every lever in ``LEVER_TARGETS``.

    A reading that names a like, a struggle or a goal takes the name from that kind's
    row in ``world.secrets.constants`` and never spells it, so a kind renamed there reads
    renamed here.
    """
    like, struggle, goal = LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES, GOAL_ENTRY_NAMES
    return {
        (INCOME_CATEGORY_NAME, INCOME_TARGET_NAME): LeverReading("income", ReadsAs.PERCENT),
        (REPUTATION_GAIN_CATEGORY_NAME, REPUTATION_GAIN_TARGET_NAME): LeverReading(
            "reputation gain", ReadsAs.PERCENT
        ),
        (REPUTATION_GAIN_CATEGORY_NAME, REPUTATION_GAIN_SOCIETY_TARGET_NAME): LeverReading(
            "reputation gain with societies", ReadsAs.PERCENT
        ),
        (REPUTATION_GAIN_CATEGORY_NAME, REPUTATION_GAIN_ORGANIZATION_TARGET_NAME): LeverReading(
            "reputation gain with organizations", ReadsAs.PERCENT
        ),
        (RELATIONSHIP_GAIN_CATEGORY_NAME, RELATIONSHIP_GAIN_TARGET_NAME): LeverReading(
            "relationship gain", ReadsAs.PERCENT
        ),
        (FATIGUE_COST_CATEGORY_NAME, FATIGUE_COST_TARGET_NAME): LeverReading(
            "fatigue cost", ReadsAs.PERCENT
        ),
        (COMFORT_CATEGORY_NAME, COMFORT_TARGET_NAME): LeverReading("comfort", ReadsAs.NUMBER),
        (DISGUISE_SIGHT_CATEGORY_NAME, _MUNDANE_SIGHT): LeverReading(
            "to see through mundane disguises", ReadsAs.NUMBER
        ),
        (DISGUISE_SIGHT_CATEGORY_NAME, _MAGICAL_SIGHT): LeverReading(
            "to see through magical disguises", ReadsAs.NUMBER
        ),
        # Studying someone (#5423), read in ``world.forms.services.study``.
        (STUDY_CATEGORY_NAME, STUDY_DISCREET_TARGET_NAME): LeverReading(
            "to study unnoticed", ReadsAs.NUMBER
        ),
        (STUDY_CATEGORY_NAME, STUDY_SENSE_TARGET_NAME): LeverReading(
            "to notice someone studying you", ReadsAs.NUMBER
        ),
        (SELF_TEACHING_CATEGORY_NAME, SELF_TEACHING_TARGET_NAME): LeverReading(
            "Can train magic skills without a mentor", ReadsAs.YES_OR_NO
        ),
        # Goals (#5381), read in ``world.goals.services``. The words follow the spec's own
        # phrases for what each card does; the owner has not ruled on them.
        (GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_TOTAL_TARGET_NAME): LeverReading(
            "goal points", ReadsAs.NUMBER
        ),
        (GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME): LeverReading(
            "points one goal may hold", ReadsAs.NUMBER
        ),
        (GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_FLAT_BONUS_TARGET_NAME): LeverReading(
            "to a goal's bonus on a check", ReadsAs.NUMBER
        ),
        (GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME): LeverReading(
            "goal bonus draws a day", ReadsAs.NUMBER
        ),
        # Reveries (#5381), read in ``world.quirks.services``. The words are plain readings of
        # rulings 34 and 39; the owner has not ruled on them.
        (REVERIE_CATEGORY_NAME, REVERIE_HELD_LIMIT_TARGET_NAME): LeverReading(
            "reveries held", ReadsAs.NUMBER
        ),
        (REVERIE_CATEGORY_NAME, REVERIE_LIKES_PER_WEEK_TARGET_NAME): LeverReading(
            f"reveries a week from {like.plural_lower}", ReadsAs.NUMBER
        ),
        (REVERIE_CATEGORY_NAME, REVERIE_STRUGGLES_PER_WEEK_TARGET_NAME): LeverReading(
            f"reveries a week from {struggle.plural_lower}", ReadsAs.NUMBER
        ),
        (REVERIE_CATEGORY_NAME, REVERIE_GOALS_PER_WEEK_TARGET_NAME): LeverReading(
            f"reveries a week from {goal.plural_lower}", ReadsAs.NUMBER
        ),
        # A check about a like or a struggle (#5381), read in ``world.quirks.check_context``.
        # Plain readings; the owner has not ruled on the words.
        (TAGGED_CHECK_TIER_CATEGORY_NAME, TAGGED_CHECK_TIER_LIKE_TARGET_NAME): LeverReading(
            f"difficulty tiers on a check about {like.with_article}", ReadsAs.NUMBER
        ),
        (TAGGED_CHECK_TIER_CATEGORY_NAME, TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME): LeverReading(
            f"difficulty tiers on a check about {struggle.with_article}", ReadsAs.NUMBER
        ),
        # The crashout (#5381), read in ``world.quirks.check_context``. A plain reading; the
        # owner has not ruled on the words.
        (CRASHOUT_CATEGORY_NAME, CRASHOUT_FATIGUE_PERCENT_TARGET_NAME): LeverReading(
            "fatigue from a crashout", ReadsAs.PERCENT
        ),
        # Fatigue by pool (#5381), read in ``world.fatigue.services``. Plain readings; the
        # owner has not ruled on the words.
        **{
            (FATIGUE_COST_CATEGORY_NAME, pool): LeverReading(
                f"{pool} fatigue cost", ReadsAs.PERCENT
            )
            for pool in FATIGUE_POOL_TARGET_NAMES
        },
        **{
            (FATIGUE_REGAIN_CATEGORY_NAME, pool): LeverReading(
                f"{pool} fatigue regained", ReadsAs.PERCENT
            )
            for pool in FATIGUE_POOL_TARGET_NAMES
        },
        **{
            (FATIGUE_CAPACITY_CATEGORY_NAME, pool): LeverReading(
                f"{pool} fatigue capacity", ReadsAs.NUMBER
            )
            for pool in FATIGUE_POOL_TARGET_NAMES
        },
        # The card levers of #5381 step 8, each read at the one place its constant names.
        # Plain readings; the owner has not ruled on the words.
        **{
            (GEAR_PERCENT_CATEGORY_NAME, quality): LeverReading(
                f"{quality} from gear", ReadsAs.PERCENT
            )
            for quality in GEAR_PERCENT_TARGET_NAMES
        },
        (GEAR_PERCENT_CATEGORY_NAME, FINE_MATERIALS_TARGET_NAME): LeverReading(
            "prestige from fine materials worn", ReadsAs.PERCENT
        ),
        (SOCIAL_DEFENSE_CATEGORY_NAME, SOCIAL_DEFENSE_TIER_TARGET_NAME): LeverReading(
            "difficulty tiers on social checks against this character", ReadsAs.NUMBER
        ),
        (SOCIAL_DEFENSE_CATEGORY_NAME, SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME): LeverReading(
            "difficulty tiers on subtle social checks against this character", ReadsAs.NUMBER
        ),
        (SOCIAL_DEFENSE_CATEGORY_NAME, SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME): LeverReading(
            "difficulty tiers on social checks from someone this character has a "
            "relationship thread with",
            ReadsAs.NUMBER,
        ),
        (
            THREAD_COST_CATEGORY_NAME,
            THREAD_COST_RELATIONSHIP_IMBUE_PERCENT_TARGET_NAME,
        ): LeverReading("cost to grow a relationship thread", ReadsAs.PERCENT),
        (
            THREAD_COST_CATEGORY_NAME,
            THREAD_COST_RELATIONSHIP_PULL_FLAT_TARGET_NAME,
        ): LeverReading("resonance to pull a relationship thread", ReadsAs.NUMBER),
        (REPUTATION_LOSS_CATEGORY_NAME, REPUTATION_LOSS_TARGET_NAME): LeverReading(
            "reputation lost", ReadsAs.PERCENT
        ),
        (FAME_GAIN_CATEGORY_NAME, FAME_GAIN_TARGET_NAME): LeverReading(
            "fame gained", ReadsAs.PERCENT
        ),
        (CHECK_RANK_CATEGORY_NAME, CHECK_RANK_SOCIAL_TARGET_NAME): LeverReading(
            "rank on social checks", ReadsAs.NUMBER
        ),
        # The rewards of a tagged check (#5381 step 8), read in ``world.quirks.rewards``. Plain
        # readings; the owner has not ruled on the words.
        (TAGGED_DEVELOPMENT_CATEGORY_NAME, TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME): LeverReading(
            f"development from a successful check about {struggle.with_article}", ReadsAs.NUMBER
        ),
        (TAGGED_DEVELOPMENT_CATEGORY_NAME, TAGGED_DEVELOPMENT_LIKE_TARGET_NAME): LeverReading(
            f"development from a successful check about {like.with_article}", ReadsAs.NUMBER
        ),
        (TAGGED_RESONANCE_CATEGORY_NAME, TAGGED_RESONANCE_QUIRK_TARGET_NAME): LeverReading(
            f"resonance when a check about {one_of_entries(like, struggle)} gives resonance",
            ReadsAs.NUMBER,
        ),
        (TAGGED_RESONANCE_CATEGORY_NAME, TAGGED_RESONANCE_GOAL_TARGET_NAME): LeverReading(
            f"resonance when a check about {goal.with_article} gives resonance", ReadsAs.NUMBER
        ),
    }


_READINGS = _build_readings()

# Every lever the code reads has words for a player; a lever added to ``LEVER_TARGETS`` with
# none would show its code name, so the module refuses to load instead.
_UNWORDED_LEVERS = set(LEVER_TARGETS) - set(_READINGS)
if _UNWORDED_LEVERS:
    msg = f"Lever targets with no player wording in _READINGS: {sorted(_UNWORDED_LEVERS)}"
    raise RuntimeError(msg)

_BOTCH_IMMUNITY_WORDS = "Cannot botch {scope} checks"


def lever_words(category_name: str, target_name: str) -> str:
    """The words a player reads for one lever in ``LEVER_TARGETS``, by its two names.

    For a line that names a lever where no ``ModifierTarget`` row is in hand: the share of
    a bonus a gear percent adds (#5381) is listed under its lever's own words. Staff's own
    words for the target win (#5654); finding them is one query, so call this only for a
    line that is being written.
    """
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415

    own = (
        ModifierTarget.objects.filter(category__name=category_name, name=target_name)
        .values_list("player_words", flat=True)
        .first()
    )
    return (own or "").strip() or _READINGS[(category_name, target_name)].words


def _code_reading(target: ModifierTarget) -> LeverReading | None:
    """The reading the code gives ``target``, before staff's own words are looked at."""
    category_name = target.category.name
    if category_name == BOTCH_IMMUNITY_CATEGORY_NAME:
        scope = target.target_scope_check_type or target.target_check_category
        scope_name = scope.name if scope is not None else target.name
        return LeverReading(_BOTCH_IMMUNITY_WORDS.format(scope=scope_name), ReadsAs.YES_OR_NO)
    return _READINGS.get((category_name, target.name))


def lever_reading(target: ModifierTarget) -> LeverReading | None:
    """How a player reads ``target`` (#5337), or None when it is not a lever.

    The words are staff's own when the target has any (``ModifierTarget.player_words``,
    #5654) and the code's otherwise; the unit is always the code's. Select
    ``LEVER_READING_RELATIONS`` on a target read in a loop.
    """
    reading = _code_reading(target)
    own = target.player_words.strip()
    if reading is None or not own:
        return reading
    return LeverReading(own, reading.reads_as)


def default_words(target: ModifierTarget, plain: str) -> str:
    """What ``target`` reads as while its player words are blank: a lever's words from code,
    else ``plain``. The card editor shows it beside the box (#5654)."""
    reading = _code_reading(target)
    return plain if reading is None else reading.words


def target_words(target: ModifierTarget, plain: str) -> str:
    """The words a player reads for ``target`` (#5654).

    Staff's own words when the target has any (``ModifierTarget.player_words``), else a
    lever's words from code, else ``plain``: the caller's own spelling of the target's name
    (a card's line lowercases it, the distinctions list does not). Every place that shows a
    target to a player asks here or asks ``lever_reading``, so one edit rewords them all.
    Select ``LEVER_READING_RELATIONS`` on a target read in a loop.
    """
    return target.player_words.strip() or default_words(target, plain)


def reads_as_for(target: ModifierTarget) -> str:
    """How ``target``'s number reads to a player (#5337): the lever's own unit, a percent for a
    category whose numbers are all percents, else a plain number."""
    reading = lever_reading(target)
    if reading is not None:
        return reading.reads_as
    if target.category.name in PERCENT_CATEGORY_NAMES:
        return ReadsAs.PERCENT
    return ReadsAs.NUMBER


def lever_line(reading: LeverReading, values: Sequence[int]) -> str:
    """One effect's line as a player reads it: ``+10% income``, ``+5/10/15% income`` for a
    value per rank, or the sentence alone for a yes or no lever."""
    if reading.reads_as == ReadsAs.YES_OR_NO:
        return reading.words
    sign = "-" if values and values[0] < 0 else "+"
    unit = "%" if reading.reads_as == ReadsAs.PERCENT else ""
    amount = "/".join(str(abs(value)) for value in values) or "0"
    return f"{sign}{amount}{unit} {reading.words}"


def lever_total(sheet: CharacterSheet, category_name: str, target_name: str) -> int:
    """The character's total on one lever target, 0 when the target is not authored."""
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415
    from world.mechanics.services import get_modifier_total  # noqa: PLC0415

    target = ModifierTarget.objects.filter(category__name=category_name, name=target_name).first()
    if target is None:
        return 0
    return get_modifier_total(sheet, target)


def lever_targets(category_name: str, target_names: Sequence[str]) -> dict[str, ModifierTarget]:
    """The authored targets among ``target_names`` in one lever category, by name; one query.

    For a reader that asks about several targets of one category at once (the three fatigue
    pools, #5381) or that reads one target in two ways. A name staff have not authored is
    absent, and its lever reads as 0.
    """
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415

    return {
        target.name: target
        for target in ModifierTarget.objects.filter(
            category__name=category_name, name__in=list(target_names)
        )
    }


def lever_totals(
    sheet: CharacterSheet, category_name: str, target_names: Sequence[str]
) -> dict[str, int]:
    """``lever_total`` for several targets of one category, finding them in one query.

    Every name asked about is a key; one staff have not authored reads as 0.
    """
    from world.mechanics.services import get_modifier_total  # noqa: PLC0415

    targets = lever_targets(category_name, target_names)
    return {
        name: get_modifier_total(sheet, targets[name]) if name in targets else 0
        for name in target_names
    }


def self_teaching_granted(sheet: CharacterSheet) -> bool:
    """Whether the character may teach herself magical skills (#5326).

    Yes or no: any positive total on the self-teaching target grants it, so a value of 1 and a
    value of 5 are the same, and so are one source and two. A target staff have not authored
    reads as 0, so nobody is granted it.
    """
    return lever_total(sheet, SELF_TEACHING_CATEGORY_NAME, SELF_TEACHING_TARGET_NAME) > 0


def scale_by_percent(base: int, percent: int, *, floor: int = 0) -> int:
    """``base`` scaled by ``100 + percent`` percent, whole units, never below ``floor``.

    A lever of 0 returns ``base`` untouched, so a seam with no lever authored is byte for
    byte what it was. Only ever applied to an amount being gained or charged, never to a
    loss: a reputation sting or a conflict bump is not a gain.
    """
    if percent == 0:
        return base
    return max(floor, base * (100 + percent) // 100)
