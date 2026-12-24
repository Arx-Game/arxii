"""Multi-person mission orchestration (Phase 4) — pure service functions.

A multi-person mission is *cooperative*: the receiver is the
contract-holder, the surfaced option list is the UNION of every
participant's single-participant Phase-3 option list (each entry already
owner-tagged), and when participants pick different options the node's
authored ``conflict_mode`` decides which option(s) actually resolve.

Two invariants this module enforces:

  * **Moral consequence follows the actor.** The deed ``actor`` is always
    the participant whose option actually performed. GROUP_VOTE resolves
    to ONE acting participant; JOINT runs every participant's own pick so
    each participant's per-act consequences attach to *their own*
    deed (Phase-3 ``resolve_option(actor=participant)`` already records
    that participant — no cross-attribution).
  * **Contractual consequence is the contract-holder's alone.** Phase 4
    only keeps the contract-holder identifiable (``contract_holder``);
    cooldown / NPC-standing / failure-penalty *application* is Phase 5+
    (standing lives on :class:`world.npc_services.models.NPCStanding`;
    the engine using it for contractual consequence application beyond
    cooldown is Phase 5b+).

This module owns NO check/consequence/routing math: it reuses the Phase-3
per-character option-presentation body (extracted as
``present_options_for_character`` — ``build_option_list``'s
single-participant behavior is unchanged) and Phase-3 ``resolve_option``
UNCHANGED (for the actual per-actor resolution). It only orchestrates
*which* participant/option resolves and, for JOINT, applies the single
combined routing decision via the Phase-3 routing/terminal helpers
(``_route_next_node`` / ``move_to_node`` / ``finish_run``) — never duplicating them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import random
from typing import TYPE_CHECKING, NamedTuple

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from world.missions.constants import (
    GROUP_VOTE_TIMEOUT_SECONDS,
    SUCCESS_TIER_LEVEL,
    ConflictMode,
    GroupAnswer,
    JointCombine,
)
from world.missions.models import MissionOptionRoute
from world.missions.services.resolution import (
    _current_room_profile,
    _route_next_node,
    finish_run,
    move_to_node,
    option_is_locally_live,
    present_options_for_character,
    resolve_option,
    tell_party_the_ending,
    tier_is_success,
)
from world.missions.services.rewards import emit_candidate_rewards
from world.missions.services.support import current_support_declarations
from world.missions.types import OptionRollReport, PresentedOption
from world.narrative.constants import NarrativeCategory
from world.narrative.services import emit_ambient_room_stir, send_narrative_message
from world.worship.types import InvocationRequest

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.mechanics.models import ChallengeApproach
    from world.missions.models import (
        MissionDeedRecord,
        MissionGroupBallot,
        MissionInstance,
        MissionNode,
        MissionOption,
        MissionParticipant,
    )


#: The phases of a group decision: everybody picks an option, then votes on the picks.
PHASE_PICK = "pick"
PHASE_VOTE = "vote"


#: What a player reads when staff wrote nothing for what the group came to.
GROUP_RESOLVED_TEXT = "The party's effort resolves."


def is_group_beat(instance: MissionInstance) -> bool:
    """Whether the run's current node is decided by several players together."""
    return instance.current_node_id is not None and instance.participants.count() > 1


