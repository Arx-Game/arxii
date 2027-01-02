"""Models for items, equipment, and inventory."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from evennia_extensions.models import Media
    from world.conditions.models import DamageType
    from world.items.crafting.models import ItemAccent, ItemMaterial
    from world.items.gems.models import Adornment
    from world.items.market.models import MarketSale
    from world.mechanics.models import ModifierTarget
    from world.societies.models import LegendEntry

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models.functions import Now
from django.utils import timezone
from django.utils.functional import cached_property
from evennia.objects.models import ObjectDB

from actions.constants import TargetKind
from core.descriptors import ReverseOneToOneOrNone
from core.managers import ArxSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import (
    PopsParentRowsMixin,
    PrunedCachedProperty,
    pop_cached_rows,
)
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.checks.constants import (
    VOW_ONLY_SIZE_REFUSAL,
    ModifierSize,
    is_vow_only_size,
)
from world.contributors.models import CreditedContent
from world.forms.models import ConcealmentLevel, DisguiseKind
from world.items.constants import (
    ARMOR_TEMPLATE_KINDS,
    PROVENANCE_EVENT_TYPES,
    SHIELD_TEMPLATE_KINDS,
    WEAPON_TEMPLATE_KINDS,
    WORN_TEMPLATE_KINDS,
    BodyRegion,
    ContainerAccessPolicy,
    EquipmentLayer,
    GearArchetype,
    KeepsakeSubject,
    OwnershipEventType,
    RecycleRequestStatus,
    ShowcaseMode,
    StyleAudacity,
    StyleEra,
    WearFamily,
)
from world.locations.constants import StatKey

# Cross-app FK strings used by multiple fields below. Centralized to avoid the
# duplicated-literal SonarCloud smell (python:S1192).
_CHARACTER_SHEET_FK = "arxii.CharacterSheet"
_PERSONA_FK = "arxii.Persona"
_ITEM_INSTANCE_FK = "arxii.ItemInstance"
SOCIETY_MODEL = "arxii.Society"
CHECK_TYPE_MODEL = "arxii.CheckType"
FACET_MODEL = "arxii.Facet"
RESONANCE_MODEL = "arxii.Resonance"
SILHOUETTE_MODEL = "arxii.Silhouette"
STYLE_MODEL = "arxii.Style"
OUTFIT_MODEL = "arxii.Outfit"


class QualityTier(NaturalKeyMixin, SharedMemoryModel):
    """
    Discrete quality level for items, reusable across systems.

    Color-coded tiers (e.g., Common=white, Fine=green, Masterwork=purple)
    provide consistent visual language for quality/difficulty throughout the game.

    Carries `NaturalKeyMixin` (#3006 task 6b, mirroring `MaterialCategory`): `name`
    is already unique, so it needs no schema change. Required so
    `CraftingSkillCap.max_quality_tier` — an FK-by-name value in lore-authored
    crafting fixtures — can resolve at content-load time instead of crashing
    `_resolve_natural_key_fields` with a missing `get_by_natural_key`.
    """

    name = models.CharField(max_length=50, unique=True)
    color_hex = models.CharField(
        max_length=7,
        validators=[
            RegexValidator(r"^#[0-9A-Fa-f]{6}$", "Must be a hex color (#RRGGBB)."),
        ],
        help_text="Hex color code for UI display (e.g., '#00FF00').",
    )
    numeric_min = models.PositiveIntegerField(
        help_text="Lower bound of the internal numeric quality range.",
    )
    numeric_max = models.PositiveIntegerField(
        help_text="Upper bound of the internal numeric quality range.",
    )
    stat_multiplier = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(10)],
        help_text="Multiplier applied to base stats for items of this tier.",
    )
    sort_order = models.PositiveIntegerField(
        default=0,
        help_text="Display ordering (lower = worse quality).",
    )
    modifier_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text=(
            "The level a worn item of this quality counts at when its check modifier "
            "has a size (#4628). With the size it reads the modifier value table. "
            "Blank keeps such items at their flat authored check modifiers."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["sort_order"]
        constraints = [
            models.CheckConstraint(
                check=models.Q(numeric_min__lte=models.F("numeric_max")),
                name="items_quality_tier_min_lte_max",
            )
        ]

    def __str__(self) -> str:
        return self.name

    @classmethod
    def for_score(cls, score: int) -> QualityTier | None:
        """Resolve a numeric quality score to the tier whose [min, max] contains it.

        Below the lowest range clamps to the lowest tier; above the highest
        clamps to the highest. Returns None only when no tiers exist.
        """
        match = cls.objects.filter(numeric_min__lte=score, numeric_max__gte=score).first()
        if match is not None:
            return match
        ordered = cls.objects.order_by("sort_order")
        first = ordered.first()
        if first is not None and score < first.numeric_min:
            return first
        return ordered.last()


class AccentLevel(SharedMemoryModel):
    """Benefit-only quality ladder for crafted Accents (#2878).

    Deliberately separate from ``QualityTier``: an Accent is a value-add the
    crafter works into a piece (allure, menace, …), so the ladder has no
    "poor" end — level 1 is already a benefit. The adverb names double as
    display grammar ("a quite menacing accent"). The reachable rung is
    thread-capped (``world.items.crafting.constants.BASE_MAX_ACCENT_LEVEL``
    plus one per thread woven into the crafting skill).
    """

    level = models.PositiveSmallIntegerField(
        unique=True,
        help_text="Rung on the accent ladder (1 = slightly … 7 = legendarily).",
    )
    name = models.CharField(
        max_length=50,
        unique=True,
        help_text="Adverb used in display grammar (e.g. 'quite', 'extremely').",
    )

    class Meta:
        ordering = ["level"]

    def __str__(self) -> str:
        return f"{self.name} ({self.level})"


class MaterialCategory(NaturalKeyMixin, SharedMemoryModel):
    """A crafting-equivalence class of materials (e.g. "Precious Gemstones").

    Recipes may target a category so that any member template satisfies the
    requirement. This is the *eligibility* axis only — value/magnitude is a
    separate concern deferred to Build 0b (the gemstone-value ladder). FK
    direction is specific→general (ADR-0010): templates point here; this model
    imports nothing from its consumers.

    Carries `NaturalKeyMixin` (#3006, mirroring `ItemTemplate`): `name` is
    already unique, so it needs no schema change. Not itself registered in
    `CONTENT_MODELS` (tuning stays out, same reasoning as `ItemTemplate`) —
    this exists so `CraftingMaterialRequirement`'s material_category branch of
    its recipe/item_template/material_category XOR natural key resolves
    portably instead of falling back to a raw pk.
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, default="")
    sort_order = models.PositiveIntegerField(
        default=0,
        help_text="Display ordering (lower first).",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "material categories"

    def __str__(self) -> str:
        return self.name


class InteractionType(SharedMemoryModel):
    """
    An action that can be performed on an item (eat, drink, read, wield, etc.).

    Item templates declare supported interactions via M2M. Adding new interaction
    types requires only a new DB row, not code changes.
    """

    name = models.CharField(
        max_length=50,
        unique=True,
        help_text="Internal identifier (e.g., 'eat', 'wield', 'study').",
    )
    label = models.CharField(
        max_length=50,
        help_text="Player-facing label (e.g., 'Eat', 'Wield', 'Study').",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of what this interaction does.",
    )

    def __str__(self) -> str:
        return self.label


class WeaponClass(NaturalKeyMixin, SharedMemoryModel):
    """Weighted strength/agility blend for a weapon archetype (#2879).

    Replaces the #2858 small/medium/heavy override: rather than picking one
    stat wholesale, a template's WeaponClass blends strength and agility by
    weight at the check-resolution seam (world.combat.stat_mapping). Evocative
    names double as player-facing vocabulary ("a crossbow is a precision
    weapon").
    """

    name = models.CharField(max_length=60, unique=True)
    strength_tenths = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(10)],
        help_text=(
            "Strength's share of the blend, in tenths (0-10). Agility's share "
            "is 10 minus this value. 10 = pure strength (e.g. a maul), 0 = "
            "pure agility (e.g. a crossbow — stored mechanical energy, no "
            "physical pull)."
        ),
    )
    gear_archetype = models.CharField(
        max_length=20,
        choices=GearArchetype.choices,
        blank=True,
        default="",
        help_text=(
            "Typical archetype for this weapon class, advisory only. "
            "ItemTemplate.gear_archetype remains authoritative for physics "
            "gates (wind penalty, lance maneuvers, hands, covenant gear "
            "compatibility) — this field does not drive them."
        ),
    )
    default_damage = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Reference damage at Common quality, for content authors gridding out the "
            "weapon-class catalog (e.g. future ItemTemplate.base_weapon_damage authoring). "
            "Not read by any code path today."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]
        lookup_table = True

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                check=models.Q(strength_tenths__lte=10),
                name="items_weaponclass_strength_tenths_max_ten",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class ItemTemplate(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Archetype definition for an item type (e.g., "iron longsword", "silk shirt").

    Templates define shared base properties. Individual items in the world are
    ItemInstance records that reference their template for defaults, with
    per-instance overrides for customization (custom names, descriptions, etc.).

    Carries `NaturalKeyMixin` (#2266 review fix) so the content pipeline's
    emitted fixture JSON (natural-key format, no "pk" key) resolves an
    existing same-name row on `loaddata` instead of blind-INSERTing into it
    and raising `IntegrityError` on the unique `name` constraint. Per #946,
    `loaddata` on a `SharedMemoryModel` can INSERT via a natural key but
    cannot UPDATE — the identity map returns the cached instance before the
    new field values land. `core_management.content_fixtures.load_entries`
    (`update_or_create`) remains the only update-safe path; the emitted
    fixture JSON is fresh-DB/insert-or-resolve only.
    """

    # Reverse-OneToOne safe accessor (#2386): this template's gem-type sidecar,
    # or None if the template is not a gem type (Build 0b).
    gem_type_or_none = ReverseOneToOneOrNone("gem_details")

    name = models.CharField(max_length=200, unique=True)
    description = models.TextField(
        blank=True,
        help_text="Default full description when examined. Instances can override.",
    )
    weight = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=0,
        help_text="Base weight of the item.",
    )
    size = models.PositiveIntegerField(
        default=1,
        help_text=("Size value for container nesting. Smaller items fit inside larger containers."),
    )
    value = models.PositiveIntegerField(
        default=0,
        help_text="Base gold value for trading/selling.",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Inactive templates cannot be used to create new items.",
    )
    primum_substance = models.ForeignKey(
        "arxii.Substance",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="primum_templates",
        help_text=(
            "The substance this template is the Primum item of (#5125). One template per "
            "substance. Blank for every other item."
        ),
    )
    material_category = models.ForeignKey(
        "arxii.MaterialCategory",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="templates",
        help_text=(
            "Optional crafting-equivalence class this template belongs to "
            "(e.g. Precious Gemstones). Null = not a categorised material."
        ),
    )
    material_grade = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Quality-score head start this material contributes when consumed "
            "in crafting (#2878): the crafted piece's quality score is the "
            "skill-capped roll plus the staged materials' quantity-weighted "
            "mean grade. 0 for non-materials. Materials never scale item "
            "stats directly — grade reaches everything through quality."
        ),
    )
    supports_open_close = models.BooleanField(
        default=False,
        help_text="Whether instances can be opened/closed (coats, bags, lockets).",
    )
    interactions = models.ManyToManyField(
        InteractionType,
        through="TemplateInteraction",
        blank=True,
        related_name="templates",
        help_text="Actions that can be performed on items of this type.",
    )
    is_container = models.BooleanField(
        default=False,
        help_text="Whether this item can hold other items.",
    )
    is_wardrobe = models.BooleanField(
        default=False,
        help_text="Whether instances of this template can store Outfit definitions.",
    )
    # Skin-coverage semantics (#2846): a non-revealing garment fully covers the body regions
    # of its slots — it blocks felt sun exposure there (world.species.sun_exposure) and, in a
    # future slice, hides tattoos/skin marks on those regions. A revealing garment covers its
    # slots for wardrobe purposes but exposes skin: it contributes only its authored
    # GarmentMitigation SUN rows (a lace veil, a sheer wrap) and will not conceal marks.
    is_revealing = models.BooleanField(
        default=False,
        help_text="Whether this garment leaves the skin of its covered regions exposed.",
    )
    container_capacity = models.PositiveIntegerField(
        default=0,
        help_text="Maximum number of items this container can hold.",
    )
    container_max_item_size = models.PositiveIntegerField(
        default=0,
        help_text="Maximum size of items that fit inside this container.",
    )
    is_stackable = models.BooleanField(
        default=False,
        help_text="Whether items of this type can be stacked.",
    )
    max_stack_size = models.PositiveIntegerField(
        default=1,
        help_text="Maximum quantity in a single stack.",
    )
    is_consumable = models.BooleanField(
        default=False,
        help_text="Whether this item has limited uses/charges.",
    )
    max_charges = models.PositiveIntegerField(
        default=0,
        help_text="Maximum charges for consumable items.",
    )
    on_use_pool = models.ForeignKey(
        "arxii.ConsequencePool",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Consequences applied when this item is used (null = not usable).",
    )
    on_use_check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Null = deterministic apply; set = roll a check and select from the pool.",
    )
    on_use_difficulty_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Authored target difficulty for the on-use check. Required iff "
            "on_use_check_type set. Authored as a level (0 = no difficulty): the roll "
            "meets that level's baseline."
        ),
    )
    on_use_target_kind = models.CharField(
        max_length=20,
        choices=TargetKind.choices,
        null=True,
        blank=True,
        help_text=(
            "Required kind of an external on-use target. Null = self-use only "
            "(no external target accepted). CHARACTER/ITEM/ROOM = an external "
            "target of that kind is required, validated by UseItemAction."
        ),
    )
    requires_attunement = models.BooleanField(
        default=False,
        help_text=(
            "When true, this template's mechanics are inert for an unattuned holder "
            "(#3430). Writers: the touchstone ritual (attune_touchstone, resonance-tied "
            "items only) and staff admin edits on ItemInstance.attuned_to_character_sheet "
            "— unchanged by this flag. Enforcement: collect_check_modifiers' EQUIPMENT "
            "block (world.checks.services) only emits this template's ItemCheckModifier "
            "contributions for an instance both equipped by and attuned to the acting "
            "character; use_item (world.items.services.usage) refuses on-use dispatch the "
            "same way. Stacking: with multiple equipped instances of a flagged template, "
            "the modifier applies once iff at least one is attuned to the holder — "
            "attunement never multiplies a bonus."
        ),
    )
    is_craftable = models.BooleanField(
        default=False,
        help_text="Whether this item can be crafted by players.",
    )
    minimum_quality_tier = models.ForeignKey(
        QualityTier,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="minimum_for_templates",
        help_text="Minimum quality tier this item can be crafted at.",
    )
    tied_resonance = models.ForeignKey(
        RESONANCE_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tied_item_templates",
        help_text="Resonance this item archetype is thematically tied to (a touchstone).",
    )
    resonance_tier = models.ForeignKey(
        "arxii.ResonanceTier",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Potency tier, required together with tied_resonance.",
    )
    image = models.ForeignKey(
        "arxii.Media",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="item_templates",
        help_text="Default reference image for items of this type. Instances can override.",
    )
    facet_capacity = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Number of Facet slots this template can carry. "
            "Plain items = 0 or 1; fine items = 2-3; ceremonial = 4-5."
        ),
    )
    inherent_facets = models.ManyToManyField(
        FACET_MODEL,
        blank=True,
        related_name="inherent_on_templates",
        help_text=(
            "Facets this archetype always carries (the 'IS the thing' case — a Scythe "
            "template always carries the Scythe facet). Auto-stamped onto every "
            "instance at creation (see ItemInstance.save()); does not consume that "
            "instance's own facet_capacity."
        ),
    )
    style_capacity = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Number of Style slots this template can carry. "
            "Plain items = 0 or 1; fine items = 2-3; ceremonial = 4-5."
        ),
    )
    silhouette = models.ForeignKey(
        SILHOUETTE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="templates",
        help_text=(
            "Authored default form for this template (#2907). A crafter may pick "
            "a different silhouette of the SAME wear family at making (stored on "
            "the ItemInstance); null = formless (consumables, materials)."
        ),
    )
    adornment_capacity = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "How many gems and other adornments a piece takes. "
            "A ring holds 1-2; a gem-covered table holds many; plain items = 0."
        ),
    )
    can_adorn = models.BooleanField(
        default=False,
        help_text=(
            "Whether a player may adorn a piece with this item, as with lace, a feather or "
            "bone. A gem always can and needs no tick."
        ),
    )
    gear_archetype = models.CharField(
        max_length=20,
        choices=GearArchetype.choices,
        default=GearArchetype.OTHER,
        help_text=(
            "Gear category. Drives whether a worn piece fits the wearer's combat style and "
            "vow (clothing, jewelry and other kinds always fit). "
            "Immutable across instances of this template."
        ),
    )
    weapon_class = models.ForeignKey(
        "arxii.WeaponClass",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="item_templates",
        help_text=(
            "Weighted strength/agility blend for combat stat-override (#2879). "
            "Null = fall back to gear_archetype mapping."
        ),
    )
    weapon_damage_type = models.ForeignKey(
        "arxii.DamageType",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="weapon_templates",
        help_text="Damage type dealt when this item is wielded as a weapon.",
    )
    base_weapon_damage = models.PositiveIntegerField(
        default=0,
        help_text="Base weapon-damage contribution (weapon archetypes only).",
    )
    item_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text=(
            "The level this item counts at as a weapon or armor, before its quality shifts "
            "it (#5424). The damage a weapon deals and the toughness armor adds are read from "
            "it, and a weapon with no level is not a weapon in hand. Weapon and armor "
            "archetypes only. Blank: the item has no level of its own."
        ),
    )
    crit_pool = models.ForeignKey(
        "arxii.ConsequencePool",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="crit_item_templates",
        help_text=(
            "Consequences fired when a hit with this weapon is a critical success (#5424). "
            "Blank: none."
        ),
    )
    can_be_thrown = models.BooleanField(
        default=False,
        help_text=(
            "The wielder can throw this weapon as well as strike in melee, picking each "
            "Strike (#5026). Thrown, it uses the Thrown skill, reaches anywhere in the room "
            "and deals the 'Strike: thrown damage' share. One-handed melee weapons only."
        ),
    )
    base_armor_soak = models.PositiveIntegerField(
        default=0,
        help_text="Base damage-mitigation soak when worn (armor archetypes only).",
    )
    also_protects_against = models.ManyToManyField(
        "arxii.DamageType",
        blank=True,
        related_name="protecting_armor_templates",
        help_text=(
            "Armor always stops physical blows (#5026). Tick any other damage type its soak "
            "also stands against. Most armor ticks none."
        ),
    )
    max_durability = models.PositiveIntegerField(
        default=0,
        help_text="Max durability. 0 = item is not durability-tracked.",
    )
    toughness_size = models.PositiveSmallIntegerField(
        choices=ModifierSize.choices,
        default=ModifierSize.MODERATE,
        db_default=ModifierSize.MODERATE,
        help_text=(
            "The share of a level this armor adds to its wearer's toughness, read at the "
            "wearer's level. A placeholder size staff tune."
        ),
    )
    # #676 Phase F — Polish contribution. Drives both room polish (when
    # placed via RoomItem) and fashion polish (when equipped on a body).
    # Typical values: 0.1-1 per per-item (stored as scaled integers ×10
    # by callers), signature items higher. 0 = item contributes no polish.
    polish_value = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Polish contribution per item (Renown system). Stored as a "
            "scaled integer — callers convert from per-spec fractional "
            "values (×10). Applied either as room polish (when placed) "
            "or fashion polish (when equipped)."
        ),
    )
    polish_category = models.ForeignKey(
        "arxii.PolishCategory",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="item_templates",
        help_text=(
            "Polish category for this item's contribution. Null means "
            "polish_value is ignored (item is functional, not decorative)."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=models.Q(is_container=True) | models.Q(container_capacity=0),
                name="items_container_capacity_requires_is_container",
            ),
            models.CheckConstraint(
                check=(models.Q(is_container=True) | models.Q(container_max_item_size=0)),
                name="items_container_max_size_requires_is_container",
            ),
            models.CheckConstraint(
                check=models.Q(is_stackable=True) | models.Q(max_stack_size=1),
                name="items_stack_size_requires_is_stackable",
            ),
            models.CheckConstraint(
                check=models.Q(is_consumable=True) | models.Q(max_charges=0),
                name="items_charges_requires_is_consumable",
            ),
            models.CheckConstraint(
                check=(
                    models.Q(
                        gear_archetype__in=[
                            GearArchetype.MELEE_SMALL,
                            GearArchetype.MELEE_ONE_HAND,
                            GearArchetype.MELEE_TWO_HAND,
                            GearArchetype.RANGED,
                            GearArchetype.THROWN,
                            GearArchetype.SHIELD,
                            GearArchetype.LANCE,
                            GearArchetype.UNARMED,
                        ]
                    )
                    | models.Q(base_weapon_damage=0)
                ),
                name="items_weapon_damage_requires_weapon_archetype",
            ),
            models.CheckConstraint(
                check=(
                    models.Q(
                        gear_archetype__in=[
                            GearArchetype.LIGHT_ARMOR,
                            GearArchetype.MEDIUM_ARMOR,
                            GearArchetype.HEAVY_ARMOR,
                            GearArchetype.ROBE,
                            GearArchetype.SHIELD,
                        ]
                    )
                    | models.Q(base_armor_soak=0)
                ),
                name="items_armor_soak_requires_armor_archetype",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(item_level__isnull=True)
                    | models.Q(
                        gear_archetype__in=[
                            GearArchetype.MELEE_SMALL,
                            GearArchetype.MELEE_ONE_HAND,
                            GearArchetype.MELEE_TWO_HAND,
                            GearArchetype.RANGED,
                            GearArchetype.THROWN,
                            GearArchetype.SHIELD,
                            GearArchetype.LANCE,
                            GearArchetype.UNARMED,
                            GearArchetype.LIGHT_ARMOR,
                            GearArchetype.MEDIUM_ARMOR,
                            GearArchetype.HEAVY_ARMOR,
                            GearArchetype.ROBE,
                        ]
                    )
                ),
                name="items_item_level_requires_weapon_or_armor_archetype",
            ),
            models.CheckConstraint(
                check=(
                    models.Q(can_be_thrown=False)
                    | models.Q(
                        gear_archetype__in=[
                            GearArchetype.MELEE_SMALL,
                            GearArchetype.MELEE_ONE_HAND,
                        ]
                    )
                ),
                name="items_thrown_requires_one_handed_melee",
                violation_error_message="Only one-handed melee weapons can also be thrown.",
            ),
            models.CheckConstraint(
                check=(
                    (models.Q(tied_resonance__isnull=True) & models.Q(resonance_tier__isnull=True))
                    | (
                        models.Q(tied_resonance__isnull=False)
                        & models.Q(resonance_tier__isnull=False)
                    )
                ),
                name="itemtemplate_resonance_tier_together",
            ),
            models.UniqueConstraint(
                fields=["primum_substance"],
                condition=models.Q(primum_substance__isnull=False),
                name="itemtemplate_primum_substance_unique",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        super().clean()
        if self.on_use_check_type_id is not None and self.on_use_difficulty_level is None:
            raise ValidationError(
                {"on_use_difficulty_level": "Required when on_use_check_type is set."}
            )
        if self.on_use_check_type_id is None and self.on_use_difficulty_level is not None:
            raise ValidationError(
                {"on_use_difficulty_level": "Only valid when on_use_check_type is set."}
            )
        has_resonance = self.tied_resonance_id is not None
        has_tier = self.resonance_tier_id is not None
        if has_resonance != has_tier:
            msg = "tied_resonance and resonance_tier must be set together, or both left unset."
            raise ValidationError(msg)

    @property
    def is_usable(self) -> bool:
        """Whether this template can be used (an on-use pool or a disguise kit).

        Canonical 'usable' predicate; consumables are the charge-spending subset.
        A template with appearance effects but no pool is usable too (cosmetic-only
        items), but this property does not read them: callers that need cosmetic-only
        usability check appearance_effects separately.
        """
        return self.on_use_pool_id is not None or bool(self.cached_disguise_kit_effects)

    @PrunedCachedProperty
    def cached_disguise_kit_effects(self) -> list[DisguiseKitEffect]:
        """The disguise this template puts on when used (#5403).

        ``disguise_kit_prefetch`` fills it wherever item rows are listed.
        ``DisguiseKitEffect.save`` and ``delete`` drop it.
        """
        return list(self.disguise_kit_effects.all())

    @cached_property
    def cached_slots(self) -> list[TemplateSlot]:
        """
        Get equipment slots for this template.

        This cached_property serves as the target for Prefetch(..., to_attr=).
        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate: del instance.cached_slots
        """
        return list(self.slots.all())

    @cached_property
    def cached_interaction_bindings(self) -> list[TemplateInteraction]:
        """
        Get interaction bindings with interaction types loaded.

        This cached_property serves as the target for Prefetch(..., to_attr=).
        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate: del instance.cached_interaction_bindings
        """
        return list(self.interaction_bindings.select_related("interaction_type").all())

    @PrunedCachedProperty
    def cached_capability_grants(self) -> list[ItemCapabilityGrant]:
        """The capabilities every item of this kind gives its carrier (#4445).

        A grant's ``save()`` and ``delete()`` pop it (``ItemCapabilityGrant``'s
        ``parent_cached_rows``), so a staff edit reaches every carried item at once.
        """
        return list(self.capability_grants.select_related("capability"))

    @PrunedCachedProperty
    def cached_default_properties(self) -> list[ItemTemplateProperty]:
        """The properties this kind of item declares (#4445): a carried tool's marks.

        ``ItemTemplateProperty``'s ``save()`` and ``delete()`` pop it.
        """
        return list(self.default_properties.all())


class ItemTemplateFamilyManager(NaturalKeyManager):
    """The item templates of one family: those whose gear archetype it lists (#5041).

    A family is ``ItemTemplate`` seen through a proxy (no table of its own) whose
    ``family_kinds`` names its gear archetypes, so each family gets its own staff
    authoring page showing only its own fields. Every FK still points at
    ``ItemTemplate``. The identity map is ``ItemTemplate``'s, so a row read through a
    family may be the cached ``ItemTemplate`` instance: put behaviour a template needs
    on ``ItemTemplate``, not on a family. The family managers serve the family admin
    pages, whose lookups always go through a filtered queryset; a bare
    ``WeaponTemplate.objects.get(pk=...)`` can hand back a cached row of any family, so
    code outside the admin reads ``ItemTemplate.objects``.
    """

    def get_queryset(self) -> models.QuerySet:
        return super().get_queryset().filter(gear_archetype__in=self.model.family_kinds)


class WeaponTemplate(ItemTemplate):
    """Weapon item templates: melee, ranged, thrown, lance and unarmed (#5041)."""

    family_kinds: ClassVar[tuple[str, ...]] = WEAPON_TEMPLATE_KINDS

    objects = ItemTemplateFamilyManager()

    class Meta:
        proxy = True


class ArmorTemplate(ItemTemplate):
    """Armor item templates: light, medium and heavy armor, and robes (#5041)."""

    family_kinds: ClassVar[tuple[str, ...]] = ARMOR_TEMPLATE_KINDS

    objects = ItemTemplateFamilyManager()

    class Meta:
        proxy = True


class ShieldTemplate(ItemTemplate):
    """Shield item templates, the one kind that is both weapon and armor (#5041)."""

    family_kinds: ClassVar[tuple[str, ...]] = SHIELD_TEMPLATE_KINDS

    objects = ItemTemplateFamilyManager()

    class Meta:
        proxy = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        # Only on create: the shared identity map can hand this class to the all-kinds
        # page retyping an existing row, and that change must stand.
        if self._state.adding:
            self.gear_archetype = GearArchetype.SHIELD
        super().save(*args, **kwargs)


class WornTemplate(ItemTemplate):
    """Clothing and jewelry item templates: worn, with no combat stats (#5041)."""

    family_kinds: ClassVar[tuple[str, ...]] = WORN_TEMPLATE_KINDS

    objects = ItemTemplateFamilyManager()

    class Meta:
        proxy = True
        verbose_name = "clothing and jewelry template"
        verbose_name_plural = "clothing and jewelry templates"


class MaterialTemplateManager(ItemTemplateFamilyManager):
    """The family's templates that have a material category and are not gems."""

    def get_queryset(self) -> models.QuerySet:
        return (
            super().get_queryset().filter(material_category__isnull=False, gem_details__isnull=True)
        )


class MaterialTemplate(ItemTemplate):
    """Crafting material item templates, such as silk, bone and steel (#6200).

    Its one gear archetype, Other, is shared by potions and tools, so a material is also told
    apart by its material category. Gems have a category too, and their own pages.
    """

    family_kinds: ClassVar[tuple[str, ...]] = (GearArchetype.OTHER,)

    objects = MaterialTemplateManager()

    class Meta:
        proxy = True
        verbose_name = "crafting material"


class ItemTemplateProperty(PopsParentRowsMixin, NaturalKeyMixin, SharedMemoryModel):
    """Declares a Property this item template carries by default.

    Mirrors ``mechanics.ChallengeTemplateProperty`` and ``mechanics.ObjectProperty``:
    a magnitude-carrying Property attachment, but authored on the template (every
    instance minted from it starts with these) rather than granted at runtime.
    This is the bridge-object half of #2503 — a bare object's affordances come
    from its template's declared Properties, read by the same oracle that reads
    granted-technique Properties.
    """

    item_template = models.ForeignKey(
        ItemTemplate,
        on_delete=models.CASCADE,
        related_name="default_properties",
    )
    property = models.ForeignKey(
        "arxii.Property",
        on_delete=models.CASCADE,
        related_name="item_template_defaults",
    )
    value = models.PositiveIntegerField(default=1)

    objects = NaturalKeyManager()

    #: A write pops the template's cached property list (#4445).
    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [
        ("item_template", "cached_default_properties"),
    ]

    class NaturalKeyConfig:
        fields = ["item_template", "property"]
        dependencies = ["arxii.ItemTemplate", "arxii.Property"]

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["item_template", "property"],
                name="items_template_property_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_template.name}: {self.property.name} ({self.value})"


class TemplateSlot(SharedMemoryModel):
    """
    Declares which body region + equipment layer an item template occupies.

    A single template can have multiple slots (e.g., full plate armor occupies
    torso/over + left_arm/over + right_arm/over).
    """

    template = models.ForeignKey(
        ItemTemplate,
        on_delete=models.CASCADE,
        related_name="slots",
    )
    body_region = models.CharField(
        max_length=20,
        choices=BodyRegion.choices,
    )
    equipment_layer = models.CharField(
        max_length=20,
        choices=EquipmentLayer.choices,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["template", "body_region", "equipment_layer"],
                name="items_unique_template_slot",
            )
        ]

    def __str__(self) -> str:
        return (
            f"{self.template.name}: "
            f"{self.get_body_region_display()}"
            f"/{self.get_equipment_layer_display()}"
        )


class ItemInstanceManager(NaturalKeyManager):
    """Manager for ItemInstance with natural-key support + in-play filtering."""

    def in_play(self) -> models.QuerySet[ItemInstance]:
        """Rows still in play (not consumed/destroyed)."""
        return self.get_queryset().filter(destroyed_at__isnull=True)


class ItemInstance(SharedMemoryModel):
    """
    A specific item that exists in the game world.

    References an ItemTemplate for base properties, with per-instance overrides
    for custom names, descriptions, quality, and state.
    """

    # Reverse-OneToOne safe accessors (#2386): missing row -> None.
    building_permit_details_or_none = ReverseOneToOneOrNone("building_permit_details")
    # A cut/graded gem instance (Build 0b) — None for non-gems.
    gem_or_none = ReverseOneToOneOrNone("gem_instance_details")

    template = models.ForeignKey(
        ItemTemplate,
        on_delete=models.PROTECT,
        related_name="instances",
        help_text="The archetype this item is based on.",
    )
    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#2608): the item's own physical object — by definition a
    # non-character object with no more specific model.
    game_object = models.OneToOneField(
        ObjectDB,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="item_instance",
        help_text=("The Evennia object representing this item in the game world."),
    )
    custom_name = models.CharField(
        max_length=300,
        blank=True,
        help_text="MU*-style descriptive name override.",
    )
    custom_description = models.TextField(
        blank=True,
        help_text="Custom examination text, overrides template description.",
    )
    quality_tier = models.ForeignKey(
        QualityTier,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="item_instances",
    )
    silhouette = models.ForeignKey(
        SILHOUETTE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="instances",
        help_text=(
            "Crafter-picked form chosen at making (#2907), validated to the "
            "template's wear family. Null = the template's authored default."
        ),
    )
    acclaim = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Prestige-side fashion renown loaded by settled showings (#2907). "
            "NEVER legend — acclaim is social esteem, persistent and compounding "
            "(the Arx 1 model-once chain-destroy pathology is designed out); it "
            "can also DROP on disasters."
        ),
    )
    quantity = models.PositiveIntegerField(
        default=1,
        help_text="Stack quantity for stackable items.",
    )
    charges = models.PositiveIntegerField(
        default=0,
        help_text="Remaining charges for consumable items.",
    )
    durability = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Current durability. Null = not tracked; 0 = broken.",
    )
    is_open = models.BooleanField(
        default=False,
        help_text="Whether this item is currently open.",
    )
    access_policy = models.CharField(
        max_length=20,
        choices=ContainerAccessPolicy.choices,
        default=ContainerAccessPolicy.OPEN,
        help_text="Container-only: who may take contents (#1909). Non-containers ignore it.",
    )
    # #684: ownership is CharacterSheet-scoped — the body owns the item, not
    # the account. One inventory per character; personas are a display layer
    # over the same underlying gear. See docs in the spec on the GitHub issue.
    holder_character_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_items",
        help_text=(
            "The CharacterSheet (body) that owns this item. SET_NULL on sheet "
            "delete so the item survives. Persona display is computed at "
            "serialization time from holder_character_sheet.primary_persona."
        ),
    )
    held_since = models.DateTimeField(
        default=timezone.now,
        db_default=Now(),
        help_text=(
            "When the current holder got this item. Starts the carry clock that "
            "gates an item's personal meaning signals."
        ),
    )
    holding_event = models.ForeignKey(
        "OwnershipEvent",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The ownership event that brought the item to the current holder, if one was "
            "written (a gift, an inheritance). Null for an item the holder made or bought."
        ),
    )
    # The marker of a natural weapon (#4898): the gift whose claws this is. Written only by
    # provision_natural_weapon and cleared only by deprovision_natural_weapon; a bought,
    # crafted or traded copy of the same template leaves it null and is ordinary gear.
    natural_weapon_gift = models.ForeignKey(
        "arxii.Gift",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="natural_weapon_items",
        help_text="The gift this is the natural weapon of. Set by the game, never by hand.",
    )
    crafter_character_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="crafted_items",
        help_text="The body that crafted this item.",
    )
    attuned_to_character_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="attuned_touchstones",
        help_text="Character this touchstone instance has been personally attuned to.",
    )
    attuned_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When attune_touchstone() bound this instance to its character.",
    )
    crafter_persona_display = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The persona the crafter was presenting as at the forge — the "
            "maker's mark Bob signed it with. Validated to be a persona of "
            "crafter_character_sheet. Null falls back to "
            "crafter_character_sheet.primary_persona at render time."
        ),
    )
    designer_character_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="designed_items",
        help_text=(
            "The body that named/described this item (#2066 dual provenance — "
            "Arx 1 erased the prose author). Stamped only when that character "
            "writes a name or description: at making, on the ware finishing pass, "
            "or on a commission. A fee never makes anyone a designer."
        ),
    )
    designer_persona_display = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The persona the designer was presenting as. Examine reads "
            "'Made by X. Designed by Y.', collapsing when equal."
        ),
    )
    dedicated_to_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dedicated_items",
        help_text=(
            "The persona this piece was made for. Written once, at making or on a "
            "commission, and permanent: an item has at most one dedication."
        ),
    )
    dedicated_by_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The persona who dedicated it: the maker at making, the commissioner otherwise.",
    )
    dedicated_at = models.DateTimeField(
        null=True, blank=True, help_text="When the dedication was written."
    )
    contained_in = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contents",
        help_text=("Container item this item is stored inside (null = not in a container)."),
    )
    image = models.ForeignKey(
        "arxii.Media",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="item_instances",
        help_text="Custom reference image override for this specific item.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    lore_value = models.IntegerField(
        default=0,
        help_text=(
            "Material construction-value boost. Used by the buildings system "
            "to inflate this instance's value when contributed as a MATERIAL "
            "to a BUILDING_CONSTRUCTION project. Pure number — more = more "
            "valuable in construction. Special properties (e.g. godswar stone "
            "grants resonance_amp to inhabitants) live on world.buildings."
            "MaterialLoreEffect, NOT here."
        ),
    )
    destroyed_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text="Set when the item is consumed/destroyed and removed from play. Null = in play.",
    )
    legend_deeds = models.ManyToManyField(
        "arxii.LegendEntry",
        blank=True,
        related_name="linked_items",
        help_text="Deeds that made this item legendary (#2359). Provenance-preserving link.",
    )

    objects = ItemInstanceManager()

    class Meta:
        indexes = [
            models.Index(fields=["template"]),
            models.Index(fields=["holder_character_sheet"]),
        ]

    def save(self, *args: object, **kwargs: object) -> None:
        """Auto-stamp the template's inherent facets onto a brand-new instance.

        Explicit override (not a signal, per ADR-0009) — the deferred import
        avoids a module-level circular import with services/facets.py, which
        itself imports ItemInstance from this module.
        """
        is_new = self._state.adding
        super().save(*args, **kwargs)
        if is_new:
            from world.items.services.facets import stamp_inherent_facets  # noqa: PLC0415

            stamp_inherent_facets(self)

    def __str__(self) -> str:
        return self.display_name

    @property
    def can_adorn(self) -> bool:
        """Whether this can adorn a piece: one gem, or one of a material staff ticked (#6189)."""
        return self.quantity == 1 and (self.template.can_adorn or self.gem_or_none is not None)

    @property
    def display_name(self) -> str:
        """Return custom name if set, otherwise template name."""
        return self.custom_name or self.template.name

    @property
    def display_description(self) -> str:
        """Return custom description if set, otherwise template description."""
        return self.custom_description or self.template.description

    @property
    def legend_value(self) -> int:
        """Sum of all active linked deeds' total values (#2359)."""
        return sum(d.get_total_value() for d in self.legend_deeds.filter(is_active=True))

    def crafted_modifier_value(self, target: ModifierTarget) -> int:
        """Total crafted modifier value for ``target`` across all recipes on this item.

        Iterates the prefetched ``cached_crafted_recipes`` (set by
        ``CharacterEquipmentHandler``) and their nested
        ``recipe.cached_modifier_outcomes``, computing each value as:
            base_value + round(quality_scale_factor * quality_tier.stat_multiplier)

        Accents (#2878) add on top: each ``ItemAccent`` on this instance whose
        axis matches contributes its ladder rung (small single digits by
        design — gear colors a character without being the character).
        """
        return self.crafted_recipe_modifier_value(target) + self.accent_modifier_value(target)

    def crafted_recipe_modifier_value(self, target: ModifierTarget) -> int:
        """The recipe-crafted modifier term alone (#2965) — counts once per piece."""
        total = 0
        for crafted in self.cached_crafted_recipes:
            for outcome in crafted.recipe.cached_modifier_outcomes:
                if outcome.target == target:
                    total += outcome.base_value + round(
                        outcome.quality_scale_factor * crafted.quality_tier.stat_multiplier
                    )
        return total

    def accent_modifier_value(self, target: ModifierTarget) -> int:
        """The accent-rung term alone (#2965) — the equipment walk multiplies
        this per visible slot the piece covers (Apostate's coverage ruling)."""
        return sum(
            accent.level.level
            for accent in self.cached_item_accents
            if accent.target_id == target.pk
        )

    @property
    def display_image(self) -> Media | None:
        """Return custom image if set, otherwise template image."""
        return self.image or self.template.image

    @property
    def effective_silhouette(self) -> Silhouette | None:
        """The form this piece actually has (#2907).

        The crafter-picked instance silhouette when one was chosen at making,
        else the template's authored default, else None (formless).
        """
        return self.silhouette or self.template.silhouette

    @cached_property
    def cached_item_accents(self) -> list[ItemAccent]:
        """Accents worked into this piece (#2878).

        Targeted by Prefetch(..., to_attr=). When prefetched, Django populates
        this directly. When accessed without prefetch, falls back to a fresh
        query.

        To invalidate: del instance.cached_item_accents
        """
        return list(self.accents.select_related("target", "level"))

    @cached_property
    def cached_item_facets(self) -> list[ItemFacet]:
        """Facets attached to this item instance.

        Attached facets only: a removed one (``removed_at`` set, #4461) is history.
        Targeted by Prefetch(..., to_attr=) over ``ItemFacet.attached()``. When
        prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate: del instance.cached_item_facets
        """
        return list(
            self.item_facets.filter(removed_at__isnull=True).select_related(
                "facet", "attachment_quality_tier"
            )
        )

    @PrunedCachedProperty
    def cached_service_sales(self) -> list[MarketSale]:
        """The crafting-service sales on this item, oldest first (#4512): who did facet or
        style work on it for someone else. The carried-items handler prefetches it; otherwise it
        queries. Whatever writes a service sale deletes this to refresh it.

        To invalidate: del instance.cached_service_sales
        """
        from world.items.market.models import MarketSale  # noqa: PLC0415

        return list(
            self.market_sales.filter(kind=MarketSale.SaleKind.SERVICE)
            .select_related("seller_persona")
            .order_by("occurred_at", "pk")
        )

    @PrunedCachedProperty
    def cached_lineage(self) -> list[ItemLineage]:
        """What this item was worked from (#4512), each source loaded so examine can mark
        one that is gone. The carried-items handler prefetches it; otherwise it queries.

        To invalidate: del instance.cached_lineage
        """
        return list(self.lineage.select_related("source_item"))

    @PrunedCachedProperty
    def cached_materials(self) -> list[ItemMaterial]:
        """What this item is made of (#6158), each material loaded. The carried-items
        handler prefetches it; otherwise it queries.

        To invalidate: del instance.cached_materials
        """
        return list(self.materials.select_related("template"))

    @PrunedCachedProperty
    def cached_adornments(self) -> list[Adornment]:
        """The gems set in this item, each with the grades its worth reads (#6158). The
        carried-items handler prefetches it; otherwise it queries.

        To invalidate: del instance.cached_adornments
        """
        from world.items.gems.models import adornments_with_worth  # noqa: PLC0415

        return list(adornments_with_worth().filter(host_instance=self))

    @PrunedCachedProperty
    def cached_trophy_deeds(self) -> list[LegendEntry]:
        """The active deeds this item is a trophy of (#4530), for examine. The carried-items
        handler prefetches it; otherwise it queries.

        To invalidate: del instance.cached_trophy_deeds
        """
        return list(self.legend_deeds.filter(is_active=True))

    @PrunedCachedProperty
    def cached_shown_keepsakes(self) -> list[Keepsake]:
        """The keepsakes on this item whose words their keeper chose to show on examine
        (#4530). The carried-items handler prefetches it; otherwise it queries.

        To invalidate: del instance.cached_shown_keepsakes
        """
        return list(self.keepsakes.filter(shown_on_examine=True))

    @cached_property
    def cached_item_styles(self) -> list[ItemStyle]:
        """Styles attached to this item instance (#546).

        Targeted by Prefetch(..., to_attr=). When prefetched, Django populates
        this directly. When accessed without prefetch, falls back to a fresh
        query.

        To invalidate: del instance.cached_item_styles
        """
        return list(self.item_styles.select_related("style", "attachment_quality_tier"))

    @property
    def is_broken(self) -> bool:
        return self.durability is not None and self.durability == 0

    @property
    def has_facet_history(self) -> bool:
        """True if the item carries a facet or ever did (a removed one counts, #4461).

        A removed facet's row can be the target of resonance grants, so an item that
        had one must be soft-destroyed, never hard-deleted.
        """
        return bool(self.cached_item_facets) or self.item_facets.exists()

    @property
    def differs_from_template(self) -> bool:
        """True if this instance carries per-instance data worth preserving on
        destruction (soft-delete). Bare template-identical throwaways return False."""
        if self.custom_name or self.custom_description or self.lore_value or self.quality_tier_id:
            return True
        # A silhouette or style is part of the design a given-up or destroyed item keeps
        # (#4500, owner ruling 2026-10-18). The designer is not tested here: making stamps
        # the crafter as designer on every crafted item (the purge spares it, cleanup.py).
        if self.silhouette_id or self.dedicated_at is not None or self.item_styles.exists():
            return True
        # A condition staff authored for the item (#5074) is part of its design too.
        if self.worn_conditions.exists():
            return True
        if self.lineage.exists():
            return True
        if self.has_facet_history:
            return True
        return self.ownership_events.exclude(event_type=OwnershipEventType.CREATED).exists()

    @property
    def is_lore_critical(self) -> bool:
        """True if this instance must never be auto-purged by the soft-delete
        cleanup: it carries material ``lore_value``, facets, or transfer
        provenance (it changed hands). Subset of ``differs_from_template`` —
        cosmetic-only data (custom name / quality tier) is NOT lore-critical."""
        if self.lore_value:
            return True
        if self.has_facet_history:
            return True
        return self.ownership_events.filter(event_type__in=PROVENANCE_EVENT_TYPES).exists()

    def _quality_multiplier(self) -> Decimal:
        if self.quality_tier is None:
            return Decimal(1)
        return Decimal(str(self.quality_tier.stat_multiplier))

    @cached_property
    def effective_weapon_damage(self) -> int:
        if self.is_broken:
            return 0
        return round(self.template.base_weapon_damage * self._quality_multiplier())

    @cached_property
    def effective_armor_soak(self) -> int:
        if self.is_broken:
            return 0
        return round(self.template.base_armor_soak * self._quality_multiplier())

    @property
    def effective_weapon_damage_type(self) -> DamageType | None:
        return self.template.weapon_damage_type

    @PrunedCachedProperty
    def cached_capability_grants(self) -> list[ItemCapabilityGrant]:
        """The capabilities this one item gives its carrier (#4445).

        A grant's ``save()`` and ``delete()`` pop it (``ItemCapabilityGrant``'s
        ``parent_cached_rows``).
        """
        return list(self.capability_grants.select_related("capability"))

    def capability_grant_value(self, grant: ItemCapabilityGrant) -> int:
        """What ``grant`` is worth on this item (#4445): a plain grant on its kind of item
        scaled by this item's quality tier, anything else at its authored value."""
        if grant.item_template_id is None:
            return grant.value
        return round(grant.value * self._quality_multiplier())


