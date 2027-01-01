"""Service: using items and consuming charges (issue #509)."""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING

from django.db import router, transaction
from django.utils import timezone
from evennia.objects.models import ObjectDB

if TYPE_CHECKING:
    from world.forms.models import CharacterFormState, FormTrait, FormTraitOption
    from world.items.models import ItemTemplate
    from world.roster.models import RosterTenure

from core.deletion import clear_set_null_referrers
from world.checks.announce import roll_and_announce, unread_roll_line
from world.checks.consequence_resolution import (
    apply_pool_deterministically,
    apply_resolution,
    deal_outcome_lethal_hit,
    resolve_pool_consequences,
)
from world.checks.services import difficulty_points
from world.checks.types import ResolutionContext
from world.consent.constants import ConsentOutcome
from world.items.constants import MAKEOVER_CONSENT_CATEGORY_KEY, OwnershipEventType
from world.items.exceptions import (
    BlendNotSupported,
    ItemNotAttuned,
    ItemNotUsable,
    MakeoverNotPermitted,
    MakeoverRequiresConsent,
    NoChargesRemaining,
    NotReachable,
    StyleChoiceRequired,
    StyleNotKnown,
    VaultFull,
)
from world.items.models import EquippedItem, ItemInstance, OwnershipEvent
from world.items.services.natural_weapons import require_removable
from world.items.trade.services import take_off_the_table
from world.items.types import UseItemResult
from world.scenes.action_constants import ActionRequestStatus

logger = logging.getLogger(__name__)


def hard_delete_item_instance(item_instance: ItemInstance) -> None:
    """Permanently remove an instance and its whole footprint: its own ledger
    rows first (so no OwnershipEvent is orphaned to a null FK), then the backing
    game_object if present (CASCADE removes the row) else the row directly.

    Used by both the destruction-at-0-charges path (#509) and the time-based
    soft-delete cleanup (#1025). Caller owns the transaction."""
    from world.items.services.worn_conditions import release_worn_conditions  # noqa: PLC0415

    release_worn_conditions(item_instance)
    item_instance.ownership_events.all().delete()
    if item_instance.game_object_id is not None:
        pk = item_instance.pk
        item_instance.game_object.delete()  # CASCADE removes the ItemInstance row
        # Evennia's delete does not tell the rows in memory that pointed at the item, such as
        # an outfit kept in this wardrobe (#6160).
        clear_set_null_referrers(ItemInstance, [pk], using=router.db_for_write(ItemInstance))
    else:
        item_instance.delete()


def unequip_everywhere(item_instance: ItemInstance) -> None:
    """Take an item off whoever wears it, from every slot: unequip through the canonical
    service, which also invalidates the wearer's equipped_items handler."""
    from world.items.services.equip import unequip_item  # noqa: PLC0415

    for equipped in EquippedItem.objects.filter(item_instance=item_instance).select_related(
        "character"
    ):
        unequip_item(equipped_item=equipped)


def release_item_for_custody(item_instance: ItemInstance) -> None:
    """Take an item off the body and out of any container before custody that keeps it (#4474).

    Unequips it, spills a container's contents to where the container was (they stay with
    their holder, as when a container is destroyed) and clears ``contained_in`` in memory;
    the caller saves that field with the custody change. Used by the org vault before
    ``dematerialize_item_instance``. Caller owns the transaction. Refuses a natural
    weapon (#4898), worn or not.
    """
    require_removable(item_instance)
    unequip_everywhere(item_instance)
    game_object = item_instance.game_object
    holder_object = game_object.location if game_object is not None else None
    _spill_contents(item_instance, landing=holder_object)
    item_instance.contained_in = None


