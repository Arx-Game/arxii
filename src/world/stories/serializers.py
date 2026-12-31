from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, cast

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Max, Prefetch, Q, QuerySet
from drf_spectacular.utils import extend_schema_field
from evennia.objects.models import ObjectDB
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail

from evennia_extensions.models import RoomProfile
from web.api.permissions import account_may_play
from world.character_sheets.models import CharacterSheet
from world.character_sheets.types import LifecycleState
from world.events.models import Event
from world.events.services import may_hold_event_in, validate_location_gap
from world.events.types import EventError
from world.gm.constants import GMTableStatus
from world.gm.models import GMProfile, GMTable
from world.gm.serializers import GMProfileSerializer
from world.gm.services import cap_for_profile, check_level_refusal, gm_max_risk
from world.items.models import ItemInstance
from world.missions.models import MissionOption, MissionTemplate
from world.scenes.models import Persona
from world.societies.constants import ImpactTier, RenownRisk
from world.societies.models import Organization, Society
from world.standoffs.serializers import (
    PlacementFieldsMixin,
    pop_placement_rows,
    save_placement_rows,
)
from world.stories.constants import (
    AssistantClaimStatus,
    BeatKind,
    BeatOutcome,
    BeatPredicateType,
    ClimaxScope,
    CrossoverInviteStatus,
    CustodyClearanceStatus,
    CustodyScope,
    ProgressStatus,
    SessionRequestStatus,
    StakeResolutionColumn,
    StakeRewardSink,
    StakeSubjectKind,
    StoryGMOfferStatus,
    StoryMaturity,
    StoryOwner,
)
from world.stories.exceptions import (
    MaturityPromotionError,
    StoryGMOfferError,
    StoryGMOfferWaitingError,
)
from world.stories.models import (
    AggregateBeatContribution,
    AssistantGMClaim,
    Beat,
    BeatCompletion,
    BeatOpponentLine,
    BeatStagedBattle,
    BeatStagedBattleUnit,
    BeatStagedTemplate,
    CanonReview,
    Chapter,
    CrossoverInvite,
    CustodyClearance,
    Episode,
    EpisodeProgressionRequirement,
    EpisodeResolution,
    EpisodeScene,
    Era,
    GlobalStoryProgress,
    GroupStoryProgress,
    GroupStoryRequest,
    RiskCalibration,
    SessionRequest,
    Stake,
    StakeContractActivation,
    StakeOutcome,
    StakeResolution,
    StakeRewardLine,
    StakeTemplate,
    Story,
    StoryFeedback,
    StoryGMOffer,
    StoryNote,
    StoryParticipation,
    StoryProgress,
    StoryProtectedSubject,
    TableBulletinPost,
    TableBulletinReply,
    Transition,
    TransitionRequiredOutcome,
    TreasuredSignoff,
    TrustCategory,
    TrustCategoryFeedbackRating,
)
from world.stories.permissions import beats_seen_by, user_leads_story, user_owns_or_leads_story
from world.stories.services.participation import may_contribute_to_beat
from world.stories.types import (
    AnyStoryProgress,
    ConnectionType,
    RoutingReport,
    StoryLogBeatEntry,
    StoryLogEpisodeEntry,
)

if TYPE_CHECKING:
    from web.api.mixins import ActingPersonaMixin

_STAKES_LOCKED_MESSAGE = "This beat's stakes contract is locked by an open activation."
_REQUEST_CONTEXT_REQUIRED_MESSAGE = "Request context is required."

# Sentinel distinguishing "the client omitted this field" from an explicit
# ``None`` -- used for BeatSerializer's ``staged_battle`` where ``None`` is a
# legal value (delete the staged battle) so it cannot double as "omitted".
_UNSET = object()


def _custody_blocked_message(verdict: Any) -> str:
    """Disclosure-safe custody-block message (#2001 Task 4).

    Shared by StakeSerializer and StakeResolutionSerializer's custody gates.
    Never the protecting story's title or notes (ADR-0033-style disclosure
    posture) — only the custodian GM's username, or a staff-routed fallback
    when the protecting story is orphaned (no primary_table/GM to name).
    """
    if verdict.custodian_gm_username:
        return (
            "This subject is under another story's custody — request clearance "
            f"from GM {verdict.custodian_gm_username}."
        )
    return (
        "This subject is under another story's custody — request clearance "
        "from the story's GM via staff."
    )


# ---------------------------------------------------------------------------
# Wave 6: Era lifecycle serializer
# ---------------------------------------------------------------------------


class EraSerializer(serializers.ModelSerializer):
    """Full serializer for Era — includes read-only story_count context field."""

    story_count = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Era
        fields = [
            "id",
            "name",
            "display_name",
            "season_number",
            "description",
            "status",
            "activated_at",
            "concluded_at",
            "created_at",
            "story_count",
        ]
        read_only_fields = ["id", "activated_at", "concluded_at", "created_at", "story_count"]

    def get_story_count(self, obj: Era) -> int:
        """Return the number of Story records whose created_in_era matches this era.

        Reads from the ``story_count`` annotation added by EraViewSet.queryset
        (``Count("stories_created_in_era")``). Falls back to a direct query only
        when the annotation is absent (e.g. in non-viewset serializer calls).
        """
        # Suppression justified: queryset annotation probe; absent outside the annotating viewset.
        annotated = getattr(obj, "story_count", None)  # noqa: GETATTR_LITERAL
        if annotated is not None:
            return int(annotated)
        return Story.objects.filter(created_in_era=obj).count()


class StoryListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for story list views"""

    owners_count = serializers.IntegerField(source="owners.count", read_only=True)
    active_gms_count = serializers.IntegerField(
        source="active_gms.count",
        read_only=True,
    )
    # Counted by the list query (``StoryViewSet.get_queryset``).
    participants_count = serializers.IntegerField(
        source="active_participants_count",
        read_only=True,
    )

    class Meta:
        model = Story
        fields = [
            "id",
            "title",
            "status",
            "privacy",
            "owner",
            "scope",
            "is_non_lethal",
            "owners_count",
            "active_gms_count",
            "participants_count",
            "created_at",
            "updated_at",
        ]


def _viewer_may_see_gm_text(serializer: serializers.BaseSerializer, story: Story) -> bool:
    """The one role test behind every GM-only field: staff, Lead GM, or owner.

    Default deny: no request in context (or an anonymous user) sees nothing.
    """
    from world.stories.permissions import can_view_story_gm_text  # noqa: PLC0415

    request = serializer.context.get("request")
    user = request.user if request is not None else None
    return user is not None and can_view_story_gm_text(user, story)


def _gm_text_gate(
    serializer: serializers.ModelSerializer,
    data: dict[str, object],
    story: Story,
    node_maturity: str,
) -> dict[str, object]:
    """Strip GM-only authoring text from ``data`` for player-tier viewers.

    ``data`` is typed ``dict[str, object]`` rather than a ``TypedDict``: it is
    the output of ``ModelSerializer.to_representation`` for *three different*
    serializers (Story / Chapter / Episode detail), each with a distinct
    ``Meta.fields`` set. No single closed ``TypedDict`` correctly types all
    three, and three hand-maintained TypedDicts mirroring DRF ``Meta.fields``
    would be the brittle denormalisation CLAUDE.md forbids. ``dict[str,
    object]`` is the precise, non-``Any`` type for "an open string-keyed map
    of already-serialised field values, from which GM-only keys are removed."

    Security contract (Task A3): for any viewer whose story-log role is NOT
    ``staff`` or ``lead_gm`` (player / no_access / no request in context), the
    serialized Story/Chapter/Episode MUST NOT expose ``description`` or
    ``consequences``, and ``summary`` MUST be ``""`` while ``node_maturity``
    is PITCH. Staff and Lead GM see the full representation. When there is no
    request in context we default to the most-restrictive (player) treatment
    so GM text never leaks by default.

    Privilege is decided by the single ``can_view_story_gm_text`` predicate
    (staff / Lead GM / owner). It is imported locally to match this module's
    existing convention for deferring ``world.stories.permissions`` imports
    (see ``BeatSerializer.get_can_mark``). Owner is folded into that one
    predicate rather than bolted on here as a separate check, and is NOT a
    role on ``classify_story_log_viewer_role`` because that classifier also
    drives ``serialize_story_log`` beat-visibility (owners must not gain
    SECRET-beat / GM-note access there).

    Transition routing rules (``TransitionSerializer.required_outcomes``,
    #3563) are gated by the same role test, applied directly through
    ``_viewer_may_see_gm_text`` in ``TransitionSerializer.to_representation``
    rather than through this helper (that field isn't one of the three
    Story/Chapter/Episode shapes this function strips from).
    """
    if not _viewer_may_see_gm_text(serializer, story):
        data.pop("description", None)
        # consequences is absent on the Story serializer — pop default is safe.
        data.pop("consequences", None)
        # routing_problems is absent on the Story serializer: pop default is safe.
        data.pop("routing_problems", None)
        # noqa: STRING_LITERAL below: a membership test on the serialized dict (the list
        # serializer never declares summary), not a bare identifier string.
        if node_maturity == StoryMaturity.PITCH and "summary" in data:  # noqa: STRING_LITERAL
            data["summary"] = ""
    return data


def _routing_report_for(serializer: serializers.BaseSerializer, episode: Episode) -> RoutingReport:
    """One report per episode per serializer context.

    ``EpisodeViewSet.list`` preloads the page's reports under
    ``context["routing_reports"]``; detail and bare serializations compute
    on first use and memoize in the same context dict.
    """
    from world.stories.services.routing import routing_report  # noqa: PLC0415

    reports = serializer.context.setdefault("routing_reports", {})
    if episode.pk not in reports:
        reports[episode.pk] = routing_report(episode)
    return reports[episode.pk]


class StoryDetailSerializer(serializers.ModelSerializer):
    """Full serializer for story detail views"""

    owners = serializers.SerializerMethodField()
    active_gms = GMProfileSerializer(many=True, read_only=True)
    character_sheet = serializers.PrimaryKeyRelatedField(read_only=True)
    tenure_id = serializers.SerializerMethodField()
    primary_table = serializers.PrimaryKeyRelatedField(read_only=True)
    chapters_count = serializers.IntegerField(source="chapters.count", read_only=True)
    progress = serializers.SerializerMethodField()
    can_send_ooc = serializers.SerializerMethodField()

    def get_can_send_ooc(self, obj: Story) -> bool:
        """Whether the reader may send this story's OOC notice, so the page need not guess."""
        from world.stories.permissions import user_may_send_story_ooc  # noqa: PLC0415

        request = self.context.get("request")
        return request is not None and user_may_send_story_ooc(request.user, obj)

    def validate_scope(self, value: str) -> str:
        """A GM who is not staff may not set a scope wider than their level allows (rule 30)."""
        from world.gm.services import impact_tier_problem  # noqa: PLC0415
        from world.stories.services.canon_review import story_is_cleared  # noqa: PLC0415

        if self.instance is not None and value == self.instance.scope:
            return value  # unchanged: not the writer's to answer for
        # A tier is frozen once a review clears it, on the web as on telnet (#4599).
        if self.instance is not None and story_is_cleared(self.instance):
            msg = "This story's scope cannot change, because a canon review has cleared it."
            raise serializers.ValidationError(msg)
        request = self.context.get("request")
        problem = impact_tier_problem(request.user if request is not None else None, value)
        if problem:
            raise serializers.ValidationError(problem)
        return value

    class Meta:
        model = Story
        fields = [
            "id",
            "title",
            "description",
            "summary",
            "maturity",
            "status",
            "privacy",
            "owner",
            "scope",
            "is_non_lethal",
            "owners",
            "active_gms",
            "character_sheet",
            "tenure_id",
            "primary_table",
            "chapters_count",
            "progress",
            "can_send_ooc",
            "created_at",
            "updated_at",
            "completed_at",
            "covenant",
        ]
        read_only_fields = [
            "id",
            "owners",
            "active_gms",
            "character_sheet",
            "is_non_lethal",
            "tenure_id",
            "primary_table",
            "chapters_count",
            "created_at",
            "updated_at",
            "completed_at",
        ]

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_owners(self, obj: Story) -> list[str]:
        """Owners' account names, for that player, the story's GMs and staff (#5403).

        A story names its character, so an owner's name would say whose account plays them.
        """
        from world.stories.permissions import user_is_staff_or_story_gm  # noqa: PLC0415

        request = self.context.get("request")
        if request is None:
            return []
        owners = obj.owners.all()
        if not user_is_staff_or_story_gm(request.user, obj):
            owners = [account for account in owners if account.pk == request.user.pk]
        return [str(account) for account in owners]

    def get_progress(self, obj: Story) -> dict[str, Any] | None:
        """Where the story stands, for its Lead GM and staff; null for everybody else (#5764).

        The entry ``MyActiveStoriesView`` gives a player, so the author page reads one shape.
        ``current_episode_id`` is null until the story is started.
        """
        from world.stories.services.dashboards import progress_entry_for_story  # noqa: PLC0415

        request = self.context.get("request")
        if request is None:
            return None
        if not request.user.is_staff and not user_leads_story(request.user, obj):
            return None
        return progress_entry_for_story(obj)

    def get_tenure_id(self, obj: Story) -> int | None:
        """The current tenure of this CHARACTER-owned story's character (whoever is
        currently playing them) — coincides with the viewer's own tenure only for
        that player; other viewers get an inert value since
        `TreasuredSignoffPrompt`'s own player-scoped queries return nothing for a
        `tenure_id` that isn't theirs.

        Null for GROUP/GLOBAL-owned stories (no character_sheet) and for a
        CHARACTER-owned story whose character has no current tenure.
        """
        sheet = obj.character_sheet
        if sheet is None:
            return None
        # OneToOne reverse accessor may not exist.
        entry = sheet.roster_entry_or_none
        tenure = entry.current_tenure if entry else None
        return tenure.pk if tenure else None

    def to_representation(self, instance: Story) -> dict[str, object]:
        """Gate GM-only authoring text for player-tier viewers (Task A3)."""
        data = super().to_representation(instance)
        return _gm_text_gate(self, data, instance, str(instance.maturity))


class StoryNonLethalSerializer(serializers.ModelSerializer):
    """Input for POST /api/stories/{id}/set-non-lethal/ (#6146)."""

    is_non_lethal = serializers.BooleanField()

    class Meta:
        model = Story
        fields = ["is_non_lethal"]

    def validate_is_non_lethal(self, value: bool) -> bool:
        """Whether this story can kill is settled before play, and fits the stakes it has."""
        if value == self.instance.is_non_lethal:
            return value
        from world.scenes.models import Scene  # noqa: PLC0415

        story_beats = Beat.objects.filter(episode__chapter__story=self.instance)
        open_beats = story_beats.filter(outcome=BeatOutcome.UNSATISFIED)
        if (
            Scene.objects.filter(is_active=True, running_beat__in=story_beats).exists()
            or open_beats.filter(
                stake_activations__isnull=False, stake_activations__resolved_at__isnull=True
            ).exists()
        ):
            msg = "This cannot change while the story is being played."
            raise serializers.ValidationError(msg)
        if value:
            stakes = Stake.objects.filter(beat__in=open_beats)
            if (
                stakes.exclude(scope=ImpactTier.PERSONAL).exists()
                or stakes.filter(resolutions__sets_subject_lifecycle=LifecycleState.DEAD).exists()
            ):
                msg = (
                    "A non-lethal story has only Personal stakes, and nobody dies in it. "
                    "Change the stakes of its open beats first."
                )
                raise serializers.ValidationError(msg)
        return value


class StoryCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating stories"""

    class Meta:
        model = Story
        # SECURITY (deliberate exception to the A3 _gm_text_gate): the create
        # serializers echo `description` / `summary` UNGATED. Safe today:
        # Story-create is staff-only and Chapter/Episode-create echo only the
        # requester's own just-submitted text — no third-party GM text is
        # disclosed. If a future change lets a non-staff user create a node
        # from someone else's draft, add gating here.
        fields = [
            "title",
            "description",
            "summary",
            "privacy",
            "owner",
        ]

    # Title validation constants
    MIN_TITLE_LENGTH = 3
    MAX_TITLE_LENGTH = 200

    # Comment validation constants
    MIN_COMMENT_LENGTH = 10

    def validate_title(self, value):
        """Ensure title is not empty and has reasonable length"""
        if len(value.strip()) < self.MIN_TITLE_LENGTH:
            msg = "Title must be at least 3 characters long"
            raise serializers.ValidationError(
                msg,
            )
        if len(value) > self.MAX_TITLE_LENGTH:
            msg = "Title cannot exceed 200 characters"
            raise serializers.ValidationError(msg)
        return value.strip()


class StoryParticipationSerializer(serializers.ModelSerializer):
    """Serializer for story participation"""

    story = serializers.StringRelatedField(read_only=True)
    character = serializers.StringRelatedField(read_only=True)

    class Meta:
        model = StoryParticipation
        fields = [
            "id",
            "story",
            "character",
            "participation_level",
            "trusted_by_owner",
            "joined_at",
            "is_active",
        ]


class ChapterListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for chapter lists"""

    story = serializers.StringRelatedField(read_only=True)
    episodes_count = serializers.IntegerField(source="episodes.count", read_only=True)

    class Meta:
        model = Chapter
        fields = [
            "id",
            "story",
            "title",
            "order",
            "is_active",
            "episodes_count",
            "completed_at",
            "created_at",
        ]


class ChapterDetailSerializer(serializers.ModelSerializer):
    """Full serializer for chapter details"""

    story = serializers.StringRelatedField(read_only=True)

    class Meta:
        model = Chapter
        fields = [
            "id",
            "story",
            "title",
            "description",
            "order",
            "is_active",
            "summary",
            "maturity",
            "consequences",
            "completed_at",
            "created_at",
            "updated_at",
        ]

    def to_representation(self, instance: Chapter) -> dict[str, object]:
        """Gate GM-only authoring text for player-tier viewers (Task A3)."""
        data = super().to_representation(instance)
        return _gm_text_gate(self, data, instance.story, str(instance.maturity))


def _refuse_unless_lead_gm(serializer: serializers.Serializer, *episodes: Episode | None) -> None:
    """Refuse a routing write that names an episode of a story the caller does not lead (#5693).

    DRF never asks ``has_object_permission`` on a create, and on an update it asks only about
    the stored row, so every episode the body names is checked here. Staff lead every story.
    """
    user = serializer.context["request"].user
    if user.is_staff:
        return
    named = [episode for episode in episodes if episode is not None]
    if not all(user_leads_story(user, episode.chapter.story) for episode in named):
        msg = "You can only change the routing of stories at your tables."
        raise serializers.ValidationError(msg)


def _runs_every_story(user: Any, episodes: Sequence[Episode | None]) -> bool:
    """Whether ``user`` runs the story of every episode named, and none is missing."""
    return all(
        episode is not None and user_owns_or_leads_story(user, episode.chapter.story)
        for episode in episodes
    )


class SeenBeatField(serializers.PrimaryKeyRelatedField):
    """A beat named by its number in a request body (#5764).

    A SECRET beat the caller may not know of is answered as a number no beat has
    (``beats_seen_by``), before any refusal that would say it exists.
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(queryset=Beat.objects.all(), **kwargs)

    def get_queryset(self) -> QuerySet[Beat]:
        return beats_seen_by(self.context["request"].user, super().get_queryset())


class SignoffBeatField(SeenBeatField):
    """The beat of a sign-off: a SECRET one too, when it waits for the subject named with it.

    The player learns of such a beat from their own subject (#1853). Any other Secret beat is
    still answered as a number no beat has.
    """

    def to_internal_value(self, data: Any) -> Beat:
        from world.stories.services.boundaries import (  # noqa: PLC0415
            player_pending_treasured_signoffs,
        )

        try:
            return super().to_internal_value(data)
        except serializers.ValidationError:
            if not str(data).isdecimal():
                raise
            entries = player_pending_treasured_signoffs(
                self.context["request"].user.player_data, Beat.objects.filter(pk=data)
            )
            named = str(self.parent.initial_data.get("treasured_subject"))
            if named not in {str(pk) for entry in entries for pk in entry.treasured_subject_ids}:
                raise
            return Beat.objects.get(pk=data)


class SeenStakeField(serializers.PrimaryKeyRelatedField):
    """A stake named by its number: one on a beat the caller may not know of is not there."""

    def get_queryset(self) -> QuerySet[Stake]:
        beats = beats_seen_by(self.context["request"].user, Beat.objects.all())
        return super().get_queryset().filter(beat__in=beats)


class SeenStakeResolutionField(serializers.PrimaryKeyRelatedField):
    """A stake's branch named by its number, as ``SeenStakeField``."""

    def get_queryset(self) -> QuerySet[StakeResolution]:
        beats = beats_seen_by(self.context["request"].user, Beat.objects.all())
        return super().get_queryset().filter(stake__beat__in=beats)


def _refuse_unless_running(serializer: serializers.Serializer, story: Story) -> None:
    """Refuse a new part of a story the caller neither owns nor leads (#5693)."""
    user = serializer.context["request"].user
    if not user.is_staff and not user_owns_or_leads_story(user, story):
        msg = "You can only add to a story you run."
        raise serializers.ValidationError(msg)


def _next_order(siblings: QuerySet) -> int:
    """The place after the last one, for a part created with no order given (#6134)."""
    return (siblings.aggregate(last=Max("order"))["last"] or 0) + 1


class ChapterCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating chapters"""

    MIN_TITLE_LENGTH = StoryCreateSerializer.MIN_TITLE_LENGTH

    class Meta:
        model = Chapter
        # SECURITY (deliberate exception to the A3 _gm_text_gate): the create
        # serializers echo `description` / `summary` UNGATED. Safe today:
        # Story-create is staff-only and Chapter/Episode-create echo only the
        # requester's own just-submitted text — no third-party GM text is
        # disclosed. If a future change lets a non-staff user create a node
        # from someone else's draft, add gating here.
        fields = ["story", "title", "description", "summary", "order"]
        extra_kwargs = {"order": {"required": False}}
        # DRF's own unique-together check would ask for the order. ``validate`` has the rule.
        validators = []

    def validate_title(self, value):
        """Validate chapter title"""
        if len(value.strip()) < self.MIN_TITLE_LENGTH:
            msg = "Chapter title must be at least 3 characters"
            raise serializers.ValidationError(
                msg,
            )
        return value.strip()

    def validate(self, data: Any) -> Any:  # type: ignore[invalid-method-override]
        """The caller runs the story, and the order is unique within it"""
        story = data["story"]
        _refuse_unless_running(self, story)
        order = data.setdefault("order", _next_order(story.chapters))

        if cast(Any, Chapter).objects.filter(story=story, order=order).exists():
            msg = f"Chapter with order {order} already exists for this story"
            raise serializers.ValidationError(
                msg,
            )

        return data


class EpisodeListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for episode lists"""

    chapter = serializers.StringRelatedField(read_only=True)
    scenes_count = serializers.IntegerField(read_only=True)
    routing_problems = serializers.SerializerMethodField()

    class Meta:
        model = Episode
        fields = [
            "id",
            "chapter",
            "title",
            "order",
            "is_active",
            "scenes_count",
            "completed_at",
            "routing_problems",
        ]

    def get_routing_problems(self, obj: Episode) -> list[str]:
        return list(_routing_report_for(self, obj).problems)

    def to_representation(self, instance: Episode) -> dict[str, object]:
        """Gate GM-only routing text for player-tier viewers (#3563)."""
        data = super().to_representation(instance)
        return _gm_text_gate(self, data, instance.chapter.story, str(instance.maturity))


class EpisodeDetailSerializer(serializers.ModelSerializer):
    """Full serializer for episode details"""

    chapter = serializers.StringRelatedField(read_only=True)
    routing_ambiguous = serializers.SerializerMethodField()
    routing_problems = serializers.SerializerMethodField()

    class Meta:
        model = Episode
        fields = [
            "id",
            "chapter",
            "title",
            "description",
            "order",
            "is_active",
            "summary",
            "maturity",
            "resting_conclusion",
            "is_ending",
            "consequences",
            "completed_at",
            "created_at",
            "updated_at",
            "routing_ambiguous",
            "routing_problems",
        ]
        # ``promote`` moves it and checks that a Plot episode is ready.
        read_only_fields = ["maturity"]

    def get_routing_ambiguous(self, obj: Episode) -> bool:
        """Whether any pair of this episode's outbound transitions is ambiguous (#3565)."""
        return _routing_report_for(self, obj).is_ambiguous

    def get_routing_problems(self, obj: Episode) -> list[str]:
        return list(_routing_report_for(self, obj).problems)

    def to_representation(self, instance: Episode) -> dict[str, object]:
        """Gate GM-only authoring text for player-tier viewers (Task A3)."""
        data = super().to_representation(instance)
        return _gm_text_gate(self, data, instance.chapter.story, str(instance.maturity))


class EpisodeCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating episodes"""

    MIN_TITLE_LENGTH = StoryCreateSerializer.MIN_TITLE_LENGTH

    class Meta:
        model = Episode
        # SECURITY (deliberate exception to the A3 _gm_text_gate): the create
        # serializers echo `description` / `summary` / `resting_conclusion` /
        # `is_ending` UNGATED. Safe today: Story-create is staff-only and
        # Chapter/Episode-create echo only the requester's own just-submitted
        # text — no third-party GM text is disclosed. If a future change lets
        # a non-staff user create a node from someone else's draft, add
        # gating here.
        fields = [
            "chapter",
            "title",
            "description",
            "summary",
            "resting_conclusion",
            "is_ending",
            "order",
        ]
        extra_kwargs = {"order": {"required": False}}
        validators = []

    def validate_title(self, value):
        """Validate episode title"""
        if len(value.strip()) < self.MIN_TITLE_LENGTH:
            msg = "Episode title must be at least 3 characters"
            raise serializers.ValidationError(
                msg,
            )
        return value.strip()

    def validate(self, data: Any) -> Any:  # type: ignore[invalid-method-override]
        """The caller runs the story, and the order is unique within the chapter"""
        chapter = data["chapter"]
        _refuse_unless_running(self, chapter.story)
        order = data.setdefault("order", _next_order(chapter.episodes))

        if cast(Any, Episode).objects.filter(chapter=chapter, order=order).exists():
            msg = f"Episode with order {order} already exists for this chapter"
            raise serializers.ValidationError(
                msg,
            )

        return data


class EpisodeSceneSerializer(serializers.ModelSerializer):
    """Serializer for episode-scene connections"""

    episode = serializers.StringRelatedField(read_only=True)
    scene = serializers.StringRelatedField(read_only=True)
    episode_id = serializers.IntegerField(read_only=True)
    scene_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = EpisodeScene
        fields = [
            "id",
            "episode",
            "scene",
            "episode_id",
            "scene_id",
            "order",
        ]


class TrustCategorySerializer(serializers.ModelSerializer):
    """Serializer for trust categories"""

    class Meta:
        model = TrustCategory
        fields = [
            "id",
            "name",
            "display_name",
            "description",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["created_at"]


class TrustCategoryFeedbackRatingSerializer(serializers.ModelSerializer):
    """Serializer for trust category feedback ratings"""

    trust_category = TrustCategorySerializer(read_only=True)

    class Meta:
        model = TrustCategoryFeedbackRating
        fields = ["id", "trust_category", "rating", "notes"]


class StoryFeedbackSerializer(serializers.ModelSerializer):
    """Serializer for story feedback"""

    MIN_COMMENT_LENGTH = StoryCreateSerializer.MIN_COMMENT_LENGTH
    story = serializers.StringRelatedField(read_only=True)
    reviewer = serializers.StringRelatedField(read_only=True)
    reviewed_player = serializers.StringRelatedField(read_only=True)
    category_ratings = TrustCategoryFeedbackRatingSerializer(many=True, read_only=True)
    average_rating = serializers.SerializerMethodField()
    is_overall_positive = serializers.SerializerMethodField()

    class Meta:
        model = StoryFeedback
        fields = [
            "id",
            "story",
            "reviewer",
            "reviewed_player",
            "category_ratings",
            "average_rating",
            "is_overall_positive",
            "is_gm_feedback",
            "comments",
            "created_at",
        ]
        read_only_fields = ["created_at"]

    def get_average_rating(self, obj):
        """Get average rating across all categories"""
        return obj.get_average_rating()

    def get_is_overall_positive(self, obj):
        """Get whether feedback is overall positive"""
        return obj.is_overall_positive()

    def validate_comments(self, value):
        """Ensure feedback has meaningful content"""
        if len(value.strip()) < self.MIN_COMMENT_LENGTH:
            msg = "Feedback comments must be at least 10 characters long"
            raise serializers.ValidationError(
                msg,
            )
        return value.strip()


class TrustCategoryFeedbackRatingCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating trust category feedback ratings"""

    class Meta:
        model = TrustCategoryFeedbackRating
        fields = ["trust_category", "rating", "notes"]

    def validate_rating(self, value):
        """Validate rating is within range"""
        if value not in [-2, -1, 0, 1, 2]:
            msg = "Rating must be between -2 and 2"
            raise serializers.ValidationError(msg)
        return value


class StoryFeedbackCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating story feedback with category ratings"""

    category_ratings = TrustCategoryFeedbackRatingCreateSerializer(many=True)
    MIN_COMMENT_LENGTH = StoryCreateSerializer.MIN_COMMENT_LENGTH

    class Meta:
        model = StoryFeedback
        fields = [
            "story",
            "reviewed_player",
            "is_gm_feedback",
            "comments",
            "category_ratings",
        ]

    def create(self, validated_data: dict[str, Any]) -> StoryFeedback:
        """Create feedback with category ratings, crediting the reviewed GM (#2123)."""
        from world.stories.services.feedback import submit_story_feedback  # noqa: PLC0415

        category_ratings_data = validated_data.pop("category_ratings", [])
        return submit_story_feedback(
            story=validated_data["story"],
            reviewer=validated_data["reviewer"],
            reviewed_player=validated_data["reviewed_player"],
            is_gm_feedback=validated_data.get("is_gm_feedback", False),
            comments=validated_data["comments"],
            category_ratings=category_ratings_data,
        )

    def validate_comments(self, value):
        """Ensure feedback has meaningful content"""
        if len(value.strip()) < self.MIN_COMMENT_LENGTH:
            msg = "Feedback comments must be at least 10 characters long"
            raise serializers.ValidationError(
                msg,
            )
        return value.strip()

    def validate(self, data: Any) -> Any:  # type: ignore[invalid-method-override]
        """Prevent self-feedback and duplicate feedback"""
        request = self.context.get("request")
        if request and request.user == data.get("reviewed_player"):
            msg = "You cannot provide feedback on yourself"
            raise serializers.ValidationError(msg)

        # Check for duplicate feedback
        story = data.get("story")
        reviewed_player = data.get("reviewed_player")
        if (
            request
            and cast(Any, StoryFeedback)
            .objects.filter(
                story=story,
                reviewer=request.user,
                reviewed_player=reviewed_player,
            )
            .exists()
        ):
            msg = "You have already provided feedback for this player in this story"
            raise serializers.ValidationError(
                msg,
            )

        return data


# Trust Category Serializers


class TrustCategoryCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating trust categories"""

    class Meta:
        model = TrustCategory
        fields = ["name", "display_name", "description"]

    def validate_name(self, value):
        """Validate category name is slug-like"""
        if not value.replace("_", "").replace("-", "").isalnum():
            msg = "Category name should only contain letters, numbers, underscores, and hyphens"
            raise serializers.ValidationError(
                msg,
            )
        return value.lower()


# ---------------------------------------------------------------------------
# Phase 2 serializers
# ---------------------------------------------------------------------------


class GroupStoryProgressSerializer(serializers.ModelSerializer):
    """Serializer for GroupStoryProgress — per-GMTable progress pointer."""

    class Meta:
        model = GroupStoryProgress
        fields = [
            "id",
            "story",
            "gm_table",
            "current_episode",
            "started_at",
            "last_advanced_at",
            "is_active",
        ]
        # The episode is set by starting the story and by resolving an episode (#5764).
        read_only_fields = ["id", "current_episode", "started_at", "last_advanced_at"]

    def validate(self, attrs: Any) -> Any:
        """Enforce owner invariant via model's clean() — surfaces as 400."""
        # Build a temporary instance merging existing fields (for partial updates)
        # with the incoming attrs so clean() has a complete picture.
        existing: dict[str, Any] = {}
        if self.instance is not None:
            for field in ["story", "gm_table", "current_episode", "is_active"]:
                existing[field] = getattr(self.instance, field)
        merged = {**existing, **attrs}
        instance = GroupStoryProgress(**merged)
        try:
            instance.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        # A run keeps the table it began at when its story moves; naming one means the present.
        table = attrs.get("gm_table")
        story = instance.story
        user = self.context["request"].user
        if not user.is_staff and not (
            user_leads_story(user, story) and (table is None or table == story.primary_table)
        ):
            msg = "You can only change the runs of stories at your tables."
            raise serializers.ValidationError(msg)
        return attrs


class GlobalStoryProgressSerializer(serializers.ModelSerializer):
    """Serializer for GlobalStoryProgress — singleton metaplot progress pointer."""

    class Meta:
        model = GlobalStoryProgress
        fields = [
            "id",
            "story",
            "current_episode",
            "started_at",
            "last_advanced_at",
            "is_active",
        ]
        # The episode is set by starting the story and by resolving an episode (#5764).
        read_only_fields = ["id", "current_episode", "started_at", "last_advanced_at"]

    def validate(self, attrs: Any) -> Any:
        """Enforce owner invariant via model's clean() — surfaces as 400."""
        existing: dict[str, Any] = {}
        if self.instance is not None:
            for field in ["story", "current_episode", "is_active"]:
                existing[field] = getattr(self.instance, field)
        merged = {**existing, **attrs}
        instance = GlobalStoryProgress(**merged)
        try:
            instance.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return attrs


class AggregateBeatContributionSerializer(serializers.ModelSerializer):
    """Read-only serializer for AggregateBeatContribution ledger rows."""

    class Meta:
        model = AggregateBeatContribution
        fields = [
            "id",
            "beat",
            "character_sheet",
            "roster_entry",
            "points",
            "era",
            "source_note",
            "recorded_at",
        ]
        read_only_fields = [
            "id",
            "beat",
            "character_sheet",
            "roster_entry",
            "points",
            "era",
            "source_note",
            "recorded_at",
        ]


class AssistantGMClaimSerializer(serializers.ModelSerializer):
    """Read-only serializer for AssistantGMClaim records."""

    class Meta:
        model = AssistantGMClaim
        fields = [
            "id",
            "beat",
            "assistant_gm",
            "status",
            "approved_by",
            "rejection_note",
            "framing_note",
            "requested_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "beat",
            "assistant_gm",
            "status",
            "approved_by",
            "rejection_note",
            "framing_note",
            "requested_at",
            "updated_at",
        ]


class SessionRequestSerializer(serializers.ModelSerializer):
    """Read-only serializer for SessionRequest records."""

    story_id = serializers.IntegerField(source="story.id", read_only=True)

    class Meta:
        model = SessionRequest
        fields = [
            "id",
            "episode",
            "story_id",
            "status",
            "event",
            "open_to_any_gm",
            "assigned_gm",
            "initiated_by_account",
            "notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at", "story_id"]


def _gm_allows_custom_stakes(user) -> bool:
    """Whether a non-staff author's GMLevelCap permits custom (template=null) stakes.

    No GMProfile or no cap row → False.
    """
    try:
        cap = cap_for_profile(user.gm_profile)
    except GMProfile.DoesNotExist:
        return False
    return bool(cap and cap.allow_custom_stakes)


def _gm_allows_global_scope(user) -> bool:
    """Whether a non-staff author's GMLevelCap permits GLOBAL-owned authoring (#3304).

    No GMProfile or no cap row → False (most-restrictive fallback, mirrors
    ``_gm_allows_custom_stakes``).
    """
    try:
        cap = cap_for_profile(user.gm_profile)
    except GMProfile.DoesNotExist:
        return False
    return bool(cap and cap.allow_global_scope_authoring)


def _gm_allows_item_rewards(user) -> bool:
    """Whether a non-staff author's GMLevelCap permits ITEM-sink stake rewards (#3566).

    No GMProfile or no cap row → False (most-restrictive fallback, mirrors
    ``_gm_allows_custom_stakes``).
    """
    try:
        cap = cap_for_profile(user.gm_profile)
    except GMProfile.DoesNotExist:
        return False
    return bool(cap and cap.allow_item_rewards)


class BeatOpponentLineSerializer(PlacementFieldsMixin, serializers.ModelSerializer):
    """One authored opponent line on an ENCOUNTER beat (#3425).

    Carries the placement's standoff edits (#4361): cause, margin and affiliation
    overrides on the line, plus ``drive_edits`` and ``suppressed_faction_rules`` child
    rows (``PlacementFieldsMixin``).

    ``id`` is writable-but-optional (not ``read_only``) so ``BeatSerializer
    .update()`` can diff incoming rows against the beat's existing lines by
    id: an id present in the payload and on the beat is an edit, an id absent
    is a new row, and an existing row whose id is missing from the payload is
    deleted. See ``BeatSerializer._sync_children``.
    """

    id = serializers.IntegerField(required=False)
    persona_name = serializers.SerializerMethodField()

    class Meta:
        model = BeatOpponentLine
        fields = [
            "id",
            "creature_template",
            "persona",
            "persona_name",
            "count",
            "position_name",
            "order",
            "opens_as_standoff",
            "cause_override",
            "cause_margin_override",
            "organization",
            "organization_name",
            "drive_edits",
            "suppressed_faction_rules",
        ]

    def get_persona_name(self, instance: BeatOpponentLine) -> str:
        """The named NPC's name, so the editor can show the pick (read only)."""
        return instance.persona.name if instance.persona_id is not None else ""

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """A named NPC line spawns exactly one opponent (#4373)."""
        attrs = super().validate(attrs)
        if attrs.get("persona") is not None and attrs.get("count", 1) != 1:
            raise serializers.ValidationError(
                {"count": "A named NPC line spawns exactly one opponent."}
            )
        return attrs


class BeatStagedTemplateSerializer(serializers.ModelSerializer):
    """One authored situation/challenge template on a SITUATION beat (#3425).

    Exactly one of ``situation_template``/``challenge_template`` must be set
    per row, mirroring the model's ``CheckConstraint``. See
    ``BeatOpponentLineSerializer`` for the ``id`` writable-but-optional
    convention this shares.
    """

    id = serializers.IntegerField(required=False)

    class Meta:
        model = BeatStagedTemplate
        fields = ["id", "situation_template", "challenge_template", "order"]

    def validate(self, attrs: Any) -> Any:
        has_situation = attrs.get("situation_template") is not None
        has_challenge = attrs.get("challenge_template") is not None
        if has_situation == has_challenge:
            msg = "Exactly one of situation_template or challenge_template must be set."
            raise serializers.ValidationError({"situation_template": msg})
        return attrs


class BeatStagedBattleUnitSerializer(serializers.ModelSerializer):
    """One unit line of a staged battle (#3569).

    ``id`` is writable-but-optional, the same diff-by-id convention as
    ``BeatOpponentLineSerializer`` -- see ``BeatSerializer._sync_children``.
    """

    id = serializers.IntegerField(required=False)

    class Meta:
        model = BeatStagedBattleUnit
        fields = ["id", "template", "side_role", "place_name", "count", "order"]


class BeatStagedBattleSerializer(serializers.ModelSerializer):
    """Nested battle prep on a beat (#3569); written through BeatSerializer only.

    Not registered as a standalone router endpoint -- a staged battle only
    exists attached to its beat, so it is read/written exclusively via
    ``BeatSerializer.staged_battle``.
    """

    blueprint_name = serializers.CharField(source="blueprint.name", read_only=True)
    unit_lines = BeatStagedBattleUnitSerializer(many=True, required=False)

    class Meta:
        model = BeatStagedBattle
        fields = [
            "id",
            "blueprint",
            "blueprint_name",
            "name",
            "region",
            "party_side_role",
            "unit_lines",
        ]
        read_only_fields = ["id", "blueprint_name"]


class BeatSerializer(serializers.ModelSerializer):
    """Full serializer for Beat including all Phase 2 predicate config fields."""

    # Read-only context fields surfaced for the AGM opportunities browser.
    # These walk the episode__chapter__story FK chain; no extra queries thanks
    # to the select_related on BeatViewSet.queryset.
    episode_title = serializers.CharField(source="episode.title", read_only=True)
    chapter_title = serializers.CharField(source="episode.chapter.title", read_only=True)
    story_id = serializers.IntegerField(source="episode.chapter.story_id", read_only=True)
    story_title = serializers.CharField(source="episode.chapter.story.title", read_only=True)

    # Client-side gating: true when the requesting user may call POST /beats/{id}/mark/.
    # Delegates to CanMarkBeat.has_object_permission so the frontend can hide the Mark
    # button instead of rendering it optimistically and hitting a 403.
    can_mark = serializers.SerializerMethodField(read_only=True)

    # GM-only view of this beat's scenario graph, when required_mission is a
    # story-owned StoryScenario (#3565). Gated by the same privilege check as
    # internal_description (see get_scenario) -- a scenario's option keys are
    # GM planning detail, not player-visible.
    scenario = serializers.SerializerMethodField(read_only=True)

    # GM-only: this beat should say what a win and a loss lead to, and does not (#6146).
    outcomes_unwritten = serializers.SerializerMethodField(read_only=True)

    # #3425 session prep: repeatable child rows. Both are nested read-write,
    # including the update path (see update() / _sync_children below) --
    # required=False so a Beat with no prep authored yet omits them entirely.
    opponent_lines = BeatOpponentLineSerializer(many=True, required=False)
    staged_templates = BeatStagedTemplateSerializer(many=True, required=False)

    # #3569 session prep: a single nested battle, mutually exclusive with
    # opponent_lines (see validate() below). allow_null=True so a PATCH can
    # send {"staged_battle": null} to delete it -- required=False so a PATCH
    # that omits the key entirely leaves it untouched (see create()/update()).
    staged_battle = BeatStagedBattleSerializer(required=False, allow_null=True)

    class Meta:
        model = Beat
        fields = [
            "id",
            "episode",
            "episode_title",
            "chapter_title",
            "story_id",
            "story_title",
            "predicate_type",
            "outcome",
            "visibility",
            "internal_description",
            "player_hint",
            "player_resolution_text",
            "order",
            "kind",
            "advances",
            "risk",
            "target_level",
            # Predicate config fields
            "required_level",
            "required_achievement",
            "required_condition_template",
            "required_codex_entry",
            "referenced_story",
            "referenced_milestone_type",
            "referenced_chapter",
            "referenced_episode",
            "required_points",
            "required_society",
            "required_organization",
            "required_standing",
            "required_npc_sheet",
            # AGM / scheduling
            "agm_eligible",
            "deadline",
            # Scene clock (#3567)
            "clock_size",
            # Consequence pools
            "success_consequences",
            "failure_consequences",
            "expired_consequences",
            "required_mission",
            # Timestamps
            "created_at",
            "updated_at",
            # Client-side permission gating
            "can_mark",
            # GM-only scenario-graph summary (#3565)
            "scenario",
            "outcomes_unwritten",
            # #3425 session prep child rows
            "opponent_lines",
            "staged_templates",
            # #3569 session prep: nested staged battle
            "staged_battle",
        ]
        read_only_fields = [
            "id",
            "episode_title",
            "chapter_title",
            "story_id",
            "story_title",
            "created_at",
            "updated_at",
            "can_mark",
            "scenario",
            # Written when the beat completes: ``mark`` and the services that grade a beat.
            "outcome",
        ]

    def get_can_mark(self, obj: Beat) -> bool:
        """Return True if the requesting user may mark this beat.

        Delegates to CanMarkBeat.has_object_permission.  The view arg is
        passed as None — CanMarkBeat does not use it.

        Requires the Beat queryset to select_related
        'episode__chapter__story__primary_table' to avoid N+1 on list endpoints.
        BeatViewSet.queryset already includes this chain.
        """
        from world.stories.permissions import CanMarkBeat  # noqa: PLC0415

        request = self.context.get("request")
        if request is None:
            return False
        return CanMarkBeat().has_object_permission(request, None, obj)  # type: ignore[arg-type]

    def get_outcomes_unwritten(self, obj: Beat) -> bool:
        """``beats_without_outcomes`` for the story's GMs; always false for everybody else.

        ``BeatViewSet.list`` preloads the page's answers under ``context["unwritten_beats"]``.
        """
        from world.stories.services.stakes import beats_without_outcomes  # noqa: PLC0415

        if not _viewer_may_see_gm_text(self, obj.episode.chapter.story):
            return False
        page = self.context.get("unwritten_beats")
        return obj.pk in (page if page is not None else beats_without_outcomes([obj]))

    def get_scenario(self, obj: Beat) -> dict[str, Any] | None:
        """Read-only GM view of this beat's scenario graph (#3565).

        None when the beat has no ``required_mission``, when that template
        isn't a story-owned scenario (a catalog mission the GM merely
        assigned), or when the viewer lacks ``can_view_story_gm_text`` (same
        gate as ``internal_description`` above) -- node/option keys are GM
        planning detail, not player-visible.
        """
        from world.stories.permissions import can_view_story_gm_text  # noqa: PLC0415

        template = obj.required_mission
        if template is None:
            return None
        request = self.context.get("request")
        user = request.user if request is not None else None
        story = obj.episode.chapter.story
        if user is None or not can_view_story_gm_text(user, story):
            return None
        if not hasattr(template, "story_scenario"):
            return None
        option_keys = list(
            MissionOption.objects.filter(node__template=template)
            .exclude(key="")
            .order_by("key")
            .values_list("key", flat=True)
        )
        return {
            "template_id": template.pk,
            "name": template.name,
            "option_keys": option_keys,
        }

    def to_representation(self, instance: Beat) -> dict[str, Any]:
        """Gate ``internal_description`` and ``target_level`` (#1923, #5405).

        ``internal_description`` is GM-only authoring text (the real predicate
        + meaning). It must not surface to players — mirroring the story-log
        contract (``visible_internal_description`` is ``None`` unless the
        viewer's role is staff/lead_gm) and the ``_gm_text_gate`` pattern.
        Privilege is decided by the shared ``can_view_story_gm_text``
        predicate (staff / Lead GM / story owner). When there is no request in
        context we default to the most-restrictive treatment so the field
        never leaks by default. ``target_level`` is a number players are not
        shown, so it sits behind the same gate.
        """
        from world.stories.permissions import can_view_story_gm_text  # noqa: PLC0415

        data = super().to_representation(instance)
        request = self.context.get("request")
        user = request.user if request is not None else None
        story = instance.episode.chapter.story
        if user is None or not can_view_story_gm_text(user, story):
            data["internal_description"] = None
            data["target_level"] = None
        return data

    def validate(self, attrs: Any) -> Any:
        """Mirror Beat.clean() so predicate-type invariants surface as 400 responses."""
        # Build complete picture for clean(): existing values + incoming attrs.
        existing: dict[str, Any] = {}
        if self.instance is not None:
            for field_name in [
                "episode",
                "predicate_type",
                "outcome",
                "visibility",
                "internal_description",
                "player_hint",
                "player_resolution_text",
                "order",
                "required_level",
                "required_achievement",
                "required_condition_template",
                "required_codex_entry",
                "referenced_story",
                "referenced_milestone_type",
                "referenced_chapter",
                "referenced_episode",
                "required_points",
                "required_society",
                "required_organization",
                "required_standing",
                "required_npc_sheet",
                "kind",
                "advances",
                "risk",
                "target_level",
                "agm_eligible",
                "deadline",
                "clock_size",
                "required_mission",
            ]:
                existing[field_name] = getattr(self.instance, field_name)
        # opponent_lines/staged_templates (#3425) and staged_battle (#3569) are
        # reverse-FK/O2O child rows, not Beat model fields -- exclude them
        # before building the temp instance Beat.clean() validates against;
        # sync_children/_sync_staged_battle handle them separately.
        scalar_attrs = {
            k: v
            for k, v in attrs.items()
            if k not in ("opponent_lines", "staged_templates", "staged_battle")
        }
        merged = {**existing, **scalar_attrs}
        temp = Beat(**merged)
        try:
            temp.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc

        self._check_staged_battle_invariants(attrs, merged)

        request = self.context.get("request")
        merged_risk = merged.get("risk") or RenownRisk.NONE
        user = request.user if request is not None else None
        # user.is_staff is safe on AccountDB and AnonymousUser; bool() guards None.
        is_staff = bool(user is not None and user.is_staff)
        self._check_line_personas(attrs, merged, is_staff=is_staff)

        self._check_beat_ownership(user, is_staff, merged)

        if merged_risk != RenownRisk.NONE and not is_staff:
            from world.stories.services.stakes import risk_index  # noqa: PLC0415

            if risk_index(merged_risk) > risk_index(gm_max_risk(user)):
                raise serializers.ValidationError(
                    {
                        "risk": (
                            "Your GM level does not permit authoring beats at this risk "
                            "tier. Higher tiers unlock as staff promote your GM level."
                        )
                    }
                )

        if not is_staff:
            level_refusal = check_level_refusal(user, merged.get("target_level"))
            if level_refusal:
                raise serializers.ValidationError({"target_level": level_refusal})
            self._check_required_mission_cap(user, merged, existing)

        self._check_stakes_lock(attrs)
        return attrs

    def _check_staged_battle_invariants(
        self, attrs: dict[str, Any], merged: dict[str, Any]
    ) -> None:
        """Mirror ``BeatStagedBattle.clean()`` as a 400 (#3569).

        Only an ENCOUNTER beat may stage a battle, and a beat carries either
        opponent_lines or a staged battle, never both. ``attrs`` only carries
        ``staged_battle``/``opponent_lines`` when the client actually sent
        them (DRF omits absent optional fields entirely) -- that's what makes
        "omitted means untouched" work: an omitted field falls back to the
        instance's existing state instead of being treated as cleared.
        """
        incoming_battle = attrs.get("staged_battle", _UNSET)
        incoming_lines = attrs.get("opponent_lines", _UNSET)
        has_battle = (
            incoming_battle is not None
            if incoming_battle is not _UNSET
            else self.instance is not None
            and BeatStagedBattle.objects.filter(beat=self.instance).exists()
        )
        has_lines = (
            bool(incoming_lines)
            if incoming_lines is not _UNSET
            else self.instance is not None and self.instance.opponent_lines.exists()
        )
        kind = merged.get("kind", BeatKind.TASK)
        if has_battle and kind != BeatKind.ENCOUNTER:
            raise serializers.ValidationError(
                {"staged_battle": "Only an ENCOUNTER beat can stage a battle."}
            )
        if has_battle and has_lines:
            raise serializers.ValidationError(
                {"staged_battle": "A beat stages either opponent lines or a battle, not both."}
            )

    def _check_line_personas(
        self, attrs: dict[str, Any], merged: dict[str, Any], *, is_staff: bool
    ) -> None:
        """A line's named NPC must be one the beat's story already uses (#4373).

        Only a persona that is new on the line is checked, so a GM can still save a beat
        whose line staff placed. Staff may place any persona.
        """
        from world.stories.services.cast import may_stand_persona  # noqa: PLC0415

        rows = attrs.get("opponent_lines")
        if not rows:
            return
        existing = (
            set(self.instance.opponent_lines.values_list("persona_id", flat=True))
            if self.instance is not None
            else set()
        )
        episode = merged.get("episode")
        story = episode.chapter.story if episode is not None else None
        row_errors: list[dict[str, list[str]]] = []
        for row in rows:
            persona = row.get("persona")
            refused = (
                persona is not None
                and persona.pk not in existing
                and not may_stand_persona(story, persona, is_staff=is_staff)
            )
            row_errors.append(
                {
                    "persona": [
                        f"{persona.name} is not a named NPC this story uses. Name them in "
                        "one of its stakes or protected subjects first."
                    ]
                }
                if refused
                else {}
            )
        if any(row_errors):
            # Per row, as DRF reports nested line errors, so the dialog shows it on the line.
            raise serializers.ValidationError({"opponent_lines": row_errors})

    @staticmethod
    def _check_required_mission_cap(
        user: Any, merged: dict[str, Any], existing: dict[str, Any]
    ) -> None:
        """Non-staff ``required_mission`` is capped to the caller's ``scenario_scope_q`` (#3562).

        Without this, a non-staff GM could assign any catalog mission --
        including one restricted well above their GM level -- as a beat's
        required_mission, sidestepping the same scope the missions Studio API
        already enforces on that GM's authoring surface (#3565). Only checked
        when the value is set and actually changing -- an untouched
        required_mission on an existing beat (e.g. authored by staff) is left
        alone, matching the risk gate's snapshot-merge posture above.
        """
        from world.missions.models import MissionTemplate  # noqa: PLC0415
        from world.missions.permissions import scenario_scope_q  # noqa: PLC0415

        template = merged.get("required_mission")
        if template is None or template == existing.get("required_mission"):
            return
        in_scope = (
            MissionTemplate.objects.filter(scenario_scope_q(user)).filter(pk=template.pk).exists()
        )
        if not in_scope:
            raise serializers.ValidationError(
                {"required_mission": "Your GM level does not permit assigning this mission."}
            )

    def _check_stakes_lock(self, attrs: dict[str, Any]) -> None:
        """Reject a write that touches a priced field while a contract is locked (#3562).

        Mirrors ``_check_stake_beat_lock``'s posture (no staff bypass -- a
        locked contract is locked for everyone until resolved) but is
        beat-shaped rather than stake-shaped: it looks at *this* beat's own
        open activation and the fields on the incoming ``attrs``, reusing
        ``_STAKES_LOCKED_MESSAGE`` rather than calling that stake-shaped
        helper. Only fires on an actual value change -- a PATCH that repeats
        the stored value, or touches an unrelated field, passes through.
        """
        if self.instance is None:
            return
        from world.stories.services.stakes import get_open_activation  # noqa: PLC0415

        if get_open_activation(self.instance) is None:
            return
        locked_fields = (
            "risk",
            "target_level",
            "success_consequences",
            "failure_consequences",
            "expired_consequences",
        )
        for field_name in locked_fields:
            if field_name not in attrs:
                continue
            if attrs[field_name] != getattr(self.instance, field_name):
                raise serializers.ValidationError({field_name: _STAKES_LOCKED_MESSAGE})

    def _check_beat_ownership(self, user: Any, is_staff: bool, merged: dict[str, Any]) -> None:
        """Reject the write unless staff or the requesting user runs the episode's story.

        #1770 PR1 review, fold-in: DRF never calls has_object_permission on
        create, so IsBeatStoryOwnerOrStaff alone lets any authenticated user
        POST a Beat onto anyone's episode. The same rule is asked here. On
        re-point (the episode FK is being changed), the requesting user must run
        both the old and new episode's story.
        """
        if is_staff:
            return
        episode = merged.get("episode")
        old_episode = self.instance.episode if self.instance is not None else None
        is_repoint = (
            old_episode is not None and episode is not None and old_episode.pk != episode.pk
        )
        named = [episode, old_episode] if is_repoint else [episode]
        if not _runs_every_story(user, named):
            msg = "You do not have permission to author a beat on this episode."
            raise serializers.ValidationError(msg)

    def create(self, validated_data: dict[str, Any]) -> Beat:
        """Create the Beat, then its opponent/staged-template/staged-battle rows (#3425, #3569)."""
        opponent_lines_data = validated_data.pop("opponent_lines", [])
        staged_templates_data = validated_data.pop("staged_templates", [])
        staged_battle_data = validated_data.pop("staged_battle", _UNSET)
        beat = super().create(validated_data)
        self._sync_opponent_lines(beat, opponent_lines_data)
        self._sync_children(beat, "staged_templates", staged_templates_data, BeatStagedTemplate)
        self._sync_staged_battle(beat, staged_battle_data)
        return beat

    def update(self, instance: Beat, validated_data: dict[str, Any]) -> Beat:
        """Update the Beat, then diff-sync any child rows supplied (#3425, #3569).

        A field omitted entirely from the payload (``None`` from ``.pop``, as
        opposed to an empty list) is left untouched -- a PATCH that doesn't
        mention ``opponent_lines`` doesn't wipe out the beat's authored roster.
        ``staged_battle`` uses the ``_UNSET`` sentinel rather than ``None`` for
        "omitted" because ``None`` is itself a legal value there (delete the
        staged battle) -- see ``_sync_staged_battle``.
        """
        opponent_lines_data = validated_data.pop("opponent_lines", None)
        staged_templates_data = validated_data.pop("staged_templates", None)
        staged_battle_data = validated_data.pop("staged_battle", _UNSET)
        beat = super().update(instance, validated_data)
        if opponent_lines_data is not None:
            self._sync_opponent_lines(beat, opponent_lines_data)
        if staged_templates_data is not None:
            self._sync_children(beat, "staged_templates", staged_templates_data, BeatStagedTemplate)
        self._sync_staged_battle(beat, staged_battle_data)
        return beat

    @classmethod
    def _sync_opponent_lines(cls, beat: Beat, rows: list[dict[str, Any]]) -> None:
        """Diff-sync the opponent lines, then write each line's placement rows (#4361)."""
        rows = [dict(row) for row in rows]
        placements = [pop_placement_rows(row) for row in rows]
        lines = cls._sync_children(beat, "opponent_lines", rows, BeatOpponentLine)
        for line, placement in zip(lines, placements, strict=True):
            save_placement_rows(line, placement)

    @staticmethod
    def _sync_staged_battle(beat: Beat, data: dict[str, Any] | None | object) -> None:
        """Create/update/delete ``beat``'s staged battle from nested data (#3569).

        *data* is ``_UNSET`` when the client omitted ``staged_battle`` entirely
        (left untouched), ``None`` when the client explicitly asked to delete
        it, or the nested serializer's validated dict otherwise. ``full_clean()``
        after ``update_or_create`` fires ``BeatStagedBattle.clean()`` too, so the
        model's own invariant (ENCOUNTER-only, mutually exclusive with
        opponent_lines) also guards any caller that bypasses this serializer's
        ``validate()`` -- belt and braces, one extra query.

        Beat is a SharedMemoryModel, so the same Python ``beat`` instance can
        be resident across requests (e.g. two PATCHes in one test). Django's
        reverse-O2O descriptor caches whatever it first finds (including a
        "does not exist" ``None``) on ``beat._state.fields_cache``; left
        alone, that cache would still hold the pre-write answer when
        ``to_representation`` reads ``beat.staged_battle`` right after this
        method returns -- serializing a just-deleted instance raises (its pk
        was nulled by the delete), and a just-created one would misreport as
        absent. Popping the cache here forces a fresh query either way.
        """
        if data is _UNSET:
            return
        # Django's own field-cache API (FieldCacheMixin.delete_cached_value)
        # does exactly this pop under the hood; there's no public accessor
        # that isn't itself private, so noqa rather than reach for the
        # heavier beat.refresh_from_db() (reloads every field from the DB).
        beat._state.fields_cache.pop("staged_battle", None)  # noqa: SLF001
        if data is None:
            BeatStagedBattle.objects.filter(beat=beat).delete()
            return
        defaults = dict(data)
        lines = defaults.pop("unit_lines", None)
        staged, _created = BeatStagedBattle.objects.update_or_create(beat=beat, defaults=defaults)
        staged.full_clean()
        if lines is not None:
            BeatSerializer._sync_children(
                staged, "unit_lines", lines, BeatStagedBattleUnit, parent_field="staged_battle"
            )

    @staticmethod
    def _sync_children(
        parent: Beat | BeatStagedBattle,
        related_name: str,
        rows: list[dict[str, Any]],
        model: type[BeatOpponentLine] | type[BeatStagedTemplate] | type[BeatStagedBattleUnit],
        *,
        parent_field: str = "beat",
    ) -> list[Any]:
        """Diff *rows* against *parent*'s existing children by id (#3425, #3569).

        A row carrying an id matching an existing child updates it in place; a
        row with no id (or an id not found among this parent's children) creates
        a new row; any existing child whose id is absent from *rows* is
        deleted. Order is preserved because each row's own ``order`` field
        rides through untouched -- this helper doesn't renumber anything.
        *parent_field* names the FK new rows are created against -- ``"beat"``
        for opponent_lines/staged_templates, ``"staged_battle"`` for a staged
        battle's unit_lines.

        Shape (FK existence, the XOR invariant on staged templates, count's
        min-value) is already validated by the nested serializer's own field
        validators and ``validate()`` before this ever runs -- no second
        ``full_clean()`` pass here, so a real invariant break surfaces as the
        DB ``CheckConstraint``/FK error it actually is, not a silently
        swallowed one.
        """
        existing = {obj.pk: obj for obj in getattr(parent, related_name).all()}
        seen_ids: set[int] = set()
        saved: list[Any] = []
        for raw_row in rows:
            row = dict(raw_row)
            row_id = row.pop("id", None)
            child = existing.get(row_id) if row_id is not None else None
            if child is not None:
                for field_name, value in row.items():
                    setattr(child, field_name, value)
                child.save()
                seen_ids.add(row_id)
            else:
                child = model.objects.create(**{parent_field: parent}, **row)
            saved.append(child)
        stale_ids = set(existing) - seen_ids
        if stale_ids:
            model.objects.filter(pk__in=stale_ids).delete()
        return saved


# ---------------------------------------------------------------------------
# Phase 4 Wave 9: Author editor serializers
# ---------------------------------------------------------------------------


class TransitionRoutingRuleSerializer(serializers.ModelSerializer):
    """One routing rule as the graph and the author tree read it (#3563).

    Read-only. Rows are written through ``TransitionRequiredOutcomeSerializer``
    and ``save_with_outcomes``; this nested view adds the beat title and the
    stake's player summary so the rule renders without a second fetch.
    """

    beat_title = serializers.SerializerMethodField()
    stake_summary = serializers.SerializerMethodField()
    required_outcome = serializers.ChoiceField(
        choices=BeatOutcome.choices, allow_blank=True, read_only=True
    )
    required_stake_column = serializers.ChoiceField(
        choices=StakeResolutionColumn.choices, allow_blank=True, read_only=True
    )

    class Meta:
        model = TransitionRequiredOutcome
        fields = [
            "id",
            "beat",
            "beat_title",
            "required_outcome",
            "required_outcome_key",
            "stake",
            "stake_summary",
            "required_stake_column",
        ]
        read_only_fields = fields

    def get_beat_title(self, obj: TransitionRequiredOutcome) -> str:
        from world.stories.services.routing import beat_title  # noqa: PLC0415

        return beat_title(obj.beat)

    def get_stake_summary(self, obj: TransitionRequiredOutcome) -> str:
        return obj.stake.player_summary if obj.stake_id is not None else ""


class TransitionSerializer(serializers.ModelSerializer):
    """Full serializer for Transition — guarded episode graph edges.

    Read-only breadcrumb fields (source_episode_title, target_episode_title)
    provide context for the Wave 9 author editor without requiring extra lookups;
    they are served free via TransitionViewSet.queryset.select_related.

    ``required_outcomes`` is GM text: stripped for viewers who fail
    ``can_view_story_gm_text`` (#3563).
    """

    source_episode_title = serializers.CharField(source="source_episode.title", read_only=True)
    target_episode_title = serializers.SerializerMethodField()
    required_outcomes = TransitionRoutingRuleSerializer(
        many=True, read_only=True, source="cached_required_outcomes"
    )

    class Meta:
        model = Transition
        fields = [
            "id",
            "source_episode",
            "source_episode_title",
            "target_episode",
            "target_episode_title",
            "connection_type",
            "connection_summary",
            "order",
            "created_at",
            "required_outcomes",
        ]
        read_only_fields = [
            "id",
            "source_episode_title",
            "target_episode_title",
            "created_at",
            "required_outcomes",
        ]

    def get_target_episode_title(self, obj: Transition) -> str | None:
        """Return target episode title, or None when target is null (frontier)."""
        if obj.target_episode_id is None:
            return None
        return obj.target_episode.title

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        """The caller leads the story at both ends."""
        _refuse_unless_lead_gm(self, attrs.get("source_episode"), attrs.get("target_episode"))
        return attrs

    def to_representation(self, instance: Transition) -> dict[str, object]:
        data = super().to_representation(instance)
        if not _viewer_may_see_gm_text(self, instance.source_episode.chapter.story):
            data.pop("required_outcomes", None)
        return data


class EpisodeProgressionRequirementSerializer(serializers.ModelSerializer):
    """Full serializer for EpisodeProgressionRequirement.

    Records a beat that must reach ``required_outcome`` before any outbound
    transition fires from the episode.
    """

    beat = SeenBeatField()

    class Meta:
        model = EpisodeProgressionRequirement
        fields = [
            "id",
            "episode",
            "beat",
            "required_outcome",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        """The caller leads the episode's story and the beat's."""
        beat = attrs.get("beat")
        _refuse_unless_lead_gm(self, attrs.get("episode"), beat and beat.episode)
        return attrs


class TransitionRequiredOutcomeSerializer(serializers.ModelSerializer):
    """Full serializer for TransitionRequiredOutcome.

    Records a beat outcome that must be satisfied for this specific transition
    to be eligible when the episode is resolved. Stake-level routing (#1770
    PR2): when ``stake`` is set the requirement routes on the stake's
    StakeOutcome column (``required_stake_column``) and ``required_outcome``
    must be blank — exactly one predicate shape per row; validation mirrors
    TransitionRequiredOutcome.clean().
    """

    beat = SeenBeatField()
    stake = SeenStakeField(
        queryset=Stake.objects.all(), required=False, allow_null=True, default=None
    )

    class Meta:
        model = TransitionRequiredOutcome
        fields = [
            "id",
            "transition",
            "beat",
            "required_outcome",
            "required_outcome_key",
            "stake",
            "required_stake_column",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs: Any) -> Any:
        """The caller leads both stories; exactly one predicate shape, as the model clean()."""
        transition, named_beat = attrs.get("transition"), attrs.get("beat")
        _refuse_unless_lead_gm(
            self, transition and transition.source_episode, named_beat and named_beat.episode
        )
        existing: dict[str, Any] = {}
        if self.instance is not None:
            for field_name in (
                "beat",
                "stake",
                "required_outcome",
                "required_outcome_key",
                "required_stake_column",
            ):
                existing[field_name] = getattr(self.instance, field_name)
        merged = {**existing, **attrs}

        stake = merged.get("stake")
        required_outcome = merged.get("required_outcome") or ""
        required_outcome_key = merged.get("required_outcome_key") or ""
        required_stake_column = merged.get("required_stake_column") or ""
        beat = merged.get("beat")

        if stake is not None:
            self._validate_stake_row(
                stake, required_stake_column, required_outcome, required_outcome_key, beat
            )
        else:
            self._validate_outcome_row(required_outcome, required_stake_column)

        return attrs

    def _validate_stake_row(
        self,
        stake: Any,
        required_stake_column: str,
        required_outcome: str,
        required_outcome_key: str,
        beat: Any,
    ) -> None:
        """Validate a stake-level predicate row (stake set, outcome blank)."""
        if not required_stake_column:
            raise serializers.ValidationError(
                {"required_stake_column": "Required when stake is set."}
            )
        if required_outcome:
            msg = "Must be blank when stake is set (stake rows route on the stake column)."
            raise serializers.ValidationError({"required_outcome": msg})
        if required_outcome_key:
            msg = "Only beat-level routing rows may require an option key."
            raise serializers.ValidationError({"required_outcome_key": msg})
        if beat is not None and stake.beat_id != beat.pk:
            raise serializers.ValidationError(
                {"stake": "The stake must belong to this requirement's beat."}
            )

    def _validate_outcome_row(self, required_outcome: str, required_stake_column: str) -> None:
        """Validate a beat-level predicate row (outcome set, stake null)."""
        if not required_outcome:
            raise serializers.ValidationError(
                {"required_outcome": "Required when stake is not set."}
            )
        if required_stake_column:
            raise serializers.ValidationError(
                {"required_stake_column": "Only allowed when stake is set."}
            )


# ---------------------------------------------------------------------------
# Wave 13: Atomic transition save serializer
# ---------------------------------------------------------------------------


class OutcomeInputSerializer(serializers.Serializer):
    """Nested routing-predicate row for SaveTransitionWithOutcomesInputSerializer.

    Carries both predicate shapes (#1770 PR2): a beat-level row
    (``required_outcome`` set, ``stake`` null) or a stake-level row (``stake``
    + ``required_stake_column`` set, ``required_outcome`` blank). Validation
    mirrors TransitionRequiredOutcome.clean() so the editor bulk-save
    round-trips stake-level routing instead of silently dropping it.
    """

    beat = SeenBeatField()
    required_outcome = serializers.ChoiceField(
        choices=BeatOutcome.choices, required=False, allow_blank=True, default=""
    )
    required_outcome_key = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=100
    )
    stake = SeenStakeField(
        queryset=Stake.objects.all(), required=False, allow_null=True, default=None
    )
    required_stake_column = serializers.ChoiceField(
        choices=StakeResolutionColumn.choices, required=False, allow_blank=True, default=""
    )

    def validate_beat(self, beat: Beat) -> Beat:
        """Beat must belong to the source episode supplied via context."""
        source_episode: Episode | None = self.context.get("source_episode")
        if source_episode is not None and beat.episode_id != source_episode.pk:
            msg = "Beat does not belong to the source episode of this transition."
            raise serializers.ValidationError(msg)
        return beat

    def _validate_stake_row(
        self, *, stake, beat, required_outcome: str, required_outcome_key: str, column: str
    ) -> None:
        """A stake row routes on that stake's own column, never on a beat outcome."""
        if not column:
            raise serializers.ValidationError(
                {"required_stake_column": "Required when stake is set."}
            )
        if required_outcome:
            msg = "Must be blank when stake is set (stake rows route on the stake column)."
            raise serializers.ValidationError({"required_outcome": msg})
        if required_outcome_key:
            msg = "Only beat-level routing rows may require an option key."
            raise serializers.ValidationError({"required_outcome_key": msg})
        if stake.beat_id != beat.pk:
            raise serializers.ValidationError(
                {"stake": "The stake must belong to this requirement's beat."}
            )

    def _validate_beat_row(self, *, required_outcome: str, column: str) -> None:
        """A beat-level row routes on the beat's own outcome and carries no stake column."""
        if not required_outcome:
            raise serializers.ValidationError(
                {"required_outcome": "Required when stake is not set."}
            )
        if column:
            raise serializers.ValidationError(
                {"required_stake_column": "Only allowed when stake is set."}
            )

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        """Exactly one predicate shape, mirroring TransitionRequiredOutcome.clean()."""
        stake = attrs.get("stake")
        required_outcome = attrs.get("required_outcome") or ""
        column = attrs.get("required_stake_column") or ""
        if stake is None:
            self._validate_beat_row(required_outcome=required_outcome, column=column)
            return attrs
        self._validate_stake_row(
            stake=stake,
            beat=attrs["beat"],
            required_outcome=required_outcome,
            required_outcome_key=attrs.get("required_outcome_key") or "",
            column=column,
        )
        return attrs


class SaveTransitionWithOutcomesInputSerializer(serializers.Serializer):
    """Input for POST /api/transitions/save-with-outcomes/.

    Accepts the core Transition fields plus a nested list of routing predicates.
    Validates the whole payload before handing off to the service.

    Context required: none (the source_episode is read from transition.source_episode).
    """

    existing_id = serializers.PrimaryKeyRelatedField(
        queryset=Transition.objects.select_related("source_episode"),
        required=False,
        allow_null=True,
        default=None,
    )
    source_episode = serializers.PrimaryKeyRelatedField(queryset=Episode.objects.all())
    target_episode = serializers.PrimaryKeyRelatedField(
        queryset=Episode.objects.all(),
        required=False,
        allow_null=True,
        default=None,
    )
    connection_type = serializers.ChoiceField(
        choices=ConnectionType.choices,
        required=False,
        allow_blank=True,
        default="",
    )
    connection_summary = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
    )
    order = serializers.IntegerField(default=0, min_value=0)
    outcomes = OutcomeInputSerializer(many=True, required=False, default=list)

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        existing: Transition | None = attrs.get("existing_id")
        source_episode: Episode = attrs["source_episode"]
        target_episode: Episode | None = attrs.get("target_episode")

        # When updating, ensure the existing transition belongs to the same source episode.
        if existing is not None and existing.source_episode_id != source_episode.pk:
            msg = "existing_id transition does not belong to the given source_episode."
            raise serializers.ValidationError({"existing_id": msg})

        # target_episode must differ from source_episode (or be null for frontier).
        if target_episode is not None and target_episode.pk == source_episode.pk:
            msg = "target_episode must be different from source_episode."
            raise serializers.ValidationError({"target_episode": msg})

        # save-with-outcomes is a detail=False action, so has_object_permission has no row to
        # ask about: whether the caller leads every story the body names is decided here.
        rule_episodes = [row["beat"].episode for row in attrs["outcomes"]]
        _refuse_unless_lead_gm(self, source_episode, target_episode, *rule_episodes)

        # Pass source_episode into nested outcome serializer context (belt-and-suspenders;
        # the child serializer receives context via the serializer chain).
        return attrs


# ---------------------------------------------------------------------------
# Wave 11: Action endpoint input serializers
# ---------------------------------------------------------------------------


def _resolve_progress(episode: "Episode", progress_id: int | None) -> "AnyStoryProgress | None":
    """Return the active progress record for the episode's story.

    If progress_id is supplied, fetch it directly from the owner-appropriate
    table and require it to belong to this story and be active.
    Otherwise dispatch on story.owner via get_active_progress_for_story.
    """
    from world.stories.services.progress import get_active_progress_for_story  # noqa: PLC0415

    story = episode.chapter.story
    if progress_id is not None:
        match story.owner:
            case StoryOwner.CHARACTER:
                return StoryProgress.objects.filter(
                    pk=progress_id, story=story, is_active=True
                ).first()
            case StoryOwner.GROUP:
                return GroupStoryProgress.objects.filter(
                    pk=progress_id, story=story, is_active=True
                ).first()
            case StoryOwner.GLOBAL:
                return GlobalStoryProgress.objects.filter(
                    pk=progress_id, story=story, is_active=True
                ).first()
            case _:
                return None
    return get_active_progress_for_story(story)


class PromoteEpisodeInputSerializer(serializers.Serializer):
    """Input for POST /api/episodes/{id}/promote/.

    Context required:
        episode (Episode): the episode whose maturity is changing.

    Validates (Layer 2): mirrors ``promote_episode_maturity``'s PLOT-gate so a
    violation surfaces as a 400, not a service-raised 500. The gate only fires
    on an upward move *to* PLOT; lateral moves and demotions are never gated
    (non-linear sketchpad). The gate requires a non-empty resting_conclusion
    AND (an outbound transition OR is_ending).
    """

    _RANK = {
        StoryMaturity.PITCH: 0,
        StoryMaturity.OUTLINE: 1,
        StoryMaturity.PLOT: 2,
    }

    target = serializers.ChoiceField(choices=StoryMaturity.choices)

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        from world.stories.services.maturity import (  # noqa: PLC0415
            episode_meets_plot_gate,
        )

        episode: Episode = self.context["episode"]
        target: str = attrs["target"]

        current_rank = self._RANK[StoryMaturity(episode.maturity)]
        is_promotion = self._RANK[StoryMaturity(target)] > current_rank
        if target == StoryMaturity.PLOT and is_promotion and not episode_meets_plot_gate(episode):
            msg = MaturityPromotionError().user_message
            raise serializers.ValidationError({"target": msg})
        return attrs


class StartStoryInputSerializer(serializers.Serializer):
    """Input for POST /api/episodes/{id}/start/: no fields, only the rule (#5764).

    Context required:
        episode (Episode): the episode the story is to start on.

    Validates:
        - The story can start on it (``start_refusal``, the rule ``start_story`` keeps).
    """

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        from world.stories.services.episodes import start_refusal  # noqa: PLC0415

        refusal = start_refusal(self.context["episode"])
        if refusal is not None:
            raise serializers.ValidationError(refusal)
        return attrs


class ResolveEpisodeInputSerializer(serializers.Serializer):
    """Input for POST /api/episodes/{id}/resolve/.

    Context required:
        episode (Episode): the episode being resolved.

    Validates:
        - An active progress record exists for the episode's story.
        - That record stands on this episode (``resolve_refusal``).

    Routing is automatic (#3565): the transition fires by authored order, so
    this only ever resolves ``progress`` into validated_data.
    """

    progress_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    gm_notes = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        episode: Episode = self.context["episode"]

        progress = _resolve_progress(episode, attrs.get("progress_id"))
        if progress is None:
            raise serializers.ValidationError(
                {"non_field_errors": "No active progress record found for this episode's story."}
            )
        from world.stories.services.episodes import resolve_refusal  # noqa: PLC0415

        refusal = resolve_refusal(progress, episode)
        if refusal is not None:
            raise serializers.ValidationError({"non_field_errors": refusal})
        attrs["progress"] = progress
        return attrs


class EpisodeResolutionSerializer(serializers.ModelSerializer):
    """Read-only serializer for EpisodeResolution rows returned by the resolve action."""

    class Meta:
        model = EpisodeResolution
        fields = [
            "id",
            "episode",
            "character_sheet",
            "gm_table",
            "chosen_transition",
            "resolved_by",
            "era",
            "gm_notes",
            "resolved_at",
        ]
        read_only_fields = fields


class MarkBeatInputSerializer(serializers.Serializer):
    """Input for POST /api/beats/{id}/mark/.

    Context required:
        beat (Beat): the beat being marked.

    Validates:
        - beat.predicate_type == GM_MARKED.
        - An active progress record exists for the beat's story.

    Stores ``progress``, ``participants``, and ``extra_participants`` in validated_data.
    """

    outcome = serializers.ChoiceField(choices=BeatOutcome.choices)
    gm_notes = serializers.CharField(required=False, allow_blank=True, default="")
    progress_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    participants = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Persona.objects.all(),
        required=False,
        default=list,
        help_text=(
            "Required for GROUP-owned LEGEND_AWARD pools; ignored otherwise. "
            "List of Persona PKs who receive legend credit."
        ),
    )
    extra_participants = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Persona.objects.all(),
        required=False,
        default=list,
        help_text=(
            "CHARACTER owner only: additional personas to credit alongside the "
            "progress's primary persona."
        ),
    )
    danger_declared_after = serializers.ChoiceField(
        choices=RenownRisk.choices,
        required=False,
        default=RenownRisk.NONE,
        help_text=(
            "Danger a GM adds when marking the beat, beyond the risk set beforehand (#4599). "
            "Allowed but discouraged; never above the risk your GM level may author."
        ),
    )

    def validate_danger_declared_after(self, value: str) -> str:
        """A GM who is not staff may declare no more danger than they may author (rule 31)."""
        from world.gm.services import danger_problem  # noqa: PLC0415

        request = self.context.get("request")
        problem = danger_problem(request.user if request is not None else None, value)
        if problem:
            raise serializers.ValidationError(problem)
        return value

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        beat: Beat = self.context["beat"]

        if beat.predicate_type != BeatPredicateType.GM_MARKED:
            raise serializers.ValidationError(
                {
                    "non_field_errors": (
                        "Only GM_MARKED beats can be resolved via the mark endpoint."
                    )
                }
            )

        progress = _resolve_progress(beat.episode, attrs.get("progress_id"))
        if progress is None:
            raise serializers.ValidationError(
                {"non_field_errors": "No active progress record found for this beat's story."}
            )
        from world.stories.services.beats import legend_mark_refusal  # noqa: PLC0415

        refusal = legend_mark_refusal(
            progress=progress,
            beat=beat,
            outcome=attrs["outcome"],
            participants=attrs["participants"],
            extra_participants=attrs["extra_participants"],
        )
        if refusal is not None:
            raise serializers.ValidationError({"non_field_errors": refusal})
        attrs["progress"] = progress
        return attrs


