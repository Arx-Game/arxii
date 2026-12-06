"""Tests for world.magic.services.condition_application.apply_technique_conditions.

Condition application calls bulk_apply_conditions which uses PG-only DISTINCT ON
internally.  Tests that exercise the real apply path are tagged @tag("postgres")
and cannot run on the SQLite fast tier.

Tests that mock bulk_apply_conditions can run on SQLite.
"""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase
from django.test.utils import tag

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.types import AppliedConditionResult, ApplyConditionResult
from world.magic.factories import (
    GiftFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    TechniqueRemovedConditionFactory,
)
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.condition_application import (
    apply_technique_conditions,
    bonused_duration,
    bonused_severity,
    remove_technique_conditions,
)
from world.mechanics.models import ModifierTarget
from world.species.factories import (
    make_language_with_target,
    make_understanding_condition,
)
from world.species.language_services import comprehension_value


class ApplyTechniqueConditionsEmptyTest(TestCase):
    """Tests that don't touch bulk_apply_conditions — safe on SQLite."""

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.caster_od = self.sheet.character
        self.technique = TechniqueFactory(gift=GiftFactory())

    def test_no_rows_returns_empty_list(self) -> None:
        """Technique with no condition_applications returns []."""
        result = apply_technique_conditions(
            technique=self.technique,
            success_level=2,
            effective_power=5,
            targets_by_kind={},
            source_character=self.caster_od,
        )
        self.assertEqual(result, [])

    def test_skips_row_below_minimum_sl(self) -> None:
        """Row with minimum_success_level=3 is skipped when success_level=2."""
        cond = ConditionTemplateFactory(name="HighGateCondition")
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=3,
        )
        # No real bulk_apply call expected — if it were called it would fail on SQLite.
        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            result = apply_technique_conditions(
                technique=self.technique,
                success_level=2,
                effective_power=5,
                targets_by_kind={ConditionTargetKind.SELF: [self.caster_od]},
                source_character=self.caster_od,
            )
        mock_bulk.assert_not_called()
        self.assertEqual(result, [])

    def test_empty_target_list_for_kind_skips(self) -> None:
        """When targets_by_kind has no entry for a row's target_kind, it is skipped."""
        cond = ConditionTemplateFactory(name="EnemyCondition")
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ENEMY,
            minimum_success_level=1,
        )
        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            result = apply_technique_conditions(
                technique=self.technique,
                success_level=2,
                effective_power=5,
                targets_by_kind={},  # no ENEMY entry
                source_character=self.caster_od,
            )
        mock_bulk.assert_not_called()
        self.assertEqual(result, [])


