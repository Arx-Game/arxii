"""Service functions for the covenants app."""

from __future__ import annotations

from collections.abc import Callable, Sequence
import logging
from typing import TYPE_CHECKING

from django.db import IntegrityError, transaction
from django.utils import timezone

from world.character_sheets.models import CharacterSheet
from world.covenants.constants import (
    STYLE_SETTLES_AT_LEVEL,
    CommandTier,
    CovenantType,
    MembershipStanding,
)
from world.covenants.exceptions import (
    AlreadyCovenantMemberError,
    CannotKickEqualOrHigherRankError,
    CannotKickSelfError,
    CannotTransferToDepartedMemberError,
    ChampionEngagedError,
    CommandSeatTakenError,
    CourtPactExistsError,
    CovenantError,
    CovenantLevelTooLowError,
    CovenantNameConflictError,
    CovenantNameTooLongError,
    CovenantRiteError,
    CrossCovenantRankError,
    DuplicateFounderError,
    IncompleteRankReorderError,
    InsufficientFoundersError,
    LastManagerRankError,
    MinorStandingDuranceOnlyError,
    MinorStandingRequiresSecondaryEngageError,
    NoActiveBattleError,
    NotAuthorizedToInviteError,
    NotAuthorizedToKickError,
    NotAuthorizedToManageRanksError,
    NotEnoughMembersPresentError,
    OneInductionAtATimeError,
    SecondaryVowRequiresEngagedPrimaryError,
    SecondaryVowSameAnchorError,
    SecondaryVowThreadExceedsPrimaryError,
    StyleChoiceInFightError,
    StyleSettledError,
    SupremeCommanderEngagedError,
)
from world.covenants.handlers import style_refusal
from world.covenants.models import (
    CharacterCovenantRole,
    CourtGrantConfig,
    CourtPact,
    Covenant,
    CovenantRank,
    CovenantRite,
    CovenantRiteInstance,
    CovenantRiteParticipant,
    CovenantRole,
    MentorBond,
    MentorBondConfig,
    SecondaryVowConfig,
)
from world.covenants.types import CovenantFounder
from world.magic.constants import ParticipantState, ReferenceKind
from world.magic.exceptions import RequiredReferenceMissingError, SessionTargetMissingError
from world.scenes.name_search import worn_name

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from typeclasses.characters import Character
    from world.achievements.constants import AccessChangeSource
    from world.combat.models import CombatEncounter
    from world.covenants.models import (
        CharacterCovenantRole as _CharacterCovenantRole,
        CombatStyle,
    )
    from world.magic.models.sessions import RitualSession, RitualSessionParticipant
    from world.scenes.models import Persona
    from world.stories.models import Story

logger = logging.getLogger(__name__)

MINIMUM_FOUNDERS = 2
_COVENANT_NAME_UNIQUE_MARKER = "name"  # substring in DB integrity error for name uniqueness


def _invalidate_role_caches(character_sheet: CharacterSheet) -> None:
    """Bust the character's thread-handler grant cache after an engagement change.

    ``CharacterThreadHandler.passive_capability_grants()`` (#751) caches the
    engaged-role-gated CAPABILITY_GRANT set on the long-lived, idmapper-cached
    Character typeclass instance. Engaging/disengaging a covenant role changes
    that set, so the handler must be invalidated or role powers go stale.

    Resolves the character via the same ``character_sheet.character`` reverse
    relation the sibling ``.covenant_roles.invalidate()`` calls use throughout
    this module — an engaged membership always has a resolved typeclass.
    """
    character_sheet.character.threads.invalidate()


def _announce_capability_diff(
    sheet: CharacterSheet, before: set[int], after: set[int], source: AccessChangeSource
) -> None:
    """Announce the CapabilityType gain/loss between two passive_capability_grants() snapshots."""
    gained_ids, lost_ids = after - before, before - after
    if not (gained_ids or lost_ids):
        return
    from world.achievements.discovery import announce_access_change  # noqa: PLC0415
    from world.conditions.models import CapabilityType  # noqa: PLC0415

    announce_access_change(
        sheet,
        gained=list(CapabilityType.objects.filter(pk__in=gained_ids)),
        lost=list(CapabilityType.objects.filter(pk__in=lost_ids)),
        source=source,
    )


def _build_default_ladder(covenant: Covenant, *, flat: bool) -> tuple[CovenantRank, CovenantRank]:
    """Create the default rank ladder for a newly formed covenant.

    Default (not flat): two tiers —
      - tier 1 "Founder" (all capability flags True)
      - tier 2 "Member"  (all capability flags False)
    Returns (top_rank, base_rank).

    Flat: one tier —
      - tier 1 "Member" (all capability flags False)
    Returns (member_rank, member_rank) — both slots point to the single rank.
    """
    from world.covenants.constants import (  # noqa: PLC0415
        DEFAULT_FOUNDER_RANK_NAME,
        DEFAULT_MEMBER_RANK_NAME,
    )

    if flat:
        member_rank = CovenantRank.objects.create(
            covenant=covenant,
            name=DEFAULT_MEMBER_RANK_NAME,
            tier=1,
            can_invite=False,
            can_kick=False,
            can_manage_ranks=False,
            can_lead_rituals=False,
            can_request_gm=False,
        )
        return member_rank, member_rank

    founder_rank = CovenantRank.objects.create(
        covenant=covenant,
        name=DEFAULT_FOUNDER_RANK_NAME,
        tier=1,
        can_invite=True,
        can_kick=True,
        can_manage_ranks=True,
        can_lead_rituals=True,
        can_request_gm=True,
    )
    member_rank = CovenantRank.objects.create(
        covenant=covenant,
        name=DEFAULT_MEMBER_RANK_NAME,
        tier=2,
        can_invite=False,
        can_kick=False,
        can_manage_ranks=False,
        can_lead_rituals=False,
        can_request_gm=False,
    )
    return founder_rank, member_rank


@transaction.atomic
def _validate_founders(founders: Sequence[CovenantFounder]) -> None:
    """Raise InsufficientFoundersError/DuplicateFounderError for a bad founder list."""
    if len(founders) < MINIMUM_FOUNDERS:
        raise InsufficientFoundersError
    sheet_pks = [founder.character_sheet.pk for founder in founders]
    if len(set(sheet_pks)) != len(sheet_pks):
        raise DuplicateFounderError


def _validate_covenant_type_constraints(
    covenant_type: str,
    battle_binding: str,
    campaign_story: Story | None,
    leader: CharacterSheet | None,
) -> None:
    """Raise if covenant_type/battle_binding/campaign_story/leader are inconsistent."""
    from world.covenants.constants import BattleBinding, CovenantType  # noqa: PLC0415
    from world.covenants.exceptions import (  # noqa: PLC0415
        BattleBindingNotAllowedError,
        BattleBindingRequiredError,
        CampaignStoryNotAllowedError,
        CourtLeaderNotAllowedError,
        CourtLeaderRequiredError,
    )

    if covenant_type == CovenantType.BATTLE:
        if not battle_binding:
            raise BattleBindingRequiredError
    elif battle_binding:
        raise BattleBindingNotAllowedError

    if campaign_story is not None and battle_binding != BattleBinding.CAMPAIGN:
        raise CampaignStoryNotAllowedError

    if covenant_type == CovenantType.COURT:
        if leader is None:
            raise CourtLeaderRequiredError
    elif leader is not None:
        raise CourtLeaderNotAllowedError


def _create_founder_memberships(
    cov: Covenant,
    founders: Sequence[CovenantFounder],
    top_rank: CovenantRank,
    base_rank: CovenantRank,
    *,
    flat: bool,
) -> None:
    """Create each founder's CharacterCovenantRole, seating the leader in top_rank."""
    # Determine the leader: the first is_leader=True founder; if none, the first founder.
    any_leader_flagged = any(f.is_leader for f in founders)
    for idx, founder in enumerate(founders):
        if flat:
            founder_rank = base_rank
        elif founder.is_leader or (not any_leader_flagged and idx == 0):
            founder_rank = top_rank
        else:
            founder_rank = base_rank
        CharacterCovenantRole.objects.create(
            character_sheet=founder.character_sheet,
            covenant=cov,
            covenant_role=founder.role,
            rank=founder_rank,
            # A founder swears under the face worn at the founding (#4208).
            sworn_as=resolve_sworn_face(founder.character_sheet, None),
        )
        founder.character_sheet.character.covenant_roles.invalidate()


def _notify_founders_covenant_sworn(founders: Sequence[CovenantFounder]) -> None:
    """Fire the #1035 COVENANT_SWORN external-act beat for each founder."""
    from world.missions.constants import ExternalAct  # noqa: PLC0415
    from world.missions.services.external_acts import notify_external_act  # noqa: PLC0415

    for founder in founders:
        notify_external_act(founder.character_sheet, ExternalAct.COVENANT_SWORN)


def create_covenant(  # noqa: PLR0913
    *,
    name: str,
    covenant_type: str,
    sworn_objective: str,
    founders: Sequence[CovenantFounder],
    battle_binding: str = "",
    campaign_story: Story | None = None,
    leader: CharacterSheet | None = None,
    flat: bool = False,
) -> Covenant:
    """Create a covenant with its initial set of founder memberships. Atomic.

    Covenants are inherently group structures — formation requires at least
    two distinct founders (`feedback_covenants_are_group_only.md`). The
    serializer layer enforces this for user-supplied data; the service
    raises typed exceptions as defensive assertions against programmer
    errors (Insufficient/DuplicateFounderError).

    Rank ladder:
    - Default (flat=False): "Founder" rank (tier 1, all caps) + "Member" rank (tier 2, no caps).
    - Flat (flat=True): single "Member" rank (tier 1, no caps).

    Seating: the founder with ``is_leader=True`` gets the Founder rank; all others get Member.
    If no founder is flagged is_leader and flat=False, the FIRST founder defaults to leader.
    """
    _validate_founders(founders)
    _validate_covenant_type_constraints(covenant_type, battle_binding, campaign_story, leader)

    cov = Covenant.objects.create(
        name=name,
        covenant_type=covenant_type,
        sworn_objective=sworn_objective,
        battle_binding=battle_binding,
        campaign_story=campaign_story,
        leader=leader,
    )

    # Build rank ladder and determine which rank each founder gets.
    top_rank, base_rank = _build_default_ladder(cov, flat=flat)

    _create_founder_memberships(cov, founders, top_rank, base_rank, flat=flat)
    # The covenant is freshly created so its member_roster handler is new, but
    # invalidate for consistency in case the handler was accessed during this flow.
    cov.member_roster.invalidate()

    # #1035 external-act beat: cheap-guarded, failure-isolated via notify_external_act
    # (ADR-0112) — isolation from create_covenant's own @transaction.atomic block now
    # lives in that shared wrapper.
    _notify_founders_covenant_sworn(founders)

    return cov


def _base_rank(covenant: Covenant) -> CovenantRank:
    """Return the covenant's base rank (highest tier number = lowest authority)."""
    return covenant.ranks.order_by("-tier").first()


def _ensure_base_rank(covenant: Covenant) -> CovenantRank:
    """Return the covenant's base rank, provisioning a default one if it has none.

    Covenants formed via ``create_covenant`` always have a rank ladder. A covenant
    created outside formation (e.g. test/seed factories that instantiate ``Covenant``
    directly) may have no ranks yet, and memberships require a NOT NULL ``rank``. In
    that case, fall back to a single flat "Member" rank (tier 1, no capabilities) —
    matching ``create_covenant``'s flat default — so adding the first member always
    has a valid base rank to assign.
    """
    from world.covenants.constants import DEFAULT_MEMBER_RANK_NAME  # noqa: PLC0415

    base = _base_rank(covenant)
    if base is not None:
        return base
    return CovenantRank.objects.create(
        covenant=covenant,
        name=DEFAULT_MEMBER_RANK_NAME,
        tier=1,
        can_invite=False,
        can_kick=False,
        can_manage_ranks=False,
        can_lead_rituals=False,
        can_request_gm=False,
    )


