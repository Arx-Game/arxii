"""Persist + reload the per-cast power ledger off an ACTION Interaction."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.magic.types.power_ledger import PowerLedger, PowerLedgerEntry
from world.magic.types.pull import PowerPart
from world.scenes.models import Interaction, InteractionPowerLedgerEntry, InteractionPowerPart

if TYPE_CHECKING:
    from collections.abc import Sequence

    from world.scenes.models import Scene


def persist_power_ledger(*, interaction: Interaction, ledger: PowerLedger | None) -> None:
    """Copy a transient PowerLedger's entries onto the interaction.

    No-op when empty, or for a row that is never stored (``Interaction.is_unstored``).
    """
    if ledger is None or not ledger.entries or interaction.is_unstored:
        return
    InteractionPowerLedgerEntry.objects.bulk_create(
        [
            InteractionPowerLedgerEntry(
                interaction=interaction,
                ordering=i,
                stage=entry.stage,
                source_label=entry.source_label,
                op=entry.op,
                amount=entry.amount,
                running_total=entry.running_total,
            )
            for i, entry in enumerate(ledger.entries)
        ]
    )


def persist_power_parts(*, interaction: Interaction, parts: Sequence[PowerPart]) -> None:
    """Save a cast's power rows on the interaction, in order (#5347).

    No-op when empty, or for a row that is never stored (``Interaction.is_unstored``).
    """
    if not parts or interaction.is_unstored:
        return
    InteractionPowerPart.objects.bulk_create(
        [
            InteractionPowerPart(
                interaction=interaction, ordering=i, label=part.label, value=part.value
            )
            for i, part in enumerate(parts)
        ]
    )


def persist_cast_power(
    *,
    interaction: Interaction,
    ledger: PowerLedger | None,
    parts: Sequence[PowerPart],
) -> None:
    """Save a cast's ledger and its power rows on the interaction it resolved into (#5347).

    ``parts`` are the cast's own rows; the rows saved fold in what the outcome's ledger added
    after them (``outcome_power_parts``), so a fight cast saves the rows a scene cast shows.
    """
    from world.magic.services.cast_preview import outcome_power_parts  # noqa: PLC0415

    persist_power_ledger(interaction=interaction, ledger=ledger)
    persist_power_parts(interaction=interaction, parts=outcome_power_parts(parts, ledger))


def load_power_parts(interaction_id: int) -> tuple[PowerPart, ...]:
    """The power rows saved on an interaction, in order; empty when it has none."""
    return tuple(
        PowerPart(row.label, row.value)
        for row in InteractionPowerPart.objects.filter(interaction_id=interaction_id).order_by(
            "ordering"
        )
    )


def load_persisted_ledger(interaction_id: int) -> PowerLedger | None:
    """Rebuild a PowerLedger dataclass from persisted rows, or None when none exist."""
    rows = list(
        InteractionPowerLedgerEntry.objects.filter(interaction_id=interaction_id).order_by(
            "ordering"
        )
    )
    if not rows:
        return None
    entries = tuple(
        PowerLedgerEntry(
            stage=row.stage,
            source_label=row.source_label,
            op=row.op,
            amount=row.amount,
            running_total=row.running_total,
        )
        for row in rows
    )
    return PowerLedger(entries=entries, total=entries[-1].running_total)


def purge_scene_power_ledger(scene: Scene) -> None:
    """Delete all persisted power-ledger rows and power rows for a scene's interactions.

    Called when a scene finishes — the ledger is scene-lifetime only, so it's
    chucked once the scene resolves. The Interaction records themselves remain.
    """
    InteractionPowerLedgerEntry.objects.filter(interaction__scene=scene).delete()
    InteractionPowerPart.objects.filter(interaction__scene=scene).delete()


def viewer_can_see_ledger(interaction: Interaction, user: object) -> bool:
    """True for staff, and for whoever reads as the character behind ``interaction.persona``.

    That is the account that plays it, or the borrower of a lent NPC (``readable_sheet_ids``).
    """
    from web.api.permissions import readable_sheet_ids  # noqa: PLC0415

    if not user.is_authenticated:
        return False
    return user.is_staff or interaction.persona.character_sheet_id in readable_sheet_ids(user)
