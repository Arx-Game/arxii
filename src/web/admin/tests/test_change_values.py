"""A row's History page lists what each stock admin save changed, before and after (#5599).

Through the admin's HTTP views on the Consequence page, which has a text, a choice of
another row, a tick box and rows under it (its effects), and on the Glimpse tag page for a
list of related rows.
"""

from datetime import UTC, datetime
import json
import string
from typing import Any

from django import forms
from django.contrib import admin
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.test.client import Client
from django.urls import reverse
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st

from web.admin import ArxAdminSite
from web.admin.authoring.contributors import link_contributor
from web.admin.change_values import (
    ChangeGroup,
    FieldChange,
    RecordsChangedValuesMixin,
    recorded_changes,
    with_values,
)
from web.admin.tests.page_data import page_post_data
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.models import Consequence
from world.classes.factories import PathFactory
from world.conditions.factories import ConditionTemplateFactory
from world.contributors.models import ContentContributor
from world.magic.factories import GlimpseTagFactory
from world.traits.factories import CheckOutcomeFactory

ADD = "admin:arxii_consequence_add"
CHANGE_PAGE = "admin:arxii_consequence_change"
HISTORY = "admin:arxii_consequence_history"
CREDIT = "admin:arxii_consequence_credit"


class ChangeValuesTests(TestCase):
    """One scenario: a consequence with one effect row, and a second outcome tier.

    The class holds primary keys only and every test starts with an empty identity map.
    """

    client: Client

    @classmethod
    def setUpTestData(cls) -> None:
        owner = AccountDB.objects.create_superuser("owner", "owner@example.com", "pw-123456")
        cls.owner_pk = owner.pk
        link_contributor(owner, name="Owner")
        cls.outside_pk = ContentContributor.objects.create(name="Outside Writer").pk
        failure = CheckOutcomeFactory(name="Grim Failure", success_level=-2)
        cls.success_pk = CheckOutcomeFactory(name="Bright Success", success_level=3).pk
        row = ConsequenceFactory(
            label="Singed", mechanical_description="Takes a light burn.", outcome_tier=failure
        )
        cls.row_pk = row.pk
        cls.row_content_type_pk = ContentType.objects.get_for_model(Consequence).pk
        ConsequenceEffectFactory(
            consequence=row, condition_template=ConditionTemplateFactory(name="Burning")
        )
        flush_cache()

    def setUp(self) -> None:
        flush_cache()
        self.client.force_login(AccountDB.objects.get(pk=self.owner_pk))

    def _save(self, url: str, **changes: Any) -> None:
        """Open the page at ``url``, apply ``changes`` to what it would post, and save."""
        data = page_post_data(self.client.get(url))
        data.update(changes)
        data["_save"] = "Save"
        resp = self.client.post(url, data)
        self.assertEqual(resp.status_code, 302, resp.content[:400])

    def _history(self, history: str = HISTORY, pk: int | None = None) -> Any:
        return self.client.get(reverse(history, args=[pk or self.row_pk]))

    def _groups(self, resp: Any) -> list[list[ChangeGroup]]:
        """What each History entry on the page lists, oldest entry first."""
        return [recorded_changes(entry.change_message) for entry in resp.context["action_list"]]

    def test_a_changed_text_choice_and_tick_box_are_listed_before_and_after(self) -> None:
        self._save(
            reverse(CHANGE_PAGE, args=[self.row_pk]),
            label="Singed badly",
            outcome_tier=self.success_pk,
            character_loss="on",
        )

        resp = self._history()
        ((group,),) = self._groups(resp)
        self.assertEqual(group.heading, "")
        self.assertEqual(
            group.changes,
            [
                FieldChange("Outcome tier", "Grim Failure (level -2)", "Bright Success (level 3)"),
                FieldChange("Label", "Singed", "Singed badly"),
                FieldChange("Can kill", "No", "Yes"),
            ],
        )
        # Django's own sentence is as it was, and the values are drawn under it.
        self.assertContains(resp, "Changed Outcome tier, Label and Can kill.")
        self.assertContains(resp, '<div class="change-value change-before">Singed</div>')
        self.assertContains(resp, '<div class="change-value change-after">Singed badly</div>')
        self.assertContains(resp, "Bright Success (level 3)")

    def test_a_changed_row_under_the_parent_is_listed_under_its_own_name(self) -> None:
        self._save(reverse(CHANGE_PAGE, args=[self.row_pk]), **{"effects-0-execution_order": "4"})

        resp = self._history()
        ((group,),) = self._groups(resp)
        self.assertEqual(group.heading, "consequence effect “Singed: Apply Condition”")
        self.assertEqual(group.changes, [FieldChange("Execution order", "0", "4")])
        self.assertContains(resp, "Consequence effect “Singed: Apply Condition”")

    def test_a_text_cleared_reads_empty(self) -> None:
        self._save(reverse(CHANGE_PAGE, args=[self.row_pk]), mechanical_description="")

        resp = self._history()
        ((group,),) = self._groups(resp)
        self.assertEqual(
            group.changes, [FieldChange("Mechanical description", "Takes a light burn.", "")]
        )
        self.assertContains(resp, '<span class="change-empty">empty</span>')

    def test_a_new_row_and_an_unchanged_save_list_no_values(self) -> None:
        url = f"{reverse(ADD)}?_copy_of={self.row_pk}"
        self._save(url, label="Scalded")
        new_pk = Consequence.objects.get(label="Scalded").pk
        self._save(reverse(CHANGE_PAGE, args=[new_pk]))

        resp = self._history(pk=new_pk)
        self.assertEqual(self._groups(resp), [[], []])
        self.assertContains(resp, "Added.")
        self.assertContains(resp, "No fields changed.")
        self.assertNotContains(resp, '<table class="change-values">')

    def test_an_entry_saved_before_this_change_shows_its_sentence_alone(self) -> None:
        for message in ('[{"changed": {"fields": ["Label"]}}]', "Tidied by hand."):
            LogEntry.objects.create(
                user_id=self.owner_pk,
                content_type_id=self.row_content_type_pk,
                object_id=str(self.row_pk),
                object_repr="Singed",
                action_flag=CHANGE,
                change_message=message,
            )

        resp = self._history()
        self.assertEqual(self._groups(resp), [[], []])
        self.assertContains(resp, "Changed Label.")
        self.assertContains(resp, "Tidied by hand.")
        self.assertNotContains(resp, '<table class="change-values">')

    def test_a_credit_change_lists_the_old_and_new_writer(self) -> None:
        resp = self.client.post(
            reverse(CREDIT, args=[self.row_pk]),
            {
                "written_by": self.outside_pk,
                "written_on": "2026-02-03",
                "reviewed_by": "",
                "reviewed_on": "",
            },
        )
        self.assertEqual(resp.status_code, 302)

        ((group,),) = self._groups(self._history())
        self.assertEqual(
            group.changes,
            [
                FieldChange("Written by", "", "Outside Writer"),
                FieldChange("Written on", "", "2026-02-03"),
            ],
        )

    def test_a_changed_list_of_related_rows_reads_as_their_names(self) -> None:
        tag = GlimpseTagFactory(name="Mark")
        first = PathFactory(name="Path of Ash")
        second = PathFactory(name="Path of Brine")
        url = reverse("admin:arxii_glimpsetag_change", args=[tag.pk])
        self._save(url, paths=[first.pk, second.pk])
        self._save(url, paths=[second.pk])

        resp = self._history("admin:arxii_glimpsetag_history", tag.pk)
        (added,), (removed,) = self._groups(resp)
        both = f"{first}, {second}"
        self.assertEqual(both, "Path of Ash (Prospect), Path of Brine (Prospect)")
        (change,) = added.changes
        self.assertEqual((change.before, change.after), ("", both))
        (change,) = removed.changes
        self.assertEqual((change.before, change.after), (both, str(second)))

    def test_every_first_party_admin_records_changed_values(self) -> None:
        without = [
            type(model_admin).__name__
            for model, model_admin in admin.site._registry.items()
            if model._meta.app_label == "arxii"
            and not isinstance(model_admin, RecordsChangedValuesMixin)
        ]
        self.assertEqual(without, [])