def resolve_sworn_face(character_sheet: CharacterSheet, sworn_as: Persona | None) -> Persona:
    """The face a vow is sworn under (#4208): the one given, else the character's
    active persona now. Refuses another character's persona and a temporary mask:
    org membership refuses a mask the same way, and a vow binds the body to a
    face the character will keep."""
    from world.covenants.exceptions import SwornFaceError  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    face = sworn_as if sworn_as is not None else active_persona_for_sheet(character_sheet)
    if face.character_sheet_id != character_sheet.pk:
        msg = f"persona {face.pk} is not a face of sheet {character_sheet.pk}"
        raise SwornFaceError(msg)
    if not face.is_established_or_primary:
        msg = f"persona {face.pk} is a {face.persona_type} face; a vow needs a kept one"
        raise SwornFaceError(msg)
    return face


@transaction.atomic
def add_member(
    *,
    covenant: Covenant,
    character_sheet: CharacterSheet,
    role: CovenantRole,
    standing: str = MembershipStanding.CORE,
    sworn_as: Persona | None = None,
) -> CharacterCovenantRole:
    """Create a new active membership row. Atomic.

    New members are assigned the covenant's base rank (the rank with the
    highest tier number — lowest authority). The active-uniqueness DB constraint
    enforces "at most one active role per (character, covenant)"; the
    IntegrityError on conflict is the contract.

    ``sworn_as`` (#4208) is the face the vow is sworn under, recorded for
    presentation: the character's active persona when not given. A persona of
    another character, or a temporary mask, raises ``SwornFaceError`` before
    anything is written.

    Raises VowGateError when the character's level is outside the covenant band
    and they hold no active Mentor's Vow bond in this covenant — except for a
    MINOR-standing join (#2992), which bypasses the level band entirely: a
    guest never took the full vow the band protects.
    """
    face = resolve_sworn_face(character_sheet, sworn_as)
    # #1278 — you can't join a covenant that holds a member who has blocked you (or whom you
    # blocked). Generic to the joiner: they're told a member blocked them, never which one.
    # Applies to every standing — the block check runs unconditionally, above the branch below.
    from world.covenants.exceptions import CovenantMemberBlockError  # noqa: PLC0415
    from world.scenes.block_services import org_join_blocked  # noqa: PLC0415

    member_sheets = [
        membership.character_sheet
        for membership in covenant.memberships.filter(left_at__isnull=True).select_related(
            "character_sheet"
        )
    ]
    if org_join_blocked(joining_sheet=character_sheet, member_sheets=member_sheets):
        raise CovenantMemberBlockError

    if standing != MembershipStanding.MINOR:
        from world.covenants.mentorship import assert_membership_level_allowed  # noqa: PLC0415

        assert_membership_level_allowed(covenant=covenant, character_sheet=character_sheet)

    rank = _ensure_base_rank(covenant)
    row = CharacterCovenantRole.objects.create(
        character_sheet=character_sheet,
        covenant=covenant,
        covenant_role=role,
        rank=rank,
        standing=standing,
        sworn_as=face,
    )
    character_sheet.character.covenant_roles.invalidate()
    covenant.member_roster.invalidate()
    return row


def can_invite_to_covenant(
    covenant: Covenant,
    *,
    character_sheet: CharacterSheet,
) -> bool:
    """Return True if ``character_sheet`` holds an active membership whose rank can invite.

    Authority is the acting character's alone (#5288): an account's other characters
    lend none, so there is no account-scoped form.
    """
    qs = CharacterCovenantRole.objects.filter(
        covenant=covenant,
        left_at__isnull=True,
        rank__can_invite=True,
    )
    return qs.filter(character_sheet=character_sheet).exists()


def can_request_gm_for_covenant(
    covenant: Covenant,
    *,
    character_sheet: CharacterSheet,
) -> bool:
    """Return True if an active member with a can_request_gm rank grants that authority.

    Mirrors ``can_invite_to_covenant`` line for line (#2119) — deliberately a
    separate flag rather than reusing ``can_invite``: inviting members into
    the covenant and petitioning an outside GM are different authorities, and
    conflating them would let a recruiter unilaterally commit the covenant to
    outside oversight.
    """
    qs = CharacterCovenantRole.objects.filter(
        covenant=covenant,
        left_at__isnull=True,
        rank__can_request_gm=True,
    )
    return qs.filter(character_sheet=character_sheet).exists()


@transaction.atomic
def change_role(
    *,
    membership: CharacterCovenantRole,
    new_role: CovenantRole,
) -> CharacterCovenantRole:
    """Close the existing membership row; create a new active row in the same covenant.

    The new row keeps the member's rank and standing: a minor member with a new role is
    still a minor member, and only ``swear_core`` makes them a full one.
    """
    existing_rank = membership.rank
    clear_engaged_membership(membership=membership)
    membership.left_at = timezone.now()
    membership.save(update_fields=["left_at"])
    new_row = CharacterCovenantRole.objects.create(
        character_sheet=membership.character_sheet,
        covenant=membership.covenant,
        covenant_role=new_role,
        rank=existing_rank,
        standing=membership.standing,
        # A new role is the same vow under the same face (#4208).
        sworn_as=membership.sworn_as,
    )
    membership.character_sheet.character.covenant_roles.invalidate()
    _invalidate_role_caches(membership.character_sheet)
    membership.covenant.member_roster.invalidate()
    from world.magic.services.threads import recompute_max_health_with_threads  # noqa: PLC0415

    recompute_max_health_with_threads(membership.character_sheet)
    return new_row


@transaction.atomic
def swear_core(*, membership: CharacterCovenantRole) -> None:
    """Upgrade a MINOR membership to CORE (#2992). Runs the level-band gate
    (VowGateError — full swearing is what the band protects), flips standing,
    and fires the COVENANT_SWORN external act. No-op for CORE rows. The
    member keeps their role and rank; a role change is `change_role`."""
    from world.covenants.mentorship import assert_membership_level_allowed  # noqa: PLC0415

    if membership.standing == MembershipStanding.CORE:
        return
    assert_membership_level_allowed(
        covenant=membership.covenant, character_sheet=membership.character_sheet
    )
    membership.standing = MembershipStanding.CORE
    membership.save(update_fields=["standing"])
    membership.character_sheet.character.covenant_roles.invalidate()
    membership.covenant.member_roster.invalidate()

    from world.missions.constants import ExternalAct  # noqa: PLC0415
    from world.missions.services.external_acts import notify_external_act  # noqa: PLC0415

    notify_external_act(membership.character_sheet, ExternalAct.COVENANT_SWORN)


@transaction.atomic
def step_back_to_minor(*, membership: CharacterCovenantRole) -> None:
    """A core member unilaterally steps back to MINOR standing (#2992).

    Un-engages a primary-lane engagement first (a MINOR row may only hold the
    secondary lane); rank is orthogonal to standing and is untouched. No-op
    for MINOR rows."""
    if membership.standing == MembershipStanding.MINOR:
        return
    if membership.engaged and not membership.is_secondary:
        clear_engaged_membership(membership=membership)
    membership.standing = MembershipStanding.MINOR
    membership.save(update_fields=["standing"])
    membership.character_sheet.character.covenant_roles.invalidate()
    membership.covenant.member_roster.invalidate()


@transaction.atomic
def dissolve_covenant(*, covenant: Covenant) -> None:
    """End all active memberships of the covenant; mark covenant dissolved.

    Idempotent: calling on an already-dissolved covenant is a no-op (active
    memberships have already been ended by the prior call).
    """
    if covenant.dissolved_at is not None:
        return
    affected_sheet_ids: set[int] = set()
    active_memberships = list(
        covenant.memberships.filter(left_at__isnull=True).select_related("character_sheet")
    )
    for membership in active_memberships:
        clear_engaged_membership(membership=membership)
        membership.left_at = timezone.now()
        membership.save(update_fields=["left_at"])
        affected_sheet_ids.add(membership.character_sheet_id)
    # Release every active CourtPact for the covenant (#1589) — a dissolved Court
    # must leave no dangling active pacts (would block re-induction if revived).
    CourtPact.objects.filter(covenant=covenant, released_at__isnull=True).update_with_reason(
        reason="issue #3817: intentional atomic write",
        released_at=timezone.now(),
    )
    covenant.dissolved_at = timezone.now()
    covenant.save(update_fields=["dissolved_at"])
    for sheet_id in affected_sheet_ids:
        sheet = CharacterSheet.objects.get(pk=sheet_id)
        sheet.character.covenant_roles.invalidate()
        _invalidate_role_caches(sheet)
    covenant.member_roster.invalidate()


@transaction.atomic
def assign_covenant_role(
    *,
    character_sheet: CharacterSheet,
    covenant: Covenant,
    covenant_role: CovenantRole,
    rank: CovenantRank | None = None,
    sworn_as: Persona | None = None,
) -> CharacterCovenantRole:
    """Create a new active CharacterCovenantRole row. Atomic.

    If ``rank`` is not provided, the covenant's base rank (highest tier = lowest
    authority) is used. ``sworn_as`` (#4208) is the face the vow is sworn under,
    the character's active persona when not given.
    """
    effective_rank = rank if rank is not None else _ensure_base_rank(covenant)
    row = CharacterCovenantRole.objects.create(
        character_sheet=character_sheet,
        covenant=covenant,
        covenant_role=covenant_role,
        rank=effective_rank,
        sworn_as=resolve_sworn_face(character_sheet, sworn_as),
    )
    character_sheet.character.covenant_roles.invalidate()
    covenant.member_roster.invalidate()
    from world.magic.services.threads import recompute_max_health_with_threads  # noqa: PLC0415

    recompute_max_health_with_threads(character_sheet)
    return row


@transaction.atomic
def end_covenant_role(*, assignment: CharacterCovenantRole) -> None:
    """Mark an active assignment as ended. Idempotent. Un-engages first."""
    if assignment.left_at is not None:
        return
    clear_engaged_membership(membership=assignment)
    assignment.left_at = timezone.now()
    assignment.save(update_fields=["left_at"])
    assignment.character_sheet.character.covenant_roles.invalidate()
    _invalidate_role_caches(assignment.character_sheet)
    assignment.covenant.member_roster.invalidate()
    from world.magic.services.threads import recompute_max_health_with_threads  # noqa: PLC0415

    recompute_max_health_with_threads(assignment.character_sheet)


@transaction.atomic
def leave_covenant(*, membership: CharacterCovenantRole) -> None:
    """A member voluntarily leaves a covenant. Soft-ends the membership. Covenants
    never dissolve from attrition (#2992, ADR-0042 amendment) — the covenant
    persists at any active-member count, including zero.
    Idempotent: leaving an already-ended membership is a no-op.

    Raises LastManagerRankError if the member holds the last can_manage_ranks rank
    and at least one other active member would remain (that member must not be
    locked out of rank management).
    """
    if membership.left_at is not None:
        return
    covenant = membership.covenant
    departed_sheet = membership.character_sheet
    # If any other active member would remain, guard against removing the last
    # manager.  Count remaining members excluding this one.
    active_count_after = (
        covenant.memberships.filter(left_at__isnull=True).exclude(pk=membership.pk).count()
    )
    if active_count_after >= 1 and membership.rank.can_manage_ranks:
        _assert_keeps_a_manager_excluding_membership(covenant, membership.pk)
    end_covenant_role(assignment=membership)
    _release_court_pact_on_departure(covenant=covenant, servant_sheet=departed_sheet)
    _emit_departure_message(covenant, departed_sheet, kicked=False)


