"""Models for the goals system.

A character holds goals, each with a title, a description and points placed on
it. A goal's points add as a bonus when its owner says a check is about that
goal. Only active goals count toward the character's total of goal points; a
completed or retired goal is kept as the record.

Journals track progress against one goal and award XP.

``GoalBonusUsage`` counts the goal bonuses a character has used on a day, which is what
the day's budget is read from.
"""

from typing import ClassVar

from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.goals.constants import GOAL_TITLE_MAX_LENGTH, MIN_ACTIVE_GOAL_POINTS, GoalStatus
from world.secrets.entry_visibility import VisibleEntry

# Lazy model references (Django app_label.ModelName), extracted to satisfy S1192.
CHARACTER_SHEET_MODEL = "arxii.CharacterSheet"


class CharacterGoal(RelatedCacheClearingMixin, VisibleEntry, SharedMemoryModel):
    """
    One goal a character holds, with the points placed on it (#3621, #5381).

    Who can see a goal is the four columns of ``VisibleEntry``, shared with a like and a
    struggle (``world.quirks.models.Quirk``) and written only by
    ``world.secrets.entry_visibility.set_entry_visibility``. This replaces the ruling
    that goals never show publicly (#4106): a goal is private until its player says
    otherwise.

    A character has a total of goal points (30 before any card changes it) to place
    on active goals, and one goal may hold at most the limit for one goal
    (``world.goals.services.validate_goal_points`` checks both). A character's goals
    are one list, numbered in the order they were added (the owner's ruling of
    2026-12-06 removed short term and long term). The bonus on a check is the points
    of the one goal the player names (``world.goals.services.get_goal_bonus``); goals
    never add together. A goal that is not active holds its points as a record and
    counts toward nothing.
    """

    #: Saving or deleting a goal clears the sheet's cached rows
    #: (``CharacterSheet.goal_rows``, ADR-0278, #4106): the sheet read used to prefetch
    #: goals onto the identity-mapped sheet with a ``to_attr``, which Django never
    #: re-fetches once set, so an edited goal kept its old state until a restart.
    related_cache_fields: ClassVar[list[str]] = ["character"]

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="goals",
    )
    title = models.CharField(
        max_length=GOAL_TITLE_MAX_LENGTH,
        help_text="The goal's name, in the player's words.",
    )
    ordinal = models.PositiveSmallIntegerField(
        default=1,
        help_text="The goal's number among the character's goals, so play can say 'goal 3'.",
    )
    points = models.PositiveIntegerField(default=0)
    description = models.TextField(
        blank=True,
        help_text="The goal at length, in the player's words.",
    )
    status = models.CharField(
        max_length=20,
        choices=GoalStatus.choices,
        default=GoalStatus.ACTIVE,
        help_text="Current status of this goal.",
    )
    completed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When this goal was completed (if applicable).",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(VisibleEntry.Meta):
        ordering = ["character_id", "ordinal"]
        constraints = [
            *VisibleEntry.Meta.constraints,
            models.UniqueConstraint(
                fields=["character", "ordinal"],
                name="goal_ordinal_unique_per_character",
            ),
            # An active goal holds points, so a bonus on a check is never 0 (the service
            # and the serializer say the same; this is the table's own guard).
            models.CheckConstraint(
                condition=~models.Q(status=GoalStatus.ACTIVE)
                | models.Q(points__gte=MIN_ACTIVE_GOAL_POINTS),
                name="goal_active_holds_points",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.character} - {self.ordinal} ({self.title}): {self.points}"

    def rumor_words(self) -> tuple[str, str]:
        return self.title, self.description


class GoalJournal(SharedMemoryModel):
    """
    Journal entries about goal progress.

    Writing journal entries awards XP and helps players reflect on
    their character's motivations. For roster characters, journals
    provide continuity for new players. An entry records progress on one
    goal (#5381); an entry that names none is a reflection on no goal, or an
    entry about something another package links to it from its own side (an
    entry about a like or a struggle carries such a link). An entry is about
    at most one thing.
    """

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="goal_journals",
    )
    goal = models.ForeignKey(
        CharacterGoal,
        on_delete=models.RESTRICT,
        related_name="journal_entries",
        null=True,
        blank=True,
        help_text=(
            "The one goal this entry records progress on, when it names one. A goal with "
            "entries is never deleted."
        ),
    )
    title = models.CharField(max_length=200)
    content = models.TextField()
    is_public = models.BooleanField(
        default=False,
        help_text="Public journals can be read by other players.",
    )
    xp_awarded = models.PositiveIntegerField(
        default=0,
        help_text="XP awarded for this journal entry.",
    )
    game_week = models.ForeignKey(
        "arxii.GameWeek",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="goal_journals",
        help_text="GameWeek this entry counted against for the weekly XP cap",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.character} - {self.title}"


class GoalBonusUsage(SharedMemoryModel):
    """How many goal bonuses one character has used on one server date (#5381).

    A character may roll with a goal's bonus a set number of times a day
    (``world.goals.services.get_daily_application_budget``). This row is what that budget
    is counted from: one row for each character sheet, sharing its key, holding the last
    date a bonus was used and how many were used on it. A character who has never used
    one has no row. A count for an earlier date reads as none used today, so nothing
    resets it.

    It is counted from use, not from a record of the roll (the owner's ruling of
    2026-12-06): a roll in an ephemeral scene stores nothing and a roll outside any
    interaction has nothing to hang a record on, and each still uses the day's bonus.
    The row therefore holds no role-play: who, on which date, and how many. It names no
    goal, no roll, no scene and no time of day.

    ``world.goals.services`` is the only writer: ``use_goal_bonus`` counts one and
    ``return_goal_bonus_use`` gives one back for a roll that then did not happen.
    """

    character = models.OneToOneField(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="goal_bonus_usage",
    )
    day = models.DateField(
        help_text="The server date the count is for.",
    )
    used = models.PositiveSmallIntegerField(
        default=0,
        help_text="Goal bonuses the character has used on that date.",
    )

    class Meta:
        verbose_name = "Goal bonus usage"
        verbose_name_plural = "Goal bonus usage"

    def __str__(self) -> str:
        return f"Goal bonuses: {self.character} ({self.used} on {self.day})"
