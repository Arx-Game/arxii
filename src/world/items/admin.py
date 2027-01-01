"""Django admin configuration for items."""

from typing import Any

from django.contrib import admin
from django.db.models import Count, Field, QuerySet
from django.forms import (
    BaseInlineFormSet,
    Field as FormField,
    ModelForm,
)
from django.http import HttpRequest, HttpResponse

from world.admin_utils import OneRowPerFormSet
from world.items.constants import GearArchetype
from world.items.crafting.models import (
    AccentArchetypeAllowance,
    AccentExclusion,
    CraftingMaterialRequirement,
    CraftingRecipe,
    CraftingRecipeConsequence,
    CraftingRecipeModifier,
    CraftingSkillCap,
    ItemAccent,
    ItemMaterial,
)
from world.items.models import (
    AccentLevel,
    Adornment,
    ArmorTemplate,
    AudacityTuning,
    DistinctionItemGrant,
    EquippedItem,
    FashionNomination,
    FashionReview,
    FashionReviewSettings,
    FashionStyle,
    FashionStyleBonus,
    GemDetails,
    GemGrade,
    GemInstanceDetails,
    InteractionType,
    ItemCapabilityGrant,
    ItemInstance,
    ItemLineage,
    ItemStyle,
    ItemTemplate,
    ItemWornCondition,
    Keepsake,
    MakeoverConsentRequest,
    Mantle,
    MantleLevelDefinition,
    MaterialBucket,
    MaterialCategory,
    MaterialTemplate,
    OrgMaterialLedgerEntry,
    OrgMaterialStock,
    OwnershipEvent,
    PendingRareFind,
    QualityTier,
    RecycleRequest,
    ShieldTemplate,
    Silhouette,
    StreamMaterialPool,
    Style,
    WeaponClass,
    WeaponTemplate,
    WornTemplate,
)
from world.items.template_admin_parts import (
    DisguiseKitEffectInline,
    FamilyGearArchetypeFilter,
    GarmentMitigationInline,
    ItemCapabilityGrantInline,
    ItemCheckModifierInline,
    ItemTemplateAdminBase,
    ItemTemplateAppearanceEffectInline,
    ItemTemplateFamilyAdminBase,
    ItemTemplatePropertyInline,
    TemplateInteractionInline,
    TemplateSlotInline,
)


@admin.register(MaterialCategory)
class MaterialCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "sort_order"]
    search_fields = ["name"]
    ordering = ["sort_order", "name"]


@admin.register(GemGrade)
class GemGradeAdmin(admin.ModelAdmin):
    list_display = ["axis", "sort_order", "label", "multiplier"]
    list_filter = ["axis"]
    ordering = ["axis", "sort_order"]


@admin.register(GemDetails)
class GemDetailsAdmin(admin.ModelAdmin):
    list_display = ["item_template", "quality_level"]
    ordering = ["quality_level"]


@admin.register(GemInstanceDetails)
class GemInstanceDetailsAdmin(admin.ModelAdmin):
    list_display = ["item_instance", "size_grade", "purity_grade", "cut_grade"]
    raw_id_fields = ["item_instance"]


@admin.register(Adornment)
class AdornmentAdmin(admin.ModelAdmin):
    list_display = ["host_instance", "gem_instance", "set_by_account", "set_at"]
    # host_instance / gem_instance → large ItemInstance table; set_by_account → AccountDB.
    raw_id_fields = ["host_instance", "gem_instance", "set_by_account"]


@admin.register(MaterialBucket)
class MaterialBucketAdmin(admin.ModelAdmin):
    list_display = ["character_sheet", "material_category", "value"]
    list_filter = ["material_category"]
    raw_id_fields = ["character_sheet"]  # large CharacterSheet table


@admin.register(StreamMaterialPool)
class StreamMaterialPoolAdmin(admin.ModelAdmin):
    list_display = ["income_stream", "material_category", "uncollected_value"]
    list_filter = ["material_category"]
    raw_id_fields = ["income_stream"]  # large OrgIncomeStream table


@admin.register(PendingRareFind)
class PendingRareFindAdmin(admin.ModelAdmin):
    list_display = ["gem_instance", "income_stream", "accrued_at"]
    raw_id_fields = ["income_stream", "gem_instance"]  # large tables


@admin.register(OrgMaterialStock)
class OrgMaterialStockAdmin(admin.ModelAdmin):
    list_display = ["organization", "material_category", "value", "asking_price_pct"]
    list_filter = ["material_category"]
    raw_id_fields = ["organization"]  # large Organization table


