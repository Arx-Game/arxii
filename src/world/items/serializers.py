"""DRF serializers for items API."""

from __future__ import annotations

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from world.checks.serializers import CheckLineSerializer
from world.game_clock.services import format_ic_date
from world.items.models import (
    EquippedItem,
    FashionNomination,
    FashionPresentation,
    FashionVote,
    InteractionType,
    ItemFacet,
    ItemInstance,
    ItemStyle,
    ItemTemplate,
    Outfit,
    OutfitSlot,
    QualityTier,
    ShowcaseState,
    Style,
    TemplateInteraction,
    TemplateSlot,
)
from world.items.services.outfit_acclaim import accent_bonus_for, pieces_last_shown
from world.magic.models import Facet, Thread
from world.magic.models.endorsement import PresentationEndorsement
from world.scenes.persona_display import sheet_id_for_viewer


class QualityTierSerializer(serializers.ModelSerializer):
    """Serializer for QualityTier lookup records."""

    class Meta:
        model = QualityTier
        fields = [
            "id",
            "name",
            "color_hex",
            "numeric_min",
            "numeric_max",
            "stat_multiplier",
            "sort_order",
        ]
        read_only_fields = fields


class StyleSerializer(serializers.ModelSerializer):
    """Serializer for the Style catalog (#2030 — player-facing Motif style-binding)."""

    audacity = serializers.CharField(source="get_audacity_display", read_only=True)

    class Meta:
        model = Style
        fields = ["id", "name", "description", "audacity"]
        read_only_fields = fields


class InteractionTypeSerializer(serializers.ModelSerializer):
    """Serializer for InteractionType lookup records."""

    class Meta:
        model = InteractionType
        fields = ["id", "name", "label", "description"]
        read_only_fields = fields


class UseItemSerializer(serializers.Serializer):
    """Request body for the inventory ``use`` action.

    Deliberately near-empty: the REST endpoint applies on-use effects to the
    holder (self) only. Targeted use belongs in the use-item Action layer,
    which has proximity/prerequisite checks; accepting a target pk here would
    let a player apply on-use effects to any character by pk.

    ``descriptor`` (#2632) — optional free-text presentation flavor for
    cosmetic self-uses ("raven shot through with silver streaks"); replaces
    or clears the trait's descriptor per ``use_item``'s semantics.
    """

    descriptor = serializers.CharField(required=False, allow_blank=True, default="")
    option_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        default=None,
        help_text="Chosen FormTraitOption for a choose-at-use cosmetic (#2632 — "
        "Styling Kit style, Ariwn Lenses color). Ignored by fixed-option items.",
    )
    blend = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Add the color instead of replacing (#2632) — green dye onto "
        "black hair yields Black-Green (composite value + component list).",
    )


class UseItemResultSerializer(serializers.Serializer):
    """Response shape mirroring ``UseItemResult`` (issue #509)."""

    charges_remaining = serializers.IntegerField()
    destroyed = serializers.BooleanField()
    soft_deleted = serializers.BooleanField()
    applied_effect_count = serializers.IntegerField()
    wears_kit_disguise = serializers.BooleanField()
    check_line = serializers.SerializerMethodField()

    @extend_schema_field(CheckLineSerializer(allow_null=True))
    def get_check_line(self, obj: dict) -> dict | None:
        """The on-use roll's check line, or None when a row holds it or nothing rolled."""
        return obj["check_line"]


class TemplateSlotSerializer(serializers.ModelSerializer):
    """Serializer for TemplateSlot (region/layer assignment)."""

    body_region_display = serializers.CharField(source="get_body_region_display", read_only=True)
    equipment_layer_display = serializers.CharField(
        source="get_equipment_layer_display", read_only=True
    )

    class Meta:
        model = TemplateSlot
        fields = [
            "body_region",
            "body_region_display",
            "equipment_layer",
            "equipment_layer_display",
        ]
        read_only_fields = fields


class TemplateInteractionSerializer(serializers.ModelSerializer):
    """Serializer for interaction bindings with flavor text."""

    interaction_type = InteractionTypeSerializer(read_only=True)

    class Meta:
        model = TemplateInteraction
        fields = ["interaction_type", "flavor_text"]
        read_only_fields = fields


class ItemFacetReadSerializer(serializers.ModelSerializer):
    """Read serializer for ItemFacet (GET list/detail).

    ``is_inherent`` is exposed so the client can suppress the detach affordance:
    the service refuses to remove an inherent row (``InherentFacetNotRemovable``,
    #3776), and a button that always errors is worse than no button.
    """

    class Meta:
        model = ItemFacet
        fields = [
            "id",
            "item_instance",
            "facet",
            "is_inherent",
            "applied_by_account",
            "attachment_quality_tier",
            "applied_at",
        ]
        read_only_fields = fields


