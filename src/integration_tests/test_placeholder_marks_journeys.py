"""Journeys for marking rows nobody has written with the word PLACEHOLDER.

Players must not take a sample gift or mission for finished work, so staff put
``PLACEHOLDER `` in front of its name from the Authoring Workbench's backlog queue, and
take it off again. Here the warden (a superuser) presses the two buttons:

- a press first shows the number of rows and the rows left out, and writes nothing;
- the second press writes the names, leaves ``written_by`` empty, and adds one line for
  each row to the admin log;
- a row is left out, with the reason, when somebody wrote it, when it has the mark, when a
  player made it, when the code finds it by its name, when other rows may, and when the
  new name is too long or taken;
- a player then makes a character with the marked tradition, gift and technique, and casts
  the marked technique from the web and by typing its name.

Every expected name is the row's own name with the word in front, as the owner asked.
"""

from __future__ import annotations

from django.contrib.admin.models import CHANGE, LogEntry
from django.http import HttpResponse
from django.test import override_settings, tag
from django.urls import reverse
from evennia.objects.models import ObjectDB

from core.app_domains import resolve_model_by_name
from evennia_extensions.factories import AccountFactory
from integration_tests.harness import AdminJourneyCase, JourneyCase, untouched_post
from web.admin.authoring.placeholder_marks import MARKABLE_TABLES, names_to_keep
from web.admin.tuning.required_content import NamedRowsProbe, _declarations
from world.character_creation.models import CharacterDraft
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionTemplateFactory
from world.contributors.factories import ContentContributorFactory
from world.currency.constants import Denomination
from world.currency.services import _favor_token_template, _instrument_template
from world.distinctions.factories import DistinctionFactory
from world.items.factories import ItemTemplateFactory
from world.items.services.materialize import create_item_for_character
from world.magic.factories import (
    BinaryEffectTypeFactory,
    GiftFactory,
    RitualFactory,
    TechniqueFactory,
    TraditionFactory,
)
from world.magic.models import Gift, Technique, Tradition
from world.magic.seeds_touchstones import ensure_attunement_ritual
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.scenes.factories import SceneFactory
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.clusters import CLUSTER_SEEDERS
from world.seeds.default_rows import DEFAULT_ROWS, create_missing_default_rows, default_specs
from world.seeds.tests.content_stub import stub_content_root
from world.seeds.tests.press_helpers import seed_dev_database_with_sample_topup
from world.species.factories import SpeciesFactory
from world.traits.models import CheckOutcome

MARKS_URL = reverse("admin_authoring_placeholder_marks")
QUEUE_URL = reverse("admin_authoring_queue")


class _PressesTheMarkButtons:
    """The warden's two presses: the button on the queue, then the one on the page it opens."""

    def ask(self, action: str, *rows: str, table: str = "") -> HttpResponse:
        """The first press. ``rows`` are the values of the ticked boxes."""
        return self.client.post(MARKS_URL, {"action": action, "row": rows, "table": table})

    def press(self, action: str, *rows: str, table: str = "") -> HttpResponse:
        """Both presses: ask, then send the page's own form as it stands."""
        page = self.ask(action, *rows, table=table)
        if page.status_code == 302:  # there was no row to change
            return page
        self.assertEqual(page.status_code, 200)
        shown = page.context["plan"].digest
        return self.client.post(
            MARKS_URL, {"action": action, "row": rows, "table": table, "shown": shown}
        )

    def left_out(self, page: HttpResponse) -> dict[str, str]:
        return {row.name: row.reason for row in page.context["plan"].left_out}


