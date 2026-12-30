"""Mission-run lifecycle services — share + staff-assign.

The NPC-mediated accept flow now lives on the unified offer framework:
``world.missions.services.offer_handler.issue_mission`` is the MISSION
effect handler dispatched by ``world.npc_services.services.resolve_offer``
once the player selects a MISSION-kind ``NPCServiceOffer``. Per #686.

This module retains ``staff_assign_mission`` (staff-power drop without a
giver context — used by the Phase-D staff-assign action) and
``share_mission`` (the non-contract-holder participant add). It also carries
``start_scenario_for_scene`` (#3565) -- the beat-run scenario starter that
brings a whole scene's party onto a beat's mission graph at once, the seam
``RunBeatAction`` (``actions/definitions/gm_story.py``) calls for a TASK or
SITUATION beat that has one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from evennia_extensions.models import RoomProfile
from world.missions.constants import MissionStatus
from world.missions.models import (
    MissionInstance,
    MissionNode,
    MissionParticipant,
)
from world.missions.services.resolution import enter_node, lock_run, tell_party_the_ending
from world.narrative.constants import NarrativeCategory
from world.narrative.services import send_narrative_message

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.missions.models import MissionInvite, MissionTemplate
    from world.projects.models import Project
    from world.scenes.models import Persona, Scene
    from world.stories.models import Beat


def _entry_node(template: MissionTemplate) -> MissionNode:
    """Return the template's unique entry node.

    The single-entry-node invariant is enforced by ``MissionNode.clean()``,
    so this is a safe ``.get()``. Missing entry node is an authoring error
    and surfaces here as ``MissionNode.DoesNotExist`` — loud, not silent.
    """
    return MissionNode.objects.get(template=template, is_entry=True)


def begin_run(instance: MissionInstance) -> None:
    """Put a new run on its mission's first node: how every way of starting one begins.

    A player who has already done what the first steps ask for goes past them, and can reach
    the end that way. Everybody on the run is then sent the closing text (#5686).
    """
    enter_node(instance, _entry_node(instance.template))
    tell_party_the_ending(instance)


def template_has_project_lines(template: MissionTemplate) -> bool:
    """True if any route-parented reward template on this template uses sink=PROJECT (#2045).

    Candidate-parented PROJECT lines are rejected by clean(), so only route-parented
    lines can exist. Used by the issue-time refusal gate: a template carrying PROJECT
    reward lines must not issue an instance with no bound project.
    """
    from world.missions.constants import DeedRewardSink  # noqa: PLC0415
    from world.missions.models import MissionOptionRouteReward  # noqa: PLC0415

    return MissionOptionRouteReward.objects.filter(
        sink=DeedRewardSink.PROJECT,
        route__isnull=False,
        route__option__node__template=template,
    ).exists()


def anchor_room_for(character: ObjectDB) -> RoomProfile | None:
    """The grant-time anchor: the RoomProfile of the character's location (#885).

    Uniform across all three grant paths — the trigger grant happens while
    standing in the trigger room, the NPC offer in the NPC's room, the
    staff assign wherever the character is. ``None`` (no location, or a
    location with no profile — non-room containers) means a placeless
    grant: ANCHOR-mode options simply never fire for that run.
    """
    location = character.location
    if location is None:
        return None
    try:
        return location.room_profile
    except RoomProfile.DoesNotExist:
        return None


@transaction.atomic
def staff_assign_mission(
    template: MissionTemplate,
    character: ObjectDB,
    *,
    project: Project | None = None,
    persona: Persona | None = None,
) -> MissionInstance:
    """Staff-power: drop a mission on a character without a giver context.

    Bypasses all availability filters (predicate / cooldown / level band /
    access tier). Used by the staff-assign action so operators can hand-
    place missions for testing, narrative reasons, or recovery scenarios.

    ``project`` optionally binds the run to a live Project (#2045) — mirrors
    how MissionOfferDetails.target_project binds offer-issued runs. The GM
    assignment path (#2048's ``gm_assign_mission``) will take the same kwarg;
    coordinated in whichever PR lands second.

    ``persona`` is the character's presenting persona at grant time (the same
    mask ``template_visible_to`` already resolved for the visibility gate) —
    stamped onto ``accepted_as_persona`` so ``has_completed_mission`` can find
    this run later (#870/#1035). ``None`` (the default) preserves every
    existing caller's behavior unchanged.

    Wrapped in ``@transaction.atomic`` so a failure in ``enter_node`` rolls
    back the half-created MissionInstance + MissionParticipant.
    """
    if project is None and template_has_project_lines(template):
        msg = (
            f"Template '{template.name}' has PROJECT reward lines but no project "
            "is bound — refusing to issue an unbound instance (#2045)."
        )
        raise ValueError(msg)
    instance = MissionInstance.objects.create(
        template=template,
        anchor_room=anchor_room_for(character),
        target_project=project,
        accepted_as_persona=persona,
    )
    MissionParticipant.objects.create(
        instance=instance,
        character=character.sheet_data,
        is_contract_holder=True,
    )
    begin_run(instance)
    return instance


@transaction.atomic
def gm_assign_mission(
    template: MissionTemplate,
    character: ObjectDB,
    *,
    beat: Beat | None = None,
    project: Project | None = None,
) -> MissionInstance:
    """GM-tier: drop a mission on a character, optionally bound to a story beat (#2048).

    Unlike ``staff_assign_mission`` (which bypasses all filters), this is the
    GM-facing assignment path: it creates a ``MissionInstance`` with
    ``source_beat`` set (so the beat completes when the run terminates),
    but does NOT activate stakes at assignment time — stakes arm on the
    player's first beat action (engagement-armed stakes). The player consents
    by pursuing; abandoning before engagement leaves no contract.

    Wrapped in ``@transaction.atomic`` so a failure in ``enter_node`` rolls
    back the half-created MissionInstance + MissionParticipant.
    """
    if project is None and beat is not None and template_has_project_lines(template):
        msg = (
            f"Template '{template.name}' has PROJECT reward lines but no project "
            "is bound — refusing to issue an unbound instance (#2045)."
        )
        raise ValueError(msg)
    instance = MissionInstance.objects.create(
        template=template,
        anchor_room=anchor_room_for(character),
        target_project=project,
        source_beat=beat,
    )
    MissionParticipant.objects.create(
        instance=instance,
        character=character.sheet_data,
        is_contract_holder=True,
    )
    begin_run(instance)
    return instance


_ERR_NO_SCENARIO = "This beat has no scenario to run."
_ERR_NO_PARTY = "Nobody in this scene can take part in the scenario."


def _tell_of_the_run(sheets: list[CharacterSheet], line: str) -> None:
    """Tell these players about a run that a GM put them on, once it is really there."""
    if sheets:
        transaction.on_commit(
            lambda: send_narrative_message(
                recipients=sheets,
                body=line,
                category=NarrativeCategory.STORY,
                frame_tags={"missions_changed": True},
            )
        )


@transaction.atomic
def start_scenario_for_scene(beat: Beat, scene: Scene) -> MissionInstance:
    """Start (or rejoin) the beat's scenario for everyone in the scene (#3565).

    The scene's active PLAYER participant personas are the party -- a scene
    GM's own PC (``SceneParticipation.is_gm=True``) is excluded even when
    present, so the GM administering the scene never accidentally becomes a
    ``MissionParticipant`` (and thus a group-vote voter) in the party's own
    run; this matches ``world.scenes.scenario_services``'s "Lead GM (not a
    participant)" contract on the scene-scenario read side. If an ACTIVE run
    already exists for this beat (started here earlier, or by
    gm_assign_mission), it is the run: newcomers are added as non-holder
    participants and it is returned. A second run is never created for one
    beat. The first participant is the contract holder, which only anchors
    cooldown and giver economy and means nothing for a story scenario.
    Stakes arm on the party's first action through activate_stakes_for_instance,
    as for any beat-bound run.
    """
    from world.stories.models import Beat  # noqa: PLC0415

    beat = Beat.objects.select_for_update().get(pk=beat.pk)
    template = beat.required_mission
    if template is None:
        raise ValueError(_ERR_NO_SCENARIO)
    # One participant row per sheet even if a persona list repeats one (dict keeps order).
    sheets = list(
        {
            persona.character_sheet_id: persona.character_sheet
            for persona in scene.persona_handler.active_participant_personas(
                exclude_gm_accounts=True
            )
        }.values()
    )
    if not sheets:
        raise ValueError(_ERR_NO_PARTY)
    # Each player told, once: a rejoin tells the newcomers only (#6134).
    line = f"The mission {template.name} has started. It is in Stories."
    existing = (
        MissionInstance.objects.filter(source_beat=beat, status=MissionStatus.ACTIVE)
        .order_by("pk")
        .first()
    )
    if existing is not None:
        on_run = set(existing.participants.values_list("character_id", flat=True))
        newcomers = [sheet for sheet in sheets if sheet.pk not in on_run]
        for sheet in newcomers:
            MissionParticipant.objects.create(
                instance=existing, character=sheet, is_contract_holder=False
            )
        _tell_of_the_run(newcomers, line)
        return existing
    anchor_room = anchor_room_for(sheets[0].character)
    instance = MissionInstance.objects.create(
        template=template, anchor_room=anchor_room, source_beat=beat
    )
    for index, sheet in enumerate(sheets):
        MissionParticipant.objects.create(
            instance=instance, character=sheet, is_contract_holder=index == 0
        )
    _tell_of_the_run(sheets, line)
    begin_run(instance)
    return instance


@transaction.atomic
def grant_rescue_mission(
    template: MissionTemplate,
    character: ObjectDB,
    rescue_target: CharacterSheet,
) -> MissionInstance:
    """Grant a rescue run targeting a captive (#931 Phase 4 rescue).

    Mirrors :func:`staff_assign_mission` but stamps ``rescue_target`` so the run
    knows whom it frees — its success route resolves the captive's captivity. The
    caller (a capture-site / captive-room trigger, or an explicit ally grant)
    supplies the authored rescue template.
    """
    instance = MissionInstance.objects.create(
        template=template,
        anchor_room=anchor_room_for(character),
        rescue_target=rescue_target,
    )
    MissionParticipant.objects.create(
        instance=instance,
        character=character.sheet_data,
        is_contract_holder=True,
    )
    begin_run(instance)
    return instance


@transaction.atomic
def grant_captive_mission(template: MissionTemplate, character: ObjectDB) -> MissionInstance:
    """Grant a captive their own loop on capture (#931 Phase 4 captive agency).

    Mirrors :func:`staff_assign_mission` — no ``rescue_target`` (the captive frees
    themselves, they don't rescue another). The grant happens after the captive is
    moved into the cell, so ``anchor_room_for`` anchors the run to the cell: the
    escape + get-word-out options are the captive's agency from inside it. The
    caller supplies the authored (override-then-default) captive template.
    """
    instance = MissionInstance.objects.create(
        template=template,
        anchor_room=anchor_room_for(character),
    )
    MissionParticipant.objects.create(
        instance=instance,
        character=character.sheet_data,
        is_contract_holder=True,
    )
    begin_run(instance)
    return instance


def share_mission(
    instance: MissionInstance,
    other_character: ObjectDB,
    *,
    invited_as: Persona | None = None,
) -> MissionParticipant:
    """Add ``other_character`` as a non-holder participant to ``instance``.

    Design §10: sharees are full participants but never bear the
    contractual consequence — no cooldown row, no giver linkage.
    ``invited_as`` is the face they were invited as, which they go by on the run (#5403).
    """
    return MissionParticipant.objects.create(
        instance=instance,
        character=other_character.sheet_data,
        is_contract_holder=False,
        persona=invited_as,
        face_name=invited_as.name if invited_as is not None else "",
    )


class InviteError(Exception):
    """A typed error from the mission invite services (#887).

    Carries a user-safe message (never an internal str()).
    """

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


_ERR_NOT_ACTIVE = "That mission is not active."
_ERR_NOT_HOLDER = "Only the contract holder may invite others."
_ERR_ALREADY_PARTICIPANT = "They are already part of that mission."
_ERR_ALREADY_INVITED = "You've already invited them."
_ERR_ALREADY_RESPONDED = "You have already responded to that invitation."
_ERR_RUN_NOT_ACTIVE = "That mission is no longer active."


def invite_to_mission(
    instance: MissionInstance,
    holder_persona: Persona,
    invitee_persona: Persona,
) -> MissionInvite:
    """Create a PENDING invite for ``invitee_persona`` to join ``instance``.

    Validates the inviter is the instance's contract holder and the run is
    ACTIVE; rejects a face already on the run or already invited to it. Consent is opt-in
    participation (ADR-0024 — not a behavior-altering effect), mirroring
    ``EventInvitation``'s RSVP rather than the ``SceneActionRequest`` flow.
    """
    from world.missions.constants import MissionStatus  # noqa: PLC0415
    from world.missions.models import MissionInvite, MissionParticipant  # noqa: PLC0415
    from world.missions.services.multiplayer import contract_holder  # noqa: PLC0415
    from world.missions.services.renown_emission import run_face  # noqa: PLC0415
    from world.scenes.action_services import NOT_RECEPTIVE_REFUSAL  # noqa: PLC0415
    from world.scenes.block_services import closed_request_faces  # noqa: PLC0415

    if instance.status != MissionStatus.ACTIVE:
        raise InviteError(_ERR_NOT_ACTIVE)
    holder = contract_holder(instance)
    # Any face of the holder's (#5403): the invite is sent as the face they show.
    if holder.character_id != holder_persona.character_sheet_id:
        raise InviteError(_ERR_NOT_HOLDER)
    # Said only of the face a participant goes by on this run: a refusal for any other face
    # of theirs would tie that face to somebody in the run (#5403).
    invitee = invitee_persona.character_sheet
    participant = MissionParticipant.objects.filter(
        instance=instance, character_id=invitee.character_id
    ).first()
    if participant is not None and run_face(instance, invitee, participant) == invitee_persona:
        raise InviteError(_ERR_ALREADY_PARTICIPANT)
    if MissionInvite.objects.filter(instance=instance, target_persona=invitee_persona).exists():
        raise InviteError(_ERR_ALREADY_INVITED)
    if closed_request_faces(
        sender_sheet=holder_persona.character_sheet, faces=[invitee_persona], flag=True
    ):
        raise InviteError(NOT_RECEPTIVE_REFUSAL.format(target=invitee_persona.name))
    invite = MissionInvite.objects.create(
        instance=instance,
        target_persona=invitee_persona,
        invited_by=holder_persona,
    )
    send_narrative_message(
        recipients=[invitee],
        body=(
            f"{holder_persona.name} invites you to a mission: {instance.template.name}. "
            f"Answer it in Stories or type mission accept {invite.pk}."
        ),
        category=NarrativeCategory.SYSTEM,
    )
    return invite


@transaction.atomic
def respond_to_mission_invite(
    invite: MissionInvite,
    decision: MissionInvite.Response,
) -> MissionParticipant | None:
    """Resolve a PENDING invite. On ACCEPT, calls ``share_mission``.

    Raises ``InviteError`` if the run is no longer active or the invite was
    already responded to, or on accepting a second invitation after joining on another
    face's, which then stays unanswered (#5403). Returns the new ``MissionParticipant``
    on accept; ``None`` on decline.
    """
    from django.utils import timezone  # noqa: PLC0415

    from world.missions.constants import MissionStatus  # noqa: PLC0415
    from world.missions.models import MissionInvite, MissionParticipant  # noqa: PLC0415

    # The same answer sent twice at once: the second waits here, and then finds the first.
    status, _node_id, _is_paused = lock_run(invite.instance)
    if invite.response != MissionInvite.Response.PENDING:
        raise InviteError(_ERR_ALREADY_RESPONDED)
    if status != MissionStatus.ACTIVE:
        raise InviteError(_ERR_RUN_NOT_ACTIVE)
    accepted = decision == MissionInvite.Response.ACCEPTED
    invitee_character = invite.target_persona.character_sheet.character
    if (
        accepted
        and MissionParticipant.objects.filter(
            instance=invite.instance, character_id=invitee_character.pk
        ).exists()
    ):
        raise InviteError(_ERR_ALREADY_RESPONDED)
    invite.response = decision
    invite.responded_at = timezone.now()
    invite.save(update_fields=["response", "responded_at"])
    if not accepted:
        return None
    return share_mission(invite.instance, invitee_character, invited_as=invite.target_persona)
