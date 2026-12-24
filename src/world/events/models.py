from typing import Any, ClassVar

from django.core.exceptions import ValidationError
from django.db import models

from core.mixins import DiscriminatorMixin
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.cached_property import (
    PoppedCachedProperty,
    PopsParentRowsMixin,
    PrunedCachedProperty,
)
from world.events.constants import (
    EventStatus,
    GrandeurCategory,
    InvitationResponse,
    InvitationTargetType,
)
from world.game_clock.constants import TimePhase

# Lazy model reference (Django app_label.ModelName), extracted to satisfy S1192.
PERSONA_MODEL = "arxii.Persona"


class Event(SharedMemoryModel):
    """A scheduled RP gathering — ball, meeting, ritual, training session.

    Events handle scheduling, access control, and room state. Scenes handle
    RP recording. An Event spawns a Scene when RP begins.
    """

    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    location = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.PROTECT,
        related_name="events",
        help_text="The room where this event takes place",
    )
    status = models.CharField(
        max_length=20,
        choices=EventStatus.choices,
        default=EventStatus.DRAFT,
        db_index=True,
    )
    is_public = models.BooleanField(
        default=True,
        help_text="Public events are visible on the calendar to everyone",
    )
    host_society = models.ForeignKey(
        "arxii.Society",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="hosted_events",
        help_text=(
            "The society whose taste judges fashion presentations at this event "
            "(#514). Null => no fashion judging here. #750 handles the general "
            "perceiving-society derivation for non-event scenes."
        ),
    )

    # Scheduling — real time is primary, IC time derived then adjustable
    scheduled_real_time = models.DateTimeField(
        help_text="The OOC date/time players schedule for",
    )
    scheduled_ic_time = models.DateTimeField(
        help_text="IC datetime — derived from game clock, then adjustable",
    )
    time_phase = models.CharField(
        max_length=10,
        choices=TimePhase.choices,
        default=TimePhase.DAY,
        help_text="Time-of-day phase for the event (scene time freezes here)",
    )

    # Lifecycle
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "scheduled_real_time"]),
            models.Index(fields=["location", "scheduled_real_time"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_status_display()})"

    @property
    def is_active(self) -> bool:
        return self.status == EventStatus.ACTIVE

    @property
    def is_upcoming(self) -> bool:
        return self.status == EventStatus.SCHEDULED

    def _validate_privacy_against_room(self) -> None:
        if self.is_public:
            return
        if self.location_id is not None and self.location.is_public:
            raise ValidationError(
                {"is_public": "A private event cannot be held in a publicly-listed room."}
            )

    def clean(self) -> None:
        super().clean()
        self._validate_privacy_against_room()

    # These row lists serve as fallbacks when instances are accessed outside the
    # ViewSet (admin, shell, service functions); the ViewSet fills them with
    # Prefetch(to_attr=...). Each child row pops its list when it is written or
    # deleted (PopsParentRowsMixin), or a long-lived event would never show it.
    @PrunedCachedProperty
    def hosts_cached(self) -> list["EventHost"]:
        return list(self.hosts.select_related("persona"))

    @PrunedCachedProperty
    def invitations_cached(self) -> list["EventInvitation"]:
        return list(
            self.invitations.select_related(
                "target_persona", "target_organization", "target_society"
            )
        )

    @PrunedCachedProperty
    def grandeur_contributions_cached(self) -> list["EventGrandeurContribution"]:
        return list(self.grandeur_contributions.select_related("contributed_by"))

    @PoppedCachedProperty
    def cached_modification(self) -> "EventModification | None":
        """What the event changes about its room, or None (#5771). One row and not a list,
        because the key is one-to-one; the reverse accessor would go on answering with a row
        staff removed. Any ``EventModification`` write drops it."""
        return EventModification.objects.filter(event=self).first()


class EventHost(PopsParentRowsMixin, SharedMemoryModel):
    """A host persona for an event. Multiple hosts supported."""

    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [("event", "hosts_cached")]

    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name="hosts",
    )
    persona = models.ForeignKey(
        PERSONA_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="hosted_events",
    )
    is_primary = models.BooleanField(
        default=False,
        help_text="The primary host is the 'face' of the event on listings",
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "persona"],
                condition=models.Q(persona__isnull=False),
                name="unique_event_host",
            ),
        ]

    def __str__(self) -> str:
        persona_name = self.persona.name if self.persona else "(deleted)"
        return f"{persona_name} hosting {self.event.name}"


