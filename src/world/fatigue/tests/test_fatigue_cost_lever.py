"""The fatigue cost levers (#4394, #5381): what an action's fatigue costs one character."""

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.distinctions.models import SocialFatiguePresenceRule
from world.fatigue.action_pipeline import execute_action_with_fatigue
from world.fatigue.constants import ActionCategory, EffortLevel, FatigueZone
from world.fatigue.models import FatiguePool
from world.fatigue.services import (
    apply_fatigue,
    fatigue_cost_for,
    get_fatigue_capacities,
    get_fatigue_capacity,
    get_fatigue_zone,
    get_or_create_fatigue_pool,
    others_present,
)
from world.fatigue.tests import setup_stat
from world.mechanics.constants import (
    FATIGUE_CAPACITY_CATEGORY_NAME,
    FATIGUE_COST_CATEGORY_NAME,
    FATIGUE_COST_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.quirks.tests.roll_setup import make_player, make_room
from world.roster.constants import NPCLoanStatus
from world.roster.factories import NPCLoanFactory, RosterEntryFactory
from world.traits.models import TraitCategory


class FatigueCostLeverTests(TestCase):
    def setUp(self) -> None:
        FatiguePool.flush_instance_cache()
        self.sheet = CharacterSheetFactory()
        character = self.sheet.character
        setup_stat(character, "stamina", 30, TraitCategory.PHYSICAL)
        setup_stat(character, "willpower", 20, TraitCategory.META)

    def _act(self, base: int = 10) -> int:
        result = execute_action_with_fatigue(
            self.sheet, ActionCategory.PHYSICAL, base, EffortLevel.MEDIUM
        )
        return result.fatigue_applied

    def test_without_a_lever_the_cost_is_the_base(self) -> None:
        assert self._act() == 10
        assert get_or_create_fatigue_pool(self.sheet).get_current("physical") == 10

    def test_a_tireless_row_pays_nine_of_ten(self) -> None:
        grant_lever(self.sheet, FATIGUE_COST_CATEGORY_NAME, FATIGUE_COST_TARGET_NAME, -10)
        assert self._act() == 9
        assert get_or_create_fatigue_pool(self.sheet).get_current("physical") == 9

    def test_an_action_is_never_free(self) -> None:
        grant_lever(self.sheet, FATIGUE_COST_CATEGORY_NAME, FATIGUE_COST_TARGET_NAME, -100)
        assert self._act() == 1


class FatigueCostByPoolTests(TestCase):
    """A lever for one pool beside the general one (#5381).

    Shy: "Social fatigue costs 50% more. Percentages add."
    """

    def setUp(self) -> None:
        FatiguePool.flush_instance_cache()
        self.sheet = CharacterSheetFactory()

    def _cost(self, category: str, base: int = 10) -> int:
        return fatigue_cost_for(self.sheet, category, base, EffortLevel.MEDIUM)

    def test_with_nothing_authored_every_pool_pays_the_base(self) -> None:
        for category in ActionCategory:
            assert self._cost(category) == 10

    def test_shy_pays_half_again_for_social_fatigue_only(self) -> None:
        grant_lever(self.sheet, FATIGUE_COST_CATEGORY_NAME, ActionCategory.SOCIAL, 50)

        assert self._cost(ActionCategory.SOCIAL) == 15
        assert self._cost(ActionCategory.PHYSICAL) == 10
        assert self._cost(ActionCategory.MENTAL) == 10

    def test_the_general_lever_reaches_every_pool(self) -> None:
        grant_lever(self.sheet, FATIGUE_COST_CATEGORY_NAME, FATIGUE_COST_TARGET_NAME, -10)

        for category in ActionCategory:
            assert self._cost(category) == 9

    def test_the_pools_lever_adds_to_the_general_one(self) -> None:
        """Shy's +50 on social and a general -10 make +40: 14 of 10."""
        grant_lever(self.sheet, FATIGUE_COST_CATEGORY_NAME, ActionCategory.SOCIAL, 50)
        grant_lever(self.sheet, FATIGUE_COST_CATEGORY_NAME, FATIGUE_COST_TARGET_NAME, -10)

        assert self._cost(ActionCategory.SOCIAL) == 14
        assert self._cost(ActionCategory.MENTAL) == 9

    def test_the_charge_is_the_cost(self) -> None:
        grant_lever(self.sheet, FATIGUE_COST_CATEGORY_NAME, ActionCategory.SOCIAL, 50)

        assert apply_fatigue(self.sheet, ActionCategory.SOCIAL, 10, EffortLevel.MEDIUM) == 15
        assert get_or_create_fatigue_pool(self.sheet).get_current("social") == 15


class SocialFatiguePresenceTests(TestCase):
    """Who else is present changes what social fatigue costs (#5381).

    The card rows: Extrovert, "Social fatigue costs 10% less for each other character
    present, up to 90%." Introvert, "Social fatigue costs 50% less with nobody else or one
    other present, 40% less with two, 30% with three, 20% with four, 10% with five, and
    nothing beyond." Shy, "Social fatigue costs 50% more. Percentages add, so Shy and a 50%
    cut cancel." Present: "every other character in the room that has a sheet and is being
    played by someone at that moment. An NPC a GM is playing counts."

    A base cost of 100 at medium effort makes each percent a whole number of points.
    """

    def setUp(self) -> None:
        FatiguePool.flush_instance_cache()
        self.room = make_room("The Gilded Hall")
        self.kathryn = make_player("Kathryn", room=self.room)
        self.sheet = self.kathryn.sheet_data

    def _hold(self, name: str, **rule: int) -> None:
        """Give Kathryn a card with a presence rule."""
        card = DistinctionFactory(name=name)
        CharacterDistinctionFactory(character=self.sheet, distinction=card)
        SocialFatiguePresenceRule.objects.create(distinction=card, **rule)

    def extrovert(self) -> None:
        self._hold(
            "Extrovert", percent_alone=0, percent_per_other=-10, least_percent=-90, most_percent=0
        )

    def introvert(self) -> None:
        self._hold(
            "Introvert", percent_alone=-60, percent_per_other=10, least_percent=-50, most_percent=0
        )

    def shy(self) -> None:
        grant_lever(self.sheet, FATIGUE_COST_CATEGORY_NAME, ActionCategory.SOCIAL, 50)

    def join(self, count: int) -> None:
        for number in range(count):
            make_player(f"Guest {number}", room=self.room)

    def _social(self) -> int:
        return fatigue_cost_for(self.sheet, ActionCategory.SOCIAL, 100, EffortLevel.MEDIUM)

    def test_with_no_card_the_room_changes_nothing(self) -> None:
        self.join(3)

        assert others_present(self.sheet) == 3
        assert self._social() == 100

    def test_an_extrovert_alone_pays_in_full(self) -> None:
        self.extrovert()

        assert self._social() == 100

    def test_an_extrovert_pays_ten_percent_less_for_each_other_present(self) -> None:
        self.extrovert()
        self.join(3)

        assert self._social() == 70

    def test_an_extrovert_never_pays_less_than_a_tenth(self) -> None:
        self.extrovert()
        self.join(12)

        assert self._social() == 10

    def test_an_introvert_pays_half_alone_and_with_one_other(self) -> None:
        self.introvert()

        assert self._social() == 50
        self.join(1)
        assert self._social() == 50

    def test_an_introvert_pays_ten_percent_more_of_it_for_each_other_past_one(self) -> None:
        self.introvert()
        self.join(2)
        assert self._social() == 60
        self.join(3)  # five others
        assert self._social() == 90

    def test_an_introvert_in_a_crowd_pays_in_full_and_never_more(self) -> None:
        self.introvert()
        self.join(9)

        assert self._social() == 100

    def test_shy_and_a_fifty_percent_cut_cancel(self) -> None:
        """Shy with Introvert, alone: +50 and -50."""
        self.shy()
        self.introvert()

        assert self._social() == 100

    def test_shy_and_an_extrovert_among_five_cancel(self) -> None:
        self.shy()
        self.extrovert()
        self.join(5)

        assert self._social() == 100

    def test_the_other_pools_do_not_read_the_room(self) -> None:
        self.extrovert()
        self.join(5)

        for category in (ActionCategory.PHYSICAL, ActionCategory.MENTAL):
            assert fatigue_cost_for(self.sheet, category, 100, EffortLevel.MEDIUM) == 100

    def test_a_character_nobody_plays_is_not_present(self) -> None:
        """A sheet with no player: an NPC standing in the room that no GM is playing."""
        self.extrovert()
        npc = CharacterFactory(db_key="Footman", location=self.room)
        CharacterSheetFactory(character=npc)

        assert others_present(self.sheet) == 0
        assert self._social() == 100

    def test_an_npc_a_gm_is_playing_is_present(self) -> None:
        """A lent NPC has no tenure of its own; its borrower plays it."""
        self.extrovert()
        npc = CharacterFactory(db_key="The Seneschal", location=self.room)
        CharacterSheetFactory(character=npc)
        entry = RosterEntryFactory(character_sheet__character=npc)
        NPCLoanFactory(roster_entry=entry, status=NPCLoanStatus.ACTIVE)

        assert others_present(self.sheet) == 1
        assert self._social() == 90

    def test_a_thing_with_no_sheet_is_not_present(self) -> None:
        self.extrovert()
        ObjectDBFactory(db_key="A vase of flowers", location=self.room)

        assert others_present(self.sheet) == 0

    def test_someone_in_another_room_is_not_present(self) -> None:
        self.extrovert()
        make_player("Elsewhere", room=make_room("The Kitchens"))

        assert self._social() == 100

    def test_a_cover_storys_card_is_not_read(self) -> None:
        card = DistinctionFactory(name="Extrovert")
        CharacterDistinctionFactory(character=self.sheet, distinction=card, is_cover=True)
        SocialFatiguePresenceRule.objects.create(
            distinction=card, percent_alone=0, percent_per_other=-10, least_percent=-90
        )
        self.join(3)

        assert self._social() == 100

    def test_the_action_charges_what_the_room_makes_it(self) -> None:
        self.extrovert()
        self.join(4)

        charged = apply_fatigue(self.sheet, ActionCategory.SOCIAL, 100, EffortLevel.MEDIUM)

        assert charged == 60
        assert get_or_create_fatigue_pool(self.sheet).get_current("social") == 60

    def test_an_action_is_never_free(self) -> None:
        """Extrovert at its most and a general cut past all of it still costs 1."""
        self.extrovert()
        grant_lever(self.sheet, FATIGUE_COST_CATEGORY_NAME, FATIGUE_COST_TARGET_NAME, -50)
        self.join(9)

        assert self._social() == 1


class FatigueCapacityLeverTests(TestCase):
    """A card may raise capacity (#5381 ruling 62): a flat lever for each pool."""

    def setUp(self) -> None:
        FatiguePool.flush_instance_cache()
        self.sheet = CharacterSheetFactory()
        character = self.sheet.character
        # stamina 3 and willpower 2 in stat points: 3 * 10 + 2 * 3 = 36.
        setup_stat(character, "stamina", 30, TraitCategory.PHYSICAL)
        setup_stat(character, "willpower", 20, TraitCategory.META)

    def test_a_card_adds_its_points_to_one_pool(self) -> None:
        grant_lever(self.sheet, FATIGUE_CAPACITY_CATEGORY_NAME, ActionCategory.PHYSICAL, 20)

        assert get_fatigue_capacity(self.sheet, ActionCategory.PHYSICAL) == 56
        # Willpower alone: 2 * 3, and no lever on this pool.
        assert get_fatigue_capacity(self.sheet, ActionCategory.SOCIAL) == 6

    def test_all_three_are_read_together(self) -> None:
        grant_lever(self.sheet, FATIGUE_CAPACITY_CATEGORY_NAME, ActionCategory.PHYSICAL, 20)
        grant_lever(self.sheet, FATIGUE_CAPACITY_CATEGORY_NAME, ActionCategory.MENTAL, 5)

        assert get_fatigue_capacities(self.sheet) == {"physical": 56, "social": 6, "mental": 11}

    def test_capacity_never_goes_below_zero(self) -> None:
        grant_lever(self.sheet, FATIGUE_CAPACITY_CATEGORY_NAME, ActionCategory.SOCIAL, -50)

        assert get_fatigue_capacity(self.sheet, ActionCategory.SOCIAL) == 0

    def test_the_zone_reads_the_raised_capacity(self) -> None:
        """20 of 36 is Strained; with 20 more capacity, 20 of 56 is Fresh."""
        pool = get_or_create_fatigue_pool(self.sheet)
        pool.physical_current = 20
        pool.save()
        assert get_fatigue_zone(self.sheet, ActionCategory.PHYSICAL) == FatigueZone.STRAINED

        grant_lever(self.sheet, FATIGUE_CAPACITY_CATEGORY_NAME, ActionCategory.PHYSICAL, 20)

        assert get_fatigue_zone(self.sheet, ActionCategory.PHYSICAL) == FatigueZone.FRESH
