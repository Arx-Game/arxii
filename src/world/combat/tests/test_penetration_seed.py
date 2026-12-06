"""Tests for the penetration production-seed wiring (#767).

Covers the seed-side surfaces: trait composition on the penetration
CheckType, the penetration ModifierTarget (check-scoped via
target_check_type), and idempotency of every wire function.
"""

from decimal import Decimal

from django.test import TestCase, override_settings

from world.checks.models import CheckTypeTrait
from world.combat.constants import PENETRATION_CHECK_TYPE_NAME
from world.combat.factories import (
    wire_penetration_check_type,
    wire_penetration_modifier_target,
)
from world.mechanics.constants import CHECK_CATEGORY_NAME
from world.mechanics.models import ModifierTarget


@override_settings(SEED_SAMPLE_CONTENT=True)  # wire_penetration_check_type gates on #2698
class WirePenetrationCheckTypeTraitTests(TestCase):
    """wire_penetration_check_type() authors trait composition (#767)."""

    def setUp(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()

    def test_authors_willpower_intellect_and_skill_weights(self) -> None:
        from world.seeds.combat_checks import ensure_melee_combat_skill

        ensure_melee_combat_skill()  # the skill-leg dependency
        check_type = wire_penetration_check_type()
        weights = {
            ctt.trait.name: ctt.weight
            for ctt in CheckTypeTrait.objects.filter(check_type=check_type)
        }
        self.assertEqual(weights["willpower"], Decimal("1.00"))
        self.assertEqual(weights["intellect"], Decimal("0.50"))
        self.assertEqual(weights["Melee Combat"], Decimal("0.50"))

    def test_reseed_preserves_a_staff_tuned_weight(self) -> None:
        """#2698 Part 1 — wire_penetration_check_type() no longer wipes and
        rewrites the composition on each run (that reverted authored/staff-
        tuned weights on every Big Button press); get_or_create/
        authored_or_sample converge instead, so a staff-edited weight
        survives a reseed."""
        from world.seeds.combat_checks import ensure_melee_combat_skill

        ensure_melee_combat_skill()
        check_type = wire_penetration_check_type()
        row = CheckTypeTrait.objects.get(check_type=check_type, trait__name="willpower")
        row.weight = Decimal("2.00")
        row.save()

        wire_penetration_check_type()

        self.assertEqual(CheckTypeTrait.objects.filter(check_type=check_type).count(), 3)
        refreshed = CheckTypeTrait.objects.get(check_type=check_type, trait__name="willpower")
        self.assertEqual(refreshed.weight, Decimal("2.00"))


@override_settings(SEED_SAMPLE_CONTENT=True)
class WirePenetrationModifierTargetTests(TestCase):
    """wire_penetration_modifier_target() seeds the check-scoped target (#767).

    mechanics.ModifierCategory/ModifierTarget are content-repo-owned (#2698);
    wire_penetration_modifier_target() only invents them under
    SEED_SAMPLE_CONTENT — this test needs the real row, so it opts in.
    """

    def setUp(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()

    def test_creates_target_linked_to_penetration_check_type(self) -> None:
        target = wire_penetration_modifier_target()
        self.assertEqual(target.name, PENETRATION_CHECK_TYPE_NAME)
        self.assertEqual(target.category.name, CHECK_CATEGORY_NAME)
        self.assertTrue(target.is_active)
        self.assertEqual(target.target_check_type.name, PENETRATION_CHECK_TYPE_NAME)
        # Reverse accessor used by collect_check_modifiers (Task 2).
        self.assertEqual(target.target_check_type.modifier_target, target)

    def test_idempotent(self) -> None:
        first = wire_penetration_modifier_target()
        second = wire_penetration_modifier_target()
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(ModifierTarget.objects.filter(name=PENETRATION_CHECK_TYPE_NAME).count(), 1)