@transaction.atomic
def kick_member(*, target: CharacterCovenantRole, actor: CharacterCovenantRole) -> None:
    """Remove a member by rank authority. Soft-ends the target. Covenants never
    dissolve from attrition (#2992, ADR-0042 amendment) — the covenant persists
    at any active-member count, including zero.
    Idempotent: kicking an already-departed member is a no-op.

    Authorization rules:
    - actor must be active (left_at IS NULL) and have rank.can_kick → NotAuthorizedToKickError
    - actor must be in the same covenant as target → NotAuthorizedToKickError
    - actor cannot kick themselves → CannotKickSelfError
    - actor.rank.tier must be strictly less than target.rank.tier
      (lower tier = higher authority) → CannotKickEqualOrHigherRankError
    """
    if actor.left_at is not None or not actor.rank.can_kick:
        raise NotAuthorizedToKickError
    if actor.covenant_id != target.covenant_id:
        # cross-covenant: defensive guard, UI-unreachable (targets are always same-covenant)
        raise NotAuthorizedToKickError
    if actor.pk == target.pk:
        raise CannotKickSelfError
    if actor.rank.tier >= target.rank.tier:
        # Equal or higher target tier means equal or superior authority — cannot kick.
        raise CannotKickEqualOrHigherRankError
    if target.left_at is not None:
        return
    covenant = target.covenant
    departed_sheet = target.character_sheet
    # Guard against management lock-out when at least one other active member
    # would remain.
    active_count_after = (
        covenant.memberships.filter(left_at__isnull=True).exclude(pk=target.pk).count()
    )
    if active_count_after >= 1 and target.rank.can_manage_ranks:
        _assert_keeps_a_manager_excluding_membership(covenant, target.pk)
    end_covenant_role(assignment=target)
    _release_court_pact_on_departure(covenant=covenant, servant_sheet=departed_sheet)
    _emit_departure_message(covenant, departed_sheet, kicked=True)


def sworn_name(covenant: Covenant, sheet: CharacterSheet) -> str:
    """The name a covenant knows a member by: the face they swore as (#5403).

    A character with no vow in this covenant is called by the face they wear.
    """
    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

    vow = (
        CharacterCovenantRole.objects.filter(covenant=covenant, character_sheet=sheet)
        .select_related("sworn_as")
        .order_by("-pk")
        .first()
    )
    if vow is not None and vow.sworn_as is not None:
        return vow.sworn_as.name
    return worn_name(sheet)


def _emit_departure_message(covenant: Covenant, departed: CharacterSheet, *, kicked: bool) -> None:
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    sheets = covenant.member_roster.active_character_sheets
    if not sheets:
        return
    verb = "has been cast out of" if kicked else "has left"
    send_narrative_message(
        recipients=sheets,
        body=f"{sworn_name(covenant, departed)} {verb} the covenant '{covenant.name}'.",
        category=NarrativeCategory.COVENANT,
    )


def _anchor_role_id(role: CovenantRole) -> int:
    """The role's ANCHOR pk — itself for a primary role, ``parent_role_id`` for a
    sub-role. Shared by every anchor-normalization call site in this module
    (the same anchor rule ``style_fit`` applies to a style's vows)."""
    return role.parent_role_id if role.parent_role_id is not None else role.pk


def validate_secondary_engage_rules(membership: CharacterCovenantRole) -> None:
    """Raise when ``membership`` may not be engaged as a secondary vow (#2641).

    Requires an engaged PRIMARY membership of the SAME covenant type for the SAME character
    (``SecondaryVowRequiresEngagedPrimaryError`` otherwise — a secondary is
    never available solo), except for a MINOR-standing row (#2992), whose
    secondary vow may stand alone with no engaged primary — a guest never
    holds the primary lane to begin with. Forbids the secondary sharing its
    ANCHOR role with that primary (``SecondaryVowSameAnchorError`` — "no
    same-vow secondary": doubling down on one vow is allocation, not a second
    vow), and caps the secondary's COVENANT_ROLE thread level at the
    primary's (``SecondaryVowThreadExceedsPrimaryError`` — a missing thread
    on either side counts as level 0). Called by
    ``CharacterCovenantRole.clean()`` for a row that is marked as secondary, and by
    ``set_engaged_membership`` before it marks the row.
    """
    primary = (
        CharacterCovenantRole.objects.filter(
            character_sheet=membership.character_sheet,
            covenant__covenant_type=membership.covenant.covenant_type,
            engaged=True,
            is_secondary=False,
            left_at__isnull=True,
        )
        .exclude(pk=membership.pk)
        .select_related("covenant_role")
        .first()
    )
    if primary is None:
        if membership.standing == MembershipStanding.MINOR:
            return  # A guest's minor vow may be their only lit vow (#2992).
        raise SecondaryVowRequiresEngagedPrimaryError

    if _anchor_role_id(membership.covenant_role) == _anchor_role_id(primary.covenant_role):
        raise SecondaryVowSameAnchorError

    secondary_thread = _covenant_role_thread_level(
        membership.character_sheet, membership.covenant_role
    )
    primary_thread = _covenant_role_thread_level(primary.character_sheet, primary.covenant_role)
    if secondary_thread > primary_thread:
        raise SecondaryVowThreadExceedsPrimaryError


def secondary_vow_config() -> SecondaryVowConfig:
    """Lazy-create and return the SecondaryVowConfig singleton (pk=1, #2641).

    Cached via ``cached_singleton()`` (avoids a repeat query once warm), then
    ``get_or_create`` on a cache miss — the potency dial ships with a sane
    authored default (``SECONDARY_VOW_POTENCY_TENTHS_DEFAULT``), so unlike
    ``get_mentor_bond_config()`` this never needs a pre-launch seeding step
    for secondary vows to function. Mirrors ``get_aesthetic_config``'s
    lazy-create pattern (``world.mechanics.services``).
    """
    config = SecondaryVowConfig.objects.cached_singleton()
    if config is None:
        config, _ = SecondaryVowConfig.objects.get_or_create(pk=1)
    return config


@transaction.atomic
def set_engaged_membership(
    *, membership: CharacterCovenantRole, as_secondary: bool = False, unsaid: bool = False
) -> None:
    """Engage this membership; un-engage other same-type-and-standing rows (#2641).

    Atomic. The same-type un-engage step uses a filter on
    covenant.covenant_type AND ``is_secondary``, which is naturally
    type-and-standing-scoped — engaging a PRIMARY never un-engages an already
    -engaged SECONDARY of the same type, and vice versa.

    Each goes out through ``clear_engaged_membership``, which takes back what its role gave
    (#5794) and saves the row, so a row already held in memory stays in sync.

    Raises SupremeCommanderEngagedError or ChampionEngagedError if the covenant already has
    another engaged SUPREME-tier or Champion-flagged membership (covenant-scoped
    exclusivity, mirrored in CharacterCovenantRole.clean() — NOT scoped by
    ``is_secondary``, see that method's docstring).

    ``as_secondary`` (#2641) runs the secondary-vow rules (requires an engaged
    primary of the same type, forbids a shared anchor role, caps the secondary's
    thread level at the primary's).

    Every refusal is a ``CovenantError``, raised before the row is changed: a
    rollback does not put a cached row back (ADR-0008).

    A MINOR-standing membership (#2992) may never engage the primary lane —
    raises ``MinorStandingRequiresSecondaryEngageError`` up front when
    ``as_secondary`` is False, before any other engage-time work runs.

    ``unsaid`` tells the character nothing of what the vow gives: a hidden character whom they
    have not noticed lit it, and the line would say that somebody came.
    """
    if membership.standing == MembershipStanding.MINOR and not as_secondary:
        raise MinorStandingRequiresSecondaryEngageError
    if as_secondary:
        validate_secondary_engage_rules(membership)
    if membership.covenant_role.command_tier == CommandTier.SUPREME:
        other_supreme = (
            CharacterCovenantRole.objects.filter(
                covenant=membership.covenant,
                covenant_role__command_tier=CommandTier.SUPREME,
                engaged=True,
                left_at__isnull=True,
            )
            .exclude(pk=membership.pk)
            .exists()
        )
        if other_supreme:
            raise SupremeCommanderEngagedError
    if membership.covenant_role.is_champion_role:
        other_champion = (
            CharacterCovenantRole.objects.filter(
                covenant=membership.covenant,
                covenant_role__is_champion_role=True,
                engaged=True,
                left_at__isnull=True,
            )
            .exclude(pk=membership.pk)
            .exists()
        )
        if other_champion:
            raise ChampionEngagedError

    sheet = membership.character_sheet
    other_engaged = list(
        CharacterCovenantRole.objects.filter(
            character_sheet=sheet,
            covenant__covenant_type=membership.covenant.covenant_type,
            engaged=True,
            is_secondary=as_secondary,
            left_at__isnull=True,
        ).exclude(pk=membership.pk)
    )
    for row in other_engaged:
        clear_engaged_membership(membership=row, unsaid=unsaid)
    # Read after the other vow is out: that step has announced what went with it.
    before = set(sheet.character.threads.passive_capability_grants())
    membership.is_secondary = as_secondary
    membership.engaged = True
    membership.save(update_fields=["engaged", "is_secondary"])
    sheet.character.covenant_roles.invalidate()
    _invalidate_role_caches(sheet)
    from world.magic.services.threads import recompute_max_health_with_threads  # noqa: PLC0415

    recompute_max_health_with_threads(sheet)
    # #2022: grant role-granted gifts, techniques, and capabilities.
    _grant_role_gifts_and_techniques(membership)
    _grant_role_granted_capabilities(membership)
    after = set(sheet.character.threads.passive_capability_grants())
    from world.achievements.constants import AccessChangeSource  # noqa: PLC0415

    if not unsaid:
        _announce_capability_diff(sheet, before, after, AccessChangeSource.COVENANT_ROLE_ENGAGED)


@transaction.atomic
def clear_engaged_membership(*, membership: CharacterCovenantRole, unsaid: bool = False) -> None:
    """Un-engage this membership. Idempotent. ``unsaid`` as in ``set_engaged_membership``."""
    if not membership.engaged:
        return
    sheet = membership.character_sheet
    before = set(sheet.character.threads.passive_capability_grants())
    # #2022: revoke role-granted techniques and capabilities before disengaging.
    _revoke_role_granted_techniques(membership)
    _revoke_role_granted_capabilities(membership)
    membership.engaged = False
    membership.save(update_fields=["engaged"])
    sheet.character.covenant_roles.invalidate()
    _invalidate_role_caches(sheet)
    from world.magic.services.threads import recompute_max_health_with_threads  # noqa: PLC0415

    recompute_max_health_with_threads(sheet)
    after = set(sheet.character.threads.passive_capability_grants())
    from world.achievements.constants import AccessChangeSource  # noqa: PLC0415

    if not unsaid:
        _announce_capability_diff(sheet, before, after, AccessChangeSource.COVENANT_ROLE_DISENGAGED)


def _grant_role_gifts_and_techniques(membership: CharacterCovenantRole) -> None:
    """Grant the role's gifts and their techniques to the character (#2022).

    For each ``granted_gifts`` entry whose ``unlock_thread_level`` is met by the
    character's COVENANT_ROLE thread level, mint ``CharacterGift`` (if not present)
    + ``CharacterTechnique`` rows for the gift's techniques (marked with
    ``role_source`` so they can be auto-revoked on disengage).

    Does NOT revoke techniques the character learned independently — only
    grants role-specific ones.
    """
    from world.items.services.natural_weapons import provision_natural_weapon  # noqa: PLC0415
    from world.magic.constants import AcquisitionOrigin  # noqa: PLC0415
    from world.magic.models import (  # noqa: PLC0415  # noqa: PLC0415
        CharacterGift,
        CharacterTechnique,
        Technique,
    )

    sheet = membership.character_sheet
    role = membership.covenant_role
    # Resolve the COVENANT_ROLE thread level for this character.
    thread_level = _covenant_role_thread_level(sheet, role)
    for grant in role.gift_grants.select_related("gift"):
        if thread_level < grant.unlock_thread_level:
            continue
        gift = grant.gift
        # Mint CharacterGift if not present.
        CharacterGift.objects.get_or_create(
            character=sheet,
            gift=gift,
            defaults={"origin": AcquisitionOrigin.ROLE_GRANT},
        )
        # A role gift that names a natural weapon gives it here too (#4898). This path
        # mints CharacterGift itself rather than through grant_gift_to_character, which
        # would also provision a GIFT thread a role grant has never made.
        provision_natural_weapon(sheet, gift)
        # Mint CharacterTechnique for each of the gift's techniques. An ultimate is
        # never auto-granted (#4098) — it is reachable only by discovering it at
        # Audere/Audere Majora.
        for technique in Technique.objects.filter(gift=gift, is_ultimate=False):
            CharacterTechnique.objects.get_or_create(
                character=sheet,
                technique=technique,
                defaults={"role_source": membership, "origin": AcquisitionOrigin.ROLE_GRANT},
            )


