"""Credit on a stock admin page is automatic and shows only on a row's History page (#5596).

Through the admin's HTTP views on the Consequence page, which is credited content and
holds a credited inline (its effects): no form, inline row or list shows a credit field;
a new row and the first change to an uncredited row are credited to the operator; a row
with a writer keeps it; the History page shows the credit and is where it is changed.
"""

import datetime
from typing import Any

from django.contrib import admin
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission
from django.test import RequestFactory, TestCase
from django.test.client import Client
from django.urls import reverse
from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache

from web.admin.add_another import COPY_OF_VAR
from web.admin.authoring.contributors import current_contributor, link_contributor
from web.admin.checks import CREDIT_FIELD_NAMES
from web.admin.tests.page_data import page_post_data
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.models import Consequence, ConsequenceEffect
from world.conditions.factories import ConditionTemplateFactory
from world.contributors.models import ContentContributor, CreditedContent

ADD = "admin:arxii_consequence_add"
CHANGE = "admin:arxii_consequence_change"
HISTORY = "admin:arxii_consequence_history"
CREDIT = "admin:arxii_consequence_credit"
LONG_AGO = datetime.date(2026, 1, 5)


def _credit(model: Any, pk: int) -> tuple[Any, Any, Any, Any]:
    """The four stored credit values of one row, read from the database."""
    return model.objects.values_list(
        "written_by_id", "written_on", "reviewed_by_id", "reviewed_on"
    ).get(pk=pk)


