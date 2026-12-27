"""Authoring, query, and movement services for the positioning system.

Positions + edges are room-anchored. A walker crosses an edge unless
``edge_blocks_crossing`` says no: an active gating challenge or a hard seal. A
resolved gate opens a sealed wall (#4606). How other movers cross is
``edge_crossing_cost`` by ``CreatureTraversal``, and ``find_path`` routes over it;
``strike_reaches`` is the reach rule for a strike's delivery (#4607). Every
position write goes through ``_commit_position``. A roofed position and a screened
position are cover facts the reach rules and the route search read directly (#4608).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
import heapq
from itertools import pairwise
from typing import TYPE_CHECKING

from django.db.models import Q

from world.areas.positioning.constants import (
    AERIAL_PROPERTY_NAME,
    CONJURED_BARRIER_CHALLENGE_NAME,
    EDGELESS_TRAVERSALS,
    CreatureTraversal,
    PositionKind,
    RampartSignature,
    ReactionReach,
)
from world.areas.positioning.exceptions import PositionError, PositionTransitionError
from world.areas.positioning.models import (
    BlueprintEdge,
    BlueprintFeature,
    BlueprintPosition,
    FeatureType,
    ObjectPosition,
    Position,
    PositionBlueprint,
    PositionEdge,
    PositionFeature,
    PositionShelter,
    Rampart,
    RampartElementProfile,
    invalidate_position_graph_caches,
)
from world.mechanics.meters import advance, definition, keys as meter_keys
from world.mechanics.meters.runtime import advance_clock
from world.mechanics.models import ChallengeInstance, ChallengeTemplate

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.conditions.models import DamageType


@dataclass(frozen=True)
class PositionAdjacency:
    """Adjacency entry for a single position under ADJACENT-reach semantics.

    ``adjacent_position_ids`` contains every position reachable from
    ``position_id`` via a single passable edge, regardless of gating
    challenges (matching ``position_reachable``'s ADJACENT semantics:
    gating challenges gate movement, not reach).
    """

    position_id: int
    adjacent_position_ids: list[int] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Authoring / mutation
# ---------------------------------------------------------------------------


def create_position(
    room: ObjectDB,
    name: str,
    *,
    kind: str = PositionKind.FEATURE,
    description: str = "",
) -> Position:
    """Create and return a new Position in the given room."""
    return Position.objects.create(room=room, name=name, kind=kind, description=description)


def set_position_cover(position: Position, *, roofed: bool, screens_ranged: bool) -> Position:
    """Mark ``position`` roofed and/or screened (#4608) and drop the room's cached graph.

    The reach rules and the route search read the flags off the position itself, so
    the aerial layer is left as it is: a roof closes the vertical edge without any
    change to that edge's row.
    """
    position.is_roofed = roofed
    position.screens_ranged = screens_ranged
    position.save(update_fields=["is_roofed", "screens_ranged"])
    invalidate_position_graph_caches(position.room)
    return position


def remove_position(position: Position) -> None:
    """Delete a position (cascades to edges and occupancy rows)."""
    position.delete()


def connect_positions(
    a: Position,
    b: Position,
    *,
    is_passable: bool = True,
    gating_challenge: ChallengeInstance | None = None,
    flight_ward_level: int = 0,
) -> PositionEdge:
    """Create a traversable edge between two positions, ordered canonically.

    The smaller-pk position becomes position_a (canonical ordering).
    Calls full_clean() before save so cross-room / self-loop constraints fire.
    """
    if a.pk > b.pk:
        a, b = b, a
    edge = PositionEdge(
        position_a=a,
        position_b=b,
        is_passable=is_passable,
        gating_challenge=gating_challenge,
        flight_ward_level=flight_ward_level,
    )
    edge.full_clean()
    edge.save()
    return edge


def disconnect_positions(a: Position, b: Position) -> None:
    """Remove the edge between two positions (order-independent)."""
    lo, hi = (a, b) if a.pk < b.pk else (b, a)
    # QuerySet.delete() bypasses PositionEdge.delete()'s targeted cache pops.
    PositionEdge.objects.filter(position_a=lo, position_b=hi).delete()
    invalidate_position_graph_caches(lo.room)


# ---------------------------------------------------------------------------
# Conjured obstacles (#2019)
# ---------------------------------------------------------------------------


def create_conjured_obstacle(  # noqa: PLR0913
    position_a: Position,
    position_b: Position,
    *,
    caster_sheet: CharacterSheet | None,
    integrity: int | None,
    source_rampart: Rampart | None = None,
    duration_rounds: int | None = None,
    gating_challenge: ChallengeInstance | None = None,
    flight_ward_level: int = 0,
) -> PositionEdge:
    """Seal the edge between two positions as a conjured obstacle.

    Uses update_or_create: if an edge already exists (staff-authored passable
    edge), updates it to impassable + sets duration/owner. At expiry/teardown,
    the edge is restored to passable (preserving the base edge).

    Last-writer-wins for concurrent barricades on the same edge: the later spell
    takes the row, including its integrity and Rampart link (#4606), so a Rampart
    collapse never opens an edge a later Barricade took over. A gating challenge
    the overwrite displaces is released (deactivated once nothing gates on it).

    ``integrity`` is the wall's strength. A Rampart's seal passes ``source_rampart``
    instead and stores no integrity of its own (the Rampart holds it); every other
    conjured wall passes an integer.
    """
    if (source_rampart is None) == (integrity is None):
        msg = "A conjured wall takes an integrity, or a Rampart that holds it, not both."
        raise ValueError(msg)
    if integrity is not None and integrity < 1:
        msg = "A conjured wall's integrity must be at least 1."
        raise ValueError(msg)
    if position_a.pk > position_b.pk:
        position_a, position_b = position_b, position_a
    previous = (
        PositionEdge.objects.filter(position_a=position_a, position_b=position_b)
        .select_related("gating_challenge")
        .first()
    )
    # Only a conjured wall's own gate is released; a staff-authored gate the spell
    # covers (a chasm's crossing) may be a room challenge in its own right.
    displaced_gate = (
        previous.gating_challenge if previous is not None and _is_conjured(previous) else None
    )
    wall_integrity = integrity
    edge, _created = PositionEdge.objects.update_or_create(
        position_a=position_a,
        position_b=position_b,
        defaults={
            "is_passable": False,
            "duration_rounds": duration_rounds,
            "created_by_sheet": caster_sheet,
            "gating_challenge": gating_challenge,
            "flight_ward_level": flight_ward_level,
            "integrity": wall_integrity,
            "max_integrity": wall_integrity,
            "source_rampart": source_rampart,
        },
    )
    if displaced_gate is not None and displaced_gate != gating_challenge:
        _release_gate(displaced_gate)
    _ward_aerial_twin_edge(edge)
    return edge


def _is_conjured(edge: PositionEdge) -> bool:
    """Whether ``edge`` currently holds a conjured wall (a caster, a duration, a
    strength or a Rampart link), as opposed to its staff-authored state."""
    return (
        edge.created_by_sheet_id is not None
        or edge.duration_rounds is not None
        or edge.integrity is not None
        or edge.source_rampart_id is not None
    )


def edge_blocks_crossing(edge: PositionEdge) -> bool:
    """The walker rule (#4606): whether a mover on foot is stopped by ``edge``.

    Reads only the edge row. An active gating challenge blocks. A sealed edge with
    no gating challenge is a hard seal and blocks. A sealed edge whose challenge is
    no longer active is open: a resolved climb or breach leaves ``is_passable=False``
    on the row, and nothing flips it back. A deleted challenge (``SET_NULL``) reads
    as a hard seal, so the wall fails closed; it still falls through integrity,
    duration or a Rampart collapse. Reach (``position_reachable``) ignores gates.
    """
    if edge.gating_challenge_id is not None:
        return edge.gating_challenge.is_active
    return not edge.is_passable


def _release_gate(challenge: ChallengeInstance) -> None:
    """End a wall's gating challenge once no edge gates on it any more.

    One Rampart's sealed edges share a single challenge, so it stays live while any
    of them still points at it. The challenge is deactivated, never deleted on its own: a
    deleted challenge would turn the edges still pointing at it into hard seals. Saved
    through the instance so the identity-mapped row sees the change. A conjured wall's own
    prop goes with it (``_destroy_wall_prop``), whether the wall was broken or ended any other
    way.
    """
    if PositionEdge.objects.filter(gating_challenge=challenge).exists():
        return
    if challenge.is_active:
        challenge.is_active = False
        challenge.save(update_fields=["is_active"])
    _destroy_wall_prop(challenge)


def _destroy_wall_prop(challenge: ChallengeInstance) -> None:
    """Remove the prop a conjured wall's challenge was embodied by (the spell mints one each).

    The prop is a bare game object, never an item, so Evennia's own delete is the destroy
    path; its challenge instance, its damage row and its property rows go with it. Only the
    Conjured Barrier's challenge has a prop of its own: a blueprint edge's challenge is
    embodied by the room, and a staff-placed gate by whatever staff chose, and neither is
    ever deleted here. A minted prop stands nowhere (no location), so anything placed in the
    world, a room, a character or an item's game object, is never taken for one.

    The challenge's rows go with the prop (its roll records and declarations cascade): the wall
    is gone, so nothing is left for them to describe.
    """
    if challenge.template.name != CONJURED_BARRIER_CHALLENGE_NAME:
        return
    prop = challenge.target_object
    if prop.pk == challenge.location_id or prop.db_location_id is not None:
        return
    prop.delete()


def restore_edge(edge: PositionEdge) -> None:
    """Open a conjured wall again: the one restore for every way a wall ends (#4606).

    Sets the edge passable and clears its duration, caster, integrity, Rampart link
    and gating challenge. The challenge is deactivated once no other edge still gates on it,
    so a climb no longer shows for a wall that is gone, and a conjured wall's prop is
    destroyed with it.
    """
    gate = edge.gating_challenge
    edge.is_passable = True
    edge.duration_rounds = None
    edge.created_by_sheet = None
    edge.integrity = None
    edge.max_integrity = None
    edge.source_rampart = None
    edge.gating_challenge = None
    edge.save(
        update_fields=[
            "is_passable",
            "duration_rounds",
            "created_by_sheet",
            "integrity",
            "max_integrity",
            "source_rampart",
            "gating_challenge",
        ]
    )
    if gate is not None:
        _release_gate(gate)


def damage_barrier(edge: PositionEdge, chip: int, *, damage_type: DamageType | None = None) -> bool:
    """Chip the wall on ``edge`` by ``chip``. Returns True when the wall fell.

    The one mutation seam for wall integrity (#4606). A Rampart's seal routes to
    ``damage_rampart`` through the element resist the interception path uses (a
    melee, single-target strike: the element's resist row for ``damage_type``),
    floored at 1, so its collapse opens every edge it sealed. A plain conjured
    wall has no resist and loses integrity, and is restored at 0. An
    indestructible edge (no integrity) takes nothing. Integrity is shared, so
    several strikers in one round add up when each calls this once per chip.
    """
    if edge.source_rampart_id is not None:
        rampart = edge.source_rampart
        resisted = max(1, chip - rampart.element_profile.base_resist(damage_type))
        return damage_rampart(rampart, resisted)
    if edge.integrity is None:
        return False
    remaining = edge.integrity - chip
    if remaining <= 0:
        restore_edge(edge)
        return True
    edge.integrity = remaining
    edge.save(update_fields=["integrity"])
    return False


def teardown_conjured_obstacles(room: ObjectDB) -> None:
    """Restore all conjured obstacles in a room (scene end).

    Edges that pre-existed (had an edge before the obstacle was created) are
    restored to passable. Staff-authored edges (null created_by_sheet) are
    never touched.
    """
    conjured = PositionEdge.objects.filter(
        created_by_sheet__isnull=False,
        position_a__room=room,
    ).select_related("gating_challenge")
    for edge in conjured:
        restore_edge(edge)


def expire_obstacle_rounds(room: ObjectDB) -> None:
    """Decrement duration_rounds on conjured obstacles in the room.

    At 0, restore-to-passable (preserve the base edge). Staff-authored edges
    (null duration_rounds) are never decremented.
    """
    expiring = PositionEdge.objects.filter(
        duration_rounds__isnull=False,
        position_a__room=room,
    ).select_related("gating_challenge")
    for edge in expiring:
        edge.duration_rounds -= 1
        if edge.duration_rounds <= 0:
            restore_edge(edge)
        else:
            edge.save(update_fields=["duration_rounds"])


# ---------------------------------------------------------------------------
# Ramparts (#2209)
# ---------------------------------------------------------------------------


def raise_rampart(  # noqa: PLR0913
    position: Position,
    *,
    caster_sheet: CharacterSheet | None,
    element_profile: RampartElementProfile,
    integrity: int,
    duration_rounds: int | None = None,
    gating_challenge: ChallengeInstance | None = None,
) -> Rampart:
    """Raise a living barrier on position, replacing any existing one there.

    update_or_create keyed on position: re-casting on an already-warded position
    replaces it (last-writer-wins, mirrors create_conjured_obstacle) and resets
    max_integrity to the fresh cast's integrity. When element_profile's
    signature_behavior is SEAL_EDGES, also seals every PositionEdge touching this
    position via create_conjured_obstacle, sharing the same caster/duration/
    gating_challenge — Stone is a wall, not just a ward.
    """
    rampart, _created = Rampart.objects.update_or_create(
        position=position,
        defaults={
            "element_profile": element_profile,
            "integrity": integrity,
            "max_integrity": integrity,
            "created_by_sheet": caster_sheet,
            "duration_rounds": duration_rounds,
        },
    )
    advance(
        rampart,
        "rampart",
        "cast",
        integrity,
        field="integrity",
        round_number=0,
        facts={"maximum": integrity},
        start=True,
    )
    lifetime = definition(rampart, "rampart").duration_rounds
    if lifetime:
        duration_rounds = lifetime
        rampart.duration_rounds = lifetime
        rampart.save(update_fields=["duration_rounds"])
    if element_profile.signature_behavior != RampartSignature.SEAL_EDGES:
        # A recast on the same position keeps the row: a Stone Rampart recast as
        # Fire must not leave Stone's seals behind (#4606).
        unseal_rampart_edges(rampart)
    else:
        touching_edges = PositionEdge.objects.filter(
            Q(position_a=position) | Q(position_b=position)
        )
        for edge in touching_edges:
            create_conjured_obstacle(
                edge.position_a,
                edge.position_b,
                caster_sheet=caster_sheet,
                integrity=None,
                source_rampart=rampart,
                duration_rounds=duration_rounds,
                gating_challenge=gating_challenge,
            )
    return rampart


def rampart_at(position: Position) -> Rampart | None:
    """Return the Rampart raised on position, or None."""
    return Rampart.objects.filter(position=position).first()


def damage_rampart(rampart: Rampart, chip: int) -> bool:
    """Chip rampart.integrity down by chip. Returns True if it collapsed.

    The single mutation seam for rampart integrity — both clash-progress sync
    and combat interception funnel through here so the two never drift apart.
    Deletes the row at 0 (collapse); otherwise saves the reduced integrity.
    """
    return _move_rampart(rampart, "damage", chip)


def restore_rampart(rampart: Rampart, amount: int) -> None:
    """Restore the same integrity that intercepts hits and anchors WARD."""
    _move_rampart(rampart, "restore", amount)


def _move_rampart(rampart: Rampart, event: str, amount: int = 0) -> bool:
    change = advance(
        rampart,
        "rampart",
        event,
        rampart.integrity,
        field="integrity",
        facts={"amount": amount, "maximum": rampart.max_integrity},
        operations={"collapse": lambda _: rampart.delete()},
    )
    return meter_keys.COLLAPSE in change.effects


def expire_rampart_rounds(room: ObjectDB) -> None:
    """Decrement duration_rounds on ramparts in the room; delete at 0.

    Staff-authored ramparts (null duration_rounds) are never decremented.
    Mirrors expire_obstacle_rounds.
    """
    expiring = Rampart.objects.filter(duration_rounds__isnull=False, position__room=room)
    for rampart in expiring:
        spec = definition(rampart, "rampart")
        if spec.tick_rounds and spec.duration_rounds:
            elapsed = spec.duration_rounds - rampart.duration_rounds + 1
            if elapsed < spec.duration_rounds:
                change = advance_clock(
                    rampart,
                    "rampart",
                    "integrity",
                    round_number=elapsed,
                    facts={"maximum": rampart.max_integrity},
                    operations={"collapse": lambda _, wall=rampart: wall.delete()},
                )
                if change and change.closed:
                    continue
        rampart.duration_rounds -= 1
        if rampart.duration_rounds <= 0:
            _move_rampart(rampart, "expire")
        else:
            rampart.save(update_fields=["duration_rounds"])


def teardown_ramparts(room: ObjectDB) -> None:
    """Delete every Rampart in the room (scene end). Mirrors teardown_conjured_obstacles.

    Loops the rows rather than a queryset delete, which would skip
    ``Rampart.delete`` and so leave the edges it sealed shut.
    """
    for rampart in Rampart.objects.filter(position__room=room):
        _move_rampart(rampart, "expire")


def unseal_rampart_edges(rampart: Rampart) -> None:
    """Open every edge ``rampart`` sealed (#4606). ``Rampart.delete`` runs it first,
    and a recast with an element that does not seal runs it too.

    Only edges still linked to this Rampart: a later spell that overwrote an edge
    cleared the link and owns that wall now, so it stays sealed.
    """
    sealed = PositionEdge.objects.filter(source_rampart=rampart).select_related("gating_challenge")
    for edge in sealed:
        restore_edge(edge)


# ---------------------------------------------------------------------------
# Blueprint authoring
# ---------------------------------------------------------------------------

_ERR_BLUEPRINT_CROSS = "Both positions of a blueprint edge must belong to the same blueprint."


def create_blueprint(name: str, *, description: str = "") -> PositionBlueprint:
    """Create and return a new PositionBlueprint."""
    return PositionBlueprint.objects.create(name=name, description=description)


def add_blueprint_position(
    blueprint: PositionBlueprint,
    name: str,
    *,
    kind: str = PositionKind.FEATURE,
    description: str = "",
) -> BlueprintPosition:
    """Create and return a new BlueprintPosition owned by blueprint."""
    return BlueprintPosition.objects.create(
        blueprint=blueprint, name=name, kind=kind, description=description
    )


def connect_blueprint_positions(
    a: BlueprintPosition,
    b: BlueprintPosition,
    *,
    is_passable: bool = True,
    gating_challenge_template: ChallengeTemplate | None = None,
) -> BlueprintEdge:
    """Create a traversable edge between two blueprint positions, ordered canonically.

    The smaller-pk position becomes position_a (canonical ordering), mirroring
    ``connect_positions``. Raises PositionError if a and b belong to different
    blueprints. Calls full_clean() before save so self-loop / canonical-order
    constraints fire. A non-null ``gating_challenge_template`` means
    ``instantiate_blueprint`` mints a live ``ChallengeInstance`` from it when this
    edge is cloned into a room.
    """
    if a.blueprint_id != b.blueprint_id:
        raise PositionError(_ERR_BLUEPRINT_CROSS)
    if a.pk > b.pk:
        a, b = b, a
    edge = BlueprintEdge(
        blueprint=a.blueprint,
        position_a=a,
        position_b=b,
        is_passable=is_passable,
        gating_challenge_template=gating_challenge_template,
    )
    edge.full_clean()
    edge.save()
    return edge


def remove_blueprint(blueprint: PositionBlueprint) -> None:
    """Delete a blueprint (cascades positions and edges)."""
    blueprint.delete()


def instantiate_blueprint(
    blueprint: PositionBlueprint,
    room: ObjectDB,
    *,
    replace: bool = False,
) -> list[Position]:
    """Clone a blueprint's position graph into a room, returning the created Positions.

    Wraps the entire operation in a transaction so a mid-way failure rolls back cleanly.

    A blueprint edge with a ``gating_challenge_template`` mints a live
    ``ChallengeInstance`` when cloned. Restaging with ``replace=True`` deactivates
    (``is_active=False``) any such ``ChallengeInstance`` left behind by the room's
    prior staging — the cascade-delete below removes the old ``PositionEdge`` rows
    but does not touch the ``ChallengeInstance`` they pointed to.

    Args:
        blueprint: The PositionBlueprint to clone.
        room: The target room (ObjectDB) to stage.
        replace: If True, delete any existing positions in the room before staging.
                 Raises PositionError if any existing position has occupants.

    Returns:
        The list of newly-created Position instances.

    Raises:
        PositionError: If the room is already staged and replace=False, or if the
                       room has occupants when replace=True.
    """
    from django.db import transaction

    with transaction.atomic():
        already_staged = Position.objects.filter(room=room).exists()

        if already_staged and not replace:
            msg = "This room is already staged."
            raise PositionError(msg)

        if already_staged and replace:
            if ObjectPosition.objects.filter(position__room=room).exists():
                msg = "Cannot restage an occupied room."
                raise PositionError(msg)
            # Deactivate any gating ChallengeInstance the old edges pointed to — the
            # cascade-delete below removes the PositionEdge rows but does not touch
            # ChallengeInstance (the FK points the other way), which would otherwise
            # dangle as still-active with nothing referencing it.
            stale_challenge_ids = list(
                PositionEdge.objects.filter(
                    position_a__room=room, gating_challenge__isnull=False
                ).values_list("gating_challenge_id", flat=True)
            )
            if stale_challenge_ids:
                ChallengeInstance.objects.filter(pk__in=stale_challenge_ids).update_with_reason(
                    reason="issue #3817: intentional atomic write",
                    is_active=False,
                )
                # Bulk .update() writes the DB row directly, bypassing per-instance
                # .save() — the idmapper identity map never sees it, so any cached
                # ChallengeInstance for these pks would still report is_active=True.
                ChallengeInstance.flush_instance_cache()
            # Cascade deletes PositionEdges and ObjectPositions via FK on_delete=CASCADE.
            # Bulk delete bypasses the per-instance cache pops; an edgeless
            # blueprint would otherwise leave the pre-restage graph cached.
            Position.objects.filter(room=room).delete()
            invalidate_position_graph_caches(room)

        # Build Position instances from the blueprint without hitting the DB per-item.
        blueprint_positions = list(blueprint.positions.all())
        new_positions = [
            Position(
                room=room,
                name=bp_pos.name,
                kind=bp_pos.kind,
                description=bp_pos.description,
                layout_x=bp_pos.layout_x,
                layout_y=bp_pos.layout_y,
                is_roofed=bp_pos.is_roofed,
                area_x=bp_pos.area_x,
                area_y=bp_pos.area_y,
                area_w=bp_pos.area_w,
                area_h=bp_pos.area_h,
                terrain=bp_pos.terrain,
                screens_ranged=bp_pos.screens_ranged,
            )
            for bp_pos in blueprint_positions
        ]
        Position.objects.bulk_create(new_positions)
        # bulk_create bypasses Position.save()'s cache pop (both replace and
        # additive paths need the room's cached graph dropped).
        invalidate_position_graph_caches(room)

        # bulk_create may not populate PKs reliably on SQLite (pre-Django 3.0 behaviour).
        # Re-fetch the freshly created positions for this room and key by name.
        # This is safe because blueprint position names are unique per blueprint, so
        # within this room's newly-created set the name is unambiguous.
        live_map: dict[str, Position] = {
            pos.name: pos for pos in Position.objects.filter(room=room)
        }

        # Reproduce the blueprint's edges in the live graph.
        from world.mechanics.challenge_resolution import instantiate_challenge

        for edge in blueprint.edges.all():
            gating_challenge = None
            if edge.gating_challenge_template_id is not None:
                gating_challenge = instantiate_challenge(
                    edge.gating_challenge_template,
                    location=room,
                    target_object=room,
                )
            connect_positions(
                live_map[edge.position_a.name],
                live_map[edge.position_b.name],
                is_passable=edge.is_passable,
                gating_challenge=gating_challenge,
            )

        # Clone shelter templates into live PositionShelter rows.
        for bp_pos in blueprint_positions:
            live_pos = live_map[bp_pos.name]
            shelter_rows = [
                PositionShelter(
                    position=live_pos,
                    damage_type=bp_shelter.damage_type,
                    value=bp_shelter.value,
                    applies_to_attacks=bp_shelter.applies_to_attacks,
                )
                for bp_shelter in bp_pos.shelters.all()
            ]
            if shelter_rows:
                PositionShelter.objects.bulk_create(shelter_rows)

        # Clone feature templates in one bulk write (the blueprint's features load
        # with one query; replace=True already cascaded the old layout's features).
        feature_rows = [
            PositionFeature(
                position=live_map[bp_feature.blueprint_position.name],
                feature_type=bp_feature.feature_type,
                square_x=bp_feature.square_x,
                square_y=bp_feature.square_y,
            )
            for bp_feature in BlueprintFeature.objects.filter(
                blueprint_position__blueprint=blueprint
            ).select_related("blueprint_position", "feature_type")
        ]
        if feature_rows:
            PositionFeature.objects.bulk_create(feature_rows)
            invalidate_position_graph_caches(room)

        return list(live_map.values())


def attach_feature(
    position: Position,
    feature_type: FeatureType,
    *,
    square: tuple[int, int] | None = None,
) -> PositionFeature:
    """Put a feature in a live place, optionally on one of its squares."""
    square_x, square_y = square if square is not None else (None, None)
    feature = PositionFeature(
        position=position, feature_type=feature_type, square_x=square_x, square_y=square_y
    )
    feature.full_clean()
    feature.save()
    invalidate_position_graph_caches(position.room)
    return feature


def detach_feature(feature: PositionFeature) -> None:
    """Remove a feature from its place."""
    room = feature.position.room
    feature.delete()
    invalidate_position_graph_caches(room)


# ---------------------------------------------------------------------------
# Query helpers
# ---------------------------------------------------------------------------


def _reachable_within_hops(origin: Position, max_hops: int) -> set[Position]:
    """Positions reachable from ``origin`` within ``max_hops`` passable edges.

    Hop-limited BFS following reach semantics: traverses edges where
    ``edge.is_passable`` is True, ignoring active gating challenges (mirrors
    ADJACENT — gating challenges gate movement, not reach). The starting
    position is not included in the result.
    """
    seen: set[int] = {origin.pk}
    frontier: deque[tuple[Position, int]] = deque([(origin, 0)])
    result: set[Position] = set()
    while frontier:
        current, depth = frontier.popleft()
        if depth >= max_hops:
            continue
        edges = PositionEdge.objects.filter(
            Q(position_a=current) | Q(position_b=current),
            is_passable=True,
        )
        for edge in edges:
            other = edge.position_b if edge.position_a_id == current.pk else edge.position_a
            if other.pk not in seen:
                seen.add(other.pk)
                result.add(other)
                frontier.append((other, depth + 1))
    return result


def roof_between(a: Position, b: Position) -> bool:
    """True when a roof stands between ``a`` and ``b`` (#4608).

    That is: exactly one of the two is AERIAL and the other, a ground position, is
    roofed. No strike crosses it, whatever its reach or delivery, even though the
    aerial twin and its ground twin share a passable vertical edge, and no mover flies
    straight through it (``find_path``, ``move_to_position``).
    """
    a_aerial = a.kind == PositionKind.AERIAL
    b_aerial = b.kind == PositionKind.AERIAL
    if a_aerial == b_aerial:
        return False
    ground = b if a_aerial else a
    return ground.is_roofed


def _within_a_step(origin: Position, target: Position) -> bool:
    """Same position, or joined by a passable edge (the ADJACENT rule, gates ignored)."""
    if origin.pk == target.pk:
        return True
    edge = edge_between(origin, target)
    return edge is not None and edge.is_passable


def screen_blocks(origin: Position, target: Position) -> bool:
    """True when ``target`` is screened and ``origin`` is neither it nor beside it (#4608).

    A screen breaks line of sight: a missile or room-wide (ANY reach) strike at a
    screened position has to come from the same position or an adjacent one.
    """
    return target.screens_ranged and not _within_a_step(origin, target)


def position_reachable(
    origin: Position,
    target: Position,
    reach: str,
    *,
    reach_hops: int | None = None,
) -> bool:
    """Whether ``target`` is reachable from ``origin`` under a TechniqueReach value.

    Two cover rules come first (#4608): a roof between the two (``roof_between``)
    stops every reach, and a screened target (``screen_blocks``) stops an ANY strike
    from further than a step away.

    SAME     -> target is the same position.
    ADJACENT -> same position, or a directly-connected passable edge exists.
                (Gating challenges gate movement, not reach — an ADJACENT
                technique can strike across a movement-gated edge.)
    REACH_N  -> same position, or target is within ``reach_hops`` passable edges
                via BFS. Follows reach semantics (is_passable only, ignores
                active gating challenges — same as ADJACENT).
    ANY      -> any position in the same room.
    """
    from world.magic.constants import TechniqueReach

    if roof_between(origin, target):
        return False
    if reach == TechniqueReach.SAME:
        return origin.pk == target.pk
    if reach in (TechniqueReach.ADJACENT, TechniqueReach.REACH_N):
        if origin.pk == target.pk:
            return True
        if reach == TechniqueReach.ADJACENT:
            edge = edge_between(origin, target)
            return edge is not None and edge.is_passable
        max_hops = reach_hops if reach_hops is not None else 1
        return target in _reachable_within_hops(origin, max_hops)
    if reach == TechniqueReach.ANY:
        return origin.room_id == target.room_id and not screen_blocks(origin, target)
    # Unknown reach value — conservative fallback.
    return False


def edge_between(a: Position, b: Position) -> PositionEdge | None:
    """Return the edge between two positions, regardless of argument order."""
    lo, hi = (a, b) if a.pk < b.pk else (b, a)
    return (
        PositionEdge.objects.filter(position_a=lo, position_b=hi)
        .select_related("gating_challenge__template")
        .first()
    )


def position_of(objectdb: ObjectDB) -> Position | None:
    """Return the Position currently occupied by objectdb, or None."""
    try:
        return objectdb.object_position.position
    except ObjectPosition.DoesNotExist:
        return None


def square_of(objectdb: ObjectDB) -> tuple[int, int] | None:
    """Return the battle-map square objectdb stands on, or None when it has none (#4651).

    Reads the ``object_position`` row the caller already loaded; no query of its own
    when it was select_related.
    """
    try:
        row = objectdb.object_position
    except ObjectPosition.DoesNotExist:
        return None
    if row.square_x is None or row.square_y is None:
        return None
    return row.square_x, row.square_y


def room_position_adjacency(room: ObjectDB) -> list[PositionAdjacency]:
    """Return the ADJACENT-reach adjacency map for every position in *room*.

    When called via ``EncounterDetailSerializer``, the upstream viewset's
    ``_base_queryset`` prefetches positions onto ``room.positions_cached`` and
    passable edges onto each position as ``passable_edges_as_a`` /
    ``passable_edges_as_b`` (all via ``Prefetch(to_attr=...)``).  This function
    detects those attrs and builds the map in-memory with zero extra queries.

    When the attrs are absent (e.g., unit-test direct calls), issues exactly
    two queries:
      1. All positions in the room (ordered by pk).
      2. All passable edges whose position_a is in this room (canonical order
         guarantees ``position_a.room == position_b.room`` per model constraint).

    Gating challenges are deliberately ignored — ADJACENT reach can strike
    across a movement-gated edge (matching ``position_reachable``'s ADJACENT
    branch in this module).

    Returns a ``PositionAdjacency`` per position in pk order; isolated
    positions (no edges) have an empty ``adjacent_position_ids`` list.
    """
    # room.positions_cached is the Prefetch/query shared interface (Tehom's
    # pattern): combat's encounter queryset pre-fills it (with the nested edge
    # attrs) via Prefetch(to_attr=...); otherwise the Room cached_property runs
    # the same shape lazily. No probing, no fallback branch.
    positions = sorted(room.positions_cached, key=lambda x: x.pk)
    return [
        PositionAdjacency(
            position_id=p.pk,
            # edges_as_a: p is position_a → neighbor is position_b_id
            # edges_as_b: p is position_b → neighbor is position_a_id
            adjacent_position_ids=sorted(
                {edge.position_b_id for edge in p.passable_edges_as_a}
                | {edge.position_a_id for edge in p.passable_edges_as_b}
            ),
        )
        for p in positions
    ]


@dataclass(frozen=True)
class PositionFeatureInfo:
    """One feature standing in a place, as the battle map draws it (#4675)."""

    id: int
    name: str
    art_url: str | None
    square_x: int | None
    square_y: int | None


@dataclass(frozen=True)
class PositionNode:
    """One node in the tactical-map graph (#2006) — kind, elevation, and layout.

    ``rampart_*`` fields (#2209) are populated from the position's covering
    ``Rampart`` (one-to-one) when present, else all four are ``None``.
    ``is_roofed``/``screens_ranged`` (#4608) are the position's cover facts.
    """

    id: int
    name: str
    kind: str
    elevation_anchor_id: int | None
    layout_x: int | None
    layout_y: int | None
    rampart_element: str | None
    rampart_integrity: int | None
    rampart_max_integrity: int | None
    rampart_crack_state: str | None
    is_roofed: bool = False
    screens_ranged: bool = False
    area_x: int | None = None
    area_y: int | None = None
    area_w: int | None = None
    area_h: int | None = None
    terrain_name: str | None = None
    terrain_art_url: str | None = None
    features: tuple[PositionFeatureInfo, ...] = ()


@dataclass(frozen=True)
class PositionEdgeInfo:
    """One edge in the tactical-map graph (#2006) — obstacle/gate visibility.

    Unlike PositionAdjacency (the ADJACENT-reach graph), this carries every
    edge. ``is_passable`` is the walker rule (``edge_blocks_crossing``), and
    ``gating_challenge_name`` names only a gate that is still active (#4606).
    """

    position_a_id: int
    position_b_id: int
    is_passable: bool
    flight_ward_level: int
    gating_challenge_name: str | None
    integrity: int | None = None
    max_integrity: int | None = None


@dataclass(frozen=True)
class PositionGraph:
    """The full node+edge graph for one room's tactical map (#2006)."""

    nodes: list[PositionNode] = field(default_factory=list)
    edges: list[PositionEdgeInfo] = field(default_factory=list)


def _position_node(position: Position, rampart: Rampart | None) -> PositionNode:
    terrain = position.terrain if position.terrain_id else None
    art = terrain.art if terrain is not None and terrain.art_id else None
    # ``features_cached`` is prefetched on every positions_cached path.
    features = tuple(
        PositionFeatureInfo(
            id=f.pk,
            name=f.feature_type.name,
            art_url=f.feature_type.art.cloudinary_url if f.feature_type.art_id else None,
            square_x=f.square_x,
            square_y=f.square_y,
        )
        for f in sorted(position.features_cached, key=lambda f: f.pk)
    )
    return PositionNode(
        id=position.pk,
        name=position.name,
        kind=position.kind,
        elevation_anchor_id=position.elevation_anchor_id,
        layout_x=position.layout_x,
        layout_y=position.layout_y,
        rampart_element=rampart.element_profile.name if rampart else None,
        rampart_integrity=rampart.integrity if rampart else None,
        rampart_max_integrity=rampart.max_integrity if rampart else None,
        rampart_crack_state=rampart.crack_state if rampart else None,
        is_roofed=position.is_roofed,
        screens_ranged=position.screens_ranged,
        area_x=position.area_x,
        area_y=position.area_y,
        area_w=position.area_w,
        area_h=position.area_h,
        terrain_name=terrain.name if terrain is not None else None,
        terrain_art_url=art.cloudinary_url if art is not None else None,
        features=features,
    )


def _position_edge_info(edge: PositionEdge) -> PositionEdgeInfo:
    # The map shows what a walker meets (#4606): a resolved gate is no longer named,
    # and a climbed wall reads as passable even though its row stays sealed.
    blocked = edge_blocks_crossing(edge)
    gate = edge.gating_challenge if edge.gating_challenge_id else None
    gating_name = gate.template.name if gate is not None and gate.is_active else None
    barrier = edge.barrier_integrity
    return PositionEdgeInfo(
        position_a_id=edge.position_a_id,
        position_b_id=edge.position_b_id,
        is_passable=not blocked,
        flight_ward_level=edge.flight_ward_level,
        gating_challenge_name=gating_name,
        integrity=barrier[0] if barrier else None,
        max_integrity=barrier[1] if barrier else None,
    )


def position_graph(room: ObjectDB) -> PositionGraph:
    """Return the full node+edge graph for *room* — the tactical map's data (#2006).

    Unlike ``room_position_adjacency`` (the ADJACENT-reach graph, which drops
    impassable edges and ignores gating), this returns every position and
    every edge, with is_passable/flight_ward_level/gating_challenge_name intact,
    for obstacle/gate visibility.

    ``room.positions_cached`` (with each position's full edge set on
    ``all_edges_as_a``) is either pre-filled by a viewset's
    ``Prefetch(to_attr=...)`` or lazily built by the Room cached_property —
    one shared interface, same shape both ways. Ramparts (#2209) come from one
    bulk query keyed by position id.

    Because edges are stored canonically (position_a.pk < position_b.pk),
    collecting only each position's edges_as_a across the whole room's
    position set yields every edge exactly once — no dedup needed.
    """

    # room.positions_cached is the Prefetch/query shared interface (see
    # room_adjacency above). rampart_or_none reads the warm path's
    # select_related cache for free (the zero-query contract, #2006); cold
    # callers pay one bounded lookup per position in the room.
    positions = sorted(room.positions_cached, key=lambda p: p.pk)
    nodes = [_position_node(p, p.rampart_or_none) for p in positions]
    edges = [_position_edge_info(edge) for p in positions for edge in p.all_edges_as_a]
    return PositionGraph(nodes=nodes, edges=edges)


def adjacent_open_positions(position: Position) -> list[PositionEdge]:
    """Return the edges a walker can cross from ``position`` (``edge_blocks_crossing``).

    An active gating challenge or a hard seal blocks; an edge whose gating
    challenge is no longer active is open even when it is still marked sealed (a
    climbed wall, #4606). Fetches all touching edges in one query (no queries in
    loops).
    """
    edges = PositionEdge.objects.filter(
        Q(position_a=position) | Q(position_b=position)
    ).select_related("position_a", "position_b", "gating_challenge")
    return [edge for edge in edges if not edge_blocks_crossing(edge)]


#: How far each reach goes, narrowest first (a dodge's strongest-reaching source wins ties).
REACH_ORDER = {
    ReactionReach.IN_PLACE: 1,
    ReactionReach.ADJACENT: 2,
    ReactionReach.TWO_PLACES: 3,
    ReactionReach.ANY_PLACE: 4,
}

#: How many steps out each stepping reach goes.
_REACH_STEPS = {ReactionReach.ADJACENT: 1, ReactionReach.TWO_PLACES: 2}


def _touching_edges(position: Position) -> list[PositionEdge]:
    """Every edge touching ``position``, open or not, in one query."""
    return list(
        PositionEdge.objects.filter(Q(position_a=position) | Q(position_b=position)).select_related(
            "position_a", "position_b", "gating_challenge"
        )
    )


def _neighbours(position: Position, *, edgeless: bool) -> list[Position]:
    """The places next to ``position``: across any edge for a blink or a phase, else across
    an edge a walker can cross."""
    edges = _touching_edges(position) if edgeless else adjacent_open_positions(position)
    return [
        edge.position_b if edge.position_a_id == position.pk else edge.position_a for edge in edges
    ]


def _stepped_places(current: Position, steps: int, *, edgeless: bool) -> dict[int, Position]:
    """The places within ``steps`` steps of ``current`` (not ``current`` itself)."""
    found: dict[int, Position] = {}
    frontier = [current]
    for _ in range(steps):
        nxt: list[Position] = []
        for place in frontier:
            for other in _neighbours(place, edgeless=edgeless):
                if other.pk == current.pk or other.pk in found:
                    continue
                found[other.pk] = other
                nxt.append(other)
        frontier = nxt
    return found


def reachable_landings(current: Position | None, reach: str, *, way: str = "") -> list[Position]:
    """The places one use of a movement power with this reach may land in, her place first.

    ADJACENT reaches the places one step away, TWO_PLACES two steps, ANY_PLACE the whole
    room (#4676, #5066). Blinks and Phases step across any edge, walls included: within
    reach she lands without walking there. Every other way of moving (and a dodge that
    lands by walking, ``way`` blank) steps across open edges only. Flies also reaches the
    air above her place when it has no roof. A turn blink reads the same list (#5019).
    """
    if current is None or reach == ReactionReach.NONE:
        return []
    if reach == ReactionReach.IN_PLACE:
        return [current]
    if reach == ReactionReach.ANY_PLACE:
        others = Position.objects.filter(room_id=current.room_id).exclude(pk=current.pk)
        return [current, *sorted(others, key=lambda p: p.name)]
    found = _stepped_places(
        current, _REACH_STEPS.get(reach, 0), edgeless=way in EDGELESS_TRAVERSALS
    )
    if way == CreatureTraversal.FLIES:
        above = Position.objects.filter(
            room_id=current.room_id, kind=PositionKind.AERIAL, elevation_anchor=current
        ).first()
        if above is not None and not current.is_roofed:
            found.setdefault(above.pk, above)
    return [current, *sorted(found.values(), key=lambda p: p.name)]


def reachable_positions(objectdb: ObjectDB) -> set[Position]:
    """Return the set of positions reachable from objectdb's current position.

    Multi-hop BFS over the edges a walker can cross (``edge_blocks_crossing``):
    an active gating challenge or a hard seal is not crossed. The starting
    position is not included.
    """
    start = position_of(objectdb)
    if start is None:
        return set()
    seen: set[int] = {start.pk}
    frontier: deque[Position] = deque([start])
    result: set[Position] = set()
    while frontier:
        current = frontier.popleft()
        for edge in adjacent_open_positions(current):
            other = edge.position_b if edge.position_a_id == current.pk else edge.position_a
            if other.pk not in seen:
                seen.add(other.pk)
                result.add(other)
                frontier.append(other)
    return result


# ---------------------------------------------------------------------------
# Path service and reach rule (#4607, slice 2 of #4576)
# ---------------------------------------------------------------------------

# What a climber or leaper pays to cross a wall that has a way past it.
GATED_CROSSING_HOPS = 2
_CROSSERS_OF_GATES = (CreatureTraversal.CLIMBS, CreatureTraversal.LEAPS)


def flight_passes(edge: PositionEdge, flight_level: Decimal) -> bool:
    """Whether a flier of ``flight_level`` gets past ``edge``'s anti-air ward (#5350).

    She must out-level it: a ward of level 2 stops fliers of level 1 and 2 and lets level 3
    through. An edge with no ward (level 0) stops no flier above 0.
    """
    return flight_level - edge.flight_ward_level > 0


def _ward_aerial_twin_edge(edge: PositionEdge) -> None:
    """Carry a ground edge's flight ward to the aerial edge over it, when the room has one.

    ``materialize_aerial_layer`` copies each ward as it draws the layer; a ward conjured
    after that (a conjured wall over an edge already mirrored) must reach the mirror too.
    """
    twins = {
        twin.elevation_anchor_id: twin
        for twin in Position.objects.filter(
            room_id=edge.position_a.room_id,
            kind=PositionKind.AERIAL,
            elevation_anchor_id__in=(edge.position_a_id, edge.position_b_id),
        )
    }
    twin_a, twin_b = twins.get(edge.position_a_id), twins.get(edge.position_b_id)
    if twin_a is None or twin_b is None:
        return
    mirror = edge_between(twin_a, twin_b)
    if mirror is not None and mirror.flight_ward_level != edge.flight_ward_level:
        mirror.flight_ward_level = edge.flight_ward_level
        mirror.save(update_fields=["flight_ward_level"])


def baseline_flight_level() -> Decimal:
    """The level a flier with no flying source of her own flies at: an NPC's FLIES traversal,
    or a character who took flight by an effect (#5350).

    It is the innate level of the MOVEMENT capability row (``innate_level_tenths``, tenths of
    a level on the check curve, 10 = the unimpaired mover), so a ward of that level stops her
    and a ward of level 0 never does. MOVEMENT is authored content (the Required content page
    lists it), so a missing row is a fatal configuration error, as in ``_can_move``.
    """
    from world.conditions.constants import TENTHS_PER_LEVEL, FoundationalCapability
    from world.conditions.models import CapabilityType

    for capability in CapabilityType.objects.cached_all():
        if capability.name == FoundationalCapability.MOVEMENT:
            return Decimal(capability.innate_level_tenths) / TENTHS_PER_LEVEL
    msg = f"No {FoundationalCapability.MOVEMENT} capability row to read the baseline flight level."
    raise CapabilityType.DoesNotExist(msg)


def _crossing_cost(
    edge: PositionEdge,
    *,
    touches_aerial: bool,
    roofed: bool,
    traversal: str,
    flight_level: Decimal | None = None,
) -> int | None:
    """Hops to cross ``edge`` for ``traversal``; None means closed to that mover.

    The edge row decides everything except whether either end is AERIAL and whether
    a roof stands between the ends (``roof_between``), which the caller supplies
    (``find_path`` reads them off its loaded node set). A roof closes the vertical
    edge to everyone (#4608): a flier lands beside a roofed position and walks in.
    """
    if roofed:
        return None
    blocked = edge_blocks_crossing(edge)
    if touches_aerial:
        # Only a flier enters the aerial layer (vertical and aerial-horizontal edges), and
        # only one who out-levels the edge's flight ward.
        if traversal != CreatureTraversal.FLIES or blocked:
            return None
        level = baseline_flight_level() if flight_level is None else flight_level
        return 1 if flight_passes(edge, level) else None
    if not blocked:
        return 1
    if traversal in _CROSSERS_OF_GATES and edge.gating_challenge_id is not None:
        # edge_blocks_crossing only blocks a gated edge while its challenge is active.
        return GATED_CROSSING_HOPS
    if traversal == CreatureTraversal.PHASES and _phases_through(edge):
        return 1
    # A hard seal, or a walker or flier at any wall (a flier goes over by the aerial layer).
    return None


def phase_target_property_ids() -> frozenset[int]:
    """The properties a wall's challenge must carry for a phaser to pass through (#5066).

    The target properties of every Phase Through application (way of moving Phases).
    """
    from world.mechanics.models import Application

    return frozenset(
        Application.objects.filter(
            way_of_moving=CreatureTraversal.PHASES, target_property__isnull=False
        ).values_list("target_property_id", flat=True)
    )


def _phases_through(edge: PositionEdge) -> bool:
    """Whether a phaser passes through ``edge``: a wall whose active gating challenge's
    template carries a Phase Through application's target property (``solid``). A hard
    seal with no challenge carries nothing, so it stays shut (#5066)."""
    if edge.gating_challenge_id is None:
        return False
    targets = phase_target_property_ids()
    if not targets:
        return False
    template_id = edge.gating_challenge.template_id
    return ChallengeTemplate.properties.through.objects.filter(
        challenge_template_id=template_id, property_id__in=targets
    ).exists()


def edge_crossing_cost(
    edge: PositionEdge, traversal: str, *, flight_level: Decimal | None = None
) -> int | None:
    """Hops a mover of ``traversal`` (a ``CreatureTraversal``) pays to cross ``edge``.

    None means the edge is closed to that mover. An edge touching an AERIAL position
    costs 1 for FLIES and is closed to every other traversal. A ground edge a walker
    can cross costs 1 for everyone. A wall with an active gating challenge costs
    CLIMBS and LEAPS ``GATED_CROSSING_HOPS`` and is closed to WALKS and FLIES; a hard
    seal is closed to all. The vertical edge between a roofed position and the air
    above it is closed to all (#4608). A warded aerial edge (#5350) is closed to a flier
    who does not out-level the ward; ``flight_level`` is hers (left out, a flier flies at
    ``baseline_flight_level()``, as an NPC flier does).
    """
    a, b = edge.position_a, edge.position_b
    touches_aerial = PositionKind.AERIAL in (a.kind, b.kind)
    return _crossing_cost(
        edge,
        touches_aerial=touches_aerial,
        roofed=roof_between(a, b),
        traversal=traversal,
        flight_level=flight_level,
    )


@dataclass(frozen=True)
class _RoomGraph:
    """One room's positions and edges, loaded once from ``room.positions_cached``."""

    nodes: dict[int, Position]
    edges: dict[tuple[int, int], PositionEdge]
    neighbours: dict[int, list[tuple[int, PositionEdge]]]

    def cost(
        self,
        edge: PositionEdge,
        traversal: str,
        flight_level: Decimal | None = None,
    ) -> int | None:
        a, b = self.nodes.get(edge.position_a_id), self.nodes.get(edge.position_b_id)
        touches_aerial = any(p is not None and p.kind == PositionKind.AERIAL for p in (a, b))
        roofed = a is not None and b is not None and roof_between(a, b)
        return _crossing_cost(
            edge,
            touches_aerial=touches_aerial,
            roofed=roofed,
            traversal=traversal,
            flight_level=flight_level,
        )


def _room_graph(origin: Position) -> _RoomGraph:
    """Build the routing graph for ``origin``'s room from the database (two queries).

    Not from ``room.positions_cached``: in a running server the per-position edge
    caches a page load prefetched can outlive the aerial layer a flier's planning just
    built, and Django's prefetch never refills a cache that is already set, so a route
    search read from them missed the new vertical edges (#4607, found in a live run).
    Edges are canonical (position_a.pk < position_b.pk), so each is read once.
    """
    positions = list(Position.objects.filter(room_id=origin.room_id))
    nodes = {p.pk: p for p in positions}
    nodes.setdefault(origin.pk, origin)
    edges: dict[tuple[int, int], PositionEdge] = {}
    neighbours: dict[int, list[tuple[int, PositionEdge]]] = {pk: [] for pk in nodes}
    room_edges = PositionEdge.objects.filter(position_a__room_id=origin.room_id).select_related(
        "gating_challenge__template", "source_rampart"
    )
    for edge in room_edges:
        a_id, b_id = edge.position_a_id, edge.position_b_id
        if a_id not in nodes or b_id not in nodes:
            continue
        edges[(a_id, b_id)] = edge
        neighbours[a_id].append((b_id, edge))
        neighbours[b_id].append((a_id, edge))
    return _RoomGraph(nodes=nodes, edges=edges, neighbours=neighbours)


def is_breakable_barrier(edge: PositionEdge) -> bool:
    """Whether ``edge`` holds a wall that damage can bring down (#4609).

    A plain conjured wall with integrity, or a Rampart's seal (the Rampart holds the
    integrity). A staff-authored seal, which has neither, is indestructible.
    """
    return edge.integrity is not None or edge.source_rampart_id is not None


def barrier_integrity(edge: PositionEdge) -> int | None:
    """The live strength of the wall on ``edge``: its Rampart's integrity for a Rampart's
    seal, else the edge's own. None for an indestructible edge (#4609)."""
    if edge.source_rampart_id is not None:
        return edge.source_rampart.integrity
    return edge.integrity


def _hop_cost(
    graph: _RoomGraph, edge: PositionEdge, traversal: str, *, through_barriers: bool
) -> int | None:
    """``graph.cost``, except that ``through_barriers`` lets a ground mover cross a wall
    damage can bring down at 1 hop, as though it were already down."""
    hop = graph.cost(edge, traversal)
    if hop is not None or not through_barriers or not is_breakable_barrier(edge):
        return hop
    ends = (graph.nodes.get(edge.position_a_id), graph.nodes.get(edge.position_b_id))
    if any(end is None or end.kind == PositionKind.AERIAL for end in ends):
        return None
    return 1


def _enqueue_shorter_path(
    other: int,
    candidate: tuple[int, int],
    previous: int,
    frontier: list[tuple[int, int, int]],
    paths: tuple[dict[int, tuple[int, int]], dict[int, int]],
) -> None:
    """Record and queue an improved route, preserving its predecessor."""
    best, parent = paths
    if other not in best or candidate < best[other]:
        best[other] = candidate
        parent[other] = previous
        heapq.heappush(frontier, (*candidate, other))


def _enqueue_shorter_cost(
    other: int, candidate: int, frontier: list[tuple[int, int]], best: dict[int, int]
) -> None:
    """Record and queue a lower cost to a position."""
    if other not in best or candidate < best[other]:
        best[other] = candidate
        heapq.heappush(frontier, (candidate, other))


def find_path(
    origin: Position,
    goal_test: Callable[[Position], bool],
    *,
    traversal: str,
    through_barriers: bool = False,
    stop_at: frozenset[int] = frozenset(),
) -> list[Position] | None:
    """The cheapest route from ``origin`` to the first position ``goal_test`` accepts.

    Returns ``[origin, ..., goal]`` (``[origin]`` when the origin already passes), or
    None when no position the mover can reach passes. Cost is the summed
    ``edge_crossing_cost`` for ``traversal``; ties go to fewer steps, then to the
    lower position pk, so the answer is deterministic. Only a FLIES mover enters an
    AERIAL position, and only through the aerial layer already in the room (this
    never materializes it). Positions have no capacity: several movers may share one.
    The room graph is read once from ``room.positions_cached``.

    ``through_barriers`` (#4609) is the barrier-ignoring route an NPC weighs before it
    bashes: a ground wall that damage can bring down (``is_breakable_barrier``) counts
    as open at 1 hop. An indestructible seal stays closed.

    ``stop_at`` (#4663) is held ground: a position there (other than the origin) may be
    the goal, but the route never walks on past it, so it only ever ends a route.
    """
    graph = _room_graph(origin)
    best: dict[int, tuple[int, int]] = {origin.pk: (0, 0)}
    parent: dict[int, int] = {}
    frontier: list[tuple[int, int, int]] = [(0, 0, origin.pk)]
    done: set[int] = set()
    while frontier:
        cost, steps, pk = heapq.heappop(frontier)
        if pk in done:
            continue
        done.add(pk)
        if goal_test(graph.nodes[pk]):
            return _walk_back(graph, parent, pk)
        if pk in stop_at and pk != origin.pk:
            continue  # held ground: a walker who enters stops there
        for other, edge in graph.neighbours[pk]:
            hop = _hop_cost(graph, edge, traversal, through_barriers=through_barriers)
            if hop is None or other in done:
                continue
            candidate = (cost + hop, steps + 1)
            _enqueue_shorter_path(other, candidate, pk, frontier, (best, parent))
    return None


def path_costs_from(
    origin: Position, *, traversal: str, stop_at: frozenset[int] = frozenset()
) -> dict[int, int]:
    """Hops from ``origin`` to every position a mover of ``traversal`` can reach, by pk.

    The same costs ``find_path`` routes over (``edge_crossing_cost``); the origin costs
    0, and a position the mover cannot reach is absent. Used to measure path distance
    (an NPC retreating from its enemies, #4609).

    ``stop_at`` is held ground, as in ``find_path`` (#4663): such a position (other than
    the origin) is reached but never expanded past, so this maps exactly the positions
    ``find_path`` with the same ``stop_at`` can route to.
    """
    graph = _room_graph(origin)
    best: dict[int, int] = {origin.pk: 0}
    frontier: list[tuple[int, int]] = [(0, origin.pk)]
    done: set[int] = set()
    while frontier:
        cost, pk = heapq.heappop(frontier)
        if pk in done:
            continue
        done.add(pk)
        if pk in stop_at and pk != origin.pk:
            continue  # held ground: reached, never walked past
        for other, edge in graph.neighbours[pk]:
            hop = graph.cost(edge, traversal)
            if hop is None or other in done:
                continue
            _enqueue_shorter_cost(other, cost + hop, frontier, best)
    return best


def first_closed_edge(path: list[Position], *, traversal: str) -> PositionEdge | None:
    """The first edge along ``path`` closed to a mover of ``traversal``, or None.

    A barrier-ignoring route (``find_path(..., through_barriers=True)``) crosses the
    walls it found in the way; this names the first of them (#4609).
    """
    if len(path) <= 1:
        return None
    graph = _room_graph(path[0])
    for here, there in pairwise(path):
        edge = graph.edges.get(tuple(sorted((here.pk, there.pk))))
        if edge is None or graph.cost(edge, traversal) is None:
            return edge
    return None


def _walk_back(graph: _RoomGraph, parent: dict[int, int], goal_pk: int) -> list[Position]:
    chain = [goal_pk]
    while chain[-1] in parent:
        chain.append(parent[chain[-1]])
    return [graph.nodes[pk] for pk in reversed(chain)]


def step_costs(
    path: list[Position], *, traversal: str, through_barriers: bool = False
) -> list[int]:
    """The hop cost of each step of ``path`` for ``traversal`` (``len(path) - 1`` items).

    Lets a caller cut a ``find_path`` route to a hop budget. Raises PositionError
    when two consecutive positions share no edge, or the edge is closed to the mover.
    ``through_barriers`` prices a barrier-ignoring route as ``find_path`` does.
    """
    if len(path) <= 1:  # a path of one position takes no step
        return []
    graph = _room_graph(path[0])
    costs: list[int] = []
    for here, there in pairwise(path):
        lo, hi = sorted((here.pk, there.pk))
        edge = graph.edges.get((lo, hi))
        hop = (
            _hop_cost(graph, edge, traversal, through_barriers=through_barriers)
            if edge is not None
            else None
        )
        if hop is None:
            msg = f"No crossing from {here.name} to {there.name} for {traversal}."
            raise PositionError(msg)
        costs.append(hop)
    return costs


def strike_reaches(
    attacker_pos: Position | None,
    target_pos: Position | None,
    delivery: str,
) -> bool:
    """Whether a strike of ``delivery`` (a ``StrikeDelivery``) lands from one position on another.

    MELEE needs the same or an adjacent position (``position_reachable``'s ADJACENT rule:
    a passable edge, gates ignored); MISSILE reaches anywhere in the room (ANY). An
    unknown delivery is treated as MELEE. Either position missing is reachable (an
    unplaced combatant stays lenient). The cover rules come first, as in
    ``position_reachable`` (#4608): a roof between the two stops every delivery, and a
    MISSILE at a screened target must come from the same or an adjacent position.
    """
    from world.combat.constants import StrikeDelivery

    if attacker_pos is None or target_pos is None:
        return True
    if roof_between(attacker_pos, target_pos):
        return False
    if delivery == StrikeDelivery.MISSILE:
        return attacker_pos.room_id == target_pos.room_id and not screen_blocks(
            attacker_pos, target_pos
        )
    if attacker_pos.pk == target_pos.pk:
        return True
    edge = _room_graph(attacker_pos).edges.get(tuple(sorted((attacker_pos.pk, target_pos.pk))))
    return edge is not None and edge.is_passable


# ---------------------------------------------------------------------------
# Character-sheet resolution
# ---------------------------------------------------------------------------


def _character_sheet_of(objectdb: ObjectDB) -> CharacterSheet | None:
    """Return the CharacterSheet for objectdb if it is a character, else None.

    Uses the related_name "sheet_data" on CharacterSheet.character (OneToOne→ObjectDB).
    Non-character objects have no sheet_data; we return None so callers can skip
    the MOVEMENT gate.
    """
    from world.character_sheets.models import CharacterSheet

    try:
        return objectdb.sheet_data
    except CharacterSheet.DoesNotExist:
        return None


def _can_move(objectdb: ObjectDB) -> bool:
    """Return True if objectdb has MOVEMENT capability > 0 (or is not a character).

    Lets CapabilityType.DoesNotExist propagate — MOVEMENT is authored content
    and must exist at game-start; a missing entry is a fatal configuration error.
    """
    from world.conditions.constants import FoundationalCapability
    from world.conditions.models import CapabilityType
    from world.conditions.services import get_effective_capability_value

    sheet = _character_sheet_of(objectdb)
    if sheet is None:
        return True  # non-character objects are always movable
    movement: CapabilityType = CapabilityType.objects.get(name=FoundationalCapability.MOVEMENT)
    return get_effective_capability_value(sheet, movement) > 0


# ---------------------------------------------------------------------------
# Placement + movement
# ---------------------------------------------------------------------------


_ERR_PLACE_CROSS_ROOM = "That position is not in the same room as the object."
_ERR_MOVE_CROSS_ROOM = "That position is not in this room."
_ERR_MOVE_UNPLACED = "You are not placed in any position yet."
_ERR_MOVE_NO_PATH = "There is no path to there."
_ERR_MOVE_BLOCKED = "The way is blocked."
_ERR_MOVE_IMMOBILE = "You cannot move."
_ERR_MOVE_CANNOT_FLY = "You cannot fly."
_ERR_MOVE_ROOFED = "A roof is in the way."
_ERR_TAKE_ALREADY_PLACED = "You have already taken a position. Move from it instead."
_ERR_TAKE_NOT_ENTRY = "You can't take up a position there."
_ERR_SQUARE_OUTSIDE = "That square is outside {place}."
_ERR_SQUARE_TAKEN = "Someone is standing there."
_ERR_SQUARE_NO_AREA = "{place} has no squares to pick."
_ERR_STEP_UNPLACED = "You aren't standing anywhere."

Square = tuple[int, int]


def validate_square(position: Position, square: Square, *, mover: ObjectDB) -> None:
    """Refuse a square the mover cannot stand on in ``position`` (#4670).

    The place needs an area, the square must lie inside it, and no one else may hold it.
    Drawing only: nothing else about the place is read.
    """
    if position.area_x is None:
        raise PositionError(_ERR_SQUARE_NO_AREA.format(place=position.name))
    x, y = square
    inside = (
        position.area_x <= x < position.area_x + position.area_w
        and position.area_y <= y < position.area_y + position.area_h
    )
    if not inside:
        raise PositionError(_ERR_SQUARE_OUTSIDE.format(place=position.name))
    taken = (
        ObjectPosition.objects.filter(position=position, square_x=x, square_y=y)
        .exclude(objectdb=mover)
        .exists()
    )
    if taken:
        raise PositionError(_ERR_SQUARE_TAKEN)


def place_in_position(
    objectdb: ObjectDB, position: Position, *, square: Square | None = None
) -> ObjectPosition:
    """Place objectdb in position (setup / staff teleport).

    Raises PositionError if position.room != objectdb.location, or the square is refused.
    Uses update_or_create so calling twice is idempotent (updates occupancy).
    """
    if position.room_id != objectdb.db_location_id:
        raise PositionError(_ERR_PLACE_CROSS_ROOM)
    if square is not None:
        validate_square(position, square, mover=objectdb)
    return _commit_position(objectdb, position, square=square)


def _commit_position(
    objectdb: ObjectDB, position: Position, *, square: Square | None = None
) -> ObjectPosition:
    """The one writer of an object's position (#4607).

    Writes the ``ObjectPosition`` row, drops the cached ``current_position`` of every
    combat opponent and participant this object is (the rows are identity-mapped, so
    a stale cache would outlive the move), tells the open battle maps in the room to
    refetch once the move commits (#4644), then re-reconciles sunlight. ``square`` is where
    the token stands inside the place; no square clears it and the map arranges the token
    (#4670). The caller validates it first (``validate_square``).
    """
    from world.combat.models import CombatOpponent, CombatParticipant
    from world.combat.services.encounter.state_ping import notify_room_encounters_on_commit

    obj_pos, _ = ObjectPosition.objects.update_or_create(
        objectdb=objectdb,
        defaults={
            "position": position,
            "square_x": square[0] if square else None,
            "square_y": square[1] if square else None,
        },
    )
    # Only identity-mapped rows can hold the cached property, so walk the map (no query).
    # CharacterSheet shares ObjectDB's pk, so a participant's sheet id is the object's pk.
    for opponent in CombatOpponent.get_all_cached_instances():
        if opponent.objectdb_id == objectdb.pk:
            opponent.__dict__.pop("current_position", None)
    for participant in CombatParticipant.get_all_cached_instances():
        if participant.character_sheet_id == objectdb.pk:
            participant.__dict__.pop("current_position", None)
    notify_room_encounters_on_commit(position.room_id)
    _reconcile_sun_after_position_change(objectdb)
    return obj_pos


def _reconcile_sun_after_position_change(objectdb: ObjectDB) -> None:
    """Position changed: re-reconcile sunlight exposure (#2846) — stepping under the
    tent should register immediately. No-op for non-characters and never raises
    (isolation lives in the shared safe wrapper)."""
    from world.species.services import reconcile_sun_exposure_safely

    reconcile_sun_exposure_safely(objectdb)


_ENTRY_KINDS = (PositionKind.PRIMARY, PositionKind.FEATURE)


def take_position(
    objectdb: ObjectDB, position: Position, *, square: Square | None = None
) -> ObjectPosition:
    """Voluntary entry onto the position graph for an UNPLACED actor (#2005).

    Restricted to ground entry-point kinds so voluntary entry can't bypass
    gating challenges, flight wards, or chasm/fall semantics (spec Decision 1);
    ELEVATED/AERIAL/etc. are reached through move_to_position / enter_aerial.
    place_in_position stays the unchecked staff/system primitive.
    """
    if position.room_id != objectdb.db_location_id:
        raise PositionError(_ERR_PLACE_CROSS_ROOM)
    if position_of(objectdb) is not None:
        raise PositionError(_ERR_TAKE_ALREADY_PLACED)
    if position.kind not in _ENTRY_KINDS:
        raise PositionError(_ERR_TAKE_NOT_ENTRY)
    if not _can_move(objectdb):
        raise PositionTransitionError(_ERR_MOVE_IMMOBILE)
    return place_in_position(objectdb, position, square=square)


def move_to_position(
    objectdb: ObjectDB,
    target: Position,
    *,
    traversals: frozenset[str] = frozenset({CreatureTraversal.WALKS}),
    square: Square | None = None,
) -> ObjectPosition:
    """Voluntary move from current position to target position.

    ``traversals`` are the mover's ways of crossing (``traversal.player_traversals``
    for a player character, #4663); the default is a walker.

    Validation order (each failure raises PositionTransitionError):
    1. target is in the same room as objectdb
    2. objectdb is currently placed in a position
    3. an edge exists between current and target
    4. the edge does not block the mover: a wall a walker cannot cross
       (``edge_blocks_crossing``) passes only when one of ``traversals`` can cross it
       (``best_crossing_cost``, a climber or leaper at a wall with a way past it).
       Otherwise an active gating challenge names itself; a hard seal is
       "The way is blocked."
    5. an AERIAL target needs the mover to hold the ``aerial`` property: "You cannot fly."
    6. no roof stands between the two (``roof_between``): "A roof is in the way." (#4608)
    7. the actor's MOVEMENT capability > 0 (characters only)
    """
    check_move_to_position(objectdb, target, traversals=traversals)
    if square is not None:
        validate_square(target, square, mover=objectdb)
    return _commit_position(objectdb, target, square=square)


def step_to_square(objectdb: ObjectDB, square: Square) -> ObjectPosition:
    """Stand on another square of the place already held: free, no hop (#4670)."""
    here = position_of(objectdb)
    if here is None:
        raise PositionError(_ERR_STEP_UNPLACED)
    if not _can_move(objectdb):
        raise PositionTransitionError(_ERR_MOVE_IMMOBILE)
    validate_square(here, square, mover=objectdb)
    return _commit_position(objectdb, here, square=square)


def check_move_to_position(
    objectdb: ObjectDB,
    target: Position,
    *,
    traversals: frozenset[str] = frozenset({CreatureTraversal.WALKS}),
) -> None:
    """Raise PositionTransitionError if ``move_to_position`` would refuse this step.

    ``move_to_position``'s whole validation, without the move: a caller that must roll
    before it commits the step (the pass past held ground, #4663) validates here first,
    then commits through ``force_move_to_position``.
    """
    if target.room_id != objectdb.db_location_id:
        raise PositionTransitionError(_ERR_MOVE_CROSS_ROOM)

    current = position_of(objectdb)
    if current is None:
        raise PositionTransitionError(_ERR_MOVE_UNPLACED)

    edge = edge_between(current, target)
    if edge is None:
        raise PositionTransitionError(_ERR_MOVE_NO_PATH)

    if edge_blocks_crossing(edge) and not _traversals_cross(edge, traversals):
        if edge.gating_challenge_id is not None:
            challenge_name = edge.gating_challenge.template.name
            msg = f"Crossing that requires getting past {challenge_name}."
            raise PositionTransitionError(msg)
        raise PositionTransitionError(_ERR_MOVE_BLOCKED)

    if target.kind == PositionKind.AERIAL and not is_aerial(objectdb):
        raise PositionTransitionError(_ERR_MOVE_CANNOT_FLY)

    if edge.flight_ward_level and not _flier_passes_ward(objectdb, edge):
        raise PositionTransitionError(_ERR_MOVE_BLOCKED)

    if roof_between(current, target):
        raise PositionTransitionError(_ERR_MOVE_ROOFED)

    if not _can_move(objectdb):
        raise PositionTransitionError(_ERR_MOVE_IMMOBILE)


_ERR_BLINK_HERE = "You are already there."
_ERR_BLINK_OUT_OF_REACH = "Your blink can't reach {place}."
_ERR_BLINK_LAND_FIRST = "You are in the air. Land first."


def blink_landings(objectdb: ObjectDB, reach: str) -> list[Position]:
    """Where a turn blink with ``reach`` can take ``objectdb`` from her place (#5019, #5066).

    ``reachable_landings`` less her own place, kept to her layer: a mover on the ground
    blinks to ground places, one in the air to places in the air (taking off and landing
    stay their own moves). The air over a roofed place is closed, as it is to a flier.
    """
    current = position_of(objectdb)
    airborne = current is not None and current.kind == PositionKind.AERIAL
    landings = []
    for place in reachable_landings(current, reach, way=CreatureTraversal.BLINKS):
        if place.pk == current.pk or (place.kind == PositionKind.AERIAL) != airborne:
            continue
        anchor = place.elevation_anchor if airborne else None
        if anchor is not None and anchor.is_roofed:
            continue
        landings.append(place)
    return landings


def check_blink_to_position(objectdb: ObjectDB, target: Position, *, reach: str) -> None:
    """Raise PositionTransitionError if a turn blink with ``reach`` cannot land on ``target``.

    A blink crosses no edge, so walls, seals and challenges between do not matter (#5019).
    Same room, placed, not her own place, inside ``blink_landings``, and she can move.
    """
    if target.room_id != objectdb.db_location_id:
        raise PositionTransitionError(_ERR_MOVE_CROSS_ROOM)
    current = position_of(objectdb)
    if current is None:
        raise PositionTransitionError(_ERR_MOVE_UNPLACED)
    if target.pk == current.pk:
        raise PositionTransitionError(_ERR_BLINK_HERE)
    if target not in blink_landings(objectdb, reach):
        if current.kind == PositionKind.AERIAL and target.kind != PositionKind.AERIAL:
            raise PositionTransitionError(_ERR_BLINK_LAND_FIRST)
        if target.kind == PositionKind.AERIAL and current.kind != PositionKind.AERIAL:
            raise PositionTransitionError(_ERR_MOVE_CANNOT_FLY)
        raise PositionTransitionError(_ERR_BLINK_OUT_OF_REACH.format(place=target.name))
    if not _can_move(objectdb):
        raise PositionTransitionError(_ERR_MOVE_IMMOBILE)


def blink_to_position(
    objectdb: ObjectDB, target: Position, *, reach: str, square: Square | None = None
) -> ObjectPosition:
    """Blink ``objectdb`` straight to ``target``, crossing no edge (#5019).

    Validated by ``check_blink_to_position``; paying for it is the caller's business.
    """
    check_blink_to_position(objectdb, target, reach=reach)
    if square is not None:
        validate_square(target, square, mover=objectdb)
    return _commit_position(objectdb, target, square=square)


def _flier_passes_ward(objectdb: ObjectDB, edge: PositionEdge) -> bool:
    """Whether ``objectdb`` out-levels the flight ward on ``edge`` (lazy: traversal imports
    this module). A ward holds only the air: an edge with no AERIAL end is walked."""
    from world.areas.positioning.traversal import flight_level_of

    if PositionKind.AERIAL not in (edge.position_a.kind, edge.position_b.kind):
        return True
    return flight_passes(edge, flight_level_of(objectdb))


def _traversals_cross(edge: PositionEdge, traversals: frozenset[str]) -> bool:
    """Whether any of ``traversals`` crosses ``edge`` (lazy: traversal imports this module)."""
    from world.areas.positioning.traversal import best_crossing_cost

    return best_crossing_cost(edge, traversals) is not None


def is_aerial(objectdb: ObjectDB) -> bool:
    """Whether objectdb holds the ``aerial`` property (it has taken flight).

    Only an airborne mover may step onto an AERIAL position (``move_to_position``), so
    the move list offers those positions to it alone.
    """
    from world.mechanics.models import ObjectProperty

    return ObjectProperty.objects.filter(
        object=objectdb, property__name=AERIAL_PROPERTY_NAME
    ).exists()


def force_move_to_position(objectdb: ObjectDB, target: Position) -> ObjectPosition:
    """Move objectdb to target, bypassing capability + gate checks.

    Only requires same room. No edge required.
    """
    if target.room_id != objectdb.db_location_id:
        raise PositionError(_ERR_PLACE_CROSS_ROOM)
    return _commit_position(objectdb, target)


# ---------------------------------------------------------------------------
# Aerial layer (flight / airborne movement)
# ---------------------------------------------------------------------------


def _ground_positions(room: ObjectDB) -> list[Position]:
    """Return all non-AERIAL positions in the room."""
    return list(Position.objects.filter(room=room).exclude(kind=PositionKind.AERIAL))


def _aerial_property():
    """Return the 'aerial' Property (lazy import to avoid circular deps)."""
    from world.mechanics.models import Property

    return Property.objects.get(name=AERIAL_PROPERTY_NAME)


def materialize_aerial_layer(room: ObjectDB) -> None:
    """Build the AERIAL mirror over the room's ground positions (idempotent).

    Each ground position X gets an AERIAL twin "Above X" with elevation_anchor=X
    and a vertical edge X<->above-X. Horizontal aerial edges mirror ground
    adjacency (every PositionEdge between ground nodes) but are passable/ungated,
    so flight crosses over walls/chasms/gates.
    """
    if Position.objects.filter(room=room, kind=PositionKind.AERIAL).exists():
        return
    ground = _ground_positions(room)
    twin: dict[int, Position] = {}
    for g in ground:
        above = create_position(room, f"Above {g.name}", kind=PositionKind.AERIAL)
        above.elevation_anchor = g
        above.save(update_fields=["elevation_anchor"])
        twin[g.pk] = above
        connect_positions(g, above)  # vertical
    # Horizontal: mirror every ground edge (ignore passability/gating).
    # An edge's flight ward is carried to its aerial twin, where a flier must out-level it
    # (``flight_passes``); the air over a warded edge is not shut, it has a level.
    for edge in PositionEdge.objects.filter(position_a__room=room).exclude(
        position_a__kind=PositionKind.AERIAL
    ):
        a, b = twin.get(edge.position_a_id), twin.get(edge.position_b_id)
        if a is not None and b is not None:
            connect_positions(a, b, flight_ward_level=edge.flight_ward_level)
    # A page load may have prefetched the ground positions' edge lists; drop them all so
    # the tactical map and every later reader see the new vertical edges (#4607).
    invalidate_position_graph_caches(room)


@contextmanager
def aerial_layer_for_route(room: ObjectDB) -> Iterator[None]:
    """Hold the room's aerial layer up while a flier searches and walks a route (#4607).

    ``find_path`` only routes a flier through a layer that exists, so this builds one
    when the room has none, and takes it down again on the way out unless someone ended
    up airborne. A route search alone therefore never leaves "Above" positions on the
    map. A layer that already existed is left as it was.
    """
    existed = Position.objects.filter(room=room, kind=PositionKind.AERIAL).exists()
    if not existed:
        materialize_aerial_layer(room)
    try:
        yield
    finally:
        airborne = ObjectPosition.objects.filter(
            position__room=room, position__kind=PositionKind.AERIAL
        ).exists()
        if not existed and not airborne:
            teardown_aerial_layer(room)


def teardown_aerial_layer(room: ObjectDB) -> None:
    """Delete every AERIAL position in the room (cascades aerial edges/occupancy)."""
    # QuerySet.delete() bypasses the per-instance cache pops; surviving ground
    # positions would otherwise keep serving edges to the deleted aerial twins.
    Position.objects.filter(room=room, kind=PositionKind.AERIAL).delete()
    invalidate_position_graph_caches(room)


def _aerial_twin(room: ObjectDB, ground: Position) -> Position:
    """The AERIAL twin above ``ground``, drawn now if ``ground`` was added after the layer.

    ``materialize_aerial_layer`` builds the whole layer once, so a ground position staged
    later has no twin until the layer is torn down. This adds that one twin the way the
    layer builder would: the vertical edge, and an aerial edge to each existing twin over
    a ground neighbour, each carrying the ground edge's flight ward (#4663, #5350).
    """
    above = Position.objects.filter(
        room=room, kind=PositionKind.AERIAL, elevation_anchor=ground
    ).first()
    if above is not None:
        return above
    above = create_position(room, f"Above {ground.name}", kind=PositionKind.AERIAL)
    above.elevation_anchor = ground
    above.save(update_fields=["elevation_anchor"])
    connect_positions(ground, above)  # vertical
    twins = {
        twin.elevation_anchor_id: twin
        for twin in Position.objects.filter(room=room, kind=PositionKind.AERIAL).exclude(
            pk=above.pk
        )
    }
    for edge in PositionEdge.objects.filter(Q(position_a=ground) | Q(position_b=ground)):
        neighbour_id = edge.position_b_id if edge.position_a_id == ground.pk else edge.position_a_id
        neighbour_twin = twins.get(neighbour_id)
        if neighbour_twin is not None:
            connect_positions(above, neighbour_twin, flight_ward_level=edge.flight_ward_level)
    invalidate_position_graph_caches(room)
    return above


def enter_aerial(objectdb: ObjectDB) -> ObjectPosition:
    """Move objectdb to the AERIAL twin above its current position.

    Materializes the aerial layer if not yet present (idempotent).
    Sets the 'aerial' ObjectProperty on the object.

    Raises PositionError if the actor is unplaced (no ObjectPosition).
    Returns the existing ObjectPosition without moving if actor is already aerial.
    """
    from world.mechanics.models import ObjectProperty

    ground = position_of(objectdb)
    if ground is None:
        msg = "You can't take flight until you have taken a position."
        raise PositionError(msg)
    if ground.kind == PositionKind.AERIAL:
        return objectdb.object_position
    room = objectdb.location
    materialize_aerial_layer(room)
    above = _aerial_twin(room, ground)
    ObjectProperty.objects.update_or_create(
        object=objectdb,
        property=_aerial_property(),
        defaults={"value": 1},
    )
    return force_move_to_position(objectdb, above)


def leave_aerial(objectdb: ObjectDB) -> ObjectPosition:
    """Move objectdb back to its anchor ground position and clear the aerial property.

    Tears down the aerial layer once no AERIAL position in the room has occupants.
    Falls to the room's PRIMARY position if elevation_anchor is None.

    Raises PositionError if the actor is unplaced or is not in an aerial position.
    """
    from world.mechanics.models import ObjectProperty

    room = objectdb.location
    current = position_of(objectdb)
    if current is None:
        msg = "You can't land until you have taken a position."
        raise PositionError(msg)
    if current.kind != PositionKind.AERIAL:
        msg = "You aren't in the air."
        raise PositionError(msg)
    landing: Position | None = current.elevation_anchor
    if landing is None:
        landing = Position.objects.filter(room=room, kind=PositionKind.PRIMARY).first()
    if landing is None:
        msg = "No ground position to land on."
        raise PositionError(msg)
    obj_pos = force_move_to_position(objectdb, landing)
    ObjectProperty.objects.filter(object=objectdb, property=_aerial_property()).delete()
    # Tear down once no AERIAL node retains occupants.
    if not ObjectPosition.objects.filter(
        position__room=room, position__kind=PositionKind.AERIAL
    ).exists():
        teardown_aerial_layer(room)
    return obj_pos


def maybe_emit_fall(
    objectdb: ObjectDB,  # noqa: OBJECTDB_PARAM
    position: Position,
    *,
    source_character: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM
) -> bool:
    """Emit FELL if *position* is a CHASM. Returns whether an event was emitted.

    Idempotently installs the room-owned FELL → plummet trigger
    (``install_fall_triggers``) before emitting, so the reactive plummet consumer
    (``world.areas.positioning.plummet.begin_plummet``) is always present at the
    fall choke point (#1228).
    """
    if position.kind != PositionKind.CHASM:
        return False
    from flows.constants import EventName
    from flows.emit import emit_event
    from flows.events.payloads import FallEvent
    from world.areas.positioning.plummet import install_fall_triggers

    # The fall choke point guarantees the consumer exists: idempotently install
    # the room-owned FELL → plummet trigger right before emitting. No-ops when
    # the seeded TriggerDefinition is absent (content not wired here).
    install_fall_triggers(objectdb.location)
    emit_event(
        EventName.FELL,
        FallEvent(faller=objectdb, position=position, source_character=source_character),
        location=objectdb.location,
    )
    return True


# ---------------------------------------------------------------------------
# Position shelter
# ---------------------------------------------------------------------------


def position_shelter_value(
    position: Position, damage_type: DamageType, *, attacks_only: bool = False
) -> int:
    """Sum of all PositionShelter.current_value() for (position, damage_type).

    Returns 0 if no shelter rows exist. Multiple rows stack additively.

    Args:
        attacks_only: When True, only sum rows with applies_to_attacks=True
            (attack-cover). When False (default), sum ALL rows (hazard + attack).
    """
    qs = position.shelters.filter(damage_type=damage_type)
    if attacks_only:
        qs = qs.filter(applies_to_attacks=True)
    return sum(ps.current_value() for ps in qs)


def cleanup_position_shelters(*, now: datetime | None = None) -> int:
    """Delete PositionShelter rows whose current_value() has decayed to zero.

    Iterates rows with non-zero ``change_per_day`` (zero-rate rows never
    decay), computes ``current_value()`` in Python, and deletes those whose
    value has crossed zero. Returns the count of rows deleted.

    Mirrors ``world.locations.services.cleanup_decayed_modifiers``.
    """
    from django.db import transaction

    with transaction.atomic():
        candidates = PositionShelter.objects.exclude(change_per_day=0).select_for_update()
        to_delete_ids: list[int] = [row.pk for row in candidates if row.current_value(now=now) == 0]
        if to_delete_ids:
            PositionShelter.objects.filter(pk__in=to_delete_ids).delete()
        return len(to_delete_ids)
