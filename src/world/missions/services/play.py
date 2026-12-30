"""Player-facing mission play orchestration (#885).

The thin layer between the player API (and, later, telnet commands) and
the Phase-3 resolution engine: build the current beat for a character,
resolve a chosen option, and deliver the narrative text both ways —
clear STORY prose to the actor, a source-ambiguous ambient stir to the
room (the actor/audience split; see ``narrative.emit_ambient_room_stir``).

This module wires two previously stored-but-unconsumed authored fields
(see the inventory in ``services/resolution.py``):

* ``MissionNode.flavor_text`` — surfaced as the beat card's framing.
* ``MissionOptionRoute.outcome_text`` — the actor's STORY prose when the
  author wrote one; a PLACEHOLDER template line otherwise.

Resolution is RE-VERIFIED here: the chosen option must still be live
(location conjunct ∧ visibility predicate) at resolve time — a stale beat
card can never resolve an option the character is no longer eligible for
or no longer standing in the right room for.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.db.models import Min
from django.utils import timezone

from actions.types import WeightedConsequence
from core.identity_map import CacheGuard
from world.checks.display import describe_check
from world.checks.outcome_tiers import nearest_tier_row
from world.checks.types import ModifierBreakdown
from world.missions.constants import (
    GROUP_VOTE_TIMEOUT_SECONDS,
    MissionStatus,
    OptionKind,
)
from world.missions.models import (
    MissionDeedRecord,
    MissionGroupBallot,
    MissionOptionRoute,
    MissionOptionRouteCandidate,
    MissionParticipant,
    MissionTrackProgress,
)
from world.missions.services._situation import mission_situation_ctx
from world.missions.services.beat import activate_stakes_for_party
from world.missions.services.invocation import beat_invocation, option_rolls_check
from world.missions.services.multiplayer import (
    GROUP_RESOLVED_TEXT,
    PHASE_PICK,
    PHASE_VOTE,
    group_answers,
    is_group_beat,
    picked_options,
    resolve_group_node,
)
from world.missions.services.renown_emission import run_face
from world.missions.services.resolution import (
    _current_room_profile,
    build_option_list,
    gm_sheets_of,
    lock_run,
    option_check_difficulty,
    option_is_locally_live,
    resolve_option,
    teardown_spawned_room,
)
from world.missions.types import (
    BeatOption,
    BeatView,
    GroupBeatResult,
    GroupBeatView,
    GroupMemberState,
    KindledFeed,
    OptionRollReport,
    PresentedOption,
    ResolvedBeat,
    SupportDeclarationView,
    TrackView,
)
from world.narrative.constants import NarrativeCategory
from world.narrative.services import emit_ambient_room_stir, send_narrative_message
from world.worship.types import InvocationChoice, InvocationRequest

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.display import CheckCard
    from world.missions.models import (
        MissionInstance,
        MissionNode,
        MissionOption,
        MissionParticipant,
        MissionRunTale,
    )
    from world.quirks.types import CheckContext
    from world.traits.models import CheckOutcome


class BeatActionError(ValueError):
    """A player beat action that cannot proceed; carries a user-safe message."""

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


class NotParticipantError(BeatActionError):
    """The character isn't on this mission — surfaced as 404, never 403.

    A non-participant probing instance ids must not learn which exist.
    """


class AbandonMissionError(BeatActionError):
    """An abandon request that can't proceed (not active / not contract holder)."""


class SaveRunTaleError(BeatActionError):
    """A tale request that can't proceed (run not terminal / text invalid)."""


_ERR_NOT_PARTICIPANT = "You are not part of that mission."
_ERR_NOT_ACTIVE = "That mission is no longer in progress."
_ERR_NOT_CONTRACT_HOLDER = "Only the mission's contract holder can abandon it."
_ERR_OPTION_NOT_LIVE = (
    "That option isn't available to you here. It may have moved on, or "
    "you may need to be somewhere else."
)
_ERR_GROUP_DECISION = (
    "Mission #{pk} is a group decision — use 'mission pick {pk} option=<n>' then "
    "'mission vote {pk} option=<n>'."
)
_ERR_NO_ROLL_TO_INVOKE = "That option rolls no check, so there is nothing to call on favor for."
_ERR_PAUSED_FOR_ENCOUNTER = "A fight is in progress; the scenario continues when it ends."
_ERR_PAUSED_FOR_DISCONNECT = "This mission is paused because someone in the party left the game."
_ERR_RUN_NOT_TERMINAL = (
    "This mission hasn't ended yet. You can only tell the tale of a completed or abandoned run."
)
_ERR_TALE_TOO_LONG = "Your tale is too long. Keep it under 5,000 characters."
_ERR_TALE_EMPTY = "Your tale cannot be empty."

_TERMINAL_STATUSES = frozenset(
    {
        MissionStatus.RESOLVED,
        MissionStatus.COMPLETE,
        MissionStatus.ABANDONED,
    }
)

# Fallback when the author wrote no route outcome_text; never shown when
# authored prose exists.
_PLACEHOLDER_STORY_TEXT = "{template}: you chose '{label}'.{outcome_clause}"


def _party_name(instance: MissionInstance, participant: MissionParticipant) -> str:
    """What the party sees a member called: the face they go by on this run (#5403)."""
    # An invited face that has since been removed keeps its name.
    if participant.persona is None and participant.face_name:
        return participant.face_name
    sheet = participant.character
    face = run_face(instance, sheet, participant)
    return face.name if face is not None else sheet.character.db_key


def participant_for(instance: MissionInstance, character: ObjectDB) -> MissionParticipant:
    """The character's participant row on ``instance``; raises BeatActionError."""
    participant = MissionParticipant.objects.filter(
        instance=instance, character_id=character.pk
    ).first()
    if participant is None:
        raise NotParticipantError(_ERR_NOT_PARTICIPANT)
    return participant