def dematerialize_item_instance(item_instance: ItemInstance) -> None:
    """Drop an item's game object and keep the item: custody is the row, not the prop (#4474).

    ``ItemInstance.game_object`` cascades from the object, so deleting the object first
    deletes the item row and its whole history. The object is detached and saved BEFORE
    it is deleted, so the cascade finds nothing to take. Used wherever an item changes
    to custody that needs no physical object (an org vault, a boon whose object cannot
    follow). It is not a destroy path: a row that is used up goes through
    ``destroy_consumed_item_instance``. A row-only item is a no-op. The holder's
    ``carried_items`` cache is invalidated. Mutates the instance in place; caller owns
    the transaction. Refuses a natural weapon (#4898).
    """
    game_object = item_instance.game_object
    if game_object is None:
        return
    require_removable(item_instance)
    holder_object = game_object.location
    item_instance.game_object = None
    item_instance.save(update_fields=["game_object"])
    game_object.delete()
    if holder_object is not None and hasattr(holder_object, "carried_items"):
        holder_object.carried_items.invalidate()


def destroy_consumed_item_instance(
    item_instance: ItemInstance,
    *,
    preserve: bool | None = None,
    note: str,
    event_type: str = OwnershipEventType.CONSUMED,
) -> None:
    """THE rule for an instance used up entirely (#509, #1025, #4099). Call it, never
    ``ItemInstance.delete()``, whenever consumption empties an instance.

    - ``preserve`` (default ``item_instance.differs_from_template``): the instance carries
      per-instance data or provenance, so it is SOFT-deleted: ``destroyed_at`` is stamped,
      its game object leaves play (``location = None``, kept, not deleted) and a CONSUMED
      ``OwnershipEvent`` records ``note``.
    - otherwise a bare throwaway: ``hard_delete_item_instance`` removes the whole
      footprint, game object included.

    Either way nothing is left on the holder: a bare ``ItemInstance.delete()`` leaves the
    game object (``game_object`` cascades the other way) sitting in the character's
    inventory as a ghost. The holder's ``carried_items`` cache is invalidated. Pass
    ``preserve`` explicitly only when the caller knows better than
    ``differs_from_template``: it captured the answer before writing an event of its own
    (``consume_item_charges``), or a PROTECT reference forbids a hard delete (a project
    contribution). ``event_type`` is the ledger entry the soft-delete writes: CONSUMED
    for use, TRANSFERRED (to no receiver) for an item that changed hands out of play,
    such as one sold to a fence. Mutates the instance in place and saves with
    ``update_fields`` (ADR-0008); caller owns the transaction.

    **A soft-deleted item is held by nobody** (#4099 re-review ruling): the soft-delete
    clears ``holder_character_sheet`` and ``contained_in``, so no "fetch by pk, then
    compare the holder" check and no container-chain walk can treat it as anyone's.
    The last holder is the event's ``from_character_sheet`` (read it with
    ``provenance.last_holder``). A destroyed container's contents are never destroyed
    with it: they spill to where the container was (``_spill_contents``). An item staked
    in an open trade is taken off the table, which takes both confirms back (#5758).
    """
    # A natural weapon (#4898) is never used up, worn or not: refuse before any write.
    require_removable(item_instance)
    if preserve is None:
        preserve = item_instance.differs_from_template
    unequip_everywhere(item_instance)
    game_object = item_instance.game_object
    holder_object = game_object.location if game_object is not None else None
    _spill_contents(item_instance, landing=holder_object)
    take_off_the_table(item_instance)
    if preserve:
        _take_out_of_play(item_instance, event_type=event_type, note=note)
    else:
        hard_delete_item_instance(item_instance)
    if holder_object is not None and hasattr(holder_object, "carried_items"):
        holder_object.carried_items.invalidate()


def _take_out_of_play(item_instance: ItemInstance, *, event_type: str, note: str) -> None:
    """The soft-delete: stamped, held by nobody, uncontained, game object out of play.

    The ledger event records who held it last. Shared by
    ``destroy_consumed_item_instance`` and ``forfeit_item_instance`` so both soft-delete
    paths clear the same pointers.
    """
    former_holder = item_instance.holder_character_sheet
    item_instance.destroyed_at = timezone.now()
    item_instance.holder_character_sheet = None
    item_instance.contained_in = None
    item_instance.save(
        update_fields=[
            "destroyed_at",
            "holder_character_sheet",
            "contained_in",
            "quantity",
            "charges",
        ]
    )
    game_object = item_instance.game_object
    if game_object is not None:
        # Relocate, never delete: the preserved row keeps its game object. The
        # location setter persists db_location itself; no second full save.
        game_object.location = None
    OwnershipEvent.objects.create(
        item_instance=item_instance,
        event_type=event_type,
        from_character_sheet=former_holder,
        notes=note,
    )


