"""Models for the game clock system."""

from datetime import datetime, timedelta

from django.db import models
from django.utils import timezone
from evennia.accounts.models import AccountDB

from core.managers import ArxSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from world.game_clock.constants import DEFAULT_TIME_RATIO, ClockChange


class GameClock(SharedMemoryModel):
    """Singleton model tracking the IC-to-real-time mapping.

    IC time is derived from a fixed anchor point plus elapsed real time
    multiplied by the time ratio. Pausing freezes IC time at the anchor.

    Uses SharedMemoryModel to cache the singleton in-process, since this
    model is read on nearly every IC time query but rarely modified.
    """

    objects = ArxSharedMemoryManager()

    anchor_real_time = models.DateTimeField(
        help_text="Real-world timestamp when the clock was last set."
    )
    anchor_ic_time = models.DateTimeField(
        help_text="IC datetime corresponding to anchor_real_time."
    )
    time_ratio = models.FloatField(
        default=DEFAULT_TIME_RATIO,
        help_text="IC seconds per real second.",
    )
    paused = models.BooleanField(
        default=False,
        help_text="When True, IC time is frozen at anchor_ic_time.",
    )

    class Meta:
        verbose_name = "Game Clock"
        verbose_name_plural = "Game Clock"

    SINGLETON_PK = 1

    def save(self, *args: object, **kwargs: object) -> None:
        """Enforce singleton — always writes to SINGLETON_PK."""
        self.pk = self.SINGLETON_PK
        # SharedMemoryModel sets force_insert on first save; switch to update
        # if the row already exists.
        if kwargs.get("force_insert") and GameClock.objects.filter(pk=self.SINGLETON_PK).exists():
            kwargs["force_insert"] = False
            kwargs["force_update"] = True
        super().save(*args, **kwargs)  # type: ignore[arg-type]

    @classmethod
    def get_active(cls) -> "GameClock | None":
        """Return the singleton GameClock instance, or None if not yet created."""
        return cls.objects.cached_singleton()

    def get_ic_now(self, *, real_now: datetime | None = None) -> datetime:
        """Derive the current IC datetime from the anchor and elapsed real time.

        Only the present and the future can be read this way: the anchor moves at every
        change of the clock, so a past moment converted through it gives a date the clock
        never showed. For the time since a stored moment, use ``get_ic_elapsed``.

        Args:
            real_now: Override for the current real time (keyword-only, for testing).

        Returns:
            The current IC datetime.
        """
        if self.paused:
            return self.anchor_ic_time

        if real_now is None:
            real_now = timezone.now()

        elapsed_real: timedelta = real_now - self.anchor_real_time
        elapsed_ic = timedelta(seconds=elapsed_real.total_seconds() * self.time_ratio)
        return self.anchor_ic_time + elapsed_ic

    def get_ic_elapsed(self, start: datetime, end: datetime) -> timedelta:
        """In-game time that passed between two real moments, whatever staff did to the
        clock in between (#5674).

        A pause counts nothing, and every other stretch counts at the speed the clock had
        then. A change of date counts nothing either: the years it skips, or goes back
        over, are not time that passed. Zero when ``end`` is not after ``start``.

        The changes are read from ``GameClockHistory``, latest first, each one telling the
        state before it. Creating a clock writes no row, so the oldest row (or, with none,
        the clock itself) also answers for every moment before it.
        """
        seconds = 0.0
        until = end
        ratio, paused = self.time_ratio, self.paused
        for change in sorted(
            GameClockHistory.objects.cached_all(),
            key=lambda row: (row.new_anchor_real_time, row.pk),
            reverse=True,
        ):
            changed_at = change.new_anchor_real_time
            if changed_at <= start:
                break
            if changed_at < until:
                if not paused:
                    seconds += (until - changed_at).total_seconds() * ratio
                until = changed_at
            ratio = change.old_time_ratio
            # Only these two start or stop the clock: a new speed or date leaves it as it was.
            # A row from before the kind was stored (#5248) is read as one of the latter.
            if change.change in (ClockChange.PAUSED, ClockChange.RESUMED):
                paused = change.change == ClockChange.RESUMED
        if until > start and not paused:
            seconds += (until - start).total_seconds() * ratio
        return timedelta(seconds=seconds)

    def __str__(self) -> str:
        state = "paused" if self.paused else "running"
        return f"GameClock (ratio={self.time_ratio}, {state})"