class AutomaticCreditTests(TestCase):
    """One scenario: a placeholder consequence and one another writer is credited for.

    The class holds primary keys only and every test starts with an empty identity map,
    so no test reads a row object an earlier test changed.
    """

    client: Client

    @classmethod
    def setUpTestData(cls) -> None:
        owner = AccountDB.objects.create_superuser("owner", "owner@example.com", "pw-123456")
        cls.owner_pk = owner.pk
        cls.me_pk = link_contributor(owner, name="Owner").pk
        outside = ContentContributor.objects.create(name="Outside Writer")
        cls.outside_pk = outside.pk
        template = ConditionTemplateFactory()
        # A placeholder: nobody is credited for it or for its effect.
        plain = ConsequenceFactory(label="Singed")
        cls.plain_pk = plain.pk
        cls.plain_effect_pk = ConsequenceEffectFactory(
            consequence=plain, condition_template=template
        ).pk
        # Written and reviewed by someone else, long ago; its effect written, not reviewed.
        theirs = ConsequenceFactory(
            label="Drenched",
            written_by=outside,
            written_on=LONG_AGO,
            reviewed_by=outside,
            reviewed_on=LONG_AGO,
        )
        cls.theirs_pk = theirs.pk
        cls.their_effect_pk = ConsequenceEffectFactory(
            consequence=theirs,
            condition_template=template,
            written_by=outside,
            written_on=LONG_AGO,
        ).pk
        flush_cache()

    def setUp(self) -> None:
        flush_cache()
        self.owner = AccountDB.objects.get(pk=self.owner_pk)
        self.client.force_login(self.owner)
        today = timezone.localdate()
        self.mine_today = (self.me_pk, today, self.me_pk, today)
        self.nobody = (None, None, None, None)
        self.theirs_long_ago = (self.outside_pk, LONG_AGO, self.outside_pk, LONG_AGO)

    def _change(self, pk: int, **changes: Any) -> None:
        """Open the row's change page, apply ``changes`` to what it would post, and save."""
        url = reverse(CHANGE, args=[pk])
        data = page_post_data(self.client.get(url))
        data.update(changes)
        data["_save"] = "Save"
        resp = self.client.post(url, data)
        self.assertEqual(resp.status_code, 302, resp.content[:400])

    # --- The fields are on no form and no list ----------------------------------------

    def test_add_and_change_pages_and_their_inline_rows_hold_no_credit_field(self) -> None:
        for url in (reverse(ADD), reverse(CHANGE, args=[self.theirs_pk])):
            with self.subTest(url=url):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200)
                drawn = set(resp.context["adminform"].form.fields)
                for inline in resp.context["inline_admin_formsets"]:
                    for form in inline.formset.forms:
                        drawn |= set(form.fields)
                self.assertEqual(drawn & set(CREDIT_FIELD_NAMES), set())
                self.assertNotContains(resp, "Written by")
                self.assertNotContains(resp, "Reviewed by")

    def test_list_page_has_no_credit_column_and_no_credit_filter(self) -> None:
        resp = self.client.get(reverse("admin:arxii_consequence_changelist"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Drenched")
        self.assertNotContains(resp, "column-credit_status")
        self.assertNotContains(resp, "credit status")
        self.assertNotContains(resp, "Outside Writer")

    def test_no_registered_admin_or_inline_draws_a_credit_field(self) -> None:
        request = RequestFactory().get("/admin/")
        request.user = self.owner
        offenders = []
        for model, model_admin in admin.site._registry.items():
            if issubclass(model, CreditedContent):
                held = set(model_admin.get_form(request).base_fields) & set(CREDIT_FIELD_NAMES)
                if held:
                    offenders.append(type(model_admin).__name__)
            for inline in model_admin.get_inline_instances(request):
                if not issubclass(inline.model, CreditedContent):
                    continue
                held = set(inline.get_formset(request).form.base_fields) & set(CREDIT_FIELD_NAMES)
                if held:
                    offenders.append(f"{type(model_admin).__name__} > {type(inline).__name__}")
        self.assertEqual(offenders, [])

    # --- Credit is set on save --------------------------------------------------------

    def test_a_new_row_and_its_inline_row_are_written_and_reviewed_by_the_operator(self) -> None:
        # The add page filled in from a saved row gives a whole valid form to post.
        url = f"{reverse(ADD)}?{COPY_OF_VAR}={self.theirs_pk}"
        data = page_post_data(self.client.get(url))
        data["label"] = "Scalded"
        data["_save"] = "Save"
        resp = self.client.post(url, data)
        self.assertEqual(resp.status_code, 302, resp.content[:400])

        new = Consequence.objects.get(label="Scalded")
        self.assertEqual(_credit(Consequence, new.pk), self.mine_today)
        effect = ConsequenceEffect.objects.get(consequence=new)
        self.assertEqual(_credit(ConsequenceEffect, effect.pk), self.mine_today)
        # The row it was filled in from keeps its own credit.
        self.assertEqual(_credit(Consequence, self.theirs_pk), self.theirs_long_ago)

    def test_the_first_change_to_an_uncredited_row_credits_it(self) -> None:
        self._change(self.plain_pk, label="Singed badly")

        self.assertEqual(_credit(Consequence, self.plain_pk), self.mine_today)
        # Its effect row was not changed, so it stays as it was.
        self.assertEqual(_credit(ConsequenceEffect, self.plain_effect_pk), self.nobody)

    def test_saving_an_uncredited_row_unchanged_credits_nothing(self) -> None:
        self._change(self.plain_pk)

        self.assertEqual(_credit(Consequence, self.plain_pk), self.nobody)
        self.assertEqual(_credit(ConsequenceEffect, self.plain_effect_pk), self.nobody)

    def test_a_change_to_a_row_with_a_writer_keeps_that_writer(self) -> None:
        self._change(self.theirs_pk, label="Drenched through", **{"effects-0-execution_order": 3})

        self.assertEqual(Consequence.objects.get(pk=self.theirs_pk).label, "Drenched through")
        self.assertEqual(_credit(Consequence, self.theirs_pk), self.theirs_long_ago)
        # The effect had a writer and no reviewer; a change adds neither.
        self.assertEqual(
            _credit(ConsequenceEffect, self.their_effect_pk),
            (self.outside_pk, LONG_AGO, None, None),
        )

    def test_changing_an_uncredited_inline_row_credits_that_row_alone(self) -> None:
        self._change(self.plain_pk, **{"effects-0-execution_order": 4})

        self.assertEqual(_credit(ConsequenceEffect, self.plain_effect_pk), self.mine_today)
        self.assertEqual(_credit(Consequence, self.plain_pk), self.nobody)

    def test_an_operator_with_no_contributor_gets_one_named_after_the_account(self) -> None:
        newcomer = AccountDB.objects.create_superuser("newcomer", "new@example.com", "pw-123456")
        self.client.force_login(newcomer)

        self._change(self.plain_pk, label="Singed badly")

        linked = current_contributor(AccountDB.objects.get(pk=newcomer.pk))
        self.assertIsNotNone(linked)
        self.assertEqual(linked.name, "newcomer")
        today = timezone.localdate()
        self.assertEqual(_credit(Consequence, self.plain_pk), (linked.pk, today, linked.pk, today))

    def test_a_taken_contributor_name_saves_the_row_with_no_credit_and_says_so(self) -> None:
        # "Outside Writer" is linked to another account, and this account has that name.
        other = AccountDB.objects.create_superuser("other", "other@example.com", "pw-123456")
        link_contributor(other, existing_pk=self.outside_pk)
        clash = AccountDB.objects.create_superuser(
            "Outside Writer", "clash@example.com", "pw-123456"
        )
        self.client.force_login(clash)

        url = reverse(CHANGE, args=[self.plain_pk])
        data = page_post_data(self.client.get(url))
        data["label"] = "Singed badly"
        data["_save"] = "Save"
        resp = self.client.post(url, data, follow=True)

        self.assertEqual(Consequence.objects.get(pk=self.plain_pk).label, "Singed badly")
        self.assertEqual(_credit(Consequence, self.plain_pk), self.nobody)
        self.assertContains(resp, "This row was saved with no credit")

    # --- The History page shows it and is where it is changed by hand ------------------

    def test_history_page_shows_the_row_s_credit_and_its_inline_rows_credit(self) -> None:
        resp = self.client.get(reverse(HISTORY, args=[self.theirs_pk]))

        self.assertEqual(resp.status_code, 200)
        credit = resp.context["credit"]
        self.assertEqual(credit["name"], "Drenched")
        self.assertEqual(
            (credit["written_by"].pk, credit["written_on"]), (self.outside_pk, LONG_AGO)
        )
        self.assertEqual(
            (credit["reviewed_by"].pk, credit["reviewed_on"]), (self.outside_pk, LONG_AGO)
        )
        self.assertContains(resp, "Outside Writer, 2026-01-05")
        (block,) = resp.context["inline_credit"]
        (row,) = block["rows"]
        self.assertEqual((row["written_by"].pk, row["reviewed_by"]), (self.outside_pk, None))
        self.assertContains(resp, "Not yet reviewed")
        self.assertContains(resp, reverse(CREDIT, args=[self.theirs_pk]))

    def test_history_page_of_an_uncredited_row_says_so(self) -> None:
        resp = self.client.get(reverse(HISTORY, args=[self.plain_pk]))

        self.assertContains(resp, "Not yet written")
        self.assertContains(resp, "Not yet reviewed")

    def test_history_lists_each_change_with_who_made_it(self) -> None:
        self._change(self.plain_pk, label="Singed badly")

        resp = self.client.get(reverse(HISTORY, args=[self.plain_pk]))
        (entry,) = resp.context["action_list"]
        self.assertEqual(entry.user, self.owner)
        self.assertIn("Label", entry.get_change_message())
        self.assertContains(resp, f"Owner, {timezone.localdate():%Y-%m-%d}")

    def test_the_credit_page_credits_another_writer_and_history_records_it(self) -> None:
        url = reverse(CREDIT, args=[self.plain_pk])
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(tuple(page.context["form"].fields), CREDIT_FIELD_NAMES)
        # The stylesheet that holds the form-row rules, which admin/base.html omits (#3667).
        self.assertContains(page, "admin/css/forms.css")

        resp = self.client.post(
            url,
            {
                "written_by": self.outside_pk,
                "written_on": "2026-02-03",
                "reviewed_by": "",
                "reviewed_on": "",
            },
        )

        self.assertRedirects(resp, reverse(HISTORY, args=[self.plain_pk]))
        self.assertEqual(
            _credit(Consequence, self.plain_pk),
            (self.outside_pk, datetime.date(2026, 2, 3), None, None),
        )
        entry = LogEntry.objects.get(object_id=str(self.plain_pk), user=self.owner)
        self.assertIn("Written by", entry.get_change_message())

    def test_a_refused_credit_form_leaves_the_row_as_stored(self) -> None:
        url = reverse(CREDIT, args=[self.plain_pk])
        resp = self.client.post(
            url,
            {
                "written_by": self.outside_pk,
                "written_on": "not a date",
                "reviewed_by": "",
                "reviewed_on": "",
            },
        )

        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["form"].errors)
        # The row every reader shares holds what the database holds, not the posted writer.
        self.assertIsNone(Consequence.objects.get(pk=self.plain_pk).written_by_id)

    def test_a_viewer_reads_the_credit_and_cannot_change_it(self) -> None:
        viewer = AccountDB.objects.create_user("viewer", "viewer@example.com", "pw-123456")
        viewer.is_staff = True
        viewer.save()
        viewer.user_permissions.add(Permission.objects.get(codename="view_consequence"))
        self.client.force_login(viewer)

        history = self.client.get(reverse(HISTORY, args=[self.theirs_pk]))
        self.assertContains(history, "Outside Writer, 2026-01-05")
        self.assertNotContains(history, "Change credit")
        credit_url = reverse(CREDIT, args=[self.theirs_pk])
        self.assertEqual(self.client.get(credit_url).status_code, 403)
        refused = self.client.post(credit_url, {"written_by": "", "written_on": ""})
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(_credit(Consequence, self.theirs_pk), self.theirs_long_ago)
