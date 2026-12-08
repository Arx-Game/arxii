"""Tests for the vow added effects read seam (#4581).

``vow_added_effects_for_cast`` picks the ``VowAddedEffect`` rows that fire for one
cast (the caster's own engaged vows plus co-present covenant allies' vows), scales
their bonuses by the holder's COVENANT_ROLE thread level, and
``apply_vow_effect_payloads`` / ``vow_damage_profiles`` / ``record_vow_effect_firings``
hand them to the existing payload seams and the frequency ledger.

Ysmay holds the vow under test, Hobb is a co-present covenant ally and Wren a
second holder. Built in ``setUp`` rather than ``setUpTestData``: the factories
create Evennia ``ObjectDB`` instances (``DbHolder``, not deepcopyable), the same
reason every neighboring covenants test file gives.
"""

from __future__ import annotations

from unittest.mock import patch

from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.combat.factories import (
    CombatEncounterFactory,
    CombatParticipantFactory,
    VowAddedEffectFiringFactory,
)
from world.combat.models import CombatEncounter, CombatParticipant, VowAddedEffectFiring
from world.combat.round_context import CombatRoundContext
from world.conditions.constants import TreatmentTargetKind
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.conditions.models import ConditionInstance, TreatmentAttempt
from world.covenants.added_effects import (
    _LiveRow,
    _scaled_firings,
    apply_vow_effect_payloads,
    record_vow_effect_firings,
    techniques_by_function,
    techniques_ridden_by,
    vow_added_effects_for_cast,
    vow_added_effects_on_technique,
    vow_added_effects_on_techniques,
    vow_damage_profiles,
    vow_effect_bonuses,
)
from world.covenants.constants import CovenantType, VowEffectContext, VowEffectFrequency
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
    SubroleCovenantRoleFactory,
    VowAddedEffectAppliedConditionFactory,
    VowAddedEffectDamageProfileFactory,
    VowAddedEffectFactory,
    VowAddedEffectRemovedConditionFactory,
    VowAddedEffectTreatmentFactory,
    engage_vow_with_thread,
)
from world.covenants.models import VowAddedEffect
from world.covenants.perks.constants import PerkBeneficiary, Situation
from world.covenants.perks.services import VowHolderCandidate
from world.covenants.types import FiredVowEffect
from world.magic.constants import TechniqueFunction
from world.magic.factories import (
    CharacterAnimaFactory,
    GiftFactory,
    ResonanceFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    TechniqueFunctionTagFactory,
)
from world.magic.models import Technique
from world.magic.models.techniques import ConditionTargetKind
from world.scenes.factories import SceneFactory
from world.seeds.modifier_values import seed_pool_and_cap_lanes
from world.traits.factories import CheckOutcomeFactory

_IN_COMBAT = VowEffectContext.IN_COMBAT


class VowAddedEffectsTestBase(TestCase):
    """Ysmay holds ``self.role`` at thread level 5; Hobb holds another role in the covenant."""

    def setUp(self) -> None:
        seed_pool_and_cap_lanes()
        self.covenant = CovenantFactory(covenant_type=CovenantType.DURANCE)
        self.role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)
        self.hobb_role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)
        self.ysmay = CharacterSheetFactory()
        self.hobb = CharacterSheetFactory()
        self.unsworn = CharacterSheetFactory()
        self.hold = _technique_tagged(TechniqueFunction.HOLD)
        engage_vow_with_thread(self.ysmay, self.role, covenant=self.covenant, thread_level=50)

    def _engage_hobb(self, *, engaged: bool = True) -> None:
        if engaged:
            engage_vow_with_thread(
                self.hobb, self.hobb_role, covenant=self.covenant, thread_level=10
            )
            return
        CharacterCovenantRoleFactory(
            character_sheet=self.hobb,
            covenant=self.covenant,
            covenant_role=self.hobb_role,
            engaged=False,
        )
        self.hobb.character.covenant_roles.invalidate()

    def _fight(self, *sheets: object) -> tuple[CombatEncounter, dict[int, CombatParticipant]]:
        encounter = CombatEncounterFactory(round_number=1)
        participants = {
            sheet.pk: CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
            for sheet in sheets
        }
        return encounter, participants

    def _cast(
        self,
        subject: object,
        technique: Technique | None = None,
        resolution: object | None = None,
    ) -> list[FiredVowEffect]:
        return vow_added_effects_for_cast(
            subject,
            technique if technique is not None else self.hold,
            resolution=resolution,
            target=None,
        )