def _revoke_role_granted_techniques(membership: CharacterCovenantRole) -> None:
    """Revoke techniques that were auto-granted by this role (#2022).

    Only deletes ``CharacterTechnique`` rows where ``role_source`` points at
    this membership. Techniques learned independently (role_source=None) are
    untouched.
    """
    from world.magic.models import CharacterTechnique  # noqa: PLC0415

    CharacterTechnique.objects.filter(role_source=membership).delete()


def _grant_role_granted_capabilities(membership: CharacterCovenantRole) -> None:
    """Grant the role's capabilities to the character (#2022).

    Writes capability ledger entries for each ``granted_capabilities`` entry.
    The existing ``_announce_capability_diff`` path (called by
    ``set_engaged_membership``) will announce the diff.
    """
    # Capabilities are tracked via the passive_capability_grants() handler,
    # which reads engaged roles. The capability diff announce already fires
    # in set_engaged_membership. This is a no-op stub for now — capabilities
    # granted via M2M are read through the engaged-role handler, not written
    # to a separate ledger. The _announce_capability_diff already surfaces them.
    # Future: if capabilities need explicit ObjectProperty rows, write them here.


def _revoke_role_granted_capabilities(membership: CharacterCovenantRole) -> None:
    """Revoke capabilities that were auto-granted by this role (#2022).

    Counterpart to _grant_role_granted_capabilities. No-op for now —
    capabilities are read through the engaged-role handler and drop
    automatically when engaged=False.
    """
    # No explicit rows to revoke — capabilities are derived from engaged state.


def _covenant_role_thread_level(sheet: CharacterSheet, role: CovenantRole) -> int:
    """Return the character's COVENANT_ROLE thread level for this role (#2022).

    Reads the character's Thread with target_kind=COVENANT_ROLE anchored to
    this role. Returns 0 if no such thread exists.
    """
    from world.magic.constants import TargetKind  # noqa: PLC0415
    from world.magic.models import Thread  # noqa: PLC0415

    thread = Thread.objects.filter(
        owner=sheet,
        target_kind=TargetKind.COVENANT_ROLE,
        target_covenant_role=role,
        retired_at__isnull=True,
    ).first()
    return thread.level if thread is not None else 0


@transaction.atomic
def clear_engaged_for_type(*, character_sheet: CharacterSheet, covenant_type: str) -> None:
    """Un-engage every engaged active membership of the given type for the character.

    Iterates and calls save() (rather than bulk update) so SharedMemoryModel's
    identity-map cache stays in sync for rows already held in memory.
    """
    rows = list(
        CharacterCovenantRole.objects.filter(
            character_sheet=character_sheet,
            covenant__covenant_type=covenant_type,
            engaged=True,
            left_at__isnull=True,
        )
    )
    if not rows:
        return
    before = set(character_sheet.character.threads.passive_capability_grants())
    for row in rows:
        row.engaged = False
        row.save(update_fields=["engaged"])
    character_sheet.character.covenant_roles.invalidate()
    _invalidate_role_caches(character_sheet)
    from world.magic.services.threads import recompute_max_health_with_threads  # noqa: PLC0415

    recompute_max_health_with_threads(character_sheet)
    after = set(character_sheet.character.threads.passive_capability_grants())
    from world.achievements.constants import AccessChangeSource  # noqa: PLC0415

    _announce_capability_diff(
        character_sheet, before, after, AccessChangeSource.COVENANT_ROLE_DISENGAGED
    )


def resolve_effective_role(*, character: Character, role: CovenantRole) -> CovenantRole:
    """Return the resonance-specialized sub-role for ``role`` (one-line shim over
    the shared specialization engine, #1578). Same callers, same result."""
    from world.magic.specialization.services import resolve_specialized_variant  # noqa: PLC0415

    resolved = resolve_specialized_variant(entity=role, character=character)
    return resolved if resolved is not None else role


def precedence_role_for_combat(character_sheet: CharacterSheet) -> CovenantRole | None:
    """Pick the single covenant role that governs combat for a character.

    Slice E precedence: when a character is engaged with both a Durance and a
    Battle covenant, the Battle role wins (it sets speed_rank / resolution
    order). Modifier bonuses still stack additively elsewhere
    (mechanics.covenant_role_bonus); this only chooses the one role attached to
    the CombatParticipant. At most one engaged PRIMARY role per type, so the
    result is deterministic. PRIMARY-only (#2641, Layer 1 — chassis): a
    secondary vow never governs combat resolution order.
    """

    engaged = character_sheet.character.covenant_roles.currently_engaged_primary_roles()
    if not engaged:
        return None
    for role in engaged:
        if role.covenant_type == CovenantType.BATTLE:
            return role
    return engaged[0]


@transaction.atomic
def create_covenant_via_session(*, session: RitualSession) -> Covenant:
    """Dispatched on FORMATION fire. Unpacks the session into create_covenant args.

    Slice A's `create_covenant` enforces ≥2 founders, role-type compatibility,
    and atomic membership creation. This wrapper only adapts shape: read
    session_kwargs for the scalars, walk ACCEPTED participants for their
    chosen COVENANT_ROLE references, and call through.

    Per spec §4.6: the .filter() on `participant.references` (related manager)
    is in-mutator iteration on a tightly-scoped per-row set, not a cached
    handler lookup — acceptable exception to spec §3.9.
    """

    name: str = session.session_kwargs.get("name", "")
    covenant_type: str = session.session_kwargs.get("covenant_type", "")
    sworn_objective: str = session.session_kwargs.get("sworn_objective", "")
    battle_binding: str = session.session_kwargs.get("battle_binding", "")
    if not name or not sworn_objective or covenant_type not in CovenantType.values:
        raise RequiredReferenceMissingError
    longest = Covenant._meta.get_field("name").max_length  # noqa: SLF001
    if longest is not None and len(name) > longest:
        raise CovenantNameTooLongError

    founders: list[CovenantFounder] = []
    participants = list(session.participants.filter(state=ParticipantState.ACCEPTED))
    for p in participants:
        ref = p.references.filter(kind=ReferenceKind.COVENANT_ROLE).first()
        if ref is None:
            raise RequiredReferenceMissingError
        # The session initiator (first participant = session.initiator) is the default leader.
        is_leader = p.character_sheet_id == session.initiator_id
        founders.append(
            CovenantFounder(
                character_sheet=p.character_sheet,
                role=ref.ref_covenant_role,
                is_leader=is_leader,
            )
        )
    try:
        return create_covenant(
            name=name,
            covenant_type=covenant_type,
            sworn_objective=sworn_objective,
            founders=founders,
            battle_binding=battle_binding,
        )
    except IntegrityError as e:
        # Translate the DB-level uniqueness violation to a typed,
        # user-safe exception. Other integrity errors get re-raised
        # so they aren't accidentally masked.
        if _COVENANT_NAME_UNIQUE_MARKER in str(e).lower():
            raise CovenantNameConflictError from e
        raise


def _assert_keeps_a_manager(covenant: Covenant, *, exclude_rank: CovenantRank) -> None:
    """Raise LastManagerRankError if the proposed change would leave zero active members
    holding a can_manage_ranks rank.

    ``exclude_rank`` is the rank being deleted or demoted: nobody on it counts. The covenant's
    row is locked first, so two changes at once are checked one after the other.
    """
    Covenant.objects.select_for_update().get(pk=covenant.pk)
    qs = CharacterCovenantRole.objects.filter(
        covenant=covenant,
        left_at__isnull=True,
        rank__can_manage_ranks=True,
    ).exclude(rank=exclude_rank)
    if not qs.exists():
        raise LastManagerRankError


def _assert_keeps_a_manager_excluding_membership(
    covenant: Covenant, exclude_membership_pk: int
) -> None:
    """Raise LastManagerRankError if removing the given membership would leave zero
    active members holding a can_manage_ranks rank.

    Used by leave_covenant and kick_member when somebody would remain, and by
    set_member_rank and transfer_top. Members on the same rank count. The covenant's row
    is locked first, so two changes at once are checked one after the other.
    """
    Covenant.objects.select_for_update().get(pk=covenant.pk)
    has_other_manager = (
        CharacterCovenantRole.objects.filter(
            covenant=covenant,
            left_at__isnull=True,
            rank__can_manage_ranks=True,
        )
        .exclude(pk=exclude_membership_pk)
        .exists()
    )
    if not has_other_manager:
        raise LastManagerRankError


@transaction.atomic
def create_rank(  # noqa: PLR0913
    *,
    covenant: Covenant,
    actor: CharacterCovenantRole,
    name: str,
    tier: int,
    can_invite: bool = False,
    can_kick: bool = False,
    can_manage_ranks: bool = False,
    can_lead_rituals: bool = False,
    can_request_gm: bool = False,
) -> CovenantRank:
    """Create a new rank in the covenant's ladder. Requires can_manage_ranks."""
    if not actor.rank.can_manage_ranks:
        raise NotAuthorizedToManageRanksError
    rank = CovenantRank.objects.create(
        covenant=covenant,
        name=name,
        tier=tier,
        can_invite=can_invite,
        can_kick=can_kick,
        can_manage_ranks=can_manage_ranks,
        can_lead_rituals=can_lead_rituals,
        can_request_gm=can_request_gm,
    )
    covenant.member_roster.invalidate()
    return rank


@transaction.atomic
def set_rank_capabilities(  # noqa: PLR0913
    *,
    rank: CovenantRank,
    actor: CharacterCovenantRole,
    can_invite: bool | None = None,
    can_kick: bool | None = None,
    can_manage_ranks: bool | None = None,
    can_lead_rituals: bool | None = None,
    can_request_gm: bool | None = None,
    name: str | None = None,
) -> CovenantRank:
    """Update the name and the capability flags of a rank. Requires can_manage_ranks.

    A new ``name`` sent with flags is written with them, so a refusal leaves both.

    Lock-out invariant: if demoting can_manage_ranks to False would leave no
    active member with a can_manage_ranks rank, raises LastManagerRankError.
    Every refusal comes before the rank is changed: a rollback does not put a
    cached row back (ADR-0008).
    """
    if not actor.rank.can_manage_ranks:
        raise NotAuthorizedToManageRanksError
    if can_manage_ranks is False:
        _assert_keeps_a_manager(rank.covenant, exclude_rank=rank)

    asked = {
        "name": name,
        "can_invite": can_invite,
        "can_kick": can_kick,
        "can_manage_ranks": can_manage_ranks,
        "can_lead_rituals": can_lead_rituals,
        "can_request_gm": can_request_gm,
    }
    changes = {field: value for field, value in asked.items() if value is not None}
    for field, value in changes.items():
        setattr(rank, field, value)
    if changes:
        rank.save(update_fields=list(changes))
    return rank


@transaction.atomic
def reorder_ranks(
    *,
    covenant: Covenant,
    actor: CharacterCovenantRole,
    ordered_rank_ids: list[int],
) -> list[CovenantRank]:
    """Rewrite tiers for the given ranks atomically and uniquely.

    ``ordered_rank_ids`` is a list of rank PKs in desired order (index 0 = top/tier 1).
    All PKs must belong to ``covenant``. Returns the updated ranks in order.
    Requires can_manage_ranks.
    """
    if not actor.rank.can_manage_ranks:
        raise NotAuthorizedToManageRanksError

    all_rank_ids = set(CovenantRank.objects.filter(covenant=covenant).values_list("pk", flat=True))
    provided_ids = set(ordered_rank_ids)
    if provided_ids != all_rank_ids:
        raise IncompleteRankReorderError

    ranks = list(CovenantRank.objects.filter(covenant=covenant, pk__in=ordered_rank_ids))
    rank_map = {r.pk: r for r in ranks}
    # Above every tier in use, not above the count: deleting a rank leaves a gap (#5794).
    highest = max(rank.tier for rank in ranks)

    # Assign unique temporary high-offset tiers first to avoid uniqueness conflicts mid-write.
    for idx, pk in enumerate(ordered_rank_ids):
        r = rank_map[pk]
        r.tier = highest + idx + 1
        r.save(update_fields=["tier"])

    # Now assign the real tiers.
    result = []
    for idx, pk in enumerate(ordered_rank_ids):
        r = rank_map[pk]
        r.tier = idx + 1
        r.save(update_fields=["tier"])
        result.append(r)

    covenant.member_roster.invalidate()
    return result


