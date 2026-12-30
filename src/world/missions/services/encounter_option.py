"""ENCOUNTER options: a scenario node resolved by a combat encounter (#3565).

Objective-first (spec decision 10): the fight grades its option's route through
EncounterOutcomeMapping, never the story beat. The pick creates the pending
deed and the encounter, pauses the run, and the ENCOUNTER_COMPLETED handler
finishes the deed and routes it exactly like a rolled CHECK. FLED and
ABANDONED are tiers like any other here: their mapping rows are required
content (admin sentinel) and the GM authors their routes.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.db import transaction

from world.missions.constants import MissionStatus
from world.missions.models import MissionDeedRecord, MissionParticipant
from world.missions.services.resolution import (
    _route_graded_outcome,
    gm_sheets_of,
    mission_level,
    spawn_mission_instance_room,
    tell_party_the_ending,
)
from world.missions.types import PresentedOption
from world.narrative.constants import NarrativeCategory
from world.narrative.services import emit_ambient_room_stir, send_narrative_message
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.combat.models import CombatEncounter
    from world.missions.models import MissionInstance, MissionNode, MissionOption
    from world.scenes.models import Scene
    from world.traits.models import CheckOutcome

logger = logging.getLogger(__name__)

_ERR_NO_SCENE = "There is no active scene for this fight."


def _scene_for_run(instance: MissionInstance, actor: MissionParticipant) -> Scene:
    """The scene running the run's beat, else the active scene where the actor stands.

    Raises ``BeatActionError``, which the player reads, when there is none.
    """
    from world.missions.services.play import BeatActionError  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.scenes.models import Scene  # noqa: PLC0415

    if instance.source_beat_id is not None:
        scene = (
            Scene.objects.filter(running_beat_id=instance.source_beat_id, is_active=True)
            .order_by("-pk")
            .first()
        )
        if scene is not None:
            return scene
    scene = get_active_scene(actor.character.character.location)
    if scene is None:
        raise BeatActionError(_ERR_NO_SCENE)
    return scene


@transaction.atomic
def start_encounter_for_option(
    instance: MissionInstance,
    node: MissionNode,
    option: MissionOption,
    actor: MissionParticipant,
) -> MissionDeedRecord:
    """Pick an ENCOUNTER option: mint the pending deed + fight, pause the run.

    The deed is created with ``outcome=None`` (pending - the fight hasn't
    resolved yet) and linked to the new ``CombatEncounter`` via
    ``scenario_deed``, the one pointer the ENCOUNTER_COMPLETED handler needs
    to find its way back to this option pick. The run pauses
    (``is_paused=True``) for the duration of the fight -
    ``resolve_beat_option`` refuses further picks until it unpauses.

    A fight that nobody has to run (``fight_goes_on_by_itself``) opens round one
    here, unless it opens as a standoff; otherwise the GM opens it (#5753).

    The scene is found before the option's own room opens (#5780): no scene runs in there yet.
    The fight is held in that room, and everybody who is put into the fight is brought into it.
    """
    from world.combat.encounter_prep import spawn_opponent_lines  # noqa: PLC0415
    from world.combat.models import CombatEncounter  # noqa: PLC0415
    from world.combat.services import (  # noqa: PLC0415
        add_participant,
        finalize_new_encounter,
        update_encounter_settings,
    )
    from world.combat.services.encounter.going_on import (  # noqa: PLC0415
        fight_goes_on_by_itself,
    )
    from world.standoffs.services.state import (  # noqa: PLC0415
        begin_round_or_break_standoff,
        is_in_standoff,
        open_standoff,
    )

    scene = _scene_for_run(instance, actor)
    # The actor first: the room is theirs, and it leads back to where they stand.
    party = sorted(
        instance.participants.select_related("character"), key=lambda member: member.pk != actor.pk
    )
    room = None
    if option.spawns_instance:
        for member in party:
            spawn_mission_instance_room(instance, option, member.character.character)
        room = instance.spawned_room.objectdb
    deed = MissionDeedRecord.objects.create(
        instance=instance,
        actor=actor.character,
        node=node,
        option=option,
        outcome=None,
    )
    encounter = CombatEncounter.objects.create(scene=scene, room=room, scenario_deed=deed)
    finalize_new_encounter(encounter)
    update_encounter_settings(encounter, risk_level=option.encounter_risk_level)

    # The stat block freezes during spawn.  Add the scenario's already-selected
    # party before spawning so scaling uses the intended covenant party rather
    # than an empty encounter (or whichever player happens to join first).
    for member in party:
        add_participant(encounter, member.character)

    spawn_opponent_lines(
        encounter,
        option.opponent_lines.select_related("creature_template").order_by("order"),
        # A line with no level of its own takes the mission's level (#5405).
        default_level=mission_level(instance.template),
    )
    if option.opens_as_standoff:
        open_standoff(encounter)
    instance.is_paused = True
    instance.save(update_fields=["is_paused"])
    # Creatures whose cause fires as the standoff opens have already begun round one, and a
    # round opens only against somebody (an authored line that fails to spawn is skipped).
    if (
        encounter.opponents.exists()
        and encounter.status == RoundStatus.BETWEEN_ROUNDS
        and fight_goes_on_by_itself(encounter)
        and not is_in_standoff(encounter)
    ):
        begin_round_or_break_standoff(encounter, initiated_by_pc_side=None)
    return deed


def _narrate_encounter_resolution(
    instance: MissionInstance, deed: MissionDeedRecord, character: ObjectDB
) -> None:
    """STORY prose to every participant and the GM + a source-ambiguous ambient stir.

    Mirrors ``multiplayer._tell_party_the_story``: reuses
    ``play._story_text_for`` for the fired route's outcome_text (a fired
    candidate's override first, else the route's own) so the fight's
    completion narrates exactly like a rolled CHECK's resolution.
    """
    from world.missions.services.play import _story_text_for  # noqa: PLC0415

    presented = PresentedOption(
        option=deed.option,
        kind=deed.option.option_kind,
        check_type=None,
        base_risk=0,
        ic_framing=deed.option.authored_ic_framing,
        owner=character,
    )
    story_text = _story_text_for(presented, deed, instance.template.name)
    party = [member.character for member in instance.participants.select_related("character")]
    send_narrative_message(
        recipients=party + gm_sheets_of(instance),
        body=story_text,
        category=NarrativeCategory.STORY,
        ooc_note=f"Mission encounter resolved (instance #{instance.pk}).",
        frame_tags={"missions_changed": True},
    )
    anchor_room = instance.anchor_room
    if anchor_room is not None:
        emit_ambient_room_stir(anchor_room.objectdb)


def complete_encounter_for_option(encounter: CombatEncounter) -> MissionDeedRecord | None:
    """Grade the pending deed a completed ENCOUNTER fight resolves; unpause the run.

    Called from ``world.combat.beat_wiring.encounter_completed_beat_handler``
    when the completed encounter carries a ``scenario_deed`` - a scenario
    ENCOUNTER pick, never a story beat. Classifies the encounter's
    (outcome, risk_level) via ``classify_battle_outcome`` into a
    ``CheckOutcome`` tier and routes it through ``_route_graded_outcome``
    exactly like a rolled CHECK - FLED and ABANDONED are tiers like any
    other here, authored the same as VICTORY/DEFEAT.

    Returns ``None`` (and leaves the run paused) when the deed is already
    graded, the run isn't ACTIVE, or no ``EncounterOutcomeMapping`` row is
    authored for this (outcome, risk_level) pair - required content, never
    guarded around; the missing pair is logged (surfaced on the admin
    sentinel, #3444) and a GM must author the missing row before the run
    can continue.
    """
    from world.combat.beat_wiring import classify_battle_outcome  # noqa: PLC0415
    from world.combat.models import EncounterOutcomeMapping  # noqa: PLC0415

    deed = encounter.scenario_deed
    if deed is None or deed.outcome_id is not None:
        return None
    instance = deed.instance
    if instance.status != MissionStatus.ACTIVE:
        return None
    try:
        tier = classify_battle_outcome(encounter)
    except EncounterOutcomeMapping.DoesNotExist:
        logger.exception(
            "No EncounterOutcomeMapping for outcome=%s risk=%s; scenario run %s stays "
            "paused at node %s (required content, see the admin sentinel).",
            encounter.outcome,
            encounter.risk_level,
            instance.pk,
            deed.node_id,
        )
        return None
    return _grade_pending_deed(deed, tier)


def _grade_pending_deed(deed: MissionDeedRecord, tier: CheckOutcome) -> MissionDeedRecord:
    """Unpause the run, route ``deed`` through ``tier``, narrate it and any ending."""
    instance = deed.instance
    instance.is_paused = False
    instance.save(update_fields=["is_paused"])
    actor = MissionParticipant.objects.get(instance=instance, character=deed.actor)
    character = actor.character.character
    deed = _route_graded_outcome(
        instance,
        deed.node,
        deed.option,
        character,
        tier,
        chosen_approach=None,
        advance=True,
        deed=deed,
    )
    _narrate_encounter_resolution(instance, deed, character)
    tell_party_the_ending(instance)
    return deed


def complete_standoff_for_option(encounter: CombatEncounter) -> MissionDeedRecord | None:
    """Grade the pending deed of a standoff the party settled with terms.

    The tier is the lowest ``success_level`` among the groups' ``settled_outcome``
    (the weakest terms the party had to accept). Same guards as
    ``complete_encounter_for_option``. Run BEFORE the encounter is completed: it sets the
    deed's outcome, so the ENCOUNTER_COMPLETED handler's ``complete_encounter_for_option``
    then returns ``None`` and the mission routes exactly once. Returns ``None`` without
    touching the deed when no group carries a settled outcome (every group emptied), so
    the ordinary VICTORY mapping grades it at completion instead.
    """
    deed = encounter.scenario_deed
    if deed is None or deed.outcome_id is not None:
        return None
    if deed.instance.status != MissionStatus.ACTIVE:
        return None
    from world.standoffs.services.routing import settled_tier  # noqa: PLC0415

    tier = settled_tier(encounter)
    if tier is None:
        return None
    return _grade_pending_deed(deed, tier)