def _check_result(success_level: int) -> object:
    """A stand-in CheckResult carrying a real CheckOutcome row."""
    result = type("CheckResultStub", (), {})()
    result.outcome = CheckOutcomeFactory(
        name=f"Vow outcome {success_level} {id(result)}", success_level=success_level
    )
    result.success_level = success_level
    return result


def _technique_tagged(function: str) -> Technique:
    technique = TechniqueFactory()
    TechniqueFunctionTagFactory(technique=technique, function=function)
    return technique


class OwnCastTests(VowAddedEffectsTestBase):
    def test_own_cast_scales_severity_per_level_above_unlock(self) -> None:
        VowAddedEffectFactory(covenant_role=self.role, unlock_thread_level=20, severity_tenths=2)
        [fired] = self._cast(self.ysmay)
        self.assertEqual((fired.holder, fired.severity_bonus), (self.ysmay, 6))
        self.assertFalse(fired.is_secondary)

    def test_duration_and_damage_scale_the_same_way(self) -> None:
        VowAddedEffectFactory(
            covenant_role=self.role,
            cast_context=VowEffectContext.ANY,
            unlock_thread_level=30,
            duration_tenths=1,
            damage_tenths=4,
        )
        [fired] = self._cast(self.ysmay)
        self.assertEqual((fired.duration_bonus, fired.damage_bonus), (2, 8))

    def test_below_unlock_nothing_fires(self) -> None:
        VowAddedEffectFactory(covenant_role=self.role, unlock_thread_level=60)
        self.assertEqual(self._cast(self.ysmay), [])

    def test_a_different_function_does_not_fire(self) -> None:
        VowAddedEffectFactory(covenant_role=self.role, function=TechniqueFunction.STRIKE)
        self.assertEqual(self._cast(self.ysmay), [])

    def test_narrowing_by_gift_and_by_technique(self) -> None:
        VowAddedEffectFactory(covenant_role=self.role, gift=GiftFactory())
        VowAddedEffectFactory(
            covenant_role=self.role,
            technique=_technique_tagged(TechniqueFunction.HOLD),
            unlock_thread_level=10,
        )
        self.assertEqual(self._cast(self.ysmay), [])

        matching = VowAddedEffectFactory(
            covenant_role=self.role, gift=self.hold.gift, unlock_thread_level=20
        )
        own = VowAddedEffectFactory(
            covenant_role=self.role, technique=self.hold, unlock_thread_level=30
        )
        self.assertEqual({f.effect for f in self._cast(self.ysmay)}, {matching, own})

    def test_out_of_combat_excludes_in_combat_rows(self) -> None:
        VowAddedEffectFactory(covenant_role=self.role, cast_context=_IN_COMBAT)
        self.assertEqual(self._cast(self.ysmay), [])

    def test_in_combat_excludes_out_of_combat_rows(self) -> None:
        VowAddedEffectFactory(covenant_role=self.role, cast_context=VowEffectContext.OUT_OF_COMBAT)
        _, participants = self._fight(self.ysmay)
        resolution = CombatRoundContext(participants[self.ysmay.pk])
        self.assertEqual(self._cast(self.ysmay, resolution=resolution), [])
        self.assertEqual(len(self._cast(self.ysmay)), 1)

    def test_a_secondary_vow_is_scaled_by_potency(self) -> None:
        secondary_role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)
        engage_vow_with_thread(
            self.ysmay,
            secondary_role,
            covenant=CovenantFactory(covenant_type=CovenantType.DURANCE),
            thread_level=50,
            is_secondary=True,
        )
        VowAddedEffectFactory(
            covenant_role=secondary_role, unlock_thread_level=0, severity_tenths=10
        )
        [fired] = self._cast(self.ysmay)
        self.assertTrue(fired.is_secondary)
        self.assertEqual(fired.severity_bonus, 30)


