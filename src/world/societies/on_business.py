"""Whether a character is on an organization's business (#2731, ADR-2731).

One question, asked by two callers: the free boost of an ORGANIZATION thread
(``world.magic.services.resonance._anchor_ambiently_active``) and the Court covenant's "on the
master's business" engagement (``world.covenants.handlers.can_engage_membership``). Both call
:func:`is_on_organization_business`, so the two cannot drift apart. The owner's words
(2026-12-10): "whenever you're in a place tied to an organization, fighting an organization's
enemies, or doing a mission/story on behalf of an organization", and the people count "the same
as the Court - anyone your organization has an opinion of, friend or foe".

She is on the organization's business when ANY of three things holds:

1. **Place**: she stands in a room the organization owns, or rents as tenant or trustee. An owned
   or rented area carries down to the rooms inside it. A guest key does not count, and neither
   does a tenancy whose end time has passed.
2. **People**: a person the organization has an opinion of is in her scene (her room while it has
   an active scene) or in her fight (an opponent or an ally). The organization has an opinion
   when its reputation of the person sits outside the Unknown band, or when the organization's
   head holds a nonzero personal regard of them. A Court's head is its leader; no other
   organization names one head, so for those only the reputation counts. A person counts by the
   face they show now: a temporary mask has no reputation and counts as nobody.
3. **Commission**: she takes part in an active mission the organization's NPC offered, or in an
   active story that names the organization as a subject (an active ``StoryProtectedSubject``
   row whose ``subject_organization`` is it, story-level or beat-level). A story may name any
   number of organizations and every one counts; the owner's ruling (2026-12-11) was "Any
   named org counts". A mission with no offering NPC (a room trigger, an item or a staff seed)
   never counts. A beat's stakes are not read: a stake is a wager a player may opt into, not a
   statement of whom the story touches, and reading them would walk every beat of the story.

Every read comes from a cached list (``Organization.cached_ownership_rows`` and
``cached_tenancy_rows``, ``Persona.cached_organization_reputations`` and
``cached_active_regards_held``, ``CharacterSheet.cached_mission_participations``,
``cached_story_participations``, ``cached_combat_participations``,
``Story.cached_active_protected_subjects``) or from the identity-mapped
objects around her, so a repeat read costs no query. Each list is cleared by the writers of its
rows (``PopsParentRowsMixin``, ADR-0298).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.utils import timezone

from world.societies.types import ReputationTier

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona
    from world.societies.models import Organization


def is_on_organization_business(
    character_sheet: CharacterSheet, organization: Organization
) -> bool:
    """Whether ``character_sheet`` is on ``organization``'s business right now.

    True when she is in a room it holds, with a person it has an opinion of, or on a mission it
    gave or a story that names it. Only the named organization counts, never the organizations
    below it. See the module docstring for each rule.
    """
    return (
        _in_held_room(character_sheet, organization)
        or _on_commission(character_sheet, organization)
        or _with_regarded_person(character_sheet, organization)
    )


def _area_chain_ids(area) -> set[int]:
    """The ids of ``area`` and every ancestor, walked up the cached ``parent`` links."""
    ids: set[int] = set()
    node = area
    while node is not None and node.pk not in ids:
        ids.add(node.pk)
        node = node.parent
    return ids


def _in_held_room(character_sheet: CharacterSheet, organization: Organization) -> bool:
    """Whether she stands in a room the organization owns or rents (rule 1)."""
    location = character_sheet.character.location
    if location is None:
        return False
    try:
        profile = location.room_profile
    except ObjectDoesNotExist:
        return False
    area_ids = _area_chain_ids(profile.area)
    now = timezone.now()

    def covers(row) -> bool:
        return row.room_profile_id == profile.pk or row.area_id in area_ids

    if any(covers(row) for row in organization.cached_ownership_rows):
        return True
    return any(
        covers(row) and (row.ends_at is None or row.ends_at > now)
        for row in organization.cached_tenancy_rows
    )


def _on_commission(character_sheet: CharacterSheet, organization: Organization) -> bool:
    """Whether she is on an active mission it gave or an active story that names it (rule 3)."""
    from world.missions.constants import MissionStatus  # noqa: PLC0415
    from world.stories.types import StoryStatus  # noqa: PLC0415

    for participation in character_sheet.cached_mission_participations:
        mission = participation.instance
        offer = mission.source_offer
        if (
            mission.status == MissionStatus.ACTIVE
            and offer is not None
            and offer.role.faction_affiliation_id == organization.pk
        ):
            return True
    return any(
        participation.story.status == StoryStatus.ACTIVE
        and any(
            subject.subject_organization_id == organization.pk
            for subject in participation.story.cached_active_protected_subjects
        )
        for participation in character_sheet.cached_story_participations
    )


def _with_regarded_person(character_sheet: CharacterSheet, organization: Organization) -> bool:
    """Whether a person the organization has an opinion of is in her scene or fight (rule 2)."""
    head = _head_persona(organization)
    return any(
        _organization_has_opinion_of(organization, head, person)
        for person in _people_she_is_dealing_with(character_sheet)
    )


def _head_persona(organization: Organization) -> Persona | None:
    """The persona whose personal regard stands for the organization's: a Court's leader.

    No other organization names a single head today, so for those this is None and only the
    reputation counts.
    """
    try:
        covenant = organization.covenant
    except ObjectDoesNotExist:
        return None
    if covenant.leader_id is None:
        return None
    return covenant.leader.primary_persona


def _organization_has_opinion_of(
    organization: Organization, head: Persona | None, person: Persona
) -> bool:
    """Whether the organization's reputation or its head's regard of ``person`` is not nil."""
    for row in person.cached_organization_reputations:
        if row.organization_id == organization.pk:
            if ReputationTier.from_value(row.value) is not ReputationTier.UNKNOWN:
                return True
            break
    if head is None:
        return False
    return any(
        row.target_persona_id == person.pk and row.value != 0
        for row in head.cached_active_regards_held
    )


def _people_she_is_dealing_with(character_sheet: CharacterSheet) -> list[Persona]:
    """The faces now shown by everyone in her scene and in her fight, herself left out."""
    from world.combat.constants import OpponentStatus, ParticipantStatus  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    people: list[Persona] = []
    location = character_sheet.character.location
    if location is not None and get_active_scene(location) is not None:
        for obj in location.contents:
            sheet = obj.character_sheet
            if sheet is not None and sheet != character_sheet:
                people.append(active_persona_for_sheet(sheet))

    fight = max(
        (row for row in character_sheet.cached_combat_participations if _is_running(row)),
        key=lambda row: row.pk,
        default=None,
    )
    if fight is not None:
        encounter = fight.encounter
        people.extend(
            active_persona_for_sheet(row.character_sheet)
            for row in encounter.participants_cached
            if row.status == ParticipantStatus.ACTIVE
            and row.character_sheet_id != character_sheet.pk
        )
        people.extend(
            row.persona
            for row in encounter.opponents_cached
            if row.status == OpponentStatus.ACTIVE and row.persona is not None
        )
    return people


def _is_running(participation) -> bool:
    """Whether the fight a participation row belongs to has not finished."""
    return participation.encounter.completed_at is None
