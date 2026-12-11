"""Org-vault custody services (#2540 Layer 4): the sole mutators of VaultHolding.

Deposit/withdraw follow the ``transfer`` discipline — atomic, row-locked on the item,
audited (``OrgVaultEvent``). Custody is logical: a vaulted item's holder goes null and
its ``game_object`` is dematerialized (row-only, the established pattern; withdraw
materializes a new one in the recipient's inventory), so custody
never depends on a destructible physical object. WHERE these may be performed (a bank
room / bank-access room feature) is the action layer's prerequisite gate, not this
layer's concern.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from world.items.constants import OrgVaultEventKind, VaultTransitResolution
from world.items.exceptions import NaturalWeaponNotRemovable
from world.items.models import ItemInstance
from world.items.org_vault_models import (
    OrganizationVault,
    OrgVaultEvent,
    VaultHolding,
    VaultTransit,
)
from world.items.services.holding import set_item_holder
from world.items.services.materialize import materialize_item_game_object
from world.items.services.natural_weapons import is_natural_weapon
from world.items.services.usage import dematerialize_item_instance, release_item_for_custody

if TYPE_CHECKING:
    from collections.abc import Collection

    from world.roster.models import RosterTenure
    from world.scenes.models import Persona
    from world.societies.models import Organization


def _take_into_custody(item: ItemInstance) -> None:
    """Move a held item into the org's custody: off the body and out of any container,
    its game object dropped (the row is the custody), its holder cleared."""
    holder = item.holder_character_sheet
    release_item_for_custody(item)
    dematerialize_item_instance(item)
    if holder is not None:
        # From inside a bag the game object's location is the bag, so dematerializing
        # invalidates nobody's inventory; hers still lists the item (#4445).
        holder.character.carried_items.invalidate()
    item.holder_character_sheet = None
    item.save(update_fields=["holder_character_sheet", "contained_in"])


def get_or_create_org_vault(organization: Organization) -> OrganizationVault:
    vault, _ = OrganizationVault.objects.get_or_create(organization=organization)
    return vault


def _active_membership_tier(vault: OrganizationVault, persona: Persona) -> int | None:
    """The persona's active rank tier in the vault's org, or None when not a member."""
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    membership = (
        OrganizationMembership.objects.filter(
            persona=persona,
            organization_id=vault.organization_id,
            left_at__isnull=True,
            exiled_at__isnull=True,
        )
        .select_related("rank")
        .first()
    )
    return membership.rank.tier if membership is not None else None


def can_access_vault(vault: OrganizationVault, persona: Persona) -> bool:
    """Withdraw authority: an active membership at tier <= ``withdraw_rank_max``.

    The ``can_spend_treasury`` twin — the predicate VAULT_ITEM boons, the collection
    return leg, and the embezzlement branch all gate on.

    ``world.scenes.boon_services._target_accessible_vault_ids`` inlines this SAME rule
    as one batched joined query (a list-endpoint seam that can't call this per-pair
    predicate once per candidate vault without reintroducing an N+1) — a parity test
    (``PointerKnownItemsForTargetTests`` /
    ``test_target_accessible_vault_ids_parity_with_can_access_vault`` in
    ``world/scenes/tests/test_item_pointers.py``) cycles membership/rank fixtures
    through both and asserts agreement. Keep the two rules in lockstep if this changes.
    """
    tier = _active_membership_tier(vault, persona)
    return tier is not None and tier <= vault.withdraw_rank_max


@transaction.atomic
def deposit_item_to_vault(
    *, organization: Organization, persona: Persona, item_instance: ItemInstance, reason: str = ""
) -> VaultHolding:
    """An active member deposits an item they hold into the org's custody.

    Raises ``ValidationError`` when the persona is not an active member, does not hold
    the item, or the item is already vaulted. The item's holder goes null and any
    materialized ``game_object`` is deleted (custody is the row, not the prop).
    """
    vault = get_or_create_org_vault(organization)
    if _active_membership_tier(vault, persona) is None:
        msg = "Only a member may deposit into this vault."
        raise ValidationError(msg)
    item = ItemInstance.objects.select_for_update().get(pk=item_instance.pk)
    if item.holder_character_sheet_id != persona.character_sheet_id:
        msg = "You can only deposit an item you hold."
        raise ValidationError(msg)
    if VaultHolding.objects.filter(item_instance=item).exists():
        msg = "That item is already in a vault."
        raise ValidationError(msg)
    if is_natural_weapon(item):
        # A natural weapon never leaves its holder (#4898).
        raise ValidationError(NaturalWeaponNotRemovable.user_message)

    _take_into_custody(item)
    holding = VaultHolding.objects.create(vault=vault, item_instance=item, deposited_by=persona)
    OrgVaultEvent.objects.create(
        vault=vault,
        item_instance=item,
        kind=OrgVaultEventKind.DEPOSIT,
        actor_persona=persona,
        reason=reason,
    )
    return holding


def _persona_tenure(persona: Persona | None) -> RosterTenure | None:
    """persona → character_sheet → roster_entry → current_tenure, or None on any gap."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    if persona is None:
        return None
    try:
        entry = persona.character_sheet.roster_entry
    except (AttributeError, ObjectDoesNotExist):
        return None
    return entry.current_tenure if entry is not None else None


