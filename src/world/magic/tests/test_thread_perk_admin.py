"""The staff admin pages for thread perks and the perk config (#4458)."""

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from evennia.accounts.models import AccountDB

from web.admin.tests.support import form_data
from world.covenants.factories import VowFocusPickFactory
from world.magic.admin import ThreadPerkAdmin
from world.magic.constants import TargetKind
from world.magic.factories import (
    GiftFactory,
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models.perks import ThreadPerk, ThreadPerkConfig
from world.magic.perk_admin_shared import (
    PERK_REQUIREMENT_INLINES,
    REQUIRES_LOOP,
    ThreadPerkAdminForm,
)
from world.traits.factories import TraitFactory


class ThreadPerkAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountDB.objects.create_superuser(
            "perkadmin4458", "perkadmin4458@example.com", "pw-123456"
        )
        cls.perk = ThreadPerkFactory(name="Admin perk")
        cls.gift = GiftFactory()
        cls.trait = TraitFactory()

    def setUp(self) -> None:
        self.client.force_login(self.staff)
        self.url = reverse("admin:arxii_threadperk_change", args=[self.perk.pk])

    def _post(self, url: str, **changes: str):
        data = form_data(self.client.get(url))
        data.update(changes)
        data["_save"] = "Save"
        return self.client.post(url, data)

    def _field_errors(self, response) -> dict[str, list[str]]:
        self.assertEqual(response.status_code, 200, "the page should refuse the save")
        return dict(response.context["adminform"].form.errors)

    def test_target_that_does_not_fit_the_thread_kind_is_refused(self) -> None:
        response = self._post(
            self.url,
            target_kind=TargetKind.TRAIT,
            target_gift=str(self.gift.pk),
        )
        errors = self._field_errors(response)
        self.assertIn("target_gift", errors)
        self.assertIn("Set Thread kind to Gift", errors["target_gift"][0])

    def test_a_second_target_is_refused_on_the_extra_field(self) -> None:
        response = self._post(
            self.url,
            target_kind=TargetKind.GIFT,
            target_gift=str(self.gift.pk),
            target_trait=str(self.trait.pk),
        )
        errors = self._field_errors(response)
        self.assertEqual(set(errors), {"target_trait"})
        self.assertIn("A perk names one target", errors["target_trait"][0])

    def test_a_target_matching_the_kind_saves(self) -> None:
        response = self._post(self.url, target_kind=TargetKind.GIFT, target_gift=str(self.gift.pk))
        self.assertEqual(response.status_code, 302)
        self.perk.refresh_from_db()
        self.assertEqual(self.perk.target_gift, self.gift)

    def test_a_perk_cannot_require_itself_or_a_chain_back_to_itself(self) -> None:
        middle = ThreadPerkFactory(name="Middle perk", requires=self.perk)
        outer = ThreadPerkFactory(name="Outer perk", requires=middle)
        for chosen in (self.perk, outer):
            response = self._post(self.url, requires=str(chosen.pk))
            self.assertIn(REQUIRES_LOOP, self._field_errors(response)["requires"])

    def test_requires_a_perk_that_leads_nowhere_back_saves(self) -> None:
        other = ThreadPerkFactory(name="Other perk")
        self.assertEqual(self._post(self.url, requires=str(other.pk)).status_code, 302)

    def test_change_page_shows_every_field_and_inline(self) -> None:
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        wanted_fields = [
            "name",
            "description",
            "description_guidance",
            "target_kind",
            "target_trait",
            "target_technique",
            "target_gift",
            "target_facet",
            "target_covenant_role",
            "target_mantle",
            "target_organization",
            "target_relationship_type",
            "former_relationship_type",
            "soul_tether_role",
            "trait_type",
            "resonance",
            "affinity",
            "required_facet",
            "min_thread_level",
            "required_resonance_points",
            "requires",
            "value",
            "condition_template",
            "flat_intensity_delta",
            "look_text",
            "sight_text",
            "creation_point_cost",
            "discovery_achievement",
            "codex_entry",
        ]
        for name in wanted_fields:
            self.assertContains(page, f'name="{name}"', msg_prefix=name)
        for label in ("Cost", "Held by", "This condition"):
            self.assertContains(page, label)
        models_on_page = {
            inline.formset.model.__name__ for inline in page.context["inline_admin_formsets"]
        }
        expected = {
            "ThreadPerkLimit",
            "ThreadPerkDamageProfile",
            "ThreadPerkAppliedCondition",
            "VowSituationalPerk",
            *(inline.model.__name__ for inline in PERK_REQUIREMENT_INLINES),
        }
        self.assertEqual(models_on_page, expected)

    def test_held_by_counts_held_perks_and_not_refunded_ones_in_one_query(self) -> None:
        ThreadPerkHoldingFactory(perk=self.perk, thread=ThreadFactory())
        ThreadPerkHoldingFactory(perk=self.perk, thread=ThreadFactory())
        ThreadPerkHoldingFactory(perk=self.perk, thread=ThreadFactory(), refunded_at=timezone.now())
        perk_admin = ThreadPerkAdmin(ThreadPerk, admin_site=None)
        with CaptureQueriesContext(connection) as queries:
            shown = perk_admin.held_by(self.perk)
        self.assertEqual(shown, "2")
        self.assertEqual(len(queries), 1)

    def test_cost_shows_in_perk_points_and_unsaved_perk_says_so(self) -> None:
        perk_admin = ThreadPerkAdmin(ThreadPerk, admin_site=None)
        self.assertEqual(perk_admin.cost(self.perk), "4 perk points")
        self.assertEqual(perk_admin.cost(None), "Shown once saved.")

    def test_vow_page_edits_the_same_row_and_keeps_the_covenant_role_kind(self) -> None:
        pick = VowFocusPickFactory(name="Vow perk")
        url = reverse("admin:arxii_vowfocuspick_change", args=[pick.pk])
        page = self.client.get(url)
        self.assertNotContains(page, 'name="target_kind"')
        response = self._post(url, value="6")
        self.assertEqual(response.status_code, 302)
        saved = ThreadPerk.objects.get(pk=pick.pk)
        self.assertEqual(saved.value, 6)
        self.assertEqual(saved.target_kind, TargetKind.COVENANT_ROLE)

    def test_form_help_text_has_no_angle_brackets(self) -> None:
        form = ThreadPerkAdminForm()
        for name, field in form.fields.items():
            self.assertNotIn("<", field.help_text, name)


class ThreadPerkConfigAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountDB.objects.create_superuser(
            "perkconfig4458", "perkconfig4458@example.com", "pw-123456"
        )
        cls.config = ThreadPerkConfig.objects.get_or_create(pk=1)[0]

    def setUp(self) -> None:
        self.client.force_login(self.staff)

    def test_page_points_to_the_perk_points_lane_and_takes_a_free_refund(self) -> None:
        """The approved form's help reads "Zero makes it free", so 0 saves."""
        url = reverse("admin:arxii_threadperkconfig_change", args=[self.config.pk])
        page = self.client.get(url)
        self.assertContains(page, "Thread perk points lane")
        self.assertContains(page, "panel-scaling")
        self.assertContains(page, "lane__exact=thread_perk_points")
        self.assertContains(page, "Zero makes it free.")
        data = form_data(page)
        data.update({"refund_ap_cost": "0", "_save": "Save"})
        saved = self.client.post(url, data)
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(ThreadPerkConfig.objects.get(pk=1).refund_ap_cost, 0)

    def test_a_second_config_row_cannot_be_added(self) -> None:
        self.assertEqual(
            self.client.get(reverse("admin:arxii_threadperkconfig_add")).status_code, 403
        )
