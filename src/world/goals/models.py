"""Models for the goals system.

A character holds goals, each with a title, a description and points placed on
it. A goal's points add as a bonus when its owner says a check is about that
goal. Only active goals count toward the character's total of goal points; a
completed or retired goal is kept as the record.

Journals track progress against one goal and award XP.
"""

from typing import ClassVar

from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.goals.constants import GOAL_TITLE_MAX_LENGTH, GoalHorizon, GoalStatus
from world.secrets.entry_visibility import VisibleEntry

# Lazy model references (Django app_label.ModelName), extracted to satisfy S1192.
CHARACTER_SHEET_MODEL = "arxii.CharacterSheet"


class CharacterGoal(RelatedCacheClearingMixin, VisibleEntry, SharedMemoryModel):
    """
    One goal a character holds, with the points placed on it (#3621, #5381).

    Who can see a goal is the four columns of ``VisibleEntry``, shared with a like and a
    hang-up (``world.quirks.models.Quirk``) and written only by
    ``world.secrets.entry_visibility.set_entry_visibility``. This replaces the ruling
    that goals never show publicly (#4106): a goal is private until its player says
    otherwise.

    A character has a total of goal points (30 before any card changes it) to place
    on active goals, and one goal may hold at most the limit for one goal
    (``world.goals.services.validate_goal_points`` checks both). Goals are numbered
    within short term and long term. The bonus on a check is the points of the one
    goal the player names (``world.goals.services.get_goal_bonus``); goals never
    add together. A goal that is not active holds its points as a record and counts
    toward nothing.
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
    horizon = models.CharField(
        max_length=10,
        choices=GoalHorizon.choices,
        default=GoalHorizon.SHORT_TERM,
        help_text="Short term or long term (#3621).",
    )
    ordinal = models.PositiveSmallIntegerField(
        default=1,
        help_text=(
            "The goal's number within its horizon, so play can say 'my third short term goal'."
        ),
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
        ordering = ["character_id", "horizon", "ordinal"]
        constraints = [
            *VisibleEntry.Meta.constraints,
            models.UniqueConstraint(
                fields=["character", "horizon", "ordinal"],
                name="goal_ordinal_unique_per_horizon",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"{self.character} - {self.get_horizon_display()} {self.ordinal} "
            f"({self.title}): {self.points}"
        )

    def rumor_words(self) -> tuple[str, str]:
        return self.title, self.description


class GoalJournal(SharedMemoryModel):
    """
    Journal entries about goal progress.

    Writing journal entries awards XP and helps players reflect on
    their character's motivations. For roster characters, journals
    provide continuity for new players. An entry records progress on one
    goal (#5381); an entry that names none is a reflection on no goal.
    """

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="goal_journals",
    )
    goal = models.ForeignKey(
        CharacterGoal,
        on_delete=models.SET_NULL,
        related_name="journal_entries",
        null=True,
        blank=True,
        help_text="The one goal this entry records progress on, when it names one.",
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


class GoalApplication(SharedMemoryModel):
    """One owner-claimed use of a goal on a check (#940).

    Per Apostate's ruling: the goal OWNER decides whether their goal
    applies — the limiter is frequency, not alignment policing. Scarcity
    (one application per cron day by default, more via distinctions) makes
    the claimed context flavor. This row is the budget ledger.
    """

    goal = models.ForeignKey(
        CharacterGoal,
        on_delete=models.CASCADE,
        related_name="applications",
    )
    bonus_granted = models.PositiveIntegerField(
        help_text="The goal bonus that was fed into the check's extra_modifiers."
    )
    context = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="The owner's claimed framing (flavor by design).",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"GoalApplication({self.goal_id}: +{self.bonus_granted})"
