"""The location rows a room or an area keeps in memory (#5557).

A room's ownership, tenancy and value cascade is read on every step into it. Each row
of those four tables hangs off one room profile or one area, so each of those keeps its
own rows in a list, and a reader walks the room and the areas above it
(``world.locations.services._room_profile_and_chain``) and reads the lists. A row's
save or delete drops the list it is in (``PopsParentRowsMixin`` on the four models).
"""

from __future__ import annotations

from typing import ClassVar

from django.db.models import Q
from django.utils import timezone

from evennia_extensions.cached_property import PrunedCachedProperty


class LocationRowListsMixin:
    """The four row lists, for ``RoomProfile`` and ``Area``.

    ``location_parent_field`` names the foreign key on the location models that points
    at this model: ``room_profile`` or ``area``.
    """

    location_parent_field: ClassVar[str]

    @PrunedCachedProperty
    def cached_location_overrides(self) -> list:
        """The fixed values set on this place, on every axis."""
        from world.locations.models import LocationValueOverride  # noqa: PLC0415

        return list(LocationValueOverride.objects.filter(**{self.location_parent_field: self}))

    @PrunedCachedProperty
    def cached_location_modifiers(self) -> list:
        """The modifiers on this place, on every axis. A modifier that has decayed to
        nothing stays listed and reads as 0 (``current_value``) until the sweep deletes it."""
        from world.locations.models import LocationValueModifier  # noqa: PLC0415

        return list(
            LocationValueModifier.objects.filter(
                **{self.location_parent_field: self}
            ).select_related("resonance__affinity")
        )

    @PrunedCachedProperty
    def cached_location_ownerships(self) -> list:
        """The deed held on this place now. Ended rows are left out; ending one saves it,
        which drops this list."""
        from world.locations.models import LocationOwnership  # noqa: PLC0415

        return list(
            LocationOwnership.objects.filter(
                ended_at__isnull=True, **{self.location_parent_field: self}
            )
        )

    @PrunedCachedProperty
    def cached_location_tenancies(self) -> list:
        """The grants of use on this place that had not ended when the list was read. One
        that ends later is compared with the clock by the reader."""
        from world.locations.models import LocationTenancy  # noqa: PLC0415

        return list(
            LocationTenancy.objects.filter(
                Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now()),
                **{self.location_parent_field: self},
            )
        )
