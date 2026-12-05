"""Constants for personality quirks (#5381)."""

from django.db import models

from actions.constants import ActionCategory


class QuirkKind(models.TextChoices):
    """A quirk is a Like or a Hang-up (#5381 ruling 9).

    The negative quirk is a Hang-up, never a "struggle": #5357 owns that word for
    breaking free of a condition (ruling 10).
    """

    LIKE = "like", "Like"
    HANG_UP = "hang_up", "Hang-up"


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
    """Which kind of entry a row is, where likes, hang-ups and goals share one column
    (#5381): the sheet's "known for" list, and the source of a reverie earning
    (``ReverieEarning.source``, ruling 38: a like, a hang-up, a goal). The two quirk
    kinds keep their values."""

    LIKE = "like", "Like"
    HANG_UP = "hang_up", "Hang-up"
    GOAL = "goal", "Goal"


# The longest name a quirk may carry, on the model, in the API and in a draft.
QUIRK_NAME_MAX_LENGTH = 200

# The draft key a character creation draft holds its likes and hang-ups under.
DRAFT_QUIRKS_KEY = "quirks"

# Reveries (#5381 rulings 33 to 41). The numbers a character starts from live on the
# one-row ``QuirkConfig`` (``world.quirks.models``); these are that row's field defaults,
# and what a database with no row reads.
DEFAULT_REVERIE_HELD_LIMIT = 7
DEFAULT_REVERIES_PER_WEEK = 1

# Development from a tagged check (#5381 ruling 53; the card Real Winners Quit: "up to 100
# times the character's level a week"). The default of
# ``QuirkConfig.tagged_development_cap_per_level``: the most development the cards pay one
# character in a game week, for each level of the character, across likes and hang-ups
# together.
DEFAULT_TAGGED_DEVELOPMENT_CAP_PER_LEVEL = 100

# The crashout (#5381 rulings 25 and 26). The line is the owner's own wording and the only
# thing a player is told: "You become more socially fatigued. <New state>." The new state
# is the fatigue zone's own name (``FatigueZone``), and the word is "mentally" for the
# mental pool. A crashout never lands in the physical pool, so it has no word.
CRASHOUT_LINE = "You become more {pool_word} fatigued. {zone}."
CRASHOUT_POOL_WORDS: dict[str, str] = {
    ActionCategory.SOCIAL: "socially",
    ActionCategory.MENTAL: "mentally",
}

# The second XP award of a nominated interaction that carries a tagged check (#5381 ruling
# 50, call 93 as extended on 2026-12-05). The writer reads it in their own XP record beside
# the nomination's awards; ``{entry}`` is the entry's kind in small letters ("like",
# "hang-up", "goal"). It never names the entry itself, because staff read the XP record and
# may not read a tag on a very private interaction (call 89).
TAGGED_NOMINATION_DESCRIPTION = "Nominated for good RP about a {entry}"

# What a card's development for a successful check about a like or a hang-up reads as in
# the character's development record (#5381 ruling 53). ``{entry}`` is the quirk's kind in
# small letters; a payment to a specialization also names it, because the record's own
# column holds the parent skill.
TAGGED_DEVELOPMENT_DESCRIPTION = "Successful check about a {entry}"
TAGGED_DEVELOPMENT_SPECIALIZATION_DESCRIPTION = "Successful check about a {entry}: {name}"
