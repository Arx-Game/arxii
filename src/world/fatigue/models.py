from django.core.validators import MaxValueValidator
from django.db import models

from actions.constants import ActionCategory
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.table_cache import TableCachedModel
from world.character_sheets.models import CharacterSheet
from world.fatigue.constants import EffortLevel


class FatiguePool(SharedMemoryModel):
    """Tracks three independent fatigue pools per character.

    Fatigue accumulates from 0 upward as actions are performed.
    Higher values = more tired. Capacity is calculated dynamically
    from the character's endurance stats.

    Fatigue comes back three ways (#5381): a share of capacity every 8 in-character
    hours, the first Sleep of an in-character day, and Rest. ``last_sleep_wipe_ic_date``
    is how "the first Sleep of an in-character day" is known.
    """

    character_sheet = models.OneToOneField(
        CharacterSheet,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="fatigue",
    )
    physical_current = models.PositiveIntegerField(default=0)
    social_current = models.PositiveIntegerField(default=0)
    mental_current = models.PositiveIntegerField(default=0)
    last_sleep_wipe_ic_date = models.DateField(
        null=True,
        blank=True,
        help_text=(
            "The in-character date on which Sleep last wiped this character's fatigue. "
            "Sleep wipes fatigue once on each in-character date; empty until the first wipe."
        ),
    )

    VALID_CATEGORIES = {c.value for c in ActionCategory}

    def get_current(self, category: str) -> int:
        """Get current fatigue for a category."""
        if category not in self.VALID_CATEGORIES:
            msg = f"Invalid fatigue category: {category!r}"
            raise ValueError(msg)
        field_map = {
            "physical": self.physical_current,
            "social": self.social_current,
            "mental": self.mental_current,
        }
        return field_map[category]

    def set_current(self, category: str, value: int) -> None:
        """Set current fatigue for a category."""
        if category not in self.VALID_CATEGORIES:
            msg = f"Invalid fatigue category: {category!r}"
            raise ValueError(msg)
        field_name = f"{category}_current"
        setattr(self, field_name, max(0, value))

    def __str__(self) -> str:
        return (
            f"Fatigue: {self.character_sheet}"
            f" (P:{self.physical_current} S:{self.social_current} M:{self.mental_current})"
        )


SINGLETON_PK = 1


class FatigueConfig(SharedMemoryModel):
    """Singleton: the stat terms of fatigue capacity, and how fatigue comes back (#5093, #5381).

    Capacity works like health: partly from stats, plus a per-level bonus. This row holds the
    stat terms (a stamina-like endurance stat and willpower, each counted per 10 points of the
    stat, #5091); the per-level bonus is the ``FATIGUE_LEVEL_BONUS`` lane's
    ``ModifierLevelBaseline`` rows, which add nothing until staff author them. It also holds
    the share of capacity a character regains every 8 in-character hours and what Rest costs
    in action points (#5381). One row at pk 1, read through ``get_singleton``, which falls
    back to the field defaults (without saving them) on a database that has no row.
    """

    stat_multiplier = models.PositiveSmallIntegerField(
        default=10,
        help_text=(
            "Fatigue capacity each 10 points of the category's endurance stat (stamina for "
            "physical, composure for social, stability for mental) gives."
        ),
    )
    willpower_multiplier = models.PositiveSmallIntegerField(
        default=3,
        help_text="Fatigue capacity each 10 points of willpower gives, in every category.",
    )
    regain_percent = models.PositiveSmallIntegerField(
        default=30,
        validators=[MaxValueValidator(100)],
        help_text=(
            "Percent of each pool's capacity a character regains every 8 in-character "
            "hours, rounded down, before any card or condition changes it."
        ),
    )
    rest_ap_cost = models.PositiveSmallIntegerField(
        default=25,
        help_text="Action points one Rest costs. A Rest wipes fatigue and has no daily limit.",
    )

    class Meta:
        verbose_name = "Fatigue config"
        verbose_name_plural = "Fatigue config"

    @classmethod
    def get_singleton(cls) -> "FatigueConfig":
        """The row at pk 1, or an unsaved row of the field defaults when a database has none.

        Never writes: capacity is read on paths that must create nothing (the read-only
        fatigue zone behind movement inspection), and the defaults are the shipped terms, so
        a database without the row reads the same numbers a seeded one does.
        """
        try:
            return cls.objects.get(pk=SINGLETON_PK)
        except cls.DoesNotExist:
            return cls(pk=SINGLETON_PK)

    def __str__(self) -> str:
        return (
            f"Fatigue config (stat x{self.stat_multiplier}, "
            f"willpower x{self.willpower_multiplier}, regain {self.regain_percent}%, "
            f"rest {self.rest_ap_cost} AP)"
        )


class EffortCheckModifier(TableCachedModel, SharedMemoryModel):
    """What a check at one effort level adds to its roll, in percent of a rank (#5350, #6099).

    One row per effort level. The resolver adds it once, inside the check, whenever the
    caller names an effort level. A level with no row is a configuration error, not a zero.
    The numbers are placeholders that staff tune.
    """

    effort_level = models.CharField(
        max_length=20,
        choices=EffortLevel.choices,
        unique=True,
        help_text="The effort level this modifier belongs to.",
    )
    modifier_value = models.IntegerField(
        help_text="Percent of a rank a check at this effort adds, read at the level of whoever "
        "rolls. 40 is 40% of a rank. A negative number is a penalty.",
    )

    class Meta:
        ordering = ["effort_level"]
        verbose_name = "Effort check modifier"
        verbose_name_plural = "Effort check modifiers"

    def __str__(self) -> str:
        return f"{self.effort_level}: {self.modifier_value:+d}"
