"""Copy services for the Mission Studio authoring tool (Phase D D4.2).

Three operations:
- ``copy_template`` — duplicate a whole MissionTemplate (including its
  full graph: every node + support option + option + opponent line +
  route + candidate + reward + renown award). All route, branch and
  track targets stay internal to the new template (clone-to-clone
  re-pointing). Lands staff-only (visibility=RESTRICTED + empty rule,
  #870) so the author can fix flavor before opening it up.
- ``copy_node`` — duplicate a single node within its current template
  (with its options/routes/candidates/rewards). Routes keep their
  original target_node FKs — the copy is "stuck" until the author
  re-wires. Useful for "duplicate this branch's entry point and edit".
- ``copy_subtree`` — duplicate a node + every downstream node reachable
  via route, candidate, branch and track targets (BFS), all within the
  same template. All those targets within the copied closure are
  re-pointed to the corresponding copies. Because the closure is
  full-reachability, there are no "external" targets — every target in
  the template is also copied. (If you want
  a narrower copy that DOES leave external routes, that's a future
  enhancement; the design called for that escape valve but the
  full-closure semantics make it unnecessary today.)

Every copied flavor field is marked ``needs_rewrite=True`` per design
§10: copy creates an inheritance signal, not a fait accompli.

Atomic — each function runs inside a single transaction so partial
copies never persist.
"""

from __future__ import annotations

from collections import deque

from django.db import transaction
from django.db.models import Prefetch

from world.missions.constants import DURABLE_EXTERNAL_ACTS, MissionVisibility
from world.missions.models import (
    MissionNode,
    MissionNodeSupportOption,
    MissionOption,
    MissionOptionOpponentLine,
    MissionOptionRoute,
    MissionOptionRouteCandidate,
    MissionOptionRouteReward,
    MissionRenownAward,
    MissionTemplate,
)
from world.missions.services.themes import forget_themes
from world.standoffs.models import OpponentLineDrive, OpponentLineFactionRuleSuppression


def _copy_node_into(
    template: MissionTemplate,
    source: MissionNode,
    new_key: str,
) -> MissionNode:
    """Clone ``source`` into ``template`` with the given key.

    Flavor fields marked needs_rewrite. NOT recursive — only copies the
    node row itself plus its locations and support options. The caller
    copies the options and sets the track targets once every node exists.
    """
    new_node = MissionNode.objects.create(
        template=template,
        key=new_key,
        is_entry=False,  # copies are never entry nodes — author flips manually
        conflict_mode=source.conflict_mode,
        joint_combine=source.joint_combine,
        joint_count=source.joint_count,
        deny_all_riders=source.deny_all_riders,
        location_mode=source.location_mode,
        target_area=source.target_area,
        max_support=source.max_support,
        track_successes=source.track_successes,
        track_failures=source.track_failures,
        track_success_beat_outcome=source.track_success_beat_outcome,
        track_failure_beat_outcome=source.track_failure_beat_outcome,
        editor_x=source.editor_x,
        editor_y=source.editor_y,
        flavor_text=source.flavor_text,
        flavor_text_needs_rewrite=True,
    )
    new_node.allowed_riders.set(source.allowed_riders.all())
    new_node.locations.set(source.locations.all())
    _copy_support_options_into(new_node, source)
    return new_node


def _copy_support_options_into(new_node: MissionNode, source: MissionNode) -> None:
    """Clone the node's authored support options."""
    for support in source.support_options.all():
        MissionNodeSupportOption.objects.create(
            node=new_node,
            capability=support.capability,
            qualifier_rule=dict(support.qualifier_rule or {}),
            support_check_type=support.support_check_type,
            difficulty_level=support.difficulty_level,
            easing=support.easing,
            complication_consequence=support.complication_consequence,
            flavor_template=support.flavor_template,
            rumor_text=support.rumor_text,
            suppress_patterns=support.suppress_patterns,
        )


def _copied_or_original(
    target: MissionNode | None, node_map: dict[int, MissionNode] | None
) -> MissionNode | None:
    """The copy of ``target`` when it is part of this copy, else ``target`` itself."""
    if target is None:
        return None
    return (node_map or {}).get(target.pk, target)


def _copy_track_targets(
    source: MissionNode, new_node: MissionNode, node_map: dict[int, MissionNode] | None
) -> None:
    """Point a copied track node at its destinations, re-pointed where they were copied."""
    if not source.is_track:
        return
    new_node.track_success_target = _copied_or_original(source.track_success_target, node_map)
    new_node.track_failure_target = _copied_or_original(source.track_failure_target, node_map)
    new_node.save(update_fields=["track_success_target", "track_failure_target"])