class TemplateInteraction(SharedMemoryModel):
    """
    Links an ItemTemplate to an InteractionType with optional flavor text.

    The flavor text provides contextual description for the interaction --
    what a muffin tastes like when eaten, what a perfume smells like, what
    memory an artifact triggers when equipped.
    """

    template = models.ForeignKey(
        ItemTemplate,
        on_delete=models.CASCADE,
        related_name="interaction_bindings",
    )
    interaction_type = models.ForeignKey(
        InteractionType,
        on_delete=models.CASCADE,
        related_name="template_bindings",
    )
    flavor_text = models.TextField(
        blank=True,
        help_text="Contextual text shown when this interaction is performed.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["template", "interaction_type"],
                name="items_unique_template_interaction",
            )
        ]

    def __str__(self) -> str:
        return f"{self.template.name}: {self.interaction_type.label}"


class ItemTemplateAppearanceEffect(SharedMemoryModel):
    """Declares a cosmetic appearance edit an item template can perform on use.

    When a character uses an item whose template has appearance-effect rows,
    use_item calls change_appearance for each row, editing the character's
    real form in-place. The item IS the gate -- the player needs a cosmetic
    item to change a trait; they never ask 'is this trait editable?'

    clean() validates that the declared FormTrait has is_cosmetic=True,
    preventing misconfigured items from editing fixed traits (height, species
    markers) via the cosmetic path.
    """

    item_template = models.ForeignKey(
        ItemTemplate,
        on_delete=models.CASCADE,
        related_name="appearance_effects",
        help_text="The item template this cosmetic effect belongs to.",
    )
    trait = models.ForeignKey(
        "arxii.FormTrait",
        on_delete=models.PROTECT,
        related_name="item_template_effects",
        help_text="The appearance trait this item can change (e.g., hair_color).",
    )
    target_option = models.ForeignKey(
        "arxii.FormTraitOption",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="item_template_effects",
        help_text="The value the trait is set to when this item is used. Null = the "
        "user chooses any option of the trait at use time (#2632 — one Styling "
        "Kit selects the style; Ariwn Lenses take 'a drop of dye' in any color).",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["item_template", "trait"],
                name="items_one_appearance_effect_per_trait_per_template",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_template.name}: {self.trait.display_name}"

    def clean(self) -> None:
        """Validate the target option belongs to the trait and the trait is cosmetic."""
        super().clean()
        if self.target_option_id is not None and self.target_option.trait_id != self.trait_id:
            raise ValidationError({"target_option": "Option does not belong to this trait."})
        if not self.trait.is_cosmetic:
            raise ValidationError(
                {"trait": f"{self.trait.display_name} is not a cosmetically editable trait."}
            )