#: What a keyboard types, quotes and backslashes included. A fixed alphabet also keeps
#: Hypothesis from loading its Unicode tables, which trips its slow-input check here.
_TYPED = string.ascii_letters + string.digits + string.punctuation + " "


class _SecretForm(forms.Form):
    name = forms.CharField()
    secret = forms.CharField(widget=forms.PasswordInput)


class _StartingValueForm(forms.Form):
    """A field whose starting value is its own, not the form's."""

    state = forms.ChoiceField(choices=[("draft", "Draft"), ("live", "Live")], initial="draft")
    opened = forms.DateTimeField()


class StartingValueTests(SimpleTestCase):
    """What a field held before is what Django compared the posted value with."""

    def test_a_field_with_its_own_starting_value_reads_it_as_before(self) -> None:
        form = _StartingValueForm({"state": "live", "opened": "2026-03-01 12:00:00"})
        self.assertTrue(form.is_valid())

        message = with_values([{"changed": {"fields": ["State"]}}], form, None)

        self.assertIn(
            {"field": "state", "before": "Draft", "after": "Live"},
            message[0]["changed"]["values"],
        )

    def test_a_stored_and_a_posted_time_read_in_one_form(self) -> None:
        stored = datetime(2026, 3, 1, 11, 0, 0, tzinfo=UTC)
        form = _StartingValueForm(
            {"state": "draft", "opened": "2026-03-01 12:00:00"}, initial={"opened": stored}
        )
        self.assertTrue(form.is_valid())

        message = with_values([{"changed": {"fields": ["Opened"]}}], form, None)

        self.assertEqual(
            message[0]["changed"]["values"],
            [{"field": "opened", "before": "2026-03-01 11:00:00", "after": "2026-03-01 12:00:00"}],
        )