def _copy_option_into(
    new_node: MissionNode,
    source_option: MissionOption,
    node_map: dict[int, MissionNode] | None,
) -> MissionOption:
    """Clone ``source_option`` and its opponent lines onto ``new_node``. Flavor needs_rewrite."""
    new_option = MissionOption.objects.create(
        node=new_node,
        order=source_option.order,
        key=source_option.key,
        option_kind=source_option.option_kind,
        source_kind=source_option.source_kind,
        visibility_rule=dict(source_option.visibility_rule or {}),
        authored_check_type=source_option.authored_check_type,
        authored_base_risk=source_option.authored_base_risk,
        difficulty_word=source_option.difficulty_word,
        authored_ic_framing=source_option.authored_ic_framing,
        authored_ic_framing_needs_rewrite=True,
        branch_target=_copied_or_original(source_option.branch_target, node_map),
        challenge=source_option.challenge,
        required_act=source_option.required_act,
        encounter_risk_level=source_option.encounter_risk_level,
        opens_as_standoff=source_option.opens_as_standoff,
        opposition_sheet=source_option.opposition_sheet,
        opposition_check_type=source_option.opposition_check_type,
        spawns_instance=source_option.spawns_instance,
        instance_name=source_option.instance_name,
        instance_description=source_option.instance_description,
        instance_area=source_option.instance_area,
    )
    new_option.locations.set(source_option.locations.all())
    new_option.themes.set(source_option.themes.all())
    forget_themes(new_option)
    _copy_opponent_lines_into(new_option, source_option)
    return new_option


def _copy_opponent_lines_into(new_option: MissionOption, source_option: MissionOption) -> None:
    """Clone an ENCOUNTER option's opponent lines with their placement edits.

    The edit rows are copied as stored rather than through ``save_placement``, which
    would refuse the whole copy over an edit the creature template has outgrown.
    """
    for line in source_option.opponent_lines.all():
        new_line = MissionOptionOpponentLine.objects.create(
            option=new_option,
            creature_template=line.creature_template,
            count=line.count,
            position_name=line.position_name,
            order=line.order,
            cause_override=line.cause_override,
            cause_margin_override=line.cause_margin_override,
            organization=line.organization,
        )
        for drive in line.drive_edits.all():
            OpponentLineDrive.objects.create(
                mission_line=new_line, property=drive.property, strength=drive.strength
            )
        for suppression in line.faction_rule_suppressions.all():
            OpponentLineFactionRuleSuppression.objects.create(
                mission_line=new_line, faction_rule=suppression.faction_rule
            )


def _copy_route_into(
    new_option: MissionOption,
    source_route: MissionOptionRoute,
    target_node: MissionNode | None,
    *,
    needs_rewrite: bool,
) -> MissionOptionRoute:
    """Clone a route onto ``new_option`` with the resolved target_node."""
    return MissionOptionRoute.objects.create(
        option=new_option,
        outcome_tier=source_route.outcome_tier,
        target_node=target_node,
        is_random_set=source_route.is_random_set,
        consequence=source_route.consequence,
        outcome_text=source_route.outcome_text,
        outcome_text_needs_rewrite=needs_rewrite,
        beat_outcome=source_route.beat_outcome,
    )


def _copy_candidates_into(
    new_route: MissionOptionRoute,
    source_route: MissionOptionRoute,
    node_map: dict[int, MissionNode],
) -> None:
    """Clone candidates of ``source_route`` onto ``new_route``.

    Candidate target_node FKs respect the same internal/external rule
    as their parent route — internal targets are re-pointed; external
    targets land null + flagged.
    """
    for cand in source_route.cached_candidates:
        if cand.target_node_id and cand.target_node_id in node_map:
            new_target = node_map[cand.target_node_id]
            needs_rewrite = True  # always flag copied candidate text
        else:
            new_target = cand.target_node  # external — keep pointer
            needs_rewrite = True
        new_candidate = MissionOptionRouteCandidate.objects.create(
            route=new_route,
            target_node=new_target,
            weight=cand.weight,
            consequence=cand.consequence,
            outcome_text=cand.outcome_text,
            outcome_text_needs_rewrite=needs_rewrite,
        )
        _copy_rewards(cand, route=None, candidate=new_candidate)


def _copy_rewards(
    source: MissionOptionRoute | MissionOptionRouteCandidate,
    *,
    route: MissionOptionRoute | None,
    candidate: MissionOptionRouteCandidate | None,
) -> None:
    """Clone ``source``'s reward lines onto the new route or the new candidate."""
    for reward in source.cached_reward_templates:
        MissionOptionRouteReward.objects.create(
            route=route,
            candidate=candidate,
            kind=reward.kind,
            sink=reward.sink,
            amount=reward.amount,
            ref=reward.ref,
            resonance=reward.resonance,
            item_template=reward.item_template,
            followon_offer=reward.followon_offer,
            followon_message=reward.followon_message,
            followon_expiry_hours=reward.followon_expiry_hours,
            contract_holder_only=reward.contract_holder_only,
            sequence=reward.sequence,
        )


