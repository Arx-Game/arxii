"""Serializers for the secret tab (#1334) — a viewer's known secrets about a character.

Renders a ``SecretKnowledge`` (a held secret) into the tab shape. The fact (``content``) is
always shown — holding the row *is* the fact layer — but any partial-knowledge layer the viewer
hasn't unlocked (``category``, ``consequences``), and any layer the secret itself leaves
unplaced, renders as **"Unknown"** (a first-class state, not a blank).
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from world.secrets.constants import GossipAction, SecretLevel, SecretProvenance

# Runtime import (not TYPE_CHECKING): drf-spectacular calls get_type_hints() on the method
# fields, which evaluates the ``obj: SecretKnowledge`` annotations — they must resolve at runtime.
from world.secrets.models import Secret, SecretCategory, SecretKnowledge

UNKNOWN = "Unknown"


def secret_anchors(secret: Secret) -> list[dict[str, str]]:
    """The recorded acts a secret is the hidden truth behind, as context links (#1573)."""
    anchors: list[dict[str, str]] = []
    if secret.legend_deed_id is not None:
        anchors.append({"kind": "legend", "label": secret.legend_deed.title})
    if secret.mission_deed_id is not None:
        anchors.append({"kind": "mission_deed", "label": "a recorded mission deed"})
    if secret.scene_id is not None:
        label = secret.scene.name or f"scene #{secret.scene_id}"
        anchors.append({"kind": "scene", "label": label})
    return anchors


class KnownSecretSerializer(serializers.Serializer):
    """One known secret, from the viewer's side, with locked layers shown as "Unknown"."""

    id = serializers.IntegerField(source="secret_id", read_only=True)
    level = serializers.CharField(source="secret.get_level_display", read_only=True)
    content = serializers.CharField(source="secret.content", read_only=True)
    provenance = serializers.CharField(source="secret.get_provenance_display", read_only=True)
    found_at = serializers.DateTimeField(read_only=True)
    # #1429 — whether the viewer is a wronged party who may register a grievance (annotated by the
    # viewset via an Exists subquery); drives the "Respond" affordance on the tab.
    can_grieve = serializers.BooleanField(read_only=True, default=False)
    subject = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()
    consequences = serializers.SerializerMethodField()
    author = serializers.SerializerMethodField()
    # #1573 — the recorded act(s) this secret is the hidden truth behind. One secret = one act;
    # the list holds the act's several records (mission deed / public legend / scene) as context
    # links ("the truth behind …"). Empty for an unanchored secret. Shown to the holder only —
    # the serializer renders a SecretKnowledge row, so seeing the anchor already means you know it.
    anchored_to = serializers.SerializerMethodField()

    def get_subject(self, obj: SecretKnowledge) -> str:
        # The face the secret is about, never the character behind a mask (#5403).
        return obj.secret.subject_name

    def get_anchored_to(self, obj: SecretKnowledge) -> list[dict[str, str]]:
        return secret_anchors(obj.secret)

    def get_category(self, obj: SecretKnowledge) -> str:
        secret = obj.secret
        if obj.knows_category and secret.category_id is not None:
            return secret.category.name
        return UNKNOWN

    def get_consequences(self, obj: SecretKnowledge) -> str:
        if obj.knows_consequences and obj.secret.consequences:
            return obj.secret.consequences
        return UNKNOWN

    def get_author(self, obj: SecretKnowledge) -> str:
        persona = obj.secret.author_persona
        return persona.name if persona is not None else "GM/Staff"


class GrievanceOptionSerializer(serializers.Serializer):
    """A preset grievance swing offered to a wronged character (#1429)."""

    id = serializers.IntegerField(read_only=True)
    label = serializers.CharField(read_only=True)
    conflict_points = serializers.IntegerField(read_only=True)


class SecretGrievanceSerializer(serializers.Serializer):
    """Input for a secret-victim registering a grievance (#1429).

    Exactly one of ``option`` or ``custom_points`` is supplied; the view resolves the
    viewing character and enforces victimhood via the service.
    """

    secret = serializers.IntegerField()
    viewer = serializers.IntegerField(help_text="The active (viewing) character's RosterEntry pk.")
    option = serializers.IntegerField(required=False, allow_null=True)
    custom_points = serializers.IntegerField(required=False, allow_null=True, min_value=1)

    def validate(self, attrs: dict) -> dict:
        has_option = attrs.get("option") is not None
        has_custom = attrs.get("custom_points") is not None
        if has_option == has_custom:
            msg = "Provide either an option or custom_points, not both, not neither."
            raise serializers.ValidationError(msg)
        return attrs


class GossipSecretSerializer(serializers.Serializer):
    """A Level-1 secret the viewer holds + could spread, with its heat in this region (#1572)."""

    id = serializers.IntegerField(read_only=True)
    content = serializers.CharField(read_only=True)
    heat = serializers.IntegerField(read_only=True)


class GossipResultSerializer(serializers.Serializer):
    """Outcome of a plant/seek/suppress gossip action (#1572)."""

    success = serializers.BooleanField(read_only=True)
    heat = serializers.IntegerField(read_only=True)
    went_public = serializers.BooleanField(read_only=True)
    # For a successful seek: the overheard rumor's text (null otherwise).
    content = serializers.CharField(read_only=True, allow_null=True)


class GossipActionSerializer(serializers.Serializer):
    """Input for a gossip action: the verb, the active character's RosterEntry pk, and — for
    plant/suppress — the target secret (#1572)."""

    action = serializers.ChoiceField(choices=GossipAction.choices)
    viewer = serializers.IntegerField(help_text="The active (viewing) character's RosterEntry pk.")
    secret = serializers.IntegerField(required=False, help_text="Required for plant/suppress.")

    def validate(self, attrs: dict) -> dict:
        needs_secret = attrs["action"] in (GossipAction.PLANT, GossipAction.SUPPRESS)
        if needs_secret and attrs.get("secret") is None:
            raise serializers.ValidationError({"secret": "Required for plant and suppress."})
        return attrs


class SecretCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = SecretCategory
        fields = ["id", "name", "description"]


class AuthoredSecretSerializer(serializers.ModelSerializer):
    """Staff authoring shape for Secret (#3266). Provenance is fixed server-side."""

    level_display = serializers.CharField(source="get_level_display", read_only=True)
    provenance_display = serializers.CharField(source="get_provenance_display", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True, default=None)
    is_act_anchored = serializers.BooleanField(read_only=True)
    about_persona_name = serializers.CharField(
        source="about_persona.name", read_only=True, default=None
    )
    story_title = serializers.CharField(source="story.title", read_only=True, default=None)

    class Meta:
        model = Secret
        fields = [
            "id",
            "subject_sheet",
            "level",
            "level_display",
            "category",
            "category_name",
            "content",
            "consequences",
            "subject_aware",
            "provenance",
            "provenance_display",
            "is_act_anchored",
            "about_persona",
            "about_persona_name",
            "story",
            "story_title",
            "created_date",
            "updated_date",
        ]
        read_only_fields = ["provenance", "created_date", "updated_date"]

    def create(self, validated_data: dict) -> Secret:
        from world.secrets.services import SecretError, author_secret  # noqa: PLC0415

        try:
            secret = author_secret(
                subject_sheet=validated_data["subject_sheet"],
                provenance=SecretProvenance.GM_AUTHORED,
                level=validated_data.get("level", SecretLevel.UNCOMMON_KNOWLEDGE),
                content=validated_data.get("content", ""),
                category=validated_data.get("category"),
                consequences=validated_data.get("consequences", ""),
                subject_aware=validated_data.get("subject_aware", True),
                author_persona=None,
            )
        except SecretError as exc:
            raise serializers.ValidationError(exc.user_message) from exc
        links = {k: validated_data[k] for k in ("about_persona", "story") if k in validated_data}
        if links:
            for field, value in links.items():
                setattr(secret, field, value)
            secret.save(update_fields=[*links, "updated_date"])
        return secret

    def update(self, instance: Secret, validated_data: dict) -> Secret:
        validated_data.pop("subject_sheet", None)  # subject is immutable after mint
        for field, value in validated_data.items():
            setattr(instance, field, value)
        try:
            instance.full_clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict or exc.messages) from exc
        instance.save()
        return instance