@transaction.atomic
def delete_rank(
    *,
    rank: CovenantRank,
    actor: CharacterCovenantRole | None,
    reassign_to: CovenantRank,
) -> None:
    """Delete a rank after moving every membership on it to ``reassign_to``.

    Ended memberships move too: a membership keeps its rank after the member leaves, and
    the database refuses to delete a rank that one still names.

    Requires can_manage_ranks. Lock-out invariant: if the deleted rank held the
    last can_manage_ranks members (and reassign_to does not have can_manage_ranks),
    raises LastManagerRankError.

    CrossCovenantRankError if ``reassign_to`` belongs to a different covenant.

    ``actor`` is None only when staff act in a covenant where nobody can manage ranks:
    there is no authority to check and no manager to lose.
    """
    if actor is not None and not actor.rank.can_manage_ranks:
        raise NotAuthorizedToManageRanksError
    if reassign_to.covenant_id != rank.covenant_id:
        raise CrossCovenantRankError

    # Check lock-out: exclude the rank being deleted if reassign_to doesn't manage.
    if actor is not None and not reassign_to.can_manage_ranks:
        _assert_keeps_a_manager(rank.covenant, exclude_rank=rank)

    # Saved one by one, not with a queryset update: a member held in memory reads the new
    # rank at once, and each save clears the row lists that name the member (ADR-0008).
    for membership in CharacterCovenantRole.objects.filter(rank=rank):
        membership.rank = reassign_to
        membership.save(update_fields=["rank"])

    rank.delete()
    rank.covenant.member_roster.invalidate()


@transaction.atomic
def assign_rank(
    *,
    membership: CharacterCovenantRole,
    actor: CharacterCovenantRole,
    rank: CovenantRank,
) -> CharacterCovenantRole:
    """Assign a new rank to a member. Requires can_manage_ranks.

    Raises CrossCovenantRankError if rank.covenant != membership.covenant.
    Lock-out invariant: moving the last manager to a non-manager rank raises
    LastManagerRankError.
    """
    if not actor.rank.can_manage_ranks:
        raise NotAuthorizedToManageRanksError
    return set_member_rank(membership=membership, rank=rank)


@transaction.atomic
def set_member_rank(
    *,
    membership: CharacterCovenantRole,
    rank: CovenantRank,
) -> CharacterCovenantRole:
    """Put a member on a rank of their own covenant; the write behind ``assign_rank``.

    Takes no actor: ``assign_rank`` checks the actor's authority first, and staff edit
    mode (#4229) calls this directly. The rank must be the membership's covenant's,
    and the last member who can manage ranks may not lose that power. Another member on
    the same rank counts as one who can.
    """
    if rank.covenant_id != membership.covenant_id:
        raise CrossCovenantRankError

    # Lock-out: if membership currently has manage cap and new rank doesn't,
    # ensure others still do.
    if membership.rank.can_manage_ranks and not rank.can_manage_ranks:
        _assert_keeps_a_manager_excluding_membership(membership.covenant, membership.pk)

    membership.rank = rank
    membership.save(update_fields=["rank"])
    membership.character_sheet.character.covenant_roles.invalidate()
    membership.covenant.member_roster.invalidate()
    return membership


@transaction.atomic
def transfer_top(
    *,
    covenant: Covenant,
    actor: CharacterCovenantRole,
    new_top_membership: CharacterCovenantRole,
) -> None:
    """Transfer the top rank (tier=1) from the actor to ``new_top_membership``.

    Requires can_manage_ranks. The actor is moved to the base rank (highest tier);
    new_top_membership is assigned the actor's current (top) rank.
    Raises CrossCovenantRankError if new_top_membership is in a different covenant, and
    LastManagerRankError when the last manager names themselves: they would end on the
    base rank. Every refusal comes before a row is changed.
    """
    if not actor.rank.can_manage_ranks:
        raise NotAuthorizedToManageRanksError
    if new_top_membership.covenant_id != covenant.pk:
        raise CrossCovenantRankError
    if new_top_membership.left_at is not None:
        raise CannotTransferToDepartedMemberError

    top_rank = actor.rank
    base = _base_rank(covenant)
    # Anybody else named takes the actor's managing rank, so a manager is always left.
    if new_top_membership.pk == actor.pk and not base.can_manage_ranks:
        _assert_keeps_a_manager_excluding_membership(covenant, actor.pk)

    # Move new_top_membership to the top rank.
    new_top_membership.rank = top_rank
    new_top_membership.save(update_fields=["rank"])
    new_top_membership.character_sheet.character.covenant_roles.invalidate()

    # Move actor to base rank.
    actor.rank = base
    actor.save(update_fields=["rank"])
    actor.character_sheet.character.covenant_roles.invalidate()

    covenant.member_roster.invalidate()


def recompute_covenant_level(*, covenant: Covenant) -> int | None:
    """Look up the covenant's current legend total, find the max satisfied
    threshold, and update Covenant.level if changed.

    Returns the new level when the stored level rose, or None when unchanged.
    Fires one NarrativeMessage to engaged members when the level rises.

    Assumes the caller has an open atomic block (all call sites are wrapped
    in @transaction.atomic: create_solo_deed, create_legend_event, spread_deed,
    spread_event). No nested decorator needed.
    """
    from world.covenants.models import CovenantLevelThreshold  # noqa: PLC0415
    from world.societies.services import get_covenant_legend_total  # noqa: PLC0415

    total = get_covenant_legend_total(covenant)
    new_level = (
        CovenantLevelThreshold.objects.filter(required_legend__lte=total)
        .order_by("-level")
        .values_list("level", flat=True)
        .first()
    ) or 1
    if new_level == covenant.level:
        return None
    covenant.level = new_level
    covenant.save(update_fields=["level"])
    _emit_level_change_message(covenant, new_level)
    return new_level


def _emit_level_change_message(covenant: Covenant, new_level: int) -> None:
    """Fire one NarrativeMessage to engaged members on level change.

    send_narrative_message takes CharacterSheet recipients directly — no
    walk through RosterTenure → AccountDB needed.
    """
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    # The covenant.memberships related manager is fine here — one-shot lookup
    # on level-up, not a hot path. Walking every membership through the
    # SharedMemoryModel identity map would add no measurable benefit.
    sheets = [
        m.character_sheet
        for m in covenant.memberships.filter(  # noqa: SHARED_MEMORY
            engaged=True, left_at__isnull=True
        ).select_related("character_sheet")
    ]
    if not sheets:
        return
    send_narrative_message(
        recipients=sheets,
        body=f"The Covenant '{covenant.name}' has reached level {new_level}.",
        category=NarrativeCategory.COVENANT,
    )


def _refuse_two_in_one_seat(memberships: set[CharacterCovenantRole]) -> None:
    """Raise when more than one of ``memberships`` holds a seat only one may be engaged in."""
    roles = [membership.covenant_role for membership in memberships]
    supreme = sum(role.command_tier == CommandTier.SUPREME for role in roles)
    champions = sum(role.is_champion_role for role in roles)
    if supreme > 1 or champions > 1:
        raise CommandSeatTakenError


@transaction.atomic
def rise_battle_covenant_via_session(*, session: RitualSession) -> Covenant:
    """Dispatched on a 'call the banners' rise ritual fire.

    Flips a dormant STANDING battle covenant to risen and engages the accepted
    participants who hold an active role there (Slice E). Mirrors
    create_covenant_via_session's session-unpacking shape.

    Only an active member may call the banners, the rule standing down has (#5034). It is
    checked here and not by a draft validator, so it holds whatever a stored Ritual names
    and for a member who leaves between the draft and the rite.
    """
    from world.covenants.constants import BattleBinding, CovenantType  # noqa: PLC0415
    from world.covenants.exceptions import (  # noqa: PLC0415
        CovenantNotDormantError,
        NotACovenantMemberError,
        NotAStandingBattleCovenantError,
    )
    from world.covenants.selectors import resolve_actor_membership  # noqa: PLC0415

    ref = session.references.filter(kind=ReferenceKind.COVENANT).first()
    if ref is None or ref.ref_covenant is None:
        raise RequiredReferenceMissingError
    covenant = ref.ref_covenant
    if resolve_actor_membership(covenant=covenant, character_sheets=[session.initiator]) is None:
        raise NotACovenantMemberError
    if (
        covenant.covenant_type != CovenantType.BATTLE
        or covenant.battle_binding != BattleBinding.STANDING
    ):
        raise NotAStandingBattleCovenantError
    if not covenant.is_dormant:
        raise CovenantNotDormantError
    active = CharacterCovenantRole.objects.filter(covenant=covenant, left_at__isnull=True)
    accepted = session.participants.filter(state=ParticipantState.ACCEPTED)
    rising = list(active.filter(character_sheet__in=accepted.values("character_sheet")))
    # Before anything is written: a rollback does not put a cached row back (ADR-0008).
    _refuse_two_in_one_seat({*rising, *active.filter(engaged=True)})
    covenant.is_dormant = False
    covenant.save(update_fields=["is_dormant"])
    for membership in rising:
        if style_refusal(membership) is None:
            set_engaged_membership(membership=membership)
    _emit_rise_message(covenant)
    from world.agriculture.services.provisioning import provision_army  # noqa: PLC0415

    provision_army(covenant)
    return covenant


@transaction.atomic
def stand_down_battle_covenant(*, covenant: Covenant) -> None:
    """Stand a STANDING battle covenant down to dormant; clear engagement."""
    from world.covenants.constants import BattleBinding, CovenantType  # noqa: PLC0415
    from world.covenants.exceptions import NotAStandingBattleCovenantError  # noqa: PLC0415

    if (
        covenant.covenant_type != CovenantType.BATTLE
        or covenant.battle_binding != BattleBinding.STANDING
    ):
        raise NotAStandingBattleCovenantError
    covenant.is_dormant = True
    covenant.save(update_fields=["is_dormant"])
    for membership in covenant.memberships.filter(  # noqa: SHARED_MEMORY
        engaged=True, left_at__isnull=True
    ).select_related("character_sheet"):
        clear_engaged_membership(membership=membership)
    covenant.provisioning_ratio = None
    covenant.save(update_fields=["provisioning_ratio"])


def _emit_rise_message(covenant: Covenant) -> None:
    """Fire one NarrativeMessage to engaged members when the banners are called."""
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    sheets = [
        m.character_sheet
        for m in covenant.memberships.filter(  # noqa: SHARED_MEMORY
            engaged=True, left_at__isnull=True
        ).select_related("character_sheet")
    ]
    if not sheets:
        return
    send_narrative_message(
        recipients=sheets,
        body=f"The banners are called. {covenant.name} rises to war once more.",
        category=NarrativeCategory.COVENANT,
    )


def evaluate_scene_engagement(
    *,
    character_sheet: CharacterSheet,
    room: ObjectDB,
    newcomer: Character | None = None,
) -> None:
    """Auto-engage a Durance covenant if co-presence prerequisites met, then
    fold the arriving character into any active rite in the room.

    Calls _auto_engage_durance + _auto_engage_court first (which may set the
    engaged membership), then fold_arrival_into_active_rites so both
    newly-engaged and already-engaged characters trigger the rite buff rescale
    on arrival.

    ``newcomer`` is the one whose arrival lights the vow, when that is not this character.
    Whoever has not noticed a hidden newcomer is told nothing of it (``_knows_of``), and nor is
    one whose vow may be lit by somebody hidden there (``_knows_company``).
    """
    newcomer = newcomer or character_sheet.character
    unsaid = not _knows_of(character_sheet, newcomer)
    _auto_engage_durance(character_sheet=character_sheet, room=room, unsaid=unsaid)
    _auto_engage_court(character_sheet=character_sheet, room=room, unsaid=unsaid)
    fold_arrival_into_active_rites(character_sheet=character_sheet, room=room, newcomer=newcomer)