@dataclass(frozen=True)
class GroupAnswers:
    """Who has answered a group beat, by participant id: the one owner of that rule (#5780).

    Help takes the place of the helper's pick and of their vote (ADR-0106). The beat's phase
    and both of its done tests (a vote's, a joint beat's) read this.
    """

    node: MissionNode
    members: frozenset[int]
    picked: frozenset[int]
    voted: frozenset[int]
    helped: frozenset[int]
    #: Help was given a whole answering window ago and nobody has picked since.
    pick_overdue: bool = False

    @property
    def all_picked(self) -> bool:
        """Everybody has picked or helped. A pick there must be, or there is nothing to do."""
        return bool(self.picked) and self.members <= self.picked | self.helped

    @property
    def phase(self) -> str:
        """``PHASE_VOTE`` once everybody has answered a node the group votes on."""
        joint = self.node.conflict_mode == ConflictMode.JOINT
        return PHASE_VOTE if self.all_picked and not joint else PHASE_PICK

    @property
    def is_done(self) -> bool:
        """The beat waits for nobody: a joint beat after the picks, a vote after the votes."""
        if self.phase == PHASE_PICK:
            return self.all_picked
        return self.members <= self.voted | self.helped

    def answer_of(self, participant_id: int) -> GroupAnswer:
        """What this player has done at this visit of the beat."""
        if participant_id in self.helped:
            return GroupAnswer.HELPED
        if participant_id in self.voted:
            return GroupAnswer.VOTED
        if participant_id in self.picked:
            return GroupAnswer.PICKED
        return GroupAnswer.NONE

    def asks(self, participant_id: int) -> bool:
        """Whether this player is asked to pick or vote: not once they have helped (#5786).

        A pick there must be, because the window that ends a beat opens with the first one. So
        while nobody has picked, a helper is asked again once everybody has helped, or once
        the others have had a whole window to pick (``pick_overdue``).
        """
        return participant_id not in self.helped or (
            not self.picked and (self.pick_overdue or self.members <= self.helped)
        )

    def takes_help_from(self, participant_id: int) -> bool:
        """Whether this player can still help: once each, up to the beat's own limit."""
        return participant_id not in self.helped and len(self.helped) < self.node.max_support


def group_answers(instance: MissionInstance, node: MissionNode) -> GroupAnswers:
    """Read who has picked, voted and helped at this visit of ``node``."""
    ballots = instance.group_ballots.filter(node=node).values_list(
        "participant_id", "voted_option_id"
    )
    help_given = dict(
        current_support_declarations(instance, node).values_list("participant_id", "created_at")
    )
    window_start = timezone.now() - timedelta(seconds=GROUP_VOTE_TIMEOUT_SECONDS)
    return GroupAnswers(
        node=node,
        members=frozenset(instance.participants.values_list("pk", flat=True)),
        picked=frozenset(participant_id for participant_id, _ in ballots),
        voted=frozenset(participant_id for participant_id, voted in ballots if voted is not None),
        helped=frozenset(help_given),
        pick_overdue=not ballots and any(given <= window_start for given in help_given.values()),
    )


class JointResolution(NamedTuple):
    """What a JOINT node came to: each player's deed, and the text of the route they took."""

    deeds: list[MissionDeedRecord]
    route_text: str


class RolledPick(NamedTuple):
    """One participant's resolved pick and what it rolled."""

    participant: MissionParticipant
    option: MissionOption
    report: OptionRollReport


def _banked_easing_for_node(instance: MissionInstance, node: MissionNode) -> int:
    """Sum all banked easing declarations for this node entry (#2046)."""
    return (
        current_support_declarations(instance, node).aggregate(total=Sum("easing_banked"))["total"]
        or 0
    )


def contract_holder(instance: MissionInstance) -> MissionParticipant:
    """Return the instance's single contract-holding participant.

    Exactly one participant per instance is the contract holder (enforced
    by ``MissionParticipant.clean``). Phase 4 does NOT apply the
    contract-holder-scoped contractual consequences (cooldown,
    giver-standing, failure penalty) — those are Phase 5; this helper only
    keeps the holder identifiable.
    """
    return instance.participants.get(is_contract_holder=True)


def build_group_option_list(
    instance: MissionInstance,
    node: MissionNode,
) -> list[PresentedOption]:
    """Union of every participant's Phase-3 option list at ``node``.

    For each participant ``p`` (ordered by participant pk for a stable,
    deterministic result), the participant's Phase-3 per-viewer option
    list is appended verbatim; each ``PresentedOption.owner`` is already
    that participant's character (Phase 3 sets it). The merge is purely
    additive — players still pick; conflicting picks are arbitrated later
    by :func:`resolve_group_node` (GROUP_VOTE tally / JOINT combine).

    The location conjunct (#885/#887) is applied **per participant**: each
    participant only sees options live where *their* character currently stands
    (mirroring the solo ``build_option_list`` — ANYWHERE always live, ANCHOR/
    ROOMS/INSTANCE gated on the participant's room). A node with the default
    ANYWHERE mode surfaces every option to everyone, unchanged.

    The node's options are fetched ONCE and reused across every participant, so
    the union does NOT re-issue the options query per participant. Phase-3
    ``build_option_list``'s single-participant behavior is unchanged (it
    delegates to the same extracted helper + conjunct).
    """
    # select_related("challenge") + prefetch "locations" so neither the
    # CHALLENGE-branch FK walk (in present_options_for_character) nor the
    # location conjunct's per-option ``locations`` M2M fires a query per option
    # per participant — the options list is built once and reused.
    options = list(
        node.options.select_related("challenge")
        .prefetch_related("locations")  # noqa: PREFETCH_STRING
        .order_by("order", "pk")
    )

    participants = instance.participants.all().order_by("pk")
    presented: list[PresentedOption] = []
    for participant in participants:
        here = _current_room_profile(participant.character.character)
        local = [opt for opt in options if option_is_locally_live(opt, node, instance, here)]
        presented.extend(present_options_for_character(participant.character.character, local))
    return presented