def _spill_contents(
    container: ItemInstance,
    *,
    # A landing is wherever the container was: a carrying character or a room.
    landing: ObjectDB | None,  # noqa: OBJECTDB_PARAM
) -> None:
    """A destroyed container's contents spill out; they are never destroyed with it.

    Mirrors ``take_out`` (``flows/service_functions/inventory.py``). Each content moves
    up one level. For a pouch inside a bag, ``contained_in`` becomes the bag and the
    game object moves into the bag's game object. Otherwise ``contained_in`` is cleared
    and the game object moves to ``landing``, where the container was: the carrier, so
    it stays in their inventory, or the room.

    If the container was nowhere (no landing), contents go to the former holder's
    character, else to their own Evennia ``home``. Holders are untouched. A spill into a
    vault room respects its capacity, as ``drop`` does (``VaultFull``). A refused
    ``move_to`` raises ``NotReachable``, as ``take_out`` does. Only containers are
    queried.
    """
    if not container.template.is_container:
        return
    contents = list(
        ItemInstance.objects.filter(contained_in=container).select_related("game_object")
    )
    if not contents:
        return
    parent = container.contained_in
    holder_sheet = container.holder_character_sheet
    fallback = holder_sheet.character if holder_sheet is not None else None
    for content in contents:
        content.contained_in = parent
        content.save(update_fields=["contained_in"])
        game_object = content.game_object
        if game_object is None:
            continue
        if parent is not None and parent.game_object is not None:
            target = parent.game_object
        else:
            target = landing or fallback or game_object.home
        if target is None:
            logger.warning(
                "Spilled item %s has no landing, holder or home; it stays where it was.",
                content.pk,
            )
            continue
        _assert_spill_fits(target)
        if not game_object.move_to(target, quiet=True):
            raise NotReachable


def _assert_spill_fits(
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - a spill lands on a character or a room
) -> None:
    """A spill into a vault room respects its capacity, exactly as ``drop`` does."""
    if hasattr(target, "carried_items"):
        return  # a character, not a room
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415
    from world.room_features.vault_services import (  # noqa: PLC0415
        vault_capacity_remaining,
        vault_for_room,
    )

    profile = RoomProfile.objects.filter(objectdb=target).first()
    vault = vault_for_room(profile) if profile is not None else None
    if vault is not None and vault_capacity_remaining(vault) <= 0:
        raise VaultFull


def _invalidate_caches(item_instance: ItemInstance) -> None:
    for attr in ("effective_weapon_damage", "effective_armor_soak"):
        with contextlib.suppress(AttributeError):
            delattr(item_instance, attr)
    for equipped in EquippedItem.objects.filter(item_instance=item_instance):
        # EquippedItem.character is a CharacterSheet; the cached handler hangs off its
        # Character typeclass, not the sheet's related manager.
        equipped.character.character.equipped_items.invalidate()


@transaction.atomic
def consume_item_charges(*, item_instance: ItemInstance, amount: int = 1) -> ItemInstance:
    """Spend ``amount`` charges atomically (row-locked). Logs ACTIVATED; at 0
    charges logs CONSUMED and destroys the instance — soft-delete if it carries
    per-instance data (``differs_from_template``), else hard-delete. Either way it
    leaves an open trade (#5758). Raises NoChargesRemaining when already empty."""
    locked = ItemInstance.objects.select_for_update().get(pk=item_instance.pk)
    if locked.charges <= 0:
        raise NoChargesRemaining
    # Capture BEFORE logging ACTIVATED: differs_from_template counts any
    # non-CREATED ownership event, so the event we are about to write would
    # otherwise flip a bare throwaway into the soft-delete branch.
    preserve = locked.differs_from_template
    locked.charges = max(0, locked.charges - amount)
    locked.save(update_fields=["charges"])
    OwnershipEvent.objects.create(
        item_instance=locked,
        event_type=OwnershipEventType.ACTIVATED,
        from_character_sheet=locked.holder_character_sheet,
    )
    _invalidate_caches(locked)
    if locked.charges == 0:
        destroy_consumed_item_instance(
            locked, preserve=preserve, note="Consumed: final charge spent."
        )
    else:
        take_off_the_table(locked)
    return locked


