"""Narrative, GM-mediated item grants (#707).

Touchstones and reagents are acquired through story: adventuring loot, a mission or
stake reward, or a GM hand-awarding an item. This is the shared grant primitive those
paths call.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB

    from world.character_creation.models import Beginnings
    from world.character_sheets.models import CharacterSheet
    from world.distinctions.models import CharacterDistinction, Distinction
    from world.items.models import DistinctionItemGrant, ItemInstance, ItemTemplate


def grant_touchstone_item_to_character(
    *,
    character_sheet: CharacterSheet,
    template: ItemTemplate,
    granted_by: AccountDB | None = None,  # noqa: ARG001
) -> ItemInstance:
    """Put a new item of ``template`` in the inventory of ``character_sheet``.

    Args:
        character_sheet: The recipient.
        template: The ItemTemplate to instantiate.
        granted_by: The staff account granting this, for audit purposes only
            — not surfaced to the recipient (per the award_kudos precedent:
            don't leak "staff gave you this" unless the GM chooses to narrate
            it themselves).

    Returns:
        The newly created ItemInstance.
    """
    from world.items.services.materialize import create_item_for_character  # noqa: PLC0415

    return create_item_for_character(template, character_sheet)


def item_grants_for(distinction: Distinction) -> list[DistinctionItemGrant]:
    """The keepsakes a distinction mints for its holder at creation (#4398, #5206).

    The read half of ``apply_item_grants``: the active templates' grant rows, without
    minting anything. A character-creation draft's waiting sheet lists what a new
    character carries from it.
    """
    from world.items.models import DistinctionItemGrant  # noqa: PLC0415

    return list(
        DistinctionItemGrant.objects.filter(
            distinction=distinction, item_template__is_active=True
        ).select_related("item_template")
    )


def apply_item_grants(char_dist: CharacterDistinction) -> list[ItemInstance]:
    """Mint a distinction's authored keepsakes into its holder's inventory (#4398).

    Called once per picked distinction by character creation's finalize
    (``_create_distinction_modifiers_bulk``), beside the inheritance, and the first time a
    species puts its weakness on a character (``_grant_species_distinction_once``, which
    also puts the items on, #6272). Deliberately not a ``reconcile_*``: a keepsake is
    minted exactly once, so this must never run from a path that can repeat (a staff grant
    in play, a re-sync). A retired template
    (``is_active=False``) is skipped, since retiring is how staff withdraw a template.

    Returns the instances minted, empty when the distinction carries none.
    """
    return [
        grant_touchstone_item_to_character(
            character_sheet=char_dist.character, template=grant.item_template
        )
        for grant in item_grants_for(char_dist.distinction)
    ]


def starting_items_for(beginnings: Beginnings | None) -> list[ItemTemplate]:
    """The items a new character of ``beginnings`` starts with, retired templates left out."""
    if beginnings is None:
        return []
    return list(beginnings.starting_items.filter(is_active=True).order_by("name"))


def apply_starting_items(sheet: CharacterSheet, beginnings: Beginnings | None) -> None:
    """Mint a Beginning's starting items into a new character's inventory.

    Called once, by character creation's finalize; like ``apply_item_grants`` it must never
    run from a path that can repeat.
    """
    for template in starting_items_for(beginnings):
        grant_touchstone_item_to_character(character_sheet=sheet, template=template)
