"""
Skills System Models

Skills (a proxy of Trait, #5008) and specializations for character abilities.
"""

from typing import ClassVar

from django.db import models

from core.managers import ArxSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from world.traits.models import Trait, TraitType

# Lazy model references (Django app_label.ModelName), extracted to satisfy S1192.
CHARACTER_SHEET_MODEL = "arxii.CharacterSheet"


class SkillManager(NaturalKeyManager):
    """Only skill-type traits (#5008).

    ``Skill`` shares ``Trait``'s identity map and natural-key index, so the cache
    fast paths are rechecked or delegated to ``Trait``'s manager: a cached stat must
    not come back from ``Skill.objects.get(pk=...)``, and warming the index through
    this manager must not leave it holding skills alone.
    """

    def get_queryset(self):
        return super().get_queryset().filter(trait_type=TraitType.SKILL)

    def get(self, *args, **kwargs):
        instance = super().get(*args, **kwargs)
        if instance.trait_type != TraitType.SKILL:
            msg = "Skill matching query does not exist."
            raise self.model.DoesNotExist(msg)
        return instance

    def get_by_natural_key(self, *args):
        try:
            trait = Trait.objects.get_by_natural_key(*args)
        except Trait.DoesNotExist as exc:
            msg = f"Skill matching natural key {args!r} does not exist."
            raise self.model.DoesNotExist(msg) from exc
        if trait.trait_type != TraitType.SKILL:
            msg = f"Skill matching natural key {args!r} does not exist."
            raise self.model.DoesNotExist(msg)
        return trait

    def warm_lookup_table(self) -> None:
        Trait.objects.warm_lookup_table()

    def cached_all(self) -> list:
        return [
            trait for trait in Trait.objects.cached_all() if trait.trait_type == TraitType.SKILL
        ]


class Skill(Trait):
    """
    A skill: a Trait whose ``trait_type`` is SKILL, seen through a proxy (#5008, #5015).

    No table of its own. Skills are broad categories (Melee Combat, Persuasion) that can
    have specializations underneath them; the tooltip, sheet order and active flag are
    the trait's own fields. Every FK to a skill points here. The identity map is
    ``Trait``'s, so a row read through ``Skill`` may be the cached ``Trait`` instance:
    put behaviour a skill needs on ``Trait``, not here, and never ask
    ``isinstance(row, Skill)`` (#5828).
    """

    objects = SkillManager()

    class Meta:
        proxy = True

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs) -> None:
        # Only on create: the shared identity map can hand this class to a Trait page
        # retyping an existing row, and that change must stand.
        if self._state.adding:
            self.trait_type = TraitType.SKILL
        super().save(*args, **kwargs)


class Specialization(NaturalKeyMixin, SharedMemoryModel):
    """
    Specialization under a parent skill.

    Specializations are specific applications of a skill (e.g., Swords under
    Melee Combat) that stack with the parent when applicable.

    Carries `NaturalKeyMixin` (#3006 task 6b): the key is `(parent_skill, name)`,
    the existing `unique_together` below — no schema change needed. Required so
    `CraftingRecipe.specialization` — an FK-by-name value in lore-authored
    crafting fixtures — can resolve at content-load time instead of crashing
    `_resolve_natural_key_fields` with a missing `get_by_natural_key`.
    """

    name = models.CharField(
        max_length=100,
        help_text="Specialization name (e.g., 'Swords', 'Seduction')",
    )
    parent_skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        related_name="specializations",
        help_text="The parent skill this specialization belongs to",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of what this specialization covers",
    )
    tooltip = models.TextField(
        blank=True,
        help_text="Short description shown on hover in UI",
    )
    display_order = models.PositiveSmallIntegerField(
        default=0,
        help_text="Order for display within parent skill",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Whether this specialization is available for use",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["parent_skill", "name"]
        dependencies = ["arxii.Skill"]

    class Meta:
        unique_together = ["parent_skill", "name"]

    def __str__(self):
        return f"{self.parent_name}: {self.name}"

    @property
    def parent_name(self) -> str:
        """Parent skill name for display."""
        return self.parent_skill.name


class CharacterSpecializationValue(SharedMemoryModel):
    """
    Character's specialization value with development tracking.

    Specializations keep their own development counter and never rust. A skill's
    rating is its trait's ``CharacterTraitValue`` (#5010).
    """

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="specialization_values",
        help_text="The character this specialization value belongs to",
    )
    specialization = models.ForeignKey(
        Specialization,
        on_delete=models.CASCADE,
        related_name="character_values",
        help_text="The specialization this value is for",
    )
    value = models.PositiveIntegerField(
        help_text="Current specialization value (10, 20, 30, etc.)",
    )
    development_points = models.PositiveIntegerField(
        default=0,
        help_text="Progress toward next level (resets at threshold)",
    )
    character_id: int

    class Meta:
        unique_together: ClassVar[list[list[str]]] = [["character", "specialization"]]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["character", "specialization"]),
            models.Index(fields=["character"]),
        ]

    def __str__(self):
        return f"{self.character}: {self.specialization} = {self.value}"


