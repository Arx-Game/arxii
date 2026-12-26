"""Trade models (#2990): two-sided negotiated exchange between co-located characters.

Mirrors ``world.items.market``'s shape (per ADR-0017: a new subsystem is a
submodule of an existing app) but solves a different problem — negotiation,
not posted-price buy-now. A ``TradeSession`` is CharacterSheet-keyed (the
body owns items, #684 — see ``ItemInstance.holder_character_sheet``), not
Persona-keyed, and moves through PROPOSED -> ACTIVE -> COMPLETED/CANCELLED.
Each side also keeps the face it was trading as, which is the only name the
session shows (#5403).
``TradeItemStake`` rows declare which items are on the table per side; plain
coin columns on the session cover coin (no list needed — one scalar per
side). See ``world.items.trade.services`` for the full state machine and the
atomic ``execute_trade`` swap (a two-phase ``select_for_update`` pattern).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.cached_property import PopsParentRowsMixin, PrunedCachedProperty

if TYPE_CHECKING:
    from world.scenes.models import Persona

_CHARACTER_SHEET_FK = "arxii.CharacterSheet"
_INSTANCE_FK = "arxii.ItemInstance"
_PERSONA_FK = "arxii.Persona"


class TradeSession(SharedMemoryModel):
    """A negotiated trade between two co-located characters (#2990).

    No DB-level "one open session per pair" constraint — a symmetric-pair
    partial unique index needs canonical ordering and buys little;
    ``propose_trade`` checks for an existing open session either direction
    inside its own ``transaction.atomic()`` instead.
    """

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    initiator_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="trade_sessions_initiated",
        help_text="The character who proposed the trade.",
    )
    counterparty_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="trade_sessions_received",
        help_text="The character invited to the trade.",
    )
    initiator_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="trade_sessions_initiated_as",
        help_text="The face the proposer wore.",
    )
    initiator_face_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
        help_text="That face's name, kept if it is removed.",
    )
    counterparty_persona = models.ForeignKey(
        _PERSONA_FK,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="trade_sessions_received_as",
        help_text="The face the invited character showed.",
    )
    counterparty_face_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
        help_text="That face's name, kept if it is removed.",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PROPOSED,
    )
    initiator_confirmed = models.BooleanField(default=False)
    counterparty_confirmed = models.BooleanField(default=False)
    initiator_coppers = models.PositiveIntegerField(
        default=0,
        help_text="Coin the initiator has staged onto the table.",
    )
    counterparty_coppers = models.PositiveIntegerField(
        default=0,
        help_text="Coin the counterparty has staged onto the table.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the session reached COMPLETED or CANCELLED.",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["initiator_sheet", "status"]),
            models.Index(fields=["counterparty_sheet", "status"]),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        """A side with no face given trades as the face that character wears (#5403)."""
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        if not self.initiator_face_name:
            if self.initiator_persona_id is None:
                self.initiator_persona = active_persona_for_sheet(self.initiator_sheet)
            self.initiator_face_name = self.initiator_persona.name
        if not self.counterparty_face_name:
            if self.counterparty_persona_id is None:
                self.counterparty_persona = active_persona_for_sheet(self.counterparty_sheet)
            self.counterparty_face_name = self.counterparty_persona.name
        super().save(*args, **kwargs)

    @PrunedCachedProperty
    def cached_item_stakes(self) -> list[TradeItemStake]:
        """What is on the table, oldest first. A stake put in or taken out drops the list
        (``TradeItemStake.parent_cached_rows``), so an open trade is read as it stands (#5758)."""
        return list(self.item_stakes.select_related("item_instance"))

    def face_of(self, sheet_id: int) -> Persona | None:
        """The face the party ``sheet_id`` trades as."""
        if sheet_id == self.initiator_sheet_id:
            return self.initiator_persona
        return self.counterparty_persona

    def name_of(self, sheet_id: int) -> str:
        """The name the party ``sheet_id`` is shown under."""
        face = self.face_of(sheet_id)
        if face is not None:
            return face.name
        if sheet_id == self.initiator_sheet_id:
            return self.initiator_face_name
        return self.counterparty_face_name

    def __str__(self) -> str:
        return (
            f"Trade #{self.pk}: {self.initiator_sheet} <-> "
            f"{self.counterparty_sheet} ({self.status})"
        )

    def other_sheet_id(self, sheet_id: int) -> int:
        """Return the other party's sheet pk given one side's pk.

        Raises ``ValueError`` if ``sheet_id`` is neither party — callers use
        this only after already confirming membership, so this is a
        programmer-error guard, not a player-facing validation.
        """
        if sheet_id == self.initiator_sheet_id:
            return self.counterparty_sheet_id
        if sheet_id == self.counterparty_sheet_id:
            return self.initiator_sheet_id
        msg = f"Sheet {sheet_id} is not a party to trade #{self.pk}."
        raise ValueError(msg)


class TradeItemStake(PopsParentRowsMixin, SharedMemoryModel):
    """One item a party has put on the table in a ``TradeSession`` (#2990).

    No DB constraint blocking the same item staked in two sessions at once
    (can't express "no other open session" across a join in a
    ``UniqueConstraint``) — ``stake_item`` re-verifies possession under
    ``select_for_update`` at stake time, and ``execute_trade`` re-verifies
    again at execute time.
    """

    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = [("session", "cached_item_stakes")]

    session = models.ForeignKey(
        TradeSession,
        on_delete=models.CASCADE,
        related_name="item_stakes",
    )
    offered_by_sheet = models.ForeignKey(
        _CHARACTER_SHEET_FK,
        on_delete=models.CASCADE,
        related_name="trade_stakes",
        help_text="Must equal session.initiator_sheet or session.counterparty_sheet.",
    )
    item_instance = models.ForeignKey(
        _INSTANCE_FK,
        on_delete=models.CASCADE,
        related_name="trade_stakes",
    )
    staked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["staked_at"]
        indexes = [models.Index(fields=["session"])]

    def __str__(self) -> str:
        return f"{self.item_instance} staked by {self.offered_by_sheet} in trade #{self.session_id}"
