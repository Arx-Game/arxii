"""Tests for the Authoring Workbench row editor fragments (#3019 Task 5)."""

import html
import re
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from evennia.accounts.models import AccountDB

from evennia_extensions.models import PlayerData
from world.buildings.factories import BuildingKindFactory
from world.codex.factories import CodexEntryFactory
from world.codex.models import CodexEntry
from world.contributors.factories import ContentContributorFactory
from world.items.factories import ItemTemplateFactory
from world.magic.factories import TraditionFactory
from world.missions.factories import MissionNodeFactory
from world.skills.factories import SkillFactory
from world.traits.models import Trait, TraitCategory, TraitType

EN_DASH = "\u2013"
EM_DASH = "\u2014"


def _make_account(username: str, *, superuser: bool = True) -> AccountDB:
    if superuser:
        return AccountDB.objects.create_superuser(username, f"{username}@example.com", "pw-123456")
    account = AccountDB.objects.create_user(username, f"{username}@example.com", "pw-123456")
    account.is_staff = True
    account.save()
    return account


def _db_values(pk: int, *fields: str) -> tuple:
    """Read columns straight off the DB row, bypassing idmapper's identity cache.

    `CodexEntry.objects.get(...)`/`.refresh_from_db()` return the SAME cached
    `SharedMemoryModel` instance the view under test already mutated in
    memory (see the `sharedmemory-model` skill) - after a full_clean()
    failure that instance still carries the rejected in-memory value, so
    re-fetching it that way would make a "this was NOT saved" assertion pass
    even if the row genuinely had been overwritten. `.values_list()` never
    instantiates a model at all, so it always reads what the database
    actually holds.
    """
    return CodexEntry.objects.filter(pk=pk).values_list(*fields).first()