def resolve_group_node(
    instance: MissionInstance,
    node: MissionNode,
    *,
    stories: dict[int, str] | None = None,
    reader: ObjectDB | None = None,
) -> list[MissionDeedRecord]:
    """Resolve a group ``node`` from its collected ``MissionGroupBallot`` rows (#1036).

    GROUP_VOTE — winner = plurality of the stage-2 votes (falling back to the
    stage-1 picks when nobody voted), ties broken at random; it resolves ONCE
    via the Phase-3 path as a *picker* of the winning option (holder preferred),
    so moral consequence follows the actor.
    JOINT — every participant's own pick resolves in parallel; the combined
    result routes once.

    ``stories``, when given, is filled with the text each participant was told, by character
    id, for a caller that answers one of them. ``reader`` is the character that caller
    answers with the closing text, if this ends the run: ``tell_party_the_ending`` sends it to
    the others.

    Ballots are deleted after resolution. Returns the resulting deeds; an empty
    list when no ballots exist (nothing to resolve) OR when ``instance`` is
    paused (#1899) — a disconnect-pause freezes group resolution too, and this
    is the single choke point both the lazy on-access path
    (``_resolve_group_if_ready``) and the cron backstop sweep
    (``resolve_expired_group_votes``) call into, so gating here covers both
    callers rather than just one.
    """
    if instance.is_paused:
        return []

    from world.missions.models import MissionGroupBallot  # noqa: PLC0415

    ballots = list(
        MissionGroupBallot.objects.filter(instance=instance, node=node).select_related(
            "participant", "picked_option", "picked_approach", "voted_option", "invoke_being"
        )
    )
    if not ballots:
        return []
    invocations = _ballot_invocations(ballots)
    # Resolution + ballot cleanup are one atomic unit: ``resolve_option`` always
    # creates a fresh (non-idempotent) deed, so a mid-resolution raise must roll
    # back any partial deeds rather than leave the node wedged with stale ballots
    # that a retry would double-resolve.
    reports: list[RolledPick] = []
    route_text = ""
    with transaction.atomic():
        presented = build_group_option_list(instance, node)
        easing = _banked_easing_for_node(instance, node)
        if node.conflict_mode == ConflictMode.JOINT:
            picks = {ballot.participant: ballot.picked_option for ballot in ballots}
            attempts = tuple(sorted(picks.items(), key=lambda item: item[0].pk))
            deeds, route_text = _resolve_joint(
                instance,
                node,
                presented,
                attempts,
                _picked_approaches(ballots),
                extra_modifiers=easing,
                invocations=invocations,
                reports=reports,
            )
        else:
            option, actor = _tally_group_winner(ballots)
            deeds = _resolve_single_winner(
                instance,
                node,
                presented,
                option,
                actor,
                _picked_approaches(ballots).get(actor.pk),
                extra_modifiers=easing,
                invocation=invocations.get(actor.pk),
                reports=reports,
            )
        MissionGroupBallot.objects.filter(instance=instance, node=node).delete()
    # Everybody's STORY + ambient stir (#887, #5780). Emitted OUTSIDE the atomic block
    # so narrative side-effects don't roll back with a partial-resolution retry;
    # both the play surface and the cron sweep (``resolve_expired_group_votes``)
    # reach here, so timed-out resolutions emit the same prose.
    told = _tell_party_the_story(instance, presented, deeds, route_text)
    if stories is not None:
        stories.update(told)
    _tell_party_the_rolls(instance, presented, reports)
    tell_party_the_ending(instance, reader=reader)
    return deeds