class SkillPointBudget(SharedMemoryModel):
    """
    Configurable CG skill point budget (single-row model).

    Staff can adjust these values without code changes.
    """

    objects = ArxSharedMemoryManager()

    path_points = models.PositiveSmallIntegerField(
        default=50,
        help_text="Points allocated from path suggestions",
    )
    free_points = models.PositiveSmallIntegerField(
        default=60,
        help_text="Points freely allocatable by player",
    )
    points_per_tier = models.PositiveSmallIntegerField(
        default=10,
        help_text="Cost per skill tier (0→10, 10→20, etc.)",
    )
    specialization_unlock_threshold = models.PositiveSmallIntegerField(
        default=30,
        help_text="Parent skill value needed to unlock specializations",
    )
    max_skill_value = models.PositiveSmallIntegerField(
        default=30,
        help_text="Maximum skill value in CG",
    )
    max_specialization_value = models.PositiveSmallIntegerField(
        default=30,
        help_text="Maximum specialization value in CG",
    )
    teaching_skill = models.ForeignKey(
        "arxii.Skill",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Skill used for mentor teaching bonus in training formula",
    )

    class Meta:
        verbose_name = "Skill Point Budget"
        verbose_name_plural = "Skill Point Budget"

    def __str__(self):
        return f"Skill Budget: {self.path_points} path + {self.free_points} free"

    @property
    def total_points(self) -> int:
        """Total points available in CG."""
        return self.path_points + self.free_points

    @classmethod
    def get_active_budget(cls) -> "SkillPointBudget":
        """Get the active budget, creating with defaults if none exists."""
        # Use get_or_create with pk=1 for atomic safety (single-row model)
        budget = cls.objects.cached_singleton()
        if budget is None:
            budget, _ = cls.objects.get_or_create(pk=1)
        return budget


class PathSkillSuggestion(SharedMemoryModel):
    """
    Suggested skill allocation for a path (template only).

    These are defaults that players can freely redistribute.
    The sum of suggested values for a path should equal path_points.
    """

    # Note: field named 'character_path' instead of 'path' because SharedMemoryModel
    # reserves 'path' as a class attribute for the model's module path
    character_path = models.ForeignKey(
        "arxii.Path",
        on_delete=models.CASCADE,
        related_name="skill_suggestions",
        help_text="The path this suggestion belongs to",
    )
    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        related_name="path_suggestions",
        help_text="The skill being suggested",
    )
    suggested_value = models.PositiveSmallIntegerField(
        help_text="Suggested starting value (10, 20, or 30)",
    )
    display_order = models.PositiveSmallIntegerField(
        default=0,
        help_text="Order for display in CG",
    )

    class Meta:
        unique_together: ClassVar[list[list[str]]] = [["character_path", "skill"]]
        ordering = ["character_path", "display_order", "skill__name"]

    def __str__(self):
        return f"{self.character_path.name}: {self.skill.name} = {self.suggested_value}"


class TrainingAllocation(SharedMemoryModel):
    """
    Persistent record of a character's weekly training plan entry.

    Each row represents one skill+mentor+AP allocation. A character can have
    multiple rows (training multiple skills simultaneously).
    """

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="training_allocations",
        help_text="The character this training allocation belongs to",
    )
    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="training_allocations",
        help_text="The skill being trained (mutually exclusive with specialization)",
    )
    specialization = models.ForeignKey(
        Specialization,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="training_allocations",
        help_text="The specialization being trained (mutually exclusive with skill)",
    )
    mentor = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mentored_allocations",
        help_text="Mentor persona; null means self-study",
    )
    ap_amount = models.PositiveIntegerField(
        help_text="Action points allocated per week (minimum 1)",
    )
    mentor_accepted_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When the named mentor agreed to teach. Empty while a named mentor has not "
            "agreed, and the training counts as having no mentor until she does (#5326)."
        ),
    )

    class Meta:
        unique_together: ClassVar[list[list[str]]] = [
            ["character", "skill"],
            ["character", "specialization"],
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["character"]),
        ]
        constraints: ClassVar[list[models.CheckConstraint]] = [
            models.CheckConstraint(
                condition=(
                    models.Q(skill__isnull=False, specialization__isnull=True)
                    | models.Q(skill__isnull=True, specialization__isnull=False)
                ),
                name="training_skill_xor_specialization",
            ),
            models.CheckConstraint(
                condition=models.Q(ap_amount__gte=1),
                name="training_ap_amount_min_1",
            ),
        ]

    def __str__(self) -> str:
        target = self.skill.name if self.skill else self.specialization.name
        return f"{self.character}: {target} ({self.ap_amount} AP)"
