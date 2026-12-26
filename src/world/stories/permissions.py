from collections.abc import Collection
from typing import Any, cast

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.db.models import F, Model, Q, QuerySet
from evennia.objects.models import ObjectDB
from rest_framework import permissions
from rest_framework.request import Request
from rest_framework.views import APIView

from web.api.permissions import account_may_play
from world.covenants.constants import BattleBinding
from world.covenants.models import CharacterCovenantRole
from world.gm.models import GMProfile, GMTable
from world.gm.services import played_sheet_ids, tables_seating
from world.roster.models import RosterEntry
from world.roster.services.selection import SelectionError
from world.stories.constants import AssistantClaimStatus, BeatVisibility, StoryOwner
from world.stories.models import (
    AssistantGMClaim,
    Beat,
    CustodyClearance,
    Episode,
    EpisodeScene,
    GroupStoryProgress,
    Story,
    StoryNote,
    StoryParticipation,
    StoryProtectedSubject,
    TableBulletinPost,
)
from world.stories.types import AnyStoryProgress, StoryPrivacy


class IsStoryOwnerOrStaff(permissions.BasePermission):
    """
    Permission class for Story model.
    - Read: ``stories_readable_by``
    - Write: only staff change the story's own row. Its parts, which ask the object rule
      here, are written by the people running it (``user_owns_or_leads_story``) and staff.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check if user has permission to access the view"""
        if not request.user.is_authenticated:
            return False

        # Staff can do anything
        if request.user.is_staff:
            return True

        # Authenticated users can read
        if request.method in permissions.SAFE_METHODS:
            return True

        # Only staff create or change a story's own row
        return request.user.is_staff

    def has_object_permission(self, request: Request, view: APIView, obj: Story) -> bool:
        """Check if user has permission to access specific story"""
        if not request.user.is_authenticated:
            return False

        # Staff can do anything
        if request.user.is_staff:
            return True

        # Check read permissions
        if request.method in permissions.SAFE_METHODS:
            return self._can_read_story(request.user, obj)

        # Check write permissions
        return self._can_write_story(request.user, obj)

    def _can_read_story(self, user: AbstractBaseUser | AnonymousUser, story: Story) -> bool:
        """Check if user can read this story"""
        # Public stories are readable by all authenticated users
        if story.privacy == StoryPrivacy.PUBLIC:
            return True

        return stories_readable_by(user, played_sheet_ids(user)).filter(pk=story.pk).exists()

    def _can_write_story(self, user: AbstractBaseUser | AnonymousUser, story: Story) -> bool:
        """Check if user can modify this story"""
        return user_owns_or_leads_story(user, story)


class IsChapterStoryOwnerOrStaff(permissions.BasePermission):
    """
    Permission class for Chapter model.
    Delegates to story ownership permissions.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check basic permission"""
        return request.user.is_authenticated

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check if user has permission to access specific chapter"""
        if not request.user.is_authenticated:
            return False

        # Staff can do anything
        if request.user.is_staff:
            return True

        # Delegate to story permissions
        story_permission = IsStoryOwnerOrStaff()
        return story_permission.has_object_permission(request, view, obj.story)


class IsEpisodeStoryOwnerOrStaff(permissions.BasePermission):
    """
    Permission class for Episode, and for EpisodeScene through its episode.
    Delegates to story ownership through chapter.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check basic permission"""
        return request.user.is_authenticated

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check if user has permission to access specific episode"""
        if not request.user.is_authenticated:
            return False

        # Staff can do anything
        if request.user.is_staff:
            return True

        # Delegate to story permissions
        story_permission = IsStoryOwnerOrStaff()
        episode = obj.episode if isinstance(obj, EpisodeScene) else obj
        return story_permission.has_object_permission(request, view, episode.chapter.story)


class IsParticipationOwnerOrStoryOwnerOrStaff(permissions.BasePermission):
    """
    Permission class for StoryParticipation model.
    - Participants can view their own participation
    - The people running a story can manage all participations in it
    - Staff can do anything
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check basic permission"""
        return request.user.is_authenticated

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check if user has permission to access specific participation"""
        if not request.user.is_authenticated:
            return False

        # Staff can do anything
        if request.user.is_staff:
            return True

        # The character's player can view it
        if request.method in permissions.SAFE_METHODS and account_may_play(
            request.user, obj.character_id
        ):
            return True

        return user_owns_or_leads_story(request.user, obj.story)


class IsReviewerOrStoryOwnerOrStaff(permissions.BasePermission):
    """
    Permission class for StoryFeedback model.
    - Reviewers can view/edit their own feedback
    - Reviewed players can view feedback about them
    - The people running a story can view all feedback in it
    - Staff can do anything
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check basic permission"""
        return request.user.is_authenticated

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check if user has permission to access specific feedback"""
        if not request.user.is_authenticated:
            return False

        # Staff can do anything
        if request.user.is_staff:
            return True

        # Reviewers can manage their own feedback
        if obj.reviewer == request.user:
            return True

        # Read-only permissions
        if request.method in permissions.SAFE_METHODS:
            # Reviewed players can view feedback about them
            if obj.reviewed_player == request.user:
                return True

            if user_owns_or_leads_story(request.user, obj.story):
                return True

        return False


class IsGMOrStaff(permissions.BasePermission):
    """
    Permission class for GM-only operations.
    Checks if user has an active GM character.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check if user has GM permissions"""
        if not request.user.is_authenticated:
            return False

        # Staff always have GM permissions
        if request.user.is_staff:
            return True

        # Check if user has an active GM character
        return ObjectDB.objects.filter(
            db_account=request.user,
            db_typeclass_path__contains="GMCharacter",
        ).exists()


class MayPlayRequestedCharacter(permissions.BasePermission):
    """The ``character_id`` a request body names is a character the account may play (#5591).

    The rule is ``account_may_play``, so an NPC lent to the account counts. One answer
    covers another player's character, an id that names nothing and a malformed id, so
    the reply reveals none of them. A request with no id passes: the view answers that
    with its own 400.
    """

    message = SelectionError.user_message

    def has_permission(self, request: Request, view: APIView) -> bool:
        raw_id = str(request.data.get("character_id") or "")
        if not raw_id:
            return True
        # ASCII digits only: "²" passes ``isdigit`` and ``int`` refuses it.
        if not (raw_id.isascii() and raw_id.isdigit()):
            return False
        return account_may_play(request.user, int(raw_id))