class DisguiseKitEffect(SharedMemoryModel):
    """Declares a disguise overlay an item template can apply on use (#2249).

    When a character uses an item whose template has disguise-kit-effect rows,
    ``use_item`` calls ``apply_disguise`` for each row, painting a fake overlay
    over the character's real form. Unlike ``ItemTemplateAppearanceEffect``
    (which edits the real form in-place via ``change_appearance``), this applies
    a pierceable overlay — the real form is preserved beneath.

    ``disguise_kind`` records how the overlay is pierced (mundane → perception,
    magical → dispel). ``concealment_level`` controls what an unpierced viewer
    sees (#1272).
    """

    item_template = models.ForeignKey(
        ItemTemplate,
        on_delete=models.CASCADE,
        related_name="disguise_kit_effects",
        help_text="The item template this disguise-kit effect belongs to.",
    )
    disguise_kind = models.CharField(
        max_length=20,
        choices=DisguiseKind.choices,
        default=DisguiseKind.MUNDANE,
        help_text="How the overlay is pierced: mundane (perception) or magical (dispel).",
    )
    concealment_level = models.CharField(
        max_length=20,
        choices=ConcealmentLevel.choices,
        default=ConcealmentLevel.NONE,
        help_text="What the overlay conceals from an unpierced viewer (#1272).",
    )

    def __str__(self) -> str:
        return f"{self.item_template.name}: {self.get_disguise_kind_display()}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        super().save(*args, **kwargs)
        pop_cached_rows(ItemTemplate, self.item_template_id, "cached_disguise_kit_effects")

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        template_id = self.item_template_id
        deleted = super().delete(*args, **kwargs)
        pop_cached_rows(ItemTemplate, template_id, "cached_disguise_kit_effects")
        return deleted


