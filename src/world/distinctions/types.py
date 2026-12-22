# src/world/distinctions/types.py
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

from django.db import models

if TYPE_CHECKING:
    from world.character_creation.models import DistinctionOffer
    from world.distinctions.models import Distinction


@dataclass
class ValidatedDistinction:
    """Validated distinction data for adding to a draft.

    ``offer`` is the ``DistinctionOffer`` row the pick was validated against
    (#3675), every CG add goes through an offer now, so it is required.
    """

    distinction: Distinction
    rank: int
    notes: str
    offer: DistinctionOffer


class DraftDistinctionEntry(TypedDict):
    """Type for a distinction entry stored in draft_data.

    ``offer_ids`` mixes ``int`` (a real ``DistinctionOffer`` row) and ``str``
    (a tradition-state-carried drawback has no offer row, so its source key is
    the synthetic string ``"state:<TraditionState value>"`` built by
    ``world.character_creation.offers.reconcile_offer_picks`` (#3675).
    """

    distinction_id: int
    distinction_name: str
    distinction_slug: str
    category_slug: str
    rank: int
    cost: int
    notes: str
    # Offer provenance (#3675): one entry per distinction, every contributing offer.
    offer_ids: list[int | str]
    sources: list[str]
    arrivals: list[str]


def held_distinction_sort_key(name: str) -> str:
    """The order a sheet lists a character's held cards in: by name (#5206).

    The one rule for the sheet's distinctions and for a Bonuses band row's card sources,
    on the in-game sheet and on the character-creation waiting sheet alike. Without it the
    order was whatever the database returned (on PostgreSQL the unique index's, so by
    distinction id), which no draft can reproduce.
    """
    return name.casefold()


def build_distinction_entry(
    distinction: Distinction,
    rank: int = 1,
    notes: str = "",
    *,
    offer: DistinctionOffer | None = None,
    source: str = "",
) -> DraftDistinctionEntry:
    """Build the dictionary entry for a distinction on a draft.

    Called by the distinctions viewset for a plain player pick (no ``offer``)
    and by ``world.character_creation.offers`` when a ``DistinctionOffer`` is
    the source (#3675): the cost is ``0`` when the offer arrives ``bundled`` or
    ``carried``, since that pick isn't paid for out of CG points.

    ``offer_ids``/``sources``/``arrivals`` are kept in lockstep by ``offer``
    alone (never by whether ``source`` happens to be a non-empty string): an
    offer whose opener has no label gives ``source`` as
    ``""``, and a length mismatch between the three lists would blow
    up the ``zip(..., strict=True)`` in ``offers._drop_vanished_sources``.
    """
    has_offer = offer is not None
    arrival = offer.arrives_as if has_offer else ""
    free = arrival in ("bundled", "carried")
    return DraftDistinctionEntry(
        distinction_id=distinction.id,
        distinction_name=distinction.name,
        distinction_slug=distinction.slug,
        category_slug=distinction.category.slug,
        rank=rank,
        cost=0 if free else distinction.calculate_total_cost(rank),
        notes=notes,
        offer_ids=[offer.id] if has_offer else [],
        sources=[source] if has_offer else [],
        arrivals=[arrival] if has_offer else [],
    )


class DistinctionTextField(models.TextChoices):
    """The texts of a distinction that keep earlier versions (#5654).

    Each value is the column's own name on ``Distinction``.
    """

    NAME = "name", "Name"
    DESCRIPTION = "description", "Description"


class DistinctionOrigin(models.TextChoices):
    """How a character acquired a distinction.

    ``GAMEPLAY`` was vestigial from #2037 through #2441 — kept for schema
    stability, no production writer assigned it. #2441 Task 8 became its first
    production writer: ``world.magic.services.tradition_membership.
    leave_tradition`` stamps it when re-applying the Unbound drawback, an
    automatic system consequence of the player's own leave-tradition action that
    doesn't fit any of the other four sources (no GM, achievement, consequence
    pool, or endorsement threshold involved). Every in-play grant goes through
    ``world.distinctions.services.grant_distinction`` and stamps one of these
    six values.

    ``SPECIES`` (#2472) is a finalize-time origin alongside ``CHARACTER_CREATION``:
    it marks a distinction forced onto the sheet by the character's species
    (e.g. a minor gift auto-granted to fill an empty gift slot) rather than one
    the player spent points on during the draft.
    """

    CHARACTER_CREATION = "character_creation", "Character Creation"
    GAMEPLAY = "gameplay", "Gameplay"
    GM_AWARD = "gm_award", "GM Award"
    ACHIEVEMENT_AUTO_GRANT = "achievement_auto_grant", "Achievement"
    CONSEQUENCE_POOL = "consequence_pool", "Consequence"
    ENDORSEMENT_THRESHOLD = "endorsement_threshold", "Endorsement Threshold"
    SPECIES = "species", "Species"
    UNLOCK_PURCHASE = "unlock_purchase", "Unlock Purchase"
    # Staff edit mode (#4221): staff building or repairing a sheet, no XP or request.
    STAFF = "staff", "Staff"


class OtherStatus(models.TextChoices):
    """Status of a freeform 'Other' distinction entry."""

    PENDING_REVIEW = "pending_review", "Pending Review"
    APPROVED = "approved", "Approved"
    MAPPED = "mapped", "Mapped to Distinction"


class SheetUpdateRequestType(models.TextChoices):
    """Which kind of sheet-update this request represents.

    Only DISTINCTION_ADD / DISTINCTION_REMOVE are wired in #2628;
    future kinds (BACKGROUND_EDIT, etc.) will extend this enum.
    """

    DISTINCTION_ADD = "distinction_add", "Add Distinction"
    DISTINCTION_REMOVE = "distinction_remove", "Remove Distinction"


class SheetUpdateRequestStatus(models.TextChoices):
    """Lifecycle state of a SheetUpdateRequest."""

    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    DENIED = "denied", "Denied"


# Backwards-compat alias — old imports still work during migration.
DistinctionChangeAction = SheetUpdateRequestType
