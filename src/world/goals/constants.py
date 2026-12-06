"""Constants for the goals system."""

from django.db import models


class GoalStatus(models.TextChoices):
    """Status of a character goal."""

    ACTIVE = "active", "Active"
    INACTIVE = "inactive", "Inactive"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"
    ABANDONED = "abandoned", "Abandoned"


# XP for the 1st/2nd/3rd goal-progress log each game week; nothing after that.
# Mirrors the shape of world.journals JOURNAL_POST_XP ([5, 2, 1]) with lower values —
# a goal log is a lighter act than a journal post, and 1 XP is the amount this
# surface has always claimed to award.
GOAL_LOG_XP = [1, 1, 1]

# What a paid journal entry reads as in the writer's XP record. An entry that names a
# goal is progress on it. An entry that names none is a reflection, or an entry about
# something another package links to it (a like or a struggle); its line names nothing,
# because staff read the XP record and such an entry may be about a private thing.
GOAL_LOG_XP_DESCRIPTION = "Goal progress: {title}"
JOURNAL_ENTRY_XP_DESCRIPTION = "Journal entry: {title}"

# The longest title a goal may carry, on the model, in the API and in a draft.
GOAL_TITLE_MAX_LENGTH = 200

# Goal points (#5381). A character has this many to place on active goals, and one goal
# may hold at most the limit; a card moves either number through its lever
# (``world.goals.services.get_total_goal_points`` / ``get_goal_point_limit``).
DEFAULT_GOAL_POINTS = 30
DEFAULT_GOAL_POINT_LIMIT = 30
# An active goal holds a positive whole number of points (owner ruling 2026-12-05).
MIN_ACTIVE_GOAL_POINTS = 1

# The first goal a character completes in a calendar month of real time pays XP; later
# completions that month pay none (#5381 ruling 48). The amount is
# ``QuirkConfig.goal_completion_xp`` (10, ``world.quirks.models``). The message is the
# owner's, with the amount paid in the place of his "10".
GOAL_COMPLETION_XP_MESSAGE = "You completed a goal for the month. Hurray! {xp} xp awarded."

# Per-day budget of goal bonus draws (#940): base 1, raised by a card through the
# goal_points/applications_per_day lever.
DEFAULT_APPLICATIONS_PER_DAY = 1

# The statuses a player's own edit may reach: an active goal, or an inactive one being
# taken up again. A completed, failed or abandoned goal is a record and is not edited.
EDITABLE_GOAL_STATUSES: frozenset[str] = frozenset({GoalStatus.ACTIVE, GoalStatus.INACTIVE})