class _SecretNotesForm(forms.ModelForm):
    """The contributor form with its notes typed into a password box."""

    class Meta:
        model = ContentContributor
        fields = ["name", "notes"]
        widgets = {"notes": forms.PasswordInput(render_value=True)}


class _SecretNotesAdmin(admin.ModelAdmin):
    form = _SecretNotesForm


class PasswordBoxOnAnAdminPageTests(TestCase):
    """A password box changed on an admin page is named in History and never stored.

    No first-party admin page has a password box, so this registers the contributor page
    again on a site of its own, through the same ``register`` every page goes through,
    and saves through that page's change view.
    """

    def test_the_change_view_stores_no_value_of_a_password_box(self) -> None:
        owner = AccountDB.objects.create_superuser("owner", "owner@example.com", "pw-123456")
        row = ContentContributor.objects.create(name="Quill", notes="first-secret-text")
        site = ArxAdminSite(name="admin")
        site.register(ContentContributor, _SecretNotesAdmin)
        page = site._registry[ContentContributor]
        self.assertIsInstance(page, RecordsChangedValuesMixin)
        request = RequestFactory().post(
            f"/admin/arxii/contentcontributor/{row.pk}/change/",
            {"name": "Quill the Elder", "notes": "second-secret-text", "_save": "Save"},
        )
        request.user = owner
        request.session = SessionStore()
        request._messages = FallbackStorage(request)
        request._dont_enforce_csrf_checks = True

        response = page.change_view(request, str(row.pk))

        self.assertEqual(response.status_code, 302)
        row.refresh_from_db()
        self.assertEqual((row.name, row.notes), ("Quill the Elder", "second-secret-text"))
        entry = LogEntry.objects.get(object_id=str(row.pk))
        self.assertEqual(entry.get_change_message(), "Changed Name and Notes.")
        self.assertNotIn("secret-text", entry.change_message)
        (group,) = recorded_changes(entry.change_message)
        self.assertEqual(group.changes, [FieldChange("Name", "Quill", "Quill the Elder")])
        # The History page, drawn from that entry, shows neither value.
        self.client.force_login(owner)
        history = self.client.get(reverse("admin:arxii_contentcontributor_history", args=[row.pk]))
        self.assertContains(history, "Changed Name and Notes.")
        self.assertContains(history, "Quill the Elder")
        self.assertNotContains(history, "secret-text")


class PasswordBoxTests(SimpleTestCase):
    """A password box is never recorded (#5599, call 6)."""

    @settings(max_examples=50, deadline=None)
    @given(
        before=st.text(alphabet=_TYPED, min_size=8),
        after=st.text(alphabet=_TYPED, min_size=8),
        name=st.text(alphabet=_TYPED, max_size=5),
    )
    def test_no_record_holds_what_a_password_box_held(
        self, before: str, after: str, name: str
    ) -> None:
        form = _SecretForm(
            {"name": name, "secret": after}, initial={"name": "old", "secret": before}
        )
        form.is_valid()
        message = [{"changed": {"fields": ["Name", "Secret"]}}]

        stored = json.dumps(with_values(message, form, None))

        # Compared as JSON text, the form the record is stored in.
        self.assertNotIn(json.dumps(before)[1:-1], stored)
        self.assertNotIn(json.dumps(after)[1:-1], stored)
