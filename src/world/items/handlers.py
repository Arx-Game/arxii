"""Cached handlers for items / equipment relationships.

Spec D §3.3. Single load, in-memory cache, explicit invalidation by
mutators (equip/unequip/attach_facet/remove_facet_from_item).

Identity-divergence caveat
--------------------------
Handler invalidation works by mutating state on a specific Python
instance: ``handler._cached = None``. The handler is stored on the
parent (``character.equipped_items`` is a cached_property), so the
mutation only propagates to readers that walk the same Python instance.

SharedMemoryModel's identity map *usually* returns the same instance
for the same pk — but the guarantee is path-dependent. ``ObjectDB.objects.get(pk=X)``
and FK descriptor access (``sheet.character``) go through the identity
map; ``select_related("character")`` on a queryset bypasses it and
materializes a fresh instance.

Practical rule: **never invalidate a handler reached through
``select_related``**. If you fetched a row with
``EquippedItem.objects.select_related("character").get(...)`` and need
to invalidate, refetch the character via
``ObjectDB.objects.get(pk=row.character_id)`` first, or skip
``select_related("character")`` and let lazy FK access go through the
identity map.

See ``services/facets.py`` for an existing comment on the same point.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING

from django.db.models import Prefetch
from evennia.objects.models import ObjectDB

if TYPE_CHECKING:
    from typeclasses.characters import Character
    from world.character_sheets.models import CharacterSheet
    from world.items.models import (
        EquippedItem,
        ItemFacet,
        ItemInstance,
        ItemStyle,
        Mantle,
        MantleLevelClearance,
        Outfit,
        Style,
    )
    from world.items.services.visibility import WornVisibility
    from world.magic.models import Facet
    from world.mechanics.models import ModifierTarget


class CharacterEquipmentHandler:
    """Cached handler for a character's equipped items + their facets.

    One DB load on first access; subsequent reads serve from the cached list.
    Mutators (equip/unequip/attach_facet) invalidate explicitly via
    ``handler.invalidate()``. An ``EquippedItem`` save or delete, an admin one included,
    drops the whole handler from the character (``EquippedItem.parent_cached_rows``, #5403),
    and a row a queryset delete removed is dropped on the next read.
    """

    def __init__(self, character: ObjectDB) -> None:
        self._character = character
        self._cached: list[EquippedItem] | None = None
        self._visibility: WornVisibility | None = None
        self._outfit: Outfit | None = None
        self._outfit_known = False

    @property
    def _equipped(self) -> list[EquippedItem]:
        if self._cached is None:
            from world.items.crafting.models import (  # noqa: PLC0415
                CraftedItemRecipe,
                CraftingRecipeModifier,
            )
            from world.items.models import (  # noqa: PLC0415
                EquippedItem,
                ItemFacet,
                ItemStyle,
                TemplateSlot,
                accents_prefetch,
            )

            qs = (
                EquippedItem.objects.filter(character_id=self._character.pk)
                # A stable order: lists built from this (the Strike's weapon choices,
                # whose first entry is the default) must not reshuffle when a row is
                # updated (#4858).
                .order_by("pk")
                .select_related(
                    "item_instance",
                    "item_instance__template",
                    "item_instance__quality_tier",
                    "item_instance__gem_instance_details",
                )
                .prefetch_related(
                    Prefetch(
                        "item_instance__item_facets",
                        queryset=ItemFacet.attached().select_related(
                            "facet",
                            "attachment_quality_tier",
                        ),
                        to_attr="cached_item_facets",
                    ),
                    Prefetch(
                        "item_instance__item_styles",
                        queryset=ItemStyle.objects.select_related(
                            "style",
                            "attachment_quality_tier",
                        ),
                        to_attr="cached_item_styles",
                    ),
                    Prefetch(
                        "item_instance__template__slots",
                        queryset=TemplateSlot.objects.all(),
                        to_attr="cached_slots",
                    ),
                    Prefetch(
                        "item_instance__crafted_recipes",
                        queryset=CraftedItemRecipe.objects.select_related(
                            "recipe",
                            "quality_tier",
                        ).prefetch_related(
                            Prefetch(
                                "recipe__modifier_outcomes",
                                queryset=CraftingRecipeModifier.objects.select_related("target"),
                                to_attr="cached_modifier_outcomes",
                            )
                        ),
                        to_attr="cached_crafted_recipes",
                    ),
                    accents_prefetch("item_instance__"),
                )
            )
            self._cached = list(qs)
        # A queryset or cascade delete calls no ``delete()``, but it nulls the pk of each
        # identity-mapped row it removes: drop those, as ``PrunedCachedProperty`` does (#5403).
        if not all(row.pk for row in self._cached):
            self._cached = [row for row in self._cached if row.pk]
            self._forget_worn()
        return self._cached

    def __iter__(self) -> Iterator[EquippedItem]:
        return iter(self._equipped)

    def _worn_pieces(self) -> list[ItemInstance]:
        """Each worn item once, however many slots it fills (#4898).

        A facet is attached to the piece, not to a slot: claws on both hands or plate
        over torso and arms carry one Wolf, so it counts once.
        """
        seen: set[int] = set()
        pieces: list[ItemInstance] = []
        for equipped in self._equipped:
            if equipped.item_instance_id not in seen:
                seen.add(equipped.item_instance_id)
                pieces.append(equipped.item_instance)
        return pieces

    def iter_item_facets(self) -> Iterable[ItemFacet]:
        for piece in self._worn_pieces():
            yield from piece.cached_item_facets

    def item_facets_for(self, facet: Facet) -> list[ItemFacet]:
        return [
            item_facet
            for piece in self._worn_pieces()
            for item_facet in piece.cached_item_facets
            if item_facet.facet_id == facet.pk
        ]

    def item_styles_for(self, style: Style) -> list[ItemStyle]:
        return [
            item_style
            for equipped in self._equipped
            for item_style in equipped.item_instance.cached_item_styles
            if item_style.style_id == style.pk
        ]

    def crafted_modifier_total(self, target: ModifierTarget) -> int:
        """Sum crafted modifier values for ``target`` across worn pieces (#2965).

        Apostate's coverage ruling: recipe-crafted modifiers count ONCE per
        distinct piece (a 3-slot gown is one piece, not three), while ACCENTS
        extend and multiply per visible slot the piece covers — the statement
        scales with the canvas it commands. Fully concealed pieces contribute
        nothing here (social-facing); a Reveal restores them.
        """
        return sum(value for _piece, value in self.crafted_modifier_by_piece(target))

    def crafted_modifier_by_piece(self, target: ModifierTarget) -> list[tuple[ItemInstance, int]]:
        """Each worn piece's crafted modifier value for ``target``, nonzero only (#4628).

        The terms of ``crafted_modifier_total``, kept per piece so the check seam can
        emit one contribution per worn item and taper them as a pile. What the outfit's
        acclaim adds to an accent is added once, to the piece with the strongest one (#6160).
        """
        visibility = self._worn_visibility()
        pieces: list[tuple[ItemInstance, int]] = []
        best_accent, best_index = 0, 0
        seen: set[int] = set()
        for equipped in self._equipped:
            instance = equipped.item_instance
            if instance.pk in seen:
                continue
            seen.add(instance.pk)
            visible_slots = visibility.visible_slot_counts.get(instance.pk, 0)
            if visible_slots == 0:
                continue
            value = instance.crafted_recipe_modifier_value(target)
            accent = instance.accent_modifier_value(target) * visible_slots
            value += accent
            if accent > best_accent and self.outfit_accent_bonus_on(instance):
                best_accent, best_index = accent, len(pieces)
            pieces.append((instance, value))
        if best_accent:
            instance, value = pieces[best_index]
            pieces[best_index] = (instance, value + self.outfit_accent_bonus_on(instance))
        return [(instance, value) for instance, value in pieces if value]

    def outfit_in_effect(self) -> Outfit | None:
        """The outfit the character is wearing, if enough of it is on and in sight (#6160)."""
        from world.items.services.outfit_acclaim import outfit_in_effect  # noqa: PLC0415

        if not self._outfit_known:
            self._outfit = outfit_in_effect(self._character.pk, self._worn_visibility())
            self._outfit_known = True
        return self._outfit

    def outfit_accent_bonus_on(self, piece: ItemInstance) -> int:
        """What the worn outfit's acclaim adds to an accent on ``piece``, one of its own (#6160)."""
        from world.items.services.outfit_acclaim import (  # noqa: PLC0415
            accent_bonus_for,
            saved_piece_pks,
        )

        outfit = self.outfit_in_effect()
        if outfit is None or piece.pk not in saved_piece_pks(outfit):
            return 0
        if not self._worn_visibility().visible_slot_counts.get(piece.pk):
            return 0
        return accent_bonus_for(outfit.acclaim)

    def crafted_modifier_target_ids(self) -> set[int]:
        """Every target a worn piece's recipe outcomes or accents name (#5206).

        A superset of the targets ``crafted_modifier_by_piece`` gives a value on (it also
        drops a fully concealed piece), read from the cached rows with no query, so a
        caller listing every bonus asks only these targets.
        """
        target_ids: set[int] = set()
        for piece in self._worn_pieces():
            for crafted in piece.cached_crafted_recipes:
                target_ids.update(
                    outcome.target_id for outcome in crafted.recipe.cached_modifier_outcomes
                )
            target_ids.update(accent.target_id for accent in piece.cached_item_accents)
        return target_ids

    def _worn_visibility(self) -> WornVisibility:
        """Memoized visibility over the current equipment snapshot (#2965)."""
        from world.items.services.visibility import compute_worn_visibility  # noqa: PLC0415

        if self._visibility is None:
            self._visibility = compute_worn_visibility(self._equipped)
        return self._visibility

    def invalidate(self) -> None:
        self._cached = None
        self._forget_worn()

    def _forget_worn(self) -> None:
        self._visibility = None
        self._outfit = None
        self._outfit_known = False


class CharacterCarriedItemsHandler:
    """Cached handler for items located on (carried by) a character.

    "Carried" = ``ItemInstance`` rows whose ``game_object.location`` is
    the character — i.e., the character's inventory contents, including
    equipped items (an equipped item's game_object is also located on
    the wearer).

    Mutators (pick up / drop / give / transfer, and putting an item in or taking it out
    of a container) must call ``character.carried_items.invalidate()`` so the next read
    re-fetches.

    ``everything()`` adds what is inside the containers she carries, bags in bags
    included (#4445): carrying an item in her pack is enough for it to give a capability.
    """

    def __init__(self, character: ObjectDB) -> None:
        self._character = character
        self._cached: list[ItemInstance] | None = None
        self._everything: list[ItemInstance] | None = None

    @property
    def _items(self) -> list[ItemInstance]:
        if self._cached is None:
            from world.items.market.models import MarketSale  # noqa: PLC0415
            from world.items.models import (  # noqa: PLC0415
                ItemFacet,
                ItemInstance,
                ItemLineage,
                Keepsake,
                disguise_kit_prefetch,
                materials_and_gems_prefetch,
            )
            from world.societies.models import LegendEntry  # noqa: PLC0415

            qs = (
                ItemInstance.objects.filter(game_object__db_location=self._character)
                .select_related(
                    "template",
                    "quality_tier",
                    "game_object",
                    "image",
                    "template__image",
                    "currency_instrument",
                    "gem_instance_details",
                    "dedicated_to_persona",
                )
                .prefetch_related(
                    # Examine's credits (#4512): who did facet work, and what it was
                    # worked from.
                    Prefetch(
                        "market_sales",
                        queryset=MarketSale.objects.filter(kind=MarketSale.SaleKind.SERVICE)
                        .select_related("seller_persona")
                        .order_by("occurred_at", "pk"),
                        to_attr="cached_service_sales",
                    ),
                    Prefetch(
                        "lineage",
                        queryset=ItemLineage.objects.select_related("source_item"),
                        to_attr="cached_lineage",
                    ),
                    # What the piece is made of and set with (#6158).
                    *materials_and_gems_prefetch(),
                    # Whether the item row offers Use for a disguise kit (#5403).
                    disguise_kit_prefetch("template"),
                    # What the piece carries (#5125), read by the item API row.
                    "item_substances__substance",  # noqa: PREFETCH_STRING - read through .all(), no to_attr
                    Prefetch(
                        "item_facets",
                        queryset=ItemFacet.attached().select_related(
                            "facet",
                            "attachment_quality_tier",
                        ),
                        to_attr="cached_item_facets",
                    ),
                    # Examine's trophy line and a shown keepsake (#4530).
                    Prefetch(
                        "legend_deeds",
                        queryset=LegendEntry.objects.filter(is_active=True),
                        to_attr="cached_trophy_deeds",
                    ),
                    Prefetch(
                        "keepsakes",
                        queryset=Keepsake.objects.filter(shown_on_examine=True),
                        to_attr="cached_shown_keepsakes",
                    ),
                )
            )
            self._cached = list(qs)
        # A queryset or cascade delete calls no ``delete()``, but it nulls the pk of each
        # identity-mapped row it removes: drop those, as ``PrunedCachedProperty`` does (#5403).
        if not all(row.pk for row in self._cached):
            self._cached = [row for row in self._cached if row.pk]
            self._visibility = None
        return self._cached

    def __iter__(self) -> Iterator[ItemInstance]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def all(self) -> list[ItemInstance]:
        """Return a fresh list of cached items (safe to mutate)."""
        return list(self._items)

    def get(self, pk: int) -> ItemInstance | None:
        """Return the carried item with this pk, or None."""
        for item in self._items:
            if item.pk == pk:
                return item
        return None

    def everything(self) -> list[ItemInstance]:
        """Every item she carries: her inventory plus the contents of the containers in it,
        however deep (#4445). Cached with the inventory; one query per level of nesting
        below a carried container, none when she carries no container."""
        if self._everything is None:
            from world.items.models import ItemInstance  # noqa: PLC0415

            found = list(self._items)
            seen = {item.pk for item in found}
            frontier = [item.pk for item in found if item.template.is_container]
            while frontier:
                inner = [
                    item
                    for item in ItemInstance.objects.filter(
                        contained_in_id__in=frontier
                    ).select_related("template", "quality_tier", "game_object")
                    if item.pk not in seen
                ]
                found.extend(inner)
                seen.update(item.pk for item in inner)
                frontier = [item.pk for item in inner if item.template.is_container]
            self._everything = found
        # A deleted row loses its pk; one taken into custody from a bag (an org vault)
        # loses its game object. Neither is carried any more.
        if not all(row.pk and row.game_object_id for row in self._everything):
            self._everything = [row for row in self._everything if row.pk and row.game_object_id]
        return list(self._everything)

    def invalidate(self) -> None:
        self._cached = None
        self._everything = None


class CharacterSheetOutfitsHandler:
    """Cached handler for a character_sheet's saved outfits.

    Walks ``CharacterSheet.outfits`` reverse relation once and caches
    the list with each outfit's slots prefetched. Mutators
    (save_outfit / delete_outfit / outfit slot edits) must call
    ``sheet.outfits.invalidate()``.
    """

    def __init__(self, sheet: CharacterSheet) -> None:
        self._sheet = sheet
        self._cached: list[Outfit] | None = None

    @property
    def _outfits(self) -> list[Outfit]:
        if self._cached is None:
            from world.items.models import (  # noqa: PLC0415
                Outfit,
                outfit_slots_prefetch,
                shown_pieces_prefetch,
            )

            qs = (
                Outfit.objects.filter(character_sheet=self._sheet)
                .select_related(
                    "character_sheet__showcase_state",
                    "wardrobe",
                    "wardrobe__template",
                )
                .prefetch_related(
                    outfit_slots_prefetch(),
                    shown_pieces_prefetch(),
                )
                .order_by("name")
            )
            self._cached = list(qs)
        # A queryset or cascade delete calls no ``delete()``, but it nulls the pk of each
        # identity-mapped row it removes: drop those, as ``PrunedCachedProperty`` does (#5403).
        if not all(row.pk for row in self._cached):
            self._cached = [row for row in self._cached if row.pk]
            self._visibility = None
        return self._cached

    def __iter__(self) -> Iterator[Outfit]:
        return iter(self._outfits)

    def __len__(self) -> int:
        return len(self._outfits)

    def all(self) -> list[Outfit]:
        """Return a fresh list of cached outfits (safe to mutate)."""
        return list(self._outfits)

    def get(self, pk: int) -> Outfit | None:
        """Return the outfit with this pk, or None."""
        for outfit in self._outfits:
            if outfit.pk == pk:
                return outfit
        return None

    def invalidate(self) -> None:
        self._cached = None


class CharacterMantleClearanceHandler:
    """Cached handler for a character's recorded mantle-level clearances.

    Walks the character's CharacterSheet ``mantle_clearances`` reverse relation
    once and caches the rows. ``max_cleared_level(mantle)`` reports the highest
    cleared level for a given mantle (0 if none). Mutators that record or grant
    clearances (``record_mantle_clearances`` / ``grant_mantle_clearance``) must
    call ``character.mantle_clearances.invalidate()`` so the next read
    re-fetches.
    """

    def __init__(self, character: Character) -> None:
        self._character = character
        self._cached: list[MantleLevelClearance] | None = None

    @property
    def _clearances(self) -> list[MantleLevelClearance]:
        if self._cached is None:
            from world.items.models import MantleLevelClearance  # noqa: PLC0415

            sheet = self._character.sheet_data
            qs = (
                MantleLevelClearance.objects.filter(character_sheet=sheet)
                .select_related("mantle")
                .order_by("mantle_id", "level")
            )
            self._cached = list(qs)
        # A queryset or cascade delete calls no ``delete()``, but it nulls the pk of each
        # identity-mapped row it removes: drop those, as ``PrunedCachedProperty`` does (#5403).
        if not all(row.pk for row in self._cached):
            self._cached = [row for row in self._cached if row.pk]
            self._visibility = None
        return self._cached

    def __iter__(self) -> Iterator[MantleLevelClearance]:
        return iter(self._clearances)

    def max_cleared_level(self, mantle: Mantle) -> int:
        """Return the highest cleared level for ``mantle``, or 0 if none."""
        levels = [c.level for c in self._clearances if c.mantle_id == mantle.pk]
        return max(levels, default=0)

    def invalidate(self) -> None:
        self._cached = None