@admin.register(OrgMaterialLedgerEntry)
class OrgMaterialLedgerEntryAdmin(admin.ModelAdmin):
    list_display = [
        "organization",
        "material_category",
        "kind",
        "value",
        "counterparty_sheet",
        "created_at",
    ]
    list_filter = ["kind", "material_category"]
    raw_id_fields = ["organization", "counterparty_sheet"]  # large tables


@admin.register(AccentLevel)
class AccentLevelAdmin(admin.ModelAdmin):
    list_display = ["level", "name"]
    ordering = ["level"]


@admin.register(ItemAccent)
class ItemAccentAdmin(admin.ModelAdmin):
    list_display = ["item_instance", "target", "level"]
    list_filter = ["target", "level"]
    raw_id_fields = ["item_instance"]  # large ItemInstance table


@admin.register(AccentExclusion)
class AccentExclusionAdmin(admin.ModelAdmin):
    list_display = ["target_a", "target_b"]


@admin.register(AccentArchetypeAllowance)
class AccentArchetypeAllowanceAdmin(admin.ModelAdmin):
    list_display = ["target", "gear_archetype"]
    list_filter = ["target"]


@admin.register(RecycleRequest)
class RecycleRequestAdmin(admin.ModelAdmin):
    """GM sign-off surface for story-protected recycling (#2886) — approve or
    deny by editing status + resolved_by until a GM panel lands."""

    list_display = ["item_instance", "requested_by", "status", "created_at", "resolved_by"]
    list_filter = ["status"]
    raw_id_fields = ["item_instance", "requested_by"]  # large tables


@admin.register(QualityTier)
class QualityTierAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "color_hex",
        "numeric_min",
        "numeric_max",
        "stat_multiplier",
        "modifier_level",
        "sort_order",
    ]
    # #4628: the item level rows. A worn item's sized check modifier counts at its
    # quality tier's level; staff tune the ladder here.
    list_editable = ["modifier_level"]
    ordering = ["sort_order"]


@admin.register(InteractionType)
class InteractionTypeAdmin(admin.ModelAdmin):
    list_display = ["name", "label", "description"]
    search_fields = ["name", "label"]


@admin.register(WeaponClass)
class WeaponClassAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "strength_tenths",
        "gear_archetype",
        "default_damage",
        "template_count",
    )
    search_fields = ("name",)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(template_total=Count("item_templates"))

    @admin.display(description="Item templates", ordering="template_total")
    def template_count(self, obj: WeaponClass) -> int:
        """How many item templates use this class."""
        return obj.template_total


@admin.register(ItemTemplate)
class ItemTemplateAdmin(ItemTemplateAdminBase):
    list_display = [
        "name",
        "gear_archetype",
        "value",
        "is_active",
    ]
    list_filter = [
        "is_active",
        "is_container",
        "is_stackable",
        "is_consumable",
        "is_craftable",
        "gear_archetype",
        "material_category",
    ]
    search_fields = ["name"]
    list_select_related = ["minimum_quality_tier", "image"]
    raw_id_fields = ["image", "weapon_damage_type"]
    autocomplete_fields = ["crit_pool"]
    fieldsets = [
        (None, {"fields": ["name", "description", "is_active"]}),
        (
            "Physical properties",
            {
                "fields": [
                    "weight",
                    "size",
                    "value",
                    "gear_archetype",
                    "weapon_class",
                    "base_weapon_damage",
                    "weapon_damage_type",
                    "item_level",
                    "crit_pool",
                    "can_be_thrown",
                    "base_armor_soak",
                    "also_protects_against",
                    "max_durability",
                    "toughness_size",
                    "minimum_quality_tier",
                    "adornment_capacity",
                    "material_category",
                    "material_grade",
                    "can_adorn",
                ]
            },
        ),
        (
            "Container & stack",
            {
                "fields": [
                    "is_container",
                    "container_capacity",
                    "container_max_item_size",
                    "is_stackable",
                    "max_stack_size",
                    "is_wardrobe",
                ],
                "classes": ["collapse"],
            },
        ),
        (
            "Mechanics: consumable & on-use",
            {
                "fields": [
                    "is_consumable",
                    "max_charges",
                    "on_use_pool",
                    "on_use_check_type",
                    "on_use_difficulty_level",
                    "on_use_target_kind",
                    "requires_attunement",
                ],
                "classes": ["collapse"],
            },
        ),
        (
            "Resonance tie",
            {
                "fields": ["tied_resonance", "resonance_tier"],
                "classes": ["collapse"],
            },
        ),
        (
            "Cosmetics",
            {
                "fields": ["supports_open_close", "image"],
                "classes": ["collapse"],
            },
        ),
        (
            "Harvesting",
            {
                "fields": ["primum_substance"],
                "classes": ["collapse"],
            },
        ),
    ]
    inlines = [
        TemplateSlotInline,
        TemplateInteractionInline,
        GarmentMitigationInline,
        ItemTemplateAppearanceEffectInline,
        DisguiseKitEffectInline,
        ItemCheckModifierInline,
        ItemTemplatePropertyInline,
        ItemCapabilityGrantInline,
    ]


