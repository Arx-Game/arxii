"""
Tests for collect_check_modifiers() aggregator.

Verifies that the function correctly collects CONDITION and ROLLMOD contributions,
omits zero rollmod, and returns a ModifierBreakdown with the right total.

Setup note
----------
Mutable fixtures (the CharacterSheet whose rollmod changes per test) are
created in setUp() rather than setUpTestData().  setUpTestData deepcopies
objects for each method, which carries stale cached relations (including the
reverse ``sheet_data`` on ObjectDB).  Per-method setUp avoids this and keeps
the identity map clean.  Immutable lookup rows (CheckType, ConditionTemplate,
ConditionCheckModifier) live in setUpTestData for speed.
"""

from decimal import Decimal

from django.test import TestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSourceKind
from world.checks.factories import CheckTypeCapabilityModifierFactory, CheckTypeFactory
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.traits.factories import ensure_level_ladder


class CollectCheckModifiersTest(TestCase):
    """Tests for collect_check_modifiers() combining conditions + rollmod."""

    @classmethod
    def setUpTestData(cls):
        # Immutable lookup rows — safe to share across methods.
        cls.check_type = CheckTypeFactory(name="combat-attack-collect")
        cls.frightened = ConditionTemplateFactory(name="frightened-collect")
        # Condition gives -3 to the check type
        ConditionCheckModifierFactory(
            condition=cls.frightened,
            check_type=cls.check_type,
            modifier_value=-3,
        )

    def setUp(self):
        # Mutable per-test: fresh ObjectDB + CharacterSheet (rollmod=0 default).
        self.target = ObjectDBFactory(db_key="CollectModTarget")
        self.sheet = CharacterSheetFactory(character=self.target)

    def test_condition_and_rollmod_combined_total(self):
        """An active -3 condition + rollmod=2 gives total == -1."""
        from world.checks.services import collect_check_modifiers

        ConditionInstanceFactory(target=self.target, condition=self.frightened)
        self.sheet.rollmod = 2
        self.sheet.save(update_fields=["rollmod"])

        breakdown = collect_check_modifiers(self.sheet, self.check_type)

        assert breakdown.total == -1

    def test_condition_contribution_present(self):
        """A CONDITION contribution of -3 is included."""
        from world.checks.services import collect_check_modifiers

        ConditionInstanceFactory(target=self.target, condition=self.frightened)
        self.sheet.rollmod = 2
        self.sheet.save(update_fields=["rollmod"])

        breakdown = collect_check_modifiers(self.sheet, self.check_type)

        condition_contributions = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.CONDITION
        ]
        assert len(condition_contributions) == 1
        assert condition_contributions[0].value == -3

    def test_rollmod_contribution_present(self):
        """A non-zero rollmod emits exactly one ROLLMOD contribution."""
        from world.checks.services import collect_check_modifiers

        ConditionInstanceFactory(target=self.target, condition=self.frightened)
        self.sheet.rollmod = 2
        self.sheet.save(update_fields=["rollmod"])

        breakdown = collect_check_modifiers(self.sheet, self.check_type)

        rollmod_contributions = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.ROLLMOD
        ]
        assert len(rollmod_contributions) == 1
        assert rollmod_contributions[0].value == 2

    def test_only_condition_and_rollmod_contributions(self):
        """With scene=None and no equipment, ONLY condition + rollmod contributions appear."""
        from world.checks.services import collect_check_modifiers

        ConditionInstanceFactory(target=self.target, condition=self.frightened)
        self.sheet.rollmod = 2
        self.sheet.save(update_fields=["rollmod"])

        breakdown = collect_check_modifiers(self.sheet, self.check_type, scene=None)

        kinds = {c.source_kind for c in breakdown.contributions}
        assert kinds == {ModifierSourceKind.CONDITION, ModifierSourceKind.ROLLMOD}
        assert len(breakdown.contributions) == 2

    def test_zero_rollmod_omitted(self):
        """When rollmod is 0, no ROLLMOD contribution is emitted."""
        from world.checks.services import collect_check_modifiers

        ConditionInstanceFactory(target=self.target, condition=self.frightened)
        # rollmod is 0 by default from CharacterSheetFactory

        breakdown = collect_check_modifiers(self.sheet, self.check_type)

        rollmod_contributions = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.ROLLMOD
        ]
        assert rollmod_contributions == []

    def test_no_conditions_no_rollmod_empty_breakdown(self):
        """No active conditions, rollmod=0 → empty contributions, total==0."""
        from world.checks.services import collect_check_modifiers

        # No ConditionInstances; rollmod=0 by default
        breakdown = collect_check_modifiers(self.sheet, self.check_type)

        assert breakdown.contributions == []
        assert breakdown.total == 0