class BeatCompletionSerializer(serializers.ModelSerializer):
    """Read-only serializer for BeatCompletion returned by the mark action."""

    class Meta:
        model = BeatCompletion
        fields = [
            "id",
            "beat",
            "character_sheet",
            "gm_table",
            "roster_entry",
            "outcome",
            "era",
            "gm_notes",
            "danger_declared_after",
            "recorded_at",
        ]
        read_only_fields = fields


class ContributeBeatInputSerializer(serializers.Serializer):
    """Input for POST /api/beats/{id}/contribute/.

    Context required:
        beat (Beat): the beat being contributed to.
        request: the DRF request (for is_staff and user ownership check).

    Validates:
        - beat.predicate_type == AGGREGATE_THRESHOLD.
        - character_sheet exists (PrimaryKeyRelatedField).
        - The requesting user owns the character_sheet, or is staff.
        - The character takes part in the beat's story or in its open stakes contract,
          unless the user is staff.

    Stores ``character_sheet`` instance in validated_data.
    """

    character_sheet = serializers.PrimaryKeyRelatedField(
        queryset=CharacterSheet.objects.select_related("character"),
    )
    points = serializers.IntegerField(min_value=1)
    source_note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        beat: Beat = self.context["beat"]
        request = self.context["request"]
        character_sheet = attrs["character_sheet"]

        if beat.predicate_type != BeatPredicateType.AGGREGATE_THRESHOLD:
            raise serializers.ValidationError(
                {"non_field_errors": "Only AGGREGATE_THRESHOLD beats accept contributions."}
            )

        if not request.user.is_staff and not account_may_play(request.user, character_sheet.pk):
            raise serializers.ValidationError(
                {"character_sheet": "You may only contribute for your own character."}
            )
        if not request.user.is_staff and not may_contribute_to_beat(character_sheet, beat):
            raise serializers.ValidationError(
                {"character_sheet": "That character is not part of this story."}
            )

        return attrs