class AuthoringEditorTestCase(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.super = _make_account("editorsuper")
        cls.staff = _make_account("editorstaff", superuser=False)
        cls.writer = ContentContributorFactory(name="Editor Writer")
        PlayerData.objects.create(account=cls.super, contributor=cls.writer)

    def _entry(self, **kwargs) -> CodexEntry:
        return CodexEntryFactory(**kwargs)


class TestAuthoringEditorGet(AuthoringEditorTestCase):
    def test_staff_non_superuser_forbidden(self) -> None:
        self.client.force_login(self.staff)
        resp = self.client.get(reverse("admin_authoring_editor"))
        self.assertEqual(resp.status_code, 403)

    def test_renders_one_textarea_per_prose_field_with_value_round_trip(self) -> None:
        entry = self._entry(lore_content="The old lore text.")
        self.client.force_login(self.super)

        resp = self.client.get(
            reverse("admin_authoring_editor"),
            {"model": "codex.CodexEntry", "pk": entry.pk},
        )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertRegex(body, r'<textarea name="summary" id="id_summary"[^>]* autofocus>')
        self.assertIn('<textarea name="lore_content" id="id_lore_content"', body)
        self.assertIn('<textarea name="mechanics_content" id="id_mechanics_content"', body)
        self.assertIn("The old lore text.", body)

    def test_a_proxy_label_opens_its_concrete_row(self) -> None:
        # The related-entries pane labels a skill neighbor "skills.Skill" (every FK to a
        # skill loads the Skill proxy); proxies are not in credited_content_models()
        # (#5041), so the editor resolves the label to the concrete model first.
        skill = SkillFactory(name="Proxy Label Skill")
        dagger = ItemTemplateFactory(name="Proxy Label Dagger", gear_archetype="melee_one_hand")
        self.client.force_login(self.super)

        for label, pk, name in (
            ("skills.Skill", skill.pk, "Proxy Label Skill"),
            ("items.WeaponTemplate", dagger.pk, "Proxy Label Dagger"),
        ):
            with self.subTest(label=label):
                resp = self.client.get(
                    reverse("admin_authoring_editor"), {"model": label, "pk": pk}
                )
                self.assertEqual(resp.status_code, 200)
                self.assertContains(resp, name)
                self.assertNotContains(resp, "is not a credited content model")

    def test_textareas_render_in_declaration_order(self) -> None:
        entry = self._entry()
        self.client.force_login(self.super)

        resp = self.client.get(
            reverse("admin_authoring_editor"),
            {"model": "codex.CodexEntry", "pk": entry.pk},
        )
        body = resp.content.decode()

        self.assertLess(body.index('id="id_summary"'), body.index('id="id_lore_content"'))
        self.assertLess(body.index('id="id_lore_content"'), body.index('id="id_mechanics_content"'))

    def test_mechanical_summary_shows_field_and_fk_by_str(self) -> None:
        entry = self._entry()
        self.client.force_login(self.super)

        resp = self.client.get(
            reverse("admin_authoring_editor"),
            {"model": "codex.CodexEntry", "pk": entry.pk},
        )
        body = resp.content.decode()

        self.assertIn("share_cost", body)
        self.assertIn(">5<", body)
        self.assertIn(str(entry.subject), body)

    def test_no_textarea_for_mechanical_fields(self) -> None:
        entry = self._entry()
        self.client.force_login(self.super)

        resp = self.client.get(
            reverse("admin_authoring_editor"),
            {"model": "codex.CodexEntry", "pk": entry.pk},
        )
        body = resp.content.decode()

        self.assertNotIn('<textarea name="subject"', body)
        self.assertNotIn('<textarea name="share_cost"', body)
        self.assertNotIn('<textarea name="name"', body)

    def test_refuses_non_credited_model(self) -> None:
        self.client.force_login(self.super)

        resp = self.client.get(
            reverse("admin_authoring_editor"),
            {"model": "contributors.ContentContributor", "pk": self.writer.pk},
        )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn("is not a credited content model", body)
        self.assertNotIn("<textarea", body)

    def test_unknown_model_flashes_in_fragment(self) -> None:
        self.client.force_login(self.super)

        resp = self.client.get(
            reverse("admin_authoring_editor"),
            {"model": "bogus.NoSuchModel", "pk": "1"},
        )

        self.assertEqual(resp.status_code, 200)
        self.assertIn("Unknown model.", resp.content.decode())

    def test_missing_row_flashes_in_fragment(self) -> None:
        self.client.force_login(self.super)

        resp = self.client.get(
            reverse("admin_authoring_editor"),
            {"model": "codex.CodexEntry", "pk": "999999"},
        )

        self.assertEqual(resp.status_code, 200)
        self.assertIn("does not exist", resp.content.decode())

    def test_a_document_navigation_to_the_fragment_lands_on_the_workbench_page(self) -> None:
        """The editor is a fragment the dashboard swaps in; opened as a page it has no
        htmx, and every action button silently drops the edit (#4155). A browser
        navigation (``Sec-Fetch-Dest: document``) is sent to the page with the row
        open instead; an htmx load, and the test client, still get the fragment."""
        entry = self._entry(lore_content="Navigation check.")
        self.client.force_login(self.super)

        resp = self.client.get(
            reverse("admin_authoring_editor"),
            {"model": "codex.CodexEntry", "pk": entry.pk},
            HTTP_SEC_FETCH_DEST="document",
        )

        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            resp["Location"], f"{reverse('admin_authoring')}?model=codex.CodexEntry&pk={entry.pk}"
        )

    def test_the_dashboard_opens_the_row_the_querystring_names(self) -> None:
        """`?model=&pk=` on the workbench page loads that row's editor on load (#4155),
        with the same model doubling as the queue filter beside it."""
        entry = self._entry(lore_content="Open on load.")
        self.client.force_login(self.super)

        resp = self.client.get(
            reverse("admin_authoring"), {"model": "codex.CodexEntry", "pk": entry.pk}
        )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn(
            f'hx-get="{reverse("admin_authoring_editor")}?model=codex.CodexEntry&amp;pk={entry.pk}',
            body,
        )
        self.assertIn('hx-trigger="load"', body)

    def test_each_action_button_is_an_hx_post_targeting_the_editor_panel(self) -> None:
        """Each Save/Save-and-credit/Mark-reviewed button posts via htmx (#3019 review).

        A plain form POST inside this htmx fragment used to navigate the
        whole browser to a chrome-less bare fragment on the first click - no
        admin CSS, no htmx loaded, the related panel stuck on "Loading...".
        Each button now carries its own ``hx-post`` to its own view, all
        sharing ``hx-target="#authoring-editor"`` so the response re-swaps
        back into the same panel instead of navigating away.
        """
        entry = self._entry(lore_content="Button wiring check.")
        self.client.force_login(self.super)

        resp = self.client.get(
            reverse("admin_authoring_editor"),
            {"model": "codex.CodexEntry", "pk": entry.pk},
        )
        body = resp.content.decode()

        self.assertIn(f'hx-post="{reverse("admin_authoring_editor_save")}"', body)
        self.assertIn(f'hx-post="{reverse("admin_authoring_editor_credit")}"', body)
        self.assertIn(f'hx-post="{reverse("admin_authoring_editor_review")}"', body)
        buttons = re.findall(r"<button[^>]*hx-post=[^>]*>", body, re.DOTALL)
        self.assertEqual(len(buttons), 3)
        for button in buttons:
            self.assertIn('hx-target="#authoring-editor"', button)

    def test_prose_form_comes_before_the_mechanical_fields(self) -> None:
        """The textarea is the first thing under the heading; no scroll past a table (#3828)."""
        entry = self._entry()
        self.client.force_login(self.super)

        body = self.client.get(
            reverse("admin_authoring_editor"), {"model": "codex.CodexEntry", "pk": entry.pk}
        ).content.decode()

        self.assertLess(body.index("<textarea"), body.index("Mechanical fields"))
        self.assertLess(body.index("<textarea"), body.index("Written by"))

    def test_first_textarea_is_autofocused_and_the_rest_are_not(self) -> None:
        entry = self._entry()
        self.client.force_login(self.super)

        body = self.client.get(
            reverse("admin_authoring_editor"), {"model": "codex.CodexEntry", "pk": entry.pk}
        ).content.decode()

        self.assertRegex(body, r'<textarea name="summary" id="id_summary"[^>]* autofocus>')
        self.assertEqual(body.count("autofocus"), 1)

    def test_mechanical_fields_collapse_in_a_details_block(self) -> None:
        entry = self._entry()
        self.client.force_login(self.super)

        body = self.client.get(
            reverse("admin_authoring_editor"), {"model": "codex.CodexEntry", "pk": entry.pk}
        ).content.decode()

        details = re.search(r'<details class="editor-details">(.*?)</details>', body, re.DOTALL)
        self.assertIsNotNone(details, "mechanical fields are not inside a details block")
        self.assertIn("share_cost", details.group(1))
        self.assertIn("Written by", details.group(1))
        self.assertNotIn(" open", details.group(0)[:40])

    def test_editor_root_names_the_current_row_for_the_queue_to_shade(self) -> None:
        entry = self._entry()
        self.client.force_login(self.super)

        body = self.client.get(
            reverse("admin_authoring_editor"), {"model": "codex.CodexEntry", "pk": entry.pk}
        ).content.decode()

        self.assertIn(f'data-current="codex.CodexEntry:{entry.pk}"', body)

    def test_heading_is_an_editable_name_input_for_a_model_with_a_name_column(self) -> None:
        """#3890: the row's own name, editable, leads the editor for a credited model with one."""
        entry = self._entry(name="Old Windmill District")
        self.client.force_login(self.super)

        body = self.client.get(
            reverse("admin_authoring_editor"), {"model": "codex.CodexEntry", "pk": entry.pk}
        ).content.decode()

        self.assertIn(
            '<input type="text" class="editor-name" name="name" id="id_name"',
            body,
        )
        self.assertIn('value="Old Windmill District"', body)
        self.assertIn(f"Editing codex.CodexEntry #{entry.pk}", body)
        self.assertNotIn("<h2>", body)

    def test_model_with_no_name_column_keeps_the_plain_heading(self) -> None:
        """#3890: `MissionNode` has no `name` column (its identity is its `key`)."""
        node = MissionNodeFactory()
        self.client.force_login(self.super)

        body = self.client.get(
            reverse("admin_authoring_editor"), {"model": "missions.MissionNode", "pk": node.pk}
        ).content.decode()

        self.assertIn(f"<h2>Editing missions.MissionNode #{node.pk}</h2>", body)
        self.assertNotIn('class="editor-name"', body)


