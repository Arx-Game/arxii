"""
Serializers for the distinctions system API.

This module provides serializers for both lookup tables (read-only)
and character-specific distinction data.
"""

from rest_framework import serializers

from world.distinctions.models import (
    CharacterDistinction,
    CharacterDistinctionOther,
    Distinction,
    DistinctionCategory,
    DistinctionEffect,
    DistinctionTag,
)
from world.mechanics.constants import PERCENT_CATEGORY_NAMES, STAT_CATEGORY_NAME
from world.mechanics.levers import lever_line, lever_reading, target_words
from world.mechanics.types import LeverReading

# =============================================================================
# Lookup Table Serializers (Read-Only)
# =============================================================================


class DistinctionCategorySerializer(serializers.ModelSerializer):
    """Serializer for DistinctionCategory lookup records."""

    class Meta:
        model = DistinctionCategory
        fields = ["id", "name", "slug", "description", "display_order"]
        read_only_fields = fields


class DistinctionTagSerializer(serializers.ModelSerializer):
    """Serializer for DistinctionTag lookup records."""

    class Meta:
        model = DistinctionTag
        fields = ["id", "name", "slug"]
        read_only_fields = fields


class DistinctionEffectSerializer(serializers.ModelSerializer):
    """Serializer for DistinctionEffect records."""

    target_name = serializers.CharField(source="target.name", read_only=True)
    category = serializers.CharField(source="target.category.name", read_only=True)

    class Meta:
        model = DistinctionEffect
        fields = [
            "id",
            "target",
            "target_name",
            "category",
            "value_per_rank",
            "scaling_values",
            "description",
        ]
        read_only_fields = fields


# =============================================================================
# Distinction Serializers
# =============================================================================


def _lever_effect_text(effect: DistinctionEffect, reading: LeverReading) -> str:
    """A lever or botch immunity effect's line, in ``lever_reading``'s words and unit (#5337)."""
    values = effect.scaling_values or [effect.value_per_rank]
    return lever_line(reading, [int(value) for value in values])


def _generate_effect_text(effect: DistinctionEffect) -> str:
    """Generate display text for a distinction effect.

    Rules:
    - Stat category: divides value by 10 for display.
    - Percentage categories: appends '%' after the value.
    - Scaling values: shows slash-separated values per rank.
    - Sized check effects (#4638): the size, not the flat number, because the check
      values the effect at its holder's level and the flat number is never added.
    - Lever and botch immunity targets (#5337): the words and unit ``lever_reading`` gives,
      because the code finds those targets by a code name a player should never read.
    """
    category_name = effect.target.category.name
    reading = lever_reading(effect.target)
    if reading is not None and (effect.scaling_values or effect.value_per_rank is not None):
        return _lever_effect_text(effect, reading)
    target_name = target_words(effect.target, effect.target.name)

    if effect.modifier_size is not None and effect.target.target_check_type_id is not None:
        sign = "+" if effect.get_value_at_rank(1) >= 0 else "-"
        return f"{sign}{effect.get_modifier_size_display()} {target_name}"

    scale = 10 if category_name == STAT_CATEGORY_NAME else 1
    suffix = "%" if category_name in PERCENT_CATEGORY_NAMES else ""
    return f"{_signed_values(effect, scale)}{suffix} {target_name}"


