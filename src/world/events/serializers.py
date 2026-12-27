from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from web.api.permissions import acting_entry
from world.events.constants import InvitationTargetType
from world.events.models import (
    Event,
    EventGrandeurContribution,
    EventHost,
    EventInvitation,
    EventModification,
)
from world.events.services import invitations_shown_to
from world.game_clock.serializers import IcDateDisplayField


class EventHostSerializer(serializers.ModelSerializer):
    persona_name = serializers.CharField(source="persona.name", read_only=True, default=None)

    class Meta:
        model = EventHost
        fields = ["id", "persona", "persona_name", "is_primary", "added_at"]
        read_only_fields = ["id", "persona_name", "added_at"]


class EventInvitationSerializer(serializers.ModelSerializer):
    target_name = serializers.SerializerMethodField()
    event_name = serializers.CharField(source="event.name", read_only=True)
    event_scheduled_real_time = serializers.DateTimeField(
        source="event.scheduled_real_time", read_only=True
    )
    invited_by_name = serializers.SerializerMethodField()
    viewer_character_id = serializers.SerializerMethodField()

    class Meta:
        model = EventInvitation
        fields = [
            "id",
            "target_type",
            "target_persona",
            "target_organization",
            "target_society",
            "target_name",
            "event",
            "event_name",
            "event_scheduled_real_time",
            "invited_by_name",
            "viewer_character_id",
            "can_bring_guests",
            "response",
            "responded_at",
            "invited_at",
        ]
        read_only_fields = ["id", "target_name", "event", "response", "responded_at", "invited_at"]

    def get_target_name(self, obj: EventInvitation) -> str | None:
        target = obj.get_active_target()
        return target.name if target else None

    def get_invited_by_name(self, obj: EventInvitation) -> str | None:
        """The face that asked, told to the invitee only.

        On a guest list others read, it could tie a mask to the host face beside it.
        """
        if obj.invited_by is None or self.get_viewer_character_id(obj) is None:
            return None
        return obj.invited_by.name

    def get_viewer_character_id(self, obj: EventInvitation) -> int | None:
        """The viewer's own character this invitation was sent to, else None.

        Only that character's player is told: for anyone else it would name who wears a face.
        """
        request = self.context.get("request")
        face = obj.target_persona
        if request is None or face is None or not request.user.is_authenticated:
            return None
        entry = acting_entry(request.user, face.character_sheet_id)
        return entry.character_sheet_id if entry is not None else None


class EventGrandeurContributionSerializer(serializers.ModelSerializer):
    contributed_by_name = serializers.CharField(
        source="contributed_by.name", read_only=True, default=None
    )

    class Meta:
        model = EventGrandeurContribution
        fields = [
            "id",
            "category",
            "contributed_by",
            "contributed_by_name",
            "amount_spent",
            "created_at",
        ]
        read_only_fields = fields


class EventModificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventModification
        fields = ["room_description_overlay"]


class EventListSerializer(serializers.ModelSerializer):
    primary_host_name = serializers.SerializerMethodField()
    location_name = serializers.CharField(source="location.objectdb.db_key", read_only=True)
    scheduled_ic_display = IcDateDisplayField(source="scheduled_ic_time")

    class Meta:
        model = Event
        fields = [
            "id",
            "name",
            "description",
            "location",
            "location_name",
            "status",
            "is_public",
            "scheduled_real_time",
            "scheduled_ic_time",
            "scheduled_ic_display",
            "time_phase",
            "primary_host_name",
        ]
        read_only_fields = fields

    def get_primary_host_name(self, obj: Event) -> str | None:
        for host in obj.hosts_cached:
            if host.is_primary and host.persona:
                return host.persona.name
        return None