@transaction.atomic
def forfeit_item_instance(*, item_instance: ItemInstance, note: str = "") -> ItemInstance:
    """Soft-forfeit an instance: pull it out of play as a story consequence.

    Used by stake resolution (#1770 PR2 — an ITEM stake's branch fired). Always
    a soft-delete (stamps ``destroyed_at``, relocates the game_object out of
    play) — a forfeited item is story-significant provenance, never
    hard-deleted. Writes a TRANSFERRED OwnershipEvent with no receiver: the
    item changed hands away from its holder to the story (the most honest
    existing event type; CONSUMED implies use, which this is not).
    Idempotent: already-forfeited/destroyed instances return unchanged.
    """
    locked = ItemInstance.objects.select_for_update().get(pk=item_instance.pk)
    if locked.destroyed_at is not None:
        return locked
    # Always preserved: a forfeited item is story-significant provenance. The shared
    # helper clears holder and container (#4099), spills any contents and unequips.
    destroy_consumed_item_instance(
        locked,
        preserve=True,
        note=note or "Forfeited — staked and lost.",
        event_type=OwnershipEventType.TRANSFERRED,
    )
    _invalidate_caches(locked)
    return locked


def _apply_on_use_pool(template: ItemTemplate, user: ObjectDB, context: ResolutionContext) -> tuple:
    """Apply an item's on-use pool, returning ``(check_result, applied, check_line)``.

    Deterministic pools (no check type) apply directly, and each row ticked "Can kill"
    then deals its lethal hit (#5664) to whoever the item is used on. Check-gated pools roll
    a consequence selection first, whose hit lands on the roller, announced to whoever is
    there (its row and wheel reach them). ``check_line`` is the roll's line when no row holds
    it (the user is in neither a fight nor a scene) and an empty string otherwise. When the
    template has no on-use pool, the return values are ``None`` / ``[]`` / ``""``.

    Args:
        template: The item template whose pool (if any) to apply.
        user: The acting character's ``ObjectDB``.
        context: The resolution context for consequence application.

    Returns:
        A ``(check_result, applied_effects)`` tuple.
    """
    if template.on_use_pool_id is None:
        return None, [], ""
    if template.on_use_check_type_id is None:
        applied = apply_pool_deterministically(pool=template.on_use_pool, context=context)
        # Nobody rolls, so the hit lands on whoever the item is used on.
        for consequence in resolve_pool_consequences(template.on_use_pool):
            deal_outcome_lethal_hit(consequence, context, victim=context.target or user)
        return None, applied, ""
    pending, announced = roll_and_announce(
        user,
        template.on_use_check_type,
        difficulty_points(template.on_use_difficulty_level or 0),
        resolve_pool_consequences(template.on_use_pool),
        pool=template.on_use_pool,
    )
    applied = apply_resolution(pending, context)
    return pending.check_result, applied, unread_roll_line(announced)


def validate_item_use_bound(*, item_instance: ItemInstance, user: ObjectDB) -> None:
    """Reject unusable, depleted or unattuned items without choosing inputs."""
    template = item_instance.template
    if (
        template.on_use_pool_id is None
        and not template.appearance_effects.exists()
        and not template.disguise_kit_effects.exists()
    ):
        raise ItemNotUsable
    if template.is_consumable and item_instance.charges <= 0:
        raise NoChargesRemaining
    if template.requires_attunement:
        acting_sheet = user.character_sheet
        acting_sheet_pk = acting_sheet.pk if acting_sheet is not None else None
        if item_instance.attuned_to_character_sheet_id != acting_sheet_pk:
            raise ItemNotAttuned


