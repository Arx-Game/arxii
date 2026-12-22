"""Query-count regression tests for the visible-worn endpoints + service.

These tests lock in the query counts for the visibility hot path. The
visibility computation reads from ``character.equipped_items`` (the cached
``CharacterEquipmentHandler``); once that handler has loaded for a given
character, subsequent calls run zero DB queries for items, slots, or facets.

If the counts here climb, the SharedMemoryModel identity-map discipline has
been broken somewhere — likely a new ``.filter()`` / ``.get()`` /
``.values()`` call that should have walked a cached relation instead. Pin
the count, document each query, and only relax it if the new query is
genuinely necessary.
"""

from __future__ import annotations

from django.test import TestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import (
    AccountFactory,
    CharacterFactory,
    ObjectDBFactory,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.items.models import EquippedItem
from world.items.services.appearance import visible_worn_items_for
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
)


class _SharedSetupMixin:
    """Common setup: account A plays char A in room A, account B plays char B in room A.

    Char A wears five items spanning two body regions and three layers, with
    one covering layer present so layer-hiding logic actually executes.
    """

    def setUp(self) -> None:
        self.room = ObjectDBFactory(
            db_key="QCTestRoom",
            db_typeclass_path="typeclasses.rooms.Room",
        )

        # Account A → character A (the worn-equipment target).
        self.account_a = AccountFactory(username="qc_account_a")
        self.character_a = CharacterFactory(db_key="QCCharA", location=self.room)
        self.character_a.db_account = self.account_a
        self.character_a.save()
        self.sheet_a = CharacterSheetFactory(character=self.character_a)
        self.entry_a = RosterEntryFactory(character_sheet=self.sheet_a)
        self.player_data_a = PlayerDataFactory(account=self.account_a)
        self.tenure_a = RosterTenureFactory(
            roster_entry=self.entry_a,
            player_data=self.player_data_a,
            end_date=None,
        )

        # Account B → character B (same-room observer).
        self.account_b = AccountFactory(username="qc_account_b")
        self.character_b = CharacterFactory(db_key="QCCharB", location=self.room)
        self.character_b.db_account = self.account_b
        self.character_b.save()
        self.sheet_b = CharacterSheetFactory(character=self.character_b)
        self.entry_b = RosterEntryFactory(character_sheet=self.sheet_b)
        self.player_data_b = PlayerDataFactory(account=self.account_b)
        self.tenure_b = RosterTenureFactory(
            roster_entry=self.entry_b,
            player_data=self.player_data_b,
            end_date=None,
        )

        # Five items on character A: three TORSO layers (one covering) + two
        # other regions. Multiple items per character ensures any per-row
        # query would multiply.
        self.items: list = []
        # #2985: the plain coat conceals the shirt by default; the accessory
        # scarf/ring never conceal beneath (adornments, not blankets).
        self._equip_item("QCShirt", BodyRegion.TORSO, EquipmentLayer.BASE)
        self._equip_item("QCCoat", BodyRegion.TORSO, EquipmentLayer.OVER)
        self._equip_item("QCScarf", BodyRegion.TORSO, EquipmentLayer.ACCESSORY)
        self._equip_item("QCBoots", BodyRegion.FEET, EquipmentLayer.BASE)
        self._equip_item("QCRing", BodyRegion.LEFT_FINGER, EquipmentLayer.ACCESSORY)

        self.client = APIClient()

    def _equip_item(
        self,
        name: str,
        region: str,
        layer: str,
    ) -> None:
        template = ItemTemplateFactory(name=name)
        TemplateSlotFactory(
            template=template,
            body_region=region,
            equipment_layer=layer,
        )
        item_obj = ObjectDBFactory(
            db_key=f"{name}_obj",
            db_typeclass_path="typeclasses.objects.Object",
        )
        item_obj.location = self.character_a
        item_obj.save()
        instance = ItemInstanceFactory(
            template=template,
            game_object=item_obj,
            holder_character_sheet=self.sheet_a,
        )
        EquippedItem.objects.create(
            character=self.character_a.sheet_data,
            item_instance=instance,
            body_region=region,
            equipment_layer=layer,
        )
        self.items.append(instance)