class GameClockHistory(SharedMemoryModel):
    """Every change to the GameClock: staff's audit log, and what
    ``GameClock.get_ic_elapsed`` reads to count time across changes (#5674). A clock
    changed without a row here counts the wrong time, so only the clock services change it.
    """

    changed_by = models.ForeignKey(
        AccountDB,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Account that made the change.",
    )
    changed_at = models.DateTimeField(
        auto_now_add=True,
        help_text="When the change was made.",
    )

    old_anchor_real_time = models.DateTimeField()
    old_anchor_ic_time = models.DateTimeField()
    old_time_ratio = models.FloatField()

    new_anchor_real_time = models.DateTimeField()
    new_anchor_ic_time = models.DateTimeField()
    new_time_ratio = models.FloatField()

    reason = models.TextField(blank=True, default="")
    change = models.CharField(
        max_length=20,
        choices=ClockChange.choices,
        blank=True,
        default="",
        help_text=(
            "The kind of change (#5248). The anchors and ratios alone cannot tell a pause "
            "from a change of date. Blank on rows written before the kind was recorded."
        ),
    )
    birth_year_shift = models.IntegerField(
        default=0,
        help_text=(
            "Years added to every character's birth year by this change, so their ages "
            "stayed as they were. Zero unless the date was set with ages kept. Subtract it "
            "to undo the change by hand."
        ),
    )

    class Meta:
        verbose_name = "Game Clock History"
        verbose_name_plural = "Game Clock History"

    def __str__(self) -> str:
        return f"Clock change at {self.changed_at}"


class ScheduledTaskRecord(SharedMemoryModel):
    """Tracks when each periodic task was last run."""

    task_key = models.CharField(
        max_length=100,
        unique=True,
        help_text="String identifier for the periodic task.",
    )
    last_run_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Real time when this task last completed.",
    )
    last_ic_run_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="IC time of last run (for IC-frequency tasks).",
    )
    enabled = models.BooleanField(
        default=True,
        help_text="Staff can disable individual tasks.",
    )

    class Meta:
        verbose_name = "Scheduled Task"

    def __str__(self) -> str:
        status = "enabled" if self.enabled else "disabled"
        return f"{self.task_key} ({status})"


class GameSeason(SharedMemoryModel):
    """A meta-game season (narrative arc).

    Stub model for future expansion. Seasons group game weeks into
    larger narrative units (like TV seasons). Week numbers reset to 1
    at the start of each season.
    """

    number = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=100, blank=True)

    class Meta:
        pass

    def __str__(self) -> str:
        return self.name or f"Season {self.number}"


class GameWeek(SharedMemoryModel):
    """A tracked game week.

    Created by the weekly rollover cron. Week numbers increment within
    a season. ``started_at`` and ``ended_at`` record the real-world time
    range this week covered — gaps in real time (downtime) simply don't
    map to any game week.

    All weekly systems (votes, random scenes, skill development, etc.)
    FK to this model instead of storing raw dates.
    """

    number = models.PositiveIntegerField(
        help_text="Week number within its season (resets on new season)",
    )
    season = models.ForeignKey(
        GameSeason,
        on_delete=models.PROTECT,
        related_name="weeks",
    )
    started_at = models.DateTimeField(
        help_text="Real-world time when this week began (cron creation time)",
    )
    ended_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Real-world time when this week ended (next cron run)",
    )
    is_current = models.BooleanField(
        default=False,
        db_index=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["season", "number"],
                name="unique_week_per_season",
            ),
            models.UniqueConstraint(
                fields=["is_current"],
                condition=models.Q(is_current=True),
                name="unique_current_game_week",
            ),
        ]

    def __str__(self) -> str:
        return f"S{self.season.number} Week {self.number}"

    @classmethod
    def get_current(cls) -> "GameWeek | None":
        """Return the current game week, or None if none exists."""
        return cls.objects.filter(is_current=True).first()
