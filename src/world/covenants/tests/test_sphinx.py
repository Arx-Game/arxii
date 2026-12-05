"""Tests for the Sphinx of Black Quartz — vow-suitability oracle (#2640).

``judge_vow`` re-runs the kit∩demand join ``covenant_role_specialty_power_term``
already uses, but as a report; ``audit_vow_coverage`` runs the same join across the
whole catalog. Both are pure reads — nothing here writes.
"""

from __future__ import annotations

from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext

from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import ConditionTemplateFactory
from world.covenants.constants import SphinxTier
from world.covenants.factories import (
    CovenantRoleFactory,
    CovenantRoleTechniqueSpecialtyFactory,
    SubroleCovenantRoleFactory,
    VowSituationalPerkFactory,
    VowSituationalPerkSituationFactory,
)
from world.covenants.perks.constants import PerkBeneficiary, Situation
from world.covenants.sphinx import audit_vow_coverage, judge_vow
from world.magic.constants import TechniqueFunction
from world.magic.factories import (
    CharacterGiftFactory,
    CharacterTechniqueFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    TechniqueFunctionTagFactory,
    TraditionFactory,
    TraditionGiftGrantFactory,
)
from world.magic.models.techniques import ConditionTargetKind


class JudgeVowUnauthoredRoleTests(TestCase):
    """An unauthored vow makes no demands and cannot reject (#2640 v1 rule)."""

    def test_unauthored_role_takes_with_no_demands(self) -> None:
        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()

        verdict = judge_vow(sheet, role)

        self.assertEqual(verdict.tier, SphinxTier.TAKES)
        self.assertEqual(verdict.demands, [])
        self.assertEqual(verdict.shopping_list, [])
        self.assertEqual(verdict.role_name, role.name)


class JudgeVowFullCoverageTests(TestCase):
    """Every specialty demand covered -> TAKES, naming the qualifying technique."""

    def test_full_coverage_takes_and_names_technique(self) -> None:
        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=role, function=TechniqueFunction.WEAKEN)

        technique = TechniqueFactory(name="Sundering Blow")
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.WEAKEN)
        CharacterTechniqueFactory(character=sheet, technique=technique)

        verdict = judge_vow(sheet, role)

        self.assertEqual(verdict.tier, SphinxTier.TAKES)
        self.assertEqual(len(verdict.demands), 1)
        demand = verdict.demands[0]
        self.assertEqual(demand.function, TechniqueFunction.WEAKEN)
        self.assertEqual(demand.source, "specialty")
        self.assertTrue(demand.covered)
        self.assertIn("Sundering Blow", demand.qualifying_technique_names)
        self.assertEqual(verdict.shopping_list, [])


class JudgeVowPartialCoverageTests(TestCase):
    """One covered, one not -> DORMANT, naming the uncovered demand."""

    def test_partial_coverage_is_dormant(self) -> None:
        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=role, function=TechniqueFunction.WEAKEN)
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=role, function=TechniqueFunction.CHARM)

        technique = TechniqueFactory()
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.WEAKEN)
        CharacterTechniqueFactory(character=sheet, technique=technique)

        verdict = judge_vow(sheet, role)

        self.assertEqual(verdict.tier, SphinxTier.DORMANT)
        by_function = {demand.function: demand for demand in verdict.demands}
        self.assertTrue(by_function[TechniqueFunction.WEAKEN].covered)
        self.assertFalse(by_function[TechniqueFunction.CHARM].covered)
        self.assertEqual(by_function[TechniqueFunction.CHARM].qualifying_technique_names, [])