class RequestClaimInputSerializer(serializers.Serializer):
    """Input for POST /api/assistant-gm-claims/request/.

    Validates:
        - beat exists, and is no Secret beat of a story somebody else runs (SeenBeatField).
        - beat.agm_eligible is True.

    Stores ``beat`` instance in validated_data.
    """

    beat = SeenBeatField()
    framing_note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_beat(self, beat: Beat) -> Beat:
        if not beat.agm_eligible:
            msg = "This beat is not flagged as available for Assistant GM claims."
            raise serializers.ValidationError(msg)
        return beat


class ApproveClaimInputSerializer(serializers.Serializer):
    """Input for POST /api/assistant-gm-claims/{id}/approve/.

    Context required:
        claim (AssistantGMClaim): the claim being approved.

    Validates:
        - claim.status == REQUESTED.
    """

    framing_note = serializers.CharField(required=False, allow_null=True, default=None)

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        claim: AssistantGMClaim = self.context["claim"]
        if claim.status != AssistantClaimStatus.REQUESTED:
            raise serializers.ValidationError(
                {"non_field_errors": "Only REQUESTED claims can be approved."}
            )
        return attrs


class RejectClaimInputSerializer(serializers.Serializer):
    """Input for POST /api/assistant-gm-claims/{id}/reject/.

    Context required:
        claim (AssistantGMClaim): the claim being rejected.

    Validates:
        - claim.status == REQUESTED.
    """

    note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        claim: AssistantGMClaim = self.context["claim"]
        if claim.status != AssistantClaimStatus.REQUESTED:
            raise serializers.ValidationError(
                {"non_field_errors": "Only REQUESTED claims can be rejected."}
            )
        return attrs


class CancelClaimInputSerializer(serializers.Serializer):
    """Input for POST /api/assistant-gm-claims/{id}/cancel/.

    Context required:
        claim (AssistantGMClaim): the claim being cancelled.

    Validates:
        - claim.status == REQUESTED (can only cancel before approval).
    """

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        claim: AssistantGMClaim = self.context["claim"]
        if claim.status != AssistantClaimStatus.REQUESTED:
            raise serializers.ValidationError(
                {"non_field_errors": "Only REQUESTED claims can be cancelled."}
            )
        return attrs


class CompleteClaimInputSerializer(serializers.Serializer):
    """Input for POST /api/assistant-gm-claims/{id}/complete/.

    Context required:
        claim (AssistantGMClaim): the claim being completed.

    Validates:
        - claim.status == APPROVED (can only complete approved claims).
    """

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        claim: AssistantGMClaim = self.context["claim"]
        if claim.status != AssistantClaimStatus.APPROVED:
            raise serializers.ValidationError(
                {"non_field_errors": "Only APPROVED claims can be completed."}
            )
        return attrs


class CancelSessionRequestInputSerializer(serializers.Serializer):
    """Input for POST /api/session-requests/{id}/cancel/.

    Context required:
        session_request (SessionRequest): the request being cancelled.

    Validates:
        - session_request.status == OPEN.
    """

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        session_request: SessionRequest = self.context["session_request"]
        if session_request.status != SessionRequestStatus.OPEN:
            raise serializers.ValidationError(
                {"non_field_errors": "Only OPEN session requests can be cancelled."}
            )
        return attrs


class ResolveSessionRequestInputSerializer(serializers.Serializer):
    """Input for POST /api/session-requests/{id}/resolve/.

    Context required:
        session_request (SessionRequest): the request being resolved.

    Validates:
        - session_request.status == SCHEDULED.
    """

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        session_request: SessionRequest = self.context["session_request"]
        if session_request.status != SessionRequestStatus.SCHEDULED:
            raise serializers.ValidationError(
                {"non_field_errors": "Only SCHEDULED session requests can be resolved."}
            )
        return attrs


