"""Unit tests for CombatTechniqueResolver.

Each test isolates one method. Integration through use_technique is in
test_combat_magic_integration.py.
"""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.test import TestCase
from evennia.utils.test_resources import EvenniaTestCase

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome, make_check_result
from world.combat.constants import ActionCategory, OpponentStatus, OpponentTier
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
    combat_result_for,
)
from world.combat.models import CombatRoundAction
from world.combat.services import CombatTechniqueResolver
from world.combat.services.techniques.technique_resolver import TechniqueDamageBonus
from world.combat.test_helpers import damage_dealt_by, seed_damage_levels
from world.combat.types import SpectacleShift
from world.conditions.factories import DamageTypeFactory
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    EffectTypeFactory,
    GiftFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
    TechniqueMoraleEffectFactory,
)
from world.magic.types.power_ledger import PowerLedger
from world.mechanics.constants import MANEUVER_EFFECT_CATEGORY_NAME, EffectKind
from world.mechanics.effect_targets import technique_effect_total
from world.mechanics.factories import (
    ModifierCategoryFactory,
    ModifierTargetFactory,
    ObjectPropertyFactory,
    PropertyDamageModifierFactory,
    PropertyFactory,
)
from world.traits.services import ensure_canonical_check_outcome


def _ledger(power: int) -> PowerLedger:
    """Minimal cast-level ledger whose total matches the injected power."""
    return PowerLedger(entries=(), total=power)


def _build_resolver(
    *,
    pull_flat_bonus: int = 0,
    base_power: int = 20,
    effort_level: str = EffortLevel.MEDIUM,
):
    """Helper to build a CombatTechniqueResolver with sane defaults."""
    encounter = CombatEncounterFactory(round_number=1)
    pool = ThreatPoolFactory()
    ThreatPoolEntryFactory(pool=pool, base_damage=30)
    opponent = CombatOpponentFactory(
        encounter=encounter,
        tier=OpponentTier.MOOK,
        health=50,
        max_health=50,
        threat_pool=pool,
    )
    sheet = CharacterSheetFactory()
    participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
    technique = TechniqueFactory(
        gift=GiftFactory(),
        effect_type=EffectTypeFactory(name="Attack", base_power=base_power),
    )
    action = CombatRoundAction.objects.create(
        participant=participant,
        round_number=1,
        focused_category=ActionCategory.PHYSICAL,
        focused_action=technique,
        focused_opponent_target=opponent,
        effort_level=effort_level,
    )
    return CombatTechniqueResolver(
        participant=participant,
        action=action,
        pull_flat_bonus=pull_flat_bonus,
        fatigue_category=ActionCategory.PHYSICAL,
        # A real CheckType (not MagicMock) so _roll_check exercises the live
        # collect_check_modifiers path — equipment/character branches run for
        # real instead of being skipped by the isinstance(check_type, Model)
        # guard. The guard remains for callers that legitimately mock the
        # pipeline; this helper no longer relies on it (#867).
        offense_check_type=CheckTypeFactory(),
        offense_check_fn=None,
    )


def _related_pull_effect(resolver: CombatTechniqueResolver, pull, **kwargs):
    """A committed pull effect whose thread is on the resolver's technique (#5066).

    A pull's bonus reaches only the uses its threads relate to, so the thread is a
    TECHNIQUE thread of the participant's on the technique being cast.
    """
    from world.combat.factories import CombatPullResolvedEffectFactory
    from world.magic.constants import TargetKind
    from world.magic.factories import ThreadFactory
    from world.magic.models import Thread

    # One thread per anchor (#5123): a second effect on the same technique shares it.
    thread = Thread.objects.filter(
        owner=resolver.participant.character_sheet,
        target_kind=TargetKind.TECHNIQUE,
        target_technique=resolver.action.focused_action,
    ).first() or ThreadFactory(
        owner=resolver.participant.character_sheet,
        target_kind=TargetKind.TECHNIQUE,
        target_trait=None,
        target_technique=resolver.action.focused_action,
    )
    return CombatPullResolvedEffectFactory(pull=pull, source_thread=thread, **kwargs)


