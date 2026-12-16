from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import seed_doubling_ladder
from world.classes.factories import CharacterClassLevelFactory
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import CapabilityType
from world.conditions.services import (
    apply_condition,
    capability_points_for_tenths,
    get_all_capability_values,
    get_capability_status,
    get_capability_value,
    get_effective_capability_level,
    get_effective_capability_value,
)
from world.conditions.views import _aggregate_capability_effects, _build_effect_lookups
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.magic.constants import EffectKind, TargetKind
from world.magic.factories import (
    ResonanceFactory,
    ThreadFactory,
    ThreadPullEffectFactory,
)
from world.magic.models import CapabilityPowerConfig, LevelPowerConfig
from world.mechanics.factories import ModifierCategoryFactory
from world.mechanics.models import CharacterModifier, ModifierSource, ModifierTarget


class CapabilityInnateLevelTests(TestCase):
    def test_innate_level_defaults_zero(self) -> None:
        cap = CapabilityTypeFactory(name="force")
        self.assertEqual(cap.innate_level_tenths, 0)

    def test_innate_level_settable(self) -> None:
        cap = CapabilityTypeFactory(name="awareness", innate_level_tenths=10)
        self.assertEqual(cap.innate_level_tenths, 10)


class GetEffectiveCapabilityValueTests(TestCase):
    """Tests for get_effective_capability_value: innate level + modifiers + conditions.

    Values are worked by hand on the doubling ladder (10, 30, 70, 150 points at levels 1 to 4).
    """

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character

    def _make_character_modifier(self, capability: CapabilityType, value: int) -> CharacterModifier:
        """Create a CharacterModifier targeting the given capability on self.sheet."""
        category = ModifierCategoryFactory(name="capability")
        target = ModifierTarget.objects.create(
            name=f"capability_{capability.pk}",
            category=category,
            description="test",
            display_order=0,
            is_active=True,
            target_capability=capability,
        )
        source = ModifierSource.objects.create()
        return CharacterModifier.objects.create(
            character=self.sheet,
            target=target,
            value=value,
            source=source,
        )

    def test_baseline_only_no_conditions_no_modifiers(self) -> None:
        """Awareness at one level (10 tenths), no conditions/modifiers: level 1, 10 points."""
        cap = CapabilityTypeFactory(name="awareness_eff", innate_level_tenths=10)
        result = get_effective_capability_value(self.character.sheet_data, cap)
        self.assertEqual(result, 10)

    def test_condition_impairment_floors_at_zero(self) -> None:
        """Unconscious takes 10 levels off awareness: 1 - 10 floors at level 0."""
        cap = CapabilityTypeFactory(name="awareness_imp", innate_level_tenths=10)
        condition = ConditionTemplateFactory(name="unconscious_test")
        ConditionCapabilityEffectFactory(condition=condition, capability=cap, level_tenths=-100)
        apply_condition(target=self.character, condition=condition)

        result = get_effective_capability_value(self.character.sheet_data, cap)
        self.assertEqual(result, 0)

    def test_character_modifier_enhances(self) -> None:
        """+3 points on movement at level 1: 3 points are 0.3 of the first step (width 10), so
        level 1.3, and 0.3 of the level 1 to 2 step (20) above 10 points is 16."""
        cap = CapabilityTypeFactory(name="movement_enh", innate_level_tenths=10)
        self._make_character_modifier(cap, value=3)

        result = get_effective_capability_value(self.character.sheet_data, cap)
        self.assertEqual(result, 16)

    def test_negative_modifier_reduces_to_floor(self) -> None:
        """-10 points are a whole level off level 1: effective level 0 and value 0."""
        cap = CapabilityTypeFactory(name="movement_neg", innate_level_tenths=10)
        self._make_character_modifier(cap, value=-10)

        result = get_effective_capability_value(self.character.sheet_data, cap)
        self.assertEqual(result, 0)

    def test_a_small_negative_modifier_is_a_fraction_of_a_level(self) -> None:
        """-1 point is -0.1 of the first step: level 0.9, 9 points."""
        cap = CapabilityTypeFactory(name="movement_dip", innate_level_tenths=10)
        self._make_character_modifier(cap, value=-1)

        sheet = self.character.sheet_data
        self.assertEqual(get_effective_capability_level(sheet, cap), Decimal("0.9"))
        self.assertEqual(get_effective_capability_value(sheet, cap), 9)