class MarkingWhatNobodyWrote(_PressesTheMarkButtons, AdminJourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.ember = GiftFactory(name="Ember Voice Zq")
        self.salt = GiftFactory(name="Salt Tongue Zq")
        self.writer = ContentContributorFactory()
        self.written = GiftFactory(name="Written Gift Zq", written_by=self.writer)

    def names(self) -> set[str]:
        return set(Gift.objects.filter(name__contains="Zq").values_list("name", flat=True))

    def test_the_queue_offers_the_boxes_and_the_buttons(self) -> None:
        page = self.client.get(QUEUE_URL, {"model": "magic.Gift"})

        self.assertContains(page, f'name="row" value="magic.Gift:{self.ember.pk}"')
        self.assertContains(page, "Mark as PLACEHOLDER")
        self.assertContains(page, 'name="table" value="magic.Gift"')

    def test_a_row_of_a_table_without_names_has_no_box(self) -> None:
        """Regression for a ticked mission step that was neither marked nor listed."""
        step = MissionNodeFactory(flavor_text="PLACEHOLDER The gate is shut.")
        page = self.client.get(QUEUE_URL, {"model": "missions.MissionNode"})
        self.assertContains(page, f'data-row="missions.MissionNode:{step.pk}"')
        self.assertNotContains(page, f'name="row" value="missions.MissionNode:{step.pk}"')

    def test_a_whole_table_is_shown_first_then_marked_then_unmarked(self) -> None:
        before = self.names()

        page = self.ask("mark", table="magic.Gift")

        self.assertContains(page, "Nothing has been written yet.")
        self.assertContains(page, "PLACEHOLDER Ember Voice Zq")
        self.assertEqual(self.names(), before)

        self.press("mark", table="magic.Gift")

        self.assertEqual(
            self.names(),
            {"PLACEHOLDER Ember Voice Zq", "PLACEHOLDER Salt Tongue Zq", "Written Gift Zq"},
        )
        # The row every other reader holds has the new name, and it is still unwritten.
        self.assertEqual(self.ember.name, "PLACEHOLDER Ember Voice Zq")
        self.assertIsNone(Gift.objects.get(pk=self.ember.pk).written_by)
        with self.assertRaises(Gift.DoesNotExist):
            Gift.objects.get_by_natural_key("Ember Voice Zq")
        for gift in (self.ember, self.salt):
            line = LogEntry.objects.get(object_id=str(gift.pk), action_flag=CHANGE)
            self.assertIn(gift.name.removeprefix("PLACEHOLDER "), line.change_message)
            self.assertEqual(line.user.username, "warden")

        self.press("unmark", table="magic.Gift")

        self.assertEqual(self.names(), before)

    def test_only_the_ticked_row_is_marked_and_never_twice(self) -> None:
        box = f"magic.Gift:{self.ember.pk}"
        self.press("mark", box)

        self.assertEqual(self.names(), {self.ember.name, "Salt Tongue Zq", "Written Gift Zq"})
        again = self.ask("mark", box, f"magic.Gift:{self.written.pk}")

        self.assertEqual(again.context["plan"].changes, [])
        self.assertEqual(
            self.left_out(again),
            {
                "PLACEHOLDER Ember Voice Zq": "It has the mark already.",
                "Written Gift Zq": "Somebody has written it.",
            },
        )

    def test_rows_that_changed_since_the_page_was_shown_write_nothing(self) -> None:
        """One row is credited and another added, so the number is right and the rows are not."""
        shown = self.ask("mark", table="magic.Gift").context["plan"]
        self.salt.written_by = self.writer
        self.salt.save()
        GiftFactory(name="Late Gift Zq")
        before = self.names()

        page = self.client.post(
            MARKS_URL, {"action": "mark", "table": "magic.Gift", "shown": shown.digest}
        )

        self.assertEqual(len(page.context["plan"].changes), len(shown.changes))
        self.assertContains(page, "The rows changed since you looked.")
        self.assertEqual(self.names(), before)

    def test_an_item_already_made_is_seen_under_the_marked_name(self) -> None:
        room = self.make_room("The Stall")
        ysmay = self.make_player("Ysmay", room=room)
        lantern = ItemTemplateFactory(name="Lantern Zq")
        create_item_for_character(lantern, ysmay.sheet_data)
        self.telnet(ysmay, "drop Lantern Zq")

        self.press("mark", f"items.ItemTemplate:{lantern.pk}")
        self.assertIn("PLACEHOLDER Lantern Zq", self.telnet(ysmay, "look"))

        self.press("unmark", f"items.ItemTemplate:{lantern.pk}")
        self.assertNotIn("PLACEHOLDER", self.telnet(ysmay, "look"))

    def test_a_default_row_found_by_its_slug_keeps_its_mark(self) -> None:
        name = "PLACEHOLDER blood hunger"
        hunger = DistinctionFactory(name=name)

        page = self.ask("unmark", f"distinctions.Distinction:{hunger.pk}")

        self.assertEqual(self.left_out(page), {name: "It is a default row."})

    def test_names_the_seeds_build_from_parts_are_kept(self) -> None:
        dye = ItemTemplateFactory(name="Black Dye")
        blood = GiftFactory(name="Vampire Blood")

        page = self.ask("mark", f"items.ItemTemplate:{dye.pk}", f"magic.Gift:{blood.pk}")

        self.assertEqual(set(self.left_out(page)), {"Black Dye", "Vampire Blood"})

    def test_renaming_a_marked_row_in_the_admin_credits_it(self) -> None:
        tradition = TraditionFactory(name="Lamp Wardens Zq")
        self.press("mark", f"magic.Tradition:{tradition.pk}")
        self.assertEqual(tradition.name, "PLACEHOLDER Lamp Wardens Zq")
        url = reverse("admin:arxii_tradition_change", args=[tradition.pk])
        data = untouched_post(self.client.get(url))
        data["name"] = "The Lamp Wardens"
        data["gift_grants-TOTAL_FORMS"] = "0"  # the blank row for a new gift, left unfilled

        saved = self.client.post(url, data)

        self.assertEqual(saved.status_code, 302, saved.context and saved.context.get("errors"))
        tradition = Tradition.objects.get(pk=tradition.pk)
        self.assertEqual(tradition.name, "The Lamp Wardens")
        self.assertEqual(tradition.written_by.name, "warden")

    def test_rows_that_must_keep_their_name_are_named_with_the_reason(self) -> None:
        attuning = ensure_attunement_ritual()
        hare = _favor_token_template()
        coin = _instrument_template(Denomination.values[0])
        hers = RitualFactory(name="Her Own Rite Zq", author_account=AccountFactory())
        invented = TechniqueFactory(name="Her Trick Zq", creator=CharacterSheetFactory())
        condition = ConditionTemplateFactory(name="Dazed Zq")
        # A room's entry line for a species stores the species' name in its trigger.
        species = SpeciesFactory(name="Fenfolk Zq")
        limit = Gift._meta.get_field("name").max_length
        long_name = GiftFactory(name="Zq" * (limit // 2))
        ItemTemplateFactory(name="PLACEHOLDER Sword Zq")
        sword = ItemTemplateFactory(name="Sword Zq")
        mission = MissionTemplateFactory(name="A Sample Errand Zq")

        page = self.ask(
            "mark",
            f"magic.Ritual:{attuning.pk}",
            f"magic.Ritual:{hers.pk}",
            f"items.ItemTemplate:{hare.pk}",
            f"items.ItemTemplate:{coin.pk}",
            f"items.ItemTemplate:{sword.pk}",
            f"magic.Technique:{invented.pk}",
            f"conditions.ConditionTemplate:{condition.pk}",
            f"species.Species:{species.pk}",
            f"magic.Gift:{long_name.pk}",
            f"missions.MissionTemplate:{mission.pk}",
        )

        why = self.left_out(page)
        self.assertIn("The code holds this name", why[attuning.name])
        self.assertIn("The code holds this name", why["Golden Hare"])
        self.assertIn("finds it by its name", why[coin.name])
        self.assertEqual(why["Her Own Rite Zq"], "A player or a GM made it.")
        self.assertEqual(why["Her Trick Zq"], "A player or a GM made it.")
        self.assertIn("by their name", why["Dazed Zq"])
        self.assertIn("by their name", why["Fenfolk Zq"])
        self.assertIn("too long", why[long_name.name])
        self.assertEqual(why["Sword Zq"], "Another row is already called PLACEHOLDER Sword Zq.")
        self.assertEqual(
            [change.after for change in page.context["plan"].changes],
            ["PLACEHOLDER A Sample Errand Zq"],
        )
        self.assertContains(page, "Her Own Rite Zq")

    def test_two_gifts_may_each_have_a_technique_of_one_name(self) -> None:
        twins = [
            TechniqueFactory(name="Twin Word Zq", gift=gift) for gift in (self.ember, self.salt)
        ]
        for twin in twins:
            self.press("mark", f"magic.Technique:{twin.pk}")

        self.assertEqual(Technique.objects.filter(name="PLACEHOLDER Twin Word Zq").count(), 2)

    def test_only_a_superuser_and_only_by_post(self) -> None:
        self.assertEqual(self.client.get(MARKS_URL).status_code, 405)
        self.client.force_login(AccountFactory(is_staff=True, is_superuser=False))

        self.assertEqual(self.ask("mark", table="magic.Gift").status_code, 403)
        self.client.logout()
        self.assertEqual(self.ask("mark", table="magic.Gift").status_code, 302)
        self.assertIn("Ember Voice Zq", self.names())

    def test_the_code_scan_holds_every_name_the_game_lists_as_its_own(self) -> None:
        """The default rows and the Required content page name no row the scan misses."""
        listed = {
            (spec.model, str(value))
            for spec in DEFAULT_ROWS
            for column, value in spec.lookup.items()
            if column == "name"
        }
        for dependency in _declarations():
            probe = dependency.probe
            if isinstance(probe, NamedRowsProbe):
                model = resolve_model_by_name(probe.model_label())
                listed |= {(model, name) for name in probe.names}
        markable = {resolve_model_by_name(label) for label in MARKABLE_TABLES}
        names = {name for model, name in listed if model in markable}

        self.assertGreater(len(names), 10)
        kept = names_to_keep()
        self.assertEqual({name for name in names if name.casefold() not in kept}, set())


@tag("postgres")  # The seeds write through Postgres-only paths
class SeedsAfterEveryRowIsMarked(_PressesTheMarkButtons, AdminJourneyCase):
    """The warden marks every row of every table, then the seeds run again.

    This is what catches the next seed that finds a row by a name built from parts: it
    misses the marked row and makes a second one.
    """

    @staticmethod
    def rows() -> dict[str, set[str]]:
        return {
            label: set(resolve_model_by_name(label).objects.values_list("name", flat=True))
            for label in MARKABLE_TABLES
        }

    @tag("regression")
    def test_a_second_run_of_the_seeds_makes_no_row(self) -> None:
        """Regression for seeded dyes and blood gifts losing their names to the button."""
        self.maxDiff = None  # name every row the seeds made again
        with stub_content_root():
            seed_dev_database_with_sample_topup()
        # Twice, so a seed that waits for a later one has its row before anything is marked.
        self.run_seeds()
        marked = self.mark_every_table()

        self.run_seeds()

        self.assertEqual(self.made_since(marked), {})

    def test_the_default_rows_button_makes_no_row_after_every_table_is_marked(self) -> None:
        create_missing_default_rows({spec.group for spec in default_specs()})
        marked = self.mark_every_table()

        create_missing_default_rows({spec.group for spec in default_specs()})

        self.assertEqual(self.made_since(marked), {})

    @staticmethod
    def run_seeds() -> None:
        with override_settings(SEED_SAMPLE_CONTENT=True):
            for seeder in CLUSTER_SEEDERS.values():
                seeder()

    def mark_every_table(self) -> dict[str, set[str]]:
        for label in sorted(MARKABLE_TABLES):
            self.press("mark", table=label)
        marked = self.rows()
        self.assertTrue(
            any(name.startswith("PLACEHOLDER ") for names in marked.values() for name in names)
        )
        return marked

    def made_since(self, marked: dict[str, set[str]]) -> dict[str, set[str]]:
        made = {label: names - marked[label] for label, names in self.rows().items()}
        return {label: names for label, names in made.items() if names}


@tag("postgres")  # Finalizing a draft and casting use DISTINCT ON
class AMarkedGiftIsStillPlayable(FinalizationTestMixin, _PressesTheMarkButtons, JourneyCase):
    """The warden marks a tradition, gift and technique; a player builds on them and casts."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls._setup_finalization_base(cls, prefix="Marked CG", height_min=1600, height_max=1700)
        seed_check_resolution_tables()

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.technique.effect_type = BinaryEffectTypeFactory()
        self.technique.save()
        self.sign_in_staff()
        self.press(
            "mark",
            f"magic.Tradition:{self.tradition.pk}",
            f"magic.Gift:{self.gift.pk}",
            f"magic.Technique:{self.technique.pk}",
        )
        # setUpTestData handed each test copies; read the rows the game reads.
        self.tradition = Tradition.objects.get(pk=self.tradition.pk)
        self.gift = Gift.objects.get(pk=self.gift.pk)
        self.technique = Technique.objects.get(pk=self.technique.pk)
        for row in (self.tradition, self.gift, self.technique):
            self.assertTrue(row.name.startswith("PLACEHOLDER "), row.name)
        self.account = AccountFactory(is_staff=True)
        self.player = self.api(self.account)

    def _made_character(self) -> ObjectDB:
        draft: CharacterDraft = self._create_base_draft()
        url = f"/api/character-creation/drafts/{draft.pk}/"
        chosen = self.player.post(
            f"{url}select-tradition/", {"tradition_id": self.tradition.pk}, format="json"
        )
        self.assertEqual(chosen.status_code, 200, chosen.content)
        gifts = self.player.get("/api/character-creation/gifts/", {"draft_id": draft.pk})
        self.assertIn(self.gift.name, [row["name"] for row in gifts.json()])
        options = self.player.get(
            "/api/character-creation/technique-options/",
            {"draft_id": draft.pk, "gift_id": self.gift.pk},
        ).json()
        rows = options["results"] if isinstance(options, dict) else options
        self.assertEqual([row["name"] for row in rows], [self.technique.name])
        made = self.player.post(f"{url}add-to-roster/", {}, format="json")
        self.assertEqual(made.status_code, 200, made.content)
        return ObjectDB.objects.get(pk=made.json()["character_id"])

    def test_creation_and_a_cast_work_with_the_marked_rows(self) -> None:
        character = self._made_character()
        room = self.make_room("The Lantern")
        SceneFactory(room=room)
        character.move_to(room, quiet=True)

        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            from_web = self.web(character, "cast_technique", technique_id=self.technique.pk)
            typed = self.telnet(character, f"cast {self.technique.name}")

        self.assertTrue(from_web.detail.success, from_web.detail.message)
        self.assertIn("Your technique resolves.", typed)