def _knows_of(sheet: CharacterSheet, newcomer: Character) -> bool:
    """Whether ``sheet`` is the newcomer's own or has seen through what hides them."""
    from world.conditions.services import passes_concealment_check  # noqa: PLC0415

    return sheet.character == newcomer or passes_concealment_check(sheet.character, newcomer)


def _knows_company(membership: _CharacterCovenantRole, room: ObjectDB) -> bool:
    """Whether a word about the vow gives away nobody who is hidden in ``room``.

    A Durance vow burns with those who share it: its holder must have noticed one of them, where
    there are any. A Court vow also burns beside whoever its Court has an opinion of, so nobody
    there may be hidden from its holder.
    """
    sheet = membership.character_sheet
    if membership.covenant.covenant_type == CovenantType.DURANCE:
        company = _co_present_members(membership, room)
        return not company or any(_knows_of(sheet, mate) for mate in company)
    return all(_knows_of(sheet, each) for each in room.contents if each.character_sheet is not None)


def revalidate_engagements(
    *,
    character_sheet: CharacterSheet,
    room: ObjectDB,  # noqa: ARG001  # documents the revalidation context; can_engage_membership reads location from the character
    unseen_by: frozenset[int] = frozenset(),
    company_in: ObjectDB | None = None,
) -> None:
    """Re-check co-presence for all engaged covenant roles; dim vows that no longer hold.

    For each engaged CharacterCovenantRole, re-runs the matching
    ``can_engage_membership`` arm. On failure, clears the engagement (which
    recomputes max health with clamp-not-injure semantics and flushes cached
    handlers) and emits a notice to the affected character (#2051).

    COURT vows re-validate by their own arm (mission/regard predicates), so
    the master's business keeps them lit anywhere. BATTLE re-checks dormancy
    only. Auto-engage on next qualifying arrival already exists, so power
    relights the moment the covenant reunites — dark/light tracks presence,
    no new state, thrash is self-limiting (engage and dim both track the same
    co-presence fact). One who could not see the leaver (their pk is in ``unseen_by``) is told
    nothing, neither the notice nor what the vow no longer gives, so the dim does not say who
    left or when. ``company_in`` is the room whose company kept the vows lit, when the character
    has walked out of it or its scene has ended: one whose vow somebody hidden there may have
    kept lit (``_knows_company``) is told nothing either.
    """
    from world.covenants.handlers import can_engage_membership  # noqa: PLC0415

    roles = character_sheet.character.covenant_roles
    for membership in roles.active_memberships:
        if not membership.engaged:
            continue
        if can_engage_membership(membership):
            continue
        unsaid = character_sheet.character.pk in unseen_by or (
            company_in is not None and not _knows_company(membership, company_in)
        )
        clear_engaged_membership(membership=membership, unsaid=unsaid)
        if not unsaid:
            _emit_vow_dim_notice(membership)


def settle_vows(
    character: Character,
    source_location: ObjectDB | None,
    *,
    carried: Character | None = None,
    unseen_by: frozenset[int] = frozenset(),
) -> None:
    """Light and dim vows after ``character`` has changed rooms (#2051).

    Call it once, after a body she carries has arrived. Hers and the body's dim and then
    light where they stand now, so a vow that no longer holds frees its lane first. Those
    who were there first may light, and those they left behind may dim.
    ``unseen_by`` holds those left behind who could not see her leave: their vows dim with
    no message. The cached handler answers who has a vow, so an occupant with none costs
    no query.
    """
    room = character.location
    if room is not None:
        movers = [character]
        if carried is not None and carried.location == room:
            movers.append(carried)
        _settle_where_they_arrived(movers, room, left=source_location)

    if source_location is None or source_location == room:
        return
    for remaining in source_location.contents:
        remaining_sheet = remaining.character_sheet
        if remaining_sheet is None:
            continue
        if any(m.engaged for m in remaining_sheet.character.covenant_roles.active_memberships):
            revalidate_engagements(
                character_sheet=remaining_sheet, room=source_location, unseen_by=unseen_by
            )


def settle_vows_after_armor(character_sheet: CharacterSheet, gear_archetype: str) -> None:
    """Settle the wearer's vows when armor their style does not list goes on or off (#5967).

    They dim at once. When the last such piece is off, a Durance or Court vow lights again by
    itself, as on arriving in a room. A battle vow waits for its holder to engage it.
    """
    from world.covenants.style_fit import style_covers_armor  # noqa: PLC0415

    room = character_sheet.character.location
    if room is None or style_covers_armor(character_sheet.combat_style, [gear_archetype]):
        return
    revalidate_engagements(character_sheet=character_sheet, room=room)
    evaluate_scene_engagement(character_sheet=character_sheet, room=room)


def _starting_style_skill(character_sheet: CharacterSheet) -> int:
    """The rating a character's first fighting style starts at (#6214).

    "the distinctions they have for how much training they got should influence what their
    starting fighting style starts at" (owner, 2027-01-01). It starts where the Path's skill
    does and adds half the magic training points her distinctions gave her in creation, up to
    the most creation lets a skill hold.
    """
    from world.character_creation.constants import (  # noqa: PLC0415
        MAGIC_TRAINING_POINTS_TARGET,
        PATH_SKILL_START,
    )
    from world.character_creation.magic_writer import held_creation_points  # noqa: PLC0415
    from world.skills.models import SkillPointBudget  # noqa: PLC0415

    training = max(held_creation_points(character_sheet, MAGIC_TRAINING_POINTS_TARGET), 0)
    return min(
        PATH_SKILL_START + training // 2, SkillPointBudget.get_active_budget().max_skill_value
    )


def _move_style_skill(
    character_sheet: CharacterSheet, old: CombatStyle | None, new: CombatStyle
) -> None:
    """Start the first style's skill, or trade the two styles' ratings on a change (#6214).

    A trade leaves no starting skill behind in the old style, and keeps the rating she
    learned in the new one. A style with no skill of its own has nothing to start or trade.
    """
    from world.skills.services import set_skill_trait, skill_rating  # noqa: PLC0415
    from world.traits.models import TraitChangeSource  # noqa: PLC0415

    if new.skill is None or (old is not None and old.skill is None):
        return
    held = skill_rating(character_sheet, new.skill)
    if old is None:
        ratings = {new.skill: max(held, _starting_style_skill(character_sheet))}
    else:
        ratings = {new.skill: skill_rating(character_sheet, old.skill), old.skill: held}
        if ratings[new.skill] == held:
            return
    for skill, rating in ratings.items():
        # It is the skill creation would have given her, so a beta reset keeps it.
        set_skill_trait(character_sheet, skill, rating, TraitChangeSource.CHARACTER_CREATION)


@transaction.atomic
def choose_combat_style(character_sheet: CharacterSheet, style: CombatStyle) -> None:
    """Give a character the fighting style her player picked (#6214).

    Any style will do. A first pick is open at any level and starts the style's skill from her
    training; a change is open only below ``STYLE_SETTLES_AT_LEVEL`` and the skill moves with
    it. Any other style stays at whatever she learned in it, 0 at first. Her lit vows
    are asked again at once, since a vow gives nothing with a style that does not list it, and
    a mission that waits for the pick moves on.

    Raises:
        CombatStyleChoiceError: she is in a fight or a battle, or her style is settled.
    """
    from world.battles.round_context import resolve_battle_round_context  # noqa: PLC0415
    from world.combat.services.encounter.participant import running_fight_of  # noqa: PLC0415
    from world.missions.constants import ExternalAct  # noqa: PLC0415
    from world.missions.services.external_acts import notify_external_act  # noqa: PLC0415

    # Two picks at once would each start a skill.
    CharacterSheet.objects.select_for_update().filter(pk=character_sheet.pk).first()
    if character_sheet.combat_style_id == style.pk:
        return
    if (
        running_fight_of(character_sheet) is not None
        or resolve_battle_round_context(character_sheet) is not None
    ):
        raise StyleChoiceInFightError
    if (
        character_sheet.combat_style_id is not None
        and character_sheet.current_level >= STYLE_SETTLES_AT_LEVEL
    ):
        raise StyleSettledError
    _move_style_skill(character_sheet, character_sheet.combat_style, style)
    character_sheet.combat_style = style
    character_sheet.save(update_fields=["combat_style"])
    room = character_sheet.character.location
    revalidate_engagements(character_sheet=character_sheet, room=room)
    if room is not None:
        evaluate_scene_engagement(character_sheet=character_sheet, room=room)
    notify_external_act(character_sheet, ExternalAct.STYLE_CHOSEN)


def _settle_where_they_arrived(
    movers: list[Character], room: ObjectDB, *, left: ObjectDB | None
) -> None:
    """Dim then light each mover's vows, then the dark vows of those already there.

    A Durance vow lights for a mover who shares it. A Court vow may light for anybody the Court
    has an opinion of.
    """
    theirs: dict[int, Character] = {}
    for mover in movers:
        sheet = mover.character_sheet
        if sheet is None:
            continue
        revalidate_engagements(character_sheet=sheet, room=room, company_in=left)
        evaluate_scene_engagement(character_sheet=sheet, room=room)
        theirs.update((m.covenant_id, mover) for m in mover.covenant_roles.active_memberships)
    for other in room.contents:
        other_sheet = other.character_sheet
        if other_sheet is None or other in movers:
            continue
        dark = (
            m.covenant_id
            for m in other_sheet.character.covenant_roles.active_memberships
            if not m.engaged
            and (m.covenant_id in theirs or m.covenant.covenant_type == CovenantType.COURT)
        )
        if (covenant_id := next(dark, None)) is not None:
            evaluate_scene_engagement(
                character_sheet=other_sheet,
                room=room,
                newcomer=theirs.get(covenant_id, movers[0]),
            )


def _emit_vow_dim_notice(membership: CharacterCovenantRole) -> None:
    """Emit a notice to a character that their vow has dimmed (#2051).

    Goes to the affected character only; the room sees at most ambient flavor.
    """
    why = style_refusal(membership) or "The covenant is not with you."
    membership.character_sheet.character.msg(f"Your vow dims. {why}")


def _durance_lane_engaged(
    active: list[_CharacterCovenantRole],
    *,
    secondary: bool,
) -> bool:
    """True if the given Durance lane (primary/secondary) already has an engaged row."""
    return any(m.engaged and m.left_at is None and m.is_secondary is secondary for m in active)


def _durance_best_candidate(
    rows: list[_CharacterCovenantRole],
    *,
    room: ObjectDB,
    can_engage_membership: Callable[[_CharacterCovenantRole], bool],
) -> _CharacterCovenantRole | None:
    """Pick the most co-present engageable row from ``rows``; ties broken by covenant_id."""
    candidates: list[tuple[_CharacterCovenantRole, int]] = []
    for membership in rows:
        if not can_engage_membership(membership):
            continue
        co_present = len(_co_present_members(membership, room))
        if co_present > 0:
            candidates.append((membership, co_present))
    if not candidates:
        return None
    candidates.sort(key=lambda c: (-c[1], c[0].covenant_id))
    return candidates[0][0]


def _auto_engage_durance(
    *,
    character_sheet: CharacterSheet,
    room: ObjectDB,
    unsaid: bool,
) -> None:
    """Auto-engage Durance covenants if co-presence prerequisites are met.

    Two independent lane fills (#2992): the PRIMARY slot fills from CORE-standing
    memberships (existing behavior), then a vacant SECONDARY slot fills from
    MINOR-standing memberships. Manual engagement sticks per lane — a fill
    no-ops when that lane already has an engaged row for the Durance type.
    See Slice B spec §3.6, §4.10.
    """
    from world.covenants.handlers import can_engage_membership  # noqa: PLC0415

    active = list(
        character_sheet.character.covenant_roles.active_memberships_for_type(CovenantType.DURANCE)
    )

    if not _durance_lane_engaged(active, secondary=False):
        core_rows = [m for m in active if m.standing == MembershipStanding.CORE]
        chosen = _durance_best_candidate(
            core_rows, room=room, can_engage_membership=can_engage_membership
        )
        if chosen is not None:
            set_engaged_membership(
                membership=chosen, unsaid=unsaid or not _knows_company(chosen, room)
            )
            active = list(
                character_sheet.character.covenant_roles.active_memberships_for_type(
                    CovenantType.DURANCE
                )
            )
    if not _durance_lane_engaged(active, secondary=True):
        minor_rows = [m for m in active if m.standing == MembershipStanding.MINOR]
        while chosen := _durance_best_candidate(
            minor_rows, room=room, can_engage_membership=can_engage_membership
        ):
            # Nobody asked for this vow, so a refusal (the same role as the engaged primary, or
            # a deeper thread) leaves it dark, never stops what the character was doing, and
            # gives the next vow its turn.
            try:
                set_engaged_membership(
                    membership=chosen,
                    as_secondary=True,
                    unsaid=unsaid or not _knows_company(chosen, room),
                )
                break
            except CovenantError:
                minor_rows.remove(chosen)