class ThreadCapabilityGrantValueTests(TestCase):
    """CharacterThreadHandler.passive_capability_grants magnitude curve (#2708, #5350).

    A tier-0 CAPABILITY_GRANT ThreadPullEffect used to contribute a hardcoded +1
    regardless of thread level or power. It now curves via
    ``grant_points_from_power``, scaled by ``thread_level_multiplier(thread.level)``
    and the character's ``context_free_power`` — EXCEPT the #2022
    ``CovenantRole.granted_capabilities`` M2M source, which has no thread, no
    level, and no ``capability_grant_value``, and must stay flat at 1.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()

    def _trait_capability_grant(
        self,
        *,
        sheet,
        level: int,
        capability: CapabilityType,
        capability_grant_value: int = 1,
        min_thread_level: int = 0,
    ) -> None:
        """Author a TRAIT-kind thread + its tier-0 CAPABILITY_GRANT effect row.

        TRAIT-kind threads need no engagement gate (unlike COVENANT_ROLE), which
        keeps these tests focused on the magnitude curve rather than engagement.
        """
        resonance = ResonanceFactory()
        ThreadFactory(owner=sheet, resonance=resonance, level=level)
        ThreadPullEffectFactory(
            target_kind=TargetKind.TRAIT,
            resonance=resonance,
            tier=0,
            min_thread_level=min_thread_level,
            effect_kind=EffectKind.CAPABILITY_GRANT,
            flat_bonus_amount=None,
            capability_grant=capability,
            capability_grant_value=capability_grant_value,
        )

    def test_inert_without_config_still_grants_one(self) -> None:
        """Pre-#2708 behaviour: a tier-0 CAPABILITY_GRANT contributes exactly +1."""
        sheet = CharacterSheetFactory()
        cap = CapabilityTypeFactory()
        self._trait_capability_grant(sheet=sheet, level=10, capability=cap)

        # No CapabilityPowerConfig row anywhere in this test -> curve disabled.
        granted = sheet.character.threads.passive_capability_grants()
        self.assertEqual(granted[cap.pk], 1)

    def test_level_10_thread_beats_level_1_thread(self) -> None:
        """The defect this fixes: today these are identical."""
        CapabilityPowerConfig.objects.create(pk=1, power_per_level=10)
        LevelPowerConfig.objects.create(pk=1, character_level_bonus=10, technique_level_bonus=0)

        low_sheet = CharacterSheetFactory()
        CharacterClassLevelFactory(character=low_sheet, level=1)
        cap_low = CapabilityTypeFactory()
        self._trait_capability_grant(sheet=low_sheet, level=1, capability=cap_low)

        high_sheet = CharacterSheetFactory()
        CharacterClassLevelFactory(character=high_sheet, level=1)
        cap_high = CapabilityTypeFactory()
        self._trait_capability_grant(sheet=high_sheet, level=10, capability=cap_high)

        low_value = low_sheet.character.threads.passive_capability_grants()[cap_low.pk]
        high_value = high_sheet.character.threads.passive_capability_grants()[cap_high.pk]
        self.assertGreater(high_value, low_value)

    def test_availability_oracle_matches_agency_oracle_for_same_grant(self) -> None:
        """#2708 Task 6 regression: the availability oracle must fold the SAME
        curved value the agency oracle reads for one thread-passive grant.

        ``get_all_capability_values`` (availability oracle: feeds
        ``mechanics._get_condition_sources`` -> ``CapabilitySource.value`` ->
        ``resolve_challenge``'s dice roll) used to add a hardcoded +1 per granted
        capability, discarding the curved magnitude that
        ``_passive_capability_grants`` returns. ``get_effective_capability_value``
        (agency oracle) already read the real curved value via its
        ``grant_floor`` term. A level-10 thread and a level-1 thread would
        therefore reach the roll identically even though the agency oracle told
        them apart. Asserting the two oracles equal each other (not a hardcoded
        number) keeps this guard valid if the curve is retuned later.
        """
        CapabilityPowerConfig.objects.create(pk=1, power_per_level=10)
        LevelPowerConfig.objects.create(pk=1, character_level_bonus=10, technique_level_bonus=0)

        sheet = CharacterSheetFactory()
        CharacterClassLevelFactory(character=sheet, level=1)
        cap = CapabilityTypeFactory(innate_level_tenths=0)
        self._trait_capability_grant(sheet=sheet, level=10, capability=cap)

        # With no innate level the grant's points read as the level they reach and back, so
        # the agency oracle returns the same points the availability oracle sums.
        curved_value = sheet.character.threads.passive_capability_grants()[cap.pk]
        # Confirm the curve is actually engaged for this setup, not incidentally 1.
        self.assertGreater(curved_value, 1)

        availability_value = get_all_capability_values(sheet)[cap.pk]
        agency_value = get_effective_capability_value(sheet, cap)

        self.assertEqual(availability_value, curved_value)
        self.assertEqual(availability_value, agency_value)

    def test_thread_without_a_grant_row_for_x_contributes_nothing_to_x(self) -> None:
        """Ratified scope rule: a thread moves a capability only if it GRANTS it."""
        sheet = CharacterSheetFactory()
        cap_granted = CapabilityTypeFactory()
        cap_ungranted = CapabilityTypeFactory()
        self._trait_capability_grant(sheet=sheet, level=10, capability=cap_granted)
        # No ThreadPullEffect row anywhere names cap_ungranted.

        granted = sheet.character.threads.passive_capability_grants()
        self.assertIn(cap_granted.pk, granted)
        self.assertNotIn(cap_ungranted.pk, granted)

    def test_covenant_role_m2m_capabilities_stay_flat_at_one(self) -> None:
        """#2022 role-granted capabilities have no thread and no level — never curved."""
        CapabilityPowerConfig.objects.create(pk=1, power_per_level=10)
        LevelPowerConfig.objects.create(pk=1, character_level_bonus=50, technique_level_bonus=0)

        sheet = CharacterSheetFactory()
        # Large nonzero power: if this path were curved, it would inflate far past 1.
        CharacterClassLevelFactory(character=sheet, level=5)
        role = CovenantRoleFactory()
        resonance = ResonanceFactory()
        cap = CapabilityTypeFactory()
        role.granted_capabilities.add(cap)

        # The handler requires at least one thread to not early-return.
        ThreadFactory(
            owner=sheet,
            resonance=resonance,
            target_kind=TargetKind.COVENANT_ROLE,
            target_trait=None,
            target_covenant_role=role,
            level=10,
        )
        CharacterCovenantRoleFactory(
            character_sheet=sheet,
            covenant=CovenantFactory(),
            covenant_role=role,
            engaged=True,
            left_at=None,
        )

        granted = sheet.character.threads.passive_capability_grants()
        self.assertEqual(granted[cap.pk], 1)

    def test_returns_capability_pks_as_keys(self) -> None:
        """``set(handler.passive_capability_grants())`` must still yield CapabilityType pks.

        ``world.covenants.services`` (lines ~737, 772, 900) depends on exactly that
        shape — dict iteration yields keys, so wrapping the call in ``set(...)``
        keeps working unchanged.
        """
        sheet = CharacterSheetFactory()
        cap = CapabilityTypeFactory()
        self._trait_capability_grant(sheet=sheet, level=10, capability=cap)

        granted = sheet.character.threads.passive_capability_grants()
        self.assertIsInstance(granted, dict)
        self.assertEqual(set(granted), {cap.pk})


