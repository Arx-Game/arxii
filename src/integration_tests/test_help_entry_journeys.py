"""Help entries: staff write one, a player reads it on the web and over telnet (#5346).

The web reads Evennia's own help table through ``/api/help/entries/``. Telnet reads the
same rows through Evennia's ``help`` command. These journeys go through both seams.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from evennia.help.models import HelpEntry
from evennia.utils.create import create_help_entry
from rest_framework import status

from integration_tests.harness import JourneyCase
from world.help.constants import HelpTextField
from world.help.models import HelpHoverText, HelpTextVersion

ENTRIES = "/api/help/entries/"
MAIN_TEXT = "Where your character was raised, and by whom."
HOVER_TEXT = "The household you grew up in."


def words(name: str, text: str) -> dict[str, object]:
    """The four things every save of an entry names."""
    return {"name": name, "text": text, "hover_text": "", "aliases": []}


class HelpEntryCase(JourneyCase):
    """A player in a room, and a staff account, both able to reach the API."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room()
        self.brenna = self.make_player("Brenna", room=self.room)
        self.player = self.account_of(self.brenna)
        self.staff = get_user_model().objects.create_user(
            username="warden", password="pw", is_staff=True, is_superuser=True
        )

    def give_a_telnet_screen(self) -> None:
        """Evennia's ``help`` pages its text to a session; a journey character has none."""
        session = MagicMock(protocol_key="telnet")
        session.protocol_flags = {"SCREENWIDTH": {0: 78}, "SCREENHEIGHT": {0: 100}}
        screen = patch.object(self.brenna.sessions, "get", return_value=[session])
        screen.start()
        self.addCleanup(screen.stop)

    def write_beginnings(self) -> int:
        """Staff save the Beginnings entry through the API; returns its id."""
        response = self.api(self.staff).post(
            ENTRIES,
            {
                "name": "Beginnings",
                "text": MAIN_TEXT,
                "hover_text": HOVER_TEXT,
                "aliases": ["Beginning"],
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        return response.data["id"]


class ReadingAnEntryTests(HelpEntryCase):
    def test_a_player_reads_the_entry_staff_wrote_on_the_web(self) -> None:
        entry_id = self.write_beginnings()

        listing = self.api(self.player).get(ENTRIES)
        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        rows = {row["name"]: row for row in listing.data["results"]}
        self.assertEqual(rows["Beginnings"]["hover_text"], HOVER_TEXT)
        self.assertEqual(rows["Beginnings"]["aliases"], ["beginning"])
        self.assertNotIn("text", rows["Beginnings"])

        detail = self.api(self.player).get(f"{ENTRIES}{entry_id}/")
        self.assertEqual(detail.data["text"], MAIN_TEXT)
        self.assertEqual(detail.data["hover_text"], HOVER_TEXT)

    def test_a_name_or_an_alias_finds_the_entry_in_any_letter_case(self) -> None:
        self.write_beginnings()
        for asked in ("BEGINNINGS", "  beginnings ", "Beginning"):
            with self.subTest(asked=asked):
                found = self.api(self.player).get(ENTRIES, {"name": asked})
                self.assertEqual([row["name"] for row in found.data["results"]], ["Beginnings"])
        nothing = self.api(self.player).get(ENTRIES, {"name": "Heritage"})
        self.assertEqual(nothing.data["results"], [])

    def test_telnet_help_prints_the_main_text_and_not_the_mouse_over_text(self) -> None:
        self.write_beginnings()
        self.give_a_telnet_screen()
        by_name = self.telnet(self.brenna, "help beginnings")
        self.assertIn(MAIN_TEXT, by_name)
        self.assertNotIn(HOVER_TEXT, by_name)
        by_alias = self.telnet(self.brenna, "help beginning")
        self.assertIn(MAIN_TEXT, by_alias)

    def test_a_staff_only_entry_is_absent_for_a_player_and_present_for_staff(self) -> None:
        locked = create_help_entry("Wardens", "Staff notes.", locks="read:perm(Admin)")
        seen_by_player = self.api(self.player).get(ENTRIES)
        self.assertNotIn("Wardens", [row["name"] for row in seen_by_player.data["results"]])
        refused = self.api(self.player).get(f"{ENTRIES}{locked.pk}/")
        self.assertEqual(refused.status_code, status.HTTP_404_NOT_FOUND)
        seen_by_staff = self.api(self.staff).get(ENTRIES)
        self.assertIn("Wardens", [row["name"] for row in seen_by_staff.data["results"]])

    def test_an_entry_hidden_from_the_index_is_not_shown_on_the_web(self) -> None:
        hidden = create_help_entry("Ledger", "Staff ledger.", locks="view:perm(Admin)")
        seen_by_player = self.api(self.player).get(ENTRIES)
        self.assertNotIn("Ledger", [row["name"] for row in seen_by_player.data["results"]])
        refused = self.api(self.player).get(f"{ENTRIES}{hidden.pk}/")
        self.assertEqual(refused.status_code, status.HTTP_404_NOT_FOUND)
        seen_by_staff = self.api(self.staff).get(ENTRIES)
        self.assertIn("Ledger", [row["name"] for row in seen_by_staff.data["results"]])

    def test_a_signed_out_visitor_reads_nothing(self) -> None:
        self.write_beginnings()
        response = self.api().get(ENTRIES)
        self.assertIn(
            response.status_code, {status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN}
        )


class SavingAnEntryTests(HelpEntryCase):
    def test_a_save_credits_the_staff_account_and_keeps_the_text_it_replaced(self) -> None:
        entry_id = self.write_beginnings()
        hover = HelpHoverText.objects.get(entry_id=entry_id)
        self.assertEqual(hover.written_by.name, "warden")

        changed = self.api(self.staff).put(
            f"{ENTRIES}{entry_id}/",
            {"name": "Beginnings", "text": "A new text.", "hover_text": HOVER_TEXT, "aliases": []},
            format="json",
        )
        self.assertEqual(changed.status_code, status.HTTP_200_OK, changed.data)
        self.assertEqual(changed.data["text"], "A new text.")
        self.assertEqual(changed.data["aliases"], [])

        kept = HelpTextVersion.objects.get(entry_id=entry_id)
        self.assertEqual((kept.field, kept.text), (HelpTextField.TEXT, MAIN_TEXT))
        self.assertEqual(kept.saved_by, self.staff)

    def test_restoring_an_earlier_version_keeps_the_text_it_replaces(self) -> None:
        entry_id = self.write_beginnings()
        self.api(self.staff).put(
            f"{ENTRIES}{entry_id}/",
            {"name": "Beginnings", "text": "A new text.", "hover_text": HOVER_TEXT, "aliases": []},
            format="json",
        )
        versions = self.api(self.staff).get(f"{ENTRIES}{entry_id}/versions/")
        self.assertEqual([row["text"] for row in versions.data], [MAIN_TEXT])

        restored = self.api(self.staff).post(
            f"{ENTRIES}{entry_id}/restore/", {"version": versions.data[0]["id"]}, format="json"
        )
        self.assertEqual(restored.data["text"], MAIN_TEXT)
        after = self.api(self.staff).get(f"{ENTRIES}{entry_id}/versions/")
        self.assertEqual({row["text"] for row in after.data}, {MAIN_TEXT, "A new text."})

    def test_a_save_changes_words_only_and_never_the_lock_or_the_category(self) -> None:
        locked = create_help_entry(
            "Wardens", "Staff notes.", category="Staff", locks="read:perm(Admin)"
        )
        response = self.api(self.staff).put(
            f"{ENTRIES}{locked.pk}/",
            {
                "name": "Wardens",
                "text": "New staff notes.",
                "hover_text": "",
                "aliases": [],
                "category": "General",
                "locks": "read:all()",
                "db_lock_storage": "read:all()",
                "db_help_category": "General",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        stored = HelpEntry.objects.get(pk=locked.pk)
        self.assertEqual(stored.db_entrytext, "New staff notes.")
        self.assertEqual(stored.db_help_category, "Staff")
        self.assertEqual(stored.db_lock_storage, "read:perm(Admin)")

    def test_a_name_another_entry_answers_to_is_refused_and_nothing_changes(self) -> None:
        entry_id = self.write_beginnings()
        for taken in ("beginnings", "Beginning"):
            with self.subTest(taken=taken):
                response = self.api(self.staff).post(ENTRIES, words(taken, "Other."), format="json")
                self.assertIn("name", response.data)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(HelpEntry.objects.count(), 1)
        self.assertEqual(HelpEntry.objects.get(pk=entry_id).db_entrytext, MAIN_TEXT)

    def test_a_save_that_leaves_words_out_is_refused_and_blanks_nothing(self) -> None:
        entry_id = self.write_beginnings()
        url = f"{ENTRIES}{entry_id}/"
        partial = self.api(self.staff).put(url, {"name": "Beginnings", "text": "x"}, format="json")
        self.assertEqual(partial.status_code, status.HTTP_400_BAD_REQUEST)
        patched = self.api(self.staff).patch(url, {"text": "x"}, format="json")
        self.assertEqual(patched.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        detail = self.api(self.staff).get(url).data
        self.assertEqual(
            (detail["text"], detail["hover_text"], detail["aliases"]),
            (MAIN_TEXT, HOVER_TEXT, ["beginning"]),
        )

    def test_nothing_is_deleted_from_the_web_by_anyone(self) -> None:
        entry_id = self.write_beginnings()
        for account in (self.staff, self.player):
            response = self.api(account).delete(f"{ENTRIES}{entry_id}/")
            self.assertIn(
                response.status_code,
                {status.HTTP_403_FORBIDDEN, status.HTTP_405_METHOD_NOT_ALLOWED},
            )
        self.assertTrue(HelpEntry.objects.filter(pk=entry_id).exists())


COPY = "/api/character-creation/copy/"


def write_routes() -> list[tuple[str, str, str]]:
    """Every (method, url name, route kind) the help and CG copy routers can be written
    or staff-read through, found by walking the routers themselves.

    A route added to either viewset later appears here by itself, so a way to save that
    forgets the staff gate fails ``OnlyStaffSaveTests`` without anyone listing it.
    """
    from world.character_creation.urls import router as cg_router
    from world.help.urls import router as help_router

    found: list[tuple[str, str, str]] = []
    for router, prefixes in ((help_router, {"entries"}), (cg_router, {"copy"})):
        for prefix, viewset, basename in router.registry:
            if prefix not in prefixes:
                continue
            for route in router.get_routes(viewset):
                mapping = router.get_method_map(viewset, route.mapping)
                kind = "detail" if "{lookup}" in route.url else "list"
                name = route.name.format(basename=basename)
                found.extend((method, name, kind) for method in mapping)
    return found


class OnlyStaffSaveTests(HelpEntryCase):
    """Owner ruling 2026-11-29: editing stays staff-only, and the build is careful about it."""

    SAFE = frozenset({"get", "head", "options"})
    #: Reads a player may make: the help list and one entry. Every other route is staff-only.
    PLAYER_READS = frozenset({("get", "help-entry-list"), ("get", "help-entry-detail")})
    REFUSED = frozenset({status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN})

    def setUp(self) -> None:
        super().setUp()
        self.entry_id = self.write_beginnings()
        self.api(self.staff).put(f"{COPY}heritage_heading/", {"text": "Heritage"}, format="json")
        self.api(self.staff).put(
            f"{COPY}heritage_heading/", {"text": "Your Heritage"}, format="json"
        )

    def url_for(self, name: str, kind: str) -> str:
        from django.urls import reverse

        if name.startswith("help-entry"):
            args = [self.entry_id] if kind == "detail" else []
            return reverse(name, args=args)
        args = ["heritage_heading"] if kind == "detail" else []
        return reverse(f"character_creation:{name}", args=args)

    def snapshot(self) -> tuple[object, ...]:
        from world.character_creation.models import (
            CGExplanation,
            CGExplanationVersion,
        )

        return (
            list(
                HelpEntry.objects.values_list(
                    "db_key", "db_entrytext", "db_lock_storage", "db_help_category"
                )
            ),
            sorted(HelpEntry.db_tags.through.objects.values_list("helpentry_id", "tag__db_key")),
            list(HelpHoverText.objects.values_list("entry_id", "text")),
            HelpTextVersion.objects.count(),
            list(CGExplanation.objects.values_list("key", "text")),
            CGExplanationVersion.objects.count(),
        )

    def test_the_routers_have_routes_to_walk(self) -> None:
        routes = write_routes()
        names = {name for _method, name, _kind in routes}
        self.assertLessEqual(
            {"help-entry-list", "help-entry-detail", "help-entry-restore", "cg-copy-detail"},
            names,
        )

    def test_a_player_and_a_signed_out_visitor_cannot_save_or_staff_read_anything(self) -> None:
        before = self.snapshot()
        body = {
            "name": "Beginnings",
            "text": "Defaced.",
            "hover_text": "Defaced.",
            "aliases": [],
            "version": 1,
            "previous_text": "",
        }
        for who, account in (("player", self.player), ("signed out", None)):
            client = self.api(account)
            for method, name, kind in write_routes():
                if account is not None and (method, name) in self.PLAYER_READS:
                    continue
                with self.subTest(who=who, method=method, route=name):
                    url = self.url_for(name, kind)
                    response = getattr(client, method)(url, body, format="json")
                    self.assertIn(response.status_code, self.REFUSED, response.content)
        self.assertEqual(self.snapshot(), before)

    def test_no_route_accepts_a_delete_from_staff(self) -> None:
        before = self.snapshot()
        for _method, name, kind in write_routes():
            with self.subTest(route=name):
                response = self.api(self.staff).delete(self.url_for(name, kind))
                self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertEqual(self.snapshot(), before)

    def test_a_gm_who_is_not_staff_cannot_save(self) -> None:
        from world.gm.constants import GMLevel
        from world.gm.factories import GMProfileFactory

        before = self.snapshot()
        GMProfileFactory(account=self.player, level=GMLevel.SENIOR)
        self.assertFalse(self.player.is_staff)
        gm = self.api(self.player)
        copy = gm.put(f"{COPY}heritage_heading/", {"text": "Defaced."}, format="json")
        self.assertEqual(copy.status_code, status.HTTP_403_FORBIDDEN)
        entry = gm.put(f"{ENTRIES}{self.entry_id}/", words("Beginnings", "Defaced."), format="json")
        self.assertEqual(entry.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.snapshot(), before)


class EditingCopyInPlaceTests(HelpEntryCase):
    def save_copy(self, key: str, text: str, **extra: str):
        return self.api(self.staff).put(f"{COPY}{key}/", {"text": text, **extra}, format="json")

    def test_rewording_a_heading_renames_its_help_entry_and_keeps_the_old_words(self) -> None:
        self.save_copy("heritage_beginnings_heading", "Your Beginnings")
        created = self.api(self.staff).post(
            ENTRIES, words("Your Beginnings", MAIN_TEXT), format="json"
        )
        entry_id = created.data["id"]

        response = self.save_copy("heritage_beginnings_heading", "Beginnings")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

        entry = self.api(self.player).get(f"{ENTRIES}{entry_id}/").data
        self.assertEqual(entry["name"], "Beginnings")
        self.assertEqual(entry["aliases"], ["your beginnings"])
        self.give_a_telnet_screen()
        self.assertIn(MAIN_TEXT, self.telnet(self.brenna, "help your beginnings"))

    def test_a_heading_with_no_row_yet_is_found_by_the_words_the_page_showed(self) -> None:
        created = self.api(self.staff).post(
            ENTRIES, words("Your Heritage", MAIN_TEXT), format="json"
        )
        response = self.save_copy("heritage_heading", "Heritage", previous_text="Your Heritage")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        entry = self.api(self.player).get(f"{ENTRIES}{created.data['id']}/").data
        self.assertEqual(entry["name"], "Heritage")

    def test_rewording_to_words_another_entry_uses_is_refused_and_nothing_changes(self) -> None:
        self.save_copy("heritage_heading", "Your Heritage")
        self.api(self.staff).post(ENTRIES, words("Your Heritage", "One."), format="json")
        self.api(self.staff).post(ENTRIES, words("Beginnings", "Two."), format="json")

        response = self.save_copy("heritage_heading", "Beginnings")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            self.api(self.staff).get(f"{COPY}heritage_heading/").data["text"], "Your Heritage"
        )
        self.assertEqual(
            sorted(HelpEntry.objects.values_list("db_key", flat=True)),
            ["Beginnings", "Your Heritage"],
        )

    def test_a_changed_paragraph_is_kept_and_can_be_put_back(self) -> None:
        self.save_copy("heritage_intro", "The first wording.")
        self.save_copy("heritage_intro", "")
        self.assertEqual(
            self.api().get("/api/character-creation/explanations/").data["heritage_intro"], ""
        )

        versions = self.api(self.staff).get(f"{COPY}heritage_intro/versions/").data
        self.assertEqual([row["text"] for row in versions], ["The first wording."])
        self.assertEqual(versions[0]["saved_by"], "warden")

        restored = self.api(self.staff).post(
            f"{COPY}heritage_intro/restore/", {"version": versions[0]["id"]}, format="json"
        )
        self.assertEqual(restored.data["text"], "The first wording.")

    def test_a_save_credits_the_staff_account(self) -> None:
        from world.character_creation.models import CGExplanation

        self.save_copy("heritage_intro", "The first wording.")
        row = CGExplanation.objects.get(key="heritage_intro")
        self.assertEqual(row.written_by.name, "warden")


def untouched_post(page) -> dict[str, str | list[str]]:
    """What a browser posts for an admin form page with nothing edited."""

    def filled(bound_fields) -> dict[str, str | list[str]]:
        data: dict[str, str | list[str]] = {}
        for bound in bound_fields:
            value = bound.value()
            if isinstance(value, bool):
                if value:
                    data[bound.html_name] = "on"
            elif isinstance(value, (list, tuple)):
                data[bound.html_name] = [str(item) for item in value]
            else:
                data[bound.html_name] = "" if value is None else str(value)
        return data

    data = filled(page.context["adminform"].form)
    for inline in page.context["inline_admin_formsets"]:
        data.update(filled(inline.formset.management_form))
        for form in inline.formset.forms:
            data.update(filled(form))
    return data


class AdminPageTests(HelpEntryCase):
    """The two admin pages keep what a save replaces, the same as the page editor."""

    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(self.staff)

    def post_form(self, url: str, **changes: str) -> None:
        page = self.client.get(url)
        self.assertEqual(page.status_code, status.HTTP_200_OK)
        data = untouched_post(page)
        data.update(changes)
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, status.HTTP_302_FOUND, response.content[:2000])

    def test_the_help_page_saves_the_mouse_over_text_and_the_aliases(self) -> None:
        from django.urls import reverse

        self.post_form(
            reverse("admin:help_helpentry_add"),
            db_key="Beginnings",
            db_entrytext=MAIN_TEXT,
            hover_text=HOVER_TEXT,
            aliases="Beginning, Start",
        )
        row = self.api(self.player).get(ENTRIES, {"name": "start"}).data["results"][0]
        self.assertEqual(row["name"], "Beginnings")
        self.assertEqual(row["hover_text"], HOVER_TEXT)
        self.assertEqual(row["aliases"], ["beginning", "start"])

    def test_the_help_page_keeps_the_text_a_save_replaces(self) -> None:
        from django.urls import reverse

        entry_id = self.write_beginnings()
        self.post_form(
            reverse("admin:help_helpentry_change", args=[entry_id]),
            db_entrytext="Rewritten on the admin page.",
            hover_text="A new mouse-over text.",
        )
        kept = {(v.field, v.text) for v in HelpTextVersion.objects.filter(entry_id=entry_id)}
        self.assertEqual(kept, {(HelpTextField.TEXT, MAIN_TEXT), (HelpTextField.HOVER, HOVER_TEXT)})
        detail = self.api(self.player).get(f"{ENTRIES}{entry_id}/").data
        self.assertEqual(detail["text"], "Rewritten on the admin page.")
        self.assertEqual(detail["hover_text"], "A new mouse-over text.")
        self.assertEqual(detail["aliases"], ["beginning"])

    def test_the_cg_explanations_page_keeps_the_text_and_the_help_link(self) -> None:
        from django.urls import reverse

        from world.character_creation.models import (
            CGExplanation,
            CGExplanationVersion,
        )

        self.api(self.staff).put(
            f"{COPY}heritage_heading/", {"text": "Your Heritage"}, format="json"
        )
        created = self.api(self.staff).post(
            ENTRIES, words("Your Heritage", MAIN_TEXT), format="json"
        )
        row = CGExplanation.objects.get(key="heritage_heading")
        self.post_form(reverse("admin:arxii_cgexplanation_change", args=[row.pk]), text="Heritage")

        self.assertEqual(
            list(CGExplanationVersion.objects.values_list("text", flat=True)), ["Your Heritage"]
        )
        entry = self.api(self.player).get(f"{ENTRIES}{created.data['id']}/").data
        self.assertEqual((entry["name"], entry["aliases"]), ("Heritage", ["your heritage"]))


class EveryWriterKeepsTheOldTextTests(HelpEntryCase):
    """The Authoring Workbench edits both tables with a plain ``full_clean()`` and ``save()``.

    Those two calls are the whole of what it does, so they are what these tests do: the rule
    sits in the models, and a writer that knows nothing about help cannot lose a text.
    """

    def test_a_plain_save_of_cg_copy_keeps_the_text_and_moves_the_help_entry(self) -> None:
        from world.character_creation.models import (
            CGExplanation,
            CGExplanationVersion,
        )

        self.api(self.staff).put(
            f"{COPY}heritage_heading/", {"text": "Your Heritage"}, format="json"
        )
        created = self.api(self.staff).post(
            ENTRIES, words("Your Heritage", MAIN_TEXT), format="json"
        )
        row = CGExplanation.objects.get(key="heritage_heading")

        row.text = "Heritage"
        row.full_clean()
        row.save()

        self.assertEqual(
            list(CGExplanationVersion.objects.values_list("text", flat=True)), ["Your Heritage"]
        )
        entry = self.api(self.player).get(f"{ENTRIES}{created.data['id']}/").data
        self.assertEqual((entry["name"], entry["aliases"]), ("Heritage", ["your heritage"]))

    def test_a_plain_save_onto_another_entrys_words_is_refused_by_clean(self) -> None:
        from django.core.exceptions import ValidationError

        from world.character_creation.models import CGExplanation

        self.api(self.staff).put(
            f"{COPY}heritage_heading/", {"text": "Your Heritage"}, format="json"
        )
        self.api(self.staff).post(ENTRIES, words("Your Heritage", "One."), format="json")
        self.api(self.staff).post(ENTRIES, words("Beginnings", "Two."), format="json")
        row = CGExplanation.objects.get(key="heritage_heading")

        row.text = "Beginnings"
        with self.assertRaises(ValidationError):
            row.full_clean()

    def test_a_plain_save_of_the_mouse_over_text_keeps_the_old_one(self) -> None:
        entry_id = self.write_beginnings()
        hover = HelpHoverText.objects.get(entry_id=entry_id)

        hover.text = "Rewritten in the Workbench."
        hover.full_clean()
        hover.save()

        kept = HelpTextVersion.objects.get(entry_id=entry_id)
        self.assertEqual((kept.field, kept.text), (HelpTextField.HOVER, HOVER_TEXT))

    def test_a_text_is_kept_once_when_the_editor_and_the_model_both_see_the_change(self) -> None:
        from world.character_creation.models import CGExplanationVersion

        entry_id = self.write_beginnings()
        self.api(self.staff).put(
            f"{ENTRIES}{entry_id}/",
            {"name": "Beginnings", "text": MAIN_TEXT, "hover_text": "Second.", "aliases": []},
            format="json",
        )
        self.assertEqual(HelpTextVersion.objects.filter(field=HelpTextField.HOVER).count(), 1)
        self.assertEqual(HelpTextVersion.objects.get().saved_by, self.staff)

        self.api(self.staff).put(f"{COPY}heritage_intro/", {"text": "First."}, format="json")
        self.api(self.staff).put(f"{COPY}heritage_intro/", {"text": "Second."}, format="json")
        version = CGExplanationVersion.objects.get()
        self.assertEqual((version.text, version.saved_by), ("First.", self.staff))


class TelnetSetHelpTests(HelpEntryCase):
    """Owner ruling 2026-11-29: ``sethelp`` is staff-only and cannot change or remove an entry."""

    def setUp(self) -> None:
        super().setUp()
        self.entry_id = self.write_beginnings()
        self.warden = self.make_player("Warden", room=self.room)
        staff_account = self.account_of(self.warden)
        staff_account.is_staff = True
        staff_account.save()

    def stored(self) -> list[tuple[str, str, str, str]]:
        return list(
            HelpEntry.objects.order_by("db_key").values_list(
                "db_key", "db_entrytext", "db_lock_storage", "db_help_category"
            )
        )

    def test_staff_add_a_new_entry_and_a_player_reads_it(self) -> None:
        said = self.telnet(self.warden, "sethelp Species;kind = What your character is.")
        self.assertIn("Species", said)
        row = self.api(self.player).get(ENTRIES, {"name": "kind"}).data["results"][0]
        self.assertEqual(row["name"], "Species")
        self.give_a_telnet_screen()
        self.assertIn("What your character is.", self.telnet(self.brenna, "help species"))

    def test_a_topic_or_alias_that_exists_is_refused_and_nothing_changes(self) -> None:
        before = self.stored()
        for line in (
            "sethelp Beginnings = Overwritten.",
            "sethelp beginning = Overwritten.",
            "sethelp Fresh;BEGINNINGS = Overwritten.",
        ):
            with self.subTest(line=line):
                said = self.telnet(self.warden, line)
                self.assertIn("already has a help entry", said)
        self.assertEqual(self.stored(), before)
        self.assertEqual(HelpTextVersion.objects.count(), 0)

    def test_every_switch_is_refused_and_nothing_changes(self) -> None:
        before = self.stored()
        for line in (
            "sethelp/delete Beginnings",
            "sethelp/replace Beginnings = Overwritten.",
            "sethelp/append Beginnings = More.",
            "sethelp/extend Beginnings = More.",
            "sethelp/locks Beginnings = read:perm(Developer)",
            "sethelp/category Beginnings = Staff",
            "sethelp/edit Beginnings",
        ):
            with self.subTest(line=line):
                said = self.telnet(self.warden, line)
                self.assertIn("only adds a new help entry", said)
        self.assertEqual(self.stored(), before)
        self.assertTrue(HelpHoverText.objects.filter(entry_id=self.entry_id).exists())

    def test_an_account_that_is_not_staff_cannot_use_it_even_with_the_helper_permission(
        self,
    ) -> None:
        before = self.stored()
        self.player.permissions.add("Helper")
        self.player.permissions.add("Builder")
        self.assertFalse(self.player.is_staff)
        for line in ("sethelp Fresh = Words.", "sethelp/delete Beginnings"):
            with self.subTest(line=line):
                said = self.telnet(self.brenna, line)
                self.assertIn("is not available", said)
        self.assertEqual(self.stored(), before)
