"""Portal travel services (#2222) — route resolution, discovery, install/dissolve.

A character who KNOWS a portal-travel ``Technique`` (one with
``travel_anchor_kind`` set) and stands in a room carrying an active
``PortalAnchor`` of that kind can travel instantly to another room whose
matching anchor is open to the network (``is_network_open=True``) or where
they hold owner/tenant standing. ``RoomProfile.is_public`` is never
consulted (issue #2222 Decision 5b) — network reachability is governed
entirely by the anchor's own openness/standing gate. A kind with a
``gifted_anima_cost`` needs no technique: any Gifted character travels by it,
and only staff place or remove its anchors (#6274). A kind with a ``hub_room``
leads only to and from that room, and a closed anchor of it only leads out.

Public functions:
- ``travel_anchor_kinds_for(character)`` — the anchor kinds the character can
  travel through (by a known technique, or as a Gifted character).
- ``portal_destinations(character)`` — every reachable destination anchor,
  for discovery UIs.
- ``portal_route(character, destination_room)`` — the eligible
  (anima cost, origin anchor, destination anchor) triple for one specific
  destination, or ``None``.
- ``perform_portal_travel(character, route)`` — commits the travel: anima
  debit, departure/arrival broadcasts, the move itself, room-state push.
  Raises ``CommandError`` pre-move if the character is barred from the
  destination room (#2989 expulsion bar) — the same gate
  ``check_exit_traversal`` enforces for ordinary exit traversal.
- ``install_portal_anchor(persona, room, kind, name)`` /
  ``dissolve_portal_anchor(persona, anchor)`` — standing-gated anchor
  lifecycle management.
- ``install_portal_anchor_as_staff(room, kind, name, *, fixture_key=None)`` —
  staff world-building variant (#2451): no owner/tenant standing check, no
  currency cost.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.message_text import as_written
from world.magic.exceptions import (
    PortalAnchorDissolveNotAllowed,
    PortalAnchorFundsInsufficient,
    PortalAnchorKindAlreadyInstalled,
    PortalAnchorStandingRequired,
)
from world.magic.models import PortalAnchor, PortalAnchorKind, Technique
from world.magic.types.portal_travel import PortalDestination, PortalRoute

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import RoomProfile
    from world.scenes.models import Persona


def _room_profile_for(location: ObjectDB | None) -> RoomProfile | None:
    """Return the ``RoomProfile`` for ``location``, or ``None``.

    Local, in-app lookup rather than importing
    ``actions.definitions.sanctum.room_profile_for_location`` — services
    don't depend on the actions layer. Mirrors the identical inline query in
    ``world.magic.services.technique_acquisition._training_room_discounted_ap_cost``.
    """
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415

    if location is None:
        return None
    return RoomProfile.objects.filter(objectdb=location).first()


def _active_persona_for(character: ObjectDB) -> Persona | None:
    """The character's active persona, or ``None`` if unresolvable.

    Standing checks (``is_owner``/``is_tenant``) are persona-scoped; a
    character with no provisioned sheet/persona simply has no standing
    anywhere.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = character.character_sheet
    if sheet is None:
        return None
    try:
        return active_persona_for_sheet(sheet)
    except ObjectDoesNotExist:
        return None


def _travel_costs(character: ObjectDB) -> dict[int, int]:
    """``{PortalAnchorKind id: anima cost}`` for every kind ``character`` can travel by.

    A kind comes from a travel technique they know (the first by name sets the cost), or is
    a gate open to any Gifted character (#6274). A gate's own cost wins over a technique's.
    """
    from world.magic.services.resonance_environment import magical_profile  # noqa: PLC0415

    sheet = character.character_sheet
    if sheet is None:
        return {}

    costs: dict[int, int] = {}
    for technique in Technique.objects.filter(
        character_grants__character=sheet,
        travel_anchor_kind__isnull=False,
    ).order_by("travel_anchor_kind_id", "name"):
        costs.setdefault(technique.travel_anchor_kind_id, technique.anima_cost)
    if magical_profile(sheet) is not None:
        for gate in PortalAnchorKind.objects.filter(gifted_anima_cost__isnull=False):
            costs[gate.pk] = gate.gifted_anima_cost
    return costs