class CollectCheckModifiersMockCheckTypeTest(TestCase):
    """Regression: collect_check_modifiers must not raise when check_type is a MagicMock.

    Combat resolver tests (e.g. AnimaDeductionTest) pass MagicMock() as
    offense_check_type to bypass the check-roll pipeline.  The EQUIPMENT branch
    introduced in #851 previously crashed with:

        TypeError: Field 'id' expected a number but got []

    because it unconditionally filtered ItemCheckModifier by check_type=<MagicMock>,
    and Django tried to coerce the mock's pk to an integer.  The guard added in
    the fix short-circuits the equipment (and scene) query when check_type is not
    a real Django Model instance, so mock callers get a graceful empty breakdown
    instead of a TypeError.
    """

    def setUp(self):
        self.target = ObjectDBFactory(db_key="MockCheckTypeTarget")
        self.sheet = CharacterSheetFactory(character=self.target)

    def test_mock_check_type_does_not_raise(self):
        """collect_check_modifiers with MagicMock check_type must not raise."""
        from unittest.mock import MagicMock

        from world.checks.services import collect_check_modifiers

        mock_check_type = MagicMock()
        # Must not raise TypeError regardless of active conditions or equipped items.
        breakdown = collect_check_modifiers(self.sheet, mock_check_type)
        # EQUIPMENT branch skipped → no EQUIPMENT contributions
        equipment_kinds = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.EQUIPMENT
        ]
        assert equipment_kinds == []

    def test_mock_check_type_total_is_zero_with_no_conditions_or_rollmod(self):
        """With no conditions/rollmod and a mock check_type, total must be 0."""
        from unittest.mock import MagicMock

        from world.checks.services import collect_check_modifiers

        mock_check_type = MagicMock()
        breakdown = collect_check_modifiers(self.sheet, mock_check_type)
        assert breakdown.total == 0


class CharacterSourceTests(TestCase):
    """CHARACTER source: ModifierTarget-scoped CharacterModifier rows (#767)."""

    def setUp(self):
        # Mutable per-test: fresh ObjectDB + CharacterSheet (matches the module's pattern).

        from world.character_sheets.factories import CharacterSheetFactory
        from world.checks.factories import CheckTypeFactory
        from world.distinctions.factories import (
            CharacterDistinctionFactory,
            DistinctionEffectFactory,
            DistinctionFactory,
        )
        from world.mechanics.factories import (
            CharacterModifierFactory,
            DistinctionModifierSourceFactory,
            ModifierCategoryFactory,
            ModifierTargetFactory,
        )

        self.target_obj = ObjectDBFactory(db_key="CharacterSourceTarget")
        self.sheet = CharacterSheetFactory(character=self.target_obj)
        self.check_type = CheckTypeFactory(name="Warded Strike")
        self.scoped_target = ModifierTargetFactory(
            name="warded_strike",
            category=ModifierCategoryFactory(name="check"),
            target_check_type=self.check_type,
        )
        distinction = DistinctionFactory(name="Wardbreaker")
        effect = DistinctionEffectFactory(
            distinction=distinction, target=self.scoped_target, value_per_rank=3
        )
        source = DistinctionModifierSourceFactory(
            distinction_effect=effect,
            character_distinction=CharacterDistinctionFactory(distinction=distinction),
        )
        self.modifier = CharacterModifierFactory(
            character=self.sheet, value=3, source=source, target=self.scoped_target
        )

    def test_character_modifier_contributes_with_provenance(self) -> None:
        from world.checks.services import collect_check_modifiers

        breakdown = collect_check_modifiers(self.sheet, self.check_type)
        character_contribs = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.CHARACTER
        ]
        self.assertEqual(len(character_contribs), 1)
        self.assertEqual(character_contribs[0].value, 3)
        self.assertEqual(character_contribs[0].source_label, "Wardbreaker")
        self.assertEqual(breakdown.total, 3)

    def test_check_without_linked_target_is_unchanged(self) -> None:
        from world.checks.factories import CheckTypeFactory
        from world.checks.services import collect_check_modifiers

        plain_check = CheckTypeFactory(name="Plain Check")
        breakdown = collect_check_modifiers(self.sheet, plain_check)
        character_contribs = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.CHARACTER
        ]
        self.assertEqual(character_contribs, [])

    def test_inactive_target_is_skipped(self) -> None:
        from world.checks.services import collect_check_modifiers

        self.scoped_target.is_active = False
        self.scoped_target.save()
        breakdown = collect_check_modifiers(self.sheet, self.check_type)
        self.assertEqual(breakdown.total, 0)