def _tell_party_the_rolls(
    instance: MissionInstance,
    presented: list[PresentedOption],
    reports: list[RolledPick],
) -> None:
    """On commit, tell every participant the check line of each option roll the node made.

    A group option's roll writes no Interaction and has no single response to ride (the cron
    sweep resolves a timed-out node with nobody asking), so each rolled option's line goes to
    every participant as a story message, in the order rolled, naming the roller by the face
    they present now. An option that rolled nothing has no line.
    """
    from world.checks.serializers import rolled_check_line  # noqa: PLC0415
    from world.checks.text import check_line_text  # noqa: PLC0415
    from world.missions.services.invocation import option_rolls_check  # noqa: PLC0415

    lines: list[str] = []
    for pick in reports:
        entry = next(
            (
                p
                for p in presented
                if p.owner.pk == pick.participant.character_id and p.option.pk == pick.option.pk
            ),
            None,
        )
        if pick.report.check_result is None or entry is None or not option_rolls_check(entry):
            continue
        line = rolled_check_line(pick.report.check_result, pick.participant.character)
        lines.append(check_line_text(line, who=line["roller_name"]))
    if not lines:
        return

    def _send() -> None:
        recipients = [
            member.character for member in instance.participants.select_related("character")
        ]
        for text in lines:
            send_narrative_message(
                recipients=recipients,
                body=text,
                category=NarrativeCategory.STORY,
                ooc_note=f"Mission group roll (instance #{instance.pk}).",
                frame_tags={"roll_result": True},
            )

    transaction.on_commit(_send)


def _ballot_invocations(ballots: list[MissionGroupBallot]) -> dict[int, InvocationRequest]:
    """Each ballot's stored Call on favor choice (#4333), keyed by participant pk."""
    return {
        ballot.participant_id: InvocationRequest(
            being=ballot.invoke_being, player_line=ballot.invoke_line
        )
        for ballot in ballots
        if ballot.invoke_being is not None
    }


def _picked_approaches(ballots: list[MissionGroupBallot]) -> dict[int, ChallengeApproach]:
    """The approach each participant's pick named, by participant pk; authored picks have none."""
    return {
        ballot.participant_id: ballot.picked_approach
        for ballot in ballots
        if ballot.picked_approach is not None
    }


def _tell_party_the_story(
    instance: MissionInstance,
    presented: list[PresentedOption],
    deeds: list[MissionDeedRecord],
    route_text: str,
) -> dict[int, str]:
    """Tell every participant what just happened, and stir the room (#887, #5780).

    On a vote everybody reads the one deed's text. On a node that everybody plays, whoever
    acted reads the text of their own deed and then ``route_text``, what the group came to:
    one player can fail while the group succeeds. Whoever helped reads ``route_text``.
    Returns the text each was told, by character id. Bystanders in the anchor room get the
    source-ambiguous stir; a run with no anchor room stirs nothing.
    """
    from world.missions.services.play import (  # noqa: PLC0415
        _story_text_for,
        authored_text_for,
    )

    presented_by_owner_option = {(p.owner.pk, p.option.pk): p for p in presented}
    joint = deeds[0].node.conflict_mode == ConflictMode.JOINT
    own_texts: dict[int, str] = {}
    for deed in deeds:
        # A player who has walked away since their pick has no live entry: the text needs none.
        entry = presented_by_owner_option.get((deed.actor_id, deed.option_id)) or PresentedOption(
            option=deed.option,
            kind=deed.option.option_kind,
            check_type=None,
            base_risk=0,
            ic_framing=deed.option.authored_ic_framing,
            owner=deed.actor.character,
        )
        text = _story_text_for(entry, deed, instance.template.name)
        if joint and route_text:
            text = "\n\n".join(dict.fromkeys(filter(None, (authored_text_for(deed), route_text))))
        own_texts[deed.actor_id] = text
    group_text = route_text or GROUP_RESOLVED_TEXT if joint else own_texts[deeds[0].actor_id]

    told: dict[int, str] = {}
    listeners: dict[str, list[CharacterSheet]] = {}
    for member in instance.participants.select_related("character").order_by("pk"):
        text = own_texts.get(member.character_id, group_text)
        told[member.character_id] = text
        listeners.setdefault(text, []).append(member.character)
    for text, sheets in listeners.items():
        send_narrative_message(
            recipients=sheets,
            body=text,
            category=NarrativeCategory.STORY,
            ooc_note=f"Mission group beat resolved (instance #{instance.pk}).",
            frame_tags={"roll_result": True, "missions_changed": True},
        )
    anchor_room = instance.anchor_room
    if anchor_room is not None:
        emit_ambient_room_stir(anchor_room.objectdb)
    return told


