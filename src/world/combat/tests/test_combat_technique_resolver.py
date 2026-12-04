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
from world.checks.test_helpers import make_check_result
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
from world.combat.types import SpectacleShift
from world.conditions.factories import DamageSuccessLevelMultiplierFactory, DamageTypeFactory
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
        # Seed the DamageSuccessLevelMultiplier lookup so get_damage_multiplier
        # returns non-zero values under the new profiles-based pipeline.
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )

    def test_apply_damage_returns_damage_results_when_target_alive(self) -> None:
        resolver = _build_resolver()
        check = MagicMock(success_level=2, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        self.assertEqual(len(results), 1)
        self.assertGreater(results[0].damage_dealt, 0)

    def test_apply_damage_skips_defeated_target(self) -> None:
        resolver = _build_resolver()
        target = resolver.action.focused_opponent_target
        target.status = OpponentStatus.DEFEATED
        target.save(update_fields=["status"])
        check = MagicMock(success_level=2, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        self.assertEqual(results, [])

    def test_apply_damage_returns_empty_on_miss(self) -> None:
        resolver = _build_resolver()
        check = MagicMock(success_level=0, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        self.assertEqual(results, [])

    def test_apply_damage_returns_empty_when_no_target(self) -> None:
        resolver = _build_resolver()
        # Remove the opponent target from the action
        resolver.action.focused_opponent_target = None
        check = MagicMock(success_level=2, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        self.assertEqual(results, [])

    def test_apply_damage_half_on_partial_success(self) -> None:
        resolver = _build_resolver(base_power=20)
        check = MagicMock(success_level=1, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        self.assertEqual(len(results), 1)
        # half of 20 = 10, but actual damage_dealt may differ due to soak
        self.assertGreater(results[0].damage_dealt, 0)


class CombatTechniqueResolverApplyConditionsTests(TestCase):
    def test_apply_conditions_stub_returns_empty_list(self) -> None:
        resolver = _build_resolver()
        check = MagicMock(success_level=2, outcome=None)
        results, _removed = resolver._apply_conditions(check, effective_power=0)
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
        results, _removed = self.resolver._apply_conditions(check, effective_power=0)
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
            results, _removed = self.resolver._apply_conditions(check, effective_power=0)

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
            results, _removed = self.resolver._apply_conditions(check, effective_power=0)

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
            results, _removed = self.resolver._apply_conditions(check, effective_power=0)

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
            results, _removed = self.resolver._apply_conditions(check, effective_power=0)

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
            results, _removed = self.resolver._apply_conditions(check, effective_power=0)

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
            results, _removed = self.resolver._apply_conditions(check, effective_power=5)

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
            results, _removed = self.resolver._apply_conditions(check, effective_power=0)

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
            results, _removed = self.resolver._apply_conditions(check, effective_power=0)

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
            results, _removed = self.resolver._apply_conditions(check, effective_power=0)

        mock_bulk.assert_not_called()
        self.assertEqual(results, [])

    def test_forwards_effective_power_to_treatments_and_removal(self) -> None:
        """#3391: _apply_conditions forwards its own effective_power into both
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
            self.resolver._apply_conditions(check, effective_power=42)

        self.assertEqual(mock_treatments.call_args.kwargs["effective_power"], 42)
        self.assertEqual(mock_removed.call_args.kwargs["effective_power"], 42)


class CombatTechniqueResolverCallTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )

    def test_call_returns_resolution_with_all_fields(self) -> None:
        resolver = _build_resolver(pull_flat_bonus=2, base_power=20)

        with patch("world.combat.services.perform_check") as mock_perform:
            mock_perform.return_value = MagicMock(success_level=2, outcome=None)
            result = resolver(power=5, ledger=_ledger(5))

        self.assertGreater(result.scaled_damage, 0)
        self.assertEqual(result.pull_flat_bonus, 2)
        self.assertEqual(len(result.damage_results), 1)
        self.assertEqual(result.applied_conditions, [])
        self.assertIsNotNone(result.check_result)


class ApplyMoraleTests(TestCase):
    """The cast's own morale row shakes the opponent it resolves on (#4619)."""

    def test_apply_morale_records_each_opponent_before_and_after(self) -> None:
        resolver = _build_resolver()
        opponent = resolver.action.focused_opponent_target
        TechniqueMoraleEffectFactory(
            technique=resolver.action.focused_action, base_morale=30, minimum_success_level=1
        )
        check = MagicMock(success_level=1, outcome=None)

        shifts = resolver._apply_morale(check, effective_power=0)

        self.assertEqual(shifts, [SpectacleShift(opponent.pk, "steady", "falter")])
        opponent.refresh_from_db()
        self.assertEqual(opponent.morale, 40)

    def test_the_resolution_carries_the_shifts(self) -> None:
        resolver = _build_resolver()
        opponent = resolver.action.focused_opponent_target
        TechniqueMoraleEffectFactory(
            technique=resolver.action.focused_action, base_morale=30, minimum_success_level=1
        )

        with patch("world.combat.services.perform_check") as mock_perform:
            mock_perform.return_value = MagicMock(success_level=1, outcome=None)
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

        shifts = resolver._apply_morale(MagicMock(success_level=1, outcome=None), effective_power=0)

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

        shifts = resolver._apply_morale(MagicMock(success_level=1, outcome=None), effective_power=0)

        self.assertEqual(shifts, [])


class SumActiveFlatBonusesTests(TestCase):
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

    def test_sums_flat_bonus_scaled_values_across_active_pulls(self) -> None:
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
            6,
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


class ResolverConsumesPowerTests(TestCase):
    """CombatTechniqueResolver.__call__(power=N) uses injected power for scaling.

    These tests establish the RED gate: higher power → larger damage budget;
    lower power (or 0) → smaller/zero budget. The resolver's __call__ must
    accept a `power` keyword argument and route it through _apply_damage and
    _apply_conditions as the base intensity, augmented by INTENSITY_BUMP pulls.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        from decimal import Decimal

        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )

    def _build_resolver_with_intensity_profile(self) -> CombatTechniqueResolver:
        """Build a resolver whose technique has a damage profile that scales with intensity."""
        from decimal import Decimal

        from world.magic.factories import TechniqueDamageProfileFactory

        resolver = _build_resolver(base_power=0)
        # Remove any auto-seeded profile (base_power=0 may seed an empty one).
        resolver.action.focused_action.damage_profiles.all().delete()
        # Profile where budget = base_damage + intensity × multiplier.
        # base_damage=10 so even power=0 produces a nonzero baseline.
        TechniqueDamageProfileFactory(
            technique=resolver.action.focused_action,
            base_damage=10,
            damage_intensity_multiplier=Decimal("1.0"),
            minimum_success_level=1,
        )
        return resolver

    def test_higher_power_yields_larger_scaled_damage(self) -> None:
        """resolver(power=20) must produce more scaled_damage than resolver(power=0)."""
        resolver = self._build_resolver_with_intensity_profile()

        with patch("world.combat.services.perform_check") as mock_perform:
            mock_perform.return_value = MagicMock(success_level=2, outcome=None)
            low_result = resolver(power=0, ledger=_ledger(0))

        # Rebuild to get a fresh opponent with full health.
        resolver_hi = self._build_resolver_with_intensity_profile()

        with patch("world.combat.services.perform_check") as mock_perform:
            mock_perform.return_value = MagicMock(success_level=2, outcome=None)
            high_result = resolver_hi(power=20, ledger=_ledger(20))

        self.assertGreater(
            high_result.scaled_damage,
            low_result.scaled_damage,
            "Higher injected power must produce larger scaled_damage.",
        )

    def test_zero_power_with_no_pulls_uses_base_damage_only(self) -> None:
        """resolver(power=0) with no INTENSITY_BUMP pulls still returns damage from base_damage."""
        resolver = self._build_resolver_with_intensity_profile()

        with patch("world.combat.services.perform_check") as mock_perform:
            mock_perform.return_value = MagicMock(success_level=2, outcome=None)
            result = resolver(power=0, ledger=_ledger(0))

        # base_damage=10, intensity part=0×1.0=0 → budget=10 → damage > 0 after soak.
        self.assertGreater(result.scaled_damage, 0)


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
        # Seed the lookup table — without these, get_damage_multiplier returns 0.
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )

    def test_skips_when_no_damage_profiles(self) -> None:
        """Technique with no damage_profiles → _apply_damage returns []."""

        resolver = _build_resolver(base_power=20)
        # Remove the auto-seeded profile so there are none.
        resolver.action.focused_action.damage_profiles.all().delete()
        # Sanity: no profiles remain.
        self.assertEqual(resolver.action.focused_action.damage_profiles.count(), 0)
        check = MagicMock(success_level=2, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        self.assertEqual(results, [])

    def test_single_component_full_success(self) -> None:
        """1 profile base_damage=10; SL=2 → multiplier=1.0 → 10 budget → >0 damage after soak."""

        resolver = _build_resolver(base_power=10)
        # The auto-seeded profile has base_damage=10, damage_intensity_multiplier=0.
        # SL=2 → multiplier=1.0 → budget=10 → scaled=10 → apply_damage_to_opponent.
        check = MagicMock(success_level=2, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        self.assertEqual(len(results), 1)
        self.assertGreater(results[0].damage_dealt, 0)

    def test_single_component_partial_success(self) -> None:
        """1 profile base_damage=20; SL=1 → multiplier=0.5 → 10 budget → >0 damage after soak."""
        resolver = _build_resolver(base_power=20)
        check = MagicMock(success_level=1, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        self.assertEqual(len(results), 1)
        self.assertGreater(results[0].damage_dealt, 0)

    def test_below_min_sl_yields_no_damage(self) -> None:
        """Profile with minimum_success_level=2 is skipped when SL=1."""
        from world.magic.factories import TechniqueDamageProfileFactory

        resolver = _build_resolver(base_power=20)
        # Replace auto-seeded profile with one that requires SL>=2.
        resolver.action.focused_action.damage_profiles.all().delete()
        TechniqueDamageProfileFactory(
            technique=resolver.action.focused_action,
            base_damage=20,
            minimum_success_level=2,
        )
        check = MagicMock(success_level=1, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        self.assertEqual(results, [])

    def test_intensity_scales_damage(self) -> None:
        """A profile with damage_intensity_multiplier=1.0 produces more damage with
        higher effective_power.  Passing effective_power=5 directly (simulating a pull bump)
        must produce damage > 0."""
        from world.magic.factories import TechniqueDamageProfileFactory

        resolver = _build_resolver(base_power=0)
        # Remove the auto-seeded profile (base_power=0, so none was seeded — safe).
        resolver.action.focused_action.damage_profiles.all().delete()

        # Seed a profile where damage = intensity × multiplier (base=0, mult=1.0).
        TechniqueDamageProfileFactory(
            technique=resolver.action.focused_action,
            base_damage=0,
            damage_intensity_multiplier=Decimal("1.0"),
            minimum_success_level=1,
        )

        # Pass effective_power=5 directly (simulating power=0 + pull_bump=5).
        check = MagicMock(success_level=2, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        # budget = 5 × 1.0 = 5 → damage > 0.
        self.assertEqual(len(results), 1)
        self.assertGreater(results[0].damage_dealt, 0)

    def test_multi_component_damage(self) -> None:
        """2 profiles (default + fire) both apply at SL=2 → 2 OpponentDamageResults."""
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
        check = MagicMock(success_level=2, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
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
        check = MagicMock(success_level=2, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        # Only 1 result: the second profile was skipped because target was defeated.
        self.assertEqual(len(results), 1)

    def test_defeated_target_at_start_returns_empty(self) -> None:
        """Target already DEFEATED before _apply_damage → returns []."""
        resolver = _build_resolver(base_power=20)
        target = resolver.action.focused_opponent_target
        target.status = OpponentStatus.DEFEATED
        target.save(update_fields=["status"])
        check = MagicMock(success_level=2, outcome=None)
        results = resolver._apply_damage(check, effective_power=5)
        self.assertEqual(results, [])


class CombatPullLedgerTests(TestCase):
    """CombatTechniqueResolver.__call__ threads a PowerLedger through the resolver.

    Verifies:
    1. The result carries a ``power_ledger`` field.
    2. With active INTENSITY_BUMP pulls, the ledger has a COMBAT_PULL entry
       whose amount equals the sum of scaled_values.
    3. ``power_ledger.total`` equals the effective intensity actually used
       (power + pull_bonus).
    4. With no pulls, COMBAT_PULL entry is absent (builder.add(0) no-ops)
       and ``power_ledger.total == power``.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )

    def _call_resolver(self, resolver: CombatTechniqueResolver, power: int):
        ledger = _ledger(power)
        with patch("world.combat.services.perform_check") as mock_check:
            mock_check.return_value = MagicMock(success_level=2, outcome=None)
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

    def test_intensity_bump_pull_appends_combat_pull_entry(self) -> None:
        """An INTENSITY_BUMP pull appends a COMBAT_PULL entry with the correct amount."""
        from world.combat.factories import CombatPullFactory
        from world.magic.constants import EffectKind, PowerStage

        resolver = _build_resolver(base_power=10)
        pull = CombatPullFactory(
            participant=resolver.participant,
            round_number=resolver.participant.encounter.round_number,
        )
        _related_pull_effect(resolver, pull, kind=EffectKind.INTENSITY_BUMP, scaled_value=5)
        resolver.participant.character_sheet.character.combat_pulls.invalidate()

        result = self._call_resolver(resolver, power=10)

        stages = [e.stage for e in result.power_ledger.entries]
        self.assertIn(PowerStage.COMBAT_PULL, stages)
        pull_entry = next(
            e for e in result.power_ledger.entries if e.stage == PowerStage.COMBAT_PULL
        )
        self.assertEqual(pull_entry.amount, 5)

    def test_intensity_bump_pull_total_equals_power_plus_bump(self) -> None:
        """power_ledger.total == power + sum(INTENSITY_BUMP scaled_values)."""
        from world.combat.factories import CombatPullFactory
        from world.magic.constants import EffectKind

        resolver = _build_resolver(base_power=10)
        pull = CombatPullFactory(
            participant=resolver.participant,
            round_number=resolver.participant.encounter.round_number,
        )
        _related_pull_effect(resolver, pull, kind=EffectKind.INTENSITY_BUMP, scaled_value=3)
        _related_pull_effect(resolver, pull, kind=EffectKind.INTENSITY_BUMP, scaled_value=7)
        resolver.participant.character_sheet.character.combat_pulls.invalidate()

        result = self._call_resolver(resolver, power=10)
        # total should be 10 + 3 + 7 = 20
        self.assertEqual(result.power_ledger.total, 20)

    def test_ledger_total_matches_effective_power_used_for_damage(self) -> None:
        """power_ledger.total equals the effective_power forwarded to _apply_damage.

        We verify indirectly: a profile with damage_intensity_multiplier=1.0 and
        base_damage=0 produces damage == round(budget × multiplier) == effective_power.
        Since power_ledger.total == effective_power, scaled_damage must reflect it.
        """
        from decimal import Decimal

        from world.combat.factories import CombatPullFactory
        from world.magic.constants import EffectKind
        from world.magic.factories import TechniqueDamageProfileFactory

        resolver = _build_resolver(base_power=0)
        resolver.action.focused_action.damage_profiles.all().delete()
        TechniqueDamageProfileFactory(
            technique=resolver.action.focused_action,
            base_damage=0,
            damage_intensity_multiplier=Decimal("1.0"),
            minimum_success_level=1,
        )

        pull = CombatPullFactory(
            participant=resolver.participant,
            round_number=resolver.participant.encounter.round_number,
        )
        _related_pull_effect(resolver, pull, kind=EffectKind.INTENSITY_BUMP, scaled_value=8)
        resolver.participant.character_sheet.character.combat_pulls.invalidate()

        result = self._call_resolver(resolver, power=0)

        # ledger total == 0 + 8 == 8; budget = 8 × 1.0 = 8; scaled = 8 × 1.0 = 8
        self.assertEqual(result.power_ledger.total, 8)
        self.assertGreater(result.scaled_damage, 0)


class CombatTechniqueResolverPropertyDamageBonusTest(TestCase):
    """_profile_damage folds Property-driven damage bonuses into the budget (#1793)."""

    def test_profile_damage_adds_property_bonus(self) -> None:
        resolver = _build_resolver(base_power=0)
        opponent = resolver.action.focused_opponent_target
        fire = DamageTypeFactory(name="Fire-crtest")
        flammable = PropertyFactory(name="flammable-crtest")
        ObjectPropertyFactory(object=opponent.objectdb, property=flammable)
        PropertyDamageModifierFactory(property=flammable, damage_type=fire, modifier_value=10)
        profile = TechniqueDamageProfileFactory(
            technique=resolver.action.focused_action,
            damage_type=fire,
            base_damage=5,
            damage_intensity_multiplier=Decimal(0),
            damage_per_extra_sl=0,
            minimum_success_level=1,
        )

        scaled, resolved_type = resolver._profile_damage(
            profile,
            None,
            opponent,
            sl=1,
            multiplier=Decimal(1),
            effective_power=0,
            technique_bonus=TechniqueDamageBonus.none(),
        )

        self.assertEqual(scaled, 15)  # base_damage(5) + property bonus(10)
        self.assertEqual(resolved_type, fire)

    def test_profile_damage_zero_bonus_when_no_property(self) -> None:
        resolver = _build_resolver(base_power=0)
        opponent = resolver.action.focused_opponent_target
        fire = DamageTypeFactory(name="Fire-crtest-2")
        profile = TechniqueDamageProfileFactory(
            technique=resolver.action.focused_action,
            damage_type=fire,
            base_damage=5,
            damage_intensity_multiplier=Decimal(0),
            damage_per_extra_sl=0,
            minimum_success_level=1,
        )

        scaled, _resolved_type = resolver._profile_damage(
            profile,
            None,
            opponent,
            sl=1,
            multiplier=Decimal(1),
            effective_power=0,
            technique_bonus=TechniqueDamageBonus.none(),
        )

        self.assertEqual(scaled, 5)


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
