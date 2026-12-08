"""Inventory mutation service functions.

Used by both telnet commands and the WebSocket ``inventory_action``
inputfunc. All mutations run inside ``transaction.atomic`` so partial
failures roll back fully.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from flows.object_states.character_state import CharacterState
from flows.object_states.item_state import ItemState
from world.items.constants import OwnershipEventType
from world.items.exceptions import (
    ContainerAccessDenied,
    ContainerClosed,
    ContainerFull,
    InventoryError,
    ItemFixedInPlace,
    ItemPlacedNotEquippable,
    ItemTooLarge,
    NaturalWeaponInTheWay,
    NaturalWeaponNotRemovable,
    NoDropLocation,
    NotAContainer,
    NotEquipped,
    NotInContainer,
    NotInPossession,
    NotReachable,
    OwnedByAnother,
    RecipientConsentDenied,
    RecipientNotAdjacent,
    TheftNotPermitted,
    VaultAccessDenied,
    VaultFull,
)
from world.items.models import EquippedItem, OwnershipEvent
from world.items.services import equip_item, unequip_item
from world.items.services.holding import set_item_holder
from world.scenes.name_search import worn_persona_of_sheet

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.items.models import ItemInstance
    from world.justice.models import CrimeKind
    from world.room_features.models import VaultDetails
    from world.roster.models import RosterTenure
    from world.societies.models import LegendSourceType


def _active_tenure_for_sheet(sheet: CharacterSheet) -> RosterTenure | None:
    """Return ``sheet``'s active ``RosterTenure`` (end_date null), or None for NPCs (#1909).

    Mirrors the dispatch layer's sheet→active-tenure resolution
    (``actions.player_interface``). An NPC-owned sheet has no live tenure.
    """
    from world.roster.models import RosterTenure  # noqa: PLC0415

    return RosterTenure.objects.filter(
        roster_entry__character_sheet=sheet,
        end_date__isnull=True,
    ).first()


def require_hot_goods_consent(
    recipient_sheet: CharacterSheet | None, item_instance: ItemInstance
) -> None:
    """Refuse transferring a hot item to a consent-off recipient (#1985).

    An item is hot when its latest theft was never resolved (the victim never
    got it back). The recipient's ``receiving-stolen-goods`` consent gates the
    transfer; the raised message is category-generic so neither party learns
    the item's provenance from the refusal. NPC recipients (no live tenure)
    are unaffected — consent is a player-protection surface.

    Public (not flow-state-scoped) so ``world.items.trade.services`` can gate
    trade stakes the same way ``give()`` gates a plain hand-off (#2990).
    """
    if recipient_sheet is None:
        return
    recipient_tenure = _active_tenure_for_sheet(recipient_sheet)
    if recipient_tenure is None:
        return
    from world.items.services.provenance import (  # noqa: PLC0415
        has_unresolved_stolen_provenance,
    )

    if not has_unresolved_stolen_provenance(item_instance):
        return
    from world.consent.models import SocialConsentCategory  # noqa: PLC0415
    from world.consent.services import consent_blocks_targeting  # noqa: PLC0415

    category = SocialConsentCategory.objects.filter(key="receiving-stolen-goods").first()
    if category is None:
        raise RecipientConsentDenied

    giver_sheet = item_instance.holder_character_sheet
    giver_tenure = _active_tenure_for_sheet(giver_sheet) if giver_sheet is not None else None
    if consent_blocks_targeting(
        owner_tenure=recipient_tenure,
        category=category,
        actor_tenure=giver_tenure,
    ):
        raise RecipientConsentDenied


def _container_policy_denies(taker_sheet: CharacterSheet, container_instance: ItemInstance) -> bool:
    """True when the container's access policy bars ``taker_sheet`` from its contents.

    Only the IMMEDIATE ``contained_in`` container's policy governs — no ancestor
    chaining up nested containers (per the #1909 spec).
    """
    from world.items.constants import ContainerAccessPolicy  # noqa: PLC0415

    owner_sheet = container_instance.holder_character_sheet
    policy = container_instance.access_policy
    if policy == ContainerAccessPolicy.OPEN or owner_sheet is None:
        return False
    if owner_sheet.pk == taker_sheet.pk:
        return False
    if policy == ContainerAccessPolicy.OWNER_ONLY:
        return True
    # FRIENDS: resolve both sides to active tenures; NPC sides have none → deny.
    owner_tenure = _active_tenure_for_sheet(owner_sheet)
    taker_tenure = _active_tenure_for_sheet(taker_sheet)
    if owner_tenure is None or taker_tenure is None:
        return True
    from world.scenes.friend_services import is_friend  # noqa: PLC0415

    return not is_friend(owner_tenure=owner_tenure, friend_tenure=taker_tenure)


def _vault_denies(taker_sheet: CharacterSheet | None, item_instance: ItemInstance) -> bool:
    """True when the item is a room item in a vault room and the taker lacks access (#2179).

    Only room items (no holder_character_sheet) are vault-gated. Held
    items are governed by the existing ownership layer. The vault is a
    room-level access layer on top of the per-item ownership layer.
    """
    if item_instance.holder_character_sheet is not None:
        return False
    from world.room_features.vault_services import (  # noqa: PLC0415
        has_vault_access,
        vault_for_location,
    )
    from world.scenes.models import Persona  # noqa: PLC0415

    vault = vault_for_location(item_instance.game_object.location)
    if vault is None:
        return False
    if taker_sheet is None:
        return True
    try:
        persona = taker_sheet.active_persona or taker_sheet.primary_persona
    except Persona.DoesNotExist:
        return True
    return not has_vault_access(persona, vault)


def _dead_owner_trusts(owner: CharacterSheet, taker_sheet: CharacterSheet) -> bool:
    """#2289: a dead owner's OOC friends may take from the corpse without steal.

    The trusted-handler rule: the corpse keeps its gear and removal routes
    through ``steal`` — unless the dead player's tenure friended the taker's
    (the friends-list dovetail ratified on the issue). Living owners are never
    exempted here.
    """
    from world.roster.models import RosterTenure  # noqa: PLC0415
    from world.scenes.friend_services import is_friend  # noqa: PLC0415
    from world.vitals.services import is_dead  # noqa: PLC0415

    if not is_dead(owner):
        return False

    def _active_tenure(sheet: CharacterSheet) -> RosterTenure | None:
        return RosterTenure.objects.filter(
            roster_entry__character_sheet=sheet, end_date__isnull=True
        ).first()

    owner_tenure = _active_tenure(owner)
    taker_tenure = _active_tenure(taker_sheet)
    if owner_tenure is None or taker_tenure is None:
        return False
    return is_friend(owner_tenure=owner_tenure, friend_tenure=taker_tenure)


def _placed_as_active_decoration(item_instance: ItemInstance) -> bool:
    """True when ``item_instance`` currently anchors an active ``RoomDecoration`` (#2991).

    A crafted-furniture placement clears ``holder_character_sheet`` on anchor
    (``buildings.services._anchor_crafted_item_in_room``) so the ordinary ownership gate
    below never sees it — plain ``get`` would otherwise treat an anchored, un-held piece as
    free-for-the-taking. A ``RoomDecoration`` row's mere existence IS "active"; removal
    (``remove_decoration``) deletes the row, and the item goes back to being ordinarily
    takeable — the round-2 review's explicit round-trip requirement.

    Held-item fast path (CI query-count fix): anchoring always clears
    ``holder_character_sheet``, so a held item can never be an active decoration — skip the
    ``RoomDecoration`` query entirely (no new read) for the overwhelming common case (a
    normal carried/worn/room-owned item), which is every item this check runs against on
    the ``can_steal``/plain-take hot paths except the rare actually-anchored piece.
    """
    if item_instance.holder_character_sheet_id is not None:
        return False

    from world.buildings.models import RoomDecoration  # noqa: PLC0415

    return RoomDecoration.objects.filter(source_item_instance=item_instance).exists()


def _take_denial(
    taker_sheet: CharacterSheet | None, item_instance: ItemInstance
) -> type[InventoryError] | None:
    """Why plain take refuses this item (#1909), or None when take is allowed.

    Returns the exception class the take gate should raise so the raise sites
    report the true denial reason: ``ContainerAccessDenied`` when the
    container's policy bars the taker, ``OwnedByAnother`` when the item's own
    ownership does, ``ItemFixedInPlace`` when it's anchored as an active
    RoomDecoration (#2991 review round 2) — checked ahead of the owner branches
    since an anchored item has no holder for those branches to catch it on.
    """
    # Vault gate: room items in a vault room require vault access (#2179).
    if _vault_denies(taker_sheet, item_instance):
        return VaultAccessDenied
    # Fixed-in-place gate: an actively-placed crafted decoration is un-held (#2991), so
    # ownership alone can't block plain take on it — this is the dedicated denial. Checked
    # before the sheet-less short-circuit too: a GM/staff take shouldn't casually pop a
    # placed fixture either; the sanctioned un-anchor path is RemoveFixtureAction.
    if _placed_as_active_decoration(item_instance):
        return ItemFixedInPlace
    if taker_sheet is None:
        # Sheet-less actors (GM/staff/companion tooling) keep legacy free-take
        # behavior — theft consequence machinery is sheet-anchored and cannot
        # apply to them.
        return None
    owner = item_instance.holder_character_sheet
    container = item_instance.contained_in
    if container is not None:
        if _container_policy_denies(taker_sheet, container):
            return ContainerAccessDenied
        # Third-party stash: an item owned by neither the taker nor the
        # container's owner is not the container owner's to lend — policy
        # cannot sanction lending it, so only steal may move it. Also covers
        # an owned item sitting in an UNOWNED container. The container
        # owner's own items stay borrowable under a passing policy (case 4).
        container_owner = container.holder_character_sheet
        if (
            owner is not None
            and owner.pk != taker_sheet.pk
            and (container_owner is None or owner.pk != container_owner.pk)
        ):
            return OwnedByAnother
        return None
    if owner is not None and owner.pk != taker_sheet.pk:
        if _dead_owner_trusts(owner, taker_sheet):
            return None
        return OwnedByAnother
    return None


def take_requires_steal(taker_sheet: CharacterSheet | None, item_instance: ItemInstance) -> bool:
    """The one ownership/policy test (#1909): True → only ``steal`` may move it.

    Room item owned by someone else → steal. Container item: steal is required
    when the container's policy bars the taker OR the item belongs to a third
    party (neither the taker nor the container's owner — including an owned
    item in an unowned container). A passing policy still sanctions borrowing
    the container OWNER's items (case 4).
    """
    return _take_denial(taker_sheet, item_instance) is not None


def _fire_item_acquisition_triggers(acquirer: CharacterState, item: ItemState) -> None:
    """Fire passive item-acquisition clue triggers for ``acquirer`` after commit (#1160).

    Scheduled with ``transaction.on_commit`` so the transfer is durable first and a trigger
    hiccup can never roll it back; wrapped in ``run_safely`` so a failure is captured for
    staff (not swallowed) without surfacing as a broken give/pick-up. The clue service's own
    cheap "any triggers for this kind?" query short-circuits ordinary items.
    """
    character_obj = acquirer.obj
    instance = item.instance

    def _run() -> None:
        from world.clues.services import maybe_grant_item_acquisition_clues  # noqa: PLC0415
        from world.player_submissions.services import run_safely  # noqa: PLC0415

        run_safely(
            "item_acquisition_clue_triggers",
            lambda: maybe_grant_item_acquisition_clues(character_obj, instance),
            actor=character_obj,
        )

    transaction.on_commit(_run)


def _refuse_natural_weapon(item: ItemState) -> None:
    """A natural weapon (#4898) never leaves its holder: refuse with the plain reason.

    Runs first in every removal check so the player reads why, not a reach or
    possession message.
    """
    if item.is_natural_weapon():
        raise NaturalWeaponNotRemovable


def validate_pick_up(character: CharacterState, item: ItemState) -> None:
    """Check existing reach and layered take rules without mutation."""
    _refuse_natural_weapon(item)
    if not item.can_take(taker=character):
        raise NotReachable
    denial = _take_denial(character.obj.character_sheet, item.instance)
    if denial is not None:
        raise denial()


def validate_drop(character: CharacterState, item: ItemState) -> VaultDetails | None:
    """Check possession, room and capacity, returning the actual deposit vault."""
    _refuse_natural_weapon(item)
    if not item.can_drop(dropper=character):
        raise NotInPossession
    if character.obj.location is None:
        raise NoDropLocation
    from world.room_features.vault_services import (  # noqa: PLC0415
        vault_capacity_remaining,
        vault_for_location,
    )

    vault = vault_for_location(character.obj.location)
    if vault is not None and vault_capacity_remaining(vault) <= 0:
        raise VaultFull
    return vault


@transaction.atomic
def pick_up(character: CharacterState, item: ItemState) -> None:
    """Move ``item`` from its current location into ``character``'s possession.

    If the item is currently unowned (``holder_character_sheet`` is null),
    ``character``'s body (CharacterSheet) becomes the holder. Pre-existing
    ownership is preserved. If the item is in an open container in the
    room, ``contained_in`` is cleared so the item ends up plainly in the
    character's inventory.

    The #1909 ownership/policy gate runs before any mutation: an item owned
    by someone else (a room item, or a third-party stash in a container)
    raises ``OwnedByAnother``; a container item barred by the container's
    access policy raises ``ContainerAccessDenied``. Steal is the deliberate
    bypass.
    """
    validate_pick_up(character, item)
    taker_sheet = character.obj.character_sheet
    if item.instance.contained_in is not None:
        item.instance.contained_in = None
        item.instance.save(update_fields=["contained_in"])
    previous_location = item.instance.game_object.location
    if not item.instance.game_object.move_to(character.obj, quiet=True):
        raise NotReachable
    # Sheet-less actors can't own things — skip the assignment (holder stays None).
    if item.instance.holder_character_sheet_id is None and taker_sheet is not None:
        set_item_holder(item.instance, taker_sheet)
    character.obj.carried_items.invalidate()
    # If the item came from another character (rare), invalidate that too.
    # Rooms/containers don't have ``carried_items`` — only characters do.
    if (
        previous_location is not None
        and previous_location.pk != character.obj.pk
        and hasattr(previous_location, "carried_items")
    ):
        previous_location.carried_items.invalidate()
    _fire_item_acquisition_triggers(character, item)


@transaction.atomic
def drop(character: CharacterState, item: ItemState) -> None:
    """Move ``item`` from ``character``'s possession into their current room.

    If the item is currently equipped, all ``EquippedItem`` rows are
    removed first via ``world.items.services.unequip_item`` so the
    character's cached equipment handler is invalidated correctly. If the
    item is in a container in the character's inventory, ``contained_in``
    is cleared as part of the drop.
    """
    vault = validate_drop(character, item)
    if item.instance.contained_in is not None:
        item.instance.contained_in = None
        item.instance.save(update_fields=["contained_in"])
    # Snapshot rows before iteration — unequip_item deletes them as we go.
    for equipped in list(item.instance.equipped_slots.all()):
        unequip_item(equipped_item=equipped)
    if not item.instance.game_object.move_to(character.obj.location, quiet=True):
        raise NotReachable
    # Vault deposit: clear ownership so the item becomes a true unheld
    # room item, vault-protected by the access list (#2179).
    if vault is not None:
        item.instance.holder_character_sheet = None
        item.instance.save(update_fields=["holder_character_sheet"])
    character.obj.carried_items.invalidate()


def validate_give(giver: CharacterState, recipient: CharacterState, item: ItemState) -> None:
    """Check existing recipient-specific transfer permission without mutation."""
    _refuse_natural_weapon(item)
    if not item.can_give(giver=giver, recipient=recipient):
        raise NotInPossession
    if recipient.obj.location != giver.obj.location:
        raise RecipientNotAdjacent
    require_hot_goods_consent(recipient.obj.character_sheet, item.instance)


@transaction.atomic
def give(
    giver: CharacterState,
    recipient: CharacterState,
    item: ItemState,
) -> None:
    """Transfer ``item`` from ``giver`` to ``recipient``.

    Writes an ``OwnershipEvent(GIVEN)`` row, transfers the holder
    (CharacterSheet — the body), and moves the underlying ``ObjectDB``
    to the recipient. Auto-unequips if the item is currently equipped.
    The OwnershipEvent also snapshots each side's presented persona for
    IC-narrative purposes; the audit truth is the CharacterSheet pair.
    """
    validate_give(giver, recipient, item)

    previous_holder_sheet = item.instance.holder_character_sheet
    # Snapshot rows before iteration — unequip_item deletes them as we go.
    for equipped in list(item.instance.equipped_slots.all()):
        unequip_item(equipped_item=equipped)

    if not item.instance.game_object.move_to(recipient.obj, quiet=True):
        raise NotReachable
    recipient_sheet = recipient.obj.sheet_data
    # Snapshot the IC face each side is wearing at the transfer moment (#5403).
    giver_persona = (
        worn_persona_of_sheet(previous_holder_sheet) if previous_holder_sheet is not None else None
    )
    event = OwnershipEvent.objects.create(
        item_instance=item.instance,
        event_type=OwnershipEventType.GIVEN,
        from_character_sheet=previous_holder_sheet,
        to_character_sheet=recipient_sheet,
        from_persona_display=giver_persona,
        to_persona_display=worn_persona_of_sheet(recipient_sheet),
    )
    set_item_holder(item.instance, recipient_sheet, event=event)
    giver.obj.carried_items.invalidate()
    recipient.obj.carried_items.invalidate()
    _fire_item_acquisition_triggers(recipient, item)


def validate_equip(character: CharacterState, item: ItemState) -> None:
    """Check existing equipment permission and placement without mutation."""
    if not item.can_equip(wearer=character):
        raise NotInPossession
    _refuse_displacing_natural_weapon(character, item)
    # A slotless legacy equip remains its existing no-op, including placement.
    if item.instance.template.cached_slots:
        from world.items.polish_services import can_equip_item  # noqa: PLC0415

        if not can_equip_item(item.instance):
            raise ItemPlacedNotEquippable


def _refuse_displacing_natural_weapon(character: CharacterState, item: ItemState) -> None:
    """Equipping never pushes a natural weapon out of its slot (#4898).

    ``equip`` swaps out whatever fills each of the item's slots; a natural weapon there
    refuses the whole equip instead. Slot conflict is exact (region and layer), so claws
    at the hands' skin layer sit beside gloves or a sword at the base layer.
    """
    slots = {(s.body_region, s.equipment_layer) for s in item.instance.template.cached_slots}
    if not slots:
        return
    rows = EquippedItem.objects.filter(character=character.obj.sheet_data).exclude(
        item_instance=item.instance
    )
    for row in rows.select_related("item_instance"):
        if (row.body_region, row.equipment_layer) not in slots:
            continue
        if ItemState(row.item_instance, context=character.context).is_natural_weapon():
            raise NaturalWeaponInTheWay


def validate_unequip(character: CharacterState, item: ItemState) -> None:
    """Check actual equipment membership using the CharacterSheet relation."""
    if not item.can_unequip(wearer=character):
        raise NaturalWeaponNotRemovable
    if not item.instance.equipped_slots.filter(character=character.obj.sheet_data).exists():
        raise NotEquipped


@transaction.atomic
def equip(character: CharacterState, item: ItemState) -> None:
    """Equip ``item`` on ``character`` in every slot its template declares.

    For each declared slot, if the same (body_region, equipment_layer) is
    already occupied on this character by a different item, that item is
    unequipped first (auto-swap). Different layers at the same body region
    are left alone. Multi-region items create one row per region atomically.
    """
    validate_equip(character, item)

    sheet = character.obj.sheet_data
    for slot in item.instance.template.cached_slots:
        existing = EquippedItem.objects.filter(
            character=sheet,
            body_region=slot.body_region,
            equipment_layer=slot.equipment_layer,
        ).first()
        if existing is not None:
            if existing.item_instance == item.instance:
                # Already equipped here — re-equip is a silent no-op.
                continue
            unequip_item(equipped_item=existing)
        equip_item(
            character_sheet=sheet,
            item_instance=item.instance,
            body_region=slot.body_region,
            equipment_layer=slot.equipment_layer,
        )


@transaction.atomic
def unequip(character: CharacterState, item: ItemState) -> None:
    """Remove all ``EquippedItem`` rows for ``item`` on ``character``.

    Raises ``NotEquipped`` if the item has no equipped rows. The item
    stays in the character's inventory — its underlying ``ObjectDB``
    location is unchanged.
    """
    validate_unequip(character, item)
    # Snapshot rows before iteration — unequip_item deletes them as we go.
    equipped_rows = list(item.instance.equipped_slots.filter(character=character.obj.sheet_data))
    if not equipped_rows:
        raise NotEquipped
    for row in equipped_rows:
        unequip_item(equipped_item=row)


def validate_put_in_item(character: CharacterState, item: ItemState) -> None:
    """Check the physical source and direct possession without a destination."""
    _refuse_natural_weapon(item)
    if item.instance.game_object is None:
        raise NotInPossession
    if item.instance.game_object.location != character.obj:
        raise NotInPossession


def validate_put_in(character: CharacterState, item: ItemState, container: ItemState) -> None:
    """Check existing insertion gates in their original service order."""
    _refuse_natural_weapon(item)
    if item.instance.game_object is None:
        raise NotInPossession
    if container.instance.game_object is None:
        raise NotAContainer
    if not container.is_reachable_by(character.obj):
        raise NotReachable
    container_template = container.instance.template
    if not container_template.is_container:
        raise NotAContainer
    if container_template.supports_open_close and not container.instance.is_open:
        raise ContainerClosed
    if (
        container_template.container_capacity
        and container.instance.contents.count() >= container_template.container_capacity
    ):
        raise ContainerFull
    if (
        container_template.container_max_item_size
        and item.instance.template.size > container_template.container_max_item_size
    ):
        raise ItemTooLarge
    validate_put_in_item(character, item)


@transaction.atomic
def put_in(
    character: CharacterState,
    item: ItemState,
    container: ItemState,
) -> None:
    """Move ``item`` into ``container`` (an item that is itself a container).

    Validates the container is reachable by ``character``, the container's
    template/state, and the item's possession by ``character``. Sets
    ``item.contained_in = container`` and moves the underlying ``ObjectDB``
    into the container's ``ObjectDB`` so Evennia's ``look``/contents traversal
    sees the item as being inside the container.

    Row-only instances (``game_object`` null — the narrative-grant pattern)
    fail cleanly up front rather than dereferencing a null object below
    (#1909): a row-only item is not in anyone's physical possession, and a
    row-only container has no physical inside to put things into.
    """
    validate_put_in(character, item, container)

    item.instance.contained_in = container.instance
    item.instance.save(update_fields=["contained_in"])
    if not item.instance.game_object.move_to(container.instance.game_object, quiet=True):
        raise NotReachable
    # Item moved off the character (now nested in the container's game_object),
    # so the carried-items cache for the character is stale.
    character.obj.carried_items.invalidate()
    # #2869: a consumable set out in a flagged catering vessel tags for that
    # event (permanently) and counts toward the host's Hospitality prestige.
    # Silently a no-op for ordinary storage.
    from world.events.services import tag_catered_provision  # noqa: PLC0415

    tag_catered_provision(item.instance, container.instance, character.obj)


def validate_take_out(character: CharacterState, item: ItemState) -> None:
    """Check existing reach, containment and take denial without mutation."""
    if not item.can_take(taker=character):
        raise NotReachable
    if item.instance.contained_in is None:
        raise NotInContainer
    denial = _take_denial(character.obj.character_sheet, item.instance)
    if denial is not None:
        raise denial()


@transaction.atomic
def take_out(character: CharacterState, item: ItemState) -> None:
    """Move ``item`` out of its container into ``character``'s possession.

    Validates the item is reachable (which walks the container chain and
    rejects closed containers) and that it actually has a ``contained_in``
    set. Clears ``contained_in`` and moves the underlying ``ObjectDB`` to
    the character.

    The #1909 gate runs before any mutation: if the container's access
    policy bars this taker, raises ``ContainerAccessDenied``; if the item
    belongs to a third party (neither the taker nor the container's owner),
    raises ``OwnedByAnother``. Steal is the deliberate bypass.
    """
    validate_take_out(character, item)
    item.instance.contained_in = None
    item.instance.save(update_fields=["contained_in"])
    if not item.instance.game_object.move_to(character.obj, quiet=True):
        raise NotReachable
    # Item now located on character — invalidate so the next read sees it.
    character.obj.carried_items.invalidate()


def _theft_crime_kind() -> CrimeKind:
    """Lazy CrimeKind row (repo bans seed migrations; _instrument_template precedent)."""
    from world.justice.models import CrimeKind  # noqa: PLC0415

    kind, _ = CrimeKind.objects.get_or_create(
        slug="theft",
        defaults={"name": "Theft", "description": "Taking what belongs to another."},
    )
    return kind


def _theft_source_type() -> LegendSourceType:
    """Lazy ``LegendSourceType`` row for personal antagonistic acts (#1909).

    ``LegendSourceType`` has no fixed enum of members — rows are normally
    admin/fixture-seeded data (fixtures aren't in version control, ADR-0013
    bans seed migrations), so no committed "existing member" can be grepped.
    Mirrors the ``_theft_crime_kind`` / ``theft_category`` lazy-row idiom
    already established for this exact situation: get-or-create a general
    "Crime" bucket (deliberately not a bespoke "Theft" source type, so future
    non-theft misdeeds land in the same category instead of fragmenting it).
    """
    from world.societies.models import LegendSourceType  # noqa: PLC0415

    source_type, _ = LegendSourceType.objects.get_or_create(
        name="Crime",
        defaults={"description": "Personal antagonistic acts against another persona."},
    )
    return source_type


def _record_theft_deed(character: CharacterState, item: ItemState) -> None:
    """Birth the crime-tagged, concealed deed for a completed theft (#1909).

    Called synchronously inside ``steal``'s atomic transaction — matches
    ``create_solo_deed``'s own callers (e.g. ``societies/scandal.py``'s
    ``route_deed_reach``/``_tag_approach_crime``), none of which defer via
    ``transaction.on_commit``; ``create_solo_deed`` is itself fully
    synchronous (its own ``@transaction.atomic``), so there is nothing to
    protect by deferring here. No active scene at the room -> ``scene=None``
    and the theft spreads cold (spec behavior, #1909 Step 1c).
    """
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.societies.services import create_solo_deed  # noqa: PLC0415

    taker_sheet = character.obj.sheet_data
    persona = active_persona_for_sheet(taker_sheet)
    scene = get_active_scene(character.obj.location)
    create_solo_deed(
        persona,
        f"Theft of {item.instance.display_name}",
        _theft_source_type(),
        # 0 per #3463 — see _record_door_deed. The deed carries the theft's
        # crime tag, evidence and witnesses; the Legend for a heist is settled
        # at the heist's end, from what was actually at stake.
        0,
        scene=scene,
        crime_kinds=[_theft_crime_kind()],
        concealed=True,
    )


def _theft_consent_blocks(owner_tenure: RosterTenure, taker_tenure: RosterTenure | None) -> bool:
    """Read existing theft consent; an absent lazy category defaults to denial."""
    from world.consent.models import SocialConsentCategory  # noqa: PLC0415
    from world.consent.services import consent_blocks_targeting  # noqa: PLC0415

    category = SocialConsentCategory.objects.filter(key="theft").first()
    if category is None:
        # The lazy category has ALLOWLIST default and no parent. No grants can
        # reference a category that does not exist, so its decision is denial.
        return True
    return consent_blocks_targeting(
        owner_tenure=owner_tenure, category=category, actor_tenure=taker_tenure
    )


def steal_permitted(taker_sheet: CharacterSheet | None, item_instance: ItemInstance) -> bool:
    """Target-side-only availability (#1909): NPC-owned always; players by consent.

    An actively-placed decoration (#2991) is never stealable: routing it through
    ``_take_denial`` makes plain take denied (it has no holder for the ordinary ownership
    branches to catch), and a holder-less item would otherwise hit steal's "non-vault
    unowned items" fallback, which allows it with NO consent gate at all — a worse bypass
    than plain take would have been. The fixture's only sanctioned un-anchor path is
    ``RemoveFixtureAction``.

    Calls ``_take_denial`` directly (not via the ``take_requires_steal`` boolean wrapper)
    so the fixed-in-place classification is read off the SAME query's result instead of a
    second, redundant ``RoomDecoration`` lookup (CI query-count regression, #2991) — the
    ``VisibleItemDetailQueryCountTests`` pin caught the duplicate read.
    """
    denial = _take_denial(taker_sheet, item_instance)
    if denial is None:
        return False  # nothing for steal to bypass — plain take was already allowed
    if denial is ItemFixedInPlace:
        return False  # #2991: no bypass — RemoveFixtureAction is the only sanctioned path
    # take_requires_steal (== denial is not None) returns False for a None sheet, so
    # taker_sheet is guaranteed non-None past this point — narrowed explicitly
    # for the type checker, which can't see across the function call.
    if taker_sheet is None:  # pragma: no cover - unreachable, narrows for ty
        return False
    owner_sheet = item_instance.holder_character_sheet
    guarded_sheet = owner_sheet
    if guarded_sheet is None and item_instance.contained_in is not None:
        guarded_sheet = item_instance.contained_in.holder_character_sheet
    if guarded_sheet is None:
        # Check if this unowned item is in a vault room — if so, the
        # vault founder's consent settings gate the theft (#2179).
        from world.room_features.vault_services import vault_for_location  # noqa: PLC0415

        vault = vault_for_location(item_instance.game_object.location)
        if vault is not None:
            founder_sheet = vault.founder_persona.character_sheet
            founder_tenure = _active_tenure_for_sheet(founder_sheet)
            if founder_tenure is None:
                return True  # Founder has no active tenure — NPC-like, allow
            taker_tenure = _active_tenure_for_sheet(taker_sheet)
            return not _theft_consent_blocks(founder_tenure, taker_tenure)
        return True  # Non-vault unowned items: unchanged behavior
    owner_tenure = _active_tenure_for_sheet(guarded_sheet)
    if owner_tenure is None:
        return True  # NPC/org holdings: always antagonism-allowed (spec decision 5)
    taker_tenure = _active_tenure_for_sheet(taker_sheet)
    return not _theft_consent_blocks(owner_tenure, taker_tenure)


def _unconscious_holder_reachable(character: CharacterState, item: ItemState) -> bool:
    """Steal-path-only reach widening (#2852): rob a downed body.

    An item on another character's person is normally unreachable (its
    location is the holder, not the room). While the holder is co-located and
    cannot act (unconscious or dead), the STEAL path — never plain get —
    treats their belongings as reachable; the theft consent category still
    gates PC victims exactly as for any other steal.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.vitals.services import can_act  # noqa: PLC0415

    holder = item.instance.game_object.location
    if holder is None or holder == character.obj:
        return False
    if holder.location is None or holder.location != character.obj.location:
        return False
    try:
        holder_sheet = holder.character_sheet
    except (AttributeError, ObjectDoesNotExist):
        return False
    if holder_sheet is None:
        return False
    if not can_act(holder_sheet):
        from world.items.models import EquippedItem  # noqa: PLC0415

        # Worn gear stays on the body (stripping it is an unequip problem, not
        # a reach problem) — only carried belongings are robbable in v1.
        return not EquippedItem.objects.filter(item_instance=item.instance).exists()
    return False


def validate_steal(character: CharacterState, item: ItemState) -> None:
    """Check the existing Steal reach exception and target consent without mutation."""
    _refuse_natural_weapon(item)
    if not item.can_take(taker=character) and not _unconscious_holder_reachable(character, item):
        raise NotReachable
    if not steal_permitted(character.obj.character_sheet, item.instance):
        raise TheftNotPermitted


@transaction.atomic
def steal(character: CharacterState, item: ItemState) -> None:
    """Take an item that plain take refuses (#1909) — with consequences.

    Ownership transfers (STOLEN provenance, never destroyed, #1025) and the
    act births a crime-tagged deed for the thief's presented persona;
    ``concealed=True`` rolls Stealth to shed witnesses (#1824), so an
    unwitnessed theft spreads cold until discovered.
    """
    validate_steal(character, item)
    taker_sheet = character.obj.character_sheet
    previous_holder_sheet = item.instance.holder_character_sheet
    if item.instance.contained_in is not None:
        item.instance.contained_in = None
        item.instance.save(update_fields=["contained_in"])
    if not item.instance.game_object.move_to(character.obj, quiet=True):
        raise NotReachable
    event = OwnershipEvent.objects.create(
        item_instance=item.instance,
        event_type=OwnershipEventType.STOLEN,
        from_character_sheet=previous_holder_sheet,
        to_character_sheet=taker_sheet,
        # The faces worn (#5403): a trace of the theft names the face that took it.
        from_persona_display=(
            worn_persona_of_sheet(previous_holder_sheet) if previous_holder_sheet else None
        ),
        to_persona_display=worn_persona_of_sheet(taker_sheet) if taker_sheet else None,
    )
    set_item_holder(item.instance, taker_sheet, event=event)
    character.obj.carried_items.invalidate()
    _record_theft_deed(character, item)
    _fire_item_acquisition_triggers(character, item)


@transaction.atomic
def set_container_policy(character: CharacterState, container: ItemState, policy: str) -> None:
    """Owner-only: set who may take from this container (#1909)."""
    from world.items.constants import ContainerAccessPolicy  # noqa: PLC0415

    if not container.instance.template.is_container:
        raise NotAContainer
    owner = container.instance.holder_character_sheet
    # getattr, not direct access: a sheet-less actor owns nothing, so it can
    # never be the container's owner — refuse rather than raise DoesNotExist.
    actor_sheet = character.obj.character_sheet
    if owner is None or actor_sheet is None or owner.pk != actor_sheet.pk:
        raise NotInPossession
    container.instance.access_policy = ContainerAccessPolicy(policy)
    container.instance.save(update_fields=["access_policy"])


hooks = {
    "pick_up": pick_up,
    "drop": drop,
    "give": give,
    "equip": equip,
    "unequip": unequip,
    "put_in": put_in,
    "take_out": take_out,
    "steal": steal,
    "set_container_policy": set_container_policy,
}
