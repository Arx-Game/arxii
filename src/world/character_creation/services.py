"""
Character Creation service functions.

Handles the business logic for character creation, including
draft management and character finalization.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any, Final, cast

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch, QuerySet
from django.utils import timezone
from evennia.objects.models import ObjectDB
from rest_framework import serializers

from evennia_extensions.cached_property import pop_cached_rows
from evennia_extensions.models import PlayerData
from world.apartments.services import (
    discarding_rooms_on_failure,
    forget_objects,
    grant_for_beginnings,
)
from world.character_creation.claimed_rows import keep_claimed_rows
from world.character_creation.constants import (
    AGE_MAX,
    AGE_MAX_ETERNAL_YOUTH,
    AGE_MIN,
    BACKGROUND_KEY,
    FALLBACK_STARTING_ROOM_FIXTURE_KEY,
    FALLBACK_STARTING_ROOM_KEY,
    FALLBACK_STARTING_ROOM_TYPECLASS,
    FAMILY_PATRON_BEING_ID,
    LINE_PARENT_FATE_KEY,
    ORIENTATION_MISSION_NAME,
    OTHER_PARENT_FATE_KEY,
    TECHNIQUE_PERSONALIZATIONS_KEY,
    ApplicationStatus,
    CommentType,
    FamilyPath,
    FinalTouchesPrompt,
    LifeStage,
    OriginStoryState,
    Parentage,
    ParentFate,
    QuestionKind,
    StartingAreaAccessLevel,
)
from world.character_creation.glimpse import (
    asked_glimpse_tags,
    draft_glimpse_memory,
    draft_glimpse_story,
)
from world.character_creation.models import (
    CharacterDraft,
    CharacterOriginSlot,
    DraftStrikingFeature,
    OriginTemplate,
    OriginTemplateSlot,
    OriginTemplateSlotChoice,
)
from world.character_creation.offers import (
    BeatMarks,
    beat_marks,
    final_touches_prompts,
    picked_offer_ids,
    reconcile_offer_picks,
)
from world.character_creation.sheet_writers import SheetWriteError
from world.character_creation.types import PlannedIntroduction
from world.character_sheets.services import create_character_with_sheet
from world.forms.services import calculate_weight
from world.roster.constants import MembershipBasis, ParentageKind
from world.roster.models import (
    FamilyMembership,
    ParentageEdge,
    Roster,
    RosterEntry,
    RosterTenure,
)
from world.roster.models.choices import ActivityRequirement, CreationProvenance, RosterType
from world.secrets.entry_visibility import (
    PRIVATE_CHOICE,
    EntryVisibilityError,
    VisibilityChoice,
    clean_visibility_choice,
)
from world.staff_inbox.alerts import alert_staff

if TYPE_CHECKING:
    from django.contrib.auth.base_user import AbstractBaseUser
    from django.contrib.auth.models import AnonymousUser
    from evennia.accounts.models import AccountDB
    from evennia.objects.objects import DefaultObject

    from world.character_creation.enemies import ResolvedEnemy
    from world.character_creation.models import (
        Beginnings,
        DraftApplication,
        DraftApplicationComment,
    )
    from world.character_sheets.models import CharacterSheet, Gender, Profile
    from world.distinctions.types import DraftDistinctionEntry
    from world.forms.types import TraitColoring
    from world.missions.models import MissionTemplate
    from world.roster.models import Kinsperson
    from world.roster.services.heredity import ParentLine
    from world.scenes.models import Persona
    from world.societies.houses.models import Domain, HouseTemplate
    from world.societies.models import Organization
    from world.species.models import Species
    from world.stories.models import Story

logger = logging.getLogger(__name__)

#: Seconds after an alert about a resubmitted character in which the same one sends no other.
_RESUBMITTED_ALERT_PAUSE = 600


@dataclass(frozen=True)
class AgeBounds:
    """The age range character generation accepts for a draft (#3663).

    ``heritage_first_year`` is the IC year the first of the draft's heritage were
    born, for the appearance stage's world-fact line; None when the heritage
    carries no anchor.
    """

    minimum: int
    maximum: int
    heritage_first_year: int | None


def age_bounds(
    species: Species | None,
    beginnings: Beginnings | None,
    ic_now: datetime | None,
    base_species: Species | None = None,
) -> AgeBounds:
    """The one place the CG age rule lives (#3663).

    The ceiling is the general cap, tightened by the species' eternal youth
    (#2756) and by the heritage's first appearance: nobody can be older than the
    whole IC years elapsed since the first of their kind were born, floored at
    ``AGE_MIN`` so there is always an adult to make. ``ic_now`` is an argument
    rather than a clock read so the rule is testable without a ``GameClock``
    row; callers pass ``get_ic_now()``, and an environment with no clock (dev,
    tests) applies no heritage ceiling.
    """
    from world.species.layers import has_eternal_youth  # noqa: PLC0415

    maximum = AGE_MAX
    if has_eternal_youth(species, base_species):
        maximum = min(maximum, AGE_MAX_ETERNAL_YOUTH)
    heritage = beginnings.heritage if beginnings is not None else None
    first_appeared = heritage.first_appeared_ic if heritage is not None else None
    if first_appeared is not None and ic_now is not None:
        elapsed = ic_now.year - first_appeared.year
        if (ic_now.month, ic_now.day) < (first_appeared.month, first_appeared.day):
            elapsed -= 1
        maximum = min(maximum, max(AGE_MIN, elapsed))
    return AgeBounds(
        minimum=AGE_MIN,
        maximum=maximum,
        heritage_first_year=first_appeared.year if first_appeared is not None else None,
    )


class CharacterCreationError(Exception):
    """Base exception for character creation errors.

    These contain user-safe validation messages intended for API responses,
    not stack traces or internal details. Access via .reason for clarity.
    """

    @property
    def reason(self) -> str:
        return str(self)


class DraftIncompleteError(CharacterCreationError):
    """Raised when attempting to finalize an incomplete draft."""


class HouseNotBuiltError(CharacterCreationError):
    """Raised when the approved house a draft defines cannot be built (#5773)."""


class HouseClaimPendingError(CharacterCreationError):
    """Raised when a character is finalized before staff have answered its house claim."""


def _require_house_ready(draft: CharacterDraft) -> None:
    """Refuse to finalize while the house the draft defines cannot be built (#5773).

    It waits for its own review, or something it needs is missing or taken.
    Only an approved claim is built and the claim dies with the draft, so finalizing now
    would lose the house the player wrote. Asked before the first write
    (django_notes.md, "Idmapper Rollback Staleness").
    """
    from world.societies.houses.constants import HouseClaimStatus  # noqa: PLC0415
    from world.societies.houses.creator import validate_claim_can_be_built  # noqa: PLC0415
    from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

    house = draft.defined_house()
    if house is None:
        return
    if house.status == HouseClaimStatus.PENDING:
        msg = f"House {house.house_name} is still pending. Approve or refuse it in the admin first."
        raise HouseClaimPendingError(msg)
    try:
        validate_claim_can_be_built(house)
    except HousesServiceError as exc:
        msg = f"House {house.house_name} cannot be built. {exc.user_message}"
        raise HouseNotBuiltError(msg) from exc


class BeginningNotReadyError(CharacterCreationError):
    """Raised when the draft's Beginning cannot give a new character a start they can play."""


def _require_grantable_mission(mission: MissionTemplate, source: str, other_way: str = "") -> None:
    """Refuse a mission that ``staff_assign_mission`` cannot give a new character.

    ``source`` says where the mission comes from, and ``other_way`` what staff can do about
    it besides repairing the mission.
    """
    from world.missions.models import MissionNode  # noqa: PLC0415
    from world.missions.services.run import template_has_project_lines  # noqa: PLC0415

    if not MissionNode.objects.filter(template=mission, is_entry=True).exists():
        msg = (
            f'{source}, "{mission.name}", has no first step. '
            f"Add one in the Mission Studio{other_way}, first."
        )
        raise BeginningNotReadyError(msg)
    if template_has_project_lines(mission):
        msg = (
            f'{source}, "{mission.name}", has a reward that pays into a project, and a new '
            f"character has none. Take that reward out{other_way}, first."
        )
        raise BeginningNotReadyError(msg)


def _require_playable_start(draft: CharacterDraft) -> None:
    """Refuse to make a character nobody could enter the game with.

    Without a starting room the player is told "Could not enter the world" for good, and a
    mission the grant refuses (the Beginning's first, or the Academy orientation) stopped the
    approval with a server error. All are gaps staff can close, so the reason names the row.
    Asked before the first write (django_notes.md, "Idmapper Rollback Staleness").
    """
    from world.missions.models import MissionTemplate  # noqa: PLC0415

    beginnings = draft.selected_beginnings
    if beginnings is None:
        return  # finalize refuses the unfinished draft itself
    if draft.get_starting_room() is None:
        msg = (
            f"{beginnings} has no starting room, so the character could not "
            "enter the game. Give the Beginning or its starting area a room first."
        )
        raise BeginningNotReadyError(msg)
    if beginnings.prelude_mission is not None:
        _require_grantable_mission(
            beginnings.prelude_mission,
            f"The first mission of {beginnings}",
            ", or take the mission off the Beginning",
        )
    # Only looked up: the grant writes the mission when it is missing or has no steps yet.
    orientation = MissionTemplate.objects.filter(name=ORIENTATION_MISSION_NAME).first()
    if orientation is not None and orientation.nodes.exists():
        _require_grantable_mission(orientation, "The Academy orientation mission")


def _wait_off_the_grid(character: ObjectDB) -> None:
    """Take a character nobody has played yet out of the starting room.

    It keeps the room as the place it enters the game, the way a character that logged out
    does (``Character._leave_the_grid``). Left standing there, it was listed to everyone in
    the room as present before its player had ever come.
    """
    character.db.prelogout_location = character.location
    character.location = None


def require_draft_complete(draft: CharacterDraft) -> None:
    """Raise DraftIncompleteError unless every non-Review stage is complete.

    Shared completeness gate for the direct-finalize paths that skip the normal
    application review process (staff add-to-roster, player-GM finalize, #3268).

    Raises:
        DraftIncompleteError: If required stages are not complete.
    """
    if draft.can_submit():
        return
    incomplete = [
        CharacterDraft.Stage(stage).label
        for stage, complete in draft.get_stage_completion().items()
        if not complete and stage != CharacterDraft.Stage.REVIEW
    ]
    msg = f"Cannot finalize: incomplete stages: {', '.join(incomplete)}"
    raise DraftIncompleteError(msg)


def _prepare_draft_entries(draft: CharacterDraft) -> None:
    """Settle the draft's distinctions list before any row is written (#3675, #3621).

    One fold, shared by every finalize path (player and GM): ``reconcile_offer_picks``
    is normally called after every draft PATCH that could change which offers are open,
    but a draft created directly (a staff direct-add, a GM draft, a test fixture) never
    went through that view, so its ``draft_data["distinctions"]`` list would otherwise
    miss whatever the last-set answer opened. Idempotent -- a draft already reconciled
    after its final PATCH sees no change here. A legacy entry with no offer_ids key (a
    pre-offers pick) is left untouched by this call (ruling A, offers.py's
    ``_drop_vanished_sources``). The enemy's degree mark arrives the same way (#3709):
    it is a bundled offer line opened by the picked degree, so the reconcile applies it
    like any other bundle and no second fold exists.
    """
    reconcile_offer_picks(draft)


@discarding_rooms_on_failure()  # a failed creation leaves nothing in memory (#5819)
@transaction.atomic
def finalize_character(
    draft: CharacterDraft,
    *,
    add_to_roster: bool = False,
    created_by_account: AccountDB | None = None,
) -> ObjectDB:
    """
    Create a Character from a completed CharacterDraft.

    Args:
        draft: The completed CharacterDraft to finalize
        add_to_roster: If True, skip application and add directly to roster (staff/GM only)
        created_by_account: The account authoring this character, stamped on the
            RosterEntry for provenance (#1506). Defaults to the draft's own account.
            ``add_to_roster`` is the staff direct-add path, so it records STAFF
            provenance; the normal player path records PLAYER (an original character).

    Returns:
        The created Character object

    Raises:
        DraftIncompleteError: If required stages are not complete
        HouseClaimPendingError: If the house the draft defines waits for approval
        HouseNotBuiltError: If the approved house cannot be built
    """
    from typeclasses.characters import Character  # noqa: F401, PLC0415

    # Reconcile offer picks (and the enemy-worst-degree fold) BEFORE the
    # completeness check, so a carried refund from a SELF_TAUGHT tradition's
    # drawback is on the entry list before require_draft_complete sums the
    # purse (#3675 final-fix B1). finalize_gm_character mirrors this order.
    _prepare_draft_entries(draft)

    require_draft_complete(draft)
    _require_house_ready(draft)
    # ``approve_application`` inherits this step for the writes it makes afterwards.
    keep_claimed_rows(draft)

    # NAMED-path family must exist before the name is built (#3617): the surname
    # comes from the family name.
    _materialize_named_family(draft)

    # Build character name
    full_name = _build_character_full_name(draft)

    # Resolve starting room
    starting_room = draft.get_starting_room()

    # Create Character + CharacterSheet + PRIMARY Persona atomically.
    # The service ensures every sheet has a PRIMARY persona, preserving the
    # invariant used everywhere else (tests, factories, etc.).
    character, sheet, primary_persona = _create_playable_character(full_name)

    # Apply Evennia room/home wiring (not handled by the service).
    if starting_room is not None:
        character.location = starting_room
        character.home = starting_room
        _grant_prelude_mission(draft, character, primary_persona)
        _grant_orientation_mission(draft, character, primary_persona)

    # Populate sheet fields (demographics, descriptive text, physical traits) and save.
    _apply_sheet_demographics(sheet, draft)

    character.save()

    # The true form, the markings and the striking features on either (#2985, #5283).
    _create_form_and_features(character, sheet, draft)

    # Create stat trait values, skills, goals, distinctions, path history, post-CG bonuses
    _apply_character_mechanics(character, draft)

    # A bedroom in the Beginning's apartment building (#5819), where it has one. The
    # character still arrives in the starting room; the bedroom becomes home, and nobody
    # is made a tenant of the starting room.
    apartment = grant_for_beginnings(sheet, draft.selected_beginnings)

    # The residence comfort modifier (#1514). Computed once here, after the distinctions,
    # so a comfort lever picked at creation (#4394) is read along with the room itself.
    if starting_room is not None or apartment is not None:
        from world.locations.comfort_effect import recompute_comfort_regen_modifier  # noqa: PLC0415

        recompute_comfort_regen_modifier(cast("DefaultObject", character))

    _initialize_full_vitals(sheet)

    # Handle roster assignment
    # Provenance signal (#1506): the staff direct-add path is STAFF; the normal
    # self-creation path is PLAYER (an original character). The authoring account
    # defaults to the draft's owner.
    provenance = CreationProvenance.STAFF if add_to_roster else CreationProvenance.PLAYER
    author = created_by_account if created_by_account is not None else draft.account
    if add_to_roster:
        # Staff/GM directly adding to roster - no application needed
        roster = Roster.objects.get(roster_type=RosterType.AVAILABLE)
        RosterEntry.objects.create(
            character_sheet=character.sheet_data,
            roster=roster,
            creation_provenance=provenance,
            created_by_account=author,
        )
    else:
        # Character awaiting approval — placed in Pending roster.
        # approve_application() moves to Active and creates RosterTenure.
        # An original character carries no activity requirement (#3996): the
        # entry default of HIGH is authored for staff-made roster characters.
        roster = Roster.objects.get(roster_type=RosterType.PENDING)
        RosterEntry.objects.create(
            character_sheet=character.sheet_data,
            roster=roster,
            creation_provenance=provenance,
            created_by_account=author,
            activity_requirement=ActivityRequirement.NONE,
        )

    # Family is already set on CharacterSheet above

    # Property grant: a Beginnings-configured grant profile (if any) hands
    # the new PC an owned building before other CG side-effects run.
    _grant_property_house_if_eligible(draft, primary_persona)

    # House claim materialization (#1884 Phase D): an approved CG-defined
    # house builds its full package now, BEFORE the kinship bind (the definer
    # node must land in the new family). Runs before draft deletion (the
    # claim rides the draft).
    _found_defined_house(draft, sheet)

    # Vacancy binding (#3648): take the chosen opening's kin claim and org
    # membership before the kinship bind below, so a kin vacancy's node exists
    # by the time the self-serve fallback looks.
    _bind_vacancy(draft, sheet)

    # Connection reputation seeding (#3660): each picked group answer's authored
    # seed becomes the anchor org's opinion of the new PC.
    _seed_connection_reputation(draft, primary_persona)
    _write_actor_sheet(draft, sheet, primary_persona, character)

    # Kinship graph binding (#2062): claim the chosen slot / mint from the
    # chosen pool, or self-serve a node for the new PC. Runs before draft
    # deletion (the claim FKs live on the draft).
    _bind_kinship_node(draft, sheet)

    # Derived-name aliases (#3261): the bind above may attach a node whose
    # membership predates the sheet, so the add_membership choke point never
    # fired for this character — sync explicitly now.
    _sync_finalized_name_aliases(sheet)

    # The Final Touches doors (#4396, #4846): after the kin node exists, so the
    # officially-dead belief lands on it too.
    _write_final_touches_doors(draft, sheet, primary_persona)

    # Finalize magic data before deleting draft
    finalize_magic_data(draft, sheet)

    # Reconcile ritual knowledge from grant tables (path, tradition, distinction, codex).
    # Must run AFTER _apply_character_mechanics (path history / distinctions exist)
    # and AFTER finalize_magic_data (codex grants from tradition may have been created).
    # Beginnings ritual grants are NOT walked by reconcile_ritual_knowledge because
    # Beginnings is not stored post-finalization; we handle them here directly (Option A).
    roster_entry = character.sheet_data.roster_entry
    _grant_beginnings_ritual_knowledge(draft, roster_entry)
    from world.magic.services.ritual_knowledge import reconcile_ritual_knowledge  # noqa: PLC0415

    reconcile_ritual_knowledge(roster_entry)

    # Convert unspent CG points to locked XP (best-effort: don't block finalization)
    _convert_remaining_cg_points_to_xp(draft, character)

    # Clean up the draft (CASCADE deletes all Draft* models)
    draft.delete()

    return character


def _initialize_full_vitals(sheet: CharacterSheet) -> None:
    """Create vitals and fill health once class levels and stats exist (``initialize_full_vitals``).

    Runs after ``_apply_character_mechanics``; the shared writer lives in
    ``sheet_writers`` so staff edit mode fills a sheet's vitals the same way (#3988).
    """
    from world.character_creation.sheet_writers import initialize_full_vitals  # noqa: PLC0415

    initialize_full_vitals(sheet)


def _sync_finalized_name_aliases(sheet: CharacterSheet) -> None:
    """Register the particled name forms as telnet aliases (#3261), best-effort."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.societies.houses.services import sync_name_aliases  # noqa: PLC0415

    try:
        person = sheet.kinsperson
    except ObjectDoesNotExist:
        return
    sync_name_aliases(person)


def _found_defined_house(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Build the house the draft defines, or stop the finalize and say why (#5773).

    A house the player left for another family is not built. One that cannot be built
    stops the finalize: the character already carries its name, and the claim, with all
    the player wrote in it, would go with the draft.
    """
    from world.character_creation.estate_writer import bind_house_claim  # noqa: PLC0415

    house = draft.defined_house()
    if house is None:
        return
    try:
        bind_house_claim(sheet, house)
    except SheetWriteError as exc:
        msg = f"House {house.house_name} cannot be built. {exc.user_message}"
        raise HouseNotBuiltError(msg) from exc
    # The answers about the character's own family were written before the house stood.
    _finalize_origin_slots(sheet, draft, draft.visible_origin_slot_ids())


def _grant_property_house_if_eligible(draft: CharacterDraft, persona: Persona) -> None:
    """Grant the selected Beginnings' PropertyGrantProfile, if one is configured.

    Generic hook — no specific beginning or grant profile is named here.
    Content (lore repo) wires Beginnings.property_grant_profile per path.
    """
    beginnings = draft.selected_beginnings
    profile = beginnings.property_grant_profile if beginnings is not None else None
    if profile is None:
        return
    from world.character_creation.estate_writer import grant_property  # noqa: PLC0415

    grant_property(persona.character_sheet, profile)


def _bind_vacancy(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Take the chosen Vacancy: kin claim (if any), then the org membership (#3648).

    Runs before ``_bind_kinship_node`` so a kin vacancy's node exists by the time
    the self-serve fallback looks. Best-effort at the finalize boundary: a race
    to zero, or a kin pool exhausted moments earlier, logs and continues without
    the membership rather than stranding approval.
    """
    from world.character_creation.estate_writer import bind_vacancy  # noqa: PLC0415

    if draft.selected_vacancy is None:
        return
    try:
        bind_vacancy(sheet, draft.selected_vacancy, created_by=draft.account)
    except SheetWriteError:
        logger.exception(
            "Vacancy %s could not be taken for draft %s; finalizing without it.",
            draft.selected_vacancy_id,
            draft.pk,
        )


def _seed_connection_reputation(draft: CharacterDraft, persona: Persona) -> None:
    """Apply each picked group answer's seed to the anchor's opinion of the character (#3660).

    Every visible, picked GROUP-question choice with a non-zero
    ``reputation_seed`` bumps ``OrganizationReputation`` for the resolved
    anchor. The anchor is resolved through ``anchor_for`` (not read straight
    off ``answers.anchors``) so an OWN_FAMILY/SERVED_HOUSE question, which
    stores no anchor at all, still seeds the right Organization.
    """
    from world.character_creation.questionnaire import DraftAnswers, anchor_for  # noqa: PLC0415
    from world.societies.constants import OrganizationReputationCause  # noqa: PLC0415
    from world.societies.models import Organization  # noqa: PLC0415
    from world.societies.renown import bump_organization_reputation  # noqa: PLC0415

    template = draft.selected_origin_template
    if template is None:
        return
    answers = DraftAnswers.from_draft(draft)
    visible = draft.visible_origin_slot_ids()
    choices = list(
        OriginTemplateSlotChoice.objects.filter(
            pk__in=[cid for sid, cid in answers.picks.items() if sid in visible],
            slot__template=template,
            is_active=True,
        )
        .exclude(reputation_seed=0)
        .select_related("slot")
    )
    if not choices:
        return
    anchor_by_choice_id = {choice.id: anchor_for(choice.slot, draft, answers) for choice in choices}
    org_ids = {org_id for org_id in anchor_by_choice_id.values() if org_id is not None}
    orgs = {o.pk: o for o in Organization.objects.filter(pk__in=org_ids)}
    for choice in choices:
        org = orgs.get(anchor_by_choice_id[choice.id])
        if org is not None:
            # A starting seed is where the character begins, not regard gained in play,
            # so the reputation-gain lever (#4394) leaves it alone.
            bump_organization_reputation(
                persona,
                org,
                choice.reputation_seed,
                cause=OrganizationReputationCause.CHARACTER_CREATION,
                scale_gain=False,
            )


def _write_actor_sheet(
    draft: CharacterDraft,
    sheet: CharacterSheet,
    persona: Persona,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the placed character, for its start room
) -> None:
    """The Actor's Sheet's finalize writes beyond the goals (#3621): the enemy and the
    Introductions, then the likes and struggles and who can see each goal (#5381)."""
    _create_enemy(draft, sheet, persona, character)
    _write_introductions(draft, sheet, persona, character)
    _write_entry_visibility(draft, sheet)


def _write_final_touches_doors(
    draft: CharacterDraft, sheet: CharacterSheet, primary: Persona
) -> None:
    """The optional doors of Final Touches a draft may have walked through: the face the
    world meets while the true one is believed dead (#4396), the crime a held card asked
    the player to name (#4846), and the grants the held cards reconcile here (#4852: the
    story behind a starting prestige, the membership a card opens, the bonus on the Path's
    stronger Aspect). Called by both finalize paths, after the vacancy bind, so a
    membership a vacancy already seated is kept, not doubled."""
    asked = final_touches_prompts(draft)
    if FinalTouchesPrompt.OFFICIALLY_DEAD in asked:
        _write_officially_dead(draft, sheet, primary)
    if FinalTouchesPrompt.ALTER_EGO in asked:
        _write_alter_ego(draft, sheet)
    _write_crime_note(draft, sheet)
    _apply_card_grants(draft, sheet, primary)
    _write_card_ties(draft, sheet, primary)


def _apply_card_grants(draft: CharacterDraft, sheet: CharacterSheet, primary: Persona) -> None:
    """The grants the held cards reconcile at finalize (#4852, slice 6 of #4813): the story
    behind a starting prestige, the membership a card opens, the bonus on the Path's
    stronger Aspect. The prestige itself is paid beside the inheritance in
    ``_create_distinction_modifiers_bulk``. Called by ``_write_final_touches_doors``."""
    _write_prestige_stories(draft, sheet)
    _join_card_organizations(draft, sheet, primary)
    _grant_path_aspect_bonuses(draft, sheet)


def _write_prestige_stories(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """What people say happened (#4852): the Final Touches answer to a prestige card becomes
    the pick's ``CharacterDistinction.notes``, the player's own words about the card, when
    the pick's notes are still blank. A story left behind by an unpicked card has no pick
    to land on and is ignored here."""
    from world.character_creation.constants import PRESTIGE_STORIES_KEY  # noqa: PLC0415
    from world.distinctions.models import CharacterDistinction  # noqa: PLC0415

    stories = draft.draft_data.get(PRESTIGE_STORIES_KEY) or {}
    if not stories:
        return
    picks = CharacterDistinction.objects.filter(
        character=sheet, distinction__prestige_grant__isnull=False, notes=""
    )
    for pick in picks:
        text = (stories.get(str(pick.distinction_id)) or "").strip()
        if text:
            pick.notes = text
            pick.save(update_fields=["notes"])


def _join_card_organizations(
    draft: CharacterDraft, sheet: CharacterSheet, primary: Persona
) -> None:
    """Seat the memberships the held cards open (#4852): the grant's own organization, or
    the one the player picked at Final Touches from the realm's admitting list, at the
    grant's rank or the entry rank, through ``join_organization``. A card whose open grant
    was left unanswered seats nothing; a membership a vacancy already made in the same
    organization, or one the organization's rules refuse, is logged and skipped rather
    than failing the finalize."""
    from world.character_creation.constants import ORGANIZATIONS_KEY  # noqa: PLC0415
    from world.character_creation.offers import held_cards, organization_choices  # noqa: PLC0415
    from world.societies.exceptions import OrganizationMembershipError  # noqa: PLC0415
    from world.societies.membership_services import join_organization  # noqa: PLC0415

    grants = [
        (card, card.organization_grant_or_none)
        for card in held_cards(draft)
        if card.organization_grant_or_none is not None
    ]
    if not grants:
        return
    picked = draft.draft_data.get(ORGANIZATIONS_KEY) or {}
    choices = {org.pk: org for org in organization_choices(draft)}
    for card, grant in grants:
        organization = (
            grant.organization if grant.organization_id else choices.get(picked.get(str(card.pk)))
        )
        if organization is None:
            continue
        try:
            join_organization(organization, primary, rank=grant.rank)
        except OrganizationMembershipError as exc:
            logger.info(
                "card %s did not seat %s in %s at finalize: %s",
                card.name,
                sheet.pk,
                organization.name,
                type(exc).__name__,
            )


def _grant_path_aspect_bonuses(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Capable Mentor's bonus (#4852): one ``CharacterModifier`` on the aspect target of
    the Path's stronger Aspect, sourced to the pick with no effect template (the Path is
    not known when the card is authored). Nothing without a Path."""
    from world.character_creation.offers import strongest_path_aspect  # noqa: PLC0415
    from world.distinctions.models import CharacterDistinction  # noqa: PLC0415
    from world.mechanics.models import CharacterModifier, ModifierSource  # noqa: PLC0415
    from world.mechanics.services import ensure_aspect_target  # noqa: PLC0415

    picks = list(
        CharacterDistinction.objects.filter(
            character=sheet, distinction__path_aspect_grant__isnull=False
        ).select_related("distinction__path_aspect_grant")
    )
    if not picks:
        return
    aspect = strongest_path_aspect(draft.selected_path)
    if aspect is None:
        return
    target = ensure_aspect_target(aspect)
    if target is None:
        logger.warning("no aspect target for %s; path aspect grants skipped", aspect.name)
        return
    for pick in picks:
        source = ModifierSource.objects.create(character_distinction=pick)
        CharacterModifier.objects.create(
            character=sheet,
            target=target,
            value=pick.distinction.path_aspect_grant.value,
            source=source,
        )


def _write_officially_dead(draft: CharacterDraft, sheet: CharacterSheet, primary: Persona) -> None:
    """Start as someone the world believes dead (#4396).

    The option taken at Final Touches names the face the world meets. That face is an
    established persona (``create_persona``, a named alt whose link to the primary stays
    hidden) with the guise bio the player wrote (``set_persona_profile``), worn from the
    first day (``set_active_persona``). The true face is marked ``believed_deceased``, and so
    is the character's kin node when the kinship bind made one, so the almanach reads the
    same belief. A blank face name writes nothing. Since #4856 the door opens only to a draft
    holding a card with a worn persona grant (Presumed Dead); the caller checks the ask.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.character_creation.constants import (  # noqa: PLC0415
        OFFICIALLY_DEAD_FACE_NAME,
        OFFICIALLY_DEAD_KEY,
        OFFICIALLY_DEAD_TEXT_FIELDS,
    )
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.services import (  # noqa: PLC0415
        create_persona,
        set_active_persona,
        set_persona_profile,
    )
    from world.societies.houses.almanach import record_public_belief  # noqa: PLC0415

    face = draft.draft_data.get(OFFICIALLY_DEAD_KEY) or {}
    name = (face.get(OFFICIALLY_DEAD_FACE_NAME) or "").strip()
    if not name:
        return
    worn = create_persona(sheet, name=name, persona_type=PersonaType.ESTABLISHED)
    texts = {field: face.get(field, "").strip() for field in OFFICIALLY_DEAD_TEXT_FIELDS}
    if any(texts.values()):
        set_persona_profile(worn, **{field: text for field, text in texts.items() if text})
    set_active_persona(sheet, worn)
    primary.believed_deceased = True
    primary.save(update_fields=["believed_deceased"])
    try:
        node = sheet.kinsperson
    except ObjectDoesNotExist:
        node = None
    if node is not None:
        record_public_belief(node, believed_deceased=True)


def _write_alter_ego(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """A second face the character is not wearing (#4856, Shady Alter Ego): an established
    persona with the guise the player wrote, never worn here and never believed dead; the
    primary stays as it is. The caller checks that a held card asks for it. A blank face name
    writes nothing."""
    from world.character_creation.constants import (  # noqa: PLC0415
        ALTER_EGO_KEY,
        OFFICIALLY_DEAD_FACE_NAME,
        OFFICIALLY_DEAD_TEXT_FIELDS,
    )
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.services import create_persona, set_persona_profile  # noqa: PLC0415

    face = draft.draft_data.get(ALTER_EGO_KEY) or {}
    name = (face.get(OFFICIALLY_DEAD_FACE_NAME) or "").strip()
    if not name:
        return
    hidden = create_persona(sheet, name=name, persona_type=PersonaType.ESTABLISHED)
    texts = {field: face.get(field, "").strip() for field in OFFICIALLY_DEAD_TEXT_FIELDS}
    if any(texts.values()):
        set_persona_profile(hidden, **{field: text for field, text in texts.items() if text})


def _write_card_ties(draft: CharacterDraft, sheet: CharacterSheet, primary: Persona) -> None:
    """The ties the held cards open (#4856): for each card with an organization tie whose
    answer names one of the card's choices, a membership at the entry rank through
    ``join_organization`` (an ``OrganizationMembershipError`` logged and skipped) or starting
    renown at the Favored tier's floor through ``bump_organization_reputation``, unscaled
    (where the character begins, not regard gained in play). Nothing for a card left
    unanswered or an answer naming an organization no longer among the choices."""
    from world.character_creation.constants import (  # noqa: PLC0415
        TIE_KIND,
        TIE_ORGANIZATION_ID,
        TIES_KEY,
        FinalTouchesPrompt,
        TieKind,
    )
    from world.character_creation.offers import final_touches_cards  # noqa: PLC0415
    from world.societies.constants import OrganizationReputationCause  # noqa: PLC0415
    from world.societies.exceptions import OrganizationMembershipError  # noqa: PLC0415
    from world.societies.membership_services import join_organization  # noqa: PLC0415
    from world.societies.models import Organization  # noqa: PLC0415
    from world.societies.renown import bump_organization_reputation  # noqa: PLC0415
    from world.societies.types import FAVORED_FLOOR  # noqa: PLC0415

    answers = draft.draft_data.get(TIES_KEY) or {}
    if not answers:
        return
    asks = [a for a in final_touches_cards(draft) if a.prompt == FinalTouchesPrompt.TIE]
    for ask in asks:
        answer = answers.get(str(ask.distinction_id)) or {}
        org_id = answer.get(TIE_ORGANIZATION_ID)
        if org_id is None or org_id not in {c.id for c in ask.choices}:
            continue
        organization = Organization.objects.get(pk=org_id)
        if answer.get(TIE_KIND) == TieKind.MEMBERSHIP:
            try:
                join_organization(organization, primary)
            except OrganizationMembershipError as exc:
                logger.info(
                    "tie %s did not seat %s in %s: %s",
                    ask.name,
                    sheet.pk,
                    organization.name,
                    type(exc).__name__,
                )
        elif answer.get(TIE_KIND) == TieKind.RENOWN:
            bump_organization_reputation(
                primary,
                organization,
                FAVORED_FLOOR,
                cause=OrganizationReputationCause.CHARACTER_CREATION,
                scale_gain=False,
            )


def _write_crime_note(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Record the crime Jailbird's card asked the player to name (#4846, slice 5 of #4813).

    One staff-only ``justice.CharacterCrimeNote``, written only while a card the draft
    holds still asks the question (``FinalTouchesPrompt.CRIME``) and the answer names a
    kind. No ``PersonaHeat`` and no ``DeedCrimeTag``: nothing follows from it unless a GM
    picks it up (decision 6 of #4813). An unpicked card leaves a stale answer behind on
    the draft, and this is where it is ignored.
    """
    from world.character_creation.constants import (  # noqa: PLC0415
        CRIME_KEY,
        CRIME_KIND_ID,
        CRIME_LINE,
        FinalTouchesPrompt,
    )
    from world.character_creation.offers import final_touches_prompts  # noqa: PLC0415
    from world.justice.models import CharacterCrimeNote, CrimeKind  # noqa: PLC0415

    crime = draft.draft_data.get(CRIME_KEY) or {}
    kind_id = crime.get(CRIME_KIND_ID)
    if kind_id is None or FinalTouchesPrompt.CRIME not in final_touches_prompts(draft):
        return
    kind = CrimeKind.objects.filter(pk=kind_id).first()
    if kind is None:
        return
    CharacterCrimeNote.objects.create(
        sheet=sheet, crime_kind=kind, note=(crime.get(CRIME_LINE) or "").strip()
    )


def _create_enemy(
    draft: CharacterDraft,
    sheet: CharacterSheet,
    persona: Persona,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the placed character, for its start room
) -> None:
    """Write the priced enemy and collect the first of its debt (#3621).

    The row itself; the group's opinion of the character (the same reputation seam a
    Lineage answer's seed uses); and, for a society- or realm-reach group whose
    enforcing society covers where the character starts, pursuit heat there, pinned at
    the worst degree. A free-written enemy writes the row only, pending staff placement.

    The degree's mark is not granted here: it is a bundled ``DistinctionOffer`` line on
    the enemy chapter opened by the degree (#3709), which ``reconcile_offer_picks`` folds
    into the draft's ``distinctions`` list before ``_apply_character_mechanics`` runs,
    so it goes through the one ``_create_distinctions`` write path (#3675).
    """
    from world.character_creation.constants import ENEMY_REPUTATION_SEED  # noqa: PLC0415
    from world.character_creation.enemies import resolve_enemy  # noqa: PLC0415
    from world.character_creation.sheet_writers import set_enemy  # noqa: PLC0415
    from world.societies.constants import OrganizationReputationCause  # noqa: PLC0415
    from world.societies.models import Organization  # noqa: PLC0415
    from world.societies.renown import bump_organization_reputation  # noqa: PLC0415

    resolved = resolve_enemy(draft)
    if resolved is None:
        return
    org = (
        Organization.objects.filter(pk=resolved.organization_id).select_related("society").first()
        if resolved.organization_id
        else None
    )
    # Peek, don't read: a plain dict lookup never triggers the ``enemy_rows`` cached
    # property's query. Only an already-warm cache needs the append below - a cold
    # one reloads fresh (this enemy included) whenever something next reads it.
    cached_enemy_rows = sheet.__dict__.get("enemy_rows")
    enemy = set_enemy(
        sheet,
        validate=False,
        kind=resolved.kind,
        organization=org,
        figure_name=resolved.figure_name,
        power_tier=resolved.power_tier,
        reach=resolved.reach,
        degree=resolved.degree,
        price=resolved.price,
        why=resolved.why,
        public_line=resolved.public_line,
        status=resolved.status,
        reason_id=resolved.reason_id,
    )
    if cached_enemy_rows is not None:
        sheet.enemy_rows = [*cached_enemy_rows, enemy]
    if org is not None:
        bump_organization_reputation(
            persona,
            org,
            ENEMY_REPUTATION_SEED[resolved.degree],
            cause=OrganizationReputationCause.CHARACTER_CREATION,
            scale_gain=False,
        )

    _seed_enemy_heat(resolved, org, persona, character)


def _seed_enemy_heat(
    resolved: ResolvedEnemy,
    org: Organization | None,
    persona: Persona,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the placed character, for its start room
) -> None:
    """Pursuit heat where the character starts, when the enemy's society enforces there.

    Only a society- or realm-reach group, from ruined upward; pinned at the worst degree.
    A group whose enforcing society does not cover the start seeds nothing: reach is
    measured where the character plays (issue rule 2).
    """
    from world.character_creation.constants import (  # noqa: PLC0415
        ENEMY_HEAT_PIN_DAYS,
        ENEMY_HEAT_SEED,
    )
    from world.character_sheets.types import EnemyDegree, EnemyKind  # noqa: PLC0415
    from world.justice.models import HeatSource, PersonaHeat  # noqa: PLC0415
    from world.justice.services import area_for_room, enforcing_society_for  # noqa: PLC0415
    from world.societies.constants import EnemyReach  # noqa: PLC0415

    heat_amount = ENEMY_HEAT_SEED.get(resolved.degree, 0)
    if (
        not heat_amount
        or resolved.kind != EnemyKind.GROUP
        or resolved.reach not in (EnemyReach.SOCIETY, EnemyReach.REALM)
        or org is None
        or org.society_id is None
        or character.location is None
    ):
        return
    area = area_for_room(character.location)
    if area is None or enforcing_society_for(area) != org.society:
        return
    with transaction.atomic():
        row, _ = PersonaHeat.objects.get_or_create(persona=persona, area=area, society=org.society)
        row.value = row.value + heat_amount
        if resolved.degree == EnemyDegree.DESTROY:
            row.pinned_until = timezone.now() + timedelta(days=ENEMY_HEAT_PIN_DAYS)
        row.save(update_fields=["value", "pinned_until", "updated_date"])
        HeatSource.objects.create(heat=row, deed=None, amount=heat_amount)


def _introduction_questions(kind: str) -> list[str]:
    """The three questions of an Introduction: the CG copy rows, else the constants."""
    from world.character_creation.constants import (  # noqa: PLC0415
        APPLICATION_QUESTIONS,
        FIRST_JOURNAL_QUESTIONS,
        INTRODUCTION_APPLICATION,
    )
    from world.character_creation.models import CGExplanation  # noqa: PLC0415

    defaults = (
        APPLICATION_QUESTIONS if kind == INTRODUCTION_APPLICATION else FIRST_JOURNAL_QUESTIONS
    )
    keys = [f"{kind}_q{i + 1}" for i in range(len(defaults))]
    rows = {row.key: row.text for row in CGExplanation.objects.filter(key__in=keys)}
    return [rows.get(key) or default for key, default in zip(keys, defaults, strict=True)]


def first_journal_offered(draft: CharacterDraft) -> bool:
    """The First Journal is offered to an Arx start; anyone else writes one in play."""
    from world.character_creation.constants import ARX_REALM_NAME  # noqa: PLC0415

    area = draft.selected_area
    return area is not None and area.realm is not None and area.realm.name == ARX_REALM_NAME


def whisper_lines(draft: CharacterDraft) -> list[str]:
    """The Whispers Introduction's rumors, one per non-blank line (#3621, #5206).

    Finalize writes each as a Secret about the character with gossip heat
    (``_seed_whispers``); the waiting sheet lists the same lines as the character's own
    secrets before they exist.
    """
    from world.character_creation.constants import INTRODUCTION_WHISPERS  # noqa: PLC0415

    intros = draft.draft_data.get("introductions") or {}
    whispers = intros.get(INTRODUCTION_WHISPERS) if isinstance(intros, dict) else None
    if not isinstance(whispers, str):
        return []
    return [line.strip() for line in whispers.splitlines() if line.strip()]


def planned_introductions(
    draft: CharacterDraft, *, fallback_name: str
) -> list[PlannedIntroduction]:
    """The Introductions a draft answered, as the white journals finalize writes (#3621).

    The First Journal (an Arx start only) and the Application assemble question and answer
    pairs, answered ones only; the Whispers keep one rumor per line (``whisper_lines``). A
    skipped Introduction is left out. ``fallback_name`` titles the First Journal when the
    draft has no first name. The read half of ``_write_introductions``; the waiting sheet's
    Actor's Sheet lists the same entries (#5206).
    """
    from world.character_creation.constants import (  # noqa: PLC0415
        APPLICATION_TITLE,
        INTRODUCTION_APPLICATION,
        INTRODUCTION_FIRST_JOURNAL,
        WHISPERS_TITLE,
    )
    from world.journals.constants import JournalKind  # noqa: PLC0415

    intros = draft.draft_data.get("introductions") or {}
    if not intros or not isinstance(intros, dict):
        return []

    def answered(kind: str) -> str:
        answers = intros.get(kind) or []
        pairs = [
            f"{question}\n{answer.strip()}"
            for question, answer in zip(_introduction_questions(kind), answers, strict=False)
            if isinstance(answer, str) and answer.strip()
        ]
        return "\n\n".join(pairs)

    planned: list[PlannedIntroduction] = []
    if first_journal_offered(draft):
        body = answered(INTRODUCTION_FIRST_JOURNAL)
        if body:
            first_name = draft.draft_data.get("first_name") or fallback_name
            planned.append(
                PlannedIntroduction(
                    kind=JournalKind.FIRST_JOURNAL, title=f"{first_name}'s First Journal", body=body
                )
            )
    body = answered(INTRODUCTION_APPLICATION)
    if body:
        planned.append(
            PlannedIntroduction(kind=JournalKind.APPLICATION, title=APPLICATION_TITLE, body=body)
        )
    lines = whisper_lines(draft)
    if lines:
        planned.append(
            PlannedIntroduction(
                kind=JournalKind.WHISPERS, title=WHISPERS_TITLE, body="\n".join(lines)
            )
        )
    return planned


def _write_introductions(
    draft: CharacterDraft,
    sheet: CharacterSheet,
    persona: Persona,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the placed character, for its start room
) -> None:
    """Write the Introductions the player answered as white journals (#3621).

    The entries are ``planned_introductions``. Each Whispers line also becomes a Level-1
    player-flavor Secret about the character with gossip heat seeded in the start region,
    so it is overhearable at a hub from day one. Journal XP applies as for any entry when
    the character has an account to award.
    """
    from world.journals.services import create_journal_entry  # noqa: PLC0415

    award_xp = character.db_account is not None
    for entry in planned_introductions(draft, fallback_name=persona.name):
        create_journal_entry(
            author=sheet,
            title=entry.title,
            body=entry.body,
            is_public=True,
            award_weekly_xp=award_xp,
            kind=entry.kind,
        )
    lines = whisper_lines(draft)
    if lines:
        _seed_whispers(sheet, persona, character, lines)


def _seed_whispers(
    sheet: CharacterSheet,
    persona: Persona,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the placed character, for its start room
    lines: list[str],
) -> None:
    """Each Whispers line: a Level-1 player-flavor Secret with heat at the start room's own
    area, climbing from there like any rumor (#4085)."""
    from world.character_creation.constants import WHISPERS_SEED_HEAT  # noqa: PLC0415
    from world.justice.services import area_for_room  # noqa: PLC0415
    from world.secrets.constants import SecretLevel, SecretProvenance  # noqa: PLC0415
    from world.secrets.gossip import climb_gossip  # noqa: PLC0415
    from world.secrets.models import SecretGossip  # noqa: PLC0415
    from world.secrets.services import author_secret  # noqa: PLC0415

    area = area_for_room(character.location) if character.location is not None else None
    for line in lines:
        secret = author_secret(
            subject_sheet=sheet,
            provenance=SecretProvenance.PLAYER_FLAVOR,
            level=SecretLevel.UNCOMMON_KNOWLEDGE,
            content=line,
            subject_aware=True,
            author_persona=persona,
        )
        if area is not None:
            climb_gossip(
                SecretGossip.objects.create(secret=secret, area=area, heat=WHISPERS_SEED_HEAT)
            )


def _bind_kinship_node(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Bind the new PC into the kinship graph (#2062).

    Priority: an explicitly claimed appable node → a mint from a claimed
    pool → a self-serve node in the draft's family (or familyless). CG
    deferral (``defer_parents``) simply records no parent edges — the
    deferred positions get created when defined later. Best-effort: a
    kinship refusal (e.g. a slot claimed moments earlier by someone else)
    must not strand finalization, so it logs and falls back to self-serve.
    """
    from world.roster.services.kinship import (  # noqa: PLC0415
        KinshipServiceError,
        claim_appable_node,
        ensure_node_for_sheet,
        mint_from_pool,
    )

    try:
        if draft.claimed_kin_slot is not None:
            node = claim_appable_node(node=draft.claimed_kin_slot, sheet=sheet)
            _stamp_layered_species(draft, node)
            _mark_adoption(draft, node)
            _pin_heredity_back_inference(draft, node)
            return
        if draft.claimed_kin_pool is not None:
            node = mint_from_pool(draft.claimed_kin_pool, created_by=draft.account)
            claim_appable_node(node=node, sheet=sheet)
            _stamp_layered_species(draft, node)
            _mark_adoption(draft, node)
            _pin_heredity_back_inference(draft, node)
            return
    except KinshipServiceError:
        logger.exception(
            "Kinship slot claim failed for draft %s; falling back to self-serve node.",
            draft.pk,
        )
    node = ensure_node_for_sheet(sheet, family=draft.family)
    _stamp_layered_species(draft, node)
    _bind_invented_parents(draft, node)
    _mark_adoption(draft, node)
    _pin_heredity_back_inference(draft, node)


def _draft_parentage(draft: CharacterDraft) -> str:
    """The chosen Upbringing's parentage; known when no Upbringing is chosen (#4024)."""
    template = draft.selected_origin_template
    return template.parentage if template is not None else Parentage.KNOWN


def _mark_adoption(draft: CharacterDraft, node: Kinsperson) -> None:
    """Record an adoptive Upbringing's family as adoptive (#4024).

    Every path that lands the PC in a family writes a BORN membership and, where
    parents exist, blood or Tree edges (``create_person``, a claimed kin slot's
    authored parents, a pool mint). For an adoptive Upbringing the PC entered the
    family by adoption, so the open BORN membership becomes ADOPTED (the name
    display then wears the family's taken-in particle, #3261) and every parent
    edge becomes ADOPTIVE. Runs before the finalize-time name alias sync.
    """
    if _draft_parentage(draft) != Parentage.ADOPTIVE:
        return
    for membership in FamilyMembership.objects.filter(
        kinsperson=node, ended_at__isnull=True, basis=MembershipBasis.BORN
    ):
        membership.basis = MembershipBasis.ADOPTED
        membership.save(update_fields=["basis"])
    for edge in ParentageEdge.objects.filter(child=node):
        edge.kind = ParentageKind.ADOPTIVE
        edge.is_ritual_invoker = False
        edge.save(update_fields=["kind", "is_ritual_invoker"])


def _resolve_draft_gender(gender_id: object) -> Gender | None:
    """Resolve a draft_data gender id defensively (stale ids are not fatal)."""
    from world.character_sheets.models import Gender  # noqa: PLC0415

    if not gender_id:
        return None
    return Gender.objects.filter(pk=gender_id).first()


def _bind_invented_parents(draft: CharacterDraft, child_node: Kinsperson) -> None:
    """Create NAME_ONLY parent nodes + edges for player-invented parents (#2815).

    Different-gender couples get BIOLOGICAL edges; same-gender couples route
    through TREE_OF_SOULS with the line parent as ritual invoker (the Tree
    exists in part so same-sex couples can have children). Player-invented
    parents are always band-null, so maternal dominance holds by construction.
    """
    from world.roster.services.kinship import create_person, record_parentage  # noqa: PLC0415

    if _draft_parentage(draft) == Parentage.UNKNOWN:
        # No known parents (#4024): any names left in the draft from an earlier
        # Upbringing are not parents of this character.
        return
    if draft.resolve_family_path() in (FamilyPath.CLAIMED, FamilyPath.NONE):
        # Names the player typed on another path stay on the draft (#5773) and are not this
        # character's parents: an established family is joined through a seat (#5130), whose
        # parents staff wrote, and "No family" asks for none.
        return
    line_name = str(draft.draft_data.get("line_parent_name", "")).strip()
    other_name = str(draft.draft_data.get("other_parent_name", "")).strip()
    if not line_name and not other_name:
        return

    line_gender = _resolve_draft_gender(draft.draft_data.get("line_parent_gender_id"))
    other_gender = _resolve_draft_gender(draft.draft_data.get("other_parent_gender_id"))
    same_gender = line_gender is not None and line_gender == other_gender
    kind = ParentageKind.TREE_OF_SOULS if same_gender else ParentageKind.BIOLOGICAL

    # A fate on each named parent (#4870): dead or missing, else alive.
    line_fate = draft.draft_data.get(LINE_PARENT_FATE_KEY) or ParentFate.ALIVE
    other_fate = draft.draft_data.get(OTHER_PARENT_FATE_KEY) or ParentFate.ALIVE
    line_parent = None
    if line_name:
        line_parent = create_person(
            name=line_name,
            family=draft.family,
            gender=line_gender,
            is_deceased=line_fate == ParentFate.DEAD,
            created_by=draft.account,
        )
        _mark_missing(line_parent, line_fate == ParentFate.MISSING)
        line_edge = record_parentage(child=child_node, parent=line_parent, kind=kind)
        if same_gender:
            line_edge.is_ritual_invoker = True
            line_edge.save(update_fields=["is_ritual_invoker"])
    if other_name:
        other_parent = create_person(
            name=other_name,
            gender=other_gender,
            is_deceased=other_fate == ParentFate.DEAD,
            created_by=draft.account,
        )
        _mark_missing(other_parent, other_fate == ParentFate.MISSING)
        _set_other_parent_species(draft, other_parent)
        record_parentage(child=child_node, parent=other_parent, kind=kind)


def _set_other_parent_species(draft: CharacterDraft, other_parent: Kinsperson) -> None:
    """Record the species the player named for the other parent, when they named one.

    A vampire parent is named with their Life Before Undeath (#5612).
    """
    species = draft.second_parent_species
    if species is None:
        return
    other_parent.species = species
    other_parent.base_species = draft.second_parent_base_species if species.is_layered else None
    other_parent.save(update_fields=["species", "base_species"])


def _stamp_layered_species(draft: CharacterDraft, node: Kinsperson) -> None:
    """Record a vampire or dhampir's two species on their family-tree node (#5612).

    Their own children read the node: a dominant vampire parent's child is a
    dhampir of the node's base species. A node staff gave another species is left
    alone.
    """
    base = draft.layered_base_species
    species = draft.selected_species
    if base is None or species is None:
        return
    if node.species_id not in (None, species.pk):
        return
    node.species = species
    node.base_species = base
    node.save(update_fields=["species", "base_species"])


def _mark_missing(person: Kinsperson, missing: bool) -> None:
    """Set ``is_missing`` on a freshly made node when its fate says so (#4870)."""
    if missing:
        person.is_missing = True
        person.save(update_fields=["is_missing"])


def _pin_dominant_parent_species(
    lines: list[ParentLine], species: Species, base: Species | None
) -> None:
    """Give the dominant-line parent the child's species when nobody recorded one.

    A vampire child's mother was alive at the birth: she is the base species (#5612).
    A dhampir's dominant parent is always a declared vampire.
    """
    dominant = next((line for line in lines if line.is_dominant_role), None)
    parent = dominant.kinsperson if dominant is not None else None
    if parent is None or parent.species is not None:
        return
    parent.species = species if base is None or species.base_from_parent else base
    parent.save(update_fields=["species"])


def _pin_heredity_back_inference(draft: CharacterDraft, child_node: Kinsperson) -> None:
    """Approval-time back-inference pinning (#2815).

    The undefined dominant-line parent acquires the child's species; each color
    the child took from a parent's species list is recorded on that parent as a
    pinned trait value. get_or_create never clobbers an existing pin — earlier
    siblings' definitions win.
    """
    if _draft_parentage(draft) != Parentage.KNOWN:
        # Adoptive parents pass nothing by blood; no known parents, no one to pin to (#4024).
        return
    from world.roster.models import KinspersonTraitValue  # noqa: PLC0415
    from world.roster.services.heredity import (  # noqa: PLC0415
        allowed_trait_options,
        derive_lines_for_child,
    )

    species = draft.selected_species
    if species is None:
        return
    lines = derive_lines_for_child(child_node)
    if not lines:
        return

    base = draft.layered_base_species
    _pin_dominant_parent_species(lines, species, base)

    # A pick from an unrecorded parent's species list is recorded on that parent, so
    # later siblings match (ADR-0173). A pick of a color a parent already has
    # recorded needs nothing written (#5605).
    picks = {
        option_id
        for option_id in (draft.draft_data.get("form_traits") or {}).values()
        if isinstance(option_id, int)
    }
    for entry in allowed_trait_options(species, lines, base).inherited:
        if entry.recorded or entry.parent is None:
            continue
        for option in entry.options:
            if option.pk in picks:
                KinspersonTraitValue.objects.get_or_create(
                    kinsperson=entry.parent,
                    trait=entry.trait,
                    defaults={"option": option},
                )


def _build_character_full_name(draft: CharacterDraft) -> str:
    """
    Build the character's full name from draft data.

    Uses the family name if a family is set, or the name of the house the draft
    defines, which ``_found_defined_house`` builds later (#5773). Otherwise tries to derive
    a surname from the selected tarot card (for familyless characters).
    """
    first_name = draft.draft_data.get("first_name", "")
    family_name = draft.family.name if draft.family else draft.defined_family_name()
    if not family_name:
        # Try tarot surname for familyless characters (best-effort)
        tarot_card_name = draft.draft_data.get("tarot_card_name")
        if tarot_card_name:
            from world.tarot.models import TarotCard  # noqa: PLC0415

            try:
                tarot_card = TarotCard.objects.get(name=tarot_card_name)
                is_reversed = draft.draft_data.get("tarot_reversed", False)
                family_name = tarot_card.get_surname(is_reversed)
            except (TarotCard.DoesNotExist, KeyError, TypeError):
                logger.exception(
                    "Failed to resolve tarot surname for card_name=%s",
                    tarot_card_name,
                )

    if family_name:
        return f"{first_name} {family_name}"
    return first_name


def _grant_prelude_mission(draft: CharacterDraft, character: ObjectDB, persona: Persona) -> None:
    """Auto-grant the Beginning's prelude Mission at CG finalization (#2470).

    No-op when the draft has no Beginning, or the Beginning has no authored
    ``prelude_mission`` (e.g. content not written yet for that Beginning).

    Deliberately NOT best-effort, unlike the kinship/house-claim grants below:
    a misconfigured template (e.g. no entry node) is a content-authoring bug,
    not contention, and must fail finalization loudly rather than silently
    mint a character missing its designed, non-replayable first-hour content.
    """
    beginnings = draft.selected_beginnings
    if beginnings is None or beginnings.prelude_mission is None:
        return
    from world.missions.services.run import staff_assign_mission  # noqa: PLC0415

    staff_assign_mission(beginnings.prelude_mission, character, persona=persona)


def _grant_orientation_mission(
    _draft: CharacterDraft, character: ObjectDB, persona: Persona
) -> None:
    """Auto-grant the Academy orientation Mission at CG finalization (#2479).

    The orientation mission funnels the new Gifted toward the intake Ritual of
    the Durance. It is best-effort: if the MissionTemplate row has not been
    seeded yet, the character is created without it and can be granted later.
    """
    from world.missions.services.run import staff_assign_mission  # noqa: PLC0415
    from world.seeds.character_creation import ensure_orientation_mission  # noqa: PLC0415

    template = ensure_orientation_mission()
    if template is None:
        return
    staff_assign_mission(template, character, persona=persona)


def _finalize_origin_slots(
    sheet: CharacterSheet,
    draft: CharacterDraft,
    visible_slot_ids: set[int],
) -> None:
    """Upsert every visible answered question (#2478, #3617, #3660).

    Called from ``_apply_sheet_demographics`` whenever the draft carries any
    Upbringing answer (text, pick, anchor, or named figure). ``visible_slot_ids``
    (from ``CharacterDraft.visible_origin_slot_ids``) excludes slots the resolved
    family path hides; an answer left over from before a path switch is ignored
    here, not persisted (#3617 review). The organization behind each question's
    answer is resolved through ``anchor_for`` rather than read straight off
    ``answers.anchors``, so an OWN_FAMILY/SERVED_HOUSE GROUP question (which
    stores no anchor at all) and a PERSON question naming someone inside an
    earlier group both land on the right ``Organization`` (#3660). State refresh
    is deferred to the caller (after ``profile.save()``) so
    ``refresh_origin_story_state`` sees the Background the player wrote.
    """
    from world.character_creation.questionnaire import DraftAnswers, anchor_for  # noqa: PLC0415
    from world.societies.models import Organization  # noqa: PLC0415

    answers = DraftAnswers.from_draft(draft)
    slot_ids = (
        set(answers.texts) | set(answers.picks) | set(answers.anchors) | set(answers.figures)
    ) & visible_slot_ids
    slots = {s.id: s for s in OriginTemplateSlot.objects.filter(pk__in=slot_ids)}
    anchor_by_slot_id = {
        slot_id: anchor_for(slots[slot_id], draft, answers)
        for slot_id in slot_ids
        if slot_id in slots
    }
    org_ids = {org_id for org_id in anchor_by_slot_id.values() if org_id is not None}
    orgs = {o.pk: o for o in Organization.objects.filter(pk__in=org_ids)}
    for slot_id in sorted(slot_ids, key=lambda sid: slots[sid].sort_order if sid in slots else 0):
        slot = slots.get(slot_id)
        if slot is None:
            logger.warning("Origin slot id %s not found during finalize; skipping.", slot_id)
            continue
        choice = None
        choice_id = answers.picks.get(slot_id)
        if choice_id is not None:
            choice = OriginTemplateSlotChoice.objects.filter(pk=choice_id, slot=slot).first()
            if choice is None:
                logger.warning(
                    "Origin choice %s not on slot %s; skipping choice.", choice_id, slot.pk
                )
        organization = orgs.get(anchor_by_slot_id.get(slot_id))
        figure = answers.figures.get(slot_id, "") if slot.kind == QuestionKind.PERSON else ""
        value = answers.texts.get(slot_id, "")
        if not value and choice is None and organization is None and not figure:
            continue
        set_origin_slot(sheet, slot, value, choice, organization=organization, figure_name=figure)


def _finalize_beats(sheet: CharacterSheet, draft: CharacterDraft) -> int:
    """Write one ``CharacterOriginSlot`` row per beat the draft took (#4124).

    Called from ``_apply_sheet_demographics``. A taken beat becomes a beat row
    carrying its unknown state and the optional line; its answers are ordinary
    distinctions, written by ``_create_distinctions`` with the beat as their
    source. Returns how many rows were written.
    """
    from world.character_creation.offers import beats_for  # noqa: PLC0415

    written = 0
    for entry in beats_for(draft):
        if not entry.taken:
            continue
        CharacterOriginSlot.objects.update_or_create(
            sheet=sheet,
            beat_id=entry.beat_id,
            defaults={"slot": None, "unknown": entry.unknown, "value": entry.line},
        )
        written += 1
    return written


def _set_demographics(sheet: CharacterSheet, draft: CharacterDraft) -> None:
    """Apply gender, pronouns, age axes, birthday, species, and family from the draft."""
    if draft.selected_gender:
        sheet.gender = draft.selected_gender
        # Auto-derive pronouns from gender
        _set_pronouns_from_gender(sheet, draft.selected_gender)
    if draft.age:
        sheet.matured_years = draft.age
        # #4124: milestones at or below the creation age never bank; the beats of
        # the life are the experience, and the first milestone crossed at the
        # table is the first earned.
        sheet.maturation_floor = draft.age
        sheet.ic_birth_year = _derive_ic_birth_year(draft)
    if draft.birthday_month and draft.birthday_day:
        sheet.birthday_month = draft.birthday_month
        sheet.birthday_day = draft.birthday_day
    if draft.selected_species:
        sheet.species = draft.selected_species
        # Life Before Undeath (#5612); None for a species that is not layered.
        sheet.base_species = draft.layered_base_species
    if draft.family:
        sheet.family = draft.family


def _materialize_named_family(draft: CharacterDraft) -> None:
    """Create and bind the NAMED-path family before the character name is built (#3648).

    Must run before ``_build_character_full_name`` in both ``finalize_character``
    and ``finalize_gm_character``. Builds the full package (org, aspects,
    features, fealty to the served house, kin pool) through the same builder the
    noble claim uses; ``influence`` is always 0 (ADR-0268). Idempotent on
    ``draft.family_id``.
    """
    from world.societies.houses.creator import build_family_org  # noqa: PLC0415

    if draft.family_id is not None:
        return
    if draft.resolve_family_path() != FamilyPath.NAMED:
        return
    template = draft.resolve_family_template()
    if template is None:
        msg = "Choose a family template"
        raise DraftIncompleteError(msg)
    name = str(draft.draft_data.get("new_family_name", "")).strip()
    picks = {
        int(definition_id): [int(option_id) for option_id in option_ids]
        for definition_id, option_ids in (draft.draft_data.get("family_facet_picks") or {}).items()
    }
    from world.character_creation.questionnaire import picked_family_standing  # noqa: PLC0415
    from world.character_creation.validators import _draft_crew_slot  # noqa: PLC0415
    from world.societies.houses.creator import validate_patron_pick  # noqa: PLC0415

    family, _org = build_family_org(
        template,
        name,
        facet_picks=picks,
        patron=validate_patron_pick(
            template=template,
            patron_being_id=draft.draft_data.get(FAMILY_PATRON_BEING_ID),
        ),
        served_house=draft.served_house,
        created_by=draft.account,
        origin_realm=draft.selected_area.realm if draft.selected_area else None,
        influence=0,
        home_domain=_home_domain(draft),
        standing=picked_family_standing(draft),
        crew_slot=_draft_crew_slot(draft) if template.founds_a_crew else None,
    )
    draft.family = family
    draft.save(update_fields=["family"])


def _home_domain(draft: CharacterDraft) -> Domain | None:
    """The land a new landless family's businesses stand on (#4060 slice 4).

    The first owned Domain up the starting room's area chain (a city, its
    Lord Mayor's), else the realm's capital city's Domain; ``None`` when the
    realm has no such land yet, in which case the family gets no businesses.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.areas.models import Area  # noqa: PLC0415
    from world.societies.houses.models import Domain  # noqa: PLC0415

    starting_area = draft.selected_area
    if starting_area is None:
        return None
    chain: list[int] = []
    try:
        node = starting_area.default_starting_room.room_profile.area
    except (AttributeError, ObjectDoesNotExist):
        node = None
    while node is not None and len(chain) < 10:  # noqa: PLR2004 - defensive walk cap
        chain.append(node.pk)
        node = node.parent
    if chain:
        domain = (
            Domain.objects.filter(area_id__in=chain, owner_org__isnull=False)
            .order_by("area__level")
            .first()
        )
        if domain is not None:
            return domain
    capital = Area.objects.filter(realm=starting_area.realm, is_capital=True).first()
    if capital is None:
        return None
    domain = Domain.objects.filter(area=capital, owner_org__isnull=False).first()
    if domain is not None:
        return domain
    # A capital that is a kingdom's or a duchy's rung has no Domain of its own (#5069):
    # the family's businesses stand on the crown's seat barony, the grid they can reach.
    from world.societies.houses.almanach import title_on_area  # noqa: PLC0415

    title = title_on_area(capital)
    if title is None or title.house_id is None or title.seat_domain_id is None:
        return None
    return title.seat_domain


def _derive_ic_birth_year(draft: CharacterDraft) -> int | None:
    """IC birth year from the draft age, or None when unknowable (#2756).

    A heritage flagged ``chronological_age_unknown`` (Sleepers) leaves the
    birth year null — nobody, the player included, knows how many years have
    truly passed. Also null when no game clock exists.
    """
    beginnings = draft.selected_beginnings
    heritage = beginnings.heritage if beginnings else None
    if heritage is not None and heritage.chronological_age_unknown:
        return None
    from world.game_clock.services import get_ic_now  # noqa: PLC0415

    ic_now = get_ic_now()
    if ic_now is None:
        return None
    return ic_now.year - draft.age


def _set_tarot_card(sheet: CharacterSheet, draft: CharacterDraft) -> None:
    """Best-effort set the tarot card and reversed flag from draft_data."""
    tarot_card_name = draft.draft_data.get("tarot_card_name")
    if not tarot_card_name:
        return
    from world.tarot.models import TarotCard  # noqa: PLC0415

    try:
        sheet.tarot_card = TarotCard.objects.get(name=tarot_card_name)
        sheet.tarot_reversed = draft.draft_data.get("tarot_reversed", False)
    except (TarotCard.DoesNotExist, KeyError, TypeError):
        logger.exception(
            "Failed to set tarot card on CharacterSheet for card_name=%s",
            tarot_card_name,
        )


def _set_heritage(sheet: CharacterSheet, draft: CharacterDraft) -> None:
    """Set heritage from Beginnings if available, otherwise default to Normal."""
    from world.character_sheets.models import Heritage  # noqa: PLC0415

    if draft.selected_beginnings and draft.selected_beginnings.heritage:
        sheet.heritage = draft.selected_beginnings.heritage
        return
    normal_heritage, _ = Heritage.objects.get_or_create(
        name="Normal",
        defaults={
            "description": "Standard upbringing with known family.",
            "is_special": False,
            "family_known": True,
        },
    )
    sheet.heritage = normal_heritage


def _set_origin_realm(sheet: CharacterSheet, draft: CharacterDraft) -> None:
    """Set origin realm from the selected starting area if present."""
    if draft.selected_area and draft.selected_area.realm:
        sheet.origin_realm = draft.selected_area.realm


def _set_beginnings(sheet: CharacterSheet, draft: CharacterDraft) -> None:
    """Record the chosen Beginnings as where play began (#3775), through ``set_beginnings``.

    The draft is deleted at the end of finalize, so this row is the only record
    of the character's origin afterwards. Idempotent: a re-run finds the row.
    """
    if not draft.selected_beginnings:
        return
    from world.character_creation.sheet_writers import set_beginnings  # noqa: PLC0415

    set_beginnings(sheet, draft.selected_beginnings)


def _ensure_profile(sheet: CharacterSheet) -> Profile:
    """Return the sheet's true_profile, creating one if missing."""
    profile = sheet.true_profile
    if profile is not None:
        return profile
    from world.character_sheets.models import Profile  # noqa: PLC0415

    profile = Profile.objects.create()
    sheet.true_profile = profile
    return profile


def _set_descriptive_text(sheet: CharacterSheet, draft: CharacterDraft) -> bool:
    """Apply descriptive/profile text fields from the draft's draft_data.

    additional_desc is appearance text (stays on the sheet); the narrative bio
    lives on true_profile now (#1270). The Background is the one free text the
    player wrote at Final Touches, word for word (#5178, ruled 2026-11-17): nothing
    the game composes from the answers or the picks is added to it, and a player
    who wrote nothing has an empty Background. The Upbringing answers and the
    beats are still written as rows (#2478, #3617, #3660, #4124), the answers
    filtered to the slots visible on the resolved family path. Returns whether any
    Upbringing answer was present, so the caller can refresh state.
    """
    draft_data = draft.draft_data
    if draft_data.get("description"):
        sheet.additional_desc = draft_data["description"]

    profile = _ensure_profile(sheet)
    answers_present = any(
        draft_data.get(k)
        for k in ("origin_slots", "origin_choices", "origin_anchors", "origin_figures")
    )
    if answers_present:
        _finalize_origin_slots(sheet, draft, draft.visible_origin_slot_ids())
    _finalize_beats(sheet, draft)
    background = draft_data.get(BACKGROUND_KEY)
    if isinstance(background, str) and background.strip():
        profile.background = background.strip()
    # Concept and quote are set directly at CG; the versioned write path takes over on
    # the first post-CG edit.
    if draft_data.get("concept"):
        profile.concept = draft_data["concept"]
    if draft_data.get("quote"):
        profile.quote = draft_data["quote"]
    profile.save()
    return answers_present


def _set_physical_characteristics(sheet: CharacterSheet, draft: CharacterDraft) -> None:
    """Apply height and build (plus derived weight) from the draft."""
    if draft.height_inches:
        sheet.true_height_inches = draft.height_inches
    if draft.build:
        sheet.build = draft.build
        # Calculate weight if we have both height and build
        if draft.height_inches:
            sheet.weight_pounds = calculate_weight(draft.height_inches, draft.build)


def _apply_sheet_demographics(sheet: CharacterSheet, draft: CharacterDraft) -> None:
    """
    Populate demographic, heritage, descriptive, and physical fields on a CharacterSheet
    from a CharacterDraft and save it.

    Covers: gender/pronouns, age, species, family, tarot, heritage, origin realm,
    descriptive text (description/background/concept/quote), and
    physical characteristics (height/build/weight).
    """
    _set_demographics(sheet, draft)
    _set_tarot_card(sheet, draft)
    _set_heritage(sheet, draft)
    _set_origin_realm(sheet, draft)
    _set_beginnings(sheet, draft)

    answers_present = _set_descriptive_text(sheet, draft)
    # Refresh origin-story state now that the assembled prose is persisted (#2478).
    if answers_present:
        refresh_origin_story_state(sheet)

    _set_physical_characteristics(sheet, draft)
    sheet.save()


def _create_playable_character(full_name: str) -> tuple[ObjectDB, CharacterSheet, Persona]:
    """Create the Character + CharacterSheet + PRIMARY Persona a player will play (#4544).

    ``create_character_with_sheet`` leaves Evennia's default ``puppet:pperm(Developer)``,
    so the player who holds the character's tenure passed ``can_puppet_character`` and was
    then refused by ``puppet_object``. Both finalize paths (player and GM) create their
    character here, so the roster entry they go on to make is playable by whoever the
    availability check lets play it. The lock is set here, not inside
    ``create_character_with_sheet``, because that primitive also builds characters nobody
    plays (the narrator, functionaries, NPC assets, trainers), which keep the default.
    """
    from world.roster.services.staff_characters import ensure_playable_lock  # noqa: PLC0415

    character, sheet, persona = create_character_with_sheet(
        character_key=full_name,
        primary_persona_name=full_name,
    )
    # A rollback does not reach the room's kept contents: everybody there would see them.
    forget_objects(character)
    ensure_playable_lock(character)
    return character, sheet, persona


def _apply_character_mechanics(
    character: ObjectDB,
    draft: CharacterDraft,
) -> None:
    """
    Create stat trait values, skills, goals, distinctions, path history, and post-CG
    bonuses for the character from draft data.

    Centralized so both player and GM finalize flows share the same mechanics setup.
    """
    from world.items.services.narrative_grants import apply_starting_items  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue, Trait, TraitType  # noqa: PLC0415

    _create_stat_values(character, draft, Trait, TraitType, CharacterTraitValue)
    _create_skill_values(character, draft)
    _build_and_create_goals(character, draft)
    _create_distinctions(character, draft)
    apply_starting_items(character.sheet_data, draft.selected_beginnings)
    _create_worship_declaration(character, draft)
    _create_path_history(character, draft)
    _stamp_default_class_level(character)
    _establish_chosen_patronage(character, draft)
    _apply_post_cg_bonuses(character, draft, CharacterTraitValue)


def _create_stat_values(
    character: ObjectDB,
    draft: CharacterDraft,
    _trait_cls: Any,
    _trait_type_cls: Any,
    _character_trait_value_cls: Any,
) -> None:
    """Write the draft's stat allocations through ``set_stat_values`` (#3988).

    Draft allocations are stored units (10 to 50, #5091); the shared writer stamps
    each new row's ``CharacterTraitChange`` (#3055).
    """
    from world.character_creation.sheet_writers import set_stat_values  # noqa: PLC0415
    from world.traits.models import TraitChangeSource  # noqa: PLC0415

    # `or {}`: a client that clears the key leaves it holding None (#5199).
    stats = draft.draft_data.get("stats") or {}
    if not stats:
        return
    traits_by_name = {
        trait.name: trait
        for trait in _trait_cls.objects.filter(
            name__in=list(stats), trait_type=_trait_type_cls.STAT
        )
    }
    set_stat_values(
        character.sheet_data,
        {traits_by_name[name]: value for name, value in stats.items() if name in traits_by_name},
        source=TraitChangeSource.CHARACTER_CREATION,
    )


def _create_path_history(character: ObjectDB, draft: CharacterDraft) -> None:
    """Create the path history record for the character's chosen path.

    Args:
        character: The newly created ``ObjectDB`` character.
        draft: The completed ``CharacterDraft``.
    """
    if not draft.selected_path:
        return
    from world.progression.models import CharacterPathHistory  # noqa: PLC0415

    CharacterPathHistory.objects.create(
        character=character.sheet_data,
        path=draft.selected_path,
    )


def _stamp_default_class_level(character: ObjectDB) -> None:
    """Stamp the level-1 primary CharacterClassLevel every finalized character needs (#3038).

    No production path wrote a CharacterClassLevel row for a player character before
    this: without one, ``advance_class_level_via_session`` (the Ritual of the Durance)
    raises ``AdvancementRequirementsNotMet`` unconditionally, and
    ``derive_base_max_health``'s class term is always 0. Uses the same shared default
    CharacterClass the #2121 seeded Durance officiants and the level-2 gate anchor on
    (``ensure_default_character_class``) — no class-selection UI exists yet, and
    advancement only ever reads ``current_level``/Path lineage, never a specific
    CharacterClass name.

    ``set_primary_class_level`` is itself an upsert (keyed on character +
    character_class), so calling this again (e.g. a re-finalize) never duplicates
    the row.

    Args:
        character: The newly created ``ObjectDB`` character.
    """
    from world.classes.services import (  # noqa: PLC0415
        ensure_default_character_class,
        set_primary_class_level,
    )

    set_primary_class_level(character, ensure_default_character_class(), 1)


def _establish_chosen_patronage(character: ObjectDB, draft: CharacterDraft) -> None:
    """Path of the Chosen's patronage (#2550), through ``establish_chosen_patronage``."""
    if not draft.selected_path:
        return
    from world.character_creation.sheet_writers import establish_chosen_patronage  # noqa: PLC0415

    establish_chosen_patronage(character.sheet_data, draft.selected_path)


def _apply_post_cg_bonuses(
    character: ObjectDB,
    draft: CharacterDraft,
    _character_trait_value_cls: Any,
) -> None:
    """Apply post-CG stat bonuses from the draft (reserved for future use).

    NOTE: This is reserved for future functionality where other CG stages might
    modify stats beyond the normal 10-50 range. Not currently used. Bonuses are
    stored units (+10 = one stat point), added as given (#5091).

    Args:
        character: The newly created ``ObjectDB`` character.
        draft: The completed ``CharacterDraft``.
        _character_trait_value_cls: ``CharacterTraitValue`` model class.
    """
    post_cg_bonuses = draft.draft_data.get("stats_post_cg_bonuses", {})
    if not post_cg_bonuses:
        return
    from world.traits.models import CharacterTraitChange, TraitChangeSource  # noqa: PLC0415

    for stat_name, bonus in post_cg_bonuses.items():
        trait_value = _character_trait_value_cls.objects.filter(
            character_id=character.pk, trait__name=stat_name
        ).first()
        if trait_value:
            old_value = trait_value.value
            trait_value.value += int(bonus)
            trait_value.save()
            CharacterTraitChange.objects.create(
                character_sheet=character.sheet_data,
                trait=trait_value.trait,
                old_value=old_value,
                new_value=trait_value.value,
                source=TraitChangeSource.CHARACTER_CREATION,
            )


def _create_worship_declaration(character: ObjectDB, draft: CharacterDraft) -> None:
    """Write the draft's worship picks through ``set_worship_declaration`` (#2355, #3988)."""
    from world.character_creation.sheet_writers import set_worship_declaration  # noqa: PLC0415

    set_worship_declaration(character.sheet_data, draft.public_worship, draft.secret_worship)


def starting_locked_xp(draft: CharacterDraft) -> int:
    """The locked XP a draft's unspent creation points become at approval, 0 with none
    left (#5206). The read half of ``_convert_remaining_cg_points_to_xp``, which awards
    ``remaining x CGPointBudget.get_active_conversion_rate()``; the waiting sheet's Growth
    tab shows it."""
    from world.character_creation.models import CGPointBudget  # noqa: PLC0415

    remaining = draft.calculate_cg_points_remaining()
    if remaining <= 0:
        return 0
    return remaining * CGPointBudget.get_active_conversion_rate()


def _convert_remaining_cg_points_to_xp(draft: CharacterDraft, character: ObjectDB) -> None:
    """
    Convert any unspent CG points on the draft to locked XP on the character.

    Best-effort: failures are logged but do not block finalization.
    """
    remaining_cg_points = draft.calculate_cg_points_remaining()
    if remaining_cg_points <= 0:
        return

    try:
        from world.character_creation.models import CGPointBudget  # noqa: PLC0415
        from world.progression.services import award_cg_conversion_xp  # noqa: PLC0415

        conversion_rate = CGPointBudget.get_active_conversion_rate()
        award_cg_conversion_xp(
            character,
            remaining_cg_points=remaining_cg_points,
            conversion_rate=conversion_rate,
        )
    except Exception:
        logger.exception(
            "Failed to convert %d CG points to XP for character %s",
            remaining_cg_points,
            character.key,
        )


def _set_pronouns_from_gender(sheet: CharacterSheet, gender: Any) -> None:
    """Set the sheet's pronoun strings from the chosen gender (``set_pronouns_from_gender``)."""
    from world.character_creation.sheet_writers import set_pronouns_from_gender  # noqa: PLC0415

    set_pronouns_from_gender(sheet, gender)


@dataclass(frozen=True)
class DraftGoalRow:
    """One goal the draft holds, as finalize writes it: numbered in list order."""

    title: str
    description: str
    points: int
    ordinal: int
    #: Who can see the goal once it exists (#5381); private when the draft says nothing.
    visibility: VisibilityChoice


@dataclass(frozen=True)
class DraftQuirkRow:
    """One like or struggle the draft holds, as finalize writes it (#5381)."""

    kind: str
    name: str
    description: str
    visibility: VisibilityChoice


def _draft_visibility(entry: dict) -> VisibilityChoice:
    """Who can see a draft's goal, like or struggle. The draft's save already refused a
    choice the rule refuses, so one that no longer passes reads as private: the safe
    side for a row finalize is about to write."""
    try:
        return clean_visibility_choice(entry)
    except EntryVisibilityError:
        return PRIVATE_CHOICE


def draft_quirk_rows(draft: CharacterDraft) -> list[DraftQuirkRow]:
    """The draft's likes and struggles in the order the player listed them (#5381).
    Shared by finalize and the waiting sheet, so the two cannot drift.

    The draft serializer stores each as ``{kind, name, description}`` and the four
    visibility keys; a row that is not that shape is skipped here and refused there.
    """
    from world.quirks.constants import DRAFT_QUIRKS_KEY  # noqa: PLC0415
    from world.quirks.services import clean_quirk_kind, clean_quirk_name  # noqa: PLC0415
    from world.quirks.types import QuirkError  # noqa: PLC0415

    quirks_data = draft.draft_data.get(DRAFT_QUIRKS_KEY) or []
    if not isinstance(quirks_data, list):
        return []
    rows: list[DraftQuirkRow] = []
    for quirk in quirks_data:
        if not isinstance(quirk, dict):
            continue
        try:
            kind = clean_quirk_kind(quirk.get("kind"))
            name = clean_quirk_name(quirk.get("name"))
        except QuirkError:
            continue
        rows.append(
            DraftQuirkRow(
                kind=kind,
                name=name,
                description=str(quirk.get("description") or "").strip(),
                visibility=_draft_visibility(quirk),
            )
        )
    return rows


def draft_goal_rows(draft: CharacterDraft) -> list[DraftGoalRow]:
    """The draft's goals in the order the player listed them, numbered from 1 in that
    order (#3621, #5381). Shared by finalize and the waiting sheet, so the two cannot
    drift.

    The draft serializer stores each goal as ``{title, description, points}`` and the
    four visibility keys (#5381); a row that is not that shape is skipped here and
    refused there.
    """
    goals_data = draft.draft_data.get("goals") or []
    if not isinstance(goals_data, list):
        return []
    rows: list[DraftGoalRow] = []
    for g in goals_data:
        if not isinstance(g, dict):
            continue
        title = str(g.get("title") or "").strip()
        points = g.get("points")
        if not title or not isinstance(points, int):
            continue
        rows.append(
            DraftGoalRow(
                title=title,
                description=str(g.get("description") or "").strip(),
                points=points,
                ordinal=len(rows) + 1,
                visibility=_draft_visibility(g),
            )
        )
    return rows


def _write_entry_visibility(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Write the draft's likes and struggles, and who can see its goals (#5381).

    Runs once the character stands in its start room, because a level 1 rumor is seeded
    with gossip at the character's own area, as a Whispers line is. The goals themselves
    were written private by ``_build_and_create_goals``; a goal the draft made public is
    found by its number and set through the one writer of the visibility
    columns, which also makes a rumor's secret.
    """
    from world.goals.models import CharacterGoal  # noqa: PLC0415
    from world.quirks.services import create_quirk  # noqa: PLC0415
    from world.secrets.entry_visibility import set_entry_visibility  # noqa: PLC0415

    for quirk in draft_quirk_rows(draft):
        create_quirk(
            character=sheet,
            kind=quirk.kind,
            name=quirk.name,
            description=quirk.description,
            visibility=quirk.visibility,
        )
    public_goals = {
        row.ordinal: row.visibility
        for row in draft_goal_rows(draft)
        if row.visibility != PRIVATE_CHOICE
    }
    if not public_goals:
        return
    for goal in CharacterGoal.objects.filter(character=sheet).order_by("ordinal"):
        choice = public_goals.get(goal.ordinal)
        if choice is not None:
            set_entry_visibility(goal, choice)


def _build_and_create_goals(character: ObjectDB, draft: CharacterDraft) -> list:
    """
    Build CharacterGoal instances from draft_data and create them.

    Every goal a draft holds becomes an active goal, so the points pass the same check
    the draft's save ran (``validate_goal_points``, #5381), against the total and the
    limit for one goal that the draft's cards give.

    Raises:
        DraftIncompleteError: the goals no longer pass the check (a card that raised
            the total was dropped after the goals were saved).
    """
    from world.character_creation.validators import draft_goal_point_rules  # noqa: PLC0415
    from world.goals.constants import GoalStatus  # noqa: PLC0415
    from world.goals.models import CharacterGoal  # noqa: PLC0415
    from world.goals.services import validate_goal_points  # noqa: PLC0415
    from world.goals.types import GoalError  # noqa: PLC0415

    rows = draft_goal_rows(draft)
    if not rows:
        return []

    rules = draft_goal_point_rules(draft)
    try:
        validate_goal_points([row.points for row in rows], total=rules.total, limit=rules.limit)
    except GoalError as exc:
        raise DraftIncompleteError(exc.user_message) from exc

    return CharacterGoal.objects.bulk_create(
        [
            CharacterGoal(
                character=character.sheet_data,
                title=row.title,
                description=row.description,
                ordinal=row.ordinal,
                points=row.points,
                status=GoalStatus.ACTIVE,
            )
            for row in rows
        ]
    )


def _connection_asset_names(
    draft: CharacterDraft, entries: Iterable[DraftDistinctionEntry]
) -> dict[int, str]:
    """Distinction id -> the PERSON answer's figure name, for bundled connection grants.

    A PERSON question anchored (``same_anchor_as``) to a GROUP question names the
    granted asset, when the group answer's picked ``OriginTemplateSlotChoice`` bundles
    a Distinction via its ``DistinctionOffer`` (#3660, #3675). Called by
    ``_create_distinctions`` before the bulk write.
    """
    from world.character_creation.constants import OfferArrival  # noqa: PLC0415
    from world.character_creation.models import DistinctionOffer  # noqa: PLC0415
    from world.character_creation.questionnaire import DraftAnswers  # noqa: PLC0415

    bundled_offer_ids = {
        offer_id
        for entry in entries
        for offer_id, arrival in zip(
            entry.get("offer_ids", []), entry.get("arrivals", []), strict=True
        )
        if arrival == OfferArrival.BUNDLED and isinstance(offer_id, int)
    }
    if not bundled_offer_ids or draft.selected_origin_template_id is None:
        return {}

    offers = DistinctionOffer.objects.filter(
        pk__in=bundled_offer_ids, origin_choice__isnull=False
    ).select_related("origin_choice")
    if not offers:
        return {}

    answers = DraftAnswers.from_draft(draft)
    visible = draft.visible_origin_slot_ids()
    person_by_group_slot: dict[int, str] = {}
    for slot in draft.selected_origin_template.slots.filter(
        kind=QuestionKind.PERSON, same_anchor_as__isnull=False
    ):
        name = answers.figures.get(slot.id)
        if name and slot.id in visible:
            person_by_group_slot.setdefault(slot.same_anchor_as_id, name)

    asset_names: dict[int, str] = {}
    for offer in offers:
        slot_id = offer.origin_choice.slot_id
        if slot_id in person_by_group_slot:
            asset_names[offer.distinction_id] = person_by_group_slot[slot_id]
    return asset_names


def _create_distinctions(character: ObjectDB, draft: CharacterDraft) -> None:
    """
    Create CharacterDistinction records and their modifiers from draft data.

    Uses bulk operations to avoid per-distinction queries. The chain is:
    1. Bulk-create CharacterDistinction records (source description is
       ``"; ".join(entry["sources"])``, every source that granted this pick, #3675)
    2. Bulk-create ModifierSource + CharacterModifier records for all non-resonance-category
       effects, then reconcile each distinction's resonance grants (standing/currency axis,
       ``reconcile_distinction_resonance_grants``, the ``DistinctionResonanceGrant`` sidecar;
       see ``_create_distinction_modifiers_bulk``, #1834)
    3. Mint a Secret for any ``secret_by_default`` distinction

    Bundled connection grants (#3660) arrive in this same ``draft_data["distinctions"]``
    list (``reconcile_offer_picks`` put them there at cost 0), so this one path covers
    both a player's paid pick and a bundled/carried offer. ``asset_names`` (#3675)
    resolves the connection-asset naming for any bundled offer whose group question has
    a PERSON question anchored to it.
    """
    from world.distinctions.models import CharacterDistinction, Distinction  # noqa: PLC0415
    from world.distinctions.types import DistinctionOrigin  # noqa: PLC0415

    distinctions_data = draft.draft_data.get("distinctions", [])
    if not distinctions_data:
        return

    # Keyed by distinction, so a pick listed twice lands once: the row is unique per
    # character and distinction.
    entries_by_id = {d["distinction_id"]: d for d in distinctions_data if d.get("distinction_id")}

    # Fetch all distinctions with effects prefetched in one query
    distinctions = _distinctions_with_effects(Distinction.objects.filter(id__in=entries_by_id))
    distinctions_by_id = {d.id: d for d in distinctions}

    char_distinctions = _build_character_distinctions(
        character,
        entries_by_id,
        distinctions_by_id,
        CharacterDistinction,
        DistinctionOrigin.CHARACTER_CREATION,
    )
    if not char_distinctions:
        return

    marks = beat_marks(draft)
    _name_figures(char_distinctions, entries_by_id, marks)
    asset_names = _connection_asset_names(draft, entries_by_id.values())
    for char_dist in char_distinctions:
        if char_dist.notes and char_dist.distinction.asks_figure_name:
            asset_names.setdefault(char_dist.distinction_id, char_dist.notes)
    created_distinctions = CharacterDistinction.objects.bulk_create(char_distinctions)
    # A bulk create skips ``CharacterDistinction.save``, so the sheet's list is dropped here.
    pop_cached_rows(type(character.sheet_data), character.pk, "cached_distinctions")
    _create_distinction_modifiers_bulk(
        character.sheet_data, created_distinctions, asset_names=asset_names
    )
    # #5381: a card may give a condition from the moment it is held (Somehow Always
    # Spotless). ``grant_distinction`` does the same for a card gained in play.
    from world.distinctions.services import apply_granted_condition  # noqa: PLC0415

    for char_dist in created_distinctions:
        apply_granted_condition(character.sheet_data, char_dist.distinction)

    _mint_distinction_secrets(created_distinctions, _secret_distinction_ids(entries_by_id, marks))
    _write_cover_stories(character.sheet_data, draft, marks, created_distinctions)


def _name_figures(char_distinctions: list, entries_by_id: dict, marks: BeatMarks) -> None:
    """Put the figure's name on a person card's pick (#4872), as its notes.

    Called by ``_create_distinctions`` before the bulk write. A name is kept under the
    beat's state by offer id; it reaches the pick whose entry names that offer, and
    only on a card that asks for one. A note the entry already carries stands.
    """
    if not marks.figures:
        return
    figure_by_distinction: dict[int, str] = {}
    for distinction_id, entry in entries_by_id.items():
        for offer_id in entry.get("offer_ids", []):
            if isinstance(offer_id, int) and offer_id in marks.figures:
                figure_by_distinction.setdefault(distinction_id, marks.figures[offer_id])
    for char_dist in char_distinctions:
        name = figure_by_distinction.get(char_dist.distinction_id)
        if name and char_dist.distinction.asks_figure_name and not char_dist.notes:
            char_dist.notes = name


def _secret_distinction_ids(entries_by_id: dict, marks: BeatMarks) -> set[int]:
    """The distinctions whose pick the player marked secret on a beat (#4872)."""
    secret_offers = set().union(*marks.secret.values()) if marks.secret else set()
    if not secret_offers:
        return set()
    return {
        distinction_id
        for distinction_id, entry in entries_by_id.items()
        if any(offer_id in secret_offers for offer_id in entry.get("offer_ids", []))
    }


def _write_cover_stories(
    sheet: CharacterSheet, draft: CharacterDraft, marks: BeatMarks, created: list
) -> None:
    """Hold the cover story a secret answer hides behind (#4872).

    Called by ``_create_distinctions`` after the real picks are written. A cover is a
    ``CharacterDistinction`` with ``is_cover`` on: rank one, no modifiers, no price, no
    sidecar grant, so it never goes through ``_create_distinction_modifiers_bulk``. It
    is written only when the beat has a secret pick the draft still holds, the cover
    offer is one of that beat's own answers, is not itself picked, and the card is not
    already held; anything else is logged and skipped.
    """
    from world.character_creation.models import DistinctionOffer  # noqa: PLC0415
    from world.distinctions.models import CharacterDistinction  # noqa: PLC0415
    from world.distinctions.types import DistinctionOrigin  # noqa: PLC0415

    picked = picked_offer_ids(draft)
    wanted = {
        beat_id: cover_id
        for beat_id, cover_id in marks.cover.items()
        if marks.secret.get(beat_id, set()) & picked
    }
    if not wanted:
        return
    offers = DistinctionOffer.objects.filter(
        pk__in=set(wanted.values()), beat_id__in=set(wanted), is_active=True
    ).select_related("beat", "distinction")
    by_id = {offer.pk: offer for offer in offers}
    held = {cd.distinction_id for cd in created}
    for beat_id, cover_id in wanted.items():
        offer = by_id.get(cover_id)
        if (
            offer is None
            or offer.beat_id != beat_id
            or cover_id in picked
            or offer.distinction_id in held
        ):
            logger.info("Cover %s on beat %s not written for %s", cover_id, beat_id, sheet.pk)
            continue
        CharacterDistinction.objects.create(
            character=sheet,
            distinction=offer.distinction,
            rank=1,
            is_cover=True,
            origin=DistinctionOrigin.CHARACTER_CREATION,
            source_description=f"cover on {offer.beat.name}",
        )
        held.add(offer.distinction_id)


def _build_character_distinctions(
    character: ObjectDB,
    entries_by_id: dict,
    distinctions_by_id: dict,
    distinction_model: type,
    origin: str,
) -> list:
    """Build the character's distinctions, skipping an entry whose distinction is gone."""
    result = []
    for distinction_id, entry in entries_by_id.items():
        distinction = distinctions_by_id.get(distinction_id)
        if distinction is None:
            logger.warning(
                "Invalid distinction ID %s in draft for character %s", distinction_id, character.key
            )
            continue
        result.append(
            distinction_model(
                character=character.sheet_data,
                distinction=distinction,
                rank=entry.get("rank", 1),
                notes=entry.get("notes", ""),
                origin=origin,
                source_description="; ".join(entry.get("sources", [])),
            )
        )
    return result


def _mint_distinction_secrets(created_distinctions: list, marked: set[int]) -> None:
    """Move secret-by-default distinctions, and the picks the player marked secret on a
    beat (#4872), into their Secret records."""
    from world.distinctions.services import mint_distinction_secret  # noqa: PLC0415

    for distinction in created_distinctions:
        if distinction.distinction.secret_by_default or distinction.distinction_id in marked:
            mint_distinction_secret(distinction)


def _distinctions_with_effects(distinctions: QuerySet) -> QuerySet:
    """Attach each Distinction's effects as ``cached_effects`` for the bulk grant path.

    The one place the CG grant paths (hand-picked, offer-bundled, enemy-marked) load
    effects; ``_create_distinction_modifiers_bulk`` reads ``cached_effects`` off each row.
    Distinction rows are content read once at finalize, never held across requests here.

    Bundled/carried Upbringing offers no longer have a separate grant path (#3675):
    ``offers.reconcile_offer_picks`` folds
    their picks into the draft's ``distinctions`` list, so ``_create_distinctions`` is
    the one write path and this is the one effects loader for all of them.
    """
    from world.distinctions.models import DistinctionEffect  # noqa: PLC0415

    return distinctions.prefetch_related(
        Prefetch(
            "effects",
            queryset=DistinctionEffect.objects.select_related("target__category"),
            to_attr="cached_effects",
        ),
    )


def _create_distinction_modifiers_bulk(
    sheet: CharacterSheet,
    char_distinctions: list,
    asset_names: dict[int, str] | None = None,
) -> None:
    """
    Bulk-create ModifierSource and CharacterModifier records for a list of CharacterDistinctions,
    then reconcile each distinction's resonance grants.

    Expects the distinction FK on each CharacterDistinction to have effects prefetched.

    Resonance-CATEGORY effects are skipped here — distinction resonance flows through
    ``reconcile_distinction_resonance_grants`` (the ``DistinctionResonanceGrant`` sidecar),
    not a resonance-targeted ``CharacterModifier`` row (#1834). Every other effect still
    materializes a modifier as before. Reconcile runs for every CharacterDistinction
    regardless of whether it has any effects at all — a distinction can carry a
    ``DistinctionResonanceGrant`` with no ``DistinctionEffect`` rows.

    ``asset_names`` (#3660, computed by ``_connection_asset_names`` since #3675) maps a
    distinction id to the name a connection's named figure should give the
    distinction's granted ``NPCAsset``, overriding the staff-authored
    ``asset_display_name``; an id with no entry (or ``None`` itself) always uses the
    authored name.
    """
    from world.assets.services import (  # noqa: PLC0415
        reconcile_distinction_asset_grants,
    )
    from world.currency.services import apply_starting_grant  # noqa: PLC0415
    from world.items.services.narrative_grants import apply_item_grants  # noqa: PLC0415
    from world.magic.services.distinction_resonance import (  # noqa: PLC0415
        reconcile_distinction_resonance_grants,
    )
    from world.mechanics.constants import RESONANCE_CATEGORY_NAME  # noqa: PLC0415
    from world.mechanics.models import CharacterModifier, ModifierSource  # noqa: PLC0415
    from world.npc_services.regard import reconcile_distinction_regard_seeds  # noqa: PLC0415
    from world.societies.renown import apply_starting_prestige  # noqa: PLC0415

    # Build ModifierSource instances for all effects across all distinctions
    sources = []
    source_effect_ranks = []  # parallel list: (effect, rank) per source
    for char_dist in char_distinctions:
        for effect in char_dist.distinction.cached_effects:  # prefetched via to_attr
            if effect.target.category.name == RESONANCE_CATEGORY_NAME:
                continue
            sources.append(
                ModifierSource(
                    distinction_effect=effect,
                    character_distinction=char_dist,
                )
            )
            source_effect_ranks.append((effect, char_dist.rank))

    if sources:
        created_sources = ModifierSource.objects.bulk_create(sources)

        modifiers = [
            CharacterModifier(
                character=sheet,
                target=effect.target,
                value=effect.get_value_at_rank(rank),
                source=source,
            )
            for source, (effect, rank) in zip(created_sources, source_effect_ranks, strict=True)
        ]

        CharacterModifier.objects.bulk_create(modifiers)

    for char_dist in char_distinctions:
        reconcile_distinction_resonance_grants(char_dist)
        reconcile_distinction_asset_grants(
            char_dist, display_name=(asset_names or {}).get(char_dist.distinction_id)
        )
        reconcile_distinction_regard_seeds(char_dist)
        # An inheritance (#4062) is paid here and nowhere else: finalize runs once
        # per draft, so the grant cannot double up the way a reconcile could.
        apply_starting_grant(char_dist)
        # A keepsake (#4398) is minted here for the same reason.
        apply_item_grants(char_dist)
        # A starting prestige (#4852) too: Renowned's +150, Infamous's -300.
        apply_starting_prestige(char_dist)


def _materialize_draft_markings(sheet: Any, draft: CharacterDraft) -> dict[int, Any]:
    """Copy CG-authored ``DraftMarking`` rows onto the character's TRUE form (#2985).

    Goes through ``grant_marking``, which get-or-creates the TRUE form — a
    species with no required form traits legally reaches here with none.

    Returns ``{DraftMarking pk: FormMarking}`` so ``_create_striking_features`` can
    bind a striking feature on a marking (#5283) to the real row this call just
    created; a draft marking id means nothing after finalize.
    """
    from world.forms.constants import MarkingSource  # noqa: PLC0415
    from world.forms.services.markings import grant_marking  # noqa: PLC0415

    created: dict[int, Any] = {}
    for draft_marking in draft.markings.all():
        created[draft_marking.pk] = grant_marking(
            sheet,
            body_region=draft_marking.body_region,
            kind=draft_marking.kind,
            name=draft_marking.name,
            description=draft_marking.description,
            source=MarkingSource.CHARGEN,
        )
    return created


def _create_form_and_features(
    character: ObjectDB, sheet: CharacterSheet, draft: CharacterDraft
) -> None:
    """Write the body a draft describes: the true form, its markings, its striking features.

    Called by ``finalize_character``. The draft's striking features are read once: the
    true form keeps a description only on a trait that holds one, and each row becomes
    a modifier once the marking it may name exists.
    """
    from world.character_creation.coloring import trait_colorings  # noqa: PLC0415

    striking_rows = draft.striking_feature_rows()
    _create_true_form(
        character,
        draft.draft_data,
        striking_traits={row.trait.name for row in striking_rows if row.trait_id is not None},
        colorings=trait_colorings(draft),
    )
    # The returned map binds each draft marking to the row it became.
    markings = _materialize_draft_markings(sheet, draft)
    _create_striking_features(sheet, striking_rows, markings)


def _create_striking_features(
    sheet: CharacterSheet,
    rows: list[DraftStrikingFeature],
    markings: dict[int, Any],
) -> None:
    """Turn each of the draft's striking features into its modifier (#5283).

    Called by ``finalize_character`` after the markings exist, and by
    ``finalize_gm_character`` with no markings. A row on a trait names
    the ``FormTrait`` itself; a row on a draft marking is bound to the ``FormMarking``
    that marking became. A quality whose modifier target has gone from the database
    since the row was made is skipped with a warning, because there is nothing for the
    bonus to land on.
    """
    from world.forms.services.striking import (  # noqa: PLC0415
        StrikingQualityUnavailableError,
        add_striking_feature,
    )

    for row in rows:
        marking = markings.get(row.marking_id) if row.marking_id is not None else None
        if row.marking_id is not None and marking is None:
            logger.warning("Striking feature %s names a marking that was not created", row.pk)
            continue
        try:
            add_striking_feature(
                sheet,
                quality=row.quality,
                trait=row.trait if row.trait_id is not None else None,
                marking=marking,
            )
        except StrikingQualityUnavailableError:
            logger.warning("Striking feature %s names a quality with no target", row.pk)


def _create_true_form(
    character: ObjectDB,
    draft_data: dict,
    *,
    striking_traits: set[str],
    colorings: Mapping[int, TraitColoring] | None = None,
) -> None:
    """
    Create a true form for the character from draft form_traits data.

    Args:
        character: The newly created Character object
        draft_data: The draft's JSON data blob
        striking_traits: The names of the traits the draft holds a striking feature on
            (#5283); only those keep their description.
        colorings: The natural coloring of each customized color feature, by trait id
            (#5611, ``coloring.trait_colorings``).
    """
    from world.character_creation.sheet_writers import set_true_form_values  # noqa: PLC0415
    from world.forms.models import FormTrait, FormTraitOption  # noqa: PLC0415

    form_traits = draft_data.get("form_traits", {})
    if not form_traits:
        return

    selections = _resolve_form_trait_selections(form_traits, FormTrait, FormTraitOption)

    if selections:
        set_true_form_values(character.sheet_data, selections, colorings)

    _apply_form_trait_descriptors(character, draft_data, selections, striking_traits)


def _resolve_form_trait_selections(
    form_traits: dict,
    _form_trait_cls: Any,
    _form_trait_option_cls: Any,
) -> dict:
    """Resolve trait names and option IDs to FormTrait/FormTraitOption pairs.

    Args:
        form_traits: Mapping of trait name to option ID from the draft.
        _form_trait_cls: ``FormTrait`` model class.
        _form_trait_option_cls: ``FormTraitOption`` model class.

    Returns:
        Mapping of ``FormTrait`` instance to ``FormTraitOption`` instance,
        skipping invalid entries.
    """
    trait_names = list(form_traits.keys())
    traits_by_name = {t.name: t for t in _form_trait_cls.objects.filter(name__in=trait_names)}

    option_ids = [v for v in form_traits.values() if isinstance(v, int)]
    options_by_id = {o.id: o for o in _form_trait_option_cls.objects.filter(id__in=option_ids)}

    selections = {}
    for trait_name, option_id in form_traits.items():
        trait = traits_by_name.get(trait_name)
        option = options_by_id.get(option_id)
        if trait and option and option.trait_id == trait.id:
            selections[trait] = option
    return selections


def _apply_form_trait_descriptors(
    character: ObjectDB,
    draft_data: dict,
    selections: dict,
    striking_traits: set[str],
) -> None:
    """Write CG-authored per-trait descriptors onto the PRIMARY persona (#2632).

    Free-text presentation flavor ("red" + "flowing crimson") written onto the
    PRIMARY persona. Only traits actually selected get a descriptor;
    player-authored here, so the descriptor-never-auto-attach privacy invariant
    (#1109) is untouched — nothing is copied, the player typed it for this face.

    A description belongs to a striking feature (#3739, #5283): the field is on the
    striking feature's row, so a descriptor left in ``draft_data`` for a trait whose
    last striking feature was removed is dropped here and not written. This is the
    finalize-side half of the gate the Appearance page applies.

    Args:
        character: The newly created Character object.
        draft_data: The draft's JSON data blob.
        selections: Resolved ``{FormTrait: FormTraitOption}`` mapping.
        striking_traits: The names of the traits that hold a striking feature.
    """
    descriptors = draft_data.get("form_trait_descriptors", {})
    if not selections or not isinstance(descriptors, dict):
        return
    from world.character_creation.sheet_writers import set_trait_descriptors  # noqa: PLC0415

    sheet = character.character_sheet
    persona = sheet.primary_persona if sheet else None
    if persona is None:
        return
    set_trait_descriptors(
        persona,
        {
            trait: descriptors[trait.name]
            for trait in selections
            if trait.name in striking_traits
            and isinstance(descriptors.get(trait.name), str)
            and descriptors[trait.name].strip()
        },
    )


def _create_skill_values(character: ObjectDB, draft: CharacterDraft) -> None:
    """Write the draft's skills and specializations through ``set_skill_values`` (#3988).

    The shared writer also writes each skill's ``CharacterTraitValue`` the check engine
    reads (#2894). CG validated its picks already, so caps are not re-checked here; an
    unknown id is skipped with a warning, as before.
    """
    from world.character_creation.magic_training import magic_skill_ratings  # noqa: PLC0415
    from world.character_creation.sheet_writers import set_skill_values  # noqa: PLC0415
    from world.skills.models import Skill, Specialization  # noqa: PLC0415
    from world.traits.models import TraitChangeSource  # noqa: PLC0415

    def by_id(queryset: Any, data: dict) -> dict:
        wanted = {int(pk): value for pk, value in data.items() if value > 0}
        found = {row.pk: row for row in queryset.filter(pk__in=list(wanted))}
        for pk in wanted.keys() - found.keys():
            logger.warning("Invalid ID %s in draft for character %s", pk, character.key)
        return {found[pk]: value for pk, value in wanted.items() if pk in found}

    skills = by_id(Skill.objects.all(), draft.draft_data.get("skills", {}))
    # The Gift stage's Magic skill allocation (validated there) is the pool points spent
    # on each skill. A Magic skill is written at what was spent on it, and the Path's
    # skill at PATH_SKILL_START plus what was spent, so it is written even with an empty
    # pool (#5394). Any other Magic skill the draft did not allocate to is not written
    # (#4659).
    skills |= by_id(Skill.objects.all(), magic_skill_ratings(draft))
    set_skill_values(
        character.sheet_data,
        skills,
        by_id(Specialization.objects.all(), draft.draft_data.get("specializations", {})),
        source=TraitChangeSource.CHARACTER_CREATION,
        enforce_caps=False,
    )


def resolve_fallback_starting_room() -> ObjectDB | None:
    """The canonical fallback starting room, or ``None`` if it was never seeded (#3818).

    Found by its stable identity first — the ``RoomProfile.fixture_key`` that
    ``ensure_canonical_fallback_room`` stamps on it — and only then by the seeded
    ``(name, typeclass)`` pair, for a room seeded before the key existed. Staff
    rename this room (the reviewer made it "City Center" in the Atlas); a lookup
    by name then missed, every unwired draft spawned nowhere, and the seeder would
    have minted a second "The Wanderer's Rest" on the next Big Button press. The
    three readers — ``CharacterDraft.get_starting_room``, the seeder, and
    ``Character.at_pre_puppet`` — all come through here so they cannot disagree.
    """
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415

    profile = (
        RoomProfile.objects.filter(fixture_key=FALLBACK_STARTING_ROOM_FIXTURE_KEY)
        .select_related("objectdb")
        .first()
    )
    if profile is not None:
        return profile.objectdb
    return ObjectDB.objects.filter(
        db_key=FALLBACK_STARTING_ROOM_KEY, db_typeclass_path=FALLBACK_STARTING_ROOM_TYPECLASS
    ).first()


def get_accessible_starting_areas(account: AbstractBaseUser | AnonymousUser) -> QuerySet:
    """
    Get all starting areas accessible to an account.

    Args:
        account: The AccountDB instance

    Returns:
        QuerySet of StartingArea objects the account can select
    """
    from world.character_creation.models import StartingArea  # noqa: PLC0415

    areas = StartingArea.objects.filter(is_active=True)

    if account.is_staff:
        return areas

    return areas.exclude(access_level=StartingAreaAccessLevel.STAFF_ONLY)


def can_create_character(account: AbstractBaseUser | AnonymousUser) -> tuple[bool, str]:
    """
    Check if an account can create a new character.

    Args:
        account: The AccountDB instance

    Returns:
        Tuple of (can_create: bool, reason: str)
    """
    # Staff bypass all restrictions
    if account.is_staff:
        return True, ""

    # Check email verification. PlayerData.can_apply_for_characters() is the
    # account's single source of truth for this gate (mirrors
    # AccountPlayerSerializer.get_email_verified's allauth EmailAddress query);
    # it's already what drives the frontend's can_create_characters field, so
    # reuse it here instead of a parallel check (#3046: the old hasattr(account,
    # "email_verified") check was always False since that attribute only ever
    # existed on the serializer, never on AccountDB, so this gate was dead).
    if not account.player_data.can_apply_for_characters():
        return False, "Verify your email address to create a character."

    # Character slots (#3996): a new draft takes a slot the moment it opens, so the
    # ledger counts held characters, open drafts and pending applications together.
    from world.roster.services.slots import SlotsFullError, assert_slot_available  # noqa: PLC0415

    try:
        assert_slot_available(cast("AccountDB", account), wants_activity_requirement=False)
    except SlotsFullError as exc:
        return False, exc.user_message

    return True, ""


def _finalize_gift_and_techniques(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Link the draft's catalog Gift and Techniques (the first step of ``provision_magic``)."""
    from world.character_creation.magic_writer import (  # noqa: PLC0415
        MagicPicks,
        link_gift_and_techniques,
        resolve_rows,
        resolve_weighted_resonances,
    )
    from world.magic.constants import AcquisitionOrigin  # noqa: PLC0415
    from world.magic.models import Gift, Technique  # noqa: PLC0415

    data = draft.draft_data
    gift_id = data.get("selected_gift_id")
    if not gift_id:
        return
    link_gift_and_techniques(
        sheet,
        MagicPicks(
            tradition=draft.selected_tradition,
            gift=Gift.objects.get(pk=gift_id),
            techniques=resolve_rows(Technique, data.get("selected_technique_ids") or []),
            resonances=resolve_weighted_resonances(data),
            account=draft.account,
            origin=AcquisitionOrigin.CHARACTER_CREATION,
            species=draft.selected_species,
            base_species=draft.layered_base_species,
        ),
    )


def _grant_codex_entries(sheet: CharacterSheet, entry_ids: Iterable[int]) -> None:
    """Grant every entry to the sheet's character as KNOWN (``sheet_writers.grant_codex_entries``).

    One shared body for the CG grant sources, all through
    ``world.codex.services.grant_codex_entry``, the only sanctioned way to land a
    character on KNOWN.
    """
    from world.character_creation.sheet_writers import grant_codex_entries  # noqa: PLC0415

    grant_codex_entries(sheet, entry_ids, require_roster_entry=True)


def _finalize_path_codex_grants(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Apply Path codex grants (``grant_path_codex``). No-op without a selected path."""
    if not draft.selected_path:
        return
    from world.character_creation.sheet_writers import grant_path_codex  # noqa: PLC0415

    grant_path_codex(sheet, draft.selected_path)


def _finalize_beginnings_codex_grants(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Apply Beginnings codex grants (``grant_beginnings_codex``). No-op without one."""
    if not draft.selected_beginnings:
        return
    from world.character_creation.sheet_writers import grant_beginnings_codex  # noqa: PLC0415

    grant_beginnings_codex(sheet, draft.selected_beginnings)


def _finalize_realm_codex_grants(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Apply the realm's codex grants (``grant_realm_codex``, #4531): the realm is the
    draft's starting area's, else the chosen Beginnings' starting area's. No-op without one."""
    from world.character_creation.sheet_writers import grant_realm_codex  # noqa: PLC0415

    area = draft.selected_area
    if area is None and draft.selected_beginnings is not None:
        area = draft.selected_beginnings.starting_area
    grant_realm_codex(sheet, area.realm if area is not None else None)


def _finalize_distinction_codex_grants(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Apply Distinction codex grants for all selected distinctions.

    Idempotent via get_or_create.
    """
    distinctions_data = draft.draft_data.get("distinctions", [])
    if not distinctions_data:
        return

    from world.codex.models import DistinctionCodexGrant  # noqa: PLC0415

    distinction_ids = {
        d["distinction_id"]  # noqa: STRING_LITERAL
        for d in distinctions_data
        if "distinction_id" in d  # noqa: STRING_LITERAL
    }
    if not distinction_ids:
        return

    _grant_codex_entries(
        sheet,
        DistinctionCodexGrant.objects.filter(distinction_id__in=distinction_ids).values_list(
            "entry_id", flat=True
        ),
    )


def _finalize_species_codex(sheet: CharacterSheet) -> None:
    """Grant the codex entries owed to the species and its parents (``grant_species_codex``)."""
    from world.character_creation.sheet_writers import grant_species_codex  # noqa: PLC0415

    grant_species_codex(sheet, require_roster_entry=True)


def _finalize_technique_personalizations(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Step 1d (#4099): seed the Motif from the gift resonance, then write the picks.

    The Motif seed is unconditional: any technique perk (now or in play) needs the
    character's Motif to carry their gift resonance. Creation ties no facets to it (#5204):
    a player ties facets on the sheet after creation, so a flourish that needs a facet is
    bought in play.
    """
    from world.character_creation.resonance_weights import (  # noqa: PLC0415
        draft_lead_resonance_id,
    )
    from world.magic.models import Resonance  # noqa: PLC0415
    from world.magic.services.creation_personalization import (  # noqa: PLC0415
        apply_creation_personalizations,
        parse_personalization_picks,
    )
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        seed_motif_from_gift_resonance,
    )

    resonance_id = draft_lead_resonance_id(draft.draft_data)
    resonance = Resonance.objects.filter(pk=resonance_id).first() if resonance_id else None
    if resonance is not None:
        seed_motif_from_gift_resonance(sheet, resonance)
    picks = parse_personalization_picks(
        draft.draft_data.get(TECHNIQUE_PERSONALIZATIONS_KEY),
        technique_ids=draft.draft_data.get("selected_technique_ids") or [],
    )
    apply_creation_personalizations(sheet, picks, resonance=resonance)


@transaction.atomic
def finalize_magic_data(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """Give the new character its magic from the draft's picks (``provision_magic``, #4224).

    Called during finalize_character() after the CharacterSheet exists. The shared
    writer links the catalog Gift and Techniques, the species gifts and languages, the
    tradition and its Academy obligation and codex, the aura and Glimpse, and the anima
    and fatigue pools, in finalize's order. The draft-only steps run as hooks where they
    always ran: the technique personalizations after the languages, the other CG choices'
    codex grants after the tradition's, and the Glimpse-born distinction links once the
    aura exists.

    No ``Ritual``, ``RitualCheckConfig`` or ritual knowledge row is written (#5394): the
    anima ritual is defined after creation, during onboarding (#5210), and the
    character's magic check rolls her Path's stats and skill.
    """
    from world.character_creation.magic_writer import (  # noqa: PLC0415
        MagicHooks,
        MagicPicks,
        provision_magic,
        resolve_rows,
        resolve_weighted_resonances,
    )
    from world.magic.constants import AcquisitionOrigin  # noqa: PLC0415
    from world.magic.models import Gift, Technique  # noqa: PLC0415

    data = draft.draft_data

    # A stale gift id fails loudly, as it always has: the stage validated it, so a
    # missing row means the catalog changed under the draft.
    gift_id = data.get("selected_gift_id")
    picks = MagicPicks(
        tradition=draft.selected_tradition,
        gift=Gift.objects.get(pk=gift_id) if gift_id else None,
        techniques=resolve_rows(Technique, data.get("selected_technique_ids") or []),
        resonances=resolve_weighted_resonances(data),
        account=draft.account,
        origin=AcquisitionOrigin.CHARACTER_CREATION,
        species=draft.selected_species,
        base_species=draft.layered_base_species,
        beginnings=draft.selected_beginnings,
        # Only what the draft's memory state asks is written (#5292): answers and a
        # story kept in the draft from before a change of mind stay there.
        glimpse_story=draft_glimpse_story(draft),
        glimpse_tag_ids=[tag.pk for tag in asked_glimpse_tags(draft)],
        glimpse_memory=draft_glimpse_memory(draft),
    )

    def other_codex() -> None:
        _finalize_path_codex_grants(draft, sheet)
        _finalize_beginnings_codex_grants(draft, sheet)
        _finalize_realm_codex_grants(draft, sheet)
        _finalize_distinction_codex_grants(draft, sheet)
        _finalize_species_codex(sheet)

    provision_magic(
        sheet,
        picks,
        hooks=MagicHooks(
            after_languages=lambda: _finalize_technique_personalizations(draft, sheet),
            after_tradition_codex=other_codex,
            after_aura=lambda aura: _link_glimpse_distinctions(draft, sheet, aura),
        ),
        require_roster_entry=True,
    )
    _finalize_combat_style(draft, sheet)


def _finalize_combat_style(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """A style the draft picked while creation still asked becomes the character's (#4921, #6214).

    Its trained skill value
    rides ``draft_data["magic_skills"]`` into ``_create_skill_values`` like any Magic
    skill, so both skill stores are written there. No style chosen leaves none.
    """
    if draft.selected_combat_style_id is None:
        return
    sheet.combat_style = draft.selected_combat_style
    sheet.save(update_fields=["combat_style"])


def _link_glimpse_distinctions(draft: CharacterDraft, sheet: CharacterSheet, aura: Any) -> None:
    """Mark the cards the Glimpse gave as born there (#5292).

    Every card that arrived through a line of the Glimpse chapter: an answer's card and
    the card that marks a blackout or no memory alike.
    """
    from world.magic.services.glimpse import link_distinction_to_glimpse  # noqa: PLC0415

    picked_offer_ids = {
        offer_id
        for entry in draft.draft_data.get("distinctions", [])
        for offer_id in entry.get("offer_ids", [])
        if isinstance(offer_id, int)
    }
    if not picked_offer_ids:
        return
    from world.character_creation.constants import OfferChapter  # noqa: PLC0415
    from world.character_creation.models import DistinctionOffer  # noqa: PLC0415
    from world.distinctions.models import CharacterDistinction  # noqa: PLC0415

    glimpse_distinction_ids = set(
        DistinctionOffer.objects.filter(
            pk__in=picked_offer_ids, chapter=OfferChapter.GLIMPSE
        ).values_list("distinction_id", flat=True)
    )
    if not glimpse_distinction_ids:
        return
    for character_distinction in CharacterDistinction.objects.filter(
        character=sheet, distinction_id__in=glimpse_distinction_ids
    ):
        link_distinction_to_glimpse(character_distinction, aura)


def _finalize_academy_entrance_obligation(draft: CharacterDraft, sheet: CharacterSheet) -> None:
    """The Academy entrance obligation for the draft's tradition (shared writer)."""
    from world.character_creation.magic_writer import academy_entrance_obligation  # noqa: PLC0415

    if draft.selected_tradition is None:
        return
    academy_entrance_obligation(sheet, draft.selected_tradition)


def _grant_beginnings_ritual_knowledge(draft: CharacterDraft, roster_entry: RosterEntry) -> None:
    """Grant the selected Beginnings' rituals (``grant_beginnings_rituals``). Idempotent.

    Beginnings is not stored where ``reconcile_ritual_knowledge`` walks, so this runs
    before the general reconciliation pass.
    """
    if draft.selected_beginnings is None:
        return
    from world.character_creation.sheet_writers import grant_beginnings_rituals  # noqa: PLC0415

    grant_beginnings_rituals(roster_entry.character_sheet, draft.selected_beginnings)


def submit_draft_for_review(
    draft: CharacterDraft, *, submission_notes: str = ""
) -> DraftApplication:
    """
    Submit a character draft for staff review.

    Creates a DraftApplication in SUBMITTED status and logs a status change comment.

    Args:
        draft: The CharacterDraft to submit.
        submission_notes: Optional notes from the player about the submission.

    Returns:
        The created DraftApplication instance.

    Raises:
        ValueError: If the draft already has an application or is not ready to submit.
    """
    from world.character_creation.models import (  # noqa: PLC0415
        DraftApplication,
        DraftApplicationComment,
    )

    if hasattr(draft, "application"):
        try:
            draft.application  # noqa: B018
            msg = "This draft already has an application."
            raise CharacterCreationError(msg)
        except DraftApplication.DoesNotExist:
            pass

    if not draft.can_submit():
        msg = "Draft is not complete enough to submit."
        raise CharacterCreationError(msg)

    application = DraftApplication.objects.create(
        draft=draft,
        player_account=draft.account,
        status=ApplicationStatus.SUBMITTED,
        submission_notes=submission_notes,
    )
    DraftApplicationComment.objects.create(
        application=application,
        author=None,
        text="Application submitted for review.",
        comment_type=CommentType.STATUS_CHANGE,
    )

    # Attach invite context if the submitting account arrived via an invite (#2483)
    try:
        from world.roster.services.invite_notifications import (  # noqa: PLC0415
            notify_inviter_of_submission,
        )
        from world.roster.services.invite_services import annotate_application  # noqa: PLC0415

        invite = annotate_application(application, application.player_account)
        if invite is not None:
            notify_inviter_of_submission(invite, application)
    except Exception:
        logger.exception(
            "Failed to annotate/notify invite for application %s",
            application.pk,
        )

    from world.character_creation.email_service import CGEmailService  # noqa: PLC0415

    try:
        CGEmailService.handle_submission(application)
    except Exception:
        logger.exception("Failed to send CG submission emails for application %s", application.pk)
    _alert_staff_of_application("New character to review", application)

    return application


def _alert_staff_of_application(text: str, application: DraftApplication) -> None:
    """Tell staff on Discord that ``application`` waits for them (#6242)."""
    alert_staff(
        f"{text}: {application.draft.draft_data.get('first_name', '')}",
        f"/staff/applications/{application.pk}",
    )


def unsubmit_draft(application: DraftApplication) -> None:
    """
    Un-submit a draft application, returning it to editable state.

    Sets the application status back to REVISIONS_REQUESTED so the player
    can resume editing.

    Args:
        application: The DraftApplication to un-submit.

    Raises:
        ValueError: If the application is not in SUBMITTED status.
    """
    from world.character_creation.models import DraftApplicationComment  # noqa: PLC0415

    if application.status != ApplicationStatus.SUBMITTED:
        msg = "You can only un-submit an application while it is submitted."
        raise CharacterCreationError(msg)

    application.status = ApplicationStatus.REVISIONS_REQUESTED
    application.save(update_fields=["status"])
    DraftApplicationComment.objects.create(
        application=application,
        author=None,
        text="Player resumed editing.",
        comment_type=CommentType.STATUS_CHANGE,
    )


def resubmit_draft(application: DraftApplication, *, comment: str = "") -> None:
    """
    Resubmit a draft application after revisions.

    Optionally creates a player message comment before changing status back
    to SUBMITTED.

    Args:
        application: The DraftApplication to resubmit.
        comment: Optional message from the player about changes made.

    Raises:
        CharacterCreationError: If the application is not in REVISIONS_REQUESTED
            status, or the draft can no longer submit.
    """
    from world.character_creation.models import DraftApplicationComment  # noqa: PLC0415

    if application.status != ApplicationStatus.REVISIONS_REQUESTED:
        msg = "You can only resubmit an application after revisions are requested."
        raise CharacterCreationError(msg)

    # Same gate as submit_draft_for_review: a revision can leave a stage failing
    # (an unspent magical training pool, a dropped required pick).
    if not application.draft.can_submit():
        msg = "Draft is not complete enough to submit."
        raise CharacterCreationError(msg)

    if comment:
        DraftApplicationComment.objects.create(
            application=application,
            author=application.draft.account,
            text=comment,
            comment_type=CommentType.MESSAGE,
        )

    application.status = ApplicationStatus.SUBMITTED
    application.save(update_fields=["status"])
    DraftApplicationComment.objects.create(
        application=application,
        author=None,
        text="Application resubmitted for review.",
        comment_type=CommentType.STATUS_CHANGE,
    )
    # A player can take a waiting character back and resubmit it as often as they like.
    if cache.add(f"resubmitted-alert:{application.pk}", True, _RESUBMITTED_ALERT_PAUSE):
        _alert_staff_of_application("Resubmitted character to review", application)


def withdraw_draft(application: DraftApplication) -> None:
    """
    Withdraw a draft application.

    Sets the application to WITHDRAWN status and stamps ``expires_at``. Nothing is
    deleted on that date.

    Args:
        application: The DraftApplication to withdraw.

    Raises:
        ValueError: If the application is already in a terminal state.
    """
    from world.character_creation.models import (  # noqa: PLC0415
        SOFT_DELETE_DAYS,
        DraftApplicationComment,
    )

    if application.is_terminal:
        msg = "This application is already closed, so you can't withdraw it."
        raise CharacterCreationError(msg)

    application.status = ApplicationStatus.WITHDRAWN
    application.expires_at = timezone.now() + timedelta(days=SOFT_DELETE_DAYS)
    application.save(update_fields=["status", "expires_at"])
    DraftApplicationComment.objects.create(
        application=application,
        author=None,
        text="Application withdrawn by player.",
        comment_type=CommentType.STATUS_CHANGE,
    )


def restart_draft(draft: CharacterDraft) -> None:
    """Delete ``draft`` so its player can start again, withdrawing a live application first.

    The application outlives the draft (its ``draft`` link is set to null), so a draft
    deleted while submitted, in review or sent back left an application in the staff queue
    with no character behind it (#5203). A terminal application is left as it stands.
    """
    from world.character_creation.models import DraftApplication  # noqa: PLC0415

    with transaction.atomic():
        application = DraftApplication.objects.filter(draft=draft).first()
        if application is not None and not application.is_terminal:
            withdraw_draft(application)
        draft.delete()


# ── Staff Review Services ───────────────────────────────────────────────────


def claim_application(
    application: DraftApplication, *, reviewer: AbstractBaseUser | AnonymousUser
) -> None:
    """
    Claim a submitted application for staff review.

    Sets the application to IN_REVIEW, assigns the reviewer, and records the timestamp.

    Args:
        application: The DraftApplication to claim.
        reviewer: The staff AccountDB claiming the application.

    Raises:
        ValueError: If the application is not in SUBMITTED status.
    """
    from world.character_creation.models import DraftApplicationComment  # noqa: PLC0415

    if application.status != ApplicationStatus.SUBMITTED:
        msg = "Can only claim applications that are in Submitted status."
        raise CharacterCreationError(msg)

    application.status = ApplicationStatus.IN_REVIEW
    application.reviewer = reviewer
    application.reviewed_at = timezone.now()
    application.save(update_fields=["status", "reviewer", "reviewed_at"])
    DraftApplicationComment.objects.create(
        application=application,
        author=None,
        text=f"Claimed for review by {reviewer.username}.",
        comment_type=CommentType.STATUS_CHANGE,
    )


@discarding_rooms_on_failure()  # a failed approval leaves nothing in memory (#5819)
@transaction.atomic
def approve_application(
    application: DraftApplication, *, reviewer: AbstractBaseUser | AnonymousUser, comment: str = ""
) -> None:
    """
    Approve an application and finalize the character.

    Optionally creates a staff message comment, then sets status to APPROVED,
    records the reviewer/timestamp, creates a status change comment, and
    calls finalize_character on the draft.

    Args:
        application: The DraftApplication to approve.
        reviewer: The staff AccountDB approving the application.
        comment: Optional message from the reviewer.

    Raises:
        ValueError: If the application is not in IN_REVIEW status.
        BeginningNotReadyError: If there is no starting room, or a mission cannot be given.
    """
    from world.character_creation.models import DraftApplicationComment  # noqa: PLC0415

    if application.status != ApplicationStatus.IN_REVIEW:
        msg = "Can only approve applications that are in In Review status."
        raise CharacterCreationError(msg)

    _require_playable_start(application.draft)

    if comment:
        DraftApplicationComment.objects.create(
            application=application,
            author=reviewer,
            text=comment,
            comment_type=CommentType.MESSAGE,
        )

    # The application is an identity-mapped row: when any write below fails (finalize
    # refusing an incomplete draft, or the roster move, the tenure row or the house wake after
    # it) the rollback reverts the table but not this instance, so put back what the approval
    # wrote before the failure leaves (django_notes.md, "Idmapper Rollback Staleness").
    # Finalize's own checks cannot move ahead of the write, because the audit fields are read
    # off the draft finalize deletes.
    audited_fields = ["status", "reviewer", "reviewed_at", "player_account", "character_name"]
    before = {name: getattr(application, name) for name in audited_fields}
    all_writes_done = False
    try:
        application.status = ApplicationStatus.APPROVED
        application.reviewer = reviewer
        application.reviewed_at = timezone.now()

        # Preserve audit data before finalize_character deletes the draft
        draft = application.draft
        application.player_account = draft.account
        application.character_name = draft.draft_data.get("first_name", "")
        application.save(update_fields=audited_fields)
        DraftApplicationComment.objects.create(
            application=application,
            author=None,
            text=f"Application approved by {reviewer.username}.",
            comment_type=CommentType.STATUS_CHANGE,
        )

        player_account = draft.account
        character = finalize_character(draft, add_to_roster=False)

        # Move character from Pending → Active roster
        active_roster = Roster.objects.get(roster_type=RosterType.ACTIVE)
        roster_entry = character.sheet_data.roster_entry
        roster_entry.move_to_roster(active_roster)

        # Create RosterTenure linking player to character
        player_data, _ = PlayerData.objects.get_or_create(account=player_account)
        reviewer_data, _ = PlayerData.objects.get_or_create(account=reviewer)

        player_number = roster_entry.tenures.count() + 1
        RosterTenure.objects.create(
            player_data=player_data,
            roster_entry=roster_entry,
            player_number=player_number,
            start_date=timezone.now(),
            approved_date=timezone.now(),
            approved_by=reviewer_data,
        )
        # An approval is presence (#5069): a dormant house this character belongs to wakes.
        from world.societies.houses.dormancy import wake_houses_for  # noqa: PLC0415

        wake_houses_for(player_account)
        _wait_off_the_grid(character)
        all_writes_done = True
    finally:
        if not all_writes_done:
            for name, value in before.items():
                setattr(application, name, value)

    from world.character_creation.email_service import CGEmailService  # noqa: PLC0415

    try:
        CGEmailService.send_application_approved(application, comment=comment)
    except Exception:
        logger.exception("Failed to send CG approval email for application %s", application.pk)


def request_revisions(
    application: DraftApplication, *, reviewer: AbstractBaseUser | AnonymousUser, comment: str
) -> None:
    """
    Request revisions on an application.

    Creates a staff message comment with feedback, then sets status to
    REVISIONS_REQUESTED with a status change comment.

    Args:
        application: The DraftApplication to request revisions on.
        reviewer: The staff AccountDB requesting revisions.
        comment: Required feedback message for the player.

    Raises:
        ValueError: If the application is not in IN_REVIEW status.
        ValueError: If comment is empty.
    """
    from world.character_creation.models import DraftApplicationComment  # noqa: PLC0415

    if application.status != ApplicationStatus.IN_REVIEW:
        msg = "Can only request revisions on applications that are in In Review status."
        raise CharacterCreationError(msg)

    if not comment.strip():
        msg = "A comment is required when requesting revisions."
        raise CharacterCreationError(msg)

    DraftApplicationComment.objects.create(
        application=application,
        author=reviewer,
        text=comment,
        comment_type=CommentType.MESSAGE,
    )

    application.status = ApplicationStatus.REVISIONS_REQUESTED
    application.reviewed_at = timezone.now()
    application.save(update_fields=["status", "reviewed_at"])
    DraftApplicationComment.objects.create(
        application=application,
        author=None,
        text=f"Revisions requested by {reviewer.username}.",
        comment_type=CommentType.STATUS_CHANGE,
    )

    from world.character_creation.email_service import CGEmailService  # noqa: PLC0415

    try:
        CGEmailService.send_revisions_requested(application, comment=comment)
    except Exception:
        logger.exception(
            "Failed to send CG revisions-requested email for application %s", application.pk
        )


def deny_application(
    application: DraftApplication, *, reviewer: AbstractBaseUser | AnonymousUser, comment: str
) -> None:
    """
    Deny an application.

    Creates a staff message comment with the denial reason, then sets status
    to DENIED with reviewer, timestamp, and an ``expires_at`` on which
    nothing is deleted.

    Args:
        application: The DraftApplication to deny.
        reviewer: The staff AccountDB denying the application.
        comment: Required denial reason for the player.

    Raises:
        ValueError: If the application is not in IN_REVIEW status.
        ValueError: If comment is empty.
    """
    from world.character_creation.models import (  # noqa: PLC0415
        SOFT_DELETE_DAYS,
        DraftApplicationComment,
    )

    if application.status != ApplicationStatus.IN_REVIEW:
        msg = "Can only deny applications that are in In Review status."
        raise CharacterCreationError(msg)

    if not comment.strip():
        msg = "A comment is required when denying an application."
        raise CharacterCreationError(msg)

    DraftApplicationComment.objects.create(
        application=application,
        author=reviewer,
        text=comment,
        comment_type=CommentType.MESSAGE,
    )

    application.status = ApplicationStatus.DENIED
    application.reviewer = reviewer
    application.reviewed_at = timezone.now()
    application.expires_at = timezone.now() + timedelta(days=SOFT_DELETE_DAYS)
    application.save(update_fields=["status", "reviewer", "reviewed_at", "expires_at"])
    DraftApplicationComment.objects.create(
        application=application,
        author=None,
        text=f"Application denied by {reviewer.username}.",
        comment_type=CommentType.STATUS_CHANGE,
    )

    from world.character_creation.email_service import CGEmailService  # noqa: PLC0415

    try:
        CGEmailService.send_application_denied(application)
    except Exception:
        logger.exception("Failed to send CG denial email for application %s", application.pk)


def add_application_comment(
    application: DraftApplication, *, author: AbstractBaseUser | AnonymousUser, text: str
) -> DraftApplicationComment:
    """
    Add a message comment to an application.

    Args:
        application: The DraftApplication to comment on.
        author: The AccountDB authoring the comment.
        text: The comment text.

    Returns:
        The created DraftApplicationComment instance.

    Raises:
        ValueError: If text is empty.
    """
    from world.character_creation.models import DraftApplicationComment  # noqa: PLC0415

    if not text.strip():
        msg = "Comment text cannot be empty."
        raise CharacterCreationError(msg)

    return DraftApplicationComment.objects.create(
        application=application,
        author=author,
        text=text,
        comment_type=CommentType.MESSAGE,
    )


@discarding_rooms_on_failure()  # a failed creation leaves nothing in memory
@transaction.atomic
def finalize_gm_character(
    draft: CharacterDraft, *, claim_as_npc: bool = False
) -> tuple[RosterEntry, Story]:
    """Finalize a GM-initiated draft into a roster character + story.

    Creates Character + CharacterSheet + PRIMARY Persona, a Story linked to
    the GM's target table, and a StoryParticipation linking the character to
    the story. By default the RosterEntry lands on the Available roster with
    no tenure (an appable future PC).

    ``claim_as_npc`` (#3426): when True, the entry lands on the NPC shelf
    instead, and an active RosterTenure binds it to ``draft.account`` --
    the same JUNIOR+/GMLevelCap.max_story_npcs authorization
    ``mint_story_npc`` enforces (``check_story_npc_cap``), so a heavyweight
    full-CG NPC gets the same hand-off as the lightweight mint. Use for a
    recurring antagonist the GM plays, never an appable roster PC.

    Args:
        draft: CharacterDraft with is_gm_creation=True, target_table set,
            story_title set.
        claim_as_npc: land the entry on the NPC shelf with an active
            tenure to ``draft.account``, instead of tenure-less on Available.

    Returns:
        (roster_entry, story)

    Raises:
        ValidationError: if draft is not a GM draft, missing target_table,
            missing story_title, or (``claim_as_npc``) the account lacks
            JUNIOR+ GM trust or is at its Story NPC cap.
    """
    from world.roster.services.staff_characters import (  # noqa: PLC0415
        StaffMintError,
        check_story_npc_cap,
    )
    from world.stories.constants import StoryOwner  # noqa: PLC0415
    from world.stories.models import Story, StoryParticipation  # noqa: PLC0415
    from world.stories.services.progress import create_character_progress  # noqa: PLC0415

    if not draft.is_gm_creation:
        msg = "Draft is not a GM creation draft."
        raise ValidationError(msg)
    if draft.target_table is None:
        msg = "GM drafts require a target_table at finalize."
        raise ValidationError(msg)
    if draft.target_table.gm.account_id != draft.account_id:
        msg = "You do not own the target table."
        raise ValidationError(msg)
    if not draft.story_title:
        msg = "GM drafts require a story_title at finalize."
        raise ValidationError(msg)
    if draft.defined_house() is not None:
        # Staff review the house with the character, and this path has no review (#5773).
        msg = "A house of its own needs staff approval. Submit the character for review."
        raise ValidationError(msg)
    if claim_as_npc:
        try:
            check_story_npc_cap(draft.account)
        except StaffMintError as exc:
            raise ValidationError(exc.user_message) from exc

    _prepare_draft_entries(draft)
    keep_claimed_rows(draft)

    # NAMED-path family must exist before the name is built (#3617): the surname
    # comes from the family name.
    _materialize_named_family(draft)

    # Build name — reuse helper (handles tarot surname for orphans, plain
    # first_name otherwise).
    full_name = _build_character_full_name(draft)

    # Create Character + Sheet + Primary Persona atomically.
    character, sheet, primary_persona = _create_playable_character(full_name)

    # Populate sheet demographics and mechanics (shared helpers).
    _apply_sheet_demographics(sheet, draft)
    _apply_character_mechanics(character, draft)
    # This path makes neither a true form nor markings, so a striking feature on a
    # trait is written and one on a marking is skipped with a warning (#5283): the
    # row it would name does not exist.
    _create_striking_features(sheet, draft.striking_feature_rows(), {})

    # Vacancy binding (#3648): take the chosen opening's kin claim and org
    # membership, mirroring the player finalize flow.
    _bind_vacancy(draft, sheet)

    # Connection reputation seeding (#3660): mirrors the player finalize flow.
    _seed_connection_reputation(draft, primary_persona)
    _write_actor_sheet(draft, sheet, primary_persona, character)
    _write_final_touches_doors(draft, sheet, primary_persona)

    # Finalize magic data (same as player finalize flow — GM-created
    # characters may have gift/technique/tradition/aura selections in the draft).
    finalize_magic_data(draft, sheet)

    # NOTE: home and location are intentionally unset. A GM-created character
    # sits on the Available roster with no location. Once a player claims the
    # character (via RosterApplication → tenure), downstream code sets the
    # starting location at activation time. ``claim_as_npc`` skips this
    # entirely -- the entry lands on the NPC shelf, already tenured to the GM.
    # Stamp GM_TABLE provenance either way (#1506): the player-GM authored
    # this for their table, recorded as a viewable quality/trust signal
    # alongside the GM's account and the table itself.
    entry = RosterEntry.objects.create(
        character_sheet=sheet,
        roster=Roster.objects.get(
            roster_type=RosterType.NPC if claim_as_npc else RosterType.AVAILABLE
        ),
        creation_provenance=CreationProvenance.GM_TABLE,
        created_by_account=draft.account,
        created_for_table=draft.target_table,
    )
    if claim_as_npc:
        # #3426: bind the finalizing GM's own account by an active tenure, the
        # same working-set shape mint_story_npc/mint_gm_character grant --
        # what the persona picker and telnet @ic key on.
        player_data, _ = PlayerData.objects.get_or_create(account=draft.account)
        RosterTenure.objects.create(
            player_data=player_data,
            roster_entry=entry,
            player_number=1,
            start_date=timezone.now(),
            approved_date=timezone.now(),
            approved_by=player_data,
        )

    # Create the Story tied to the GM's target table.
    story = Story.objects.create(
        title=draft.story_title,
        description=draft.story_description,
        primary_table=draft.target_table,
        owner=StoryOwner.CHARACTER,
        character_sheet=sheet,
    )
    story.owners.add(draft.account)
    story.invalidate_owner_cache()

    # Link character to the story.
    StoryParticipation.objects.create(
        story=story,
        character=character.sheet_data,
        is_active=True,
    )

    # Create a progress pointer so the Phase 2 dashboard has something to show.
    # current_episode starts null (pre-story / frontier); GM sets the first episode later.
    # Uses create_character_progress to evaluate auto-beats at snapshot time —
    # catches retroactive matches if the character already satisfies a beat.
    create_character_progress(
        story=story,
        character_sheet=sheet,
        current_episode=None,
    )

    # Convert unspent CG points → XP (best-effort) and delete draft.
    _convert_remaining_cg_points_to_xp(draft, character)
    draft.delete()

    return entry, story


# =============================================================================
# Origin-story guided-flow write services (#2478)
#
# Single write path for a character's origin story: slot answers and prose
# assembly. Every mutation recomputes ``CharacterSheet.origin_story_state`` so
# the cached state never drifts from the slot rows (the field is a cache of
# truth, mirroring the ``glimpse_state`` precedent, #2427).
# =============================================================================


class _Keep:
    """Sentinel type for ``set_origin_slot``'s ``organization``/``figure_name`` kwargs
    (#3660 fix round 1): distinguishes "caller didn't mention this field, leave
    it alone" from "caller passed None/'', clear it." A plain ``None``/``""``
    default would make every caller that omits these kwargs (the post-CG
    write-in editor, ``character_sheets/views.py``) silently wipe an existing
    group tie or named figure on every edit.
    """


_KEEP: Final = _Keep()


def origin_story_state_for(*, has_slots: bool, has_prose: bool) -> OriginStoryState:
    """The origin story's state from whether answers and a Background exist (#2478, #5206)."""
    if has_prose and has_slots:
        return OriginStoryState.COMPLETE
    if has_slots:
        return OriginStoryState.SLOTS_ONLY
    return OriginStoryState.NOT_STARTED


def refresh_origin_story_state(sheet: CharacterSheet) -> OriginStoryState:
    """Recompute and persist ``origin_story_state`` from slot rows + prose.

    Mirrors ``refresh_glimpse_state`` (``glimpse.py:28-39``).
    """
    state = origin_story_state_for(
        has_slots=sheet.origin_slots.exists(),
        has_prose=bool(sheet.background and sheet.background.strip()),
    )
    if sheet.origin_story_state != state:
        sheet.origin_story_state = state
        sheet.save(update_fields=["origin_story_state"])
    return state


@transaction.atomic
def set_origin_slot(  # noqa: PLR0913 - one write path for every question kind (#3660)
    sheet: CharacterSheet,
    slot: OriginTemplateSlot,
    value: str,
    choice: OriginTemplateSlotChoice | None = None,
    *,
    organization: Organization | _Keep | None = _KEEP,
    figure_name: str | _Keep = _KEEP,
) -> None:
    """Upsert a character's answer (text, picked choice, anchor, person), then refresh state.

    Mirrors ``set_glimpse_tags`` (``glimpse.py:42-62``). ``organization`` and
    ``figure_name`` are the entity-linked/life-stage-tagged connection fields
    added in #3660: the group a GROUP question anchored to, or the group a
    PERSON question's named figure belongs to. Both default to the ``_KEEP``
    sentinel rather than ``None``/``""``, so a caller that only ever edits
    ``value`` (the post-CG write-in editor) leaves an existing tie/figure
    alone instead of silently clearing it (#3660 fix round 1, Controller
    Ruling F); finalize passes both explicitly, so it is unaffected. Pass
    ``organization=None`` explicitly to clear an existing tie, and
    ``figure_name=""`` explicitly to clear an existing person.
    """
    defaults: dict[str, object] = {"value": value, "choice": choice}
    if organization is not _KEEP:
        defaults["organization"] = organization
    if figure_name is not _KEEP:
        defaults["figure_name"] = figure_name
    CharacterOriginSlot.objects.update_or_create(sheet=sheet, slot=slot, defaults=defaults)
    refresh_origin_story_state(sheet)


def clear_origin_slot(sheet: CharacterSheet, slot: OriginTemplateSlot) -> None:
    """Delete a slot answer and recompute state."""
    CharacterOriginSlot.objects.filter(sheet=sheet, slot=slot).delete()
    refresh_origin_story_state(sheet)


def assemble_origin_prose(sheet: CharacterSheet) -> str:
    """Compose the frame narrative + slot answers into prose.

    Pure template concatenation, no LLM. Read by the Durance testament
    (``progression.services.durance_registration``); since #5178 it is no longer
    written into ``Profile.background``, which is the player's own text. Returns
    an empty string when the sheet has no answers and no beats.
    """
    rows = list(
        sheet.origin_slots.select_related("slot__template", "choice", "beat").order_by(
            "slot__sort_order", "beat__sort_order"
        )
    )
    slots = [row for row in rows if row.slot_id is not None]
    beats = [row for row in rows if row.beat_id is not None]
    if not slots and not beats:
        return ""

    lines: list[str] = []
    template: OriginTemplate | None = slots[0].slot.template if slots else None
    if template is not None:
        lines += [template.frame_narrative, ""]
    lines.extend(_origin_slot_lines(slots))
    lines.extend(_origin_beat_lines(beats))
    return "\n".join(lines).strip()


def _origin_slot_lines(slots: list[CharacterOriginSlot]) -> list[str]:
    """Render the selected answers for an origin template."""
    lines: list[str] = []
    for row in slots:
        lines.append(row.slot.prompt)
        answer = row.choice.name if row.choice is not None else ""
        if row.value:
            answer = f"{answer}: {row.value}" if answer else row.value
        lines.extend((answer, ""))
    return lines


def _origin_stage_lines(label: str, rows: list[CharacterOriginSlot]) -> list[str]:
    """Render one stage and its known beats."""
    if all(row.unknown for row in rows):
        return [f"{label}: unknown", ""]
    lines: list[str] = []
    for row in rows:
        if row.unknown:
            continue
        lines.append(f"{label}: {row.beat.name}")
        if row.value:
            lines.append(row.value)
        lines.append("")
    return lines


def _origin_beat_lines(beats: list[CharacterOriginSlot]) -> list[str]:
    """Render the life by stage, in chronological order.

    The beats in the order of a life (#4124): the stage, the beat, the line the player
    wrote under it. A stage every one of whose beats is unknown reads
    "<Stage>: unknown" and nothing more; an unknown beat under a stage otherwise told
    says nothing.
    """
    from world.character_creation.offers import LIFE_STAGE_ORDER  # noqa: PLC0415

    beats.sort(key=lambda r: (LIFE_STAGE_ORDER.get(r.beat.life_stage, 99), r.beat.sort_order))
    by_stage: dict[str, list[CharacterOriginSlot]] = defaultdict(list)
    for row in beats:
        by_stage[row.beat.life_stage].append(row)
    lines: list[str] = []
    for stage in sorted(by_stage, key=lambda v: LIFE_STAGE_ORDER.get(v, 99)):
        label = LifeStage(stage).label if stage in LifeStage.values else stage
        lines.extend(_origin_stage_lines(label, by_stage[stage]))
    return lines


# =============================================================================
# Upbringing / family-path selection services (#3617)
# =============================================================================

_TAROT_DRAFT_KEYS = ("tarot_card_name", "tarot_reversed")
#: Picked on the page of a family of the player's own, and nowhere else. What the player typed
#: there, the family's name and its parents, is not listed: only the player deletes it.
_NAMED_FAMILY_DRAFT_KEYS = (
    "family_template_id",
    "family_facet_picks",
    FAMILY_PATRON_BEING_ID,
    "crew_slot_id",
)
_UPBRINGING_DRAFT_KEYS = ("origin_slots", "origin_choices", *_NAMED_FAMILY_DRAFT_KEYS)


def _unfitting_template_keys(draft: CharacterDraft, template: HouseTemplate | None) -> list[str]:
    """Trim ``family_facet_picks`` to the template's questions; name the keys to drop whole."""
    from world.societies.houses.creator import patron_choices, patron_question  # noqa: PLC0415

    questions = template.charter_questions.all() if template is not None else ()
    asked = {str(question.pk) for question in questions if not question.sets_patron}
    keys: list[str] = []
    picks = draft.draft_data.get("family_facet_picks")
    if picks and not (isinstance(picks, dict) and asked.issuperset(picks)):
        kept = {k: v for k, v in picks.items() if k in asked} if isinstance(picks, dict) else {}
        if kept:
            draft.draft_data["family_facet_picks"] = kept
        else:
            keys.append("family_facet_picks")
    patron = patron_question(template) if template is not None else None
    gods = {being.pk for being in patron_choices(patron)} if patron is not None else set()
    if draft.draft_data.get(FAMILY_PATRON_BEING_ID) not in gods:
        keys.append(FAMILY_PATRON_BEING_ID)
    if template is None or not template.founds_a_crew:
        keys.append("crew_slot_id")
    return keys


def _unfitting_family_keys(
    draft: CharacterDraft,
    template: OriginTemplate,
    family_template: HouseTemplate | None,
    *,
    named: bool,
) -> list[str]:
    """The ``draft_data`` keys the draft's family path does not ask for."""
    keys = (
        _unfitting_template_keys(draft, family_template)
        if named
        else list(_NAMED_FAMILY_DRAFT_KEYS)
    )
    if draft.resolve_family_path() != FamilyPath.NONE and template.parentage != Parentage.UNKNOWN:
        keys.extend(_TAROT_DRAFT_KEYS)
    return keys


def drop_unfitting_family_answers(draft: CharacterDraft) -> list[str]:
    """Drop every family pick the draft's path and Family Template do not ask for (#5773).

    The one rule for it: ``set_family_path``, ``clear_family_selection`` and every draft
    save run it, so the page has none of its own, and a draft that held such answers from
    before is put right by its next save. It reads what the draft holds now, not what
    changed. A question two templates share keeps its answer. The family's name and the
    parents' names, genders and fates always stay, for the player to come back to; the
    surname and ``_bind_invented_parents`` read them only on the path that asks for them.

    Changes the draft in memory and returns the fields to save.
    """
    template = draft.selected_origin_template
    if template is None:
        return []
    named = draft.resolve_family_path() == FamilyPath.NAMED
    family_template = draft.resolve_family_template() if named else None
    data_before = dict(draft.draft_data)
    for key in _unfitting_family_keys(draft, template, family_template, named=named):
        draft.draft_data.pop(key, None)
    changed = ["draft_data"] if draft.draft_data != data_before else []

    fields: list[str] = []
    served = draft.served_house_id
    if (
        family_template is None
        or not family_template.served_house_choices.filter(pk=served).exists()
    ):
        fields.append("served_house")
    # The page asks the other parent's species of known parents only.
    if not named or template.parentage != Parentage.KNOWN:
        fields.extend(("second_parent_species", "second_parent_base_species"))
    for field in fields:
        if getattr(draft, field) is not None:
            setattr(draft, field, None)
            changed.append(field)
    return changed


def let_go_of_unfiled_land(draft: CharacterDraft) -> None:
    """Drop the land picked for a house, unless the house is already filed (#6162).

    A route or family path the player has left has no house builder to drop it from, so
    the land would stay held, for a staff account with no time limit.
    """
    from world.societies.houses.models import HouseClaim  # noqa: PLC0415

    if draft.claimed_title_id and not HouseClaim.objects.filter(draft=draft).exists():
        draft.claimed_title = None


def clear_family_selection(draft: CharacterDraft) -> None:
    """Clear everything anchored to the family path/Upbringing (#3648 review fix).

    Shared by ``select_origin_template`` (a genuine Upbringing change) and
    ``CharacterDraftSerializer.update()``'s explicit ``selected_origin_template_id:
    null`` branch, so the two clearing lists cannot drift apart again - a prior
    version of the serializer's null branch hand-duplicated this list and forgot
    ``selected_vacancy``/``served_house``, leaving a stale Vacancy priced into
    ``calculate_upbringing_cost()`` with no Upbringing left to justify it. Does
    not touch ``selected_origin_template`` itself or save - the caller sets the
    template field first (to the new pick, or to ``None``), since
    ``drop_unfitting_family_answers`` reads it, and persists.
    """
    draft.family_path = ""
    draft.family = None
    draft.claimed_kin_slot = None
    draft.claimed_kin_pool = None
    draft.selected_vacancy = None
    draft.served_house = None
    let_go_of_unfiled_land(draft)
    for key in _UPBRINGING_DRAFT_KEYS:
        draft.draft_data.pop(key, None)
    drop_unfitting_family_answers(draft)


def route_for_beginning(beginning: Beginnings | None) -> OriginTemplate | None:
    """The beginning's family route (#4395): its one active ``OriginTemplate``, or None.

    The Upbringing pick retired with #4395; the route row stays as the beginning's
    family-path record (which paths, the parentage, the path-scoped prompts) and is
    assigned with the beginning. With several active rows the first by sort order
    stands; with none the Lineage step reports the gap.
    """
    if beginning is None:
        return None
    return (
        OriginTemplate.objects.filter(beginning=beginning, is_active=True)
        .order_by("sort_order", "name", "id")
        .first()
    )


def assign_route(draft: CharacterDraft) -> None:
    """Point the draft at its beginning's route, clearing what hung on the old one (#4395).

    Called when the beginning changes and when a draft with no route is saved
    (``CharacterDraftSerializer.update``). Does not save; the caller persists. The same pk
    is a no-op.
    """
    route = route_for_beginning(draft.selected_beginnings)
    route_id = route.pk if route is not None else None
    if draft.selected_origin_template_id == route_id:
        return
    draft.selected_origin_template = route
    clear_family_selection(draft)


def select_origin_template(draft: CharacterDraft, template: OriginTemplate) -> None:
    """Choose the draft's Upbringing; a change resets everything downstream of it (#3617)."""
    wrong_beginning = (
        draft.selected_beginnings_id is None
        or template.beginning_id != draft.selected_beginnings_id
    )
    if wrong_beginning:
        msg = "Your upbringing does not belong to your beginning"
        raise serializers.ValidationError(msg)
    if not template.is_active:
        msg = "That upbringing is not available to you"
        raise serializers.ValidationError(msg)
    if draft.selected_origin_template_id == template.pk:
        return
    draft.selected_origin_template = template
    clear_family_selection(draft)
    draft.save()


def set_family_path(draft: CharacterDraft, path: str) -> None:
    """Pick the family path when the Upbringing allows more than one (#3617).

    Switching to a different path invalidates anything anchored to the old
    one: a claimed/named family and any kin-slot/pool claim, none of which
    are valid on the new path. Prompts (``origin_slots``/``origin_choices``)
    survive the switch: a slot whose ``applies_to`` is ANY still applies,
    and ``_finalize_origin_slots``/``calculate_upbringing_cost`` filter the
    rest by the resolved path's visible slots. ``drop_unfitting_family_answers``
    drops the rest. A PATCH to the already-active path is a no-op.
    """
    template = draft.selected_origin_template
    if template is None or path not in template.allowed_family_paths():
        msg = "Choose how your family fits your upbringing"
        raise serializers.ValidationError(msg)
    if draft.family_path == path:
        return
    draft.family_path = path
    draft.family = None
    draft.claimed_kin_slot = None
    draft.claimed_kin_pool = None
    draft.selected_vacancy = None
    draft.served_house = None
    let_go_of_unfiled_land(draft)
    changed = drop_unfitting_family_answers(draft)
    draft.save(
        update_fields={
            "family_path",
            "family",
            "claimed_kin_slot",
            "claimed_kin_pool",
            "selected_vacancy",
            "claimed_title",
            "served_house",
            "draft_data",
            *changed,
        }
    )


def family_name_is_taken(name: str) -> bool:
    """Case-insensitive collision with any family or organisation name (#3617)."""
    from world.societies.houses.creator import family_name_is_taken as _taken  # noqa: PLC0415

    return _taken(name)