class ApplyTechniqueConditionsMockedBulkTest(TestCase):
    """Tests that mock bulk_apply_conditions — safe on SQLite."""

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.caster_od = self.sheet.character
        self.technique = TechniqueFactory(gift=GiftFactory())
        self.cond = ConditionTemplateFactory(name="TestCond", default_duration_value=2)

    def test_self_condition_targets_caster(self) -> None:
        """SELF-kind row applies to the caster's ObjectDB."""
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=self.cond,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=1,
        )
        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            mock_bulk.return_value = [ApplyConditionResult(success=True)]
            results = apply_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=0,
                targets_by_kind={ConditionTargetKind.SELF: [self.caster_od]},
                source_character=self.caster_od,
            )

        self.assertEqual(len(results), 1)
        self.assertIsInstance(results[0], AppliedConditionResult)
        self.assertEqual(results[0].target, self.caster_od)
        self.assertEqual(results[0].condition, self.cond)
        self.assertTrue(results[0].success)

    def test_success_false_mirrors_bulk_result(self) -> None:
        """AppliedConditionResult.success reflects bulk result's success field."""
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=self.cond,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=1,
        )
        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            mock_bulk.return_value = [ApplyConditionResult(success=False)]
            results = apply_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=0,
                targets_by_kind={ConditionTargetKind.SELF: [self.caster_od]},
                source_character=self.caster_od,
            )

        self.assertEqual(len(results), 1)
        self.assertFalse(results[0].success)

    def test_severity_computed_from_effective_power(self) -> None:
        """base_severity + floor(multiplier × effective_power) reaches bulk_apply."""
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=self.cond,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=1,
            base_severity=2,
            severity_intensity_multiplier=Decimal("1.0"),
            severity_per_extra_sl=0,
        )
        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            mock_bulk.return_value = [ApplyConditionResult(success=True)]
            apply_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=5,
                targets_by_kind={ConditionTargetKind.SELF: [self.caster_od]},
                source_character=self.caster_od,
            )
        call_args = mock_bulk.call_args[0][0]
        # base_severity=2 + floor(1.0 × 5) = 7
        self.assertEqual(call_args[0].severity, 7)

    def test_duration_falls_back_to_condition_default(self) -> None:
        """When base_duration_rounds is None, falls back to condition.default_duration_value."""
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=self.cond,  # default_duration_value=2
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=1,
            base_duration_rounds=None,
            duration_intensity_multiplier=Decimal(0),
            duration_per_extra_sl=0,
        )
        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            mock_bulk.return_value = [ApplyConditionResult(success=True)]
            apply_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=0,
                targets_by_kind={ConditionTargetKind.SELF: [self.caster_od]},
                source_character=self.caster_od,
            )
        call_args = mock_bulk.call_args[0][0]
        self.assertEqual(call_args[0].duration_rounds, 2)

    def test_multiple_targets_for_same_row(self) -> None:
        """When targets_by_kind has multiple targets for a row's kind, each gets an entry."""
        sheet2 = CharacterSheetFactory()
        target2 = sheet2.character
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=self.cond,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=1,
        )
        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            mock_bulk.return_value = [
                ApplyConditionResult(success=True),
                ApplyConditionResult(success=True),
            ]
            results = apply_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=0,
                targets_by_kind={ConditionTargetKind.ALLY: [self.caster_od, target2]},
                source_character=self.caster_od,
            )

        self.assertEqual(len(results), 2)
        call_args = mock_bulk.call_args[0][0]
        self.assertEqual(len(call_args), 2)
        self.assertEqual(call_args[0].target, self.caster_od)
        self.assertEqual(call_args[1].target, target2)

    def test_source_technique_forwarded_to_bulk(self) -> None:
        """source_technique kwarg passed to bulk_apply_conditions matches the technique."""
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=self.cond,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=1,
        )
        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            mock_bulk.return_value = [ApplyConditionResult(success=True)]
            apply_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=0,
                targets_by_kind={ConditionTargetKind.SELF: [self.caster_od]},
                source_character=self.caster_od,
            )
        self.assertEqual(mock_bulk.call_args.kwargs["source_technique"], self.technique)
        self.assertEqual(mock_bulk.call_args.kwargs["source_character"], self.caster_od)


@tag("postgres")
class ApplyTechniqueConditionsPostgresTest(TestCase):
    """Real bulk_apply_conditions path — requires Postgres (DISTINCT ON).

    Tests here call the real bulk_apply_conditions via apply_technique_conditions
    and assert observable side effects (condition present on the target).
    """

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        # Ensure the caster has an ObjectDB location so bulk_apply_conditions
        # can resolve context without errors.
        room = ObjectDBFactory(
            db_key="TestRoom",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.sheet.character.location = room
        self.sheet.character.save()
        self.caster_od = self.sheet.character
        self.technique = TechniqueFactory(gift=GiftFactory())

    def test_self_condition_present_on_caster_after_apply(self) -> None:
        """A SELF-targeted condition row results in a ConditionInstance on the caster."""
        from world.conditions.services import get_active_conditions

        cond = ConditionTemplateFactory(name="SelfTestCond", default_duration_value=2)
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=1,
            base_severity=1,
        )

        results = apply_technique_conditions(
            technique=self.technique,
            success_level=1,
            effective_power=0,
            targets_by_kind={ConditionTargetKind.SELF: [self.caster_od]},
            source_character=self.caster_od,
        )

        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].success)
        self.assertEqual(results[0].target, self.caster_od)
        self.assertEqual(results[0].condition, cond)

        active = get_active_conditions(self.caster_od)
        self.assertTrue(
            any(inst.condition == cond for inst in active),
            "Condition was not found active on caster after apply.",
        )