class CanParticipateInStory(permissions.BasePermission):
    """
    Permission class for checking if a user can participate in a story.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check basic permission"""
        return request.user.is_authenticated

    def has_object_permission(self, request: Request, view: APIView, obj: Story) -> bool:
        """Check if user can participate in this story"""
        if not request.user.is_authenticated:
            return False

        # Staff can participate in any story
        if request.user.is_staff:
            return True

        # Check if story allows participation
        user = cast(AbstractBaseUser, request.user)
        if not obj.can_player_apply(user):
            return False

        return True


class IsBeatStoryOwnerOrStaff(permissions.BasePermission):
    """Permission class for Beat model.

    Delegates to story ownership through episode -> chapter -> story.
    Mirrors IsEpisodeStoryOwnerOrStaff but walks the Beat -> Episode path.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check basic permission"""
        return request.user.is_authenticated

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check if user has permission to access specific beat"""
        if not request.user.is_authenticated:
            return False

        # Staff can do anything
        if request.user.is_staff:
            return True

        story = obj.episode.chapter.story

        # Read keeps the permissive IsStoryOwnerOrStaff._can_read_story rule
        # (public stories, participants, invite-only trust, etc.) — unchanged
        # from the original delegation to IsStoryOwnerOrStaff.
        # An Assistant GM also reads the one beat they were approved to run (#5764).
        if request.method in permissions.SAFE_METHODS:
            return (
                IsStoryOwnerOrStaff()._can_read_story(request.user, story)  # noqa: SLF001
                or beats_approved_for(request.user).filter(pk=obj.pk).exists()
            )

        # Write: the rule BeatSerializer.validate() also asks on a create.
        return user_owns_or_leads_story(request.user, story)


class IsStaffOrReadOnly(permissions.BasePermission):
    """Authenticated users may read; only staff may write (#1770 pillar 5).

    Used for designer-tunable catalog rows (RiskCalibration, StakeTemplate)
    that every authenticated player can read but only staff configure.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Authenticated-read, staff-write."""
        if not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.is_staff

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Same rule at the object level."""
        if not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.is_staff


class IsStakeBeatStoryOwnerOrStaff(permissions.BasePermission):
    """Permission class for Stake and StakeContractActivation models (#1770 pillar 1).

    Delegates to story ownership through obj.beat -> episode -> chapter ->
    story, same as IsBeatStoryOwnerOrStaff.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check basic permission"""
        return request.user.is_authenticated

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check if user has permission to access this stake / activation"""
        if not request.user.is_authenticated:
            return False

        if request.user.is_staff:
            return True

        beat_permission = IsBeatStoryOwnerOrStaff()
        return beat_permission.has_object_permission(request, view, obj.beat)


class CanViewBeatStakesSummary(permissions.BasePermission):
    """Access gate for ``BeatViewSet.stakes_summary`` (#1770 PR4).

    Pillar 9 is visibility *at opt-in*, not global enumeration: beats can be
    SECRET, and an open wager list leaks GM plans. Readable by staff, the
    people running the beat's story, or a requester who participates in a scene linked to
    the beat's episode via ``EpisodeScene`` — i.e. the party the contract
    could actually activate for.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Authenticated check at view level; object-level enforces scope."""
        return request.user.is_authenticated

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Staff, who runs the story, or a participant of a scene linked to the episode."""
        user = request.user
        if not user.is_authenticated:
            return False
        if user.is_staff:
            return True
        beat = cast(Beat, obj)
        if user_owns_or_leads_story(user, beat.episode.chapter.story):
            return True
        return EpisodeScene.objects.filter(
            episode=beat.episode,
            scene__participations__account=user,
        ).exists()


class IsStakeResolutionBeatStoryOwnerOrStaff(permissions.BasePermission):
    """Permission class for StakeResolution model (#1770 pillar 1).

    Delegates to story ownership through obj.stake.beat -> episode -> chapter
    -> story, same as IsBeatStoryOwnerOrStaff.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check basic permission"""
        return request.user.is_authenticated

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check if user has permission to access this stake resolution"""
        if not request.user.is_authenticated:
            return False

        if request.user.is_staff:
            return True

        beat_permission = IsBeatStoryOwnerOrStaff()
        return beat_permission.has_object_permission(request, view, obj.stake.beat)


class IsStakeRewardLineBeatStoryOwnerOrStaff(permissions.BasePermission):
    """Permission class for StakeRewardLine (#1770 PR3).

    Delegates to story ownership through obj.resolution.stake.beat -> episode
    -> chapter -> story, mirroring IsStakeResolutionBeatStoryOwnerOrStaff one
    hop deeper.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check basic permission"""
        return request.user.is_authenticated

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check if user has permission to access this reward line"""
        if not request.user.is_authenticated:
            return False

        if request.user.is_staff:
            return True

        beat_permission = IsBeatStoryOwnerOrStaff()
        return beat_permission.has_object_permission(request, view, obj.resolution.stake.beat)


class IsGroupProgressMemberOrStaff(permissions.BasePermission):
    """Members of the GMTable with active membership can read; the story's Lead GM
    (``user_leads_story``) and staff can read and write.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Authenticated check at view level; object-level enforces full scope.

        For non-safe (write) methods at the list level (e.g. create), require
        that the user is at least a Lead GM of some GMTable — object-level
        checks then confirm the specific table ownership.
        """
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        if request.method in permissions.SAFE_METHODS:
            return True
        # Writes (create/update/delete): must be a Lead GM of at least one table.
        try:
            gm_profile = request.user.gm_profile
        except GMProfile.DoesNotExist:
            return False
        return cast(Any, GMTable).objects.filter(gm=gm_profile).exists()

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check read (table member) or write (Lead GM) permissions."""
        if not request.user.is_authenticated:
            return False

        if request.user.is_staff:
            return True

        if user_leads_story(request.user, obj.story):
            return True
        # Any active member of this table (left_at is null = active membership).
        return (
            request.method in permissions.SAFE_METHODS
            and obj.gm_table.memberships.filter(
                persona__character_sheet_id__in=played_sheet_ids(request.user),
                left_at__isnull=True,
            ).exists()
        )


class IsGlobalProgressReadableOrStaff(permissions.BasePermission):
    """GLOBAL progress is readable by any authenticated user; writable only by staff."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Read for any authenticated user; write for staff only."""
        if not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.is_staff

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Delegate to view-level permission (same rules apply to objects)."""
        return self.has_permission(request, view)


class IsContributorOrLeadGMOrStaff(permissions.BasePermission):
    """Read access for the contributing character's account, the Lead GM
    of the beat's episode story, and staff. No write access (contributions
    are created via service functions, not direct API writes).
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Read only for authenticated users; no write via API."""
        if not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.is_staff

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check if user is the contributor's account, story Lead GM, or staff."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        if request.method not in permissions.SAFE_METHODS:
            return False
        # Character's account owns the contribution
        if account_may_play(request.user, obj.character_sheet_id):
            return True
        return user_owns_or_leads_story(request.user, obj.beat.episode.chapter.story)


class IsClaimantOrLeadGMOrStaff(permissions.BasePermission):
    """Read access for the claiming AGM (assistant_gm.account), the Lead GM
    of the story, and staff. No write access — state transitions go through
    action endpoints (Wave 11).
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Read only for authenticated users; no write via API."""
        if not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.is_staff

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check if user is the claimant, runs the story, or is staff."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        if request.method not in permissions.SAFE_METHODS:
            return False
        # The AGM who made the claim
        if obj.assistant_gm.account == request.user:
            return True
        return user_owns_or_leads_story(request.user, obj.beat.episode.chapter.story)


class IsSessionRequestParticipantOrStaff(permissions.BasePermission):
    """Read access for:
    - The players whose story it is (``stories_of_characters``)
    - The assigned GM (assigned_gm.account)
    - The people running the story (``user_owns_or_leads_story``)
    - Staff
    No write access — Wave 11 adds action endpoints for state transitions.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Read only for authenticated users; no write via API."""
        if not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.is_staff

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check if the story is the user's, or theirs to run, or they are assigned or staff."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        if request.method not in permissions.SAFE_METHODS:
            return False
        story = obj.story
        if user_owns_or_leads_story(request.user, story):
            return True
        # Assigned GM
        assigned_gm = obj.assigned_gm
        if assigned_gm is not None and assigned_gm.account == request.user:
            return True
        return stories_of_characters(played_sheet_ids(request.user)).filter(pk=story.pk).exists()


# ---------------------------------------------------------------------------
# Wave 11: Action endpoint permission classes
# ---------------------------------------------------------------------------


class IsLeadGMOnStoryOrStaff(permissions.BasePermission):
    """Lead GM (primary_table.gm) or staff can perform story-level GM operations.

    Resolves the story by object type: Story directly, Episode via
    episode.chapter.story, and any other ``.story``-bearing object (e.g.
    Chapter) via obj.story.
    """

    message = "Only the Lead GM of this story or staff may perform this action."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Basic authentication check."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check Lead GM or staff access, routing by object type."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True

        # Find the story from whatever object was passed.
        if isinstance(obj, Story):
            story = obj
        elif isinstance(obj, Episode):
            story = obj.chapter.story
        else:
            # Chapter (or anything else exposing .story).
            story = obj.story

        return user_leads_story(request.user, story)


class CanMarkBeat(permissions.BasePermission):
    """Who can POST /api/beats/{id}/mark/:
    - Lead GM (story's primary_table.gm) — always
    - Staff — always
    - AGM with an APPROVED AssistantGMClaim on *this specific beat*

    Object-level only: the beat PK is in the URL.
    """

    message = "Only the Lead GM, staff, or an AGM with an approved claim may mark this beat."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Basic authentication check."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check Lead GM, staff, or AGM with approved claim."""
        return user_may_mark_beat(request.user, cast(Beat, obj))


def account_may_route_beat(account: AbstractBaseUser | AnonymousUser | None, beat: Beat) -> bool:
    """True when *account* may route a new encounter/battle/mission onto *beat* (#3559).

    Staff, or the beat's story's Lead GM (walks beat -> episode -> chapter ->
    story). Shared by CanAssignMissionToBeat's object-level check and the
    CreateEncounterAction/CreateBattleAction beat_id routing gate
    (actions.definitions.gm_combat / .battles), which call it directly with
    an AccountDB rather than through a permission class.
    """
    if account is None or not account.is_authenticated:
        return False
    if account.is_staff:
        return True
    return user_leads_story(account, beat.episode.chapter.story)


class CanAssignMissionToBeat(permissions.BasePermission):
    """Who can POST /api/beats/{id}/assign-mission/: Lead GM or staff (#2048).

    Object-level only: the beat PK is in the URL. Walks beat → episode →
    chapter → story to find the Lead GM (mirrors CanMarkBeat's path, but
    without the AGM claim path — mission assignment is a Lead GM gesture).
    """

    message = "Only the Lead GM of this story or staff may assign missions."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        return account_may_route_beat(request.user, cast(Beat, obj))


class IsClaimOwnerOrStaff(permissions.BasePermission):
    """The AGM who made the claim (for cancel) or staff."""

    message = "Only the AGM who made this claim or staff may perform this action."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Basic authentication check."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check the AGM owner or staff."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        try:
            gm_profile = request.user.gm_profile
        except GMProfile.DoesNotExist:
            return False
        return obj.assistant_gm_id == gm_profile.pk


class IsLeadGMOnClaimStoryOrStaff(permissions.BasePermission):
    """Lead GM of the claim's beat's story — for approve / reject / complete."""

    message = "Only the Lead GM of the story or staff may approve, reject, or complete claims."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Basic authentication check."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check Lead GM or staff via claim -> beat -> episode -> chapter -> story."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        return user_leads_story(request.user, obj.beat.episode.chapter.story)


class IsSessionRequestGMOrStaff(permissions.BasePermission):
    """For create-event / cancel / resolve on SessionRequest: the people running the story
    now, or staff.
    """

    message = "Only the Lead GM or staff may manage this session request."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Basic authentication check."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check who runs the story, or staff."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        return user_owns_or_leads_story(request.user, obj.episode.chapter.story)


class IsLeadGMOnEpisodeStoryOrStaff(permissions.BasePermission):
    """Lead GM (primary_table.gm) of the episode's story, or staff.

    Works for any model whose ``episode`` FK walks episode -> chapter -> story.
    Used by: EpisodeProgressionRequirementViewSet.
    """

    message = "Only the Lead GM of this episode's story or staff may perform this action."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Authenticated users can read; Lead GM or staff can write."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        if request.method in permissions.SAFE_METHODS:
            return True
        # Writes: require a GMProfile (Lead GM check is at object level).
        try:
            _ = request.user.gm_profile
            return True
        except GMProfile.DoesNotExist:
            return False

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Read: anyone authenticated. Write: Lead GM of the episode's story or staff."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        if request.method in permissions.SAFE_METHODS:
            # What a reader sees is the viewset's queryset (``StoryScopedMixin``).
            return True
        # Write: Lead GM of episode -> chapter -> story via primary_table.gm.
        story = obj.episode.chapter.story
        return user_leads_story(request.user, story)


class IsLeadGMOnTransitionStoryOrStaff(permissions.BasePermission):
    """Lead GM (primary_table.gm) of the transition's source episode's story, or staff.

    Used by: TransitionViewSet and TransitionRequiredOutcomeViewSet.
    For Transition objects the story walks transition -> source_episode -> chapter -> story.
    For TransitionRequiredOutcome objects it walks tro -> transition -> source_episode ->
    chapter -> story.
    """

    message = "Only the Lead GM of this story or staff may perform this action."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Authenticated users can read; Lead GM or staff can write."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        if request.method in permissions.SAFE_METHODS:
            return True
        try:
            _ = request.user.gm_profile
            return True
        except GMProfile.DoesNotExist:
            return False

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Read: anyone authenticated. Write: Lead GM of the story or staff."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        if request.method in permissions.SAFE_METHODS:
            return True
        # Resolve the story from either a Transition or a TransitionRequiredOutcome.
        from world.stories.models import Transition as TransitionModel  # noqa: PLC0415

        if isinstance(obj, TransitionModel):
            story = obj.source_episode.chapter.story
        else:
            # TransitionRequiredOutcome: obj.transition -> source_episode -> chapter -> story
            story = obj.transition.source_episode.chapter.story
        return user_leads_story(request.user, story)


class IsGMProfile(permissions.BasePermission):
    """The requesting user must have a GMProfile (be a registered GM).

    Used for action endpoints that require GM identity (e.g. request_claim).
    """

    message = "You must have a GM profile to perform this action."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Check that the user is authenticated and has a GMProfile."""
        if not request.user or not request.user.is_authenticated:
            return False
        try:
            _ = request.user.gm_profile
            return True
        except GMProfile.DoesNotExist:
            return False


class IsAccountOfCharacterSheet(permissions.BasePermission):
    """For BeatViewSet.contribute: the requesting user owns the character sheet,
    or is staff.

    Object-level check: obj is the Beat, but the character_sheet comes from
    request.data. This permission is evaluated BEFORE the serializer runs, so
    it cannot reliably resolve the FK at has_object_permission time. Instead
    we keep it as a view-level guard that delegates ownership enforcement to
    the serializer's validate() method. Presence here ensures the action is
    clearly documented as requiring either ownership or staff access.

    In practice: ContributeBeatInputSerializer.validate() enforces the
    ownership rule. This class only ensures the user is authenticated
    (detailed ownership is checked by the serializer).
    """

    message = "You may only contribute for your own character, or be a staff member."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Authenticated users only; serializer handles ownership."""
        return bool(request.user and request.user.is_authenticated)


class IsLeadGMOfDestinationTableOrStaff(permissions.BasePermission):
    """For assign-to-table: may this story leave where it is, for a GM's own table.

    The object check is about the story (#5693): a GM takes one that has no table, or moves
    one they already lead. Staff move any story, and only staff move one with a Global owner.
    The destination table comes from the body, so
    AssignStoryToTableInputSerializer.validate_table() checks that the GM runs it.
    """

    message = "Only the GM this story is with, or staff, may move it to a table."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Authenticated users only; serializer handles table ownership."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Story) -> bool:
        """Staff, or a GM and a story that is unassigned or already theirs."""
        if request.user.is_staff:
            return True
        if obj.owner == StoryOwner.GLOBAL:
            return False
        return obj.primary_table_id is None or user_leads_story(request.user, obj)


class CanDetachStoryFromTable(permissions.BasePermission):
    """For detach-from-table: who may clear a story's primary_table.

    Allowed:
    - Staff — always.
    - Lead GM of the story's current primary_table
      (story.primary_table.gm == request.user.gm_profile).
    - The story owner (CHARACTER owner): the user plays the story's character_sheet.
    """

    message = (
        "Only the current Lead GM of this story, the story owner (for personal stories), "
        "or staff may detach this story from its table."
    )

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Basic authentication check."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Check Lead GM of current table, story character owner, or staff."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True

        story = cast(Any, obj)

        # Lead GM of the story's current primary_table.
        if user_leads_story(request.user, story):
            return True

        # CHARACTER-owned story owner: the user plays the story's character.
        if story.character_sheet_id is not None and account_may_play(
            request.user, story.character_sheet_id
        ):
            return True

        return False


# ---------------------------------------------------------------------------
# Wave 3: StoryGMOffer permission classes
# ---------------------------------------------------------------------------


class IsOfferRecipientGMOrStaff(permissions.BasePermission):
    """Accept / decline actions: only the GM the offer was directed to, or staff.

    Object-level permission; obj is a StoryGMOffer.
    """

    message = "Only the GM this offer was sent to, or staff, may accept or decline it."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Basic authentication check."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        offer = cast(Any, obj)
        try:
            gm_profile = request.user.gm_profile
        except GMProfile.DoesNotExist:
            return False
        return offer.offered_to_id == gm_profile.pk


class IsOfferOffererOrStaff(permissions.BasePermission):
    """Withdraw action: only the account that created the offer, or staff.

    Object-level permission; obj is a StoryGMOffer.
    """

    message = "Only the player who made this offer, or staff, may withdraw it."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Basic authentication check."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        offer = cast(Any, obj)
        return offer.offered_by_account_id == request.user.pk


class IsStoryGMOfferParticipantOrStaff(permissions.BasePermission):
    """Read access for StoryGMOfferViewSet list / retrieve.

    Allowed:
    - The GM who received the offer (offered_to.account == user)
    - The player who made the offer (offered_by_account == user)
    - Staff
    """

    message = "You do not have permission to view this GM offer."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Read only; no generic write access via this permission class."""
        if not request.user or not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        # Writes (create/update/delete) are not permitted — actions only.
        return request.user.is_staff

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        offer = cast(Any, obj)
        # Player who made the offer
        if offer.offered_by_account_id == request.user.pk:
            return True
        # GM who received the offer
        try:
            gm_profile = request.user.gm_profile
            return offer.offered_to_id == gm_profile.pk
        except GMProfile.DoesNotExist:
            return False


class IsCrossoverInviteParticipantOrStaff(permissions.BasePermission):
    """Read access for CrossoverInviteViewSet list / retrieve (#2002).

    Allowed:
    - The GM who sent the invite (from_gm.account == user)
    - The people running the invited story (``user_owns_or_leads_story``)
    - Staff
    """

    message = "You do not have permission to view this crossover invite."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Read + create allowed for authenticated users; other writes staff-only."""
        if not request.user or not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        # Create is allowed for any authenticated user (GM-profile check is in
        # the view's create() method). Other write methods (update/delete) are
        # staff-only — state transitions go through @action endpoints with their
        # own permission classes.
        if view.action == "create":  # noqa: STRING_LITERAL
            return True
        return request.user.is_staff

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        invite = cast(Any, obj)
        # GM who sent the invite
        if invite.from_gm.account_id == request.user.pk:
            return True
        return user_owns_or_leads_story(request.user, invite.to_story)


class IsCrossoverInviteRecipientOrStaff(permissions.BasePermission):
    """Accept / decline actions: only the people running the invited story, or staff (#2002).

    Object-level permission; obj is a CrossoverInvite.
    """

    message = (
        "Only the invited story's Lead GM, or staff, may accept or decline a crossover invite."
    )

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Basic authentication check."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        invite = cast(Any, obj)
        return user_owns_or_leads_story(request.user, invite.to_story)


class IsCrossoverInviteSenderOrStaff(permissions.BasePermission):
    """Withdraw action: only the GM who sent the invite, or staff (#2002).

    Object-level permission; obj is a CrossoverInvite.
    """

    message = "Only the GM who sent this invite, or staff, may withdraw it."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Basic authentication check."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        invite = cast(Any, obj)
        return invite.from_gm.account_id == request.user.pk


# ---------------------------------------------------------------------------
# Story log viewer role classifier
# ---------------------------------------------------------------------------

# Viewer role constants for story log visibility filtering.
VIEWER_ROLE_STAFF = "staff"
VIEWER_ROLE_LEAD_GM = "lead_gm"
VIEWER_ROLE_PLAYER = "player"
VIEWER_ROLE_NO_ACCESS = "no_access"


def classify_story_log_viewer_role(
    user: AbstractBaseUser | AnonymousUser,
    story: Story,
    progress: "AnyStoryProgress | None" = None,
) -> str:
    """Return the viewer's role for story log visibility filtering.

    Returns one of: 'staff' | 'lead_gm' | 'player' | 'no_access'.

    Priority order:
    - staff: user.is_staff
    - lead_gm: user has a GMProfile and is the Lead GM of story.primary_table
    - player: user has access to the story (participant, owner, or appropriate owner)
    - no_access: none of the above
    """
    if not user.is_authenticated:
        return VIEWER_ROLE_NO_ACCESS

    if user.is_staff:
        return VIEWER_ROLE_STAFF

    if user_leads_story(user, story):
        return VIEWER_ROLE_LEAD_GM

    if _story_log_user_has_access(user, story, progress):
        return VIEWER_ROLE_PLAYER

    return VIEWER_ROLE_NO_ACCESS


def can_view_story_gm_text(user: AbstractBaseUser | AnonymousUser, story: Story) -> bool:
    """Whether ``user`` may see GM-only authoring text for ``story``.

    GM-only text = ``description`` / ``consequences`` and a PITCH node's
    ``summary`` (the fields ``_gm_text_gate`` strips). True iff the user is
    authenticated AND one of: staff, the Lead GM of ``story.primary_table``,
    or an owner of the story.

    This is a deliberately standalone predicate, NOT an extra role on
    ``classify_story_log_viewer_role``: that classifier also drives
    ``serialize_story_log`` beat-visibility, where an owner is *not*
    privileged (owners must not see SECRET beats / GM notes in the log).
    Only the GM-authoring-text gate treats owners as privileged, so the
    owner allowance lives here and the story-log role contract is unchanged.

    Owner membership reads the cached ``Story.owner_account_ids`` set, so no
    owners query is issued per serialization.
    """
    if not user.is_authenticated:
        return False
    if user.is_staff:
        return True
    return user_leads_story(user, story) or user.pk in story.owner_account_ids


def _story_log_user_has_access(
    user: AbstractBaseUser | AnonymousUser,
    story: Story,
    progress: "AnyStoryProgress | None",
) -> bool:
    """Return True if ``user`` is a player-tier viewer of this story."""
    # CHARACTER owner: this user plays the story's character.
    if (
        story.owner == StoryOwner.CHARACTER
        and story.character_sheet_id is not None
        and account_may_play(user, story.character_sheet_id)
    ):
        return True

    # GROUP owner: a character of theirs has a seat for this story at the run's table.
    if story.owner == StoryOwner.GROUP and progress is not None:
        gm_table = progress.gm_table if isinstance(progress, GroupStoryProgress) else None
        if gm_table is not None:
            from world.stories.services.participation import (  # noqa: PLC0415
                characters_seated_for,
            )

            seated = {sheet.pk for sheet in characters_seated_for(story, gm_table)}
            return played_sheet_ids(user).filter(character_sheet_id__in=seated).exists()

    # GLOBAL owner: any authenticated user has player-tier access.
    if story.owner == StoryOwner.GLOBAL:
        return True

    # Fallback: explicit StoryParticipation covers non-owner participants
    # on CHARACTER stories that belong to a different character, and
    # any edge cases not covered by owner rules above.
    return (
        cast(Any, story)
        .participants.filter(
            character_id__in=played_sheet_ids(user),
            is_active=True,
        )
        .exists()
    )


# ---------------------------------------------------------------------------
# Wave 10: TableBulletin permission classes
# ---------------------------------------------------------------------------


def _user_can_read_bulletin_post(
    user: AbstractBaseUser | AnonymousUser,
    post: TableBulletinPost,
) -> bool:
    """Return True if ``user`` has read access to ``post``.

    Read rules:
    - Staff: always
    - Lead GM of post.table: always
    - story=None (table-wide): any active table member
    - story=set (story-scoped): any active StoryParticipation on post.story
    """
    if not user.is_authenticated:
        return False
    if user.is_staff:
        return True

    # Lead GM of the table (post.table.gm is the Lead GMProfile).
    try:
        gm_profile = user.gm_profile
        if post.table.gm_id == gm_profile.pk:
            return True
    except GMProfile.DoesNotExist:
        pass

    # Active member of the table.
    is_active_member = post.table.memberships.filter(
        persona__character_sheet_id__in=played_sheet_ids(user),
        left_at__isnull=True,
    ).exists()

    if post.story_id is None:
        # Table-wide: any active member.
        return is_active_member

    # Story-scoped: must be an active story participant.
    return (
        cast(Any, StoryParticipation)
        .objects.filter(
            story_id=post.story_id,
            character_id__in=played_sheet_ids(user),
            is_active=True,
        )
        .exists()
    )


class CanReadBulletinPost(permissions.BasePermission):
    """Read access to a bulletin post.

    - Staff: always
    - Lead GM of post.table: always
    - story=None (table-wide): any active table member
    - story=set (story-scoped): any active StoryParticipation on post.story
    """

    message = "You do not have permission to view this bulletin post."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Basic authentication check; object-level enforces full scope."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Delegate to shared helper."""
        return _user_can_read_bulletin_post(request.user, cast(TableBulletinPost, obj))


class CanAuthorBulletinPost(permissions.BasePermission):
    """Top-level post authorship: Lead GM of the target table, or staff.

    View-level guard only — the exact table comes from request.data.
    Serializer's validate_table enforces the table ownership rule.
    """

    message = "Only the Lead GM of the table or staff may create bulletin posts."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Authenticated check; serializer enforces table ownership."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """For update/delete: author or staff may act on the post."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        post = cast(TableBulletinPost, obj)
        try:
            gm_profile = request.user.gm_profile
        except GMProfile.DoesNotExist:
            return False
        return post.table.gm_id == gm_profile.pk


class IsBulletinReplyAuthorOrStaff(permissions.BasePermission):
    """Update/delete access for bulletin replies: reply author or staff.

    Object-level check only; obj is a TableBulletinReply.
    Resolves authorship through the roster tenure of reply.author_persona's character sheet.
    """

    message = "Only the reply author or staff may edit or delete this reply."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Authenticated users only; object-level enforces authorship."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Author or staff may update/delete; read access is unrestricted here."""
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        reply = cast(Any, obj)
        return reply.author_persona_id is not None and account_may_play(
            request.user, reply.author_persona.character_sheet_id
        )


class CanReplyToBulletinPost(permissions.BasePermission):
    """Reply permission: qualifying reader + post.allow_replies=True (or staff).

    View-level guard only. Serializer's validate_post checks allow_replies
    and read access before the reply is created.
    """

    message = "You do not have permission to reply to this bulletin post."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Authenticated check; serializer enforces read access + allow_replies."""
        return bool(request.user and request.user.is_authenticated)


# ---------------------------------------------------------------------------
# StoryNote permission class (append-only OOC authorial memory)
# ---------------------------------------------------------------------------


def active_gm_accounts(story_ids: Collection[int]) -> set[tuple[int, int]]:
    """The (story, account) pairs of the stories' active GMs, in one query."""
    return set(
        GMProfile.objects.filter(active_stories__in=story_ids).values_list(
            "active_stories__pk", "account_id"
        )
    )


def user_is_staff_or_story_gm(
    user: AbstractBaseUser | AnonymousUser,
    story: Story,
    *,
    active_gms: set[tuple[int, int]] | None = None,
) -> bool:
    """Whether ``user`` is staff or one of the story's GMs: an active GM of it, or the Lead
    GM of its primary table. Owning the story is not running it.

    A list that asks for each row passes ``active_gm_accounts`` of its stories."""
    if not user.is_authenticated:
        return False
    if user.is_staff:
        return True
    gm_profile = user.gm_profile_or_none
    if gm_profile is None:
        return False
    if active_gms is None:
        active_gms = active_gm_accounts({story.pk})
    if (story.pk, user.pk) in active_gms:
        return True
    return story.primary_table_id is not None and story.primary_table.gm_id == gm_profile.pk


def _user_can_access_story_notes(
    user: AbstractBaseUser | AnonymousUser,
    story: Story,
) -> bool:
    """Return True if ``user`` may read/append notes on ``story``.

    Allowed: staff, a story owner, an active GM of the story, or the Lead GM
    of the story's primary table. Mirrors the owner/Lead-GM resolution used by
    classify_story_log_viewer_role and IsStoryOwnerOrStaff.
    """
    if not user.is_authenticated:
        return False
    if user.is_staff:
        return True

    if user_owns_or_leads_story(user, story):
        return True

    # Active GM of the story.
    gm_profile = user.gm_profile_or_none
    return gm_profile is not None and story.active_gms.filter(pk=gm_profile.pk).exists()


class CanAccessStoryNotes(permissions.BasePermission):
    """Read/append access to StoryNote records.

    Notes are OOC authorial memory — never plain-player-visible.

    Canonical three-layer pattern:

    - Layer 1 (this class, ``has_permission``): authenticated-only. The
      target story is NOT resolved from request data/query params here — that
      param-sniffing is non-canonical for this app.
    - Layer 1 object scope (``has_object_permission``): the access predicate
      applied to ``obj.story`` (staff, story owner, active GM, or Lead GM of
      the story's primary table). This governs retrieve correctly without any
      ``?story=`` param.
    - Layer 2 (serializer ``validate_story``): create-scope check.
    - List scope: ``StoryNoteViewSet.get_queryset`` (defense-in-depth).
    """

    message = "Only staff, the story owner, or an active GM may access these notes."

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Authenticated check; object-level / queryset enforce full scope."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        """Apply the access rule to the note's story (governs retrieve)."""
        story_note = cast(StoryNote, obj)
        return _user_can_access_story_notes(request.user, story_note.story)


class IsSignoffOwner(permissions.BasePermission):
    """Object access only for the player who granted a ``TreasuredSignoff`` (#1771).

    Self-authored consent, mirroring ``world.consent``'s tenure-owner
    permission classes — no staff carve-out, since granting/withdrawing a
    sign-off is the player's own act.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        from world.stories.models import TreasuredSignoff  # noqa: PLC0415

        signoff = cast(TreasuredSignoff, obj)
        if not hasattr(request.user, "player_data"):
            return False
        return signoff.player_data_id == request.user.player_data.pk


class IsBeatStoryOwnerOrStaffForAvailability(permissions.BasePermission):
    """Access gate for the GM stake-availability read (#1771 task 6).

    Deliberately NOT ``IsBeatStoryOwnerOrStaff`` itself: that class's GET path
    delegates to ``IsStoryOwnerOrStaff._can_read_story`` (the permissive
    player-read rule — public stories, participants, invite-only trust),
    which is the right rule for reading a Beat's own fields but far too wide
    for a GM planning tool. Stake availability is GM-only regardless of HTTP
    method, so this always asks the WRITE rule (``user_owns_or_leads_story``), staff bypass
    included.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        return user_owns_or_leads_story(request.user, cast(Beat, obj).episode.chapter.story)


# ---------------------------------------------------------------------------
# Custody protection + clearance permission classes (#2001 Task 6)
# ---------------------------------------------------------------------------


def user_leads_story(user: AbstractBaseUser | AnonymousUser, story: Story) -> bool:
    """Whether ``user`` is the Lead GM of ``story``: the GM of its ``primary_table``."""
    if not user.is_authenticated or story.primary_table_id is None:
        return False
    gm_profile = user.gm_profile_or_none
    return gm_profile is not None and story.primary_table.gm_id == gm_profile.pk


def user_may_send_story_ooc(user: AbstractBaseUser | AnonymousUser, story: Story) -> bool:
    """Who may send a story's OOC notice: its Lead GM and staff."""
    return user.is_authenticated and (user.is_staff or user_leads_story(user, story))


def user_owns_or_leads_story(user: AbstractBaseUser | AnonymousUser, story: Story) -> bool:
    """Whether ``user`` runs ``story``: owns it (``story.owners``) or leads it.

    The one rule for writing and running a story, asked by the permission classes and by the
    serializers that add to a story (DRF never calls ``has_object_permission`` on create);
    ``stories_run_by`` is the same rule as a query. Claiming or accepting a story makes nobody
    an owner: its GM is read from ``primary_table`` each time, so a new GM is let in and the
    old one is not (``services.tables`` also takes the old one off ``owners``, #5764).
    """
    if user is None or not user.is_authenticated:
        return False
    return story.owners.filter(id=user.id).exists() or user_leads_story(user, story)


def stories_run_by(user: AbstractBaseUser | AnonymousUser) -> QuerySet[Story]:
    """The stories ``user`` runs: ``user_owns_or_leads_story`` as a query (#5693)."""
    if not user.is_authenticated:
        return Story.objects.none()
    run = Q(owners=user)
    gm_profile = user.gm_profile_or_none
    if gm_profile is not None:
        run |= Q(primary_table__gm=gm_profile)
    return Story.objects.filter(run)


def accounts_running(story: Story) -> list[AbstractBaseUser]:
    """The accounts ``user_owns_or_leads_story`` answers yes for, to tell or enroll them."""
    accounts = list(story.owners.all())
    if story.primary_table_id is not None and story.primary_table.gm.account not in accounts:
        accounts.append(story.primary_table.gm.account)
    return accounts


def beats_approved_for(user: AbstractBaseUser | AnonymousUser) -> QuerySet[Beat]:
    """The beats a GM approved ``user`` to run as their Assistant GM.

    The approval gives them that beat whatever the story's privacy is, and nothing else of the
    story: they mark it (``user_may_mark_beat``), so they have to find it (#5764).
    """
    approved = AssistantGMClaim.objects.filter(
        assistant_gm__account_id=user.pk, status=AssistantClaimStatus.APPROVED
    )
    return Beat.objects.filter(pk__in=approved.values("beat_id"))


def user_may_mark_beat(user: AbstractBaseUser | AnonymousUser | None, beat: Beat) -> bool:
    """Whether ``user`` may mark ``beat`` or run it into a scene.

    Staff, the story's Lead GM, or an Assistant GM approved for this beat. The one rule for the
    web (``CanMarkBeat``) and for the actions that mark, run and declare.
    """
    if user is None or not user.is_authenticated:
        return False
    return (
        user.is_staff
        or user_leads_story(user, beat.episode.chapter.story)
        or beats_approved_for(user).filter(pk=beat.pk).exists()
    )


def beats_seen_by(user: AbstractBaseUser | AnonymousUser, beats: QuerySet[Beat]) -> QuerySet[Beat]:
    """``beats`` without the SECRET ones ``user`` may not know of (#1923, #5764).

    Staff and the people running a story see its SECRET beats, and an assistant sees the one
    beat its GM approved them for. For everybody else such a beat is not there: a request that
    names one gets the answer a number no beat has would get. Which stories' beats a list
    holds at all is ``stories_readable_by``'s question.
    """
    if user.is_staff:
        return beats
    return beats.filter(
        ~Q(visibility=BeatVisibility.SECRET)
        | Q(episode__chapter__story__in=stories_run_by(user).values("pk"))
        | Q(pk__in=beats_approved_for(user).values("pk"))
    )


def beat_is_hidden_from(user: AbstractBaseUser | AnonymousUser | None, beat: Beat) -> bool:
    """``beats_seen_by`` asked about one beat, for a refusal that must not say it exists."""
    seen = beats_seen_by(user or AnonymousUser(), Beat.objects.filter(pk=beat.pk))
    return not seen.exists()


def _held_by_characters(sheet_ids: Collection[int] | QuerySet[RosterEntry]) -> Q:
    """A Personal story of one of the characters, and a Group story whose table seats one,
    ended or not. A covenant's story is held only while one is in that covenant too, or was
    when the story ended and the covenant was dissolved: a war covenant is dissolved by its
    story's end, which ends every membership (#5833)."""
    seated = GroupStoryProgress.objects.filter(gm_table__in=tables_seating(sheet_ids))
    in_covenant = CharacterCovenantRole.objects.filter(
        character_sheet_id__in=sheet_ids, left_at__isnull=True
    )
    sworn_at_the_end = Story.objects.filter(
        covenant__battle_binding=BattleBinding.CAMPAIGN,
        covenant__campaign_story_id=F("pk"),
        covenant__dissolved_at__isnull=False,
        covenant__memberships__character_sheet_id__in=sheet_ids,
        covenant__memberships__left_at__gte=F("completed_at"),
    )
    return Q(owner=StoryOwner.CHARACTER, character_sheet_id__in=sheet_ids) | (
        Q(owner=StoryOwner.GROUP, pk__in=seated.values("story_id"))
        & (
            Q(covenant__isnull=True)
            | Q(covenant_id__in=in_covenant.values("covenant_id"))
            | Q(pk__in=sworn_at_the_end.values("pk"))
        )
    )


def stories_of_characters(sheet_ids: Collection[int] | QuerySet[RosterEntry]) -> QuerySet[Story]:
    """The stories that are these characters' own (#5764).

    A Personal story of one of them, a Group story whose table seats one of them (a covenant's:
    one of its members), and a story one of them takes part in: the stories
    ``MyActiveStoriesView`` lists for their player, and the ended ones.
    """
    taking_part = StoryParticipation.objects.filter(character_id__in=sheet_ids, is_active=True)
    return Story.objects.filter(
        _held_by_characters(sheet_ids) | Q(pk__in=taking_part.values("story_id"))
    )


def stories_readable_by(
    user: AbstractBaseUser | AnonymousUser, sheet_ids: Collection[int] | QuerySet[RosterEntry]
) -> QuerySet[Story]:
    """The stories whose parts ``user`` may read as the characters in ``sheet_ids`` (#5693).

    A public story, a story ``user`` runs, a Personal story of one of the characters, a Group
    story whose table seats one of them (a covenant's: one of its members), and a story one of
    them actively takes part in (an invite-only story wants a participant its owner trusts).
    The one read rule: a list filters by it and ``IsStoryOwnerOrStaff`` asks it about a single
    story. Staff read every story, and the caller lets them past.
    """
    taking_part = StoryParticipation.objects.filter(
        character_id__in=sheet_ids, is_active=True
    ).exclude(story__privacy=StoryPrivacy.INVITE_ONLY, trusted_by_owner=False)
    return Story.objects.filter(
        Q(privacy=StoryPrivacy.PUBLIC)
        | Q(pk__in=stories_run_by(user).values("pk"))
        | _held_by_characters(sheet_ids)
        | Q(pk__in=taking_part.values("story_id"))
    )


class IsProtectedSubjectStoryOwnerOrStaff(permissions.BasePermission):
    """Permission class for StoryProtectedSubject (#2001 Task 6).

    NEVER readable by a non-owner/non-lead-GM — deliberately no public/
    participant read carve-out (unlike ``IsStoryOwnerOrStaff._can_read_story``),
    since these rows carry GM-only ``notes`` and reveal a story's
    load-bearing assets. Always ``story.owners`` or ``primary_table.gm``,
    staff included, regardless of HTTP method — mirrors
    ``IsBeatStoryOwnerOrStaffForAvailability``'s GM-only-regardless-of-method
    shape. ``StoryProtectedSubjectViewSet.get_queryset`` applies the same
    test for list, so a non-owner's GET/PATCH/DELETE against another story's
    row 404s rather than 403ing or leaking fields.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        return user_owns_or_leads_story(request.user, cast(StoryProtectedSubject, obj).story)


class IsClearanceCustodianGM(permissions.BasePermission):
    """Only the exact custodian GM may grant/deny a PENDING CustodyClearance.

    Deliberately no staff bypass — mirrors
    ``world.stories.services.custody_clearance._require_custodian_gm``: staff
    act only through the dedicated escalate -> resolve path, never by posing
    as the custodian (Task 3 review decision, carried into Task 6 as a
    binding design decision — do not widen this to include staff).
    """

    message = "Only the protecting story's Lead GM may decide this clearance."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        clearance = cast(CustodyClearance, obj)
        try:
            gm_profile = request.user.gm_profile
        except GMProfile.DoesNotExist:
            return False
        table = clearance.protected_subject.story.primary_table
        return table is not None and table.gm_id == gm_profile.pk


class IsClearanceRequesterGM(permissions.BasePermission):
    """Only the requesting GM may escalate their own CustodyClearance.

    The service (``escalate_clearance``) takes no actor parameter by design
    (Task 3 brief) — this permission class is the entire authorization
    boundary for escalation.
    """

    message = "Only the requesting GM may escalate this clearance."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        clearance = cast(CustodyClearance, obj)
        try:
            gm_profile = request.user.gm_profile
        except GMProfile.DoesNotExist:
            return False
        return clearance.requested_by_id == gm_profile.pk


class IsStaffForCustodyResolution(permissions.BasePermission):
    """Only staff may resolve an ESCALATED CustodyClearance's tiebreak.

    Mirrors ``resolve_escalation``'s own staff-only guard — no GM bypass,
    ever (that is the entire point of an escalation).
    """

    message = "Only staff may resolve an escalated custody clearance."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated and request.user.is_staff)


class IsClearanceCustodianOrStaff(permissions.BasePermission):
    """The custodian GM's account, or staff, may revoke a GRANTED CustodyClearance.

    Mirrors ``world.stories.services.custody_clearance._is_custodian_account``
    exactly (the one custody-clearance action where staff DOES stand in for
    the custodian directly, rather than through escalate/resolve — revoking
    an already-granted clearance is closer to routine cleanup than to a
    contested decision).
    """

    message = "Only the protecting story's Lead GM or staff may revoke this clearance."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        clearance = cast(CustodyClearance, obj)
        if request.user.is_staff:
            return True
        try:
            gm_profile = request.user.gm_profile
        except GMProfile.DoesNotExist:
            return False
        table = clearance.protected_subject.story.primary_table
        return table is not None and table.gm_id == gm_profile.pk
