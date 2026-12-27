"""Journeys for the Trial builder: what each result of a mission option's check opens and costs.

A signed-in staff member builds the poisoner's crypt on the page (#4513). A Critical Success
makes the entry known, grants Read the Cup outright, scars the character at tier 2 and gives a
cosmetic scar of tier 3. A Success makes the entry known, trains 15 points of a 40 point meter
and scars at tier 2. A Partial Success leads to another entry for a mild fever, a Failure costs
a worse fever, and a Critical Failure has no route. A character running a trial built here is in
``test_trials_journeys.py``.
"""

from __future__ import annotations

from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from integration_tests.builder_pages import (
    BuilderPageCase,
    CreditedPageRules,
    StaffPage,
    page_text,
)
from world.checks.constants import EffectType
from world.checks.factories import CheckTypeFactory, ConsequenceEffectFactory, ConsequenceFactory
from world.checks.models import Consequence, ConsequenceEffect
from world.codex.factories import CodexEntryFactory
from world.conditions.factories import ConditionTemplateFactory
from world.magic.factories import GiftFactory, TechniqueFactory
from world.mechanics.factories import PropertyFactory
from world.missions.constants import OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionOption, MissionOptionRoute
from world.npc_services.factories import TrainOfferDetailsFactory
from world.progression.factories import CodexKnowledgeRequirementFactory
from world.societies.factories import OrganizationFactory
from world.traits.factories import CheckOutcomeFactory

OUTCOMES = {
    "Critical Success": 2,
    "Success": 1,
    "Partial Success": 0,
    "Failure": -1,
    "Critical Failure": -2,
}