def abandon_mission(instance: MissionInstance, character: ObjectDB) -> MissionInstance:
    """Abandon an ACTIVE mission at the contract holder's request (#1023).

    The player's deliberate walk-away. Mirrors the terminal write in
    ``resolution._finish_terminal`` (status → ABANDONED, stamp ``completed_at``,
    clear ``current_node``, tear down any spawned instanced room) but does NOT
    fire the Beat-completion seam — abandoning is not completing — and applies
    no standing penalty. The PC active-NPC-mission cap counts only ``ACTIVE``
    runs, so the slot frees automatically; the giver's ``NPCRoleCooldown`` is
    left intact so the same NPC can't be immediately re-rolled.

    Contract-holder-only solo path; multiplayer vote-to-abandon rides the
    multiplayer-engine API follow-up. Non-participant raises (404 at the view);
    not-active / not-contract-holder raise ``AbandonMissionError`` (400).
    """
    participant = participant_for(instance, character)
    with transaction.atomic():
        # A choice may end the run at the same moment: what it won is not thrown away.
        status, _node_id, _is_paused = lock_run(instance)
        if status != MissionStatus.ACTIVE:
            raise AbandonMissionError(_ERR_NOT_ACTIVE)
        if not participant.is_contract_holder:
            raise AbandonMissionError(_ERR_NOT_CONTRACT_HOLDER)
        instance.status = MissionStatus.ABANDONED
        instance.completed_at = timezone.now()
        instance.current_node = None
        instance.save()
        teardown_spawned_room(instance)
    return instance


def save_run_tale(instance: MissionInstance, character: ObjectDB, text: str) -> MissionRunTale:
    """Upsert a participant's tale on a terminal-status mission run (#2047).

    Guards: participant (404-shaped ``NotParticipantError``), run in a
    terminal status (``RESOLVED``/``COMPLETE``/``ABANDONED``), length cap.
    Deliberately no content gate (permissive-by-default IS the policy;
    ``save_deed_story`` has none either — the reviewer-confirmed precedent).

    On a legend-minting run, seeds ``LegendDeedStory`` rows for the unstoried
    ``LegendEntry`` rows linked to the run's deeds that any of the tale author's
    faces earned, each told by the face that earned it. Seed, never overwrite.
    """
    from world.missions.constants import TALE_MAX_LENGTH  # noqa: PLC0415
    from world.missions.models import MissionRunTale  # noqa: PLC0415

    participant = participant_for(instance, character)
    if instance.status not in _TERMINAL_STATUSES:
        raise SaveRunTaleError(_ERR_RUN_NOT_TERMINAL)
    text = text.strip()
    if not text:
        raise SaveRunTaleError(_ERR_TALE_EMPTY)
    if len(text) > TALE_MAX_LENGTH:
        raise SaveRunTaleError(_ERR_TALE_TOO_LONG)

    with transaction.atomic():
        tale, _ = MissionRunTale.objects.update_or_create(
            instance=instance,
            participant=participant,
            defaults={"text": text},
        )
        _seed_legend_stories(instance, participant, text)
    return tale


def _seed_legend_stories(
    instance: MissionInstance,
    participant: MissionParticipant,
    text: str,
) -> None:
    """Seed ``LegendDeedStory`` rows for unstoried entries on this run's deeds.

    For every ``LegendEntry`` linked to the run's ``MissionDeedRecord`` rows
    that one of the author's faces earned and that has no story by that face,
    create a ``LegendDeedStory`` under that face with the tale text. Seed, never
    overwrite.
    """
    from world.societies.models import LegendDeedStory, LegendEntry  # noqa: PLC0415
    from world.societies.spread_services import save_deed_story  # noqa: PLC0415

    sheet = participant.character
    if sheet is None:
        return
    entry_ids = set(instance.deeds.values_list("legend_entries", flat=True).distinct())
    if not entry_ids:
        return
    entries = list(LegendEntry.objects.filter(pk__in=entry_ids).select_related("persona"))
    # Each deed is told by the face that did it (#5403).
    matching_entries = [e for e in entries if e.persona.character_sheet_id == sheet.pk]
    if not matching_entries:
        return

    storied = set(
        LegendDeedStory.objects.filter(deed__in=matching_entries).values_list(
            "deed_id", "author_id"
        )
    )

    for entry in matching_entries:
        if (entry.pk, entry.persona_id) not in storied:
            save_deed_story(author_persona=entry.persona, deed=entry, text=text)


def beat_for(instance: MissionInstance, character: ObjectDB) -> BeatView | None:
    """The current beat as ``character`` sees it; None when the run is done.

    Options are the LIVE set only (location ∧ visibility already applied
    by ``build_option_list``) — an active node with zero options here
    means "go where the compass points," not an error.
    """
    participant = participant_for(instance, character)
    node = instance.current_node
    if node is None:
        return None
    presented = build_option_list(instance, node, participant)
    act = _act_waited_for(instance, node, participant)
    return BeatView(
        instance_id=instance.pk,
        template_name=instance.template.name,
        node_key=node.key,
        flavor_text=node.flavor_text,
        options=_beat_options(instance, presented, character),
        is_paused=instance.is_paused,
        track=_track_view(instance, node),
        waits_for_act=act is not None,
        act_asked=act.authored_ic_framing if act is not None else "",
    )


def _act_waited_for(
    instance: MissionInstance, node: MissionNode, viewer: MissionParticipant
) -> MissionOption | None:
    """The act ``node`` waits for (an EXTERNAL_ACT option) where ``viewer`` stands, if any.

    The one answer both clients read for a step with nothing to pick. It says where the step
    is, and nothing about visibility: ``satisfy_external_act`` reads no visibility rule.
    """
    options = node.options.filter(option_kind=OptionKind.EXTERNAL_ACT).prefetch_related(
        "locations"  # noqa: PREFETCH_STRING
    )
    here = _current_room_profile(viewer.character.character)
    home_id = viewer.character.current_residence_id
    return next(
        (opt for opt in options if option_is_locally_live(opt, node, instance, here, home_id)),
        None,
    )