class TestAuthoringEditorNext(AuthoringEditorTestCase):
    """The Next control: the row after this one in the list the writer is looking at (#3828).

    Every case here would fail if the editor went back to knowing only
    `model`/`pk`: it could neither name a successor nor keep naming the same
    one after the current row has been credited out of the list.
    """

    #: Each `CodexEntryFactory` row drags a `CodexSubject` and `CodexCategory` in
    #: with it, and both are credited models in the same domain that sort ahead
    #: of entries - so these tests narrow the queue to the entry model, exactly
    #: as a writer picking "CodexEntry" in the model dropdown would.
    ENTRIES = "model=codex.CodexEntry"

    def _next_link(self, body: str) -> str | None:
        match = re.search(r'class="editor-next"[^>]*hx-get="([^"]*)"', body)
        return match.group(1) if match else None

    def _open(self, entry: CodexEntry, **params: object):
        self.client.force_login(self.super)
        return self.client.get(
            reverse("admin_authoring_editor"),
            {"model": "codex.CodexEntry", "pk": entry.pk, **params},
        )

    def test_next_points_at_the_row_after_this_one_in_the_queue(self) -> None:
        first = self._entry(name="First")
        second = self._entry(name="Second")
        self._entry(name="Third")

        body = self._open(first, queue=self.ENTRIES, pos=0).content.decode()

        link = self._next_link(body)
        self.assertIsNotNone(link, "no Next link rendered")
        self.assertIn(f"pk={second.pk}", link)
        self.assertIn("pos=1", link)
        # The identity string is the row's natural key ("<subject>, Second"), so
        # match the name inside it rather than the whole key.
        self.assertRegex(body, r"Next: [^<]*Second")
        self.assertIn("Row 1 of 3 to write", body)

    def test_next_is_by_position_so_a_skipped_row_stays_behind(self) -> None:
        self._entry(name="First")
        second = self._entry(name="Second")
        third = self._entry(name="Third")

        body = self._open(second, queue=self.ENTRIES, pos=1).content.decode()

        link = self._next_link(body)
        self.assertIn(f"pk={third.pk}", link)
        self.assertIn("pos=2", link)

    def test_next_after_credit_points_at_the_row_that_took_its_place(self) -> None:
        first = self._entry(name="First")
        second = self._entry(name="Second")
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_credit"),
            {"model": "codex.CodexEntry", "pk": first.pk, "queue": self.ENTRIES, "pos": 0},
        )
        body = resp.content.decode()

        link = self._next_link(body)
        self.assertIsNotNone(link, "Next vanished once the row left the To write list")
        self.assertIn(f"pk={second.pk}", link)
        self.assertIn("pos=0", link)
        self.assertNotIn("Row 1 of", body)
        self.assertRegex(body, r"Credited\s*&middot;\s*next is row 1 of 1 to write in all domains")

    def test_next_from_a_deep_link_uses_the_head_of_the_default_queue(self) -> None:
        """A change-form link carries no queue context: Next still points somewhere useful."""
        written = self._entry(name="Written", written_by=self.writer)

        body = self._open(written).content.decode()

        link = self._next_link(body)
        self.assertIsNotNone(link)
        self.assertIn("pos=0", link)
        self.assertIn("queue=&", link)
        self.assertNotIn("Row ", body)

    def test_exhausted_filter_says_so_and_offers_to_widen(self) -> None:
        only = self._entry(name="Only")

        body = self._open(only, queue=f"domain=codex&{self.ENTRIES}", pos=0).content.decode()

        self.assertIsNone(self._next_link(body))
        self.assertIn("Nothing left to write in codex.", body)
        self.assertIn(f'href="{reverse("admin_authoring")}"', body)

    def test_exhausted_with_no_domain_has_nothing_to_widen(self) -> None:
        only = self._entry(name="Only")

        body = self._open(only, queue=self.ENTRIES, pos=0).content.decode()

        self.assertIn("Nothing left to write.", body)
        self.assertNotIn("Widen", body)

    def test_post_forms_carry_queue_and_pos_so_a_save_keeps_next(self) -> None:
        first = self._entry(name="First")
        second = self._entry(name="Second")

        body = self._open(first, queue=self.ENTRIES, pos=0).content.decode()
        self.assertIn(f'<input type="hidden" name="queue" value="{self.ENTRIES}">', body)
        self.assertIn('<input type="hidden" name="pos" value="0">', body)

        resp = self.client.post(
            reverse("admin_authoring_editor_save"),
            {
                "model": "codex.CodexEntry",
                "pk": first.pk,
                "queue": self.ENTRIES,
                "pos": 0,
                "lore_content": "Saved prose.",
            },
        )
        link = self._next_link(resp.content.decode())
        self.assertIsNotNone(link, "Next vanished after a plain Save")
        self.assertIn(f"pk={second.pk}", link)
        self.assertIn("queue=model%3Dcodex.CodexEntry", link)