class ThreadCapabilityGrantQueryCountTests(TestCase):
    """No N+1: value computation must not scale queries with thread/capability count.

    Uses ONE sheet/handler throughout (rather than comparing two different
    characters) so both measurements start from identical process-wide
    SharedMemoryModel cache warmth — e.g. ``LevelPowerConfig``/``AuraPowerConfig``
    singletons touched by ``context_free_power``'s ``_derive_power`` call warm on
    first touch and would otherwise cost an extra query for whichever character
    happens to be measured first, which is a caching artifact, not the N+1 this
    test exists to catch.
    """

    @staticmethod
    def _add_grant(sheet) -> None:
        """Add one more independent TRAIT thread + tier-0 CAPABILITY_GRANT row.

        Each call uses its own resonance/capability — no shared effect row, so
        nothing here collapses to one query by coincidence.
        """
        resonance = ResonanceFactory()
        cap = CapabilityTypeFactory()
        ThreadFactory(owner=sheet, resonance=resonance, level=10)
        ThreadPullEffectFactory(
            target_kind=TargetKind.TRAIT,
            resonance=resonance,
            tier=0,
            min_thread_level=0,
            effect_kind=EffectKind.CAPABILITY_GRANT,
            flat_bonus_amount=None,
            capability_grant=cap,
        )

    def test_query_count_does_not_scale_with_thread_or_capability_count(self) -> None:
        CapabilityPowerConfig.objects.create(pk=1, power_per_level=10)
        sheet = CharacterSheetFactory()
        handler = sheet.character.threads

        self._add_grant(sheet)
        handler.passive_capability_grants()  # warm every process-wide singleton lookup
        handler.invalidate()

        with CaptureQueriesContext(connection) as baseline_ctx:
            handler.passive_capability_grants()
        baseline_count = len(baseline_ctx.captured_queries)
        self.assertGreater(baseline_count, 0)

        for _ in range(5):
            self._add_grant(sheet)
        handler.invalidate()

        with CaptureQueriesContext(connection) as scaled_ctx:
            handler.passive_capability_grants()

        self.assertEqual(baseline_count, len(scaled_ctx.captured_queries))