# The family authoring pages (#5041). Each shows only its own family's gear archetypes
# and fields; the all-kinds page above stays for everything else.
_FAMILY_PHYSICAL = (
    "Physical properties",
    {
        "fields": [
            "weight",
            "size",
            "value",
            "max_durability",
            "minimum_quality_tier",
            "adornment_capacity",
            "image",
        ]
    },
)
_FAMILY_RESONANCE = (
    "Resonance tie",
    {
        "fields": ["tied_resonance", "resonance_tier", "requires_attunement"],
        "classes": ["collapse"],
    },
)
_FAMILY_TOP = (None, {"fields": ["name", "description", "is_active"]})
_WEAPON_FIELDS = ["weapon_class", "base_weapon_damage", "weapon_damage_type"]
_ARMOR_FIELDS = ["base_armor_soak", "also_protects_against"]


class _FamilyAdminBase(ItemTemplateFamilyAdminBase):
    search_fields = ["name"]
    list_filter = ["is_active", FamilyGearArchetypeFilter]
    list_select_related = ["minimum_quality_tier"]
    raw_id_fields = ["image", "weapon_damage_type"]
    autocomplete_fields = ["crit_pool"]


@admin.register(WeaponTemplate)
class WeaponTemplateAdmin(_FamilyAdminBase):
    """Weapons only: no armor, container, consumable or cosmetic options."""

    index_sort_key = "Item templates 1"  # beside Item templates on the admin home

    list_display = [
        "name",
        "gear_archetype",
        "weapon_class",
        "base_weapon_damage",
        "weapon_damage_type",
        "can_be_thrown",
        "adornment_capacity",
        "is_active",
    ]
    list_editable = ["weapon_class", "adornment_capacity"]
    list_filter = ["is_active", FamilyGearArchetypeFilter, "weapon_class"]
    list_select_related = ["minimum_quality_tier", "weapon_class", "weapon_damage_type"]
    fieldsets = [
        _FAMILY_TOP,
        (
            "Weapon",
            {
                "fields": [
                    "gear_archetype",
                    *_WEAPON_FIELDS,
                    "item_level",
                    "crit_pool",
                    "can_be_thrown",
                ]
            },
        ),
        _FAMILY_PHYSICAL,
        _FAMILY_RESONANCE,
    ]
    inlines = [
        TemplateSlotInline,
        ItemCheckModifierInline,
        ItemTemplatePropertyInline,
        ItemCapabilityGrantInline,
    ]


@admin.register(ArmorTemplate)
class ArmorTemplateAdmin(_FamilyAdminBase):
    """Armor and robes only: soak and protected damage types, no weapon options."""

    index_sort_key = "Item templates 2"  # beside Item templates on the admin home

    list_display = [
        "name",
        "gear_archetype",
        "base_armor_soak",
        "toughness_size",
        "adornment_capacity",
        "is_active",
    ]
    list_editable = ["toughness_size", "adornment_capacity"]
    fieldsets = [
        _FAMILY_TOP,
        (
            "Armor",
            {"fields": ["gear_archetype", *_ARMOR_FIELDS, "toughness_size", "item_level"]},
        ),
        _FAMILY_PHYSICAL,
        _FAMILY_RESONANCE,
    ]
    inlines = [
        TemplateSlotInline,
        GarmentMitigationInline,
        ItemCheckModifierInline,
        ItemTemplatePropertyInline,
        ItemCapabilityGrantInline,
    ]


@admin.register(ShieldTemplate)
class ShieldTemplateAdmin(_FamilyAdminBase):
    """Shields only: both soak and bash damage. Gear archetype is always Shield."""

    index_sort_key = "Item templates 3"  # beside Item templates on the admin home

    list_display = [
        "name",
        "base_armor_soak",
        "base_weapon_damage",
        "adornment_capacity",
        "is_active",
    ]
    list_editable = ["adornment_capacity"]
    list_filter = ["is_active"]
    fieldsets = [
        _FAMILY_TOP,
        (
            "Shield",
            {
                "fields": [
                    "shield_gear_archetype",
                    *_ARMOR_FIELDS,
                    *_WEAPON_FIELDS,
                    "item_level",
                    "crit_pool",
                ]
            },
        ),
        _FAMILY_PHYSICAL,
        _FAMILY_RESONANCE,
    ]
    inlines = [
        TemplateSlotInline,
        GarmentMitigationInline,
        ItemCheckModifierInline,
        ItemTemplatePropertyInline,
        ItemCapabilityGrantInline,
    ]

    readonly_fields = ["shield_gear_archetype"]

    @admin.display(description="Gear archetype")
    def shield_gear_archetype(self, obj: ShieldTemplate | None) -> str:  # noqa: ARG002
        """The kind this page always writes, shown even before the first save."""
        return GearArchetype.SHIELD.label


