"""The kindled resonances admin pages (#5124, Screen 8) render and save for a staff user."""

from django import forms
from django.test import TestCase, tag
from django.urls import reverse
from evennia.accounts.models import AccountDB

from web.admin.tests.support import form_data
from world.character_sheets.models import MoodOption
from world.checks.constants import ModifierSize
from world.conditions.factories import ConditionTemplateFactory
from world.covenants.perks.constants import Situation
from world.magic.factories import (
    AffinityFactory,
    KindledStrengthTierFactory,
    KindlingConfigFactory,
    KindlingFactory,
    KindlingSituationFactory,
    ReflectionFactory,
    ResonanceFactory,
    SettlingRiteFactory,
)
from world.magic.models import (
    AnimaRitualResonanceAward,
    KindledDeedAward,
    KindledStrengthTier,
    KindlingConfig,
    KindlingSituation,
    RallyKindlingStrength,
)
from world.mechanics.factories import PropertyFactory
from world.missions.factories import MissionTemplateFactory
from world.traits.factories import CheckOutcomeFactory

PLAY_ROWS = ("kindling", "reflection", "settlingrite")


class KindlingAdminPagesTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountDB.objects.create_superuser(
            "kindling5124", "kindling5124@example.com", "pw-123456"
        )
        cls.affinity = AffinityFactory()
        cls.resonance = ResonanceFactory(affinity=cls.affinity)
        KindlingSituationFactory(resonance=None, for_affinity=cls.affinity)
        KindlingSituationFactory(resonance=cls.resonance)
        cls.tiers = [
            KindledStrengthTierFactory(rank=1, name="Faint"),
            KindledStrengthTierFactory(rank=2, name="Strong"),
            KindledStrengthTierFactory(rank=3, name="Blazing"),
        ]
        cls.config = KindlingConfigFactory()
        cls.kindling = KindlingFactory()
        cls.reflection = ReflectionFactory()
        cls.rite = SettlingRiteFactory()
        cls.mission = MissionTemplateFactory()

    def test_every_page_renders(self) -> None:
        self.client.force_login(self.staff)
        pages = [reverse(f"admin:arxii_{label}_changelist") for label in PLAY_ROWS]
        pages += [
            reverse("admin:arxii_missiontheme_changelist"),
            reverse("admin:arxii_missiontheme_add"),
            reverse("admin:arxii_kindlingconfig_change", args=[self.config.pk]),
            reverse("admin:arxii_resonance_change", args=[self.resonance.pk]),
            reverse("admin:arxii_affinity_change", args=[self.affinity.pk]),
            reverse("admin:arxii_driftcorrectionconfig_changelist"),
            reverse("admin:arxii_missiontemplate_change", args=[self.mission.pk]),
            reverse("admin:arxii_vowsituationalperk_add"),
            reverse("admin:arxii_missionoption_add"),
            reverse("admin:arxii_kindling_change", args=[self.kindling.pk]),
            reverse("admin:arxii_reflection_change", args=[self.reflection.pk]),
            reverse("admin:arxii_settlingrite_change", args=[self.rite.pk]),
        ]
        for url in pages:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_play_rows_cannot_be_added_by_hand(self) -> None:
        self.client.force_login(self.staff)
        for label in PLAY_ROWS:
            with self.subTest(label=label):
                response = self.client.get(reverse(f"admin:arxii_{label}_add"))
                self.assertEqual(response.status_code, 403)

    def test_kindling_config_list_opens_the_one_page(self) -> None:
        self.client.force_login(self.staff)
        response = self.client.get(reverse("admin:arxii_kindlingconfig_changelist"))
        self.assertRedirects(
            response, reverse("admin:arxii_kindlingconfig_change", args=[self.config.pk])
        )

    def test_resonance_page_names_strengths_and_the_affinity_list(self) -> None:
        self.client.force_login(self.staff)
        response = self.client.get(
            reverse("admin:arxii_resonance_change", args=[self.resonance.pk])
        )
        inline = response.context["inline_admin_formsets"][0].formset
        choices = list(inline.forms[0].fields["strength"].choices)
        self.assertEqual(
            choices, [("", "From the source"), (1, "Faint"), (2, "Strong"), (3, "Blazing")]
        )
        self.assertContains(response, f"Also kindled by the {self.affinity.name} affinity")

    def test_the_situation_inline_has_the_demos_four_columns_and_no_raw_caption(self) -> None:
        self.client.force_login(self.staff)
        for url in (
            reverse("admin:arxii_resonance_change", args=[self.resonance.pk]),
            reverse("admin:arxii_affinity_change", args=[self.affinity.pk]),
        ):
            with self.subTest(url=url):
                page = self.client.get(url).content.decode()
                headers = ("Situation", "Setting", "Strength", "Delete?")
                positions = [page.index(f">{name}</th>") for name in headers]
                self.assertEqual(positions, sorted(positions))
                self.assertNotIn("KindlingSituation(", page)
                # Every setting field is still on the page; the script shows the applicable one.
                self.assertIn('data-param="mission_theme"', page)
                self.assertIn('id="kindling-param-map"', page)

    def test_a_situation_row_saves_through_the_resonance_admin(self) -> None:
        self.client.force_login(self.staff)
        url = reverse("admin:arxii_resonance_change", args=[self.resonance.pk])
        data = form_data(self.client.get(url))
        prefix = "kindling_situations"
        new = int(data[f"{prefix}-TOTAL_FORMS"]) - 1  # the blank extra form
        data[f"{prefix}-{new}-situation"] = Situation.IN_MELEE
        data[f"{prefix}-{new}-strength"] = "2"
        data[f"{prefix}-{new}-reason_text"] = "Held in common"
        data["_save"] = "Save"
        response = self.client.post(url, data)
        self.assertEqual(
            response.status_code, 302, response.context and response.context.get("errors")
        )
        row = KindlingSituation.objects.get(resonance=self.resonance, reason_text="Held in common")
        self.assertEqual((row.situation, row.strength), (Situation.IN_MELEE, 2))

    def test_the_config_tables_show_no_raw_caption_and_fit_the_page(self) -> None:
        RallyKindlingStrength.objects.create(outcome_tier=CheckOutcomeFactory(), strength=2)
        KindledDeedAward.objects.create(outcome_tier=CheckOutcomeFactory(), amount=4)
        self.client.force_login(self.staff)
        page = self.client.get(
            reverse("admin:arxii_kindlingconfig_change", args=[self.config.pk])
        ).content.decode()
        # Saved rows read in words wherever the model is named, never as a constructor call.
        self.assertNotIn("KindledStrengthTier(", page)
        self.assertNotIn("KindlingSituation(", page)
        self.assertIn(str(KindledStrengthTier.objects.get(rank=1)), ["Faint"])
        # The stock caption cell is hidden and the table is fitted to the module, in a rule
        # on the page itself.
        self.assertIn(".kindling-config-inline td.original p { display: none; }", page)
        self.assertIn("table-layout: fixed", page)
        self.assertEqual(page.count('class="kindling-config-inline"'), 5)

    def test_the_config_page_saves_all_its_tables_in_one_submit(self) -> None:
        self.client.force_login(self.staff)
        url = reverse("admin:arxii_kindlingconfig_change", args=[self.config.pk])
        response = self.client.get(url)
        self.assertEqual(len(response.context["inline_admin_formsets"]), 5)
        tiers = response.context["inline_admin_formsets"][0].formset
        self.assertNotIn("rank", tiers.forms[0].fields)
        self.assertEqual(len(tiers.forms), 3)
        page = response.content.decode()
        self.assertIn("Staff can rename each strength", page)
        # The demo's order: strengths, then the harm property, then Rally, then earned.
        positions = [
            page.index(text)
            for text in ("What each strength gives", "Harm property", "result kindles at")
        ]
        self.assertEqual(positions, sorted(positions))
        self.assertLess(page.index("result kindles at"), page.index("Earned per result"))
        self.assertLess(page.index("Earned per result"), page.index("Anima ritual earns"))
        self.assertIn("Recorded act days", page)
        data = form_data(response)
        harm = PropertyFactory()
        success, good = CheckOutcomeFactory(), CheckOutcomeFactory()
        data["harm_property"] = str(harm.pk)
        data["kindledstrengthtier-0-name"] = "Glimmer"
        data["kindledstrengthtier-0-rank"] = "9"  # not a form field: must be ignored
        data["kindledstrengthtier-0-pull_levels"] = "4"
        rally = "rallykindlingstrength"
        data[f"{rally}-0-outcome_tier"] = str(success.pk)
        data[f"{rally}-0-strength"] = "2"
        earned = "kindleddeedaward"
        data[f"{earned}-0-outcome_tier"] = str(good.pk)
        data[f"{earned}-0-amount"] = "5"
        data["recorded_act_days"] = "60"
        ritual = "animaritualresonanceaward"
        data[f"{ritual}-0-outcome_tier"] = str(success.pk)
        data[f"{ritual}-0-amount"] = "7"
        data["_save"] = "Save"
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        config = KindlingConfig.objects.get(pk=self.config.pk)
        self.assertEqual(config.recorded_act_days, 60)
        self.assertEqual(config.harm_property, harm)
        tier = KindledStrengthTier.objects.get(rank=1)
        self.assertEqual((tier.name, tier.pull_levels), ("Glimmer", 4))
        self.assertFalse(KindledStrengthTier.objects.filter(rank=9).exists())
        self.assertEqual(RallyKindlingStrength.objects.get(outcome_tier=success).strength, 2)
        self.assertEqual(KindledDeedAward.objects.get(outcome_tier=good).amount, 5)
        self.assertEqual(AnimaRitualResonanceAward.objects.get(outcome_tier=success).amount, 7)
        # The blank thread-kindling row posted back as shown adds nothing.
        self.assertFalse(
            KindlingSituation.objects.filter(resonance=None, for_affinity=None).exists()
        )

    @tag("regression")
    def test_staff_set_a_strengths_size_on_the_config_page(self) -> None:
        """Regression for #5424. A strength's size makes its lift a share of a level, and the
        cast reads it, but the page had no column for it, so no staff member could set one."""
        self.client.force_login(self.staff)
        url = reverse("admin:arxii_kindlingconfig_change", args=[self.config.pk])
        response = self.client.get(url)
        tiers = response.context["inline_admin_formsets"][0].formset
        self.assertIn("size", tiers.forms[0].fields)
        data = form_data(response)
        data["kindledstrengthtier-1-size"] = str(ModifierSize.MODERATE.value)
        data["_save"] = "Save"

        response = self.client.post(url, data)

        self.assertEqual(response.status_code, 302)
        sizes = dict(KindledStrengthTier.objects.values_list("rank", "size"))
        self.assertEqual(sizes, {1: None, 2: ModifierSize.MODERATE, 3: None})

    @tag("regression")
    def test_an_unchanged_save_of_the_config_page_is_accepted(self) -> None:
        """Regression for #5363. A browser posts the first option of a select that shows no
        blank, so the empty Rally row (strength 1, no result) counted as filled in and the
        page answered "This field is required" to a save that changed nothing."""
        self.client.force_login(self.staff)
        self.config.harm_property = PropertyFactory()
        self.config.save()
        url = reverse("admin:arxii_kindlingconfig_change", args=[self.config.pk])
        response = self.client.get(url)
        data = form_data(response)
        # What a browser sends: every select with nothing chosen posts its first option.
        for inline in response.context["inline_admin_formsets"]:
            for form in inline.formset.forms:
                for name, field in form.fields.items():
                    if isinstance(field.widget, forms.Select) and form[name].value() is None:
                        choices = list(field.choices)
                        if choices:
                            data[form[name].html_name] = str(choices[0][0])
        data["_save"] = "Save"
        response = self.client.post(url, data)
        errors = response.context and [
            f.errors for i in response.context["inline_admin_formsets"] for f in i.formset.forms
        ]
        self.assertEqual(response.status_code, 302, errors)
        self.assertFalse(RallyKindlingStrength.objects.exists())

    @tag("regression")
    def test_the_situation_table_is_fitted_to_the_page_on_the_affinity_page(self) -> None:
        """Regression for #5363. With a row's reason line open the situation table ran past the
        module (1284 px in a 1280 px window). This checks that the rule fitting the table to its
        module reaches the page; it cannot measure layout. The width itself was measured out of
        band in a headless browser: 1285 px before the rule and 1280 px after, every row open."""
        self.client.force_login(self.staff)
        page = self.client.get(
            reverse("admin:arxii_affinity_change", args=[self.affinity.pk])
        ).content.decode()
        self.assertIn(".kindling-inline table { width: 100%; table-layout: fixed; }", page)

    @tag("regression")
    def test_staff_author_a_situation_that_kindles_her_threads_on_the_config_page(self) -> None:
        """Regression for #5347. A row for "someone she has a thread to is in danger here" or
        "covenant members present are in bad shape" names no resonance and no affinity, and
        the only kindling tables filled one in, so staff could not save one anywhere."""
        self.client.force_login(self.staff)
        url = reverse("admin:arxii_kindlingconfig_change", args=[self.config.pk])
        data = form_data(self.client.get(url))
        prefix = "kindlingsituation"
        self.assertIn(f"{prefix}-TOTAL_FORMS", data, "the config page has no table for these rows")
        first = int(data[f"{prefix}-TOTAL_FORMS"]) - 1  # the blank extra form
        data[f"{prefix}-TOTAL_FORMS"] = str(first + 2)
        data[f"{prefix}-{first}-situation"] = Situation.THREAD_TIE_IN_DANGER
        data[f"{prefix}-{first}-is_active"] = "on"
        data[f"{prefix}-{first}-display_order"] = "0"
        data[f"{prefix}-{first + 1}-situation"] = Situation.COVENANT_IN_BAD_SHAPE
        data[f"{prefix}-{first + 1}-threshold_percent"] = "50"
        data[f"{prefix}-{first + 1}-strength"] = "2"
        data[f"{prefix}-{first + 1}-is_active"] = "on"
        data[f"{prefix}-{first + 1}-display_order"] = "1"
        data["_save"] = "Save"

        response = self.client.post(url, data)

        self.assertEqual(
            response.status_code, 302, response.context and response.context.get("errors")
        )
        tie = KindlingSituation.objects.get(situation=Situation.THREAD_TIE_IN_DANGER)
        covenant = KindlingSituation.objects.get(situation=Situation.COVENANT_IN_BAD_SHAPE)
        self.assertEqual((tie.resonance, tie.for_affinity, tie.strength), (None, None, None))
        self.assertEqual(
            (covenant.resonance, covenant.for_affinity, covenant.threshold_percent),
            (None, None, 50),
        )
        self.assertEqual(covenant.strength, 2)

    def test_a_mood_option_cannot_name_a_condition_others_can_see(self) -> None:
        """#5614: a feeling's condition is hidden, so the word's add form refuses a visible one."""
        self.client.force_login(self.staff)
        visible = ConditionTemplateFactory(name="Open Grief", is_visible_to_others=True)

        response = self.client.post(
            reverse("admin:arxii_moodoption_add"),
            {
                "name": "Grieving",
                "description": "",
                "sort_order": "0",
                "is_active": "on",
                "condition": str(visible.pk),
                "fatigue_category": "mental",
                "_save": "Save",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["adminform"].form,
            "condition",
            "This condition is visible to others. Pick a hidden one.",
        )
        self.assertFalse(MoodOption.objects.filter(name="Grieving").exists())