class CapabilityEffectSeverityScalingTests(TestCase):
    """#2708 Task 7: ConditionCapabilityEffect.scales_with_severity is honoured
    by get_capability_status, mirroring get_condition_modifier_total's
    precedence (severity branch wins; stage multiplier is the elif — never
    both, since ConditionInstance.effective_severity already folds the stage
    multiplier in).
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character

    def test_flag_false_ignores_severity(self) -> None:
        """Default False: an existing row's behaviour is bit-for-bit unchanged."""
        cap = CapabilityTypeFactory(name="sev_scale_off")
        condition = ConditionTemplateFactory(name="sev_scale_off_condition")
        ConditionCapabilityEffectFactory(
            condition=condition, capability=cap, level_tenths=5, scales_with_severity=False
        )
        apply_condition(target=self.character, condition=condition, severity=3)

        status = get_capability_status(self.sheet, cap)
        self.assertEqual(status.level_tenths, 5)

    def test_flag_true_scales_by_effective_severity(self) -> None:
        """A severity-3 instance of a +5 tenths effect contributes +15 tenths."""
        cap = CapabilityTypeFactory(name="sev_scale_on")
        condition = ConditionTemplateFactory(name="sev_scale_on_condition")
        ConditionCapabilityEffectFactory(
            condition=condition, capability=cap, level_tenths=5, scales_with_severity=True
        )
        apply_condition(target=self.character, condition=condition, severity=3)

        status = get_capability_status(self.sheet, cap)
        self.assertEqual(status.level_tenths, 15)

    def test_stage_multiplier_precedence_matches_sibling(self) -> None:
        """Same precedence as get_condition_modifier_total:1758-1761 — the
        scales_with_severity branch wins, the stage branch is the elif, so a
        staged instance with the flag set does NOT also apply the stage
        multiplier on top of effective_severity (which already folds it in).
        """
        cap = CapabilityTypeFactory(name="sev_scale_precedence")
        progressive = ConditionTemplateFactory(
            name="sev_scale_precedence_cond", has_progression=True
        )
        stage = ConditionStageFactory(
            condition=progressive, stage_order=2, severity_multiplier=Decimal("2.0")
        )
        ConditionCapabilityEffectFactory(
            condition=progressive, capability=cap, level_tenths=10, scales_with_severity=True
        )
        instance = ConditionInstanceFactory(
            target=self.character, condition=progressive, current_stage=stage, severity=3
        )
        # effective_severity already folds the stage multiplier: 3 * 2.0 = 6.
        self.assertEqual(instance.effective_severity, 6)

        status = get_capability_status(self.sheet, cap)
        # Correct precedence: 10 * 6 = 60. A double-count bug (also applying
        # the stage multiplier on top) would instead produce 10 * 6 * 2 = 120.
        self.assertEqual(status.level_tenths, 60)


