"""The rows creation changes that were there before it, put back if it fails.

A rollback restores the tables, not the copies in memory (``core.identity_map``). The new
character's own rows are taken back where they are made. These are the shared ones: the place
in a family its player chose, a crew's corner and the lands of a house. Left changed, the next
approval reads them as taken and builds the character without them, or not at all.
"""

from __future__ import annotations

from contextlib import suppress
from typing import TYPE_CHECKING

from core.identity_map import CacheGuard
from world.apartments.services import on_failure

if TYPE_CHECKING:
    from world.character_creation.models import CharacterDraft


def keep_claimed_rows(draft: CharacterDraft) -> None:
    """Call before the first write, inside ``discarding_rooms_on_failure``."""
    guard = CacheGuard()
    guard.keep(draft)  # it is given the new family
    _keep_family_places(guard, draft)
    _keep_crew_corner(guard, draft)
    _keep_house_lands(guard, draft)
    on_failure(guard.restore)


def _keep_family_places(guard: CacheGuard, draft: CharacterDraft) -> None:
    """The opening, the named place and the pool of places, with the parents each brings."""
    from world.roster.models import FamilyMembership, ParentageEdge  # noqa: PLC0415

    vacancy = draft.selected_vacancy
    nodes = [draft.claimed_kin_slot, vacancy.kin_node if vacancy else None]
    pools = [draft.claimed_kin_pool, vacancy.kin_pool if vacancy else None]
    guard.keep(vacancy, *nodes, *pools)
    for pool in filter(None, pools):
        guard.keep(*pool.parents.all())
    for node in filter(None, nodes):
        # An adoption rewrites these, and a parent with no species is given one.
        guard.keep(*FamilyMembership.objects.filter(kinsperson=node))
        for edge in ParentageEdge.objects.filter(child=node).select_related("parent"):
            guard.keep(edge, edge.parent)


def _keep_crew_corner(guard: CacheGuard, draft: CharacterDraft) -> None:
    """The corner a new crew claims, with what already stands on its rooms."""
    from world.character_creation.validators import _draft_crew_slot  # noqa: PLC0415
    from world.currency.models import OrgIncomeStream  # noqa: PLC0415
    from world.locations.models import LocationValueModifier  # noqa: PLC0415
    from world.societies.models import Turf  # noqa: PLC0415

    slot = _draft_crew_slot(draft)
    if slot is None:
        return
    rooms = list(slot.rooms.all())
    guard.keep(slot, *rooms)
    for model in (Turf, OrgIncomeStream, LocationValueModifier):
        guard.keep(*model.objects.filter(room_profile__in=rooms))


def _keep_house_lands(guard: CacheGuard, draft: CharacterDraft) -> None:
    """The titles, areas and domains a house of the player's own is seated on."""
    from world.character_creation.holds import held_by_others  # noqa: PLC0415
    from world.societies.houses.almanach import (  # noqa: PLC0415
        chain_land_domain,
        claim_grants,
        rung_area_for_title,
    )
    from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

    claim = draft.defined_house()
    if claim is None:
        return
    title = claim.title
    guard.keep(title)
    if title.seat_domain_id is None:
        return
    # The lands the house would be built on: a barony another live application picked
    # itself stays with it (#6162), as it does where the house is built.
    withheld = held_by_others(draft).direct_title_ids
    # A title that cannot be seated is refused, with its reason, where the house is built.
    with suppress(HousesServiceError):
        for granted in claim_grants(title, withheld=withheld):
            land = chain_land_domain(granted)
            guard.keep(
                granted,
                granted.seat_domain,
                rung_area_for_title(granted),
                land,
                land.hall if land else None,
            )