class AllyCastTests(VowAddedEffectsTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.allies_row = VowAddedEffectFactory(
            covenant_role=self.role, beneficiary=PerkBeneficiary.COVENANT_ALLIES
        )

    def test_an_allies_cast_picks_up_a_covenant_allies_row(self) -> None:
        self._engage_hobb()
        _, participants = self._fight(self.hobb, self.ysmay)
        [fired] = self._cast(self.hobb, resolution=CombatRoundContext(participants[self.hobb.pk]))
        self.assertEqual((fired.effect, fired.holder), (self.allies_row, self.ysmay))

    def test_a_covenant_allies_row_never_fires_for_the_holder(self) -> None:
        self.assertEqual(self._cast(self.ysmay), [])

    def test_a_holder_in_another_encounter_adds_nothing(self) -> None:
        self._engage_hobb()
        _, participants = self._fight(self.hobb)
        self._fight(self.ysmay)
        resolution = CombatRoundContext(participants[self.hobb.pk])
        self.assertEqual(self._cast(self.hobb, resolution=resolution), [])

    def test_a_disengaged_caster_gets_nothing(self) -> None:
        self._engage_hobb(engaged=False)
        _, participants = self._fight(self.hobb, self.ysmay)
        resolution = CombatRoundContext(participants[self.hobb.pk])
        self.assertEqual(self._cast(self.hobb, resolution=resolution), [])

    def test_two_holders_of_one_vow_each_fire(self) -> None:
        wren = CharacterSheetFactory()
        engage_vow_with_thread(wren, self.role, covenant=self.covenant, thread_level=20)
        self._engage_hobb()
        _, participants = self._fight(self.hobb, self.ysmay, wren)
        fired = self._cast(self.hobb, resolution=CombatRoundContext(participants[self.hobb.pk]))
        self.assertEqual(len(fired), 2)
        self.assertEqual({f.holder for f in fired}, {self.ysmay, wren})

    def test_one_holder_seen_through_two_covenants_fires_a_row_once(self) -> None:
        # Hobb is engaged in a second covenant Ysmay also holds self.role in: her role
        # comes back as two ally candidates, and the row still fires once for her.
        second_covenant = CovenantFactory(covenant_type=CovenantType.DURANCE)
        self._engage_hobb()
        engage_vow_with_thread(
            self.hobb,
            CovenantRoleFactory(covenant_type=CovenantType.DURANCE),
            covenant=second_covenant,
            thread_level=10,
            is_secondary=True,
        )
        CharacterCovenantRoleFactory(
            character_sheet=self.ysmay, covenant=second_covenant, covenant_role=self.role
        )
        _, participants = self._fight(self.hobb, self.ysmay)
        fired = self._cast(self.hobb, resolution=CombatRoundContext(participants[self.hobb.pk]))
        self.assertEqual([f.effect for f in fired], [self.allies_row])


class FrequencyTests(VowAddedEffectsTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.encounter, participants = self._fight(self.ysmay)
        self.ysmay_p = participants[self.ysmay.pk]
        self.resolution = CombatRoundContext(self.ysmay_p)

    def _limited(self, frequency: str) -> VowAddedEffect:
        return VowAddedEffectFactory(
            covenant_role=self.role, cast_context=_IN_COMBAT, frequency=frequency
        )

    def test_once_per_round_is_spent_this_round_only(self) -> None:
        effect = self._limited(VowEffectFrequency.ONCE_PER_ROUND)
        VowAddedEffectFiringFactory(participant=self.ysmay_p, effect=effect, round_number=1)
        self.assertEqual(self._cast(self.ysmay, resolution=self.resolution), [])

        self.encounter.round_number = 2
        self.encounter.save()
        [fired] = self._cast(self.ysmay, resolution=self.resolution)
        self.assertEqual(fired.effect, effect)

    def test_once_per_fight_is_spent_for_the_fight(self) -> None:
        effect = self._limited(VowEffectFrequency.ONCE_PER_FIGHT)
        self.assertEqual(len(self._cast(self.ysmay, resolution=self.resolution)), 1)
        VowAddedEffectFiringFactory(participant=self.ysmay_p, effect=effect, round_number=1)
        self.encounter.round_number = 3
        self.encounter.save()
        self.assertEqual(self._cast(self.ysmay, resolution=self.resolution), [])

    def test_a_firing_in_another_fight_does_not_spend_it(self) -> None:
        effect = self._limited(VowEffectFrequency.ONCE_PER_FIGHT)
        _, other = self._fight(self.ysmay)
        VowAddedEffectFiringFactory(participant=other[self.ysmay.pk], effect=effect)
        self.assertEqual(len(self._cast(self.ysmay, resolution=self.resolution)), 1)

    def test_record_writes_limited_rows_only(self) -> None:
        VowAddedEffectFactory(covenant_role=self.role, cast_context=_IN_COMBAT)
        limited = self._limited(VowEffectFrequency.ONCE_PER_ROUND)
        fired = self._cast(self.ysmay, resolution=self.resolution)
        self.assertEqual(len(fired), 2)
        self.assertEqual(record_vow_effect_firings(fired, encounter=self.encounter), 1)
        row = VowAddedEffectFiring.objects.get()
        self.assertEqual(
            (row.participant, row.effect, row.round_number), (self.ysmay_p, limited, 1)
        )

    def test_record_without_limited_rows_issues_no_query(self) -> None:
        VowAddedEffectFactory(covenant_role=self.role, cast_context=_IN_COMBAT)
        fired = self._cast(self.ysmay, resolution=self.resolution)
        with self.assertNumQueries(0):
            self.assertEqual(record_vow_effect_firings(fired, encounter=self.encounter), 0)


class UpgradeTests(VowAddedEffectsTestBase):
    """A resonance sub-role's row naming the anchor row replaces it for the same holder."""

    def setUp(self) -> None:
        super().setUp()
        self.resonance = ResonanceFactory()
        self.sub_role = SubroleCovenantRoleFactory(
            parent_role=self.role, resonance=self.resonance, unlock_thread_level=30
        )
        self.wren = CharacterSheetFactory()
        self.base = VowAddedEffectFactory(covenant_role=self.role)

    def _engage_wren(self, resonance: object) -> None:
        engage_vow_with_thread(
            self.wren, self.role, covenant=self.covenant, thread_level=30, resonance=resonance
        )

    def test_the_matching_resonance_upgrade_replaces_the_base(self) -> None:
        upgrade = VowAddedEffectFactory(covenant_role=self.sub_role, upgrades=self.base)
        extra = VowAddedEffectFactory(covenant_role=self.sub_role, unlock_thread_level=10)
        self._engage_wren(self.resonance)
        self.assertEqual({f.effect for f in self._cast(self.wren)}, {upgrade, extra})

    def test_another_resonance_keeps_the_base(self) -> None:
        VowAddedEffectFactory(covenant_role=self.sub_role, upgrades=self.base)
        VowAddedEffectFactory(covenant_role=self.sub_role, unlock_thread_level=10)
        self._engage_wren(ResonanceFactory())
        self.assertEqual({f.effect for f in self._cast(self.wren)}, {self.base})

    def test_an_upgrade_whose_situation_fails_leaves_the_base(self) -> None:
        VowAddedEffectFactory(
            covenant_role=self.sub_role, upgrades=self.base, situation=Situation.TARGET_IS_BOSS
        )
        self._engage_wren(self.resonance)
        self.assertEqual({f.effect for f in self._cast(self.wren)}, {self.base})

    def test_one_holder_fires_a_row_once(self) -> None:
        # Dedupe itself is covered by test_one_holder_seen_through_two_covenants_fires_a_row_once.
        self.base.beneficiary = PerkBeneficiary.WHOLE_GROUP
        self.base.save()
        self._engage_wren(self.resonance)
        self.assertEqual([f.effect for f in self._cast(self.wren)], [self.base])

    def test_a_spent_upgrade_still_suppresses_its_base(self) -> None:
        upgrade = VowAddedEffectFactory(
            covenant_role=self.sub_role,
            upgrades=self.base,
            cast_context=_IN_COMBAT,
            frequency=VowEffectFrequency.ONCE_PER_FIGHT,
        )
        self._engage_wren(self.resonance)
        _, participants = self._fight(self.wren)
        wren_p = participants[self.wren.pk]
        resolution = CombatRoundContext(wren_p)
        self.assertEqual(
            [f.effect for f in self._cast(self.wren, resolution=resolution)], [upgrade]
        )

        VowAddedEffectFiringFactory(participant=wren_p, effect=upgrade, round_number=1)
        self.assertEqual(self._cast(self.wren, resolution=resolution), [])


class QueryDisciplineTests(VowAddedEffectsTestBase):
    def test_no_vow_no_added_effect_query(self) -> None:
        VowAddedEffectFactory(covenant_role=self.role)
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(self._cast(self.unsworn), [])
        self.assertFalse(any("vowaddedeffect" in q["sql"].lower() for q in ctx.captured_queries))

    def test_no_function_tag_no_added_effect_query(self) -> None:
        VowAddedEffectFactory(covenant_role=self.role)
        untagged = TechniqueFactory()
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(self._cast(self.ysmay, technique=untagged), [])
        self.assertFalse(any("vowaddedeffect" in q["sql"].lower() for q in ctx.captured_queries))

    def _cast_and_read_payloads(self) -> int:
        """Cast, then read every payload list the apply and damage steps read."""
        fired = self._cast(self.ysmay)
        for firing in fired:
            effect = firing.effect
            _ = (
                effect.cached_applied_conditions,
                effect.cached_removed_conditions,
                effect.cached_treatments,
                effect.cached_damage_profiles,
            )
        return len(fired)

    def test_row_count_adds_no_queries(self) -> None:
        self._cast(self.ysmay)  # warm the handler and the technique's tags

        VowAddedEffectAppliedConditionFactory(effect=VowAddedEffectFactory(covenant_role=self.role))
        with CaptureQueriesContext(connection) as one:
            self.assertEqual(self._cast_and_read_payloads(), 1)

        for unlock in (1, 2):
            VowAddedEffectAppliedConditionFactory(
                effect=VowAddedEffectFactory(covenant_role=self.role, unlock_thread_level=unlock)
            )
        with CaptureQueriesContext(connection) as three:
            self.assertEqual(self._cast_and_read_payloads(), 3)
        self.assertEqual(len(one.captured_queries), len(three.captured_queries))

    def test_a_cast_with_one_payload_carrying_effect_costs_a_fixed_count(self) -> None:
        """Pinned at today's count, so a change to the match or the fetch shows here (#4880).

        Warm: the handler, the technique's tags and the row's payload lists are already
        cached (a prefetch skips a ``to_attr`` that is set), so the count is the per-cast
        reads alone.
        """
        VowAddedEffectAppliedConditionFactory(effect=VowAddedEffectFactory(covenant_role=self.role))
        self._cast(self.ysmay)  # warm the handler, the technique's tags and the thread levels
        with self.assertNumQueries(2):
            self.assertEqual(self._cast_and_read_payloads(), 1)

    def test_a_payload_row_added_after_a_read_is_seen_next_cast(self) -> None:
        effect = VowAddedEffectFactory(covenant_role=self.role)
        VowAddedEffectAppliedConditionFactory(effect=effect)
        [fired] = self._cast(self.ysmay)
        self.assertEqual(len(fired.effect.cached_applied_conditions), 1)

        VowAddedEffectAppliedConditionFactory(effect=effect)
        [fired] = self._cast(self.ysmay)
        self.assertEqual(len(fired.effect.cached_applied_conditions), 2)


class PayloadTests(VowAddedEffectsTestBase):
    def test_payloads_apply_with_the_bonus_and_self_means_the_caster(self) -> None:
        effect = VowAddedEffectFactory(
            covenant_role=self.role, unlock_thread_level=20, severity_tenths=2
        )
        condition = ConditionTemplateFactory()
        VowAddedEffectAppliedConditionFactory(
            effect=effect,
            condition=condition,
            target_kind=ConditionTargetKind.SELF,
            base_severity=1,
        )
        fired = self._cast(self.ysmay)
        self.assertEqual(fired[0].severity_bonus, 6)

        applied, removed = apply_vow_effect_payloads(
            fired,
            technique=self.hold,
            success_level=1,
            effective_power=0,
            targets_by_kind={ConditionTargetKind.ALLY: [self.hobb.character]},
            source_character=self.ysmay.character,
            scene=SceneFactory(),
        )
        self.assertEqual(len(applied), 1)
        self.assertEqual(removed, [])
        instance = ConditionInstance.objects.get(target=self.ysmay.character, condition=condition)
        self.assertEqual(instance.severity, 7)
        self.assertFalse(
            ConditionInstance.objects.filter(target=self.hobb.character, condition=condition)
        )

    def test_payloads_land_a_treatment_with_the_caster_as_helper(self) -> None:
        wound = ConditionTemplateFactory()
        template = TreatmentTemplateFactory(
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=wound,
            scene_required=False,
            once_per_scene_per_helper=False,
            check_type=CheckTypeFactory(),
            reduction_on_crit=2,
            reduction_on_success=1,
            reduction_on_partial=1,
        )
        VowAddedEffectTreatmentFactory(
            effect=VowAddedEffectFactory(covenant_role=self.role),
            treatment_template=template,
            target_kind=ConditionTargetKind.ALLY,
        )
        CharacterAnimaFactory(character=self.ysmay)
        ConditionInstanceFactory(target=self.hobb.character, condition=wound, severity=3)
        fired = self._cast(self.ysmay)

        with patch("world.checks.services.perform_check") as check:
            check.return_value = _check_result(success_level=2)
            apply_vow_effect_payloads(
                fired,
                technique=self.hold,
                success_level=3,
                effective_power=0,
                targets_by_kind={ConditionTargetKind.ALLY: [self.hobb.character]},
                source_character=self.ysmay.character,
                scene=SceneFactory(is_active=True),
            )
        attempt = TreatmentAttempt.objects.get()
        self.assertEqual((attempt.helper, attempt.target), (self.ysmay, self.hobb))

    def test_a_vow_treatment_mends_at_its_own_fraction(self) -> None:
        """A vow treatment row authored at 0.40 heals a 20-damage wound 8, not 15 (#4600)."""
        from decimal import Decimal

        from world.vitals.constants import WoundKind
        from world.vitals.models import CharacterVitals, Wound

        wound = ConditionTemplateFactory()
        template = TreatmentTemplateFactory(
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=wound,
            scene_required=False,
            once_per_scene_per_helper=False,
            check_type=CheckTypeFactory(),
            reduction_on_crit=0,
            reduction_on_success=0,
            reduction_on_partial=0,
            mend_on_crit=50,
            mend_on_success=50,
            mend_on_partial=50,
        )
        VowAddedEffectTreatmentFactory(
            effect=VowAddedEffectFactory(covenant_role=self.role),
            treatment_template=template,
            target_kind=ConditionTargetKind.ALLY,
            mend_cap_fraction=Decimal("0.40"),
        )
        CharacterAnimaFactory(character=self.ysmay)
        CharacterVitals.objects.update_or_create(
            character_sheet=self.hobb,
            defaults={"health": 10, "max_health": 100, "base_max_health": 100},
        )
        instance = ConditionInstanceFactory(target=self.hobb.character, condition=wound)
        Wound.objects.create(
            character_sheet=instance.target.sheet_data,
            kind=WoundKind.MAJOR,
            condition_instance=instance,
            damage_taken=20,
        )
        fired = self._cast(self.ysmay)

        with patch("world.checks.services.perform_check") as check:
            check.return_value = _check_result(success_level=2)
            apply_vow_effect_payloads(
                fired,
                technique=self.hold,
                success_level=3,
                effective_power=0,
                targets_by_kind={ConditionTargetKind.ALLY: [self.hobb.character]},
                source_character=self.ysmay.character,
                scene=SceneFactory(is_active=True),
            )
        self.assertEqual(TreatmentAttempt.objects.get().health_mended, 8)
        details = Wound.objects.get(condition_instance=instance)
        self.assertEqual(details.health_mended_total, 8)

    def test_payloads_strip_a_removed_condition(self) -> None:
        # The real removal reads active conditions with PG-only DISTINCT ON, so the
        # lookup and the removal are mocked, as the technique removal tests do.
        stripped = ConditionTemplateFactory()
        VowAddedEffectRemovedConditionFactory(
            effect=VowAddedEffectFactory(covenant_role=self.role),
            condition=stripped,
            target_kind=ConditionTargetKind.ALLY,
        )
        fired = self._cast(self.ysmay)
        with (
            patch(
                "world.magic.services.condition_application.get_condition_instance",
                return_value=object(),
            ),
            patch(
                "world.magic.services.condition_application.remove_condition", return_value=True
            ) as remove,
        ):
            applied, removed = apply_vow_effect_payloads(
                fired,
                technique=self.hold,
                success_level=1,
                effective_power=0,
                targets_by_kind={ConditionTargetKind.ALLY: [self.hobb.character]},
                source_character=self.ysmay.character,
                scene=SceneFactory(),
            )
        self.assertEqual(applied, [])
        self.assertEqual([r.success for r in removed], [True])
        remove.assert_called_once()
        self.assertEqual(remove.call_args.args[:2], (self.hobb.character, stripped))

    def test_damage_profiles_carry_their_effects_damage_bonus(self) -> None:
        effect = VowAddedEffectFactory(
            covenant_role=self.role,
            cast_context=_IN_COMBAT,
            unlock_thread_level=40,
            damage_tenths=3,
        )
        profile = VowAddedEffectDamageProfileFactory(effect=effect)
        _, participants = self._fight(self.ysmay)
        fired = self._cast(self.ysmay, resolution=CombatRoundContext(participants[self.ysmay.pk]))
        self.assertEqual(vow_damage_profiles(fired), [(profile, 3)])


class DedupeTests(VowAddedEffectsTestBase):
    """One holder reaching one row as primary and as secondary fires the primary."""

    def _candidate(self, *, is_secondary: bool) -> VowHolderCandidate:
        return VowHolderCandidate(
            role_id=self.role.pk,
            anchor_role_id=self.role.pk,
            holder=self.ysmay,
            beneficiaries=frozenset({PerkBeneficiary.SELF}),
            is_secondary=is_secondary,
        )

    def test_the_primary_candidate_wins_in_either_order(self) -> None:
        effect = VowAddedEffectFactory(
            covenant_role=self.role, unlock_thread_level=0, severity_tenths=10
        )
        primary, secondary = (
            _LiveRow(candidate=self._candidate(is_secondary=flag), effect=effect, thread_level=50)
            for flag in (False, True)
        )
        for live in ([secondary, primary], [primary, secondary]):
            with self.subTest(first_secondary=live[0] is secondary):
                [fired] = _scaled_firings(live)
                self.assertFalse(fired.is_secondary)
                self.assertEqual(fired.severity_bonus, 50)


class VowEffectBonusesTests(TestCase):
    """The one per-level rule the cast and the power evaluator share (#4930)."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_pool_and_cap_lanes()

    def _effect(self) -> VowAddedEffect:
        return VowAddedEffectFactory.build(
            unlock_thread_level=20,
            severity_tenths=3,
            duration_tenths=1,
            damage_tenths=4,
        )

    def test_each_level_above_the_unlock_adds_each_column(self) -> None:
        bonuses = vow_effect_bonuses(self._effect(), 50)
        self.assertEqual((bonuses.severity, bonuses.duration, bonuses.damage), (9, 3, 12))

    def test_at_or_below_the_unlock_adds_nothing(self) -> None:
        for level in (0, 20):
            with self.subTest(level=level):
                bonuses = vow_effect_bonuses(self._effect(), level)
                self.assertEqual((bonuses.severity, bonuses.duration, bonuses.damage), (0, 0, 0))

    def test_a_secondary_vow_scales_by_potency_and_floors(self) -> None:
        bonuses = vow_effect_bonuses(self._effect(), 50, potency_tenths=5)
        self.assertEqual((bonuses.severity, bonuses.duration, bonuses.damage), (4, 1, 6))


class SightIsAPerceptionCastTests(VowAddedEffectsTestBase):
    """A technique that puts up a sight is a perception cast with no tag from staff."""

    def setUp(self) -> None:
        super().setUp()
        self.magesight = TechniqueFactory()
        TechniqueAppliedConditionFactory(
            technique=self.magesight,
            condition=ConditionTemplateFactory(sight_reads_aura=True),
            target_kind=ConditionTargetKind.SELF,
        )

    @tag("regression")
    def test_a_perception_row_rides_a_sight_cast(self) -> None:
        """Regression for #5403. Casting a sight counts as a perception cast."""
        row = VowAddedEffectFactory(covenant_role=self.role, function=TechniqueFunction.PERCEPTION)

        fired = self._cast(self.ysmay, technique=self.magesight)
        self.assertEqual([f.effect for f in fired], [row])
        self.assertEqual(vow_added_effects_on_technique(self.ysmay, self.magesight), [row])
        self.assertEqual(
            vow_added_effects_on_techniques(self.ysmay, [self.magesight])[self.magesight.pk], [row]
        )
        self.assertEqual(list(techniques_ridden_by(row)), [self.magesight])
        self.assertEqual(
            techniques_by_function([TechniqueFunction.PERCEPTION])[TechniqueFunction.PERCEPTION],
            [self.magesight],
        )


class StaticViewTests(VowAddedEffectsTestBase):
    def test_lists_matching_rows_without_the_cast_time_gates(self) -> None:
        locked = VowAddedEffectFactory(
            covenant_role=self.role, unlock_thread_level=90, cast_context=_IN_COMBAT
        )
        boss = VowAddedEffectFactory(covenant_role=self.role, situation=Situation.TARGET_IS_BOSS)
        VowAddedEffectFactory(covenant_role=self.role, gift=GiftFactory(), unlock_thread_level=10)
        VowAddedEffectFactory(covenant_role=self.role, function=TechniqueFunction.STRIKE)
        VowAddedEffectFactory(covenant_role=self.hobb_role)
        self.assertEqual(set(vow_added_effects_on_technique(self.ysmay, self.hold)), {locked, boss})

    def test_an_unsworn_sheet_has_none(self) -> None:
        VowAddedEffectFactory(covenant_role=self.role)
        self.assertEqual(vow_added_effects_on_technique(self.unsworn, self.hold), [])

    def test_gift_and_technique_narrowing_through_the_shared_matcher(self) -> None:
        by_gift = VowAddedEffectFactory(covenant_role=self.role, gift=self.hold.gift)
        by_technique = VowAddedEffectFactory(
            covenant_role=self.role, technique=self.hold, unlock_thread_level=10
        )
        VowAddedEffectFactory(
            covenant_role=self.role,
            technique=_technique_tagged(TechniqueFunction.HOLD),
            unlock_thread_level=20,
        )
        self.assertEqual(
            set(vow_added_effects_on_technique(self.ysmay, self.hold)), {by_gift, by_technique}
        )