def _copy_renown_awards(new_route: MissionOptionRoute, source_route: MissionOptionRoute) -> None:
    """Clone the renown awards of ``source_route`` onto ``new_route``."""
    for award in source_route.renown_awards.all():
        new_award = MissionRenownAward.objects.create(
            route=new_route,
            magnitude=award.magnitude,
            risk=award.risk,
            reach_override=award.reach_override,
            contract_holder_only=award.contract_holder_only,
            sequence=award.sequence,
        )
        new_award.archetypes.set(award.archetypes.all())


def _copy_options_routes_rewards(
    source_node: MissionNode,
    new_node: MissionNode,
    node_map: dict[int, MissionNode] | None = None,
) -> None:
    """Walk source_node's options/routes/candidates/rewards into new_node.

    ``node_map`` maps {source_node_id: copied_node} so route, branch and
    track targets that point into the copied set get re-pointed. When
    ``node_map`` is None (single-node copy) they keep their original
    pointers, and routes are still marked needs_rewrite (the author has
    to re-think the copy). A copy that is not the entry step leaves out the
    choices only an entry step may hold.
    """
    _copy_track_targets(source_node, new_node, node_map)
    for source_option in source_node.cached_options:
        if source_option.required_act in DURABLE_EXTERNAL_ACTS and not new_node.is_entry:
            # Only an entry step may hold a "wove a thread" or "swore to a covenant"
            # choice, and a copy of a step is not one, so the copy leaves it out.
            continue
        new_option = _copy_option_into(new_node, source_option, node_map)
        for source_route in source_option.cached_routes:
            if node_map and source_route.target_node_id in node_map:
                # Internal target — re-point to the copy.
                new_target = node_map[source_route.target_node_id]
                needs_rewrite = True  # still copied content; flavor flagged
            else:
                # External (or no map) — keep original pointer for now;
                # author can re-wire. Flag it loudly.
                new_target = source_route.target_node
                needs_rewrite = True
            new_route = _copy_route_into(
                new_option,
                source_route,
                new_target,
                needs_rewrite=needs_rewrite,
            )
            _copy_candidates_into(new_route, source_route, node_map or {})
            _copy_rewards(source_route, route=new_route, candidate=None)
            _copy_renown_awards(new_route, source_route)


@transaction.atomic
def copy_template(source: MissionTemplate, *, new_name: str | None = None) -> MissionTemplate:
    """Duplicate a whole template + its graph.

    If ``new_name`` is None, derives one via ``next_available_name`` from
    ``"<source.name> (copy)"``. Caller-provided ``new_name`` is also
    auto-suffixed if it collides — copy never errors on name conflict.
    All route, branch and track targets stay internal (re-pointed to copies).
    Lands staff-only (visibility=RESTRICTED + empty availability_rule,
    #870) so the author can fix flavor before opening it up.
    """
    from django.db import IntegrityError  # noqa: PLC0415

    from world.missions.services.naming import next_available_name  # noqa: PLC0415

    base = new_name if new_name is not None else f"{source.name} (copy)"

    # Build the fields dict once so both INSERT attempts use the same values.
    fields = {
        "summary": source.summary,
        "epilogue": source.epilogue,
        "level_band_min": source.level_band_min,
        "level_band_max": source.level_band_max,
        "risk_tier": source.risk_tier,
        "scope": source.scope,
        "base_weight": source.base_weight,
        "created_in_era": source.created_in_era,
        "report_to_role": source.report_to_role,
        "arc_scope": source.arc_scope,
        "percent_replace": source.percent_replace,
        "cooldown": source.cooldown,
        "reward_group_rule": source.reward_group_rule,
        # Copies always land staff-only: RESTRICTED + empty rule admits no PC
        # (#870 — the emergent in-testing state). The source's rule is NOT
        # carried over, since under visibility=eligibility it would make the
        # copy immediately visible to whoever passes it.
        "availability_rule": {},
        "is_active": source.is_active,
        "visibility": MissionVisibility.RESTRICTED,
    }

    final_name = next_available_name(base, MissionTemplate.objects.all())
    try:
        with transaction.atomic():  # savepoint so the outer atomic isn't poisoned on failure
            new_template = MissionTemplate.objects.create(name=final_name, **fields)
    except IntegrityError:
        # Concurrent create stole our name between the SELECT and INSERT.
        # Recompute the suffix (now seeing the just-committed row) and retry once.
        final_name = next_available_name(base, MissionTemplate.objects.all())
        new_template = MissionTemplate.objects.create(name=final_name, **fields)
    new_template.categories.set(source.categories.all())
    new_template.themes.set(source.themes.all())
    forget_themes(new_template)
    # Prefetch the full graph in one shot so the two-pass iteration below
    # fires a constant number of queries regardless of template size.
    source_nodes = list(
        source.nodes.all().prefetch_related(
            Prefetch("options", queryset=MissionOption.objects.all(), to_attr="cached_options"),
            Prefetch(
                "cached_options__routes",
                queryset=MissionOptionRoute.objects.all(),
                to_attr="cached_routes",
            ),
            Prefetch(
                "cached_options__cached_routes__candidates",
                queryset=MissionOptionRouteCandidate.objects.all(),
                to_attr="cached_candidates",
            ),
            Prefetch(
                "cached_options__cached_routes__reward_templates",
                queryset=MissionOptionRouteReward.objects.all(),
                to_attr="cached_reward_templates",
            ),
        )
    )
    # First pass — clone every node so the node_map is complete before
    # we wire routes.
    node_map: dict[int, MissionNode] = {}
    for source_node in source_nodes:
        new_node = _copy_node_into(new_template, source_node, source_node.key)
        # Preserve is_entry from source for whole-template copy — every
        # template needs exactly one entry node, and the source's was
        # already valid.
        if source_node.is_entry:
            new_node.is_entry = True
            new_node.save(update_fields=["is_entry"])
        node_map[source_node.pk] = new_node
    # Second pass — wire options/routes/candidates/rewards now that we
    # can re-point internal target_node FKs.
    for source_node in source_nodes:
        new_node = node_map[source_node.pk]
        _copy_options_routes_rewards(source_node, new_node, node_map)
    return new_template


