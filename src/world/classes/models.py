"""
Arx II Character Classes System Models

Models for character classes and class progression.
Following Arx II design principles:
- Data-driven configuration for class mechanics
- Support for elite classes that combine base classes
- Flexible trait requirements system
- Clean separation between class definitions and character assignments
"""

from typing import TYPE_CHECKING, ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.functional import cached_property

from actions.constants import ActionCategory
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PrunedCachedProperty
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.contributors.models import CreditedContent
from world.traits.models import TraitType

if TYPE_CHECKING:
    from world.traits.models import Trait


class PathStage(models.IntegerChoices):
    """Evolution stages for character paths."""

    PROSPECT = 1, "Prospect"  # Level 1-2 - post-Glimpse, has magic, selected in CG
    POTENTIAL = 2, "Potential"  # Level 3 - awakening potential
    PUISSANT = 3, "Puissant"  # Level 6 - magical power
    TRUE = 4, "True"  # Level 11 - true mastery
    GRAND = 5, "Grand"  # Level 16 - grand power
    TRANSCENDENT = 6, "Transcendent"  # Level 21+ - beyond mortal


class Path(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Character path definition with evolution hierarchy.

    Paths are the narrative-focused class system for Arx II, tracing a
    character's journey toward greatness through acts, legend, and achievements.
    """

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text="Path name (e.g., 'Path of Steel', 'Vanguard')",
    )
    description = models.TextField(
        help_text="Lore and flavor text describing this path",
    )
    stage = models.PositiveSmallIntegerField(
        choices=PathStage.choices,
        help_text="Evolution stage (Prospect, Potential, Puissant, etc.)",
    )
    minimum_level = models.PositiveSmallIntegerField(
        help_text="Minimum character level to enter this path (1, 3, 6, 11, 16, 21 typical)",
    )
    action_category = models.CharField(
        max_length=10,
        choices=ActionCategory.choices,
        null=True,
        blank=True,
        help_text="Action arena this path specializes in (drives CG technique category).",
    )
    style = models.ForeignKey(
        "arxii.TechniqueStyle",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="paths",
        help_text=(
            "How this path's practitioners work magic (#2700). Style is a property of "
            "the caster, not of the technique: the same catalog Technique is an "
            "Incantation cast by a Path of Tomes character and a Manifestation cast by "
            "a Path of Steel one. Drives the style's StyleCapabilityRequirement rows at "
            "cast time, and its skill is the one a cast on this Path adds (#5002). Null = "
            "the path imposes no style and adds no skill (pathless/NPC casters likewise)."
        ),
    )
    # A list, not one FK: a Path gains a stat at each stage (#5384), so a Prospect Path
    # holds one and a Transcendent Path six. The count cannot be a database constraint
    # or a Model.clean() rule, because an M2M is saved after its row; the Path admin
    # form refuses more stats than the stage number, and fewer means "not set yet".
    stats = models.ManyToManyField(
        "arxii.Trait",
        blank=True,
        limit_choices_to={"trait_type": TraitType.STAT},
        related_name="paths_rolling_stat",
        help_text=(
            "The stats a cast on this Path rolls, each in full, beside the Path's skill "
            "(#5394). A Path holds as many stats as its stage number: one for a Prospect "
            "Path, six for a Transcendent one. Leave it empty until the stat is decided; "
            "a cast on a Path with no stat rolls without one. This is not an entry "
            "minimum, which is a trait requirement below."
        ),
    )

    # Evolution hierarchy - which lower-stage paths can evolve into this
    parent_paths = models.ManyToManyField(
        "self",
        symmetrical=False,
        blank=True,
        related_name="child_paths",
        help_text="Paths that can evolve into this one",
    )

    is_active = models.BooleanField(
        default=True,
        help_text="Whether this path is available for selection",
    )
    icon_url = models.URLField(
        blank=True,
        help_text="URL for path icon/image",
    )
    icon_name = models.CharField(
        max_length=50,
        blank=True,
        help_text="Lucide icon name (e.g., 'swords', 'eye', 'message-circle')",
    )
    sort_order = models.PositiveSmallIntegerField(
        default=0,
        help_text="Display order within stage (lower = first)",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["stage", "sort_order", "name"]
        verbose_name = "Path"
        verbose_name_plural = "Paths"

    def __str__(self):
        return f"{self.name} ({self.get_stage_display()})"

    @cached_property
    def cached_path_aspects(self) -> list["PathAspect"]:
        """
        Get path aspects with related aspects loaded.

        This cached_property serves as the target for Prefetch(..., to_attr=).
        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate: del instance.cached_path_aspects

        Note: This avoids SharedMemoryModel cache pollution - prefetch_related
        on SharedMemoryModel can pollute .all() cache permanently. Using to_attr
        with a cached_property gives explicit control over cache invalidation.
        """
        return list(self.path_aspects.select_related("aspect").all())

    @cached_property
    def cached_codex_grants(self) -> list:
        """Codex grants — the Prefetch/query shared interface (#2386).

        Authored content: negligible staleness on the identity-mapped row.
        """
        return list(self.codex_grants.all())

    @PrunedCachedProperty
    def cached_stats(self) -> list["Trait"]:
        """The stats a cast on this path rolls, in name order (#5394).

        The prefetch target for ``stats`` (ADR-0298): a Prefetch fills it, and a read
        with no prefetch runs one query. The Path admin drops it when staff save the
        list; any other writer drops it with ``del instance.cached_stats``.
        """
        return list(self.stats.order_by("name"))

    @cached_property
    def cached_parent_paths(self) -> list["Path"]:
        """
        Get parent paths for this path.

        This cached_property serves as the target for Prefetch(..., to_attr=).
        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate: del instance.cached_parent_paths
        """
        return list(self.parent_paths.all())


class CharacterClass(NaturalKeyMixin, SharedMemoryModel):
    """
    Character class definition with trait requirements and progression rules.

    Defines available classes that characters can have. Uses SharedMemoryModel
    for automatic caching and performance optimization.
    """

    name = models.CharField(
        max_length=50,
        unique=True,
        help_text="Class name (e.g., 'Warrior', 'Scholar', 'Noble')",
    )
    description = models.TextField(
        default="",
        help_text="Description of what this class represents and its role",
    )
    is_hidden = models.BooleanField(
        default=False,
        help_text="Whether this class is hidden from normal class selection",
    )
    minimum_level = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(0), MaxValueValidator(10)],
        help_text="Minimum level required to have this class (0-10)",
    )

    # Many-to-many relationship with traits for core class traits
    core_traits = models.ManyToManyField(
        "arxii.Trait",
        blank=True,
        related_name="classes_requiring_trait",
        help_text="Core traits associated with this class",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["minimum_level", "name"]
        indexes = [
            models.Index(fields=["is_hidden"]),
            models.Index(fields=["minimum_level"]),
        ]

    def __str__(self):
        return f"{self.name} (min level {self.minimum_level})"

    @cached_property
    def cached_core_traits(self) -> list:
        """
        Get core traits for this class.

        This cached_property serves as the target for Prefetch(..., to_attr=).
        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate: del instance.cached_core_traits
        """
        return list(self.core_traits.all())


class CharacterClassLevel(RelatedCacheClearingMixin, SharedMemoryModel):
    """
    Links characters to their classes with level tracking.

    Represents a character's assignment to a specific class at a specific level.
    Characters can have multiple classes at different levels.
    """

    character = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="character_class_levels",
    )
    character_class = models.ForeignKey(
        CharacterClass,
        on_delete=models.CASCADE,
        related_name="character_assignments",
    )
    level = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(30)],
        # Raised for tier crossings (#543): Transcendent is level 21+.
        help_text="Current level in this class (1-30)",
    )
    is_primary = models.BooleanField(
        default=False,
        help_text="Whether this is the character's primary class",
    )

    # Clears the sheet's cached_character_class_levels (and current_level) on save and
    # delete (ADR-0298), so a level change is read by the next check.
    related_cache_fields: ClassVar[list[str]] = ["character"]

    class Meta:
        unique_together = ["character", "character_class"]
        ordering = ["character", "-is_primary", "-level", "character_class__name"]
        indexes = [
            models.Index(fields=["character"]),
            models.Index(fields=["character", "level"]),
            models.Index(fields=["character", "is_primary"]),
        ]

    def __str__(self):
        primary_marker = " (Primary)" if self.is_primary else ""
        return (
            f"{self.character.key}: {self.character_class.name} "
            f"(level {self.level}){primary_marker}"
        )

    @property
    def is_elite_eligible(self):
        """Check if character is at level 6+ and eligible for elite class graduation."""
        ELITE_ELIGIBILITY_LEVEL = 6
        return self.level >= ELITE_ELIGIBILITY_LEVEL


class ClassStageHealthRate(SharedMemoryModel):
    """Authored per-class health gained per level while in a given PathStage band."""

    character_class = models.ForeignKey(
        CharacterClass,
        on_delete=models.CASCADE,
        related_name="stage_health_rates",
        help_text="Class this health rate applies to",
    )
    stage = models.PositiveSmallIntegerField(
        choices=PathStage.choices,
        help_text="PathStage band this rate applies within",
    )
    health_per_level = models.PositiveSmallIntegerField(
        help_text="Health gained per character level while in this stage band",
    )

    class Meta:
        unique_together = ["character_class", "stage"]
        ordering = ["character_class", "stage"]
        verbose_name = "Class Stage Health Rate"
        verbose_name_plural = "Class Stage Health Rates"

    def __str__(self) -> str:
        return f"{self.character_class.name} @ stage {self.stage}: {self.health_per_level}/lvl"


class Aspect(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Broad character archetype that provides bonuses to matching checks.

    Players see aspect names as flavor; weights are staff-only mechanical values.
    Examples: Warfare, Subterfuge, Diplomacy, Scholarship.
    """

    name = models.CharField(
        max_length=50,
        unique=True,
        help_text="Aspect name (e.g., 'Warfare', 'Subterfuge')",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of what this aspect represents",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["name"]
        verbose_name = "Aspect"
        verbose_name_plural = "Aspects"

    def __str__(self):
        return self.name


class PathAspect(NaturalKeyMixin, SharedMemoryModel):
    """
    Links a path to an aspect with a strength value.

    The weight determines how much bonus the path provides for checks
    tagged with this aspect. Higher weight = stronger bonus.
    """

    character_path = models.ForeignKey(
        Path,
        on_delete=models.CASCADE,
        related_name="path_aspects",
        help_text="The path this aspect belongs to",
    )
    aspect = models.ForeignKey(
        Aspect,
        on_delete=models.CASCADE,
        related_name="path_aspects",
        help_text="The aspect being granted",
    )
    weight = models.PositiveSmallIntegerField(
        default=1,
        help_text="Multiplier for this aspect (staff-only, not shown to players)",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["character_path", "aspect"]
        dependencies = ["arxii.Path", "arxii.Aspect"]

    class Meta:
        unique_together = ["character_path", "aspect"]
        verbose_name = "Path Aspect"
        verbose_name_plural = "Path Aspects"

    def __str__(self):
        return f"{self.character_path.name}: {self.aspect.name} (weight {self.weight})"


class DistinctionPathAspectGrant(SharedMemoryModel):
    """Config: a distinction whose bonus lands on the holder's Path's stronger Aspect (#4852).

    Capable Mentor (slice 6 of #4813): +5 to whichever Aspect weighs more on the
    character's starting Path, a thing the youth row cannot know, so character creation's
    finalize resolves it (``PathAspect.weight``, the Path's own reading of "stronger"; ties
    by aspect name) and writes one ``CharacterModifier`` on the Aspect's target
    (``ensure_aspect_target``, #4827), sourced to the pick so losing the card cascades it.
    Same sidecar pattern as ``currency.DistinctionStartingGrant`` (ADR-0010: the consumer
    holds the FK pointing at the primitive).
    """

    distinction = models.OneToOneField(
        "arxii.Distinction",
        on_delete=models.CASCADE,
        related_name="path_aspect_grant",
        help_text="The distinction whose new holders get the bonus on their Path's Aspect.",
    )
    value = models.IntegerField(
        help_text="The modifier written on the Path's stronger Aspect at finalize; never zero.",
    )

    related_cache_fields: ClassVar[list[str]] = ["distinction"]

    class Meta:
        verbose_name = "Distinction Path Aspect Grant"
        verbose_name_plural = "Distinction Path Aspect Grants"

    def __str__(self) -> str:
        return f"PathAspectGrant({self.distinction_id}: {self.value:+d})"

    def clean(self) -> None:
        super().clean()
        if self.value == 0:
            raise ValidationError({"value": "A path aspect grant is never zero."})