class CombatTechniqueResolverRollCheckTests(TestCase):
    def test_pull_bonus_added_to_extra_modifiers(self) -> None:
        """A pull_flat_bonus of 3 must reach perform_check via extra_modifiers."""
        resolver = _build_resolver(pull_flat_bonus=3)

        with patch("world.combat.services.perform_check") as mock_perform:
            mock_perform.return_value = MagicMock(success_level=2, outcome=None)
            resolver._roll_check()

        kwargs = mock_perform.call_args.kwargs
        # extra_modifiers contains the pull bonus only — effort is threaded
        # separately via the effort_level kwarg (#3066), not folded in here.
        self.assertGreaterEqual(kwargs["extra_modifiers"], 3)

    def test_effort_threaded_via_effort_level_param(self) -> None:
        """#3066: effort must reach perform_check via its own effort_level kwarg —
        NOT as a caller-side EFFORT ModifierContribution/extra_modifiers fold, which
        would double-count the roll bonus now that perform_check applies
        EFFORT_CHECK_MODIFIER internally whenever effort_level is passed."""
        from world.checks.constants import ModifierSourceKind

        resolver = _build_resolver(pull_flat_bonus=3, effort_level=EffortLevel.HIGH)

        captured: dict = {}
        from world.checks import services as checks_services

        real_collect = checks_services.collect_check_modifiers

        def _spy_collect(sheet, check_type, **kwargs):
            captured["extra_contributions"] = kwargs.get("extra_contributions")
            return real_collect(sheet, check_type, **kwargs)

        with (
            patch("world.combat.services.perform_check") as mock_perform,
            patch(
                "world.combat.services.collect_check_modifiers",
                side_effect=_spy_collect,
            ),
        ):
            mock_perform.return_value = MagicMock(success_level=2, outcome=None)
            resolver._roll_check()

        # No EFFORT-kind contribution is folded into collect_check_modifiers anymore.
        extras = captured["extra_contributions"]
        effort_contribs = [c for c in extras if c.source_kind == ModifierSourceKind.EFFORT]
        self.assertEqual(len(effort_contribs), 0)

        # effort_level reaches perform_check directly instead.
        self.assertEqual(mock_perform.call_args.kwargs["effort_level"], EffortLevel.HIGH)
        # Bare character: breakdown total carries only the pull bonus == 3.
        self.assertEqual(mock_perform.call_args.kwargs["extra_modifiers"], 3)

    def test_situation_ctx_threaded_with_live_round_context(self) -> None:
        """#2536 Task 5: _roll_check must thread a SituationContext into
        perform_check whose .resolution wraps the resolver's own participant
        (a real CombatRoundContext, not None) and whose .holder/.subject are
        the checking character's own sheet — the check-side sibling of
        resolve_combat_technique's POWER_BONUS situation_ctx threading."""
        from world.combat.round_context import CombatRoundContext
        from world.covenants.perks.context import SituationContext

        resolver = _build_resolver()

        with patch("world.combat.services.perform_check") as mock_perform:
            mock_perform.return_value = MagicMock(success_level=2, outcome=None)
            resolver._roll_check()

        situation_ctx = mock_perform.call_args.kwargs["situation_ctx"]
        self.assertIsInstance(situation_ctx, SituationContext)
        self.assertEqual(situation_ctx.holder, resolver.participant.character_sheet)
        self.assertEqual(situation_ctx.subject, resolver.participant.character_sheet)
        self.assertIsInstance(situation_ctx.resolution, CombatRoundContext)
        self.assertEqual(situation_ctx.resolution.participant, resolver.participant)

    def test_pull_bonus_routed_as_labeled_contribution(self) -> None:
        """pull_flat_bonus must be expressed as a labeled PULL ModifierContribution
        routed through collect_check_modifiers, so the recorded breakdown is
        exhaustive — its total alone equals extra_modifiers (no out-of-band additive
        the provenance UI can't see)."""
        from world.checks.constants import ModifierSourceKind

        resolver = _build_resolver(pull_flat_bonus=5, effort_level=EffortLevel.MEDIUM)

        captured: dict = {}
        from world.checks import services as checks_services

        real_collect = checks_services.collect_check_modifiers

        def _spy_collect(sheet, check_type, **kwargs):
            captured["extra_contributions"] = kwargs.get("extra_contributions")
            return real_collect(sheet, check_type, **kwargs)

        with (
            patch("world.combat.services.perform_check") as mock_perform,
            patch(
                "world.combat.services.collect_check_modifiers",
                side_effect=_spy_collect,
            ),
        ):
            mock_perform.return_value = MagicMock(success_level=2, outcome=None)
            resolver._roll_check()

        extras = captured["extra_contributions"]
        pull_contribs = [c for c in extras if c.source_kind == ModifierSourceKind.PULL]
        self.assertEqual(len(pull_contribs), 1)
        self.assertEqual(pull_contribs[0].value, 5)
        self.assertEqual(pull_contribs[0].source_label, "Combat pull")
        # MEDIUM effort = 0, bare character → breakdown total alone carries the pull,
        # so extra_modifiers == 5 with no separate additive term.
        self.assertEqual(mock_perform.call_args.kwargs["extra_modifiers"], 5)

    def test_offense_passes_encounter_scene(self) -> None:
        """The offense roll hands the encounter's scene to collect_check_modifiers,
        so the perceiving society (and thus the fashion bonus) is derived from
        scene context (#750)."""
        from world.checks import services as checks_services
        from world.scenes.factories import SceneFactory

        resolver = _build_resolver()
        scene = SceneFactory()
        resolver.participant.encounter.scene = scene
        resolver.participant.encounter.save(update_fields=["scene"])

        captured: dict = {}
        real_collect = checks_services.collect_check_modifiers

        def _spy_collect(sheet, check_type, **kwargs):
            captured["scene"] = kwargs.get("scene")
            return real_collect(sheet, check_type, **kwargs)

        with (
            patch("world.combat.services.perform_check") as mock_perform,
            patch(
                "world.combat.services.collect_check_modifiers",
                side_effect=_spy_collect,
            ),
        ):
            mock_perform.return_value = MagicMock(success_level=2, outcome=None)
            resolver._roll_check()

        self.assertEqual(captured["scene"], scene)


class CombatTechniqueResolverApplyDamageTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

    def test_apply_damage_returns_damage_results_when_target_alive(self) -> None:
        resolver = _build_resolver()
        results = damage_dealt_by(resolver)
        self.assertEqual(len(results), 1)
        self.assertGreater(results[0].damage_dealt, 0)

    def test_apply_damage_skips_defeated_target(self) -> None:
        resolver = _build_resolver()
        target = resolver.action.focused_opponent_target
        target.status = OpponentStatus.DEFEATED
        target.save(update_fields=["status"])
        self.assertEqual(damage_dealt_by(resolver), [])

    def test_apply_damage_returns_empty_on_miss(self) -> None:
        resolver = _build_resolver()
        self.assertEqual(damage_dealt_by(resolver, "Failure"), [])

    def test_apply_damage_returns_empty_when_no_target(self) -> None:
        resolver = _build_resolver()
        # Remove the opponent target from the action
        resolver.action.focused_opponent_target = None
        self.assertEqual(damage_dealt_by(resolver), [])

    def test_a_partial_success_attack_is_a_miss(self) -> None:
        """Only an attack that is at least a Success lands (#5424): a Partial Success one
        deals nothing, where it used to deal half."""
        resolver = _build_resolver(base_power=20)
        self.assertEqual(damage_dealt_by(resolver, "Partial Success"), [])


