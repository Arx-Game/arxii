"""The numbers and default text of apartment rooms (#5819)."""

from django.db import models

#: Bedrooms a hall holds before the next hall opens.
SLOTS_PER_HALL = 20
#: Floors a building holds before the next building opens off the same Circle.
FLOORS_PER_BUILDING = 20


class Wing(models.IntegerChoices):
    """A hall's place on its floor. The values are the order the halls fill in.

    Every name but CENTRAL is a direction in ``world.areas.constants.DIRECTIONS``.
    """

    CENTRAL = 0, "Central"
    NORTH = 1, "North"
    NORTHEAST = 2, "Northeast"
    EAST = 3, "East"
    SOUTHEAST = 4, "Southeast"
    SOUTH = 5, "South"
    SOUTHWEST = 6, "Southwest"
    WEST = 7, "West"
    NORTHWEST = 8, "Northwest"


class ApartmentPiece(models.TextChoices):
    """What a template describes."""

    BUILDING = "building", "Building"
    HALLWAY = "hallway", "Hallway"
    BEDROOM = "bedroom", "Bedroom"


#: What a piece is called and reads as until staff write its template.
DEFAULT_NAMES = {
    ApartmentPiece.BUILDING: "[PLACEHOLDER] Apartment building",
    ApartmentPiece.HALLWAY: "[PLACEHOLDER] Hallway",
    ApartmentPiece.BEDROOM: "[PLACEHOLDER] Bedroom",
}
DEFAULT_DESCRIPTIONS = {
    ApartmentPiece.BUILDING: "[PLACEHOLDER] An apartment building.",
    ApartmentPiece.HALLWAY: "[PLACEHOLDER] A hallway with doors.",
    ApartmentPiece.BEDROOM: "[PLACEHOLDER] A bedroom.",
}

#: The exit that leaves a bedroom for its hall, and a building for its Circle.
OUT_EXIT_NAME = "out"
OUT_EXIT_ALIASES = ("o",)

DOOR_NOT_FORCEABLE_MESSAGE = "You can't force that door: its resident doesn't allow it."