def _paused_message(instance: MissionInstance) -> str:
    """Why a paused run takes no pick: a scenario fight is on (an ENCOUNTER option's pick
    left a deed with no result), or else a participant disconnected."""
    return _ERR_PAUSED_FOR_ENCOUNTER if _fight_pause_on(instance) else _ERR_PAUSED_FOR_DISCONNECT


def _fight_pause_on(instance: MissionInstance) -> bool:
    """Whether a scenario fight holds ``instance`` paused: an ENCOUNTER pick has no result."""
    return MissionDeedRecord.objects.filter(
        instance=instance, outcome__isnull=True, option__option_kind=OptionKind.ENCOUNTER
    ).exists()


def _track_view(instance: MissionInstance, node: MissionNode) -> TrackView | None:
    """The party's-eye view of a track node's progress (#3568); None off a track node.

    Reads ``MissionTrackProgress`` (0/0 when the run hasn't logged a deed on
    this node yet - matching ``enter_node``'s reset default). Counts only:
    the opposition sheet and its rating never reach this payload.
    """
    if not node.is_track:
        return None
    progress = MissionTrackProgress.objects.filter(instance=instance, node=node).first()
    successes = progress.successes if progress is not None else 0
    failures = progress.failures if progress is not None else 0
    return TrackView(
        successes=successes,
        needed=node.track_successes,
        failures=failures,
        allowed=node.track_failures,
    )


#: The option kinds that roll a check, so acting on one can earn a resonance.
_EARNING_OPTION_KINDS = frozenset({OptionKind.CHECK, OptionKind.CONTEST})


def _beat_options(
    instance: MissionInstance, presented: list[PresentedOption], viewer: ObjectDB | None
) -> tuple[BeatOption, ...]:
    """The beat's options flattened for ``viewer``, their kindled feeds read in one pass."""
    feeds = _kindled_feeds(instance, presented, viewer)
    route_rows = _route_rows_by_option(presented)
    return tuple(
        _beat_option(option, instance, viewer, feed, route_rows.get(option.option.pk, ()))
        for option, feed in zip(presented, feeds, strict=True)
    )


@dataclass
class TierRow(WeightedConsequence):
    """A consequence at the success level that brings it about.

    A route is picked by the tier rolled, whatever tier its consequence row names, so the
    row sits at the route's tier. So does the complication of a failed support move
    (``support.with_rolls``). ``outcome_tier`` is the only property overridden.
    """

    tier: CheckOutcome

    @property
    def outcome_tier(self) -> CheckOutcome:
        return self.tier


def _route_rows_by_option(presented: Sequence[PresentedOption]) -> dict[int, list[TierRow]]:
    """What each option's routes lead to, as rows of its check card, by option id.

    A route holds one consequence, so a plain route is one row at its tier. A random-set
    route draws a candidate by weight, so each candidate is a row at that tier, weighted by
    its draw weight and carrying its own consequence or else the route's. A route or
    candidate with no consequence has no row. Two queries for the whole beat.
    """
    option_ids = {
        row.option.pk for row in presented if row.check_type is not None and option_rolls_check(row)
    }
    if not option_ids:
        return {}
    routes = list(
        MissionOptionRoute.objects.filter(
            option_id__in=option_ids, outcome_tier__isnull=False
        ).select_related("outcome_tier", "consequence")
    )
    candidates: dict[int, list[MissionOptionRouteCandidate]] = {}
    for candidate in MissionOptionRouteCandidate.objects.filter(
        route_id__in=[route.pk for route in routes if route.is_random_set]
    ).select_related("consequence"):
        candidates.setdefault(candidate.route_id, []).append(candidate)
    rows: dict[int, list[TierRow]] = {}
    for route in routes:
        if route.is_random_set:
            drawn = [
                (candidate.consequence or route.consequence, candidate.weight)
                for candidate in candidates.get(route.pk, [])
            ]
        else:
            drawn = [(route.consequence, 1)]
        rows.setdefault(route.option_id, []).extend(
            TierRow(
                consequence=consequence,
                weight=weight,
                character_loss=consequence.character_loss,
                tier=route.outcome_tier,
            )
            for consequence, weight in drawn
            if consequence is not None
        )
    return rows


def _kindled_feeds(
    instance: MissionInstance, presented: list[PresentedOption], viewer: ObjectDB | None
) -> list[tuple[KindledFeed, ...]]:
    """What each of the viewer's own options pays at once (#5124, #5327), aligned with
    ``presented``.

    The read ``award_kindled_deeds`` makes after the roll, evaluated for every option in one
    pass (the strengths, rows and Rally and GM kindlings are read once, then each option's
    act is checked), so an option never promises what the act would not pay. Only the
    authored choices an option's theme names are shown (``chosen_*``), each with its reason,
    for every resonance the theme pays, in her aura or not, and never an amount. A situation
    that only suggests a resonance is not shown, because it pays nothing. An option that
    earns nothing (a branch, an encounter, an external act) and another participant's option
    show none.
    """
    from world.magic.constants import KindlingActKind  # noqa: PLC0415
    from world.magic.services.kindling import kindled_resonances_for_acts  # noqa: PLC0415
    from world.magic.types.kindling import KindlingAct  # noqa: PLC0415

    sheet = viewer.character_sheet if viewer is not None else None
    earning = [
        index
        for index, option in enumerate(presented)
        if sheet is not None
        and option.owner.pk == viewer.pk
        and option.option.option_kind in _EARNING_OPTION_KINDS
    ]
    feeds: list[tuple[KindledFeed, ...]] = [() for _ in presented]
    if not earning or sheet is None:
        return feeds
    acts = [
        KindlingAct(
            kind=KindlingActKind.MISSION_OPTION,
            mission_option=presented[i].option,
            label=presented[i].ic_framing,
        )
        for i in earning
    ]
    for index, entries in zip(
        earning,
        kindled_resonances_for_acts(sheet, acts, mission=instance, include_named_unheld=True),
        strict=True,
    ):
        feeds[index] = tuple(
            KindledFeed(
                resonance_name=entry.resonance.name,
                strength_name=entry.chosen_tier.name,
                reason=entry.chosen_reasons[0] if entry.chosen_reasons else "",
            )
            for entry in entries
            if entry.chosen_tier is not None and entry.chosen_situation is not None
        )
    return feeds