class TestAuthoringEditorSave(AuthoringEditorTestCase):
    def test_staff_non_superuser_forbidden(self) -> None:
        self.client.force_login(self.staff)
        resp = self.client.post(reverse("admin_authoring_editor_save"))
        self.assertEqual(resp.status_code, 403)

    def test_updates_prose_only_mechanical_field_immune_even_if_smuggled(self) -> None:
        """`name` is deliberately NOT covered here (#3890 made it a legitimate rename input);
        `share_cost` still has no display slot at all and stays immune to a smuggled POST key.
        """
        entry = self._entry(lore_content="Original lore.")
        original_share_cost = entry.share_cost
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_save"),
            {
                "model": "codex.CodexEntry",
                "pk": str(entry.pk),
                "summary": "A fresh summary.",
                "lore_content": "Rewritten lore.",
                "share_cost": "999",
            },
        )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn("Saved.", body)

        summary, lore_content, share_cost = _db_values(
            entry.pk, "summary", "lore_content", "share_cost"
        )
        self.assertEqual(summary, "A fresh summary.")
        self.assertEqual(lore_content, "Rewritten lore.")
        self.assertEqual(share_cost, original_share_cost)

    def test_validation_error_re_renders_with_error_and_does_not_save(self) -> None:
        entry = self._entry(lore_content="Kept lore.")
        overlong_summary = "x" * 301
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_save"),
            {
                "model": "codex.CodexEntry",
                "pk": str(entry.pk),
                "summary": overlong_summary,
                "lore_content": "Kept lore.",
            },
        )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertNotIn("Saved.", body)
        self.assertIn(overlong_summary, body)

        (summary,) = _db_values(entry.pk, "summary")
        self.assertEqual(summary, "")

    def test_mechanical_field_validation_error_shows_banner_and_does_not_save(self) -> None:
        """`share_cost` has no display slot of its own, so its error lands in the general banner.

        (`name` is excluded here since #3890 - it now has its own slot; see
        `test_name_validation_error_shows_next_to_the_name_input_not_the_banner` below.)
        """
        entry = self._entry(lore_content="Untouched lore.")
        self.client.force_login(self.super)

        with patch.object(
            CodexEntry, "full_clean", side_effect=ValidationError({"share_cost": ["boom"]})
        ):
            resp = self.client.post(
                reverse("admin_authoring_editor_save"),
                {
                    "model": "codex.CodexEntry",
                    "pk": str(entry.pk),
                    "lore_content": "Attempted new lore.",
                },
            )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn("This row cannot be saved:", body)
        self.assertIn("boom", body)
        self.assertNotIn("Saved.", body)

        (lore_content,) = _db_values(entry.pk, "lore_content")
        self.assertEqual(lore_content, "Untouched lore.")

    def test_name_validation_error_shows_next_to_the_name_input_not_the_banner(self) -> None:
        """#3890: a `full_clean()` failure keyed "name" has its own slot now - the identity
        input's own errornote - so it is excluded from the general "cannot be saved" banner
        the same way a prose field's own error already is.
        """
        entry = self._entry(lore_content="Untouched lore.")
        self.client.force_login(self.super)

        with patch.object(
            CodexEntry, "full_clean", side_effect=ValidationError({"name": ["boom"]})
        ):
            resp = self.client.post(
                reverse("admin_authoring_editor_save"),
                {
                    "model": "codex.CodexEntry",
                    "pk": str(entry.pk),
                    "lore_content": "Attempted new lore.",
                },
            )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertNotIn("This row cannot be saved:", body)
        self.assertIn("boom", body)
        self.assertNotIn("Saved.", body)

    def test_rename_saves_the_new_name_and_fires_the_backlog_changed_trigger(self) -> None:
        entry = self._entry(name="Old Entry Name")
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_save"),
            {"model": "codex.CodexEntry", "pk": str(entry.pk), "name": "New Entry Name"},
        )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn("Saved.", body)
        self.assertIn('value="New Entry Name"', body)
        self.assertEqual(resp["HX-Trigger"], "authoring-backlog-changed")

        (name,) = _db_values(entry.pk, "name")
        self.assertEqual(name, "New Entry Name")

    def test_unchanged_name_on_save_fires_no_backlog_changed_trigger(self) -> None:
        entry = self._entry(name="Same Name")
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_save"),
            {"model": "codex.CodexEntry", "pk": str(entry.pk), "name": "Same Name"},
        )

        self.assertEqual(resp.status_code, 200)
        self.assertIn("Saved.", resp.content.decode())
        self.assertNotIn("HX-Trigger", resp)

    def test_dashed_name_is_refused_and_stores_nothing(self) -> None:
        entry = self._entry(name="Original Name")
        self.client.force_login(self.super)

        for dash in ("\u2013", "\u2014"):
            with self.subTest(dash=dash):
                resp = self.client.post(
                    reverse("admin_authoring_editor_save"),
                    {
                        "model": "codex.CodexEntry",
                        "pk": str(entry.pk),
                        "name": f"New{dash}Name",
                    },
                )

                self.assertEqual(resp.status_code, 200)
                body = resp.content.decode()
                self.assertNotIn("Saved.", body)
                self.assertIn("A name cannot contain an em or en dash; use a hyphen.", body)
                self.assertNotIn("HX-Trigger", resp)

                (name,) = _db_values(entry.pk, "name")
                self.assertEqual(name, "Original Name")

    def test_blank_name_returns_a_full_clean_error_and_stores_nothing(self) -> None:
        entry = self._entry(name="Keep Me")
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_save"),
            {"model": "codex.CodexEntry", "pk": str(entry.pk), "name": ""},
        )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertNotIn("Saved.", body)
        self.assertIn("This field cannot be blank.", body)

        (name,) = _db_values(entry.pk, "name")
        self.assertEqual(name, "Keep Me")

    def test_duplicate_name_returns_the_uniqueness_error_in_place(self) -> None:
        """A duplicate name is a real edit attempt, not a hard dash-guard refusal - it reaches
        `full_clean()` and fails there, the same as a blank name does (Trait.name is unique).
        """
        Trait.objects.create(
            name="Existing Trait", trait_type=TraitType.SKILL, category=TraitCategory.GENERAL
        )
        renamed = Trait.objects.create(
            name="Renamed Trait", trait_type=TraitType.SKILL, category=TraitCategory.GENERAL
        )
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_save"),
            {"model": "traits.Trait", "pk": str(renamed.pk), "name": "Existing Trait"},
        )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertNotIn("Saved.", body)
        self.assertIn("already exists", body)

        name = Trait.objects.filter(pk=renamed.pk).values_list("name", flat=True).first()
        self.assertEqual(name, "Renamed Trait")