class CombatTechniqueResolverApplyConditionsTests(TestCase):
    def test_apply_conditions_stub_returns_empty_list(self) -> None:
        resolver = _build_resolver()
        check = MagicMock(success_level=2, outcome=None)
        results, _removed = resolver._apply_conditions(check, eff_intensity=0)
        self.assertEqual(results, [])


class ApplyConditionsTests(TestCase):
    """Tests for CombatTechniqueResolver._apply_conditions (real implementation)."""

    def setUp(self) -> None:
        from decimal import Decimal

        from world.conditions.factories import ConditionTemplateFactory
        from world.magic.factories import TechniqueAppliedConditionFactory

        self.resolver = _build_resolver()
        self.technique = self.resolver.action.focused_action

        # Two conditions on the technique so tests can use either or both.
        self.cond_a = ConditionTemplateFactory(
            name="TestCondA",
            default_duration_value=2,
        )
        self.cond_b = ConditionTemplateFactory(
            name="TestCondB",
            default_duration_value=3,
        )
        self.TechniqueAppliedConditionFactory = TechniqueAppliedConditionFactory
        self.Decimal = Decimal

    def _make_applied_condition_row(self, **kwargs):
        return self.TechniqueAppliedConditionFactory(
            technique=self.technique,
            **kwargs,
        )

    def test_returns_empty_when_no_rows(self) -> None:
        """Technique with no condition_applications rows returns []."""
        check = MagicMock(success_level=2, outcome=None)
        results, _removed = self.resolver._apply_conditions(check, eff_intensity=0)
        self.assertEqual(results, [])

    def test_skips_condition_below_minimum_sl(self) -> None:
        """Rows whose minimum_success_level exceeds the check SL are skipped."""
        # SL=1: cond_a (min_sl=1) applies, cond_b (min_sl=2) is skipped.
        self._make_applied_condition_row(
            condition=self.cond_a,
            target_kind="enemy",
            minimum_success_level=1,
        )
        self._make_applied_condition_row(
            condition=self.cond_b,
            target_kind="enemy",
            minimum_success_level=2,
        )

        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            from world.conditions.types import ApplyConditionResult

            mock_bulk.return_value = [ApplyConditionResult(success=True)]
            check = MagicMock(success_level=1, outcome=None)
            results, _removed = self.resolver._apply_conditions(check, eff_intensity=0)

        # Only one row passed the SL gate → bulk called with one application
        self.assertEqual(len(results), 1)
        call_args = mock_bulk.call_args[0][0]
        self.assertEqual(len(call_args), 1)
        self.assertEqual(call_args[0].template, self.cond_a)

    def test_applies_enemy_targeted_condition(self) -> None:
        """A ENEMY-kind row lands on the focused opponent's ObjectDB."""
        from world.conditions.types import AppliedConditionResult, ApplyConditionResult

        self._make_applied_condition_row(
            condition=self.cond_a,
            target_kind="enemy",
            minimum_success_level=1,
        )
        expected_target = self.resolver.action.focused_opponent_target.objectdb

        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            mock_bulk.return_value = [ApplyConditionResult(success=True)]
            check = MagicMock(success_level=2, outcome=None)
            results, _removed = self.resolver._apply_conditions(check, eff_intensity=0)

        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertIsInstance(result, AppliedConditionResult)
        self.assertEqual(result.target, expected_target)
        self.assertEqual(result.condition, self.cond_a)
        self.assertTrue(result.success)

    def test_applies_self_targeted_condition(self) -> None:
        """A SELF-kind row lands on the caster's ObjectDB."""
        self._make_applied_condition_row(
            condition=self.cond_a,
            target_kind="self",
            minimum_success_level=1,
        )
        expected_target = self.resolver.participant.character_sheet.character

        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            from world.conditions.types import ApplyConditionResult

            mock_bulk.return_value = [ApplyConditionResult(success=True)]
            check = MagicMock(success_level=1, outcome=None)
            results, _removed = self.resolver._apply_conditions(check, eff_intensity=0)

        self.assertEqual(len(results), 1)
        call_args = mock_bulk.call_args[0][0]
        self.assertEqual(call_args[0].target, expected_target)

    def test_applies_ally_targeted_condition(self) -> None:
        """An ALLY-kind row lands on the focused_ally_target's ObjectDB."""
        from world.character_sheets.factories import CharacterSheetFactory
        from world.combat.factories import CombatParticipantFactory

        ally_sheet = CharacterSheetFactory()
        ally_participant = CombatParticipantFactory(
            encounter=self.resolver.participant.encounter,
            character_sheet=ally_sheet,
        )
        # Set the action's ally target
        self.resolver.action.focused_opponent_target = None
        self.resolver.action.focused_ally_target = ally_participant
        self.resolver.action.save(update_fields=["focused_opponent_target", "focused_ally_target"])

        self._make_applied_condition_row(
            condition=self.cond_a,
            target_kind="ally",
            minimum_success_level=1,
        )
        expected_target = ally_sheet.character

        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            from world.conditions.types import ApplyConditionResult

            mock_bulk.return_value = [ApplyConditionResult(success=True)]
            check = MagicMock(success_level=2, outcome=None)
            results, _removed = self.resolver._apply_conditions(check, eff_intensity=0)

        self.assertEqual(len(results), 1)
        call_args = mock_bulk.call_args[0][0]
        self.assertEqual(call_args[0].target, expected_target)

    def test_skips_defeated_enemy(self) -> None:
        """Enemy-kind rows are skipped when the opponent is DEFEATED."""
        self._make_applied_condition_row(
            condition=self.cond_a,
            target_kind="enemy",
            minimum_success_level=1,
        )
        opponent = self.resolver.action.focused_opponent_target
        opponent.status = OpponentStatus.DEFEATED
        opponent.save(update_fields=["status"])

        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            check = MagicMock(success_level=2, outcome=None)
            results, _removed = self.resolver._apply_conditions(check, eff_intensity=0)

        mock_bulk.assert_not_called()
        self.assertEqual(results, [])

    def test_severity_uses_effective_power(self) -> None:
        """severity_intensity_multiplier scales with effective power."""
        from decimal import Decimal

        self._make_applied_condition_row(
            condition=self.cond_a,
            target_kind="enemy",
            minimum_success_level=1,
            base_severity=2,
            severity_intensity_multiplier=Decimal("1.0"),
            severity_per_extra_sl=0,
        )

        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            from world.conditions.types import ApplyConditionResult

            mock_bulk.return_value = [ApplyConditionResult(success=True)]
            check = MagicMock(success_level=1, outcome=None)
            results, _removed = self.resolver._apply_conditions(check, eff_intensity=5)

        # base_severity=2, effective_power=5 * multiplier=1.0 = 5, total = 7
        call_args = mock_bulk.call_args[0][0]
        self.assertEqual(call_args[0].severity, 7)
        self.assertEqual(len(results), 1)

    def test_duration_falls_back_to_condition_default(self) -> None:
        """When base_duration_rounds is None, falls back to condition.default_duration_value."""
        self._make_applied_condition_row(
            condition=self.cond_a,  # default_duration_value=2
            target_kind="enemy",
            minimum_success_level=1,
            base_duration_rounds=None,
            duration_intensity_multiplier=self.Decimal("0"),
            duration_per_extra_sl=0,
        )

        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            from world.conditions.types import ApplyConditionResult

            mock_bulk.return_value = [ApplyConditionResult(success=True)]
            check = MagicMock(success_level=1, outcome=None)
            results, _removed = self.resolver._apply_conditions(check, eff_intensity=0)

        call_args = mock_bulk.call_args[0][0]
        # cond_a.default_duration_value=2
        self.assertEqual(call_args[0].duration_rounds, 2)
        self.assertEqual(len(results), 1)

    def test_success_field_mirrors_bulk_result(self) -> None:
        """AppliedConditionResult.success mirrors the bulk result's success field."""
        self._make_applied_condition_row(
            condition=self.cond_a,
            target_kind="enemy",
            minimum_success_level=1,
        )

        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            from world.conditions.types import ApplyConditionResult

            mock_bulk.return_value = [ApplyConditionResult(success=False)]
            check = MagicMock(success_level=2, outcome=None)
            results, _removed = self.resolver._apply_conditions(check, eff_intensity=0)

        self.assertEqual(len(results), 1)
        self.assertFalse(results[0].success)

    def test_no_opponent_target_skips_enemy_row(self) -> None:
        """ENEMY-kind row is skipped when focused_opponent_target is None."""
        self._make_applied_condition_row(
            condition=self.cond_a,
            target_kind="enemy",
            minimum_success_level=1,
        )
        self.resolver.action.focused_opponent_target = None
        self.resolver.action.save(update_fields=["focused_opponent_target"])

        with patch("world.magic.services.condition_application.bulk_apply_conditions") as mock_bulk:
            check = MagicMock(success_level=2, outcome=None)
            results, _removed = self.resolver._apply_conditions(check, eff_intensity=0)

        mock_bulk.assert_not_called()
        self.assertEqual(results, [])

    def test_forwards_eff_intensity_to_treatments_and_removal(self) -> None:
        """#3391: _apply_conditions forwards its own eff_intensity into both
        apply_technique_treatments and remove_technique_conditions — the combat
        path's power leg for dispel/treatment, mirroring the standalone-cast seam.
        """
        check = MagicMock(success_level=2, outcome=None)
        with (
            patch(
                "world.magic.services.condition_application.apply_technique_treatments"
            ) as mock_treatments,
            patch(
                "world.magic.services.condition_application.remove_technique_conditions"
            ) as mock_removed,
        ):
            mock_treatments.return_value = []
            mock_removed.return_value = []
            self.resolver._apply_conditions(check, eff_intensity=42)

        self.assertEqual(mock_treatments.call_args.kwargs["eff_intensity"], 42)
        self.assertEqual(mock_removed.call_args.kwargs["eff_intensity"], 42)


class CombatTechniqueResolverCallTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

    def test_call_returns_resolution_with_all_fields(self) -> None:
        resolver = _build_resolver(pull_flat_bonus=2, base_power=20)

        with force_every_check_outcome(ensure_canonical_check_outcome("Success")):
            result = resolver(power=5, ledger=_ledger(5))

        self.assertGreater(result.scaled_damage, 0)
        self.assertEqual(result.pull_flat_bonus, 2)
        self.assertEqual(len(result.damage_results), 1)
        self.assertEqual(result.applied_conditions, [])
        self.assertIsNotNone(result.check_result)


class ApplyMoraleTests(TestCase):
    """The cast's own morale row shakes the opponent it resolves on (#4619)."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

    def test_apply_morale_records_each_opponent_before_and_after(self) -> None:
        resolver = _build_resolver()
        opponent = resolver.action.focused_opponent_target
        TechniqueMoraleEffectFactory(
            technique=resolver.action.focused_action, base_morale=30, minimum_success_level=1
        )
        check = MagicMock(success_level=1, outcome=None)

        shifts = resolver._apply_morale(check, eff_intensity=0)

        self.assertEqual(shifts, [SpectacleShift(opponent.pk, "steady", "falter")])
        opponent.refresh_from_db()
        self.assertEqual(opponent.morale, 40)

    def test_the_resolution_carries_the_shifts(self) -> None:
        resolver = _build_resolver()
        opponent = resolver.action.focused_opponent_target
        TechniqueMoraleEffectFactory(
            technique=resolver.action.focused_action, base_morale=30, minimum_success_level=1
        )

        with force_every_check_outcome(ensure_canonical_check_outcome("Success")):
            result = resolver(power=0, ledger=_ledger(0))

        self.assertEqual(result.morale_shifts, [SpectacleShift(opponent.pk, "steady", "falter")])

    def test_a_group_cast_skips_an_ally_side_summon_and_a_charmed_enemy(self) -> None:
        from actions.constants import ActionTargetType
        from world.combat.constants import CombatAllegiance
        from world.combat.models import CombatRoundActionTarget
        from world.conditions.constants import Allegiance
        from world.conditions.factories import (
            ConditionInstanceFactory,
            ConditionTemplateFactory,
        )

        resolver = _build_resolver()
        technique = resolver.action.focused_action
        technique.target_type = ActionTargetType.FILTERED_GROUP
        technique.save()
        encounter = resolver.participant.encounter
        summon = CombatOpponentFactory(
            encounter=encounter, tier=OpponentTier.MOOK, allegiance=CombatAllegiance.ALLY
        )
        charmed = CombatOpponentFactory(encounter=encounter, tier=OpponentTier.MOOK)
        ConditionInstanceFactory(
            target=charmed.objectdb,
            condition=ConditionTemplateFactory(sets_allegiance=Allegiance.ALLY_OF_CASTER),
        )
        for opponent in (summon, charmed):
            CombatRoundActionTarget.objects.create(action=resolver.action, opponent=opponent)
        TechniqueMoraleEffectFactory(technique=technique, base_morale=30, minimum_success_level=1)

        shifts = resolver._apply_morale(MagicMock(success_level=1, outcome=None), eff_intensity=0)

        self.assertEqual(shifts, [])
        summon.refresh_from_db()
        charmed.refresh_from_db()
        self.assertEqual((summon.morale, charmed.morale), (70, 70))

    def test_an_opponent_whose_state_does_not_change_records_no_shift(self) -> None:
        resolver = _build_resolver()
        opponent = resolver.action.focused_opponent_target
        opponent.morale = 0
        opponent.save()
        TechniqueMoraleEffectFactory(
            technique=resolver.action.focused_action, base_morale=30, minimum_success_level=1
        )

        shifts = resolver._apply_morale(MagicMock(success_level=1, outcome=None), eff_intensity=0)

        self.assertEqual(shifts, [])


class SumActiveFlatBonusesTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

    def test_returns_zero_when_no_pulls(self) -> None:
        from world.combat.services import _sum_active_flat_bonuses

        resolver = _build_resolver()
        self.assertEqual(
            _sum_active_flat_bonuses(
                resolver.participant,
                technique=resolver.action.focused_action,
                cast_check=None,
            ),
            0,
        )

    def test_a_thread_contributes_one_boost_however_many_effects_it_carries(self) -> None:
        """Two flat effects of 4 and 2 on one thread are one boost of 4 (#5424, ruling 25):
        a thread is read once, never as the sum of its tiers."""
        from world.combat.factories import (
            CombatPullFactory,
        )
        from world.combat.services import _sum_active_flat_bonuses
        from world.magic.constants import EffectKind

        resolver = _build_resolver()
        pull = CombatPullFactory(
            participant=resolver.participant,
            round_number=resolver.participant.encounter.round_number,
        )
        _related_pull_effect(resolver, pull, kind=EffectKind.FLAT_BONUS, scaled_value=4)
        _related_pull_effect(resolver, pull, kind=EffectKind.FLAT_BONUS, scaled_value=2)

        resolver.participant.character_sheet.character.combat_pulls.invalidate()

        self.assertEqual(
            _sum_active_flat_bonuses(
                resolver.participant,
                technique=resolver.action.focused_action,
                cast_check=None,
            ),
            4,
        )

    def test_ignores_non_flat_bonus_kinds(self) -> None:
        from world.combat.factories import (
            CombatPullFactory,
            CombatPullResolvedEffectFactory,
        )
        from world.combat.services import _sum_active_flat_bonuses
        from world.magic.constants import EffectKind, VitalBonusTarget

        resolver = _build_resolver()
        pull = CombatPullFactory(
            participant=resolver.participant,
            round_number=resolver.participant.encounter.round_number,
        )
        CombatPullResolvedEffectFactory(
            pull=pull,
            kind=EffectKind.VITAL_BONUS,
            scaled_value=99,
            vital_target=VitalBonusTarget.MAX_HEALTH,
        )
        resolver.participant.character_sheet.character.combat_pulls.invalidate()

        self.assertEqual(
            _sum_active_flat_bonuses(
                resolver.participant,
                technique=resolver.action.focused_action,
                cast_check=None,
            ),
            0,
        )


class PullWideBonusTests(TestCase):
    """A distinction's bonus folded into a pull follows the pull, not its filed thread.

    ``_fold_distinction_pull_bonus`` files the bonus under the pull's first thread with
    no ``authored_value``; it reaches a use when any of the pull's threads relates to it
    (#5067). Unit-kept: no journey authors the distinction modifier that makes the row.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

    def test_counts_when_any_thread_of_the_pull_relates(self) -> None:
        from world.combat.factories import CombatPullFactory, CombatPullResolvedEffectFactory
        from world.combat.services import _sum_active_flat_bonuses
        from world.magic.constants import EffectKind
        from world.magic.factories import ThreadFactory

        # (has a related thread too, expected total): the bonus alone on an unrelated
        # thread reaches nothing; beside a related thread it reaches the cast.
        for with_related, expected in ((False, 0), (True, 7)):
            resolver = _build_resolver()
            pull = CombatPullFactory(
                participant=resolver.participant,
                round_number=resolver.participant.encounter.round_number,
            )
            unrelated = ThreadFactory(owner=resolver.participant.character_sheet)
            pull.threads.add(unrelated, through_defaults={"paying_resonance": unrelated.resonance})
            CombatPullResolvedEffectFactory(
                pull=pull,
                source_thread=unrelated,
                kind=EffectKind.FLAT_BONUS,
                authored_value=None,
                scaled_value=5,
            )
            if with_related:
                related = _related_pull_effect(
                    resolver, pull, kind=EffectKind.FLAT_BONUS, scaled_value=2
                )
                pull.threads.add(
                    related.source_thread,
                    through_defaults={"paying_resonance": related.source_thread.resonance},
                )
            resolver.participant.character_sheet.character.combat_pulls.invalidate()

            total = _sum_active_flat_bonuses(
                resolver.participant, technique=resolver.action.focused_action, cast_check=None
            )

            self.assertEqual(total, expected, with_related)


class BuildCombatResultTests(TestCase):
    def test_cancelled_returns_empty_damage_results(self) -> None:
        from world.combat.services import _build_combat_result
        from world.magic.types import AnimaCostResult, TechniqueUseResult

        resolver = _build_resolver()
        cost = AnimaCostResult(
            base_cost=1,
            effective_cost=1,
            control_delta=0,
            current_anima=10,
            deficit=0,
        )
        cancelled = TechniqueUseResult(
            anima_cost=cost,
            confirmed=False,
            resolution_result=None,
            technique=resolver.action.focused_action,
        )

        result = _build_combat_result(cancelled, resolver)
        self.assertEqual(result.damage_results, [])
        self.assertEqual(result.applied_conditions, [])
        self.assertIs(result.technique_use_result, cancelled)

    def test_confirmed_extracts_damage_results_from_resolution(self) -> None:
        from world.combat.services import _build_combat_result
        from world.combat.types import CombatTechniqueResolution
        from world.magic.types import AnimaCostResult, TechniqueUseResult

        resolver = _build_resolver()
        cost = AnimaCostResult(
            base_cost=1,
            effective_cost=1,
            control_delta=0,
            current_anima=10,
            deficit=0,
        )
        damage_results = [MagicMock(damage_dealt=5)]
        resolution = CombatTechniqueResolution(
            check_result=make_check_result(2),
            damage_results=damage_results,
            applied_conditions=[],
            pull_flat_bonus=0,
            scaled_damage=20,
        )
        confirmed = TechniqueUseResult(
            anima_cost=cost,
            confirmed=True,
            resolution_result=resolution,
            technique=resolver.action.focused_action,
        )

        result = _build_combat_result(confirmed, resolver)
        self.assertEqual(result.damage_results, damage_results)
        self.assertEqual(result.applied_conditions, [])
        self.assertIs(result.technique_use_result, confirmed)


class NonAttackPCActionRoutingTests(TestCase):
    """Integration: _resolve_pc_action routes non-attack techniques through the
    magic pipeline (no more silent no-op for base_power=None)."""

    def test_non_attack_technique_routes_through_pipeline(self) -> None:
        """A Buff technique (base_power=None) must reach resolve_combat_technique.

        We mock resolve_combat_technique at the services module level to verify
        it is called regardless of whether the effect type has a base_power.
        This isolates the routing logic from the full magic pipeline.
        """
        from world.combat.services import _resolve_pc_action
        from world.combat.types import CombatTechniqueResolution

        # Build encounter / participant / technique (no base_power => non-attack)
        # action_template with check_type is required — _resolve_pc_action derives
        # offense_check_type via resolve_cast_check, which falls back to
        # technique.action_template.check_type because this caster has no Path
        # (#5394).
        check_type = CheckTypeFactory()
        encounter = CombatEncounterFactory(round_number=1)
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
        technique = TechniqueFactory(
            gift=GiftFactory(),
            effect_type=EffectTypeFactory(name="Buff", base_power=None),
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        action = CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=None,
            effort_level=EffortLevel.MEDIUM,
        )

        fake_resolution = CombatTechniqueResolution(
            check_result=make_check_result(2),
            damage_results=[],
            applied_conditions=[],
            pull_flat_bonus=0,
            scaled_damage=0,
        )

        with patch("world.combat.services.resolve_combat_technique") as mock_resolve:
            mock_resolve.return_value = combat_result_for(fake_resolution)
            outcome = _resolve_pc_action(
                participant=participant,
                action=action,
                offense_check_fn=None,
            )

        # resolve_combat_technique must have been called — non-attack no longer a no-op
        mock_resolve.assert_called_once()
        call_kwargs = mock_resolve.call_args.kwargs
        self.assertIs(call_kwargs["participant"], participant)
        self.assertIs(call_kwargs["action"], action)
        # the cast check is sourced from the technique's action_template
        self.assertIs(call_kwargs["cast_check"].check_type, check_type)
        # outcome is returned cleanly (no exception)
        self.assertIsNotNone(outcome)

    def test_catalog_pool_technique_uses_same_check_type_as_default(self) -> None:
        """A technique whose action_template is a catalog entry resolves combat's
        offense_check_type identically to one on the shared default template —
        proves the catalog feature doesn't touch combat's check_type read."""
        from world.combat.services import _resolve_pc_action
        from world.combat.types import CombatTechniqueResolution
        from world.magic.seeds_cast import (
            ensure_technique_catalog_content,
            get_standalone_cast_template,
        )

        catalog_templates = ensure_technique_catalog_content()
        catalog_template = catalog_templates[0]

        # Prove the catalog/base check_type-sharing invariant directly, not just
        # that combat forwards whatever check_type the technique happens to carry.
        base_template = get_standalone_cast_template()
        self.assertEqual(catalog_template.check_type_id, base_template.check_type_id)

        encounter = CombatEncounterFactory(round_number=1)
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
        technique = TechniqueFactory(
            gift=GiftFactory(),
            effect_type=EffectTypeFactory(name="Buff", base_power=None),
            action_template=catalog_template,
        )
        action = CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=None,
            effort_level=EffortLevel.MEDIUM,
        )

        fake_resolution = CombatTechniqueResolution(
            check_result=make_check_result(2),
            damage_results=[],
            applied_conditions=[],
            pull_flat_bonus=0,
            scaled_damage=0,
        )

        with patch("world.combat.services.resolve_combat_technique") as mock_resolve:
            mock_resolve.return_value = combat_result_for(fake_resolution)
            _resolve_pc_action(participant=participant, action=action, offense_check_fn=None)

        call_kwargs = mock_resolve.call_args.kwargs
        self.assertIs(call_kwargs["cast_check"].check_type, catalog_template.check_type)


class ApplyDamageWithProfilesTests(EvenniaTestCase):
    """Resolver iterates damage_profiles instead of reading effect_type.base_power."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

    def test_skips_when_no_damage_profiles(self) -> None:
        """Technique with no damage_profiles deals nothing."""

        resolver = _build_resolver(base_power=20)
        # Remove the auto-seeded profile so there are none.
        resolver.action.focused_action.damage_profiles.all().delete()
        # Sanity: no profiles remain.
        self.assertEqual(resolver.action.focused_action.damage_profiles.count(), 0)
        self.assertEqual(damage_dealt_by(resolver), [])

    def test_single_component_deals_damage(self) -> None:
        resolver = _build_resolver(base_power=10)
        results = damage_dealt_by(resolver)
        self.assertEqual(len(results), 1)
        self.assertGreater(results[0].damage_dealt, 0)

    def test_below_min_sl_yields_no_damage(self) -> None:
        """A profile whose minimum_success_level the attack does not reach is skipped: a
        Success attack is level 1, so a profile asking for 2 waits for a critical one."""
        from world.magic.factories import TechniqueDamageProfileFactory

        resolver = _build_resolver(base_power=20)
        # Replace auto-seeded profile with one that requires SL>=2.
        resolver.action.focused_action.damage_profiles.all().delete()
        TechniqueDamageProfileFactory(
            technique=resolver.action.focused_action,
            base_damage=20,
            minimum_success_level=2,
        )
        self.assertEqual(damage_dealt_by(resolver, "Success"), [])
        self.assertEqual(len(damage_dealt_by(resolver, "Critical Success")), 1)

    def test_multi_component_damage(self) -> None:
        """2 profiles (default + fire) both apply → 2 OpponentDamageResults."""
        from world.conditions.factories import DamageTypeFactory
        from world.magic.factories import TechniqueDamageProfileFactory

        resolver = _build_resolver(base_power=10)
        # Auto-seeded profile is the first component. Add a second (fire).
        fire_damage_type = DamageTypeFactory(name="Fire")
        TechniqueDamageProfileFactory(
            technique=resolver.action.focused_action,
            base_damage=5,
            damage_type=fire_damage_type,
            minimum_success_level=1,
        )
        results = damage_dealt_by(resolver)
        self.assertEqual(len(results), 2)
        self.assertGreater(results[0].damage_dealt, 0)
        self.assertGreater(results[1].damage_dealt, 0)

    def test_subsequent_components_skip_after_target_defeated(self) -> None:
        """First component defeats the target; second component does not fire."""
        from world.conditions.factories import DamageTypeFactory
        from world.magic.factories import TechniqueDamageProfileFactory

        resolver = _build_resolver(base_power=10)
        # Give target just 1 HP so the first hit defeats it.
        target = resolver.action.focused_opponent_target
        target.health = 1
        target.save(update_fields=["health"])

        # Add a second profile — should be skipped after target is defeated.
        fire_damage_type = DamageTypeFactory(name="Fire2")
        TechniqueDamageProfileFactory(
            technique=resolver.action.focused_action,
            base_damage=5,
            damage_type=fire_damage_type,
            minimum_success_level=1,
        )
        # Only 1 result: the second profile was skipped because target was defeated.
        self.assertEqual(len(damage_dealt_by(resolver)), 1)

    def test_defeated_target_at_start_returns_empty(self) -> None:
        """Target already DEFEATED before the damage → returns []."""
        resolver = _build_resolver(base_power=20)
        target = resolver.action.focused_opponent_target
        target.status = OpponentStatus.DEFEATED
        target.save(update_fields=["status"])
        self.assertEqual(damage_dealt_by(resolver), [])


class CombatPullLedgerTests(TestCase):
    """CombatTechniqueResolver.__call__ threads a PowerLedger through the resolver.

    Verifies the result carries a ``power_ledger`` field, with no COMBAT_PULL entry and a
    total equal to the injected power. A pull's boost is a level term on the rolls and on
    the damage since #5424, never a second addition to the intensity.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

    def _call_resolver(self, resolver: CombatTechniqueResolver, power: int):
        ledger = _ledger(power)
        with force_every_check_outcome(ensure_canonical_check_outcome("Success")):
            return resolver(power=power, ledger=ledger)

    def test_result_carries_power_ledger_field(self) -> None:
        """Sanity: result.power_ledger is a PowerLedger instance."""
        from world.magic.types.power_ledger import PowerLedger

        resolver = _build_resolver(base_power=10)
        result = self._call_resolver(resolver, power=10)
        self.assertIsInstance(result.power_ledger, PowerLedger)

    def test_no_pulls_combat_pull_entry_absent(self) -> None:
        """With no INTENSITY_BUMP pulls, add(0) no-ops and COMBAT_PULL stage is absent."""
        from world.magic.constants import PowerStage

        resolver = _build_resolver(base_power=10)
        result = self._call_resolver(resolver, power=10)
        stages = [e.stage for e in result.power_ledger.entries]
        self.assertNotIn(PowerStage.COMBAT_PULL, stages)

    def test_no_pulls_ledger_total_equals_power(self) -> None:
        """With no pulls, power_ledger.total == the injected power."""
        resolver = _build_resolver(base_power=10)
        result = self._call_resolver(resolver, power=10)
        self.assertEqual(result.power_ledger.total, 10)


class CombatTechniqueResolverPropertyDamageBonusTest(TestCase):
    """_profile_damage folds Property-driven damage bonuses into the damage level (#1793)."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

    def _profile_damage(self, resolver, opponent, profile):
        from world.combat.services.damage_level import ImpactRoll

        return resolver._profile_damage(
            profile,
            None,
            opponent,
            impact=ImpactRoll(success_level=1, fraction=Decimal("0.5")),
            gatherer=resolver.damage_gatherer(inputs=None),
            weapon_item=None,
            technique_bonus=TechniqueDamageBonus.none(),
        )

    def _fire_profile(self, resolver, name):
        fire = DamageTypeFactory(name=name)
        profile = TechniqueDamageProfileFactory(
            technique=resolver.action.focused_action,
            damage_type=fire,
            base_damage=5,
            damage_intensity_multiplier=Decimal(0),
            damage_per_extra_sl=0,
            minimum_success_level=1,
        )
        return fire, profile

    def test_profile_damage_adds_property_bonus(self) -> None:
        resolver = _build_resolver(base_power=0)
        opponent = resolver.action.focused_opponent_target
        fire, profile = self._fire_profile(resolver, "Fire-crtest")
        plain, _ = self._profile_damage(resolver, opponent, profile)
        flammable = PropertyFactory(name="flammable-crtest")
        ObjectPropertyFactory(object=opponent.objectdb, property=flammable)
        PropertyDamageModifierFactory(property=flammable, damage_type=fire, modifier_value=10)

        scaled, resolved_type = self._profile_damage(resolver, opponent, profile)

        self.assertGreater(scaled, plain)  # the property's 10 points join the damage level
        self.assertEqual(resolved_type, fire)

    def test_profile_damage_zero_bonus_when_no_property(self) -> None:
        """A level 0 attacker's Success reads the level 1 range (10 to 15, so 13 at its
        middle) at level 0.3, against a level 1 mook's toughness of 1: 54 percent comes off
        13 and 6 is left."""
        resolver = _build_resolver(base_power=0)
        opponent = resolver.action.focused_opponent_target
        _fire, profile = self._fire_profile(resolver, "Fire-crtest-2")

        scaled, _resolved_type = self._profile_damage(resolver, opponent, profile)

        self.assertEqual(scaled, 6)


class TechniqueDamageBonusTests(TestCase):
    """The technique damage bonus is worked out once per damage type per cast (#4822)."""

    def test_for_type_computes_once_per_damage_type(self) -> None:
        resolver = _build_resolver(base_power=0)
        category = ModifierCategoryFactory(name=MANEUVER_EFFECT_CATEGORY_NAME)
        ModifierTargetFactory(
            category=category, name="Any damage", scope_effect_kind=EffectKind.DAMAGE
        )
        bonus = TechniqueDamageBonus.for_cast(
            resolver.participant.character_sheet, resolver.action.focused_action
        )

        with patch(
            "world.combat.services.techniques.technique_resolver.technique_effect_total",
            wraps=technique_effect_total,
        ) as total:
            bonus.for_type(1)
            bonus.for_type(1)
            bonus.for_type(2)

        self.assertEqual(total.call_count, 2)

    def _opponents_cost(self, *, opponent_scope: bool) -> int:
        """How many times two opponents' hits of one type run the modifier sum."""
        resolver = _build_resolver(base_power=0)
        category = ModifierCategoryFactory(name=MANEUVER_EFFECT_CATEGORY_NAME)
        ModifierTargetFactory(
            category=category, name="Any damage", scope_effect_kind=EffectKind.DAMAGE
        )
        if opponent_scope:
            ModifierTargetFactory(
                category=category,
                name="Damage versus abyssal",
                scope_effect_kind=EffectKind.DAMAGE,
                scope_opponent_property=PropertyFactory(name="Bonus Cost Abyssal"),
            )
        bonus = TechniqueDamageBonus.for_cast(
            resolver.participant.character_sheet, resolver.action.focused_action
        )
        opponent_a = ObjectDBFactory(db_key="Bonus Cost A")
        opponent_b = ObjectDBFactory(db_key="Bonus Cost B")

        with patch(
            "world.combat.services.techniques.technique_resolver.technique_effect_total",
            wraps=technique_effect_total,
        ) as total:
            bonus.for_type(1, opponent_a)
            bonus.for_type(1, opponent_b)
            bonus.for_type(1, opponent_a)

        return total.call_count

    def test_area_cast_without_opponent_scope_computes_once_per_type(self) -> None:
        self.assertEqual(self._opponents_cost(opponent_scope=False), 1)

    def test_opponent_scope_computes_once_per_opponent(self) -> None:
        self.assertEqual(self._opponents_cost(opponent_scope=True), 2)
