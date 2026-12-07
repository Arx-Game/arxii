"""Tests for the flee production-seed wiring (#878).

Covers the seed-side surfaces: trait composition on the flee CheckType,
the flee ModifierTarget (check-scoped via target_check_type), FleeConfig
singleton wiring (pk=1, check_type, consequence_pool), five tier modifier
rows, the three starter pool consequences, and the PARTIAL-tier
success_level=0 assertion that upholds the threshold semantics relied
upon by _resolve_flee.
"""

from decimal import Decimal

from django.test import TestCase, override_settings

from world.checks.models import CheckTypeTrait
from world.combat.constants import (
    FLEE_BASE_DIFFICULTY_LEVEL,
    FLEE_CHECK_TYPE_NAME,
    FLEE_PARTIAL_SUCCESS_LEVEL,
)
from world.combat.factories import (
    wire_flee_check_type,
    wire_flee_config,
    wire_flee_modifier_target,
)
from world.combat.models import FleeConfig, FleeTierModifier, OpponentTier
from world.mechanics.constants import CHECK_CATEGORY_NAME
from world.mechanics.models import ModifierTarget


@override_settings(SEED_SAMPLE_CONTENT=True)  # wire_flee_check_type gates on #2698
class WireFleeCheckTypeTraitTests(TestCase):
    """wire_flee_check_type() authors trait composition (#878)."""

    def setUp(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()

    def test_authors_agility_wits_and_skill_weights(self) -> None:
        from world.seeds.combat_checks import ensure_melee_combat_skill

        ensure_melee_combat_skill()  # the skill-leg dependency
        check_type = wire_flee_check_type()
        weights = {
            ctt.trait.name: ctt.weight
            for ctt in CheckTypeTrait.objects.filter(check_type=check_type)
        }
        self.assertEqual(weights["agility"], Decimal("1.00"))
        self.assertEqual(weights["wits"], Decimal("0.50"))
        self.assertEqual(weights["Melee Combat"], Decimal("0.50"))

    def test_check_type_category_is_combat(self) -> None:
        check_type = wire_flee_check_type()
        self.assertEqual(check_type.category.name, "Combat")

    def test_reseed_preserves_a_staff_tuned_weight(self) -> None:
        """#2698 Part 1 — wire_flee_check_type() no longer wipes and rewrites
        the composition on each run (that reverted authored/staff-tuned
        weights on every Big Button press); get_or_create/authored_or_sample
        converge instead, so a staff-edited weight survives a reseed."""
        from world.seeds.combat_checks import ensure_melee_combat_skill

        ensure_melee_combat_skill()
        check_type = wire_flee_check_type()
        row = CheckTypeTrait.objects.get(check_type=check_type, trait__name="agility")
        row.weight = Decimal("2.00")
        row.save()

        wire_flee_check_type()

        self.assertEqual(CheckTypeTrait.objects.filter(check_type=check_type).count(), 3)
        refreshed = CheckTypeTrait.objects.get(check_type=check_type, trait__name="agility")
        self.assertEqual(refreshed.weight, Decimal("2.00"))


@override_settings(SEED_SAMPLE_CONTENT=True)
class WireFleeModifierTargetTests(TestCase):
    """wire_flee_modifier_target() seeds the check-scoped target (#878).

    mechanics.ModifierCategory/ModifierTarget are content-repo-owned (#2698);
    wire_flee_modifier_target() only invents them under SEED_SAMPLE_CONTENT —
    this test needs the real row, so it opts in.
    """

    def setUp(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()

    def test_creates_target_linked_to_flee_check_type(self) -> None:
        target = wire_flee_modifier_target()
        self.assertEqual(target.name, FLEE_CHECK_TYPE_NAME)
        self.assertEqual(target.category.name, CHECK_CATEGORY_NAME)
        self.assertTrue(target.is_active)
        self.assertEqual(target.target_check_type.name, FLEE_CHECK_TYPE_NAME)
        # Reverse accessor used by collect_check_modifiers.
        self.assertEqual(target.target_check_type.modifier_target, target)

    def test_idempotent(self) -> None:
        first = wire_flee_modifier_target()
        second = wire_flee_modifier_target()
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(ModifierTarget.objects.filter(name=FLEE_CHECK_TYPE_NAME).count(), 1)


@override_settings(SEED_SAMPLE_CONTENT=True)  # wire_flee_check_type gates on #2698
class WireFleeConfigTests(TestCase):
    """wire_flee_config() seeds FleeConfig, tier modifiers, and starter pool (#878)."""

    def setUp(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()

    def test_creates_flee_config_singleton(self) -> None:
        wire_flee_config()
        config = FleeConfig.objects.get(pk=1)
        self.assertEqual(config.check_type.name, FLEE_CHECK_TYPE_NAME)
        self.assertEqual(config.base_difficulty_level, FLEE_BASE_DIFFICULTY_LEVEL)
        self.assertIsNotNone(config.consequence_pool)

    def test_seeds_five_tier_modifiers(self) -> None:
        wire_flee_config()
        expected = {
            OpponentTier.SWARM: -10,
            OpponentTier.MOOK: 0,
            OpponentTier.ELITE: 10,
            OpponentTier.BOSS: 20,
            OpponentTier.HERO_KILLER: 40,
        }
        self.assertEqual(FleeTierModifier.objects.count(), 5)
        for tier, modifier in expected.items():
            row = FleeTierModifier.objects.get(tier=tier)
            self.assertEqual(
                row.difficulty_modifier_tenths,
                modifier,
                f"tier {tier}: expected {modifier}, got {row.difficulty_modifier_tenths}",
            )

    def test_starter_pool_has_three_consequences(self) -> None:
        config = wire_flee_config()
        pool = config.consequence_pool
        self.assertIsNotNone(pool)
        entries = pool.entries.select_related("consequence__outcome_tier").all()
        self.assertEqual(entries.count(), 3)
        labels = {e.consequence.label for e in entries}
        self.assertIn("Winded escape", labels)
        self.assertIn("Cornered", labels)
        self.assertIn("Stumbled badly", labels)

    def test_partial_tier_has_correct_success_level(self) -> None:
        """PARTIAL's outcome_tier.success_level must equal FLEE_PARTIAL_SUCCESS_LEVEL (0).

        _resolve_flee checks ``success_level >= FLEE_PARTIAL_SUCCESS_LEVEL`` for
        escape and ``success_level <= FLEE_PARTIAL_SUCCESS_LEVEL`` for consequence
        application. The seeded PARTIAL outcome_tier must map to 0 so the
        threshold semantics hold.
        """
        config = wire_flee_config()
        pool = config.consequence_pool
        partial_entry = pool.entries.select_related("consequence__outcome_tier").get(
            consequence__label="Winded escape"
        )
        self.assertEqual(
            partial_entry.consequence.outcome_tier.success_level,
            FLEE_PARTIAL_SUCCESS_LEVEL,  # 0
        )

    def test_idempotent_and_preserves_staff_base_difficulty_edit(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        wire_flee_config()
        # Staff raises the base difficulty; re-running must not reset it.
        FleeConfig.objects.filter(pk=1).update_with_reason(
            reason="test fixture: simulate stale row",
            base_difficulty_level=2,
        )
        # .filter().update() bypasses the identity map; flush so the next get()
        # reads from DB instead of returning the stale cached instance.
        idmapper_models.flush_cache()

        wire_flee_config()

        idmapper_models.flush_cache()
        config = FleeConfig.objects.get(pk=1)
        self.assertEqual(config.base_difficulty_level, 2)
        self.assertEqual(FleeConfig.objects.count(), 1)

    def test_idempotent_no_duplicate_tiers(self) -> None:
        wire_flee_config()
        wire_flee_config()
        self.assertEqual(FleeTierModifier.objects.count(), 5)

    def test_idempotent_no_duplicate_pool_entries(self) -> None:
        wire_flee_config()
        wire_flee_config()
        config = FleeConfig.objects.get(pk=1)
        self.assertEqual(config.consequence_pool.entries.count(), 3)

    def test_reseed_keeps_the_canonical_partial_success_level_and_staff_text(self) -> None:
        """Re-running wire_flee_config() puts Partial Success back at its canonical level.

        The pool is keyed to the canonical outcome rows (#5424), whose levels are not
        staff's to tune: a stale level is corrected, and the row's staff-written
        description is left alone.
        """
        from evennia.utils.idmapper import models as idmapper_models

        wire_flee_config()
        from world.traits.models import CheckOutcome

        CheckOutcome.objects.filter(name="Partial Success").update_with_reason(
            reason="test fixture: simulate stale row",
            success_level=99,
            description="Staff wrote this.",
        )
        idmapper_models.flush_cache()

        wire_flee_config()

        idmapper_models.flush_cache()
        outcome = CheckOutcome.objects.get(name="Partial Success")
        self.assertEqual(outcome.success_level, FLEE_PARTIAL_SUCCESS_LEVEL)
        self.assertEqual(outcome.description, "Staff wrote this.")
