from collections.abc import Iterable
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, RegexValidator
from django.db import models
from django.utils import timezone
from django.utils.functional import cached_property

from core.managers import GuardedSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PopsParentRowsMixin, PrunedCachedProperty
from world.checks.models import OutcomeTierAward
from world.contributors.models import CreditedContent
from world.forms.constants import (
    COLOR_DESCRIPTION_MAX_LENGTH,
    HEX_COLOR_PATTERN,
    AlternateSelfRevertKind,
    ColorPattern,
    ColorShade,
    MarkingKind,
    MarkingSource,
)
from world.items.constants import BodyRegion
from world.scenes.constants import PersonaType
from world.species.models import Species

if TYPE_CHECKING:
    from world.character_sheets.models import Gender

SCENES_PERSONA_FK = "arxii.Persona"
CHARACTER_SHEET_MODEL = "arxii.CharacterSheet"


class TraitType(models.TextChoices):
    COLOR = "color", "Color"
    STYLE = "style", "Style"
    FEATURE = "feature", "Feature"


class HeightBand(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Defines height ranges that map to descriptive bands.

    Credited because ``cg_hint`` is player-facing prose a staff member writes
    (#3675); the numeric range and flags are not.
    """

    name = models.CharField(max_length=50, unique=True, help_text="Internal key")
    display_name = models.CharField(max_length=100, help_text="Display name")
    min_inches = models.PositiveSmallIntegerField(help_text="Minimum height in inches (inclusive)")
    max_inches = models.PositiveSmallIntegerField(help_text="Maximum height in inches (inclusive)")
    weight_min = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Minimum weight in pounds (for extreme bands)",
    )
    weight_max = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Maximum weight in pounds (for extreme bands)",
    )
    is_cg_selectable = models.BooleanField(
        default=False,
        help_text="Whether players can select heights in this band during CG",
    )
    cg_hint = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text=(
            "What character creation says about picking this band, shown on the option "
            "(for example what opens a band players cannot normally take)"
        ),
    )
    hide_build = models.BooleanField(
        default=False,
        help_text="Hide build display at this scale (e.g., dragon-size)",
    )
    sort_order = models.PositiveSmallIntegerField(default=0)

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["sort_order", "min_inches"]

    def __str__(self):
        return self.display_name

    @property
    def midpoint(self) -> int:
        """Return the midpoint of this band's range."""
        return (self.min_inches + self.max_inches) // 2

    def inches_for(self, gender: "Gender | None") -> tuple[int, int]:
        """The shortest and tallest this band is for ``gender``, both inclusive."""
        shift = gender.height_shift_inches if gender is not None else 0
        return (self.min_inches + shift, self.max_inches + shift)


class Build(NaturalKeyMixin, SharedMemoryModel):
    """Defines body type options with weight calculation factors."""

    name = models.CharField(max_length=50, unique=True, help_text="Internal key")
    display_name = models.CharField(max_length=100, help_text="Display name")
    weight_factor = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        help_text="Multiplier for weight calculation (height × factor = weight)",
    )
    is_cg_selectable = models.BooleanField(
        default=True,
        help_text="Whether available in character creation",
    )
    sort_order = models.PositiveSmallIntegerField(default=0)

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["sort_order", "display_name"]

    def __str__(self):
        return self.display_name


class FormTrait(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Definition of a physical characteristic type (e.g., hair_color, ear_type).

    Credited because ``oddity_line`` is player-facing prose a staff member writes (#5403).
    """

    name = models.CharField(max_length=50, unique=True, help_text="Internal key")
    display_name = models.CharField(max_length=100, help_text="Display name for UI")
    trait_type = models.CharField(max_length=20, choices=TraitType.choices, default=TraitType.STYLE)
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_cosmetic = models.BooleanField(
        default=False,
        help_text=(
            "Player may self-edit this trait cosmetically (hair dye, makeup, restyle) "
            "without magic. Fixed traits (height, species markers) stay False."
        ),
    )
    composite_option = models.ForeignKey(
        "arxii.FormTraitOption",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="composite_for_traits",
        help_text=(
            "The umbrella value blends resolve to (#2632 — hair_color: multihued, "
            "eye_color: mismatched). Null = this trait does not support blends. "
            "The blend's actual colors live in FormValueComponent rows, so the "
            "normalized layer can still say 'red-green' under descriptor "
            "concealment without the distinctive prose."
        ),
    )
    unnatural_option = models.ForeignKey(
        "arxii.FormTraitOption",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="unnatural_for_traits",
        help_text=(
            "The umbrella value for a color the species does not normally have (#3739; "
            "players read 'Uncanny', #5611): never in a species palette, taken only from a "
            "parent who has it recorded (#5605), so the normalized layer stays honest "
            "under concealment the way Multihued does."
        ),
    )
    body_region = models.CharField(
        max_length=20,
        choices=BodyRegion.choices,
        blank=True,
        default="",
        db_default="",
        verbose_name="Spot on the body",
    )
    oddity_line = models.CharField(max_length=200, blank=True, default="", db_default="")

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self):
        return self.display_name

    @cached_property
    def cached_options(self) -> list["FormTraitOption"]:
        """
        Get options for this trait.

        This cached_property serves as the target for Prefetch(..., to_attr=).
        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate: del instance.cached_options
        """
        return list(self.options.all())


class FormTraitOption(NaturalKeyMixin, SharedMemoryModel):
    """A valid value for a trait (e.g., 'black' for hair_color)."""

    trait = models.ForeignKey(FormTrait, on_delete=models.CASCADE, related_name="options")
    name = models.CharField(max_length=50, help_text="Internal key")
    display_name = models.CharField(max_length=100, help_text="Display name for UI")
    sort_order = models.PositiveSmallIntegerField(default=0)
    color_hex = models.CharField(
        max_length=7,
        blank=True,
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$", "Enter a colour as #rrggbb.")],
        help_text=(
            "The colour shown for this option where a player picks it (#5241), as "
            "#rrggbb. Leave blank for an option that is not a colour, or has no single "
            "colour (Prismatic, Mismatched); it is then drawn as a striped swatch."
        ),
    )
    height_modifier_inches = models.SmallIntegerField(
        null=True,
        blank=True,
        help_text="Inches added to apparent height when visible (e.g., horns)",
    )
    requires_teaching = models.BooleanField(
        default=False,
        help_text=(
            "Exotic option gated on knowing it (#2632 — 'learned/taught, another "
            "crafting recipe almost'). A choose-at-use cosmetic (Styling Kit) "
            "refuses it unless the ACTING character holds a CharacterKnownStyle; "
            "having it done on you (NPC stylist, a knowing PC stylist) teaches it."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["trait", "name"]
        dependencies = ["arxii.FormTrait"]

    class Meta:
        unique_together = [["trait", "name"]]

    def __str__(self):
        return f"{self.trait.display_name}: {self.display_name}"


class SpeciesFormTrait(NaturalKeyMixin, SharedMemoryModel):
    """Links a species to which traits and options it has available in CG."""

    species = models.ForeignKey(Species, on_delete=models.CASCADE, related_name="form_traits")
    trait = models.ForeignKey(FormTrait, on_delete=models.CASCADE, related_name="species_links")
    is_available_in_cg = models.BooleanField(
        default=True, help_text="Show this trait in character creation"
    )
    is_required = models.BooleanField(
        default=False,
        help_text=(
            "This species must have a value for this trait (species identity marker, "
            "e.g. horns for True Infernals). CG blocks submit without a selection."
        ),
    )
    allowed_options = models.ManyToManyField(
        FormTraitOption,
        blank=True,
        related_name="species_restrictions",
        help_text="If empty, all options are available. If set, only these options are shown.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["species", "trait"]
        dependencies = ["arxii.Species", "arxii.FormTrait"]

    class Meta:
        unique_together = [["species", "trait"]]
        verbose_name = "Species Form Trait"
        verbose_name_plural = "Species Form Traits"

    def __str__(self):
        return f"{self.species.name} - {self.trait.display_name}"

    @PrunedCachedProperty
    def cached_allowed_options(self) -> list["FormTraitOption"]:
        """
        Get allowed options for this species-trait combination.

        The target for Prefetch(..., to_attr=); without a prefetch it loads itself, once
        (#5403). Every writer of the options drops it: ``set_allowed_options`` (the seeds)
        and ``SpeciesFormTraitAdmin.save_related``. A deleted option drops out on read.
        """
        return list(self.allowed_options.all())

    def set_allowed_options(self, options: Iterable[FormTraitOption]) -> None:
        """Replace the options this species may pick for the trait, and drop the cached
        list of them so the next read has the new ones (#5403)."""
        self.allowed_options.set(options)
        del self.cached_allowed_options

    def get_available_options(self):
        """
        Get options available for this species-trait combination.

        Returns allowed_options if set, otherwise all options for the trait.
        Uses cached_allowed_options when available (via Prefetch to_attr or
        cached_property fallback).
        """
        allowed = self.cached_allowed_options
        if allowed:
            return sorted(allowed, key=lambda o: (o.sort_order, o.display_name))
        return self.trait.cached_options or list(
            self.trait.options.all().order_by("sort_order", "display_name")
        )


class FormType(models.TextChoices):
    TRUE = "true", "True Form"
    ALTERNATE = "alternate", "Alternate Form"
    DISGUISE = "disguise", "Disguise"


class DisguiseKind(models.TextChoices):
    """How a fake overlay is defeated (#1110). The pierce *contest* itself is the senior dev's
    domain (perception-vs-disguise / dispel); this just records which contest applies."""

    MUNDANE = "mundane", "Mundane Disguise"  # defeated by perception / inspection
    MAGICAL = "magical", "Magical Illusion"  # defeated by dispel / see-magic


class ConcealmentLevel(models.TextChoices):
    """What a disguise overlay conceals from an unpierced viewer (#1272).

    The control lives on the disguise form, not on the traits themselves — a given
    disguise declares what it hides. The pierce *contest* (perception/dispel) is the
    senior dev's domain; this just records the level its outcome reads through.
    """

    NONE = "none", "No Concealment"  # full trait + descriptor visible (default)
    DESCRIPTOR = "descriptor", "Descriptor Only"  # normalized value visible, descriptor hidden
    FULL = "full", "Full Concealment"  # traits hidden entirely


class SourceType(models.TextChoices):
    EQUIPPED_ITEM = "equipped_item", "Equipped Item"
    APPLIED_ITEM = "applied_item", "Applied Item"
    SPELL = "spell", "Spell"
    SYSTEM = "system", "System"


class DurationType(models.TextChoices):
    UNTIL_REMOVED = "until_removed", "Until Removed"
    REAL_TIME = "real_time", "Real Time"
    GAME_TIME = "game_time", "Game Time"
    SCENE = "scene", "Scene-Based"


class CharacterForm(PopsParentRowsMixin, SharedMemoryModel):
    """A saved set of form trait values for a character."""

    # The sheet's ``cached_forms`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("character", "cached_forms")]

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="forms",
    )
    name = models.CharField(max_length=100, blank=True, help_text="Optional form name")
    form_type = models.CharField(max_length=20, choices=FormType.choices, default=FormType.TRUE)
    is_player_created = models.BooleanField(
        default=False, help_text="True for player-created disguises"
    )
    concealment_level = models.CharField(
        max_length=20,
        choices=ConcealmentLevel.choices,
        default=ConcealmentLevel.NONE,
        help_text=(
            "What this disguise conceals from an unpierced viewer (#1272): "
            "NONE = full trait + descriptor, DESCRIPTOR = value only, FULL = nothing."
        ),
    )
    kit_instance = models.ForeignKey(
        "arxii.ItemInstance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="kit_disguise_forms",
        help_text=(
            "The disguise kit this DISGUISE form is the character's use of (#5403). One form "
            "per character per kit, so a kit handed on starts blank for its new holder."
        ),
    )
    persona = models.ForeignKey(
        SCENES_PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="kit_disguise_forms",
        help_text=(
            "The persona this kit disguise is worn as (#5403). Its details box holds what the "
            "disguise shows. Several kits may name one persona."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Character Form"
        verbose_name_plural = "Character Forms"
        constraints = [
            models.UniqueConstraint(
                fields=["character", "kit_instance"],
                condition=models.Q(kit_instance__isnull=False),
                name="character_form_one_per_kit",
            ),
        ]

    def __str__(self):
        if self.name:
            return f"{self.character}: {self.name}"
        return f"{self.character}: {self.get_form_type_display()}"

    @PrunedCachedProperty
    def cached_values(self) -> list["CharacterFormValue"]:
        """
        Get form values with related trait and option loaded.

        The target for Prefetch(..., to_attr=); without a prefetch it loads itself. Cleared
        by any ``CharacterFormValue`` save or delete (``PopsParentRowsMixin``, #5403), so a
        look reads the form's values once.
        """
        return list(self.values.select_related("trait", "option"))

    @PrunedCachedProperty
    def cached_markings(self) -> list["FormMarking"]:
        """The form's markings, oldest first, loaded once (#5403). Cleared by any
        ``FormMarking`` save or delete."""
        return list(self.markings.order_by("created_at", "pk"))


class CharacterFormValue(PopsParentRowsMixin, SharedMemoryModel):
    """A single trait value within a character's form."""

    # The form's ``cached_values`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("form", "cached_values")]

    form = models.ForeignKey(CharacterForm, on_delete=models.CASCADE, related_name="values")
    trait = models.ForeignKey(FormTrait, on_delete=models.CASCADE, related_name="character_values")
    option = models.ForeignKey(
        FormTraitOption, on_delete=models.CASCADE, related_name="character_values"
    )
    natural_option = models.ForeignKey(
        FormTraitOption,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="natural_for_values",
        help_text=(
            "The original/natural value — the 'reset to natural' target. Set at "
            "creation; cosmetic edits change ``option`` but never this."
        ),
    )

    class Meta:
        unique_together = [["form", "trait"]]
        verbose_name = "Character Form Value"
        verbose_name_plural = "Character Form Values"

    @PrunedCachedProperty
    def cached_components(self) -> list["FormValueComponent"]:
        """A blended value's components in order, loaded once (#5403). Cleared by any
        ``FormValueComponent`` save or delete."""
        return list(self.components.select_related("option").order_by("sort_order", "pk"))

    @PrunedCachedProperty
    def cached_natural_colors(self) -> list["NaturalColor"]:
        """The value's natural colors in order, loaded once (#5611). Cleared by any
        ``NaturalColor`` save or delete. A reader of many values fills these with one
        query (``world.forms.services.coloring.load_natural_colors``)."""
        return list(self.natural_colors.select_related("option").order_by("sort_order", "pk"))

    def __str__(self):
        return f"{self.form}: {self.trait.display_name}={self.option.display_name}"


class FormMarking(PopsParentRowsMixin, SharedMemoryModel):
    """A permanent skin feature of a specific body (#2985): tattoo, scar, brand,
    birthmark, or rune.

    Anchored on ``CharacterForm`` (not the sheet) so the render composition holds:
    a shapeshifted or successfully disguised body presents ITS form's markings,
    never the real form's. Markings carry NO visibility state of their own
    (#2985): the layer walk decides — a marking shows iff every worn layer at
    its region is see-through (exposing cut, sheer material, or worn open via
    the show verb). All writes go through
    ``world.forms.services.markings.grant_marking``.
    """

    # The form's ``cached_markings`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("form", "cached_markings")]

    form = models.ForeignKey(
        CharacterForm,
        on_delete=models.CASCADE,
        related_name="markings",
    )
    body_region = models.CharField(
        max_length=20,
        choices=BodyRegion.choices,
        help_text="Where on the body the marking sits (same vocabulary as equipment slots).",
    )
    kind = models.CharField(max_length=20, choices=MarkingKind.choices)
    name = models.CharField(
        max_length=100,
        help_text='The look-line label ("a columbina-mask tattoo").',
    )
    description = models.TextField(
        blank=True,
        help_text="Prose shown on close inspection / web detail.",
    )
    source = models.CharField(
        max_length=20,
        choices=MarkingSource.choices,
        default=MarkingSource.GM_GRANT,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "Form Marking"
        verbose_name_plural = "Form Markings"

    def __str__(self) -> str:
        return f"{self.form}: {self.name} ({self.get_body_region_display()})"


class CharacterFormState(SharedMemoryModel):
    """The character's two-slot active appearance state (#1110).

    - ``active_form`` is the **current real form** — what the body actually is right now (the true
      form unless shapeshifted). Shapeshift swaps this slot; it is always REAL.
    - ``active_fake_overlay`` is an optional **fake overlay** (a ``DISGUISE`` form) painted *over*
      the real form. The real form is preserved beneath and seen when the overlay is pierced.
      Single-slot for now (ordered-stack stacking is a deferred decision).

    Owner/staff ground-truth reads ignore the overlay and read ``active_form``; everyone else's
    composed view swaps in the overlay until they pierce it. The pierce *contest* (perception vs
    disguise / dispel) is the senior dev's domain — this only holds the slots + ``overlay_kind``.
    """

    character = models.OneToOneField(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="form_state",
    )
    active_form = models.ForeignKey(
        CharacterForm,
        on_delete=models.SET_NULL,
        null=True,
        related_name="active_for",
        help_text="The current REAL form (what the body actually is now).",
    )
    active_fake_overlay = models.ForeignKey(
        CharacterForm,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="overlay_for",
        help_text="Optional FAKE overlay (a DISGUISE form) presented over the real form (#1110).",
    )
    overlay_kind = models.CharField(
        max_length=20,
        choices=DisguiseKind.choices,
        blank=True,
        default="",
        help_text="How the active overlay is pierced (mundane vs magical). Blank ⇒ no overlay.",
    )

    class Meta:
        verbose_name = "Character Form State"
        verbose_name_plural = "Character Form States"

    @property
    def current_real_form(self) -> "CharacterForm | None":
        """The current real form — the canonical name for the ``active_form`` slot (#1110)."""
        return self.active_form

    def __str__(self):
        if self.active_form:
            return f"{self.character}: {self.active_form}"
        return f"{self.character}: No active form"


class FormCombatProfile(SharedMemoryModel):
    """A battle form's stat-suite — a package of stat modifiers applied while the form
    is active. Owns its ModifierSource rows; created on assumption, deleted on revert.
    """

    form = models.ForeignKey(
        CharacterForm,
        on_delete=models.CASCADE,
        related_name="combat_profiles",
        help_text="The ALTERNATE form this stat-suite belongs to.",
    )
    display_name = models.CharField(max_length=100, blank=True)
    depth = models.PositiveSmallIntegerField(
        default=0,
        help_text="Profile tier within the form; higher bands select deeper profiles.",
    )

    class Meta:
        ordering = ["form", "depth", "display_name"]

    def __str__(self) -> str:
        return self.display_name or f"{self.form} profile"


class FormCombatProfileEffect(SharedMemoryModel):
    """One stat modifier in a form's combat profile."""

    profile = models.ForeignKey(FormCombatProfile, on_delete=models.CASCADE, related_name="effects")
    target = models.ForeignKey(
        "arxii.ModifierTarget", on_delete=models.CASCADE, related_name="form_effects"
    )
    value = models.IntegerField(help_text="Modifier value (can be negative).")

    class Meta:
        ordering = ["profile", "target"]

    def __str__(self) -> str:
        return f"{self.profile}: {self.target} {self.value:+d}"


class AlternateSelf(SharedMemoryModel):
    """A character's access to an alternate self — a bundle of optional facets (form,
    stats, abilities, persona) swapped together on assumption. Each facet pointer is
    optional and may reference a shared catalog template or a unique one. ``tuning_value``
    parameterizes a shared template per-character (e.g. lycanthropy-thread strength).
    """

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="alternate_selves",
    )
    form = models.ForeignKey(
        CharacterForm,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="alternate_self_grants",
    )
    persona = models.ForeignKey(
        SCENES_PERSONA_FK,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="alternate_self_grants",
    )
    combat_profile = models.ForeignKey(
        FormCombatProfile,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="grants",
    )
    techniques = models.ManyToManyField(
        "arxii.Technique",
        blank=True,
        related_name="alternate_self_grants",
        limit_choices_to={"is_ultimate": False},
        help_text=(
            "Techniques granted on assuming this alternate self. Never an ultimate "
            "(#4098): an ultimate is reachable only by discovering it at Audere/Audere "
            "Majora; list this self's ultimates under ultimate techniques instead."
        ),
    )
    ultimate_techniques = models.ManyToManyField(
        "arxii.Technique",
        blank=True,
        related_name="ultimate_for_alternate_selves",
        limit_choices_to={"is_ultimate": True},
        help_text=(
            "#4731: ultimates this alternate self makes available at Audere. Choosing "
            "one of its cards in the reveal puts the character in this self. An ultimate also "
            "offered by her Path and Gift, a patron or a companion shows under that source instead "
            "and does not bring this self out."
        ),
    )
    tuning_value = models.IntegerField(null=True, blank=True)
    display_name = models.CharField(max_length=100, blank=True)
    thumbnail = models.ForeignKey(
        "arxii.Media",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="alternate_self_thumbnails",
        help_text=(
            "Thumbnail shown when this alternate self is active (overrides persona default)"
        ),
    )
    resonance = models.ForeignKey(
        "arxii.Resonance",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="alternate_self_grants",
        help_text=(
            "When set, assuming this alternate self shifts the character's "
            "technique variant resolution to this resonance (#1619). The GIFT "
            "thread's level still determines which variant tier unlocks; only "
            "the resonance axis changes. Null = no resonance shift."
        ),
    )

    assumption_act = models.ForeignKey(
        "arxii.CompromiseActType",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "What choosing to become this self pays into her aura, through the normal gain. "
            "Blank pays nothing. A change forced on her, such as a moon, never pays."
        ),
    )

    revert_kind = models.CharField(
        max_length=20,
        choices=AlternateSelfRevertKind.choices,
        default=AlternateSelfRevertKind.AUTOMATIC,
        help_text=(
            "Whether this self drops away when Audere ends, or persists until "
            "someone talks the character down."
        ),
    )
    emergence_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="alternate_self_emergences",
        help_text=(
            "Behavior-altering condition applied while this self is out. "
            "Required when the self must be talked down."
        ),
    )

    class Meta:
        ordering = ["character", "display_name"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        revert_kind=AlternateSelfRevertKind.TALKED_DOWN,
                        emergence_condition__isnull=False,
                    )
                    | models.Q(
                        revert_kind=AlternateSelfRevertKind.AUTOMATIC,
                        emergence_condition__isnull=True,
                    )
                ),
                name="alternate_self_talked_down_needs_condition",
            ),
        ]

    def __str__(self) -> str:
        return self.display_name or f"{self.character} alt-self"

    @property
    def shown_name(self) -> str:
        """The name a player reads for this self: its display name, else its persona's
        name, else "an alternate self" (#4731). Never ``__str__``, which names the sheet."""
        if self.display_name:
            return self.display_name
        if self.persona is not None:
            return self.persona.name
        return "an alternate self"

    def clean(self) -> None:
        super().clean()
        if self.revert_kind != AlternateSelfRevertKind.TALKED_DOWN:
            if self.emergence_condition is not None:
                raise ValidationError(
                    {
                        "emergence_condition": (
                            "An automatic revert cannot carry a condition; a behavior-altering "
                            "condition would block the revert."
                        )
                    }
                )
            return
        if self.emergence_condition is None:
            raise ValidationError(
                {"emergence_condition": "A self that must be talked down needs a condition."}
            )
        if not self.emergence_condition.category.alters_behavior:
            raise ValidationError(
                {
                    "emergence_condition": (
                        "Talking down only means something for a behavior-altering condition."
                    )
                }
            )


class ActiveAlternateSelf(SharedMemoryModel):
    """The currently-assumed alternate self + per-facet return anchors. One per character.
    Holds return_form/return_persona (the form/persona to revert to). ``in_control`` is a
    DERIVED property (added in a later task) — NOT stored here.
    """

    character = models.OneToOneField(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="active_alternate_self",
    )
    alternate_self = models.ForeignKey(
        AlternateSelf,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="active_for",
    )
    return_form = models.ForeignKey(
        CharacterForm,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="return_for_active",
    )
    return_persona = models.ForeignKey(
        SCENES_PERSONA_FK,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="return_for_active",
    )
    assumed_at_audere = models.BooleanField(
        default=False,
        help_text=(
            "Set when the character took on this self by choosing its card in the Audere "
            "ultimate reveal (#4731); Audere's end reverts such a self when it reverts on "
            "its own. False for a self she put on herself."
        ),
    )

    class Meta:
        ordering = ["character"]

    def __str__(self) -> str:
        return f"{self.character}: {self.alternate_self or 'no active alt-self'}"


class TemporaryFormChangeManager(GuardedSharedMemoryManager):
    """Manager with convenience methods for temporary changes."""

    def active(self):
        """Return non-expired temporary changes."""
        now = timezone.now()
        return self.exclude(duration_type=DurationType.REAL_TIME, expires_at__lt=now)


class TemporaryFormChange(PopsParentRowsMixin, SharedMemoryModel):
    """A temporary override applied on top of the active form."""

    # The sheet's ``cached_temporary_form_changes`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("character", "cached_temporary_form_changes")
    ]

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="temporary_form_changes",
    )
    trait = models.ForeignKey(FormTrait, on_delete=models.CASCADE, related_name="temporary_changes")
    option = models.ForeignKey(
        FormTraitOption, on_delete=models.CASCADE, related_name="temporary_changes"
    )
    source_type = models.CharField(max_length=20, choices=SourceType.choices)
    source_id = models.PositiveIntegerField(
        null=True, blank=True, help_text="ID of the source object"
    )
    duration_type = models.CharField(max_length=20, choices=DurationType.choices)
    expires_at = models.DateTimeField(null=True, blank=True, help_text="For real-time duration")
    expires_after_scenes = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="For scene-based duration"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TemporaryFormChangeManager()

    class Meta:
        verbose_name = "Temporary Form Change"
        verbose_name_plural = "Temporary Form Changes"

    def __str__(self):
        return (
            f"{self.character}: {self.trait.display_name}="
            f"{self.option.display_name} ({self.get_duration_type_display()})"
        )

    def is_lapsed_at(self, now: datetime) -> bool:
        """Whether a real-time change has run out at ``now``: the
        ``TemporaryFormChangeManager.active`` filter in Python."""
        return (
            self.duration_type == DurationType.REAL_TIME
            and self.expires_at is not None
            and self.expires_at < now
        )

    def is_expired(self) -> bool:
        """Check if this temporary change has expired."""
        if self.duration_type == DurationType.UNTIL_REMOVED:
            return False
        if self.duration_type == DurationType.REAL_TIME and self.expires_at:
            return timezone.now() > self.expires_at
        # Game time and scene-based require external tracking
        return False