class JudgeVowNoCoverageTests(TestCase):
    """Zero demands covered -> NOT_YET, with a shopping list."""

    def test_no_coverage_is_not_yet_with_shopping_list(self) -> None:
        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()
        CovenantRoleTechniqueSpecialtyFactory(
            covenant_role=role, function=TechniqueFunction.BARRIER
        )

        # A learnable technique the character doesn't yet know, carrying the demanded
        # tag. "Learnable" means the sheet owns its gift (#2700) — learn_technique's
        # own first gate — so the gift is granted here.
        learnable = TechniqueFactory(name="Ward of Black Quartz")
        TechniqueFunctionTagFactory(technique=learnable, function=TechniqueFunction.BARRIER)
        CharacterGiftFactory(character=sheet, gift=learnable.gift)

        verdict = judge_vow(sheet, role)

        self.assertEqual(verdict.tier, SphinxTier.NOT_YET)
        self.assertEqual(len(verdict.demands), 1)
        self.assertFalse(verdict.demands[0].covered)
        shopping_names = [item.technique_name for item in verdict.shopping_list]
        self.assertIn("Ward of Black Quartz", shopping_names)
        for item in verdict.shopping_list:
            self.assertEqual(item.function, TechniqueFunction.BARRIER)

    def test_shopping_list_excludes_techniques_from_unowned_gifts(self) -> None:
        """The list never recommends what learn_technique would reject (#2700).

        Before the gift-ownership gate the shopping list happily recommended a
        technique from a gift the character did not own — learn_technique raises
        GiftNotOwned on exactly that. The old path-style filter masked the bug.
        """
        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()
        CovenantRoleTechniqueSpecialtyFactory(
            covenant_role=role, function=TechniqueFunction.BARRIER
        )

        unreachable = TechniqueFactory(name="Ward of Unowned Gift")
        TechniqueFunctionTagFactory(technique=unreachable, function=TechniqueFunction.BARRIER)
        # Deliberately NO CharacterGiftFactory for unreachable.gift.

        verdict = judge_vow(sheet, role)

        self.assertEqual(verdict.tier, SphinxTier.NOT_YET)
        self.assertEqual(verdict.shopping_list, [])

    def test_shopping_list_excludes_techniques_with_unmet_prerequisite(self) -> None:
        """The list never recommends what learn_technique would still refuse (#4097).

        Owning the gift is necessary but not sufficient since #4097:
        learn_technique's second gate is an authored prerequisite
        (TechniqueKnownRequirement et al.). A gift-owned-but-prerequisite-gated
        technique is not "learnable" and must not be recommended.
        """
        from world.progression.models import TechniqueKnownRequirement

        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()
        CovenantRoleTechniqueSpecialtyFactory(
            covenant_role=role, function=TechniqueFunction.BARRIER
        )

        gated = TechniqueFactory(name="Ward of the Unready")
        TechniqueFunctionTagFactory(technique=gated, function=TechniqueFunction.BARRIER)
        CharacterGiftFactory(character=sheet, gift=gated.gift)
        prerequisite = TechniqueFactory(name="Foundational Ward")
        TechniqueKnownRequirement.objects.create(
            technique=gated, required_technique=prerequisite, is_active=True
        )
        # The character does not know `prerequisite`.

        verdict = judge_vow(sheet, role)

        self.assertEqual(verdict.tier, SphinxTier.NOT_YET)
        shopping_names = [item.technique_name for item in verdict.shopping_list]
        self.assertNotIn("Ward of the Unready", shopping_names)

    def test_shopping_list_includes_technique_once_prerequisite_is_met(self) -> None:
        """Once the character meets the prerequisite, the technique is recommended again."""
        from world.progression.models import TechniqueKnownRequirement

        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()
        CovenantRoleTechniqueSpecialtyFactory(
            covenant_role=role, function=TechniqueFunction.BARRIER
        )

        gated = TechniqueFactory(name="Ward of the Unready")
        TechniqueFunctionTagFactory(technique=gated, function=TechniqueFunction.BARRIER)
        CharacterGiftFactory(character=sheet, gift=gated.gift)
        prerequisite = TechniqueFactory(name="Foundational Ward")
        TechniqueKnownRequirement.objects.create(
            technique=gated, required_technique=prerequisite, is_active=True
        )
        CharacterTechniqueFactory(character=sheet, technique=prerequisite)

        verdict = judge_vow(sheet, role)

        shopping_names = [item.technique_name for item in verdict.shopping_list]
        self.assertIn("Ward of the Unready", shopping_names)