class CapabilitySourceTests(TestCase):
    """CAPABILITY source: authored CheckTypeCapabilityModifier rows (#2505)."""

    def setUp(self):
        ensure_level_ladder()
        self.target = ObjectDBFactory(db_key="CapabilitySourceTarget")
        self.sheet = CharacterSheetFactory(character=self.target)
        self.check_type = CheckTypeFactory(name="capability-source-collect")
        self.capability = CapabilityTypeFactory(
            name="capability-source-fire", innate_level_tenths=10
        )

    def test_authored_row_emits_capability_contribution(self) -> None:
        """An authored row emits one CAPABILITY contribution with the correct value."""
        from world.checks.services import collect_check_modifiers
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        target = ModifierTargetFactory(target_capability=self.capability)
        CharacterModifierFactory(character=self.sheet, target=target, value=5)
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type,
            capability=self.capability,
            weight=Decimal("2.0"),
        )

        breakdown = collect_check_modifiers(self.sheet, self.check_type)

        capability_contribs = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.CAPABILITY
        ]
        assert len(capability_contribs) == 1
        # +5 points is 5/18 of the first step above the innate level; the walk from level 1
        # (18 points) reaches 18 + 5/18 * 8 = 20.22, so 2.22 points -> 2; weight 2.0 -> 4
        assert capability_contribs[0].value == 4
        assert breakdown.total == 4

    def test_no_authored_row_emits_no_capability_contribution(self) -> None:
        """CURATED GATE: no authored row means no CAPABILITY contribution at all."""
        from world.checks.services import collect_check_modifiers

        breakdown = collect_check_modifiers(self.sheet, self.check_type)

        capability_contribs = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.CAPABILITY
        ]
        assert capability_contribs == []

    def test_two_fractional_rows_match_roll_path_total(self) -> None:
        """Two 0.5-weight rows (value=1 each) must sum EXACTLY to the roll path's
        capability_points (#2505 review fix).

        Before the fix, each row truncated its own 0.5 product to 0 *before* summing
        (``int(0.5)==0`` twice), silently zeroing the whole recorded provenance total
        even though the roll path correctly truncated the *summed* 1.0 to 1. The
        largest-remainder allocation now guarantees the per-row ints recorded here
        sum to the same truncated total the roll path used.
        """
        from world.checks.services import _calculate_capability_points, collect_check_modifiers
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        # +3 points is 3/18 of a level; the walk from level 1 reaches 1.33 points -> 1 a row.
        capability_a = CapabilityTypeFactory(name="capability-alloc-aaa", innate_level_tenths=0)
        capability_b = CapabilityTypeFactory(name="capability-alloc-zzz", innate_level_tenths=0)
        target_a = ModifierTargetFactory(target_capability=capability_a)
        target_b = ModifierTargetFactory(target_capability=capability_b)
        CharacterModifierFactory(character=self.sheet, target=target_a, value=3)
        CharacterModifierFactory(character=self.sheet, target=target_b, value=3)
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type, capability=capability_a, weight=Decimal("0.5")
        )
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type, capability=capability_b, weight=Decimal("0.5")
        )

        roll_path_points = _calculate_capability_points(self.target, self.check_type)
        assert roll_path_points == 1

        breakdown = collect_check_modifiers(self.sheet, self.check_type)
        capability_contribs = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.CAPABILITY
        ]

        # Largest-remainder allocation with a tied remainder (0.5 each) breaks the
        # tie by capability name ascending: "aaa" wins the single truncated unit,
        # "zzz" allocates to 0 and is dropped -- not both rows silently zeroed.
        assert len(capability_contribs) == 1
        assert capability_contribs[0].value == 1
        assert capability_contribs[0].source_label == "Capability: capability-alloc-aaa"
        assert breakdown.total == roll_path_points

    def test_three_fractional_rows_sum_matches_roll_path_total(self) -> None:
        """3-row fractional case: sum(contributions) == capability_points on the roll path."""
        from world.checks.services import _calculate_capability_points, collect_check_modifiers
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        # +3 points is 3/18 of a level; the walk from level 1 reaches 1.33 points -> 1 a row.
        capability_a = CapabilityTypeFactory(name="capability-alloc3-a", innate_level_tenths=0)
        capability_b = CapabilityTypeFactory(name="capability-alloc3-b", innate_level_tenths=0)
        capability_c = CapabilityTypeFactory(name="capability-alloc3-c", innate_level_tenths=0)
        target_a = ModifierTargetFactory(target_capability=capability_a)
        target_b = ModifierTargetFactory(target_capability=capability_b)
        target_c = ModifierTargetFactory(target_capability=capability_c)
        CharacterModifierFactory(character=self.sheet, target=target_a, value=3)
        CharacterModifierFactory(character=self.sheet, target=target_b, value=3)
        CharacterModifierFactory(character=self.sheet, target=target_c, value=3)
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type, capability=capability_a, weight=Decimal("0.9")
        )
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type, capability=capability_b, weight=Decimal("0.5")
        )
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type, capability=capability_c, weight=Decimal("0.5")
        )

        # Raw products 0.9 + 0.5 + 0.5 == 1.9 -> truncated toward zero once == 1.
        roll_path_points = _calculate_capability_points(self.target, self.check_type)
        assert roll_path_points == 1

        breakdown = collect_check_modifiers(self.sheet, self.check_type)
        capability_contribs = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.CAPABILITY
        ]
        assert sum(c.value for c in capability_contribs) == roll_path_points
        # Largest fractional remainder (0.9) wins the single truncated unit.
        assert len(capability_contribs) == 1
        assert capability_contribs[0].source_label == "Capability: capability-alloc3-a"