def _option_check_card(
    presented: PresentedOption,
    instance: MissionInstance,
    rows: Sequence[WeightedConsequence] = (),
    *,
    own: bool = True,
) -> CheckCard | None:
    """The card for the check ``presented`` rolls, as its owner will roll it; None when it rolls
    nothing.

    The roll is a bare ``perform_check`` at ``option_check_difficulty``, so the card gathers no
    modifiers (an empty breakdown). ``rows`` are what the option's routes lead to
    (``_route_rows_by_option``), so each level lists its outcome and a level that can kill
    is marked. ``own`` False is a card another participant reads: it marks the ticked rows
    only, so it says nothing about the owner's health (#5664).
    """
    if presented.check_type is None or not option_rolls_check(presented):
        return None
    return describe_check(
        presented.owner,
        presented.check_type,
        option_check_difficulty(presented.option, instance),
        rows,
        breakdown=ModifierBreakdown(),
        killing_ids=None
        if own
        else frozenset(row.pk for row in rows if row.character_loss and row.pk is not None),
        situation_ctx=mission_situation_ctx(presented.owner, instance),
    )


def _beat_option(
    presented: PresentedOption,
    instance: MissionInstance,
    viewer: ObjectDB | None = None,
    feeds: tuple[KindledFeed, ...] = (),
    route_rows: Sequence[WeightedConsequence] = (),
) -> BeatOption:
    """Flatten ``presented`` for the player API.

    "Because" reasons and the kindled resonances the option feeds describe the owner's
    own traits, so they ride along only when ``viewer`` is that owner. A group union (no
    viewer, or another participant's option) never carries them; ``feeds`` comes from
    ``_kindled_feeds`` already restricted to the viewer's own options.
    """
    own = viewer is not None and presented.owner.pk == viewer.pk
    return BeatOption(
        option_id=presented.option.pk,
        approach_id=presented.approach.pk if presented.approach is not None else None,
        label=presented.ic_framing,
        kind=presented.kind,
        check_type_name=presented.check_type.name if presented.check_type else None,
        base_risk=presented.base_risk,
        reasons=presented.reasons if own else (),
        rolls_check=option_rolls_check(presented),
        feeds=feeds if own else (),
        check_card=_option_check_card(presented, instance, route_rows, own=own),
    )


def _invocation_request(
    character: ObjectDB,
    presented: PresentedOption,
    choice: InvocationChoice | None,
) -> InvocationRequest | None:
    """Validate a Call on favor choice for ``presented`` (#4333); None when absent.

    Refused (``BeatActionError``) when the option rolls no check, the being does
    not exist, or the character cannot invoke it now (no favor above zero, the
    week's invocations used, nothing configured).
    """
    if choice is None:
        return None
    from world.worship.exceptions import FavorInvocationRefused  # noqa: PLC0415
    from world.worship.invocation_services import resolve_invocation_choice  # noqa: PLC0415

    if not option_rolls_check(presented):
        raise BeatActionError(_ERR_NO_ROLL_TO_INVOKE)
    try:
        return resolve_invocation_choice(character.character_sheet, choice)
    except FavorInvocationRefused as exc:
        raise BeatActionError(exc.user_message) from exc


def refuse_group_beat(instance: MissionInstance) -> None:
    """Raise ``BeatActionError`` when one player would choose for the whole group (#5780)."""
    if is_group_beat(instance):
        raise BeatActionError(_ERR_GROUP_DECISION.format(pk=instance.pk))


@contextmanager
def _put_back_if_it_fails(instance: MissionInstance, character: ObjectDB) -> Iterator[None]:
    """Give the run and the character their old values in memory when the block raises (#5780).

    The database rolls back; the identity map does not. The character is put back and not
    dropped from memory, because the player's session holds that very object. Enter it under
    the run's lock: another request may change the run until then, and nobody who waits for
    the lock meets what the failed choice left.
    """
    guard = CacheGuard()
    guard.keep(instance, character)
    try:
        with transaction.atomic():
            yield
    except BaseException:
        guard.restore()
        if character.location is not None:
            character.location.contents_cache.init()
        raise