def _anchor_reachable(anchor: PortalAnchor, persona: Persona | None) -> bool:
    """True when ``anchor`` is open-or-standing for ``persona`` (#2222 Decision).

    Never consults ``RoomProfile.is_public`` — only the anchor's own
    ``is_network_open`` flag, or owner/tenant standing at the anchor's room.
    A closed city gate only leads out, whoever holds the room (#6274).
    """
    if anchor.is_network_open:
        return True
    if persona is None or anchor.kind.gifted_anima_cost is not None:
        return False

    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.services import has_standing  # noqa: PLC0415

    room = anchor.room_profile.objectdb
    # GUEST (#3902). The function already has a public escape hatch above
    # (is_network_open), so this branch is exactly "people with standing here" -- and a
    # key that admits you at the front door but not by the door the household actually
    # uses is a strange key. Recorded as the least certain of the passage calls in
    # #3902's spec; moving it to TENANT is a one-word change if Apostate rules so.
    return has_standing(persona, room, at_least=LocationRole.GUEST)


def travel_anchor_kinds_for(character: ObjectDB) -> list[PortalAnchorKind]:
    """The anchor kinds ``character`` can travel through: by technique, or as a Gifted."""
    return list(PortalAnchorKind.objects.filter(pk__in=_travel_costs(character)))


def _routes_from_here(character: ObjectDB) -> list[PortalRoute]:
    """Every trip ``character`` could make right now from the room they stand in.

    The room holds an active anchor of a kind they can travel by, and the far anchor is of
    the same kind and open-or-standing. A kind with a ``hub_room`` joins that room to each
    other anchor and never two others. Never consults ``RoomProfile.is_public``.
    """
    origin_rp = _room_profile_for(character.location)
    if origin_rp is None:
        return []
    costs = _travel_costs(character)
    here = {
        anchor.kind_id: anchor
        for anchor in PortalAnchor.objects.active().filter(room_profile=origin_rp, kind__in=costs)
    }
    if not here:
        return []

    persona = _active_persona_for(character)
    far_anchors = (
        PortalAnchor.objects.active()
        .filter(kind__in=here)
        .exclude(room_profile=origin_rp)
        .select_related("kind", "room_profile__objectdb")
    )
    return [
        PortalRoute(
            anima_cost=costs[far.kind_id],
            origin_anchor=here[far.kind_id],
            destination_anchor=far,
        )
        for far in far_anchors
        if far.kind.hub_room_id in (None, origin_rp.pk, far.room_profile_id)
        and _anchor_reachable(far, persona)
    ]


def portal_destinations(character: ObjectDB) -> list[PortalDestination]:
    """Every anchor ``character`` could travel to right now, ordered by room name."""
    anchors = [route.destination_anchor for route in _routes_from_here(character)]
    destinations = [
        PortalDestination(anchor=anchor, room=anchor.room_profile.objectdb, kind=anchor.kind)
        for anchor in anchors
    ]
    destinations.sort(key=lambda dest: dest.room.key)
    return destinations


def portal_route(character: ObjectDB, destination_room: ObjectDB) -> PortalRoute | None:
    """The trip from ``character``'s current room to ``destination_room``, or ``None``."""
    return next(
        (
            route
            for route in _routes_from_here(character)
            if route.destination_anchor.room_profile_id == destination_room.pk
        ),
        None,
    )