def _auto_engage_court(
    *,
    character_sheet: CharacterSheet,
    room: ObjectDB,
    unsaid: bool,
) -> None:
    """Auto-engage a Court covenant the servant is "on the master's business" for.

    Unlike Durance, the gate is the active mission (see can_engage_membership),
    not co-presence — so no room ranking. Manual engagement sticks: this no-ops
    if the character is already engaged for the COURT type. Among multiple
    eligible Court memberships only one can be engaged per type (Slice A
    invariant); the lowest covenant_id wins for deterministic behaviour.
    """
    from world.covenants.handlers import can_engage_membership  # noqa: PLC0415

    if (
        character_sheet.character.covenant_roles.currently_engaged_for_type(CovenantType.COURT)
        is not None
    ):
        return  # manual sticks; auto never overrides
    eligible = [
        membership
        for membership in character_sheet.character.covenant_roles.active_memberships_for_type(
            CovenantType.COURT
        )
        if can_engage_membership(membership)
    ]
    if not eligible:
        return
    eligible.sort(key=lambda m: m.covenant_id)
    chosen = eligible[0]
    set_engaged_membership(membership=chosen, unsaid=unsaid or not _knows_company(chosen, room))


def _rescale_other_participants(
    instance: CovenantRiteInstance,
    *,
    character_sheet: CharacterSheet,
    new_severity: int,
) -> None:
    """Ratchet every OTHER existing participant's live buff up to ``new_severity``."""
    from world.conditions.services import (  # noqa: PLC0415
        advance_condition_severity,
        get_condition_instance,
    )

    other_records = instance.participant_records.exclude(
        character_sheet=character_sheet
    ).select_related("character_sheet", "granted_condition")
    for rec in other_records:
        live_inst = get_condition_instance(rec.character_sheet.character, rec.granted_condition)
        if live_inst is None:
            continue
        delta = new_severity - live_inst.severity
        if delta > 0:
            advance_condition_severity(live_inst, delta)


def _fold_arrival_into_covenant_rite(
    covenant_id: int,
    *,
    character_sheet: CharacterSheet,
    room: ObjectDB,
    newcomer: Character,
) -> None:
    """Fold this character into the covenant's active rite in ``room`` (if any).

    No-op when there is no active rite instance for this covenant in the room,
    or when the character is already a participant. Only participants who know of this character
    and of the ``newcomer`` (``evaluate_scene_engagement``) are told.
    """
    from world.conditions.services import apply_condition  # noqa: PLC0415
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    # Find an active rite instance for this covenant in this room.
    instance: CovenantRiteInstance | None = (
        CovenantRiteInstance.objects.filter(
            covenant_id=covenant_id,
            completed_at__isnull=True,
            combat_encounter__room=room,
        )
        .exclude(combat_encounter__status=RoundStatus.COMPLETED)
        .select_related("rite", "rite__granted_condition")
        .first()
    )
    if instance is None:
        return
    if instance.participants.filter(pk=character_sheet.pk).exists():
        return  # already a participant — no-op

    # --- FOLD IN ---
    # Resolve the newcomer's role and pick their role-specific package.
    newcomer_ccr = (
        CharacterCovenantRole.objects.filter(
            character_sheet=character_sheet,
            covenant_id=covenant_id,
            left_at__isnull=True,
        )
        .select_related("covenant_role")
        .first()
    )
    newcomer_role = newcomer_ccr.covenant_role if newcomer_ccr is not None else None
    covenant_obj = Covenant.objects.get(pk=covenant_id)
    newcomer_template = instance.rite.package_for(newcomer_role, covenant_obj.level)

    # Record the newcomer participant with their own template.
    CovenantRiteParticipant.objects.create(
        instance=instance,
        character_sheet=character_sheet,
        granted_condition=newcomer_template,
    )
    new_count = instance.participants.count()
    new_severity = instance.rite.severity_for(present_count=new_count)

    # Apply the buff to the newcomer.
    apply_condition(
        character_sheet.character,
        newcomer_template,
        severity=new_severity,
        duration_rounds=instance.rite.duration_rounds,
        source_description="covenant rite",
    )

    # Rescale every OTHER existing participant's live buff upward if needed.
    _rescale_other_participants(
        instance, character_sheet=character_sheet, new_severity=new_severity
    )

    # Emit dramatic NarrativeMessage to the current participants.
    told = [
        sheet
        for sheet in instance.participants.all()
        if _knows_of(sheet, newcomer) and _knows_of(sheet, character_sheet.character)
    ]
    if not told:
        return
    send_narrative_message(
        recipients=told,
        body=(
            f"{sworn_name(covenant_obj, character_sheet)} arrives. "
            "The covenant's oath grows stronger."
        ),
        category=NarrativeCategory.COVENANT,
    )


def fold_arrival_into_active_rites(
    *,
    character_sheet: CharacterSheet,
    room: ObjectDB,
    newcomer: Character | None = None,
) -> None:
    """When an engaged member arrives in a room with an active CovenantRiteInstance,
    fold them in: grant the buff, rescale all current participants to the new
    severity (ratchet-up only), and emit a dramatic NarrativeMessage.

    Atomic. Safe to call even if the character is not a member of any covenant
    or there is no active rite — both paths are no-ops. Every arrival passes here, so
    the cached handler answers whether there is an engaged vow, with no query.
    """
    engaged_covenants = sorted(
        {
            membership.covenant_id
            for membership in character_sheet.character.covenant_roles.active_memberships
            if membership.engaged
        }
    )
    if not engaged_covenants:
        return

    with transaction.atomic():
        for covenant_id in engaged_covenants:
            _fold_arrival_into_covenant_rite(
                covenant_id,
                character_sheet=character_sheet,
                room=room,
                newcomer=newcomer or character_sheet.character,
            )


def _co_present_members(membership: _CharacterCovenantRole, room: ObjectDB) -> list[Character]:
    """The other active members of ``membership.covenant`` in ``room``.

    Uses cached handlers per project rule (spec §3.9): no ``.filter()`` on related managers.
    """
    return [
        obj
        for obj in room.contents
        if obj.character_sheet is not None
        and obj.character_sheet != membership.character_sheet
        and obj.character_sheet.character.covenant_roles.currently_held_role_in(membership.covenant)
        is not None
    ]


def covenant_members_present(*, covenant: Covenant, room: ObjectDB) -> list[CharacterSheet]:
    """CharacterSheets of active `covenant` members present in `room`.

    Builds the active-member set from the DB once, then walks room.contents —
    no per-object queries. The ≥N test is len(covenant_members_present(...)).
    Active means left_at__isnull=True; the engaged flag is not considered here.
    """
    active_sheet_ids = set(
        covenant.memberships.filter(left_at__isnull=True).values_list(
            "character_sheet_id", flat=True
        )
    )
    present: list[CharacterSheet] = []
    for obj in room.contents:
        sheet = obj.character_sheet
        if sheet is not None and sheet.pk in active_sheet_ids:
            present.append(sheet)
    return present


def assert_initiator_can_induct(*, session: RitualSession) -> None:
    """Draft-time gate for INDUCTION rituals: the initiator must hold a can_invite
    rank in the target covenant. Dispatched via Ritual.draft_validator_path from
    draft_session. Reads the session-level COVENANT reference exactly like
    induct_member_via_session (the fire handler) does.

    An induction takes in one person, so a second invited face that is no full member's is
    refused too (#5765). Members are told by the face they swore under: one invited under a
    mask counts as new, and the answer says nothing about who wears it.
    """
    target_ref = session.references.filter(
        participant__isnull=True,
        kind=ReferenceKind.COVENANT,
    ).first()
    if target_ref is None or target_ref.ref_covenant is None:
        raise SessionTargetMissingError
    if not can_invite_to_covenant(target_ref.ref_covenant, character_sheet=session.initiator):
        raise NotAuthorizedToInviteError
    new_faces = session.participants.exclude(character_sheet=session.initiator).exclude(
        persona__in=_full_members(target_ref.ref_covenant).values("sworn_as")
    )
    if new_faces.count() > 1:
        raise OneInductionAtATimeError


def _full_members(covenant: Covenant) -> QuerySet[CharacterCovenantRole]:
    """The covenant's active CORE memberships; a MINOR member can still be inducted."""
    return CharacterCovenantRole.objects.filter(
        covenant=covenant, left_at__isnull=True, standing=MembershipStanding.CORE
    )


def _find_induction_candidate(
    session: RitualSession,
    covenant: Covenant,
) -> tuple[RitualSessionParticipant | None, CovenantRole | None]:
    """The ACCEPTED participant with a COVENANT_ROLE ref to induct, and their chosen role.

    A full member is just vouching, and may have a role reference too, since the page asks
    everyone who was invited for one (#5765). They are returned only when nobody else picked a
    role, for the caller to refuse. ``(None, None)`` when nobody did.
    """
    members = set(_full_members(covenant).values_list("character_sheet_id", flat=True))
    vouching: tuple[RitualSessionParticipant | None, CovenantRole | None] = (None, None)
    for p in session.participants.filter(state=ParticipantState.ACCEPTED).order_by("pk"):
        role_ref = p.references.filter(kind=ReferenceKind.COVENANT_ROLE).first()
        if role_ref is None:
            continue
        if p.character_sheet_id not in members:
            return p, role_ref.ref_covenant_role
        vouching = (p, role_ref.ref_covenant_role)
    return vouching


