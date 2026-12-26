"""Serializers for the consent API."""

from rest_framework import serializers

from world.consent.models import (
    SocialConsentBlacklist,
    SocialConsentCategory,
    SocialConsentCategoryRule,
    SocialConsentPreference,
    SocialConsentWhitelist,
)
from world.consent.services import ModeNotOfferedError, check_mode_offered
from world.roster.serializers.tenures import ListedTenureField
from world.scenes.models import Persona


class SocialConsentCategorySerializer(serializers.ModelSerializer):
    """Read-only serializer for social consent categories.

    Exposes ``parent`` and ``default_mode`` (#2170) so the frontend can render the category
    tree (nested by ``parent``) and show each group's own default; ``parent=None`` marks
    a root group like "All Antagonism".
    """

    action_templates = serializers.SerializerMethodField()

    class Meta:
        model = SocialConsentCategory
        fields = (
            "id",
            "key",
            "name",
            "description",
            "display_order",
            "parent",
            "default_mode",
            "asks_before_acting",
            "action_templates",
        )
        read_only_fields = fields

    def get_action_templates(self, obj: SocialConsentCategory) -> list[str]:
        """Return the names of action templates tagged with this category."""
        return list(obj.action_templates.values_list("name", flat=True))


class SocialConsentPreferenceSerializer(serializers.ModelSerializer):
    """Serializer for per-tenure social consent preferences."""

    class Meta:
        model = SocialConsentPreference
        fields = ("id", "tenure", "allow_social_actions")
        read_only_fields = ("id",)

    def validate(self, attrs: dict) -> dict:
        """Ensure the referenced tenure belongs to the requesting player.

        On create, ``tenure`` is required and must belong to the requesting player.
        On update (instance already set), the existing tenure is used and not
        re-validated (tenure is effectively immutable after creation).
        """
        request = self.context.get("request")
        is_create = self.instance is None
        if request is not None and hasattr(request.user, "player_data"):
            tenure = attrs.get("tenure")
            if is_create and tenure is None:
                raise serializers.ValidationError(
                    {"tenure": "tenure is required when creating a preference."}
                )
            if tenure is not None:
                player_data = request.user.player_data
                if tenure.player_data_id != player_data.pk:
                    raise serializers.ValidationError(
                        {"tenure": "You may only manage preferences for your own tenures."}
                    )
        return attrs


class SocialConsentCategoryRuleSerializer(serializers.ModelSerializer):
    """Serializer for per-category consent rules."""

    class Meta:
        model = SocialConsentCategoryRule
        fields = ("id", "preference", "category", "mode")
        read_only_fields = ("id",)
        # A POST sets the category's one rule, whether or not it has a row (#5839), so the
        # framework's "must make a unique set" refusal does not apply.
        validators = []

    def validate(self, attrs: dict) -> dict:
        """Ensure the referenced preference belongs to the requesting player."""
        request = self.context.get("request")
        if request is not None and hasattr(request.user, "player_data"):
            preference = attrs.get("preference")
            if preference is not None:
                player_data = request.user.player_data
                if preference.tenure.player_data_id != player_data.pk:
                    raise serializers.ValidationError(
                        {"preference": "You may only manage rules for your own preferences."}
                    )
        # An edit never moves a rule to another category, so the row's own is the one checked.
        category = attrs["category"] if self.instance is None else self.instance.category
        mode = attrs.get("mode")
        if mode is not None:
            try:
                check_mode_offered(category, mode)
            except ModeNotOfferedError as exc:
                raise serializers.ValidationError({"mode": exc.user_message}) from exc
        return attrs