class CapabilityEffectSeverityScalingCrossReaderTests(TestCase):
    """#2708 Task 7 review: the availability oracle and the character-sheet
    display aggregation read the SAME ConditionCapabilityEffect rows as the
    agency oracle (get_capability_status) and must apply the identical
    scales_with_severity precedence, or they silently diverge from the check
    that actually resolves.

    - get_all_capability_values feeds the availability oracle
      (mechanics._get_condition_sources -> action discovery/gating).
    - views._aggregate_capability_effects feeds CharacterConditionsViewSet.summary,
      the endpoint a player's capability breakdown display reads.

    Both assertions compare oracle-to-oracle rather than to a hardcoded
    constant, so the guard survives retuning the curve.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character

    def test_availability_oracle_matches_agency_oracle_for_severity_scaled_effect(
        self,
    ) -> None:
        cap = CapabilityTypeFactory(name="sev_scale_availability")
        condition = ConditionTemplateFactory(name="sev_scale_availability_condition")
        ConditionCapabilityEffectFactory(
            condition=condition, capability=cap, level_tenths=5, scales_with_severity=True
        )
        apply_condition(target=self.character, condition=condition, severity=4)

        # 5 tenths times severity 4 is 20 tenths: 2 levels, 30 points on the doubling ladder.
        agency_tenths = get_capability_status(self.sheet, cap).level_tenths
        self.assertEqual(agency_tenths, 20)
        availability_value = get_all_capability_values(self.sheet)[cap.pk]

        self.assertEqual(availability_value, capability_points_for_tenths(agency_tenths))
        self.assertEqual(availability_value, 30)

    def test_views_aggregation_matches_agency_oracle_for_severity_scaled_effect(
        self,
    ) -> None:
        cap = CapabilityTypeFactory(name="sev_scale_views")
        condition = ConditionTemplateFactory(name="sev_scale_views_condition")
        ConditionCapabilityEffectFactory(
            condition=condition, capability=cap, level_tenths=5, scales_with_severity=True
        )
        result = apply_condition(target=self.character, condition=condition, severity=4)
        assert result.instance is not None

        agency_value = get_capability_value(self.sheet, cap)
        self.assertEqual(agency_value, 30)

        lookups = _build_effect_lookups([result.instance])
        summary = _aggregate_capability_effects(lookups)

        self.assertEqual(summary.values[cap.name], agency_value)


class ActivePullCapabilityGrantTests(TestCase):
    """Tests that paid combat pulls fold into get_effective_capability_value (#2730)."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()

    def test_pull_value_adds_to_effective_capability(self) -> None:
        """A committed combat pull granting a capability raises the oracle value."""
        from world.combat.factories import (
            CombatEncounterFactory,
            CombatParticipantFactory,
            CombatPullFactory,
            CombatPullResolvedEffectFactory,
        )

        sheet = CharacterSheetFactory()
        cap = CapabilityTypeFactory(innate_level_tenths=10)
        thread = ThreadFactory(owner=sheet)
        encounter = CombatEncounterFactory(round_number=1)
        participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
        pull = CombatPullFactory(participant=participant, round_number=1)
        CombatPullResolvedEffectFactory(
            pull=pull,
            kind=EffectKind.CAPABILITY_GRANT,
            granted_capability=cap,
            capability_grant_value=8,
            scaled_value=None,
            authored_value=None,
            level_multiplier=1,
            source_thread=thread,
        )

        result = get_effective_capability_value(sheet, cap)
        # Level 1 plus 8 points (0.8 of the first step) is level 1.8: 10 + 0.8 * 20 = 26.
        self.assertEqual(result, 26)

    def test_no_pull_returns_baseline(self) -> None:
        """Without a pull, the oracle returns the baseline (no pull term)."""
        sheet = CharacterSheetFactory()
        cap = CapabilityTypeFactory(innate_level_tenths=10)

        result = get_effective_capability_value(sheet, cap)
        self.assertEqual(result, 10)