class EventDetailSerializer(serializers.ModelSerializer):
    hosts = EventHostSerializer(source="hosts_cached", many=True, read_only=True)
    invitations = serializers.SerializerMethodField()
    modification = EventModificationSerializer(read_only=True, allow_null=True)
    grandeur_contributions = EventGrandeurContributionSerializer(
        source="grandeur_contributions_cached", many=True, read_only=True
    )
    grandeur_total_spent = serializers.SerializerMethodField()
    location_name = serializers.CharField(source="location.objectdb.db_key", read_only=True)
    is_host = serializers.SerializerMethodField()
    is_gm = serializers.SerializerMethodField()
    scheduled_ic_display = IcDateDisplayField(source="scheduled_ic_time")

    class Meta:
        model = Event
        fields = [
            "id",
            "name",
            "description",
            "location",
            "location_name",
            "status",
            "is_public",
            "scheduled_real_time",
            "scheduled_ic_time",
            "scheduled_ic_display",
            "time_phase",
            "started_at",
            "ended_at",
            "created_at",
            "updated_at",
            "hosts",
            "invitations",
            "modification",
            "grandeur_contributions",
            "grandeur_total_spent",
            "is_host",
            "is_gm",
        ]
        read_only_fields = fields

    @extend_schema_field(EventInvitationSerializer(many=True))
    def get_invitations(self, obj: Event) -> list[dict]:
        request = self.context.get("request")
        user = request.user if request else None
        signed_in = user is not None and user.is_authenticated
        shown = invitations_shown_to(
            obj.invitations_cached,
            obj.hosts_cached,
            sheet_ids=user.played_character_sheet_ids if signed_in else (),
            is_staff=bool(signed_in and user.is_staff),
            viewer=user if signed_in else None,
        )
        return EventInvitationSerializer(shown, many=True, context=self.context).data

    def get_grandeur_total_spent(self, obj: Event) -> int:
        return sum(row.amount_spent for row in obj.grandeur_contributions_cached)

    def get_is_gm(self, obj: Event) -> bool:
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return False
        return obj.id in self.context.get("viewer_gm_event_ids", set())

    def get_is_host(self, obj: Event) -> bool:
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return False
        persona_ids = self.context.get("persona_ids", set())
        return any(h.persona_id in persona_ids for h in obj.hosts_cached)


class _EventScheduleMixin:
    """Shared validation for event scheduling fields."""

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        when = attrs.get("scheduled_real_time")  # noqa: STRING_LITERAL
        if when is not None and when <= timezone.now():
            msg = "Scheduled time must be in the future."
            raise serializers.ValidationError(msg)
        is_public = attrs.get("is_public")  # noqa: STRING_LITERAL
        if is_public is None:
            is_public = self.instance.is_public if self.instance is not None else True
        if "location" in attrs:  # noqa: STRING_LITERAL
            location = attrs.get("location")  # noqa: STRING_LITERAL
        else:
            location = self.instance.location if self.instance is not None else None
        if not is_public and location is not None and location.is_public:
            # No field name: the page shows this sentence as it is.
            msg = "A private event cannot be held in a publicly-listed room."
            raise serializers.ValidationError(msg)
        return attrs


class EventUpdateSerializer(_EventScheduleMixin, serializers.ModelSerializer):
    """Serializer for updating events. Only mutable fields are writable."""

    class Meta:
        model = Event
        fields = [
            "name",
            "description",
            "is_public",
            "scheduled_real_time",
            "scheduled_ic_time",
            "time_phase",
        ]


class EventInviteSerializer(serializers.Serializer):
    """Serializer for creating invitations."""

    target_type = serializers.ChoiceField(choices=InvitationTargetType.choices)
    target_id = serializers.IntegerField()
    invited_by_persona = serializers.IntegerField(required=False, allow_null=True)


class OrganizationSearchSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class SocietySearchSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class EventCreateSerializer(_EventScheduleMixin, serializers.ModelSerializer):
    """Serializer for creating events. Host is derived from the request."""

    class Meta:
        model = Event
        # The form sends no in-game date: the game clock gives it (``create_event``).
        extra_kwargs = {"scheduled_ic_time": {"required": False}}
        # ``id`` is in the answer: the page opens the new event by it.
        fields = [
            "id",
            "name",
            "description",
            "location",
            "is_public",
            "scheduled_real_time",
            "scheduled_ic_time",
            "time_phase",
        ]
