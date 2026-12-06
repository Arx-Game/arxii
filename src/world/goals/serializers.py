"""Serializers for the goals system API."""

from rest_framework import serializers

from world.goals.constants import GOAL_TITLE_MAX_LENGTH, MIN_ACTIVE_GOAL_POINTS
from world.goals.models import CharacterGoal, GoalJournal
from world.secrets.entry_visibility_serializers import (
    VISIBILITY_FIELDS,
    EntryVisibilityInputMixin,
    EntryVisibilityOutputMixin,
)


class CharacterGoalSerializer(EntryVisibilityOutputMixin, serializers.ModelSerializer):
    """Serializer for CharacterGoal records, as the goal's own player reads them.

    Carries who can see the goal (#5381); ``secret_level`` needs
    ``context["rumor_levels"]`` (see ``EntryVisibilityOutputMixin``).
    """

    class Meta:
        model = CharacterGoal
        fields = [
            "id",
            "title",
            "description",
            "ordinal",
            "points",
            "status",
            *VISIBILITY_FIELDS,
            "completed_at",
            "updated_at",
        ]
        read_only_fields = fields


class GoalInputSerializer(EntryVisibilityInputMixin):
    """
    One active goal in the update request (#5381).

    ``id`` names a goal the character already holds, changed in place; a row with
    none is a new goal. Whether the ``id`` is the character's own, and whether the
    points fit the character's total and limit for one goal, is checked by
    ``world.goals.services.set_character_goals``, which knows the character. The four
    visibility fields are optional: a row that sends none keeps the visibility its goal
    has.
    """

    id = serializers.IntegerField(required=False, allow_null=True, default=None)
    title = serializers.CharField(max_length=GOAL_TITLE_MAX_LENGTH)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    points = serializers.IntegerField(min_value=MIN_ACTIVE_GOAL_POINTS)


class CharacterGoalUpdateSerializer(serializers.Serializer):
    """
    Serializer for setting a character's active goals at once.

    The total and the limit for one goal depend on the character's cards, so the
    points are checked in the service (``validate_goal_points``), not here.
    """

    goals = GoalInputSerializer(many=True)


class GoalJournalSerializer(serializers.ModelSerializer):
    """Serializer for GoalJournal records."""

    goal_title = serializers.CharField(
        source="goal.title", read_only=True, allow_null=True, default=None
    )

    class Meta:
        model = GoalJournal
        fields = [
            "id",
            "goal",
            "goal_title",
            "title",
            "content",
            "is_public",
            "xp_awarded",
            "created_at",
        ]
        read_only_fields = ["id", "xp_awarded", "created_at"]


class PublicGoalJournalSerializer(serializers.ModelSerializer):
    """A public journal entry as another player reads it (#5381).

    The entry's text is public because its writer chose that. The goal it records
    progress on keeps its own visibility, so this serializer names no goal (neither id
    nor title); the writer's own list uses ``GoalJournalSerializer``.
    """

    class Meta:
        model = GoalJournal
        fields = ["id", "title", "content", "is_public", "xp_awarded", "created_at"]
        read_only_fields = fields


class GoalJournalCreateSerializer(serializers.ModelSerializer):
    """
    Serializer for creating a new journal entry.

    ``goal`` is one of the writing character's own goals: the view passes that
    character's goals as ``goal_queryset`` in the context, so another character's
    goal is refused as an unknown id.
    """

    goal = serializers.PrimaryKeyRelatedField(
        queryset=CharacterGoal.objects.none(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = GoalJournal
        fields = ["goal", "title", "content", "is_public"]

    def get_fields(self) -> dict[str, serializers.Field]:
        fields = super().get_fields()
        goal_queryset = self.context.get("goal_queryset")
        if goal_queryset is not None:
            fields["goal"].queryset = goal_queryset
        return fields