class VisibleWornServiceQueryCountTests(_SharedSetupMixin, TestCase):
    """The service should not run any queries when the handler is warm."""

    def test_service_runs_zero_queries_when_handler_warm(self) -> None:
        """``visible_worn_items_for`` reads from the cached
        ``character.equipped_items`` handler — once that handler has loaded
        (one DB roundtrip), the service runs zero queries for items, slots,
        or facets.
        """
        # Warm the handler explicitly, and the items' own condition rows, which the
        # concealment check reads once (#5403): the first call reads them.
        list(self.character_a.equipped_items)
        visible_worn_items_for(self.character_a)

        with self.assertNumQueries(0):
            result = visible_worn_items_for(self.character_a)
        self.assertGreater(len(result), 0)

    def test_service_first_call_loads_handler_once(self) -> None:
        """Cold call: the handler does its single load, then renders.

        Counts the queries the handler runs to fetch all five equipped
        items, their templates, quality tiers, item facets, item styles, and
        template slots in one go — then the service runs zero further queries.
        """
        # Use a fresh character so the handler is cold.
        cold_character = CharacterSheetFactory(character__db_key="QCColdChar").character
        cold_character.location = self.room
        # Equip one item to give the handler something to load.
        template = ItemTemplateFactory(name="QCColdShirt")
        TemplateSlotFactory(
            template=template,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )
        cold_obj = ObjectDBFactory(
            db_key="QCColdShirtObj",
            db_typeclass_path="typeclasses.objects.Object",
        )
        cold_obj.location = cold_character
        cold_obj.save()
        cold_instance = ItemInstanceFactory(template=template, game_object=cold_obj)
        EquippedItem.objects.create(
            character=cold_character.sheet_data,
            item_instance=cold_instance,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )

        # Cold load: 1 query for EquippedItem (with select_related on
        # item_instance + template + quality_tier) + 1 prefetch for facets
        # + 1 prefetch for item styles (#1150) + 1 prefetch for template
        # slots + 1 prefetch for crafted recipes (#1567) + 1 prefetch for
        # accents (#2878) = 6, + 1 for the condition rows of every worn item's game object,
        # which the concealment check reads once for all of them (#5403) = 7.
        with self.assertNumQueries(7):
            result = visible_worn_items_for(cold_character)
        self.assertEqual(len(result), 1)


class VisibleWornListEndpointQueryCountTests(_SharedSetupMixin, TestCase):
    """Lock in the query count for ``GET /api/items/visible-worn/?character=N``."""

    def test_same_room_observer_query_count(self) -> None:
        """Same-room observer pays for the session only.

        After warm-up, the endpoint runs one query: the session lookup. Target/observer
        ObjectDB lookups hit the identity map, equipment reads the warmed handler, and
        the wearer's concealment reads the wearer's cached conditions (#5403). A newly
        concealed wearer is still seen at once: a condition's save or delete drops the
        wearer's cached rows.
        """
        self.client.force_authenticate(user=self.account_b)
        url = f"/api/items/visible-worn/?character={self.character_a.pk}"
        header = {"X-Character-ID": str(self.character_b.pk)}
        self.client.get(url, headers=header)

        with self.assertNumQueries(1):
            response = self.client.get(url, headers=header)
        self.assertEqual(response.status_code, 200)


class VisibleItemDetailQueryCountTests(_SharedSetupMixin, TestCase):
    """Lock in the query count for ``GET /api/items/visible-item-detail/<id>/``.

    The detail ViewSet fetches the item directly with select_related, then
    revalidates current public worn-item scope through the typed resolver.
    Persona, perception, item liveness and equipment membership are checked on every
    request, from caches their writers clear (#5403): the warmed equipment handler and
    the cached conditions of the wearer and the item.
    """

    def test_same_room_detail_query_count(self) -> None:
        """Same-room observer fetching a visible item.

        After warm-up, the constant-cost queries are:

        1. Session lookup (DRF auth).
        2. ItemInstance fetch with select_related (template, quality_tier,
           game_object, image, template image, currency_instrument).
        3. ``can_steal`` (#1909): active RosterTenure lookup for the coat's
           owner sheet (``steal_permitted`` -> ``_active_tenure_for_sheet``).
        4. ``can_steal``: active RosterTenure lookup for the viewer/taker
           sheet (same helper, other side).
        5. ``can_steal``: read-only ``SocialConsentCategory`` lookup for the
           "theft" key. The missing category defaults to denial and short-circuits
           consent without a preference or whitelist query.

        The worn-item scope (the item is held, equipped, not concealed, and its wearer
        not concealed) reads the warmed equipment handler and cached conditions, and
        costs nothing (#5403).

        The observer ``ObjectDB.objects.get(pk=...)`` and the owner persona's
        ``Persona.objects.get(pk=...)`` hit the
        SharedMemoryModel identity map (warmed by prior GETs) and run no
        query. Layer visibility walks the warmed equipment handler; a concealed
        wearer, a moved item and a destroyed item are still refused, because each of
        those writes clears the cache it would otherwise be read from.
        """
        # Coat was equipped at TORSO/OVER — plain cuts conceal by default (#2985) —
        # it's the visible item for same-room observers.
        coat = next(item for item in self.items if item.template.name == "QCCoat")

        self.client.force_authenticate(user=self.account_b)
        url = f"/api/items/visible-item-detail/{coat.pk}/"
        header = {"X-Character-ID": str(self.character_b.pk)}
        # Warm-up call (loads session, equipment handlers for observable chars).
        self.client.get(url, headers=header)

        # Two detail reads plus three steal-consent reads; the worn scope is cached.
        # Missing theft category short-circuits consent; do not add a query.
        with self.assertNumQueries(5):
            response = self.client.get(url, headers=header)
        self.assertEqual(response.status_code, 200)