@admin.register(WornTemplate)
class WornTemplateAdmin(_FamilyAdminBase):
    """Clothing and jewelry only: no combat stats."""

    index_sort_key = "Item templates 4"  # beside Item templates on the admin home

    list_display = ["name", "gear_archetype", "adornment_capacity", "is_active"]
    list_editable = ["adornment_capacity"]
    raw_id_fields = ["image"]
    fieldsets = [
        _FAMILY_TOP,
        ("Clothing or jewelry", {"fields": ["gear_archetype", "supports_open_close"]}),
        _FAMILY_PHYSICAL,
        _FAMILY_RESONANCE,
    ]
    inlines = [
        TemplateSlotInline,
        GarmentMitigationInline,
        ItemCheckModifierInline,
        ItemTemplatePropertyInline,
        ItemCapabilityGrantInline,
    ]


@admin.register(MaterialTemplate)
class MaterialTemplateAdmin(ItemTemplateFamilyAdminBase):
    """Crafting materials only: silk, bone, steel. Gems have their own pages (#6200)."""

    index_sort_key = "Item templates 5"  # beside Item templates on the admin home

    list_display = [
        "name",
        "material_category",
        "material_grade",
        "value",
        "can_adorn",
        "is_active",
    ]
    list_editable = ["material_category", "material_grade", "value", "can_adorn", "is_active"]
    list_filter = ["material_category", "can_adorn", "is_active"]
    list_select_related = ["material_category"]
    ordering = ["material_category__sort_order", "material_category__name", "name"]
    search_fields = ["name"]
    raw_id_fields = ["image"]
    fieldsets = [
        _FAMILY_TOP,
        ("Material", {"fields": ["material_category", "material_grade", "value", "can_adorn"]}),
        ("Carrying", {"fields": ["weight", "size", "is_stackable", "max_stack_size"]}),
        ("Cosmetics", {"fields": ["image"], "classes": ["collapse"]}),
    ]

    def formfield_for_dbfield(
        self, db_field: Field, request: HttpRequest, **kwargs: Any
    ) -> FormField | None:
        """A template without a category would leave this page, so it may not be cleared."""
        formfield = super().formfield_for_dbfield(db_field, request, **kwargs)
        if formfield is None:
            return None
        if db_field.name == "material_category":  # noqa: STRING_LITERAL - field name
            formfield.required = True
            formfield.help_text = "A recipe can ask for any material of a category."
        if db_field.name == "material_grade":  # noqa: STRING_LITERAL - field name
            formfield.help_text = (
                "Added to the quality score of what is crafted from this material. When a recipe "
                "uses several materials, their grades are averaged."
            )
        return formfield


class ItemStyleInline(admin.TabularInline):
    model = ItemStyle
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["style"]


class ItemWornConditionInline(admin.TabularInline):
    """The conditions this item puts on its wearer (#5074)."""

    model = ItemWornCondition
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ["condition"]


class ItemCapabilityGrantForItemInline(admin.TabularInline):
    """The capabilities this one item gives whoever carries it (#4445)."""

    model = ItemCapabilityGrant
    fk_name = "item_instance"
    formset = OneRowPerFormSet
    extra = 0
    fields = ["capability", "value"]
    autocomplete_fields = ["capability"]
    verbose_name = "Capability it gives"
    verbose_name_plural = "Capabilities it gives"


class ItemMaterialInline(admin.TabularInline):
    """What the piece is made of (#6158): written at making, or by staff for a found piece."""

    model = ItemMaterial
    formset = OneRowPerFormSet
    extra = 0
    fields = ["template", "quantity"]
    autocomplete_fields = ["template"]
    verbose_name = "Material"
    verbose_name_plural = "Made of"