def validate_item_use_target(
    *, item_instance: ItemInstance, user: ObjectDB, target: ObjectDB | None
) -> None:
    """Check cosmetic consent without creating categories or changing state."""
    if item_instance.template.appearance_effects.exists() and target is not None and target != user:
        _require_makeover_consent(user, target)


def validate_item_use_option(
    *, item_instance: ItemInstance, user: ObjectDB, option_id: int | None
) -> FormTraitOption | None:
    """Resolve the existing first choose-at-use option and actor knowledge."""
    if not item_instance.template.appearance_effects.exists():
        return None
    chosen_option = _resolve_choose_at_use_option(item_instance.template, option_id)
    _require_style_knowledge(user, chosen_option)
    return chosen_option


def validate_item_use_blend(*, item_instance: ItemInstance, blend: bool) -> None:
    """Check all cosmetic traits support the existing requested blend."""
    if blend and item_instance.template.appearance_effects.exists():
        _require_blendable(item_instance.template)


def _run_pre_charge_gates(
    *,
    locked: ItemInstance,
    user: ObjectDB,
    target: ObjectDB | None,
    option_id: int | None,
    blend: bool,
) -> FormTraitOption | None:
    """Run every existing service refusal in order before effects or charges."""
    validate_item_use_bound(item_instance=locked, user=user)
    if not locked.template.appearance_effects.exists():
        return None
    validate_item_use_target(item_instance=locked, user=user, target=target)
    chosen_option = validate_item_use_option(item_instance=locked, user=user, option_id=option_id)
    validate_item_use_blend(item_instance=locked, blend=blend)
    return chosen_option


@transaction.atomic
def use_item(  # noqa: PLR0913
    *,
    item_instance: ItemInstance,
    user: ObjectDB,
    target: ObjectDB | None = None,
    descriptor: str | None = None,
    option_id: int | None = None,
    blend: bool = False,
    consent: object = None,
) -> UseItemResult:
    """Use an item with an on-use pool: apply its effects (deterministic when the
    template has no on_use_check_type, else check-gated). Consumables spend one
    charge (regardless of check outcome) and are destroyed at zero; non-consumable
    usable items are reusable and keep their charges. user/target are ObjectDBs.

    ``descriptor`` (#2632, cosmetic items only) is free-text presentation flavor
    for the restyled trait — "raven shot through with silver streaks" over a
    normalized hair color, the multi-color/ornate-work channel. An appearance
    use REPLACES the trait's presentation: the descriptor becomes the given
    text, or is cleared when none is given (you dyed over the old look).

    ``option_id`` (#2632) selects the target value for a CHOOSE-AT-USE cosmetic
    (an appearance effect with a null ``target_option`` — the one Styling Kit
    picks the style; Ariwn Lenses take "a drop of dye" in any color). Required
    for such items; ignored for fixed-option cosmetics.

    ``blend=True`` (#2632) ADDS the color instead of replacing — green dye onto
    black hair yields the trait's composite value (multihued/mismatched) with
    the ACTUAL components kept as ordered rows, so the normalized layer renders
    "Black-Green" honestly even under descriptor concealment. Only traits with
    a composite option blend (BlendNotSupported otherwise, checked pre-charge).

    Exotic (requires_teaching) choose-at-use options are gated on the ACTING
    character knowing them (StyleNotKnown, pre-charge); a successful
    application teaches the recipient — you learn a look by having it done.

    ``consent`` (#4187) is the target's accepted ``MakeoverConsentRequest`` when a
    makeover on "Ask me" was granted; without it such a use raises
    ``MakeoverRequiresConsent`` before any charge and the action records the ask."""
    locked = ItemInstance.objects.select_for_update().get(pk=item_instance.pk)
    template = locked.template
    chosen_option = _run_pre_charge_gates(
        locked=locked,
        user=user,
        target=target,
        option_id=option_id,
        blend=blend,
    )
    # Restyling someone else on "Ask me" (#4187): still before any charge. ``consent`` is
    # the target's accepted ``MakeoverConsentRequest``, passed by the grant path only.
    if (
        target is not None
        and target != user
        and template.appearance_effects.exists()
        and makeover_outcome(user, target) == ConsentOutcome.ASK
        and not _consent_covers(consent, user=user, target=target, item=locked)
    ):
        raise MakeoverRequiresConsent

    quality = locked.quality_tier
    context = ResolutionContext(
        character=user,
        target=target,
        strength_level=quality.modifier_level if quality is not None else None,
    )
    check_result, applied, check_line = _apply_on_use_pool(template, user, context)

    if template.is_consumable:
        consumed = consume_item_charges(item_instance=locked, amount=1)
        charges_remaining = consumed.charges
        destroyed = consumed.charges == 0
        soft_deleted = destroyed and consumed.destroyed_at is not None
    else:
        # Reusable on-use item: record activation, keep the item, spend no charge.
        OwnershipEvent.objects.create(
            item_instance=locked,
            event_type=OwnershipEventType.ACTIVATED,
            from_character_sheet=locked.holder_character_sheet,
        )
        _invalidate_caches(locked)
        charges_remaining = locked.charges
        destroyed = False
        soft_deleted = False

    appearance_changes = _apply_appearance_effects(
        template, user, target, descriptor, chosen_option, blend=blend
    )

    kit_state = _apply_disguise_kit_effects(template, user, locked)

    return UseItemResult(
        applied_effects=applied,
        charges_remaining=charges_remaining,
        destroyed=destroyed,
        soft_deleted=soft_deleted,
        check_result=check_result,
        check_line=check_line,
        appearance_changes=appearance_changes,
        # The web opens the editor of the persona the kit is worn as; a kit on the primary
        # face has none.
        wears_kit_disguise=(
            kit_state is not None
            and kit_state.active_fake_overlay is not None
            and kit_state.active_fake_overlay.persona_id is not None
        ),
    )