class ShoppingListGateQueryScalingTests(TestCase):
    """The prerequisite gate's query cost is independent of uncovered-function
    count (#4097 fix round 3).

    ``exclude_unmet_technique_requirements`` must run ONCE per ``judge_vow`` call (over the
    union of every uncovered function's candidate pool), not once per uncovered
    function. Before the fix, every uncovered function re-ran the gate's full
    ``concrete_requirement_types()`` scan on its own — ``len(concrete_requirement_
    types())`` extra queries for EACH additional uncovered function, regardless of
    whether anything was actually gated.
    """

    def _role_with_specialties(self, functions):
        role = CovenantRoleFactory()
        for function in functions:
            CovenantRoleTechniqueSpecialtyFactory(covenant_role=role, function=function)
        return role

    def _sheet_with_learnable_techniques(self, functions):
        sheet = CharacterSheetFactory()
        for function in functions:
            technique = TechniqueFactory()
            TechniqueFunctionTagFactory(technique=technique, function=function)
            CharacterGiftFactory(character=sheet, gift=technique.gift)
        return sheet

    def test_gate_query_cost_does_not_scale_with_uncovered_function_count(self) -> None:
        from world.progression.services.spends import concrete_requirement_types

        all_functions = [
            TechniqueFunction.WEAKEN,
            TechniqueFunction.CHARM,
            TechniqueFunction.BARRIER,
            TechniqueFunction.FEAR,
        ]

        one_function_role = self._role_with_specialties(all_functions[:1])
        one_function_sheet = self._sheet_with_learnable_techniques(all_functions[:1])
        with CaptureQueriesContext(connection) as one_function_queries:
            judge_vow(one_function_sheet, one_function_role)

        four_function_role = self._role_with_specialties(all_functions)
        four_function_sheet = self._sheet_with_learnable_techniques(all_functions)
        with CaptureQueriesContext(connection) as four_function_queries:
            judge_vow(four_function_sheet, four_function_role)

        one_count = len(one_function_queries.captured_queries)
        four_count = len(four_function_queries.captured_queries)
        added_functions = len(all_functions) - 1
        marginal_per_function = (four_count - one_count) / added_functions

        # Before the fix, each ADDED uncovered function re-ran the gate's full
        # scan (>= len(concrete_requirement_types()) extra queries). After the
        # fix the gate runs once total, so the only per-function marginal cost
        # is that function's own specialty/candidate-pool lookups — well under
        # the requirement-type count. A generous bound catches the regression
        # shape without being brittle to unrelated incidental query drift.
        self.assertLess(marginal_per_function, len(concrete_requirement_types()))


class JudgeVowSituationDemandTests(TestCase):
    """A SELF-beneficiary perk's in-mapping situation demands a creator function."""

    def test_situation_demand_covered_via_creator_function(self) -> None:
        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()
        perk = VowSituationalPerkFactory(
            covenant_role=role, name="Sway the Room", beneficiary=PerkBeneficiary.SELF
        )
        VowSituationalPerkSituationFactory(perk=perk, situation=Situation.TARGET_DISTRACTED)

        # CHARM is in TARGET_DISTRACTED's creator set.
        technique = TechniqueFactory(name="Beguiling Word")
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.CHARM)
        CharacterTechniqueFactory(character=sheet, technique=technique)

        verdict = judge_vow(sheet, role)

        self.assertEqual(verdict.tier, SphinxTier.TAKES)
        self.assertEqual(len(verdict.demands), 1)
        demand = verdict.demands[0]
        self.assertEqual(demand.function, Situation.TARGET_DISTRACTED)
        self.assertEqual(demand.source, "Sway the Room")
        self.assertTrue(demand.covered)
        self.assertIn("Beguiling Word", demand.qualifying_technique_names)

    def test_situation_absent_from_mapping_demands_nothing(self) -> None:
        """A positional/encounter situation (not in SITUATION_CREATOR_FUNCTIONS) is inert."""
        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()
        perk = VowSituationalPerkFactory(
            covenant_role=role, name="Battle Instinct", beneficiary=PerkBeneficiary.SELF
        )
        VowSituationalPerkSituationFactory(perk=perk, situation=Situation.AT_RANGE)

        verdict = judge_vow(sheet, role)

        self.assertEqual(verdict.tier, SphinxTier.TAKES)
        self.assertEqual(verdict.demands, [])

    def test_non_self_beneficiary_perk_is_not_judged(self) -> None:
        """COVENANT_ALLIES/WHOLE_GROUP perks describe what OTHERS get, not this holder's kit."""
        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()
        perk = VowSituationalPerkFactory(
            covenant_role=role,
            name="Rally the Line",
            beneficiary=PerkBeneficiary.COVENANT_ALLIES,
        )
        VowSituationalPerkSituationFactory(perk=perk, situation=Situation.TARGET_DISTRACTED)

        verdict = judge_vow(sheet, role)

        self.assertEqual(verdict.tier, SphinxTier.TAKES)
        self.assertEqual(verdict.demands, [])