class ItemLineageInline(admin.TabularInline):
    """What the piece was worked from, read-only (#4512): written once, at making."""

    model = ItemLineage
    fk_name = "item"
    extra = 0
    can_delete = False
    fields = ["source", "source_name", "points"]
    readonly_fields = ["source", "source_name", "points"]

    @admin.display(description="Source item")
    def source(self, obj: ItemLineage) -> str:
        source = obj.source_item
        if source is None or source.destroyed_at is not None:
            return "(used up)"
        return str(source)

    def _read_only(self, request: HttpRequest, obj: ItemInstance | None = None) -> bool:
        """Nobody adds or edits a lineage row by hand: it is written once, at making."""
        del request, obj
        return False

    has_add_permission = _read_only
    has_change_permission = _read_only


@admin.register(Keepsake)
class KeepsakeAdmin(admin.ModelAdmin):
    """An item a player declared stands for something (#4530, #4462).

    Staff see it on its own change form with its computed points read-only in the rail. The
    player's words are shown here and nowhere scored. The subject fields are exactly one of
    six: the kind picks which one must be set.
    """

    change_form_template = "admin/items/keepsake/change_form.html"
    list_display = (
        "item_instance",
        "character_sheet",
        "subject_kind",
        "subject_name",
        "shown_on_examine",
    )
    list_filter = ("subject_kind", "shown_on_examine")
    search_fields = ("item_instance__custom_name", "item_instance__template__name")
    raw_id_fields = (
        "item_instance",
        "character_sheet",
        "subject_relationship",
        "subject_deed",
        "subject_being",
        "subject_organization",
        "subject_persona",
    )
    list_select_related = ("item_instance", "item_instance__template", "character_sheet")
    fieldsets = (
        (
            "Keepsake",
            {
                "fields": (
                    "item_instance",
                    "character_sheet",
                    "text",
                    "shown_on_examine",
                )
            },
        ),
        (
            "Subject",
            {
                "description": "Exactly the field matching the subject kind must be set.",
                "fields": (
                    "subject_kind",
                    "subject_relationship",
                    "subject_deed",
                    "subject_being",
                    "subject_organization",
                    "subject_persona",
                    "subject_label",
                ),
            },
        ),
    )

    @admin.display(description="Stands for")
    def subject_name(self, obj: Keepsake) -> str:
        return obj.subject_name

    def render_change_form(  # noqa: PLR0913 - Django's own signature
        self,
        request: HttpRequest,
        context: dict,
        add: bool = False,
        change: bool = False,
        form_url: str = "",
        obj: Keepsake | None = None,
    ) -> HttpResponse:
        """Add the rail: the points its subject is worth, computed, never the words'."""
        from world.items.services.meaning_display import keepsake_rail  # noqa: PLC0415

        context["keepsake_rail"] = keepsake_rail(obj) if obj is not None and obj.pk else None
        return super().render_change_form(
            request, context, add=add, change=change, form_url=form_url, obj=obj
        )


