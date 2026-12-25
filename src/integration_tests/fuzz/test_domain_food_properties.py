"""Fuzz: what a domain grows, gathers, sends and eats (#5697).

The rules, from the docstrings of ``world/agriculture/services`` and the help text of
``FoodConfig``, whose defaults these properties run against:

- Each day a field grows its crop's base yield, times the field's level, times the global
  scalar, into a pool that waits to be gathered.
- A harvest empties the pool whatever happens. The roll decides what share is brought home,
  unrest skims a percent of that share (up to 60, #2238), and what the granaries cannot hold
  is lost.
- A bigger waiting pool is harder to gather: each full 50 above the first 50 adds one point,
  up to 30 (#2218).
- Food sent to another domain leaves the first in full. What the second cannot store is lost.
- Each week a domain eats one food for each of its people. A fed week eases unrest by 2 and
  raises prosperity by 2 toward 50, never past it, and leaves a higher prosperity alone. A
  short week, or a domain with no stockpile at all, empties the store, adds 5 unrest and
  takes 5 prosperity (#2238).
- An army or a ship's crew is fed from the stockpiles of the domains behind it, each giving in
  proportion to what it holds. The ratio is the share of the need that was met; nobody to feed
  counts as fully fed (#2375, #2217).
"""

from __future__ import annotations

from unittest.mock import patch

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import RoomProfileFactory
from world.agriculture.models import CropType, FieldDetails, FoodStockpile, FoodTransfer
from world.agriculture.seeds import ensure_field_kind, ensure_granary_kind
from world.agriculture.services import (
    collect_field_food,
    domain_consumption_tick,
    field_production_tick,
    transfer_food,
)
from world.agriculture.services.collection import _pool_difficulty_bonus
from world.agriculture.services.production import get_food_config
from world.agriculture.services.provisioning import provision_army, provision_ship_leg
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.covenants.constants import BattleBinding, CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.covenants.services import set_engaged_membership
from world.room_features.factories import RoomFeatureInstanceFactory
from world.ships.factories import ShipDetailsFactory
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.models import Domain
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder
from world.travel.constants import TravelMode
from world.travel.factories import TravelHubFactory, TravelMethodFactory
from world.travel.models import Voyage

GRANARY_ROOM = 100  # food one granary level holds
MEMBER_FOOD = 10
CREW_FOOD = 5

# The share of the haul that comes home, by the roll's success level (the coin collection's
# bands, ``COLLECTION_BAND_PCTS``). Below the last band nothing comes home.
BANDS = {2: 110, 1: 100, 0: 85, -1: 35, -2: 0}


def _domain(organization, **fields: int) -> Domain:
    name = f"Vale {Domain.objects.count() + 1}"
    return Domain.objects.create(area=AreaFactory(), name=name, owner_org=organization, **fields)


def _field(*, pool: int, area=None, level: int = 1, base: int = 10):
    room = RoomProfileFactory(area=area)
    field = RoomFeatureInstanceFactory(
        feature_kind=ensure_field_kind(), room_profile=room, level=level
    )
    crop, _ = CropType.objects.get_or_create(name="Wheat", defaults={"base_production": base})
    FieldDetails.objects.create(feature_instance=field, crop_type=crop, uncollected_pool=pool)
    return field


def _granary(domain: Domain, level: int) -> None:
    RoomFeatureInstanceFactory(
        feature_kind=ensure_granary_kind(),
        room_profile=RoomProfileFactory(area=domain.area),
        level=level,
    )


def _stored(domain: Domain) -> int:
    return FoodStockpile.objects.get(domain=domain).stored


class GrowingAndGatheringProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ensure_level_ladder()
        CheckTypeFactory(name="Food Collection")
        flush_cache()

    @given(
        base=st.integers(1, 30),
        level=st.integers(1, 5),
        scalar=st.integers(0, 3),
        waiting=st.integers(0, 200),
        days=st.integers(1, 3),
    )
    @example(base=10, level=2, scalar=1, waiting=0, days=1)
    @settings(max_examples=25, deadline=None)
    def test_a_field_grows_base_times_level_times_scalar_each_day(
        self, base: int, level: int, scalar: int, waiting: int, days: int
    ) -> None:
        flush_cache()
        config = get_food_config()
        config.production_rate_multiplier = scalar
        config.save(update_fields=["production_rate_multiplier"])
        self.assertEqual(
            field_production_tick(), {"fields_processed": 0, "food_accrued": 0}
        )  # no field yet
        field = _field(pool=waiting, level=level, base=base)

        for _ in range(days):
            self.assertEqual(field_production_tick()["fields_processed"], 1)

        grown = FieldDetails.objects.get(feature_instance=field).uncollected_pool
        self.assertEqual(grown, waiting + days * base * level * scalar)

    @given(
        pool=st.integers(1, 400),
        success=st.sampled_from(sorted(BANDS)),
        unrest=st.integers(0, 100),
        granary=st.integers(0, 3),
        already=st.integers(0, 300),
        in_a_domain=st.booleans(),
    )
    @example(
        pool=100, success=1, unrest=0, granary=1, already=0, in_a_domain=True
    )  # a calm domain loses nothing
    @example(
        pool=100, success=1, unrest=40, granary=1, already=0, in_a_domain=True
    )  # 40 percent skimmed
    @example(
        pool=100, success=1, unrest=100, granary=1, already=0, in_a_domain=True
    )  # the skim stops at 60
    @example(
        pool=100, success=-2, unrest=0, granary=1, already=0, in_a_domain=True
    )  # nothing comes home
    # A field in no domain has nowhere to store what comes home.
    @example(pool=100, success=0, unrest=0, granary=1, already=0, in_a_domain=False)
    @settings(max_examples=30, deadline=None)
    def test_a_harvest_empties_the_field_and_lands_what_the_roll_and_unrest_leave(  # noqa: PLR0913
        self,
        pool: int,
        success: int,
        unrest: int,
        granary: int,
        already: int,
        in_a_domain: bool,
    ) -> None:
        flush_cache()
        domain = _domain(OrganizationFactory(), unrest=unrest)
        if granary:
            _granary(domain, granary)
        FoodStockpile.objects.create(domain=domain, stored=already)
        field = _field(pool=pool, area=domain.area if in_a_domain else None)
        collector = CharacterSheetFactory().character
        collector.location = field.room_profile.objectdb
        outcome = CheckOutcomeFactory(name=f"Band {success}", success_level=success)

        with force_check_outcome(outcome):
            result = collect_field_food(collector, field)

        brought = pool * BANDS[success] // 100
        kept = brought * (100 - min(60, unrest)) // 100 if in_a_domain else brought
        room = max(0, granary * GRANARY_ROOM - already) if in_a_domain else 0
        self.assertEqual(result.gathered, pool)
        self.assertEqual(FieldDetails.objects.get(feature_instance=field).uncollected_pool, 0)
        self.assertEqual((result.landed, result.overflow), (min(kept, room), max(0, kept - room)))
        self.assertEqual(result.catastrophe, success == min(BANDS))
        self.assertEqual(_stored(domain), already + min(kept, room))

    @given(steps=st.integers(0, 100), part=st.integers(0, 49))
    @example(steps=0, part=0)  # exactly 50 waiting
    @example(steps=0, part=49)
    @example(steps=1, part=0)
    @example(steps=2, part=0)  # 150 waiting
    @example(steps=30, part=0)
    @example(steps=31, part=0)  # one step past the cap
    @example(steps=99, part=0)  # 5000 waiting
    @settings(max_examples=25, deadline=None)
    def test_each_full_step_of_waiting_food_is_one_point_harder_up_to_thirty(
        self, steps: int, part: int
    ) -> None:
        flush_cache()
        field = _field(pool=50 + 50 * steps + part)
        self.assertEqual(_pool_difficulty_bonus(field), min(steps, 30))

    def test_a_pool_up_to_the_threshold_is_no_harder(self) -> None:
        field = _field(pool=0)
        for pool in (0, 1, 49, 50):
            with self.subTest(pool=pool):
                field.field_details.uncollected_pool = pool
                self.assertEqual(_pool_difficulty_bonus(field), 0)


