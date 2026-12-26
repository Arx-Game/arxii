"""Place and InteractionReceiver models for scene-scoped sub-locations."""

from __future__ import annotations

from typing import Any, ClassVar

from django.db import models
from django.utils import timezone

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.cached_property import PopsParentRowsMixin, pop_cached_rows
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.scenes.constants import PlaceStatus


class Place(SharedMemoryModel):
    """A named sub-location within a room where characters can gather.

    Places let characters cluster into conversational groups within a
    single room. A tavern room might have "the bar", "corner booth",
    and "hearth" as places.
    """

    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    room = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="places",
        help_text="The room this place belongs to",
    )
    status = models.CharField(
        max_length=20,
        choices=PlaceStatus.choices,
        default=PlaceStatus.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["room", "name"],
                condition=models.Q(room__isnull=False),
                name="unique_place_per_room",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_status_display()})"

    @property
    def listeners(self) -> models.QuerySet[PlacePresence]:
        """The seats whose character stands in this place's room now (#5774).

        A character who logged out keeps the seat and is in no room, so what is said there
        meanwhile is not theirs to hear.
        """
        return self.presences.filter(
            persona__character_sheet__character__db_location__isnull=False,
            persona__character_sheet__character__db_location=self.room_id,
        )


class PlacePresence(PopsParentRowsMixin, SharedMemoryModel):
    """Tracks which persona is currently at a place."""

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("persona", "cached_place_seats")]

    place = models.ForeignKey(
        Place,
        on_delete=models.CASCADE,
        related_name="presences",
    )
    persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.CASCADE,
        related_name="place_presences",
    )
    arrived_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["place", "persona"],
                name="unique_presence_per_place",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.persona.name} at {self.place.name}"

    def _pop_parent_rows(self, ids: dict[str, Any]) -> None:
        """Drop the seat list of the character behind the face (#5774).

        The list is on the sheet and not on the face, because a character who gets up
        leaves the seats of every face they have.
        """
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415

        persona = Persona.objects.filter(pk=ids["persona"]).first()
        if persona is not None:
            pop_cached_rows(CharacterSheet, persona.character_sheet_id, "cached_place_seats")


class InteractionReceiver(RelatedCacheClearingMixin, SharedMemoryModel):
    """Records exactly who received a place-scoped or targeted interaction.

    Replaces InteractionAudience for directed/place-scoped interactions.
    For public interactions (no place, no explicit receivers), no receiver
    rows are created -- everyone in the room can see them.
    """

    related_cache_fields: ClassVar[list[str]] = ["interaction"]

    interaction = models.ForeignKey(
        "arxii.Interaction",
        on_delete=models.CASCADE,
        related_name="receivers",
        db_constraint=False,
        help_text="The interaction this receiver record belongs to",
    )
    timestamp = models.DateTimeField(
        help_text="Denormalized from interaction -- required for composite FK "
        "with partitioned table",
    )
    persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.CASCADE,
        related_name="interactions_received",
        help_text="The persona who received this interaction",
    )
    account = models.ForeignKey(
        "accounts.AccountDB",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The account that received this, pinned at creation (#1219). Party identity for "
            "private-content log visibility — stable across persona hand-offs."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["interaction", "persona"],
                name="unique_receiver_per_interaction",
            ),
        ]
        indexes = [
            models.Index(fields=["persona", "interaction"]),
            models.Index(
                fields=["timestamp"],
                name="interactionreceiver_ts_brin",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.persona.name} received interaction {self.interaction_id}"