class CreateEventFromSessionRequestInputSerializer(serializers.Serializer):
    """Input for POST /api/session-requests/{id}/create-event/.

    Context required:
        session_request (SessionRequest): the request being scheduled.
        request (Request): who schedules it, for the rooms staff and GMs may use.

    Validates:
        - session_request.status == OPEN.
        - host_persona exists (PrimaryKeyRelatedField).
        - the host, if the requester plays them, or the requester may hold an event in the
          room (#5034), and the room is free then.

    Stores ``host_persona`` instance in validated_data.
    """

    name = serializers.CharField()
    scheduled_real_time = serializers.DateTimeField()
    host_persona = serializers.PrimaryKeyRelatedField(queryset=Persona.objects.all())
    location_id = serializers.IntegerField()
    description = serializers.CharField(required=False, allow_blank=True, default="")
    is_public = serializers.BooleanField(required=False, default=True)

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        session_request: SessionRequest = self.context["session_request"]
        if session_request.status != SessionRequestStatus.OPEN:
            raise serializers.ValidationError(
                {"non_field_errors": "Only OPEN session requests can be scheduled."}
            )
        location = RoomProfile.objects.filter(pk=attrs["location_id"]).first()
        account = self.context["request"].user
        host = attrs["host_persona"]
        # A host somebody else plays lends the GM no room of theirs.
        standing_of = host if account_may_play(account, host.character_sheet_id) else None
        if location is None or not may_hold_event_in(location, standing_of, account=account):
            raise serializers.ValidationError({"location_id": EventError.ROOM_NOT_YOURS})
        if location.is_public and not attrs["is_public"]:
            raise serializers.ValidationError(
                {"non_field_errors": EventError.PRIVATE_IN_PUBLIC_ROOM}
            )
        if not validate_location_gap(location.pk, attrs["scheduled_real_time"]):
            raise serializers.ValidationError({"scheduled_real_time": EventError.LOCATION_GAP})
        return attrs


class StoryLogSerializer(serializers.Serializer):
    """Renders a list of StoryLogBeatEntry / StoryLogEpisodeEntry dataclasses to JSON.

    Usage::

        entries = serialize_story_log(story=story, progress=progress, viewer_role=role)
        return Response(StoryLogSerializer(entries).data)

    Each entry is serialized per-type via isinstance dispatch. The ``entry_type``
    field distinguishes beat_completion from episode_resolution for frontend rendering.
    """

    entries = serializers.SerializerMethodField()

    def get_entries(self, log_entries: list) -> list[dict[str, Any]]:
        """Serialize each entry using per-type logic."""
        return [self._serialize_entry(e) for e in log_entries]

    def _serialize_entry(self, entry: StoryLogBeatEntry | StoryLogEpisodeEntry) -> dict[str, Any]:
        if isinstance(entry, StoryLogBeatEntry):
            return self._serialize_beat(entry)
        return self._serialize_episode(entry)

    def _serialize_beat(self, entry: StoryLogBeatEntry) -> dict[str, Any]:
        beat = entry.beat
        completion = entry.completion
        return {
            "entry_type": "beat_completion",
            "beat_id": beat.pk,
            "episode_id": beat.episode_id,
            "recorded_at": completion.recorded_at,
            "outcome": completion.outcome,
            "visibility": beat.visibility,
            "player_hint": entry.visible_player_hint,
            "player_resolution_text": entry.visible_player_resolution_text,
            "internal_description": entry.visible_internal_description,
            "gm_notes": entry.visible_gm_notes,
            "danger_declared_after": entry.visible_danger_declared_after,
        }

    def _serialize_episode(self, entry: StoryLogEpisodeEntry) -> dict[str, Any]:
        resolution = entry.resolution
        trans = resolution.chosen_transition
        target = trans.target_episode if trans else None
        return {
            "entry_type": "episode_resolution",
            "episode_id": resolution.episode_id,
            "episode_title": resolution.episode.title,
            "resolved_at": resolution.resolved_at,
            "transition_id": trans.pk if trans else None,
            "target_episode_id": target.pk if target else None,
            "target_episode_title": target.title if target else None,
            "connection_type": trans.connection_type if trans else "",
            "connection_summary": trans.connection_summary if trans else "",
            "internal_notes": entry.visible_internal_notes,
        }

    def to_representation(self, instance: list) -> dict[str, Any]:
        """Accept the log entries list as the instance."""
        return {"entries": self.get_entries(instance)}


# ---------------------------------------------------------------------------
# Wave 2: Table assignment input serializers
# ---------------------------------------------------------------------------


class AssignStoryToTableInputSerializer(serializers.Serializer):
    """Input for POST /api/stories/{id}/assign-to-table/.

    Validates that the requesting user is the Lead GM of the destination table
    (or staff). The story-side permission (may this story leave where it is?) is
    ``IsLeadGMOfDestinationTableOrStaff.has_object_permission``.
    """

    table = serializers.PrimaryKeyRelatedField(
        queryset=GMTable.objects.filter(status=GMTableStatus.ACTIVE),
    )

    def validate_table(self, table: GMTable) -> GMTable:
        """Verify the requesting user can assign stories to this table."""
        request = self.context.get("request")
        if request is None:
            msg = _REQUEST_CONTEXT_REQUIRED_MESSAGE
            raise serializers.ValidationError(msg)
        user = request.user
        if user.is_staff:
            return table
        from world.gm.models import GMProfile  # noqa: PLC0415

        try:
            gm_profile = user.gm_profile
        except GMProfile.DoesNotExist:
            msg = "You must be a GM to assign stories to a table."
            raise serializers.ValidationError(msg) from None
        if table.gm_id != gm_profile.pk:
            msg = "You can only assign stories to your own table."
            raise serializers.ValidationError(msg)
        return table


class AssignStoryInputSerializer(serializers.Serializer):
    """Input for POST /api/stories/{id}/assign-to-owner/ (Task B2).

    Lifts a Story out of UNASSIGNED owner: picks the owner and the matching
    target so a progress record can be created.

    Layer 2 invariant — owner <-> target:
        - CHARACTER requires ``character_sheet`` and forbids ``gm_table``.
        - GROUP requires ``gm_table`` and forbids ``character_sheet``.
        - GLOBAL forbids both targets.
        - UNASSIGNED is not an acceptable input owner (you cannot assign a
          story *to* unassigned); the ChoiceField excludes it so it 400s.

    For a GM who is not staff the table is the story's own, and the character has an
    active seat there (#5693).
    """

    owner = serializers.ChoiceField(
        choices=[
            (choice.value, choice.label) for choice in StoryOwner if choice != StoryOwner.UNASSIGNED
        ],
    )
    character_sheet = serializers.PrimaryKeyRelatedField(
        queryset=CharacterSheet.objects.all(),
        required=False,
        allow_null=True,
    )
    gm_table = serializers.PrimaryKeyRelatedField(
        queryset=GMTable.objects.all(),
        required=False,
        allow_null=True,
    )

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        """Enforce the owner <-> target invariant.

        Precondition: the target story must currently be UNASSIGNED. The
        assign contract is "lift a story OUT of UNASSIGNED"; re-assigning an
        already-scoped story would either 500 (duplicate progress record) or
        silently corrupt data (owner change with a stale character_sheet and
        an orphan progress row), so it is rejected as invalid input here.
        """
        story = self.context["story"]
        if story.owner != StoryOwner.UNASSIGNED:
            msg = "This story is already assigned to an owner and cannot be re-assigned."
            raise serializers.ValidationError({"owner": msg})

        self._validate_owner_target_invariant(attrs)
        if attrs["owner"] == StoryOwner.GLOBAL:
            self._validate_global_scope_authoring()
        elif not self.context["request"].user.is_staff:
            self._validate_target_at_story_table(story, attrs)
        return attrs

    @staticmethod
    def _validate_target_at_story_table(story: Story, attrs: Any) -> None:
        """A GM starts the story at its own table, for a character seated there (#5693)."""
        from world.gm.services import table_seats_sheet  # noqa: PLC0415

        gm_table, sheet = attrs.get("gm_table"), attrs.get("character_sheet")
        if gm_table is not None and gm_table != story.primary_table:
            msg = "Choose the table this story is at."
            raise serializers.ValidationError({"gm_table": msg})
        if sheet is not None and not table_seats_sheet(story.primary_table, sheet):
            msg = "Choose a character who sits at this story's table."
            raise serializers.ValidationError({"character_sheet": msg})

    def _validate_global_scope_authoring(self) -> None:
        """Gate GLOBAL-owned authoring to staff or a permitting GMLevelCap (#3304).

        Mirrors ``_gm_allows_custom_stakes``'s most-restrictive fallback: no
        request in context, no GMProfile, or no cap row all refuse.
        """
        request = self.context.get("request")
        user = request.user if request is not None else None
        if user is not None and user.is_staff:
            return
        if user is None or not _gm_allows_global_scope(user):
            msg = "Your GM level does not permit authoring a story with a Global owner."
            raise serializers.ValidationError({"owner": msg})

    @staticmethod
    def _validate_owner_target_invariant(attrs: Any) -> None:
        """Enforce the owner <-> target invariant (CHARACTER/GROUP/GLOBAL)."""
        owner = attrs["owner"]
        character_sheet = attrs.get("character_sheet")
        gm_table = attrs.get("gm_table")

        if owner == StoryOwner.CHARACTER:
            if character_sheet is None:
                msg = "CHARACTER owner requires a character_sheet."
                raise serializers.ValidationError({"character_sheet": msg})
            if gm_table is not None:
                msg = "CHARACTER owner does not accept a gm_table."
                raise serializers.ValidationError({"gm_table": msg})
        elif owner == StoryOwner.GROUP:
            if gm_table is None:
                msg = "GROUP owner requires a gm_table."
                raise serializers.ValidationError({"gm_table": msg})
            if character_sheet is not None:
                msg = "GROUP owner does not accept a character_sheet."
                raise serializers.ValidationError({"character_sheet": msg})
        elif owner == StoryOwner.GLOBAL:
            if character_sheet is not None:
                msg = "GLOBAL owner does not accept a character_sheet."
                raise serializers.ValidationError({"character_sheet": msg})
            if gm_table is not None:
                msg = "GLOBAL owner does not accept a gm_table."
                raise serializers.ValidationError({"gm_table": msg})


# ---------------------------------------------------------------------------
# Wave 3: StoryGMOffer serializers
# ---------------------------------------------------------------------------


class StoryGMOfferSerializer(serializers.ModelSerializer):
    """Read serializer for StoryGMOffer records."""

    class Meta:
        model = StoryGMOffer
        fields = [
            "id",
            "story",
            "offered_to",
            "offered_by_account",
            "status",
            "message",
            "response_note",
            "created_at",
            "responded_at",
            "updated_at",
        ]
        read_only_fields = fields


class GroupStoryRequestSerializer(serializers.ModelSerializer):
    """Read serializer for GroupStoryRequest — the covenant-GM recruitment queue (#2119)."""

    class Meta:
        model = GroupStoryRequest
        fields = [
            "id",
            "covenant",
            "message",
            "status",
            "claimed_by",
            "created_story",
            "created_at",
            "responded_at",
            "updated_at",
        ]
        read_only_fields = fields


class OfferStoryToGMInputSerializer(serializers.Serializer):
    """Input for POST /api/stories/{id}/offer-to-gm/.

    Context required:
        story (Story): the story being offered (resolved by get_object()).
        request: DRF request (for user identity + staff check).

    Validates:
        - story.owner == CHARACTER (service will catch this, but serializer validates first)
        - story.primary_table is None
        - gm_profile_id points to an existing GMProfile

    Stores ``offered_to`` (GMProfile) in validated_data.
    """

    gm_profile_id = serializers.IntegerField()
    message = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_gm_profile_id(self, value: int) -> int:
        from world.gm.models import GMProfile  # noqa: PLC0415

        if not GMProfile.objects.filter(pk=value).exists():
            msg = "No GM with that profile ID exists."
            raise serializers.ValidationError(msg)
        return value

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        story: Story = self.context["story"]
        request = self.context["request"]

        # Permission: only the owner of a CHARACTER-owned story (or staff) can offer this story.
        if not request.user.is_staff:
            if story.owner != StoryOwner.CHARACTER or story.character_sheet_id is None:
                msg = "Only a story with a Personal owner and a character can be offered to a GM."
                raise serializers.ValidationError({"non_field_errors": msg})
            if not account_may_play(request.user, story.character_sheet_id):
                msg = "You can only offer your own story."
                raise serializers.ValidationError({"non_field_errors": msg})

        if story.owner != StoryOwner.CHARACTER:
            msg = "Only a story with a Personal owner can be offered to a GM."
            raise serializers.ValidationError({"non_field_errors": msg})
        if story.primary_table_id is not None:
            raise serializers.ValidationError({"non_field_errors": StoryGMOfferError.HAS_A_TABLE})

        from world.gm.models import GMProfile  # noqa: PLC0415
        from world.stories.services.tables import offer_is_waiting  # noqa: PLC0415

        attrs["offered_to"] = GMProfile.objects.get(pk=attrs["gm_profile_id"])
        if offer_is_waiting(story, attrs["offered_to"]):
            raise serializers.ValidationError(
                {"non_field_errors": StoryGMOfferWaitingError().user_message}
            )
        return attrs


class AcceptOfferInputSerializer(serializers.Serializer):
    """Input for POST /api/story-gm-offers/{id}/accept/.

    Context required:
        offer (StoryGMOffer): the offer being accepted.

    Validates:
        - offer.status == PENDING
        - the story has no table yet (another GM may have it since the offer was made)
    """

    response_note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        offer: StoryGMOffer = self.context["offer"]
        if offer.status != StoryGMOfferStatus.PENDING:
            msg = "Only PENDING offers can be accepted."
            raise serializers.ValidationError({"non_field_errors": msg})
        if offer.story.primary_table_id is not None:
            raise serializers.ValidationError({"non_field_errors": StoryGMOfferError.HAS_A_TABLE})
        return attrs


class DeclineOfferInputSerializer(serializers.Serializer):
    """Input for POST /api/story-gm-offers/{id}/decline/.

    Context required:
        offer (StoryGMOffer): the offer being declined.

    Validates:
        - offer.status == PENDING
    """

    response_note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        offer: StoryGMOffer = self.context["offer"]
        if offer.status != StoryGMOfferStatus.PENDING:
            msg = "Only PENDING offers can be declined."
            raise serializers.ValidationError({"non_field_errors": msg})
        return attrs


class WithdrawOfferInputSerializer(serializers.Serializer):
    """Input for POST /api/story-gm-offers/{id}/withdraw/.

    Context required:
        offer (StoryGMOffer): the offer being withdrawn.

    Validates:
        - offer.status == PENDING
    """

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        offer: StoryGMOffer = self.context["offer"]
        if offer.status != StoryGMOfferStatus.PENDING:
            msg = "Only PENDING offers can be withdrawn."
            raise serializers.ValidationError({"non_field_errors": msg})
        return attrs


# ---------------------------------------------------------------------------
# #2002: Crossover invite serializers
# ---------------------------------------------------------------------------


class CrossoverInviteSerializer(serializers.ModelSerializer):
    """Read serializer for CrossoverInvite records (#2002)."""

    from_gm_account = serializers.IntegerField(read_only=True)

    class Meta:
        model = CrossoverInvite
        fields = [
            "id",
            "event",
            "from_gm",
            "from_gm_account",
            "to_story",
            "proposed_episode",
            "accepted_episode",
            "message",
            "response_note",
            "status",
            "created_at",
            "responded_at",
            "updated_at",
        ]
        read_only_fields = fields


class CrossoverInviteCreateSerializer(serializers.Serializer):
    """Input for POST /api/crossover-invites/.

    Context required:
        request: DRF request (for user identity + GMProfile resolution).

    Validates:
        - to_story exists (PrimaryKeyRelatedField).
        - event exists (PrimaryKeyRelatedField).
        - proposed_episode (if given) belongs to to_story.

    Stores ``from_gm`` (GMProfile) in validated_data.
    """

    event = serializers.PrimaryKeyRelatedField(queryset=Event.objects.all())
    to_story = serializers.PrimaryKeyRelatedField(queryset=Story.objects.all())
    proposed_episode = serializers.PrimaryKeyRelatedField(
        queryset=Episode.objects.all(), required=False
    )
    message = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        ep = attrs.get("proposed_episode")
        if ep is not None and ep.chapter.story_id != attrs["to_story"].pk:
            msg = "proposed_episode does not belong to to_story."
            raise serializers.ValidationError({"proposed_episode": msg})
        return attrs


class CrossoverInviteAcceptSerializer(serializers.Serializer):
    """Input for POST /api/crossover-invites/{id}/accept/.

    Context required:
        invite (CrossoverInvite): the invite being accepted.

    Validates:
        - invite.status == PENDING
    """

    accepted_episode = serializers.PrimaryKeyRelatedField(
        queryset=Episode.objects.all(), required=False
    )
    response_note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        invite: CrossoverInvite = self.context["invite"]
        if invite.status != CrossoverInviteStatus.PENDING:
            msg = "Only PENDING crossover invites can be accepted."
            raise serializers.ValidationError({"non_field_errors": msg})
        return attrs


class CrossoverInviteDeclineSerializer(serializers.Serializer):
    """Input for POST /api/crossover-invites/{id}/decline/.

    Context required:
        invite (CrossoverInvite): the invite being declined.

    Validates:
        - invite.status == PENDING
    """

    response_note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        invite: CrossoverInvite = self.context["invite"]
        if invite.status != CrossoverInviteStatus.PENDING:
            msg = "Only PENDING crossover invites can be declined."
            raise serializers.ValidationError({"non_field_errors": msg})
        return attrs


class CrossoverInviteWithdrawSerializer(serializers.Serializer):
    """Input for POST /api/crossover-invites/{id}/withdraw/.

    Context required:
        invite (CrossoverInvite): the invite being withdrawn.

    Validates:
        - invite.status == PENDING
    """

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        invite: CrossoverInvite = self.context["invite"]
        if invite.status != CrossoverInviteStatus.PENDING:
            msg = "Only PENDING crossover invites can be withdrawn."
            raise serializers.ValidationError({"non_field_errors": msg})
        return attrs


# ---------------------------------------------------------------------------
# Wave 10: TableBulletin serializers
# ---------------------------------------------------------------------------


class TableBulletinReplySerializer(serializers.ModelSerializer):
    """Read serializer for TableBulletinReply."""

    class Meta:
        model = TableBulletinReply
        fields = [
            "id",
            "post",
            "author_persona",
            "body",
            "created_at",
        ]
        read_only_fields = ["id", "post", "author_persona", "created_at"]


class TableBulletinPostSerializer(serializers.ModelSerializer):
    """Read serializer for TableBulletinPost — includes nested reply list.

    Replies are read from ``replies_cached`` (set by the ViewSet's
    Prefetch to_attr) when available, falling back to the reverse manager.
    """

    replies = serializers.SerializerMethodField()

    class Meta:
        model = TableBulletinPost
        fields = [
            "id",
            "table",
            "story",
            "author_persona",
            "title",
            "body",
            "allow_replies",
            "created_at",
            "updated_at",
            "replies",
        ]
        read_only_fields = [
            "id",
            "table",
            "story",
            "author_persona",
            "created_at",
            "updated_at",
            "replies",
        ]

    def get_replies(self, obj: Any) -> list[Any]:
        """Return cached replies (from Prefetch to_attr) or query the DB."""
        # Suppression justified: queryset annotation probe; absent outside the annotating viewset.
        reply_list = getattr(obj, "replies_cached", None)  # noqa: GETATTR_LITERAL
        if reply_list is None:
            reply_list = list(obj.replies.select_related("author_persona").all())
        return TableBulletinReplySerializer(reply_list, many=True).data


def resolve_own_bulletin_persona(request: Any, view: Any, supplied: Persona | None) -> Persona:
    """Return the persona to author a bulletin as, enforcing account ownership.

    A GM table is account-scoped, not character-scoped (2026-07 audit): the web
    surface has no in-game persona to pass, so ``supplied`` is normally ``None``
    and we use the face the request is acting as (``view.acting_persona``, the
    ``ActingPersonaMixin`` answer: the tab's character, else the saved selection).
    When a persona IS supplied it must belong to
    the requesting account — the ownership check the serializer docstrings always
    claimed but never enforced (a foreign persona would previously have posted
    successfully).
    """
    from world.scenes.interaction_permissions import get_account_personas  # noqa: PLC0415

    if request is None or view is None:
        msg = _REQUEST_CONTEXT_REQUIRED_MESSAGE
        raise serializers.ValidationError(msg)

    if supplied is not None:
        # Staff act administratively and may author as any persona (they already
        # bypass the table-ownership check); a non-staff caller's supplied
        # persona must belong to their own account.
        if not request.user.is_staff:
            owned_ids = set(get_account_personas(request))
            if supplied.pk not in owned_ids:
                msg = "That persona does not belong to your account."
                raise serializers.ValidationError({"author_persona": msg})
        return supplied

    acting = cast("ActingPersonaMixin", view).acting_persona
    if acting is None:
        msg = "You have no character to author a bulletin as."
        raise serializers.ValidationError({"author_persona": msg})
    return acting