def materials_and_gems_prefetch(prefix: str = "") -> tuple[models.Prefetch, models.Prefetch]:
    """What items are made of and set with (#6158), into ``cached_materials`` and
    ``cached_adornments``. ``prefix`` is the path to the item, such as ``item_instance__``."""
    from world.items.crafting.models import ItemMaterial  # noqa: PLC0415
    from world.items.gems.models import adornments_with_worth  # noqa: PLC0415

    return (
        models.Prefetch(
            f"{prefix}materials",
            queryset=ItemMaterial.objects.select_related("template"),
            to_attr="cached_materials",
        ),
        models.Prefetch(
            f"{prefix}adornments",
            queryset=adornments_with_worth(),
            to_attr="cached_adornments",
        ),
    )


def accents_prefetch(prefix: str = "") -> models.Prefetch:
    """The accents on items, into ``cached_item_accents``. ``prefix`` leads to the item."""
    from world.items.crafting.models import ItemAccent  # noqa: PLC0415

    return models.Prefetch(
        f"{prefix}accents",
        queryset=ItemAccent.objects.select_related("target", "level"),
        to_attr="cached_item_accents",
    )


def facets_prefetch(prefix: str = "") -> models.Prefetch:
    """The facets on items, into ``cached_item_facets``. ``prefix`` leads to the item."""
    return models.Prefetch(
        f"{prefix}item_facets",
        queryset=ItemFacet.attached().select_related("facet", "attachment_quality_tier"),
        to_attr="cached_item_facets",
    )


def disguise_kit_prefetch(template_path: str) -> models.Prefetch:
    """Loads ``ItemTemplate.cached_disguise_kit_effects`` with a list of rows.

    ``template_path`` leads from the listed model to its item template.
    """
    return models.Prefetch(
        f"{template_path}__disguise_kit_effects", to_attr="cached_disguise_kit_effects"
    )


def outfit_slots_prefetch() -> models.Prefetch:
    """Loads ``Outfit.cached_outfit_slots`` with all an item row shows."""
    return models.Prefetch(
        "slots",
        queryset=OutfitSlot.objects.select_related(
            "item_instance",
            "item_instance__template",
            "item_instance__quality_tier",
            "item_instance__currency_instrument",
            "item_instance__gem_instance_details",
        ).prefetch_related(
            disguise_kit_prefetch("item_instance__template"),
            # What each piece carries (#5125).
            "item_instance__item_substances__substance",  # noqa: PREFETCH_STRING - read through .all(), no to_attr
            *materials_and_gems_prefetch("item_instance__"),
            accents_prefetch("item_instance__"),
            facets_prefetch("item_instance__"),
        ),
        to_attr="cached_outfit_slots",
    )


def shown_pieces_prefetch() -> models.Prefetch:
    """Loads ``Outfit.cached_shown_pieces`` for a list of outfits (#6160)."""
    return models.Prefetch(
        "shown_pieces",
        queryset=OutfitShownPiece.objects.select_related("item_instance"),
        to_attr="cached_shown_pieces",
    )