@transaction.atomic
def copy_node(source: MissionNode, *, new_key: str) -> MissionNode:
    """Duplicate a single node within its current template.

    Options/routes/candidates/rewards copied. Route target_node FKs keep
    pointing at the originals (the copy is "stuck" until the author
    re-wires); routes are flagged needs_rewrite.
    """
    new_node = _copy_node_into(source.template, source, new_key)
    _copy_options_routes_rewards(source, new_node, node_map=None)
    return new_node


def _reachable_closure(source: MissionNode) -> dict[int, MissionNode]:
    """BFS from ``source`` along route, candidate, branch and track targets.

    Only follows targets within the same template (defense — the model
    doesn't enforce same-template, but the authoring design assumes it).
    Returns ``{source_pk: node_instance}`` for every reachable node
    including the source itself.
    """
    reachable: dict[int, MissionNode] = {source.pk: source}
    queue: deque[MissionNode] = deque([source])
    while queue:
        node = queue.popleft()
        _enqueue_target(
            node.track_success_target_id, node.track_success_target, source, reachable, queue
        )
        _enqueue_target(
            node.track_failure_target_id, node.track_failure_target, source, reachable, queue
        )
        for option in node.cached_options:
            _enqueue_target(option.branch_target_id, option.branch_target, source, reachable, queue)
            for route in option.cached_routes:
                _enqueue_target(route.target_node_id, route.target_node, source, reachable, queue)
                for cand in route.cached_candidates:
                    _enqueue_target(cand.target_node_id, cand.target_node, source, reachable, queue)
    return reachable


def _enqueue_target(
    target_id: int | None,
    target: MissionNode | None,
    source: MissionNode,
    reachable: dict[int, MissionNode],
    queue: deque[MissionNode],
) -> None:
    """Add ``target`` to the reachable set + BFS queue if eligible."""
    if not target_id or target_id in reachable or target is None:
        return
    if target.template_id != source.template_id:
        return
    reachable[target_id] = target
    queue.append(target)


@transaction.atomic
def copy_subtree(source: MissionNode, *, new_key_prefix: str) -> MissionNode:
    """Duplicate ``source`` and every downstream node within the same template.

    Reachability is the full BFS closure (see ``_reachable_closure``).
    Targets within the copy are re-pointed to the corresponding copies;
    by definition the closure has no external targets in this template.
    """
    reachable = _reachable_closure(source)
    # First pass — clone every node so the node_map is complete before
    # we wire routes.
    node_map: dict[int, MissionNode] = {}
    for source_pk, src_node in reachable.items():
        new_key = f"{new_key_prefix}-{src_node.key}"
        new_node = _copy_node_into(source.template, src_node, new_key)
        node_map[source_pk] = new_node
    # Second pass — wire options/routes/candidates/rewards.
    for source_pk, src_node in reachable.items():
        _copy_options_routes_rewards(src_node, node_map[source_pk], node_map)
    return node_map[source.pk]