class PersonaTraitDescriptor(PopsParentRowsMixin, SharedMemoryModel):
    """What one persona shows for one appearance trait (red hair -> 'Crimson').

    Scoped per ``(persona, trait)`` so one shared physical form can read differently
    under different personas. The row is identity-bearing and therefore never
    auto-copied across a character's personas (the descriptor privacy invariant —
    enforced once multi-persona creation lands, slice 2). ``text`` is the player's free
    text; blank text or no row means "no descriptor": rendering falls back to the
    normalized option's display value. ``option`` is the option the persona shows in
    place of the body's own (#5403), so a row has an option, a text or both. Clear the
    text through ``world.forms.services.clear_trait_descriptor``, which keeps a row that
    has a shown option.
    """

    # The persona's ``cached_trait_descriptors`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("persona", "cached_trait_descriptors")]

    persona = models.ForeignKey(
        SCENES_PERSONA_FK,
        on_delete=models.CASCADE,
        related_name="trait_descriptors",
        help_text="The presented face this descriptor belongs to.",
    )
    trait = models.ForeignKey(
        FormTrait,
        on_delete=models.CASCADE,
        related_name="persona_descriptors",
        help_text="The appearance trait this describes.",
    )
    text = models.CharField(
        max_length=120,
        blank=True,
        help_text="Free-text flavor for the trait (e.g. 'Robin's-egg', 'Crimson').",
    )
    option = models.ForeignKey(
        FormTraitOption,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="persona_descriptors",
        verbose_name="Shown option",
    )

    class Meta:
        unique_together = [["persona", "trait"]]
        ordering = ["persona", "trait"]
        verbose_name = "Persona Trait Descriptor"
        verbose_name_plural = "Persona Trait Descriptors"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(option__isnull=False) | ~models.Q(text=""),
                name="persona_descriptor_option_or_text",
                violation_error_message="Set a shown option or write a text.",
            ),
        ]

    def __str__(self):
        shown = self.text or (self.option.display_name if self.option is not None else "")
        return f"{self.persona}: {self.trait.display_name}='{shown}'"

    def clean(self) -> None:
        super().clean()
        if self.option is not None and self.option.trait_id != self.trait_id:
            raise ValidationError({"option": "This option belongs to another trait."})


