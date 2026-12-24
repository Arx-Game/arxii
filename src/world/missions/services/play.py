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

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.db.models import Min
from django.utils import timezone

from actions.types import WeightedConsequence
from world.checks.display import describe_check
from world.checks.outcome_tiers import nearest_tier_row
from world.checks.types import ModifierBreakdown
from world.missions.constants import (
    GROUP_VOTE_TIMEOUT_SECONDS,
    ConflictMode,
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
from world.missions.services.change_ping import notify_mission_changed_on_commit
from world.missions.services.invocation import beat_invocation, option_rolls_check
from world.missions.services.multiplayer import build_group_option_list, resolve_group_node
from world.missions.services.renown_emission import run_face
from world.missions.services.resolution import (
    build_option_list,
    option_check_difficulty,
    resolve_option,
)
from world.missions.types import (
    BeatOption,
    BeatView,
    GroupBallotState,
    GroupBeatResult,
    GroupBeatView,
    KindledFeed,
    OptionRollReport,
    PresentedOption,
    ResolvedBeat,
    SupportDeclarationView,
    SupportMove,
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
    "That option isn't available to you here — it may have moved on, or "
    "you may need to be somewhere else."
)
_ERR_NO_ROLL_TO_INVOKE = "That option rolls no check, so there is nothing to call on favor for."
_ERR_PAUSED_FOR_ENCOUNTER = "A fight is in progress; the scenario continues when it ends."
_ERR_PAUSED_FOR_DISCONNECT = "This mission is paused because someone in the party left the game."
_ERR_RUN_NOT_TERMINAL = (
    "This mission hasn't ended yet — you can only tell the tale of a completed or abandoned run."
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

# PLACEHOLDER fallback when the author wrote no route outcome_text. Greppable
# for the voice-rewrite pass; never shown when authored prose exists.
_PLACEHOLDER_STORY_TEXT = (
    "PLACEHOLDER — {template}: you commit to '{label}'."
    "{outcome_clause} The thread of the story moves on."
)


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
    if instance.status != MissionStatus.ACTIVE:
        raise AbandonMissionError(_ERR_NOT_ACTIVE)
    if not participant.is_contract_holder:
        raise AbandonMissionError(_ERR_NOT_CONTRACT_HOLDER)
    with transaction.atomic():
        instance.status = MissionStatus.ABANDONED
        instance.completed_at = timezone.now()
        instance.current_node = None
        instance.save()
        if instance.spawned_room_id is not None:
            # Reuse the instanced-room lifecycle service so an abandoned run
            # doesn't strand its spawned room (mirrors resolution teardown).
            from world.instances.services import complete_instanced_room  # noqa: PLC0415

            complete_instanced_room(instance.spawned_room.objectdb)
        notify_mission_changed_on_commit(instance)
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
    return BeatView(
        instance_id=instance.pk,
        template_name=instance.template.name,
        node_key=node.key,
        flavor_text=node.flavor_text,
        options=_beat_options(instance, presented, character),
        is_paused=instance.is_paused,
        track=_track_view(instance, node),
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
class _RouteRow(WeightedConsequence):
    """A route's consequence, at the success level its route is picked for.

    A route is picked by the tier rolled, whatever tier its consequence row names, so the
    row sits at the route's tier. ``outcome_tier`` is the only property overridden.
    """

    tier: CheckOutcome

    @property
    def outcome_tier(self) -> CheckOutcome:
        return self.tier


def _route_rows_by_option(presented: Sequence[PresentedOption]) -> dict[int, list[_RouteRow]]:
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
    rows: dict[int, list[_RouteRow]] = {}
    for route in routes:
        if route.is_random_set:
            drawn = [
                (candidate.consequence or route.consequence, candidate.weight)
                for candidate in candidates.get(route.pk, [])
            ]
        else:
            drawn = [(route.consequence, 1)]
        rows.setdefault(route.option_id, []).extend(
            _RouteRow(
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
    """
    if instance.is_paused:
        raise BeatActionError(_paused_message(instance))
    participant = participant_for(instance, character)
    node = instance.current_node
    if node is None or instance.status != MissionStatus.ACTIVE:
        raise BeatActionError(_ERR_NOT_ACTIVE)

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

    # #2048: engagement-armed stakes — arm on the first player action, not
    # at assignment time. activate_stakes_for_instance is a no-op for free
    # runs (source_beat null) and unstaked beats, and is idempotent while
    # an activation is open — safe to call on every action.
    from world.missions.services.beat import activate_stakes_for_instance  # noqa: PLC0415

    stake_sheet = character.character_sheet
    if stake_sheet is not None:
        activate_stakes_for_instance(instance, [stake_sheet])

    outcome_name = deed.outcome.name if deed.outcome_id else None
    story_text = _story_text_for(presented, deed, instance.template.name)
    is_terminal = instance.current_node_id is None

    sheet = character.character_sheet
    if sheet is not None:
        send_narrative_message(
            recipients=[sheet],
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


def _authored_story_text(deed: MissionDeedRecord) -> str:
    """The outcome_text staff wrote for the way ``deed`` went; blank when they wrote none.

    A fired random-set candidate's outcome_text wins (#941 — the engine
    recorded which candidate fired on the deed); else the route's text,
    re-derived the same way the engine matched it: option + rolled tier, or for a
    step with no roll the option's one route without a tier (#5686).
    """
    candidate = deed.route_candidate
    if candidate is not None and candidate.outcome_text:
        return candidate.outcome_text
    routes = MissionOptionRoute.objects.filter(option=deed.option)
    if deed.outcome_id is not None:
        # The route the deed took: its tier's own, or for a tier above Critical Success
        # with none, the nearest lower success tier's (#5381), as the resolution read it.
        route = nearest_tier_row(routes, deed.outcome)
    elif deed.option.branch_target_id is None:
        route = routes.filter(outcome_tier__isnull=True).first()
    else:
        route = None  # ``_resolve_branch`` followed the target and read no route.
    return route.outcome_text if route is not None else ""


def _story_text_for(presented: PresentedOption, deed: MissionDeedRecord, template_name: str) -> str:
    """The actor's STORY prose: authored outcome_text when it exists
    (``_authored_story_text``), else the PLACEHOLDER template.

    A pending ENCOUNTER deed (``outcome`` still null - the fight hasn't
    resolved yet, #3565) returns the option's own framing text instead: the
    pick reads as "the fight begins," not as a branch already taken. The
    fight's real outcome text narrates later, from
    ``encounter_option._narrate_encounter_resolution``, once the deed is
    graded.
    """
    if deed.outcome_id is None and deed.option.option_kind == OptionKind.ENCOUNTER:
        return presented.ic_framing

    authored = _authored_story_text(deed)
    if authored:
        return authored
    outcome_name = deed.outcome.name if deed.outcome_id else None
    outcome_clause = f" The outcome: {outcome_name}." if outcome_name else ""
    return _PLACEHOLDER_STORY_TEXT.format(
        template=template_name,
        label=presented.ic_framing,
        outcome_clause=outcome_clause,
    )


def send_closing_text(instance: MissionInstance, step: MissionDeedRecord) -> None:
    """Send everyone on a mission that just ended the text staff closed it with (#5686).

    For an ending whose step was not one player's own pick: an outside act, a vote or a
    fight. A solo pick returns the closing text in its reply (``resolve_beat_option``).
    Nothing is sent while the mission goes on, or when staff wrote no closing text.

    ``step`` is the deed the caller just resolved. A later deed means ``step`` led to one
    that was already done (``fast_forward_external_acts``), which ended the mission and
    sent the text itself.

    It goes out once the ending is saved. On the web it waits, as the step's own text does,
    for the wheel that decides the step.
    """
    if not instance.closing_text or instance.deeds.filter(pk__gt=step.pk).exists():
        return

    def _send() -> None:
        send_narrative_message(
            recipients=[
                participant.character
                for participant in instance.participants.select_related("character")
            ],
            body=instance.closing_text,
            category=NarrativeCategory.STORY,
            ooc_note=f"Mission ended (instance #{instance.pk}).",
            frame_tags={"roll_result": True},
        )

    transaction.on_commit(_send)


# ---------------------------------------------------------------------------
# #1036 — group (multi-participant) decision surface.
#
# Two-stage GROUP_VOTE: each participant PICKS their own option, then the party
# VOTES (any member, any surfaced option); plurality wins, ties random. JOINT
# collects picks only (everyone acts). Resolution fires when all have voted or
# the window (first pick + GROUP_VOTE_TIMEOUT_SECONDS) elapses — checked lazily
# on every access so correctness never waits on a background sweep.
# ---------------------------------------------------------------------------

PHASE_PICK = "pick"
PHASE_VOTE = "vote"

_ERR_VOTE_NOT_OPEN = "Voting hasn't opened yet — the party is still choosing."
_ERR_MUST_PICK_FIRST = "Submit your own pick before voting."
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


def _all_picked(instance: MissionInstance, node: MissionNode) -> bool:
    """True once every participant has a ballot (a stage-1 pick) OR a support declaration."""
    from world.missions.models import MissionSupportDeclaration  # noqa: PLC0415

    n_active = instance.participants.count()
    n_picked = MissionGroupBallot.objects.filter(instance=instance, node=node).count()
    n_supported = MissionSupportDeclaration.objects.filter(
        instance=instance, snapshot__node=node
    ).count()
    return n_active > 0 and (n_picked + n_supported) >= n_active


def _resolve_group_if_ready(
    instance: MissionInstance, node: MissionNode
) -> list[MissionDeedRecord] | None:
    """Resolve the group node if the party is done, or the window expired; else None.

    "Done" is mode-specific: GROUP_VOTE needs every participant to have *voted*
    (stage 2); JOINT has no vote stage, so it resolves once every participant has
    *picked*. The timeout backstops both.

    Paused instances short-circuit to None BEFORE ever calling
    ``resolve_group_node`` (#1899 whole-branch review). ``resolve_group_node``
    itself also returns ``[]`` when paused (for the cron sweep, which calls it
    directly and only cares "did anything resolve"), but ``[] is not None`` —
    every one of this module's five play-surface callers treats a non-None
    return as "the beat really resolved." Without this early return, a paused
    instance whose ballots satisfy the ready condition would fool the caller
    into telling the player the beat resolved, when the mission is actually
    frozen.
    """
    if instance.is_paused:
        return None
    ballots = MissionGroupBallot.objects.filter(instance=instance, node=node)
    if not ballots.exists():
        return None
    deadline = _group_window_deadline(instance, node)
    if deadline is not None and timezone.now() >= deadline:
        return resolve_group_node(instance, node)
    n_active = instance.participants.count()
    if n_active <= 0:
        return None
    if node.conflict_mode == ConflictMode.JOINT:
        from world.missions.models import MissionSupportDeclaration  # noqa: PLC0415

        n_ballots = ballots.count()
        n_supports = MissionSupportDeclaration.objects.filter(
            instance=instance, snapshot__node=node
        ).count()
        done = (n_ballots + n_supports) >= n_active
    else:
        done = ballots.filter(voted_option__isnull=False).count() >= n_active
    if done:
        return resolve_group_node(instance, node)
    return None


def _resolve_if_expired(
    instance: MissionInstance, node: MissionNode
) -> list[MissionDeedRecord] | None:
    """Resolve the group node only if its vote window has elapsed; else None.

    The cheap start-of-action check: a fresh pick/vote can't *complete* the round
    before it's even recorded, so the only reason to resolve up front is a window
    that already expired (someone returning after the party left). The full
    readiness check (``_resolve_group_if_ready``) runs after the write.

    Paused instances short-circuit to None first — see ``_resolve_group_if_ready``'s
    docstring for why this must happen before ``resolve_group_node`` is ever reached.
    """
    if instance.is_paused:
        return None
    deadline = _group_window_deadline(instance, node)
    if deadline is not None and timezone.now() >= deadline:
        return resolve_group_node(instance, node)
    return None


def _group_beat_view(
    instance: MissionInstance,
    node: MissionNode,
    *,
    presented: list[PresentedOption] | None = None,
    character: ObjectDB | None = None,
) -> GroupBeatView:
    """Compose the group beat: union option list + every ballot's pick/vote + support moves.

    Pass ``presented`` when the caller already built the group option list (e.g.
    ``submit_group_pick`` after locating the picked entry) to avoid a second
    per-participant fan-out. The ballots are fetched once and the deadline / phase
    derived from them in Python (no extra ``Min``/``count`` queries).

    Pass ``character`` to populate ``support_moves`` for that viewer (#2046).
    """
    if presented is None:
        presented = build_group_option_list(instance, node)
    ballots = list(
        MissionGroupBallot.objects.filter(instance=instance, node=node)
        .select_related("participant")
        .order_by("participant__pk")
    )
    n_active = instance.participants.count()
    ballot_states = tuple(
        GroupBallotState(
            participant_id=ballot.participant_id,
            character_name=_party_name(instance, ballot.participant),
            picked_option_id=ballot.picked_option_id,
            voted_option_id=ballot.voted_option_id,
        )
        for ballot in ballots
    )
    earliest = min((ballot.created_at for ballot in ballots), default=None)
    deadline = (
        earliest + timedelta(seconds=GROUP_VOTE_TIMEOUT_SECONDS) if earliest is not None else None
    )
    phase = PHASE_VOTE if (n_active > 0 and len(ballots) >= n_active) else PHASE_PICK

    # #2046: support moves for the viewing character + declared supports
    support_moves: tuple[SupportMove, ...] = ()
    if character is not None:
        from world.missions.services.support import support_moves_for  # noqa: PLC0415

        support_moves = tuple(support_moves_for(instance, node, character))
    declared_supports = _declared_supports_for(instance, node)

    return GroupBeatView(
        instance_id=instance.pk,
        node_key=node.key,
        flavor_text=node.flavor_text,
        conflict_mode=node.conflict_mode,
        phase=phase,
        options=_beat_options(instance, presented, character),
        ballots=ballot_states,
        expires_at=deadline.isoformat() if deadline is not None else None,
        is_paused=instance.is_paused,
        support_moves=support_moves,
        declared_supports=declared_supports,
        track=_track_view(instance, node),
    )


def _resolved_group_result(instance: MissionInstance, character: ObjectDB) -> GroupBeatResult:
    """Build the resolved-beat payload after a group node advances/terminates.

    The per-actor STORY/ambient narrative split was emitted inside
    ``resolve_group_node`` (#887); this builds the requesting character's
    ``ResolvedBeat``: their own deed's ``outcome_text`` if they acted, else a
    generic ambient line (they already received the stir). The instance
    position/status was updated in-place by ``resolve_group_node``.
    """
    is_terminal = instance.current_node_id is None
    story_text = _group_resolution_story_text(instance, character)
    resolved = ResolvedBeat(
        instance_id=instance.pk,
        outcome_name=None,
        story_text=story_text,
        is_terminal=is_terminal,
        next_beat=None if is_terminal else beat_for(instance, character),
        epilogue=instance.closing_text,
    )
    return GroupBeatResult(group_beat=None, resolved=resolved)


def _group_resolution_story_text(instance: MissionInstance, character: ObjectDB) -> str:
    """The requesting character's STORY prose after a group node resolves (#887).

    If they were an acting participant, their own deed's ``outcome_text``;
    otherwise a generic ambient line (non-actors received the source-ambiguous
    stir already).
    """
    # The run has moved on, so the step that resolved is the last deed's (#5686). A vote
    # writes one deed; only on a JOINT step did everyone act. Anything else a member did at
    # the node was an earlier round.
    newest_first = instance.deeds.order_by("-applied_at", "-pk")
    deed = newest_first.select_related("node").first()
    if deed is not None and deed.node.conflict_mode == ConflictMode.JOINT:
        deed = newest_first.filter(actor_id=character.pk, node_id=deed.node_id).first()
    if deed is None or deed.actor_id != character.pk:
        return f"The party's effort resolves. (Mission #{instance.pk}.)"
    authored = _authored_story_text(deed)
    if authored:
        return authored
    presented = build_group_option_list(instance, deed.node)
    own_presented = next(
        (p for p in presented if p.owner.pk == character.pk and p.option.pk == deed.option_id),
        None,
    )
    if own_presented is None:
        return f"The party's effort resolves. (Mission #{instance.pk}.)"
    return _story_text_for(own_presented, deed, instance.template.name)


def group_beat(instance: MissionInstance, character: ObjectDB) -> GroupBeatResult:
    """Present the group decision beat, resolving first if the window expired.

    A member who was not the last to vote asks after the run has ended, and is shown how
    it ended (#5686). A run that was abandoned has neither a beat nor a result.
    """
    participant_for(instance, character)
    if instance.status == MissionStatus.ABANDONED:
        return GroupBeatResult(group_beat=None, resolved=None)
    if instance.current_node_id is None:
        return _resolved_group_result(instance, character)
    node = _group_node(instance)
    if _resolve_if_expired(instance, node) is not None:
        return _resolved_group_result(instance, character)
    return GroupBeatResult(
        group_beat=_group_beat_view(instance, node, character=character), resolved=None
    )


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
    if _resolve_if_expired(instance, node) is not None:
        return _resolved_group_result(instance, character)
    presented = build_group_option_list(instance, node)
    entry = next(
        (
            presented_option
            for presented_option in presented
            if presented_option.option.pk == option_id
            and presented_option.owner.pk == character.pk
            and (presented_option.approach.pk if presented_option.approach else None) == approach_id
        ),
        None,
    )
    if entry is None:
        raise BeatActionError(_ERR_OPTION_NOT_LIVE)
    invocation = _invocation_request(character, entry, invoke)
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
    if _resolve_group_if_ready(instance, node) is not None:
        return _resolved_group_result(instance, character)
    # Reuse the option list already built above (the union doesn't change when a
    # pick is recorded) so the beat view doesn't re-run the per-participant fan-out.
    return GroupBeatResult(
        group_beat=_group_beat_view(instance, node, presented=presented), resolved=None
    )


def cast_group_vote(
    instance: MissionInstance,
    character: ObjectDB,
    *,
    option_id: int,
) -> GroupBeatResult:
    """Record ``character``'s stage-2 vote; auto-resolve when all have voted."""
    participant = participant_for(instance, character)
    node = _group_node(instance)
    if _resolve_if_expired(instance, node) is not None:
        return _resolved_group_result(instance, character)
    if not _all_picked(instance, node):
        raise BeatActionError(_ERR_VOTE_NOT_OPEN)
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
    ballot.voted_option_id = option_id
    ballot.save(update_fields=["voted_option"])
    if _resolve_group_if_ready(instance, node) is not None:
        return _resolved_group_result(instance, character)
    return GroupBeatResult(group_beat=_group_beat_view(instance, node), resolved=None)


def _declared_supports_for(
    instance: MissionInstance, node: MissionNode
) -> tuple[SupportDeclarationView, ...]:
    """All declared supports at this node, visible to the party (#2046)."""
    from world.missions.models import MissionSupportDeclaration  # noqa: PLC0415

    decls = MissionSupportDeclaration.objects.filter(
        instance=instance, snapshot__node=node
    ).select_related("participant__character", "outcome")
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
    resolved beat if the declaration completed the party).
    """
    from world.missions.services.support import declare_support  # noqa: PLC0415

    participant_for(instance, character)
    node = _group_node(instance)
    if _resolve_if_expired(instance, node) is not None:
        return _resolved_group_result(instance, character)
    declare_support(instance, character, source_kind=source_kind, source_id=source_id)
    if _resolve_group_if_ready(instance, node) is not None:
        return _resolved_group_result(instance, character)
    return GroupBeatResult(
        group_beat=_group_beat_view(instance, node, character=character), resolved=None
    )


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
