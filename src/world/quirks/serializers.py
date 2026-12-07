"""Serializers for the quirks API (#5381)."""

from rest_framework import serializers

from world.goals.models import GoalJournal
from world.quirks.constants import QUIRK_NAME_MAX_LENGTH, QuirkKind, QuirkStatus
from world.quirks.models import Quirk, TaggedCheck
from world.secrets.entry_visibility_serializers import (
    VISIBILITY_FIELDS,
    EntryVisibilityInputMixin,
    EntryVisibilityOutputMixin,
)


class QuirkSerializer(EntryVisibilityOutputMixin, serializers.ModelSerializer):
    """One like or struggle, as its own player reads it."""

    class Meta:
        model = Quirk
        fields = [
            "id",
            "kind",
            "name",
            "description",
            "status",
            *VISIBILITY_FIELDS,
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class QuirkListSerializer(serializers.Serializer):
    """The response of the list endpoint: the character's likes and struggles."""

    quirks = QuirkSerializer(many=True)


class QuirkCreateSerializer(EntryVisibilityInputMixin):
    """A new like or struggle."""

    kind = serializers.ChoiceField(choices=QuirkKind.choices)
    name = serializers.CharField(max_length=QUIRK_NAME_MAX_LENGTH)
    description = serializers.CharField(required=False, allow_blank=True, default="")


class QuirkUpdateSerializer(EntryVisibilityInputMixin):
    """A change to one quirk: any of its words, its status and who can see it.

    A field left out keeps what the quirk has. The kind is not changed: a like does not
    become a struggle.
    """

    name = serializers.CharField(max_length=QUIRK_NAME_MAX_LENGTH, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    status = serializers.ChoiceField(choices=QuirkStatus.choices, required=False)


class ReveriesSerializer(serializers.Serializer):
    """How many reveries the active character holds and the most they may hold."""

    held = serializers.IntegerField()
    limit = serializers.IntegerField()


class TaggedCheckSerializer(serializers.ModelSerializer):
    """One use of an entry, as its record lists it (#5381 ruling 16): what it was about,
    the scene, the check and its result where there was a roll, and the player's note.

    A tag on an interaction with no roll has no check and no result. The entries are named
    as they read now. The check is named from ``TaggedCheck.rolled_check``: the record's
    own check, because a cast in a scene and a mission step store no roll, and the stored
    roll's check where the record names none.
    """

    goal_title = serializers.CharField(source="goal.title", read_only=True, default=None)
    quirk_name = serializers.CharField(source="quirk.name", read_only=True, default=None)
    quirk_kind = serializers.CharField(source="quirk.kind", read_only=True, default=None)
    scene_id = serializers.IntegerField(source="interaction.scene_id", read_only=True, default=None)
    scene_name = serializers.CharField(
        source="interaction.scene.name", read_only=True, default=None
    )
    check_name = serializers.CharField(source="rolled_check.name", read_only=True, default=None)
    outcome_name = serializers.CharField(source="outcome.name", read_only=True, default=None)
    success_level = serializers.IntegerField(
        source="outcome.success_level", read_only=True, default=None
    )

    class Meta:
        model = TaggedCheck
        fields = [
            "id",
            "goal",
            "goal_title",
            "quirk",
            "quirk_name",
            "quirk_kind",
            "interaction",
            "scene_id",
            "scene_name",
            "check_name",
            "outcome_name",
            "success_level",
            "goal_bonus",
            "reverie_spent",
            "note",
            "created_at",
        ]
        read_only_fields = fields


class TaggedCheckNoteSerializer(serializers.Serializer):
    """The one thing a player writes on a record: their note."""

    note = serializers.CharField(allow_blank=True, trim_whitespace=False)


class QuirkJournalSerializer(serializers.ModelSerializer):
    """One journal entry about a like or a struggle, as its own player reads it (#5381).

    The entry is a goal journal entry (``GoalJournal``); the quirk it is about is read
    through its ``QuirkJournalLink``. The quirk is named as it reads now.
    """

    quirk = serializers.IntegerField(source="quirk_link.quirk_id", read_only=True)
    quirk_name = serializers.CharField(source="quirk_link.quirk.name", read_only=True)
    # A plain string, as ``TaggedCheckSerializer.quirk_kind`` is: a ``QuirkKind`` value.
    quirk_kind = serializers.CharField(source="quirk_link.quirk.kind", read_only=True)

    class Meta:
        model = GoalJournal
        fields = [
            "id",
            "quirk",
            "quirk_name",
            "quirk_kind",
            "title",
            "content",
            "is_public",
            "xp_awarded",
            "created_at",
        ]
        read_only_fields = fields


class QuirkJournalCreateSerializer(serializers.ModelSerializer):
    """A new journal entry about one of the writing character's likes or struggles.

    ``quirk`` is one of the character's own: the view passes that character's quirks as
    ``quirk_queryset`` in the context, so another character's quirk is refused as an
    unknown id, the way ``GoalJournalCreateSerializer`` treats a goal.
    """

    quirk = serializers.PrimaryKeyRelatedField(queryset=Quirk.objects.none())

    class Meta:
        model = GoalJournal
        fields = ["quirk", "title", "content", "is_public"]

    def get_fields(self) -> dict[str, serializers.Field]:
        fields = super().get_fields()
        quirk_queryset = self.context.get("quirk_queryset")
        if quirk_queryset is not None:
            fields["quirk"].queryset = quirk_queryset
        return fields