class JudgeVowSubRoleTests(TestCase):
    """Sub-role judgment ADDs the parent's specialty rows (mirrors the power term)."""

    def test_sub_role_includes_parent_specialty_rows(self) -> None:
        sheet = CharacterSheetFactory()
        parent = CovenantRoleFactory()
        sub_role = SubroleCovenantRoleFactory(parent_role=parent)
        CovenantRoleTechniqueSpecialtyFactory(
            covenant_role=parent, function=TechniqueFunction.WEAKEN
        )

        technique = TechniqueFactory(name="Sundering Blow")
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.WEAKEN)
        CharacterTechniqueFactory(character=sheet, technique=technique)

        verdict = judge_vow(sheet, sub_role)

        self.assertEqual(verdict.tier, SphinxTier.TAKES)
        self.assertEqual(len(verdict.demands), 1)
        self.assertEqual(verdict.demands[0].source, "specialty")
        self.assertTrue(verdict.demands[0].covered)


class AuditVowCoverageTests(TestCase):
    """The staff catalog-wide coverage audit: specialty demands only."""

    def test_full_pool_covers_role_fully(self) -> None:
        role = CovenantRoleFactory(name="Vanguard")
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=role, function=TechniqueFunction.WEAKEN)

        tradition = TraditionFactory(name="The Sundering Path")
        grant = TraditionGiftGrantFactory(tradition=tradition)
        technique = TechniqueFactory()
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.WEAKEN)
        grant.special_techniques.set([technique])

        rows = audit_vow_coverage()

        matching = [
            row
            for row in rows
            if row.role_name == "Vanguard" and row.tradition_name == "The Sundering Path"
        ]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0].coverage, "full")
        self.assertEqual(matching[0].missing_functions, [])

    @tag("regression")
    def test_an_untagged_sight_technique_covers_perception(self) -> None:
        """Regression for #5403. A tradition's sight technique counts as perception."""
        role = CovenantRoleFactory(name="Watcher")
        CovenantRoleTechniqueSpecialtyFactory(
            covenant_role=role, function=TechniqueFunction.PERCEPTION
        )
        tradition = TraditionFactory(name="The Open Eye")
        grant = TraditionGiftGrantFactory(tradition=tradition)
        technique = TechniqueFactory()
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=ConditionTemplateFactory(sight_reads_aura=True),
            target_kind=ConditionTargetKind.SELF,
        )
        grant.special_techniques.set([technique])

        rows = audit_vow_coverage()

        matching = [
            row
            for row in rows
            if row.role_name == "Watcher" and row.tradition_name == "The Open Eye"
        ]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0].coverage, "full")
        self.assertEqual(matching[0].missing_functions, [])

    def test_missing_function_reported_as_none_coverage(self) -> None:
        role = CovenantRoleFactory(name="Herald")
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=role, function=TechniqueFunction.CHARM)

        tradition = TraditionFactory(name="The Quiet Order")
        grant = TraditionGiftGrantFactory(tradition=tradition)
        # Pool carries an unrelated function only.
        technique = TechniqueFactory()
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.BARRIER)
        grant.special_techniques.set([technique])

        rows = audit_vow_coverage()

        matching = [
            row
            for row in rows
            if row.role_name == "Herald" and row.tradition_name == "The Quiet Order"
        ]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0].coverage, "none")
        self.assertEqual(matching[0].missing_functions, [TechniqueFunction.CHARM])

    def test_partial_pool_reports_partial_coverage(self) -> None:
        role = CovenantRoleFactory(name="Sentinel")
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=role, function=TechniqueFunction.WEAKEN)
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=role, function=TechniqueFunction.CHARM)

        tradition = TraditionFactory(name="The Half-Answered Way")
        grant = TraditionGiftGrantFactory(tradition=tradition)
        technique = TechniqueFactory()
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.WEAKEN)
        grant.special_techniques.set([technique])

        rows = audit_vow_coverage()

        matching = [
            row
            for row in rows
            if row.role_name == "Sentinel" and row.tradition_name == "The Half-Answered Way"
        ]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0].coverage, "partial")
        self.assertEqual(matching[0].missing_functions, [TechniqueFunction.CHARM])

    def test_unauthored_role_is_full_coverage(self) -> None:
        CovenantRoleFactory(name="Blank Vow")
        TraditionFactory(name="Any Tradition")

        rows = audit_vow_coverage()

        matching = [
            row
            for row in rows
            if row.role_name == "Blank Vow" and row.tradition_name == "Any Tradition"
        ]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0].coverage, "full")

    def test_sub_role_excluded_from_audit(self) -> None:
        parent = CovenantRoleFactory(name="Parent Vow")
        SubroleCovenantRoleFactory(parent_role=parent, name="Child Vow")
        TraditionFactory(name="Some Tradition")

        rows = audit_vow_coverage()

        self.assertFalse(any(row.role_name == "Child Vow" for row in rows))


