"""External-act beats: mission options satisfied by real non-mission acts (#1035).

Direct service calls (ADR-0009, ADR-0112) — weave_thread / create_covenant /
induct_member_via_session / use_technique call ``notify_external_act`` after their own
success. ``notify_external_act`` is the single entry point host services call: it runs
a cheap ``has_waiting_external_act`` EXISTS guard BEFORE opening any savepoint, and only
pays the full ``satisfy_external_act`` cost (savepoint + MissionParticipant walk) when a
waiting mission actually exists. This keeps the combat cast path (``use_technique``) at
exactly one indexed query per declaration when the caster has no tutorial mission
waiting — see CI query-scaling guards in ``world.battles.tests.test_query_scaling``.
Failure isolation lives in ``notify_external_act`` itself (log-and-continue); this
module may assume it runs post-commit of the host act.

Leak rule (approved spec): resolution feedback goes ONLY to the acting participant —
mirrors ``play.py::resolve_beat_option``'s actor-only STORY message. No room emit. When the
act ends the mission, its closing text goes to everybody on it (``tell_party_the_ending``).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
import logging

from django.db import transaction

from world.character_sheets.models import CharacterSheet
from world.missions.constants import (
    DURABLE_EXTERNAL_ACTS,
    ExternalAct,
    MissionStatus,
    OptionKind,
)
from world.missions.models import (
    MissionDeedRecord,
    MissionInstance,
    MissionNode,
    MissionOption,
    MissionParticipant,
)
from world.missions.services.beat import activate_stakes_for_party
from world.missions.services.play import _story_text_for
from world.missions.services.resolution import (
    lock_run,
    resolve_option,
    tell_party_the_ending,
)
from world.missions.types import PresentedOption
from world.narrative.constants import NarrativeCategory
from world.narrative.services import send_narrative_message

logger = logging.getLogger(__name__)


@contextmanager
def _failures_logged(message: str, *args: object) -> Iterator[None]:
    """Log what fails inside and go on: the act or the connection it follows stands (ADR-0112)."""
    try:
        yield
    except Exception:  # log-and-continue by design (ADR-0112)
        logger.exception(message, *args)


def _sheet_satisfies_durable_act(
    character_sheet: CharacterSheet, act: str, *, since: datetime | None = None
) -> bool:
    """Whether the character has done *act*, and did it at or after *since* when that is given."""
    if act == ExternalAct.THREAD_WOVEN:
        done = character_sheet.threads.filter(retired_at__isnull=True)
        when = "created_at__gte"
    elif act == ExternalAct.COVENANT_SWORN:
        done = character_sheet.covenant_role_assignments.filter(left_at__isnull=True)
        when = "joined_at__gte"
    elif act == ExternalAct.ANIMA_RITUAL_LEARNED:
        from world.magic.services.anima import character_scene_action_rituals  # noqa: PLC0415

        done = character_scene_action_rituals(character_sheet.pk)
        when = "known_by_records__learned_at__gte"
    else:
        return False
    return (done if since is None else done.filter(**{when: since})).exists()


def _send_actor_story(
    character_sheet: CharacterSheet,
    instance: MissionInstance,
    option: MissionOption,
    deed: MissionDeedRecord,
) -> None:
    """Actor-only STORY narrative for an external-act resolution.

    Mirrors ``play.py::resolve_beat_option`` exactly (same ``_story_text_for``
    derivation, same ``send_narrative_message`` shape) but sends to
    ``character_sheet`` alone — no room emit (leak rule): the real act that
    satisfied this option already happened elsewhere; only the acting
    participant should learn the mission-side consequence.
    """
    presented = PresentedOption(
        option=option,
        kind=option.option_kind,
        check_type=None,
        base_risk=0,
        ic_framing=option.authored_ic_framing,
        owner=character_sheet.character,
    )
    story_text = _story_text_for(presented, deed, instance.template.name)
    send_narrative_message(
        recipients=[character_sheet],
        body=story_text,
        category=NarrativeCategory.STORY,
        ooc_note=f"Mission beat resolved via external act (instance #{instance.pk}).",
        # The act happened on another screen: the web client re-reads its missions (#5746).
        frame_tags={"missions_changed": True},
    )


def satisfy_external_act(character_sheet: CharacterSheet, act: str) -> list[MissionDeedRecord]:
    """Resolve every ACTIVE mission of *character_sheet* waiting on *act*.

    Finds each ACTIVE :class:`MissionInstance` where ``character_sheet.character``
    is a participant whose current node has a live ``EXTERNAL_ACT`` option for
    *act*, resolves it on that participant's behalf via ``resolve_option``, and
    sends the actor-only STORY narrative. An instance whose current node has no
    matching option (wrong act, or no EXTERNAL_ACT option at all) is untouched, and
    so is a paused one (``resume_external_acts`` takes its lasting acts up later).
    Returns the collected deeds (empty list when nothing matched).
    """
    deeds: list[MissionDeedRecord] = []
    participants = MissionParticipant.objects.filter(
        character=character_sheet,
        instance__status=MissionStatus.ACTIVE,
    ).select_related("instance", "instance__current_node", "instance__template")
    for participant in participants:
        instance = participant.instance
        node = instance.current_node
        if node is None:
            continue
        option = node.options.filter(
            option_kind=OptionKind.EXTERNAL_ACT,
            required_act=act,
        ).first()
        if option is None:
            continue
        with transaction.atomic():
            # Two acts at the same moment: the second finds that the run has moved on (#5780).
            # A paused run takes no step, as it takes no pick (``play.resolve_beat_option``).
            if lock_run(instance) != (MissionStatus.ACTIVE, node.pk, False):
                continue
            activate_stakes_for_party(instance)
            deed = resolve_option(instance, node, option, participant)
        deeds.append(deed)
        _send_actor_story(character_sheet, instance, option, deed)
        tell_party_the_ending(instance)
    return deeds


def _take_lasting_act(instance: MissionInstance, node: MissionNode) -> None:
    """Resolve *node*'s lasting act for whoever of the party did it since the run began.

    The contract holder comes first. It is an act of the run, so it locks the stakes in,
    as the same act does while the run is not paused (``satisfy_external_act``).
    """
    option = node.options.filter(
        option_kind=OptionKind.EXTERNAL_ACT, required_act__in=DURABLE_EXTERNAL_ACTS
    ).first()
    if option is None:
        return
    party = instance.participants.select_related("character")
    for member in party.order_by("-is_contract_holder", "pk"):
        if _sheet_satisfies_durable_act(
            member.character, option.required_act, since=instance.started_at
        ):
            activate_stakes_for_party(instance)
            deed = resolve_option(instance, node, option, member)
            _send_actor_story(member.character, instance, option, deed)
            return


def resume_external_acts(instance: MissionInstance) -> None:
    """Take the step of a resumed run whose lasting act was done while it was paused.

    A thread, a covenant oath or an anima ritual is not something to do a second time,
    so the run takes the step for the member who did the act since the run began. What
    somebody had done before that does not count: the run looked at the contract holder's
    sheet when it reached the step (``fast_forward_external_acts``). A cast is not kept:
    she casts again. Failures are logged and go no further, because this runs while a
    player connects.
    """
    with (
        _failures_logged("external-act resume failed for instance=%s", instance.pk),
        transaction.atomic(),
    ):
        status, node_id, is_paused = lock_run(instance)
        node = instance.current_node
        if is_paused or node is None or (status, node_id) != (MissionStatus.ACTIVE, node.pk):
            return
        _take_lasting_act(instance, node)
        tell_party_the_ending(instance)


def has_waiting_external_act(character_sheet: CharacterSheet, act: str) -> bool:
    """One indexed EXISTS: does any ACTIVE instance of this character wait on *act*?

    Cheap pre-check run BEFORE any savepoint is opened (ADR-0112) — the combat cast
    path (``use_technique``) pays this single query on every declaration regardless
    of whether the caster has a tutorial mission at all; ``notify_external_act`` only
    pays the full ``satisfy_external_act`` cost when this returns True.
    """
    return MissionParticipant.objects.filter(
        character=character_sheet,
        instance__status=MissionStatus.ACTIVE,
        instance__current_node__options__option_kind=OptionKind.EXTERNAL_ACT,
        instance__current_node__options__required_act=act,
    ).exists()


def notify_external_act(character_sheet: CharacterSheet, act: str) -> None:
    """Cheap-guarded, failure-isolated entry point for host services (ADR-0112).

    The single seam ``weave_thread``/``create_covenant``/``induct_member_via_session``/
    ``use_technique``/``define_anima_ritual`` call after their own success. Checks
    ``has_waiting_external_act`` first (one indexed EXISTS, no savepoint) and returns
    immediately when nothing is waiting — the common case on every combat declaration. Only
    when a waiting mission exists does it open the savepoint and call
    ``satisfy_external_act``, isolated so a DB error inside it can never poison the caller's
    own enclosing atomic block.
    """
    with _failures_logged("external-act satisfaction failed for act=%s", act):
        if not has_waiting_external_act(character_sheet, act):
            return
        with transaction.atomic():
            satisfy_external_act(character_sheet, act)


def fast_forward_external_acts(instance: MissionInstance, node: MissionNode) -> None:
    """Auto-resolve *node*'s durable ``EXTERNAL_ACT`` option, if any (#1035).

    Called at the end of ``enter_node``. When the contract-holder's sheet
    already durably satisfies a durable-act option on *node*
    (``DURABLE_EXTERNAL_ACTS`` — TECHNIQUE_CAST is transient and NEVER fast-forwards;
    a fresh cast is the point), resolves it immediately via ``resolve_option``
    on the contract holder's behalf and sends the actor-only acknowledging
    STORY text via ``_send_actor_story`` (approved spec: e.g. "the mentor
    nods — you are already sworn") — no room emit; a fast-forward is a
    silent-to-everyone-else graph shortcut, not a player action, but the
    holder still learns the mission-side consequence.

    Recursion: resolving the option can advance the run into a new node whose
    own durable act is ALSO already satisfied (e.g. two durable-gated nodes
    authored back to back). This function then runs again on that new node, so the
    fast-forward naturally walks the whole
    already-satisfied prefix of the chain (sending one acknowledging message
    per fast-forwarded node). Termination is guaranteed because authored
    chains are finite (graph authoring, not player input, bounds the depth)
    — no defensive counter added; it would be untestable dead code.
    """
    holder = instance.participants.filter(is_contract_holder=True).first()
    if holder is None:
        return
    sheet = holder.character
    option = node.options.filter(
        option_kind=OptionKind.EXTERNAL_ACT,
        required_act__in=DURABLE_EXTERNAL_ACTS,
    ).first()
    if option is None or not _sheet_satisfies_durable_act(sheet, option.required_act):
        return
    deed = resolve_option(instance, node, option, holder)
    _send_actor_story(sheet, instance, option, deed)
    if instance.current_node is not None:
        fast_forward_external_acts(instance, instance.current_node)