class AppearanceChangeLog(SharedMemoryModel):
    """Append-only record of an appearance edit, for continuity across roster handoffs.

    Captures what changed, who changed it, and an optional note, so a player who
    inherits a roster character can see that the blue hair was dyed — and what it was
    before.
    """

    form = models.ForeignKey(
        CharacterForm,
        on_delete=models.CASCADE,
        related_name="appearance_changes",
        help_text="The real form whose trait was edited.",
    )
    persona = models.ForeignKey(
        SCENES_PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="appearance_changes",
        help_text="The persona presenting when the edit was made (descriptor owner).",
    )
    trait = models.ForeignKey(
        FormTrait, on_delete=models.CASCADE, related_name="appearance_changes"
    )
    from_option = models.ForeignKey(
        FormTraitOption, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    to_option = models.ForeignKey(
        FormTraitOption, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    from_text = models.CharField(max_length=120, blank=True, help_text="Prior descriptor.")
    to_text = models.CharField(max_length=120, blank=True, help_text="New descriptor.")
    actor_persona = models.ForeignKey(
        SCENES_PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="appearance_changes_made",
        help_text="Who made the change (own persona for self-edits; null for system/staff).",
    )
    note = models.CharField(max_length=255, blank=True, help_text="Optional in-fiction note.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Appearance Change Log"
        verbose_name_plural = "Appearance Change Logs"

    def __str__(self):
        return f"{self.form}: {self.trait.display_name} change"


class FormValueComponent(PopsParentRowsMixin, SharedMemoryModel):
    """One component color/value of a blended trait value (#2632).

    When a ``CharacterFormValue`` sits on its trait's ``composite_option``
    (multihued hair, mismatched eyes), these rows list the ACTUAL components
    in order — so the normalized layer can render "red-green" instead of the
    umbrella word alone. This matters under disguise: descriptor concealment
    hides the distinctive prose, but "a masked figure with red-green hair" is
    what a witness genuinely sees, and hiding the components would leak less
    than reality warrants.
    """

    # The value's ``cached_components`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("value", "cached_components")]

    value = models.ForeignKey(
        CharacterFormValue,
        on_delete=models.CASCADE,
        related_name="components",
    )
    option = models.ForeignKey(
        FormTraitOption,
        on_delete=models.PROTECT,
        related_name="component_of_values",
        help_text="One actual component of the blend (e.g. 'red').",
    )
    sort_order = models.PositiveSmallIntegerField(
        default=0,
        help_text="Blend order — first is the base/dominant component.",
    )

    class Meta:
        unique_together = [["value", "option"]]
        ordering = ["sort_order", "pk"]
        verbose_name = "Form Value Component"
        verbose_name_plural = "Form Value Components"

    def __str__(self):
        return f"{self.value_id}: {self.option.display_name} (#{self.sort_order})"


class NaturalColor(PopsParentRowsMixin, SharedMemoryModel):
    """One color of the coloring a character was born with (#5611).

    Character creation lets a player give a hair, eye or skin color an exact shade, and
    a second color with a place for it. Those choices are the natural coloring (owner
    ruling 2026-12-07: "we will have dyes, wigs, contacts, whatever... this means we need
    to know someone's natural coloring"). They are kept here, apart from
    ``FormValueComponent``, because a dye in play deletes the components and replaces
    ``CharacterFormValue.option``, and ``natural_option`` remembers one option only. No
    cosmetic edit writes or deletes these rows, so washing a dye out brings the whole
    natural coloring back.

    A feature of one color with an exact shade has one row. A feature with a pattern
    has two: ``sort_order`` 0 is the base and 1 is the second color, whose ``pattern``
    says where it sits, and the value then sits on its trait's ``composite_option``. A
    plain pick has no row. So a feature has a pattern exactly when it has a second row,
    and the constraints below allow nothing else. ``option`` is the listed color the
    row is named for, or the trait's
    ``unnatural_option`` for a color the species does not normally have, which is then
    named by its color band (``world.forms.colors.band_of``) and reads "Uncanny" to
    players.

    Play state: the rows go with the form value.
    """

    # The value's ``cached_natural_colors`` list.
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("value", "cached_natural_colors")]

    value = models.ForeignKey(
        CharacterFormValue,
        on_delete=models.CASCADE,
        related_name="natural_colors",
    )
    sort_order = models.PositiveSmallIntegerField(
        default=0,
        help_text="0 is the base color; 1 is the second color of a pattern.",
    )
    option = models.ForeignKey(
        FormTraitOption,
        on_delete=models.PROTECT,
        related_name="natural_colors",
        help_text="The listed color this is named for, or the trait's uncanny option.",
    )
    color_hex = models.CharField(
        max_length=7,
        blank=True,
        validators=[RegexValidator(HEX_COLOR_PATTERN, "Enter a color as #rrggbb.")],
        help_text="The exact color, as #rrggbb. Blank is the option's own color.",
    )
    shade = models.CharField(
        max_length=10,
        choices=ColorShade.choices,
        blank=True,
        default="",
        help_text="The word after the color's name: pale, light, deep or dark.",
    )
    description = models.CharField(
        max_length=COLOR_DESCRIPTION_MAX_LENGTH,
        blank=True,
        help_text="The player's own words for an uncanny color ('sea-glass').",
    )
    pattern = models.CharField(
        max_length=20,
        choices=ColorPattern.choices,
        blank=True,
        default="",
        help_text=(
            "Where this second color sits: streaks, tips, a ring, an eye each. Blank on "
            "the base color."
        ),
    )

    class Meta:
        ordering = ["sort_order", "pk"]
        verbose_name = "Natural color"
        verbose_name_plural = "Natural colors"
        constraints = [
            models.UniqueConstraint(
                fields=["value", "sort_order"], name="naturalcolor_one_per_place"
            ),
            models.CheckConstraint(
                # The base color, or a second color with the place it sits.
                condition=(
                    models.Q(sort_order=0, pattern="")
                    | (models.Q(sort_order=1) & ~models.Q(pattern=""))
                ),
                name="naturalcolor_base_or_placed_second",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.value_id}: {self.option.display_name} (#{self.sort_order})"


class CharacterKnownStyle(SharedMemoryModel):
    """A character knows how to produce an exotic (requires_teaching) option (#2632).

    Learned by having it done: an NPC stylist's exotic service, or a knowing PC
    stylist applying it to you, grants the row. A choose-at-use cosmetic
    (Styling Kit) requires the ACTING character to hold one for the option.
    """

    character_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="known_styles",
    )
    option = models.ForeignKey(
        FormTraitOption,
        on_delete=models.CASCADE,
        related_name="knowers",
    )
    learned_at = models.DateTimeField(auto_now_add=True)
    taught_by_label = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="Display name of who taught it (stylist NPC, a PC stylist).",
    )

    class Meta:
        unique_together = [["character_sheet", "option"]]
        verbose_name = "Character Known Style"
        verbose_name_plural = "Character Known Styles"

    def __str__(self):
        return f"sheet {self.character_sheet_id} knows {self.option.display_name}"


class DetailsBox(PopsParentRowsMixin, SharedMemoryModel):
    """The physical details a persona shows in place of the real ones (#5403).

    A primary persona has no box: it reads the character sheet. A kit disguise has none of
    its own: it is worn as a persona (``CharacterForm.persona``) and shows that persona's box.
    A blank column is a line nobody filled in. What a box shows for a trait is the persona's
    ``PersonaTraitDescriptor`` rows, never a column here.
    """

    # The persona's ``cached_details_box`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("persona", "cached_details_box")]

    persona = models.OneToOneField(
        SCENES_PERSONA_FK,
        on_delete=models.CASCADE,
        related_name="details_box",
    )
    shown_species = models.ForeignKey(
        Species,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="shown_on_boxes",
    )
    shown_gender = models.ForeignKey(
        "arxii.Gender",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="shown_on_boxes",
    )
    shown_pronouns = models.ForeignKey(
        "arxii.Pronouns",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="shown_on_boxes",
    )
    shown_age = models.PositiveSmallIntegerField(null=True, blank=True)
    shown_height_band = models.ForeignKey(
        HeightBand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="shown_on_boxes",
    )

    class Meta:
        ordering = ["pk"]
        verbose_name = "details box"
        verbose_name_plural = "details boxes"

    @PrunedCachedProperty
    def cached_hidden_features(self) -> list["HiddenFeature"]:
        """How this box hides each of its parts, loaded once (#5403). Cleared by any
        ``HiddenFeature`` save or delete (``PopsParentRowsMixin``)."""
        return list(self.hidden_features.order_by("pk"))

    def __str__(self) -> str:
        return f"{self.persona.name}: details box"

    def clean(self) -> None:
        super().clean()
        # A non-field error: the persona column is read-only on the admin form.
        if self.persona_id is not None and self.persona.persona_type == PersonaType.PRIMARY:
            msg = "A primary persona has no details box."
            raise ValidationError(msg)


class HiddenFeature(PopsParentRowsMixin, SharedMemoryModel):
    """How one persona hides one trait, marking, Mage Scar or corruption condition (#5403).

    A row names at most one of the four targets. A corruption condition hidden here keeps its
    look off the Status line, as the strongest kit concealment does; what it triggers shows.
    A row with no target is one whose target was deleted: the target columns are SET_NULL so
    the player's words stay.
    """

    # The box's ``cached_hidden_features`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("box", "cached_hidden_features")]

    box = models.ForeignKey(DetailsBox, on_delete=models.CASCADE, related_name="hidden_features")
    trait = models.ForeignKey(
        FormTrait,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="hidden_features",
    )
    marking = models.ForeignKey(
        FormMarking,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="hidden_features",
    )
    scar_template = models.ForeignKey(
        "arxii.MagicalAlterationTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="hidden_features",
        verbose_name="Mage scar",
    )
    corruption_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="hidden_features",
        verbose_name="Corruption",
    )
    how = models.CharField(max_length=200, verbose_name="How hidden")

    class Meta:
        ordering = ["box", "pk"]
        verbose_name = "hidden feature"
        constraints = [
            models.CheckConstraint(
                # At most one target: some three of the four are empty.
                condition=(
                    models.Q(trait__isnull=True, marking__isnull=True, scar_template__isnull=True)
                    | models.Q(
                        trait__isnull=True,
                        marking__isnull=True,
                        corruption_condition__isnull=True,
                    )
                    | models.Q(
                        trait__isnull=True,
                        scar_template__isnull=True,
                        corruption_condition__isnull=True,
                    )
                    | models.Q(
                        marking__isnull=True,
                        scar_template__isnull=True,
                        corruption_condition__isnull=True,
                    )
                ),
                name="hidden_feature_at_most_one_target",
                violation_error_message="A hidden feature names one thing.",
            ),
            models.UniqueConstraint(
                fields=["box", "trait"],
                condition=models.Q(trait__isnull=False),
                name="hidden_feature_one_per_trait",
            ),
            models.UniqueConstraint(
                fields=["box", "marking"],
                condition=models.Q(marking__isnull=False),
                name="hidden_feature_one_per_marking",
            ),
            models.UniqueConstraint(
                fields=["box", "scar_template"],
                condition=models.Q(scar_template__isnull=False),
                name="hidden_feature_one_per_scar",
            ),
            models.UniqueConstraint(
                fields=["box", "corruption_condition"],
                condition=models.Q(corruption_condition__isnull=False),
                name="hidden_feature_one_per_corruption",
            ),
        ]

    def __str__(self) -> str:
        return f"box {self.box_id}: {self.how}"


class LookResult(PopsParentRowsMixin, SharedMemoryModel):
    """One viewer's one roll against one face or one thing, per scene or per day (#5403, #5423).

    A face is a persona with any kit disguise on it; a thing is an item instance. Exactly
    one of the two is set. The look, every study and identify read this same row: one roll
    covers them all. ``day`` is set only where there is no scene. What a lower success shows
    is not stored: it is drawn from this row. SQLite does not enforce the unique constraints
    (``nulls_distinct``), so the writer uses ``get_or_create``.
    """

    # The viewer's ``cached_look_results`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("viewer", "cached_look_results")]

    viewer = models.ForeignKey(
        CHARACTER_SHEET_MODEL, on_delete=models.CASCADE, related_name="look_results"
    )
    persona = models.ForeignKey(
        SCENES_PERSONA_FK,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="look_results",
    )
    item_instance = models.ForeignKey(
        "arxii.ItemInstance",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="look_results",
    )
    disguise_form = models.ForeignKey(
        CharacterForm,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="look_results",
    )
    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="look_results",
    )
    day = models.DateField(null=True, blank=True)
    success_level = models.SmallIntegerField()

    class Meta:
        ordering = ["pk"]
        verbose_name = "look result"
        constraints = [
            models.UniqueConstraint(
                fields=["viewer", "persona", "disguise_form", "scene", "day"],
                condition=models.Q(persona__isnull=False),
                nulls_distinct=False,
                name="look_result_one_per_face_per_scene_or_day",
            ),
            models.UniqueConstraint(
                fields=["viewer", "item_instance", "scene", "day"],
                condition=models.Q(item_instance__isnull=False),
                nulls_distinct=False,
                name="look_result_one_per_item_per_scene_or_day",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(persona__isnull=False, item_instance__isnull=True)
                    | models.Q(persona__isnull=True, item_instance__isnull=False)
                ),
                name="look_result_face_or_item",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(scene__isnull=False, day__isnull=True)
                    | models.Q(scene__isnull=True, day__isnull=False)
                ),
                name="look_result_scene_or_day",
            ),
        ]

    def __str__(self) -> str:
        if self.item_instance_id is not None:
            return f"sheet {self.viewer_id} item {self.item_instance_id}"
        return f"sheet {self.viewer_id} persona {self.persona_id}"


class LookOutcomeAward(OutcomeTierAward):
    """The chance each hidden detail shows at one check outcome of a look (#5403).

    A missing row shows nothing.
    """

    detail_chance_percent = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(100)],
        verbose_name="Chance per detail (percent)",
    )

    class Meta(OutcomeTierAward.Meta):
        verbose_name = "look outcome award"

    def __str__(self) -> str:
        return f"{self.outcome_tier.name}: {self.detail_chance_percent}%"