def resolve_beat_option(  # noqa: PLR0913 - the option, its approach and what rides the roll
    instance: MissionInstance,
    character: ObjectDB,
    *,
    option_id: int,
    approach_id: int | None = None,
    invoke: InvocationChoice | None = None,
    check_context: CheckContext | None = None,
) -> ResolvedBeat:
    """Resolve the chosen option for ``character``; deliver both narratives.

    ``check_context`` (#5381): the goal and the like or struggle the character says the
    option's roll is about, and a reverie to spend on it; passed to ``resolve_option``.

    ``invoke`` (#4333): call on that being's favor before the option's check.
    The invocation rolls first; its bonus is added to the option's roll and
    shown in the result's breakdown.

    Re-verifies liveness (the option must be in the CURRENT live set for
    this character, matching ``approach_id`` for CHALLENGE fan-outs), then
    delegates to the Phase-3 engine, emits the actor's STORY message and
    the room's ambient stir, and returns the typed result with the next
    beat (or the epilogue on terminal).

    Refused outright while ``instance.is_paused`` (#3565): a scenario
    ENCOUNTER option pick pauses the run for the duration of the fight -
    the party has nothing to pick until the ENCOUNTER_COMPLETED handler
    unpauses it.

    Refused on a beat that several players decide (#5780): one of them cannot choose for
    the rest. They pick and vote (``submit_group_pick``, ``cast_group_vote``).
    """
    if instance.is_paused:
        raise BeatActionError(_paused_message(instance))
    participant = participant_for(instance, character)
    node = instance.current_node
    if node is None or instance.status != MissionStatus.ACTIVE:
        raise BeatActionError(_ERR_NOT_ACTIVE)
    refuse_group_beat(instance)

    presented = next(
        (
            p
            for p in build_option_list(instance, node, participant)
            if p.option.pk == option_id
            and (p.approach.pk if p.approach is not None else None) == approach_id
        ),
        None,
    )
    if presented is None:
        raise BeatActionError(_ERR_OPTION_NOT_LIVE)
    invocation = _invocation_request(character, presented, invoke)

    report = OptionRollReport()
    with transaction.atomic():
        # The same choice sent twice at once: the second finds that the run has moved on, or
        # that a fight the first one started has paused it.
        status, node_id, is_paused = lock_run(instance)
        if is_paused:
            raise BeatActionError(_paused_message(instance))
        if (status, node_id) != (MissionStatus.ACTIVE, node.pk):
            raise BeatActionError(_ERR_OPTION_NOT_LIVE)
        with _put_back_if_it_fails(instance, character):
            # #2048, #5780: the choice is allowed, and has no result yet.
            activate_stakes_for_party(instance)
            deed = resolve_option(
                instance,
                node,
                presented.option,
                participant,
                chosen_approach=presented.approach,
                invocation=invocation,
                roll_report=report,
                check_context=check_context,
            )

    outcome_name = deed.outcome.name if deed.outcome_id else None
    story_text = _story_text_for(presented, deed, instance.template.name)
    is_terminal = instance.current_node_id is None

    sheet = character.character_sheet
    if sheet is not None:
        send_narrative_message(
            recipients=[sheet, *gm_sheets_of(instance)],
            body=story_text,
            category=NarrativeCategory.STORY,
            ooc_note=f"Mission beat resolved (instance #{instance.pk}).",
            frame_tags={"roll_result": True},
        )
    location = character.location
    if location is not None:
        emit_ambient_room_stir(location, exclude=character)

    return ResolvedBeat(
        instance_id=instance.pk,
        outcome_name=outcome_name,
        story_text=story_text,
        is_terminal=is_terminal,
        next_beat=None if is_terminal else beat_for(instance, character),
        epilogue=instance.closing_text,
        invocation=(beat_invocation(report.invocation) if report.invocation is not None else None),
        check_line=_option_check_line(presented, report, sheet),
    )


def _option_check_line(
    presented: PresentedOption, report: OptionRollReport, sheet: CharacterSheet | None
) -> dict[str, Any] | None:
    """The check line of the option's own roll, or None when it rolled nothing.

    A mission option's roll writes no Interaction, so no stored row holds it; its line returns
    in the action's own response, built by the shared line builder.
    """
    if sheet is None or report.check_result is None or not option_rolls_check(presented):
        return None
    from world.checks.serializers import rolled_check_line  # noqa: PLC0415

    return rolled_check_line(report.check_result, sheet)


def _story_text_for(presented: PresentedOption, deed: MissionDeedRecord, template_name: str) -> str:
    """The actor's STORY prose: authored outcome_text when it exists.

    A fired random-set candidate's outcome_text wins (#941 — the engine
    recorded which candidate fired on the deed); else the route's text,
    re-derived the same way the engine matched it (option + rolled tier, or the
    null-tier route when nothing rolled).
    Deeds with neither fall through to the PLACEHOLDER template.

    A pending ENCOUNTER deed (``outcome`` still null - the fight hasn't
    resolved yet, #3565) returns the option's own framing text instead: the
    pick reads as "the fight begins," not as a branch already taken. The
    fight's real outcome text narrates later, from
    ``encounter_option._narrate_encounter_resolution``, once the deed is
    graded.
    """
    if deed.outcome_id is None and deed.option.option_kind == OptionKind.ENCOUNTER:
        return presented.ic_framing

    authored = authored_text_for(deed)
    if authored:
        return authored
    outcome_clause = f" The outcome: {deed.outcome.name}." if deed.outcome_id else ""
    return _PLACEHOLDER_STORY_TEXT.format(
        template=template_name,
        label=presented.ic_framing,
        outcome_clause=outcome_clause,
    )


def authored_text_for(deed: MissionDeedRecord) -> str:
    """What staff wrote for ``deed``: its fired random turn's text, else its route's, else ""."""
    candidate = deed.route_candidate
    if candidate is not None and candidate.outcome_text:
        return candidate.outcome_text
    routes = MissionOptionRoute.objects.filter(option=deed.option)
    # The route the deed took, as the resolution read it: with no roll, the option's
    # null-tier route; else its tier's own, or for a tier above Critical Success with
    # none, the nearest lower success tier's (#5381).
    route = (
        routes.filter(outcome_tier__isnull=True).first()
        if deed.outcome_id is None
        else nearest_tier_row(routes, deed.outcome)
    )
    return route.outcome_text if route is not None else ""


# ---------------------------------------------------------------------------
# #1036 — group (multi-participant) decision surface.
#
# Two-stage GROUP_VOTE: each participant PICKS their own option, then the party
# VOTES (any member, any surfaced option); plurality wins, ties random. JOINT
# collects picks only (everyone acts). Help stands for the helper's pick and vote
# (``multiplayer.GroupAnswers``). Resolution fires when all have answered or
# the window (first pick + GROUP_VOTE_TIMEOUT_SECONDS) elapses — checked lazily
# on every access so correctness never waits on a background sweep.
# ---------------------------------------------------------------------------

_ERR_VOTE_NOT_OPEN = "Voting hasn't opened yet — the party is still choosing."
_ERR_MUST_PICK_FIRST = "Submit your own pick before voting."
_ERR_HELP_IS_THE_PICK = "You helped here, and your help is your pick."
_ERR_NOBODY_TO_HELP = "Nobody is here with you to help."
_ERR_HELP_IS_THE_VOTE = "You helped here, and your help is your vote."
_ERR_VOTE_NOT_SURFACED = "You can only vote for an option the party has put forward."