class CreateBulletinPostInputSerializer(serializers.Serializer):
    """Input for POST /api/table-bulletin-posts/.

    Validates:
    - ``table`` exists and user is its Lead GM (or staff)
    - ``story`` (if set) belongs to ``table`` (story.primary_table == table)
    - ``author_persona`` belongs to the requesting user's account

    ``author_persona`` is optional (2026-07 audit): a GM table is account-scoped,
    not tied to a specific character, so the frontend has no in-game persona to
    pass — omit it and the requester's own persona is resolved server-side.
    When supplied, it MUST belong to the requesting account (the ownership check
    the docstring always claimed but never enforced).

    Stores validated model instances in validated_data.
    """

    table = serializers.PrimaryKeyRelatedField(queryset=GMTable.objects.all())
    story = serializers.PrimaryKeyRelatedField(
        queryset=Story.objects.all(),
        required=False,
        allow_null=True,
        default=None,
    )
    author_persona = serializers.PrimaryKeyRelatedField(
        queryset=Persona.objects.all(),
        required=False,
        default=None,
    )
    title = serializers.CharField(max_length=200)
    body = serializers.CharField()
    allow_replies = serializers.BooleanField(required=False, default=True)

    def validate_table(self, table: GMTable) -> GMTable:
        """User must be the Lead GM of the table (or staff)."""
        request = self.context.get("request")
        if request is None:
            msg = _REQUEST_CONTEXT_REQUIRED_MESSAGE
            raise serializers.ValidationError(msg)
        if request.user.is_staff:
            return table
        try:
            gm_profile = request.user.gm_profile
        except GMProfile.DoesNotExist:
            msg = "You must be a GM to post bulletins."
            raise serializers.ValidationError(msg) from None
        if table.gm_id != gm_profile.pk:
            msg = "You can only post bulletins to your own table."
            raise serializers.ValidationError(msg)
        return table

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        """Validate story↔table and resolve/authorize the author persona."""
        table: GMTable = attrs["table"]
        story: Story | None = attrs.get("story")
        if story is not None and story.primary_table_id != table.pk:
            msg = "The selected story is not assigned to this table."
            raise serializers.ValidationError({"story": msg})
        attrs["author_persona"] = resolve_own_bulletin_persona(
            self.context.get("request"), self.context.get("view"), attrs.get("author_persona")
        )
        return attrs


class UpdateBulletinPostInputSerializer(serializers.Serializer):
    """Input for PATCH /api/table-bulletin-posts/{id}/.

    Only the post author (Lead GM of the table) or staff may edit.
    No field is required; all are optional.
    """

    title = serializers.CharField(max_length=200, required=False)
    body = serializers.CharField(required=False)
    allow_replies = serializers.BooleanField(required=False)


class CreateBulletinReplyInputSerializer(serializers.Serializer):
    """Input for POST /api/table-bulletin-replies/.

    Validates:
    - ``post`` exists
    - post.allow_replies=True (or user is staff)
    - requesting user has read access to the post
    - ``author_persona`` belongs to the requesting user's account

    Stores validated model instances in validated_data.
    """

    post = serializers.PrimaryKeyRelatedField(queryset=TableBulletinPost.objects.all())
    author_persona = serializers.PrimaryKeyRelatedField(
        queryset=Persona.objects.all(),
        required=False,
        default=None,
    )
    body = serializers.CharField()

    def validate_post(self, post: TableBulletinPost) -> TableBulletinPost:
        """Verify replies are enabled on this post (staff bypass)."""
        request = self.context.get("request")
        if request is None:
            msg = _REQUEST_CONTEXT_REQUIRED_MESSAGE
            raise serializers.ValidationError(msg)
        if not post.allow_replies and not request.user.is_staff:
            msg = "Replies are disabled on this post."
            raise serializers.ValidationError(msg)
        # Also check that the user can read the post.
        from world.stories.permissions import _user_can_read_bulletin_post  # noqa: PLC0415

        if not _user_can_read_bulletin_post(request.user, post):
            msg = "You do not have access to this bulletin post."
            raise serializers.ValidationError(msg)
        return post

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        """Resolve/authorize the author persona (optional → own persona, #audit2)."""
        attrs["author_persona"] = resolve_own_bulletin_persona(
            self.context.get("request"), self.context.get("view"), attrs.get("author_persona")
        )
        return attrs


class UpdateBulletinReplyInputSerializer(serializers.Serializer):
    """Input for PATCH /api/table-bulletin-replies/{id}/.

    Only the reply author or staff may edit.
    """

    body = serializers.CharField()


# ---------------------------------------------------------------------------
# StoryNote serializer (append-only OOC authorial memory)
# ---------------------------------------------------------------------------


class StoryNoteSerializer(serializers.ModelSerializer):
    """List + create serializer for StoryNote (append-only, GM/staff/owner only).

    ``author_account`` is set from the requesting account (Evennia AccountDB)
    in ``create()`` — it is never accepted from client input, and its number is
    never sent: a reader gets ``author_name``.
    """

    story = serializers.PrimaryKeyRelatedField(queryset=Story.objects.all())
    author_name = serializers.SerializerMethodField()

    class Meta:
        model = StoryNote
        fields = ["id", "story", "author_name", "body", "created_at"]
        read_only_fields = ["id", "author_name", "created_at"]

    def get_author_name(self, note: StoryNote) -> str | None:
        """A GM's account name. A player who owns the story is not named (#5833)."""
        from world.stories.permissions import user_is_staff_or_story_gm  # noqa: PLC0415

        author = note.author_account
        if author is None:
            return None
        story = note.story
        # A GM who no longer runs the story still signs theirs, unless the story is their own.
        former_gm = (
            author.gm_profile_or_none is not None and author.pk not in story.owner_account_ids
        )
        active_gms = self.context.get("active_gms")
        if former_gm or user_is_staff_or_story_gm(author, story, active_gms=active_gms):
            return author.username
        return "Story owner"

    def validate_story(self, story: Story) -> Story:
        """Create-scope (Layer 2): requester must be able to access the story.

        Mirrors the object-level access predicate used by the permission
        class and queryset (staff, story owner, active GM, or Lead GM of the
        story's primary table).
        """
        from world.stories.permissions import (  # noqa: PLC0415
            _user_can_access_story_notes,
        )

        user = self.context["request"].user
        if not _user_can_access_story_notes(user, story):
            msg = "Only staff, the story owner, or an active GM may add notes to this story."
            raise serializers.ValidationError(msg)
        return story

    def validate_body(self, value: str) -> str:
        """Reject blank/whitespace-only note bodies."""
        if not value.strip():
            msg = "Note body cannot be blank."
            raise serializers.ValidationError(msg)
        return value

    def create(self, validated_data: dict[str, Any]) -> StoryNote:
        """Stamp author_account from the requesting account before saving."""
        request = self.context["request"]
        validated_data["author_account"] = request.user
        return cast(Any, StoryNote).objects.create(**validated_data)


# ---------------------------------------------------------------------------
# #1770 PR1: Stakes-contract engine serializers
# ---------------------------------------------------------------------------


class RiskCalibrationSerializer(serializers.ModelSerializer):
    """Full serializer for RiskCalibration (#1770 pillar 5).

    Staff-write / authenticated-read — enforced by IsStaffOrReadOnly on the
    ViewSet, not here.
    """

    class Meta:
        model = RiskCalibration
        fields = [
            "id",
            "risk",
            "severity_floor_total",
            "severity_ceiling",
            "max_fuse_hops",
            "reward_floor",
            "reward_ceiling",
        ]
        read_only_fields = ["id"]


class StakeTemplateSerializer(serializers.ModelSerializer):
    """Full serializer for StakeTemplate (#1770 pillar 5, menu-first catalog).

    Staff-write / authenticated-read — enforced by IsStaffOrReadOnly on the
    ViewSet, not here.
    """

    class Meta:
        model = StakeTemplate
        fields = [
            "id",
            "name",
            "subject_kind",
            "severity",
            "min_risk",
            "max_risk",
            "player_summary_template",
            "description",
            "is_active",
        ]
        read_only_fields = ["id"]


def _check_stake_beat_lock(beat: Any, old_beat: Any, is_repoint: bool) -> None:
    """Reject the write if the effective beat (or, on re-point, the old beat) is locked.

    #1770 PR1 review: re-pointing a Stake to/from a locked beat must be rejected
    either way, not just checked against the incoming beat.
    """
    from world.stories.services.stakes import get_open_activation  # noqa: PLC0415

    beats_to_check = [beat] if not is_repoint else [beat, old_beat]
    for candidate in beats_to_check:
        if candidate is not None and get_open_activation(candidate) is not None:
            msg = _STAKES_LOCKED_MESSAGE
            raise serializers.ValidationError(msg)


def refuse_closed_contract(beat: Beat) -> None:
    """Refuse a change to the stakes contract of a beat that is locked or has completed."""
    from world.stories.services.stakes import get_open_activation  # noqa: PLC0415

    if get_open_activation(beat) is not None:
        raise serializers.ValidationError(_STAKES_LOCKED_MESSAGE)
    if beat.outcome != BeatOutcome.UNSATISFIED:
        msg = "This beat has completed; its stakes contract can no longer be edited."
        raise serializers.ValidationError(msg)


def refuse_if_played(beats: QuerySet[Beat], episodes: QuerySet[Episode] | None = None) -> None:
    """Refuse to delete a part of a story when anything in it was played (#5764).

    A completed beat, a player's points toward one, a resolved episode and an open contract are
    the record of what happened to a player, and deleting the part would delete them with it.
    So would the session request of the episode a run stands on. A mission, a fight, a battle or
    a scene that is still running a beat would lose where its result goes.
    """
    from world.battles.constants import BattleOutcome  # noqa: PLC0415
    from world.battles.models import Battle  # noqa: PLC0415
    from world.combat.models import CombatEncounter  # noqa: PLC0415
    from world.missions.constants import MissionStatus  # noqa: PLC0415
    from world.missions.models import MissionInstance  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415
    from world.scenes.models import Scene  # noqa: PLC0415

    played = beats.filter(
        Q(completions__isnull=False)
        | Q(aggregate_contributions__isnull=False)
        | Q(stake_activations__isnull=False, stake_activations__resolved_at__isnull=True)
    ).exists()
    if not played and episodes is not None:
        played = episodes.filter(
            Q(resolutions__isnull=False)
            | Q(active_progress_records__isnull=False)
            | Q(active_group_progress_records__isnull=False)
            | Q(active_global_progress_records__isnull=False)
        ).exists()
    if not played:
        in_play = (
            MissionInstance.objects.filter(source_beat__in=beats, status=MissionStatus.ACTIVE),
            CombatEncounter.objects.filter(story_beat__in=beats).exclude(
                status=RoundStatus.COMPLETED
            ),
            Battle.objects.filter(story_beat__in=beats, outcome=BattleOutcome.UNRESOLVED),
            Scene.objects.filter(running_beat__in=beats, is_active=True),
        )
        played = any(running.exists() for running in in_play)
    if played:
        msg = "This was already played, so it stays in the story."
        raise serializers.ValidationError(msg)


def _check_stake_beat_ownership(
    user: Any, is_staff: bool, beat: Any, old_beat: Any, is_repoint: bool
) -> None:
    """Reject the write unless staff or the requesting user runs the beat's story.

    #1770 PR1 review: DRF never calls has_object_permission on create, so
    IsStakeBeatStoryOwnerOrStaff alone lets any authenticated user POST a Stake
    onto anyone's beat. On re-point, the requesting user must run both the old and
    new beat's story.
    """
    if is_staff:
        return
    named = [beat, old_beat] if is_repoint else [beat]
    if not _runs_every_story(user, [row and row.episode for row in named]):
        msg = "You do not have permission to author a stake on this beat."
        raise serializers.ValidationError(msg)


class StakeOutcomeSerializer(serializers.ModelSerializer):
    """Read-only serializer for StakeOutcome — the per-stake resolution audit
    row (#1770 PR2). Written only by the resolution services (machine grading
    or the constrained-pick endpoint), never via direct CRUD.
    """

    class Meta:
        model = StakeOutcome
        fields = [
            "id",
            "stake",
            "activation",
            "resolution",
            "column",
            "method",
            "resolved_by",
            "gm_notes",
            "created_at",
        ]
        read_only_fields = fields


class ResolveForeclosureInputSerializer(serializers.Serializer):
    """Input for POST /api/stories/{id}/resolve-foreclosure/.

    Context required:
        story (Story): the story whose foreclosed thread is being wrapped up.

    Validates (Layer 2): owner matches the story, the target discriminator is
    correct for the owner, and the resolved progress record is FORECLOSED and
    not already resolved. Surfaces violations as 400. ``resolved_by`` is
    stamped from the requesting user's GMProfile in the view — never accepted
    from client input.
    """

    owner = serializers.ChoiceField(choices=StoryOwner.choices)
    character_sheet = serializers.PrimaryKeyRelatedField(
        queryset=CharacterSheet.objects.all(), required=False, allow_null=True
    )
    gm_table = serializers.PrimaryKeyRelatedField(
        queryset=GMTable.objects.all(), required=False, allow_null=True
    )

    def validate(self, attrs: Any) -> Any:  # type: ignore[override]
        story: Story = self.context["story"]
        owner = attrs["owner"]
        if owner != story.owner:
            msg = f"Owner {owner!r} does not match this story's owner {story.owner!r}."
            raise serializers.ValidationError({"owner": msg})
        progress = self._resolve_progress(story, owner, attrs)
        if progress is None:
            msg = "No progress record found for this story and owner."
            raise serializers.ValidationError({"non_field_errors": msg})
        if progress.status != ProgressStatus.FORECLOSED:
            msg = "This thread is not foreclosed."
            raise serializers.ValidationError({"non_field_errors": msg})
        attrs["progress"] = progress
        return attrs

    def _resolve_progress(self, story: Story, owner: str, attrs: Any) -> AnyStoryProgress | None:
        if owner == StoryOwner.CHARACTER:
            if attrs.get("character_sheet") is None:
                msg = "character_sheet is required for CHARACTER owner."
                raise serializers.ValidationError({"character_sheet": msg})
            return story.progress_records.filter(character_sheet=attrs["character_sheet"]).first()
        if owner == StoryOwner.GROUP:
            if attrs.get("gm_table") is None:
                msg = "gm_table is required for GROUP owner."
                raise serializers.ValidationError({"gm_table": msg})
            return story.group_progress_records.filter(gm_table=attrs["gm_table"]).first()
        return story.global_progress if hasattr(story, "global_progress") else None


class StakeSerializer(serializers.ModelSerializer):
    """Full serializer for Stake (#1770 pillar 1).

    Template-set path denormalizes subject_kind/severity from the template
    (so a later template retune never rewrites live contracts) and validates
    the beat's declared risk falls within the template's [min_risk, max_risk]
    band (by risk_index). The template-null (CUSTOM) path is gated to staff or
    a non-staff GM whose GMLevelCap.allow_custom_stakes is set (see
    `_gm_allows_custom_stakes`), mirroring BeatSerializer.validate's risk gate
    in style. Any write (create or update) is rejected while the beat carries
    an open StakeContractActivation — the lock (#1770 pillar 8).
    ``outcomes`` (PR2) exposes the read-only resolution audit rows.
    """

    beat = SeenBeatField()
    outcomes = StakeOutcomeSerializer(many=True, read_only=True)
    # What a new stake's win and loss lead to (#6146): each becomes its default branch.
    win_summary = serializers.CharField(write_only=True, required=False, allow_blank=True)
    loss_summary = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = Stake
        fields = [
            "id",
            "beat",
            "template",
            "subject_kind",
            "severity",
            "scope",
            "subject_sheet",
            "subject_item",
            "subject_society",
            "subject_organization",
            "subject_asset",
            "subject_label",
            "player_summary",
            "win_summary",
            "loss_summary",
            "outcomes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {
            "subject_kind": {"required": False},
            "severity": {"required": False},
            "scope": {"required": False},
        }

    def validate(self, attrs: Any) -> Any:
        """Ownership gate, two-sided lock check, template defaulting/banding, custom-stake gate."""
        existing: dict[str, Any] = {}
        if self.instance is not None:
            for field_name in ("beat", "template", "subject_kind", "severity"):
                existing[field_name] = getattr(self.instance, field_name)
        merged = {**existing, **attrs}

        beat = merged.get("beat")
        old_beat = self.instance.beat if self.instance is not None else None
        is_repoint = old_beat is not None and beat is not None and old_beat.pk != beat.pk

        request = self.context.get("request")
        user = request.user if request is not None else None
        # user.is_staff is safe on AccountDB and AnonymousUser; bool() guards None.
        is_staff = bool(user is not None and user.is_staff)

        # Ownership before lock (#1770 review): a non-owner probing a foreign
        # beat must get the permission error, never learn the lock state.
        _check_stake_beat_ownership(user, is_staff, beat, old_beat, is_repoint)

        _check_stake_beat_lock(beat, old_beat, is_repoint)

        template = merged.get("template")

        if template is not None:
            self._apply_template_defaults(template, beat, attrs)
        else:
            self._validate_custom_stake(is_staff, user, merged)

        self._check_boundaries(beat, attrs)

        self._check_custody(beat, attrs, user)

        self._check_scope(beat, attrs, user, is_staff)

        return attrs

    def create(self, validated_data: dict[str, Any]) -> Stake:
        """Create the stake, with a default branch for each outcome that was written."""
        written = {
            StakeResolutionColumn.WIN: validated_data.pop("win_summary", ""),
            StakeResolutionColumn.LOSS: validated_data.pop("loss_summary", ""),
        }
        with transaction.atomic():
            stake = super().create(validated_data)
            for column, text in written.items():
                if text:
                    StakeResolution.objects.create(
                        stake=stake, column=column, narrative_summary=text
                    )
        return stake

    def update(self, instance: Stake, validated_data: dict[str, Any]) -> Stake:
        """The outcomes of a stake that exists are edited on its branches, not here."""
        validated_data.pop("win_summary", None)
        validated_data.pop("loss_summary", None)
        return super().update(instance, validated_data)

    def _check_scope(self, beat: Any, attrs: Any, user: Any, is_staff: bool) -> None:
        """A stake's scope: Personal for jeopardy, never wider than the story or the GM (#4599).

        Left unset, a stake takes Local, or the widest step its story and its GM allow when
        that is narrower. A personal-jeopardy stake is always Personal: only the characters'
        own lives are at stake.
        """
        from world.gm.services import gm_max_impact_tier  # noqa: PLC0415
        from world.societies.constants import (  # noqa: PLC0415
            IMPACT_TIER_ORDER,
            ImpactTier,
            impact_tier_rank,
        )
        from world.stories.services.stakes import scope_problem  # noqa: PLC0415

        subject_kind = attrs.get("subject_kind") or (
            self.instance.subject_kind if self.instance is not None else None
        )
        if subject_kind == StakeSubjectKind.PERSONAL_JEOPARDY:
            attrs["scope"] = ImpactTier.PERSONAL.value
            return
        if beat is None:
            return
        story_scope = beat.episode.chapter.story.widest_stake_scope
        cap = None if is_staff else gm_max_impact_tier(user)
        scope = attrs.get("scope")
        if scope is None:
            if self.instance is not None:
                return
            limits = [ImpactTier.LOCAL.value, story_scope, *([cap] if cap else [])]
            attrs["scope"] = IMPACT_TIER_ORDER[min(impact_tier_rank(t) for t in limits)]
            return
        problem = scope_problem(scope, story_scope=story_scope, cap=cap)
        if problem:
            raise serializers.ValidationError({"scope": problem})

    def _apply_template_defaults(self, template: Any, beat: Any, attrs: Any) -> None:
        """Band the template against the beat's risk and default subject fields."""
        from world.stories.services.stakes import risk_index  # noqa: PLC0415

        if beat is not None:
            beat_idx = risk_index(beat.risk)
            band_lo = risk_index(template.min_risk)
            band_hi = risk_index(template.max_risk)
            if not band_lo <= beat_idx <= band_hi:
                raise serializers.ValidationError(
                    {
                        "template": (
                            f"Template {template.name!r} is banded for risk "
                            f"{template.min_risk}-{template.max_risk}; "
                            f"this beat is declared at {beat.risk}."
                        )
                    }
                )
        attrs.setdefault("subject_kind", template.subject_kind)
        attrs.setdefault("severity", template.severity)

    def _validate_custom_stake(self, is_staff: bool, user: Any, merged: dict[str, Any]) -> None:
        """Gate custom stakes (template=null) to staff or a permitting GMLevelCap (#2000)."""
        if not is_staff and not _gm_allows_custom_stakes(user):
            raise serializers.ValidationError(
                {
                    "template": (
                        "Your GM level does not permit writing a stake from scratch. "
                        "Pick one of the stake templates."
                    )
                }
            )
        if merged.get("subject_kind") is None:
            raise serializers.ValidationError(
                {"subject_kind": "subject_kind is required when template is null."}
            )
        if merged.get("severity") is None:
            raise serializers.ValidationError(
                {"severity": "severity is required when template is null."}
            )

    def _candidate_stake(self, beat: Any, attrs: Any) -> Stake:
        """An unsaved Stake carrying this write's effective field values.

        For updates, fields absent from ``attrs`` fall back to the instance,
        so the screen sees the row as it would exist after the write.
        """
        field_names = (
            "template",
            "subject_kind",
            "severity",
            "subject_sheet",
            "subject_item",
            "subject_society",
            "subject_organization",
            "subject_asset",
            "subject_label",
            "player_summary",
        )
        values = {}
        for name in field_names:
            if name in attrs:
                values[name] = attrs[name]
            elif self.instance is not None:
                values[name] = getattr(self.instance, name)
        return Stake(beat=beat, **values)

    def _check_boundaries(self, beat: Any, attrs: Any) -> None:
        """Authoring-time boundary screen (#1770 pillar 10).

        Screens the beat's existing stakes PLUS the candidate write (an
        unsaved Stake built from the effective attrs), so the screen sees the
        contract as it would exist after this write. Participants are unknown
        at authoring, so the sheet list is empty — this becomes a real screen
        when the boundary registry (#1771) ships; today's stub never blocks.
        A pending sign-off requirement blocks like a denial (#1771 forward
        compatibility). The failure message is deliberately generic: a
        player's boundary is never surfaced (ADR-0033).
        """
        from world.stories.services.boundaries import check_stake_boundaries  # noqa: PLC0415

        existing = []
        if beat is not None:
            existing_qs = beat.stakes.all()
            if self.instance is not None:
                existing_qs = existing_qs.exclude(pk=self.instance.pk)
            existing = list(existing_qs)
        report = check_stake_boundaries([*existing, self._candidate_stake(beat, attrs)], [])
        if not report.cleared:
            msg = "These stakes could not be authored against a player boundary."
            raise serializers.ValidationError(msg)

    def _candidate_subject_identity(self, attrs: Any) -> Any:
        """This write's effective wagered-subject identity (#2001 Task 4).

        Merges attrs with the instance exactly like ``_candidate_stake``
        (partial update falls back to the current row's values), but returns
        the typed-FK-or-label identity tuple directly — ``check_subject_custody``
        only needs the identity, not a full (unsaved, un-pk'd) ``Stake`` row.
        """
        from world.stories.services.boundaries import _subject_identity  # noqa: PLC0415

        def merged(field_name: str, default: Any = None) -> Any:
            if field_name in attrs:
                return attrs[field_name]
            if self.instance is not None:
                return getattr(self.instance, field_name)
            return default

        subject_sheet = merged("subject_sheet")
        subject_item = merged("subject_item")
        subject_society = merged("subject_society")
        subject_organization = merged("subject_organization")
        return _subject_identity(
            merged("subject_kind", default=""),
            subject_sheet.pk if subject_sheet is not None else None,
            subject_item.pk if subject_item is not None else None,
            subject_society.pk if subject_society is not None else None,
            subject_organization.pk if subject_organization is not None else None,
            merged("subject_label", default=""),
        )

    def _check_custody(self, beat: Any, attrs: Any, user: Any) -> None:
        """Authoring-time custody gate (#2001 Task 4).

        Resolutions don't exist yet at authoring time, so this always checks
        at APPEAR scope (the weakest guarantee — merely wagering the subject
        into a contract). A writer payload later raising the reach to
        HARM/REMOVE is re-checked at that scope by
        ``StakeResolutionSerializer.validate``. Staff bypass and the
        acting-story/participant/clearance rules all live inside
        ``check_subject_custody`` itself — this is a single call, not a
        duplicate gate. Never leak the protecting story's identity in the
        error (``_custody_blocked_message``, ADR-0033-style disclosure).
        """
        if beat is None:
            return
        from world.stories.services.custody import check_subject_custody  # noqa: PLC0415

        verdict = check_subject_custody(
            subject_identity=self._candidate_subject_identity(attrs),
            actor_account=user,
            scope=CustodyScope.APPEAR,
            acting_story=beat.episode.chapter.story,
        )
        if not verdict.allowed:
            raise serializers.ValidationError(_custody_blocked_message(verdict))