class TestAuthoringEditorCredit(AuthoringEditorTestCase):
    def test_staff_non_superuser_forbidden(self) -> None:
        self.client.force_login(self.staff)
        resp = self.client.post(reverse("admin_authoring_editor_credit"))
        self.assertEqual(resp.status_code, 403)

    def test_stamps_written_by_and_written_on_and_offers_export_handoff(self) -> None:
        entry = self._entry(lore_content="Lore before credit.")
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_credit"),
            {
                "model": "codex.CodexEntry",
                "pk": str(entry.pk),
                "lore_content": "Lore before credit.",
            },
        )

        self.assertEqual(resp.status_code, 200)
        written_by_id, written_on = _db_values(entry.pk, "written_by_id", "written_on")
        self.assertEqual(written_by_id, self.writer.pk)
        self.assertEqual(written_on, timezone.now().date())

        body = resp.content.decode()
        # Split into two sentences (#3019 review, Item 3): the freeze clause
        # always renders after a credit stamp; the export clause only
        # alongside a real exportable handoff form, never contradicting a
        # non-exportable model's "stays in the database only" message.
        self.assertIn(
            "This row is now credited: content loads will not overwrite it until the "
            "corpus catches up.",
            body,
        )
        self.assertIn("Export it to the content repo to close the loop.", body)
        self.assertIn(f'action="{reverse("admin_content_export_row")}"', body)
        self.assertIn('name="model" value="codex.codexentry"', body)
        self.assertIn(f'name="pk" value="{entry.pk}"', body)

    def test_credit_success_sets_hx_trigger_backlog_changed_header(self) -> None:
        """A successful credit stamp fires the stats/queue panels' refresh event.

        `dashboard.html`'s stats and queue sections listen for
        `authoring-backlog-changed from:body` so a stamp updates their
        counts without a full page reload (#3019 review, Minor 5).
        """
        entry = self._entry(lore_content="Trigger header lore.")
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_credit"),
            {
                "model": "codex.CodexEntry",
                "pk": str(entry.pk),
                "lore_content": "Trigger header lore.",
            },
        )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["HX-Trigger"], "authoring-backlog-changed")

    def test_credit_validation_failure_omits_hx_trigger_header(self) -> None:
        """A re-render with nothing stamped must not fire the refresh event."""
        entry = self._entry(lore_content="Kept lore.")
        overlong_summary = "x" * 301
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_credit"),
            {
                "model": "codex.CodexEntry",
                "pk": str(entry.pk),
                "summary": overlong_summary,
                "lore_content": "Kept lore.",
            },
        )

        self.assertEqual(resp.status_code, 200)
        self.assertIn(overlong_summary, resp.content.decode())
        self.assertNotIn("HX-Trigger", resp)

    def test_saves_posted_prose_before_stamping(self) -> None:
        entry = self._entry(lore_content="Old lore.")
        self.client.force_login(self.super)

        self.client.post(
            reverse("admin_authoring_editor_credit"),
            {
                "model": "codex.CodexEntry",
                "pk": str(entry.pk),
                "lore_content": "New credited lore.",
            },
        )

        lore_content, written_by_id = _db_values(entry.pk, "lore_content", "written_by_id")
        self.assertEqual(lore_content, "New credited lore.")
        self.assertIsNotNone(written_by_id)

    def test_credit_applies_posted_name_and_prose_together_before_stamping(self) -> None:
        """#3890: a rename is not a prose edit, but Save and credit still applies it."""
        entry = self._entry(name="Old Credited Name", lore_content="Old lore.")
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_credit"),
            {
                "model": "codex.CodexEntry",
                "pk": str(entry.pk),
                "name": "New Credited Name",
                "lore_content": "New credited lore.",
            },
        )

        self.assertEqual(resp.status_code, 200)
        name, lore_content, written_by_id = _db_values(
            entry.pk, "name", "lore_content", "written_by_id"
        )
        self.assertEqual(name, "New Credited Name")
        self.assertEqual(lore_content, "New credited lore.")
        self.assertEqual(written_by_id, self.writer.pk)

    def test_credit_with_name_only_still_stamps_written_by(self) -> None:
        """#3890, Decision 3: a rename alone still means "the prose was written" for credit."""
        entry = self._entry(name="Old Name Only")
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_credit"),
            {"model": "codex.CodexEntry", "pk": str(entry.pk), "name": "New Name Only"},
        )

        self.assertEqual(resp.status_code, 200)
        name, written_by_id = _db_values(entry.pk, "name", "written_by_id")
        self.assertEqual(name, "New Name Only")
        self.assertEqual(written_by_id, self.writer.pk)

    def test_non_exportable_credited_model_shows_sentence_not_handoff_form(self) -> None:
        # BuildingKind is credited (CreditedContent) but is one of the three
        # builder-domain models outside CONTENT_MODELS/MARKDOWN_EXPORT_DOMAINS
        # (NPCRole, the original sample here, was admitted to the catalog
        # 2026-08-07). Before the #3019 review fix, the unconditional handoff
        # form 500ed (NoReverseMatch inside content_export_row's refusal
        # redirect) the moment an operator clicked it for a row like this one;
        # it now shows the database-only sentence instead.
        kind = BuildingKindFactory(description="Some building flavor.")
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_credit"),
            {
                "model": "buildings.BuildingKind",
                "pk": str(kind.pk),
                "description": "Some building flavor.",
            },
        )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        # The freeze clause still renders (this row IS credited) - only the
        # export clause and handoff form are suppressed, since this model
        # has nowhere to export to (#3019 review, Item 3).
        self.assertIn(
            "This row is now credited: content loads will not overwrite it until the "
            "corpus catches up.",
            body,
        )
        self.assertIn(
            "This model stays in the database only; the content repo does not carry it.",
            body,
        )
        self.assertNotIn("Export it to the content repo to close the loop.", body)
        self.assertNotIn("content-export-row-form", body)
        self.assertNotIn("Export to content repo", body)

    def test_unlinked_operator_gets_setup_guidance_and_stamps_nothing(self) -> None:
        lonely = _make_account("editorlonely")
        entry = self._entry(lore_content="Untouched lore.")
        self.client.force_login(lonely)

        resp = self.client.post(
            reverse("admin_authoring_editor_credit"),
            {
                "model": "codex.CodexEntry",
                "pk": str(entry.pk),
                "lore_content": "Untouched lore.",
            },
        )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn(f'href="{reverse("admin_authoring")}"', body)

        written_by_id, written_on = _db_values(entry.pk, "written_by_id", "written_on")
        self.assertIsNone(written_by_id)
        self.assertIsNone(written_on)


