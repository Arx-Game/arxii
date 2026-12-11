"""Journeys for carrying a tool that gives a capability (#4445).

The scene is #4154's townhouse landing: Ysmay, Wren and a hunter in a fight, a pool of
spilled lamp oil underfoot. Here Ysmay has no trait, technique or condition that gives her
anything; what she has is what she carries.

Staff author (names and numbers invented for the test):

- **Torch**: a kind of item whose template carries the property ``fire`` and gives the
  capability **Fire** 6. Setting off the oil now asks for Fire from a source marked ``fire``.
- **Crowbar**: a kind of item that gives nothing until staff add **force** 6 to it in admin.
  A **Stuck gate** on the landing offers "Pry the gate" to anyone with force.

Expected values come from the spec (#4445): carrying is enough, a bag's contents included
(ruling 3, inference 4); the roll record names the capability and the item, "Fire: Torch"
(the existing "<capability>: <source>" label); two of one kind count once at the better
value, quality multiplying it (inferences 7 and 8: Fine's multiplier 1.5 makes 6 into 9);
a staff edit reaches every carried item of that kind on the next read; a repeat read makes
no query; a condition that lowers a capability lowers what she carries in both oracles.
"""

from __future__ import annotations

from decimal import Decimal

from django.urls import reverse
from evennia import create_object

from actions.player_interface import get_player_actions
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import untouched_fields, untouched_post
from integration_tests.test_setting_off_volatile_objects_journeys import (
    BLAST,
    _OilOnTheLanding,
)
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition, get_effective_capability_value
from world.items.factories import (
    ItemCapabilityGrantFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    ItemTemplatePropertyFactory,
    QualityTierFactory,
)
from world.items.models import (
    ItemCapabilityGrant,
    ItemInstance,
    ItemTemplate,
    ItemWornCondition,
)
from world.mechanics.constants import CapabilitySourceType
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
    PropertyFactory,
)
from world.mechanics.models import ObjectProperty
from world.mechanics.services import get_capability_sources_for_character, item_capability_values
from world.traits.models import CharacterTraitValue

TORCH_FIRE = 6
CROWBAR_FORCE = 6
FINE_CROWBAR_FORCE = 9  # 6 x 1.5
FINE_TORCH_FIRE = 9  # 6 x Fine's 1.5
SOAKED = 2  # a condition that lowers Fire by 2
PRY = "Pry the gate"


class _ATorchInHerPack(_OilOnTheLanding):
    """The oil now asks for Fire from a fiery source; Ysmay's only fire is a carried torch."""

    def setUp(self) -> None:
        super().setUp()
        # #4154's scene gives her force through Strength; here she has nothing of her own.
        CharacterTraitValue.objects.filter(
            character=self.ysmay.sheet_data, trait=self.strength
        ).delete()
        self.fire = CapabilityTypeFactory(name="Fire", innate_baseline=0)
        self.fire_mark = PropertyFactory(name="fire")
        self.application.capability = self.fire
        self.application.required_effect_property = self.fire_mark
        self.application.save()

        self.torch_kind = ItemTemplateFactory(name="Torch")
        ItemTemplatePropertyFactory(item_template=self.torch_kind, property=self.fire_mark)
        ItemCapabilityGrantFactory(
            item_template=self.torch_kind, capability=self.fire, value=TORCH_FIRE
        )
        self.pack = self.in_hand(ItemTemplateFactory(name="Pack", is_container=True), "Pack")
        self.torch = self.in_hand(self.torch_kind, "Torch")
        self.telnet(self.ysmay, "put Torch in Pack")

        self.crowbar_kind = ItemTemplateFactory(name="Crowbar")
        self._author_the_gate()

    def in_hand(self, kind: ItemTemplate, name: str, *, owner=None, **fields) -> ItemInstance:
        """An item of ``kind`` in ``owner``'s inventory (Ysmay's when none is named)."""
        owner = owner or self.ysmay
        return ItemInstanceFactory(
            template=kind,
            game_object=ObjectDBFactory(db_key=name, location=owner),
            holder_character_sheet=owner.sheet_data,
            **fields,
        )

    def _author_the_gate(self) -> None:
        self.force_needed = PropertyFactory(name="Stuck shut")
        gate_template = ChallengeTemplateFactory(name="Stuck gate", severity_level=0)
        ChallengeTemplatePropertyFactory(
            challenge_template=gate_template, property=self.force_needed
        )
        pry = ApplicationFactory(
            name="Pry gate",
            capability=self.force,
            target_property=self.force_needed,
            default_template=gate_template,
        )
        ChallengeApproachFactory(
            challenge_template=gate_template,
            application=pry,
            check_type=self.set_off_check,
            display_name=PRY,
        )
        gate = create_object("typeclasses.objects.Object", key="Stuck gate", location=self.house)
        ObjectProperty.objects.create(object=gate, property=self.force_needed)

    def offered(self, character) -> list[str]:
        return [action.display_name for action in self.set_off_actions(character)]

    def can_pry(self, character) -> bool:
        return any(action.display_name == PRY for action in get_player_actions(character))

    def item_sources(self, character) -> list:
        return [
            source
            for source in get_capability_sources_for_character(character)
            if source.source_type == CapabilitySourceType.ITEM
        ]

    def roll_card_labels(self, character) -> list[str]:
        response = self.api(self.account_of(character)).get(
            "/api/checks/consequence-outcomes/",
            {"character": character.sheet_data.pk},
            HTTP_X_CHARACTER_ID=str(character.pk),
        )
        self.assertEqual(response.status_code, 200, response.content)
        return [line["label"] for row in response.json()["results"] for line in row["modifiers"]]