class EventInvitation(PopsParentRowsMixin, DiscriminatorMixin, SharedMemoryModel):
    """An invitation to an event — can target a persona, organization, or society."""

    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [("event", "invitations_cached")]

    DISCRIMINATOR_FIELD = "target_type"
    DISCRIMINATOR_MAP = {
        InvitationTargetType.PERSONA: "target_persona",
        InvitationTargetType.ORGANIZATION: "target_organization",
        InvitationTargetType.SOCIETY: "target_society",
    }

    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name="invitations",
    )
    target_type = models.CharField(
        max_length=20,
        choices=InvitationTargetType.choices,
    )
    target_persona = models.ForeignKey(
        PERSONA_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="event_invitations",
    )
    target_organization = models.ForeignKey(
        "arxii.Organization",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="event_invitations",
    )
    target_society = models.ForeignKey(
        "arxii.Society",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="event_invitations",
    )
    can_bring_guests = models.BooleanField(default=False)
    invited_at = models.DateTimeField(auto_now_add=True)
    invited_by = models.ForeignKey(
        PERSONA_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invitations_sent",
    )
    # RSVP — only meaningful on PERSONA invitations (group invites have no
    # per-member row). Default PENDING until the invitee responds.
    response = models.CharField(
        max_length=10,
        choices=InvitationResponse.choices,
        default=InvitationResponse.PENDING,
        db_index=True,
    )
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "target_type", "target_persona"],
                condition=models.Q(target_type=InvitationTargetType.PERSONA),
                name="unique_persona_invitation",
            ),
            models.UniqueConstraint(
                fields=["event", "target_type", "target_organization"],
                condition=models.Q(target_type=InvitationTargetType.ORGANIZATION),
                name="unique_organization_invitation",
            ),
            models.UniqueConstraint(
                fields=["event", "target_type", "target_society"],
                condition=models.Q(target_type=InvitationTargetType.SOCIETY),
                name="unique_society_invitation",
            ),
        ]

    def __str__(self) -> str:
        return f"Invitation to {self.event.name}: {self.get_active_target_name()}"


class EventModification(PopsParentRowsMixin, SharedMemoryModel):
    """Room modifications applied while an event is ACTIVE.

    Stub model — only room_description_overlay is functional for MVP.
    Full design of additional modification types requires a dedicated
    brainstorming session before expanding this schema.
    """

    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [("event", "cached_modification")]

    event = models.OneToOneField(
        Event,
        on_delete=models.CASCADE,
        related_name="modification",
    )
    room_description_overlay = models.TextField(
        blank=True,
        help_text="Text that augments the room description while event is active",
    )

    def __str__(self) -> str:
        return f"Modifications for {self.event.name}"


class CateringRole(models.TextChoices):
    """What an item did at an event's table (#2869)."""

    CONTAINER = "container", "Catering Vessel"
    PROVISION = "provision", "Provision"


class EventCatering(SharedMemoryModel):
    """One item's service at an event's table — vessel or provision (#2869).

    Nothing is consumed: the row is a permanent tag on a still-real item.
    A container flagged for an event earns a CONTAINER row; every consumable
    put into it earns a PROVISION row, and PROVISION quality is what the
    completion hook sums into the host's Hospitality prestige.

    The tag outlives the occasion by design. Food taken back out stays
    tagged (setting it out was the contribution), and a vessel that serves
    ten banquets carries ten rows — so a well-travelled amphora tells its
    own story on examine.
    """

    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name="catering",
    )
    item_instance = models.ForeignKey(
        "arxii.ItemInstance",
        on_delete=models.CASCADE,
        related_name="catering_uses",
        help_text="The vessel or provision itself — still a real item in the world.",
    )
    role = models.CharField(
        max_length=16,
        choices=CateringRole.choices,
        help_text="CONTAINER (a flagged vessel) or PROVISION (a consumable set out in one).",
    )
    contributed_by = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="catering_contributions",
        help_text="Who flagged the vessel or set the dish out (provenance).",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Event Catering"
        verbose_name_plural = "Event Catering"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "item_instance"],
                name="events_catering_unique_item_per_event",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_instance} at {self.event} ({self.role})"


class EventGrandeurContribution(PopsParentRowsMixin, SharedMemoryModel):
    """One spend against a once-in-a-lifetime event's grandeur budget (#2357).

    Catering-shaped sibling to ``EventCatering``: VENUE/ENTERTAINMENT/FAVORS/DECOR
    are the uncovered slices of a wedding/coronation budget (food stays
    ``EventCatering``'s lane). ``transfer`` is the audit link into the currency
    ledger — never re-derive amount_spent from it, it is denormalized onto this
    row for query convenience. Multiple hosts/contributors can each add rows,
    mirroring catering's multi-contributor shape.
    """

    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [
        ("event", "grandeur_contributions_cached")
    ]

    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name="grandeur_contributions",
    )
    category = models.CharField(
        max_length=16,
        choices=GrandeurCategory.choices,
        help_text="What slice of the budget this spend paid for.",
    )
    contributed_by = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.PROTECT,
        related_name="grandeur_contributions",
        help_text="Who authorized the spend (purse or treasury source).",
    )
    amount_spent = models.PositiveIntegerField(help_text="Coppers spent, mirrors CurrencyTransfer.")
    transfer = models.ForeignKey(
        "arxii.CurrencyTransfer",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="Audit link to the currency sink transfer this row records.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Event Grandeur Contribution"
        verbose_name_plural = "Event Grandeur Contributions"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.contributed_by} spent on {self.category} at {self.event}"
