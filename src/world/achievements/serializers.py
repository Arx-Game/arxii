"""DRF serializers for achievements system."""

from rest_framework import serializers

from world.achievements.models import (
    Achievement,
    AchievementReward,
    CharacterAchievement,
    Discovery,
    PersonaTitle,
    StatTracker,
)
from world.roster.models import RosterTenure


class AchievementRewardSerializer(serializers.ModelSerializer):
    """Serializer for achievement rewards."""

    reward_type = serializers.CharField(source="reward.reward_type", read_only=True)
    reward_key = serializers.CharField(source="reward.key", read_only=True)
    reward_name = serializers.CharField(source="reward.name", read_only=True)

    class Meta:
        model = AchievementReward
        fields = ["id", "reward_type", "reward_key", "reward_name", "reward_value"]
        read_only_fields = fields


class DiscoverySerializer(serializers.ModelSerializer):
    """Serializer for discovery records."""

    discoverer_names = serializers.SerializerMethodField()
    shared = serializers.SerializerMethodField()

    class Meta:
        model = Discovery
        fields = ["discovered_at", "discoverer_names", "shared"]
        read_only_fields = fields

    def get_shared(self, obj: Discovery) -> bool:
        """True iff this was a simultaneous group discovery (#3063).

        ``shared_with_tenures`` non-empty is the whole rule -- the primary
        ``discovered_by_tenure`` FK is bookkeeping in the group case (it had
        to point somewhere), never a display privilege. Every group
        participant must read identically as "shared"; do not special-case
        ``discovered_by_tenure`` here.
        """
        return obj.shared_with_tenures.exists()

    def get_discoverer_names(self, obj: Discovery) -> list[str]:
        """The names of the faces that discovered this achievement (#5403).

        A row made before the faces were recorded names the characters of the primary
        (``discovered_by_tenure``) and shared (``shared_with_tenures``) tenures.
        """
        faces = sorted(obj.discoverer_faces.all(), key=lambda face: face.pk)
        if faces:
            return [face.name for face in faces]
        shared_ids = obj.shared_with_tenures.values_list("id", flat=True)
        tenure_ids = [obj.discovered_by_tenure_id, *shared_ids]
        tenures = RosterTenure.objects.filter(id__in=tenure_ids).select_related(
            "roster_entry__character_sheet__character"
        )
        return [
            tenure.roster_entry.character_sheet.character.db_key
            for tenure in tenures
            if tenure.roster_entry_id is not None
        ]


class AchievementSerializer(serializers.ModelSerializer):
    """Full serializer for achievement detail view."""

    rewards = AchievementRewardSerializer(source="cached_rewards", many=True, read_only=True)
    discovery = DiscoverySerializer(read_only=True, allow_null=True)

    class Meta:
        model = Achievement
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "icon",
            "notification_level",
            "discovery",
            "rewards",
        ]
        read_only_fields = fields


class AchievementListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for achievement list view."""

    class Meta:
        model = Achievement
        fields = ["id", "name", "slug", "icon", "notification_level"]
        read_only_fields = fields


class CharacterAchievementSerializer(serializers.ModelSerializer):
    """Serializer for character achievement records."""

    achievement = AchievementSerializer(read_only=True)
    is_discoverer = serializers.SerializerMethodField()

    class Meta:
        model = CharacterAchievement
        fields = ["id", "achievement", "earned_at", "is_discoverer"]
        read_only_fields = fields

    def get_is_discoverer(self, obj: CharacterAchievement) -> bool:
        """Return True if the character's earning tenure was a discoverer (#3055)."""
        return obj.is_discoverer()


class PersonaTitleSerializer(serializers.ModelSerializer):
    """Serializer for an earned, displayable character title (#1522, #3466).

    Cosmetic display only — the mechanical reward attaches to the achievement, not here.
    ``title`` reads ``display_name`` so it works for both branches (an authored TITLE
    ``RewardDefinition`` or a deed's own name); ``reward_key`` is null on the deed branch,
    since there is no ``RewardDefinition`` to key by.
    """

    title = serializers.CharField(source="display_name", read_only=True)
    reward_key = serializers.SerializerMethodField()

    class Meta:
        model = PersonaTitle
        fields = ["id", "title", "reward_key", "earned_at"]
        read_only_fields = fields

    def get_reward_key(self, obj: PersonaTitle) -> str | None:
        return obj.reward.key if obj.reward_id else None


class StatTrackerSerializer(serializers.ModelSerializer):
    """Serializer for stat tracker records."""

    stat_key = serializers.CharField(source="stat.key", read_only=True)
    stat_name = serializers.CharField(source="stat.name", read_only=True)

    class Meta:
        model = StatTracker
        fields = ["stat_key", "stat_name", "value", "updated_at"]
        read_only_fields = fields
