"""Journeys for the staff technique workbench, ``gm technique`` (#1496, #5350).

A staffer drafts a technique, sets its fields, adds the payload rows, reads the price and
authors it, all through the telnet handler. Each step reads its line through a form and reaches
an action in ``actions/definitions/gm_technique.py``. These replace the hand-built
``commands/tests/test_technique_command.py`` and
``world/magic/tests/test_technique_authoring_journey.py``.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import override_settings

from integration_tests.harness import JourneyCase
from world.checks.constants import ModifierSize
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.magic.factories import EffectTypeFactory, GiftFactory, RestrictionFactory
from world.magic.models import Technique, TechniqueDraft, TechniqueTierBudget
from world.magic.services.technique_builder import get_technique_budget_config


class TheWorkbench(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        TechniqueTierBudget.objects.get_or_create(
            tier=1,
            defaults={"power_budget": 100, "representative_level": 1, "label": "Tier 1"},
        )
        get_technique_budget_config()
        room = self.make_room("The Workroom")
        self.warden = self.make_player("Warden", room=room)
        self.account_of(self.warden).permissions.add("Builder")
        self.sheet = self.warden.sheet_data
        self.gift = GiftFactory(creator=self.sheet)
        self.effect_type = EffectTypeFactory()

    def draft(self) -> TechniqueDraft:
        return TechniqueDraft.objects.get(character=self.sheet)

    def set_core(self, name: str, *, category: str = "physical", intensity: int = 2) -> None:
        self.telnet(self.warden, f"gm technique draft {name}")
        self.telnet(
            self.warden,
            f"gm technique set gift={self.gift.pk} effect={self.effect_type.pk} "
            f"category={category} tier=1 intensity={intensity} control={intensity} anima=3",
        )


class DraftingATechnique(TheWorkbench):
    def test_a_player_without_the_permission_does_not_reach_it(self) -> None:
        player = self.make_player("Ysmay", room=self.warden.location)
        self.telnet(player, "gm technique draft Ember Strike")
        self.assertFalse(TechniqueDraft.objects.filter(character=player.sheet_data).exists())

    def test_draft_starts_a_draft_and_show_displays_it(self) -> None:
        told = self.telnet(self.warden, "gm technique draft Frost Spear")
        self.assertIn("Frost Spear", told)
        self.assertEqual(self.draft().name, "Frost Spear")
        self.assertIn("Frost Spear", self.telnet(self.warden, "gm technique show"))

    def test_draft_without_a_name_shows_the_usage(self) -> None:
        told = self.telnet(self.warden, "gm technique draft")
        self.assertIn("gm technique draft <name>", told)
        self.assertFalse(TechniqueDraft.objects.filter(character=self.sheet).exists())

    def test_show_without_a_draft_says_there_is_none(self) -> None:
        told = self.telnet(self.warden, "gm technique show")
        self.assertIn("technique draft", told.lower())

    def test_an_unknown_step_shows_the_usage(self) -> None:
        self.assertIn(
            "gm technique draft <name>", self.telnet(self.warden, "gm technique frobnicate")
        )

    def test_set_renames_the_draft(self) -> None:
        self.telnet(self.warden, "gm technique draft Temp Name")
        self.telnet(self.warden, "gm technique set name=Renamed Technique")
        self.assertEqual(self.draft().name, "Renamed Technique")

    def test_discard_removes_the_draft(self) -> None:
        self.telnet(self.warden, "gm technique draft To Discard")
        self.telnet(self.warden, "gm technique discard")
        self.assertFalse(TechniqueDraft.objects.filter(character=self.sheet).exists())

    def test_help_prints_the_generated_usage(self) -> None:
        session = MagicMock(protocol_key="telnet")
        session.protocol_flags = {"SCREENWIDTH": {0: 78}, "SCREENHEIGHT": {0: 100}}
        with patch.object(self.warden.sessions, "get", return_value=[session]):
            told = self.telnet(self.warden, "help gm technique")
        self.assertIn("gm technique grant add capability=<capability>", told)


class ChoosingAConsequencePool(TheWorkbench):
    def test_a_catalog_pool_is_set_by_its_id(self) -> None:
        from world.magic.seeds_cast import ensure_technique_catalog_content

        chosen = ensure_technique_catalog_content()[0]
        self.telnet(self.warden, "gm technique draft Flavor Test")
        self.telnet(self.warden, f"gm technique set pool={chosen.consequence_pool_id}")
        self.assertEqual(self.draft().consequence_pool_id, chosen.consequence_pool_id)

    def test_a_pool_outside_the_catalog_is_refused(self) -> None:
        from actions.factories import ConsequencePoolFactory

        stray = ConsequencePoolFactory()
        self.telnet(self.warden, "gm technique draft Flavor Test")
        told = self.telnet(self.warden, f"gm technique set pool={stray.pk}")
        self.assertIn(f"'{stray.pk}' not found.", told)

    def test_a_catalog_pool_flows_through_to_the_standalone_cast(self) -> None:
        from world.magic.seeds_cast import ensure_technique_catalog_content

        chosen = ensure_technique_catalog_content()[0]
        self.set_core("Flavored Cast", category="mental", intensity=1)
        self.telnet(self.warden, f"gm technique set pool={chosen.consequence_pool_id}")
        self.telnet(self.warden, "gm technique author")
        technique = Technique.objects.get(name="Flavored Cast")
        self.assertEqual(technique.action_template_id, chosen.pk)
        self.assertEqual(technique.action_template.consequence_pool_id, chosen.consequence_pool_id)

    @override_settings(SEED_SAMPLE_CONTENT=True)  # ensure_combat_offense_catalog_content gates
    def test_a_combat_catalog_pool_flows_through_to_the_standalone_cast(self) -> None:
        from world.combat.seeds_offense import ensure_combat_offense_catalog_content

        chosen = ensure_combat_offense_catalog_content()[0]
        self.set_core("Brutal Strike", category="physical", intensity=1)
        self.telnet(self.warden, f"gm technique set pool={chosen.consequence_pool_id}")
        self.telnet(self.warden, "gm technique author")
        technique = Technique.objects.get(name="Brutal Strike")
        self.assertEqual(technique.action_template_id, chosen.pk)


class AuthoringATechnique(TheWorkbench):
    def test_the_whole_workbench_makes_a_technique_with_every_payload_row(self) -> None:
        restriction = RestrictionFactory(power_bonus=10)
        capability = CapabilityTypeFactory()
        damage_type = DamageTypeFactory()
        condition = ConditionTemplateFactory()
        self.assertIn("Ember Cascade", self.telnet(self.warden, "gm technique draft Ember Cascade"))
        self.telnet(
            self.warden,
            f"gm technique set gift={self.gift.pk} effect={self.effect_type.pk} category=physical "
            "tier=1 intensity=2 control=2 anima=3",
        )
        draft = self.draft()
        self.assertEqual(draft.gift_id, self.gift.pk)
        self.assertEqual(draft.effect_type_id, self.effect_type.pk)
        self.assertEqual((draft.tier, draft.intensity, draft.control), (1, 2, 2))
        self.assertEqual(draft.anima_cost, 3)

        self.telnet(self.warden, f"gm technique restrict add {restriction.pk}")
        self.telnet(
            self.warden, f"gm technique grant add capability={capability.pk} base=5 mult=1.0"
        )
        self.telnet(self.warden, f"gm technique damage add type={damage_type.pk} size=large")
        self.telnet(
            self.warden,
            f"gm technique condition add template={condition.pk} severity=2 duration=3",
        )
        self.assertTrue(draft.restrictions.filter(pk=restriction.pk).exists())
        self.assertEqual(draft.capability_grants.count(), 1)
        self.assertEqual(draft.damage_profiles.count(), 1)
        self.assertEqual(draft.applied_conditions.count(), 1)

        priced = self.telnet(self.warden, "gm technique price").lower()
        self.assertIn("total:", priced)
        self.assertIn("within budget", priced)

        told = self.telnet(self.warden, "gm technique author")
        self.assertIn("Ember Cascade", told)
        self.assertFalse(TechniqueDraft.objects.filter(character=self.sheet).exists())
        technique = Technique.objects.get(name="Ember Cascade")
        self.assertEqual(technique.tier, 1)
        self.assertTrue(
            technique.capability_grants.filter(capability=capability, base_value=5).exists()
        )
        self.assertTrue(
            technique.damage_profiles.filter(
                damage_type=damage_type, damage_size=ModifierSize.LARGE
            ).exists()
        )
        self.assertTrue(
            technique.condition_applications.filter(
                condition=condition, base_severity=2, base_duration_rounds=3
            ).exists()
        )
        self.assertTrue(technique.restrictions.filter(pk=restriction.pk).exists())

    def test_an_incomplete_draft_names_what_is_missing(self) -> None:
        self.telnet(self.warden, "gm technique draft Incomplete")
        told = self.telnet(self.warden, "gm technique author").lower()
        self.assertTrue("missing" in told or "incomplete" in told, told)
        self.assertTrue(TechniqueDraft.objects.filter(character=self.sheet).exists())

    def test_staff_may_author_over_the_advisory_budget(self) -> None:
        TechniqueTierBudget.objects.update_or_create(
            tier=1, defaults={"power_budget": 1, "representative_level": 1, "label": "Tier 1"}
        )
        self.set_core("Budget Breaker", intensity=5)
        self.assertIn("over budget", self.telnet(self.warden, "gm technique price").lower())
        count = Technique.objects.count()
        told = self.telnet(self.warden, "gm technique author")
        self.assertIn("Budget Breaker", told)
        self.assertEqual(Technique.objects.count(), count + 1)
        self.assertFalse(TechniqueDraft.objects.filter(character=self.sheet).exists())