@tag("postgres")
class ApplyTechniqueConditionsResistCheckTest(TestCase):
    """Proves the #1738 resist-check gate fires when a real technique cast applies
    a resistible condition, through the same service boundary combat and standalone
    casts both call (apply_technique_conditions -> bulk_apply_conditions).
    """

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.caster_od = self.sheet.character
        self.target_sheet = CharacterSheetFactory()
        self.target_od = self.target_sheet.character
        self.technique = TechniqueFactory(gift=GiftFactory())

    def test_resisted_condition_does_not_apply(self) -> None:
        """A target whose resist check succeeds does not receive the condition."""
        from unittest.mock import patch

        from world.checks.factories import CheckTypeFactory

        resist_check = CheckTypeFactory()
        cond = ConditionTemplateFactory(
            name="ResistibleCastCondition",
            resist_check_type=resist_check,
            resist_difficulty_level=1,
        )
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ENEMY,
            minimum_success_level=1,
        )
        fake_result = SimpleNamespace(success_level=1, outcome=None)
        with patch(
            "world.conditions.services.perform_check_with_modifiers", return_value=fake_result
        ):
            results = apply_technique_conditions(
                technique=self.technique,
                success_level=2,
                effective_power=5,
                targets_by_kind={ConditionTargetKind.ENEMY: [self.target_od]},
                source_character=self.caster_od,
            )

        self.assertEqual(len(results), 1)
        self.assertFalse(results[0].success)

    def test_unresisted_condition_applies(self) -> None:
        """A target whose resist check fails receives the condition normally."""
        from unittest.mock import patch

        from world.checks.factories import CheckTypeFactory

        resist_check = CheckTypeFactory()
        cond = ConditionTemplateFactory(
            name="ResistibleCastConditionFails",
            resist_check_type=resist_check,
            resist_difficulty_level=1,
        )
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ENEMY,
            minimum_success_level=1,
        )
        fake_result = SimpleNamespace(success_level=0, outcome=None)
        with patch(
            "world.conditions.services.perform_check_with_modifiers", return_value=fake_result
        ):
            results = apply_technique_conditions(
                technique=self.technique,
                success_level=2,
                effective_power=5,
                targets_by_kind={ConditionTargetKind.ENEMY: [self.target_od]},
                source_character=self.caster_od,
            )

        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].success)