class TestAuthoringEditorReview(AuthoringEditorTestCase):
    def test_staff_non_superuser_forbidden(self) -> None:
        self.client.force_login(self.staff)
        resp = self.client.post(reverse("admin_authoring_editor_review"))
        self.assertEqual(resp.status_code, 403)

    def test_stamps_reviewed_by_and_on_leaves_authorship_untouched(self) -> None:
        entry = self._entry(
            lore_content="Reviewed lore.",
            written_by=self.writer,
            written_on=timezone.now().date(),
        )
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_review"),
            {"model": "codex.CodexEntry", "pk": str(entry.pk)},
        )

        self.assertEqual(resp.status_code, 200)
        self.assertIn("Marked reviewed.", resp.content.decode())

        reviewed_by_id, reviewed_on, written_by_id = _db_values(
            entry.pk, "reviewed_by_id", "reviewed_on", "written_by_id"
        )
        self.assertEqual(reviewed_by_id, self.writer.pk)
        self.assertEqual(reviewed_on, timezone.now().date())
        self.assertEqual(written_by_id, self.writer.pk)

    def test_review_ignores_a_posted_name(self) -> None:
        """#3890, Decision 2: a rename applies through Save and Save and credit, never Review."""
        entry = self._entry(
            name="Untouched By Review",
            written_by=self.writer,
            written_on=timezone.now().date(),
        )
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_review"),
            {"model": "codex.CodexEntry", "pk": str(entry.pk), "name": "Sneaky Rename"},
        )

        self.assertEqual(resp.status_code, 200)
        (name,) = _db_values(entry.pk, "name")
        self.assertEqual(name, "Untouched By Review")

    def test_unlinked_operator_gets_setup_guidance_and_stamps_nothing(self) -> None:
        lonely = _make_account("editorreviewlonely")
        entry = self._entry(
            lore_content="Untouched review lore.",
            written_by=self.writer,
            written_on=timezone.now().date(),
        )
        self.client.force_login(lonely)

        resp = self.client.post(
            reverse("admin_authoring_editor_review"),
            {"model": "codex.CodexEntry", "pk": str(entry.pk)},
        )

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn(f'href="{reverse("admin_authoring")}"', body)

        reviewed_by_id, reviewed_on = _db_values(entry.pk, "reviewed_by_id", "reviewed_on")
        self.assertIsNone(reviewed_by_id)
        self.assertIsNone(reviewed_on)

    def test_reviewer_may_equal_author_unenforced(self) -> None:
        entry = self._entry(
            lore_content="Self reviewed lore.",
            written_by=self.writer,
            written_on=timezone.now().date(),
        )
        self.client.force_login(self.super)

        resp = self.client.post(
            reverse("admin_authoring_editor_review"),
            {"model": "codex.CodexEntry", "pk": str(entry.pk)},
        )

        self.assertEqual(resp.status_code, 200)
        reviewed_by_id, written_by_id = _db_values(entry.pk, "reviewed_by_id", "written_by_id")
        self.assertEqual(reviewed_by_id, written_by_id)