def _active_tenure_for_sheet(sheet: object) -> RosterTenure | None:
    """The sheet's live tenure, or None for an NPC / sheet-less actor."""
    from world.roster.models import RosterTenure  # noqa: PLC0415

    return RosterTenure.objects.filter(
        roster_entry__character_sheet=sheet, end_date__isnull=True
    ).first()


def makeover_outcome(user: ObjectDB, target: ObjectDB) -> ConsentOutcome:
    """ALLOW / ASK / REFUSE for *user* restyling *target* (#2632, #4187).

    An NPC target (no active tenure) allows; a missing ``makeover`` category refuses
    (the row is the setting: the staff dashboard's required-content sentinel names it).
    Everything else is the shared consent decision, so the category's mode, whitelist and
    blacklist all apply.
    """
    from world.consent.models import SocialConsentCategory  # noqa: PLC0415
    from world.consent.services import consent_outcome  # noqa: PLC0415

    target_sheet = target.character_sheet
    if target_sheet is None:
        msg = "You can only restyle a character."
        raise MakeoverNotPermitted(msg)
    owner_tenure = _active_tenure_for_sheet(target_sheet)
    if owner_tenure is None:
        return ConsentOutcome.ALLOW
    category = SocialConsentCategory.objects.filter(key=MAKEOVER_CONSENT_CATEGORY_KEY).first()
    if category is None:
        return ConsentOutcome.REFUSE
    user_sheet = user.character_sheet
    actor_tenure = _active_tenure_for_sheet(user_sheet) if user_sheet else None
    return consent_outcome(owner_tenure=owner_tenure, category=category, actor_tenure=actor_tenure)


def _require_makeover_consent(user: ObjectDB, target: ObjectDB) -> None:
    """Refuse a makeover the target's settings exclude; an ask is not a refusal here.

    Runs from the availability prerequisite as well as pre-charge, so the menu shows
    Use as available when the answer is "ask" — ``use_item`` then raises
    ``MakeoverRequiresConsent`` and the action records the ask (#4187).
    """
    if makeover_outcome(user, target) == ConsentOutcome.REFUSE:
        raise MakeoverNotPermitted