def _group_node(instance: MissionInstance) -> MissionNode:
    """The current node of an ACTIVE run, or raise (no node / not active)."""
    node = instance.current_node
    if node is None or instance.status != MissionStatus.ACTIVE:
        raise BeatActionError(_ERR_NOT_ACTIVE)
    return node


def _group_window_deadline(instance: MissionInstance, node: MissionNode) -> datetime | None:
    """Vote-window deadline (earliest pick + timeout), or None before any pick."""
    earliest = MissionGroupBallot.objects.filter(instance=instance, node=node).aggregate(
        first=Min("created_at")
    )["first"]
    if earliest is None:
        return None
    return earliest + timedelta(seconds=GROUP_VOTE_TIMEOUT_SECONDS)


def _resolve_group_if_ready(
    instance: MissionInstance, node: MissionNode, reader: ObjectDB
) -> dict[int, str] | None:
    """Resolve the group node if it waits for nobody, or the window expired; else None.

    ``reader`` is the character the caller answers (``resolve_group_node``).

    ``GroupAnswers.is_done`` says who it waits for. The timeout backstops it. Returns the text
    each participant was told, by character id (``resolve_group_node``'s ``stories``).

    Called after an answer is written. When what the group chose cannot begin, the
    ``BeatActionError`` reaches the player, and the answer stays saved.

    Paused instances short-circuit to None BEFORE ever calling
    ``resolve_group_node`` (#1899 whole-branch review). ``resolve_group_node``
    itself also returns ``[]`` when paused (for the cron sweep, which calls it
    directly and only cares "did anything resolve"), but every one of this module's
    play-surface callers treats a non-None return as "the beat really resolved."
    Without this early return, a paused instance whose ballots satisfy the ready
    condition would fool the caller into telling the player the beat resolved, when
    the mission is actually frozen.
    """
    if instance.is_paused:
        return None
    if group_answers(instance, node).is_done or _window_ran_out(instance, node):
        return _resolve_group(instance, node, reader)
    return None


def _window_ran_out(instance: MissionInstance, node: MissionNode) -> bool:
    """Whether the vote window has started and has now elapsed."""
    deadline = _group_window_deadline(instance, node)
    return deadline is not None and timezone.now() >= deadline


def _resolve_if_expired(
    instance: MissionInstance, node: MissionNode, reader: ObjectDB | None
) -> dict[int, str] | None:
    """Resolve the group node only if its vote window has elapsed; else None.

    The cheap start-of-action check: a fresh pick/vote can't *complete* the round
    before it's even recorded, so the only reason to resolve up front is a window
    that already expired (someone returning after the party left). The full
    readiness check (``_resolve_group_if_ready``) runs after the write.

    Paused instances short-circuit to None first — see ``_resolve_group_if_ready``'s
    docstring for why this must happen before ``resolve_group_node`` is ever reached.

    When what the group chose cannot begin now (a fight with no scene), the beat stays open:
    everybody still reads it and may pick something else. This check is silent about why.
    ``_resolve_group_if_ready`` tells whoever writes an answer.
    """
    if instance.is_paused or not _window_ran_out(instance, node):
        return None
    try:
        return _resolve_group(instance, node, reader)
    except BeatActionError:
        return None


@contextmanager
def _answering(instance: MissionInstance, node: MissionNode) -> Iterator[None]:
    """Hold the run's lock while an answer to ``node`` is written.

    Every pick, vote and help of a group goes through here. The request may have read the run
    before another one changed it, so it goes by what the lock returns: refused when the run
    has left ``node``, or when a fight holds it. What the answer depends on is read inside.
    """
    with transaction.atomic():
        status, node_id, is_paused = lock_run(instance)
        if is_paused and _fight_pause_on(instance):
            raise BeatActionError(_ERR_PAUSED_FOR_ENCOUNTER)
        if (status, node_id) != (MissionStatus.ACTIVE, node.pk):
            raise BeatActionError(_ERR_OPTION_NOT_LIVE)
        yield


def _resolve_group(
    instance: MissionInstance, node: MissionNode, reader: ObjectDB | None
) -> dict[int, str]:
    """Resolve the node now; the text each participant was told, by character id."""
    stories: dict[int, str] = {}
    resolve_group_node(instance, node, stories=stories, reader=reader)
    return stories


def _group_beat_view(
    instance: MissionInstance, node: MissionNode, character: ObjectDB
) -> GroupBeatView:
    """Compose the group beat as ``character`` sees it: options, members, support moves.

    While the group picks, the options are the character's own, each of which they may pick.
    While it votes, they are the options that were picked, once each, the same for everybody
    (#5780).
    """
    ballots = list(
        MissionGroupBallot.objects.filter(instance=instance, node=node)
        .select_related("participant", "picked_option", "picked_approach")
        .order_by("participant__pk")
    )
    answers = group_answers(instance, node)
    reader = participant_for(instance, character)
    presented = (
        picked_options(ballots)
        if answers.phase == PHASE_VOTE
        else build_option_list(instance, node, reader)
    )
    members = tuple(
        GroupMemberState(
            participant_id=member.pk,
            character_name=_party_name(instance, member),
            answer=answers.answer_of(member.pk),
        )
        for member in instance.participants.select_related("character", "persona").order_by("pk")
    )
    earliest = min((ballot.created_at for ballot in ballots), default=None)
    deadline = (
        earliest + timedelta(seconds=GROUP_VOTE_TIMEOUT_SECONDS) if earliest is not None else None
    )

    # #2046: support moves for the viewing character + declared supports
    from world.missions.services.support import (  # noqa: PLC0415
        support_moves_for,
        with_rolls,
    )

    support_moves = (
        with_rolls(support_moves_for(instance, node, character), instance, character)
        if answers.takes_help_from(reader.pk) and not _fight_pause_on(instance)
        else ()
    )
    declared_supports = _declared_supports_for(instance, node)
    act = _act_waited_for(instance, node, reader)

    return GroupBeatView(
        instance_id=instance.pk,
        node_key=node.key,
        flavor_text=node.flavor_text,
        conflict_mode=node.conflict_mode,
        phase=answers.phase,
        options=_beat_options(instance, presented, character),
        members=members,
        asks_reader=answers.asks(reader.pk),
        expires_at=deadline.isoformat() if deadline is not None else None,
        is_paused=instance.is_paused,
        support_moves=support_moves,
        declared_supports=declared_supports,
        track=_track_view(instance, node),
        waits_for_act=act is not None,
        act_asked=act.authored_ic_framing if act is not None else "",
    )