@admin.register(ItemInstance)
class ItemInstanceAdmin(admin.ModelAdmin):
    change_form_template = "admin/items/iteminstance/change_form.html"
    autocomplete_fields = [
        "attuned_to_character_sheet",
        "contained_in",
    ]
    list_display = [
        "display_name",
        "template",
        "quality_tier",
        "quantity",
        "durability",
        "holder_character_sheet",
        "crafter_character_sheet",
    ]
    list_filter = ["quality_tier", "template"]
    readonly_fields = [
        "is_broken",
        "destroyed_at",
        "last_holder",
        "holder_character_sheet",
        "held_since",
        "holding_event",
        "natural_weapon_gift",
        "crafter_character_sheet",
        "crafter_persona_display",
        "designer_character_sheet",
        "designer_persona_display",
        "legend_deed_list",
        "dedicated_to_persona",
        "dedicated_by_persona",
        "dedicated_at",
    ]
    list_select_related = [
        "template",
        "quality_tier",
        "holder_character_sheet",
        "crafter_character_sheet",
        "crafter_persona_display",
        "image",
    ]
    search_fields = ["custom_name", "template__name"]
    raw_id_fields = [
        "game_object",
        "holder_character_sheet",
        "crafter_character_sheet",
        "crafter_persona_display",
        "designer_character_sheet",
        "designer_persona_display",
        "dedicated_to_persona",
        "dedicated_by_persona",
        "image",
    ]
    fieldsets = [
        (
            None,
            {
                "fields": [
                    "template",
                    "quality_tier",
                    "quantity",
                    "charges",
                    "durability",
                    "is_open",
                    "access_policy",
                    "destroyed_at",
                    "last_holder",
                    "image",
                ]
            },
        ),
        ("Design", {"fields": ["custom_name", "custom_description"]}),
        (
            "Provenance (read-only)",
            {
                "fields": [
                    "crafter_character_sheet",
                    "crafter_persona_display",
                    "designer_character_sheet",
                    "designer_persona_display",
                    "legend_deed_list",
                ],
                "description": (
                    "The designer is recorded only when that character wrote the name or "
                    "description. Legend deeds are the deeds this item is a trophy of."
                ),
            },
        ),
        (
            "Holding (read-only)",
            {"fields": ["holder_character_sheet", "held_since", "holding_event"]},
        ),
        (
            "Dedication (read-only)",
            {
                "fields": ["dedicated_to_persona", "dedicated_by_persona", "dedicated_at"],
                "description": "Written once, at making or on a commission. It is permanent.",
            },
        ),
    ]
    inlines = [
        ItemStyleInline,
        ItemWornConditionInline,
        ItemCapabilityGrantForItemInline,
        ItemMaterialInline,
        ItemLineageInline,
    ]

    def save_formset(
        self, request: HttpRequest, form: ModelForm, formset: BaseInlineFormSet, change: bool
    ) -> None:
        """A saved or deleted worn-condition row reaches whoever wears the item now.

        Imported here because the services package pulls in checks and magic, which
        import back into items at admin autodiscovery.
        """
        from world.items.services.worn_conditions import (  # noqa: PLC0415
            reconcile_item_wearers,
        )

        super().save_formset(request, form, formset, change)
        if formset.model is not ItemWornCondition:
            return
        saved = [*formset.new_objects, *(row for row, _ in formset.changed_objects)]
        if saved or formset.deleted_objects:
            reconcile_item_wearers(form.instance, apply_rows=saved)

    def delete_model(self, request: HttpRequest, obj: ItemInstance) -> None:
        """A staff delete takes off the conditions the item gave its wearer first (#5074):
        the cascade removes the equipped rows without unequipping."""
        from world.items.services.worn_conditions import release_worn_conditions  # noqa: PLC0415

        release_worn_conditions(obj)
        super().delete_model(request, obj)

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[ItemInstance]) -> None:
        """The bulk delete does the same for every item chosen (#5074)."""
        from world.items.services.worn_conditions import release_worn_conditions  # noqa: PLC0415

        for item in queryset:
            release_worn_conditions(item)
        super().delete_queryset(request, queryset)

    def render_change_form(  # noqa: PLR0913 - Django's own signature
        self,
        request: HttpRequest,
        context: dict,
        add: bool = False,
        change: bool = False,
        form_url: str = "",
        obj: ItemInstance | None = None,
    ) -> HttpResponse:
        """Add the rail: what the item means to its current holder, computed (#4512)."""
        from world.items.services.meaning_display import meaning_rail  # noqa: PLC0415

        context["meaning_rail"] = meaning_rail(obj) if obj is not None else None
        return super().render_change_form(
            request, context, add=add, change=change, form_url=form_url, obj=obj
        )

    @admin.display(description="Legend deeds")
    def legend_deed_list(self, obj: ItemInstance) -> str:
        """Deeds this item is a trophy of (read-only)."""
        deeds = [str(deed) for deed in obj.legend_deeds.all()]
        return ", ".join(deeds) if deeds else "-"

    def save_model(
        self, request: HttpRequest, obj: ItemInstance, form: ModelForm, change: bool
    ) -> None:
        """Keep the game object's key on the name the instance shows (#4338).

        A staff edit of ``custom_name``, or of the template when there is no custom
        name, changes what the inventory shows; ``look`` reads the key. Imported
        here because the services package pulls in checks and magic, which import
        back into items at admin autodiscovery.
        """
        from world.items.services.materialize import sync_item_object_key  # noqa: PLC0415

        super().save_model(request, obj, form, change)
        sync_item_object_key(obj)

    @admin.display(description="Last holder")
    def last_holder(self, obj: ItemInstance) -> str:
        """Who held it last (#4099). A destroyed item is held by nobody, so this reads
        the exit event on the ledger; a detail-page field only, so the list stays one
        query."""
        from world.items.services.provenance import last_holder  # noqa: PLC0415

        sheet = last_holder(obj)
        return str(sheet) if sheet is not None else "-"