def can_embezzle_from(organization: Organization, carrier_persona: Persona) -> bool:
    """The authority-side half of the embezzlement double-gate (#2540 rulings 2026-07-20).

    "Who has to deal with this" (Apostate): the **highest-ranked active piloted
    member** is the consent authority — walk the ladder from the top, skip everything
    non-piloted, and the first piloted tier's ``embezzlement`` consent decides. A
    piloted story-NPC head therefore answers for the house even when an opted-out PC
    Voice serves below (the Voice is never consulted, never has to engage); an
    unpiloted NPC head defers to the next piloted member down, whose opt-out blocks.

    Boundaries: the carrier must themselves be piloted (NPC collectors never skim —
    ruled); the carrier is excluded from the authority set (the register protects you
    from OTHERS), so when the carrier IS the topmost piloted member there is no
    unwilling player in the loop and the skim is allowed — self-dealing under
    non-piloted oversight is exactly the story. Ties at the deciding tier resolve
    strict-all (any objecting co-equal blocks). The carrier-side half of the gate is
    the explicit opt-in via ``keep_item_ids``.
    """
    from world.consent.models import SocialConsentCategory  # noqa: PLC0415
    from world.consent.services import consent_blocks_targeting  # noqa: PLC0415
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    def _piloted(persona: Persona) -> bool:
        # A player holds the character through its current tenure, logged in or not (#5288).
        return _persona_tenure(persona) is not None

    if not _piloted(carrier_persona):
        return False  # NPC collectors never skim
    category = SocialConsentCategory.objects.filter(key="embezzlement").first()
    if category is None:
        return False  # unseeded resolves strict, mirroring theft's fallback
    memberships = OrganizationMembership.objects.filter(
        organization=organization,
        left_at__isnull=True,
        exiled_at__isnull=True,
    ).select_related("rank", "persona__character_sheet__roster_entry")
    authorities = [
        membership
        for membership in memberships
        if _piloted(membership.persona) and membership.persona_id != carrier_persona.pk
    ]
    if not authorities:
        return True  # the carrier is the topmost piloted stakeholder — nobody unwilling
    deciding_tier = min(membership.rank.tier for membership in authorities)
    carrier_tenure = _persona_tenure(carrier_persona)
    for membership in authorities:
        if membership.rank.tier != deciding_tier:
            continue  # below the deciding tier — never consulted, never has to engage
        authority_tenure = _persona_tenure(membership.persona)
        if authority_tenure is None or consent_blocks_targeting(
            owner_tenure=authority_tenure, category=category, actor_tenure=carrier_tenure
        ):
            return False
    return True


def _resolve_one_transit(
    *,
    vault: OrganizationVault,
    item: ItemInstance,
    carrier_persona: Persona,
    keep: bool,
) -> VaultTransitResolution:
    """Settle one carried item and return the resolution to stamp on its transit.

    A kept item is embezzled: it stays in the carrier's hands and books NO vault
    event (the double-gate that authorizes this ran in the caller). Otherwise the
    item deposits, with two wrinkles the #2540 review found:

    - Already vaulted HERE (a plain ``VaultDepositAction`` beat this call to it):
      resolve DEPOSITED without a second holding or a duplicate event.
    - The carrier no longer holds it (sold it, or it sits in a DIFFERENT org's
      vault): fail the whole act loudly rather than yanking it out of the buyer's
      hands. The caller's ``@transaction.atomic`` rolls back anything resolved so
      far. This check runs strictly after the already-vaulted-here one, since a
      vaulted item's holder is null and would otherwise wrongly trip it.
    """
    if keep:
        return VaultTransitResolution.KEPT
    if VaultHolding.objects.filter(vault=vault, item_instance=item).exists():
        return VaultTransitResolution.DEPOSITED
    if item.holder_character_sheet_id != carrier_persona.character_sheet_id:
        msg = "PLACEHOLDER: you no longer carry all of the take."
        raise ValidationError(msg)
    _take_into_custody(item)
    VaultHolding.objects.create(vault=vault, item_instance=item, deposited_by=carrier_persona)
    OrgVaultEvent.objects.create(
        vault=vault,
        item_instance=item,
        kind=OrgVaultEventKind.DEPOSIT,
        actor_persona=carrier_persona,
        reason="collection deposit",
    )
    return VaultTransitResolution.DEPOSITED