def _consent_covers(
    consent: object, *, user: ObjectDB, target: ObjectDB, item: ItemInstance
) -> bool:
    """True when *consent* is this target's accepted ask for this stylist and kit (#4187).

    Anything that is not a ``MakeoverConsentRequest`` row (a wire kwarg, a string) is no
    proof at all; a row for another item, stylist or target is not either.
    """
    from world.items.makeover_models import MakeoverConsentRequest  # noqa: PLC0415

    if not isinstance(consent, MakeoverConsentRequest):
        return False
    user_sheet = user.character_sheet
    return (
        consent.status == ActionRequestStatus.ACCEPTED
        and consent.item_instance_id == item.pk
        and user_sheet is not None
        and consent.stylist_persona.character_sheet_id == user_sheet.pk
        and consent.target_persona.character_sheet_id == target.character_sheet.pk
    )


def _resolve_choose_at_use_option(
    template: ItemTemplate, option_id: int | None
) -> FormTraitOption | None:
    """Resolve the chosen option for a choose-at-use cosmetic (#2632).

    A choose-at-use effect (null ``target_option``) requires ``option_id`` to
    name an option OF THAT EFFECT'S TRAIT; fixed-option templates ignore
    ``option_id`` entirely. Raises StyleChoiceRequired on a missing or
    mismatched choice — callers run this before spending any charge.
    """
    from world.forms.models import FormTraitOption  # noqa: PLC0415

    open_effect = template.appearance_effects.filter(target_option__isnull=True).first()
    if open_effect is None:
        return None
    option = (
        FormTraitOption.objects.filter(pk=option_id, trait_id=open_effect.trait_id).first()
        if option_id is not None
        else None
    )
    if option is None:
        raise StyleChoiceRequired
    return option


def _require_style_knowledge(user: ObjectDB, chosen_option: FormTraitOption | None) -> None:
    """Gate exotic options on the ACTING character's knowledge (#2632).

    Applies to the chosen option of a choose-at-use cosmetic; fixed-option
    templates are authored content and don't gate. Runs pre-charge.
    """
    from world.forms.services import knows_style  # noqa: PLC0415

    if chosen_option is None or not chosen_option.requires_teaching:
        return
    sheet = user.character_sheet
    if sheet is None or not knows_style(sheet, chosen_option):
        raise StyleNotKnown


def _require_blendable(template: ItemTemplate) -> None:
    """Blends need the trait to declare a composite option (#2632). Pre-charge."""
    from world.forms.models import FormTrait  # noqa: PLC0415

    trait_ids = template.appearance_effects.values_list("trait_id", flat=True)
    if FormTrait.objects.filter(pk__in=trait_ids, composite_option__isnull=True).exists():
        raise BlendNotSupported


def _apply_appearance_effects(  # noqa: PLR0913
    template: ItemTemplate,
    user: ObjectDB,
    target: ObjectDB | None = None,
    descriptor: str | None = None,
    chosen_option: FormTraitOption | None = None,
    blend: bool = False,
) -> list[tuple[FormTrait, FormTraitOption]]:
    """Apply cosmetic appearance effects declared on the item template.

    Applies to ``target`` when one is given (PC stylists, #2632 — consent was
    checked before any charge was spent), else to the user (self-makeover).
    The stylist is recorded as ``actor_persona`` so the dye-history note shows
    who did the work.

    Returns a list of (FormTrait, FormTraitOption) pairs that were changed.
    Empty list if the template has no appearance effects or the recipient
    has no sheet (e.g., character creation never ran).
    """
    effects = list(template.appearance_effects.select_related("trait", "target_option"))
    if not effects:
        return []
    from world.forms.services import NonCosmeticTraitError, change_appearance  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    recipient = target if target is not None else user
    sheet = recipient.character_sheet
    if sheet is None:
        return []

    persona = active_persona_for_sheet(sheet)
    actor_sheet = user.character_sheet
    actor_persona = active_persona_for_sheet(actor_sheet) if actor_sheet is not None else persona
    from world.forms.services import learn_style  # noqa: PLC0415

    changes = []
    for effect in effects:
        applied_option = effect.target_option or chosen_option
        if applied_option is None:
            continue  # choose-at-use with no resolution; use_item validated earlier
        try:
            change_appearance(
                recipient,
                effect.trait,
                applied_option,
                persona=persona,
                actor_persona=actor_persona,
                # Replace-or-clear (#2632): the use's flavor text, or "" so a
                # stale descriptor never describes a dyed-over look.
                descriptor=(descriptor or "").strip(),
                note=template.name,
                blend=blend,
            )
            changes.append((effect.trait, applied_option))
            # Learned by having it done (#2632): a successful exotic
            # application teaches the recipient. Idempotent; no-op for
            # ungated options and for a self-use by someone who knows it.
            learn_style(sheet, applied_option, taught_by_label=actor_persona.name)
        except NonCosmeticTraitError:
            pass  # defense-in-depth; clean() should prevent this
    return changes


