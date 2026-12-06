"""Constants for personality quirks (#5381)."""

from django.db import models

from actions.constants import ActionCategory
from world.secrets.constants import (
    GOAL_ENTRY_NAMES,
    LIKE_ENTRY_NAMES,
    STRUGGLE_ENTRY_NAMES,
    EntryNames,
)


class QuirkKind(models.TextChoices):
    """A quirk is a Like or a Struggle (#5381 ruling 9; the owner renamed the negative
    quirk from "Hang-up" on 2026-12-05).

    A member's label is its name for people and is never typed here: it comes from the
    kind's row of names in ``world.secrets.constants``, and ``names`` gives the plural and
    the forms a sentence needs. The stored value is code and does not follow the name.

    The conditions code also says ``struggle``, for a character fighting off a condition
    that has a hold on them (``ConditionStruggleBand``, ``struggle_situation``). That is
    another thing, people read "Break Free" for it since 2026-12-06, and nothing here
    reads it.
    """

    LIKE = "like", LIKE_ENTRY_NAMES.singular
    STRUGGLE = "struggle", STRUGGLE_ENTRY_NAMES.singular

    @property
    def names(self) -> EntryNames:
        """What people read for this kind: singular, plural and the sentence forms."""
        return ENTRY_KIND_NAMES[self.value]


class QuirkStatus(models.TextChoices):
    """What its player has done with a quirk (#5381 ruling 15, call 90).

    Only an active quirk can be named on a check or shown to another character. An
    inactive one is kept in the player's list as set aside; a hidden one is kept out of
    it. Either can be made active again, by this player or a later one of the character.
    """

    ACTIVE = "active", "Active"
    INACTIVE = "inactive", "Inactive"
    HIDDEN = "hidden", "Hidden"


class EntryKind(models.TextChoices):
    """Which kind of entry a row is, where likes, struggles and goals share one column
    (#5381): the sheet's "known for" list, and the source of a reverie earning
    (``ReverieEarning.source``, ruling 38: a like, a struggle, a goal). The two quirk
    kinds keep their values, and every label comes from the kind's row of names in
    ``world.secrets.constants``, as ``QuirkKind``'s does."""

    LIKE = QuirkKind.LIKE.value, LIKE_ENTRY_NAMES.singular
    STRUGGLE = QuirkKind.STRUGGLE.value, STRUGGLE_ENTRY_NAMES.singular
    GOAL = "goal", GOAL_ENTRY_NAMES.singular

    @property
    def names(self) -> EntryNames:
        """What people read for this kind: singular, plural and the sentence forms."""
        return ENTRY_KIND_NAMES[self.value]


# The names of each kind of entry, by the kind's stored value. ``QuirkKind.names`` and
# ``EntryKind.names`` read it; a caller holding only the stored value reads it directly.
ENTRY_KIND_NAMES: dict[str, EntryNames] = {
    EntryKind.LIKE.value: LIKE_ENTRY_NAMES,
    EntryKind.STRUGGLE.value: STRUGGLE_ENTRY_NAMES,
    EntryKind.GOAL.value: GOAL_ENTRY_NAMES,
}


# The longest name a quirk may carry, on the model, in the API and in a draft.
QUIRK_NAME_MAX_LENGTH = 200

# The draft key a character creation draft holds its likes and struggles under.
DRAFT_QUIRKS_KEY = "quirks"

# Reveries (#5381 rulings 33 to 41). The numbers a character starts from live on the
# one-row ``QuirkConfig`` (``world.quirks.models``); these are that row's field defaults,
# and what a database with no row reads.
DEFAULT_REVERIE_HELD_LIMIT = 7
DEFAULT_REVERIES_PER_WEEK = 1

# Development from a tagged check (#5381 ruling 53; the card Real Winners Quit: "up to 100
# times the character's level a week"). The default of
# ``QuirkConfig.tagged_development_cap_per_level``: the most development the cards pay one
# character in a game week, for each level of the character, across likes and struggles
# together.
DEFAULT_TAGGED_DEVELOPMENT_CAP_PER_LEVEL = 100

# The crashout (#5381 rulings 25 and 26). The line is the owner's own wording and the only
# thing a player is told: "You become more socially fatigued. <New state>." The new state
# is the fatigue zone's own name (``FatigueZone``), and the word is "mentally" for the
# mental pool. A crashout never lands in the physical pool, so it has no word.
CRASHOUT_LINE = "You become more {pool_word} fatigued. {zone}."
# A crashout that costs no fatigue (a card at -100% on ``crashout/fatigue_percent``) still
# builds Dismay and the card's conditions, and no condition tells its bearer when it is
# applied. The player is then told the second sentence of the line alone: the state.
CRASHOUT_STATE_LINE = "{zone}."
CRASHOUT_POOL_WORDS: dict[str, str] = {
    ActionCategory.SOCIAL: "socially",
    ActionCategory.MENTAL: "mentally",
}

# What the player is told when a reverie is earned, and what ``quirk`` prints for the
# reveries held. PLACEHOLDER wording, the owner's to replace.
REVERIE_EARNED_LINE = "You gain a reverie. {held} of {limit}."
REVERIES_HELD_LINE = "Reveries held: {held} of {limit}."

# A character's second nomination award of a game week (#5381 ruling 50, as the owner
# corrected it on 2026-12-06): the one for nominations of interactions that carry a tagged
# check. It has its own curve, and the default of ``QuirkConfig.tagged_check_first_xp`` is
# the curve's first step. The step is 3 so that a first nomination for a goal or a quirk
# pays what a first nomination of anything pays
# (``world.progression.constants.NOMINATION_FIRST_XP``).
DEFAULT_TAGGED_CHECK_FIRST_XP = 3

# The line of that award. The writer reads it in their own XP record beside the regular
# nomination awards; ``{entry}`` is the kinds of entry the week's nominated rolls were
# about, each with its article (``one_of_entries``: "a like", "a like or a goal"). It never
# names an entry itself, because staff read the XP record and may not read a tag on a very
# private interaction (call 89).
TAGGED_NOMINATION_DESCRIPTION = "Nominated for good RP about {entry}"

# What a card's development for a successful check about a quirk reads as in the
# character's development record (#5381 ruling 53). ``{entry}`` is the quirk's kind with
# its article (``QuirkKind.names.with_article``); a payment to a specialization also names
# it, because the record's own column holds the parent skill.
TAGGED_DEVELOPMENT_DESCRIPTION = "Successful check about {entry}"
TAGGED_DEVELOPMENT_SPECIALIZATION_DESCRIPTION = "Successful check about {entry}: {name}"