class EquippedItem(PopsParentRowsMixin, SharedMemoryModel):
    """
    Tracks a currently equipped item on a character at a specific body region + layer.

    The unique constraint on (character, body_region, equipment_layer) ensures
    only one item per slot. Multi-region items create multiple EquippedItem rows.
    """

    # The wearer's ``equipped_items`` handler, on the character object whose pk the sheet
    # shares (#5403): an admin save or delete reaches it as the equip services do.
    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [
        ("character", "equipped_items", ObjectDB)
    ]

    character = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="equipped_items",
        help_text="The character wearing/wielding this item.",
    )
    item_instance = models.ForeignKey(
        ItemInstance,
        on_delete=models.CASCADE,
        related_name="equipped_slots",
    )
    body_region = models.CharField(
        max_length=20,
        choices=BodyRegion.choices,
    )
    equipment_layer = models.CharField(
        max_length=20,
        choices=EquipmentLayer.choices,
    )
    opened_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "Worn open (#2985): the show verb parts this garment so whatever "
            "lies beneath it shows — the next layer, or skin at the bottom of "
            "the stack. Cleared by conceal or by dressing at the region; dies "
            "with the row on unequip."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["character", "body_region", "equipment_layer"],
                name="items_unique_equipped_slot",
            )
        ]

    def __str__(self) -> str:
        return (
            f"{self.item_instance.display_name} on "
            f"{self.get_body_region_display()}"
            f"/{self.get_equipment_layer_display()}"
        )


class RoomItem(SharedMemoryModel):
    """#676 Phase F — Placement of a decorative item in a room.

    Records that an ItemInstance is placed (as decor) in a specific
    RoomProfile. Mutually exclusive with EquippedItem at the service
    layer — ``place_item_in_room`` and ``equip_item`` both check the
    other state and refuse if it's set.

    When placed, the item's template ``polish_value`` flows into
    ``RoomPolish`` via ``apply_room_polish_delta``. On removal, the same
    delta is subtracted.
    """

    room = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.CASCADE,
        related_name="placed_items",
    )
    item_instance = models.OneToOneField(
        ItemInstance,
        on_delete=models.CASCADE,
        related_name="room_placement",
        help_text=(
            "OneToOne — an item is placed in at most one room. "
            "Combined with the place/equip exclusivity check at the "
            "service layer, this enforces the spec's "
            "'placed XOR equipped' invariant."
        ),
    )

    def __str__(self) -> str:
        return f"{self.item_instance.display_name} in {self.room}"


class OwnershipEvent(SharedMemoryModel):
    """
    Append-only ledger tracking important ownership transitions.

    Records creation, gift, theft, and administrative transfers.
    """

    item_instance = models.ForeignKey(
        ItemInstance,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ownership_events",
    )
    event_type = models.CharField(
        max_length=20,
        choices=OwnershipEventType.choices,
    )
    # #684: audit truth lives at the CharacterSheet (body) level. The
    # persona_display fields below snapshot how each side appeared IC at
    # the moment of transfer — narrative layer, never a permission gate.
    from_character_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="items_given_away",
        help_text="Previous holder (null for creation events).",
    )
    to_character_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="items_received",
        help_text="New holder.",
    )
    from_persona_display = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Persona the giver was presenting when the transfer happened. "
            "IC narrative only — the audit truth is from_character_sheet."
        ),
    )
    to_persona_display = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Persona the receiver was presenting when the transfer happened. "
            "IC narrative only — the audit truth is to_character_sheet."
        ),
    )
    notes = models.TextField(
        blank=True,
        help_text="Additional context for this event.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        display = self.item_instance.display_name if self.item_instance else "deleted"
        return f"{display}: {self.get_event_type_display()}"


class ItemLineage(SharedMemoryModel):
    """The record that a piece was worked from another item its maker chose (#4512, #4462).

    The source is used up by the making, so ``source_item`` is SET_NULL and the name and
    the source's meaning points to the crafter at that moment are snapshots. A table
    rather than a field so a later design can allow more than one source. Recipe
    materials are allocated by template as before and record nothing here.
    """

    item = models.ForeignKey(ItemInstance, on_delete=models.CASCADE, related_name="lineage")
    source_item = models.ForeignKey(
        ItemInstance,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="worked_into",
        help_text="The item that was worked in. Null once it is purged.",
    )
    source_name = models.CharField(
        max_length=300, help_text="The source's name when it was used up."
    )
    points = models.PositiveSmallIntegerField(
        verbose_name="Points at consumption",
        help_text="The source's meaning points to the crafter when it was used up.",
    )

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.item_id} worked from {self.source_name}"


class Keepsake(SharedMemoryModel):
    """An item a player declared stands for something in their character's life (#4530, #4462).

    The subject is one of a tie, one of the character's own deeds, a being, an organization,
    a person or a place, and **exactly the field for that kind is set** (a CHECK enforces it).
    The game scores the subject: a tie by its claimed tier, a deed by its legend, anything
    else by a flat point. ``text`` is the player's own words; it is shown to the GM and, when
    ``shown_on_examine``, on examine, and **nothing ever scores it**. A keepsake counts after
    ``DevotionConfig.keepsake_wait_days`` from ``created_at``, so declaring one the moment
    before giving the item up earns nothing.

    The subject FKs cascade on delete: a keepsake of a thing that no longer exists stands
    for nothing, and SET_NULL would break the CHECK.
    """

    item_instance = models.ForeignKey(
        ItemInstance, on_delete=models.CASCADE, related_name="keepsakes"
    )
    character_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK, on_delete=models.CASCADE, related_name="keepsakes"
    )
    subject_kind = models.CharField(
        max_length=20,
        choices=KeepsakeSubject.choices,
        help_text="Exactly the matching field below must be set.",
    )
    subject_relationship = models.ForeignKey(
        "arxii.CharacterRelationship",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="keepsakes",
        help_text="Tie: one of this character's own sides.",
    )
    subject_deed = models.ForeignKey(
        "arxii.LegendEntry",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="keepsakes",
        help_text="Deed: credited to one of this character's personas.",
    )
    subject_being = models.ForeignKey(
        "arxii.WorshippedBeing",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="keepsakes",
    )
    subject_organization = models.ForeignKey(
        "arxii.Organization",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="keepsakes",
    )
    subject_persona = models.ForeignKey(
        _PERSONA_FK,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="keepsakes_of",
        help_text="Person: the persona the item stands for.",
    )
    subject_label = models.CharField(
        max_length=100, blank=True, default="", help_text="Place: free text."
    )
    text = models.TextField(
        max_length=600,
        blank=True,
        default="",
        help_text="The player's words. Shown to the GM and, if chosen, on examine. Never scored.",
    )
    shown_on_examine = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["item_instance", "character_sheet"], name="unique_keepsake_per_character"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        subject_kind=KeepsakeSubject.TIE,
                        subject_relationship__isnull=False,
                        subject_deed__isnull=True,
                        subject_being__isnull=True,
                        subject_organization__isnull=True,
                        subject_persona__isnull=True,
                        subject_label="",
                    )
                    | models.Q(
                        subject_kind=KeepsakeSubject.DEED,
                        subject_relationship__isnull=True,
                        subject_deed__isnull=False,
                        subject_being__isnull=True,
                        subject_organization__isnull=True,
                        subject_persona__isnull=True,
                        subject_label="",
                    )
                    | models.Q(
                        subject_kind=KeepsakeSubject.BEING,
                        subject_relationship__isnull=True,
                        subject_deed__isnull=True,
                        subject_being__isnull=False,
                        subject_organization__isnull=True,
                        subject_persona__isnull=True,
                        subject_label="",
                    )
                    | models.Q(
                        subject_kind=KeepsakeSubject.ORGANIZATION,
                        subject_relationship__isnull=True,
                        subject_deed__isnull=True,
                        subject_being__isnull=True,
                        subject_organization__isnull=False,
                        subject_persona__isnull=True,
                        subject_label="",
                    )
                    | models.Q(
                        subject_kind=KeepsakeSubject.PERSON,
                        subject_relationship__isnull=True,
                        subject_deed__isnull=True,
                        subject_being__isnull=True,
                        subject_organization__isnull=True,
                        subject_persona__isnull=False,
                        subject_label="",
                    )
                    | (
                        models.Q(
                            subject_kind=KeepsakeSubject.PLACE,
                            subject_relationship__isnull=True,
                            subject_deed__isnull=True,
                            subject_being__isnull=True,
                            subject_organization__isnull=True,
                            subject_persona__isnull=True,
                        )
                        & ~models.Q(subject_label="")
                    )
                ),
                name="keepsake_exactly_its_subject",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_instance_id} kept by {self.character_sheet_id}: {self.subject_kind}"

    #: The one subject field each kind sets (a place sets ``subject_label``).
    SUBJECT_FIELD_BY_KIND: ClassVar[dict[str, str]] = {
        KeepsakeSubject.TIE: "subject_relationship",
        KeepsakeSubject.DEED: "subject_deed",
        KeepsakeSubject.BEING: "subject_being",
        KeepsakeSubject.ORGANIZATION: "subject_organization",
        KeepsakeSubject.PERSON: "subject_persona",
        KeepsakeSubject.PLACE: "subject_label",
    }

    def clean(self) -> None:
        """Exactly the field for the kind is set, as the CHECK demands, with the error on the
        field that is wrong rather than a database error."""
        super().clean()
        wanted = self.SUBJECT_FIELD_BY_KIND.get(self.subject_kind)
        label_field = self.SUBJECT_FIELD_BY_KIND[KeepsakeSubject.PLACE]
        errors: dict[str, str] = {}
        for field in self.SUBJECT_FIELD_BY_KIND.values():
            value = getattr(self, field)
            filled = bool(value) if field == label_field else value is not None
            if field == wanted and not filled:
                errors[field] = "Set the subject this kind of keepsake stands for."
            elif field != wanted and filled:
                errors[field] = "Leave this empty; it is not the kind of subject chosen."
        if errors:
            raise ValidationError(errors)

    @property
    def subject_name(self) -> str:
        """What it stands for, for the GM and the admin: never the player's words."""
        kind = self.subject_kind
        if kind == KeepsakeSubject.TIE and self.subject_relationship is not None:
            side = self.subject_relationship
            return f"a tie with {side.target_name if side.target_id else 'a companion'}"
        if kind == KeepsakeSubject.DEED and self.subject_deed is not None:
            return f"the deed {self.subject_deed.title}"
        if kind == KeepsakeSubject.BEING and self.subject_being is not None:
            return self.subject_being.name
        if kind == KeepsakeSubject.ORGANIZATION and self.subject_organization is not None:
            return self.subject_organization.name
        if kind == KeepsakeSubject.PERSON and self.subject_persona is not None:
            return self.subject_persona.name
        return self.subject_label


class RecycleRequest(SharedMemoryModel):
    """A GM sign-off request to recycle a story-significant item (#2886).

    Recycling is owner-only and normally immediate; an item with legend
    attached (linked deeds) is story-protected and needs an APPROVED row
    here before ``recycle_item`` will destroy it. GM resolution goes through
    ``resolve_recycle_request`` (admin-surfaced for now; a GM panel later).
    """

    item_instance = models.ForeignKey(
        _ITEM_INSTANCE_FK,
        on_delete=models.CASCADE,
        related_name="recycle_requests",
    )
    requested_by = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="recycle_requests",
    )
    status = models.CharField(
        max_length=20,
        choices=RecycleRequestStatus.choices,
        default=RecycleRequestStatus.PENDING,
    )
    resolved_by = models.ForeignKey(
        "arxii.GMProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resolved_recycle_requests",
        help_text="The GM who signed off (or denied). Null while pending.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["item_instance", "requested_by"],
                condition=models.Q(status="pending"),
                name="items_recyclerequest_one_pending_per_requester",
            )
        ]

    def __str__(self) -> str:
        return f"Recycle {self.item_instance} ({self.status})"


class ItemAttachment(SharedMemoryModel):
    """Abstract base for tag models that attach a vocabulary term to an ItemInstance.

    Carries the three housekeeping fields shared by every attachment subclass:
    who applied it, at what quality, and when. The ``%(class)s`` token in the
    related_names expands to the concrete subclass name (e.g. ``itemfacet``,
    ``itemstyle``), giving each subclass its own distinct reverse accessor on
    AccountDB and QualityTier without collision.

    Concrete subclasses MUST declare their own ``item_instance`` FK with an
    explicit ``related_name`` so the hot ItemInstance accessors stay stable.
    """

    applied_by_account = models.ForeignKey(
        "accounts.AccountDB",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(class)s_applications",
    )
    attachment_quality_tier = models.ForeignKey(
        "arxii.QualityTier",
        on_delete=models.PROTECT,
        related_name="%(class)s_attachments",
    )
    applied_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class ItemFacet(ItemAttachment):
    """A single facet attached to an item instance.

    Spec D §4.2. Items carry facets either at craft time or via post-craft
    decoration. Each row carries its own attachment quality, independent of
    the item's overall quality tier. Threads anchor on the global Facet
    (not on ItemFacet); when computing wearer bonuses, the pipeline walks
    worn items → ItemFacet rows → matches against the wearer's Threads on
    those Facets.
    """

    item_instance = models.ForeignKey(
        _ITEM_INSTANCE_FK,
        on_delete=models.CASCADE,
        related_name="item_facets",
    )
    facet = models.ForeignKey(
        FACET_MODEL,
        on_delete=models.PROTECT,
        related_name="item_attachments",
    )
    is_inherent = models.BooleanField(
        default=False,
        help_text=(
            "True when this facet came from the template's inherent_facets at creation "
            "time, not a crafter's own attach_facet_to_item call. Does not count "
            "against the instance's facet_capacity."
        ),
    )
    removed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "Stamped when a crafter strips this facet off the item (#4461). A removed "
            "facet stops granting, stops counting against facet_capacity and stops "
            "showing on the item, but the row stays: ResonanceGrant rows it fed keep "
            "pointing at it, so the resonance history survives. Null while attached."
        ),
    )

    class Meta:
        constraints = [
            # Only attached rows are unique, so a removed facet can be attached again.
            models.UniqueConstraint(
                fields=["item_instance", "facet"],
                condition=models.Q(removed_at__isnull=True),
                name="items_unique_itemfacet_per_instance",
            ),
        ]

    @classmethod
    def attached(cls) -> models.QuerySet[ItemFacet]:
        """Rows still on their item (``removed_at`` unset). Every reader that means
        "what is on this item now" goes through this, never ``objects.all()``."""
        return cls.objects.filter(removed_at__isnull=True)

    def __str__(self) -> str:
        return f"{self.item_instance} ← {self.facet}"