class StakeRewardLineSerializer(serializers.ModelSerializer):
    """Full serializer for StakeRewardLine (#1770 PR3 — the contract's win side).

    Mirrors StakeResolutionSerializer's gates one hop deeper: the ownership
    walk via resolution.stake.beat (create-path enforcement), the two-sided
    open-activation lock, the completed-beat refusal, the WIN-column-only
    rule, and the per-sink FK shape rule generalised over
    ``StakeRewardLine.SINK_FIELDS`` (exactly the sink's field is required;
    every other sink field must stay null, mirroring the model's ``clean()``).
    Two sinks carry extra authoring gates (#3566): ITEM pins ``amount`` to
    the template's value (never author-supplied) and is refused for a
    non-staff GM whose ``GMLevelCap.allow_item_rewards`` is unset; CLUE is
    refused for a non-resolvable target kind or a target kind the author's
    clue-authoring policy (``clue_target_kind_allowed``) does not permit.
    Banding against the tier's reward floor/ceiling is deliberately NOT
    rejected here — out-of-band rewards make the contract UNREADY instead
    (pillar 7 auto-downgrade); the payout re-checks the band at pay time.
    """

    resolution = SeenStakeResolutionField(queryset=StakeResolution.objects.all())
    amount = serializers.IntegerField(required=False, min_value=1)
    item_template_name = serializers.SerializerMethodField()
    clue_name = serializers.SerializerMethodField()
    codex_entry_name = serializers.SerializerMethodField()

    class Meta:
        model = StakeRewardLine
        fields = [
            "id",
            "resolution",
            "sink",
            "amount",
            "resonance",
            "item_template",
            "clue",
            "codex_entry",
            "item_template_name",
            "clue_name",
            "codex_entry_name",
        ]
        read_only_fields = ["id", "item_template_name", "clue_name", "codex_entry_name"]

    def get_item_template_name(self, obj: StakeRewardLine) -> str:
        return obj.item_template.name if obj.item_template_id else ""

    def get_clue_name(self, obj: StakeRewardLine) -> str:
        return obj.clue.name if obj.clue_id else ""

    def get_codex_entry_name(self, obj: StakeRewardLine) -> str:
        return obj.codex_entry.name if obj.codex_entry_id else ""

    def validate(self, attrs: Any) -> Any:
        """Ownership gate + two-sided lock check via the (possibly re-pointed) resolution."""
        old_resolution = self.instance.resolution if self.instance is not None else None
        resolution = attrs.get("resolution") or old_resolution
        is_repoint = (
            old_resolution is not None
            and resolution is not None
            and old_resolution.pk != resolution.pk
        )

        request = self.context.get("request")
        user = request.user if request is not None else None
        # user.is_staff is safe on AccountDB and AnonymousUser; bool() guards None.
        is_staff = bool(user is not None and user.is_staff)

        self._check_reward_line_ownership(user, is_staff, resolution, old_resolution, is_repoint)

        self._check_resolution_lock(resolution, old_resolution, is_repoint)

        # WIN-column only (#1770 PR3 review): a "consolation" line on a
        # LOSS/WITHDRAWAL branch would be silently inert — refuse it.
        if resolution is not None and resolution.column != StakeResolutionColumn.WIN:
            raise serializers.ValidationError(
                {"resolution": "Reward lines only attach to WIN-column resolutions."}
            )

        sink = attrs.get("sink")
        if sink is None and self.instance is not None:
            sink = self.instance.sink

        # ITEM pins amount to the template's value BEFORE the generalised shape
        # check below (which mirrors the model's clean()) so that check sees the
        # pinned amount rather than a client-supplied or missing one (#3566).
        if sink == StakeRewardSink.ITEM:
            self._validate_item_reward(attrs, user, is_staff)
        elif sink == StakeRewardSink.CLUE:
            self._validate_clue_reward(attrs, user)

        self._validate_amount_required(attrs, sink)
        self._validate_sink_shape(attrs)

        return attrs

    def _validate_item_reward(self, attrs: Any, user: Any, is_staff: bool) -> None:
        """ITEM sink: cap-gate the author, then pin amount to the template's value.

        An ItemTemplate's ``value`` IS the reward's money-equivalent scalar
        (#3566): the author never sets amount directly, and a differing
        client-supplied amount is rejected rather than silently overridden.
        """
        template = attrs.get("item_template")
        if template is None and self.instance is not None:
            template = self.instance.item_template
        if template is None:
            return  # _validate_sink_shape below raises "Required when sink is item."
        if template.value < 1:
            raise serializers.ValidationError(
                {"item_template": "Item template must have a positive value to be a reward."}
            )
        if not is_staff and not _gm_allows_item_rewards(user):
            raise serializers.ValidationError(
                {"item_template": "Your GM level may not author item rewards."}
            )
        supplied_amount = attrs.get("amount")
        if supplied_amount is not None and supplied_amount != template.value:
            raise serializers.ValidationError(
                {"amount": "Amount must equal the item template's value; leave it unset."}
            )
        attrs["amount"] = template.value

    def _validate_clue_reward(self, attrs: Any, user: Any) -> None:
        """CLUE sink: only a resolvable target kind, gated by the clue-authoring policy.

        ``clue_target_kind_allowed`` already returns True for staff, so no
        separate staff bypass is needed here (#3566).
        """
        from world.clues.services import (  # noqa: PLC0415
            RESOLVABLE_CLUE_TARGET_KINDS,
            clue_target_kind_allowed,
        )

        clue = attrs.get("clue")
        if clue is None and self.instance is not None:
            clue = self.instance.clue
        if clue is None:
            return  # _validate_sink_shape below raises "Required when sink is clue."
        if clue.target_kind not in RESOLVABLE_CLUE_TARGET_KINDS:
            raise serializers.ValidationError(
                {
                    "clue": (
                        "Reward clues must point at a codex entry, rescue, secret or persona link."
                    )
                }
            )
        if not clue_target_kind_allowed(user, clue.target_kind):
            raise serializers.ValidationError(
                {"clue": "Your GM level may not aim a clue at this target."}
            )

    def _validate_amount_required(self, attrs: Any, sink: Any) -> None:
        """``amount`` is required on create for every sink but ITEM (pinned above)."""
        if sink == StakeRewardSink.ITEM:
            return
        has_amount = attrs.get("amount") is not None or self.instance is not None
        if not has_amount:
            raise serializers.ValidationError({"amount": "Required for this sink."})

    def _check_reward_line_ownership(
        self, user: Any, is_staff: bool, resolution: Any, old_resolution: Any, is_repoint: bool
    ) -> None:
        """Reject the write unless staff or the requesting user runs the resolution's beat story.

        #1770 PR3 review: DRF never calls has_object_permission on create, so
        IsStakeRewardLineBeatStoryOwnerOrStaff alone would let any authenticated
        user POST a reward line onto anyone's resolution. Ownership before lock
        — a non-owner probing a foreign resolution must get the permission
        error, never learn the lock state.
        """
        if is_staff:
            return
        named = [resolution, old_resolution] if is_repoint else [resolution]
        if not _runs_every_story(user, [row and row.stake.beat.episode for row in named]):
            msg = "You do not have permission to author a reward line on this resolution."
            raise serializers.ValidationError(msg)

    def _check_resolution_lock(
        self, resolution: Any, old_resolution: Any, is_repoint: bool
    ) -> None:
        """Reject the write if any involved resolution's beat is locked or completed.

        #1770 PR3 review: re-pointing to/from a resolution whose beat is locked
        is rejected either way. Once the completion tail closes the activation,
        the open-activation lock no longer bites - every stake already resolved
        synchronously inside that same atomic tail (there is no pending-decision
        window) - without the completed-beat check reward lines could be
        re-authored after the contract ran and pay out on the stale activation's
        readiness verdict.
        """
        resolutions_to_check = [resolution] if not is_repoint else [resolution, old_resolution]
        for candidate in resolutions_to_check:
            if candidate is not None:
                refuse_closed_contract(candidate.stake.beat)

    def _validate_sink_shape(self, attrs: Any) -> None:
        """Exactly the sink's FK is required; every other sink's FK stays null.

        Generalised over ``StakeRewardLine.SINK_FIELDS`` (#3566), mirroring the
        model's ``clean()``, one field per sink (resonance/item_template/
        clue/codex_entry).
        """

        def merged(field_name: str, default: Any) -> Any:
            if field_name in attrs:
                return attrs[field_name]
            if self.instance is not None:
                return getattr(self.instance, field_name)
            return default

        sink = merged("sink", default="")
        for candidate_sink, field_name in StakeRewardLine.SINK_FIELDS.items():
            value = merged(field_name, default=None)
            if sink == candidate_sink and value is None:
                raise serializers.ValidationError(
                    {field_name: f"Required when sink is {candidate_sink}."}
                )
            if sink != candidate_sink and value is not None:
                raise serializers.ValidationError(
                    {field_name: f"Only allowed when sink is {candidate_sink}."}
                )


class StakeResolutionSerializer(serializers.ModelSerializer):
    """Full serializer for StakeResolution (#1770 pillar 1).

    PR2 adds the writer-payload fields and the pillar-12 no-fiat guard:
    sets_subject_lifecycle is only legal for NPC_FATE stakes whose subject
    sheet is not player-held; item forfeiture and affection deltas must match
    the stake's subject kind. No column-ordering/escalation validation (the
    fuse walk measures reachability, not monotonicity).
    ``reward_lines`` (PR3) exposes the branch's authored win-reward payouts
    read-only; they are written via the stake-reward-lines endpoint.
    """

    stake = SeenStakeField(queryset=Stake.objects.all())
    reward_lines = StakeRewardLineSerializer(many=True, read_only=True)

    class Meta:
        model = StakeResolution
        fields = [
            "id",
            "stake",
            "column",
            "outcome_key",
            "consequence_pool",
            "escalates_to_risk",
            "narrative_summary",
            "forfeits_subject_item",
            "subject_standing_delta",
            "npc_regard_delta",
            "sets_subject_lifecycle",
            "machine_match_lifecycle_state",
            "transitions_subject_asset",
            "reward_lines",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs: Any) -> Any:
        """Ownership gate + two-sided lock check via the (possibly re-pointed) stake."""
        old_stake = self.instance.stake if self.instance is not None else None
        stake = attrs.get("stake") or old_stake
        is_repoint = old_stake is not None and stake is not None and old_stake.pk != stake.pk

        request = self.context.get("request")
        user = request.user if request is not None else None
        # user.is_staff is safe on AccountDB and AnonymousUser; bool() guards None.
        is_staff = bool(user is not None and user.is_staff)

        self._enforce_ownership_gate(stake, old_stake, is_repoint, user, is_staff)
        self._enforce_lock_state(stake, old_stake, is_repoint)

        self._validate_writer_payloads(attrs, stake)

        self._check_writer_custody(attrs, stake, user)

        return attrs

    def _enforce_ownership_gate(
        self, stake: Any, old_stake: Any, is_repoint: bool, user: Any, is_staff: bool
    ) -> None:
        """Ownership gate (#1770 PR1 review).

        DRF never calls has_object_permission on create, so
        IsStakeResolutionBeatStoryOwnerOrStaff alone lets any authenticated user
        POST a StakeResolution onto anyone's stake. Enforce the same ownership
        walk here. On re-point, both the old and new stake's beat's story must be
        owned. Ownership before lock (#1770 review): a non-owner probing a
        foreign stake must get the permission error, never learn the lock state.
        """
        if is_staff:
            return
        named = [stake, old_stake] if is_repoint else [stake]
        if not _runs_every_story(user, [row and row.beat.episode for row in named]):
            msg = "You do not have permission to author a resolution on this stake."
            raise serializers.ValidationError(msg)

    def _enforce_lock_state(self, stake: Any, old_stake: Any, is_repoint: bool) -> None:
        """Lock check (#1770 PR1 review) + completed-beat check (#1770 PR3 review).

        Re-pointing to/from a stake whose beat is locked is rejected either way,
        so check both sides when re-pointing. The open-activation lock alone
        leaves a hole - every stake resolves synchronously inside the same
        atomic completion tail that closes the activation (there is no
        pending-decision window), but without this check reward lines could
        still be re-authored right after that tail runs, reopening editing on
        a contract that already ran. Contract editing ends when the beat
        completes (pillar 8's spirit).
        """
        stakes_to_check = [stake] if not is_repoint else [stake, old_stake]
        for candidate in stakes_to_check:
            if candidate is not None:
                refuse_closed_contract(candidate.beat)

    def _validate_writer_payloads(self, attrs: Any, stake: Any) -> None:
        """Pillar-12 no-fiat guard on the writer payloads (#1770 PR2).

        Merges attrs with the instance (partial update) and rejects payload
        combinations that don't fit the stake's subject kind — most
        importantly, any lifecycle write outside a non-player-held NPC_FATE
        subject (removal is mechanically mediated, never branch fiat).
        """
        from world.stories.services.stake_resolution import (  # noqa: PLC0415
            stake_resolution_payload_problems,
        )

        def merged(field_name: str, default: Any) -> Any:
            if field_name in attrs:
                return attrs[field_name]
            if self.instance is not None:
                return getattr(self.instance, field_name)
            return default

        if stake is None:
            return
        problems = stake_resolution_payload_problems(
            stake=stake,
            forfeits_subject_item=merged("forfeits_subject_item", default=False),
            subject_standing_delta=merged("subject_standing_delta", default=0),
            sets_subject_lifecycle=merged("sets_subject_lifecycle", default=""),
            machine_match_lifecycle_state=merged("machine_match_lifecycle_state", default=""),
            npc_regard_delta=merged("npc_regard_delta", default=0),
            transitions_subject_asset=merged("transitions_subject_asset", default=""),
        )
        if problems:
            raise serializers.ValidationError({p.field: p.message for p in problems})

    def _writer_payload_scope(self, attrs: Any) -> str:
        """The custody scope THIS write's writer-payload combination reaches for.

        Mirrors ``custody._stake_intended_scope``'s ladder, but over just this
        write's merged payload rather than the stake's full authored
        resolution set — a re-check scoped to the one branch actually being
        authored/edited (#2001 Task 4).
        """

        def merged(field_name: str, default: Any) -> Any:
            if field_name in attrs:
                return attrs[field_name]
            if self.instance is not None:
                return getattr(self.instance, field_name)
            return default

        sets_subject_lifecycle = merged("sets_subject_lifecycle", default="")
        forfeits_subject_item = merged("forfeits_subject_item", default=False)
        subject_standing_delta = merged("subject_standing_delta", default=0)
        column = merged("column", default="")
        consequence_pool = merged("consequence_pool", default=None)

        if sets_subject_lifecycle or forfeits_subject_item:
            return CustodyScope.REMOVE
        if subject_standing_delta != 0 or (
            column == StakeResolutionColumn.LOSS and consequence_pool is not None
        ):
            return CustodyScope.HARM
        return CustodyScope.APPEAR

    def _check_writer_custody(self, attrs: Any, stake: Any, user: Any) -> None:
        """Re-check custody when this write raises the stake's reach (#2001 Task 4).

        A writer payload merely reaching APPEAR was already covered at
        stake-authoring time (``StakeSerializer._check_custody``) — this only
        re-checks when the payload raises the reach to HARM/REMOVE. Never
        leak the protecting story's identity in the error
        (``_custody_blocked_message``, ADR-0033-style disclosure).
        """
        if stake is None:
            return
        scope = self._writer_payload_scope(attrs)
        if scope == CustodyScope.APPEAR:
            return
        from world.stories.services.custody import custody_verdict_for_stake  # noqa: PLC0415

        verdict = custody_verdict_for_stake(stake, user, intended_scope=scope)
        if not verdict.allowed:
            raise serializers.ValidationError(_custody_blocked_message(verdict))


class StakeContractActivationSerializer(serializers.ModelSerializer):
    """Read-only full serializer for StakeContractActivation (#1770 pillars 7-8)."""

    class Meta:
        model = StakeContractActivation
        fields = [
            "id",
            "beat",
            "locked_at",
            "resolved_at",
            "party_average_level",
            "declared_target_level",
            "declared_risk",
            "effective_risk",
            "is_ready",
            "readiness_notes",
        ]
        read_only_fields = fields


# Which player-visible reward *kind* label a sink surfaces on the stakes
# summary (#3566). CLUE and CODEX both read as "knowledge": the summary
# names the category a win unlocks, not which delivery mechanism carries it.
REWARD_KIND_BY_SINK = {
    StakeRewardSink.MONEY: "money",
    StakeRewardSink.RESONANCE: "resonance",
    StakeRewardSink.ITEM: "item",
    StakeRewardSink.CLUE: "knowledge",
    StakeRewardSink.CODEX: "knowledge",
}


class StakeSummarySerializer(serializers.ModelSerializer):
    """Player-visible summary of one Stake (#1770 pillar 9).

    What is wagered is visible; branch contents stay hidden — resolutions
    (consequence pools, escalations, narrative) are deliberately NOT fields
    here and must never be added. ``reward_kinds`` is the one exception in
    spirit only: it names the WIN branch's payout *categories*
    (money/resonance/item/knowledge), never an amount, template, clue or
    codex entry, so it carries none of the branch content the rule above
    forbids (#3566).
    """

    severity_label = serializers.CharField(source="get_severity_display", read_only=True)
    reward_kinds = serializers.SerializerMethodField()

    class Meta:
        model = Stake
        fields = ["id", "player_summary", "severity", "severity_label", "reward_kinds"]
        read_only_fields = fields

    def get_reward_kinds(self, stake: Stake) -> list[str]:
        """Sorted, deduped reward-kind labels across the stake's WIN branch(es)."""
        kinds = {
            REWARD_KIND_BY_SINK[line.sink]
            for resolution in stake.prefetched_resolutions
            if resolution.column == StakeResolutionColumn.WIN
            for line in resolution.prefetched_reward_lines
        }
        return sorted(kinds)


class ClimaxReportSerializer(serializers.Serializer):
    """What a fight decides in its story, and for its GM what keeps it an ordinary one."""

    scope = serializers.ChoiceField(choices=ClimaxScope.choices, read_only=True, allow_null=True)
    missing = serializers.ListField(child=serializers.CharField(), read_only=True)


class BeatReadinessSerializer(serializers.Serializer):
    """GM readiness dashboard payload for a beat (#3562).

    Read-only wire shape; build the payload via
    ``world.stories.services.stakes.beat_readiness_payload``. Unlike
    ``StakesSummarySerializer`` below, ``problems`` is GM planning detail
    (readiness reasons) rather than a player-safe summary, so the readiness
    endpoint gates on ``CanAssignMissionToBeat`` (Lead GM or staff), not the
    broader stakes-summary audience.
    """

    is_staked = serializers.BooleanField(read_only=True)
    is_ready = serializers.BooleanField(read_only=True)
    problems = serializers.ListField(child=serializers.CharField(), read_only=True)
    advisories = serializers.ListField(child=serializers.CharField(), read_only=True)
    # Null for a beat that is no fight, or that already has its outcome.
    climax = ClimaxReportSerializer(read_only=True, allow_null=True)
    declared_risk = serializers.CharField(read_only=True)
    effective_risk = serializers.CharField(read_only=True)
    locked = serializers.BooleanField(read_only=True)
    locked_at = serializers.DateTimeField(read_only=True, allow_null=True)


