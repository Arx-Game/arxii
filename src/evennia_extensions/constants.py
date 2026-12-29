"""Shared enums for evennia_extensions models."""

from __future__ import annotations

from django.db import models


class ExitKind(models.TextChoices):
    """What kind of traversal object an exit is.

    Mirrors ``RoomProfile``'s typed-state pattern for exits. ``DOOR`` is the
    default for all existing exits; ``WINDOW`` is the first stateful kind that
    can be opened/closed and affects traversal + room enclosure. ``OPEN_WAY`` is a street or
    an archway: there is nothing in it to knock on, lock or bar (#6091).
    ``services.exits.exit_kind_of`` answers for an exit that has no row yet.
    """

    OPEN_WAY = "open_way", "Open way"
    DOOR = "door", "Door"
    WINDOW = "window", "Window"


class RoomEnclosure(models.TextChoices):
    """How enclosed a room is — gates which outdoor weather reaches its inhabitants (#1514).

    A finer-grained companion to ``RoomProfile.is_outdoor`` (which stays as the coarse
    weather-writes/permit flag). Enclosure shelters the *weather* exposure axes (rain/snow,
    wind); *temperature* (COLD/HEAT) seeps through regardless and is countered by
    fixtures/style, not enclosure. Which axes each level shelters lives in
    ``world.locations.constants.ENCLOSURE_SHELTERED_AXES``.
    """

    OPEN_AIR = "open_air", "Open-air"  # exposed to all weather (a veranda with no roof)
    ROOFED = "roofed", "Roofed"  # a roof stops rain/snow, but wind still reaches you
    WALLED = "walled", "Walled"  # roof + walls stop rain/snow and wind
    SEALED = "sealed", "Sealed"  # fully enclosed; also the substrate for future insulation
