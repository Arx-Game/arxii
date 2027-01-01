"""DRF serializers for covenants API."""

from typing import Any

from django.core.exceptions import ObjectDoesNotExist
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from world.covenants.constants import CovenantType
from world.covenants.exceptions import CovenantEngagementPrerequisiteNotMetError
from world.covenants.handlers import engage_refusal
from world.covenants.models import (
    CharacterCovenantRole,
    CombatStyle,
    Covenant,
    CovenantLevelThreshold,
    CovenantRank,
    CovenantRite,
    CovenantRole,
    CovenantRoleTechniqueSpecialty,
)
from world.covenants.permissions import acting_memberships
from world.covenants.services import resolve_effective_role
from world.covenants.style_profile import GearKindLabel, VowLabel, armor_kinds, weapon_kinds
from world.relationships.faces import presented_face
from world.scenes.persona_display import sheet_id_for_viewer


def member_sheet_id(view: Any, membership: CharacterCovenantRole) -> int | None:
    """The member's sheet number, for a viewer who may link the sworn face to it (#5403).

    ``view`` is the DRF view the request came through, or None when there is none.
    """
    return sheet_id_for_viewer(
        view, sheet_id=membership.character_sheet_id, face=membership.sworn_as
    )


def member_display_name(view: Any, membership: CharacterCovenantRole) -> str:
    """The member as the covenant knows them, or a placeholder if they blocked the viewer.

    The name is the face the vow was sworn under (``sworn_as``, #4208), never the
    character behind it: a covenant mate addresses an alt as the alt. When the viewer
    is blocked by this member's player, returns "a member has blocked you" (#2086),
    never the member's name or identity.
    """
    from world.scenes.block_services import member_blocked_viewer  # noqa: PLC0415

    if view is None or not view.request.user.is_authenticated:
        return membership.sworn_as.name
    try:
        if member_blocked_viewer(
            viewer_account=view.request.user, member_sheet=membership.character_sheet
        ):
            return "a member has blocked you"
    except ObjectDoesNotExist:
        pass  # No roster entry on this sheet — show the normal name.
    return membership.sworn_as.name


def reads_the_vow_now(view: Any, membership: CharacterCovenantRole) -> bool:
    """Whether this viewer may read what the vow is doing now (#5403).

    An engaged vow follows where the member's body is. It is read while the member shows the
    sworn face, and otherwise only by a viewer who may link both faces to the character.
    """
    worn = presented_face(membership.character_sheet)
    if worn is not None and worn.pk == membership.sworn_as_id:
        return True
    if member_sheet_id(view, membership) is None:
        return False
    return sheet_id_for_viewer(view, sheet_id=membership.character_sheet_id, face=worn) is not None


class CovenantRoleTechniqueSpecialtySerializer(serializers.ModelSerializer):
    """Read-only nested serializer for a role's per-vow technique specialty rows (#2443)."""

    function_display = serializers.CharField(source="get_function_display", read_only=True)

    class Meta:
        model = CovenantRoleTechniqueSpecialty
        fields = ["function", "function_display", "multiplier_tenths"]
        read_only_fields = fields


class CovenantRoleSerializer(serializers.ModelSerializer):
    """Read-only serializer for CovenantRole lookup data."""

    covenant_type_display = serializers.CharField(
        source="get_covenant_type_display", read_only=True
    )
    technique_specialties = serializers.SerializerMethodField()

    class Meta:
        model = CovenantRole
        fields = [
            "id",
            "name",
            "slug",
            "covenant_type",
            "covenant_type_display",
            "sword_weight",
            "shield_weight",
            "crown_weight",
            "speed_rank",
            "description",
            "parent_role",
            "technique_specialties",
        ]
        read_only_fields = fields

    @extend_schema_field(CovenantRoleTechniqueSpecialtySerializer(many=True))
    def get_technique_specialties(self, obj: CovenantRole) -> list[dict]:
        """Return the role's technique specialty rows.

        Reads ``specialties_by_role`` from the context when the view supplies it (#6214), then
        the ``cached_technique_specialties`` prefetch attribute (populated via
        ``Prefetch(..., to_attr="cached_technique_specialties")``, #2443) when the
        caller's queryset opted in; falls back to a live query for a caller that did
        neither.
        """
        by_role = self.context.get("specialties_by_role")
        if by_role is not None:
            return CovenantRoleTechniqueSpecialtySerializer(by_role.get(obj.pk, []), many=True).data
        rows = (
            obj.cached_technique_specialties
            if hasattr(obj, "cached_technique_specialties")
            else obj.technique_specialties.all()
        )
        return CovenantRoleTechniqueSpecialtySerializer(rows, many=True).data


