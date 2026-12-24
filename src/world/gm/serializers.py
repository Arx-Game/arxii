"""Serializers for the GM system."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

if TYPE_CHECKING:
    from web.api.mixins import ActingPersonaMixin
    from world.projects.models import Project

from world.areas.serializers import WorldBuilderAreaManagerSerializer, WorldBuilderRoomSerializer
from world.gm.constants import (
    GMApplicationStatus,
    GMLevel,
    GMPromptGroup,
    GMPromptKind,
    GMTableViewerRole,
    TableRequestKind,
)
from world.gm.models import (
    CatalogSuggestion,
    DistinctionChangeRequestDetails,
    GMApplication,
    GMLevelChange,
    GMProfile,
    GMPrompt,
    GMRosterInvite,
    GMSummonOffer,
    GMTable,
    GMTableMembership,
    GuideProfile,
    ProfileTextRequestDetails,
    StoryRoomGrant,
    TableUpdateRequest,
)
from world.gm.prompt_services import (
    present_characters_in_room,
    prompt_subject_names,
    prompt_subject_persona,
)
from world.instances.models import InstancedRoom
from world.mechanics.serializers import (
    ChallengeTemplateListSerializer,
    SituationTemplateListSerializer,
)
from world.roster.models.applications import RosterApplication
from world.roster.services.activity import ReservedForCreatorError
from world.roster.services.slots import SlotsFullError
from world.scenes.action_constants import DifficultyChoice
from world.scenes.models import Persona
from world.scenes.persona_display import sheet_id_for_viewer
from world.secrets.models import Secret
from world.societies.constants import RenownRisk


class GMApplicationCreateSerializer(serializers.ModelSerializer):
    """For players submitting a GM application."""

    application_text = serializers.CharField(
        min_length=50,
        max_length=10000,
        allow_blank=False,
    )

    class Meta:
        model = GMApplication
        fields = ["application_text"]

    def validate(self, attrs: dict) -> dict:
        account = self.context["request"].user
        if GMProfile.objects.filter(account=account).exists():
            msg = "This account is already an approved GM."
            raise serializers.ValidationError(msg)
        if GMApplication.objects.filter(
            account=account,
            status=GMApplicationStatus.PENDING,
        ).exists():
            msg = "You already have a pending GM application."
            raise serializers.ValidationError(msg)
        return attrs

    def create(self, validated_data: dict) -> GMApplication:
        validated_data["account"] = self.context["request"].user
        return super().create(validated_data)


class GMApplicationDetailSerializer(serializers.ModelSerializer):
    """For staff reviewing GM applications."""

    account_username = serializers.CharField(source="account.username", read_only=True)
    reviewed_by_username = serializers.CharField(
        source="reviewed_by.username", read_only=True, allow_null=True
    )

    class Meta:
        model = GMApplication
        fields = [
            "id",
            "account",
            "account_username",
            "application_text",
            "staff_response",
            "status",
            "created_at",
            "updated_at",
            "reviewed_by",
            "reviewed_by_username",
        ]
        read_only_fields = ["id", "account", "created_at", "updated_at", "reviewed_by"]


class CatalogSuggestionDetailSerializer(serializers.ModelSerializer):
    """For staff triaging GM scenario-catalog suggestions (#2127).

    No create serializer — creation only happens through
    ``SubmitCatalogSuggestionAction`` (the generic REGISTRY dispatch seam both
    telnet and web use), never a direct DRF POST.
    """

    submitted_by_username = serializers.CharField(source="submitted_by.username", read_only=True)
    situation_kind_name = serializers.CharField(
        source="situation_kind.name", read_only=True, allow_null=True
    )
    reviewer_username = serializers.CharField(
        source="reviewer.username", read_only=True, allow_null=True
    )

    class Meta:
        model = CatalogSuggestion
        fields = [
            "id",
            "submitted_by",
            "submitted_by_username",
            "situation_kind",
            "situation_kind_name",
            "proposal_kind",
            "proposal_text",
            "status",
            "reviewer",
            "reviewer_username",
            "review_notes",
            "created_at",
            "resolved_at",
        ]
        read_only_fields = [
            "id",
            "submitted_by",
            "situation_kind",
            "proposal_kind",
            "proposal_text",
            "reviewer",
            "created_at",
        ]


class GMProfileSerializer(serializers.ModelSerializer):
    """Read-only serializer for GM profiles."""

    account_username = serializers.CharField(source="account.username", read_only=True)
    level_display = serializers.CharField(source="get_level_display", read_only=True)

    class Meta:
        model = GMProfile
        fields = [
            "id",
            "account",
            "account_username",
            "level",
            "level_display",
            "approved_at",
        ]
        read_only_fields = fields


class GuideSerializer(serializers.ModelSerializer):
    """An active Guide as a GM picks them to lend an NPC (#4418).

    ``display_name`` only: never the account name or any of the Guide's characters.
    """

    account_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = GuideProfile
        fields = ["account_id", "display_name"]
        read_only_fields = fields


class GMProfileMineSerializer(serializers.ModelSerializer):
    """The requesting GM's own profile: operational fields are writable (#3478).

    ``max_beat_risk``, ``allow_custom_stakes`` and ``max_check_level`` surface the
    caller's own GMLevelCap (#3562, #5405) so the beat-authoring form can build its
    options from the same ceiling the API enforces, instead of a client-side
    guess. Staff get the top of each scale regardless of any cap row.
    """

    level_display = serializers.CharField(source="get_level_display", read_only=True)
    max_beat_risk = serializers.SerializerMethodField()
    allow_custom_stakes = serializers.SerializerMethodField()
    max_check_level = serializers.SerializerMethodField()

    class Meta:
        model = GMProfile
        fields = [
            "id",
            "level",
            "level_display",
            "contact_times",
            "ooc_info",
            "max_beat_risk",
            "allow_custom_stakes",
            "max_check_level",
        ]
        read_only_fields = ["id", "level", "level_display"]

    def get_max_beat_risk(self, obj: GMProfile) -> str:
        """RenownRisk ceiling: "extreme" for staff, else the caller's GMLevelCap."""
        from world.gm.services import cap_for_profile  # noqa: PLC0415
        from world.societies.constants import RenownRisk  # noqa: PLC0415

        if self.context["request"].user.is_staff:
            return RenownRisk.EXTREME
        cap = cap_for_profile(obj)
        return cap.max_beat_risk if cap else RenownRisk.NONE

    def get_allow_custom_stakes(self, obj: GMProfile) -> bool:
        """Whether this GM may author custom (template=null) stakes: True for staff."""
        from world.gm.services import cap_for_profile  # noqa: PLC0415

        if self.context["request"].user.is_staff:
            return True
        cap = cap_for_profile(obj)
        return bool(cap and cap.allow_custom_stakes)

    def get_max_check_level(self, obj: GMProfile) -> int:
        """Highest check level: the top of the scale for staff, else the caller's GMLevelCap."""
        from world.gm.services import gm_max_check_level  # noqa: PLC0415
        from world.scenes.action_constants import MAX_CHALLENGE_LEVEL  # noqa: PLC0415

        if self.context["request"].user.is_staff:
            return MAX_CHALLENGE_LEVEL
        return gm_max_check_level(obj.account)


class MintGMCharacterRequestSerializer(serializers.Serializer):
    """POST body for the #3478 GM-character mint (moved from world-builder, #3283)."""

    name = serializers.CharField(max_length=80)


class MintGMCharacterResultSerializer(serializers.Serializer):
    """Result of the #3478 GM-character mint."""

    character_id = serializers.IntegerField()
    name = serializers.CharField()


class GMLevelChangeSerializer(serializers.ModelSerializer):
    """Read-only audit row for a staff-driven GM trust-level change (#2000)."""

    changed_by_username = serializers.CharField(source="changed_by.username", read_only=True)
    old_level_display = serializers.CharField(source="get_old_level_display", read_only=True)
    new_level_display = serializers.CharField(source="get_new_level_display", read_only=True)

    class Meta:
        model = GMLevelChange
        fields = [
            "id",
            "profile",
            "old_level",
            "old_level_display",
            "new_level",
            "new_level_display",
            "changed_by",
            "changed_by_username",
            "reason",
            "created_at",
        ]
        read_only_fields = fields


class CategoryFeedbackSerializer(serializers.Serializer):
    """One trust category's aggregated feedback ratings for a GM (read-only)."""

    category_name = serializers.CharField()
    average_rating = serializers.FloatField()
    rating_count = serializers.IntegerField()


class GMAttentionSerializer(serializers.Serializer):
    """Read-only view of ``world.gm.types.GMAttention`` (#4188): everything
    waiting on the requesting GM, as counts, plus their ``total``."""

    story_offers = serializers.IntegerField()
    crossover_invites = serializers.IntegerField()
    sheet_update_requests = serializers.IntegerField()
    claims_to_approve = serializers.IntegerField()
    my_claims = serializers.IntegerField()
    session_requests = serializers.IntegerField()
    total = serializers.IntegerField()


class GMEvidenceSummarySerializer(serializers.Serializer):
    """Read-only view of ``world.gm.types.GMEvidenceSummary`` for staff review (#2000)."""

    profile_id = serializers.IntegerField()
    level = serializers.ChoiceField(choices=GMLevel.choices)
    approved_at = serializers.DateTimeField()
    last_active_at = serializers.DateTimeField(allow_null=True)
    stories_running = serializers.IntegerField()
    beats_completed_by_risk = serializers.DictField(child=serializers.IntegerField())
    feedback_by_category = CategoryFeedbackSerializer(many=True)
    level_changes = GMLevelChangeSerializer(many=True)


class PromoteGMInputSerializer(serializers.Serializer):
    """Validate a staff-driven promotion/demotion before it reaches ``promote_gm`` (#2000).

    ``context["profile"]`` is the ``GMProfile`` being changed — the view passes
    ``self.get_object()``. Rejecting the same-level case here means
    ``promote_gm``'s ``ValueError`` guard is a programmer-error backstop only and
    should never fire from user input.
    """

    new_level = serializers.ChoiceField(choices=GMLevel.choices)
    reason = serializers.CharField(required=True, allow_blank=False)

    def validate(self, attrs: dict) -> dict:
        profile = self.context["profile"]
        if attrs["new_level"] == profile.level:
            msg = "This GM is already at that level."
            raise serializers.ValidationError({"new_level": msg})
        return attrs


class ViewerMembershipSerializer(serializers.ModelSerializer):
    """One of the viewer's own memberships at a table: what the Leave button ends (#5764)."""

    persona_name = serializers.CharField(source="persona.name", read_only=True)

    class Meta:
        model = GMTableMembership
        fields = ["id", "persona_name"]
        read_only_fields = fields


class GMTableSerializer(serializers.ModelSerializer):
    """Serializer for GM tables.

    Computed read-only fields:
    - member_count: active memberships (left_at__isnull=True)
    - story_count: stories with primary_table=this table
    - viewer_role: "gm" / "staff" / "member" / "guest" / "none" derived from
      request.user vs. table.gm.account and membership/participation lookups
    """

    gm_username = serializers.CharField(source="gm.account.username", read_only=True)
    member_count = serializers.IntegerField(read_only=True)
    story_count = serializers.IntegerField(read_only=True)
    viewer_role = serializers.SerializerMethodField()
    viewer_memberships = serializers.SerializerMethodField()

    class Meta:
        model = GMTable
        fields = [
            "id",
            "gm",
            "gm_username",
            "name",
            "description",
            "status",
            "created_at",
            "archived_at",
            "member_count",
            "story_count",
            "viewer_role",
            "viewer_memberships",
        ]
        # ``gm`` is whoever opened the table; staff hand it over through ``transfer_ownership``.
        read_only_fields = [
            "id",
            "gm",
            "gm_username",
            "created_at",
            "archived_at",
            "status",
            "member_count",
            "story_count",
            "viewer_role",
            "viewer_memberships",
        ]

    @extend_schema_field(ViewerMembershipSerializer(many=True))
    def get_viewer_memberships(self, table: GMTable) -> list[dict[str, Any]]:
        """The memberships the viewer can end here: their own characters' and nobody else's.

        One per character of theirs at the table, so a player with two says which one leaves.
        The view reads them once for the request.
        """
        own = self.context.get("viewer_memberships", {}).get(table.pk, [])
        return ViewerMembershipSerializer(own, many=True).data

    def get_viewer_role(self, table: GMTable) -> str:
        """Return the requesting user's role relative to this table.

        Priority: gm > staff > member > guest > none.
        "guest" means the user participates in a story at this table via
        StoryParticipation but has no active GMTableMembership.

        Membership and story-participation lookups read from sets pre-computed
        once per request in ``GMTableViewSet.get_serializer_context``. When
        the serializer is invoked outside a viewset (e.g. directly in tests)
        the sets fall back to lazy ``.exists()`` queries — keeps the test
        ergonomics while letting the viewset path stay query-free per-row.
        """
        from world.gm.services import played_sheet_ids  # noqa: PLC0415
        from world.stories.models import StoryParticipation  # noqa: PLC0415

        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return GMTableViewerRole.NONE
        user = request.user
        # GM owner of this table.
        if table.gm.account_id == user.pk:
            return GMTableViewerRole.GM
        # Staff (but not the table's GM, already handled above).
        if user.is_staff:
            return GMTableViewerRole.STAFF
        # Active table member via any persona.
        # Chain: GMTableMembership.persona → Persona.character_sheet
        #        → the roster tenure the viewer's account holds on that sheet (#5288)
        viewer_member_table_ids = self.context.get("viewer_member_table_ids")
        if viewer_member_table_ids is not None:
            is_member = table.id in viewer_member_table_ids
        else:
            is_member = table.memberships.filter(
                persona__character_sheet_id__in=played_sheet_ids(user),
                left_at__isnull=True,
            ).exists()
        if is_member:
            return GMTableViewerRole.MEMBER
        # Guest: participates in a story at this table but is not a member.
        viewer_story_participant_table_ids = self.context.get("viewer_story_participant_table_ids")
        if viewer_story_participant_table_ids is not None:
            is_guest = table.id in viewer_story_participant_table_ids
        else:
            is_guest = StoryParticipation.objects.filter(
                story__primary_table=table,
                character_id__in=played_sheet_ids(user),
                is_active=True,
            ).exists()
        if is_guest:
            return GMTableViewerRole.GUEST
        return GMTableViewerRole.NONE


_GM_FIELD = "gm"


class StaffGMTableCreateSerializer(GMTableSerializer):
    """The body staff open a table with: ``gm`` names who runs it (#5764).

    Staff who are GMs themselves may leave it out and open their own.
    """

    class Meta(GMTableSerializer.Meta):
        read_only_fields = [f for f in GMTableSerializer.Meta.read_only_fields if f != _GM_FIELD]
        extra_kwargs = {_GM_FIELD: {"required": False}}

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if _GM_FIELD not in attrs and self.context["request"].user.gm_profile_or_none is None:
            msg = "Choose the GM who runs this table."
            raise serializers.ValidationError({_GM_FIELD: msg})
        return attrs


class GMTableMembershipSerializer(serializers.ModelSerializer):
    """Serializer for persona memberships at GM tables."""

    persona_name = serializers.CharField(source="persona.name", read_only=True)
    character_sheet = serializers.SerializerMethodField()
    table_name = serializers.CharField(source="table.name", read_only=True)

    class Meta:
        model = GMTableMembership
        fields = [
            "id",
            "table",
            "table_name",
            "persona",
            "persona_name",
            "character_sheet",
            "joined_at",
            "left_at",
        ]
        read_only_fields = [
            "id",
            "table_name",
            "persona_name",
            "joined_at",
            "left_at",
        ]

    def get_character_sheet(self, obj: GMTableMembership) -> int | None:
        """The persona's CharacterSheet pk (#2631: the sheet page finds the viewer's own).

        Null for a viewer who may not link the persona to its character (#5403). The table's
        GM gets it once the character's player has agreed to the table (``agreed_seats``,
        #5693); the view reads those seats once for the request.
        """
        sheet_id = obj.persona.character_sheet_id
        if obj.pk in self.context.get("agreed_seat_ids", ()):
            return sheet_id
        return sheet_id_for_viewer(self.context.get("view"), sheet_id=sheet_id, face=obj.persona)

    def validate_table(self, table: GMTable) -> GMTable:
        """A GM adds members to a table they run; staff add them to any (#5693)."""
        user = self.context["request"].user
        if not user.is_staff and table.gm.account_id != user.pk:
            msg = "You can only add members to a table you run."
            raise serializers.ValidationError(msg)
        return table


class GMRosterInviteSerializer(serializers.ModelSerializer):
    """For GM create/list operations on invites for their own characters."""

    claimed_username = serializers.CharField(
        source="claimed_by.username",
        read_only=True,
        allow_null=True,
    )
    expires_at = serializers.DateTimeField(required=False, allow_null=True)
    invited_email = serializers.EmailField(required=False, allow_blank=True)

    class Meta:
        model = GMRosterInvite
        fields = [
            "id",
            "roster_entry",
            "code",
            "created_by",
            "created_at",
            "expires_at",
            "is_public",
            "invited_email",
            "claimed_at",
            "claimed_by",
            "claimed_username",
        ]
        read_only_fields = [
            "id",
            "code",
            "created_by",
            "created_at",
            "claimed_at",
            "claimed_by",
            "claimed_username",
        ]

    def validate(self, attrs: dict) -> dict:
        """GM must oversee the roster_entry's character at an active table."""
        from world.gm.constants import GMTableStatus  # noqa: PLC0415
        from world.roster.models import RosterEntry  # noqa: PLC0415

        request = self.context.get("request")
        if request is None or not hasattr(request.user, "gm_profile"):
            msg = "GM profile required."
            raise serializers.ValidationError(msg)

        gm = request.user.gm_profile
        roster_entry = attrs["roster_entry"]
        oversees = RosterEntry.objects.filter(
            pk=roster_entry.pk,
            character_sheet__story_participations__is_active=True,
            character_sheet__story_participations__story__primary_table__gm=gm,
            character_sheet__story_participations__story__primary_table__status=(
                GMTableStatus.ACTIVE
            ),
        ).exists()
        if not oversees:
            raise serializers.ValidationError(
                {"roster_entry": "You do not oversee this character."},
            )
        return attrs

    def create(self, validated_data: dict) -> GMRosterInvite:
        """Delegate to the service. Validation already ran in ``validate()``."""
        from world.gm.services import create_invite  # noqa: PLC0415

        request = self.context["request"]
        return create_invite(
            gm=request.user.gm_profile,
            roster_entry=validated_data["roster_entry"],
            is_public=validated_data.get("is_public", False),
            invited_email=validated_data.get("invited_email", "").strip(),
            expires_at=validated_data.get("expires_at"),
        )


class GMInviteRevokeSerializer(serializers.Serializer):
    """Validate that the current GM (or staff) can revoke this invite."""

    def validate(self, attrs: dict) -> dict:
        invite = self.instance
        if invite.is_claimed:
            msg = "Claimed invites cannot be revoked."
            raise serializers.ValidationError(msg)
        request = self.context["request"]
        if request.user.is_staff:
            return attrs
        if invite.created_by.account != request.user:
            msg = "You did not create this invite."
            raise serializers.ValidationError(msg)
        return attrs

    def save(self, **kwargs: object) -> GMRosterInvite:  # noqa: ARG002
        from world.gm.services import revoke_invite  # noqa: PLC0415

        revoke_invite(self.instance)
        return self.instance


class GMInviteClaimSerializer(serializers.Serializer):
    """Claim a GM invite by code."""

    code = serializers.CharField(max_length=64)

    def validate_code(self, value: str) -> str:
        try:
            invite = GMRosterInvite.objects.select_for_update().get(code=value)
        except GMRosterInvite.DoesNotExist as exc:
            msg = "Invalid invite code."
            raise serializers.ValidationError(msg) from exc
        if invite.is_claimed:
            msg = "This invite has already been claimed."
            raise serializers.ValidationError(msg)
        if invite.is_expired:
            msg = "This invite has expired."
            raise serializers.ValidationError(msg)
        self.context["invite"] = invite
        return value

    def validate(self, attrs: dict) -> dict:
        from evennia_extensions.models import PlayerData  # noqa: PLC0415
        from world.roster.models.choices import ApplicationStatus  # noqa: PLC0415

        invite = self.context["invite"]
        request = self.context["request"]
        account = request.user
        if not invite.is_public and invite.invited_email:
            invited = invite.invited_email.strip().lower()
            account_email = (account.email or "").strip().lower()
            if not account_email or invited != account_email:
                msg = "This invite is private and does not match your account email."
                raise serializers.ValidationError(msg)

        # Reject if a finalized (non-pending) application already exists for
        # this (player_data, character). The service will reuse a PENDING one.
        try:
            player_data = PlayerData.objects.get(account=account)
        except PlayerData.DoesNotExist:
            player_data = None
        if player_data is not None:
            existing = RosterApplication.objects.filter(
                player_data=player_data,
                character=invite.roster_entry.character_sheet,
            ).first()
            if existing is not None and existing.status != ApplicationStatus.PENDING:
                msg = (
                    "You already have a finalized application for this character. "
                    "Contact staff if you want to re-apply."
                )
                raise serializers.ValidationError(msg)
        return attrs

    def save(self, **kwargs: object) -> RosterApplication:  # noqa: ARG002
        from world.gm.services import claim_invite  # noqa: PLC0415

        invite: GMRosterInvite = self.context["invite"]
        account = self.context["request"].user
        return claim_invite(invite=invite, account=account)


class GMApplicationActionSerializer(serializers.Serializer):
    """Validate that the current GM can approve/deny the application."""

    APPROVE = "approve"
    DENY = "deny"

    action = serializers.ChoiceField(choices=[APPROVE, DENY])
    review_notes = serializers.CharField(required=False, default="", allow_blank=True)

    def validate(self, attrs: dict) -> dict:
        from world.gm.services import gm_application_queue  # noqa: PLC0415
        from world.roster.models.choices import ApplicationStatus  # noqa: PLC0415

        request = self.context["request"]
        application: RosterApplication = self.context["application"]
        gm = request.user.gm_profile

        if not gm_application_queue(gm).filter(pk=application.pk).exists():
            msg = "This application is not in your GM application queue."
            raise serializers.ValidationError(msg)

        # Bypass SMM identity map via values_list and acquire row lock.
        locked_status = (
            RosterApplication.objects.select_for_update()
            .filter(pk=application.pk)
            .values_list("status", flat=True)
            .first()
        )
        if locked_status != ApplicationStatus.PENDING:
            msg = "This application has already been processed."
            raise serializers.ValidationError(msg)
        application.refresh_from_db(fields=["status"])
        return attrs

    def save(self, **kwargs: object) -> RosterApplication:  # noqa: ARG002
        from world.gm.services import (  # noqa: PLC0415
            approve_application_as_gm,
            deny_application_as_gm,
        )

        application: RosterApplication = self.context["application"]
        gm = self.context["request"].user.gm_profile
        action = self.validated_data["action"]
        notes = self.validated_data.get("review_notes", "")

        if action == self.APPROVE:
            try:
                approve_application_as_gm(gm, application)
            except (SlotsFullError, ReservedForCreatorError) as exc:
                raise serializers.ValidationError(
                    {"code": exc.code, "message": exc.user_message},
                ) from exc
        else:
            deny_application_as_gm(gm, application, review_notes=notes)
        return application


class GMApplicationQueueSerializer(serializers.ModelSerializer):
    """Pending application surfaced to the overseeing GM."""

    character_key = serializers.CharField(source="character.db_key", read_only=True)
    applicant_username = serializers.CharField(
        source="player_data.account.username",
        read_only=True,
    )

    class Meta:
        model = RosterApplication
        fields = [
            "id",
            "character",
            "character_key",
            "applicant_username",
            "status",
            "applied_date",
            "application_text",
        ]
        read_only_fields = fields


class DemandRansomSerializer(serializers.Serializer):
    """Validate + execute a GM ransom demand for a held captive (#1500).

    ``captivity_id`` must point at a currently-held captivity; ``amount`` (coppers)
    is optional and falls through to the captor's default demand. ``save`` raises
    the crowdfundable RANSOM project via ``demand_ransom_project`` and returns it.
    """

    captivity_id = serializers.IntegerField()
    amount = serializers.IntegerField(required=False, allow_null=True, min_value=1)

    def validate(self, attrs: dict) -> dict:
        from world.captivity.constants import CaptivityStatus  # noqa: PLC0415
        from world.captivity.models import Captivity  # noqa: PLC0415

        captivity = Captivity.objects.filter(pk=attrs["captivity_id"]).first()
        if captivity is None:
            msg = "No such captivity."
            raise serializers.ValidationError(msg)
        if captivity.status != CaptivityStatus.HELD:
            msg = "That captivity has already ended."
            raise serializers.ValidationError(msg)
        attrs["captivity"] = captivity
        return attrs

    def save(self, **kwargs: object) -> Project:  # noqa: ARG002
        from world.captivity.exceptions import CaptivityError  # noqa: PLC0415
        from world.captivity.ransom_project import demand_ransom_project  # noqa: PLC0415

        try:
            return demand_ransom_project(
                self.validated_data["captivity"],
                amount=self.validated_data.get("amount"),
            )
        except CaptivityError as exc:
            raise serializers.ValidationError(exc.user_message) from exc


class StoryInstanceSerializer(serializers.ModelSerializer):
    """A GM-owned temp scene room row for the story-builder dashboard (#2450)."""

    room_id = serializers.IntegerField(source="room.pk", read_only=True)
    name = serializers.CharField(source="room.objectdb.db_key", read_only=True)
    grants = serializers.SerializerMethodField()

    class Meta:
        model = InstancedRoom
        fields = ["id", "room_id", "name", "status", "created_at", "grants"]

    def get_grants(self, obj: InstancedRoom) -> list[str]:
        """Character names granted access, from the view's batched lookup.

        Populated via serializer ``context["grants_by_room"]`` (keyed by
        ``RoomProfile``/``ObjectDB`` pk, which are the same value —
        ``RoomProfile.objectdb`` is its primary key) so the whole list of
        instances costs one extra query, not one per row.
        """
        grants_by_room: dict[int, list[str]] = self.context.get("grants_by_room", {})
        return grants_by_room.get(obj.room_id, [])


class StoryRoomSerializer(WorldBuilderRoomSerializer):
    """One RoomProfile in the story-builder manager payload (#2450).

    Extends the staff-only ``WorldBuilderRoomSerializer`` with ``grants`` — the
    names of characters currently granted access to join this room. Kept as a
    subclass (not a change to the shared serializer) so the staff world-builder
    manager payload shape is untouched.
    """

    grants = serializers.ListField(child=serializers.CharField())


class StoryAreaManagerSerializer(WorldBuilderAreaManagerSerializer):
    """The story-builder area-manager payload: area header + rooms (with grants) + exits."""

    rooms = StoryRoomSerializer(many=True)


class MyStoryGrantSerializer(serializers.ModelSerializer):
    """A player's own story-room access grants (#2450 Fix 2 — spec Decision 1 web surface).

    Backs ``GET /api/gm/my-story-grants/``, the read side of the player-facing
    Story Rooms page. Read-only: joining/leaving still go through the
    ``join_story_room``/``leave_story_room`` REGISTRY actions
    (``JoinStoryRoomAction``/``LeaveStoryRoomAction``,
    ``actions/definitions/story_builder.py``), dispatched via the generic
    action-dispatch endpoint — never a DRF write here.

    ``character_id`` is included even though it isn't shown in the UI: those
    two actions resolve their actor from ``actor.sheet_data`` (no target-character
    kwarg) and ``join_story_room``/``leave_story_room`` 404 with "no invitation"
    unless the dispatching character is exactly the one the grant was issued to
    — so the frontend must dispatch each row's join/leave against *this*
    character, not whichever character happens to be active. Since
    ``CharacterSheet.character`` is a primary_key OneToOneField, this FK's attname
    (``StoryRoomGrant.character_id``) already equals the character's ObjectDB pk,
    the id the generic dispatch endpoint (``/api/actions/characters/<id>/dispatch/``)
    expects.
    """

    room_id = serializers.IntegerField(read_only=True)
    room_name = serializers.CharField(source="room.objectdb.db_key", read_only=True)
    character_id = serializers.IntegerField(read_only=True)
    character_name = serializers.CharField(source="character.character.db_key", read_only=True)
    is_inside = serializers.SerializerMethodField()

    class Meta:
        model = StoryRoomGrant
        fields = [
            "id",
            "room_id",
            "room_name",
            "character_id",
            "character_name",
            "is_inside",
            "created_at",
        ]
        read_only_fields = fields

    def get_is_inside(self, obj: StoryRoomGrant) -> bool:
        """True when the granted character is currently located inside the room.

        Compares ObjectDB pks directly — ``room_id`` is the same value as the
        room's ObjectDB pk (``RoomProfile.objectdb`` is its primary key), so no
        extra query is needed beyond the character's own location.
        """
        return obj.character.character.db_location_id == obj.room_id


class ProfileTextRequestDetailsSerializer(serializers.ModelSerializer):
    """Read payload for PROFILE_TEXT requests (#2631)."""

    current_text = serializers.SerializerMethodField()

    class Meta:
        model = ProfileTextRequestDetails
        fields = ["field", "proposed_text", "current_text", "applied_version"]
        read_only_fields = fields

    def get_current_text(self, obj: ProfileTextRequestDetails) -> str:
        """The field's live text — the GM's side-by-side left pane."""
        sheet = obj.request.membership.persona.character_sheet
        return getattr(sheet.true_profile, obj.field, "")


class DistinctionChangeRequestDetailsSerializer(serializers.ModelSerializer):
    """Read payload for DISTINCTION_CHANGE requests (#2631, on the #2628 engine)."""

    distinction_name = serializers.CharField(
        source="distinction.name", read_only=True, allow_null=True
    )
    held_distinction_name = serializers.CharField(
        source="character_distinction.distinction.name", read_only=True, allow_null=True
    )
    xp_cost = serializers.IntegerField(
        source="sheet_update_request.xp_cost", read_only=True, allow_null=True
    )

    class Meta:
        model = DistinctionChangeRequestDetails
        fields = [
            "action",
            "distinction",
            "distinction_name",
            "character_distinction",
            "held_distinction_name",
            "sheet_update_request",
            "xp_cost",
        ]
        read_only_fields = fields


class TableUpdateRequestSerializer(serializers.ModelSerializer):
    """Read serializer for table update requests (#2631)."""

    table = serializers.IntegerField(source="membership.table_id", read_only=True)
    table_name = serializers.CharField(source="membership.table.name", read_only=True)
    persona_name = serializers.CharField(source="membership.persona.name", read_only=True)
    character_sheet = serializers.IntegerField(
        source="membership.persona.character_sheet_id", read_only=True
    )
    profile_text_details = ProfileTextRequestDetailsSerializer(read_only=True, allow_null=True)
    distinction_details = DistinctionChangeRequestDetailsSerializer(read_only=True, allow_null=True)

    class Meta:
        model = TableUpdateRequest
        fields = [
            "id",
            "kind",
            "status",
            "player_reasoning",
            "gm_notes",
            "table",
            "table_name",
            "persona_name",
            "character_sheet",
            "created_at",
            "resolved_at",
            "completed_at",
            "profile_text_details",
            "distinction_details",
        ]
        read_only_fields = fields


class TableUpdateRequestCreateSerializer(serializers.Serializer):
    """Create input for a table update request — kind-branched validation (#2631)."""

    membership = serializers.PrimaryKeyRelatedField(
        queryset=GMTableMembership.objects.filter(left_at__isnull=True)
    )
    kind = serializers.ChoiceField(choices=TableRequestKind.choices)
    reasoning = serializers.CharField()
    # PROFILE_TEXT payload
    field = serializers.CharField(required=False, allow_blank=True)
    proposed_text = serializers.CharField(required=False, allow_blank=True)
    # DISTINCTION_CHANGE payload (action = a SheetUpdateRequestType value)
    action = serializers.CharField(required=False, allow_blank=True)
    distinction = serializers.IntegerField(required=False, allow_null=True)
    character_distinction = serializers.IntegerField(required=False, allow_null=True)

    def validate(self, attrs: dict) -> dict:
        kind = attrs["kind"]
        if kind == TableRequestKind.PROFILE_TEXT:
            if not attrs.get("field") or not attrs.get("proposed_text"):
                msg = "PROFILE_TEXT requests need field and proposed_text."
                raise serializers.ValidationError(msg)
        elif not attrs.get("action"):
            msg = "DISTINCTION_CHANGE requests need an action."
            raise serializers.ValidationError(msg)
        return attrs


class TableUpdateRequestSignoffSerializer(serializers.Serializer):
    """Signoff input: the GM's yes/no + notes (#2631)."""

    approve = serializers.BooleanField()
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class GMSummonOfferSerializer(serializers.Serializer):
    """Read-only payload for a pending GM summon offer (#3071).

    Leak analysis (spec-approved): the GM's display name + scene title only —
    never room contents or other occupants. Accept/decline dispatch through the
    generic REGISTRY action-dispatch endpoint (``accept_gm_summon``/
    ``decline_gm_summon``), mirroring ``DuelChallenge``'s read-only inbox shape.
    """

    id = serializers.IntegerField(read_only=True)
    target_character_id = serializers.IntegerField(source="target_sheet_id", read_only=True)
    gm_display_name = serializers.CharField(read_only=True)
    scene_title = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(read_only=True)

    def get_scene_title(self, obj: GMSummonOffer) -> str | None:
        return obj.scene.name if obj.scene_id else None


# ---------------------------------------------------------------------------
# Catalog discovery (#3564) - the wire shape of DiscoveryResult/KindResult.
# ---------------------------------------------------------------------------


class DiscoveryQuerySerializer(serializers.Serializer):
    q = serializers.CharField(required=False, allow_blank=True, default="")
    risk = serializers.ChoiceField(choices=RenownRisk.choices, required=False, allow_blank=True)


class DiscoveryTemplateSerializer(SituationTemplateListSerializer):
    class Meta(SituationTemplateListSerializer.Meta):
        fields = [*SituationTemplateListSerializer.Meta.fields, "description_template"]


class DiscoveryChallengeSerializer(ChallengeTemplateListSerializer):
    class Meta(ChallengeTemplateListSerializer.Meta):
        fields = [*ChallengeTemplateListSerializer.Meta.fields, "description_template", "goal"]


class DiscoveryCheckTypeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class DiscoveryCheckFitSerializer(serializers.Serializer):
    check_type = DiscoveryCheckTypeSerializer()
    fit_notes = serializers.CharField()


class DiscoveryDifficultyGuideSerializer(serializers.Serializer):
    risk = serializers.ChoiceField(choices=RenownRisk.choices)
    recommended_difficulty = serializers.ChoiceField(choices=DifficultyChoice.choices)
    guidance_text = serializers.CharField()


class DiscoveryPoolSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class DiscoveryPoolGuideSerializer(serializers.Serializer):
    pool = DiscoveryPoolSerializer()
    selection_criteria = serializers.CharField()
    is_default = serializers.BooleanField()


class DiscoveryKindSerializer(serializers.Serializer):
    """One KindResult on the wire (#3564)."""

    id = serializers.IntegerField(source="kind.id")
    name = serializers.CharField(source="kind.name")
    description = serializers.CharField(source="kind.description")
    minimum_gm_level = serializers.ChoiceField(
        choices=GMLevel.choices, source="kind.minimum_gm_level"
    )
    check_fits = DiscoveryCheckFitSerializer(many=True)
    difficulty_guide = DiscoveryDifficultyGuideSerializer(allow_null=True)
    all_guides = DiscoveryDifficultyGuideSerializer(many=True)
    pool_guides = DiscoveryPoolGuideSerializer(many=True)


class DiscoveryResultSerializer(serializers.Serializer):
    """DiscoveryResult on the wire (#3564); the GMEvidenceSummary pattern."""

    templates = DiscoveryTemplateSerializer(many=True)
    challenges = DiscoveryChallengeSerializer(many=True)
    kinds = DiscoveryKindSerializer(many=True)


class GMPromptSerializer(serializers.ModelSerializer):
    """One queue row (#4101). Read-only; resolution goes through actions."""

    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    subject_name = serializers.SerializerMethodField()
    subject_persona_id = serializers.SerializerMethodField()
    moment_type_label = serializers.CharField(
        source="moment_type.label", read_only=True, default=""
    )
    technique_name = serializers.CharField(source="technique.name", read_only=True, default="")
    stake_summary = serializers.CharField(
        source="stake_outcome.stake.player_summary", read_only=True, default=""
    )
    standoff_group_name = serializers.CharField(
        source="standoff_group.creature_template.name", read_only=True, default=""
    )
    standoff_cause_label = serializers.SerializerMethodField()
    standoff_force = serializers.SerializerMethodField()
    standoff_reason = serializers.CharField(
        source="standoff_group.proposal_reason", read_only=True, default=""
    )
    being_answer_summary = serializers.SerializerMethodField()
    being_answer_table = serializers.SerializerMethodField()
    being_answer_live = serializers.SerializerMethodField()

    class Meta:
        model = GMPrompt
        fields = [
            "id",
            "kind",
            "kind_label",
            "status",
            "scene",
            "character_sheet",
            "subject_name",
            "subject_persona_id",
            "moment_type",
            "moment_type_label",
            "technique_name",
            "stake_summary",
            "standoff_group",
            "standoff_group_name",
            "standoff_cause_label",
            "standoff_reason",
            "standoff_force",
            "being_answer_summary",
            "being_answer_table",
            "being_answer_live",
            "resolution_note",
            "room_text",
            "private_text",
            "context_text",
            "prepared_for_character",
            "created_at",
        ]
        read_only_fields = fields

    def _subject_names(self) -> dict[int, str]:
        """The page's subject names for this viewer, resolved once (#4101 ruling RF-2).

        Cached on the shared serializer context, like the interaction feed's
        ``_persona_display_map``: one ``prompt_subject_names`` call (one batched
        discovery query) covers every row on the page.
        """
        cached = self.context.get("_gm_prompt_subject_names")
        if cached is not None:
            return cached
        if self.parent is not None:
            rows = list(self.parent.instance or [])
        elif self.instance is not None:
            rows = [self.instance]
        else:
            rows = []
        persona = cast("ActingPersonaMixin", self.context["view"]).acting_persona
        viewer_sheet = persona.character_sheet if persona is not None else None
        request = self.context.get("request")
        account = request.user if request is not None else None
        names = prompt_subject_names(rows, account, viewer_sheet=viewer_sheet)
        self.context["_gm_prompt_subject_names"] = names
        return names

    def get_subject_name(self, obj: GMPrompt) -> str:
        return self._subject_names().get(obj.pk, "")

    def get_standoff_cause_label(self, obj: GMPrompt) -> str:
        """The proposed group's cause, by label (Orders, Predation); blank on other kinds."""
        from world.combat.constants import CauseKind  # noqa: PLC0415
        from world.standoffs.services.profile import group_cause  # noqa: PLC0415

        group = obj.standoff_group
        if group is None:
            return ""
        return CauseKind(group_cause(group)[0]).label

    def get_being_answer_summary(self, obj: GMPrompt) -> str:
        """'<being> answers <name> (<tier>).' for a being_answer prompt; blank otherwise."""
        if obj.kind != GMPromptKind.BEING_ANSWER:
            return ""
        from world.worship.steward_services import prompt_summary  # noqa: PLC0415

        return prompt_summary(obj)

    def get_being_answer_live(self, obj: GMPrompt) -> bool:
        """True for a being_answer prompt a rite in the scene raised (#4333 slice 5): its
        panel opens in the queue instead of on a table page."""
        return obj.kind == GMPromptKind.BEING_ANSWER and obj.rite_performance_id is not None

    def get_being_answer_table(self, obj: GMPrompt) -> int | None:
        """The table whose page holds a being_answer prompt's answer panel."""
        if obj.kind != GMPromptKind.BEING_ANSWER or obj.pledge is None:
            return None
        from world.worship.steward_services import steward_of  # noqa: PLC0415

        steward = steward_of(obj.pledge.pledge.being)
        return steward.table_id if steward is not None else None

    def get_standoff_force(self, obj: GMPrompt) -> str:
        """The force on both sides, read when the queue is: blank on other kinds."""
        from world.standoffs.services.proposals import force_line  # noqa: PLC0415

        group = obj.standoff_group
        return force_line(group) if group is not None else ""

    def get_subject_persona_id(self, obj: GMPrompt) -> int | None:
        persona = prompt_subject_persona(obj)
        return persona.pk if persona is not None else None


class OverrideStandoffProposalSerializer(serializers.Serializer):
    """Body for ``POST .../prompts/{id}/override/`` (#4354): the GM's required reason."""

    reason = serializers.CharField(max_length=500, trim_whitespace=True)


class NarrateGMPromptSerializer(serializers.Serializer):
    """Body for ``POST .../prompts/{id}/narrate/`` (#4101): the line + its audience.

    ``context["location"]`` (an ``ObjectDB`` room, or ``None``) gates
    ``audience="chosen"``: the view resolves it as the prompt's own scene
    location, falling back to the narrating GM's current location when the
    scene has none (a location-less Battle scene, #4101 fix round 3, finding
    N3) or the prompt is scene-less entirely -- and only a character
    physically present there may be chosen, a GM cannot privately address
    someone who isn't in the room (#4101 fix round 2, finding 1). With no
    room resolvable either way, ``chosen`` refuses outright (400) rather than
    treating "nowhere" as a room everyone with no location matches.
    """

    AUDIENCE_ROOM = "room"
    AUDIENCE_CHOSEN = "chosen"

    text = serializers.CharField(trim_whitespace=True)
    audience = serializers.ChoiceField(choices=[AUDIENCE_ROOM, AUDIENCE_CHOSEN])
    receiver_persona_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list
    )

    def validate(self, attrs: dict) -> dict:
        if attrs["audience"] == self.AUDIENCE_CHOSEN:
            personas = list(Persona.objects.filter(pk__in=attrs["receiver_persona_ids"]))
            if not personas:
                msg = "Choose at least one person."
                raise serializers.ValidationError(msg)
            location = self.context.get("location")
            if location is None:
                # #4101 fix round 3, finding N3: a location-less scene (e.g. a
                # Battle) with no fallback either leaves no room to test presence
                # against -- refuse rather than silently matching every persona
                # whose own character also happens to have no location.
                msg = "There's no room to narrate from right now."
                raise serializers.ValidationError(msg)
            # The shared presence check (#4101 fix round 1) -- also used by
            # telnet's `gm prompt send` subject-presence check, so "is this
            # character actually in the room" is answered the same way
            # everywhere rather than re-derived per call site.
            present_characters = present_characters_in_room(
                [p.character_sheet_id for p in personas], location
            )
            receivers = []
            for persona in personas:
                character = present_characters.get(persona.character_sheet_id)
                if character is None:
                    # Names no one outside the room -- a non-member of this scene
                    # must not learn who else the GM considered.
                    msg = "Choose someone in the room."
                    raise serializers.ValidationError(msg)
                receivers.append(character)
            attrs["receivers"] = receivers
        return attrs


class GMPromptFilterSerializer(serializers.Serializer):
    """One per-group row of a GM's prompt-filter switches (#4101; demo Screen 5)."""

    group = serializers.ChoiceField(choices=GMPromptGroup.choices)
    label = serializers.CharField(read_only=True)
    enabled = serializers.BooleanField()


class TableTruthSerializer(serializers.ModelSerializer):
    """One truth under a hook, as a table GM reads it (#4397)."""

    category_name = serializers.CharField(source="category.name", read_only=True, default=None)

    class Meta:
        model = Secret
        fields = ["id", "content", "consequences", "level", "category_name", "subject_aware"]
        read_only_fields = fields


class TableHookSerializer(serializers.ModelSerializer):
    """A hook a character carries, with the truths under it, for the GM at their table (#4397).

    ``kind`` is the secret's category name or "Unknown" (an unplaced category is a first-class
    state, see ``SecretCategory``); ``aware`` says whether the player can read this row on
    their own shelf.
    """

    kind = serializers.SerializerMethodField()
    aware = serializers.BooleanField(source="subject_aware", read_only=True)
    truths = serializers.SerializerMethodField()

    class Meta:
        model = Secret
        fields = ["id", "kind", "content", "consequences", "level", "provenance", "aware", "truths"]
        read_only_fields = fields

    def get_kind(self, obj) -> str:
        return obj.category.name if obj.category_id else "Unknown"

    def get_truths(self, obj) -> list[dict]:
        """From ``context["truths_by_hook"]`` (``secrets.services.truths_by_hook``), never a
        prefetch: Secret rows are idmapper-shared, and a prefetch cache left on one answers
        every later reader with the first request's list."""
        truths = self.context.get("truths_by_hook", {}).get(obj.pk, [])
        return TableTruthSerializer(truths, many=True).data


class TableHookWriteSerializer(serializers.Serializer):
    """What a GM adds at the table (#4397): a hook, or a truth under one (``hook`` set)."""

    hook = serializers.IntegerField(required=False, allow_null=True, default=None)
    content = serializers.CharField(max_length=4000)
    consequences = serializers.CharField(required=False, allow_blank=True, default="")
    level = serializers.IntegerField(required=False, default=1)
    category = serializers.IntegerField(required=False, allow_null=True, default=None)