@transaction.atomic
def resolve_vault_transit(
    *,
    organization: Organization,
    carrier_persona: Persona,
    keep_item_ids: Collection[int] = (),
) -> list[VaultTransit]:
    """Complete the collection mission's return leg for one carrier (#2540 ruling).

    Every open transit row the carrier holds for this org's vault resolves: items in
    ``keep_item_ids`` resolve KEPT (embezzled — requires the consent double-gate; the
    stone stays in the carrier's hands and NO vault event is booked), the rest resolve
    DEPOSITED (custody converts to a ``VaultHolding`` + audited DEPOSIT event) — unless
    the item is already vaulted in THIS org's vault (a plain ``VaultDepositAction`` beat
    us to it), in which case the transit resolves DEPOSITED without a second holding or
    event (#2540 review finding 3 — closes the wedge where an honestly-deposited item's
    open transit would otherwise hit the ``VaultHolding`` OneToOne and IntegrityError the
    whole act). Raises ``ValidationError`` when a keep is requested but the double-gate
    fails, or when ``keep_item_ids`` names anything outside the carrier's own open
    transits for this org (#2540 review: a bogus id must never silently no-op into a
    full honest deposit, nor spuriously block one) — either way, nothing resolves.

    Every remaining non-kept, not-already-vaulted transit additionally requires the
    carrier still HOLD the item right now (#2540 review finding 2 — sell-the-stone-
    then-deliver must not both pocket the sale price AND yank the item into the vault
    out of the buyer's hands): a mismatch fails the WHOLE act with a neutral
    ``ValidationError`` — no repossession is attempted here, nothing resolves. That
    check runs strictly AFTER the already-vaulted-here check above, since a vaulted
    item's holder is null and would otherwise wrongly trip the holder mismatch.
    """
    vault = get_or_create_org_vault(organization)
    keep_ids = set(keep_item_ids)
    transits = list(
        VaultTransit.objects.filter(
            vault=vault,
            carrier_character_sheet=carrier_persona.character_sheet,
            resolved_at__isnull=True,
        ).select_related("item_instance")
    )
    open_item_ids = {transit.item_instance_id for transit in transits}
    if keep_ids - open_item_ids:
        msg = "PLACEHOLDER: you cannot keep what you are not carrying for this house."
        raise ValidationError(msg)
    if keep_ids and not can_embezzle_from(organization, carrier_persona):
        msg = "Skimming this house's collection is not on the table."
        raise ValidationError(msg)
    now = timezone.now()
    for transit in transits:
        item = ItemInstance.objects.select_for_update().get(pk=transit.item_instance_id)
        # Race hardening (#2540 review): re-check under lock in case a concurrent
        # resolve_vault_transit call already resolved this transit between the
        # initial (unlocked) SELECT above and this row's lock.
        locked_transit = VaultTransit.objects.select_for_update().get(pk=transit.pk)
        if locked_transit.resolved_at is not None:
            continue
        transit.resolution = _resolve_one_transit(
            vault=vault, item=item, carrier_persona=carrier_persona, keep=item.pk in keep_ids
        )
        transit.resolved_at = now
        transit.save(update_fields=["resolution", "resolved_at"])
    return transits


@transaction.atomic
def withdraw_item_from_vault(
    *,
    organization: Organization,
    persona: Persona,
    item_instance: ItemInstance,
    to_persona: Persona | None = None,
    reason: str = "",
) -> ItemInstance:
    """A withdraw-authorized member takes an item out of the org's custody.

    ``to_persona`` lets an authorized member direct the item to someone else's hands —
    the VAULT_ITEM boon shape: the target exercises their authority on the asker's
    behalf. Raises ``ValidationError`` when the persona lacks withdraw authority or
    the item is not in this org's vault. The item lands in the recipient's inventory with a
    freshly materialized game object (the vault kept only the row).
    """
    vault = get_or_create_org_vault(organization)
    if not can_access_vault(vault, persona):
        msg = "You do not have the standing to withdraw from this vault."
        raise ValidationError(msg)
    item = ItemInstance.objects.select_for_update().get(pk=item_instance.pk)
    holding = VaultHolding.objects.filter(vault=vault, item_instance=item).first()
    if holding is None:
        msg = "That item is not in this vault."
        raise ValidationError(msg)

    recipient = to_persona or persona
    holding.delete()
    set_item_holder(item, recipient.character_sheet)
    if item.game_object is None:
        # The vault kept the row only; the recipient's inventory is object-based.
        materialize_item_game_object(item, recipient.character_sheet)
    OrgVaultEvent.objects.create(
        vault=vault,
        item_instance=item,
        kind=OrgVaultEventKind.WITHDRAW,
        actor_persona=persona,
        reason=reason,
    )
    return item