class CovenantRankSerializer(serializers.ModelSerializer):
    """Serializer for CovenantRank (the per-covenant authority ladder).

    Read: exposes all rank fields.
    Write: validates tier uniqueness per covenant and capability flags.
    """

    class Meta:
        model = CovenantRank
        fields = [
            "id",
            "covenant",
            "name",
            "tier",
            "description",
            "can_invite",
            "can_kick",
            "can_manage_ranks",
            "can_lead_rituals",
            "can_request_gm",
        ]
        read_only_fields = ["id"]
        # Without this, DRF refuses a taken name or tier first, with its own "must make a
        # unique set" line, and the sentences of ``validate`` never reach the page (#5794).
        validators: list = []

    def validate(self, attrs: dict) -> dict:
        inst: CovenantRank | None = self.instance  # type: ignore[assignment]
        covenant = attrs.get("covenant", inst.covenant if inst is not None else None)
        tier = attrs.get("tier", inst.tier if inst is not None else None)
        name = attrs.get("name", inst.name if inst is not None else None)

        if covenant is not None and tier is not None:
            qs = CovenantRank.objects.filter(covenant=covenant, tier=tier)
            if self.instance is not None:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {"tier": "A rank with this tier already exists for this covenant."}
                )

        if covenant is not None and name is not None:
            qs = CovenantRank.objects.filter(covenant=covenant, name=name)
            if self.instance is not None:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {"name": "A rank with this name already exists for this covenant."}
                )

        return attrs


class CovenantRankNestedSerializer(serializers.ModelSerializer):
    """Minimal nested representation of a CovenantRank (id, name, tier) for embedding
    inside CharacterCovenantRoleSerializer."""

    class Meta:
        model = CovenantRank
        fields = ["id", "name", "tier"]
        read_only_fields = fields


class ViewerCapabilitiesSerializer(serializers.Serializer):
    """Inline serializer for the viewer's capabilities in a covenant."""

    can_invite = serializers.BooleanField()
    can_kick = serializers.BooleanField()
    can_manage_ranks = serializers.BooleanField()
    can_request_gm = serializers.BooleanField()


def _resolve_viewer_membership(
    context: dict[str, Any], covenant_id: int
) -> CharacterCovenantRole | None:
    """The acting character's active membership in ``covenant_id``, or None.

    "Acting" is the character the request acts as (``acting_memberships``, #5593); a
    second character on the account in the same covenant is not read (#5288).

    Shared by ``CharacterCovenantRoleSerializer.get_viewer_capabilities`` and
    ``CovenantSerializer.get_treasury_balance`` (#2992). A serializer built with no
    view (a no-request site) has no viewer.
    """
    view = context.get("view")
    return None if view is None else acting_memberships(view).get(covenant_id)