class TrialBuilder(CreditedPageRules, BuilderPageCase):
    form_id = "trial-form"
    tables = (MissionOptionRoute, Consequence, ConsequenceEffect)
    remade_tables = (ConsequenceEffect,)

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.tier_pks = {
            name: CheckOutcomeFactory(name=name, success_level=level).pk
            for name, level in OUTCOMES.items()
        }
        technique = TechniqueFactory(name="Read the Cup", gift=GiftFactory(name="Sight"))
        entry = CodexEntryFactory(name="What her sight truly sees")
        CodexKnowledgeRequirementFactory(codex_entry=entry, path=None, technique=technique)
        crypt = MissionTemplateFactory(name="The poisoner's crypt")
        option = MissionOptionFactory(
            node=MissionNodeFactory(template=crypt, key="jars", is_entry=True),
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.AUTHORED,
            authored_check_type=CheckTypeFactory(name="Name the poisons"),
            authored_base_risk=35,
        )
        cls.option_pk, cls.technique_pk, cls.entry_pk = option.pk, technique.pk, entry.pk
        cls.stairs_pk = MissionNodeFactory(template=crypt, key="stairs").pk
        cls.poisoner_pk = CodexEntryFactory(name="The dead poisoner").pk
        cls.fever_pk = ConditionTemplateFactory(name="Crypt fever").pk
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("admin_trial_builder", args=[self.option_pk])
        page = self.open(self.url).fill(
            "trial", codex_entry=self.entry_pk, technique=self.technique_pk, meter_size=40
        )
        for name in OUTCOMES:
            page.fill(self.tier(name), label=f"Crypt jars, {name}")
            if name != "Critical Failure":
                page.fill(self.tier(name), outcome_text=f"What a {name} reads.")
        scar = {"cost_kind": "scar", "cost_severity": 2}
        fever = {"cost_kind": "condition", "cost_template": self.fever_pk}
        page.fill(
            self.tier("Critical Success"),
            codex_mode="known",
            grant_outright="on",
            reward_kind="cosmetic",
            reward_tier=3,
            next_node=self.stairs_pk,
            **scar,
        )
        page.fill(self.tier("Success"), codex_mode="known", training_points=15, **scar)
        page.fill(
            self.tier("Partial Success"),
            codex_mode="lead",
            codex_entry=self.poisoner_pk,
            cost_severity=1,
            **fever,
        )
        page.fill(self.tier("Failure"), cost_severity=2, **fever)
        self.built = self.save(page, save_continue="Save and continue editing")

    def tier(self, name: str) -> str:
        """The prefix of one result's fields."""
        return f"tier{self.tier_pks[name]}"

    def tier_errors(self, page: StaffPage, name: str) -> str:
        """What the page says is wrong, on that result's own panel."""
        drawn = page.html.partition(f'testid="tier-errors-{self.tier_pks[name]}">')[2]
        return page_text(drawn.partition("</ul>")[0])

    def edited_page(self) -> StaffPage:
        return self.open(self.url).fill(self.tier("Success"), training_points=20)

    def route(self, name: str) -> MissionOptionRoute:
        return MissionOptionRoute.objects.get(option=self.option_pk, outcome_tier__name=name)

    def effects(self, name: str) -> list[ConsequenceEffect]:
        return list(self.route(name).consequence.effects.order_by("execution_order"))

    def test_one_save_writes_every_result_with_its_effects_in_order(self) -> None:
        self.assertIn("Saved and credited to you.", self.built.text)
        routed = MissionOptionRoute.objects.filter(option=self.option_pk)
        # The result left empty keeps no route.
        self.assertEqual(
            set(routed.values_list("outcome_tier__name", flat=True)),
            {"Critical Success", "Success", "Partial Success", "Failure"},
        )

        known, outright, scar, cosmetic = self.effects("Critical Success")
        crit = self.route("Critical Success")
        self.assertEqual(
            (crit.target_node_id, crit.outcome_text),
            (self.stairs_pk, "What a Critical Success reads."),
        )
        self.assertEqual((known.codex_entry_id, known.grants_known), (self.entry_pk, True))
        self.assertEqual(
            (outright.technique_id, outright.grants_technique_outright),
            (self.technique_pk, True),
        )
        self.assertEqual((scar.scar_is_cosmetic, scar.condition_severity), (False, 2))
        self.assertEqual((cosmetic.scar_is_cosmetic, cosmetic.condition_severity), (True, 3))
        _known, training, _scar = self.effects("Success")
        self.assertEqual((training.training_points, training.training_meter_size), (15, 40))
        lead, fever = self.effects("Partial Success")
        self.assertEqual((lead.codex_entry_id, lead.grants_known), (self.poisoner_pk, False))
        self.assertEqual(
            (fever.effect_type, fever.condition_template_id, fever.condition_severity),
            (EffectType.APPLY_CONDITION, self.fever_pk, 1),
        )
        for row in (crit, crit.consequence, known, outright, scar, cosmetic):
            self.assertEqual(row.written_by, self.writer)

    def test_a_trial_that_breaks_a_rule_is_refused_on_the_result_that_breaks_it(self) -> None:
        """The rules are the check system's own (#4343); the page and its live check ask them."""
        ultimate = TechniqueFactory(name="The Last Word", is_ultimate=True)
        crit, win, partial, failure = (
            "Critical Success",
            "Success",
            "Partial Success",
            "Failure",
        )
        broken = (
            (win, {"cost_kind": "none"}, "opens or trains a technique and has no cost"),
            (crit, {"cost_kind": "none"}, "A cosmetic Mage Scar is a reward, not a cost"),
            (
                win,
                {"cost_kind": "none", "deliberately_free": "on"},
                "Say why this is deliberately free of cost.",
            ),
            (
                partial,
                {"codex_mode": "known"},
                "An entry is made known only at Success or Critical Success.",
            ),
            (
                failure,
                {"codex_mode": "lead", "codex_entry": self.entry_pk},
                "This entry gates a technique; it may not be granted on a Failure",
            ),
            # The page draws neither control on these results; a post by hand is refused too.
            (
                win,
                {"grant_outright": "on"},
                "Granting outright is for Critical Success only.",
            ),
            (
                partial,
                {"reward_kind": "cosmetic", "reward_tier": 1},
                "A cosmetic Mage Scar is a reward for Success or better.",
            ),
            ("", {"trial-meter_size": ""}, "give the size"),
            ("", {"trial-technique": ""}, "Pick the technique this trial trains"),
            ("", {"trial-technique": ultimate.pk}, "only at Audere"),
        )
        for name, values, told in broken:
            with self.subTest(told=told):
                page = self.open(self.url)
                for field, value in values.items():
                    key = f"{self.tier(name)}-{field}" if name else field
                    page.fields[key] = [str(value)]

                self.assert_refused(page, "Nothing was saved.", told)

                if name:
                    self.assertIn(told, self.tier_errors(self.refuse(page), name))
                stored = self.stored(self.tables)
                rail, by_result = self.live_check(page)
                self.assertIn(told, rail)
                self.assertIn(f"Blocks save: {name}", rail)
                if name:
                    self.assertIn(told, by_result[str(self.tier_pks[name])])
                self.assertEqual(self.stored(self.tables), stored)

        free = {"cost_kind": "none", "deliberately_free": "on", "free_reason": "She has paid."}
        self.save(self.open(self.url).fill(self.tier(win), **free))
        self.assertEqual(self.route(win).consequence.free_reason, "She has paid.")

    def live_check(self, page: StaffPage) -> tuple[str, dict[str, str]]:
        """What the page's script is told after an edit, before anything is saved: the rail,
        and the messages of each result by its key."""
        url = reverse("admin_trial_builder_check", args=[self.option_pk])
        answer = self.client.post(url, page.fields).json()
        by_result = {pk: page_text(" ".join(told)) for pk, told in answer["tier_errors"].items()}
        return page_text(answer["rail"]), by_result

    def test_the_rail_says_what_the_trial_gives_and_what_to_look_at(self) -> None:
        for line in (
            "Every row that opens or trains the technique carries a real cost.",
            "knows entry, technique outright, scar tier 2, reward: cosmetic scar tier 3",
            "Opens: Read the Cup (Sight).",
            "No teacher or Academy offers Read the Cup",
        ):
            self.assertIn(line, self.built.text)

        elsewhere = ConsequenceFactory(
            outcome_tier_id=self.tier_pks["Success"], label="The other crypt"
        )
        ConsequenceEffectFactory(
            consequence=elsewhere,
            effect_type=EffectType.GRANT_CODEX,
            codex_entry_id=self.entry_pk,
            grants_known=True,
        )
        TrainOfferDetailsFactory(
            technique_id=self.technique_pk,
            learn_ap_cost=30,
            offer__role__faction_affiliation=OrganizationFactory(name="Hall of Lanterns"),
        )
        page = self.open(self.url)
        page.fill(self.tier("Partial Success"), training_points=5)
        page.fill(self.tier("Critical Success"), cost_severity=1)
        page.fill(self.tier("Failure"), outcome_text="")
        checked, _by_result = self.live_check(page)

        saved = self.save(page, save_continue="Save and continue editing").text

        for line in (
            "the 5 points apply only to a character who already knows the entry",
            "Critical Success costs less than Success. Intended?",
            "Failure: outcome text is empty.",
            "The other crypt",
            "Hall of Lanterns, 30 point meter",
        ):
            self.assertIn(line, saved)
            self.assertIn(line, checked)
        self.assertNotIn("No teacher or Academy offers", saved)
        self.assertNotIn("Blocks save", saved)

    def test_effects_made_elsewhere_stay_after_the_ones_the_page_writes(self) -> None:
        ConsequenceEffectFactory(
            consequence=self.route("Success").consequence,
            effect_type=EffectType.ADD_PROPERTY,
            execution_order=2,
            property=PropertyFactory(name="cursed"),
            property_value=1,
        )

        self.save(self.edited_page())

        self.assertEqual(
            [effect.effect_type for effect in self.effects("Success")],
            [
                EffectType.GRANT_CODEX,
                EffectType.TECHNIQUE_TRAINING,
                EffectType.MAGICAL_SCARS,
                EffectType.ADD_PROPERTY,
            ],
        )

    def test_a_consequence_another_route_also_uses_is_never_written_here(self) -> None:
        option = MissionOption.objects.get(pk=self.option_pk)
        other = MissionOptionFactory(
            node=option.node,
            option_kind=OptionKind.CHECK,
            authored_check_type=option.authored_check_type,
        )
        failure = self.route("Failure")
        MissionOptionRouteFactory(
            option=other, outcome_tier=failure.outcome_tier, consequence=failure.consequence
        )
        twice = ConsequenceFactory(outcome_tier=failure.outcome_tier, label="Used twice")
        for name in ("Partial Success", "Critical Failure"):
            MissionOptionRoute.objects.update_or_create(
                option=option,
                outcome_tier_id=self.tier_pks[name],
                defaults={"consequence": twice},
            )
        before = self.stored((Consequence, ConsequenceEffect))
        page = self.edited_page()
        self.assertEqual(page.text.count("edited on its own page , not here."), 3)
        self.assertIn("also used by another tier of this option", page.text)
        for name in ("Failure", "Partial Success"):
            page.fields[f"{self.tier(name)}-label"] = ["Renamed"]
            page.fields[f"{self.tier(name)}-cost_kind"] = ["none"]

        self.save(page)

        success = self.route("Success").consequence_id
        after = self.stored((Consequence, ConsequenceEffect))
        self.assertEqual(after["Consequence"], before["Consequence"])
        self.assertEqual(
            [row for row in after["ConsequenceEffect"] if row["consequence_id"] != success],
            [row for row in before["ConsequenceEffect"] if row["consequence_id"] != success],
        )

    def test_deleting_a_trial_removes_its_routes_and_it_leaves_the_list(self) -> None:
        index = reverse("admin_trial_builder_index")
        self.assertRedirects(self.client.get(index, {"option": self.option_pk}), self.url)
        self.assertIn("The poisoner's crypt", page_text(self.client.get(index).content.decode()))

        delete = reverse("admin_trial_builder_delete", args=[self.option_pk])
        gone = self.client.post(delete, self.built.fields, follow=True)

        self.assertIn("Deleted 4 trial routes.", page_text(gone.content.decode()))
        self.assertEqual(self.stored(self.tables), {t.__name__: [] for t in self.tables})
        self.assertNotIn("The poisoner's crypt", page_text(self.client.get(index).content.decode()))

    def test_an_option_with_no_check_has_no_trial_page(self) -> None:
        node = MissionOption.objects.get(pk=self.option_pk).node
        branch = MissionOptionFactory(node=node, option_kind=OptionKind.BRANCH)

        page = self.client.get(reverse("admin_trial_builder", args=[branch.pk]))

        self.assertEqual(page.status_code, 404)