class SettingOffTheOilWithACarriedTorch(_ATorchInHerPack):
    def test_the_torch_in_her_pack_sets_off_the_oil_and_the_roll_names_it(self) -> None:
        self.assertEqual(self.offered(self.ysmay), ["Set off the oil"])

        result = self.set_off(self.ysmay)
        self.assertTrue(result.deferred)
        self.resolve_with(self.success)

        self.assertEqual(self.health_of(self.hunter), 100 - BLAST, "the hunter is caught")
        self.assertIn("Fire: Torch", self.roll_card_labels(self.ysmay))

    def test_by_typing(self) -> None:
        told = self.telnet(self.ysmay, "setoff Spilled lamp oil")

        self.assertIn("You ready your action for this round.", told)

    def test_without_the_torch_there_is_nothing_to_set_it_off_with(self) -> None:
        self.telnet(self.ysmay, "get Torch from Pack")
        self.assertEqual(self.offered(self.ysmay), ["Set off the oil"], "in her hand still")

        self.telnet(self.ysmay, "drop Torch")

        self.assertEqual(self.offered(self.ysmay), [])
        self.assertIn(
            "No available action sets off Spilled lamp oil.",
            self.telnet(self.ysmay, "setoff Spilled lamp oil"),
        )

    def test_dropping_the_pack_takes_the_torch_with_it(self) -> None:
        self.telnet(self.ysmay, "drop Pack")

        self.assertEqual(self.offered(self.ysmay), [])

    def test_a_brand_with_no_fire_in_it_does_not_reach_the_oil(self) -> None:
        self.telnet(self.ysmay, "get Torch from Pack")
        self.telnet(self.ysmay, "drop Torch")
        brand = ItemTemplateFactory(name="Wet brand")
        ItemCapabilityGrantFactory(item_template=brand, capability=self.fire, value=TORCH_FIRE)
        self.in_hand(brand, "Wet brand")

        self.assertEqual(self.offered(self.ysmay), [])

    def test_two_torches_count_once_at_the_better_ones_value(self) -> None:
        fine = QualityTierFactory(name="Fine", stat_multiplier=Decimal("1.5"))
        self.in_hand(self.torch_kind, "Fine Torch", quality_tier=fine, custom_name="Fine Torch")

        (source,) = self.item_sources(self.ysmay)

        self.assertEqual((source.source_name, source.value), ("Fine Torch", FINE_TORCH_FIRE))
        self.assertEqual(
            get_effective_capability_value(self.ysmay.sheet_data, self.fire), FINE_TORCH_FIRE
        )

    def test_a_soaking_lowers_her_torch_in_both_oracles(self) -> None:
        soaked = ConditionTemplateFactory(name="Soaked to the bone")
        ConditionCapabilityEffectFactory(condition=soaked, capability=self.fire, value=-SOAKED)
        apply_condition(self.ysmay, soaked)

        (source,) = self.item_sources(self.ysmay)

        self.assertEqual(source.value, TORCH_FIRE - SOAKED)
        self.assertEqual(
            get_effective_capability_value(self.ysmay.sheet_data, self.fire), TORCH_FIRE - SOAKED
        )

    def test_a_gm_puppet_with_no_sheet_still_has_an_action_list(self) -> None:
        puppet = create_object(
            "typeclasses.characters.Character", key="Narrator", location=self.house
        )

        self.assertEqual(get_capability_sources_for_character(puppet), [])
        self.assertIsInstance(get_player_actions(puppet), list)

    def test_a_repeat_read_of_what_she_carries_makes_no_query(self) -> None:
        self.assertEqual(item_capability_values(self.ysmay), {self.fire.pk: TORCH_FIRE})

        with self.assertNumQueries(0):
            again = item_capability_values(self.ysmay)

        self.assertEqual(again, {self.fire.pk: TORCH_FIRE})