class CharacterCovenantRoleSerializer(serializers.ModelSerializer):
    """Read-only serializer for a character's covenant role assignment.

    Exposes the member's rank (nested id/name/tier) and a viewer_capabilities
    block showing the requesting user's own active membership capabilities in
    the same covenant (or all-False if the viewer has no active membership).

    ``covenant_role`` is the RESOLVED effective role (the resonance sub-role when
    the character's COVENANT_ROLE thread has crossed the sub-role's unlock threshold;
    the stored parent role otherwise). ``anchor_role`` is always the stored parent
    (anchor) role, providing context for what sub-roles are possible.
    """

    character_sheet = serializers.SerializerMethodField()
    engaged = serializers.SerializerMethodField()
    covenant_role = serializers.SerializerMethodField()
    anchor_role = CovenantRoleSerializer(source="covenant_role", read_only=True)
    rank = CovenantRankNestedSerializer(read_only=True)
    is_active = serializers.SerializerMethodField()
    can_engage = serializers.SerializerMethodField()
    engage_blocked_reason = serializers.SerializerMethodField()
    viewer_capabilities = serializers.SerializerMethodField()
    display_name = serializers.SerializerMethodField()

    class Meta:
        model = CharacterCovenantRole
        fields = [
            "id",
            "character_sheet",
            "covenant",
            "covenant_role",
            "anchor_role",
            "rank",
            "standing",
            "engaged",
            "joined_at",
            "left_at",
            "is_active",
            "can_engage",
            "engage_blocked_reason",
            "viewer_capabilities",
            "display_name",
        ]
        read_only_fields = fields

    @extend_schema_field(CovenantRoleSerializer)
    def get_covenant_role(self, obj: CharacterCovenantRole) -> dict:
        """Return the RESOLVED effective role serialized as CovenantRoleSerializer.

        Falls back to the stored parent role when the membership's character
        typeclass is unavailable (e.g. unpuppeted / no ObjectDB row yet).
        """
        character = obj.character_sheet.character
        if character is None:
            effective_role = obj.covenant_role
        else:
            effective_role = resolve_effective_role(character=character, role=obj.covenant_role)
        return CovenantRoleSerializer(effective_role).data

    def get_is_active(self, obj: CharacterCovenantRole) -> bool:
        return obj.left_at is None

    def get_character_sheet(self, obj: CharacterCovenantRole) -> int | None:
        return member_sheet_id(self.context.get("view"), obj)

    def get_engaged(self, obj: CharacterCovenantRole) -> bool:
        return obj.engaged and reads_the_vow_now(self.context.get("view"), obj)

    def get_can_engage(self, obj: CharacterCovenantRole) -> bool:
        return self.get_engage_blocked_reason(obj) is None

    def get_engage_blocked_reason(self, obj: CharacterCovenantRole) -> str | None:
        if obj.covenant.covenant_type == CovenantType.BATTLE or reads_the_vow_now(
            self.context.get("view"), obj
        ):
            return engage_refusal(obj)
        # What the covenant alone says, the same as for a member who is elsewhere.
        return CovenantEngagementPrerequisiteNotMetError.message_for(obj.covenant)

    @extend_schema_field(ViewerCapabilitiesSerializer)
    def get_viewer_capabilities(self, obj: CharacterCovenantRole) -> dict:
        """Return can_invite/can_kick/can_manage_ranks for the character the request acts
        as (the selected character) in the same covenant, or all-False when not a member.

        The viewer's membership comes from the acting character's cached role handler
        (``acting_memberships``), so a list response of N memberships costs no extra
        queries here regardless of how many covenants it spans.
        """
        viewer_membership = _resolve_viewer_membership(self.context, obj.covenant_id)
        if viewer_membership is None:
            return {
                "can_invite": False,
                "can_kick": False,
                "can_manage_ranks": False,
                "can_request_gm": False,
            }
        return {
            "can_invite": viewer_membership.rank.can_invite,
            "can_kick": viewer_membership.rank.can_kick,
            "can_manage_ranks": viewer_membership.rank.can_manage_ranks,
            "can_request_gm": viewer_membership.rank.can_request_gm,
        }

    def get_display_name(self, obj: CharacterCovenantRole) -> str:
        """The member as the covenant knows them (``member_display_name``)."""
        return member_display_name(self.context.get("view"), obj)


