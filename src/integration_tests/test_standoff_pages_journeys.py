"""Journeys for the pages that author a standoff: what a creature wants and whom it spares.

A Sellsword is affiliated with the Company, whose parent is the Guilds, in the Riverland. Each
of them holds a faction rule, so a Sellsword stands under four. Two beats place it: one as its
template has it, one with every part changed for that beat (#4354, #4361, #4415).
"""

from __future__ import annotations

from datetime import timedelta
import json

from django.urls import reverse
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import CharacterFactory
from integration_tests.builder_pages import (
    BuilderPageCase,
    CreditedPageRules,
    StaffPage,
    SuperuserPageRules,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.constants import CauseKind, OpponentTier
from world.combat.factories import CreatureTemplateFactory
from world.combat.models import CreatureTemplate
from world.conditions.factories import CapabilityTypeFactory
from world.mechanics.factories import ApplicationFactory, PropertyFactory
from world.missions.factories import MissionOptionOpponentLineFactory
from world.societies.factories import (
    OrganizationFactory,
    OrganizationMembershipFactory,
    OrganizationReputationFactory,
    SocietyFactory,
)
from world.societies.models import Organization
from world.species.factories import LanguageFactory
from world.standoffs.constants import CauseEffect, DriveStrength
from world.standoffs.factories import (
    CreatureDriveFactory,
    FactionRuleFactory,
    StandoffApproachFactory,
)
from world.standoffs.models import (
    CreatureDrive,
    FactionRule,
    OpponentLineDrive,
    OpponentLineFactionRuleSuppression,
    StandoffConfig,
)
from world.stories.factories import BeatOpponentLineFactory
from world.stories.models import BeatOpponentLine

#: A reputation value inside the Honored tier.
HONORED = 600


def leaf(leaf_name: str, **params: str) -> str:
    """One test, as the rule widget posts it."""
    return json.dumps({"leaf": leaf_name, "params": params})


class StandoffPageCase(BuilderPageCase):
    """The Sellsword, whom it answers to, and the two beats that place it."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        riverland = SocietyFactory(name="Riverland")
        guilds = OrganizationFactory(name="Guilds", society=riverland)
        company = OrganizationFactory(name="Company", parent_org=guilds, society=riverland)
        harbor = OrganizationFactory(name="Harbor", society=riverland)
        sellsword = CreatureTemplateFactory(
            name="Sellsword",
            tier=OpponentTier.MOOK,
            cause=CauseKind.ORDERS,
            cause_margin_percent=10,
            organization=company,
            language=LanguageFactory(name="Rivertongue"),
        )
        greedy = PropertyFactory(name="Greedy", description="They want to be paid.")
        fearful = PropertyFactory(name="Fearful")
        prudent = PropertyFactory(name="Prudent")
        CreatureDriveFactory(
            creature_template=sellsword, property=greedy, strength=DriveStrength.MAJOR
        )
        CreatureDriveFactory(
            creature_template=sellsword, property=fearful, strength=DriveStrength.MINOR
        )
        coin = CapabilityTypeFactory(name="Coin")
        ApplicationFactory(capability=coin, target_property=greedy)
        StandoffApproachFactory(name="Offer a purse", capability=coin)
        FactionRuleFactory(
            creature_template=sellsword,
            rule=json.loads(leaf("associated_with_org", org="Harbor")),
            drive=greedy,
            drive_shift=1,
            difficulty_shift_bands=-1,
            cause_effect=CauseEffect.SUPPRESS,
            angle_text="They know the docks.",
        )
        for owner, test in (
            ({"organization": company}, leaf("associated_with_org", org="Company")),
            ({"organization": company}, leaf("min_org_reputation", org="Harbor", tier="honored")),
            ({"organization": guilds}, "{}"),
            ({"society": riverland}, "{}"),
        ):
            FactionRuleFactory(creature_template=None, rule=json.loads(test), **owner)
        plain = BeatOpponentLineFactory(
            creature_template=sellsword, count=6, beat__internal_description="The ford"
        )
        changed = BeatOpponentLineFactory(
            creature_template=sellsword,
            count=2,
            beat__internal_description="The toll house",
            opens_as_standoff=True,
            cause_override=CauseKind.HUNGER,
            cause_margin_override=25,
            organization=guilds,
        )
        for drive, strength in ((fearful, None), (prudent, DriveStrength.MINOR)):
            OpponentLineDrive.objects.create(beat_line=changed, property=drive, strength=strength)
        OpponentLineFactionRuleSuppression.objects.create(
            beat_line=changed, faction_rule=FactionRule.objects.get(society=riverland)
        )
        cls.sellsword_pk, cls.plain_pk, cls.changed_pk = sellsword.pk, plain.pk, changed.pk
        cls.company_pk, cls.guilds_pk, cls.harbor_pk = company.pk, guilds.pk, harbor.pk
        cls.riverland_pk = riverland.pk
        cls.greedy_pk, cls.fearful_pk, cls.prudent_pk = greedy.pk, fearful.pk, prudent.pk
        flush_cache()


class StandoffProfile(CreditedPageRules, StandoffPageCase):
    """The creature template's own profile: its cause, its drives and its faction rules."""

    tables = (CreatureTemplate, CreatureDrive, FactionRule)

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("admin_standoff_profile", args=[self.sellsword_pk])

    def edited_page(self) -> StaffPage:
        return self.open(self.url).fill(cause_margin_percent=15)

    def test_one_save_writes_the_cause_the_drives_and_the_rules(self) -> None:
        page = self.edited_page().fill(cause=CauseKind.PREDATION)
        page.fill(
            page.row_of("drives", "property", self.greedy_pk), strength=DriveStrength.DEFINING
        )
        page.fill(page.row_of("drives", "property", self.fearful_pk), DELETE="on")
        page.add_row("drives", property=self.prudent_pk, strength=DriveStrength.MINOR)
        page.fill("rules-0", angle_text="They were born on the docks.")
        page.add_row(
            "rules",
            rule=leaf("has_capability", name="Coin"),
            difficulty_shift_bands=-1,
            cause_effect=CauseEffect.PROVOKE,
            angle_text="They can smell money.",
        )

        saved = self.save(page, save_continue="Save and continue editing")

        self.assertIn("Saved and credited to you.", saved.text)
        self.assertEqual(saved.url, self.url)
        sellsword = CreatureTemplate.objects.get(pk=self.sellsword_pk)
        self.assertEqual(
            (sellsword.cause, sellsword.cause_margin_percent, sellsword.written_by),
            (CauseKind.PREDATION, 15, self.writer),
        )
        self.assertEqual(
            dict(CreatureDrive.objects.values_list("property", "strength")),
            {self.greedy_pk: DriveStrength.DEFINING, self.prudent_pk: DriveStrength.MINOR},
        )
        rules = FactionRule.objects.filter(creature_template=sellsword)
        self.assertEqual(
            {(one.rule["leaf"], one.cause_effect, one.angle_text) for one in rules},
            {
                ("associated_with_org", CauseEffect.SUPPRESS, "They were born on the docks."),
                ("has_capability", CauseEffect.PROVOKE, "They can smell money."),
            },
        )

    def test_save_returns_to_the_creatures_own_page(self) -> None:
        response = self.submit(self.edited_page(), save="Save")

        self.assertRedirects(
            response,
            reverse("admin:arxii_creaturetemplate_change", args=[self.sellsword_pk]),
            fetch_redirect_response=False,
        )
        # That page leads back here and has no second table to edit the same rules in.
        change = self.client.get(response.url).content.decode()
        self.assertIn(self.url, change)
        self.assertNotIn("Faction rules", change)

    def test_a_rule_the_game_cannot_read_is_refused(self) -> None:
        self.assert_refused(
            self.edited_page().fill("rules-0", rule='{"op": "XOR", "of": []}'), "unknown op 'XOR'"
        )

    def test_the_page_shows_what_reaches_the_creature_and_how_it_would_act(self) -> None:
        page = self.open(f"{self.url}?level=9&party=3")
        self.assertIn("admin/css/widgets.css", page.html)
        shown = page.text

        for line in (
            "They want to be paid. Offer a purse",
            "nothing yet: no approach's capability aims at it",
            # Its own rule is edited on the page; these come from above it.
            "matches everyone Guilds",
            "matches everyone Riverland",
            "A level 9 character",
            "With margin 10, 3 level 9 characters hold back up to",
            "Any botched press or terms against them also counts as a provocation.",
            "used in 2 placements",
            "The ford · x6 Beat: The toll house · x2 · opens as a standoff · edits here",
        ):
            self.assertIn(line, shown)


class FactionRulesPage(SuperuserPageRules, StandoffPageCase):
    """An organization's or a society's rules. They are not credited, so nobody is gated."""

    tables = (FactionRule,)

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("admin_faction_rules_organization", args=[self.company_pk])

    def edited_page(self) -> StaffPage:
        return self.open(self.url).fill("rules-0", difficulty_shift_bands=-2)

    def test_one_save_writes_the_organizations_rules_and_nobody_elses(self) -> None:
        others = FactionRule.objects.exclude(organization=self.company_pk)
        before = list(others.values())
        page = self.edited_page().fill("rules-1", DELETE="on")
        page.add_row(
            "rules",
            rule=leaf("max_org_reputation", org="Harbor", tier="despised"),
            angle_text="They hate the docks.",
        )

        saved = self.save(page, save_continue="Save and continue editing")

        self.assertIn("Faction rules saved.", saved.text)
        self.assertEqual(saved.url, self.url)
        self.assertIn("associated_with_org: Company", saved.text)
        rules = FactionRule.objects.filter(organization=self.company_pk)
        self.assertEqual(rules.count(), 2)
        self.assertEqual(
            {(one.rule["leaf"], one.difficulty_shift_bands) for one in rules},
            {("associated_with_org", -2), ("max_org_reputation", 0)},
        )
        self.assertEqual(list(others.all().values()), before)

    def test_a_rule_is_edited_with_the_rule_builder(self) -> None:
        """``predicate_widget.js`` finds the field by this element. Without it staff type JSON."""
        page = self.open(self.url)

        self.assertIn('<div class="pred-host" data-target="id_rules-0-rule"', page.html)
        self.assertIn("admin/css/widgets.css", page.html)

    def test_a_society_holds_its_own_rules(self) -> None:
        page = self.open(reverse("admin_faction_rules_society", args=[self.riverland_pk]))
        self.assertIn("Nothing above this society holds a faction rule.", page.text)

        self.save(page.fill("rules-0", drive_shift=1))

        self.assertEqual(FactionRule.objects.get(society=self.riverland_pk).drive_shift, 1)

    def test_a_rule_the_game_cannot_read_is_refused(self) -> None:
        unknown_tier = leaf("max_org_reputation", org="Harbor", tier="?")
        self.assert_refused(self.edited_page().fill("rules-1", rule=unknown_tier), "must be one of")

    def test_the_page_says_whom_the_rules_reach_and_why_one_matches_a_character(self) -> None:
        ottilie = CharacterSheetFactory(character=CharacterFactory(db_key="Ottilie"))
        OrganizationMembershipFactory(
            persona=ottilie.primary_persona,
            organization=Organization.objects.get(pk=self.company_pk),
            left_at=timezone.now() - timedelta(days=100),
        )
        OrganizationReputationFactory(
            persona=ottilie.primary_persona,
            organization=Organization.objects.get(pk=self.harbor_pk),
            value=HONORED,
        )

        shown = self.open(f"{self.url}?character=Ottilie").text

        for line in (
            "matches everyone Guilds",
            "matches everyone Riverland",
            # The toll house's line is affiliated with the Guilds instead.
            "1 creature template affiliated (Sellsword) · 1 placement",
            "association: formerly a member of Company",
            "Harbor holds you in high regard (Honored)",
        ):
            self.assertIn(line, shown)
        self.assertIn(
            'No character is called "Nobody".', self.open(f"{self.url}?character=Nobody").text
        )


class PlacementPage(SuperuserPageRules, StandoffPageCase):
    """One beat's or mission's use of a creature. A line is not credited either."""

    tables = (BeatOpponentLine, OpponentLineDrive, OpponentLineFactionRuleSuppression)
    remade_tables = (OpponentLineDrive, OpponentLineFactionRuleSuppression)

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("admin_placement_beat", args=[self.changed_pk])

    def edited_page(self) -> StaffPage:
        return self.open(self.url).fill(cause_margin_override=30)

    def test_a_placement_changes_the_creature_for_its_own_beat_only(self) -> None:
        templates = (CreatureTemplate, CreatureDrive, FactionRule)
        before = self.stored(templates)
        society_rule = FactionRule.objects.get(society=self.riverland_pk).pk
        page = self.open(reverse("admin_placement_beat", args=[self.plain_pk]))
        self.assertIn("admin/css/widgets.css", page.html)
        for line in (
            "(template: Orders)",
            "(same: Major)",
            "Blank keeps the template's margin (10).",
            "matches everyone Guilds",
            "6 Sellsword. Cause Orders, margin 10. Drives Greedy (Major), Fearful (Minor). "
            "5 faction rules. Affiliated with Company. Speaks Rivertongue.",
        ):
            self.assertIn(line, page.text)
        page.fill(
            opens_as_standoff="on", cause_override=CauseKind.PREDATION, cause_margin_override=15
        )
        page.fill(
            **{
                f"drive_{self.greedy_pk}": DriveStrength.DEFINING,
                f"drive_{self.fearful_pk}": "remove",
            },
            switched_off=[society_rule],
        )
        page.add_row("added", property=self.prudent_pk, strength=DriveStrength.MINOR)

        saved = self.save(page, save_continue="Save and continue editing")

        self.assertIn(
            "6 Sellsword. Cause Predation, margin 15. Drives Greedy (Defining), Prudent (Minor). "
            "4 faction rules. Affiliated with Company. Speaks Rivertongue.",
            saved.text,
        )
        line = BeatOpponentLine.objects.get(pk=self.plain_pk)
        self.assertEqual(
            (line.opens_as_standoff, line.cause_override, line.cause_margin_override),
            (True, CauseKind.PREDATION, 15),
        )
        self.assertEqual(
            dict(line.drive_edits.values_list("property", "strength")),
            {
                self.greedy_pk: DriveStrength.DEFINING,
                self.fearful_pk: None,
                self.prudent_pk: DriveStrength.MINOR,
            },
        )
        switched_off = line.faction_rule_suppressions.values_list("faction_rule", flat=True)
        self.assertEqual(list(switched_off), [society_rule])
        self.assertEqual(self.stored(templates), before)

    def test_a_mission_options_line_has_the_page_at_the_missions_level(self) -> None:
        line = MissionOptionOpponentLineFactory(
            creature_template=CreatureTemplate.objects.get(pk=self.sellsword_pk),
            option__node__template__level_band_min=4,
            option__node__template__level_band_max=7,
        )
        page = self.open(reverse("admin_placement_mission", args=[line.pk]))
        self.assertIn("The mission's level band is 4 to 7.", page.text)

        self.save(page.fill(cause_margin_override=40))

        line.refresh_from_db()
        self.assertEqual(line.cause_margin_override, 40)


class StandoffConfigPage(BuilderPageCase):
    """The game-wide cause numbers, on their own change page."""

    form_id = "standoffconfig_form"

    def test_the_preview_says_what_the_saved_numbers_do(self) -> None:
        config = StandoffConfig.load()
        page = self.open(reverse("admin:arxii_standoffconfig_change", args=[config.pk]))

        saved = self.save(
            page.fill(hunger_margin_step=15, territory_patience=4),
            _continue="Save and continue editing",
        )

        # Each of three unfed actions widens the margin by 15.
        self.assertIn("after 3 unfed actions, by 45 percent.", saved.text)
        self.assertIn("A Territory group warns after action 3, fires after action 4.", saved.text)
        config.refresh_from_db()
        self.assertEqual((config.hunger_margin_step, config.territory_patience), (15, 4))