@admin.register(EquippedItem)
class EquippedItemAdmin(admin.ModelAdmin):
    list_display = [
        "character",
        "item_instance",
        "body_region",
        "equipment_layer",
    ]
    list_filter = ["body_region", "equipment_layer"]
    list_select_related = ["character", "item_instance"]
    raw_id_fields = ["character", "item_instance"]

    def save_model(
        self, request: HttpRequest, obj: EquippedItem, form: ModelForm, change: bool
    ) -> None:
        """A slot staff add, or move to another item, puts that item on: its worn conditions
        follow (#5074). A second slot for an item already worn is not putting it on, as in
        ``equip_item``, so a condition dispelled since stays off."""
        from world.items.models import ItemWornCondition  # noqa: PLC0415
        from world.items.services.worn_conditions import reconcile_worn_conditions  # noqa: PLC0415

        super().save_model(request, obj, form, change)
        obj.character.character.equipped_items.invalidate()
        already_worn = (
            EquippedItem.objects.filter(item_instance=obj.item_instance).exclude(pk=obj.pk).exists()
        )
        puts_on = (not change or "item_instance" in form.changed_data) and not already_worn  # noqa: STRING_LITERAL - a form field name
        rows = ItemWornCondition.objects.filter(item_instance=obj.item_instance) if puts_on else []
        reconcile_worn_conditions(obj.character, apply_rows=rows)

    def delete_model(self, request: HttpRequest, obj: EquippedItem) -> None:  # noqa: ARG002 - Django's signature
        """A staff delete takes the item off through the canonical service (#5074)."""
        from world.items.services.equip import unequip_item  # noqa: PLC0415

        unequip_item(equipped_item=obj)

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[EquippedItem]) -> None:  # noqa: ARG002 - Django signature
        """The bulk delete takes each chosen item off the same way (#5074)."""
        from world.items.services.equip import unequip_item  # noqa: PLC0415

        for equipped in queryset.select_related("character"):
            unequip_item(equipped_item=equipped)


@admin.register(OwnershipEvent)
class OwnershipEventAdmin(admin.ModelAdmin):
    list_display = [
        "item_instance",
        "event_type",
        "from_character_sheet",
        "to_character_sheet",
        "created_at",
    ]
    list_filter = ["event_type"]
    list_select_related = [
        "item_instance",
        "from_character_sheet",
        "to_character_sheet",
        "from_persona_display",
        "to_persona_display",
    ]
    raw_id_fields = [
        "item_instance",
        "from_character_sheet",
        "to_character_sheet",
        "from_persona_display",
        "to_persona_display",
    ]
    readonly_fields = ["created_at"]


class FashionStyleBonusInline(admin.TabularInline):
    model = FashionStyleBonus
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["target"]


@admin.register(FashionStyle)
class FashionStyleAdmin(admin.ModelAdmin):
    list_display = ["name", "description"]
    search_fields = ["name"]
    filter_horizontal = ["in_vogue_facets"]
    inlines = [FashionStyleBonusInline]


@admin.register(Style)
class StyleAdmin(admin.ModelAdmin):
    list_display = ("name", "origin", "era", "founder", "audacity")
    list_filter = ("era", "audacity")
    search_fields = ["name", "origin"]
    autocomplete_fields = ["founder"]


@admin.register(Silhouette)
class SilhouetteAdmin(admin.ModelAdmin):
    list_display = ("name", "wear_family", "parent", "exposes_beneath", "is_active")
    list_filter = ("wear_family", "exposes_beneath", "is_active")
    search_fields = ["name"]


@admin.register(AudacityTuning)
class AudacityTuningAdmin(admin.ModelAdmin):
    """Singleton tuning config for the per-audacity-tier reward multiplier (#2029)."""

    list_display = (
        "pk",
        "understated_mult",
        "expressive_mult",
        "bold_mult",
        "outrageous_mult",
    )

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not AudacityTuning.objects.cached_exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


# ---------------------------------------------------------------------------
# #3831
# ---------------------------------------------------------------------------


class CraftingMaterialRequirementInline(admin.TabularInline):
    model = CraftingMaterialRequirement
    extra = 1
    autocomplete_fields = ["item_template", "material_category"]


class CraftingRecipeConsequenceInline(admin.TabularInline):
    model = CraftingRecipeConsequence
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["consequence"]


class CraftingRecipeModifierInline(admin.TabularInline):
    model = CraftingRecipeModifier
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["target"]


@admin.register(CraftingRecipe)
class CraftingRecipeAdmin(admin.ModelAdmin):
    """#3831 - the top-level authored recipe driving a crafting workflow."""

    list_display = [
        "name",
        "kind",
        "check_type",
        "requires_station",
        "requires_knowledge",
    ]
    list_filter = ["kind", "requires_station", "requires_knowledge", "default_cost_consumption"]
    search_fields = ["name"]
    list_select_related = ["check_type"]
    autocomplete_fields = [
        "check_type",
        "skill_trait",
        "specialization",
        "required_feature_kind",
        "output_item_template",
    ]
    inlines = [
        CraftingMaterialRequirementInline,
        CraftingRecipeConsequenceInline,
        CraftingRecipeModifierInline,
    ]


