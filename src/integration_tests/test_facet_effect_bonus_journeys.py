"""Journeys for a gear facet's bonus to a maneuver effect (#4815, slice 4 of #4783).

Hobb charges the bandit as in the charge journeys (``_ChargeField``): every check is forced to
Success, his technique is a trace of damage, and the bandit's lost health is almost all the
charge's own damage. The catalog's Charge damage is set to no points of its own, so the charge
deals only what a modifier adds. A modifier's points are worked into a hit the same way
whatever they are made of: each journey compares the charge with a modifier against a charge
whose catalog base holds the same points by itself, 0 points when the modifier gives nothing.

The owner ruled on 2026-11-01 that the facet itself names the effect it boosts, whatever the
thread's resonance. Staff give the Wolf facet "+2 Charge: damage" on the Facet admin page. It
counts while Hobb wears an item carrying Wolf and has a facet thread on Wolf, scaled like a
facet passive: amount (tenths of the lane's 10 a rung) x item quality x attachment quality x each
whole 10 levels of the thread. So at thread level 30 on plain quality the charge deals
2 x 3 = 6 points; on an item
of quality 2.00 with an attachment of 1.50 at thread level 10 it deals
2 x 2 x 1.5 x 1 = 6 points. Taking the item off, a thread on another facet, or no thread
at all adds no points.
"""

from __future__ import annotations

from decimal import Decimal

from django.urls import reverse

from integration_tests.test_charge_effect_journeys import TO_HIT, _ChargeField
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    ItemFacetFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    QualityTierFactory,
)
from world.items.models import EquippedItem
from world.magic.constants import TargetKind
from world.magic.factories import FacetFactory, ResonanceFactory, ThreadFactory
from world.magic.models import FacetEffectBonus
from world.mechanics.constants import MANEUVER_EFFECT_CATEGORY_NAME, ManeuverEffectKey
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.maneuver_effects import get_maneuver_effect
from world.mechanics.models import ModifierCategory
from world.seeds.modifier_values import seed_pool_and_cap_lanes

BONUS = 2
BONUS_POINTS_AT_LEVEL_30 = BONUS * 3


class _WolfFangField(_ChargeField):
    """Hobb, the bandit, a Wolf and a Silk facet, and a Charge damage target."""

    def setUp(self) -> None:
        super().setUp()
        seed_pool_and_cap_lanes()
        self.wolf = FacetFactory(name="Wolf")
        self.silk = FacetFactory(name="Silk")
        self.charge_damage = ModifierTargetFactory(
            category=ModifierCategory.objects.get(name=MANEUVER_EFFECT_CATEGORY_NAME),
            name="Charge: damage",
            scope_maneuver_effect=get_maneuver_effect(ManeuverEffectKey.CHARGE_DAMAGE),
        )
        # The catalog's to-hit is a flat 10 points, and its damage holds no points of its own.
        row = get_maneuver_effect(ManeuverEffectKey.CHARGE_TO_HIT)
        row.size = None
        row.base_value = TO_HIT
        row.save()
        self.set_flat_charge_damage(0)

    def damage_of_flat_points(self, points: int) -> int:
        """The damage a charge deals when its catalog base alone holds ``points``.

        The round after is opened and the base put back to 0, so the next charge in the
        journey deals only what a modifier adds.
        """
        self.set_flat_charge_damage(points)
        _to_hit, damage = self.charge_and_resolve()
        self.next_round()
        self.set_flat_charge_damage(0)
        return damage

    def wear(
        self,
        facet,
        *,
        item_quality="1.00",
        attachment_quality="1.00",
        layer=EquipmentLayer.OUTER,
    ) -> EquippedItem:
        """Hobb puts on a garment carrying ``facet``."""
        cloak = ItemInstanceFactory(
            template=ItemTemplateFactory(facet_capacity=1),
            quality_tier=QualityTierFactory(stat_multiplier=Decimal(item_quality)),
        )
        ItemFacetFactory(
            item_instance=cloak,
            facet=facet,
            attachment_quality_tier=QualityTierFactory(stat_multiplier=Decimal(attachment_quality)),
        )
        worn = EquippedItem.objects.create(
            character=self.sheet,
            item_instance=cloak,
            body_region=BodyRegion.TORSO,
            equipment_layer=layer,
        )
        self.hobb.equipped_items.invalidate()
        return worn

    def thread_on(self, facet, *, level: int) -> None:
        """Hobb weaves a facet thread on ``facet`` at thread ``level``."""
        ThreadFactory(
            owner=self.sheet,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.FACET,
            target_facet=facet,
            target_trait=None,
            level=level,
        )
        self.hobb.threads.invalidate()