def _tally_group_winner(
    ballots: list[MissionGroupBallot],
) -> tuple[MissionOption, MissionParticipant]:
    """The GROUP_VOTE winning option + acting participant from the ballots.

    Winner = plurality of cast votes (``voted_option``); when nobody voted, fall
    back to the stage-1 picks. Ties break uniformly at random (the COINFLIP
    element folded in). The actor is a *picker* of the winning option — the
    contract holder when they picked it, else the lowest-pk picker. Votes choose
    the option; picks choose who can actually perform it.

    Votes are filtered to options still *surfaced* (currently picked by someone)
    at tally time — a participant can re-pick after others voted for their old
    option, which would otherwise leave a vote-winner with no picker. This keeps
    the winner always pickable (``pickers`` is never empty).
    """
    surfaced = {ballot.picked_option_id for ballot in ballots}
    voted = [
        ballot.voted_option
        for ballot in ballots
        if ballot.voted_option_id is not None and ballot.voted_option_id in surfaced
    ]
    tally = voted or [ballot.picked_option for ballot in ballots]
    counts: dict[int, int] = {}
    by_pk: dict[int, MissionOption] = {}
    for option in tally:
        counts[option.pk] = counts.get(option.pk, 0) + 1
        by_pk[option.pk] = option
    top = max(counts.values())
    tied = [by_pk[pk] for pk in sorted(counts) if counts[pk] == top]
    winner = tied[0] if len(tied) == 1 else random.choice(tied)  # noqa: S311

    return winner, _performing_ballot(ballots, winner.pk).participant


def _performing_ballot(ballots: list[MissionGroupBallot], option_id: int) -> MissionGroupBallot:
    """The pick that is acted on if ``option_id`` wins: the contract holder's, when they
    picked it, else the lowest-pk picker's. ``ballots`` holds at least one pick of it."""
    pickers = sorted(
        (ballot for ballot in ballots if ballot.picked_option_id == option_id),
        key=lambda ballot: ballot.participant_id,
    )
    return next((b for b in pickers if b.participant.is_contract_holder), pickers[0])


def picked_options(ballots: list[MissionGroupBallot]) -> list[PresentedOption]:
    """The options the group votes on: each one that somebody picked, once (#5780).

    An entry is the pick that is acted on if the option wins (``_performing_ballot``), so its
    check card is the check that will roll. A pick stands wherever its player has gone since.
    """
    picked = {ballot.picked_option_id: ballot.picked_option for ballot in ballots}
    return [
        _presented_pick(_performing_ballot(ballots, option.pk))
        for option in sorted(picked.values(), key=lambda option: (option.order, option.pk))
    ]


def _presented_pick(ballot: MissionGroupBallot) -> PresentedOption:
    """``ballot``'s pick as its player sees it, or as staff wrote it if they no longer do."""
    option, approach = ballot.picked_option, ballot.picked_approach
    character = ballot.participant.character.character
    for entry in present_options_for_character(character, [option]):
        if entry.approach == approach:
            return entry
    return PresentedOption(
        option=option,
        kind=option.option_kind,
        check_type=approach.check_type if approach is not None else option.authored_check_type,
        base_risk=option.authored_base_risk if approach is None else 0,
        ic_framing=approach.display_name if approach is not None else option.authored_ic_framing,
        owner=character,
        approach=approach,
    )


def _approach_for_pick(
    presented: list[PresentedOption],
    participant: MissionParticipant,
    option: MissionOption,
    picked: ChallengeApproach | None,
) -> ChallengeApproach | None:
    """The ``ChallengeApproach`` ``participant``'s pick of ``option`` uses.

    The one they ``picked``, while it is still open to them; else the first that is, from
    the already-built group option list. AUTHORED picks carry no approach (None).
    """
    live = [
        entry.approach
        for entry in presented
        if entry.option.pk == option.pk and entry.owner.pk == participant.character_id
    ]
    if picked in live:
        return picked
    return live[0] if live else None