class TestARefusedEditLeavesTheCachedRowAsStored(AuthoringEditorTestCase):
    """A refused edit must not leave its unsaved text on the identity-mapped row (#4543).

    `_apply_edits` writes the posted prose and name onto the shared `SharedMemoryModel`
    instance before `full_clean()`. The refusal renders that text back for the writer to
    fix, and then the row has to read as the database holds it for everyone else: a later
    `CodexEntry.objects.get()` (a player's codex page, a list of names) and the editor's
    own next load both go through the identity map, unlike `_db_values`.
    """

    STORED_SUMMARY = "The stored summary."
    STORED_LORE = "The stored lore."
    STORED_NAME = "The Stored Name"

    def setUp(self) -> None:
        self.entry = self._entry(
            name=self.STORED_NAME, summary=self.STORED_SUMMARY, lore_content=self.STORED_LORE
        )
        self.client.force_login(self.super)

    def _post(self, view: str, **fields: str):
        return self.client.post(
            reverse(view), {"model": "codex.CodexEntry", "pk": str(self.entry.pk), **fields}
        )

    def _assert_every_reader_sees_the_stored_row(self, *refused_text: str) -> None:
        fresh = CodexEntry.objects.get(pk=self.entry.pk)
        self.assertEqual(
            (fresh.name, fresh.summary, fresh.lore_content),
            (self.STORED_NAME, self.STORED_SUMMARY, self.STORED_LORE),
        )
        reopened = self.client.get(
            reverse("admin_authoring_editor"), {"model": "codex.CodexEntry", "pk": self.entry.pk}
        ).content.decode()
        self.assertIn(self.STORED_SUMMARY, reopened)
        self.assertIn(self.STORED_LORE, reopened)
        self.assertIn(f'value="{self.STORED_NAME}"', reopened)
        for text in refused_text:
            self.assertNotIn(text, reopened)

    def test_a_save_refused_by_full_clean_renders_the_text_back_and_caches_nothing(self) -> None:
        overlong_summary = "y" * 301
        resp = self._post(
            "admin_authoring_editor_save",
            summary=overlong_summary,
            lore_content="Lore that was never saved.",
            name="A Name Never Saved",
        )

        body = resp.content.decode()
        self.assertNotIn("Saved.", body)
        self.assertIn(overlong_summary, body)
        self.assertIn("Lore that was never saved.", body)
        self.assertIn('value="A Name Never Saved"', body)
        self._assert_every_reader_sees_the_stored_row(
            overlong_summary, "Lore that was never saved.", "A Name Never Saved"
        )

    def test_a_save_refused_for_a_dashed_name_caches_none_of_its_prose(self) -> None:
        resp = self._post(
            "admin_authoring_editor_save",
            lore_content="Lore typed beside a dashed name.",
            name=f"New{EM_DASH}Name",
        )

        body = resp.content.decode()
        self.assertIn("A name cannot contain an em or en dash; use a hyphen.", body)
        self.assertIn("Lore typed beside a dashed name.", body)
        self._assert_every_reader_sees_the_stored_row("Lore typed beside a dashed name.")

    def test_a_credit_refused_by_full_clean_caches_nothing(self) -> None:
        overlong_summary = "z" * 301
        resp = self._post(
            "admin_authoring_editor_credit",
            summary=overlong_summary,
            lore_content="Credited lore that was never saved.",
        )

        self.assertIn(overlong_summary, resp.content.decode())
        self._assert_every_reader_sees_the_stored_row(
            overlong_summary, "Credited lore that was never saved."
        )

    def test_a_credit_refused_for_a_dashed_name_caches_none_of_its_prose(self) -> None:
        resp = self._post(
            "admin_authoring_editor_credit",
            lore_content="Credited lore beside a dashed name.",
            name=f"New{EN_DASH}Name",
        )

        self.assertIn(
            "A name cannot contain an em or en dash; use a hyphen.", resp.content.decode()
        )
        self._assert_every_reader_sees_the_stored_row("Credited lore beside a dashed name.")

    def test_the_corrected_save_after_a_refused_rename_still_refreshes_the_queue(self) -> None:
        """The incident shape from #4457: the corrected save compares against the cached row.

        A refused save that carried a rename left the new name on the cached row, so the
        corrected save saw no name change and sent no backlog refresh, leaving the queue's
        name column showing the old name.
        """
        self._post("admin_authoring_editor_save", summary="w" * 301, name="The Renamed Entry")

        corrected = self._post(
            "admin_authoring_editor_save", summary="A fixed summary.", name="The Renamed Entry"
        )

        self.assertIn("Saved.", corrected.content.decode())
        self.assertEqual(corrected["HX-Trigger"], "authoring-backlog-changed")
        self.assertEqual(
            _db_values(self.entry.pk, "name", "summary"),
            ("The Renamed Entry", "A fixed summary."),
        )

    def test_a_save_that_raises_after_full_clean_caches_nothing(self) -> None:
        """A concurrent write or an outage can still fail the save after `full_clean()`."""
        with (
            patch.object(CodexEntry, "save", side_effect=IntegrityError("raced")),
            self.assertRaises(IntegrityError),
        ):
            self._post("admin_authoring_editor_save", lore_content="Lore the database refused.")

        self._assert_every_reader_sees_the_stored_row("Lore the database refused.")

    def test_a_credit_or_review_stamp_whose_save_raises_leaves_no_stamp_cached(self) -> None:
        """A credited model whose own `save()` calls `clean()` refuses an already-invalid row
        at the stamp's save; the stamp must not stay on the cached row (#4543 review)."""
        for view, stamp in (
            ("admin_authoring_editor_credit", "written_by"),
            ("admin_authoring_editor_review", "reviewed_by"),
        ):
            with self.subTest(view=view):
                with (
                    patch.object(
                        CodexEntry, "save", side_effect=ValidationError("stored row invalid")
                    ),
                    self.assertRaises(ValidationError),
                ):
                    self._post(view)

                self.assertIsNone(getattr(CodexEntry.objects.get(pk=self.entry.pk), stamp))