def _resolved_group_result(
    instance: MissionInstance,
    character: ObjectDB,
    stories: dict[int, str],
    *,
    shows_ending: bool = True,
) -> GroupBeatResult:
    """Build the resolved-beat payload after a group node advances/terminates.

    ``stories`` is what ``resolve_group_node`` told each participant (#887, #5780): the
    requesting character reads the same words in the answer. The instance
    position/status was updated in-place by ``resolve_group_node``. ``stories`` is empty when
    somebody else's answer, or the sweep, resolved the beat a moment earlier: that resolution
    has told everybody already, the closing text included. The answer holds the closing text
    exactly when the character was not sent it (``tell_party_the_ending``).
    """
    is_terminal = instance.current_node_id is None
    resolved = ResolvedBeat(
        instance_id=instance.pk,
        outcome_name=None,
        story_text=stories.get(character.pk, GROUP_RESOLVED_TEXT),
        is_terminal=is_terminal,
        next_beat=None if is_terminal else beat_for(instance, character),
        epilogue=instance.closing_text if shows_ending and stories else "",
    )
    return GroupBeatResult(group_beat=None, resolved=resolved)


def group_beat(
    instance: MissionInstance, character: ObjectDB, *, shows_ending: bool = True
) -> GroupBeatResult:
    """Present the group decision beat, resolving first if the window expired.

    A caller that does not show ``resolved`` to the player passes ``shows_ending`` False. If
    this read ends the mission, the character is then sent the closing text as the others are.
    """
    participant_for(instance, character)
    node = _group_node(instance)
    stories = _resolve_if_expired(instance, node, character if shows_ending else None)
    if stories is not None:
        return _resolved_group_result(instance, character, stories, shows_ending=shows_ending)
    return GroupBeatResult(group_beat=_group_beat_view(instance, node, character), resolved=None)


def submit_group_pick(
    instance: MissionInstance,
    character: ObjectDB,
    *,
    option_id: int,
    approach_id: int | None = None,
    invoke: InvocationChoice | None = None,
) -> GroupBeatResult:
    """Record ``character``'s stage-1 pick (must be one of their own live options).

    ``invoke`` (#4333) is checked now and stored on the ballot; the invocation
    rolls when the node resolves, and only if this participant's attempt rolls
    (their pick wins, or the node is JOINT).
    """
    participant = participant_for(instance, character)
    node = _group_node(instance)
    stories = _resolve_if_expired(instance, node, character)
    if stories is not None:
        return _resolved_group_result(instance, character, stories)
    with _answering(instance, node):
        if not group_answers(instance, node).asks(participant.pk):
            raise BeatActionError(_ERR_HELP_IS_THE_PICK)
        entry = next(
            (
                presented_option
                for presented_option in build_option_list(instance, node, participant)
                if presented_option.option.pk == option_id
                and (presented_option.approach.pk if presented_option.approach else None)
                == approach_id
            ),
            None,
        )
        if entry is None:
            raise BeatActionError(_ERR_OPTION_NOT_LIVE)
        invocation = _invocation_request(character, entry, invoke)
        activate_stakes_for_party(instance)
        MissionGroupBallot.objects.update_or_create(
            instance=instance,
            node=node,
            participant=participant,
            defaults={
                "picked_option": entry.option,
                "picked_approach": entry.approach,
                "voted_option": None,
                "invoke_being": invocation.being if invocation is not None else None,
                "invoke_line": invocation.player_line if invocation is not None else "",
            },
        )
    # JOINT has no vote stage — the last pick resolves it (GROUP_VOTE returns
    # None here and opens the vote phase instead).
    stories = _resolve_group_if_ready(instance, node, character)
    if stories is not None:
        return _resolved_group_result(instance, character, stories)
    return GroupBeatResult(group_beat=_group_beat_view(instance, node, character), resolved=None)


def cast_group_vote(
    instance: MissionInstance,
    character: ObjectDB,
    *,
    option_id: int,
) -> GroupBeatResult:
    """Record ``character``'s stage-2 vote; auto-resolve when all have voted."""
    participant = participant_for(instance, character)
    node = _group_node(instance)
    stories = _resolve_if_expired(instance, node, character)
    if stories is not None:
        return _resolved_group_result(instance, character, stories)
    with _answering(instance, node):
        answers = group_answers(instance, node)
        if answers.phase != PHASE_VOTE:
            raise BeatActionError(_ERR_VOTE_NOT_OPEN)
        if not answers.asks(participant.pk):
            raise BeatActionError(_ERR_HELP_IS_THE_VOTE)
        ballot = MissionGroupBallot.objects.filter(
            instance=instance, node=node, participant=participant
        ).first()
        if ballot is None:
            raise BeatActionError(_ERR_MUST_PICK_FIRST)
        surfaced = set(
            MissionGroupBallot.objects.filter(instance=instance, node=node).values_list(
                "picked_option_id", flat=True
            )
        )
        if option_id not in surfaced:
            raise BeatActionError(_ERR_VOTE_NOT_SURFACED)
        activate_stakes_for_party(instance)
        ballot.voted_option_id = option_id
        ballot.save(update_fields=["voted_option"])
    stories = _resolve_group_if_ready(instance, node, character)
    if stories is not None:
        return _resolved_group_result(instance, character, stories)
    return GroupBeatResult(group_beat=_group_beat_view(instance, node, character), resolved=None)