def _is_success_tier(deed: MissionDeedRecord) -> bool:
    """True iff the deed's resolved outcome is at the success tier.

    Delegates to ``resolution.tier_is_success`` (#3568) - the same
    ``CheckOutcome.success_level`` classification ``conditions``/``vitals``/
    ``combat`` use. A BRANCH deed has ``outcome is None`` (no dice) and is
    not a dice success.
    """
    return tier_is_success(deed.outcome)


def _joint_combined_success(
    node: MissionNode,
    deeds: list[MissionDeedRecord],
) -> bool:
    """Combine per-participant deeds per the node's ``joint_combine``.

    ANY — at least one attempt at the success tier; ALL — every attempt;
    COUNT — at least ``node.joint_count`` attempts.
    """
    successes = sum(1 for deed in deeds if _is_success_tier(deed))
    if node.joint_combine == JointCombine.ANY:
        return successes >= 1
    if node.joint_combine == JointCombine.ALL:
        return successes == len(deeds)
    # JointCombine.COUNT — joint_count is required by MissionNode.clean.
    return successes >= node.joint_count


def _combined_route(
    holder_option: MissionOption,
    combined_success: bool,
) -> MissionOptionRoute:
    """The single route the combined JOINT result takes.

    Routing is computed ONCE from the boolean combined result against the
    contract-holder pick's authored route-set. The boolean is mapped to a
    route by the SAME ``CheckOutcome.success_level`` classification used
    everywhere else (no new success predicate): a combined success takes
    the holder-option route whose outcome tier is at the success tier
    (highest ``success_level``); a combined failure takes the route whose
    tier is below it (lowest ``success_level``). Ties on level break by
    route pk for determinism. A BRANCH-style null-tier route is never a
    JOINT routing target (JOINT nodes resolve CHECK picks).
    """
    routes = list(
        MissionOptionRoute.objects.filter(
            option=holder_option,
            outcome_tier__isnull=False,
        ).select_related("outcome_tier")
    )
    if not routes:
        msg = (
            f"JOINT contract-holder option {holder_option.pk} has no "
            f"outcome-tier routes — route-set incompleteness (graph-level "
            f"authoring error)."
        )
        raise ValueError(msg)

    success_routes = [r for r in routes if int(r.outcome_tier.success_level) >= SUCCESS_TIER_LEVEL]
    fail_routes = [r for r in routes if int(r.outcome_tier.success_level) < SUCCESS_TIER_LEVEL]
    pool = success_routes if combined_success else fail_routes
    if not pool:
        msg = (
            f"JOINT contract-holder option {holder_option.pk} has no "
            f"{'success' if combined_success else 'failure'}-tier route for "
            f"the combined result — route-set incompleteness."
        )
        raise ValueError(msg)

    # Representative tier: best success / worst failure, then route pk.
    pool.sort(
        key=lambda r: (int(r.outcome_tier.success_level), r.pk),
        reverse=combined_success,
    )
    return pool[0]


def _resolve_single_winner(  # noqa: PLR0913
    instance: MissionInstance,
    node: MissionNode,
    presented: list[PresentedOption],
    option: MissionOption,
    actor: MissionParticipant,
    picked_approach: ChallengeApproach | None,
    *,
    extra_modifiers: int = 0,
    invocation: InvocationRequest | None = None,
    reports: list[RolledPick] | None = None,
) -> list[MissionDeedRecord]:
    """Resolve ONE winning option once, as ``actor`` (the GROUP_VOTE path).

    ``invocation`` is the actor's own ballot's Call on favor choice (#4333); a
    losing picker's invocation never rolls.

    Phase-3 ``resolve_option`` performs the check, applies the route
    consequence, and advances/terminates the run — we reimplement none of it.
    Moral consequence follows ``actor`` (a picker of the winning option).
    """
    approach = _approach_for_pick(presented, actor, option, picked_approach)
    report = OptionRollReport()
    deed = resolve_option(
        instance,
        node,
        option,
        actor,
        chosen_approach=approach,
        extra_modifiers=extra_modifiers,
        invocation=invocation,
        roll_report=report,
    )
    if reports is not None:
        reports.append(RolledPick(actor, option, report))
    return [deed]


