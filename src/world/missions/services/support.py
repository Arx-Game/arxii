"""Support-moves service — the fan and declare pipeline (#2046).

A support move is a non-routing sibling surface fanned from a helper's own
gifts (capabilities via the ownership oracle, plus predicate-tree legs
for distinction/trait combos). Patterns auto-match the node's live CHECK
options; authored gems add to or suppress patterns. A declaration takes
the place of the helper's pick/vote in the group flow.

The fan reuses the capability oracle (``get_effective_capability_value``)
exactly as ``challenge_options_for_character`` does, a known technique she could cast for
the capability included (#5503, the roll then casts it), and the sanctioned
predicate evaluator (``evaluate`` + ``CharacterPredicateContext``) exactly
as ``MissionOption.visibility_rule`` does — no new qualification logic.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Max

from world.checks.consequence_resolution import apply_resolution
from world.checks.display import describe_check
from world.checks.gm_words import normal_at_own_level
from world.checks.services import load_difficulty_tables, perform_check
from world.checks.types import ModifierBreakdown, ResolutionContext
from world.conditions.services import get_effective_capability_value
from world.mechanics.services import castable_technique_sources
from world.mechanics.technique_casts import cast_for_roll, cast_link_points
from world.missions.constants import MissionStatus
from world.missions.services._situation import mission_situation_ctx
from world.missions.services.beat import activate_stakes_for_party
from world.missions.services.challenge_options import technique_to_cast
from world.missions.services.resolution import (
    SUCCESS_LEVEL,
    lock_run,
    mission_level,
    write_node_snapshots,
)
from world.missions.types import SupportMove
from world.predicates.predicates import CharacterPredicateContext, evaluate
from world.traits.models import CheckOutcome, ResultChartOutcome

_ERR_NOT_PARTICIPANT = "You are not part of that mission."
_ERR_NODE_RESOLVED = "That beat has already resolved."
_ERR_ALREADY_DECLARED = "You have already declared support at this beat."
_ERR_CAP_REACHED = "The party has reached the support declaration cap for this beat."
_ERR_NOT_OFFERED = "That is not a way you can help here."
_ERR_UNKNOWN_SOURCE = "Unknown support source kind: {kind}"

if TYPE_CHECKING:
    from collections.abc import Sequence

    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.checks.types import CheckResult
    from world.missions.models import (
        MissionAssistPattern,
        MissionInstance,
        MissionNode,
        MissionNodeSupportOption,
        MissionParticipant,
        MissionSupportDeclaration,
    )


def _qualifier_passes(
    capability_id: int | None,
    qualifier_rule: dict,
    character: ObjectDB,
    minimum_value: int = 1,
) -> bool:
    """Check whether a support move's qualifier passes for ``character``.

    Capability leg: the character must hold the capability at ``minimum_value`` or more
    (via ``get_effective_capability_value``, #5423) or know a technique she could cast for it
    (``castable_technique_sources``, #5503). Predicate leg: the sanctioned
    predicate tree evaluated via ``CharacterPredicateContext``. A move must
    have at least one leg (DB CHECK constraint enforces this at write time).
    """
    from world.conditions.models import CapabilityType  # noqa: PLC0415

    cap_ok = True
    if capability_id is not None:
        cap = CapabilityType.objects.get(pk=capability_id)
        cap_ok = get_effective_capability_value(character.sheet_data, cap) >= minimum_value or bool(
            castable_technique_sources(character, cap.pk)
        )

    pred_ok = (
        evaluate(qualifier_rule, CharacterPredicateContext(character)) if qualifier_rule else True
    )
    return cap_ok and pred_ok


def _node_check_type_ids(node: MissionNode) -> set[int]:
    """The set of CheckType pks the node's CHECK options reference.

    AUTHORED CHECK options use ``authored_check_type``; CHALLENGE options
    use their approaches' ``check_type``. This is the context-match axis
    for patterns.
    """
    check_type_ids: set[int] = set()
    for option in node.options.all():
        if option.authored_check_type_id is not None:
            check_type_ids.add(option.authored_check_type_id)
        if option.challenge_id is not None:
            for approach in option.challenge.approaches.all():
                if approach.check_type_id is not None:
                    check_type_ids.add(approach.check_type_id)
    return check_type_ids


def _node_challenge_category_ids(node: MissionNode) -> set[int]:
    """The set of ChallengeCategory pks the node's CHALLENGE options reference."""
    cat_ids: set[int] = set()
    for option in node.options.filter(challenge__isnull=False).select_related("challenge"):
        if option.challenge.category_id is not None:
            cat_ids.add(option.challenge.category_id)
    return cat_ids


def _gem_support_moves(
    gems: list[MissionNodeSupportOption],
    character: ObjectDB,
    level: int,
) -> list[SupportMove]:
    """Authored-gem support moves whose qualifier passes (or that are rumored)."""
    moves: list[SupportMove] = []
    tables = load_difficulty_tables() if gems else None
    for gem in gems:
        qualifies = _qualifier_passes(
            gem.capability_id, gem.qualifier_rule, character, gem.minimum_value
        )
        is_rumored = bool(gem.rumor_text)
        if not qualifies and not is_rumored:
            continue
        moves.append(
            SupportMove(
                source_id=gem.pk,
                source_kind="gem",
                label=gem.flavor_template or "Support",
                capability_name=gem.capability.name if gem.capability_id else None,
                check_type_name=gem.support_check_type.name,
                difficulty=normal_at_own_level(gem.difficulty_level, level, tables),
                easing=gem.easing,
                flavor=gem.flavor_template,
                rumored=is_rumored and not qualifies,
                rumor_text=gem.rumor_text,
            )
        )
    return moves


def _pattern_support_moves(node: MissionNode, character: ObjectDB, level: int) -> list[SupportMove]:
    """Active pattern-catalog support moves whose context matches ``node``.

    Context match: at least one check_type or challenge_category axis
    matches. A pattern with neither axis matches nowhere (explicit, no
    globals).
    """
    from world.missions.models import MissionAssistPattern  # noqa: PLC0415

    node_ct_ids = _node_check_type_ids(node)
    node_cat_ids = _node_challenge_category_ids(node)

    patterns = (
        MissionAssistPattern.objects.filter(is_active=True)
        .prefetch_related("check_types")  # noqa: PREFETCH_STRING
        .prefetch_related("challenge_categories")  # noqa: PREFETCH_STRING
    )
    moves: list[SupportMove] = []
    tables = load_difficulty_tables()
    for pattern in patterns:
        pattern_ct_ids = {ct.pk for ct in pattern.check_types.all()}
        pattern_cat_ids = {cc.pk for cc in pattern.challenge_categories.all()}
        if not pattern_ct_ids and not pattern_cat_ids:
            continue
        ct_match = bool(pattern_ct_ids & node_ct_ids)
        cat_match = bool(pattern_cat_ids & node_cat_ids)
        if not (ct_match or cat_match):
            continue

        qualifies = _qualifier_passes(
            pattern.capability_id, pattern.qualifier_rule, character, pattern.minimum_value
        )
        is_rumored = bool(pattern.rumor_text)
        if not qualifies and not is_rumored:
            continue
        moves.append(
            SupportMove(
                source_id=pattern.pk,
                source_kind="pattern",
                label=pattern.name,
                capability_name=(pattern.capability.name if pattern.capability_id else None),
                check_type_name=pattern.support_check_type.name,
                difficulty=normal_at_own_level(pattern.difficulty_level, level, tables),
                easing=pattern.easing,
                flavor=pattern.flavor_template,
                rumored=is_rumored and not qualifies,
                rumor_text=pattern.rumor_text,
            )
        )
    return moves


def support_moves_for(
    instance: MissionInstance,
    node: MissionNode,
    character: ObjectDB,
) -> list[SupportMove]:
    """Surface the support moves available to ``character`` at ``node``.

    Gems whose qualifier passes are offered first. Unless a gem with
    ``suppress_patterns`` exists, active patterns whose context matches
    the node's live CHECK options (check_types and/or challenge_categories)
    and whose qualifier passes are also offered. Rumored-but-unqualified
    moves return as tease-only entries.

    The list is per-viewer: each participant sees only their own qualifying
    moves (plus rumored teases), mirroring how option lists work today.
    """
    # --- Authored gems ---
    gems = list(node.support_options.all())
    suppress = any(gem.suppress_patterns for gem in gems)
    level = mission_level(instance.template)  # for a move with no level of its own
    moves = _gem_support_moves(gems, character, level)

    # --- Pattern catalog (unless suppressed) ---
    if not suppress:
        moves.extend(_pattern_support_moves(node, character, level))

    return moves


def with_rolls(
    moves: Sequence[SupportMove], instance: MissionInstance, character: ObjectDB
) -> tuple[SupportMove, ...]:
    """``moves``, each with the card of the roll ``character`` makes by helping that way (#5786).

    A card is built as an option's is, with an empty breakdown. When a technique opens the
    move, ``_support_roll`` casts it: ``casts`` names it, and what the cast adds to the roll is
    not known before it, so the card leaves it out, as an option's card does. A move whose
    failure has a complication lists it at every level that is a failure. A rumored move is
    returned as it is: it has no roll to show.
    """
    if all(move.rumored for move in moves):
        return tuple(moves)
    failures = list(
        CheckOutcome.objects.filter(
            success_level__lt=SUCCESS_LEVEL, pk__in=ResultChartOutcome.objects.values("outcome")
        )
    )
    return tuple(
        move if move.rumored else _with_roll(move, instance, character, failures) for move in moves
    )


def _with_roll(
    move: SupportMove,
    instance: MissionInstance,
    character: ObjectDB,
    failures: Sequence[CheckOutcome],
) -> SupportMove:
    """One move of ``with_rolls``. ``failures`` are the levels at which a roll fails."""
    from world.missions.services.play import TierRow  # noqa: PLC0415

    source = _resolve_move_source(move.source_kind, move.source_id)
    complication = source.complication_consequence
    rows = (
        [
            TierRow(
                consequence=complication,
                weight=1,
                character_loss=complication.character_loss,
                tier=tier,
            )
            for tier in failures
        ]
        if complication is not None
        else []
    )
    card = describe_check(
        character,
        source.support_check_type,
        move.difficulty,
        rows,
        breakdown=ModifierBreakdown(),
        situation_ctx=mission_situation_ctx(character, instance),
    )
    cast = technique_to_cast(character, source.capability) if source.capability_id else None
    return replace(move, check_card=card, casts=cast.source_name if cast is not None else "")


def current_support_declarations(
    instance: MissionInstance, node: MissionNode
) -> QuerySet[MissionSupportDeclaration]:
    """The help given at this visit of ``node``: what hangs on each participant's last snapshot.

    A run can come back to a node, or stay on one for another roll, and each visit writes
    new snapshots. Help given at an earlier visit is spent (#5780).
    """
    from world.missions.models import (  # noqa: PLC0415
        MissionNodeSnapshot,
        MissionSupportDeclaration,
    )

    latest = (
        MissionNodeSnapshot.objects.filter(instance=instance, node=node)
        .values("participant")
        .annotate(latest=Max("pk"))
        .values("latest")
    )
    return MissionSupportDeclaration.objects.filter(instance=instance, snapshot__in=latest)


def _participant_or_raise(instance: MissionInstance, character: ObjectDB) -> MissionParticipant:
    """Return the participant row or raise BeatActionError."""
    from world.missions.services.play import BeatActionError  # noqa: PLC0415

    participant = instance.participants.filter(character_id=character.pk).first()
    if participant is None:
        raise BeatActionError(_ERR_NOT_PARTICIPANT)
    return participant


def _resolve_move_source(
    source_kind: str,
    source_id: int,
) -> MissionAssistPattern | MissionNodeSupportOption:
    """Look up the support move source by kind and id."""
    from world.missions.services.play import BeatActionError  # noqa: PLC0415

    if source_kind == "pattern":  # noqa: STRING_LITERAL
        from world.missions.models import MissionAssistPattern  # noqa: PLC0415

        return MissionAssistPattern.objects.get(pk=source_id)
    if source_kind == "gem":  # noqa: STRING_LITERAL
        from world.missions.models import MissionNodeSupportOption  # noqa: PLC0415

        return MissionNodeSupportOption.objects.get(pk=source_id)
    raise BeatActionError(_ERR_UNKNOWN_SOURCE.format(kind=source_kind))


def _support_roll(
    instance: MissionInstance,
    character: ObjectDB,
    move: MissionAssistPattern | MissionNodeSupportOption,
) -> CheckResult:
    """The support move's check; a cast of the technique that opened it, when one did (#5503).

    The cast's value counts where a standing one would, through the check type's capability
    links (``cast_link_points``); a cast's pull bonus counts too.
    """

    def roll(value: int = 0, pull_bonus: int = 0) -> CheckResult:
        linked = (
            cast_link_points(move.support_check_type, move.capability_id, value)
            if move.capability_id
            else 0
        )
        return perform_check(
            character,
            move.support_check_type,
            target_difficulty=normal_at_own_level(
                move.difficulty_level, mission_level(instance.template)
            ),
            extra_modifiers=pull_bonus + linked,
            situation_ctx=mission_situation_ctx(character, instance),
        )

    cast = technique_to_cast(character, move.capability) if move.capability_id else None
    if cast is None:
        return roll()

    return cast_for_roll(character, cast.source_id, cast.capability_id, roll)


def _roll_and_bank(  # noqa: PLR0913
    instance: MissionInstance,
    node: MissionNode,
    character: ObjectDB,
    participant: MissionParticipant,
    move: MissionAssistPattern | MissionNodeSupportOption,
    source_kind: str,
) -> tuple[MissionSupportDeclaration, CheckResult]:
    """Guard, roll, bank easing, fire complication, mint deed + declaration.

    Somebody who joined after the group reached ``node`` has no snapshot here yet, and gets
    the one the others got on arrival (#5780).
    """
    from world.checks.consequence_resolution import (  # noqa: PLC0415
        PendingResolution,
    )
    from world.missions.models import (  # noqa: PLC0415
        MissionDeedRecord,
        MissionNodeSnapshot,
        MissionSupportDeclaration,
    )
    from world.missions.services.play import (  # noqa: PLC0415
        _ERR_PAUSED_FOR_ENCOUNTER,
        BeatActionError,
        _fight_pause_on,
    )

    with transaction.atomic():
        # Help sent twice at once: the second waits here and then finds the first.
        if lock_run(instance)[:2] != (MissionStatus.ACTIVE, node.pk):
            raise BeatActionError(_ERR_NODE_RESOLVED)
        # The group's fight may have begun while the help waited.
        if _fight_pause_on(instance):
            raise BeatActionError(_ERR_PAUSED_FOR_ENCOUNTER)
        declared = current_support_declarations(instance, node)
        if declared.filter(participant=participant).exists():
            raise BeatActionError(_ERR_ALREADY_DECLARED)
        if declared.count() >= node.max_support:
            raise BeatActionError(_ERR_CAP_REACHED)
        snapshot = (
            MissionNodeSnapshot.objects.filter(
                instance=instance, node=node, participant=participant
            )
            .order_by("-pk")
            .first()
        )
        if snapshot is None:
            (snapshot,) = write_node_snapshots(instance, node, [participant])
        activate_stakes_for_party(instance)

        result = _support_roll(instance, character, move)
        is_success = result.success_level >= SUCCESS_LEVEL
        easing_banked = move.easing if is_success else 0

        if not is_success and move.complication_consequence_id is not None:
            context = ResolutionContext(
                character=character,
                mission_instance=instance,
            )
            apply_resolution(
                PendingResolution(result, move.complication_consequence),
                context,
            )

        first_option = node.options.first()
        MissionDeedRecord.objects.create(
            instance=instance,
            actor=character.sheet_data,
            node=node,
            option=first_option,
            outcome=result.outcome,
        )

        decl_kwargs: dict[str, object] = {
            "instance": instance,
            "snapshot": snapshot,
            "participant": participant,
            "outcome": result.outcome,
            "easing_banked": easing_banked,
        }
        if source_kind == "pattern":  # noqa: STRING_LITERAL
            decl_kwargs["pattern"] = move
        else:
            decl_kwargs["support_option"] = move
        return MissionSupportDeclaration.objects.create(**decl_kwargs), result


def declare_support(
    instance: MissionInstance,
    character: ObjectDB,
    *,
    source_kind: str,
    source_id: int,
) -> MissionSupportDeclaration:
    """Declare a support move, roll the check, and bank easing or fire complication.

    Guards (participant, node unresolved, no existing declaration, cap)
    inside ``transaction.atomic``. Rolls ``perform_check`` at the move's
    difficulty. On success banks easing; on failure fires the complication
    consequence (if any) on the helper via the existing consequence pipeline.
    Mints the helper's ``MissionDeedRecord`` and emits per-actor STORY prose
    + room ambient stir.

    A declaration takes the place of the helper's pick/vote in the group
    flow.
    """
    from world.checks.serializers import rolled_check_line  # noqa: PLC0415
    from world.checks.text import check_line_text  # noqa: PLC0415
    from world.missions.services.play import BeatActionError  # noqa: PLC0415
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import (  # noqa: PLC0415
        emit_ambient_room_stir,
        send_narrative_message,
    )

    participant = _participant_or_raise(instance, character)
    node = instance.current_node
    if node is None or instance.status != "active":  # noqa: STRING_LITERAL
        raise BeatActionError(_ERR_NODE_RESOLVED)

    # A move is taken from the list this character is offered now, as an option is.
    if not any(
        offered.source_kind == source_kind and offered.source_id == source_id
        for offered in support_moves_for(instance, node, character)
        if not offered.rumored
    ):
        raise BeatActionError(_ERR_NOT_OFFERED)
    move = _resolve_move_source(source_kind, source_id)
    declaration, result = _roll_and_bank(instance, node, character, participant, move, source_kind)

    # Emit per-actor STORY + room ambient stir (outside atomic, like group
    # resolution so narrative side-effects don't roll back with a retry).
    from world.missions.models import MissionAssistPattern  # noqa: PLC0415

    move_label = (
        (move.name if isinstance(move, MissionAssistPattern) else "")
        or move.flavor_template
        or "Support"
    )
    story_text = move.flavor_template or f"Support declared: {move_label}"
    try:
        sheet = character.sheet_data
    except AttributeError:
        sheet = None
    if sheet is not None:
        send_narrative_message(
            recipients=[sheet],
            body=story_text,
            category=NarrativeCategory.STORY,
            ooc_note=f"Mission support declared (instance #{instance.pk}).",
        )
        # The helper always reads how their own roll went: help that comes last ends the beat,
        # and its answer tells only what the group came to (#5786).
        send_narrative_message(
            recipients=[sheet],
            body=check_line_text(rolled_check_line(result, sheet), who="You"),
            category=NarrativeCategory.STORY,
            ooc_note=f"Mission support roll (instance #{instance.pk}).",
            frame_tags={"roll_result": True},
        )
    anchor_room = instance.anchor_room
    if anchor_room is not None:
        emit_ambient_room_stir(anchor_room.objectdb)

    return declaration