class ItemStyle(ItemAttachment):
    """A single aesthetic style tag attached to an item instance (#546).

    Parallel to ItemFacet: each row records which Style vocabulary term has
    been applied to the item, at what quality, and by whom. Items may carry
    multiple styles up to their template's ``style_capacity``.
    """

    item_instance = models.ForeignKey(
        _ITEM_INSTANCE_FK,
        on_delete=models.CASCADE,
        related_name="item_styles",
    )
    style = models.ForeignKey(
        STYLE_MODEL,
        on_delete=models.PROTECT,
        related_name="item_attachments",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["item_instance", "style"],
                name="items_unique_itemstyle_per_instance",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_instance} ← {self.style}"


def _effect_applies_condition(condition_id: int) -> bool:
    """Whether any applied-condition row (a technique's, a variant's, a miracle's, a draft's)
    names this condition template. Walks every concrete ``AbstractAppliedCondition``
    subclass, so a new kind of applier is covered without editing this list."""
    from django.apps import apps  # noqa: PLC0415

    from world.magic.models.techniques import AbstractAppliedCondition  # noqa: PLC0415

    return any(
        model.objects.filter(condition_id=condition_id).exists()
        for model in apps.get_models()
        if issubclass(model, AbstractAppliedCondition)
    )


class ItemWornCondition(SharedMemoryModel):
    """A condition this item puts on whoever wears it (#5074).

    Staff author "this item gives its wearer this condition", optionally only to a
    wearer attuned to a mantle level. The condition carries everything the item does
    (check bonuses, resistances, capabilities and the properties that reach
    applications). A capability a condition gives is the condition's, wherever the
    condition comes from, and is a different thing from a capability an item gives
    directly (``ItemCapabilityGrant``, #4445, ADR-4445). The wearer holds the condition
    while the item is equipped in any slot; it ends when the item comes off
    (``world.items.services.worn_conditions.reconcile_worn_conditions``). A plain row,
    not an ``ItemAttachment``: nothing reads an applier, quality or time for it.
    """

    item_instance = models.ForeignKey(
        _ITEM_INSTANCE_FK,
        on_delete=models.CASCADE,
        related_name="worn_conditions",
    )
    condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        related_name="worn_on_items",
        help_text=(
            "The condition the wearer holds while this item is worn. Give it a Permanent "
            "duration, and tick off 'can be dispelled' where it should never come off. "
            "A technique cannot also apply it."
        ),
    )
    mantle_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Mantle only: the condition works only for a wearer whose attunement to this "
            "mantle has reached this level. Blank works for any wearer."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["item_instance", "condition"],
                name="items_unique_worncondition_per_item",
            ),
            models.CheckConstraint(
                check=models.Q(mantle_level__isnull=True) | models.Q(mantle_level__gte=1),
                name="items_worncondition_mantle_level_positive",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_instance} wears {self.condition}"

    def clean(self) -> None:
        """Refuse a mantle level on a plain item or beyond the mantle's levels, and a
        condition a technique also applies (one source per condition, #5074)."""
        super().clean()
        errors: dict[str, str] = {}
        if self.mantle_level is not None and self.item_instance_id is not None:
            mantle = Mantle.objects.filter(item_instance_id=self.item_instance_id).first()
            if mantle is None:
                errors["mantle_level"] = "Only a mantle's item can name a mantle level."
            elif self.mantle_level > mantle.max_level:
                errors["mantle_level"] = (
                    f"This mantle has {mantle.max_level} levels; choose one of them."
                )
        if self.condition_id is not None and _effect_applies_condition(self.condition_id):
            errors["condition"] = (
                "A technique, variant or miracle applies this condition. "
                "Choose one that only gear gives."
            )
        if errors:
            raise ValidationError(errors)


#: Admin refusal: a capability grant names a kind of item or one item (#4445).
GRANT_NAMES_BOTH = "Choose a kind of item or one item, not both."


class ItemCapabilityGrant(PopsParentRowsMixin, SharedMemoryModel):
    """A capability an item gives whoever carries it (#4445, ADR-4445).

    The one path items reach capabilities by. A row names a kind of item
    (``item_template``: every torch) or one item (``item_instance``: one special crowbar),
    never both. Carrying the item is enough: held, worn, loose in her inventory or inside
    a bag she carries (``CharacterCarriedItemsHandler.everything``). The availability
    oracle reads it as an ``ITEM`` capability source named for the item and marked with
    its template's properties; the agency oracle adds the best item value per capability.

    It is for gear that gives a capability directly (a torch, a crowbar). A capability that
    comes from a condition (a cloak that makes its wearer Shadowed) stays on the
    condition's ``ConditionCapabilityEffect``, the #5074 route (``ItemWornCondition``), and
    is a different thing: any condition may raise or lower a capability wherever it comes
    from.

    A grant on a kind of item is scaled by the item's quality tier ``stat_multiplier``; a
    grant on one item counts at the authored value.
    """

    item_template = models.ForeignKey(
        ItemTemplate,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="capability_grants",
        help_text="Every item of this kind gives the capability. Leave blank for one item.",
    )
    item_instance = models.ForeignKey(
        _ITEM_INSTANCE_FK,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="capability_grants",
        help_text="Only this item gives the capability. Leave blank for a kind of item.",
    )
    capability = models.ForeignKey(
        "arxii.CapabilityType",
        on_delete=models.PROTECT,
        related_name="item_grants",
    )
    value = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
        help_text=(
            "How much of the capability the item adds to a roll. On a kind of item, the "
            "item's quality multiplies it."
        ),
    )
    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [
        ("item_template", "cached_capability_grants"),
        ("item_instance", "cached_capability_grants"),
    ]

    class Meta:
        verbose_name = "capability it gives"
        verbose_name_plural = "capabilities it gives"
        constraints = [
            models.CheckConstraint(
                check=(
                    models.Q(item_template__isnull=False, item_instance__isnull=True)
                    | models.Q(item_template__isnull=True, item_instance__isnull=False)
                ),
                name="items_capabilitygrant_template_xor_instance",
            ),
            models.CheckConstraint(
                check=models.Q(value__gte=1),
                name="items_capabilitygrant_value_positive",
            ),
            # One row per kind of item (or item) and capability. A blank owner column never
            # collides: NULLs are distinct, so the other owner's rows are not compared.
            models.UniqueConstraint(
                fields=["item_template", "capability"],
                name="items_capabilitygrant_unique_template",
            ),
            models.UniqueConstraint(
                fields=["item_instance", "capability"],
                name="items_capabilitygrant_unique_instance",
            ),
        ]

    def __str__(self) -> str:
        owner = self.item_template if self.item_template_id else self.item_instance
        return f"{owner}: {self.capability} {self.value}"

    def clean(self) -> None:
        """Refuse a row naming both a kind and an item. A row naming neither is the
        database's to refuse: an admin inline on a page still being added has no owner
        yet."""
        super().clean()
        if self.item_template_id is not None and self.item_instance_id is not None:
            raise ValidationError(GRANT_NAMES_BOTH)


class Outfit(SharedMemoryModel):
    """A named saved look — a defined arrangement of items in body slots.

    Owned by a CharacterSheet (the source-of-truth above personas). Stored
    in a wardrobe (an ItemInstance whose template is_wardrobe=True).
    Deleting an outfit removes the definition only — items are not affected.
    Acclaim, and what makes it the same outfit while its pieces change, are in
    ``services/outfit_acclaim.py`` (#6160).

    The model permits any wardrobe item regardless of who owns it; the
    service and REST layers enforce that the wardrobe is reachable by the
    character. Future shared-storage features (organizations, co-housing)
    can use this permissive shape.
    """

    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    acclaim = models.PositiveIntegerField(
        default=0,
        help_text="Renown the outfit has gathered from being shown off. It is never taken away.",
    )
    acclaim_gained_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When it last gained acclaim outside a Fashion Review. An outfit that has "
        "gained some since the last Review can be nominated.",
    )
    is_worn = models.BooleanField(
        default=False,
        help_text="The outfit its owner last changed into. Its acclaim counts while enough of "
        "it is on and in sight.",
    )
    last_shown_ic_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="The in-game time it was last shown off. Empty when it never was.",
    )
    character_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="outfits",
    )
    wardrobe = models.ForeignKey(
        ItemInstance,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stored_outfits",
        help_text="The wardrobe this outfit is stored in. Empty when that wardrobe is gone.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["character_sheet", "name"],
                name="items_outfit_unique_name_per_character",
            ),
            models.UniqueConstraint(
                fields=["character_sheet"],
                condition=models.Q(is_worn=True),
                name="items_outfit_one_worn_per_character",
            ),
        ]
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        super().clean()
        if self.wardrobe is not None and not self.wardrobe.template.is_wardrobe:
            raise ValidationError(
                {"wardrobe": "Outfits can only be stored in items flagged as wardrobes."}
            )

    @cached_property
    def cached_outfit_slots(self) -> list[OutfitSlot]:
        """Slots on this outfit, with item_instance + template prefetched.

        Cache target for ``Prefetch(..., to_attr="cached_outfit_slots")``.
        Falls back to a fresh query if accessed without prefetch.
        """
        return list(
            self.slots.select_related(
                "item_instance",
                "item_instance__template",
                "item_instance__quality_tier",
            ).all()
        )

    @PrunedCachedProperty
    def cached_shown_pieces(self) -> list[OutfitShownPiece]:
        """The pieces it had when it was last shown off, each with its item (#6160)."""
        return list(self.shown_pieces.select_related("item_instance"))


class OutfitSlot(SharedMemoryModel):
    """One item assignment within an outfit definition.

    Mirrors EquippedItem's per-slot uniqueness. Multi-region items create
    multiple OutfitSlot rows just like EquippedItem.
    """

    outfit = models.ForeignKey(
        Outfit,
        on_delete=models.CASCADE,
        related_name="slots",
    )
    item_instance = models.ForeignKey(
        ItemInstance,
        on_delete=models.CASCADE,
        related_name="outfit_slots",
    )
    body_region = models.CharField(max_length=20, choices=BodyRegion.choices)
    equipment_layer = models.CharField(max_length=20, choices=EquipmentLayer.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["outfit", "body_region", "equipment_layer"],
                name="items_outfit_slot_unique_per_outfit",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.outfit.name}: {self.item_instance.display_name}"


class OutfitShownPiece(PopsParentRowsMixin, SharedMemoryModel):
    """One piece an outfit had when it was last shown off (#6160).

    An outfit is the same outfit while at least half of these are kept. The row outlives a
    destroyed item, so that a lost piece still counts as lost.
    """

    outfit = models.ForeignKey(Outfit, on_delete=models.CASCADE, related_name="shown_pieces")
    item_instance = models.ForeignKey(
        ItemInstance,
        on_delete=models.SET_NULL,
        null=True,
        related_name="shown_in_outfits",
    )

    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [("outfit", "cached_shown_pieces")]

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["outfit", "item_instance"],
                name="items_outfitshownpiece_unique_per_outfit",
            ),
        ]

    def __str__(self) -> str:
        item = self.item_instance
        return f"{self.outfit.name}: {item.display_name if item is not None else 'a lost piece'}"


class FashionPresentation(SharedMemoryModel):
    """A character modelling an outfit at an event, judged by a society (#514)."""

    event = models.ForeignKey(
        "arxii.Event",
        on_delete=models.CASCADE,
        related_name="fashion_presentations",
    )
    presenter = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="fashion_presentations",
    )
    presenter_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="fashion_presentations",
        help_text="The face that presented (#5403): acclaim and a crowning are its own.",
    )
    outfit = models.ForeignKey(
        OUTFIT_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="presentations",
        help_text="The outfit presented (record-keeping; the check reads equipped items).",
    )
    perceiving_society = models.ForeignKey(
        SOCIETY_MODEL,
        on_delete=models.PROTECT,
        related_name="fashion_presentations",
    )
    base_score = models.IntegerField(
        default=0,
        help_text="Floor from the society-taste-shaped presentation check.",
    )
    acclaim = models.IntegerField(
        default=0,
        help_text="Final acclaim = base_score + heavily-weighted peer endorsements.",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["presenter", "created_at"])]

    def save(self, *args: Any, **kwargs: Any) -> None:
        """A new row with no face given was presented as the face worn (#5403).

        A row already written is given none: it was made at some other time, and the face
        worn now could join a mask to its wearer.
        """
        if self._state.adding and self.presenter_persona_id is None:
            from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

            self.presenter_persona = active_persona_for_sheet(self.presenter)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"FashionPresentation({self.presenter_id}@{self.event_id})"