class CovenantSerializer(serializers.ModelSerializer):
    """Read-only serializer for Covenant identity, type, level, and lifecycle state."""

    covenant_type_display = serializers.CharField(
        source="get_covenant_type_display", read_only=True
    )
    battle_binding_display = serializers.CharField(
        source="get_battle_binding_display", read_only=True
    )
    member_count = serializers.SerializerMethodField()
    is_active = serializers.SerializerMethodField()
    legend_total = serializers.SerializerMethodField()
    storylines = serializers.PrimaryKeyRelatedField(many=True, read_only=True)
    treasury_balance = serializers.SerializerMethodField(
        help_text="Coppers in the covenant treasury; null unless the viewer is an active member."
    )

    class Meta:
        model = Covenant
        fields = [
            "id",
            "name",
            "covenant_type",
            "covenant_type_display",
            "level",
            "sworn_objective",
            "formed_at",
            "dissolved_at",
            "is_active",
            "is_dormant",
            "battle_binding",
            "battle_binding_display",
            "member_count",
            "legend_total",
            "storylines",
            "treasury_balance",
        ]
        read_only_fields = fields

    def get_member_count(self, obj: Covenant) -> int:
        # Prefer the page aggregate the viewset precomputed (2026-07 audit);
        # fall back to a direct count for callers outside CovenantViewSet.list.
        aggregate = self.context.get("covenant_aggregates", {}).get(obj.pk)
        if aggregate is not None:
            return aggregate["member_count"]
        return obj.memberships.filter(left_at__isnull=True).count()

    def get_is_active(self, obj: Covenant) -> bool:
        return obj.dissolved_at is None

    def get_legend_total(self, obj: Covenant) -> int:
        aggregate = self.context.get("covenant_aggregates", {}).get(obj.pk)
        if aggregate is not None:
            return aggregate["legend_total"]
        from world.societies.services import get_covenant_legend_total  # noqa: PLC0415

        return get_covenant_legend_total(obj)

    def get_treasury_balance(self, obj: Covenant) -> int | None:
        """Covenant treasury balance for an active member viewer, else None (#2992).

        Non-members never see the treasury balance — the field is entirely absent
        from their perspective (serialized as null).

        Prefers the page-level ``covenant_treasury_balances`` map the viewset
        precomputes in one bulk query for list responses (2026-08 review fix —
        mirrors the ``covenant_aggregates`` pattern); a covenant absent from that
        map has no treasury row yet and reads as 0, never lazily created here.
        Falls back to the per-object ``covenant_treasury()`` (get_or_create) path
        for callers outside ``CovenantViewSet.list`` (e.g. the detail view), where
        lazy-creating the row for a single fetch is legitimate.
        """
        viewer_membership = _resolve_viewer_membership(self.context, obj.pk)
        if viewer_membership is None:
            return None
        balances = self.context.get("covenant_treasury_balances")
        if balances is not None:
            return balances.get(obj.pk, 0)
        from world.covenants.treasury import covenant_treasury  # noqa: PLC0415

        return covenant_treasury(obj).balance


class CovenantLevelThresholdSerializer(serializers.ModelSerializer):
    """Read-only serializer for CovenantLevelThreshold lookup rows."""

    class Meta:
        model = CovenantLevelThreshold
        fields = ("level", "required_legend")


class CovenantRiteSerializer(serializers.ModelSerializer):
    """Read-only serializer for CovenantRite authored definitions."""

    covenant_type_display = serializers.CharField(
        source="get_covenant_type_display", read_only=True
    )

    class Meta:
        model = CovenantRite
        fields = [
            "id",
            "ritual",
            "covenant_type",
            "covenant_type_display",
            "min_covenant_level",
            "min_members_present",
            "granted_condition",
            "base_severity",
            "severity_per_extra_participant",
            "max_severity",
            "duration_rounds",
        ]
        read_only_fields = fields


class CovenantRolePassivePowerSerializer(serializers.Serializer):
    """Read-only shape for one active membership's current passive role power.

    A member's passive power is the tier-0 CAPABILITY_GRANT ThreadPullEffect for
    the resonance their COVENANT_ROLE thread channels. Members without a woven
    role-thread (or whose thread level is below the effect's min_thread_level)
    have null capability fields; resonance_name may still be populated when a
    thread exists.
    """

    membership_id = serializers.IntegerField(read_only=True)
    character_sheet = serializers.IntegerField(read_only=True, allow_null=True)
    display_name = serializers.CharField(read_only=True)
    covenant_role_id = serializers.IntegerField(read_only=True)
    covenant_role_name = serializers.CharField(read_only=True)
    resonance_name = serializers.CharField(read_only=True, allow_null=True)
    capability_name = serializers.CharField(read_only=True, allow_null=True)
    narrative_snippet = serializers.CharField(read_only=True, allow_null=True)
    engaged = serializers.BooleanField(read_only=True)


class SphinxDemandSerializer(serializers.Serializer):
    """Read-only shape for one ``SphinxDemand`` row (#2640).

    ``function`` doubles as the demand's display label — see
    ``world.covenants.sphinx.SphinxDemand`` for the specialty-vs-situation
    distinction.
    """

    function = serializers.CharField(read_only=True)
    source = serializers.CharField(read_only=True)
    covered = serializers.BooleanField(read_only=True)
    qualifying_technique_names = serializers.ListField(
        child=serializers.CharField(), read_only=True
    )


class SphinxShoppingItemSerializer(serializers.Serializer):
    """Read-only shape for one ``SphinxShoppingItem`` row (#2640)."""

    technique_name = serializers.CharField(read_only=True)
    gift_name = serializers.CharField(read_only=True)
    function = serializers.CharField(read_only=True)