@admin.register(CraftingMaterialRequirement)
class CraftingMaterialRequirementAdmin(admin.ModelAdmin):
    """#3831 - one ingredient requirement for a crafting recipe."""

    list_display = ["recipe", "item_template", "material_category", "quantity"]
    list_filter = ["material_category"]
    search_fields = ["recipe__name", "item_template__name"]
    autocomplete_fields = ["recipe", "item_template", "material_category"]


@admin.register(CraftingSkillCap)
class CraftingSkillCapAdmin(admin.ModelAdmin):
    """#3831 - the minimum-skill-to-max-quality-tier ladder for a recipe."""

    list_display = ["recipe", "min_skill_value", "max_quality_tier"]
    search_fields = ["recipe__name"]
    autocomplete_fields = ["recipe"]


@admin.register(CraftingRecipeConsequence)
class CraftingRecipeConsequenceAdmin(admin.ModelAdmin):
    """#3831 - a weighted consequence pool entry for a crafting recipe."""

    list_display = ["recipe", "consequence", "weight_override", "cost_consumption"]
    list_filter = ["cost_consumption"]
    search_fields = ["recipe__name", "consequence__label"]
    autocomplete_fields = ["recipe", "consequence"]


@admin.register(CraftingRecipeModifier)
class CraftingRecipeModifierAdmin(admin.ModelAdmin):
    """#3831 - a modifier outcome a crafting recipe grants on the output item."""

    list_display = ["recipe", "target", "base_value", "quality_scale_factor"]
    search_fields = ["recipe__name", "target__name"]
    autocomplete_fields = ["recipe", "target"]


class MantleLevelDefinitionInline(admin.TabularInline):
    model = MantleLevelDefinition
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ["codex_entry_required"]


@admin.register(Mantle)
class MantleAdmin(admin.ModelAdmin):
    """#3831 - an attunable artifact and its authored attunement levels."""

    list_display = ["name", "item_instance", "is_active", "max_level"]
    list_filter = ["is_active"]
    search_fields = ["name"]
    raw_id_fields = ["item_instance"]
    inlines = [MantleLevelDefinitionInline]


@admin.register(MantleLevelDefinition)
class MantleLevelDefinitionAdmin(admin.ModelAdmin):
    """#3831 - one authored mantle attunement level and its research gate."""

    list_display = ["mantle", "level", "codex_entry_required"]
    search_fields = ["mantle__name"]
    autocomplete_fields = ["mantle", "codex_entry_required"]


# The market submodule keeps its own admin next to its models; Django only
# autoloads <app>/admin.py, so import it here to register those models (#2862).
from world.items.market import admin as _market_admin  # noqa: E402, F401

# Same for the trade submodule (#2990).
from world.items.trade import admin as _trade_admin  # noqa: E402, F401


@admin.register(MakeoverConsentRequest)
class MakeoverConsentRequestAdmin(admin.ModelAdmin):
    """A stylist's offer to restyle another character, and how it was answered (#4187)."""

    list_display = [
        "id",
        "stylist_persona",
        "target_persona",
        "item_instance",
        "status",
        "requested_at",
    ]
    list_filter = ["status"]
    # ItemInstanceAdmin has no search_fields, so autocomplete would fail admin.E039.
    raw_id_fields = ["item_instance"]
    autocomplete_fields = ["stylist_persona", "target_persona", "option"]
    readonly_fields = ["requested_at", "responded_at"]


@admin.register(DistinctionItemGrant)
class DistinctionItemGrantAdmin(admin.ModelAdmin):
    """A keepsake a distinction mints at finalize (#4398); the sibling of the inheritance."""

    list_display = ("distinction", "item_template")
    search_fields = ("distinction__name", "item_template__name")
    raw_id_fields = ("distinction", "item_template")


@admin.register(FashionReviewSettings)
class FashionReviewSettingsAdmin(admin.ModelAdmin):
    """Where the Fashion Review is held, and who receives the donations (#6166)."""

    list_display = ("__str__", "room", "organization")
    autocomplete_fields = ["room", "organization"]

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not FashionReviewSettings.objects.cached_exists()


class FashionNominationInline(admin.TabularInline):
    """What was nominated and what it gained, read-only. Votes are never shown."""

    model = FashionNomination
    formset = OneRowPerFormSet
    extra = 0
    can_delete = False
    fields = readonly_fields = ("outfit", "persona", "acclaim_gained")

    def has_add_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


@admin.register(FashionReview)
class FashionReviewAdmin(admin.ModelAdmin):
    """A year's Fashion Review, read-only: the game opens it and counts it (#6166)."""

    list_display = ("ic_year", "tallied_at")
    readonly_fields = ("ic_year", "tallied_at")
    inlines = [FashionNominationInline]

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return False