class SendingFoodProperties(HypothesisTestCase):
    def test_a_transfer_that_cannot_be_made_moves_nothing(self) -> None:
        house = OrganizationFactory()
        source, target, bare = _domain(house), _domain(house), _domain(house)
        _granary(target, 2)
        for domain, stored in ((source, 99), (target, 50)):
            FoodStockpile.objects.create(domain=domain, stored=stored)

        for why, sender, receiver, amount in (
            ("one more than it holds", source, target, 100),
            ("to itself", source, source, 10),
            ("nothing", source, target, 0),
            ("less than nothing", source, target, -1),
            ("from a domain with no store", bare, target, 10),
        ):
            with self.subTest(why):
                with self.assertRaises(ValueError):
                    transfer_food(source_domain=sender, target_domain=receiver, amount=amount)
                self.assertEqual((_stored(source), _stored(target)), (99, 50))
                self.assertFalse(FoodTransfer.objects.exists())

    @given(
        held=st.one_of(st.none(), st.integers(0, 300)),
        waiting=st.one_of(st.none(), st.integers(0, 150)),
        amount=st.integers(-5, 320),
        granary=st.integers(0, 2),
        to_itself=st.booleans(),
    )
    @example(held=300, waiting=None, amount=100, granary=0, to_itself=False)  # nowhere to put it
    @example(held=300, waiting=50, amount=100, granary=2, to_itself=False)
    @example(held=100, waiting=50, amount=100, granary=2, to_itself=False)  # all it has
    @settings(max_examples=30, deadline=None)
    def test_food_leaves_in_full_and_lands_as_far_as_there_is_room(
        self,
        held: int | None,
        waiting: int | None,
        amount: int,
        granary: int,
        to_itself: bool,
    ) -> None:
        flush_cache()
        house = OrganizationFactory()
        source, target = _domain(house), _domain(house)
        if granary:
            _granary(target, granary)
        for domain, stored in ((source, held), (target, waiting)):
            if stored is not None:
                FoodStockpile.objects.create(domain=domain, stored=stored)
        destination = source if to_itself else target

        if to_itself or amount <= 0 or held is None or amount > held:
            with self.assertRaises(ValueError):
                transfer_food(source_domain=source, target_domain=destination, amount=amount)
            if held is not None:
                self.assertEqual(_stored(source), held)
            self.assertFalse(FoodTransfer.objects.exists())
            return

        result = transfer_food(source_domain=source, target_domain=destination, amount=amount)

        before = waiting or 0
        landed = min(amount, max(0, granary * GRANARY_ROOM - before))
        self.assertEqual((result.landed, result.overflow), (landed, amount - landed))
        self.assertFalse(result.cancelled)
        self.assertEqual(_stored(source), held - amount)
        self.assertEqual(_stored(target), before + landed)
        sent = FoodTransfer.objects.get()
        self.assertEqual(
            (sent.source_domain, sent.target_domain, sent.amount), (source, target, amount)
        )


class TheWeeklyMealProperties(HypothesisTestCase):
    @given(
        domains=st.lists(
            st.tuples(
                st.one_of(st.none(), st.integers(0, 250)),  # stored
                st.integers(1, 200),  # population
                st.integers(0, 100),  # unrest
                st.integers(0, 100),  # prosperity
            ),
            max_size=3,
        )
    )
    @example(domains=[])
    @example(domains=[(200, 100, 20, 40)])  # a fed week recovers
    @example(domains=[(200, 100, 20, 60)])  # and leaves a high prosperity alone
    @example(domains=[(200, 100, 1, 49)])  # stopping at 0 unrest and at 50 prosperity
    @example(domains=[(100, 100, 10, 50)])  # exactly enough is enough
    @example(domains=[(50, 100, 10, 50)])  # a short week empties the store
    @example(domains=[(None, 100, 10, 50)])  # and having no stockpile is a short week
    @example(domains=[(50, 100, 98, 3), (None, 100, 10, 50)])  # unrest stops at 100
    @settings(max_examples=30, deadline=None)
    def test_a_domain_eats_and_its_mood_follows(
        self, domains: list[tuple[int | None, int, int, int]]
    ) -> None:
        flush_cache()
        house = OrganizationFactory()
        rows = []
        for stored, population, unrest, prosperity in domains:
            domain = _domain(house, population=population, unrest=unrest, prosperity=prosperity)
            if stored is not None:
                FoodStockpile.objects.create(domain=domain, stored=stored)
            rows.append(domain)

        with patch("random.random", return_value=0.999):  # no crisis breaks out this week
            told = domain_consumption_tick()

        short = 0
        for domain, (stored, population, unrest, prosperity) in zip(rows, domains, strict=True):
            fed = stored is not None and stored >= population
            short += not fed
            if fed:
                mood = (
                    max(0, unrest - 2),
                    prosperity if prosperity >= 50 else min(50, prosperity + 2),
                )
            else:
                mood = (min(100, unrest + 5), max(0, prosperity - 5))
            domain.refresh_from_db()
            self.assertEqual((domain.unrest, domain.prosperity), mood)
            if stored is not None:
                self.assertEqual(_stored(domain), stored - population if fed else 0)
        self.assertEqual(told["domains_processed"], len(domains))
        self.assertEqual(told["shortages"], short)