class ItemFacetWriteSerializer(serializers.ModelSerializer):
    """Write serializer for ItemFacet (POST create) — input validation only.

    The viewset drives the crafting service directly; this serializer parses
    and validates the ``item_instance`` and ``facet`` foreign keys, and the optional
    ingredients (pks of the recipe's optional material requirements) the crafter brings.
    """

    optional_requirements = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list
    )

    class Meta:
        model = ItemFacet
        fields = ["item_instance", "facet", "optional_requirements"]
        # DRF auto-injects a UniqueTogetherValidator from
        # UniqueConstraint(item_instance, facet); suppress it so the
        # FacetAlreadyAttached exception in the service raises a user-message
        # error instead of DRF's generic "must make a unique set" message.
        validators: list = []


class FacetCraftResultSerializer(serializers.Serializer):
    """Response for a facet-craft attempt: rolled outcome + resolved tier + the row."""

    attached = serializers.BooleanField()
    outcome_name = serializers.SerializerMethodField()
    success_level = serializers.SerializerMethodField()
    quality_tier = QualityTierSerializer(allow_null=True)
    item_facet = ItemFacetReadSerializer(allow_null=True)
    consumed = serializers.DictField(allow_null=True)
    consequence_label = serializers.CharField(allow_null=True)

    def get_outcome_name(self, obj) -> str | None:
        return obj.outcome.name if obj.outcome else None

    def get_success_level(self, obj) -> int | None:
        return obj.outcome.success_level if obj.outcome else None


class ItemStyleReadSerializer(serializers.ModelSerializer):
    """Read serializer for ItemStyle (GET list/detail)."""

    class Meta:
        model = ItemStyle
        fields = [
            "id",
            "item_instance",
            "style",
            "applied_by_account",
            "attachment_quality_tier",
            "applied_at",
        ]
        read_only_fields = fields


class ItemStyleWriteSerializer(serializers.ModelSerializer):
    """Write serializer for ItemStyle (POST create) — input validation only.

    The viewset drives the crafting service directly; this serializer parses
    and validates the ``item_instance`` and ``style`` foreign keys, and the optional
    ingredients (pks of the recipe's optional material requirements) the crafter brings.
    """

    optional_requirements = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list
    )

    class Meta:
        model = ItemStyle
        fields = ["item_instance", "style", "optional_requirements"]
        # DRF auto-injects a UniqueTogetherValidator from
        # UniqueConstraint(item_instance, style); suppress it so the
        # StyleAlreadyAttached exception in the service raises a user-message
        # error instead of DRF's generic "must make a unique set" message.
        validators: list = []


class StyleCraftResultSerializer(serializers.Serializer):
    """Response for a style-craft attempt: rolled outcome + resolved tier + the row."""

    attached = serializers.BooleanField()
    outcome_name = serializers.SerializerMethodField()
    success_level = serializers.SerializerMethodField()
    quality_tier = QualityTierSerializer(allow_null=True)
    item_style = ItemStyleReadSerializer(allow_null=True)
    consumed = serializers.DictField(allow_null=True)
    consequence_label = serializers.CharField(allow_null=True)

    def get_outcome_name(self, obj) -> str | None:
        return obj.outcome.name if obj.outcome else None

    def get_success_level(self, obj) -> int | None:
        return obj.outcome.success_level if obj.outcome else None


class GemCutWriteSerializer(serializers.Serializer):
    """Write serializer for a gem-cut attempt (POST) — input validation only.

    The viewset drives ``CutGemAction`` directly; this only parses/validates the
    ``item_instance`` the attempt targets. Not a ``ModelSerializer`` — a cut
    mutates the gem's existing ``GemInstanceDetails`` row in place, it never
    creates a new attachment row the way ``ItemFacet``/``ItemStyle`` do.
    """

    item_instance = serializers.PrimaryKeyRelatedField(queryset=ItemInstance.objects.in_play())


class GemCutResultSerializer(serializers.Serializer):
    """Response for a gem-cut attempt: new grade + worth, or shatter + worth lost."""

    shattered = serializers.BooleanField()
    new_cut_grade = serializers.SerializerMethodField()
    worth = serializers.IntegerField()
    worth_lost = serializers.IntegerField()

    def get_new_cut_grade(self, obj) -> str | None:
        return obj.new_cut_grade.label if obj.new_cut_grade else None


class GemCutQuoteSerializer(serializers.Serializer):
    """Read-only cost + shatter-risk quote for a potential gem-cut attempt.

    Deliberately not ``CraftingQuoteSerializer`` — ``cut_gem`` bypasses
    ``run_crafting_recipe`` (no material staging, no consequence pool), so the
    generic quote shape doesn't apply; ``shatter_risk_message`` is the one
    sentence the player must see before risking the stone (a botch deletes it).
    """

    ap_cost = serializers.IntegerField()
    ap_have = serializers.IntegerField()
    base_difficulty = serializers.IntegerField()
    min_success_level = serializers.IntegerField()
    affordable = serializers.BooleanField()
    shatter_risk_message = serializers.CharField()