class TestAWriterIsToldWhatEachTraditionTextIsFor(AuthoringEditorTestCase):
    """A Tradition's description is its pitch; its codex entry is what a member learns.

    Owner ruling of 2026-12-27 ("Pitch, then lore"): the two are never copies. The writer
    reads that beside each box, on the Workbench and on the row's own admin page.
    """

    PITCH = "why someone would want to join"
    LORE = "member finds out after joining"
    SUMMARY = "Do not copy them from the lore"

    def setUp(self) -> None:
        self.tradition = TraditionFactory(name="Tide Readers", description="Come and listen.")
        self.entry = self._entry(name="Tide Readers", lore_content="Founded in a drowned house.")
        self.client.force_login(self.super)

    def _workbench(self, label: str, pk: int) -> str:
        response = self.client.get(reverse("admin_authoring_editor"), {"model": label, "pk": pk})
        return html.unescape(response.content.decode())

    def _admin_page(self, name: str, pk: int) -> str:
        response = self.client.get(reverse(f"admin:arxii_{name}_change", args=[pk]))
        return html.unescape(response.content.decode())

    def test_each_box_carries_its_own_hint_on_both_forms(self) -> None:
        for page in (
            self._workbench("magic.Tradition", self.tradition.pk),
            self._admin_page("tradition", self.tradition.pk),
        ):
            self.assertIn(self.PITCH, page)
            self.assertNotIn(self.LORE, page)
        for page in (
            self._workbench("codex.CodexEntry", self.entry.pk),
            self._admin_page("codexentry", self.entry.pk),
        ):
            self.assertIn(self.LORE, page)
            self.assertIn(self.SUMMARY, page)
            self.assertNotIn(self.PITCH, page)

    def test_a_screen_reader_hears_the_hint_with_its_box_and_a_box_with_none_names_none(
        self,
    ) -> None:
        page = self._workbench("codex.CodexEntry", self.entry.pk)
        described = re.findall(r'aria-describedby="([^"]+)"', page)
        self.assertIn("id_lore_content_help", described)
        for hint_id in described:
            self.assertEqual(page.count(f'id="{hint_id}"'), 1)