class SphinxStyleLineSerializer(serializers.Serializer):
    """Read-only shape for the Sphinx's style line (#4921)."""

    style_name = serializers.CharField(read_only=True)
    suits = serializers.BooleanField(read_only=True)


class SphinxVerdictSerializer(serializers.Serializer):
    """Read-only shape for the Sphinx of Black Quartz's full verdict (#2640).

    ``style`` is null for a character with no combat style (#4921).
    """

    tier = serializers.CharField(read_only=True)
    role_name = serializers.CharField(read_only=True)
    demands = SphinxDemandSerializer(many=True, read_only=True)
    shopping_list = SphinxShoppingItemSerializer(many=True, read_only=True)
    style = SphinxStyleLineSerializer(read_only=True, allow_null=True)


# ---------------------------------------------------------------------------
# Action input serializers — used for @extend_schema request bodies only.
# These are explicit lightweight serializers so drf-spectacular generates
# accurate OpenAPI request bodies for the three @action endpoints that
# would otherwise inherit the parent ViewSet's CovenantRankSerializer.
# ---------------------------------------------------------------------------


class AssignMemberRequestSerializer(serializers.Serializer):
    """Request body for POST /api/covenants/ranks/{pk}/assign-member/."""

    membership = serializers.IntegerField(
        help_text="PK of the CharacterCovenantRole to assign to this rank.",
    )


class TransferTopRequestSerializer(serializers.Serializer):
    """Request body for POST /api/covenants/ranks/{pk}/transfer-top/."""

    new_top_membership = serializers.IntegerField(
        help_text="PK of the CharacterCovenantRole that will receive the top rank.",
    )


class ReorderRanksRequestSerializer(serializers.Serializer):
    """Request body for POST /api/covenants/ranks/reorder/."""

    covenant = serializers.IntegerField(
        help_text="PK of the Covenant whose rank ladder is being reordered.",
    )
    ordered_rank_ids = serializers.ListField(
        child=serializers.IntegerField(),
        help_text=(
            "All rank PKs for this covenant in desired order (index 0 = top authority / tier 1)."
        ),
    )


class StyleGearKindSerializer(serializers.Serializer):
    """One weapon or armor kind a style fights with, by its ``GearArchetype`` label."""

    value = serializers.CharField(read_only=True)
    label = serializers.CharField(read_only=True)


class StyleVowSerializer(serializers.Serializer):
    """One vow a style works with. ``/api/covenants/roles/`` holds what the vow does."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)


class CombatStyleSerializer(serializers.ModelSerializer):
    """A fighting style as a player choosing one reads it (#4921, #6214).

    How it attacks (its weapon kinds and hit stat), how it defends (defense style, armor
    kinds and armor share) and the vows it works with. The view passes each style's gear
    kinds as ``gear_by_style`` and its vows as ``vows_by_style`` in context, one query
    each for the list.
    """

    defense_style_display = serializers.CharField(
        source="get_defense_style_display", read_only=True
    )
    hit_stat_name = serializers.SerializerMethodField()
    weapon_kinds = serializers.SerializerMethodField()
    armor_kinds = serializers.SerializerMethodField()
    vows = serializers.SerializerMethodField()

    class Meta:
        model = CombatStyle
        fields = [
            "id",
            "name",
            "description",
            "defense_style",
            "defense_style_display",
            "armor_share_tenths",
            "hit_stat_name",
            "weapon_kinds",
            "armor_kinds",
            "vows",
        ]
        read_only_fields = fields

    def get_hit_stat_name(self, obj: CombatStyle) -> str | None:
        return obj.hit_stat.name if obj.hit_stat is not None else None

    def _held(self, obj: CombatStyle) -> list[str]:
        return self.context.get("gear_by_style", {}).get(obj.pk, [])

    @extend_schema_field(StyleGearKindSerializer(many=True))
    def get_weapon_kinds(self, obj: CombatStyle) -> list[GearKindLabel]:
        return weapon_kinds(self._held(obj))

    @extend_schema_field(StyleGearKindSerializer(many=True))
    def get_armor_kinds(self, obj: CombatStyle) -> list[GearKindLabel]:
        return armor_kinds(self._held(obj))

    @extend_schema_field(StyleVowSerializer(many=True))
    def get_vows(self, obj: CombatStyle) -> list[VowLabel]:
        return self.context.get("vows_by_style", {}).get(obj.pk, [])