@transaction.atomic
def perform_portal_travel(character: ObjectDB, route: PortalRoute) -> None:
    """Commit an eligible portal travel: debit, broadcast, move, broadcast, push.

    Lack of anima never refuses the trip (#5023): the charge is the cast's own
    deduct-then-Soulfray path, and it can kill only in a lethal fight.
    Movement reuses ``move_object`` + the state-handle/``send_room_state``
    idiom ``HomeAction`` uses (``actions/definitions/movement.py``).

    Raises:
        CommandError: The character is barred from the destination room
            (#2989 expulsion bar). Checked BEFORE any anima debit or
            broadcast so a refused portal travel costs nothing and
            announces nothing — mirrors ``check_exit_traversal``'s
            pre-traversal discipline, not the post-arrival ward/alarm
            reaction below (a barred character must never land in the
            room at all). ``TravelAction._try_portal_travel`` is this
            function's one caller; it catches ``CommandError`` and
            surfaces the message as a failure ``ActionResult``.
    """
    from commands.exceptions import CommandError  # noqa: PLC0415
    from flows.scene_data_manager import SceneDataManager  # noqa: PLC0415
    from flows.service_functions.communication import (  # noqa: PLC0415
        message_location,
        send_room_state,
    )
    from flows.service_functions.movement import move_object  # noqa: PLC0415
    from typeclasses.characters import ARRIVAL_ANNOUNCED_KWARG  # noqa: PLC0415
    from world.combat.services import active_combat_engagement_for  # noqa: PLC0415
    from world.conditions.services import is_concealed  # noqa: PLC0415
    from world.magic.services.soulfray import charge_anima_with_soulfray  # noqa: PLC0415
    from world.npc_services.expulsion_services import active_bar_for  # noqa: PLC0415

    destination_room = route.destination_anchor.room_profile.objectdb

    barred_sheet = character.character_sheet
    if barred_sheet is not None and active_bar_for(destination_room, barred_sheet) is not None:
        msg = "You are barred from entering there."
        raise CommandError(msg)

    if route.anima_cost > 0:
        engagement = active_combat_engagement_for(character)
        charge_anima_with_soulfray(
            character,
            route.anima_cost,
            lethal=engagement is not None and engagement.source.is_lethal,
        )

    sdm = SceneDataManager()
    actor_state = sdm.initialize_state_for_object(character)
    actor_name = actor_state.get_display_name()

    # Plain third-person text, not $You()/actor-stance — actor-stance conjugates
    # the verb only for non-actor viewers, so a pre-conjugated phrasal verb like
    # "steps into" reads "You steps into ..." on the traveler's own screen. Every
    # viewer, including the traveler, sees the identical third-person line (#2222
    # task-2 review).
    # A hidden traveller is never named (#5534): no departure line, and the arrival is the
    # move hook's nameless line instead of the portal's named one.
    hidden = is_concealed(character)
    if not hidden:
        origin_anchor = route.origin_anchor
        message_location(
            actor_state,
            as_written(f"{actor_name} {origin_anchor.kind.departure_verb} {origin_anchor.name}."),
        )

    dest_state = sdm.initialize_state_for_object(destination_room)
    move_object(actor_state, dest_state, quiet=True, **{ARRIVAL_ANNOUNCED_KWARG: True})

    actor_state = sdm.initialize_state_for_object(character)
    dest_anchor = route.destination_anchor
    if not is_concealed(character):
        message_location(
            actor_state,
            as_written(f"{actor_name} {dest_anchor.kind.arrival_verb} {dest_anchor.name}."),
        )
    send_room_state(actor_state)

    # #2177 whole-branch review, Important #2: portal travel bypassed the
    # ward/alarm reaction entirely -- react_to_unauthorized_entry was only
    # wired into flows.service_functions.movement.traverse_exit, so a room
    # with both a network-open portal anchor and an installed ward/alarm had
    # those defenses silently disabled for portal arrivals (exactly the
    # non-owner/non-tenant population this module's own docstring says can
    # travel to an open anchor). Guard on genuine arrival, mirroring
    # traverse_exit's own discipline.
    if character.location == destination_room:
        from world.room_features.services import react_to_unauthorized_entry  # noqa: PLC0415

        react_to_unauthorized_entry(character, destination_room)