class StakesSummarySerializer(serializers.Serializer):
    """Beat-level stakes summary shown at every opt-in surface (#1770 pillar 9).

    Read-only wire shape; build the payload via ``stakes_summary_for_beat``.
    ``effective_risk`` is the open activation's locked value when one exists,
    else the declared risk.
    """

    declared_risk = serializers.CharField(read_only=True)
    effective_risk = serializers.CharField(read_only=True)
    is_ready = serializers.BooleanField(read_only=True)
    stakes = StakeSummarySerializer(many=True, read_only=True)


def stakes_summary_for_beat(beat: Beat) -> dict:
    """Build the player-visible stakes-summary payload for a beat.

    Shared by the BeatViewSet ``stakes-summary`` endpoint and the combat
    consent-prompt surface (``combat_stakes``) so the shape stays single-
    sourced. Leaks only player_summary/severity/reward_kinds by design
    (#1770 pillar 9). ``resolutions__reward_lines`` is prefetched onto
    ``prefetched_resolutions``/``prefetched_reward_lines`` (mirrors
    ``stakes.py::stakes_with_authored_branches``) so ``StakeSummarySerializer
    .get_reward_kinds`` never queries per stake (#3566).
    """
    from world.stories.services.stakes import (  # noqa: PLC0415
        effective_risk_for_beat,
        validate_stakes_readiness,
    )

    stakes = beat.stakes.prefetch_related(
        Prefetch(
            "resolutions",
            queryset=StakeResolution.objects.prefetch_related(
                Prefetch(
                    "reward_lines",
                    queryset=StakeRewardLine.objects.all(),
                    to_attr="prefetched_reward_lines",
                )
            ),
            to_attr="prefetched_resolutions",
        )
    )
    return StakesSummarySerializer(
        {
            "declared_risk": beat.risk,
            "effective_risk": effective_risk_for_beat(beat),
            "is_ready": validate_stakes_readiness(beat).is_ready,
            "stakes": stakes,
        }
    ).data


# ---------------------------------------------------------------------------
# #1771 task 6: sign-off grant/withdraw + GM stake-availability
#
# These live here (rather than world.boundaries.serializers) because they
# operate on stories-owned models (Beat, TreasuredSignoff) and call
# world.stories.services.boundaries — putting them in world.boundaries would
# make that app import world.stories, which ADR-0010's FK direction
# (specific->general) forbids. Task 5 made the identical call for the
# underlying service functions themselves.
# ---------------------------------------------------------------------------


class TreasuredSignoffSerializer(serializers.ModelSerializer):
    """A player's pre-scene sign-off to stake one of their treasured subjects.

    ``player_data`` is never client-writable — the viewset sets it from the
    requesting player, so a player can only sign off as themselves.
    ``treasured_subject`` must belong to one of the requesting player's own
    tenures (validated below) — a player cannot sign off on someone else's
    treasured subject.
    """

    active = serializers.BooleanField(read_only=True)
    beat = SignoffBeatField()

    class Meta:
        model = TreasuredSignoff
        fields = (
            "id",
            "beat",
            "player_data",
            "treasured_subject",
            "granted_at",
            "withdrawn_at",
            "active",
        )
        read_only_fields = ("id", "player_data", "granted_at", "withdrawn_at", "active")

    def validate_treasured_subject(self, treasured_subject: Any) -> Any:
        """Ensure the treasured subject belongs to the requesting player's own tenure."""
        request = self.context.get("request")
        if request is not None and hasattr(request.user, "player_data"):
            player_data = request.user.player_data
            if treasured_subject.owner.player_data_id != player_data.pk:
                msg = "You may only sign off on your own treasured subjects."
                raise serializers.ValidationError(msg)
        return treasured_subject


class StakeAvailabilitySerializer(serializers.Serializer):
    """GM-facing counts-only wire shape for ``world.stories.types.StakeAvailability``.

    Deliberately exactly three integer fields — ``available``/``blocked``/
    ``needs_signoff`` — and NOTHING else. ``blocked_reason_private`` must
    NEVER be added here (ADR-0033): a GM sees "3 available, 1 blocked, 2 need
    sign-off", never which stake or why.
    """

    available = serializers.IntegerField(read_only=True)
    blocked = serializers.IntegerField(read_only=True)
    needs_signoff = serializers.IntegerField(read_only=True)


class PendingTreasuredSignoffsSerializer(serializers.Serializer):
    """Player-safe wire shape for one world.stories.types.PendingTreasuredSignoffs entry (#1853).

    Exposes only the requesting player's own beat_id + treasured_subject_ids —
    the view-level query already guarantees no other player's data can appear
    here (ADR-0033); this serializer adds no fields beyond that.
    """

    beat_id = serializers.IntegerField(read_only=True)
    treasured_subject_ids = serializers.ListField(child=serializers.IntegerField(), read_only=True)


# ---------------------------------------------------------------------------
# Custody protection + clearance lifecycle (#2001 Task 6)
# ---------------------------------------------------------------------------


class StoryProtectedSubjectSerializer(serializers.ModelSerializer):
    """Full serializer for StoryProtectedSubject (#2001 Task 6).

    Enforces the model's exactly-one-subject invariant here (DRF serializers
    never call ``Model.clean()``) and the story-ownership gate on create/update
    — ``IsProtectedSubjectStoryOwnerOrStaff.has_object_permission`` alone
    cannot cover create, since DRF never calls object-level permissions for a
    row that does not exist yet.
    """

    beat = SeenBeatField(required=False, allow_null=True)

    class Meta:
        model = StoryProtectedSubject
        fields = [
            "id",
            "story",
            "subject_kind",
            "subject_sheet",
            "subject_item",
            "subject_society",
            "subject_organization",
            "subject_label",
            "beat",
            "is_active",
            "notes",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def validate(self, attrs: Any) -> Any:
        """Story-ownership gate, beat/story consistency, exactly-one-subject."""
        story = attrs.get("story", self.instance.story if self.instance is not None else None)
        if story is None:
            raise serializers.ValidationError({"story": "story is required."})

        request = self.context.get("request")
        user = request.user if request is not None else None
        is_staff = bool(user is not None and user.is_staff)
        if not is_staff and not user_owns_or_leads_story(user, story):
            raise serializers.ValidationError({"story": "You do not own or lead this story."})

        beat = attrs.get("beat", self.instance.beat if self.instance is not None else None)
        if beat is not None and beat.episode.chapter.story_id != story.pk:
            raise serializers.ValidationError(
                {"beat": "This beat does not belong to the same story."}
            )

        self._validate_exactly_one_subject(attrs)
        return attrs

    def _validate_exactly_one_subject(self, attrs: Any) -> None:
        """Mirror StoryProtectedSubject.clean()'s exactly-one-subject rule."""

        def effective(name: str) -> Any:
            if name in attrs:
                return attrs[name]
            return getattr(self.instance, name) if self.instance is not None else None

        typed_fields = ("subject_sheet", "subject_item", "subject_society", "subject_organization")
        populated = [name for name in typed_fields if effective(name) is not None]
        if effective("subject_label"):
            populated.append("subject_label")
        if len(populated) != 1:
            raise serializers.ValidationError(
                {
                    "non_field_errors": (
                        "Exactly one of subject_sheet/subject_item/subject_society/"
                        "subject_organization/subject_label must be set "
                        f"(found: {populated or 'none'})."
                    )
                }
            )


class CustodyClearanceSerializer(serializers.ModelSerializer):
    """Read/response serializer for CustodyClearance (#2001 Task 6).

    Every field is read-only here — writes go through
    ``CustodyClearanceRequestSerializer`` (create) and the per-action input
    serializers (grant/deny/escalate/resolve/revoke), all of which route
    through ``world.stories.services.custody_clearance``. No nested
    notification/message data is exposed here, so the recipient-scoped
    ``related_story`` disclosure rule that module documents does not apply
    to this serializer.
    """

    class Meta:
        model = CustodyClearance
        fields = [
            "id",
            "protected_subject",
            "requested_by",
            "requesting_story",
            "requesting_beat",
            "scope",
            "status",
            "granted_by",
            "staff_resolver",
            "message",
            "response_note",
            "revoked_at",
            "created_at",
            "resolved_at",
        ]
        read_only_fields = fields


class CustodyClearanceRequestSerializer(serializers.Serializer):
    """Input serializer for ``CustodyClearanceViewSet.create`` -> ``request_clearance``.

    Accepts EITHER of two mutually-exclusive paths to name the protected
    subject (Task 6 review Fix 4; ADR-0099 records the identity path as the
    ratified design, not just a workaround):

    - **pk path** — ``protected_subject`` directly. Deliberately uses an
      UNSCOPED-by-story queryset — a clearance request is inherently
      cross-story (the point is asking *another* story's custodian for
      permission), so scoping it to the requester's own stories would both
      defeat the feature and create a differential-error oracle. Scoping to
      ``is_active=True`` only still avoids oracling "exists but not
      requestable" vs. "does not exist": DRF's built-in PrimaryKeyRelatedField
      error is identical prose either way ("object does not exist"), so an
      inactive protection and a nonexistent pk are indistinguishable to the
      caller — no extra generic-message logic needed to enforce that.
    - **identity path** — ``subject_kind`` + exactly one of
      ``subject_sheet``/``subject_item``/``subject_society``/
      ``subject_organization``/``subject_label``, mirroring
      ``StoryProtectedSubjectSerializer``'s exactly-one-subject rule. For a
      blocked outsider GM who only ever learns the custodian's username (never
      the ``protected_subject`` pk — see ``CustodyVerdict``), this is the only
      self-serviceable path: it derives the same ``_subject_identity`` tuple
      ``world.stories.services.custody`` matches ``Stake`` rows against
      (``world.stories.services.custody_clearance.matching_active_protected_subjects``)
      and resolves to every active ``StoryProtectedSubject`` row sharing that
      identity — a subject can be independently protected by more than one
      story. No match raises the identical ``does_not_exist``-shaped error the
      pk path raises for an inactive/missing pk — same no-oracle guarantee,
      just reached from the identity side.

    On success, ``validated_data["_protections_to_request"]`` holds the
    protection rows the view should call ``request_clearance`` on, and
    ``validated_data["_already_pending_clearances"]`` holds pre-existing
    live (PENDING/ESCALATED) clearances for rows the identity path matched but
    the requester already has a live request against — skipped rather than
    re-requested (the partial-unique constraint would otherwise raise) and
    reported back as-is. The single-pk path never populates the latter list;
    a duplicate there is still a hard validation error, matching prior
    behavior exactly.
    """

    protected_subject = serializers.PrimaryKeyRelatedField(
        queryset=StoryProtectedSubject.objects.filter(is_active=True),
        required=False,
        allow_null=True,
    )
    subject_kind = serializers.ChoiceField(
        choices=StakeSubjectKind.choices, required=False, allow_null=True
    )
    subject_sheet = serializers.PrimaryKeyRelatedField(
        queryset=CharacterSheet.objects.all(), required=False, allow_null=True
    )
    subject_item = serializers.PrimaryKeyRelatedField(
        queryset=ItemInstance.objects.all(), required=False, allow_null=True
    )
    subject_society = serializers.PrimaryKeyRelatedField(
        queryset=Society.objects.all(), required=False, allow_null=True
    )
    subject_organization = serializers.PrimaryKeyRelatedField(
        queryset=Organization.objects.all(), required=False, allow_null=True
    )
    subject_label = serializers.CharField(required=False, allow_blank=True, default="")
    scope = serializers.ChoiceField(choices=CustodyScope.choices)
    requesting_story = serializers.PrimaryKeyRelatedField(
        queryset=Story.objects.all(), required=False, allow_null=True
    )
    requesting_beat = SeenBeatField(required=False, allow_null=True)
    message = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: Any) -> Any:
        """GMProfile gate, exactly-one-of-{pk path, identity path}, resolve to protections."""
        request = self.context["request"]
        try:
            gm_profile = request.user.gm_profile
        except GMProfile.DoesNotExist:
            raise serializers.ValidationError(
                {"non_field_errors": ("You must have a GM profile to request custody clearance.")}
            ) from None

        protected_subject = attrs.get("protected_subject")
        subject_kind = attrs.get("subject_kind")
        if (protected_subject is not None) == (subject_kind is not None):
            raise serializers.ValidationError(
                {
                    "non_field_errors": (
                        "Provide exactly one of protected_subject, or subject_kind plus a "
                        "subject identity (subject_sheet/subject_item/subject_society/"
                        "subject_organization/subject_label)."
                    )
                }
            )

        scope = attrs["scope"]
        if protected_subject is not None:
            protections = [protected_subject]
        else:
            self._validate_identity_group(attrs)
            protections = self._matching_protections(subject_kind, attrs)
            if not protections:
                raise serializers.ValidationError(
                    {
                        "protected_subject": [
                            ErrorDetail(
                                'Invalid pk "identity" - object does not exist.',
                                code="does_not_exist",
                            )
                        ]
                    }
                )

        already_pending_by_subject_id = {
            clearance.protected_subject_id: clearance
            for clearance in CustodyClearance.objects.filter(
                protected_subject_id__in=[protection.pk for protection in protections],
                requested_by=gm_profile,
                scope=scope,
                status__in=(CustodyClearanceStatus.PENDING, CustodyClearanceStatus.ESCALATED),
            )
        }

        if protected_subject is not None and protected_subject.pk in already_pending_by_subject_id:
            raise serializers.ValidationError(
                {
                    "non_field_errors": (
                        "You already have a live clearance request for this subject at this scope."
                    )
                }
            )

        attrs["requested_by"] = gm_profile
        attrs["_protections_to_request"] = [
            protection
            for protection in protections
            if protection.pk not in already_pending_by_subject_id
        ]
        attrs["_already_pending_clearances"] = list(already_pending_by_subject_id.values())
        return attrs

    def _validate_identity_group(self, attrs: Any) -> None:
        """Mirror ``StoryProtectedSubjectSerializer``'s exactly-one-subject rule."""
        typed_fields = ("subject_sheet", "subject_item", "subject_society", "subject_organization")
        populated = [name for name in typed_fields if attrs.get(name) is not None]
        if attrs.get("subject_label"):
            populated.append("subject_label")
        if len(populated) != 1:
            raise serializers.ValidationError(
                {
                    "non_field_errors": (
                        "Exactly one of subject_sheet/subject_item/subject_society/"
                        "subject_organization/subject_label must be set alongside "
                        f"subject_kind (found: {populated or 'none'})."
                    )
                }
            )

    def _matching_protections(self, subject_kind: str, attrs: Any) -> list[StoryProtectedSubject]:
        """Resolve the identity-path fields to the matching active protection rows."""
        from world.stories.services.boundaries import _subject_identity  # noqa: PLC0415
        from world.stories.services.custody_clearance import (  # noqa: PLC0415
            matching_active_protected_subjects,
        )

        subject_sheet = attrs.get("subject_sheet")
        subject_item = attrs.get("subject_item")
        subject_society = attrs.get("subject_society")
        subject_organization = attrs.get("subject_organization")
        identity = _subject_identity(
            subject_kind,
            subject_sheet.pk if subject_sheet is not None else None,
            subject_item.pk if subject_item is not None else None,
            subject_society.pk if subject_society is not None else None,
            subject_organization.pk if subject_organization is not None else None,
            attrs.get("subject_label", ""),
        )
        return matching_active_protected_subjects(identity)


class CustodyClearanceDecisionInputSerializer(serializers.Serializer):
    """Input for grant/deny — validates the clearance is PENDING before the service call."""

    response_note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: Any) -> Any:
        clearance = self.context["clearance"]
        if clearance.status != CustodyClearanceStatus.PENDING:
            raise serializers.ValidationError(
                {
                    "non_field_errors": (
                        f"This clearance is not PENDING (status={clearance.status!r}); "
                        "only a PENDING request can be granted or denied directly."
                    )
                }
            )
        return attrs


class CustodyClearanceEscalateInputSerializer(serializers.Serializer):
    """Input for escalate — validates DENIED-or-stale-PENDING eligibility up front."""

    def validate(self, attrs: Any) -> Any:
        from world.stories.services.custody_clearance import (  # noqa: PLC0415
            clearance_is_stale,
        )

        clearance = self.context["clearance"]
        is_denied = clearance.status == CustodyClearanceStatus.DENIED
        is_stale_pending = (
            clearance.status == CustodyClearanceStatus.PENDING and clearance_is_stale(clearance)
        )
        if not (is_denied or is_stale_pending):
            raise serializers.ValidationError(
                {
                    "non_field_errors": (
                        f"This clearance (status={clearance.status!r}) is not eligible "
                        "for escalation — it must be DENIED, or PENDING and stale."
                    )
                }
            )
        return attrs


class CustodyClearanceResolveInputSerializer(serializers.Serializer):
    """Input for staff resolve — {grant: bool, response_note} — ESCALATED-only."""

    grant = serializers.BooleanField()
    response_note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs: Any) -> Any:
        clearance = self.context["clearance"]
        if clearance.status != CustodyClearanceStatus.ESCALATED:
            raise serializers.ValidationError(
                {
                    "non_field_errors": (
                        f"This clearance is not ESCALATED (status={clearance.status!r}); "
                        "only an escalated request can be staff-resolved."
                    )
                }
            )
        return attrs


class CustodyClearanceRevokeInputSerializer(serializers.Serializer):
    """Input for revoke — validates an active GRANTED clearance up front."""

    def validate(self, attrs: Any) -> Any:
        clearance = self.context["clearance"]
        if clearance.status != CustodyClearanceStatus.GRANTED or clearance.revoked_at is not None:
            raise serializers.ValidationError(
                {
                    "non_field_errors": (
                        f"This clearance is not an active GRANTED clearance "
                        f"(status={clearance.status!r}, revoked_at={clearance.revoked_at!r}) "
                        "and cannot be revoked."
                    )
                }
            )
        return attrs


class CanonReviewSerializer(serializers.ModelSerializer):
    """Read/response serializer for CanonReview (#2003).

    Every field is read-only here — writes go through the per-action input
    serializers (clear/changes) and the ``world.stories.services.canon_review``
    service. ``reviewer`` is the staff account that decided the review.
    """

    story = serializers.PrimaryKeyRelatedField(read_only=True)
    reviewer = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = CanonReview
        fields = [
            "id",
            "story",
            "tier",
            "status",
            "reviewer",
            "notes",
            "created_at",
            "resolved_at",
        ]
        read_only_fields = fields


class CanonReviewClearInputSerializer(serializers.Serializer):
    """Input for ``CanonReviewViewSet.clear`` -> ``clear_canon_review``."""

    notes = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_notes(self, notes: str) -> str:
        return notes


class CanonReviewChangesInputSerializer(serializers.Serializer):
    """Input for ``CanonReviewViewSet.changes`` -> ``request_changes``.

    ``notes`` is required — the Lead GM must be told what to change.
    """

    notes = serializers.CharField(required=True, allow_blank=False)

    def validate_notes(self, notes: str) -> str:
        if not notes.strip():
            msg = "Notes may not be blank when requesting changes."
            raise serializers.ValidationError(msg)
        return notes


class AssignMissionInputSerializer(serializers.Serializer):
    """POST /api/beats/{id}/assign-mission/ body (#2048).

    Defaults ``template`` from the beat's ``required_mission`` when not
    explicitly provided. Validates that a template is resolvable.
    """

    character = serializers.PrimaryKeyRelatedField(
        queryset=ObjectDB.objects.all(),
        help_text="The character to assign the mission to.",
    )
    template = serializers.PrimaryKeyRelatedField(
        queryset=MissionTemplate.objects.all(),
        required=False,
        allow_null=True,
        help_text="Optional: override the beat's required_mission template.",
    )

    _ERR_NO_TEMPLATE = "No template specified and the beat has no required_mission."

    def validate(self, attrs: dict) -> dict:
        beat = self.context.get("beat")
        if beat is not None:
            template = attrs.get("template") or beat.required_mission
            if template is None:
                raise serializers.ValidationError({"template": self._ERR_NO_TEMPLATE})
            attrs["template"] = template
        return attrs


class CreateBeatScenarioInputSerializer(serializers.Serializer):
    """POST /api/beats/{id}/scenario/ body (#3565).

    Authors the MissionTemplate a beat's scenario graph runs on --
    ``create_scenario_for_beat`` does the actual create/idempotent-return
    work; this serializer only validates shape and the non-staff risk gate
    (mirrors the ``risk`` gate ``BeatSerializer.validate()`` applies to
    ``beat.risk``, using the beat's own author-risk ceiling).
    """

    name = serializers.CharField(max_length=200)
    summary = serializers.CharField()
    risk_tier = serializers.IntegerField(min_value=1, max_value=5)

    _ERR_RISK_TIER = (
        "Your GM level does not permit authoring scenarios at this risk tier. "
        "Higher tiers unlock as staff promote your GM level."
    )

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        request = self.context.get("request")
        user = request.user if request is not None else None
        if user is not None and user.is_authenticated and not user.is_staff:
            from world.missions.constants import risk_tier_to_renown_risk  # noqa: PLC0415
            from world.stories.services.stakes import risk_index  # noqa: PLC0415

            if risk_index(risk_tier_to_renown_risk(attrs["risk_tier"])) > risk_index(
                gm_max_risk(user)
            ):
                raise serializers.ValidationError({"risk_tier": self._ERR_RISK_TIER})
        return attrs
