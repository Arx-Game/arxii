"""GM system service functions for tables and memberships."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
import logging
import secrets
from typing import TYPE_CHECKING, Any, cast

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from world.gm.constants import (
    GM_LEVEL_ORDER,
    GMLevel,
    GMTableStatus,
    TableRequestKind,
    TableRequestStatus,
    gm_level_index,
)
from world.gm.models import (
    AreaBuildGrant,
    CatalogSuggestion,
    CheckTypeSituationFit,
    ConsequencePoolGuide,
    GMLevelCap,
    GMLevelChange,
    GMProfile,
    GMRewardConfig,
    GMRosterInvite,
    GMSummonOffer,
    GMTable,
    GMTableMembership,
    GMWeeklyRewardTracker,
    SituationDifficultyGuide,
    SituationKind,
    TableUpdateRequest,
)
from world.gm.types import (
    CategoryFeedback,
    DiscoveryResult,
    GMAttention,
    GMEvidenceSummary,
    KindResult,
)
from world.mechanics.models import ChallengeTemplate, SituationTemplate
from world.scenes.constants import PersonaType
from world.scenes.models import Persona
from world.societies.constants import RenownRisk

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.accounts.models import AccountDB

    from evennia_extensions.models import PlayerData, RoomProfile
    from world.areas.models import Area
    from world.character_sheets.models import CharacterSheet
    from world.distinctions.models import CharacterDistinction, Distinction
    from world.progression.models import XPTransaction
    from world.roster.models import RosterEntry
    from world.roster.models.applications import RosterApplication
    from world.scenes.models import Scene
    from world.stories.models import Story

DEFAULT_INVITE_DURATION_DAYS = 30
FIND_RESULT_LIMIT = 15
CHECK_LEVEL_REFUSAL = "Level {level} is above the limit of {limit} for this GM rank."

logger = logging.getLogger(__name__)


def cap_for_profile(profile: GMProfile) -> GMLevelCap | None:
    """The ``GMLevelCap`` row for ``profile.level``, or None when unseeded.

    Single lookup shared by ``gm_max_risk`` and the stories authoring gates
    (``_gm_allows_custom_stakes``, ``_gm_allows_global_scope``) so a caller
    with a resolved ``GMProfile`` in hand does one query, not a re-derivation
    of the same level->cap lookup at each call site (#3562).
    """
    try:
        return GMLevelCap.objects.get(level=profile.level)
    except GMLevelCap.DoesNotExist:
        return None


def gm_max_risk(user) -> str:
    """RenownRisk ceiling for a non-staff author: their GMLevelCap.max_beat_risk.

    No GMProfile or no cap row -> RenownRisk.NONE. Moved from
    ``world.stories.serializers._gm_max_risk`` (#3565) so the missions
    authoring permission layer (``world.missions.permissions``) can share it
    without stories importing missions or vice versa -- this is the neutral
    GM-tier home both sides depend on.
    """
    try:
        gm_profile = user.gm_profile
    except GMProfile.DoesNotExist:
        return RenownRisk.NONE
    cap = cap_for_profile(gm_profile)
    return cap.max_beat_risk if cap else RenownRisk.NONE


def gm_max_impact_tier(user) -> str:
    """Widest scope a non-staff author may tell: their GMLevelCap.max_impact_tier (#4599).

    No GMProfile or no cap row -> Personal, the narrowest step: a GM nobody has levelled
    tells nothing wider than the characters' own lives (rule 30).
    """
    from world.societies.constants import ImpactTier  # noqa: PLC0415

    try:
        gm_profile = user.gm_profile
    except GMProfile.DoesNotExist:
        return ImpactTier.PERSONAL.value
    cap = cap_for_profile(gm_profile)
    return cap.max_impact_tier if cap else ImpactTier.PERSONAL.value


def danger_problem(user, risk: str) -> str | None:
    """Why ``user`` may not set or declare danger at ``risk``, or None when they may (#4599).

    Staff are uncapped, and no danger is always allowed. Everything a GM sets that prices
    Legend asks here (declared danger on the web and telnet, an encounter's risk), so the
    doors cannot drift apart.
    """
    if risk == RenownRisk.NONE or user is None or user.is_staff:
        return None
    cap = gm_max_risk(user)
    if RenownRisk.values.index(risk) > RenownRisk.values.index(cap):
        return f"A GM's level does not permit danger above {cap}. Danger up to {cap} is allowed."
    return None


def impact_tier_problem(user, tier: str) -> str | None:
    """Why ``user`` may not tell a story of scope ``tier``, or None when they may (#4599).

    Staff are uncapped. Every door that sets a story's scope (the web serializer and the
    telnet command) asks here, so the two cannot drift apart.
    """
    from world.societies.constants import impact_tier_rank  # noqa: PLC0415

    if user is None or user.is_staff:
        return None
    cap = gm_max_impact_tier(user)
    if impact_tier_rank(tier) > impact_tier_rank(cap):
        return (
            f"A GM's level does not permit stories wider than {cap}. "
            f"Stories up to {cap} are allowed."
        )
    return None


def gm_max_check_level(user) -> int:
    """Highest check level a non-staff GM may set: their GMLevelCap.max_check_level.

    No GMProfile or no cap row -> 1, the level a check has when none is declared (#5405).
    """
    try:
        gm_profile = user.gm_profile
    except GMProfile.DoesNotExist:
        return 1
    cap = cap_for_profile(gm_profile)
    return cap.max_check_level if cap else 1


def check_level_refusal(user, level: int | None) -> str | None:
    """Why ``user`` may not set ``level``, or None when they may (#5405).

    Staff have no limit, and clearing a level (None) is never above one. No account (``user``
    None) is held to 1. The one validator for a scene's level, a beat's target level, a typed
    opponent level, a mission's lowest level and a listener post's level.
    """
    if level is None or (user is not None and user.is_staff):
        return None
    limit = 1 if user is None else gm_max_check_level(user)
    if level <= limit:
        return None
    return CHECK_LEVEL_REFUSAL.format(level=level, limit=limit)


def touch_gm_activity(gm_profile: GMProfile) -> None:
    """Stamp ``GMProfile.last_active_at`` to now (#2004).

    Single seam (no signal, ADR-0009) called from every GM-verb service so a
    GM's activity is tracked for idle-table detection. Idempotent and cheap
    (one ``update_fields`` write); safe to call repeatedly.
    """
    gm_profile.last_active_at = timezone.now()
    gm_profile.save(update_fields=["last_active_at"])


def played_sheet_ids(user: AbstractBaseUser | AnonymousUser) -> QuerySet[RosterEntry]:
    """The sheet ids of the characters ``user`` plays now, as a lazy subquery (#5288).

    A GM table belongs to the account, so every character the account plays through a
    roster tenure (an active NPC loan counts) is a table member's character, whether or
    not anyone is logged in as it. ``db_account`` is not read: Evennia clears it when a
    character is unpuppeted. An anonymous user plays nothing. The one "which characters
    does this account play" subquery: stories' permissions, feedback and GM rewards read it.
    """
    from world.roster.models import RosterEntry  # noqa: PLC0415

    if not user.is_authenticated:
        return RosterEntry.objects.none().values("character_sheet_id")
    return RosterEntry.objects.playable_by(cast(Any, user)).values("character_sheet_id")


def get_notification_target_for_gm(gm_profile: GMProfile) -> CharacterSheet | None:
    """Resolve the CharacterSheet to use as the notification recipient for a GM.

    Walks GMProfile -> account -> the character that account has selected -> its
    CharacterSheet (via the sheet_data OneToOne reverse relation).

    Returns None if the GM's account has no selected character, so callers can skip
    the notification gracefully.
    """
    from world.roster.services.selection import selected_character  # noqa: PLC0415

    # A GM account has no designated character, so notices go to the character it has
    # selected (#5288), whether or not anyone is logged in as it.
    character = selected_character(gm_profile.account)
    if character is None:
        return None
    return character.sheet_data


TEMPORARY_PERSONA_REJECTION = (
    "A temporary persona cannot join a GM table — use a primary or established persona."
)


# ---------------------------------------------------------------------------
# Area build warrants (#3477) — non-staff world-builder access.
# ---------------------------------------------------------------------------


def has_build_warrant(account: AccountDB | None, *, area: Area, level: int) -> bool:
    """Whether ``account`` may build-author at ``level`` within ``area``'s subtree.

    Staff bypass unconditionally. Otherwise requires an ``AreaBuildGrant``
    whose ``area`` is ``area`` itself or one of its ``AreaClosure`` ancestors
    (subtree descent), with ``max_level`` at or above ``level``.

    The direct-area match (``grant.area == area``) is checked first and never
    touches ``AreaClosure`` — the common non-descent case stays off the
    materialized view entirely. The closure walk only
    runs when the account holds at least one sufficiently-levelled grant that
    didn't match directly, so a plain "no grant at all" refusal is also
    matview-free.
    """
    from core_management.permissions import is_staff_observer  # noqa: PLC0415
    from world.areas.models import AreaClosure  # noqa: PLC0415

    if is_staff_observer(account):
        return True
    if account is None:
        return False

    grants = AreaBuildGrant.objects.filter(account=account, max_level__gte=level)
    if not grants.exists():
        return False
    if grants.filter(area=area).exists():
        return True

    ancestor_ids = AreaClosure.objects.filter(descendant_id=area.pk).values_list(
        "ancestor_id", flat=True
    )
    return grants.filter(area_id__in=ancestor_ids).exists()


def has_room_budget_capacity(
    account: AccountDB | None, *, area: Area, rooms_needed: int = 1
) -> bool:
    """Whether digging ``rooms_needed`` more room(s) under ``area`` fits some
    covering grant's ``room_budget`` — the warrant's third question (#3477
    spec §3), enforced by ``BuildWarrantPrerequisite`` on the room-creating
    verbs only.

    A budget caps the TOTAL rooms in the grant's subtree, deliberately
    creator-agnostic: rooms carry no creator attribution column, grantors
    size budgets against the subtree they hand over, and the permit phase
    anchors each grant to a fresh subtree where total == the build. A
    ``room_budget`` of ``None`` is uncounted; any covering grant with
    capacity (or no cap) suffices when several are layered.

    ``areas_areaclosure`` is absent on the SQLite fast tier (same known gap
    ``builder_views`` degrades around; CI's PG parity is the gate) — on a
    closure failure this degrades to direct-area coverage and direct-area
    room counts.
    """
    from django.db import OperationalError  # noqa: PLC0415

    from core_management.permissions import is_staff_observer  # noqa: PLC0415
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415
    from world.areas.models import AreaClosure  # noqa: PLC0415

    if is_staff_observer(account):
        return True
    if account is None:
        return False

    grants = list(AreaBuildGrant.objects.filter(account=account))
    if not grants:
        return False
    covering = [grant for grant in grants if grant.area_id == area.pk]
    if len(covering) < len(grants):
        try:
            ancestor_ids = set(
                AreaClosure.objects.filter(descendant_id=area.pk).values_list(
                    "ancestor_id", flat=True
                )
            )
        except OperationalError:
            ancestor_ids = set()
        covering += [grant for grant in grants if grant.area_id in ancestor_ids]

    for grant in covering:
        if grant.room_budget is None:
            return True
        try:
            subtree_ids = set(
                AreaClosure.objects.filter(ancestor_id=grant.area_id).values_list(
                    "descendant_id", flat=True
                )
            )
        except OperationalError:
            subtree_ids = set()
        subtree_ids.add(grant.area_id)
        current = RoomProfile.objects.filter(area_id__in=subtree_ids).count()
        if current + rooms_needed <= grant.room_budget:
            return True
    return False


@transaction.atomic
def create_table(gm: GMProfile, name: str, description: str = "") -> GMTable:
    """Create a new GM table owned by the given GM."""
    return GMTable.objects.create(gm=gm, name=name, description=description)


@transaction.atomic
def archive_table(table: GMTable) -> None:
    """Mark a table archived. Sets archived_at timestamp."""
    # TODO: Archiving a table leaves PENDING applications for characters at
    # this table invisible to the GM queue (filtered out by status=ACTIVE).
    # Those applications become orphaned PENDING rows. A follow-up should
    # either auto-deny them with a "table archived" reason or route them to
    # a staff override queue.
    if table.status == GMTableStatus.ARCHIVED:
        return
    table.status = GMTableStatus.ARCHIVED
    table.archived_at = timezone.now()
    table.save(update_fields=["status", "archived_at"])


@transaction.atomic
def transfer_ownership(table: GMTable, new_gm: GMProfile) -> None:
    """Reassign a table to a different GM. Staff-only action.

    The table's stories go with it: the new GM runs them and the old one no longer does.
    """
    from world.stories.services.tables import drop_former_gm  # noqa: PLC0415

    former_gm = table.gm
    table.gm = new_gm
    table.save(update_fields=["gm"])
    if former_gm != new_gm:
        for story in table.primary_stories.all():
            drop_former_gm(story=story, gm=former_gm)


# Staff-tunable threshold (days) for idle-table detection (#2004).
# A GMTable whose GM's last_active_at is older than this is "idle".
IDLE_TABLE_THRESHOLD_DAYS = 14


def idle_tables(threshold_days: int = IDLE_TABLE_THRESHOLD_DAYS) -> QuerySet[GMTable]:
    """ACTIVE tables whose GM's ``last_active_at`` is older than the threshold (#2004).

    Returns tables whose GM has never been active (``last_active_at IS NULL``)
    or whose last activity predates the cutoff. Used by the StaffWorkloadView
    idle-tables section and the weekly cron summary.
    """
    cutoff = timezone.now() - timedelta(days=threshold_days)
    return (
        GMTable.objects.filter(status=GMTableStatus.ACTIVE)
        .select_related("gm__account")
        .filter(Q(gm__last_active_at__lt=cutoff) | Q(gm__last_active_at__isnull=True))
    )


def seats_of_sheet(table: GMTable, sheet: CharacterSheet) -> QuerySet[GMTableMembership]:
    """The active memberships any face of ``sheet`` holds at ``table`` (#4397)."""
    return GMTableMembership.objects.filter(
        table=table, persona__character_sheet=sheet, left_at__isnull=True
    )


def agreed_seats(seats: QuerySet[GMTableMembership]) -> QuerySet[GMTableMembership]:
    """The ``seats`` whose character's player agreed to play with the table's GM (#5693).

    A GM seats a character alone, so a seat is no agreement. Each of these is an act of the
    player the character has now, and any one is enough:

    - this GM accepted the player's offer of the character's story, and it is at this table;
    - the player claimed this GM's invite to the character;
    - the player sent the table a request from this seat.

    Leaving the table ends every agreement. Taking the story off the table, by the player
    or by the GM, ends only the agreement that came from offering it
    (``detach_story_from_table`` withdraws the offer); a claimed invite, a request and a
    character made for the table stay in force, because the player still sits there. The GM
    can seat the character or pick the story up again alone, and that opens nothing.

    A character made for the table needs no act, and opens before anybody plays it: its player
    applies for it knowing the table. A GM's own character is never agreed, so nobody reads as
    a GM what their character does not know.
    """
    from world.roster.models import RosterTenure  # noqa: PLC0415
    from world.stories.constants import StoryGMOfferStatus  # noqa: PLC0415
    from world.stories.models import StoryGMOffer  # noqa: PLC0415

    sheet = OuterRef("persona__character_sheet")
    player = OuterRef("player_account")
    gm = OuterRef("table__gm")
    tenure = RosterTenure.objects.filter(roster_entry__character_sheet=sheet, end_date__isnull=True)
    left = GMTableMembership.objects.filter(
        table=OuterRef("table"), persona__character_sheet=sheet, left_at__isnull=False
    )
    return (
        seats.alias(
            player_account=Subquery(tenure.values("player_data__account")[:1]),
            playing_since=Subquery(tenure.values("start_date")[:1]),
            has_left=Exists(left),
            last_left=Coalesce(
                Subquery(left.order_by("-left_at").values("left_at")[:1]),
                Value(datetime.min.replace(tzinfo=UTC)),
            ),
        )
        .filter(Q(player_account__isnull=True) | ~Q(player_account=F("table__gm__account")))
        .filter(
            Q(
                persona__character_sheet__roster_entry__created_for_table=F("table"),
                has_left=False,
            )
            | Exists(
                StoryGMOffer.objects.filter(
                    status=StoryGMOfferStatus.ACCEPTED,
                    offered_to=gm,
                    offered_by_account=player,
                    story__character_sheet=sheet,
                    story__primary_table=OuterRef("table"),
                )
            )
            | Exists(
                GMRosterInvite.objects.filter(
                    created_by=gm,
                    claimed_by=player,
                    roster_entry__character_sheet=sheet,
                    claimed_at__gt=OuterRef("last_left"),
                )
            )
            | Exists(
                TableUpdateRequest.objects.filter(
                    membership=OuterRef("pk"), created_at__gte=OuterRef("playing_since")
                )
            )
        )
    )


def may_read_table_hooks(user: AccountDB | None, table: GMTable) -> bool:
    """Staff, or the GM who runs ``table`` (#4397): who a player's hooks are shown to at all.

    A member of the table is not a reader; a player reads their own shelf, which hides what
    they are not aware of (``secrets_owned_by``). The GM also needs the player's agreement
    (``agreed_seats``).
    """
    if user is None or not user.is_authenticated:
        return False
    return bool(user.is_staff) or table.gm.account_id == user.pk


@transaction.atomic
def join_table(table: GMTable, persona: Persona) -> GMTableMembership:
    """Add a persona to a table. Idempotent — returns existing active
    membership if one exists. Rejects TEMPORARY personas.
    """
    if persona.persona_type == PersonaType.TEMPORARY:
        raise ValidationError(TEMPORARY_PERSONA_REJECTION)
    existing = GMTableMembership.objects.filter(
        table=table,
        persona=persona,
        left_at__isnull=True,
    ).first()
    if existing:
        return existing
    membership = GMTableMembership.objects.create(table=table, persona=persona)
    # Auto-clear looking-for-table flag when a player joins a table (#2431)
    _clear_looking_for_table_on_join(persona)
    return membership


def _clear_looking_for_table_on_join(persona: Persona) -> None:
    """Clear the looking-for-table flag for the persona's player (#2431).

    Walks persona → character_sheet → roster_entry → current_tenure → player_data.
    No-op if any link is missing or the flag is already False.
    """
    try:
        sheet = persona.character_sheet
        if sheet is None:
            return
        roster_entry = sheet.roster_entry
    except Exception:  # noqa: BLE001 — RelatedObjectDoesNotExist or AttributeError
        return
    if roster_entry is None:
        return
    tenure = roster_entry.current_tenure
    if tenure is None:
        return
    player_data = tenure.player_data
    if player_data is None or not player_data.looking_for_table:
        return
    set_looking_for_table(player_data, looking=False)


def set_looking_for_table(player_data: PlayerData, looking: bool) -> None:
    """Set or clear the looking-for-table flag on a player's profile (#2431).

    When setting, stamps ``looking_for_table_set_at`` for GM browse sorting.
    When clearing, nulls the timestamp.
    """
    player_data.looking_for_table = looking
    player_data.looking_for_table_set_at = timezone.now() if looking else None
    player_data.save(update_fields=["looking_for_table", "looking_for_table_set_at"])


@transaction.atomic
def leave_table(membership: GMTableMembership) -> None:
    """Soft-leave a membership. No-op if already left.

    Side effects:
    - GMTableMembership.left_at set to now (deactivates the membership).
    - Any CHARACTER-owned Story owned by this persona's character_sheet whose
      primary_table matches the leaving table is detached (primary_table=None).
      Story history and participations are preserved; the story enters
      'seeking GM' state.
    - GROUP-owned stories at the table are not affected — those stories belong
      to the table, not to the individual member.
    """
    if membership.left_at is not None:
        return
    membership.left_at = timezone.now()
    membership.save(update_fields=["left_at"])

    # Auto-detach CHARACTER-owned stories owned by this persona's character.
    # Imported inside the function to avoid circular imports between gm and stories.
    from world.stories.constants import StoryOwner  # noqa: PLC0415
    from world.stories.models import Story  # noqa: PLC0415
    from world.stories.services.tables import detach_story_from_table  # noqa: PLC0415

    sheet = membership.persona.character_sheet
    stories_to_detach = Story.objects.filter(
        owner=StoryOwner.CHARACTER,
        character_sheet=sheet,
        primary_table=membership.table,
    )
    for story in stories_to_detach:
        detach_story_from_table(story=story)


@transaction.atomic
def soft_leave_memberships_for_retired_persona(persona: Persona) -> int:
    """Future integration hook: called when a persona is retired.

    TODO: No production caller wired yet. When the persona retirement
    flow is implemented (likely as a service in world.scenes), it must
    call this to soft-leave any active table memberships. Without this,
    retired personas will retain active GM table memberships.

    Sets left_at on all active memberships for that persona. Returns
    the count of memberships closed.
    """
    now = timezone.now()
    count = 0
    for m in GMTableMembership.objects.filter(persona=persona, left_at__isnull=True):
        m.left_at = now
        m.save(update_fields=["left_at"])
        count += 1
    return count


def gm_application_queue(gm: GMProfile) -> QuerySet[RosterApplication]:
    """Pending applications for characters at tables this GM owns.

    Derived from: application.character → story_participations → story.primary_table.gm
    Only pending applications are included.
    """
    from world.roster.models.applications import RosterApplication  # noqa: PLC0415
    from world.roster.models.choices import ApplicationStatus  # noqa: PLC0415

    return (
        RosterApplication.objects.filter(
            status=ApplicationStatus.PENDING,
            character__story_participations__is_active=True,
            character__story_participations__story__primary_table__gm=gm,
            character__story_participations__story__primary_table__status=(GMTableStatus.ACTIVE),
        )
        .select_related("character", "player_data__account")
        .distinct()
    )


@transaction.atomic
def approve_application_as_gm(gm: GMProfile, application: RosterApplication) -> None:
    """Approve a roster application on behalf of the overseeing GM.

    Caller (serializer) must validate queue membership and PENDING status.
    """
    application.approve(staff_player_data=gm.account.player_data)


@transaction.atomic
def deny_application_as_gm(
    gm: GMProfile,
    application: RosterApplication,
    review_notes: str = "",
) -> None:
    """Deny an application on behalf of the overseeing GM.

    Caller (serializer) must validate queue membership and PENDING status.
    """
    application.deny(staff_player_data=gm.account.player_data, reason=review_notes)


@transaction.atomic
def surrender_character_story(gm: GMProfile, story: Story) -> None:
    """GM surrenders oversight of a story.

    Clears the Story's ``primary_table`` so the story becomes orphaned.

    Semantics:
    - ``detach_story_from_table`` sets the Story's ``primary_table`` to None and withdraws
      the accepted offer, so taking the story again alone is no agreement of the player's
      (``agreed_seats``, #5693).
    - Existing ``StoryParticipation`` records remain ACTIVE — the character
      is still in the story, there's simply no one overseeing it.
    - ``actively_overseen()`` will exclude the character from default
      visibility until oversight is re-established.
    - There is currently no "pick up orphan story" service. Staff or
      another GM must manually set ``primary_table`` again (tracked as
      follow-up work).

    Validation lives here because no API endpoint/serializer exists yet.
    When an endpoint is added, move the oversight check into the serializer.
    """
    if story.primary_table is None or story.primary_table.gm != gm:
        msg = "You do not oversee this story."
        raise ValidationError(msg)
    from world.stories.services.tables import detach_story_from_table  # noqa: PLC0415

    touch_gm_activity(gm)
    detach_story_from_table(story=story)
    _notify_surrender(story, gm)


def _notify_surrender(story: Story, gm: GMProfile) -> None:
    """Best-effort narrative SYSTEM message to the affected player (#2004).

    Notifies the story's character_sheet owner that their GM has surrendered
    oversight. Skips gracefully when no character_sheet is resolvable (GROUP/
    GLOBAL stories have no single affected player).
    """
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    character_sheet = story.character_sheet
    if character_sheet is None:
        return
    try:
        send_narrative_message(
            recipients=[character_sheet],
            body=(
                f"Your GM has surrendered oversight of your story "
                f"'{story.title}'. It is now seeking a new GM."
            ),
            category=NarrativeCategory.SYSTEM,
            sender_account=gm.account,
            related_story=story,
        )
    except Exception:
        import logging  # noqa: PLC0415

        logging.getLogger(__name__).exception("surrender notification failed")


@transaction.atomic
def create_invite(
    gm: GMProfile,
    roster_entry: RosterEntry,
    is_public: bool = False,
    invited_email: str = "",
    expires_at: datetime | None = None,
) -> GMRosterInvite:
    """Create a GMRosterInvite. Callers must validate GM oversight."""
    if expires_at is None:
        expires_at = timezone.now() + timedelta(days=DEFAULT_INVITE_DURATION_DAYS)
    return GMRosterInvite.objects.create(
        roster_entry=roster_entry,
        created_by=gm,
        code=secrets.token_urlsafe(48),
        expires_at=expires_at,
        is_public=is_public,
        invited_email=invited_email,
    )


@transaction.atomic
def revoke_invite(invite: GMRosterInvite) -> None:
    """Revoke an invite by setting expires_at to now.

    Caller must validate that the invite is revocable (not claimed) and
    that the requester is authorized.
    """
    invite.expires_at = timezone.now()
    invite.save(update_fields=["expires_at"])


@transaction.atomic
def claim_invite(invite: GMRosterInvite, account: AccountDB) -> RosterApplication:
    """Mark an invite claimed and create (or reuse) a RosterApplication.

    Caller must validate invite usability (existence, not claimed, not
    expired, email match for private invites). Reuses a PENDING
    application for the same (player_data, character) if one exists,
    annotating its text with a claim note; never reuses a finalized
    application — the caller must validate that case too if they care.
    """
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.roster.models.applications import RosterApplication  # noqa: PLC0415

    invite.claimed_at = timezone.now()
    invite.claimed_by = account
    invite.save(update_fields=["claimed_at", "claimed_by"])

    player_data, _ = PlayerData.objects.get_or_create(account=account)
    character = invite.roster_entry.character_sheet

    # Use get_or_create to race-safely handle duplicate applications —
    # RosterApplication has unique_together on (player_data, character).
    app, created = RosterApplication.objects.get_or_create(
        player_data=player_data,
        character=character,
        defaults={
            "application_text": f"Claiming invite from {invite.created_by.account.username}",
        },
    )
    if not created:
        app.application_text = (
            app.application_text or ""
        ) + f"\n[Claimed invite from {invite.created_by.account.username}]"
        app.save(update_fields=["application_text"])
    return app


@transaction.atomic
def promote_gm(
    profile: GMProfile,
    new_level: str,
    *,
    changed_by: AccountDB,
    reason: str,
) -> GMLevelChange:
    """Set profile.level (promotion OR demotion), writing the audit row.

    Programmer-error guards only (validation lives in the serializer):
    raises ValueError if new_level == profile.level or new_level not in
    GMLevel.values.
    """
    if new_level not in GMLevel.values:
        msg = f"{new_level!r} is not a valid GMLevel; expected one of {GMLevel.values}."
        raise ValueError(msg)
    if new_level == profile.level:
        msg = f"profile is already at level {new_level!r}; promote_gm requires a level change."
        raise ValueError(msg)

    old_level = profile.level
    profile.level = new_level
    profile.save(update_fields=["level", "updated_at"])

    return GMLevelChange.objects.create(
        profile=profile,
        old_level=old_level,
        new_level=new_level,
        changed_by=changed_by,
        reason=reason,
    )


def gm_evidence_summary(profile: GMProfile) -> GMEvidenceSummary:
    """Aggregate a GM's track record for staff reviewing a level change.

    Each aggregate below is a single ORM query (no queries in loops).
    Imported lazily to avoid a top-level gm -> stories dependency.
    """
    from django.db.models import Avg, Count  # noqa: PLC0415

    from world.stories.models import (  # noqa: PLC0415
        BeatCompletion,
        Story,
        TrustCategoryFeedbackRating,
    )
    from world.stories.types import StoryStatus  # noqa: PLC0415

    stories_running = Story.objects.filter(
        primary_table__gm=profile,
        primary_table__status=GMTableStatus.ACTIVE,
        status=StoryStatus.ACTIVE,
    ).count()

    beats_completed_by_risk = {
        row["beat__risk"]: row["n"]
        for row in (
            BeatCompletion.objects.filter(
                beat__episode__chapter__story__primary_table__gm=profile,
            )
            .values("beat__risk")
            .annotate(n=Count("id"))
        )
    }

    feedback_by_category = [
        CategoryFeedback(
            category_name=row["trust_category__name"],
            average_rating=row["avg"],
            rating_count=row["n"],
        )
        for row in (
            TrustCategoryFeedbackRating.objects.filter(
                feedback__story__primary_table__gm=profile,
            )
            .values("trust_category__name")
            .annotate(avg=Avg("rating"), n=Count("id"))
        )
    ]

    return GMEvidenceSummary(
        profile_id=profile.pk,
        level=profile.level,
        approved_at=profile.approved_at,
        last_active_at=profile.last_active_at,
        stories_running=stories_running,
        beats_completed_by_risk=beats_completed_by_risk,
        feedback_by_category=feedback_by_category,
        level_changes=list(profile.level_changes.select_related("changed_by").all()[:20]),
    )


def submit_catalog_suggestion(
    account: AccountDB,
    *,
    proposal_kind: str,
    proposal_text: str,
    situation_kind: SituationKind | None = None,
) -> CatalogSuggestion:
    """Create a ``CatalogSuggestion`` row, routed to the staff inbox (#2127).

    Pure creation -- no live catalog row is ever touched here (Decision 7/8).
    Staff accepts a suggestion by hand-authoring the real catalog row(s)
    separately (e.g. in admin); this function never does that itself.
    """
    return CatalogSuggestion.objects.create(
        submitted_by=account,
        situation_kind=situation_kind,
        proposal_kind=proposal_kind,
        proposal_text=proposal_text,
    )


def offer_gm_summon(
    gm_profile: GMProfile | None,
    target_sheet: CharacterSheet,
    *,
    room: RoomProfile,
    scene: Scene | None = None,
    gm_display_name: str = "",
) -> GMSummonOffer:
    """Create or replace a pending GM summon offer for ``target_sheet`` (#3071).

    Re-summoning the same target simply replaces their existing pending offer
    (``update_or_create``) — a summon does not stack, it just refreshes the invite.
    ``gm_display_name`` is a snapshot, not a live FK walk (#3071 leak analysis: the
    consent prompt names the GM's character, never the account username).
    """
    offer, _created = GMSummonOffer.objects.update_or_create(
        target_sheet=target_sheet,
        defaults={
            "invited_by": gm_profile,
            "room": room,
            "scene": scene,
            "gm_display_name": gm_display_name,
        },
    )
    return offer


def resolve_gm_summon_offer(offer: GMSummonOffer, *, accept: bool) -> None:
    """Resolve a pending summon offer: move the target on accept, always clear it (#3071).

    Deletes ``offer`` either way — row existence IS pending status (see the model
    docstring), so there is nothing left to mark resolved once this returns.
    """
    if accept:
        target = offer.target_sheet.character
        destination = offer.room.objectdb
        target.move_to(destination, quiet=False)
    offer.delete()


def _get_or_reset_weekly_reward_tracker(gm_profile: GMProfile) -> GMWeeklyRewardTracker:
    """Get this GM's weekly reward tracker, resetting it if the game week has changed.

    Mirrors ``world.journals.services._get_or_reset_weekly_tracker``. Must be
    called inside an open transaction — uses ``select_for_update()``.
    """
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415

    current_week = get_current_game_week()
    tracker, created = GMWeeklyRewardTracker.objects.select_for_update().get_or_create(
        gm_profile=gm_profile,
        defaults={"game_week": current_week},
    )
    if not created and tracker.needs_reset(current_week):
        tracker.reset_week(current_week)
    return tracker


def _do_award_gm_story_reward(
    *,
    gm_profile: GMProfile,
    players_served: int,
    per_player_xp: int,
    event_cap: int,
    description: str,
) -> XPTransaction | None:
    """Compute and grant the weekly-capped GM Story Reward award (#2123).

    ``raw = min(per_player_xp * players_served, event_cap)`` — the event's own
    cap. That amount is then further truncated by whatever headroom remains
    under ``GMRewardConfig.weekly_reward_cap`` for this GM this game week.
    Returns ``None`` (a no-op, not an error) when there's nothing to award —
    zero/negative players_served or per_player_xp, or the weekly cap is
    already exhausted.
    """
    if players_served <= 0 or per_player_xp <= 0:
        return None
    raw = min(per_player_xp * players_served, event_cap)
    if raw <= 0:
        return None

    from world.progression.services.awards import award_xp  # noqa: PLC0415
    from world.progression.types import ProgressionReason  # noqa: PLC0415

    config = GMRewardConfig.load()
    with transaction.atomic():
        tracker = _get_or_reset_weekly_reward_tracker(gm_profile)
        remaining = config.weekly_reward_cap - tracker.xp_awarded_this_week
        amount = min(raw, remaining)
        if amount <= 0:
            logger.info(
                "GM weekly reward cap reached for gm_profile=%s; award skipped.",
                gm_profile.pk,
            )
            return None

        transaction_row = award_xp(
            account=gm_profile.account,
            amount=amount,
            reason=ProgressionReason.GM_STORY_REWARD,
            description=description,
            # Running the scene is the GM's own work, not a character's play (#3748).
            character=None,
        )
        tracker.xp_awarded_this_week += amount
        tracker.save(update_fields=["xp_awarded_this_week"])

    return transaction_row


def award_gm_story_reward(
    *,
    gm_profile: GMProfile,
    players_served: int,
    per_player_xp: int,
    event_cap: int,
    description: str,
) -> XPTransaction | None:
    """Award GM Story Reward XP to ``gm_profile.account`` (#2123).

    The single choke point every award convergence point calls: a GM-marked
    beat, a resolved episode, a completed story, and a positive story-feedback
    rating all route through here. Reads ``GMRewardConfig`` for the weekly
    ceiling; per-player-xp/event_cap are passed by the caller (already sourced
    from the same config row for the specific event kind).

    Failure isolation: never raises. A bug here must never abort the host
    operation (beat marking, episode resolution, story completion, feedback
    submission) that triggered the award — mirrors the log-and-continue
    pattern already used by ``_notify_surrender`` in this module.
    """
    try:
        return _do_award_gm_story_reward(
            gm_profile=gm_profile,
            players_served=players_served,
            per_player_xp=per_player_xp,
            event_cap=event_cap,
            description=description,
        )
    except Exception:
        logger.exception(
            "award_gm_story_reward failed for gm_profile=%s; award skipped.",
            gm_profile.pk,
        )
        return None


# ---------------------------------------------------------------------------
# Table update requests (#2631) — player proposes, GM vetoes, nobody authors.
# ---------------------------------------------------------------------------


class TableRequestError(Exception):
    """A table update request operation was invalid.

    ``user_message`` is safe to surface to the player/GM.
    """

    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.user_message = msg


def _notify_sheet(sheet: CharacterSheet, body: str, sender: AccountDB | None = None) -> None:
    """Send a narrative message to one character sheet."""
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    send_narrative_message(
        recipients=[sheet],
        body=body,
        category=NarrativeCategory.ABILITY,
        sender_account=sender,
    )


def _require_active_membership(membership: GMTableMembership) -> None:
    if membership.left_at is not None:
        msg = "That table membership has ended — rejoin a table to submit updates."
        raise TableRequestError(msg)


def submit_profile_text_request(
    membership: GMTableMembership,
    *,
    field: str,
    proposed_text: str,
    reasoning: str,
) -> TableUpdateRequest:
    """Submit a profile prose rewrite for the table GM's sign-off (#2631).

    Args:
        membership: The player's active table membership.
        field: A ``character_sheets.ProfileTextField`` value.
        proposed_text: The full replacement text (player-written).
        reasoning: The player's Reason: text.

    Returns:
        The PENDING request.
    """
    from world.character_sheets.types import PLAYER_REQUESTABLE_TEXT_FIELDS  # noqa: PLC0415
    from world.gm.models import ProfileTextRequestDetails, TableUpdateRequest  # noqa: PLC0415

    _require_active_membership(membership)
    # Only the four a player may ask to change (#3988 widened the versioned set to
    # every prose field, but the concept, quote, obituary and description stay staff's).
    if field not in PLAYER_REQUESTABLE_TEXT_FIELDS:
        msg = f"{field!r} is not an updatable profile field."
        raise TableRequestError(msg)
    if not proposed_text.strip() or not reasoning.strip():
        msg = "Both the new text and a reason are required."
        raise TableRequestError(msg)

    with transaction.atomic():
        request = TableUpdateRequest.objects.create(
            membership=membership,
            kind=TableRequestKind.PROFILE_TEXT,
            player_reasoning=reasoning,
        )
        ProfileTextRequestDetails.objects.create(
            request=request,
            field=field,
            proposed_text=proposed_text,
        )
    return request


def submit_distinction_change_request(
    membership: GMTableMembership,
    *,
    action: str,
    reasoning: str,
    distinction: Distinction | None = None,
    character_distinction: CharacterDistinction | None = None,
) -> TableUpdateRequest:
    """Submit a distinction add/rank-up/remove for table-GM sign-off (#2631).

    Args:
        membership: The player's active table membership.
        action: A ``SheetUpdateRequestType`` value.
        reasoning: The player's Reason: text.
        distinction: For DISTINCTION_ADD — the catalog distinction (an
            already-held one is a one-step rank-up, per #2628).
        character_distinction: For DISTINCTION_REMOVE — the held row (must
            belong to the membership's character).

    Returns:
        The PENDING request.
    """
    from world.gm.models import DistinctionChangeRequestDetails  # noqa: PLC0415

    _require_active_membership(membership)
    if not reasoning.strip():
        msg = "A reason is required."
        raise TableRequestError(msg)
    sheet = membership.persona.character_sheet
    if character_distinction is not None and character_distinction.character_id != sheet.pk:
        msg = "That distinction belongs to a different character."
        raise TableRequestError(msg)

    with transaction.atomic():
        request = TableUpdateRequest.objects.create(
            membership=membership,
            kind=TableRequestKind.DISTINCTION_CHANGE,
            player_reasoning=reasoning,
        )
        details = DistinctionChangeRequestDetails(
            request=request,
            action=action,
            distinction=distinction,
            character_distinction=character_distinction,
        )
        details.full_clean()
        details.save()
    return request


def table_update_review_pool_q(account: AccountDB) -> Q:
    """The review pool (#2631 ruling), as a filter on ``TableUpdateRequest``.

    A GM sees requests from any persona holding an ACTIVE membership at one of
    their tables, not only those submitted through the GM's own table:
    shopping among known GMs is fine; strangers never see the sheet. The
    viewset ORs this with the player's own requests; the attention count
    (#4188) uses it alone, so the two can never drift.
    """
    return Q(
        membership__persona__gm_table_memberships__left_at__isnull=True,
        membership__persona__gm_table_memberships__table__gm__account=account,
    )


def table_update_requests_for(account: AccountDB) -> QuerySet[TableUpdateRequest]:
    """The sheet-update requests ``account`` may judge as a table GM."""
    return TableUpdateRequest.objects.filter(table_update_review_pool_q(account)).distinct()


def gm_attention(account: AccountDB) -> GMAttention:
    """Count everything waiting on ``account`` as a GM (#4188).

    The caller has already established that ``account`` holds a GMProfile
    (``IsGM``). Each count reuses the query its own page lists from: the
    offers the Dashboard showed, the inbox's received invites, the review
    pool above, the Lead GM queue's claim and session buckets, and the My
    Claims page's open claims. ``GMAttention.total`` is their sum.
    """
    from world.stories.constants import (  # noqa: PLC0415
        AssistantClaimStatus,
        CrossoverInviteStatus,
        StoryGMOfferStatus,
    )
    from world.stories.models import (  # noqa: PLC0415
        AssistantGMClaim,
        CrossoverInvite,
        StoryGMOffer,
    )
    from world.stories.permissions import stories_run_by  # noqa: PLC0415
    from world.stories.views import _collect_gm_queue  # noqa: PLC0415

    gm_profile = account.gm_profile
    buckets = _collect_gm_queue(gm_profile)
    return GMAttention(
        story_offers=StoryGMOffer.objects.filter(
            offered_to=gm_profile, status=StoryGMOfferStatus.PENDING
        ).count(),
        crossover_invites=CrossoverInvite.objects.filter(
            to_story__in=stories_run_by(account).values("pk"),
            status=CrossoverInviteStatus.PENDING,
        )
        .exclude(from_gm__account=account)
        .distinct()
        .count(),
        sheet_update_requests=table_update_requests_for(account)
        .filter(status=TableRequestStatus.PENDING)
        .count(),
        claims_to_approve=len(buckets.pending_claims),
        my_claims=AssistantGMClaim.objects.filter(
            assistant_gm=gm_profile,
            status__in=[AssistantClaimStatus.REQUESTED, AssistantClaimStatus.APPROVED],
        ).count(),
        session_requests=len(buckets.assigned_requests),
    )


def withdraw_table_update_request(request: TableUpdateRequest) -> None:
    """Withdraw a PENDING request (player-initiated)."""
    if request.status != TableRequestStatus.PENDING:
        msg = "Only a pending request can be withdrawn."
        raise TableRequestError(msg)
    request.status = TableRequestStatus.WITHDRAWN
    request.resolved_at = timezone.now()
    request.save(update_fields=["status", "resolved_at"])


def gm_may_review_for_persona(gm_profile: GMProfile, persona: Persona) -> bool:
    """The review-pool rule (#2631 ruling): staff, or a GM with table access.

    A GM may review a player's requests iff the requesting persona holds an
    ACTIVE membership at any of that GM's tables. Shopping a request among
    GMs who already know you is allowed; a GM the player has never sat with
    never sees their sheet.
    """
    if gm_profile.account.is_staff:
        return True
    return GMTableMembership.objects.filter(
        persona=persona,
        left_at__isnull=True,
        table__gm=gm_profile,
    ).exists()


def signoff_table_update_request(
    request: TableUpdateRequest,
    gm_profile: GMProfile,
    *,
    approve: bool,
    notes: str = "",
) -> TableUpdateRequest:
    """Approve or reject a PENDING request — the GM's yes/no judgment call (#2631).

    Reviewable by staff or any GM whose table the requesting persona actively
    sits at (``gm_may_review_for_persona``). Rejection notifies the player
    with the notes. Approval branches by kind:

    - PROFILE_TEXT: applies the rewrite immediately through
      ``update_profile_text`` (zero cost) → COMPLETED.
    - DISTINCTION_CHANGE: creates AND approves a ``SheetUpdateRequest``
      through the #2628 framework — XP auto-debits atomically → COMPLETED.
      Insufficient XP fails loud; this request stays PENDING.

    Returns:
        The updated request.
    """
    from world.character_sheets.services import update_profile_text  # noqa: PLC0415
    from world.distinctions.exceptions import (  # noqa: PLC0415
        DistinctionExclusionError,
        SheetUpdateRequestError,
    )
    from world.distinctions.services import (  # noqa: PLC0415
        approve_sheet_update_request,
        create_sheet_update_request,
    )

    if not gm_may_review_for_persona(gm_profile, request.membership.persona):
        msg = "Only a GM whose table this character sits at may sign off on this request."
        raise TableRequestError(msg)
    if request.status != TableRequestStatus.PENDING:
        msg = "This request has already been resolved."
        raise TableRequestError(msg)

    sheet = request.membership.persona.character_sheet
    now = timezone.now()

    if not approve:
        request.status = TableRequestStatus.REJECTED
        request.gm_notes = notes
        request.resolved_by = gm_profile
        request.resolved_at = now
        request.save(update_fields=["status", "gm_notes", "resolved_by", "resolved_at"])
        note_suffix = f" Notes: {notes}" if notes else ""
        _notify_sheet(
            sheet,
            f"Your {request.get_kind_display()} update request was declined.{note_suffix}",
            sender=gm_profile.account,
        )
        return request

    with transaction.atomic():
        if request.kind == TableRequestKind.PROFILE_TEXT:
            details = request.profile_text_details
            version = update_profile_text(
                sheet.true_profile,
                details.field,
                details.proposed_text,
            )
            details.applied_version = version
            details.save(update_fields=["applied_version"])
        else:
            details = request.distinction_details
            try:
                sheet_request = create_sheet_update_request(
                    sheet,
                    details.action,
                    justification=request.player_reasoning,
                    target_distinction=details.distinction,
                    target_character_distinction=details.character_distinction,
                )
                approve_sheet_update_request(sheet_request, gm_profile.account)
            except (SheetUpdateRequestError, DistinctionExclusionError) as exc:
                raise TableRequestError(exc.user_message) from exc
            details.sheet_update_request = sheet_request
            details.save(update_fields=["sheet_update_request"])
        request.status = TableRequestStatus.COMPLETED
        request.completed_at = now
        request.gm_notes = notes
        request.resolved_by = gm_profile
        request.resolved_at = now
        request.save(
            update_fields=["status", "gm_notes", "resolved_by", "resolved_at", "completed_at"]
        )

    if request.kind == TableRequestKind.PROFILE_TEXT:
        _notify_sheet(
            sheet,
            f"Your {request.get_kind_display()} update was approved and applied.",
            sender=gm_profile.account,
        )
    return request


# ---------------------------------------------------------------------------
# Catalog discovery (#3564) - one search behind telnet ``stage situation find``
# and the future ``GET /api/gm/discovery/``.
# ---------------------------------------------------------------------------


def user_breadth_index(user: AbstractBaseUser | AnonymousUser) -> int:
    """How far up the GM ladder a web caller may browse (#3564).

    Staff see everything (top index); a GM sees up to their level; an
    authenticated account without a profile browses at STARTING breadth.
    Mirrors ``FindSituationAction._actor_breadth_index`` for a request user.
    """
    if user.is_staff:
        return len(GM_LEVEL_ORDER) - 1
    try:
        level = user.gm_profile.level
    except (GMProfile.DoesNotExist, AttributeError):
        return 0
    return gm_level_index(level)


def search_situation_templates(
    query: str, *, limit: int = FIND_RESULT_LIMIT
) -> list[SituationTemplate]:
    qs = SituationTemplate.objects.select_related("category")
    query = query.strip()
    if query:
        qs = qs.filter(Q(name__icontains=query) | Q(description_template__icontains=query))
    return list(qs.order_by("name")[:limit])


def search_challenge_templates(
    query: str, *, limit: int = FIND_RESULT_LIMIT
) -> list[ChallengeTemplate]:
    qs = ChallengeTemplate.objects.select_related("category")
    query = query.strip()
    if query:
        qs = qs.filter(
            Q(name__icontains=query)
            | Q(description_template__icontains=query)
            | Q(goal__icontains=query)
        )
    return list(qs.order_by("name")[:limit])


def search_situation_kinds(query: str, actor_level_index: int) -> list[SituationKind]:
    """Return SituationKinds matching *query* within the actor's breadth.

    Filtered server-side on ``SituationKind.minimum_gm_level`` (Decision 9) --
    a kind above the actor's tier never appears in results, even if the name
    matches exactly (the leak-analysis contract: never a client-side hide).
    """
    kinds = SituationKind.objects.cached_all()
    query = query.strip().lower()
    if query:
        kinds = [k for k in kinds if query in k.name.lower()]
    kinds = [k for k in kinds if gm_level_index(k.minimum_gm_level) <= actor_level_index]
    return sorted(kinds, key=lambda k: k.name)


def find_situations(*, query: str, risk: str | None, actor_level_index: int) -> DiscoveryResult:
    """The one catalog search behind telnet ``stage situation find`` and
    ``GET /api/gm/discovery/`` (#3564).

    An empty query returns every kind within the caller's breadth and no
    templates or challenges (the cold open of a kind-first browse). Kinds
    above ``actor_level_index`` never appear, whatever the query. Guides,
    fits and pool guidance are loaded with three grouped queries rather
    than a prefetch onto the identity-mapped kinds (ADR-0263). ``all_guides``
    is sorted by ``RenownRisk``'s own declaration order (weakest to
    strongest, the same ladder ``higher_risk`` reads) rather than
    the DB's alphabetical string order on the stored value -- "high" would
    otherwise sort before "low".
    """
    query = query.strip()
    kinds = search_situation_kinds(query, actor_level_index)
    templates = search_situation_templates(query) if query else []
    challenges = search_challenge_templates(query) if query else []
    kind_ids = [kind.pk for kind in kinds]
    fits_by_kind: dict[int, list[CheckTypeSituationFit]] = defaultdict(list)
    for fit in (
        CheckTypeSituationFit.objects.filter(situation_kind_id__in=kind_ids)
        .select_related("check_type")
        .order_by("check_type__name")
    ):
        fits_by_kind[fit.situation_kind_id].append(fit)
    guides_by_kind: dict[int, list[SituationDifficultyGuide]] = defaultdict(list)
    for guide in SituationDifficultyGuide.objects.filter(situation_kind_id__in=kind_ids):
        guides_by_kind[guide.situation_kind_id].append(guide)
    risk_ladder = list(RenownRisk.values)
    for guides in guides_by_kind.values():
        guides.sort(key=lambda g: risk_ladder.index(g.risk))
    pools_by_kind: dict[int, list[ConsequencePoolGuide]] = defaultdict(list)
    for pool_guide in (
        ConsequencePoolGuide.objects.filter(situation_kind_id__in=kind_ids)
        .select_related("pool")
        .order_by("-is_default", "pool__name")
    ):
        pools_by_kind[pool_guide.situation_kind_id].append(pool_guide)
    results = []
    for kind in kinds:
        guides = guides_by_kind.get(kind.pk, [])
        for_risk = next((g for g in guides if risk and g.risk == risk), None)
        results.append(
            KindResult(
                kind=kind,
                check_fits=fits_by_kind.get(kind.pk, []),
                difficulty_guide=for_risk,
                all_guides=guides,
                pool_guides=pools_by_kind.get(kind.pk, []),
            )
        )
    return DiscoveryResult(templates=templates, challenges=challenges, kinds=results)


def account_is_table_gm_for_sheet(account: AccountDB | None, sheet: CharacterSheet) -> bool:
    """The #2631 table-access rule: an ACTIVE membership for ``sheet`` at one of
    ``account``'s tables. Shared by sheet-request review (#2631) and prepared
    text (#4101) — do not reimplement this check at either call site.
    """
    if account is None:
        return False
    return GMTableMembership.objects.filter(
        persona__character_sheet=sheet,
        left_at__isnull=True,
        table__gm__account=account,
    ).exists()