def _apply_disguise_kit_effects(
    template: ItemTemplate, user: ObjectDB, kit_instance: ItemInstance
) -> CharacterFormState | None:
    """Put on the disguise a kit's ``DisguiseKitEffect`` rows declare (#2249, #5403).

    Each character has one DISGUISE ``CharacterForm`` per kit (``kit_instance``), so a kit
    handed on starts blank for its new holder and the old holder keeps what she wrote. A kit
    is worn as one persona (``CharacterForm.persona``), whose details box holds what the
    disguise shows. Using a kit linked to a persona switches the character to that persona.
    A kit not yet linked is linked to the persona worn, unless that is the primary one, which
    has no box: the kit then lies over the primary face with nothing written.

    The form carries the kit instance (``CharacterForm.kit_instance``), so the kit's
    ``QualityTier`` feeds the kit-quality bonus in ``identification_difficulty`` once the form
    is applied as the overlay.

    Returns the updated ``CharacterFormState``, or ``None`` when the template has no
    disguise-kit effects or the character has no sheet.
    """
    effects = list(template.disguise_kit_effects.all())
    if not effects:
        return None
    from world.forms.models import CharacterForm, CharacterFormState, FormType  # noqa: PLC0415
    from world.forms.services import apply_disguise  # noqa: PLC0415
    from world.forms.services.looks import forget_disguise_rolls  # noqa: PLC0415
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.place_services import (  # noqa: PLC0415
        broadcast_room_state_after_commit,
        single_room_list,
    )
    from world.scenes.services import active_persona_for_sheet, set_active_persona  # noqa: PLC0415

    sheet = user.character_sheet
    if sheet is None:
        return None

    disguise_form, _ = CharacterForm.objects.get_or_create(
        character=user.sheet_data,
        kit_instance=kit_instance,
        defaults={"form_type": FormType.DISGUISE, "is_player_created": True},
    )
    # Read before applying: using the kit already worn puts nothing new on (#5403).
    already_worn = CharacterFormState.objects.filter(
        character_id=user.pk,
        active_fake_overlay=disguise_form,
    ).exists()
    with single_room_list(user.sheet_data):
        worn = active_persona_for_sheet(user.sheet_data)
        if disguise_form.persona is None:
            if worn.persona_type != PersonaType.PRIMARY:
                disguise_form.persona = worn
                disguise_form.save(update_fields=["persona"])
        elif disguise_form.persona.pk != worn.pk:
            set_active_persona(user.sheet_data, disguise_form.persona)
        for effect in effects:
            apply_disguise(
                user,
                disguise_form,
                kind=effect.disguise_kind,
                concealment_level=effect.concealment_level,
            )
        # The others in the room read the disguise without reloading: one list, after a
        # switch of persona as well.
        broadcast_room_state_after_commit(active_persona_for_sheet(user.sheet_data))
    # Putting a kit on gives each viewer one new roll (#5403, call 75).
    if not already_worn:
        forget_disguise_rolls(disguise_form)
    return CharacterFormState.objects.get(character_id=user.pk)