class AFacetBoostsTheChargeItNames(_WolfFangField):
    def setUp(self) -> None:
        super().setUp()
        FacetEffectBonus.objects.create(
            facet=self.wolf, target=self.charge_damage, amount_tenths=BONUS
        )

    def test_a_worn_threaded_wolf_fang_adds_its_bonus_per_10_levels(self) -> None:
        nothing = self.damage_of_flat_points(0)
        six_points = self.damage_of_flat_points(BONUS_POINTS_AT_LEVEL_30)
        self.wear(self.wolf)
        self.thread_on(self.wolf, level=30)

        _to_hit, damage = self.charge_and_resolve()

        self.assertGreater(six_points, nothing, "the bonus is worth a visible amount")
        self.assertEqual(damage, six_points)

    def test_item_and_attachment_quality_scale_the_bonus(self) -> None:
        nothing = self.damage_of_flat_points(0)
        six_points = self.damage_of_flat_points(6)  # 2 x 2.00 x 1.50 x 1
        self.wear(self.wolf, item_quality="2.00", attachment_quality="1.50")
        self.thread_on(self.wolf, level=10)

        _to_hit, damage = self.charge_and_resolve()

        self.assertGreater(six_points, nothing)
        self.assertEqual(damage, six_points)

    def test_taking_the_item_off_ends_the_bonus(self) -> None:
        nothing = self.damage_of_flat_points(0)
        worn = self.wear(self.wolf)
        self.thread_on(self.wolf, level=30)
        worn.delete()
        self.hobb.equipped_items.invalidate()

        _to_hit, damage = self.charge_and_resolve()

        self.assertEqual(damage, nothing)

    def test_a_thread_on_another_facet_gives_nothing(self) -> None:
        # He wears Wolf, but his thread is on Silk, and Silk boosts nothing.
        nothing = self.damage_of_flat_points(0)
        self.wear(self.wolf)
        self.wear(self.silk, layer=EquipmentLayer.BASE)
        self.thread_on(self.silk, level=30)

        _to_hit, damage = self.charge_and_resolve()

        self.assertEqual(damage, nothing)

    def test_a_worn_wolf_fang_with_no_thread_gives_nothing(self) -> None:
        nothing = self.damage_of_flat_points(0)
        self.wear(self.wolf)

        _to_hit, damage = self.charge_and_resolve()

        self.assertEqual(damage, nothing)


class StaffAuthorTheBonusOnTheFacetPage(_WolfFangField):
    def setUp(self) -> None:
        super().setUp()
        self.sign_in_staff()

    def post_wolf(self, target_pk: int, amount: str):
        return self.client.post(
            reverse("admin:arxii_facet_change", args=[self.wolf.pk]),
            {
                "name": "Wolf",
                "description": "",
                "aliases-TOTAL_FORMS": "0",
                "aliases-INITIAL_FORMS": "0",
                "effect_bonuses-TOTAL_FORMS": "1",
                "effect_bonuses-INITIAL_FORMS": "0",
                "effect_bonuses-0-target": str(target_pk),
                "effect_bonuses-0-amount_tenths": amount,
            },
        )

    def test_a_bonus_saved_on_the_facet_page_reaches_the_charge(self) -> None:
        response = self.post_wolf(self.charge_damage.pk, str(BONUS))
        self.assertEqual(response.status_code, 302, response.content)
        saved = FacetEffectBonus.objects.get(facet=self.wolf)
        self.assertEqual((saved.target_id, saved.amount_tenths), (self.charge_damage.pk, BONUS))

        nothing = self.damage_of_flat_points(0)
        four_points = self.damage_of_flat_points(BONUS * 2)
        self.wear(self.wolf)
        self.thread_on(self.wolf, level=20)
        _to_hit, damage = self.charge_and_resolve()

        self.assertGreater(four_points, nothing)
        self.assertEqual(damage, four_points)

    def test_the_facet_page_refuses_a_target_that_is_not_a_maneuver_effect(self) -> None:
        strength = ModifierTargetFactory(
            category=ModifierCategoryFactory(name="stat"), name="strength"
        )

        response = self.post_wolf(strength.pk, str(BONUS))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Select a valid choice")
        self.assertFalse(FacetEffectBonus.objects.exists())

    def test_the_facet_page_refuses_the_same_effect_twice(self) -> None:
        response = self.client.post(
            reverse("admin:arxii_facet_change", args=[self.wolf.pk]),
            {
                "name": "Wolf",
                "description": "",
                "aliases-TOTAL_FORMS": "0",
                "aliases-INITIAL_FORMS": "0",
                "effect_bonuses-TOTAL_FORMS": "2",
                "effect_bonuses-INITIAL_FORMS": "0",
                "effect_bonuses-0-target": str(self.charge_damage.pk),
                "effect_bonuses-0-amount_tenths": "2",
                "effect_bonuses-1-target": str(self.charge_damage.pk),
                "effect_bonuses-1-amount_tenths": "3",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "is already on another row.")
        self.assertNotContains(response, "Please correct the duplicate data")
        self.assertFalse(FacetEffectBonus.objects.exists())

    def test_the_facet_page_refuses_a_bonus_of_nothing(self) -> None:
        response = self.post_wolf(self.charge_damage.pk, "0")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A bonus of 0 adds nothing.")
        self.assertFalse(FacetEffectBonus.objects.exists())
