"""Serializers for the web API."""

from allauth.account.models import EmailAddress
from django.conf import settings
from evennia.accounts.models import AccountDB
from rest_framework import serializers

from evennia_extensions.models import PageBackground
from web.api.character_type import derive_character_type
from world.roster.models import RosterApplication, RosterEntry
from world.roster.serializers import CharacterSlotsSerializer, MyRosterEntrySerializer
from world.roster.services.gallery import portrait_url
from world.roster.services.slots import character_slots
from world.roster.types import CharacterSlots
from world.scenes.models import Persona

# The payload context key build_account_payload_context fills (#3996).
CHARACTER_SLOTS_CONTEXT_KEY = "character_slots"


class PageBackgroundSerializer(serializers.Serializer):
    """Serialize a page-background slot for the public read endpoint."""

    slot = serializers.CharField()
    art_url = serializers.SerializerMethodField()

    def get_art_url(self, obj: PageBackground) -> str | None:
        return obj.art.cloudinary_url if obj.art_id else None


class PatchNoteSerializer(serializers.Serializer):
    """One released version on the public patch notes page (#6241)."""

    version = serializers.CharField()
    published_at = serializers.DateTimeField()
    text = serializers.CharField()


class PersonaPayloadSerializer(serializers.ModelSerializer):
    """Persona entry inside the account payload's available_characters."""

    display_name = serializers.SerializerMethodField()

    def get_display_name(self, obj: Persona) -> str:
        # Currently identical to name; reserved for future formatting (color codes, titles, etc.)
        return obj.name

    class Meta:
        model = Persona
        fields = ["id", "name", "persona_type", "display_name"]


class AvailableCharacterSerializer(serializers.Serializer):
    """An entry in the account payload's available_characters list.

    Input: a RosterEntry. Context must provide `puppeted_character_ids: set[int]`.
    """

    id = serializers.SerializerMethodField()
    # `id` is the character's; a browser tab remembers the roster entry (#3479).
    roster_entry_id = serializers.IntegerField(source="pk", read_only=True)
    name = serializers.SerializerMethodField()
    portrait_url = serializers.SerializerMethodField()
    character_type = serializers.SerializerMethodField()
    roster_status = serializers.CharField(source="roster.roster_type", read_only=True)
    personas = serializers.SerializerMethodField()
    last_location = serializers.SerializerMethodField()
    currently_puppeted_in_session = serializers.SerializerMethodField()

    def get_id(self, obj: RosterEntry) -> int:
        return obj.character_sheet.character.id

    def get_name(self, obj: RosterEntry) -> str:
        return obj.character_sheet.character.key

    def get_portrait_url(self, obj: RosterEntry) -> str | None:
        """The worn look's cropped URL (#4151), or None."""
        return portrait_url(obj)

    def get_character_type(self, obj: RosterEntry) -> str:
        return derive_character_type(obj.character_sheet.character)

    def get_personas(self, obj: RosterEntry) -> list[dict]:
        return PersonaPayloadSerializer(obj.character_sheet.cached_payload_personas, many=True).data

    def get_last_location(self, obj: RosterEntry) -> dict | None:
        location = obj.character_sheet.character.location
        if location is None:
            return None
        return {"id": location.id, "name": location.key}

    def get_currently_puppeted_in_session(self, obj: RosterEntry) -> bool:
        puppeted_ids = self.context.get("puppeted_character_ids", set())
        return obj.character_sheet.character.id in puppeted_ids


class PendingApplicationSerializer(serializers.ModelSerializer):
    """Pending RosterApplication entry for the account payload."""

    # RosterApplication.character is a CharacterSheet (#2608, ObjectDB FK audit) —
    # walk to the ObjectDB via .character for the id/key ObjectDB itself carries.
    character_id = serializers.IntegerField(source="character.character.id", read_only=True)
    character_name = serializers.CharField(source="character.character.key", read_only=True)

    class Meta:
        model = RosterApplication
        fields = ["id", "character_id", "character_name", "status", "applied_date"]