def _resolve_induction_membership(
    *,
    existing: CharacterCovenantRole | None,
    standing: str,
    target_covenant: Covenant,
    candidate_participant: RitualSessionParticipant,
    chosen_role: CovenantRole,
) -> CharacterCovenantRole:
    """Upgrade an existing MINOR row to CORE via ``swear_core``, or add a new membership.

    An existing MINOR row for this candidate/covenant upgrades in place via
    swear_core rather than creating a second row (which would trip the
    active-uniqueness constraint) — but ONLY when the session actually
    requested CORE. Re-inducting with standing="minor" while already MINOR
    must honor that pick as a no-op: it must not force-promote to CORE and
    must not re-run swear_core's level-band gate (a spurious VowGateError
    for a guest who never asked to be fully sworn in).
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    if existing is not None and existing.standing == MembershipStanding.MINOR:
        if standing == MembershipStanding.CORE:
            swear_core(membership=existing)
        return existing
    if existing is not None:
        raise AlreadyCovenantMemberError
    # The face is read at fire, not stored on the session (#4208): the candidate
    # swears under whatever face they are presenting when the rite completes.
    # RitualSessionParticipant stays sheet-keyed.
    candidate_sheet = candidate_participant.character_sheet
    return add_member(
        covenant=target_covenant,
        character_sheet=candidate_sheet,
        role=chosen_role,
        standing=standing,
        sworn_as=active_persona_for_sheet(candidate_sheet),
    )


@transaction.atomic
def induct_member_via_session(*, session: RitualSession) -> CharacterCovenantRole:
    """Dispatched on INDUCTION fire. Unpacks the session into add_member args.

    Walks the session-level COVENANT reference to get the target covenant,
    then finds the candidate — the ACCEPTED participant with a COVENANT_ROLE
    reference who is not a full member yet. Full members are just vouching.

    Re-inducting an existing MINOR row upgrades it to CORE via ``swear_core``
    only when the session's ``standing`` selection is CORE; selecting MINOR
    again against an already-MINOR row is a no-op that returns the existing
    row unchanged (#2992 — the initiator's standing pick is authoritative,
    never force-promoted).

    Per spec §4.6: the .filter() on `session.references` / `participant.references`
    (related managers) is in-mutator iteration on tightly-scoped per-row sets,
    not a cached handler lookup — acceptable exception to spec §3.9.
    """
    target_ref = session.references.filter(
        participant__isnull=True,
        kind=ReferenceKind.COVENANT,
    ).first()
    if target_ref is None or target_ref.ref_covenant is None:
        raise SessionTargetMissingError
    target_covenant = target_ref.ref_covenant

    candidate_participant, chosen_role = _find_induction_candidate(session, target_covenant)
    if candidate_participant is None or chosen_role is None:
        raise RequiredReferenceMissingError

    # #2992 — session-level standing pick (session_kwargs values are plain strings;
    # MembershipStanding compares equal to its str values). MINOR is DURANCE-only —
    # guarded right here, before any add/upgrade logic runs.
    standing = session.session_kwargs.get("standing", MembershipStanding.CORE)

    not_durance = target_covenant.covenant_type != CovenantType.DURANCE
    if standing == MembershipStanding.MINOR and not_durance:
        raise MinorStandingDuranceOnlyError

    # An existing MINOR row for this candidate/covenant upgrades in place via
    # swear_core (see _resolve_induction_membership) rather than creating a
    # second row (which would trip the active-uniqueness constraint).
    existing = CharacterCovenantRole.objects.filter(
        character_sheet=candidate_participant.character_sheet,
        covenant=target_covenant,
        left_at__isnull=True,
    ).first()
    membership = _resolve_induction_membership(
        existing=existing,
        standing=standing,
        target_covenant=target_covenant,
        candidate_participant=candidate_participant,
        chosen_role=chosen_role,
    )

    # COURT post-step (#1589): swearing into a Court is a fealty ceremony — the
    # induction also binds a CourtPact whose pull-cap the master grants (read
    # from the candidate participant's kwargs, mirroring mentorship's role read),
    # then a servant-centred fealty narration is emitted.
    if target_covenant.covenant_type == CovenantType.COURT:
        servant_sheet = candidate_participant.character_sheet
        granted_pull_cap = candidate_participant.participant_kwargs.get("granted_pull_cap", 0)
        swear_court_pact(
            covenant=target_covenant,
            servant_sheet=servant_sheet,
            granted_pull_cap=granted_pull_cap,
        )
        _emit_court_fealty_message(target_covenant, servant_sheet)

    # #1035 external-act beat: cheap-guarded, failure-isolated via notify_external_act
    # (ADR-0112) — isolation from induct_member_via_session's own @transaction.atomic
    # block now lives in that shared wrapper. Fires only for a newly-created CORE
    # membership (#2992) — the upgrade path's act already fired from swear_core
    # itself, and a MINOR join is not a full swearing.
    if existing is None and membership.standing == MembershipStanding.CORE:
        from world.missions.constants import ExternalAct  # noqa: PLC0415
        from world.missions.services.external_acts import notify_external_act  # noqa: PLC0415

        notify_external_act(candidate_participant.character_sheet, ExternalAct.COVENANT_SWORN)

    return membership


def _emit_court_fealty_message(covenant: Covenant, servant_sheet: CharacterSheet) -> None:
    """Fire one servant-centred NarrativeMessage when a servant swears fealty.

    The SERVANT's act is the focal beat — they are the grammatical subject —
    while the Court (and its master) is the backdrop they swear to (#1589).
    """
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    recipients = covenant.member_roster.active_character_sheets
    if not recipients:
        return
    servant_name = sworn_name(covenant, servant_sheet)
    send_narrative_message(
        recipients=recipients,
        body=f"{servant_name} kneels and swears fealty to the Court of {covenant.name}.",
        category=NarrativeCategory.COVENANT,
    )


@transaction.atomic
def complete_rites_for_encounter(*, encounter: CombatEncounter) -> None:
    """Sweep covenant rite buffs when a combat encounter ends.

    For each active CovenantRiteInstance tied to `encounter`, removes the
    granted_condition buff from every participant and stamps completed_at.

    Idempotent: instances already completed (completed_at is set) are
    excluded by the filter and will not be processed again.
    """
    from world.conditions.services import remove_condition  # noqa: PLC0415

    active_instances = list(
        CovenantRiteInstance.objects.filter(
            combat_encounter=encounter,
            completed_at__isnull=True,
        )
    )
    for instance in active_instances:
        for rec in instance.participant_records.select_related(
            "character_sheet", "granted_condition"
        ):
            remove_condition(rec.character_sheet.character, rec.granted_condition)
        instance.completed_at = timezone.now()
        instance.save(update_fields=["completed_at"])


@transaction.atomic
def perform_covenant_rite(*, session: RitualSession) -> CovenantRiteInstance:
    """Dispatched on fire of a RitualSession whose Ritual has a CovenantRite sidecar.

    Activation gate (all checked before any writes):
    1. Covenant ref present on the session.
    2. Covenant level ≥ rite.min_covenant_level.
    3. Active CombatEncounter present in the initiator's room.
    4. At least rite.min_members_present active members in the room.

    On success, creates a CovenantRiteInstance, sets participants, applies the
    scaled condition buff to each via bulk_apply_conditions, and emits a
    NarrativeMessage. Returns the new CovenantRiteInstance.
    """
    from world.combat.models import CombatEncounter  # noqa: PLC0415
    from world.conditions.services import bulk_apply_conditions  # noqa: PLC0415
    from world.conditions.types import BulkConditionApplication  # noqa: PLC0415
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    # 1. Resolve the CovenantRite sidecar from the session's ritual.
    rite: CovenantRite = session.ritual.covenant_rite

    # 2. Resolve the covenant from the session-level COVENANT reference.
    ref = session.references.filter(kind=ReferenceKind.COVENANT).first()
    if ref is None:
        raise CovenantRiteError
    covenant: Covenant = ref.ref_covenant

    # 3. Resolve room from initiator.
    room = session.initiator.character.db_location
    if room is None:
        raise NoActiveBattleError

    # 4a. Gate: covenant level.
    if covenant.level < rite.min_covenant_level:
        raise CovenantLevelTooLowError

    # 4b. Gate: active combat encounter in room.
    encounter = (
        CombatEncounter.objects.filter(room=room)
        .exclude(status=RoundStatus.COMPLETED)
        .order_by("-id")
        .first()
    )
    if encounter is None:
        raise NoActiveBattleError

    # 4c. Gate: enough active covenant members present.
    beneficiaries = covenant_members_present(covenant=covenant, room=room)
    if len(beneficiaries) < rite.min_members_present:
        raise NotEnoughMembersPresentError

    # 5. Compute scaled severity.
    severity = rite.severity_for(present_count=len(beneficiaries))

    # 6. Create instance, record per-participant condition, and apply buffs.
    instance = CovenantRiteInstance.objects.create(
        rite=rite,
        covenant=covenant,
        scene=encounter.scene,
        combat_encounter=encounter,
    )
    role_by_sheet = {
        m.character_sheet_id: m.covenant_role
        for m in CharacterCovenantRole.objects.filter(
            character_sheet__in=[s.pk for s in beneficiaries],
            covenant=covenant,
            left_at__isnull=True,
        ).select_related("covenant_role")
    }
    applications = []
    for s in beneficiaries:
        template = rite.package_for(role_by_sheet[s.pk], covenant.level)
        CovenantRiteParticipant.objects.create(
            instance=instance, character_sheet=s, granted_condition=template
        )
        applications.append(
            BulkConditionApplication(
                target=s.character,
                template=template,
                severity=severity,
                duration_rounds=rite.duration_rounds,
            )
        )

    # 7. Apply the buff to each beneficiary.
    bulk_apply_conditions(applications, source_description="covenant rite")

    # 8. Emit drama.
    send_narrative_message(
        recipients=beneficiaries,
        body="The covenant reaffirms its oath. Power surges through everyone gathered.",
        category=NarrativeCategory.COVENANT,
    )

    return instance


def get_mentor_bond_config() -> MentorBondConfig:
    """Return the seeded MentorBondConfig singleton (#1165).

    Uses cached_singleton() — never get_or_create — because this is authored
    content; a fabricated row would silently break bond-scaling resolution.
    DoesNotExist propagates loudly. Mirrors get_flee_config.
    """
    config = MentorBondConfig.objects.cached_singleton()
    if config is None:
        raise MentorBondConfig.DoesNotExist
    return config


def get_court_grant_config() -> CourtGrantConfig:
    """Get-or-create the Court grant negotiation config singleton (pk=1)."""
    with transaction.atomic():
        cfg, _ = CourtGrantConfig.objects.get_or_create(pk=1)
        return cfg


@transaction.atomic
def establish_mentor_bond_via_session(*, session: RitualSession) -> MentorBond:
    """Dispatched on Mentor's Vow BILATERAL fire. Wraps establish_mentor_bond.

    Reads the session-level COVENANT reference to get the target covenant.
    Of the two ACCEPTED participants the higher level is the mentor, whoever began the vow
    (#5765). Delegates to establish_mentor_bond.

    Per spec §4.6: the .filter() calls on session.references and
    session.participants (related managers) are in-mutator iteration on
    tightly-scoped per-row sets — acceptable exception to spec §3.9.
    """
    from world.covenants.mentorship import establish_mentor_bond  # noqa: PLC0415
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )

    covenant_ref = session.references.filter(
        participant__isnull=True,
        kind=ReferenceKind.COVENANT,
    ).first()
    if covenant_ref is None or covenant_ref.ref_covenant is None:
        raise SessionTargetMissingError

    covenant = covenant_ref.ref_covenant

    accepted = list(session.participants.filter(state=ParticipantState.ACCEPTED))
    # A tie never makes a bond: exactly one of the two is outside the covenant's level band.
    accepted.sort(key=lambda p: get_character_path_level(p.character_sheet.character), reverse=True)
    mentor, sidekick = accepted

    bond: MentorBond = establish_mentor_bond(
        covenant=covenant,
        mentor_sheet=mentor.character_sheet,
        sidekick_sheet=sidekick.character_sheet,
    )
    return bond


# =============================================================================
# Court Pact services (#1589)
# =============================================================================


@transaction.atomic
def swear_court_pact(
    *,
    covenant: Covenant,
    servant_sheet: CharacterSheet,
    granted_pull_cap: int,
) -> CourtPact:
    """Create an active CourtPact binding servant_sheet to covenant.

    Raises CourtPactExistsError if an active pact already exists for the pair.
    The pre-check is a fast path; the DB constraint ``uniq_court_pact_active``
    acts as a race-safe backstop via IntegrityError catch.
    """
    if CourtPact.objects.filter(
        covenant=covenant,
        servant_sheet=servant_sheet,
        released_at__isnull=True,
    ).exists():
        raise CourtPactExistsError
    try:
        with transaction.atomic():
            return CourtPact.objects.create(
                covenant=covenant,
                servant_sheet=servant_sheet,
                granted_pull_cap=granted_pull_cap,
            )
    except IntegrityError as exc:
        raise CourtPactExistsError from exc


def release_court_pact(*, pact: CourtPact) -> None:
    """Soft-release an active CourtPact by setting released_at to now."""
    pact.released_at = timezone.now()
    pact.save(update_fields=["released_at"])


def _release_court_pact_on_departure(*, covenant: Covenant, servant_sheet: CharacterSheet) -> None:
    """Release a departing servant's active CourtPact, if any (#1589).

    No-op unless the covenant is a COURT and the servant holds an active pact.
    Releasing on departure lets a returning servant be re-inducted (re-sworn)
    without tripping ``CourtPactExistsError`` against a stale active pact.
    """

    if covenant.covenant_type != CovenantType.COURT:
        return
    pact = active_court_pact_for(covenant=covenant, servant_sheet=servant_sheet)
    if pact is not None:
        release_court_pact(pact=pact)


def active_court_pact_for(
    *,
    covenant: Covenant,
    servant_sheet: CharacterSheet,
) -> CourtPact | None:
    """Return the single active CourtPact for (covenant, servant_sheet), or None."""
    return CourtPact.objects.filter(
        covenant=covenant,
        servant_sheet=servant_sheet,
        released_at__isnull=True,
    ).first()
