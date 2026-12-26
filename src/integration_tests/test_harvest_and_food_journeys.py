"""Journeys for a domain's food (#5697): the harvest, the granary and what goes wrong.

The rules, from ``world/agriculture/services/collection.py`` and ``CmdHarvest``'s help: a
player standing where a field is gathers what it has grown into the domain's stores; the roll
and a full granary take their share; content staff author may refuse a harvest before it
happens, which leaves the food in the field, or make it harder, and may react to how it went
(#2218). The arithmetic is in ``fuzz/test_domain_food_properties.py``.
"""

from __future__ import annotations

from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import RoomProfileFactory
from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.factories import (
    FlowDefinitionFactory,
    FlowStepDefinitionFactory,
    TriggerDefinitionFactory,
    TriggerFactory,
)
from flows.models import Trigger
from integration_tests.harness import JourneyCase
from world.agriculture.models import CropType, FieldDetails, FoodStockpile
from world.agriculture.seeds import (
    ensure_field_granary_kinds,
    ensure_granary_kind,
    ensure_starter_crop_types,
)
from world.agriculture.services import field_production_tick
from world.areas.factories import AreaFactory
from world.checks.factories import CheckTypeFactory
from world.checks.gm_words import gm_word_difficulty
from world.checks.models import CheckType
from world.checks.test_helpers import force_check_outcome
from world.room_features.factories import RoomFeatureInstanceFactory
from world.scenes.action_constants import DifficultyChoice
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.services import create_domain
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder


class BringingInTheHarvest(JourneyCase):
    """Ysmay stands in the south field of Westrock Vale; the vale's granary is by the hall."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ensure_level_ladder()
        ensure_starter_crop_types()
        CheckTypeFactory(name="Food Collection")
        clean = CheckOutcomeFactory(name="Success", success_level=1)
        ruin = CheckOutcomeFactory(name="Catastrophe", success_level=-2)
        house = OrganizationFactory(name="House Westrock")
        area = AreaFactory()
        vale = create_domain(area=area, name="Westrock Vale", owner_org=house)
        field_room = cls.make_room("The South Field")
        hall = cls.make_room("Westrock Hall")
        field = RoomFeatureInstanceFactory(
            feature_kind=ensure_field_granary_kinds(),
            room_profile=RoomProfileFactory(objectdb=field_room, area=area),
            level=2,
        )
        RoomFeatureInstanceFactory(
            feature_kind=ensure_granary_kind(),
            room_profile=RoomProfileFactory(objectdb=hall, area=area),
            level=1,
        )
        FieldDetails.objects.create(
            feature_instance=field, crop_type=CropType.objects.get(name="Wheat")
        )
        built = {
            "clean": clean,
            "ruin": ruin,
            "house": house,
            "vale": vale,
            "field_room": field_room,
            "hall": hall,
            "field": field,
            "ysmay": cls.make_player("Ysmay", room=field_room),
            "hobb": cls.make_player("Hobb", room=hall),
        }
        cls.built = {name: (type(row), row.pk) for name, row in built.items()}
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        for name, (model, pk) in self.built.items():
            setattr(self, name, model.objects.get(pk=pk))

    def waiting(self) -> int:
        return FieldDetails.objects.get(feature_instance=self.field).uncollected_pool

    def grow(self, food: int) -> None:
        details = FieldDetails.objects.get(feature_instance=self.field)
        details.uncollected_pool = food
        details.save(update_fields=["uncollected_pool"])

    def stored(self) -> int:
        stockpile = FoodStockpile.objects.filter(domain=self.vale).first()
        return stockpile.stored if stockpile is not None else 0

    def calm(self) -> None:
        self.vale.unrest = 0
        self.vale.save(update_fields=["unrest"])

    def authored(self, event: str, *steps: tuple[str, dict], when: dict | None = None) -> Trigger:
        """Staff-authored content on the field: ``steps`` run when ``event`` happens there."""
        flow = FlowDefinitionFactory()
        parent = None
        for action, parameters in steps:
            step = FlowStepDefinitionFactory(
                flow=flow, parent_id=parent, action=action, parameters=parameters
            )
            parent = step.pk
        definition = TriggerDefinitionFactory(
            event_name=event, flow_definition=flow, base_filter_condition=when or {}
        )
        trigger = TriggerFactory(trigger_definition=definition, obj=self.field_room)
        self.field_room.trigger_handler.refresh()
        return trigger

    def test_what_the_field_grew_comes_home_until_the_granary_is_full(self) -> None:
        self.calm()
        self.assertIn(
            "There is nothing waiting to be collected.", self.telnet(self.ysmay, "harvest")
        )
        # A day at level 2 grows twice the wheat's base of 10.
        field_production_tick()
        self.assertEqual(self.waiting(), 20)

        with force_check_outcome(self.clean):
            told = self.telnet(self.ysmay, "harvest")

        self.assertIn("You collected 20 food.", told)
        self.assertEqual((self.waiting(), self.stored()), (0, 20))

        # The granary holds 100, so of the next 90 only 80 fit.
        self.grow(90)
        with force_check_outcome(self.clean):
            told = self.telnet(self.ysmay, "harvest")
        self.assertIn("You collected 80 food (10 lost because the granary is full", told)
        self.assertEqual((self.waiting(), self.stored()), (0, 100))

    def test_a_harvest_can_be_lost_on_the_road(self) -> None:
        self.grow(50)

        with force_check_outcome(self.ruin):
            told = self.telnet(self.ysmay, "harvest")

        self.assertIn("You gathered 50 food, but you lost all of it on the way back", told)
        self.assertEqual((self.waiting(), self.stored()), (0, 0))

    def test_with_no_food_check_written_a_harvest_brings_home_most_of_it(self) -> None:
        CheckType.objects.filter(name="Food Collection").delete()
        self.calm()
        self.grow(100)

        self.assertIn("You collected 85 food.", self.telnet(self.ysmay, "harvest"))

        self.assertEqual((self.waiting(), self.stored()), (0, 85))

    def test_there_must_be_a_field(self) -> None:
        self.grow(50)
        self.assertIn("There's no field here to collect from.", self.telnet(self.hobb, "harvest"))
        # A number that is no field is refused, even to someone standing in a field.
        missing = self.web(self.ysmay, "collect_food", field_instance_id=999999).detail
        self.assertEqual(
            (missing.success, missing.message), (False, "There's no field here to collect from.")
        )
        self.hobb.location = None
        self.hobb.save()
        nowhere = self.web(self.hobb, "collect_food").detail
        self.assertEqual(
            (nowhere.success, nowhere.message), (False, "You must be in a room to do that.")
        )
        self.assertEqual(self.waiting(), 50)

    def test_the_web_names_the_field_by_its_number(self) -> None:
        self.calm()
        self.grow(50)
        client = self.api(self.account_of(self.ysmay))
        named = {"field_instance_id": self.field.pk}
        in_the_field = self.ysmay.location
        self.ysmay.location = self.hall
        self.ysmay.save()
        away = client.post("/api/agriculture/collect/", named, format="json")
        self.assertEqual(away.status_code, 400, away.content)
        self.assertEqual(away.json()["detail"], "There's no field here to collect from.")
        self.assertEqual(self.waiting(), 50)

        self.ysmay.location = in_the_field
        self.ysmay.save()
        with force_check_outcome(self.clean):
            response = client.post("/api/agriculture/collect/", named, format="json")

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["detail"], "You collected 50 food.")
        self.assertEqual(response.json()["landed"], 50)
        self.assertEqual((self.waiting(), self.stored()), (0, 50))

    def test_authored_content_can_turn_the_gatherers_away(self) -> None:
        self.grow(50)
        self.authored(EventName.FOOD_PRE_COLLECT, (FlowActionChoices.CANCEL_EVENT, {}))

        told = self.telnet(self.ysmay, "harvest")

        self.assertIn("Something stopped you from collecting. The food stays in the field.", told)
        self.assertEqual((self.waiting(), self.stored()), (50, 0))

    def test_a_big_pool_and_authored_content_make_the_harvest_harder(self) -> None:
        self.grow(50)
        with force_check_outcome(self.clean) as plain:
            self.telnet(self.ysmay, "harvest")
        # With no scene the field is at level 1. A pool of 100 is one step past the first 50.
        normal = gm_word_difficulty(DifficultyChoice.NORMAL, 1)
        self.assertEqual(plain.target_difficulty, normal)
        self.grow(100)
        with force_check_outcome(self.clean) as heavy:
            self.telnet(self.ysmay, "harvest")
        self.assertEqual(heavy.target_difficulty, normal + 1)
        self.grow(100)
        self.authored(
            EventName.FOOD_PRE_COLLECT,
            (
                FlowActionChoices.MODIFY_PAYLOAD,
                {"field": "difficulty_modifier", "op": "set", "value": 10},
            ),
        )

        with force_check_outcome(self.clean) as harder:
            self.telnet(self.ysmay, "harvest")

        self.assertEqual(harder.target_difficulty, normal + 1 + 10)

    def test_authored_content_hears_how_the_harvest_went(self) -> None:
        any_harvest = self.authored(EventName.FOOD_COLLECTED)
        ambush = self.authored(
            EventName.FOOD_COLLECTED, when={"path": "catastrophe", "op": "==", "value": True}
        )
        heard = self.field_room.trigger_handler.fire_count

        for outcome in (self.clean, self.ruin):
            self.grow(50)
            with force_check_outcome(outcome):
                self.telnet(self.ysmay, "harvest")

        self.assertEqual((heard(any_harvest.pk), heard(ambush.pk)), (2, 1))

    def test_the_house_sends_food_to_another_domain(self) -> None:
        OrganizationMembershipFactory(
            organization=self.house, persona=self.ysmay.sheet_data.primary_persona, rank=1
        )
        eastmarch = create_domain(area=AreaFactory(), name="Eastmarch", owner_org=self.house)
        FoodStockpile.objects.create(domain=eastmarch, stored=500)

        self.assertIn(
            "'Eastmarch' not found.",
            self.telnet(self.hobb, "domain transfer Eastmarch to Westrock Vale amount=10"),
        )
        self.assertIn(
            "'amount' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "domain transfer Eastmarch to Westrock Vale amount=0"),
        )
        self.assertIn(
            "Eastmarch has only 500 food; cannot transfer 501.",
            self.telnet(self.ysmay, "domain transfer Eastmarch to Westrock Vale amount=501"),
        )
        self.assertIn(
            "Cannot transfer food to the same domain.",
            self.telnet(self.ysmay, "domain transfer Eastmarch to Eastmarch amount=10"),
        )
        ends = {"source_id": eastmarch.pk, "destination_id": self.vale.pk, "amount": 10}
        # Naming it by number does not help someone who does not run it (#5350).
        outsider = self.web(self.hobb, "transfer_food", **ends).detail
        self.assertEqual(
            (outsider.success, outsider.message), (False, f"'{eastmarch.pk}' not found.")
        )
        for end in ("source_id", "destination_id"):
            unknown = self.web(self.ysmay, "transfer_food", **{**ends, end: 999999}).detail
            self.assertEqual((unknown.success, unknown.message), (False, "'999999' not found."))
        self.assertEqual(self.stored(), 0)
        self.assertEqual(FoodStockpile.objects.get(domain=eastmarch).stored, 500)

        self.assertIn(
            "Transferred 60 food from Eastmarch to Westrock Vale.",
            self.telnet(self.ysmay, "domain transfer Eastmarch to Westrock Vale amount=60"),
        )
        # The vale's one granary level has room for 40 more.
        self.assertIn(
            "Transferred 40 food from Eastmarch to Westrock Vale. (10 lost because the granary "
            "is full",
            self.telnet(self.ysmay, "domain transfer Eastmarch to Westrock Vale amount=50"),
        )
        self.assertEqual(self.stored(), 100)
        self.assertEqual(FoodStockpile.objects.get(domain=eastmarch).stored, 390)