class RemoveTechniqueConditionsTest(TestCase):
    """Unit tests for remove_technique_conditions (dispel/cleanse, #1585).

    The real remove_condition path routes through get_active_conditions, which uses
    PG-only DISTINCT ON. These gate-logic tests mock remove_condition + perform_check
    so they run on the SQLite fast tier; the end-to-end journey (real apply + remove
    through request_technique_cast) lives in
    world/magic/tests/integration/test_dispel_cast_e2e.py.
    """

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.caster_od = self.sheet.character
        self.technique = TechniqueFactory(gift=GiftFactory())

    def test_no_rows_returns_empty_list(self) -> None:
        """Technique with no removed_conditions returns []."""
        from world.magic.services.condition_application import remove_technique_conditions

        result = remove_technique_conditions(
            technique=self.technique,
            success_level=2,
            effective_power=5,
            targets_by_kind={},
            source_character=self.caster_od,
        )
        self.assertEqual(result, [])

    def test_skips_row_below_minimum_sl(self) -> None:
        """Row with minimum_success_level=3 is skipped when success_level=2."""
        from unittest.mock import patch

        from world.magic.services.condition_application import remove_technique_conditions

        cond = ConditionTemplateFactory(name="HighGateDispel")
        TechniqueRemovedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=3,
        )
        with (
            patch("world.magic.services.condition_application.remove_condition") as mock_remove,
            patch("world.magic.services.condition_application.perform_check_with_modifiers"),
        ):
            result = remove_technique_conditions(
                technique=self.technique,
                success_level=2,
                effective_power=5,
                targets_by_kind={ConditionTargetKind.ALLY: [self.caster_od]},
                source_character=self.caster_od,
            )
        self.assertEqual(result, [])
        mock_remove.assert_not_called()

    def test_can_be_dispelled_false_is_noop(self) -> None:
        """A condition with can_be_dispelled=False is skipped, not removed."""
        from unittest.mock import patch

        from world.magic.services.condition_application import remove_technique_conditions

        cond = ConditionTemplateFactory(name="PlotLocked", can_be_dispelled=False)
        TechniqueRemovedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ALLY,
        )
        with (
            patch("world.magic.services.condition_application.remove_condition") as mock_remove,
            patch("world.magic.services.condition_application.get_condition_instance") as mock_get,
        ):
            mock_get.return_value = object()  # condition is present
            result = remove_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=5,
                targets_by_kind={ConditionTargetKind.ALLY: [self.caster_od]},
                source_character=self.caster_od,
            )
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0].success)
        self.assertEqual(result[0].skipped_reason, "not_dispellable")
        mock_remove.assert_not_called()

    def test_absent_condition_is_noop(self) -> None:
        """A condition not present on the target is a not_present no-op."""
        from unittest.mock import patch

        from world.magic.services.condition_application import remove_technique_conditions

        cond = ConditionTemplateFactory(name="AbsentDispel", can_be_dispelled=True)
        TechniqueRemovedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ALLY,
        )
        with (
            patch("world.magic.services.condition_application.remove_condition") as mock_remove,
            patch("world.magic.services.condition_application.get_condition_instance") as mock_get,
        ):
            mock_get.return_value = None  # condition absent
            result = remove_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=5,
                targets_by_kind={ConditionTargetKind.ALLY: [self.caster_od]},
                source_character=self.caster_od,
            )
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0].success)
        self.assertEqual(result[0].skipped_reason, "not_present")
        mock_remove.assert_not_called()

    def test_opposed_cure_check_failure_resists(self) -> None:
        """When cure_check_type is set and the check fails (SL<=0), removal is resisted."""
        from unittest.mock import patch

        from world.checks.factories import CheckTypeFactory
        from world.magic.services.condition_application import remove_technique_conditions

        cure_check = CheckTypeFactory()
        cond = ConditionTemplateFactory(
            name="ResistedDispel",
            can_be_dispelled=True,
            cure_check_type=cure_check,
            cure_difficulty_level=1,
        )
        TechniqueRemovedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ALLY,
        )
        fake_result = SimpleNamespace(success_level=0)
        with (
            patch(
                "world.magic.services.condition_application.perform_check_with_modifiers",
                return_value=fake_result,
            ),
            patch("world.magic.services.condition_application.remove_condition") as mock_remove,
            patch("world.magic.services.condition_application.get_condition_instance") as mock_get,
        ):
            mock_get.return_value = object()
            result = remove_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=5,
                targets_by_kind={ConditionTargetKind.ALLY: [self.caster_od]},
                source_character=self.caster_od,
            )
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0].success)
        self.assertEqual(result[0].skipped_reason, "resisted")
        mock_remove.assert_not_called()

    def test_opposed_cure_check_success_removes(self) -> None:
        """When cure_check_type is set and the check succeeds (SL>0), removal proceeds."""
        from unittest.mock import patch

        from world.checks.factories import CheckTypeFactory
        from world.magic.services.condition_application import remove_technique_conditions

        cure_check = CheckTypeFactory()
        cond = ConditionTemplateFactory(
            name="CuredDispel",
            can_be_dispelled=True,
            cure_check_type=cure_check,
            cure_difficulty_level=1,
        )
        TechniqueRemovedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ALLY,
            remove_all_stacks=False,
        )
        fake_result = SimpleNamespace(success_level=2)
        with (
            patch(
                "world.magic.services.condition_application.perform_check_with_modifiers",
                return_value=fake_result,
            ),
            patch("world.magic.services.condition_application.remove_condition") as mock_remove,
            patch("world.magic.services.condition_application.get_condition_instance") as mock_get,
        ):
            mock_get.return_value = object()
            mock_remove.return_value = True
            result = remove_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=5,
                targets_by_kind={ConditionTargetKind.ALLY: [self.caster_od]},
                source_character=self.caster_od,
            )
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0].success)
        mock_remove.assert_called_once_with(self.caster_od, cond, remove_all_stacks=False)

    def test_null_cure_check_uncontested(self) -> None:
        """When cure_check_type is null, no opposed check is rolled; removal proceeds."""
        from unittest.mock import patch

        from world.magic.services.condition_application import remove_technique_conditions

        cond = ConditionTemplateFactory(name="UncontestedDispel", can_be_dispelled=True)
        TechniqueRemovedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ALLY,
        )
        with (
            patch(
                "world.magic.services.condition_application.perform_check_with_modifiers"
            ) as mock_check,
            patch("world.magic.services.condition_application.remove_condition") as mock_remove,
            patch("world.magic.services.condition_application.get_condition_instance") as mock_get,
        ):
            mock_get.return_value = object()
            mock_remove.return_value = True
            result = remove_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=5,
                targets_by_kind={ConditionTargetKind.ALLY: [self.caster_od]},
                source_character=self.caster_od,
            )
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0].success)
        mock_check.assert_not_called()

    def test_cure_power_multiplier_default_is_power_invariant(self) -> None:
        """cure_power_multiplier=0 (the field default) — extra_modifiers is 0 regardless
        of effective_power, matching pre-#3391 (no extra_modifiers kwarg at all) exactly.
        """
        from unittest.mock import patch

        from world.checks.factories import CheckTypeFactory
        from world.magic.services.condition_application import remove_technique_conditions

        cure_check = CheckTypeFactory()
        cond = ConditionTemplateFactory(
            name="PowerInvariantDispel",
            can_be_dispelled=True,
            cure_check_type=cure_check,
            cure_difficulty_level=1,
        )
        TechniqueRemovedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ALLY,
        )
        fake_result = SimpleNamespace(success_level=2)
        for effective_power in (0, 10, 100):
            with self.subTest(effective_power=effective_power):
                with (
                    patch(
                        "world.magic.services.condition_application.perform_check_with_modifiers",
                        return_value=fake_result,
                    ) as mock_check,
                    patch("world.magic.services.condition_application.remove_condition"),
                    patch(
                        "world.magic.services.condition_application.get_condition_instance"
                    ) as mock_get,
                ):
                    mock_get.return_value = object()
                    remove_technique_conditions(
                        technique=self.technique,
                        success_level=1,
                        effective_power=effective_power,
                        targets_by_kind={ConditionTargetKind.ALLY: [self.caster_od]},
                        source_character=self.caster_od,
                    )
                self.assertEqual(mock_check.call_args.kwargs["extra_modifiers"], 0)

    def test_cure_power_multiplier_raises_extra_modifiers(self) -> None:
        """A nonzero cure_power_multiplier scales extra_modifiers by effective_power."""
        from unittest.mock import patch

        from world.checks.factories import CheckTypeFactory
        from world.magic.services.condition_application import remove_technique_conditions

        cure_check = CheckTypeFactory()
        cond = ConditionTemplateFactory(
            name="PowerScaledDispel",
            can_be_dispelled=True,
            cure_check_type=cure_check,
            cure_difficulty_level=1,
        )
        TechniqueRemovedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ALLY,
            cure_power_multiplier=Decimal(2),
        )
        fake_result = SimpleNamespace(success_level=2)
        with (
            patch(
                "world.magic.services.condition_application.perform_check_with_modifiers",
                return_value=fake_result,
            ) as mock_check,
            patch("world.magic.services.condition_application.remove_condition"),
            patch("world.magic.services.condition_application.get_condition_instance") as mock_get,
        ):
            mock_get.return_value = object()
            remove_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=10,
                targets_by_kind={ConditionTargetKind.ALLY: [self.caster_od]},
                source_character=self.caster_od,
            )
        self.assertEqual(mock_check.call_args.kwargs["extra_modifiers"], 20)

    def test_can_be_dispelled_false_unaffected_by_power(self) -> None:
        """Power never overrides the can_be_dispelled hard gate (Decision 2)."""
        from unittest.mock import patch

        from world.magic.services.condition_application import remove_technique_conditions

        cond = ConditionTemplateFactory(name="PlotLockedByPower", can_be_dispelled=False)
        TechniqueRemovedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ALLY,
            cure_power_multiplier=Decimal(99),
        )
        with (
            patch("world.magic.services.condition_application.remove_condition") as mock_remove,
            patch("world.magic.services.condition_application.get_condition_instance") as mock_get,
        ):
            mock_get.return_value = object()  # condition is present
            result = remove_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=1000,
                targets_by_kind={ConditionTargetKind.ALLY: [self.caster_od]},
                source_character=self.caster_od,
            )
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0].success)
        self.assertEqual(result[0].skipped_reason, "not_dispellable")
        mock_remove.assert_not_called()

    def test_null_cure_check_unaffected_by_power(self) -> None:
        """A null cure_check_type keeps removing unconditionally, even with power set
        and a high effective_power — power scaling only ever modifies a real cure check.
        """
        from unittest.mock import patch

        from world.magic.services.condition_application import remove_technique_conditions

        cond = ConditionTemplateFactory(name="UncontestedDispelPower", can_be_dispelled=True)
        TechniqueRemovedConditionFactory(
            technique=self.technique,
            condition=cond,
            target_kind=ConditionTargetKind.ALLY,
            cure_power_multiplier=Decimal(99),
        )
        with (
            patch(
                "world.magic.services.condition_application.perform_check_with_modifiers"
            ) as mock_check,
            patch("world.magic.services.condition_application.remove_condition") as mock_remove,
            patch("world.magic.services.condition_application.get_condition_instance") as mock_get,
        ):
            mock_get.return_value = object()
            mock_remove.return_value = True
            result = remove_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=1000,
                targets_by_kind={ConditionTargetKind.ALLY: [self.caster_od]},
                source_character=self.caster_od,
            )
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0].success)
        mock_check.assert_not_called()