@transaction.atomic
def install_portal_anchor(
    persona: Persona,
    room: ObjectDB,
    kind: PortalAnchorKind,
    name: str,
) -> PortalAnchor:
    """Install a new active ``PortalAnchor`` of ``kind`` in ``room``.

    Gates, in order: owner/tenant standing at ``room``, no existing active
    anchor of ``kind`` already there, and a flat
    ``settings.PORTAL_ANCHOR_INSTALL_COST`` copper debit from the persona's
    purse (checked before debiting — never take the installer's money for an
    install that would be rejected anyway). The balance pre-check covers the
    common case; ``transfer()``'s own row-locked check is the guaranteed
    backstop against a concurrent debit racing the pre-check (#2222 task-2
    review) — its ``ValidationError`` is caught and re-raised as
    ``PortalAnchorFundsInsufficient`` so callers never see a raw currency
    exception.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from world.currency.services import get_or_create_purse, transfer  # noqa: PLC0415
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.services import has_standing  # noqa: PLC0415

    # TENANT (#3902): installing an anchor is furnishing the place, not visiting it.
    if not has_standing(persona, room, at_least=LocationRole.TENANT):
        msg = f"persona={persona.pk} has no tenant standing at room={room.pk}."
        raise PortalAnchorStandingRequired(msg)

    room_profile = _room_profile_for(room)
    if room_profile is None:
        msg = f"room={room.pk} has no RoomProfile."
        raise PortalAnchorStandingRequired(msg)

    if PortalAnchor.objects.active().filter(room_profile=room_profile, kind=kind).exists():
        msg = f"room_profile={room_profile.pk} already has an active anchor of kind={kind.pk}."
        raise PortalAnchorKindAlreadyInstalled(msg)

    cost = settings.PORTAL_ANCHOR_INSTALL_COST
    purse = get_or_create_purse(persona.character_sheet)
    if purse.balance < cost:
        msg = f"purse={purse.pk} balance={purse.balance} < install cost={cost}."
        raise PortalAnchorFundsInsufficient(msg)

    try:
        transfer(amount=cost, reason="portal_anchor_install", from_purse=purse)
    except ValidationError as exc:
        msg = f"purse={purse.pk} transfer of cost={cost} failed: {exc}."
        raise PortalAnchorFundsInsufficient(msg) from exc

    return PortalAnchor.objects.create(
        room_profile=room_profile,
        kind=kind,
        name=name,
        installed_by=persona,
    )


def install_portal_anchor_as_staff(
    room: ObjectDB,
    kind: PortalAnchorKind,
    name: str,
    *,
    fixture_key: str | None = None,
    is_network_open: bool = True,
) -> PortalAnchor:
    """Install a ``PortalAnchor`` from the staff world-builder canvas (#2451).

    A genuine staff variant of ``install_portal_anchor`` — same model write, but
    skips the owner/tenant standing check and the ``PORTAL_ANCHOR_INSTALL_COST``
    debit entirely (staff authoring, not a player action; mirrors slice 2's
    budget-free staff sibling for ``dig_room``). Still enforces the one
    real data invariant: no two active anchors of the same ``kind`` in one room
    (``PortalAnchorKindAlreadyInstalled``, same as the player path). A dissolved
    anchor gives up ``fixture_key``, so staff can put one back where it stood.
    """
    room_profile = _room_profile_for(room)
    if room_profile is None:
        msg = f"room={room.pk} has no RoomProfile."
        raise PortalAnchorStandingRequired(msg)

    if PortalAnchor.objects.active().filter(room_profile=room_profile, kind=kind).exists():
        msg = f"room_profile={room_profile.pk} already has an active anchor of kind={kind.pk}."
        raise PortalAnchorKindAlreadyInstalled(msg)

    if fixture_key is not None:
        for old in PortalAnchor.objects.filter(
            fixture_key=fixture_key, dissolved_at__isnull=False
        ):
            old.fixture_key = None
            old.save(update_fields=["fixture_key"])

    return PortalAnchor.objects.create(
        room_profile=room_profile,
        kind=kind,
        name=name,
        fixture_key=fixture_key,
        is_network_open=is_network_open,
    )


def dissolve_portal_anchor(persona: Persona, anchor: PortalAnchor) -> None:
    """Soft-delete ``anchor`` (owner-gated, no refund — #2222 design)."""
    from world.locations.services import is_owner  # noqa: PLC0415

    room = anchor.room_profile.objectdb
    if not is_owner(persona, room):
        msg = f"persona={persona.pk} lacks owner standing to dissolve anchor={anchor.pk}."
        raise PortalAnchorDissolveNotAllowed(msg)

    anchor.dissolved_at = timezone.now()
    anchor.save(update_fields=["dissolved_at"])