def _resolve_joint(  # noqa: PLR0913 - the per-participant invocations ride with the attempts
    instance: MissionInstance,
    node: MissionNode,
    presented: list[PresentedOption],
    attempts: tuple[tuple[MissionParticipant, MissionOption], ...],
    picked_approaches: dict[int, ChallengeApproach],
    *,
    extra_modifiers: int = 0,
    invocations: dict[int, InvocationRequest] | None = None,
    reports: list[RolledPick] | None = None,
) -> JointResolution:
    """JOINT: every participant runs their OWN pick; combined result routes once.

    Each ``resolve_option(actor=participant)`` records that participant's deed
    and applies their own check + per-act consequences (no cross-attribution).
    The combined success (per ``joint_combine``/``joint_count``) drives a single
    routing/terminal decision against the contract holder's pick route-set.

    Phase 4 does NOT apply contractual consequences (cooldown, giver-standing,
    failure penalty) — those are contract-holder-scoped and applied in Phase 5.

    ``attempts`` is the (participant, option) set, ordered by participant pk.
    """
    # JOINT: run every participant's own pick via Phase-3 resolve_option
    # in the routing-free mode (advance=False — Phase-5a I-1). Each call
    # records that participant as the deed actor and applies that
    # participant's own check + per-act consequences — per-actor
    # moral consequence is correct by construction (no cross-attribution).
    # Crucially, NO per-attempt routing or terminal write touches the
    # instance: the only thing that routes/terminates is the combined
    # decision computed below. This is the primitive Phase 5b needs because
    # reward-line / contractual side effects can no longer be neutralized
    # by an "overwrite" trick.
    holder = contract_holder(instance)
    attempt_option: dict[int, MissionOption] = {}
    deeds: list[MissionDeedRecord] = []
    for participant, option in attempts:
        attempt_option[participant.pk] = option
        approach = _approach_for_pick(
            presented, participant, option, picked_approaches.get(participant.pk)
        )
        report = OptionRollReport()
        deeds.append(
            resolve_option(
                instance,
                node,
                option,
                participant,
                chosen_approach=approach,
                advance=False,
                extra_modifiers=extra_modifiers,
                # #4333: each participant's own Call on favor lands on their own check.
                invocation=(invocations or {}).get(participant.pk),
                roll_report=report,
            )
        )
        if reports is not None:
            reports.append(RolledPick(participant, option, report))

    # The combined decision routes through one anchor participant's option
    # route-set. Normally that's the contract holder; on a timeout/partial
    # where the holder never picked, fall back to the lowest-pk attempt so the
    # node still resolves rather than raising (#1036). ``attempts`` is non-empty.
    anchor = holder if holder.pk in attempt_option else attempts[0][0]
    anchor_option = attempt_option[anchor.pk]

    # ROUTE ONCE based on the COMBINED result. _combined_route maps the
    # boolean to the anchor pick's authored route via the same
    # CheckOutcome.success_level classification; _route_next_node /
    # move_to_node / finish_run are the Phase-3 routing/terminal helpers reused
    # verbatim (not duplicated). DESIGN: JOINT nodes route by combined
    # success/failure BUCKET (best success-tier route / worst failure-tier
    # route), NOT per rolled tier — authors must author JOINT route-sets
    # accordingly. Per-attempt resolve_option calls used ``advance=False``, so
    # the instance position/status was never touched mid-loop.
    combined_success = _joint_combined_success(node, deeds)
    route = _combined_route(anchor_option, combined_success)
    next_node, candidate = _route_next_node(route)
    anchor_deed = next(d for d in deeds if d.actor_id == anchor.character_id)
    if candidate is not None:
        # #941: record the fired random-set candidate on the anchor deed and
        # emit its reward bundle once (on selection, like the solo path).
        anchor_deed.route_candidate = candidate
        anchor_deed.save(update_fields=["route_candidate"])
        emit_candidate_rewards(instance, candidate, anchor_deed)
    if next_node is None:
        # The ending is given ONCE, on the anchor's deed.
        finish_run(instance, route=route, option=anchor_option, deed=anchor_deed)
    else:
        move_to_node(instance, next_node)

    route_text = (candidate.outcome_text if candidate is not None else "") or route.outcome_text
    return JointResolution(deeds, route_text)