@tag("postgres")
class TechniqueAppliedUnderstandingTests(TestCase):
    """#4090: a cast-applied understanding condition raises comprehension like a GM's."""

    def test_cast_applied_condition_raises_comprehension_like_gm(self) -> None:
        ModifierTarget.clear_trait_cache()
        language, target = make_language_with_target("CastCompTongue")
        condition = make_understanding_condition("Placeholder Cast Understanding", target)
        sheet = CharacterSheetFactory()
        room = ObjectDBFactory(db_key="CastCompRoom", db_typeclass_path="typeclasses.rooms.Room")
        sheet.character.location = room
        sheet.character.save()
        technique = TechniqueFactory(gift=GiftFactory())
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=condition,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=1,
            base_severity=4,
        )
        apply_technique_conditions(
            technique=technique,
            success_level=1,
            effective_power=0,
            targets_by_kind={ConditionTargetKind.SELF: [sheet.character]},
            source_character=sheet.character,
        )
        self.assertEqual(comprehension_value(sheet, language), 80)


class VowSeamKwargTests(TestCase):
    """#4581: severity/duration bonus and removed-rows override on the payload seams."""

    def setUp(self) -> None:
        self.caster_sheet = CharacterSheetFactory()
        self.caster = self.caster_sheet.character
        self.target = CharacterSheetFactory().character
        self.technique = TechniqueFactory(gift=GiftFactory())
        self.cond = ConditionTemplateFactory(name="VowSeamCond", default_duration_value=2)

    def _apply(self, **kwargs: object) -> list[AppliedConditionResult]:
        with patch("world.magic.services.condition_application.bulk_apply_conditions") as bulk:
            bulk.side_effect = lambda apps, **_kw: [ApplyConditionResult(success=True)] * len(apps)
            return apply_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=0,
                targets_by_kind={ConditionTargetKind.ALLY: [self.target]},
                source_character=self.caster,
                **kwargs,
            )

    def test_severity_and_duration_bonus_add_to_the_row(self) -> None:
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=self.cond,
            target_kind=ConditionTargetKind.ALLY,
            base_severity=2,
            base_duration_rounds=3,
        )
        [result] = self._apply(severity_bonus=4, duration_bonus=2)
        self.assertEqual((result.severity_applied, result.duration_rounds), (6, 5))

    def test_default_bonus_leaves_the_row_untouched(self) -> None:
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=self.cond,
            target_kind=ConditionTargetKind.ALLY,
            base_severity=2,
            base_duration_rounds=3,
        )
        [result] = self._apply()
        self.assertEqual((result.severity_applied, result.duration_rounds), (2, 3))

    def test_a_team_lane_row_ignores_the_bonus(self) -> None:
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=self.cond,
            target_kind=ConditionTargetKind.ALLY,
            base_severity=1,
            base_duration_rounds=3,
        )
        with (
            patch("world.conditions.models.ConditionModifierEffect.objects.filter") as team_filter,
            patch("world.conditions.services.priced_percent_severity", return_value=7),
        ):
            team_filter.return_value.exists.return_value = True
            [plain] = self._apply(severity_bonus=0, duration_bonus=0)
            [bonused] = self._apply(severity_bonus=9, duration_bonus=9)
        self.assertEqual(plain.severity_applied, 7)
        self.assertEqual(bonused.severity_applied, plain.severity_applied)
        self.assertEqual(bonused.duration_rounds, plain.duration_rounds)

    def test_a_target_bonus_adds_to_the_flat_bonus_for_that_target(self) -> None:
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=self.cond,
            target_kind=ConditionTargetKind.ALLY,
            base_severity=2,
            base_duration_rounds=3,
        )
        seen: list[object] = []

        def target_bonus(target: object) -> tuple[int, int]:
            seen.append(target)
            return 3, 1

        [result] = self._apply(severity_bonus=4, duration_bonus=2, target_bonus=target_bonus)
        self.assertEqual((result.severity_applied, result.duration_rounds), (9, 6))
        self.assertEqual(seen, [self.target])

    def test_a_team_lane_row_ignores_the_target_bonus(self) -> None:
        TechniqueAppliedConditionFactory(
            technique=self.technique,
            condition=self.cond,
            target_kind=ConditionTargetKind.ALLY,
            base_severity=1,
            base_duration_rounds=3,
        )
        with (
            patch("world.conditions.models.ConditionModifierEffect.objects.filter") as team_filter,
            patch("world.conditions.services.priced_percent_severity", return_value=7),
        ):
            team_filter.return_value.exists.return_value = True
            [result] = self._apply(target_bonus=lambda _target: (9, 9))
        self.assertEqual((result.severity_applied, result.duration_rounds), (7, 3))

    def test_removed_rows_override_strips_a_condition_the_technique_does_not_name(self) -> None:
        other = TechniqueFactory(gift=GiftFactory())
        cond = ConditionTemplateFactory(name="VowSeamStrip")
        row = TechniqueRemovedConditionFactory(
            technique=other, condition=cond, target_kind=ConditionTargetKind.ALLY
        )
        with (
            patch(
                "world.magic.services.condition_application.get_condition_instance",
                return_value=object(),
            ),
            patch(
                "world.magic.services.condition_application.remove_condition", return_value=True
            ) as removed,
        ):
            results = remove_technique_conditions(
                technique=self.technique,
                success_level=1,
                effective_power=0,
                targets_by_kind={ConditionTargetKind.ALLY: [self.target]},
                source_character=self.caster,
                removed_condition_rows=[row],
            )
        self.assertEqual([r.success for r in results], [True])
        removed.assert_called_once()
        self.assertEqual(removed.call_args.args[:2], (self.target, cond))

    def test_empty_removed_rows_override_removes_nothing_even_if_technique_has_rows(self) -> None:
        TechniqueRemovedConditionFactory(
            technique=self.technique,
            condition=ConditionTemplateFactory(name="VowSeamOwn"),
            target_kind=ConditionTargetKind.ALLY,
        )
        results = remove_technique_conditions(
            technique=self.technique,
            success_level=1,
            effective_power=0,
            targets_by_kind={ConditionTargetKind.ALLY: [self.target]},
            source_character=self.caster,
            removed_condition_rows=[],
        )
        self.assertEqual(results, [])


class BonusedNumbersTests(TestCase):
    """#4822: a bonus on a condition's severity or duration, and the floor of 1."""

    def test_a_row_without_a_duration_keeps_none(self) -> None:
        self.assertIsNone(bonused_duration(None, 1))
        self.assertIsNone(bonused_duration(None, -5))

    def test_a_negative_duration_bonus_floors_at_one(self) -> None:
        self.assertEqual(bonused_duration(3, -10), 1)

    def test_a_positive_duration_bonus_adds(self) -> None:
        self.assertEqual(bonused_duration(3, 2), 5)

    def test_a_negative_severity_bonus_floors_at_one(self) -> None:
        self.assertEqual(bonused_severity(2, -10), 1)

    def test_a_positive_severity_bonus_adds(self) -> None:
        self.assertEqual(bonused_severity(2, 3), 5)
