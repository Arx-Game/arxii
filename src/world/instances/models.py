from typing import ClassVar

from django.core.exceptions import ValidationError
from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.cached_property import PopsParentRowsMixin
from world.instances.constants import InstanceStatus


class InstancedRoom(PopsParentRowsMixin, SharedMemoryModel):
    """Tracks the lifecycle of a temporary instanced room."""

    # The list its room keeps (``world.room_features.row_lists``, #5557).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("room", "cached_instance_data")]

    room = models.OneToOneField(
        "arxii.RoomProfile",
        on_delete=models.CASCADE,
        related_name="instance_data",
    )
    owner = models.ForeignKey(
        "arxii.CharacterSheet",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="owned_instances",
    )
    gm_owner = models.ForeignKey(
        "arxii.GMProfile",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="owned_instances",
        help_text="GM who spun this instance up (story scene rooms, #2450).",
    )
    # ObjectDB by design (#2608)  noqa: OBJECTDB_FIELD
    # The captivity path passes a raw, unvalidated
    # `character.location` (world/mechanics/effect_handlers.py:861) — no Room
    # typeclass guarantee, so no RoomProfile to point at. `clean()` below asserts
    # Room-ness but is NOT enforced on ORM writes (no full_clean() in save()), so
    # it cannot be relied on as the guarantee. Sibling of Captivity.return_location.
    return_location = models.ForeignKey(
        "objects.ObjectDB",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # The temporary one-way doorway from the anchor room into this instance
    # (#696 gap 7). Targets ExitProfile (the exit↔ObjectDB extension bridge,
    # created at spawn) rather than bare ObjectDB, mirroring how `room` targets
    # RoomProfile. Deleted by complete_instanced_room; SET_NULL so deleting the
    # exit object never takes the lifecycle record with it.
    entrance_exit = models.ForeignKey(
        "arxii.ExitProfile",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # TODO: Replace with FK to mission/template model when missions
    # system is designed. Missions will query instances by source to
    # manage active mission rooms for a player.
    source_key = models.CharField(max_length=200, blank=True)
    status = models.CharField(
        max_length=20,
        choices=InstanceStatus.choices,
        default=InstanceStatus.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Instanced Room"
        verbose_name_plural = "Instanced Rooms"

    def __str__(self):
        return f"Instance: {self.room.objectdb.db_key} ({self.get_status_display()})"

    def clean(self):
        if self.return_location_id is not None:
            loc = self.return_location
            if loc is None or not loc.is_typeclass("typeclasses.rooms.Room", exact=False):
                msg = "return_location must be a Room typeclass."
                raise ValidationError({"return_location": msg})
