"""Carrying an unconscious body (#2852): pick up, bring along, set down.

A character who cannot act (unconscious or dead — ``can_act`` False) can be
picked up by a co-located character and carried from room to room: the
``CarriedBody`` link is created here and the carrier's ``at_post_move`` hook
brings the body along (raw ``move_to``, the captivity/auto-flee precedent —
``move_object`` refuses third parties by design). PC bodies are gated on the
``body-handling`` consent category (a body-autonomy call, allowlist default);
NPC bodies are open. The carry releases on set-down, and automatically the
moment the carried character can act again — nobody carries the awake.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from actions.errors import not_found

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.roster.models import RosterTenure
    from world.vitals.models import CarriedBody

logger = logging.getLogger(__name__)


class CarryError(Exception):
    """Base carry failure with a player-safe message."""

    user_message = "You can't do that."

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


def pick_up_body(carrier: ObjectDB, target: ObjectDB) -> CarriedBody:
    """Pick up *target*'s body. Raises CarryError with the reason on refusal."""
    from world.vitals.models import CarriedBody  # noqa: PLC0415
    from world.vitals.services import can_act  # noqa: PLC0415

    carrier_sheet = carrier.character_sheet
    target_sheet = target.character_sheet
    if carrier_sheet is None or target_sheet is None:
        msg = "There is nothing there to carry."
        raise CarryError(msg)
    if carrier == target:
        msg = "You cannot carry yourself."
        raise CarryError(msg)
    if carrier.location is None or carrier.location != target.location:
        msg = not_found(target.get_display_name(carrier)).user_message
        raise CarryError(msg)
    if can_act(target_sheet):
        name = target.get_display_name(carrier)
        msg = f"{name} is in no state to be slung over a shoulder — ask them."
        raise CarryError(msg)
    if not can_act(carrier_sheet):
        msg = "You are in no state to carry anyone."
        raise CarryError(msg)
    if carrier_sheet.cached_carried_bodies:
        msg = "Your arms are already full."
        raise CarryError(msg)
    if CarriedBody.objects.filter(carried=target_sheet).exists():
        msg = f"Someone is already carrying {target.get_display_name(carrier)}."
        raise CarryError(msg)
    if _consent_blocks_body_handling(carrier_sheet, target_sheet):
        msg = f"{target.get_display_name(carrier)}'s player has not consented to body handling."
        raise CarryError(msg)
    link = CarriedBody.objects.create(carrier=carrier_sheet, carried=target_sheet)
    carrier.msg(
        f"You gather up {target.get_display_name(carrier)} and lift them across your shoulders."
    )
    _broadcast_waking(carrier, "{carrier} lifts {carried}'s limp form.", carried=target)
    return link


def set_down_body(carrier: ObjectDB) -> None:
    """Set down whatever body the carrier holds. Raises CarryError if none."""
    carrier_sheet = carrier.character_sheet
    bodies = carrier_sheet.cached_carried_bodies if carrier_sheet is not None else []
    link = bodies[0] if bodies else None
    if link is None:
        msg = "You are not carrying anyone."
        raise CarryError(msg)
    carried_obj = link.carried.character
    carried = carried_obj if carried_obj is not None else "the body"
    link.delete()
    carried_name = carried if carried_obj is None else carried_obj.get_display_name(carrier)
    carrier.msg(f"You ease {carried_name} down.")
    _broadcast_waking(carrier, "{carrier} eases {carried} down gently.", carried=carried)


def _broadcast_waking(carrier: ObjectDB, text: str, *, carried: ObjectDB | str) -> None:
    """Room emit routed through the broadcast-exclusion registry (#2997) — the
    carried body may be unconscious and dreaming (#2287) and must not hear the
    waking room handle them, the same exclusion every routed room broadcast
    applies. Uses the registry union (not `_dreamside_occupants` by name) so a
    second registered resolver (a haunting/vision/glamour) is honored here too."""
    from flows.service_functions.perception_registry import (  # noqa: PLC0415
        resolve_broadcast_exclusions,
    )

    location = carrier.location
    if location is None:
        return
    excluded = resolve_broadcast_exclusions(location)
    excluded.add(carrier)
    # Each listener reads the names of the faces they see (#5403).
    location.msg_contents(text, mapping={"carrier": carrier, "carried": carried}, exclude=excluded)


def carried_body_follow(carrier: ObjectDB) -> ObjectDB | None:
    """Bring the carried body along after the carrier moves (at_post_move hook).

    Releases the carry instead when the carried character can act again —
    nobody gets carried awake. Returns the body if it moved: the carrier's arrival
    settles its covenant vows.
    """
    from typeclasses.characters import WITH_CARRIER_KWARG  # noqa: PLC0415
    from world.vitals.services import can_act  # noqa: PLC0415

    carrier_sheet = carrier.character_sheet
    if carrier_sheet is None:
        return None
    bodies = carrier_sheet.cached_carried_bodies
    if not bodies:
        return None
    link = bodies[0]
    if can_act(link.carried):
        link.delete()
        return None
    carried_obj = link.carried.character
    if carried_obj is None or carrier.location is None:
        return None
    if not carried_obj.move_to(carrier.location, quiet=True, **{WITH_CARRIER_KWARG: True}):
        return None
    return carried_obj


def _consent_blocks_body_handling(
    carrier_sheet: CharacterSheet | None,
    target_sheet: CharacterSheet,
) -> bool:
    """Body-handling consent for PC targets; NPC bodies are open.

    The real PC test is "does the target have an active RosterTenure" --
    ``owner_tenure is None`` below already answers that correctly for an NPC
    (no tenure at all). There used to also be an early ``target.db_account is
    None`` shortcut here, which wrongly short-circuited to "no consent needed"
    for an OFFLINE PC too (#4091 task 12 fix round 3) -- removed rather than
    fixed, since the tenure check already covers its case correctly.
    """
    from world.consent.services import (  # noqa: PLC0415
        body_handling_category,
        consent_blocks_targeting,
    )

    owner_tenure = _active_tenure_for_sheet(target_sheet)
    actor_tenure = _active_tenure_for_sheet(carrier_sheet)
    if owner_tenure is None:
        return False
    return consent_blocks_targeting(
        owner_tenure=owner_tenure,
        category=body_handling_category(),
        actor_tenure=actor_tenure,
    )


def _active_tenure_for_sheet(sheet: CharacterSheet | None) -> RosterTenure | None:
    """The sheet's current RosterTenure, if any (mirrors the makeover gate)."""
    from world.roster.models import RosterTenure  # noqa: PLC0415

    if sheet is None:
        return None
    return RosterTenure.objects.filter(
        roster_entry__character_sheet=sheet, end_date__isnull=True
    ).first()