def _signed_values(effect: DistinctionEffect, scale: int) -> str:
    """The effect's number, or its per-rank numbers joined by "/", with a "+" when positive."""
    if effect.scaling_values:
        values = "/".join(str(int(value) // scale) for value in effect.scaling_values)
        return f"+{values}" if effect.scaling_values[0] >= 0 else values
    value = (effect.value_per_rank or 0) // scale
    return f"+{value}" if value >= 0 else str(value)


class DistinctionListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for Distinction list views."""

    category_slug = serializers.CharField(
        source="category.slug",
        read_only=True,
    )
    tags = DistinctionTagSerializer(source="cached_tags", many=True, read_only=True)
    effects_summary = serializers.SerializerMethodField()
    is_locked = serializers.SerializerMethodField()
    lock_reason = serializers.SerializerMethodField()
    codex_entry_ids = serializers.SerializerMethodField()

    class Meta:
        model = Distinction
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "category_slug",
            "cost_per_rank",
            "max_rank",
            "is_variant_parent",
            "allow_other",
            "tags",
            "effects_summary",
            "is_locked",
            "lock_reason",
            "codex_entry_ids",
        ]
        read_only_fields = fields

    def get_effects_summary(self, obj: Distinction) -> list[dict]:
        """Return a list of effect summaries for this distinction.

        Each effect includes its description (or auto-generated text).
        """
        result = []
        for effect in obj.cached_effects:
            if effect.description:
                text = effect.description
            else:
                text = _generate_effect_text(effect)

            result.append({"text": text})
        # An inheritance (#4062) is the one non-modifier effect a player must see
        # priced: what the character starts with. ``starting_grant`` is the
        # ``currency.DistinctionStartingGrant`` sidecar's reverse one-to-one,
        # select_related by the list viewset so this is no extra query per row.
        grant = obj.starting_grant_or_none
        if grant is not None:
            from world.currency.constants import format_coppers  # noqa: PLC0415

            result.append({"text": f"Starts with {format_coppers(grant.coppers)}"})
        # A keepsake (#4398) is the other: what the character carries from the start.
        result.extend(
            {"text": f"Comes with {item_grant.item_template.name}"}
            for item_grant in obj.cached_item_grants
        )
        result.extend(self._finalization_effects_summary(obj))
        return result

    @staticmethod
    def _finalization_effects_summary(obj: Distinction) -> list[dict]:
        """Describe grants applied when character creation is finalized."""
        result = []
        # The finalize-time grants of #4852 (slice 6 of #4813), each a reverse one-to-one
        # the list viewset select_relates, so no extra query per row.
        prestige = obj.prestige_grant_or_none
        if prestige is not None:
            result.append({"text": f"Starts with {prestige.amount:+d} prestige"})
        membership = obj.organization_grant_or_none
        if membership is not None:
            where = (
                membership.organization.name
                if membership.organization_id
                else "an organization of your realm, your pick at Final Touches"
            )
            result.append({"text": f"Opens a membership in {where}"})
        path_aspect = obj.path_aspect_grant_or_none
        if path_aspect is not None:
            result.append({"text": f"{path_aspect.value:+d} to your Path's stronger Aspect"})
        # And the second face and the organization tie (#4856).
        persona = obj.persona_grant_or_none
        if persona is not None:
            door = "Opens the Officially dead door" if persona.worn else "Opens a second face"
            result.append({"text": door})
        tie = obj.organization_tie_or_none
        if tie is not None:
            kind = "an organization"
            if tie.org_type_id:
                kind = f"a {tie.org_type.name.replace('_', ' ')}"
            result.append({"text": f"Opens a tie with {kind} of your realm"})
        return result

    def get_codex_entry_ids(self, obj: Distinction) -> list[int]:
        """Get codex entry IDs granted by this distinction."""
        return [grant.entry_id for grant in obj.cached_codex_grants]

    def get_is_locked(self, obj: Distinction) -> bool:
        """Check if this distinction is locked due to mutual exclusion with draft."""
        draft = self.context.get("draft")
        if not draft:
            return False

        # Read from JSON data, not a related manager
        draft_distinctions = draft.draft_data.get("distinctions", [])
        draft_distinction_ids = {d.get("distinction_id") for d in draft_distinctions}

        # Use prefetched to_attr list (set by viewset's Prefetch)
        excluded_ids = {exc.id for exc in obj.prefetched_exclusive}

        # Check if any of the character's distinctions are in the excluded set
        return bool(draft_distinction_ids & excluded_ids)

    def get_lock_reason(self, obj: Distinction) -> str | None:
        """Return the reason this distinction is locked, if any."""
        draft = self.context.get("draft")
        if not draft:
            return None

        # Read from JSON data, not a related manager
        draft_distinctions = draft.draft_data.get("distinctions", [])
        draft_distinction_ids = {d.get("distinction_id") for d in draft_distinctions}

        # Uses prefetched to_attr list from viewset
        for exc in obj.prefetched_exclusive:
            if exc.id in draft_distinction_ids:
                return f"Unavailable because mutually exclusive with {exc.name}"

        return None


class DistinctionDetailSerializer(serializers.ModelSerializer):
    """Full serializer for Distinction detail views."""

    category = DistinctionCategorySerializer(read_only=True)
    tags = DistinctionTagSerializer(source="cached_tags", many=True, read_only=True)
    effects = DistinctionEffectSerializer(source="cached_effects", many=True, read_only=True)
    variants = serializers.SerializerMethodField()
    codex_entry_ids = serializers.SerializerMethodField()

    class Meta:
        model = Distinction
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "category",
            "cost_per_rank",
            "max_rank",
            "is_variant_parent",
            "allow_other",
            "tags",
            "effects",
            "variants",
            "codex_entry_ids",
        ]
        read_only_fields = fields

    def get_codex_entry_ids(self, obj: Distinction) -> list[int]:
        """Get codex entry IDs granted by this distinction."""
        return [grant.entry_id for grant in obj.cached_codex_grants]

    def get_variants(self, obj: Distinction) -> list[dict] | None:
        """Return child variants if this is a variant parent."""
        if not obj.cached_variants:
            return None

        return DistinctionListSerializer(
            obj.cached_variants,
            many=True,
            context=self.context,
        ).data


# =============================================================================
# Character Distinction Serializers
# =============================================================================


class CharacterDistinctionSerializer(serializers.ModelSerializer):
    """Serializer for CharacterDistinction records."""

    distinction = DistinctionListSerializer(read_only=True)
    distinction_id = serializers.PrimaryKeyRelatedField(
        queryset=Distinction.objects.filter(is_active=True),
        source="distinction",
        write_only=True,
    )
    total_cost = serializers.SerializerMethodField()
    is_automatic = serializers.SerializerMethodField()

    class Meta:
        model = CharacterDistinction
        fields = [
            "id",
            "distinction",
            "distinction_id",
            "rank",
            "notes",
            "origin",
            "is_temporary",
            "total_cost",
            "is_automatic",
        ]
        read_only_fields = ["id", "origin", "is_temporary"]

    def get_total_cost(self, obj: CharacterDistinction) -> int:
        """Calculate total cost for this character's distinction at their rank."""
        return obj.calculate_total_cost()

    def get_is_automatic(self, obj: CharacterDistinction) -> bool:
        """Check if this distinction was automatically granted."""
        return obj.distinction.is_automatic


class CharacterDistinctionOtherSerializer(serializers.ModelSerializer):
    """Serializer for CharacterDistinctionOther (freeform 'Other') records."""

    parent_distinction_name = serializers.CharField(
        source="parent_distinction.name",
        read_only=True,
    )

    class Meta:
        model = CharacterDistinctionOther
        fields = [
            "id",
            "parent_distinction",
            "parent_distinction_name",
            "freeform_text",
            "status",
            "staff_mapped_distinction",
        ]
        read_only_fields = ["id", "status", "staff_mapped_distinction"]


# ---------------------------------------------------------------------------
# DraftDistinctionViewSet schema descriptors
#
# The draft-distinction endpoints read/write the `draft_data` JSON blob
# directly (via build_distinction_entry / ad-hoc dict validation), so there
# are no model serializers. These describe the existing wire contract for
# drf-spectacular ONLY — they are not wired into request validation, so they
# introduce no behavior change. Field shape mirrors
# world.distinctions.types.DraftDistinctionEntry.
# ---------------------------------------------------------------------------


class DraftDistinctionEntrySerializer(serializers.Serializer):
    """Read shape of one distinction entry stored in draft_data.

    ``offer_ids``/``sources``/``arrivals`` (#3675) name an entry's contributing
    ``DistinctionOffer`` rows, their display labels, and how each arrived
    (choice/bundled/carried) -- ``world.distinctions.types.DraftDistinctionEntry``
    carries them on every offer-tracked entry. A legacy entry saved before the offers
    system landed (0106) has no ``offer_ids`` key at all (see
    ``offers._drop_vanished_sources``); the three lists default to empty so every entry
    the API returns carries them, and the leaf never meets a missing list (#5102: the
    Lineage step crashed on ``offer_ids is not iterable`` for such a draft). ``offer_ids``
    has no declared item type because it mixes ``int`` (a real ``DistinctionOffer``
    row) and ``str`` (a tradition-state-carried drawback's synthetic
    ``"state:<TraditionState>"`` key).
    """

    distinction_id = serializers.IntegerField()
    distinction_name = serializers.CharField()
    distinction_slug = serializers.CharField()
    category_slug = serializers.CharField()
    rank = serializers.IntegerField()
    # The most ranks the card can take (#5203), read from the card; never stored.
    max_rank = serializers.IntegerField(read_only=True)
    cost = serializers.IntegerField()
    notes = serializers.CharField(allow_blank=True)
    offer_ids = serializers.ListField(default=list)
    sources = serializers.ListField(child=serializers.CharField(), default=list)
    arrivals = serializers.ListField(child=serializers.CharField(), default=list)


class DraftDistinctionCreateSerializer(serializers.Serializer):
    """Request body for adding a distinction to a draft (create).

    ``offer_id`` (#3675) names the ``DistinctionOffer`` the pick came from, every
    add must resolve to an offer the draft earned.
    """

    distinction_id = serializers.IntegerField()
    offer_id = serializers.IntegerField()
    rank = serializers.IntegerField(required=False, default=1)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class DraftDistinctionSwapSerializer(serializers.Serializer):
    """Request body for swapping mutually-exclusive distinctions.

    ``offer_id`` (#3675) names the ``DistinctionOffer`` the added distinction
    came from, the same offer rule ``create`` enforces.
    """

    remove_id = serializers.IntegerField()
    add_id = serializers.IntegerField()
    offer_id = serializers.IntegerField()
    rank = serializers.IntegerField(required=False, default=1)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class DraftDistinctionSyncItemSerializer(serializers.Serializer):
    """One ``{id, rank, offer_id}`` entry in the sync request list.

    ``offer_id`` (#3675) names the ``DistinctionOffer`` this CHOICE pick came
    from; required, since carried/bundled entries are re-applied by
    ``reconcile_offer_picks`` rather than sent by the client.
    """

    id = serializers.IntegerField()
    rank = serializers.IntegerField(required=False, default=1)
    offer_id = serializers.IntegerField()


class DraftDistinctionSyncSerializer(serializers.Serializer):
    """Request body for replacing the full distinction list (sync)."""

    distinctions = DraftDistinctionSyncItemSerializer(many=True)