def _declared_supports_for(
    instance: MissionInstance, node: MissionNode
) -> tuple[SupportDeclarationView, ...]:
    """The help declared at this visit of the node, visible to the party (#2046)."""
    from world.missions.services.support import current_support_declarations  # noqa: PLC0415

    decls = current_support_declarations(instance, node).select_related(
        "participant__character", "outcome"
    )
    return tuple(
        SupportDeclarationView(
            participant_id=decl.participant_id,
            character_name=_party_name(instance, decl.participant),
            label=(
                decl.pattern.name
                if decl.pattern_id
                else (decl.support_option.flavor_template or "Support")
            ),
            outcome_name=decl.outcome.name if decl.outcome_id else None,
            easing_banked=decl.easing_banked,
        )
        for decl in decls
    )


def declare_support_play(
    instance: MissionInstance,
    character: ObjectDB,
    *,
    source_kind: str,
    source_id: int,
) -> GroupBeatResult:
    """Declare a support move in place of a pick/vote (#2046).

    Thin player-facing wrapper: validates group-beat context, delegates to
    ``support.declare_support``, then returns the updated group beat (or the
    resolved beat if the declaration completed the party). Refused while a fight holds the
    run: the fight settles the beat, so the roll and what it costs would be spent for nothing.
    Refused for a player alone, who has nobody to help. While the group picks, help takes the
    place of a pick the helper already made (ADR-0106); in place of a vote, the pick stands,
    because the others may have voted for it.
    """
    from world.missions.services.support import declare_support  # noqa: PLC0415

    participant = participant_for(instance, character)
    node = _group_node(instance)
    if not is_group_beat(instance):
        raise BeatActionError(_ERR_NOBODY_TO_HELP)
    stories = _resolve_if_expired(instance, node, character)
    if stories is not None:
        return _resolved_group_result(instance, character, stories)
    with _answering(instance, node):
        phase = group_answers(instance, node).phase
        declare_support(instance, character, source_kind=source_kind, source_id=source_id)
        if phase == PHASE_PICK:
            MissionGroupBallot.objects.filter(
                instance=instance, node=node, participant=participant
            ).delete()
    stories = _resolve_group_if_ready(instance, node, character)
    if stories is not None:
        return _resolved_group_result(instance, character, stories)
    return GroupBeatResult(group_beat=_group_beat_view(instance, node, character), resolved=None)


def settle_mission_pause(
    character_sheet: CharacterSheet, *, leaving_session: object = None
) -> None:
    """Pause or resume every active MissionInstance ``character_sheet`` takes part in, by who
    is present (#1899, #5373).

    The one rule for a pause that follows presence: a run is paused while any member of its
    party is away, and resumes once every member is here. A member is here when the account
    that plays the character (``current_player_of``: the borrower of a lent NPC, else the
    holder of its tenure) has a session, whichever of its characters that session is on, and
    an account counts once however many of its characters are in the party. A character
    nobody plays is away. It runs when a character connects and when one disconnects, so a
    reload (a connection dropping and returning) never leaves a run paused.
    The runs settled are those any character that account plays takes part in, since one
    of them connecting or leaving changes whether the player is here.
    ``leaving_session`` is the session an unpuppeting hook was called for: the Server still
    lists it on the account, and it no longer counts. A run a scenario fight holds paused
    (``_fight_pause_on``) is left as it is: the fight's end lifts that one
    (``encounter_option``).

    All matching instances are settled, not just the first: nothing in
    world/missions/services/run.py prevents a character being an ACTIVE participant in more
    than one MissionInstance concurrently.

    Each instance is written with a per-instance ``.save(update_fields=...)``, never a bulk
    ``.update()``: MissionInstance is a SharedMemoryModel, and a bulk write bypasses the
    identity map, so an already-cached instance would never see ``is_paused`` change. The
    count is bounded by one character's concurrent missions, so the extra queries are cheap.
    """
    from world.missions.models import MissionInstance, MissionParticipant  # noqa: PLC0415

    instance_ids = MissionParticipant.objects.filter(
        character_id__in=_sheet_ids_played_with(character_sheet),
        instance__status=MissionStatus.ACTIVE,
    ).values_list("instance_id", flat=True)
    for instance in MissionInstance.objects.filter(pk__in=list(instance_ids)):
        if _fight_pause_on(instance):
            continue
        absent = any(
            not _is_here(member.character, leaving_session)
            for member in instance.participants.select_related("character")
        )
        if instance.is_paused != absent:
            instance.is_paused = absent
            instance.save(update_fields=["is_paused"])


def _is_here(sheet: CharacterSheet, leaving_session: object) -> bool:
    """Whether the account that plays ``sheet`` has a session other than ``leaving_session``."""
    from world.roster.services.npc_lending import current_player_of  # noqa: PLC0415

    account = current_player_of(sheet)
    if account is None:
        return False
    return any(session is not leaving_session for session in account.sessions.all())


def _sheet_ids_played_with(sheet: CharacterSheet) -> set[int]:
    """``sheet`` and every character the account that plays it plays now.

    The characters whose tenure the account holds, and the lent NPCs it borrows.
    """
    from world.roster.models import RosterTenure  # noqa: PLC0415
    from world.roster.services.npc_lending import (  # noqa: PLC0415
        active_loans_touching,
        current_player_of,
    )

    ids = {sheet.pk}
    account = current_player_of(sheet)
    if account is None:
        return ids
    ids.update(
        RosterTenure.objects.filter(
            player_data__account=account, end_date__isnull=True
        ).values_list("roster_entry__character_sheet_id", flat=True)
    )
    ids.update(
        loan.roster_entry.character_sheet_id
        for loan in active_loans_touching(account, [])
        if loan.borrower_id == account.pk
    )
    return ids