class SetGemSerializer(serializers.Serializer):
    """Body of a set-gem request (#6158)."""

    gem = serializers.PrimaryKeyRelatedField(queryset=ItemInstance.objects.in_play())


class CraftingQuoteChoiceSerializer(serializers.Serializer):
    """One held stack a crafter may pick for a requirement (#6158)."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    quantity = serializers.IntegerField()


class CraftingQuoteMaterialSerializer(serializers.Serializer):
    """One material requirement row within a crafting quote."""

    requirement_id = serializers.IntegerField()
    material_category_id = serializers.IntegerField(allow_null=True)
    item_template_id = serializers.IntegerField(allow_null=True)
    name = serializers.CharField()
    quantity_required = serializers.IntegerField()
    have = serializers.IntegerField()
    is_optional = serializers.BooleanField()
    min_quality_name = serializers.CharField(
        help_text="The lowest quality that counts, such as Common; empty for any."
    )
    choices = CraftingQuoteChoiceSerializer(
        many=True, help_text="The held stacks that count, plainest first."
    )


class CraftingQuoteCostSerializer(serializers.Serializer):
    """Resource cost breakdown within a crafting quote."""

    action_points = serializers.IntegerField()
    action_points_have = serializers.IntegerField()
    anima = serializers.IntegerField()
    anima_have = serializers.IntegerField()
    materials = CraftingQuoteMaterialSerializer(many=True)


class CraftingQuoteRiskSerializer(serializers.Serializer):
    """A single failure-risk row within a crafting quote."""

    outcome_name = serializers.CharField(allow_null=True)
    cost_consumption = serializers.CharField()
    label = serializers.CharField(allow_null=True)


class StationStatusSerializer(serializers.Serializer):
    """LAB station snapshot within a crafting quote (#1234)."""

    present = serializers.BooleanField()
    durability = serializers.IntegerField()
    max_durability = serializers.IntegerField()
    is_broken = serializers.BooleanField()
    feature_instance_id = serializers.IntegerField(allow_null=True)


class CraftingQuoteSerializer(serializers.Serializer):
    """Read-only quote: costs, affordability, max quality tier, failure risks."""

    costs = CraftingQuoteCostSerializer()
    affordable = serializers.BooleanField()
    max_quality_tier = QualityTierSerializer(allow_null=True)
    minimum_quality_tier = QualityTierSerializer(allow_null=True)
    failure_risk = CraftingQuoteRiskSerializer(many=True)
    station_status = StationStatusSerializer(allow_null=True)
    check_name = serializers.CharField(
        help_text="The recipe's check, such as Tailoring; empty when it has none."
    )


class ItemMeaningLineSerializer(serializers.Serializer):
    """One signal that makes an item matter to its holder (#4512)."""

    label = serializers.CharField(read_only=True)
    detail = serializers.CharField(read_only=True)
    points = serializers.IntegerField(read_only=True)


class ItemMeaningSerializer(serializers.Serializer):
    """What an item means to the character holding it: its signals and their sum. Shown to
    the holder before they choose to work the item into a new piece (#4512)."""

    total = serializers.IntegerField(read_only=True)
    lines = ItemMeaningLineSerializer(many=True, read_only=True)
    # What a piece worked from this item records at most (DevotionConfig.made_from_max_points).
    made_from_cap = serializers.IntegerField(read_only=True)


class KeepsakeSubjectChoiceSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    label = serializers.CharField(read_only=True)


class KeepsakeSerializer(serializers.Serializer):
    """The keepsake an item already is for its holder: what it stands for and, if shown, the
    player's own words (#4530). Nothing here says what it is worth."""

    id = serializers.IntegerField(read_only=True)
    subject_kind = serializers.CharField(read_only=True)
    subject_name = serializers.CharField(read_only=True)
    text = serializers.CharField(read_only=True)
    shown_on_examine = serializers.BooleanField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class KeepsakeStatusSerializer(serializers.Serializer):
    used = serializers.IntegerField(read_only=True)
    limit = serializers.IntegerField(read_only=True)
    wait_days = serializers.IntegerField(read_only=True)


class KeepsakeStateSerializer(serializers.Serializer):
    """The item panel's keepsake form: the keepsake the item already is (or null), whether it
    counts yet, the character's slots, what it could stand for and its trophy deeds (#4530)."""

    keepsake = KeepsakeSerializer(read_only=True, allow_null=True)
    counts_now = serializers.BooleanField(read_only=True)
    status = KeepsakeStatusSerializer(read_only=True)
    subjects = serializers.DictField(
        child=KeepsakeSubjectChoiceSerializer(many=True), read_only=True
    )
    trophy_of = serializers.ListField(child=serializers.CharField(), read_only=True)
    carried_days = serializers.IntegerField(read_only=True)


class CraftableTemplateSerializer(serializers.ModelSerializer):
    """A template a character can mint via item-creation crafting (#2240)."""

    class Meta:
        model = ItemTemplate
        fields = ["id", "name", "description"]


class EquippedItemReadSerializer(serializers.ModelSerializer):
    """Read serializer for EquippedItem (GET list/detail)."""

    body_region_display = serializers.CharField(source="get_body_region_display", read_only=True)
    equipment_layer_display = serializers.CharField(
        source="get_equipment_layer_display", read_only=True
    )

    class Meta:
        model = EquippedItem
        fields = [
            "id",
            "character",
            "item_instance",
            "body_region",
            "equipment_layer",
            "body_region_display",
            "equipment_layer_display",
        ]
        read_only_fields = fields


class ItemTemplateListSerializer(serializers.ModelSerializer):
    """List serializer for ItemTemplate (minimal fields)."""

    image_url = serializers.CharField(source="image.cloudinary_url", default=None, read_only=True)

    class Meta:
        model = ItemTemplate
        fields = [
            "id",
            "name",
            "weight",
            "size",
            "value",
            "is_container",
            "is_stackable",
            "is_consumable",
            "is_craftable",
            "image_url",
        ]
        read_only_fields = fields


class ItemAccentReadSerializer(serializers.Serializer):
    """One worked-in Accent on a piece (#2886) — the removal UI's row shape."""

    target = serializers.IntegerField(source="target_id", read_only=True)
    name = serializers.CharField(source="target.name", read_only=True)
    adjective = serializers.SerializerMethodField()
    level = serializers.IntegerField(source="level.level", read_only=True)
    adverb = serializers.CharField(source="level.name", read_only=True)

    def get_adjective(self, obj: object) -> str:
        return obj.target.styleable_adjective or obj.target.name


class SilhouetteReadSerializer(serializers.Serializer):
    """A piece's form (#2907): name + family + the prose noun the UI should use."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    wear_family = serializers.CharField(read_only=True)
    prose_noun = serializers.CharField(read_only=True)
    # Whether this cut exposes the layer beneath it (#2985) — the crafting
    # picker badges revealing cuts; the visibility walk reads it server-side.
    exposes_beneath = serializers.BooleanField(read_only=True)


class ItemInstanceReadSerializer(serializers.ModelSerializer):
    """Read serializer for ItemInstance — used by the inventory listing.

    Also backs ``VisibleItemDetailViewSet`` (looking at another character's
    worn item) — the ``can_steal`` field is only meaningful there.
    """

    template = ItemTemplateListSerializer(read_only=True)
    quality_tier = QualityTierSerializer(read_only=True)
    display_name = serializers.CharField(read_only=True)
    display_description = serializers.CharField(read_only=True)
    display_image_url = serializers.SerializerMethodField()
    is_usable = serializers.SerializerMethodField()
    contained_in = serializers.PrimaryKeyRelatedField(read_only=True)
    # #1909: the underlying ObjectDB pk — distinct from ``id`` (the
    # ItemInstance pk). Actions dispatched via the websocket action
    # dispatcher target ObjectDB instances (an input's ``object_id_keys`` read
    # ``<name>_id`` kwargs against ``ObjectDB.pk``), so the
    # frontend needs this to send e.g. ``target_id`` for drop/give/steal.
    game_object_id = serializers.IntegerField(read_only=True, allow_null=True)
    # #1909: container-only; non-containers ignore it (default "open").
    access_policy = serializers.CharField(read_only=True)
    is_currency_instrument = serializers.SerializerMethodField()
    can_steal = serializers.SerializerMethodField()
    # #2243: appraised worth (quality × base value + materials) — a pricing
    # *suggestion* for the market, never an enforced price.
    suggested_value = serializers.SerializerMethodField()
    # #2878: the examine layer — "Of divine quality, quite menacing and
    # slightly alluring. Made by X for Y. Designed by Z. Facet work by W." Null for
    # uncrafted items.
    crafted_provenance = serializers.SerializerMethodField()
    # #4512: what the commission form needs to know about the piece. The names are the
    # ones examine already shows; ``designer_is_holder`` says whether the holder may
    # rewrite the words on it.
    custom_name = serializers.CharField(read_only=True)
    custom_description = serializers.CharField(read_only=True)
    dedicated_to_name = serializers.CharField(
        source="dedicated_to_persona.name", read_only=True, allow_null=True, default=None
    )
    designer_is_holder = serializers.SerializerMethodField()
    crafter_name = serializers.SerializerMethodField()
    designer_name = serializers.SerializerMethodField()
    facet_workers = serializers.SerializerMethodField()
    # #2886: structured accent rows for the removal UI.
    accents = serializers.SerializerMethodField()
    # #2907: the piece's form (crafter-picked or template default), null = formless.
    silhouette = serializers.SerializerMethodField()
    # #5125: the substances the piece carries ("Carries fire"), public to everyone.
    carries = serializers.SerializerMethodField()
    # #6158: whether the row is a gem, and how many more gems could be set into it.
    is_gem = serializers.SerializerMethodField()
    gem_room = serializers.SerializerMethodField()

    class Meta:
        model = ItemInstance
        fields = [
            "id",
            "game_object_id",
            "template",
            "quality_tier",
            "suggested_value",
            "display_name",
            "display_description",
            "display_image_url",
            "is_usable",
            "contained_in",
            "quantity",
            "charges",
            "is_open",
            "access_policy",
            "is_currency_instrument",
            "can_steal",
            "crafted_provenance",
            "custom_name",
            "custom_description",
            "dedicated_to_name",
            "designer_is_holder",
            "crafter_name",
            "designer_name",
            "facet_workers",
            "accents",
            "silhouette",
            "carries",
            "is_gem",
            "gem_room",
        ]
        read_only_fields = fields

    def get_is_gem(self, obj: ItemInstance) -> bool:
        """Whether the item is a gem, which can be set into a piece (#6158)."""
        return obj.gem_or_none is not None

    def get_gem_room(self, obj: ItemInstance) -> int:
        """How many more gems the piece has room for (#6158)."""
        capacity = obj.template.adornment_capacity
        return max(0, capacity - len(obj.cached_adornments)) if capacity else 0

    def get_carries(self, obj: ItemInstance) -> list[str]:
        """Names of the substances the piece carries (#5125); every viewer sees them."""
        return [row.substance.name for row in obj.item_substances.all()]

    def get_designer_is_holder(self, obj: ItemInstance) -> bool:
        """Whether the holder wrote the piece's words (#4512)."""
        return (
            obj.designer_character_sheet_id is not None
            and obj.designer_character_sheet_id == obj.holder_character_sheet_id
        )

    def get_crafter_name(self, obj: ItemInstance) -> str | None:
        """The persona that signed the work, as examine names them (#4512)."""
        from world.items.services.crafted_display import credited_names  # noqa: PLC0415

        return credited_names(obj).maker

    def get_designer_name(self, obj: ItemInstance) -> str | None:
        """The persona credited as designer, as examine names them (#4512)."""
        from world.items.services.crafted_display import credited_names  # noqa: PLC0415

        return credited_names(obj).designer

    def get_facet_workers(self, obj: ItemInstance) -> list[str]:
        """Artists who did facet or style work on the piece for someone (#4512)."""
        from world.items.services.crafted_display import credited_names  # noqa: PLC0415

        return credited_names(obj).facet_workers

    def get_display_image_url(self, obj: ItemInstance) -> str | None:
        """Return the cloudinary URL for the item's display image, if any."""
        media = obj.display_image
        return media.cloudinary_url if media else None

    def get_is_usable(self, obj: ItemInstance) -> bool:
        """True iff the row offers Use: an on-use pool or a disguise kit.
        Delegates to the canonical ``ItemTemplate.is_usable`` predicate."""
        return obj.template.is_usable

    def get_suggested_value(self, obj: ItemInstance) -> int:
        """Appraised worth in coppers — a market pricing suggestion (#2243)."""
        from world.items.services.pricing import appraise  # noqa: PLC0415

        return appraise(obj)

    @extend_schema_field(serializers.ListSerializer(child=ItemAccentReadSerializer()))
    def get_accents(self, obj: ItemInstance) -> list[dict]:
        """Structured accent rows (#2886): target pk/name/adjective + level/adverb."""
        return ItemAccentReadSerializer(obj.cached_item_accents, many=True).data

    @extend_schema_field(SilhouetteReadSerializer(allow_null=True))
    def get_silhouette(self, obj: ItemInstance) -> dict | None:
        """The piece's effective form (#2907), or None for formless items."""
        silhouette = obj.effective_silhouette
        if silhouette is None:
            return None
        return SilhouetteReadSerializer(silhouette).data

    def get_crafted_provenance(self, obj: ItemInstance) -> str | None:
        """The crafted mechanical line + persona credits, or None (#2878).

        The credits show only to someone they name (#5423). The viewer is ``viewer_sheet``
        from the context, else the character carrying the piece: the inventory endpoints
        show a player only her own items.
        """
        from world.items.services.crafted_display import (  # noqa: PLC0415
            crafted_provenance_line,
        )

        viewer_sheet = self.context.get("viewer_sheet")
        if viewer_sheet is None:
            from actions.prerequisites import resolve_actor_sheet  # noqa: PLC0415

            holder = obj.game_object.db_location if obj.game_object is not None else None
            viewer_sheet = resolve_actor_sheet(holder) if holder is not None else None
        return crafted_provenance_line(obj, viewer_sheet)

    def get_is_currency_instrument(self, obj: ItemInstance) -> bool:
        """True iff ``obj`` is a minted coin (loose cache or grand coin, #1909).

        Gates the Deposit affordance client-side. A boolean, not the nested
        ``CurrencyInstrumentDetails`` — the client only needs to know whether
        to render the button, not the denomination/face-value breakdown.
        """
        return hasattr(obj, "currency_instrument")

    def get_can_steal(self, obj: ItemInstance) -> bool:
        """True iff the viewer could steal ``obj`` right now (#1909).

        Visibility = eligibility: delegates to the same ``steal_permitted``
        predicate the ``steal`` service re-checks at execution time. No
        viewer in context → False (IC reads scope to the active character) —
        this is the case for the plain inventory list/retrieve endpoints,
        where the viewer is always looking at their own items anyway.
        ``VisibleItemDetailViewSet`` passes the observer's ``CharacterSheet``
        as ``viewer_sheet`` so looking at someone else's worn item can
        surface the affordance.
        """
        from flows.service_functions.inventory import steal_permitted  # noqa: PLC0415

        viewer_sheet = self.context.get("viewer_sheet")
        if viewer_sheet is None:
            return False
        return steal_permitted(viewer_sheet, obj)


class VisibleWornItemSerializer(serializers.Serializer):
    """Slim shape for ``VisibleWornItem`` dataclass entries.

    Used by the ``visible-worn`` list endpoint — exposes only the bits
    needed to render a per-character "what they're wearing" listing
    (id + display name + region + layer). For full per-item data the
    client follows up with the visible-item-detail endpoint.
    """

    id = serializers.IntegerField(source="item_instance.id", read_only=True)
    display_name = serializers.CharField(source="item_instance.display_name", read_only=True)
    body_region = serializers.CharField(read_only=True)
    equipment_layer = serializers.CharField(read_only=True)


class VisibleMarkingSerializer(serializers.Serializer):
    """Slim shape for visible ``FormMarking`` rows (#2985).

    The sibling of ``VisibleWornItemSerializer`` — the visible-worn list
    response is a bare array, so markings ride their own endpoint rather
    than a breaking shape change there.
    """

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    kind = serializers.CharField(read_only=True)
    body_region = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)


class ItemTemplateDetailSerializer(serializers.ModelSerializer):
    """Detail serializer for ItemTemplate with slots and interactions."""

    slots = TemplateSlotSerializer(source="cached_slots", many=True, read_only=True)
    interactions = TemplateInteractionSerializer(
        source="cached_interaction_bindings", many=True, read_only=True
    )
    minimum_quality_tier = QualityTierSerializer(read_only=True)
    image_url = serializers.CharField(source="image.cloudinary_url", default=None, read_only=True)

    class Meta:
        model = ItemTemplate
        fields = [
            "id",
            "name",
            "description",
            "weight",
            "size",
            "value",
            "is_container",
            "container_capacity",
            "container_max_item_size",
            "is_stackable",
            "max_stack_size",
            "is_consumable",
            "max_charges",
            "is_craftable",
            "minimum_quality_tier",
            "supports_open_close",
            "slots",
            "interactions",
            "image_url",
        ]
        read_only_fields = fields


class OutfitSlotReadSerializer(serializers.ModelSerializer):
    """Read serializer for OutfitSlot — nests the item instance."""

    item_instance = ItemInstanceReadSerializer(read_only=True)

    class Meta:
        model = OutfitSlot
        fields = ["id", "outfit", "item_instance", "body_region", "equipment_layer"]
        read_only_fields = fields


class OutfitSlotWriteSerializer(serializers.ModelSerializer):
    """Write serializer for OutfitSlot — validates POST input for AddOutfitSlotAction.

    ``OutfitSlotViewSet.create`` calls ``.is_valid()`` on this serializer and then
    dispatches through ``AddOutfitSlotAction`` directly (which wraps the
    ``add_outfit_slot`` service) rather than calling ``.save()`` — so this
    serializer has no ``create()`` override; it's validation-only.
    """

    class Meta:
        model = OutfitSlot
        fields = ["id", "outfit", "item_instance", "body_region", "equipment_layer"]
        # DRF auto-injects a UniqueTogetherValidator from
        # UniqueConstraint(outfit, body_region, equipment_layer); suppress it
        # so add_outfit_slot can replace the existing slot at that (region,
        # layer) instead of erroring out at validation.
        validators: list = []


class OutfitThreadSerializer(serializers.Serializer):
    """A thread its owner wove into a symbol on the outfit (#6160)."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.SerializerMethodField()
    level = serializers.IntegerField(read_only=True)

    def get_name(self, obj: Thread) -> str:
        from world.magic.crossing.handlers import thread_display_name  # noqa: PLC0415

        return thread_display_name(obj)


class OutfitReadSerializer(serializers.ModelSerializer):
    """Read serializer for Outfit — nests slot rows."""

    slots = OutfitSlotReadSerializer(source="cached_outfit_slots", many=True, read_only=True)
    accent_bonus = serializers.SerializerMethodField()
    is_worn = serializers.SerializerMethodField()
    is_showcased = serializers.SerializerMethodField()
    shown_pieces = serializers.SerializerMethodField()
    shown_count = serializers.SerializerMethodField()
    last_showcased = serializers.SerializerMethodField()
    symbols = serializers.SerializerMethodField()
    threads = serializers.SerializerMethodField()

    class Meta:
        model = Outfit
        fields = [
            "id",
            "name",
            "description",
            "character_sheet",
            "wardrobe",
            "acclaim",
            "accent_bonus",
            "is_worn",
            "is_showcased",
            "shown_pieces",
            "shown_count",
            "last_showcased",
            "symbols",
            "threads",
            "slots",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_accent_bonus(self, obj: Outfit) -> int:
        """What its acclaim adds to each accent on it while it is worn (#6160)."""
        return accent_bonus_for(obj.acclaim)

    def get_is_worn(self, obj: Outfit) -> bool:
        """Whether its owner has it on now, with enough of it in sight for its acclaim to count."""
        return obj.character_sheet.character.equipped_items.outfit_in_effect() == obj

    def get_is_showcased(self, obj: Outfit) -> bool:
        """Whether its owner's entrances stake cachet on it (#2907)."""
        try:
            state = obj.character_sheet.showcase_state
        except ShowcaseState.DoesNotExist:
            return False
        return state.is_active and state.outfit_id == obj.pk

    def get_shown_pieces(self, obj: Outfit) -> list[int]:
        """The pieces it was last shown with that still exist. Half of them must stay (#6160)."""
        return sorted(pieces_last_shown(obj)[0])

    def get_shown_count(self, obj: Outfit) -> int:
        """How many pieces it was last shown with; 0 when it was never shown."""
        return len(obj.cached_shown_pieces)

    def get_last_showcased(self, obj: Outfit) -> str | None:
        """The in-game date of its last showing, or None when it was never shown."""
        shown = obj.last_shown_ic_at
        return format_ic_date(shown) if shown is not None else None

    def get_symbols(self, obj: Outfit) -> list[str]:
        """The symbols worked into its pieces, each once."""
        return [facet.name for facet in self._facets(obj)]

    @extend_schema_field(OutfitThreadSerializer(many=True))
    def get_threads(self, obj: Outfit) -> list[dict]:
        """Its owner's threads to those symbols."""
        owned = obj.character_sheet.character.threads
        threads = [owned.thread_for_facet(facet) for facet in self._facets(obj)]
        return OutfitThreadSerializer([row for row in threads if row], many=True).data

    @staticmethod
    def _facets(obj: Outfit) -> list[Facet]:
        facets = {
            row.facet_id: row.facet
            for slot in obj.cached_outfit_slots
            for row in slot.item_instance.cached_item_facets
        }
        return sorted(facets.values(), key=lambda facet: facet.name)


class OutfitWriteSerializer(serializers.ModelSerializer):
    """Write serializer for Outfit — validates POST input for SaveOutfitAction.

    ``OutfitViewSet.create`` calls ``.is_valid()`` on this serializer and then
    dispatches through ``SaveOutfitAction`` directly (which wraps the
    ``save_outfit`` service) rather than calling ``.save()`` — so this
    serializer has no ``create()``/``update()`` override; it's validation-only.
    """

    class Meta:
        model = Outfit
        fields = ["id", "name", "description", "character_sheet", "wardrobe"]
        # A saved outfit may outlive its wardrobe (#6160), but a new one is saved in one.
        extra_kwargs = {"wardrobe": {"required": True, "allow_null": False}}


class OutfitRenameSerializer(serializers.ModelSerializer):
    """Write serializer for renames/redescribes (PUT / PATCH on Outfit).

    Distinct from ``OutfitWriteSerializer`` because update only touches
    ``name`` and ``description`` — exposing ``character_sheet`` and
    ``wardrobe`` in the request schema would imply they're editable when
    they're write-once. The viewset wires this serializer via
    ``@extend_schema`` on update/partial_update so the public API contract
    matches reality.
    """

    class Meta:
        model = Outfit
        fields = ["id", "name", "description"]


class FashionPresentationSerializer(serializers.ModelSerializer):
    """Serializer for FashionPresentation create + read (#514).

    Write: validates ``event`` (required) + optional ``outfit`` PKs from the request
    body. The orchestration runs through ``PresentOutfitAction`` in
    ``FashionPresentationViewSet.create`` (ADR-0001 — telnet + web share the registered
    Action seam, #1508); this serializer only validates input and serializes the result.
    The ``presenter`` is resolved from the requesting account in the view, never supplied
    by the client.

    Read: all fields are present; read-only fields cannot be supplied. ``presenter_name``
    is the face that presented; ``presenter`` (its character) is null unless the viewer may
    link that face to it (#5403).
    """

    presenter = serializers.SerializerMethodField()
    presenter_name = serializers.SerializerMethodField()

    class Meta:
        model = FashionPresentation
        fields = [
            "id",
            "event",
            "presenter",
            "presenter_name",
            "outfit",
            "perceiving_society",
            "base_score",
            "acclaim",
            "created_at",
        ]
        read_only_fields = [
            "perceiving_society",
            "base_score",
            "acclaim",
            "created_at",
        ]

    def get_presenter_name(self, obj: FashionPresentation) -> str:
        """The presenting face's name; empty once that face has been removed."""
        face = obj.presenter_persona
        return face.name if face is not None else ""

    def get_presenter(self, obj: FashionPresentation) -> int | None:
        """The presenting character, when the viewer may link the face to it."""
        return sheet_id_for_viewer(
            self.context.get("view"), sheet_id=obj.presenter_id, face=obj.presenter_persona
        )


class FashionJudgementSerializer(serializers.Serializer):
    """Serializer for judging a fashion presentation (#514).

    Write: accepts ``presentation`` PK from the request body. The ``judge`` is
    resolved from the requesting account in the view and injected via
    ``serializer.save(judge=sheet)`` — never supplied by the client. On success
    the created ``PresentationEndorsement`` is exposed via the
    ``PresentationEndorsementSerializer`` read shape.
    """

    presentation = serializers.PrimaryKeyRelatedField(
        queryset=FashionPresentation.objects.all(),
    )

    def create(self, validated_data: dict) -> PresentationEndorsement:
        """Delegate to ``JudgePresentationAction`` (telnet + web converge on action.run())."""
        from actions.definitions.fashion import JudgePresentationAction  # noqa: PLC0415

        judge = validated_data.pop("judge")
        result = JudgePresentationAction().run(
            actor=judge.character,
            presentation_id=validated_data["presentation"].pk,
        )
        if not result.success:
            raise serializers.ValidationError({"detail": result.message})
        return result.data["endorsement"]


class PresentationEndorsementSerializer(serializers.ModelSerializer):
    """Read serializer for PresentationEndorsement rows (#514)."""

    class Meta:
        model = PresentationEndorsement
        fields = [
            "id",
            "presentation",
            "endorser_sheet",
            "endorsee_sheet",
            "persona_snapshot",
            "weight",
            "created_at",
        ]
        read_only_fields = fields

    def to_representation(self, instance: PresentationEndorsement) -> dict:
        """Each character only for a viewer who may link the face (#5403)."""
        data = super().to_representation(instance)
        view = self.context.get("view")
        data["endorsee_sheet"] = sheet_id_for_viewer(
            view, sheet_id=instance.endorsee_sheet_id, face=instance.persona_snapshot
        )
        # No face is recorded for a judge, so only the judge and staff learn who it was.
        data["endorser_sheet"] = sheet_id_for_viewer(
            view, sheet_id=instance.endorser_sheet_id, face=None
        )
        return data


class FashionNominationSerializer(serializers.ModelSerializer):
    """An outfit in a Fashion Review (#6166): its name and the face that nominated it.

    Nothing here names the character behind that face.
    """

    outfit_name = serializers.CharField(source="outfit.name", read_only=True)
    nominated_by = serializers.SerializerMethodField()

    class Meta:
        model = FashionNomination
        fields = ["id", "outfit_name", "nominated_by", "acclaim_gained"]
        read_only_fields = fields

    def get_nominated_by(self, obj: FashionNomination) -> str:
        """The nominating face's name; empty once that face has been removed."""
        return obj.persona.name if obj.persona is not None else ""


class OutfitNameSerializer(serializers.ModelSerializer):
    """An outfit by its name, for a list to pick from."""

    class Meta:
        model = Outfit
        fields = ["id", "name"]
        read_only_fields = fields


class FashionVoteSerializer(serializers.ModelSerializer):
    """The reader's own vote (#6166). No other vote is ever sent."""

    class Meta:
        model = FashionVote
        fields = ["nomination", "acclaim"]
        read_only_fields = fields


class FashionReviewSerializer(serializers.Serializer):
    """The Fashion Review page (#6166): this year's Review, the reader's part in it, and the
    list of the last one."""

    year = serializers.IntegerField(allow_null=True)
    summary = serializers.CharField(help_text="What is open, and the date of the next change.")
    nominations_open = serializers.BooleanField()
    voting_open = serializers.BooleanField()
    fee = serializers.IntegerField(help_text="What a nomination or a vote costs, in gold.")
    is_here = serializers.BooleanField(help_text="The character is at the Whisper House.")
    nominations = FashionNominationSerializer(many=True)
    outfits_to_nominate = OutfitNameSerializer(many=True)
    own_vote = FashionVoteSerializer(allow_null=True)
    last_year = serializers.IntegerField(allow_null=True)
    acclaimed = FashionNominationSerializer(many=True)