class FacetVogueMomentum(SharedMemoryModel):
    """Accumulating popularity of a facet within a society (#514).

    Bumped by acclaimed presentations (for the facets actually worn);
    cron-decayed. Read by the seasonal trendsetter ceremony to choose a
    society's new in-vogue facets.
    """

    society = models.ForeignKey(
        SOCIETY_MODEL,
        on_delete=models.CASCADE,
        related_name="facet_momentum",
    )
    facet = models.ForeignKey(
        FACET_MODEL,
        on_delete=models.CASCADE,
        related_name="vogue_momentum",
    )
    points = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["society", "facet"], name="unique_facet_momentum"),
        ]
        ordering = ["-points"]

    def __str__(self) -> str:
        return f"FacetVogueMomentum({self.society_id}/{self.facet_id}={self.points})"


class ItemCheckModifier(SharedMemoryModel):
    """Authored check modifier contributed by an item template when equipped.

    Mirrors ``ConditionCheckModifier``: one row per (template, check_type) pair
    carries a flat integer modifier.  When the character has an equipped item
    whose template has a matching row, ``collect_check_modifiers`` emits an
    EQUIPMENT ``ModifierContribution`` for it.

    Examples:
      - Padded boots give +5 to Stealth checks
      - A sorcerer's staff gives +10 to Arcane checks
      - Heavy plate armour gives -10 to Stealth checks
    """

    template = models.ForeignKey(
        ItemTemplate,
        on_delete=models.CASCADE,
        related_name="check_modifiers",
        help_text="Item template that carries this modifier.",
    )
    check_type = models.ForeignKey(
        CHECK_TYPE_MODEL,
        on_delete=models.CASCADE,
        related_name="item_check_modifiers",
        help_text="The check type this modifier affects.",
    )
    modifier_value = models.IntegerField(
        help_text=(
            "Flat modifier applied when the item is equipped "
            "(positive = bonus, negative = penalty)."
        ),
    )
    modifier_size = models.PositiveSmallIntegerField(
        choices=ModifierSize.choices,
        null=True,
        blank=True,
        help_text=(
            "How big this bonus or penalty is for the item's level (#4628). The level "
            "comes from the worn item's quality tier, and the pair reads the modifier "
            "value table; the flat value's sign says bonus or penalty. Blank keeps the "
            "flat value. Sizes above Major are reached only through a vow and cannot be authored "
            "here."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["template", "check_type"],
                name="items_unique_itemcheckmodifier_per_template_check",
            )
        ]

    def __str__(self) -> str:
        sign = "+" if self.modifier_value >= 0 else ""
        return f"{self.template.name}: {sign}{self.modifier_value} to {self.check_type.name}"

    def clean(self) -> None:
        """Refuse a size above Major: only a vow's size step reaches it (#4551 section 5.3)."""
        super().clean()
        if is_vow_only_size(self.modifier_size):
            raise ValidationError({"modifier_size": VOW_ONLY_SIZE_REFUSAL})


