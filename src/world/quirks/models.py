"""Models for personality quirks and reveries (#5381).

A quirk is a Like or a Struggle a player writes about their own character, in their own
words. It sits beside goals: a player says that a check they are already making is about
one of their quirks, and the quirk never calls for a check of its own. A quirk has no
point value.

A reverie is a small currency a character earns from likes, struggles and goals and spends
to lift the result of a roll one tier. ``ReveriePool`` is how many a character holds,
``ReverieEarning`` is what each source has paid in a game week, and the one-row
``QuirkConfig`` holds the numbers staff tune.

A journal entry about a like or a struggle is a goal journal entry with a
``QuirkJournalLink`` naming the quirk; there is no second journal.

A tagged check is one roll, or one interaction with no roll, that its player said is about
a goal, a like or a struggle (``TaggedCheck``). An action that is declared now and rolled
later keeps what its player chose in a ``StoredCheckContext`` until the roll happens.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.quirks.constants import (
    DEFAULT_REVERIE_HELD_LIMIT,
    DEFAULT_REVERIES_PER_WEEK,
    DEFAULT_TAGGED_CHECK_FIRST_XP,
    DEFAULT_TAGGED_DEVELOPMENT_CAP_PER_LEVEL,
    QUIRK_NAME_MAX_LENGTH,
    EntryKind,
    QuirkKind,
    QuirkStatus,
)
from world.secrets.constants import (
    GOAL_ENTRY_NAMES,
    LIKE_ENTRY_NAMES,
    STRUGGLE_ENTRY_NAMES,
    either_entry_name,
    one_of_entries,
)
from world.secrets.entry_visibility import VisibleEntry

if TYPE_CHECKING:
    from world.checks.models import CheckType

CHARACTER_SHEET_MODEL = "arxii.CharacterSheet"


class Quirk(RelatedCacheClearingMixin, VisibleEntry, SharedMemoryModel):
    """One Like or Struggle a character holds (#5381 rulings 9 to 16).

    A Like is something the character enjoys doing and is invigorated by. A Struggle is
    something that rattles the character or that they find hard to refuse. Both are the
    player's own text: a name and a description of any length.

    Who can see a quirk is the four columns of ``VisibleEntry``, shared with
    ``CharacterGoal`` and written only by
    ``world.secrets.entry_visibility.set_entry_visibility``.
    """

    #: Saving or deleting a quirk clears the sheet's cached rows
    #: (``CharacterSheet.quirk_rows``, ADR-0278), as a goal does for ``goal_rows``.
    related_cache_fields: ClassVar[list[str]] = ["character"]

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="quirks",
    )
    kind = models.CharField(
        max_length=10,
        choices=QuirkKind.choices,
        help_text=f"{one_of_entries(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES).capitalize()}.",
    )
    name = models.CharField(
        max_length=QUIRK_NAME_MAX_LENGTH,
        help_text="The quirk's name, in the player's words.",
    )
    description = models.TextField(
        blank=True,
        help_text="The quirk at length, in the player's words.",
    )
    status = models.CharField(
        max_length=10,
        choices=QuirkStatus.choices,
        default=QuirkStatus.ACTIVE,
        help_text="Active, set aside (inactive) or hidden from the player's own list.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(VisibleEntry.Meta):
        ordering = ["character_id", "kind", "id"]

    def __str__(self) -> str:
        return f"{self.character} - {self.get_kind_display()}: {self.name}"

    def rumor_words(self) -> tuple[str, str]:
        return self.name, self.description


class QuirkJournalLink(SharedMemoryModel):
    """Says that one journal entry is about one like or struggle (#5381).

    A player writes about a like or a struggle as they write about a goal (the owner's
    ruling of 2026-12-06). There is one journal: the entry itself is a ``GoalJournal``
    row, written by ``world.goals.services.log_goal_progress``, which pays the week's
    capped XP for it. This row only says which quirk the entry is about. It lives here
    and points at the entry, so the goals package never depends on quirks (ADR-0010,
    ADR-5381-K).

    An entry is about at most one thing. The entry's own ``goal`` column holds at most one
    goal, and this row shares the entry's key, so an entry has at most one quirk. That an
    entry never has both is kept by the only writer, ``world.quirks.services.
    log_quirk_entry``, which writes an entry that names no goal, and is checked again in
    ``clean``; no database constraint can state a rule across the two tables.

    A quirk with an entry about it is never deleted (``entry_has_record``), and RESTRICT
    holds that at the database, as it does for a ``TaggedCheck``. Deleting the entry takes
    this row with it.
    """

    journal = models.OneToOneField(
        "arxii.GoalJournal",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="quirk_link",
        help_text="The journal entry.",
    )
    # RESTRICT, not CASCADE: a quirk with an entry about it is never deleted. Not PROTECT
    # either, so deleting a character (whose quirks and entries go together) works.
    quirk = models.ForeignKey(
        Quirk,
        on_delete=models.RESTRICT,
        related_name="journal_links",
        help_text=(
            f"The {either_entry_name(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)} the entry is about."
        ),
    )

    class Meta:
        ordering = ["-journal_id"]

    def clean(self) -> None:
        super().clean()
        journal, quirk = self.journal, self.quirk
        if journal.goal_id is not None:
            msg = (
                "This entry is already about "
                f"{GOAL_ENTRY_NAMES.with_article}. An entry is about one thing."
            )
            raise ValidationError(msg)
        if journal.character_id != quirk.character_id:
            msg = "The entry and what it is about belong to different characters."
            raise ValidationError(msg)

    def __str__(self) -> str:
        return f"QuirkJournalLink(journal={self.journal_id}, quirk={self.quirk_id})"


class ReveriePool(SharedMemoryModel):
    """The reveries one character holds (#5381 rulings 33 and 34).

    One row for each character sheet, sharing its key. A character who has never earned a
    reverie has no row and holds none. ``world.quirks.services`` is the only writer:
    ``earn_reverie`` adds one and ``spend_reverie`` takes one, and the count never goes
    below zero. The limit is not stored here; it is ``reverie_limit(sheet)``.
    """

    character = models.OneToOneField(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="reverie_pool",
    )
    held = models.PositiveIntegerField(
        default=0,
        help_text="Reveries the character holds now.",
    )

    def __str__(self) -> str:
        return f"Reveries: {self.character} ({self.held})"


class ReverieEarning(SharedMemoryModel):
    """What one source has paid one character in one game week (#5381 rulings 38 and 39).

    A source is a like, a struggle or a goal. One row for each character, week and source
    makes a payment past the source's weekly count impossible to write unnoticed, and a
    payment can never be booked against another source. The week's total is only ever the
    sum of the three rows: no column holds it. A row is written only when a reverie is
    paid, so an earning refused because the character already holds the limit leaves the
    source open (ruling 41).
    """

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="reverie_earnings",
    )
    game_week = models.ForeignKey(
        "arxii.GameWeek",
        on_delete=models.CASCADE,
        related_name="reverie_earnings",
    )
    source = models.CharField(
        max_length=10,
        choices=EntryKind.choices,
        help_text=(
            "What paid: "
            f"{one_of_entries(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES, GOAL_ENTRY_NAMES)}."
        ),
    )
    count = models.PositiveIntegerField(
        default=0,
        help_text="Reveries this source has paid the character this game week.",
    )

    class Meta:
        ordering = ["-game_week", "character_id", "source"]
        constraints = [
            models.UniqueConstraint(
                fields=["character", "game_week", "source"],
                name="unique_reverie_earning_per_sheet_week_source",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.character} - {self.get_source_display()}: {self.count}"


SINGLETON_PK = 1


class QuirkConfig(SharedMemoryModel):
    """Singleton: the numbers behind reveries, the crashout, the two XP awards and the
    weekly cap on development from a tagged check (#5381).

    One row at pk 1, read through ``get_singleton``, which falls back to the field
    defaults (without saving them) on a database that has no row, as ``FatigueConfig``
    does. A card moves the reverie numbers for one character through the ``reverie``
    levers (``world.mechanics.constants``); this row is what every character starts from.
    """

    reverie_held_limit = models.PositiveSmallIntegerField(
        default=DEFAULT_REVERIE_HELD_LIMIT,
        help_text="The most reveries a character holds, before any card.",
    )
    like_reveries_per_week = models.PositiveSmallIntegerField(
        default=DEFAULT_REVERIES_PER_WEEK,
        help_text=(
            f"Reveries a character's {LIKE_ENTRY_NAMES.plural_lower} pay in a game week, "
            "before any card."
        ),
    )
    struggle_reveries_per_week = models.PositiveSmallIntegerField(
        default=DEFAULT_REVERIES_PER_WEEK,
        help_text=(
            f"Reveries a character's {STRUGGLE_ENTRY_NAMES.plural_lower} pay in a game week, "
            "before any card."
        ),
    )
    goal_reveries_per_week = models.PositiveSmallIntegerField(
        default=DEFAULT_REVERIES_PER_WEEK,
        help_text=(
            f"Reveries written progress on {GOAL_ENTRY_NAMES.with_article} pays in a game week, "
            "before any card."
        ),
    )
    crashout_fatigue = models.PositiveSmallIntegerField(
        default=10,
        help_text="Fatigue a crashout adds, before any card.",
    )
    crashout_dismay = models.PositiveSmallIntegerField(
        default=2,
        help_text="Dismay a crashout adds, before any card.",
    )
    dismay_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The Dismay condition a crashout builds. Empty means a crashout adds none.",
    )
    goal_completion_xp = models.PositiveSmallIntegerField(
        default=10,
        help_text="XP for the first goal a character completes in a calendar month.",
    )
    tagged_check_first_xp = models.PositiveSmallIntegerField(
        default=DEFAULT_TAGGED_CHECK_FIRST_XP,
        help_text=(
            "XP for the first person in a game week who nominates a character's interaction "
            f"with a check tagged with {LIKE_ENTRY_NAMES.with_article}, "
            f"{STRUGGLE_ENTRY_NAMES.lower} or {GOAL_ENTRY_NAMES.lower}. Each tier of people "
            "after that adds 1, as for nominations in general."
        ),
    )
    tagged_development_cap_per_level = models.PositiveIntegerField(
        default=DEFAULT_TAGGED_DEVELOPMENT_CAP_PER_LEVEL,
        help_text=(
            "The most development a character's cards pay in a game week for successful "
            f"checks about {one_of_entries(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)}, "
            "for each level of the character."
        ),
    )

    class Meta:
        verbose_name = "Quirk config"
        verbose_name_plural = "Quirk config"

    @classmethod
    def get_singleton(cls) -> QuirkConfig:
        """The row at pk 1, or an unsaved row of the field defaults when a database has none.

        Never writes: the numbers are read on paths that must create nothing (a page asking
        how many reveries a character holds), and the defaults are the shipped numbers, so a
        database without the row reads what a seeded one does.
        """
        try:
            return cls.objects.get(pk=SINGLETON_PK)
        except cls.DoesNotExist:
            return cls(pk=SINGLETON_PK)

    def __str__(self) -> str:
        return (
            f"Quirk config ({self.reverie_held_limit} reveries held, "
            f"crashout {self.crashout_fatigue} fatigue)"
        )


class TaggedCheck(SharedMemoryModel):
    """One roll, or one interaction with no roll, its player said is about an entry (#5381).

    Written by ``world.quirks.check_context.settle_check_context`` once a roll has its
    result, and by ``tag_interaction`` for an interaction that rolled nothing (rulings 22
    and 52, calls 89 and 95). It is the record of an entry: a goal or a quirk finds every
    interaction it was used on through it, and an entry with one is never deleted
    (``entry_has_record``).

    The roll itself is not copied here. ``consequence_outcome`` is the stored roll (its
    check, its modifiers), and ``recorded_act`` is the act the same roll wrote for a
    resonance mark, when it wrote one. Not every roll path stores its roll (a cast in a
    scene and a mission step store none), and a stored roll can be deleted, so the row
    keeps the two facts its readers need: ``outcome``, the roll's final result tier, for
    every reader of a record, and ``check_type``, the check that was rolled, for the weekly
    run that pays development to the skill a successful roll checked
    (``world.quirks.rewards``). A tag with no roll has none of the four, and holds its own
    link to the interaction. A row with neither a goal nor a quirk records a reverie spent
    on a roll that carried no tag.

    ``development_settled`` is set by that weekly run on every row of the week it has
    read, whether or not the row paid anything, so a second run pays nothing.

    Nothing is written in an ephemeral scene, whose interactions are never stored. Who may
    read a row is decided in ``world.quirks.readers``: the player, and staff unless the
    interaction is very private.
    """

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="tagged_checks",
        help_text="The character who rolled, or who wrote the interaction.",
    )
    # RESTRICT, not CASCADE: an entry with a record is never deleted. Not PROTECT either,
    # so deleting a character (whose entries and records go together) works.
    goal = models.ForeignKey(
        "arxii.CharacterGoal",
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="tagged_checks",
        help_text="The goal this was about, when it named one.",
    )
    quirk = models.ForeignKey(
        Quirk,
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="tagged_checks",
        help_text=(
            f"The {either_entry_name(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)} this was about, "
            "when it named one."
        ),
    )
    consequence_outcome = models.ForeignKey(
        "arxii.ConsequenceOutcome",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tagged_checks",
        help_text="The stored roll. Empty for a tag on an interaction with no roll.",
    )
    outcome = models.ForeignKey(
        "arxii.CheckOutcome",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text=(
            "The roll's final result tier, after any lift. Empty for a tag on an "
            "interaction with no roll, and for a roll that found no result chart."
        ),
    )
    check_type = models.ForeignKey(
        "arxii.CheckType",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "The check the roll made. Its skills and specializations are what a card's "
            "development for a successful check is paid to. Empty for a tag on an "
            "interaction with no roll."
        ),
    )
    # Interaction is partitioned with a composite primary key, so the database holds no
    # constraint on this link; the timestamp companion is the other half of that key, as
    # on ``ConsequenceOutcome``. The link goes NULL if the writer deletes the pose, and the
    # record stays.
    interaction = models.ForeignKey(
        "arxii.Interaction",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_constraint=False,
        related_name="tagged_checks",
        help_text="The interaction the roll or the tag belongs to.",
    )
    interaction_timestamp = models.DateTimeField(
        null=True,
        blank=True,
        help_text="The interaction's timestamp, the other half of its partition key.",
    )
    recorded_act = models.ForeignKey(
        "arxii.RecordedAct",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tagged_checks",
        help_text="The act the same roll recorded for a resonance mark, when it did.",
    )
    goal_bonus = models.PositiveIntegerField(
        default=0,
        help_text=(
            "The goal's bonus this roll was made with. 0 when the day's budget was already "
            "used. The budget is counted from use (GoalBonusUsage), not from these rows."
        ),
    )
    reverie_spent = models.BooleanField(
        default=False,
        help_text="Whether a reverie was taken for this roll.",
    )
    note = models.TextField(
        blank=True,
        help_text="What the player wrote about this use, in their own words.",
    )
    game_week = models.ForeignKey(
        "arxii.GameWeek",
        on_delete=models.PROTECT,
        related_name="tagged_checks",
        help_text="The game week it happened in, for the weekly run.",
    )
    development_settled = models.BooleanField(
        default=False,
        help_text=(
            "Set by the weekly run once it has read this row for the development a card "
            "pays, whether or not the row paid any."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            # The day's goal bonus draws and a character's record, newest first.
            models.Index(fields=["character", "created_at"], name="tagged_check_sheet_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                check=Q(goal__isnull=False) | Q(quirk__isnull=False) | Q(reverie_spent=True),
                name="tagged_check_records_something",
            ),
            models.CheckConstraint(
                check=Q(interaction__isnull=True) | Q(interaction_timestamp__isnull=False),
                name="tagged_check_interaction_has_timestamp",
            ),
            # A bonus is only ever a goal's.
            models.CheckConstraint(
                check=Q(goal_bonus=0) | Q(goal__isnull=False),
                name="tagged_check_bonus_needs_goal",
            ),
        ]

    @property
    def rolled_check(self) -> CheckType | None:
        """The check this record's roll made, for a reader that names it.

        The record's own ``check_type`` first: every roll path fills it, and a cast in a
        scene and a mission step store no roll to read it from. A record that names none
        reads the stored roll's check. None for a tag on an interaction with no roll.
        """
        if self.check_type is not None:
            return self.check_type
        if self.consequence_outcome is not None:
            return self.consequence_outcome.check_type
        return None

    def save(self, *args: object, **kwargs: object) -> None:
        super().save(*args, **kwargs)
        self._clear_interaction_cache(self.interaction_id)

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        interaction_id = self.interaction_id
        result = super().delete(*args, **kwargs)
        self._clear_interaction_cache(interaction_id)
        return result

    @staticmethod
    def _clear_interaction_cache(interaction_id: int | None) -> None:
        """Drop the linked Interaction's cached records, so its next read reloads them."""
        from evennia_extensions.cached_property import pop_cached_rows  # noqa: PLC0415
        from world.scenes.models import Interaction  # noqa: PLC0415

        pop_cached_rows(Interaction, interaction_id, "cached_tagged_checks")

    def __str__(self) -> str:
        about = ", ".join(str(part) for part in (self.goal_id, self.quirk_id) if part is not None)
        return f"TaggedCheck(sheet={self.character_id}, about={about or 'a reverie'})"


class StoredCheckContext(SharedMemoryModel):
    """What a player chose for a roll that has not happened yet (#5381 step 3).

    A scene action waits for its target to answer and a combat action waits for the round
    to resolve. This row carries the goal, the like or struggle and "spend a reverie" from
    the declaration to the roll. ``world.quirks.check_context.open_stored_check_context``
    reads it when the roll happens and deletes it, so one stored action is one tagged
    check, on its first roll, however many targets it has. The reverie is taken then, not
    when the action is declared.

    Exactly one of the two stored actions is set. The row lives here and points at them,
    so neither scenes nor combat depends on quirks.
    """

    scene_action_request = models.OneToOneField(
        "arxii.SceneActionRequest",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="stored_check_context",
    )
    combat_round_action = models.OneToOneField(
        "arxii.CombatRoundAction",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="stored_check_context",
    )
    # CASCADE: an entry deleted before the roll takes its waiting tag with it. Only a
    # ``TaggedCheck`` is a record.
    goal = models.ForeignKey(
        "arxii.CharacterGoal",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="+",
    )
    quirk = models.ForeignKey(
        Quirk,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="+",
    )
    spend_reverie = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=(
                    Q(scene_action_request__isnull=False, combat_round_action__isnull=True)
                    | Q(scene_action_request__isnull=True, combat_round_action__isnull=False)
                ),
                name="stored_check_context_one_action",
            ),
        ]

    def __str__(self) -> str:
        action = self.scene_action_request_id or self.combat_round_action_id
        return f"StoredCheckContext(action={action})"