class ProvisioningProperties(HypothesisTestCase):
    """Three domains at most: with four or more the rounded shares can miss by one (#5697)."""

    @staticmethod
    def _share_met(need: int, held: list[tuple[Domain, int]]) -> float:
        total = sum(stored for _domain_row, stored in held)
        return 1.0 if need == 0 else min(1.0, total / need)

    def _assert_taken(self, need: int, held: list[tuple[Domain, int]]) -> None:
        """The need is taken from the stores, each giving in proportion to what it holds."""
        total = sum(stored for _domain_row, stored in held)
        given = {domain.pk: stored - _stored(domain) for domain, stored in held}
        self.assertEqual(sum(given.values()), min(need, total))
        if need and total >= need:
            whole = all(need * stored % total == 0 for _domain_row, stored in held)
            for domain, stored in held:
                off_by = abs(given[domain.pk] - need * stored / total)
                self.assertLessEqual(off_by, 0 if whole else len(held))

    @given(
        engaged=st.integers(0, 3),
        stores=st.lists(st.one_of(st.none(), st.integers(0, 60)), max_size=3),
    )
    @example(engaged=3, stores=[100, 50])
    @example(engaged=3, stores=[5, 5])
    @example(engaged=1, stores=[100, 50, None])
    @example(engaged=1, stores=[])
    @example(engaged=0, stores=[100])
    @settings(max_examples=25, deadline=None)
    def test_an_army_is_fed_from_its_domains(self, engaged: int, stores: list[int | None]) -> None:
        flush_cache()
        order = OrganizationFactory()
        covenant = CovenantFactory(
            organization=order,
            covenant_type=CovenantType.BATTLE,
            battle_binding=BattleBinding.STANDING,
        )
        role = CovenantRoleFactory(covenant_type=CovenantType.BATTLE)
        for _ in range(engaged):
            membership = CharacterCovenantRoleFactory(
                character_sheet=CharacterSheetFactory(), covenant=covenant, covenant_role=role
            )
            set_engaged_membership(membership=membership)
        held = []
        for stored in stores:
            domain = _domain(order)
            if stored is not None:
                FoodStockpile.objects.create(domain=domain, stored=stored)
                held.append((domain, stored))

        ratio = provision_army(covenant)

        covenant.refresh_from_db()
        self.assertAlmostEqual(covenant.provisioning_ratio, ratio)
        need = engaged * MEMBER_FOOD
        self.assertAlmostEqual(ratio, self._share_met(need, held))
        self._assert_taken(need, held)

    @given(
        crew=st.integers(0, 12),
        houses=st.lists(
            st.tuples(st.booleans(), st.one_of(st.none(), st.integers(0, 80))), max_size=3
        ),
        owned=st.booleans(),
    )
    @example(crew=10, houses=[(True, 500)], owned=True)
    @example(crew=10, houses=[(True, 25)], owned=True)  # half of what they need
    @example(crew=0, houses=[(True, 500)], owned=True)  # nobody to feed
    @example(crew=10, houses=[], owned=True)  # an owner who belongs to no house
    @example(crew=10, houses=[(True, 500), (True, 100)], owned=True)
    @example(crew=10, houses=[(False, 500)], owned=True)  # a member who does not lead
    @example(crew=10, houses=[(True, 500)], owned=False)
    @example(crew=10, houses=[(True, None)], owned=True)  # a domain with no store at all
    @settings(max_examples=25, deadline=None)
    def test_a_crew_is_fed_by_the_houses_its_owner_leads(
        self, crew: int, houses: list[tuple[bool, int | None]], owned: bool
    ) -> None:
        flush_cache()
        owner = CharacterSheetFactory().primary_persona
        ship = ShipDetailsFactory(
            building__owner_persona=owner if owned else None, crew_capacity=crew
        )
        port, haven = (
            TravelHubFactory(name=name, travel_modes=[TravelMode.SEA.value])
            for name in ("Port", "Haven")
        )
        voyage = Voyage.objects.create(
            leader=owner,
            travel_method=TravelMethodFactory(travel_mode=TravelMode.SEA),
            origin_hub=port,
            destination_hub=haven,
            route_hubs=[port.pk, haven.pk],
            current_leg_index=0,
            status="in_transit",
            ship=ship,
        )
        held, refused = [], []
        for leads, stored in houses:
            house = OrganizationFactory()
            OrganizationMembershipFactory(organization=house, persona=owner, rank=1 if leads else 5)
            domain = _domain(house)
            if stored is None:
                continue
            FoodStockpile.objects.create(domain=domain, stored=stored)
            (held if leads and owned else refused).append((domain, stored))

        ratio = provision_ship_leg(voyage)

        voyage.refresh_from_db()
        self.assertAlmostEqual(voyage.provisioning_ratio, ratio)
        need = crew * CREW_FOOD
        self.assertAlmostEqual(ratio, self._share_met(need, held))
        self._assert_taken(need, held)
        for domain, stored in refused:
            self.assertEqual(_stored(domain), stored)