class AccountPlayerSerializer(serializers.ModelSerializer):
    """Serialize an authenticated account for the /api/user/ endpoint.

    REQUIRED CONTEXT (built by `web.api.payload_helpers.build_account_payload_context`):
        - active_entries: list[RosterEntry] — prefetched ACTIVE roster entries
        - pending_applications: list[RosterApplication] — prefetched pending apps
        - puppeted_character_ids: set[int] — currently puppeted character ObjectDB ids

    If context is missing, `available_characters` and `pending_applications`
    silently return empty lists. Always construct via the helper, including
    in tests::

        from web.api.payload_helpers import build_account_payload_context
        data = AccountPlayerSerializer(
            account, context=build_account_payload_context(account)
        ).data
    """

    display_name = serializers.CharField(
        source="player_data.display_name",
        read_only=True,
    )
    email_verified = serializers.SerializerMethodField()
    can_create_characters = serializers.SerializerMethodField()
    character_slots = serializers.SerializerMethodField()
    is_staff = serializers.BooleanField(read_only=True)
    is_gm = serializers.SerializerMethodField()
    is_guide = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()
    available_characters = serializers.SerializerMethodField()
    pending_applications = serializers.SerializerMethodField()
    selected_entry_id = serializers.SerializerMethodField()
    selected_entry = serializers.SerializerMethodField()

    def get_email_verified(self, obj):
        """Check if user's primary email is verified."""
        try:
            email_address = EmailAddress.objects.get(user=obj, primary=True)
            return email_address.verified
        except EmailAddress.DoesNotExist:
            return False

    def _slots(self, obj) -> CharacterSlots:
        # The payload context computes the ledger once; a context that names it
        # as None is an account with no PlayerData yet (nothing held, baseline
        # total), distinct from a caller that built no context at all.
        if CHARACTER_SLOTS_CONTEXT_KEY in self.context:
            slots = self.context[CHARACTER_SLOTS_CONTEXT_KEY]
            if slots is not None:
                return slots
            return CharacterSlots(
                total=settings.CHARACTER_SLOTS_BASELINE,
                used=0,
                activity_total=1,
                activity_used=0,
                holders=[],
            )
        return character_slots(obj)

    def get_can_create_characters(self, obj) -> bool:
        """Verified email and a free character slot (#3996)."""
        return obj.player_data.can_apply_for_characters() and self._slots(obj).has_free_slot

    def get_character_slots(self, obj) -> dict:
        """The account's slot ledger (#3996); ``total`` is null for exempt staff."""
        return CharacterSlotsSerializer(self._slots(obj)).data

    def get_is_gm(self, obj) -> bool:
        """Whether this account has a GMProfile (#2004)."""
        from world.gm.models import GMProfile  # noqa: PLC0415

        try:
            obj.gm_profile  # noqa: B018 - side effect: triggers reverse OneToOne lookup
        except GMProfile.DoesNotExist:
            return False
        return True

    def get_is_guide(self, obj) -> bool:
        """Whether this account is an active Guide (#4418)."""
        from world.gm.models import GuideProfile  # noqa: PLC0415

        try:
            return obj.guide_profile.is_active
        except GuideProfile.DoesNotExist:
            return False

    def get_avatar_url(self, obj):
        """Get player's avatar URL if available."""
        return obj.player_data.avatar_url

    def get_available_characters(self, _obj) -> list[dict]:
        """List of ACTIVE-roster characters playable by this account.

        Reads prefetched `active_entries` from serializer context. Build the
        context via `web.api.payload_helpers.build_account_payload_context`.
        """
        entries = self.context.get("active_entries", [])
        return AvailableCharacterSerializer(
            entries,
            many=True,
            context={
                "puppeted_character_ids": self.context.get("puppeted_character_ids", set()),
            },
        ).data

    def get_pending_applications(self, _obj) -> list[dict]:
        """Account's pending RosterApplications (from prefetched context)."""
        apps = self.context.get("pending_applications", [])
        return PendingApplicationSerializer(apps, many=True).data

    def get_selected_entry_id(self, obj) -> int | None:
        """The account's durable character selection (#3412 state 2.5).

        Selection is not presence — this is just the persisted fact, read
        off `PlayerData.selected_entry_id` with no lifecycle/session/
        puppeting side effects.
        """
        try:
            return obj.player_data.selected_entry_id
        except AttributeError:
            return None

    def get_selected_entry(self, _obj) -> dict | None:
        """Minimal display fields for the selected entry (from prefetched
        context) — reuses `MyRosterEntrySerializer`, no new media plumbing."""
        entry = self.context.get("selected_entry")
        if entry is None:
            return None
        return MyRosterEntrySerializer(entry).data

    class Meta:
        model = AccountDB
        fields = [
            "id",
            "username",
            "display_name",
            "last_login",
            "email",
            "email_verified",
            "can_create_characters",
            "character_slots",
            "is_staff",
            "is_gm",
            "is_guide",
            "avatar_url",
            "available_characters",
            "pending_applications",
            "selected_entry_id",
            "selected_entry",
        ]


class AccountSecuritySettingsSerializer(serializers.Serializer):
    """The account's own security switches (#3591). One field for now."""

    block_telnet_login_with_2fa = serializers.BooleanField()
