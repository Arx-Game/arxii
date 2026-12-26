"""Where apartment buildings stand, what they read as, and who lives where (#5819)."""

from django.db import models
from django.utils.functional import cached_property
from evennia.utils.idmapper.models import SharedMemoryModel

from world.apartments.constants import SLOTS_PER_HALL, ApartmentPiece, Wing


class ApartmentSite(SharedMemoryModel):
    """A Circle: the staff-made room the game builds apartment buildings off.

    A site serves one Beginning (approval grants a room there) or one mission
    (finishing it grants a room there), never both.
    """

    circle = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.PROTECT,
        related_name="apartment_sites",
        help_text="The room the buildings open off. Staff make it and the street to it.",
    )
    beginnings = models.OneToOneField(
        "arxii.Beginnings",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="apartment_site",
        help_text="A new character of this Beginning gets a bedroom here.",
    )
    mission_template = models.OneToOneField(
        "arxii.MissionTemplate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="apartment_site",
        help_text="Succeeding at this mission gives each member a bedroom here.",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(beginnings__isnull=False, mission_template__isnull=True)
                | models.Q(beginnings__isnull=True, mission_template__isnull=False),
                name="apartment_site_one_source",
                violation_error_message="Choose a Beginning or a mission, not both.",
            ),
        ]

    def __str__(self) -> str:
        source = self.beginnings if self.beginnings_id is not None else self.mission_template
        return f"Apartments for {source}"

    @cached_property
    def cached_templates(self) -> dict[str, "ApartmentTemplate"]:
        """The site's templates by piece. ``forget_templates`` after a write."""
        return {row.piece: row for row in self.templates.all()}

    def forget_templates(self) -> None:
        self.__dict__.pop("cached_templates", None)


class ApartmentTemplate(SharedMemoryModel):
    """What one piece of a site's buildings is called and reads as."""

    site = models.ForeignKey(ApartmentSite, on_delete=models.CASCADE, related_name="templates")
    piece = models.CharField(max_length=10, choices=ApartmentPiece.choices)
    name = models.CharField(max_length=80)
    description = models.TextField(blank=True)
    size = models.ForeignKey(
        "arxii.RoomSizeTier",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="How big the room is. Ignored for the building.",
    )

    class Meta:
        ordering = ["site", "piece"]
        constraints = [
            models.UniqueConstraint(fields=["site", "piece"], name="apartment_one_template"),
        ]

    def __str__(self) -> str:
        return f"{self.get_piece_display()} of {self.site}"


class ApartmentHall(SharedMemoryModel):
    """One hall: its place in its building and how many bedrooms open off it."""

    site = models.ForeignKey(ApartmentSite, on_delete=models.PROTECT, related_name="halls")
    building_number = models.PositiveSmallIntegerField()
    area = models.ForeignKey(
        "arxii.Area",
        on_delete=models.PROTECT,
        related_name="apartment_halls",
        help_text="The building this hall is in.",
    )
    floor = models.PositiveSmallIntegerField()
    wing = models.PositiveSmallIntegerField(choices=Wing.choices)
    room_profile = models.OneToOneField(
        "arxii.RoomProfile", on_delete=models.PROTECT, related_name="apartment_hall"
    )
    bedroom_count = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["site", "building_number", "floor", "wing"],
                name="apartment_one_hall_per_place",
            ),
        ]

    def __str__(self) -> str:
        return f"Building {self.building_number}, floor {self.floor}, {self.get_wing_display()}"


class ApartmentRoom(SharedMemoryModel):
    """One bedroom, its resident and its door in the hall."""

    hall = models.ForeignKey(ApartmentHall, on_delete=models.PROTECT, related_name="rooms")
    # The hall's site again, so "one room per site" is a constraint and one index read.
    site = models.ForeignKey(ApartmentSite, on_delete=models.PROTECT, related_name="rooms")
    slot = models.PositiveSmallIntegerField()
    resident = models.ForeignKey(
        "arxii.CharacterSheet", on_delete=models.CASCADE, related_name="apartment_rooms"
    )
    room_profile = models.OneToOneField(
        "arxii.RoomProfile", on_delete=models.CASCADE, related_name="apartment_room"
    )
    door = models.OneToOneField(
        "arxii.ExitProfile", on_delete=models.CASCADE, related_name="apartment_room"
    )
    has_own_text = models.BooleanField(
        default=False,
        help_text="The resident wrote their own name or description; templates leave it alone.",
    )
    allows_forcing = models.BooleanField(
        default=False, help_text="The resident lets the door be picked or broken."
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["hall", "slot"], name="apartment_one_per_slot"),
            models.UniqueConstraint(fields=["site", "resident"], name="apartment_one_per_site"),
            models.CheckConstraint(
                condition=models.Q(slot__gte=1, slot__lte=SLOTS_PER_HALL),
                name="apartment_slot_in_hall",
            ),
        ]

    def __str__(self) -> str:
        return f"Slot {self.slot}, {self.hall}"
