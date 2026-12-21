"""
Species models for character species/race definitions.

This module contains:
- Species: Core species/subspecies with optional parent hierarchy
- SpeciesStatBonus: Stat modifiers for species
- Language: Languages available in the game
"""

from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.functional import cached_property

from core.managers import CachedAllMixin, GuardedSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from world.contributors.models import CreditedContent
from world.species.language_constants import Fluency
from world.traits.constants import PrimaryStat

if TYPE_CHECKING:
    from world.codex.models import CodexEntry


class Species(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Core species/subspecies definition with optional parent hierarchy.

    Examples:
    - Human (parent=null) - directly playable
    - Elven (parent=null) - category only, not directly playable
    - Rex'alfar (parent=Elven) - playable subspecies
    - Nox'alfar (parent=Elven) - playable subspecies

    Access control is handled via Beginnings.allowed_species (character_creation app).
    This model is pure data about what species exist in the game world.
    """

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text="Species name (e.g., 'Human', 'Rex'alfar', 'Nox'alfar')",
    )
    description = models.TextField(
        blank=True,
        help_text="Base lore/description of this species",
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="children",
        help_text="Parent species for subspecies (e.g., Rex'alfar.parent = Elven)",
    )
    sort_order = models.PositiveIntegerField(
        default=0,
        help_text="Display ordering within parent grouping",
    )
    starting_languages = models.ManyToManyField(
        "Language",
        blank=True,
        related_name="native_species",
        help_text="Racial languages known by this species",
    )
    codex_entry = models.ForeignKey(
        "arxii.CodexEntry",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="species",
        help_text="Lore entry this species is bound to, if any.",
    )
    #: #5612: a layered species sits on top of a base species, and a character of it
    #: carries both. Vampire and Dhampir are layered: a Human Vampire has every Human
    #: trait and colour and every Vampire trait. ``world.species.layers`` reads it.
    is_layered = models.BooleanField(
        default=False,
        help_text=(
            "Sits on top of another species, which the player picks as Life Before "
            "Undeath (Vampire, Dhampir). The character carries both species' traits "
            "and takes the colors of the species underneath."
        ),
    )
    #: #5612: a layered species a character is born into (Dhampir). Its base species
    #: is never asked: it is the dominant parent's base species, and a child whose
    #: dominant parent is layered must be one of these.
    base_from_parent = models.BooleanField(
        default=False,
        help_text=(
            "Layered species only. Born into rather than made (Dhampir): the base "
            "species is the dominant parent's, never picked, and the child of a "
            "dominant layered parent must be a species with this set."
        ),
    )
    # Age axes (#2756)
    eternal_youth = models.BooleanField(
        default=False,
        help_text=(
            "Elves, vampires, and similar: apparent age locks in the early 20s "
            "(CG caps the age input at 29), no Maturation Points are ever "
            "earned, and old-age decline never begins."
        ),
    )
    #: #4124: the price of the species itself, beside its gift grants' prices. An
    #: eternal-youth species pays here for the centuries ahead, the way a mortal is
    #: paid in beats for the years behind.
    cg_point_cost = models.IntegerField(
        default=0,
        db_default=0,
        help_text=(
            "CG point cost of being this species, added to the purse beside its gift "
            "grants; 0 for most. Prices eternal youth."
        ),
    )
    decline_start_age = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        default=60,
        help_text=(
            "Biological age at which old-age decline checks begin (PLACEHOLDER "
            "60 for humans). Null = this species never declines; forced null "
            "in effect when eternal_youth is set."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        verbose_name = "Species"
        verbose_name_plural = "Species"
        constraints = [
            # #5612: only a layered species can be born into its layer.
            models.CheckConstraint(
                condition=~models.Q(base_from_parent=True) | models.Q(is_layered=True),
                name="species_born_into_layer_is_layered",
            ),
        ]

    def __str__(self):
        if self.parent:
            return f"{self.name} ({self.parent.name})"
        return self.name

    @property
    def is_subspecies(self) -> bool:
        """Return True if this species has a parent."""
        return self.parent_id is not None

    @property
    def lineage(self) -> list["Species"]:
        """This species followed by every ancestor, nearest first.

        The chain is at most two deep in practice (a Khati kind under Khati, an
        elf line under Elf) and every row is served by the idmapper cache after
        the first read, so the walk is cheap enough to do inline.

        A ``parent`` cycle would be a data defect rather than a modelled state;
        the seen-set keeps it from hanging whatever produced it.
        """
        chain: list[Species] = []
        seen: set[int] = set()
        current: Species | None = self
        while current is not None and current.pk not in seen:
            seen.add(current.pk)
            chain.append(current)
            current = current.parent
        return chain

    @property
    def codex_entries(self) -> list["CodexEntry"]:
        """Every codex entry a character of this species is owed (#2880).

        The species tier is authored so that the umbrella entry (Khati, Elf,
        Infernal) carries what the kinds share and each kind entry carries the
        kind, which only works if a subspecies character receives both. Species
        with ``codex_entry`` still null — Saurian, pending design — drop out
        rather than contributing a None.
        """
        return [
            species.codex_entry for species in self.lineage if species.codex_entry_id is not None
        ]

    @cached_property
    def cached_stat_bonuses(self) -> list["SpeciesStatBonus"]:
        """
        Get stat bonuses with prefetch support.

        This cached_property serves as the target for Prefetch(..., to_attr=).
        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate: del instance.cached_stat_bonuses
        """
        return list(self.stat_bonuses.all())

    def get_stat_bonuses_dict(self) -> dict[str, int]:
        """
        Return stat bonuses as a dictionary.

        Returns:
            Dict mapping stat names to bonus values, e.g., {"strength": 10, "agility": -10}
        """
        return {bonus.stat: bonus.value for bonus in self.cached_stat_bonuses}


class SpeciesStatBonus(NaturalKeyMixin, SharedMemoryModel):
    """
    Individual stat modifier for a species.

    These are permanent character data - the stat bonuses apply to the character
    forever, not just during character creation.

    Values are stored units, like every stat (#5091): one stat point is 10.

    Example: Infernal might have:
    - SpeciesStatBonus(stat="charm", value=-10)
    """

    species = models.ForeignKey(
        Species,
        on_delete=models.CASCADE,
        related_name="stat_bonuses",
        help_text="The species this bonus applies to",
    )
    stat = models.CharField(
        max_length=20,
        choices=PrimaryStat.choices,
        help_text="The stat to modify",
    )
    value = models.SmallIntegerField(
        help_text="Bonus in stat points of 10 (+10, -10, +20, etc.).",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["species", "stat"]
        dependencies = ["arxii.Species"]

    class Meta:
        verbose_name = "Species Stat Bonus"
        verbose_name_plural = "Species Stat Bonuses"
        unique_together = [["species", "stat"]]

    def __str__(self):
        sign = "+" if self.value >= 0 else ""
        return f"{self.species.name}: {sign}{self.value} {self.get_stat_display()}"


class SpeciesGiftGrant(NaturalKeyMixin, SharedMemoryModel):
    """A Minor Gift (and optional drawback) a species grants its members (ADR-0050).

    FK direction specific→general (ADR-0010): the grant lives on the species side and
    points into world/magic, world/conditions, and world/distinctions; those apps
    never import species.
    """

    species = models.ForeignKey(
        Species,
        on_delete=models.CASCADE,
        related_name="gift_grants",
        help_text="The species (or subspecies) that grants this Minor Gift.",
    )
    gift = models.ForeignKey(
        "arxii.Gift",
        on_delete=models.PROTECT,
        related_name="species_grants",
        help_text="The Minor Gift granted. Must have kind=MINOR.",
    )
    drawback_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="species_gift_drawbacks",
        help_text="Optional drawback condition applied at finalize (frenzy/sunlight-vuln).",
    )
    benefit_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="species_gift_benefits",
        help_text="Optional permanent beneficial condition applied at finalize "
        "(e.g. a resist-check bonus condition).",
    )
    drawback_distinction = models.ForeignKey(
        "arxii.Distinction",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="species_gift_drawbacks",
        help_text="Optional forced drawback distinction applied at finalize "
        "(a social/reputation price, e.g. feared-and-distrusted).",
    )
    cg_point_cost = models.PositiveIntegerField(
        default=0,
        help_text="CG points charged for this grant (0 = free). Summed across a "
        "species' grants into the character-creation points breakdown.",
    )
    inheritable = models.BooleanField(
        default=True,
        help_text="Whether child species inherit this grant via the ancestor walk. "
        "False = this grant is species-specific and does not propagate to children.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["species", "gift"]
        dependencies = ["arxii.Species", "arxii.Gift", "arxii.Distinction"]

    class Meta:
        verbose_name = "Species Gift Grant"
        verbose_name_plural = "Species Gift Grants"
        unique_together = [["species", "gift"]]
        ordering = ["species", "gift"]

    def __str__(self) -> str:
        return f"{self.species.name} → {self.gift.name}"

    def clean(self) -> None:
        super().clean()
        from world.magic.constants import GiftKind  # noqa: PLC0415

        if self.gift.kind != GiftKind.MINOR:
            raise ValidationError({"gift": "Species grants must reference a MINOR gift."})


class Language(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Languages available in the game.

    Used for starting languages in character creation and language skills.
    """

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text="Language name (e.g., 'Common', 'Elvish', 'Arvani')",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of this language",
    )
    trait = models.OneToOneField(
        "arxii.Trait",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        limit_choices_to={"trait_type": "language"},
        related_name="language",
        help_text=(
            "The LANGUAGE-type trait whose CharacterTraitValue rows store per-character "
            "fluency (1-100). Nullable only for pre-#2993 rows (ADR-0013: no backfill); "
            "required for new rows via clean()."
        ),
    )
    is_universal = models.BooleanField(
        default=False,
        help_text=(
            "Granted to every character at CG finalize regardless of species/beginnings "
            "(Arvani Common). Content flag - no hardcoded name lookups in code."
        ),
    )
    restricted = models.BooleanField(
        default=False,
        help_text=(
            "Gameplay-gated tongue: cannot be self-studied from zero fluency, but a "
            "co-present fluent teacher can still teach it from zero. First entry always "
            "comes from a GM grant/distinction/story hook, then spreads person-to-person. "
            "Never granted at CG unless explicitly attached (species/beginnings attachment "
            "and is_universal are unaffected by this flag)."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        verbose_name = "Language"
        verbose_name_plural = "Languages"

    def __str__(self):
        return self.name

    def clean(self) -> None:
        super().clean()
        if self.pk is None and self.trait_id is None:
            raise ValidationError({"trait": "New languages must link a LANGUAGE-type trait."})


class LanguageTrainingConfig(SharedMemoryModel):
    """Singleton tuning for weekly language training sessions (#4090).

    Staff edit the development points one ``TrainLanguageAction`` session awards. Lazily
    created at its defaults by
    ``world.species.language_progression.get_language_training_config``.
    """

    teacher_dp_per_session = models.PositiveIntegerField(
        default=15,
        validators=[MinValueValidator(1)],
        help_text=(
            "Development points one weekly session awards with a co-present teacher "
            "who is fluent in the language."
        ),
    )
    self_study_dp_per_session = models.PositiveIntegerField(
        default=8,
        validators=[MinValueValidator(1)],
        help_text="Development points one weekly self-study session awards.",
    )

    class Meta:
        verbose_name = "Language training config"
        verbose_name_plural = "Language training config"

    def __str__(self) -> str:
        return "Language training config"


class SpeechFollowingBandManager(CachedAllMixin, GuardedSharedMemoryManager):
    """``cached_all()``: the table is small and read for every listener of every say."""


class SpeechFollowingBand(SharedMemoryModel):
    """How well a listener follows speech at one level of hearing (#5350).

    A listener follows what is said by her best way of following speech: hearing, or any
    capability an ``Application`` marks as following speech (lip reading, mind reading).
    That capability's effective level reads here. A row says a listener whose level is at
    most ``up_to_level_tenths`` follows speech no better than ``band``: the smallest row at
    or above her level applies. A level above every row follows fully, a level of 0 follows
    nothing at all (``"..."``), and an empty table degrades no one. Partial hearing garbles
    the words by the band's keep ratio; the numbers are placeholders that staff tune.
    """

    up_to_level_tenths = models.PositiveSmallIntegerField(
        unique=True,
        validators=[MinValueValidator(1)],
        help_text=(
            "The highest level of hearing this row covers, in tenths of a level on the "
            "check curve (5 is half a level)."
        ),
    )
    band = models.CharField(
        max_length=20,
        choices=[(band.value, band.name.title()) for band in Fluency],
        help_text="The most a listener at this level follows of what is said.",
    )

    objects = SpeechFollowingBandManager()

    class Meta:
        ordering = ["up_to_level_tenths"]
        verbose_name = "Speech following band"
        verbose_name_plural = "Speech following bands"

    def clean(self) -> None:
        """A better hearing level never follows less than a worse one (bands only rise)."""
        super().clean()
        if self.up_to_level_tenths is None or not self.band:
            return
        order = [band.value for band in Fluency]
        others = SpeechFollowingBand.objects.exclude(pk=self.pk)
        for row in others:
            lower_level_better = row.up_to_level_tenths < self.up_to_level_tenths and order.index(
                row.band
            ) > order.index(self.band)
            higher_level_worse = row.up_to_level_tenths > self.up_to_level_tenths and order.index(
                row.band
            ) < order.index(self.band)
            if lower_level_better or higher_level_worse:
                msg = (
                    f"A listener who hears better must follow at least as much: the row up to "
                    f"{row.up_to_level_tenths} tenths follows {row.band}."
                )
                raise ValidationError({"band": msg})

    def __str__(self) -> str:
        return f"hearing up to {self.up_to_level_tenths} tenths: {self.band}"
