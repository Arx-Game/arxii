"""Constants for personality quirks (#5381)."""

from django.db import models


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


# The longest name a quirk may carry, on the model, in the API and in a draft.
QUIRK_NAME_MAX_LENGTH = 200

# The draft key a character creation draft holds its likes and hang-ups under.
DRAFT_QUIRKS_KEY = "quirks"