class FashionStyle(NaturalKeyMixin, SharedMemoryModel):
    """An admin-authored 'what's in vogue' definition (Outfits Phase B, #513).

    A society points at its current FashionStyle; worn items carrying the
    style's in-vogue facets contribute a perception-relative fashion bonus.
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    in_vogue_facets = models.ManyToManyField(
        FACET_MODEL,
        related_name="fashion_styles",
        blank=True,
        help_text="Facets that are currently fashionable in this style.",
    )
    in_vogue_styles = models.ManyToManyField(
        STYLE_MODEL,
        related_name="vogue_in",
        blank=True,
        help_text="Aesthetic styles (vocabulary words) that are currently fashionable.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class CachetWallet(SharedMemoryModel):
    """A character's fashion-attention currency (#2907).

    Cachet is REQUIRED to gain prestige from showcasing: it auto-spends when
    the character makes an entrance in an outfit
    (stake by venue), and the weekly settlement pays it back on the
    roll/engagement ladder and restores 1 a week up to the starting balance.
    Working name — Apostate may rename.
    """

    character_sheet = models.OneToOneField(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="cachet_wallet",
    )
    balance = models.PositiveIntegerField(default=3)

    def __str__(self) -> str:
        return f"CachetWallet({self.character_sheet_id}={self.balance})"


class ShowcaseState(SharedMemoryModel):
    """The one piece a character shows off at entrances instead of their outfit (#2907).

    No row, or a piece that is gone, means the outfit being worn (#6160). A piece takes
    heavy acclaim and pushes its Style AND Silhouette.
    """

    character_sheet = models.OneToOneField(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="showcase_state",
    )
    item = models.ForeignKey(
        _ITEM_INSTANCE_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="showcases",
    )

    def __str__(self) -> str:
        return f"ShowcaseState({self.character_sheet_id}, item={self.item_id})"


class FashionShowing(SharedMemoryModel):
    """One cachet-staked showcase moment, settled at the weekly cron (#2907).

    Created when a showcasing character makes an entrance (stake deducted
    immediately); the weekly settlement evaluates THE WEEK — roll refund +
    engagement bonuses (never immediate, the anti-farm keystone) — then loads
    acclaim onto the statement and pushes vogue momentum.
    """

    character_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="fashion_showings",
    )
    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="fashion_showings",
    )
    presentation = models.ForeignKey(
        "arxii.FashionPresentation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="showings",
        help_text="Linked when the showing rides a present_outfit at an event.",
    )
    mode = models.CharField(max_length=20, choices=ShowcaseMode.choices)
    statement_item = models.ForeignKey(
        _ITEM_INSTANCE_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statement_showings",
    )
    statement_outfit = models.ForeignKey(
        OUTFIT_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statement_showings",
    )
    statement_style = models.ForeignKey(
        STYLE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statement_showings",
    )
    statement_silhouette = models.ForeignKey(
        SILHOUETTE_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statement_showings",
    )
    stake = models.PositiveIntegerField()
    roll_success = models.BooleanField(default=False)
    engagement_count = models.PositiveIntegerField(
        default=0,
        help_text="Peer engagement events recorded before settlement (endorsements etc.).",
    )
    settled = models.BooleanField(default=False, db_index=True)
    payout = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["settled", "created_at"])]

    def __str__(self) -> str:
        return f"FashionShowing({self.character_sheet_id}, stake={self.stake})"


class SilhouetteVogueMomentum(SharedMemoryModel):
    """Accumulating vogue heat for a silhouette (#2907; global tracks v1).

    Bumped by settled showings whose statement carried this form; cron-decayed
    (seasonal-slow). Mirrors ``FacetVogueMomentum``'s pattern minus the
    society scoping — per-society fashion scenes are an open design question.
    """

    silhouette = models.OneToOneField(
        SILHOUETTE_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="vogue_momentum",
    )
    points = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-points"]

    def __str__(self) -> str:
        return f"SilhouetteVogueMomentum({self.silhouette_id}={self.points})"


class StyleVogueMomentum(SharedMemoryModel):
    """Accumulating vogue heat for a cultural style register (#2907; global v1)."""

    style = models.OneToOneField(
        STYLE_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="vogue_momentum_row",
    )
    points = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-points"]

    def __str__(self) -> str:
        return f"StyleVogueMomentum({self.style_id}={self.points})"


class Silhouette(NaturalKeyMixin, SharedMemoryModel):
    """A wearable FORM — the fashion noun (#2907): boot, thigh-high boot, stiletto.

    The missing noun of the three-layer grammar (Silhouette = what it IS,
    Style = what fashion language it speaks, Accent = what it's doing, #2878).
    Umbrella hierarchy via ``parent`` (boot -> thigh-high boot) so vogue can
    run hot on a specific form or a whole family. Litmus test: if it changes
    the SHAPE of the piece it's a (sub-)silhouette; if it changes how the
    piece reads while the shape stays, it's a Style. Prose never says
    "silhouette" for garments/jewelry — see ``silhouette_prose_noun``
    ("cut"/"setting"). Rows are admin-editable content; starter set is
    PLACEHOLDER pending Apostate's pass.
    """

    name = models.CharField(max_length=100, unique=True)
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
        help_text="Umbrella form this is a variant of (thigh-high boot -> boot).",
    )
    wear_family = models.CharField(
        max_length=20,
        choices=WearFamily.choices,
        db_index=True,
        help_text="The broad wearable family; crafter picks are validated within it.",
    )
    description = models.TextField(blank=True)
    exposes_beneath = models.BooleanField(
        default=False,
        help_text=(
            "Whether this cut exposes whatever lies beneath it (#2985): the slit "
            "gown shows the stockings — or the skin and its markings when nothing "
            "is underneath. ONE axis, no skin special-case: skin is just what you "
            "find when you run out of layers (Apostate's ruling, 2026-08-05; "
            "plain cuts conceal beneath by default). Revealing-ness is SHAPE, so "
            "it lives on the silhouette — the crafter's cut pick at making "
            "decides it per instance. Composes with ItemTemplate.is_revealing "
            "(material sheerness) as an OR: either exposes the layer below."
        ),
    )
    is_active = models.BooleanField(default=True)

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["wear_family", "name"]

    def __str__(self) -> str:
        return self.name

    @property
    def prose_noun(self) -> str:
        """The in-prose noun for this form ("cut"/"setting"/"silhouette")."""
        from world.items.constants import silhouette_prose_noun  # noqa: PLC0415

        return silhouette_prose_noun(self.wear_family)


class Style(NaturalKeyMixin, SharedMemoryModel):
    """A cultural/historical fashion register (e.g. "Lycene", "Old-Regime").

    Re-ruled #2907 (was: intent adjectives like "Seductive" — those are
    Accent-redundant and are purged): a Style says where a piece's fashion
    LANGUAGE comes from — a regional culture, an era, an aesthetic school —
    never what the piece is trying to do (that's an Accent). Authoring
    discipline: reject any proposed style that reads like an accent synonym.
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    origin = models.CharField(
        max_length=100,
        blank=True,
        help_text=(
            "The regional culture or school this register comes from (#2907, "
            "PLACEHOLDER free text pending a lore pass)."
        ),
    )
    era = models.CharField(
        max_length=20,
        choices=StyleEra.choices,
        default=StyleEra.CURRENT,
        db_index=True,
        help_text=(
            "CURRENT circulates in living cultures; ANCIENT is a dead language "
            "rediscovered through investigation (#2907)."
        ),
    )
    founder = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="founded_styles",
        help_text=(
            "The fashion icon who founded this style, when player-founded "
            "(#2907) — every future showing in it is their walking legacy."
        ),
    )
    audacity = models.IntegerField(
        choices=StyleAudacity.choices,
        default=StyleAudacity.EXPRESSIVE,
        help_text="How daring this style reads — scales its mechanical reward via "
        "AudacityTuning (#2029).",
    )
    axis_lean = models.ForeignKey(
        "arxii.ModifierTarget",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="leaning_styles",
        help_text=(
            "The styleable axis this silhouette leans toward (#2878): alluring "
            "styles → allure, dread styles → menace. Vogue rotation reads this "
            "so 'what is in' can favor an axis some seasons. Null = neutral."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class FashionStyleBonus(SharedMemoryModel):
    """Maps a FashionStyle to a check-type ModifierTarget it flatters.

    The authored ``weight`` is the magnitude multiplier applied to the worn
    facet-match value. 'All social' = one row per Social check-type target.
    """

    fashion_style = models.ForeignKey(
        "arxii.FashionStyle",
        on_delete=models.CASCADE,
        related_name="bonuses",
    )
    target = models.ForeignKey(
        "arxii.ModifierTarget",
        on_delete=models.PROTECT,
        related_name="fashion_style_bonuses",
    )
    weight = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=1,
        help_text="Authored magnitude multiplier on the worn facet-match value.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["fashion_style", "target"],
                name="items_unique_fashionstylebonus_per_target",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.fashion_style.name} → {self.target.name} (x{self.weight})"


class AudacityTuning(SharedMemoryModel):
    """Singleton tuning surface (pk=1) for the per-``StyleAudacity``-tier reward
    multiplier (#2029).

    Staff-tunable knob scaling how much more (or less) daring ``Style`` rows are
    mechanically rewarded, consumed by both the passive motif-coherence bonus
    (``_compute_motif_coherence_bonus`` in ``world/mechanics/services.py``) and peer
    style-presentation endorsements (``create_style_presentation_endorsement`` in
    ``world/magic/services/gain.py``). Access via ``get_audacity_tuning()``
    (``world/items/services/styles.py``) — singleton-by-convention, no DB-level
    uniqueness constraint (mirrors ``RelationshipBondPullTuning``).
    """

    objects = ArxSharedMemoryManager()

    understated_mult = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal("0.75"),
        help_text="Reward multiplier for UNDERSTATED-audacity styles.",
    )
    expressive_mult = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal("1.00"),
        help_text="Reward multiplier for EXPRESSIVE-audacity styles.",
    )
    bold_mult = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal("1.35"),
        help_text="Reward multiplier for BOLD-audacity styles.",
    )
    outrageous_mult = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal("1.75"),
        help_text="Reward multiplier for OUTRAGEOUS-audacity styles.",
    )

    def __str__(self) -> str:
        return f"AudacityTuning(pk={self.pk})"

    def multiplier_for(self, audacity: int) -> Decimal:
        """Return the tuned multiplier for a ``StyleAudacity`` ordinal.

        Falls back to ``expressive_mult`` for an unrecognized value rather than
        raising, so a stray/legacy int never crashes a reward computation.
        """
        return {
            StyleAudacity.UNDERSTATED: self.understated_mult,
            StyleAudacity.EXPRESSIVE: self.expressive_mult,
            StyleAudacity.BOLD: self.bold_mult,
            StyleAudacity.OUTRAGEOUS: self.outrageous_mult,
        }.get(audacity, self.expressive_mult)


class Mantle(SharedMemoryModel):
    """An attunable artifact with a story.

    Each Mantle is one specific ItemInstance in the world (a particular
    sword, amulet, banner, etc.) — not a category. The OneToOne FK to
    ItemInstance makes that explicit: at most one Mantle per item, at most
    one item per Mantle. Multiple mantles can share an ItemTemplate (two
    mantles that are both swords are two different ItemInstances of the
    "Sword" template), with no conflict.

    PROTECT on the FK prevents accidental deletion of an ItemInstance that
    has mantle metadata; staff would need to explicitly retire the Mantle
    first.

    Each Mantle has 1..N authored levels (MantleLevelDefinition rows). Characters
    progress by clearing each level's research (CodexEntry) + mission gates
    in order, recording MantleLevelClearance rows. Attunement to a mantle is
    represented as a Thread of kind=MANTLE anchored on the Mantle; the
    thread's level cannot exceed the character's max-cleared mantle level.
    Each character must clear gates and weave their own thread separately.
    """

    item_instance = models.OneToOneField(
        _ITEM_INSTANCE_FK,
        on_delete=models.PROTECT,
        related_name="mantle",
        help_text="The unique ItemInstance that is this Mantle.",
    )
    name = models.CharField(max_length=200, unique=True)
    description = models.TextField(
        help_text="The flavor lore visible to authors and (selectively) players.",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="If false, attunement weaving is blocked.",
    )
    max_level = models.PositiveSmallIntegerField(
        default=5,
        help_text="How many attunement levels exist for this mantle.",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=models.Q(max_level__gte=1) & models.Q(max_level__lte=10),
                name="items_mantle_max_level_range",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class MantleLevelDefinition(SharedMemoryModel):
    """Authored content for a single mantle level.

    Each level requires both a Codex entry to be researched and a mission
    to be completed before the level's clearance can be recorded.
    """

    mantle = models.ForeignKey(
        Mantle,
        on_delete=models.CASCADE,
        related_name="level_defs",
    )
    level = models.PositiveSmallIntegerField()
    codex_entry_required = models.ForeignKey(
        "arxii.CodexEntry",
        on_delete=models.PROTECT,
        related_name="mantle_level_gates",
        help_text="Lore the character must research before this level can clear.",
    )

    # No `mission_required` FK in this spec. Mission system is a future
    # spec; once it ships, that spec adds a `mission_required` FK to
    # MantleLevelDefinition via migration and updates the clearance logic
    # to require both gates. PR2 of this spec gates mantle clearances by
    # Codex research alone.
    unlock_description = models.TextField(
        help_text="Player-facing description of what this level grants.",
    )

    class Meta:
        ordering = ["level"]
        constraints = [
            models.UniqueConstraint(
                fields=["mantle", "level"],
                name="items_unique_mantle_level",
            ),
        ]


class MantleLevelClearance(SharedMemoryModel):
    """Per-character record that a mantle's level N gates have been cleared.

    Created when both research and mission gates are met. Existence of a
    clearance row at level N raises the character's effective MANTLE thread
    cap on that mantle to N × 10 (subject to path cap min).
    """

    character_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="mantle_clearances",
    )
    mantle = models.ForeignKey(
        Mantle,
        on_delete=models.CASCADE,
        related_name="clearances",
    )
    level = models.PositiveSmallIntegerField()
    cleared_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["level"]
        constraints = [
            models.UniqueConstraint(
                fields=["character_sheet", "mantle", "level"],
                name="items_unique_mantle_clearance_per_character",
            ),
        ]


class Trendsetter(SharedMemoryModel):
    """A crowned 'toast of the season' whose look set a society's trend (#514)."""

    society = models.ForeignKey(
        SOCIETY_MODEL,
        on_delete=models.CASCADE,
        related_name="trendsetters",
    )
    persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.CASCADE,
        related_name="trendsetter_crownings",
    )
    fashion_style = models.ForeignKey(
        "arxii.FashionStyle",
        on_delete=models.CASCADE,
        related_name="trendsetter_crownings",
    )
    crowned_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-crowned_at"]

    def __str__(self) -> str:
        return f"Trendsetter({self.persona_id} for society {self.society_id})"


class GarmentMitigation(SharedMemoryModel):
    """One exposure axis a garment template mitigates while worn (#1522/#1514 comfort).

    ``(item_template, stat_key, resonance) -> value``: a worn garment reduces what its wearer
    *feels* on that axis (a fur coat → COLD; a sun hat → HEAT), floored at 0 — it never makes the
    wearer colder or touches another axis. Mirrors the ``(parent, stat_key, value)`` affinity
    pattern (``buildings.StyleAffinity`` / ``weather.WeatherTypeExposure``), but read **per
    character** (off the wearer's ``EquippedItem`` rows), not materialized onto a room.

    A ``resonance`` row marks a *magical* mitigation (an imbued/woven garment): authored large, so
    a scantily-clad but resonance-warded character still shrugs off the cold. Mundane mitigation
    leaves ``resonance`` null. Magnitudes are a PLACEHOLDER author pass; the deeper
    imbuing-drives-this integration (per-instance, via the magic Thread/Facet system) is a
    follow-up — this is the authored-on-the-kind first cut.
    """

    item_template = models.ForeignKey(
        ItemTemplate,
        on_delete=models.CASCADE,
        related_name="garment_mitigations",
    )
    stat_key = models.CharField(max_length=20, choices=StatKey.choices)
    value = models.PositiveIntegerField(
        help_text="How much felt exposure this garment removes on the axis while worn.",
    )
    resonance = models.ForeignKey(
        RESONANCE_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="garment_mitigations",
        help_text=(
            "Set when this mitigation is magically imbued — a big comfort swing independent of "
            "coverage. Null = mundane (material/fit). PLACEHOLDER magnitudes."
        ),
    )

    class Meta:
        ordering = ["item_template", "stat_key"]
        constraints = [
            models.UniqueConstraint(
                fields=["item_template", "stat_key", "resonance"],
                name="items_unique_garment_mitigation",
            ),
        ]

    def __str__(self) -> str:
        tag = f" [{self.resonance.name}]" if self.resonance_id else ""
        return f"{self.item_template.name}: {self.stat_key} -{self.value}{tag}"


# ---------------------------------------------------------------------------
# Crafting submodule — import last so all models above are registered first
# ---------------------------------------------------------------------------
from world.items.crafting.models import (  # noqa: E402,F401
    CraftedItemRecipe,
    CraftingMaterialRequirement,
    CraftingRecipe,
    CraftingRecipeConsequence,
    CraftingRecipeModifier,
    CraftingSkillCap,
)

# ---------------------------------------------------------------------------
# Gems submodule (Build 0b) — gem value model
# ---------------------------------------------------------------------------
from world.items.gems.models import (  # noqa: E402,F401
    Adornment,
    GemDetails,
    GemGrade,
    GemInstanceDetails,
    PendingRareFind,
)

# ---------------------------------------------------------------------------
# Makeover consent ask (#4187) — a stylist's offer waiting on the target
# ---------------------------------------------------------------------------
from world.items.makeover_models import MakeoverConsentRequest  # noqa: E402,F401

# ---------------------------------------------------------------------------
# Market submodule (#2066) — import last so all models above register first
# ---------------------------------------------------------------------------
from world.items.market.models import (  # noqa: E402,F401
    CraftingServiceOffer,
    FinishingPass,
    MarketSale,
    MarketSquare,
    MarketStall,
    StockListing,
    WareListing,
)

# ---------------------------------------------------------------------------
# Materials submodule (#2540 slice 2) — general material stock model
# ---------------------------------------------------------------------------
from world.items.materials_models import (  # noqa: E402,F401
    MaterialBucket,
    OrgMaterialLedgerEntry,
    OrgMaterialStock,
    StreamMaterialPool,
)

# ---------------------------------------------------------------------------
# Org vault (#2540 Layer 4) — logical org custody of items
# ---------------------------------------------------------------------------
from world.items.org_vault_models import (  # noqa: E402,F401
    OrganizationVault,
    OrgVaultEvent,
    VaultHolding,
    VaultTransit,
)

# ---------------------------------------------------------------------------
# Primum (#5125): the substance an item carries
# ---------------------------------------------------------------------------
from world.items.primum_models import ItemSubstance  # noqa: E402,F401

# ---------------------------------------------------------------------------
# The yearly Fashion Review (#6166)
# ---------------------------------------------------------------------------
from world.items.review_models import (  # noqa: E402,F401
    FashionNomination,
    FashionReview,
    FashionReviewSettings,
    FashionVote,
)

# ---------------------------------------------------------------------------
# Trade submodule (#2990) — two-sided negotiated exchange session
# ---------------------------------------------------------------------------
from world.items.trade.models import TradeItemStake, TradeSession  # noqa: E402,F401


class ReclamationClaim(SharedMemoryModel):
    """A wronged party's live claim on a stolen item (#2368).

    The provenance ledger records the truth; the claim unlocks the trace over
    it. ``original_claimant_sheet`` is the immunity anchor — reclamation
    standing (steal it back, no crime) belongs to the wronged alone and never
    transfers with the claim (assignment moves the trace + lawful route only).
    The current holder is never notified a claim exists.
    """

    item_instance = models.ForeignKey(
        ItemInstance, on_delete=models.CASCADE, related_name="reclamation_claims"
    )
    claimant_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK, on_delete=models.CASCADE, related_name="reclamation_claims"
    )
    original_claimant_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="original_reclamation_claims",
        help_text="Set once at minting; the immunity anchor. Never reassigned.",
    )
    origin = models.CharField(max_length=30)
    estate_claim = models.ForeignKey(
        "arxii.EstateClaim",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reclamation_claims",
        help_text="The heir grievance this trace was opened from, when any.",
    )
    acquired_from = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assignments",
        help_text="Assignment lineage — a claim is a sellable document.",
    )
    status = models.CharField(max_length=30, default="open")
    trace_position = models.PositiveSmallIntegerField(
        default=0, help_text="Hops of the ownership chain revealed so far."
    )
    trace_chilled_until = models.DateTimeField(null=True, blank=True)
    created_date = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_date"]
        constraints = [
            models.UniqueConstraint(
                fields=["item_instance", "claimant_sheet"],
                condition=models.Q(status="open"),
                name="one_open_claim_per_item_claimant",
            ),
        ]

    def __str__(self) -> str:
        return f"claim ({self.status}) on item {self.item_instance_id}"


class ClaimTraceStep(SharedMemoryModel):
    """One earned hop of a claim's trace (#2368) — the claimant's mystery log.

    Hops are revealed one at a time (never a free read of the full chain);
    each step's prose names the transfer in-world terms. Authored mystery
    content may layer via clue triggers; these rows are the procedural floor.
    """

    claim = models.ForeignKey(
        ReclamationClaim, on_delete=models.CASCADE, related_name="trace_steps"
    )
    position = models.PositiveSmallIntegerField()
    ownership_event = models.ForeignKey(
        OwnershipEvent, on_delete=models.CASCADE, related_name="trace_steps"
    )
    revealed_text = models.TextField(blank=True)
    created_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["claim", "position"]
        constraints = [
            models.UniqueConstraint(
                fields=["claim", "position"], name="one_step_per_claim_position"
            ),
        ]

    def __str__(self) -> str:
        return f"trace step {self.position} of claim {self.claim_id}"


class DistinctionItemGrant(NaturalKeyMixin, RelatedCacheClearingMixin, SharedMemoryModel):
    """Config: a keepsake a distinction puts in its holder's hands at finalize (#4398).

    Ravana's pendant, Calista's ring, Ilmia's quill: nine of the sixty-nine Arx 1
    lives studied for #4398 carried an object that was more than it seemed. The
    distinction's own ``description`` says what the keepsake is and why it matters;
    this sidecar holds only which template to mint; a kit is several rows. A retired
    template (``is_active=False``) is neither minted nor advertised. Same sidecar shape as
    ``currency.DistinctionStartingGrant`` (ADR-0010: the consumer holds the FK pointing
    at the primitive, so ``world.distinctions`` never imports ``world.items``).

    Minted once through ``apply_item_grants``, and never from a path that can repeat: a
    keepsake is where a character started. Character creation's finalize mints a picked
    distinction's into the pack; a distinction the species forces comes with its items
    already worn or held (#6272).
    """

    distinction = models.ForeignKey(
        "arxii.Distinction",
        on_delete=models.CASCADE,
        related_name="item_grants",
        help_text="The distinction whose new holders start with this item.",
    )
    item_template = models.ForeignKey(
        ItemTemplate,
        on_delete=models.PROTECT,
        related_name="distinction_grants",
        help_text="The item minted into the holder's inventory at finalize.",
    )
    objects = NaturalKeyManager()

    #: A write here clears the distinction's cached properties, ``cached_item_grants``
    #: among them, through ``RelatedCacheClearingMixin`` (ADR-0298 pairing). Without the
    #: mixin the attribute is inert, and the identity-mapped distinction in a running
    #: server keeps advertising an empty list after staff add a grant.
    related_cache_fields: ClassVar[list[str]] = ["distinction"]

    class NaturalKeyConfig:
        fields = ["distinction", "item_template"]
        dependencies = ["arxii.Distinction", "arxii.ItemTemplate"]

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["distinction", "item_template"],
                name="one_item_grant_per_distinction_template",
            ),
        ]
        verbose_name = "Distinction Item Grant"
        verbose_name_plural = "Distinction Item Grants"

    def __str__(self) -> str:
        return f"{self.distinction} grants {self.item_template}"
