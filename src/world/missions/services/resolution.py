"""Mission resolution engine (Phase 3) — pure service functions.

This module is the runtime that walks a :class:`MissionInstance` through its
authored graph. It owns NO new check/consequence math: it reuses
``world.checks.perform_check`` for the dice and
``world.mechanics.effect_handlers.apply_all_effects`` for the effects (route
consequences are plain ``Consequence`` rows, never ``WeightedConsequence`` -
the one thing ``world.checks.consequence_resolution.apply_resolution``
unwraps, so this module calls ``apply_all_effects`` directly), mirroring
``world.mechanics.challenge_resolution`` (notably its ``_select_consequence``
synthetic-fallback pattern).

Phase 3 is SINGLE-participant: ``viewer``/``actor`` is the one acting
participant. Multi-participant union/arbitration is Phase 4.

STORED-BUT-UNCONSUMED INVENTORY (Phase B end-of-batch-2 — kept as a
historical checklist; each entry below is now WIRED, most by #941):

  * ``MissionGiverOffering.requirements_override`` (B2) —
    ``services.availability.offer_missions`` reads only the template's
    ``availability_rule`` today; Phase D AND-composes the override.
  * ``MissionOptionRouteCandidate.consequence`` (B4) — WIRED by #941:
    ``_select_route_consequence`` checks the fired candidate's override
    first (``candidate.consequence_id``) before falling back to the
    route's consequence.
  * ``MissionOptionRouteCandidate.outcome_text`` (B4) — WIRED by #941:
    ``services.play._story_text_for`` returns the fired candidate's
    ``outcome_text`` when set, before the route's own outcome_text.
  * ``MissionOptionRouteReward.candidate`` (B4 polymorphic parent) —
    WIRED by #941: :func:`world.missions.services.rewards.emit_candidate_rewards`
    (called from ``_resolve_check``/``_resolve_branch`` in this module,
    right after a random-set candidate is chosen) walks the fired
    candidate's own ``reward_templates`` — a candidate always advances,
    so this fires on selection rather than at the route's terminal gate.
  * ``MissionNode.flavor_text`` (B6) — WIRED by #885: surfaced as the
    beat card's framing via ``services.play.beat_for``.
  * ``MissionOptionRoute.outcome_text`` (B6) — WIRED by #885: the actor's
    STORY prose on tier roll via ``services.play._story_text_for``
    (PLACEHOLDER template fallback when unauthored).

The only entry left genuinely unconsumed is ``MissionGiverOffering.requirements_override``
(B2); everything else on this list has a live caller today.

Design invariants honored here:
  * difficulty for an AUTHORED CHECK is the option's ``difficulty_word`` read at
    the mission's level (``mission_level``, #5405), or the fulfilled OrgTask's own
    number; for a CHALLENGE CHECK it is the challenge's ``severity`` (design §8.4
    Q4). ``base_risk`` is the surfaced "Risk" axis, never the DC.
  * a route's authored ``consequence`` is applied when set, with or without dice
    (``_apply_route_consequence``); otherwise a
    synthetic UNSAVED fallback ``Consequence`` is built so
    ``apply_all_effects`` is still called uniformly (and returns [] for the
    unsaved row — mirrors ``challenge_resolution._select_consequence``).
  * M1: never trust a possibly-stale cached ``instance.current_node``; engine
    functions operate on the ``node`` argument and write (not read) the FK.
  * Phase 5b.0: TERMINAL routes (next_node is None) emit
    :class:`MissionDeedRewardLine` rows from
    :class:`MissionOptionRouteReward` templates on the route via
    :func:`emit_terminal_rewards`. Non-terminal routes still emit no
    reward lines; a terminal route with no authored reward templates
    likewise emits zero lines (returns an empty list).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from evennia_extensions.models import RoomProfile
from world.areas.services import area_subtree_pks
from world.checks.consequence_resolution import deal_outcome_lethal_hit
from world.checks.gm_words import gm_word_difficulty
from world.checks.models import Consequence
from world.checks.outcome_tiers import nearest_tier_row
from world.checks.outcome_utils import select_weighted
from world.checks.services import compute_obstacle_rating, difficulty_points, perform_check
from world.checks.theater import deliver_wheel
from world.checks.types import CheckResult, ResolutionContext
from world.covenants.mentorship import effective_combat_level
from world.magic.constants import KindlingActKind
from world.mechanics.effect_handlers import apply_all_effects
from world.mechanics.technique_casts import cast_for_roll, cast_link_points
from world.missions.constants import MissionStatus, NodeLocationMode, OptionKind, OptionSource
from world.missions.models import (
    MissionDeedRecord,
    MissionNodeSnapshot,
    MissionOptionRoute,
    MissionOptionRouteCandidate,
    MissionTrackProgress,
)
from world.missions.services._situation import mission_situation_ctx
from world.missions.services.beat import beat_outcome_for_route, on_mission_complete_for_beat
from world.missions.services.challenge_options import (
    challenge_options_for_character,
    technique_to_cast,
)
from world.missions.services.renown_emission import emit_terminal_renown_awards
from world.missions.services.rewards import emit_candidate_rewards, emit_terminal_rewards
from world.missions.types import PresentedOption
from world.narrative.constants import NarrativeCategory
from world.narrative.services import send_narrative_message
from world.predicates.describe import describe_leaf
from world.predicates.predicates import CharacterPredicateContext, matched_leaves
from world.traits.constants import LIFTED_OUTCOME_LEVELS
from world.traits.models import CheckOutcome

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import RoomProfile
    from world.areas.models import Area
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.mechanics.models import ChallengeApproach
    from world.mechanics.types import AppliedEffect
    from world.missions.models import (
        MissionInstance,
        MissionNode,
        MissionOption,
        MissionParticipant,
        MissionTemplate,
    )
    from world.missions.types import OptionRollReport
    from world.quirks.types import CheckContext, OpenedCheckContext
    from world.scenes.models import Scene
    from world.stories.constants import BeatOutcome
    from world.tasking.models import OrgTask
    from world.worship.types import InvocationOutcome, InvocationRequest

_ERR_CHECK_NO_TYPE = (
    "OptionKind.CHECK option {option_pk} has no authored_check_type — "
    "authoring/configuration error."
)
_ERR_CHALLENGE_NO_APPROACH = (
    "CHALLENGE option {option_pk} resolved without a chosen approach — the "
    "caller must pass the ChallengeApproach the player picked."
)
_ERR_CHALLENGE_NO_CHALLENGE = (
    "CHALLENGE option {option_pk} has no challenge — clean() should forbid "
    "this; the row is corrupt."
)
_ERR_NO_OUTCOME_TIERS = "Cannot synthesize an auto-success result: no CheckOutcome tiers exist."

SUCCESS_LEVEL = 1


def tier_is_success(outcome: CheckOutcome | None) -> bool:
    """True when a resolved tier counts as a success (success_level >= 1) (#3568)."""
    return outcome is not None and int(outcome.success_level) >= SUCCESS_LEVEL


def build_option_list(
    instance: MissionInstance,
    node: MissionNode,
    viewer: MissionParticipant,
) -> list[PresentedOption]:
    """Surface the options the acting ``viewer`` can take at ``node``.

    For each :class:`MissionOption` on ``node``:

      * Location conjunct first (#885) — the option must be live where the
        viewer's character currently stands (per-option ``locations``
        override → node ``location_mode`` default → ANCHOR/ANYWHERE). One
        eligibility rule: location ∧ visibility predicate; an option that
        fails either simply isn't surfaced (never greyed out).
      * CHALLENGE source — fans out via
        :func:`~world.missions.services.challenge_options.challenge_options_for_character`
        over the option's attached challenge's qualifying approaches.
      * AUTHORED source — included iff its ``visibility_rule`` predicate
        passes for the viewer's character.

    Merge is additive (no arbitration — the player picks later). Order is
    deterministic: option ``order``, then approach pk for fanned-out
    CHALLENGE entries.

    A group's beat shows each participant this same list while they pick (#887, #5780).
    """
    # select_related("challenge") so the CHALLENGE-branch FK walk in
    # present_options_for_character doesn't fire one query per option.
    # prefetch_related("locations") so the location conjunct doesn't fire
    # one M2M query per option.
    options = (
        node.options.select_related("challenge")
        .prefetch_related(
            "locations"  # noqa: PREFETCH_STRING
        )
        .order_by("order", "pk")
    )
    here = _current_room_profile(viewer.character.character)
    home_id = viewer.character.current_residence_id
    local = [opt for opt in options if option_is_locally_live(opt, node, instance, here, home_id)]
    return present_options_for_character(viewer.character.character, local)


def _current_room_profile(character: ObjectDB) -> RoomProfile | None:
    """The RoomProfile where ``character`` stands, or None."""
    location = character.location
    if location is None:
        return None
    try:
        return location.room_profile
    except RoomProfile.DoesNotExist:
        return None


def option_is_locally_live(
    option: MissionOption,
    node: MissionNode,
    instance: MissionInstance,
    current_room_profile: RoomProfile | None,
    home_id: int | None = None,
) -> bool:
    """The location conjunct of option eligibility (#885, #888).

    Resolution order: the option's own ``locations`` set (non-empty =
    override — live only in those rooms), else the node's
    ``location_mode``: ANYWHERE → always live; ANCHOR → live only in the
    instance's grant-time ``anchor_room`` (a placeless grant never fires
    ANCHOR options); ROOMS → live in the node's authored ``locations``;
    AREA → live in any room whose area is the node's ``target_area`` or a
    descendant of it; INSTANCE → live only inside the room this run
    spawned; nowhere before. HOME → live in the acting character's home
    (``home_id``), or in the node's ``locations`` when they have none.
    """
    override_ids = [room.pk for room in option.locations.all()]
    if override_ids:
        return current_room_profile is not None and current_room_profile.pk in override_ids

    profile_pk = current_room_profile.pk if current_room_profile is not None else None
    if node.location_mode == NodeLocationMode.ANYWHERE:
        return True
    if node.location_mode == NodeLocationMode.ANCHOR:
        return profile_pk is not None and profile_pk == instance.anchor_room_id
    if node.location_mode == NodeLocationMode.INSTANCE:
        # #886: live only inside the room this run spawned; nowhere before.
        return profile_pk is not None and profile_pk == instance.spawned_room_id
    if node.location_mode == NodeLocationMode.AREA:
        return (
            node.target_area_id is not None
            and current_room_profile is not None
            and current_room_profile.area_id in area_subtree_pks(node.target_area)
        )
    if node.location_mode == NodeLocationMode.HOME and home_id is not None:
        return profile_pk == home_id
    # NodeLocationMode.ROOMS, and HOME for a character with no home
    return profile_pk is not None and any(room.pk == profile_pk for room in node.locations.all())


def present_options_for_character(
    character: ObjectDB,
    options: Iterable[MissionOption],
) -> list[PresentedOption]:
    """Present an already-ordered ``options`` iterable for one character.

    The body of :func:`build_option_list` without the location conjunct, which
    ``multiplayer._presented_pick`` also reads: a pick stands wherever its player has
    gone. ``options`` MUST already be ordered by the caller (``order``, then ``pk``).
    A CHALLENGE-sourced option fans out per qualifying
    ``ChallengeApproach`` via
    :func:`~world.missions.services.challenge_options.challenge_options_for_character`.
    """
    presented: list[PresentedOption] = []
    for option in options:
        if option.option_kind == OptionKind.EXTERNAL_ACT:
            # EXTERNAL_ACT resolves when the player performs a real non-mission
            # act (satisfy_external_act calls resolve_option directly) — it is
            # never player-pickable, so it never enters the presented list.
            # This is the single shared seam: build_option_list calls
            # present_options_for_character for one player and for each of a group,
            # so excluding here covers every presentation surface and — because
            # resolve_beat_option/submit_group_pick validate the chosen id against
            # this same presented list — every pick entrypoint too (an
            # EXTERNAL_ACT option id is rejected exactly like an unknown one).
            continue
        if option.source_kind == OptionSource.CHALLENGE:
            challenge = option.challenge
            if challenge is None:
                # DESIGN: defense-in-depth — clean() forbids this state for
                # CHALLENGE source. Unreachable in normal operation.
                raise ValueError(_ERR_CHALLENGE_NO_CHALLENGE.format(option_pk=option.pk))
            presented.extend(
                PresentedOption(
                    option=option,
                    kind=option.option_kind,
                    check_type=co.check_type,
                    base_risk=0,
                    ic_framing=co.approach.display_name,
                    owner=character,
                    approach=co.approach,
                )
                for co in challenge_options_for_character(challenge, character)
            )
        elif (
            matched := matched_leaves(option.visibility_rule, CharacterPredicateContext(character))
        ) is not None:
            # OptionSource.AUTHORED, visibility predicate satisfied.
            presented.append(
                PresentedOption(
                    option=option,
                    kind=option.option_kind,
                    check_type=option.authored_check_type,
                    base_risk=option.authored_base_risk,
                    ic_framing=option.authored_ic_framing,
                    owner=character,
                    reasons=_because_reasons(matched),
                )
            )
    return presented


def _because_reasons(leaves: list[dict]) -> tuple[str, ...]:
    """Distinct player-facing reasons for the leaves that let a character through."""
    lines = (describe_leaf(leaf) for leaf in leaves)
    return tuple(dict.fromkeys(line for line in lines if line))


def write_node_snapshots(
    instance: MissionInstance,
    node: MissionNode,
    participants: Iterable[MissionParticipant],
) -> list[MissionNodeSnapshot]:
    """Record that ``participants`` are at ``node``: one row each, the only writer of them.

    A snapshot is one participant's place in one visit of a node. It is what a support
    declaration hangs on (one per snapshot, #2046), so a new visit asks everybody again.
    """
    return [
        MissionNodeSnapshot.objects.create(instance=instance, node=node, participant=participant)
        for participant in participants
    ]


def lock_run(instance: MissionInstance) -> tuple[str, int | None, bool]:
    """Lock the run's row until the transaction ends (#5780).

    Returns its status, its current node id and whether it is paused, as they are now.

    Two requests can act on one run at the same moment. The second waits here for the first
    to commit, and then has to go by what this returns: ``instance`` may hold older values.
    """
    return (
        type(instance)
        .objects.select_for_update()
        .filter(pk=instance.pk)
        .values_list("status", "current_node_id", "is_paused")
        .get()
    )


def move_to_node(instance: MissionInstance, node: MissionNode) -> None:
    """Put the run on ``node``: every way a run reaches a node goes through here (#5780).

    Writes the participants' snapshots, drops the picks and votes of the node it leaves (an
    act outside the mission can move a group that has not finished answering), sets
    ``instance.current_node`` and starts a track node at 0/0 (#3568: a re-entry is a fresh
    track).

    M1: operates on the ``node`` argument and only WRITES the FK; it never
    reads a possibly-stale cached ``instance.current_node``.
    """
    write_node_snapshots(instance, node, instance.participants.all())
    instance.group_ballots.all().delete()
    instance.current_node = node
    instance.save()

    if node.is_track:
        MissionTrackProgress.objects.update_or_create(
            instance=instance, node=node, defaults={"successes": 0, "failures": 0}
        )


def enter_node(instance: MissionInstance, node: MissionNode) -> None:
    """Move the run to ``node`` and fast-forward a beat that is already done.

    ``move_to_node`` records the arrival. Then any durable EXTERNAL_ACT option authored on *node*
    is taken (#1035) — a durable-act beat the contract holder's sheet
    already satisfies auto-resolves with no player action. ``external_acts`` imports this
    module, so it is imported at call time.
    """
    move_to_node(instance, node)

    from world.missions.services.external_acts import fast_forward_external_acts  # noqa: PLC0415

    fast_forward_external_acts(instance, node)


def _resolve_check_type(option: MissionOption) -> CheckType:
    """The CheckType for an AUTHORED CHECK option; raises if unset.

    A CHECK option's ``clean()`` already requires ``authored_check_type``
    for AUTHORED-source options; this is the runtime defensive guard.
    """
    check_type = option.authored_check_type
    if check_type is None:
        raise ValueError(_ERR_CHECK_NO_TYPE.format(option_pk=option.pk))
    return check_type


def _contest_opposition(option: MissionOption) -> int:
    """A CONTEST's difficulty: the opposition's own passive rating (#3568, #5405).

    An NPC opposition sheet (the usual case) counts as its level's baseline on the opposition
    check type at its effective combat level (#5093, ``compute_obstacle_rating`` through
    ``level_opposition``): a level and no points, and it never rolls (spec Decision 2,
    ADR-0265). Only a player character's sheet would count as her full check total. The
    mission's level and the option's word play no part.
    """
    sheet = option.opposition_sheet
    return compute_obstacle_rating(
        sheet.character,
        option.opposition_check_type,
        level_override=effective_combat_level(sheet),
    )


def _auto_success_result(check_type: CheckType) -> CheckResult:
    """A synthetic CheckResult landing in the top outcome tier, no roll.

    An ``auto_succeeds`` ChallengeApproach trivializes the obstacle — the
    capability simply wins (findings doc Q3). The synthesized result carries
    the top ``CheckOutcome`` (highest ``success_level``) and neutral roll
    fields so the unchanged routing/consequence pipeline keys on it exactly
    like a real roll. The two tiers above Critical Success (#5381) are left
    out: a reverie's lift reaches them, and no route is written for them.
    """
    lifted_names = Q()
    for name in LIFTED_OUTCOME_LEVELS:
        lifted_names |= Q(name__iexact=name)
    top = CheckOutcome.objects.exclude(lifted_names).order_by("-success_level").first()
    if top is None:
        raise ValueError(_ERR_NO_OUTCOME_TIERS)
    return CheckResult(
        check_type=check_type,
        outcome=top,
        chart=None,
        roller_rank=None,
        target_rank=None,
        rank_difference=0,
        trait_points=0,
        aspect_bonus=0,
        total_points=0,
    )


def _resolve_challenge_check(  # noqa: PLR0913 - the roll and what a check context adds
    option: MissionOption,
    character: ObjectDB,
    chosen_approach: ChallengeApproach | None,
    instance: MissionInstance,
    *,
    extra_modifiers: int = 0,
    difficulty_shift: int = 0,
    outcome_lift: int = 0,
) -> CheckResult:
    """Resolve a CHALLENGE option's check via the player's chosen approach.

    The approach supplies the ``CheckType``; the challenge's ``severity`` is
    the difficulty (design §8.4 Q4 — only ``severity`` rides along into a
    missions context). An ``auto_succeeds`` approach skips the roll and lands
    in the top tier. The challenge is consumed as authored data —
    ``resolve_challenge`` is never called (findings doc Q2).

    An approach a known technique opened, and no standing capability, is a cast of that
    technique (#5503): the roll runs inside it and pays its anima.

    The data-source integration also means ``ChallengeApproach.action_template``
    overrides and per-approach ``ApproachConsequence`` rows are NOT honored
    here — missions own the routes and consequences; the approach contributes
    only its capability gate, ``check_type``, and (when set) ``auto_succeeds``.
    """
    if chosen_approach is None:
        raise ValueError(_ERR_CHALLENGE_NO_APPROACH.format(option_pk=option.pk))
    if chosen_approach.auto_succeeds:
        return _auto_success_result(chosen_approach.check_type)

    def roll(value: int = 0, pull_bonus: int = 0) -> CheckResult:
        linked = cast_link_points(
            chosen_approach.check_type, chosen_approach.application.capability_id, value
        )
        return perform_check(
            character,
            chosen_approach.check_type,
            target_difficulty=option_check_difficulty(option, instance) + difficulty_shift,
            extra_modifiers=extra_modifiers + pull_bonus + linked,
            situation_ctx=mission_situation_ctx(character, instance),
            outcome_lift=outcome_lift,
        )

    # #5503: an approach a known technique opened is a cast of it. The cast's value counts
    # where a standing one would, through the check type's capability links.
    cast = (
        None
        if chosen_approach.is_default
        else technique_to_cast(character, chosen_approach.application.capability)
    )
    if cast is None:
        return roll()

    return cast_for_roll(character, cast.source_id, cast.capability_id, roll)


def _select_route_consequence(
    route: MissionOptionRoute,
    outcome: CheckOutcome | None,
    candidate: MissionOptionRouteCandidate | None = None,
) -> Consequence:
    """Authored consequence if set, else a synthetic UNSAVED fallback.

    A fired random-set ``candidate`` overrides with its own consequence when
    it carries one (#941); otherwise the route's consequence applies. Mirrors
    ``world.mechanics.challenge_resolution._select_consequence``: an unsaved
    Consequence makes ``apply_all_effects`` a uniform no-op (returns []), so
    callers never special-case "this route has no effect". ``outcome`` is the
    graded tier (a rolled ``CheckResult.outcome`` or a mapped ENCOUNTER tier,
    #3565) - this function only ever read the tier off its caller's result,
    never the rest of it.
    """
    if candidate is not None and candidate.consequence_id is not None:
        return candidate.consequence
    if route.consequence_id is not None:
        return route.consequence
    return Consequence(
        outcome_tier=outcome,
        label=str(outcome.name) if outcome else "Unknown",
        weight=1,
        character_loss=False,
    )


def _route_next_node(
    route: MissionOptionRoute,
) -> tuple[MissionNode | None, MissionOptionRouteCandidate | None]:
    """Destination for ``route`` plus the candidate that chose it (#941).

    Randomized routes weight-pick a candidate and return its ``target_node``
    along with the candidate itself (so the engine can use its per-candidate
    consequence / outcome_text / rewards). Plain routes return
    ``(target_node, None)`` — ``target_node`` may be null = terminal.
    """
    if route.is_random_set:
        candidates = list(route.candidates.all())
        if candidates:
            chosen = select_weighted(candidates)
            return chosen.target_node, chosen
        return None, None
    return route.target_node, None


def _emit_candidate_roulette(
    character: ObjectDB,
    route: MissionOptionRoute,
    chosen: MissionOptionRouteCandidate,
    title: str,
) -> None:
    """Deliver a random-set draw through the one wheel function (#933).

    The rows are the candidates that resolve to a consequence (the candidate's own, else the
    route's), each weighted by its candidate's selection weight, and the wheel lands on the
    chosen candidate's row. There is no roll, so the wheel has no check result and lands on
    the chosen row's outcome. It reaches the roller alone.
    """
    from actions.types import WeightedConsequence  # noqa: PLC0415
    from world.checks.display import hidden_consequence_ids  # noqa: PLC0415

    rows: list[WeightedConsequence] = []
    selected: WeightedConsequence | None = None
    for candidate in route.candidates.select_related("consequence__outcome_tier").all():
        conseq = candidate.consequence or route.consequence
        if conseq is None or conseq.outcome_tier_id is None:
            continue  # no tier to render a row for; skip it
        row = WeightedConsequence(
            consequence=conseq,
            weight=candidate.weight,
            character_loss=conseq.character_loss,
        )
        rows.append(row)
        if candidate.pk == chosen.pk:
            selected = row
    if selected is None:
        return
    deliver_wheel(
        title=title,
        check_result=None,
        rows=rows,
        selected=selected,
        landed_outcome=selected.outcome_tier,
        hidden_ids=hidden_consequence_ids(rows),
        roller=character,
        location=character.location,
    )


def spawn_mission_instance_room(
    instance: MissionInstance, option: MissionOption, character: ObjectDB
) -> None:
    """Spawn (once per run) the instanced room and move the actor in (#886).

    Idempotent: a run that already spawned re-enters the same room — the
    doorway works twice without minting a second interior. Wires the
    EXISTING instances lifecycle; no parallel machinery.
    """
    from world.instances.services import spawn_instanced_room  # noqa: PLC0415

    if instance.spawned_room_id is not None:
        room = instance.spawned_room.objectdb
    else:
        # Area inheritance (#696 gap 7): authored override first, then the
        # fulfilled task's target-domain area; spawn_instanced_room falls back
        # to the anchor room's area when both are None.
        room = spawn_instanced_room(
            name=option.instance_name or instance.template.name,
            description=option.instance_description,
            owner=character.sheet_data,
            return_location=character.location,
            source_key=f"mission:{instance.pk}",
            anchor_room=character.location,
            area=option.instance_area or _task_target_area(instance),
        )
        profile = room.room_profile
        instance.spawned_room = profile
        instance.save(update_fields=["spawned_room"])
    character.move_to(room, quiet=True)


def _fulfilled_task(instance: MissionInstance) -> OrgTask | None:
    """The OrgTask this run fulfills (#2820 phase 5), or None for an ordinary run."""
    from world.tasking.models import TaskFulfillment  # noqa: PLC0415

    fulfillment = (
        TaskFulfillment.objects.filter(mission_instance=instance, is_active=True)
        .select_related("task__target_domain")
        .first()
    )
    return fulfillment.task if fulfillment is not None else None


def _task_target_area(instance: MissionInstance) -> Area | None:
    """The fulfilled OrgTask's target-domain Area, or None (#696 gap 7).

    A run picked up off the mission board to handle a domain job spawns its
    interior inside that domain, even when the doorway is elsewhere.
    """
    task = _fulfilled_task(instance)
    if task is None or task.target_domain is None:
        return None
    return task.target_domain.area


def mission_level(template: MissionTemplate) -> int:
    """The level a mission's checks are pitched at: the bottom of its range, at least 1 (#5405)."""
    return max(1, template.level_band_min)


def _authored_check_difficulty(instance: MissionInstance, option: MissionOption) -> int:
    """Target difficulty for an AUTHORED CHECK ``option`` in this run.

    A run fulfilling an OrgTask whose steward set ``derived_difficulty`` at
    issue rolls against that number (#696 gap 8); every other run reads the
    option's ``difficulty_word`` at the mission's level (#5405).
    """
    task = _fulfilled_task(instance)
    if task is not None and task.derived_difficulty is not None:
        return task.derived_difficulty
    return gm_word_difficulty(option.difficulty_word, mission_level(instance.template))


def option_check_difficulty(option: MissionOption, instance: MissionInstance) -> int:
    """The difficulty ``resolve_option`` rolls a CHECK or CONTEST ``option`` at.

    A CHALLENGE option rolls at its challenge's severity, a CONTEST against its
    opposition alone, and any other AUTHORED option at
    ``_authored_check_difficulty``. The one function both the roll and the
    option's check card read.
    """
    if option.source_kind == OptionSource.CHALLENGE:
        challenge = option.challenge
        if challenge is None:
            # DESIGN: defense-in-depth - clean() forbids this state for CHALLENGE source.
            raise ValueError(_ERR_CHALLENGE_NO_CHALLENGE.format(option_pk=option.pk))
        return difficulty_points(challenge.severity_level)
    if option.option_kind == OptionKind.CONTEST:
        return _contest_opposition(option)
    return _authored_check_difficulty(instance, option)


def teardown_spawned_room(instance: MissionInstance) -> None:
    """Complete the run's instanced room, if one was spawned (#886).

    A room that held a fight is kept, and nobody can walk out of it. A member whom nobody is
    playing goes home, as they do when the room is deleted (#5780).
    """
    from world.instances.services import complete_instanced_room  # noqa: PLC0415

    if instance.spawned_room_id is None:
        return
    room = instance.spawned_room.objectdb
    complete_instanced_room(room)
    for member in instance.participants.select_related("character"):
        character = member.character.character
        if character.db.prelogout_location == room:
            character.db.prelogout_location = None
        if character.location == room:
            character.move_to(character.home, quiet=True)


def _finish_terminal(
    instance: MissionInstance,
    *,
    route: MissionOptionRoute | None = None,
    option: MissionOption | None = None,
    beat_outcome: BeatOutcome | None = None,
) -> None:
    """Mark the run complete (terminal route reached).

    After the status write, notify the Mission→Beat seam. The call is a cheap
    no-op when ``instance.source_beat_id is None`` (a free run); when set, it
    completes the linked ``Beat`` via ``on_mission_complete_for_beat``.
    ``route`` is the terminal :class:`MissionOptionRoute` (or ``None`` for a
    BRANCH terminal with no route object). ``option`` is the
    :class:`MissionOption` whose pick ended the run - its ``key`` becomes the
    beat completion's ``outcome_key`` (#3560) - threaded through so it's
    obvious at every call site which option resolved the terminal (called
    from both ``resolve_option``'s BRANCH path and ``_route_graded_outcome``,
    #3565's extraction of the post-roll routing shared with a classified
    ENCOUNTER outcome). JOINT terminals call ``_finish_terminal`` exactly
    once (Phase 4
    invariant), so the seam fires exactly once per instance termination.
    ``beat_outcome`` (#3568) overrides the beat completion's derived outcome
    (a track node's authored terminal outcome) - passed straight through to
    ``on_mission_complete_for_beat``.
    """
    # #1753 — a mission with an NPC to report to pauses at RESOLVED until the player
    # reports the outcome (which delivers money + style-modulated fame/prestige). A run
    # with no report-to (trigger/environment giver) has no one to report to, so it
    # completes here — legend still spreads via emit_terminal_renown_awards; there is
    # simply no monetary reward.
    from world.missions.services.report import report_to_role_for  # noqa: PLC0415

    if report_to_role_for(instance) is not None:
        instance.status = MissionStatus.RESOLVED
        instance.current_node = None
        instance.save()
    else:
        instance.status = MissionStatus.COMPLETE
        instance.completed_at = timezone.now()
        instance.current_node = None
        instance.save()
    teardown_spawned_room(instance)
    on_mission_complete_for_beat(instance, route=route, option=option, beat_outcome=beat_outcome)
    # Apartment seam (#5819): a mission a site names gives each member a bedroom there.
    from world.apartments.services import grant_for_mission  # noqa: PLC0415
    from world.stories.constants import BeatOutcome  # noqa: PLC0415

    # A run that ended in failure earns none. The rooms are made once the ending is saved, so
    # an ending that rolls back leaves none behind in memory.
    if (beat_outcome or beat_outcome_for_route(route)[0]) != BeatOutcome.FAILURE:
        transaction.on_commit(lambda: grant_for_mission(instance))
    # Crisis seam (#2238): a run minted from a DomainCrisis resolves it on
    # terminal completion. Cheap no-op for every run without a source crisis.
    from world.societies.houses.crisis_services import (  # noqa: PLC0415
        resolve_crisis_for_mission,
    )

    resolve_crisis_for_mission(instance)
    # Task seam (#2820 phase 5): a run fulfilling an OrgTask grades its
    # terminal route into the task's outcome-route table. Cheap no-op for
    # every run without a task fulfillment.
    from world.tasking.services import resolve_task_for_mission  # noqa: PLC0415

    resolve_task_for_mission(instance, route=route)


def finish_run(
    instance: MissionInstance,
    *,
    route: MissionOptionRoute | None,
    option: MissionOption,
    deed: MissionDeedRecord,
) -> None:
    """End the run on ``route`` and give everything staff wrote for that ending (#5780).

    The one function for an ending a choice reaches: one player's, a vote's, a beat that
    everybody plays, and an option without dice. ``_finish_terminal`` closes the run and
    settles the linked beat with its stakes; then the route's reward lines (Phase 5b.0) and
    its renown awards (#735) are given on ``deed``. The renown reads the reward lines, so the
    lines come first. ``route`` is None for an option that ends the run with no route written:
    there is nothing on it to give.
    """
    _finish_terminal(instance, route=route, option=option)
    if route is None:
        return
    emit_terminal_rewards(instance, route, deed)
    emit_terminal_renown_awards(instance, route, deed)


def scene_running(instance: MissionInstance) -> Scene | None:
    """The active scene whose GM runs this run's beat; None when no scene does."""
    from world.scenes.models import Scene  # noqa: PLC0415

    if instance.source_beat_id is None:
        return None
    beat = instance.source_beat_id
    return Scene.objects.filter(running_beat_id=beat, is_active=True).order_by("-pk").first()


def gm_sheets_of(instance: MissionInstance) -> list[CharacterSheet]:
    """The characters of whoever runs the scene this run is played in (#6134).

    Whatever the group is told about its steps goes to them too. Empty for a run that no scene
    is running, which is every mission a player takes on alone.
    """
    scene = scene_running(instance)
    if scene is None:
        return []
    faces = scene.persona_handler
    players = faces.active_participant_personas(exclude_gm_accounts=True)
    # A GM may take part in the run too, and is told as one of the group then.
    on_run = set(instance.participants.values_list("character_id", flat=True))
    return [
        persona.character_sheet
        for persona in faces.active_participant_personas()
        if persona not in players and persona.character_sheet_id not in on_run
    ]


def tell_party_the_ending(instance: MissionInstance, *, reader: ObjectDB | None = None) -> None:
    """Send everybody on a run that just ended its closing text (#5686); nothing if it has none.

    ``reader`` is the character whose own request ended the run and whose answer shows them
    the closing text: they are left out, so nobody reads it twice.

    Whoever starts what ends the run calls this once, after the last step's text is sent: a
    vote or its window, a fight, an act outside the mission, or the start of a run whose first
    steps were already done. ``fast_forward_external_acts`` never calls it, because the steps
    it takes belong to the choice or the start that led to them. A player alone who chooses
    reads the text in the answer.
    """
    text = instance.closing_text
    if not text:
        return
    recipients = [
        member.character
        for member in instance.participants.select_related("character")
        if reader is None or member.character_id != reader.pk
    ] + gm_sheets_of(instance)
    if not recipients:
        return
    send_narrative_message(
        recipients=recipients,
        body=text,
        category=NarrativeCategory.STORY,
        ooc_note=f"Mission ended (instance #{instance.pk}).",
        # The page reads its missions again, and holds the text back while a wheel turns.
        frame_tags={"roll_result": True, "missions_changed": True},
    )


def resolve_option(  # noqa: PLR0913
    # args identify "who-resolves-what-where" and are co-equal, plus the
    # keyword-only ``chosen_approach``/``advance`` toggles. Collapsing them
    # into a dataclass would obscure call sites.
    instance: MissionInstance,
    node: MissionNode,
    option: MissionOption,
    actor: MissionParticipant,
    *,
    chosen_approach: ChallengeApproach | None = None,
    advance: bool = True,
    extra_modifiers: int = 0,
    invocation: InvocationRequest | None = None,
    roll_report: OptionRollReport | None = None,
    check_context: CheckContext | None = None,
) -> MissionDeedRecord:
    """Resolve ``actor`` taking ``option`` at ``node``; return its deed.

    ``check_context`` (#5381): the goal and the like or struggle the actor says this
    step's roll is about, and a reverie to spend on it. It is opened immediately before
    the roll and settled after the kindled deed award, in one transaction with the
    routing. An option that rolls nothing (a branch, an encounter, an approach that
    succeeds automatically) takes nothing and records nothing. None rolls as before.

    ``invocation`` (#4333): the actor calls on a being's favor before the check.
    For an option that rolls, the invocation check rolls first and its bonus
    joins ``extra_modifiers``; its lines go to the mission log. A refused
    invocation (the week's uses spent since a group pick) rolls nothing.
    ``roll_report``, when given, is filled with the invocation and the check
    result, for a caller that shows the roll.

    BRANCH options route the graph with no dice. CHECK options either:

      * AUTHORED — roll ``perform_check`` at ``option_check_difficulty``:
        the option's word at the mission's level (#5405), the fulfilled
        OrgTask's steward-set ``derived_difficulty`` when the run is a task
        pickup (#696 gap 8), or a CONTEST's opposition.
      * CHALLENGE — resolve via the player's ``chosen_approach``: run
        ``perform_check`` at the challenge's ``severity`` (or, when the
        approach is ``auto_succeeds``, synthesize a top-tier outcome with
        no roll).

    Either CHECK then matches the route for the rolled outcome tier, applies
    that route's consequence (authored or synthetic fallback) via
    ``apply_all_effects``, and advances ``current_node`` or completes the run
    (terminal route). Emits and returns the :class:`MissionDeedRecord`
    (moral consequence follows the actor).

    When ``advance=False`` (Phase-5a I-1, the routing-free check primitive):
    the check + per-act consequence application happens and the deed is
    emitted exactly as ``advance=True``, but NO routing / terminal write
    occurs (``instance.current_node`` / ``status`` / ``completed_at`` are
    left untouched). The Phase-4 JOINT orchestrator uses this so that no
    per-attempt write ever transiently routes/terminates the instance
    mid-loop; the single combined decision is the only thing that routes.

    M1: writes ``current_node`` but never reads a stale cached one.
    """
    character = actor.character.character

    if option.option_kind == OptionKind.ENCOUNTER:
        return _resolve_encounter_option(instance, node, option, actor, advance=advance)

    if option.spawns_instance:
        spawn_mission_instance_room(instance, option, character)

    if option.option_kind in (OptionKind.BRANCH, OptionKind.EXTERNAL_ACT):
        return _resolve_branch(instance, node, option, character, advance=advance)

    # OptionKind.CHECK
    if check_context is None:
        return _resolve_check_option(
            instance,
            node,
            option,
            actor,
            chosen_approach=chosen_approach,
            advance=advance,
            extra_modifiers=extra_modifiers,
            invocation=invocation,
            roll_report=roll_report,
        )
    # One transaction from the reverie taken to the record written: a step that raises
    # gives the reverie back.
    with transaction.atomic():
        return _resolve_check_option(
            instance,
            node,
            option,
            actor,
            chosen_approach=chosen_approach,
            advance=advance,
            extra_modifiers=extra_modifiers,
            invocation=invocation,
            roll_report=roll_report,
            check_context=check_context,
        )


def _open_option_check_context(
    actor: MissionParticipant,
    option: MissionOption,
    chosen_approach: ChallengeApproach | None,
    check_context: CheckContext | None,
    *,
    auto: bool,
) -> OpenedCheckContext | None:
    """Open the check context for the option's roll, or None when it rolls nothing or names none."""
    if check_context is None or auto:
        return None
    from world.quirks.check_context import open_check_context  # noqa: PLC0415

    return open_check_context(
        actor.character,
        check_context,
        check_type=(
            chosen_approach.check_type
            if option.source_kind == OptionSource.CHALLENGE and chosen_approach is not None
            else _resolve_check_type(option)
        ),
    )


def _resolve_check_option(  # noqa: PLR0913 - resolve_option's own arguments, passed on
    instance: MissionInstance,
    node: MissionNode,
    option: MissionOption,
    actor: MissionParticipant,
    *,
    chosen_approach: ChallengeApproach | None,
    advance: bool,
    extra_modifiers: int,
    invocation: InvocationRequest | None,
    roll_report: OptionRollReport | None,
    check_context: CheckContext | None = None,
) -> MissionDeedRecord:
    """The CHECK half of ``resolve_option``: the favor, the roll, the award and the route."""
    character = actor.character.character
    auto = (
        option.source_kind == OptionSource.CHALLENGE
        and chosen_approach is not None
        and chosen_approach.auto_succeeds
    )
    invoked = (
        _roll_option_invocation(instance, actor, option, chosen_approach, invocation)
        if invocation is not None
        else None
    )
    if invoked is not None:
        extra_modifiers += invoked.bonus
    # #5381: opened after the favor and immediately before the roll. An approach that
    # succeeds automatically rolls nothing, so it opens nothing.
    opened = _open_option_check_context(actor, option, chosen_approach, check_context, auto=auto)
    if opened is not None:
        extra_modifiers += opened.extra_modifiers
    difficulty_shift = opened.difficulty_shift if opened is not None else 0
    outcome_lift = opened.outcome_lift if opened is not None else 0
    if option.source_kind == OptionSource.CHALLENGE:
        # The chosen ChallengeApproach supplies the check; the challenge's
        # severity is the difficulty. Routing below is unchanged — it keys
        # on the resulting CheckOutcome exactly like an AUTHORED CHECK.
        result = _resolve_challenge_check(
            option,
            character,
            chosen_approach,
            instance,
            extra_modifiers=extra_modifiers,
            difficulty_shift=difficulty_shift,
            outcome_lift=outcome_lift,
        )
    else:
        check_type = _resolve_check_type(option)
        result = perform_check(
            character,
            check_type,
            target_difficulty=option_check_difficulty(option, instance) + difficulty_shift,
            extra_modifiers=extra_modifiers,
            situation_ctx=mission_situation_ctx(character, instance),
            outcome_lift=outcome_lift,
        )
    if invoked is not None:
        from world.missions.services.invocation import (  # noqa: PLC0415
            deliver_invocation_to_mission_log,
        )

        deliver_invocation_to_mission_log(instance, actor.character, invoked)
    if roll_report is not None:
        roll_report.invocation = invoked
        roll_report.check_result = result

    # #5124, #5327: an option whose theme names a resonance pays it at once, in full, scaled by
    # the roll; any other option is written down as a recorded act she can mark later. An
    # auto-succeeding approach rolls nothing and earns at the plainest success. The grant and
    # the routing are one unit: a routing failure leaves nothing earned to earn again.
    from world.magic.services.kindling import (  # noqa: PLC0415
        award_kindled_deeds,
        lowest_success_outcome,
    )
    from world.magic.types.kindling import KindlingAct  # noqa: PLC0415

    with transaction.atomic():
        award_kindled_deeds(
            actor.character,
            act=KindlingAct(
                kind=KindlingActKind.MISSION_OPTION,
                mission_option=option,
                label=(
                    chosen_approach.display_name
                    if chosen_approach is not None
                    else option.authored_ic_framing
                ),
            ),
            outcome=lowest_success_outcome() if auto else result.outcome,
            mission=instance,
            act_check_type=result.check_type,
        )
        if opened is not None:
            # A mission step writes no Interaction and stores no roll, so the record
            # holds the result tier and the act the award just recorded.
            from world.quirks.check_context import settle_check_context  # noqa: PLC0415

            settle_check_context(opened, result)
        return _route_graded_outcome(
            instance,
            node,
            option,
            character,
            result.outcome,
            chosen_approach=chosen_approach,
            advance=advance,
        )


def _resolve_encounter_option(
    instance: MissionInstance,
    node: MissionNode,
    option: MissionOption,
    actor: MissionParticipant,
    *,
    advance: bool,
) -> MissionDeedRecord:
    """Start an encounter only for a routing resolution."""
    # advance=False is the JOINT-orchestrator's routing-free primitive;
    # clean() forbids ENCOUNTER on a JOINT node (one fight resolves the
    # whole node - there is no per-participant tier to combine), so this
    # combination should be unreachable outside a graph-authoring bug.
    if not advance:
        msg = (
            f"ENCOUNTER option {option.pk} resolved with advance=False - "
            "clean() should forbid ENCOUNTER on a JOINT node; the graph "
            "is corrupt."
        )
        raise ValueError(msg)
    from world.missions.services.encounter_option import (  # noqa: PLC0415
        start_encounter_for_option,
    )

    return start_encounter_for_option(instance, node, option, actor)


def _roll_option_invocation(
    instance: MissionInstance,
    actor: MissionParticipant,
    option: MissionOption,
    chosen_approach: ChallengeApproach | None,
    invocation: InvocationRequest,
) -> InvocationOutcome | None:
    """Roll the actor's invocation before an option check (#4333), or None.

    An auto-succeeding approach rolls nothing, so nothing is invoked on it.
    """
    from world.missions.services.invocation import roll_mission_invocation  # noqa: PLC0415

    if (
        option.source_kind == OptionSource.CHALLENGE
        and chosen_approach is not None
        and chosen_approach.auto_succeeds
    ):
        return None
    return roll_mission_invocation(instance, actor, invocation)


def _route_graded_outcome(  # noqa: PLR0913
    instance: MissionInstance,
    node: MissionNode,
    option: MissionOption,
    character: ObjectDB,
    outcome: CheckOutcome | None,
    *,
    chosen_approach: ChallengeApproach | None = None,
    advance: bool = True,
    deed: MissionDeedRecord | None = None,
) -> MissionDeedRecord:
    """Route a graded ``outcome`` tier through ``option``'s route table.

    Everything ``resolve_option`` does after it has a tier: route lookup,
    random-set candidate selection, consequence application, advance/terminal,
    the deed, and reward emission. Shared by the roll path (``resolve_option``,
    ``outcome`` = the just-rolled ``CheckResult.outcome``) and the ENCOUNTER
    completion path (``world.missions.services.encounter_option.
    complete_encounter_for_option``, ``outcome`` = the classified battle tier,
    #3565) - a fight's mapped outcome routes exactly like a rolled CHECK once
    it has a ``CheckOutcome`` tier.

    ``deed`` is ``None`` for the roll path (a fresh deed is created here,
    exactly as before the extraction) or the ENCOUNTER path's pending deed
    (``outcome=None``, created at the pick), passed in to be graded in place
    rather than duplicated.

    On a track node (#3568) a CHECK/CONTEST deed never routes or terminates
    itself - ``node.is_track`` hands the graded deed to ``_advance_track``
    instead, once the deed exists (the deed carries the tier). A counted deed gives no
    route's rewards: the track ends the run, not a route.
    """
    routes = MissionOptionRoute.objects.filter(option=option)
    # A tier above Critical Success with no route of its own takes the route of the
    # nearest lower success tier (#5381); every other tier takes its own route or none.
    route = (
        nearest_tier_row(routes, outcome)
        if outcome is not None
        else routes.filter(outcome_tier=None).first()
    )
    if route is None:
        msg = (
            f"CHECK option {option.pk} has no route for outcome "
            f"{outcome!r} - route-set incompleteness (graph-level "
            f"authoring error)."
        )
        raise ValueError(msg)

    # Pick the random-set destination (and its candidate) up front so the
    # candidate's per-candidate consequence/text/rewards drive this resolution
    # (#941). advance=False is the routing-free mode - no candidate is chosen,
    # so the route-level consequence applies.
    next_node: MissionNode | None = None
    candidate: MissionOptionRouteCandidate | None = None
    if advance:
        next_node, candidate = _route_next_node(route)

    _apply_route_consequence(
        instance, character, route, outcome, candidate, chosen_approach=chosen_approach
    )

    counts_on_track = (
        advance and node.is_track and option.option_kind in (OptionKind.CHECK, OptionKind.CONTEST)
    )
    if deed is None:
        deed = MissionDeedRecord.objects.create(
            instance=instance,
            actor=character.sheet_data,
            node=node,
            option=option,
            outcome=outcome,
            route_candidate=candidate,
        )
    else:
        deed.outcome = outcome
        deed.route_candidate = candidate
        deed.save(update_fields=["outcome", "route_candidate"])

    if counts_on_track:
        _advance_track(instance, node, deed)
    elif advance and next_node is not None:
        move_to_node(instance, next_node)
    elif advance:
        finish_run(instance, route=route, option=option, deed=deed)

    # #941: a fired random-set candidate's own reward bundle emits on selection
    # (it always advances, so it is never the terminal route).
    if candidate is not None:
        emit_candidate_rewards(instance, candidate, deed)
        # #933: deliver the candidate draw through the one wheel function.
        _emit_candidate_roulette(character, route, candidate, instance.template.name)
    return deed


def _apply_route_consequence(  # noqa: PLR0913 - who took which route, and what was drawn
    instance: MissionInstance,
    character: ObjectDB,
    route: MissionOptionRoute,
    outcome: CheckOutcome | None,
    candidate: MissionOptionRouteCandidate | None,
    *,
    chosen_approach: ChallengeApproach | None = None,
) -> None:
    """Apply what staff put on the route ``character`` took, whether or not dice chose it.

    A random turn's own consequence comes before its route's
    (``_select_route_consequence``). The context carries the run so mission-aware effects
    (e.g. a rescue route's RESCUE_CAPTIVE) can reach run state like ``rescue_target``. Route
    consequences are plain Consequence rows, never WeightedConsequence (the one thing
    apply_resolution unwraps), so apply_all_effects directly - no CheckResult/PendingResolution
    wrapper is needed here. A consequence ticked "Can kill" still deals its lethal hit (#5664).
    """
    consequence = _select_route_consequence(route, outcome, candidate)
    context = ResolutionContext(
        character=character, mission_instance=instance, chosen_approach=chosen_approach
    )
    applied = apply_all_effects(consequence, context)
    _announce_conditions_put_on_actor(character, consequence, applied)
    deal_outcome_lethal_hit(consequence, context)


def _announce_conditions_put_on_actor(
    character: ObjectDB,
    consequence: Consequence,
    applied: list[AppliedEffect],
) -> None:
    """Tell the player which condition a route's consequence put on them (#4501).

    A trial's cost or a Failure's price is often a staged condition, and nothing else says
    so. Scoped to missions: a condition effect fired from combat or a scene is announced
    by the surfaces those already have.
    """
    from world.checks.constants import EffectTarget, EffectType  # noqa: PLC0415

    sheet = character.character_sheet
    if sheet is None or consequence.pk is None:
        return
    effects = consequence.effects.select_related("condition_template").order_by(
        "execution_order", "pk"
    )
    for effect, result in zip(effects, applied, strict=False):
        if (
            effect.effect_type != EffectType.APPLY_CONDITION
            or effect.target != EffectTarget.SELF
            or not result.applied
        ):
            continue
        template = effect.condition_template
        label = "Staged condition" if template.cached_stages else "Condition"
        send_narrative_message(
            recipients=[sheet],
            body=f"{label}: {template.name} (severity {effect.condition_severity or 1}).",
            category=NarrativeCategory.SYSTEM,
            sender_account=None,
        )


def _advance_track(instance: MissionInstance, node: MissionNode, deed: MissionDeedRecord) -> None:
    """Count a CHECK/CONTEST deed on a track node and route at a threshold (#3568)."""
    from world.stories.constants import BeatOutcome  # noqa: PLC0415

    progress, _ = MissionTrackProgress.objects.get_or_create(instance=instance, node=node)
    if tier_is_success(deed.outcome):
        progress.successes += 1
    else:
        progress.failures += 1
    progress.save(update_fields=["successes", "failures", "updated_at"])
    if progress.successes >= node.track_successes:
        _end_track(
            instance,
            node.track_success_target,
            node.track_success_beat_outcome or BeatOutcome.SUCCESS,
        )
    elif progress.failures >= node.track_failures:
        _end_track(
            instance,
            node.track_failure_target,
            node.track_failure_beat_outcome or BeatOutcome.FAILURE,
        )
    else:
        # The run stays here for another roll: the party answers it afresh, so help given
        # for this roll is not spent again on the next (#5780).
        write_node_snapshots(instance, node, instance.participants.all())


def _end_track(instance: MissionInstance, target: MissionNode | None, beat_outcome: str) -> None:
    """Route a track's threshold hit: null target terminates, else enter it (#3568)."""
    from world.stories.constants import BeatOutcome  # noqa: PLC0415

    if target is None:
        _finish_terminal(instance, beat_outcome=BeatOutcome(beat_outcome))
        return
    enter_node(instance, target)


def _resolve_branch(
    instance: MissionInstance,
    node: MissionNode,
    option: MissionOption,
    character: ObjectDB,
    *,
    advance: bool,
) -> MissionDeedRecord:
    """BRANCH path: no check. Destination is ``option.branch_target`` or the
    option's single null-``outcome_tier`` route's target. Null = terminal.
    Deed ``outcome`` is None (no dice).

    The null-tier route's consequence, or its fired random turn's, applies as a rolled
    route's does (#5780), before the run moves. An option with a ``branch_target`` may still
    carry a null-tier route for its text and consequence; the target decides where it leads.

    Honors the routing-free ``advance=False`` mode: the deed is still
    emitted but the instance position/status is not touched."""
    route = MissionOptionRoute.objects.filter(option=option, outcome_tier__isnull=True).first()
    next_node: MissionNode | None = option.branch_target
    candidate: MissionOptionRouteCandidate | None = None
    if advance and next_node is None and route is not None:
        next_node, candidate = _route_next_node(route)
    if route is not None:
        _apply_route_consequence(instance, character, route, None, candidate)

    deed = MissionDeedRecord.objects.create(
        instance=instance,
        actor=character.sheet_data,
        node=node,
        option=option,
        outcome=None,
        route_candidate=candidate,
    )
    if advance:
        if next_node is None:
            finish_run(instance, route=route, option=option, deed=deed)
        else:
            move_to_node(instance, next_node)
    # #941: a fired random-set candidate's reward bundle emits on selection.
    if candidate is not None:
        emit_candidate_rewards(instance, candidate, deed)
    return deed