class SocialConsentWhitelistSerializer(serializers.ModelSerializer):
    """Serializer for consent whitelist entries."""

    allowed_tenure_name = serializers.SerializerMethodField()
    allowed_tenure = ListedTenureField(required=False, allow_null=True)
    allowed_persona = serializers.PrimaryKeyRelatedField(
        queryset=Persona.objects.all(), required=False
    )

    class Meta:
        model = SocialConsentWhitelist
        fields = (
            "id",
            "owner_tenure",
            "allowed_tenure",
            "allowed_tenure_name",
            "allowed_persona",
            "category",
            "added_at",
        )
        read_only_fields = ("id", "allowed_tenure_name", "added_at")
        # The add is idempotent, and a uniqueness refusal would have to name the row.
        validators: list = []

    def get_allowed_tenure_name(self, obj: SocialConsentWhitelist) -> str:
        return obj.shown_as(obj.allowed_tenure.display_name)

    def to_representation(self, instance: SocialConsentWhitelist) -> dict:
        """The tenure is sent only for a character's own face (#5403): any other face's
        tenure would say which character is behind it."""
        data = super().to_representation(instance)
        own = instance.allowed_tenure.roster_entry.character_sheet.primary_persona
        if instance.allowed_persona_id != own.pk:
            data["allowed_tenure"] = None
        return data

    def validate(self, attrs: dict) -> dict:
        """Ensure the owner_tenure belongs to the requesting player, and a face is named."""
        if attrs.get("allowed_tenure") is None and attrs.get("allowed_persona") is None:
            raise serializers.ValidationError({"allowed_tenure": "This field is required."})
        request = self.context.get("request")
        if request is not None and hasattr(request.user, "player_data"):
            owner_tenure = attrs.get("owner_tenure")
            if owner_tenure is not None:
                player_data = request.user.player_data
                if owner_tenure.player_data_id != player_data.pk:
                    raise serializers.ValidationError(
                        {
                            "owner_tenure": (
                                "You may only manage whitelist entries for your own tenures."
                            )
                        }
                    )
        return attrs


class SocialConsentBlacklistSerializer(serializers.ModelSerializer):
    """Serializer for consent antagonism-blacklist entries (#1698)."""

    blocked_tenure_name = serializers.SerializerMethodField()
    blocked_tenure = ListedTenureField(required=False, allow_null=True)
    blocked_persona = serializers.PrimaryKeyRelatedField(
        queryset=Persona.objects.all(), required=False
    )

    class Meta:
        model = SocialConsentBlacklist
        fields = (
            "id",
            "owner_tenure",
            "blocked_tenure",
            "blocked_tenure_name",
            "blocked_persona",
            "category",
            "added_at",
        )
        read_only_fields = ("id", "blocked_tenure_name", "added_at")
        # The add is idempotent, and a uniqueness refusal would have to name the row.
        validators: list = []

    def get_blocked_tenure_name(self, obj: SocialConsentBlacklist) -> str:
        return obj.shown_as(obj.blocked_tenure.display_name)

    def to_representation(self, instance: SocialConsentBlacklist) -> dict:
        """The tenure is sent only for a character's own face (#5403): any other face's
        tenure would say which character is behind it."""
        data = super().to_representation(instance)
        own = instance.blocked_tenure.roster_entry.character_sheet.primary_persona
        if instance.blocked_persona_id != own.pk:
            data["blocked_tenure"] = None
        return data

    def validate(self, attrs: dict) -> dict:
        """Ensure the owner_tenure belongs to the requesting player, and a face is named."""
        if attrs.get("blocked_tenure") is None and attrs.get("blocked_persona") is None:
            raise serializers.ValidationError({"blocked_tenure": "This field is required."})
        request = self.context.get("request")
        if request is not None and hasattr(request.user, "player_data"):
            owner_tenure = attrs.get("owner_tenure")
            if owner_tenure is not None:
                player_data = request.user.player_data
                if owner_tenure.player_data_id != player_data.pk:
                    raise serializers.ValidationError(
                        {
                            "owner_tenure": (
                                "You may only manage blacklist entries for your own tenures."
                            )
                        }
                    )
        return attrs


class SocialConsentPreferenceDefaultSerializer(serializers.Serializer):
    """Read-only serializer for the synthesized for-tenure default response."""

    tenure = serializers.IntegerField()
    allow_social_actions = serializers.BooleanField()