class AStaffMemberGivesTheCrowbarForce(_ATorchInHerPack):
    """Ysmay carries a plain crowbar and Wren a Fine one; staff author force on the kind."""

    def setUp(self) -> None:
        super().setUp()
        self.crowbar = self.in_hand(self.crowbar_kind, "Crowbar")
        fine = QualityTierFactory(name="Fine crowbar quality", stat_multiplier=Decimal("1.5"))
        self.fine_crowbar = self.in_hand(
            self.crowbar_kind, "Fine Crowbar", owner=self.wren, quality_tier=fine
        )
        self.sign_in_staff()

    def post_a_row(self, url: str, model: type, fields: dict[str, str]) -> object:
        """Post an admin page with one row of ``model``'s inline added."""
        page = self.client.get(url)
        data = untouched_post(page)
        for inline in page.context["inline_admin_formsets"]:
            formset = inline.formset
            if formset.model is not model:
                continue
            index = len(formset.forms)
            data[f"{formset.prefix}-TOTAL_FORMS"] = str(index + 1)
            for name, field_value in untouched_fields(formset.empty_form).items():
                data[name.replace("__prefix__", str(index))] = field_value
            for name, field_value in fields.items():
                data[f"{formset.prefix}-{index}-{name}"] = field_value
        return self.client.post(url, data)

    def add_force_in_admin(self, value: str) -> object:
        """Post the crowbar kind's admin page with one "Capabilities it gives" row added."""
        url = reverse("admin:arxii_itemtemplate_change", args=[self.crowbar_kind.pk])
        return self.post_a_row(
            url, ItemCapabilityGrant, {"capability": str(self.force.pk), "value": value}
        )

    def test_the_gate_opens_to_every_crowbar_once_staff_say_so(self) -> None:
        self.assertFalse(self.can_pry(self.ysmay))
        self.assertFalse(self.can_pry(self.wren))
        self.assertEqual(get_effective_capability_value(self.ysmay.sheet_data, self.force), 0)

        saved = self.add_force_in_admin(str(CROWBAR_FORCE))

        self.assertEqual(saved.status_code, 302, saved.content[:800])
        self.assertTrue(self.can_pry(self.ysmay))
        self.assertTrue(self.can_pry(self.wren))
        self.assertEqual(
            get_effective_capability_value(self.ysmay.sheet_data, self.force), CROWBAR_FORCE
        )
        self.assertEqual(
            get_effective_capability_value(self.wren.sheet_data, self.force),
            FINE_CROWBAR_FORCE,
            "the finer crowbar gives more",
        )

    def test_a_value_of_nothing_is_refused(self) -> None:
        refused = self.add_force_in_admin("0")

        self.assertEqual(refused.status_code, 200)
        self.assertFalse(ItemCapabilityGrant.objects.filter(item_template=self.crowbar_kind))
        self.assertFalse(self.can_pry(self.ysmay))

    def test_one_crowbar_cannot_run_its_force_through_a_condition_it_does_not_give(self) -> None:
        unrelated = ConditionTemplateFactory(name="Steady grip")
        url = reverse("admin:arxii_iteminstance_change", args=[self.crowbar.pk])

        refused = self.post_a_row(
            url,
            ItemCapabilityGrant,
            {
                "capability": str(self.force.pk),
                "value": str(CROWBAR_FORCE),
                "while_condition": str(unrelated.pk),
            },
        )

        self.assertEqual(refused.status_code, 200)
        self.assertContains(refused, "This item does not put that condition on its wearer.")
        self.assertFalse(ItemCapabilityGrant.objects.filter(item_instance=self.crowbar))

    def test_a_crowbar_cannot_wear_a_condition_that_raises_a_capability(self) -> None:
        mighty = ConditionTemplateFactory(name="Mighty")
        ConditionCapabilityEffectFactory(condition=mighty, capability=self.force, value=3)
        url = reverse("admin:arxii_iteminstance_change", args=[self.crowbar.pk])

        refused = self.post_a_row(url, ItemWornCondition, {"condition": str(mighty.pk)})

        self.assertEqual(refused.status_code, 200)
        self.assertContains(
            refused, "This condition raises a capability. Put the capability on the item instead."
        )
        self.assertFalse(ItemWornCondition.objects.filter(item_instance=self.crowbar))