class JudgeVowCompanionSupplyTests(TestCase):
    """Companion ability function tags count toward Sphinx supply (#2666)."""

    def test_companion_ability_covers_specialty_demand(self) -> None:
        from world.companions.factories import (
            CompanionAbilityFactory,
            CompanionAbilityFunctionTagFactory,
            CompanionArchetypeFactory,
            CompanionFactory,
        )

        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=role, function=TechniqueFunction.HOLD)

        archetype = CompanionArchetypeFactory(name="Test Wolf")
        ability = CompanionAbilityFactory(archetype=archetype, name="Pin")
        CompanionAbilityFunctionTagFactory(ability=ability, function=TechniqueFunction.HOLD)
        CompanionFactory(owner=sheet, archetype=archetype, name="Fang")

        verdict = judge_vow(sheet, role)

        self.assertEqual(verdict.tier, SphinxTier.TAKES)
        demand = verdict.demands[0]
        self.assertTrue(demand.covered)
        self.assertIn("Companion: Pin", demand.qualifying_technique_names)

    def test_released_companion_does_not_supply(self) -> None:
        from django.utils import timezone

        from world.companions.factories import (
            CompanionAbilityFactory,
            CompanionAbilityFunctionTagFactory,
            CompanionArchetypeFactory,
            CompanionFactory,
        )

        sheet = CharacterSheetFactory()
        role = CovenantRoleFactory()
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=role, function=TechniqueFunction.HOLD)

        archetype = CompanionArchetypeFactory(name="Released Wolf")
        ability = CompanionAbilityFactory(archetype=archetype, name="Old Pin")
        CompanionAbilityFunctionTagFactory(ability=ability, function=TechniqueFunction.HOLD)
        companion = CompanionFactory(owner=sheet, archetype=archetype, name="Ghost")
        companion.released_at = timezone.now()
        companion.save(update_fields=["released_at"])

        verdict = judge_vow(sheet, role)

        self.assertEqual(verdict.tier, SphinxTier.NOT_YET)
