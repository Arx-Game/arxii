"""Journeys through the GM desk (#3657, tranche 11): ``gm table``, ``gm trust``,
``gm prompts`` / ``gm prompt``, ``moment`` and ``gemit``.

Hobb runs a table and answers what the game puts in front of him; Marrow is staff;
Ysmay and the others are the players it happens to. Each journey types what a person
types through the command handler and asserts what they were told and what the rows
hold.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import tag
from evennia.utils.ansi import strip_ansi

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.gm.constants import GMLevel, GMPromptGroup, GMPromptKind, GMPromptStatus, GMTableStatus
from world.gm.factories import (
    GMLevelCapFactory,
    GMProfileFactory,
    GMPromptFactory,
    GMPromptFilterFactory,
)
from world.gm.models import GMLevelChange, GMPromptNarration, GMTable, GMTableMembership
from world.gm.services import join_table
from world.magic.factories import (
    CharacterResonanceFactory,
    DramaticMomentTypeFactory,
    ResonanceFactory,
)
from world.magic.models.dramatic_moment import DramaticMomentTag
from world.narrative.constants import GemitReach
from world.narrative.models import Gemit, NarrativeMessageDelivery
from world.room_features.factories import TrapFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import (
    PersonaFactory,
    SceneFactory,
    SceneGMParticipationFactory,
    SceneOwnerParticipationFactory,
    SceneParticipationFactory,
)
from world.scenes.models import Interaction, SceneParticipation
from world.scenes.services import create_mask, set_active_persona
from world.societies.constants import RenownRisk
from world.societies.factories import (
    OrganizationFactory,
    OrganizationMembershipFactory,
    SocietyFactory,
)
from world.stories.factories import StoryFactory, StoryParticipationFactory

NOT_HERE = "'{}' not found."


def staff(case: JourneyCase, character) -> None:
    account = case.account_of(character)
    account.is_staff = True
    account.save(update_fields=["is_staff"])
    account.permissions.add("Admin")


class KeepingATable(JourneyCase):
    """Hobb opens a table, seats Ysmay at it and lets her go; Marrow archives it."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.lantern)
        self.marrow = self.make_player("Marrow", room=self.lantern)
        self.hobb_gm = GMProfileFactory(account=self.account_of(self.hobb))
        self.bram_gm = GMProfileFactory(account=self.account_of(self.bram))
        staff(self, self.marrow)

    def test_a_table_is_opened_seated_cleared_and_handed_on(self) -> None:
        self.assertIn("You are not able to do that.", self.telnet(self.ysmay, "gm table"))
        self.assertIn(
            "You own no tables.",
            self.telnet(self.hobb, "gm table"),
        )
        self.assertIn("gm table create <name>", self.telnet(self.hobb, "gm table frobnicate"))
        self.assertIn("gm table create <name>", self.telnet(self.hobb, "gm table create"))
        self.assertIn("You are not able to do that.", self.telnet(self.marrow, "gm table list"))

        told = self.telnet(self.hobb, "gm table create Round Table description=Weekly romp")
        table = GMTable.objects.get(name="Round Table")
        self.assertIn(f"Created table #{table.pk}: Round Table", told)
        self.assertEqual(table.gm_id, self.hobb_gm.pk)
        self.assertEqual(table.description, "Weekly romp")
        listed = strip_ansi(self.telnet(self.hobb, "gm table list"))
        self.assertIn("Your GM tables:", listed)
        self.assertIn(f"#{table.pk} Round Table [{table.status}]", listed)
        self.assertIn("0 member(s)", listed)
        self.assertIn(
            f"Table #{table.pk} (Round Table) has no active members.",
            self.telnet(self.hobb, f"gm table members {table.pk}"),
        )

        # Seating a persona, and the personas that cannot sit.
        told = self.telnet(self.hobb, f"gm table invite {table.pk}=Ysmay")
        membership = GMTableMembership.objects.get(
            table=table, persona=self.ysmay.sheet_data.primary_persona, left_at__isnull=True
        )
        self.assertIn(f"Added Ysmay to #{table.pk} (Round Table)", told)
        self.assertIn(f"Membership #{membership.pk}.", told)
        members = strip_ansi(self.telnet(self.hobb, f"gm table members {table.pk}"))
        self.assertIn(f"Members of #{table.pk} Round Table:", members)
        self.assertIn(f"membership #{membership.pk}: Ysmay", members)
        PersonaFactory(name="Masked One", persona_type=PersonaType.TEMPORARY)
        self.assertIn(
            "A temporary persona cannot join a GM table",
            self.telnet(self.hobb, f"gm table invite {table.pk}=Masked One"),
        )
        self.assertIn(
            "'Nobody' not found.", self.telnet(self.hobb, f"gm table invite {table.pk}=Nobody")
        )
        self.assertIn("'abc' not found.", self.telnet(self.hobb, "gm table invite abc=Ysmay"))
        self.assertIn(
            "gm table invite <table>=<persona>",
            self.telnet(self.hobb, f"gm table invite {table.pk}"),
        )
        self.assertEqual(GMTableMembership.objects.filter(table=table).count(), 1)

        # Another GM's hands are kept off it.
        self.assertIn(
            f"'{table.pk}' not found.", self.telnet(self.bram, f"gm table invite {table.pk}=Bram")
        )
        self.assertIn(
            f"'{table.pk}' not found.", self.telnet(self.bram, f"gm table members {table.pk}")
        )
        self.assertIn(
            f"'{membership.pk}' not found.",
            self.telnet(self.bram, f"gm table kick {membership.pk}"),
        )
        membership.refresh_from_db()
        self.assertIsNone(membership.left_at)

        # Letting her go, once.
        self.assertIn(
            f"Removed Ysmay from #{table.pk} (Round Table).",
            self.telnet(self.hobb, f"gm table kick {membership.pk}"),
        )
        membership.refresh_from_db()
        self.assertIsNotNone(membership.left_at)
        self.assertIn(
            f"'{membership.pk}' not found.",
            self.telnet(self.hobb, f"gm table kick {membership.pk}"),
        )
        self.assertIn("'999999' not found.", self.telnet(self.hobb, "gm table kick 999999"))

        # Archive and transfer are staff's.
        self.assertIn(
            "You are not able to do that.", self.telnet(self.hobb, f"gm table archive {table.pk}")
        )
        bram_name = self.account_of(self.bram).username
        self.assertIn(
            f"'{bram_name}' not found.",
            self.telnet(self.hobb, f"gm table transfer {table.pk}={bram_name}"),
        )
        self.assertIn("'999999' not found.", self.telnet(self.marrow, "gm table archive 999999"))
        self.assertIn(
            "'nobody' not found.",
            self.telnet(self.marrow, f"gm table transfer {table.pk}=nobody"),
        )
        self.assertIn(
            f"Transferred #{table.pk} (Round Table) to {bram_name}.",
            self.telnet(self.marrow, f"gm table transfer {table.pk}={bram_name}"),
        )
        table.refresh_from_db()
        self.assertEqual(table.gm_id, self.bram_gm.pk)
        self.assertIn(
            f"Archived #{table.pk} (Round Table).",
            self.telnet(self.marrow, f"gm table archive {table.pk}"),
        )
        table.refresh_from_db()
        self.assertEqual(table.status, GMTableStatus.ARCHIVED)

    @tag("regression")
    def test_the_first_table_is_opened_on_the_web_and_a_refusal_is_said(self) -> None:
        """Regression for #5764. A GM with no table sent GM number 0 and was refused. The
        server takes the GM from the account."""
        hobb = self.api(self.account_of(self.hobb))
        opened = hobb.post("/api/gm/tables/", {"name": "The Lantern"}, format="json")
        self.assertEqual(opened.status_code, 201, opened.content)
        self.assertEqual((opened.data["gm"], opened.data["viewer_role"]), (self.hobb_gm.pk, "gm"))
        named = hobb.post(
            "/api/gm/tables/", {"name": "The Lamp", "gm": self.bram_gm.pk}, format="json"
        )
        self.assertEqual(named.data["gm"], self.hobb_gm.pk)
        refused = hobb.post("/api/gm/tables/", {"name": "  "}, format="json")
        self.assertEqual(refused.status_code, 400)
        self.assertTrue(refused.data["name"])
        ysmay = self.api(self.account_of(self.ysmay))
        self.assertEqual(
            ysmay.post("/api/gm/tables/", {"name": "Hers"}, format="json").status_code, 403
        )

    @tag("regression")
    def test_a_player_leaves_with_the_membership_the_page_was_given(self) -> None:
        """Regression for #5764. The page always sent membership 0. The table names the
        viewer's own memberships and nobody else's."""
        table = GMTable.objects.create(gm=self.hobb_gm, name="The Lantern")
        hers = join_table(table, self.ysmay.sheet_data.primary_persona)
        join_table(table, self.bram.sheet_data.primary_persona)
        url = f"/api/gm/tables/{table.pk}/"
        ysmay = self.api(self.account_of(self.ysmay))
        self.assertEqual(
            ysmay.get(url).data["viewer_memberships"], [{"id": hers.pk, "persona_name": "Ysmay"}]
        )
        self.assertEqual(
            ysmay.get("/api/gm/tables/").data["results"][0]["viewer_memberships"],
            [{"id": hers.pk, "persona_name": "Ysmay"}],
        )
        for other in (self.hobb, self.marrow):
            seen = self.api(self.account_of(other)).get(url).data["viewer_memberships"]
            self.assertEqual(seen, [])
        left = ysmay.delete(f"/api/gm/table-memberships/{hers.pk}/")
        self.assertEqual(left.status_code, 204)
        self.assertEqual(ysmay.get(url).status_code, 404)

    @tag("regression")
    def test_a_member_and_the_gm_read_the_same_number_of_members(self) -> None:
        """Regression for #5764. A member's page counted only the member's own seat, so a table
        with two characters at it said "1 Member" to each of them and "2 Members" to its GM."""
        table = GMTable.objects.create(gm=self.hobb_gm, name="The Lantern")
        join_table(table, self.ysmay.sheet_data.primary_persona)
        join_table(table, self.bram.sheet_data.primary_persona)
        for reader in (self.hobb, self.ysmay, self.bram, self.marrow):
            api = self.api(self.account_of(reader))
            with self.subTest(reader=reader.key):
                self.assertEqual(api.get(f"/api/gm/tables/{table.pk}/").json()["member_count"], 2)
                listed = api.get("/api/gm/tables/").json()["results"]
                self.assertEqual([row["member_count"] for row in listed], [2])

    def test_a_guest_with_a_story_and_no_seat_is_not_shown_the_table(self) -> None:
        """Ysmay's story runs at Hobb's table and she has no seat there. The server gives her
        neither the table nor its members, so her page has nothing to leave. The refusal here is
        the answer ``frontend/e2e/evidence/first-table-and-leaving-5764.spec.ts`` gives."""
        table = GMTable.objects.create(gm=self.hobb_gm, name="The Lantern")
        bram_seat = join_table(table, self.bram.sheet_data.primary_persona)
        story = StoryFactory(title="The Lamp Oil", primary_table=table)
        StoryParticipationFactory(story=story, character=self.ysmay.sheet_data)
        url = f"/api/gm/tables/{table.pk}/"
        members = f"/api/gm/table-memberships/?table={table.pk}"

        ysmay = self.api(self.account_of(self.ysmay))
        page = ysmay.get(url)
        self.assertEqual(page.status_code, 404)
        self.assertEqual(page.json(), {"detail": "Not found."})
        self.assertEqual(ysmay.get("/api/gm/tables/").json()["results"], [])
        self.assertEqual(ysmay.get(members).json()["results"], [])

        # The table is there, with her story, for the one who has a seat.
        bram = self.api(self.account_of(self.bram))
        seen = bram.get(url).json()
        self.assertEqual((seen["viewer_role"], seen["story_count"]), ("member", 1))
        self.assertEqual(
            [seat["id"] for seat in bram.get(members).json()["results"]], [bram_seat.pk]
        )


class TrustingAGM(JourneyCase):
    """Hobb reads his own standing; Marrow reads anyone's, weighs the evidence and moves him."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.marrow = self.make_player("Marrow", room=self.lantern)
        self.hobb_gm = GMProfileFactory(account=self.account_of(self.hobb), level=GMLevel.JUNIOR)
        GMLevelCapFactory(level=GMLevel.JUNIOR, max_beat_risk=RenownRisk.MODERATE)
        staff(self, self.marrow)
        self.hobb_name = self.account_of(self.hobb).username
        self.ysmay_name = self.account_of(self.ysmay).username

    def test_standing_is_read_and_changed_with_a_reason(self) -> None:
        self.assertIn("You are not able to do that.", self.telnet(self.ysmay, "gm trust show"))
        self.assertIn("gm trust evidence <gm>", self.telnet(self.hobb, "gm trust frobnicate"))
        shown = self.telnet(self.hobb, "gm trust show")
        self.assertIn(f"{self.hobb_name}: Junior GM", shown)
        self.assertIn("Max beat risk: Moderate", shown)
        self.assertIn("Custom stakes allowed: False", shown)

        # Looking at anyone else, the evidence and the ladder are staff's.
        # An account name is only found by staff, so another GM's name is "not found".
        self.assertIn(
            f"'{self.ysmay_name}' not found.",
            self.telnet(self.hobb, f"gm trust show {self.ysmay_name}"),
        )
        self.assertIn(
            f"'{self.hobb_name}' not found.",
            self.telnet(self.hobb, f"gm trust evidence {self.hobb_name}"),
        )
        self.assertIn(
            f"'{self.hobb_name}' not found.",
            self.telnet(self.hobb, f"gm trust promote {self.hobb_name}=gm reason=me"),
        )
        self.hobb_gm.refresh_from_db()
        self.assertEqual(self.hobb_gm.level, GMLevel.JUNIOR)

        self.assertIn("Junior GM", self.telnet(self.marrow, f"gm trust show {self.hobb_name}"))
        self.assertIn(
            "'nobody-here' not found.", self.telnet(self.marrow, "gm trust show nobody-here")
        )
        # An account with no GM profile is not one staff can name here.
        self.assertIn(
            f"'{self.ysmay_name}' not found.",
            self.telnet(self.marrow, f"gm trust show {self.ysmay_name}"),
        )
        self.assertIn("gm trust evidence <gm>", self.telnet(self.marrow, "gm trust evidence"))
        self.assertIn(
            f"'{self.ysmay_name}' not found.",
            self.telnet(self.marrow, f"gm trust evidence {self.ysmay_name}"),
        )
        evidence = self.telnet(self.marrow, f"gm trust evidence {self.hobb_name}")
        self.assertIn(f"GM evidence for {self.hobb_name}:", evidence)
        self.assertIn("Stories running: 0", evidence)
        self.assertIn("Recent level changes: none", evidence)

        usage = "gm trust promote <gm>=<starting||junior||gm||experienced||senior> reason=<reason>"
        self.assertIn(usage, self.telnet(self.marrow, f"gm trust promote {self.hobb_name}=gm"))
        self.assertIn(
            usage, self.telnet(self.marrow, f"gm trust promote {self.hobb_name}=gm reason=")
        )
        self.assertIn(usage, self.telnet(self.marrow, f"gm trust promote {self.hobb_name}"))
        self.assertIn(
            "'level' must be one of: starting, junior, gm, experienced, senior.",
            self.telnet(self.marrow, f"gm trust promote {self.hobb_name}=nonsense reason=whatever"),
        )
        self.assertIn(
            f"'{self.ysmay_name}' not found.",
            self.telnet(self.marrow, f"gm trust promote {self.ysmay_name}=junior reason=a story"),
        )
        self.assertFalse(GMLevelChange.objects.exists())

        told = self.telnet(
            self.marrow,
            f"gm trust promote {self.hobb_name}=Experienced GM reason=strong first story",
        )
        self.assertIn(f"Changed {self.hobb_name}: Junior GM", told)
        self.assertIn("Experienced GM.", told)
        self.hobb_gm.refresh_from_db()
        self.assertEqual(self.hobb_gm.level, GMLevel.EXPERIENCED)
        change = GMLevelChange.objects.get(profile=self.hobb_gm)
        self.assertEqual(
            (change.old_level, change.new_level), (GMLevel.JUNIOR, GMLevel.EXPERIENCED)
        )
        self.assertEqual(change.changed_by_id, self.account_of(self.marrow).pk)
        self.assertEqual(change.reason, "strong first story")

        # Down the ladder too, and never to the rung he is on.
        self.assertIn(
            "Changed",
            self.telnet(self.marrow, f"gm trust promote {self.hobb_name}=junior reason=too soon"),
        )
        self.hobb_gm.refresh_from_db()
        self.assertEqual(self.hobb_gm.level, GMLevel.JUNIOR)
        self.assertIn(
            "already at level",
            self.telnet(self.marrow, f"gm trust promote {self.hobb_name}=junior reason=again"),
        )
        evidence = self.telnet(self.marrow, f"gm trust evidence {self.hobb_name}")
        self.assertIn("Recent level changes:", evidence)
        self.assertIn("too soon", evidence)
        self.assertIn(f"by {self.account_of(self.marrow).username}", evidence)


class AnsweringAPrompt(JourneyCase):
    """Orla crosses; the game prompts Hobb, who narrates it, sends the authored lines, or
    lets them go out on their own."""

    def setUp(self) -> None:
        super().setUp()
        self.shrine = self.make_room("The Shrine")
        self.orla = self.make_player("Orla", room=self.shrine)
        self.hobb = self.make_player("Hobb", room=self.shrine)
        self.caddoc = self.make_player("Caddoc", room=self.shrine)
        self.watch(self.orla, self.caddoc)
        self.hobb_account = self.account_of(self.hobb)
        GMProfileFactory(account=self.hobb_account, level=GMLevel.GM)
        self.scene = SceneFactory(location=RoomProfileFactory(objectdb=self.shrine), is_active=True)
        SceneGMParticipationFactory(scene=self.scene, account=self.hobb_account)
        self.other_gm = GMProfileFactory().account

    def prompt_for(self, subject_sheet, *, addressed_to=None, private="", room=""):
        return GMPromptFactory(
            kind=GMPromptKind.CROSSING,
            scene=self.scene,
            character_sheet=subject_sheet,
            addressed_to=addressed_to or self.hobb_account,
            moment_type=None,
            success_level=None,
            private_text=private,
            room_text=room,
        )

    def test_the_prompt_is_listed_and_its_lines_sent_once(self) -> None:
        prompt = self.prompt_for(
            self.orla.sheet_data, private="A door opens in your mind.", room="The candles gutter."
        )
        moment = GMPromptFactory(scene=self.scene)
        self.assertEqual("No GM prompts are waiting.", self.telnet(self.orla, "gm prompts").strip())
        listed = self.telnet(self.hobb, "gm prompts")
        self.assertIn(f"[{prompt.pk}] Crossing: Orla", listed)
        self.assertIn("private: A door opens in your mind.", listed)
        self.assertIn("room: The candles gutter.", listed)
        self.assertIn(f"gm prompt send {prompt.pk}", listed)
        self.assertIn(f"moment confirm {moment.pk} | moment dismiss {moment.pk}", listed)
        self.assertNotIn(f"gm prompt dismiss {moment.pk}", listed)
        self.assertIn("Narration prompts waiting: 1", self.telnet(self.hobb, "gm dashboard"))

        usage = "gm prompt send <prompt>\ngm prompt dismiss <prompt>"
        self.assertIn(usage, self.telnet(self.hobb, "gm prompt frobnicate 1"))
        self.assertIn(
            "'prompt' must be a whole number of 1 or more.",
            self.telnet(self.hobb, "gm prompt send abc"),
        )

        with self.captureOnCommitCallbacks(execute=True):
            self.assertIn("Sent and closed.", self.telnet(self.hobb, f"gm prompt send {prompt.pk}"))
        self.assertTold(self.orla, "A door opens in your mind.")
        self.assertNotTold(self.caddoc, "A door opens in your mind.")
        self.assertTold(self.caddoc, "The candles gutter.")
        self.assertEqual(GMPromptNarration.objects.filter(prompt=prompt).count(), 2)
        self.assertEqual(
            Interaction.objects.filter(content="A door opens in your mind.").count(), 1
        )
        self.assertEqual(Interaction.objects.filter(content="The candles gutter.").count(), 1)
        prompt.refresh_from_db()
        self.assertEqual(prompt.status, GMPromptStatus.DISMISSED)
        self.assertIn(
            "That prompt has already been dealt with.",
            self.telnet(self.hobb, f"gm prompt send {prompt.pk}"),
        )
        self.assertEqual(GMPromptNarration.objects.filter(prompt=prompt).count(), 2)

    def test_a_prompt_that_is_not_his_or_not_here(self) -> None:
        theirs = self.prompt_for(self.orla.sheet_data, addressed_to=self.other_gm, room="A wonder.")
        self.assertIn(
            "There is no such GM prompt.", self.telnet(self.hobb, f"gm prompt send {theirs.pk}")
        )
        self.assertEqual(GMPromptNarration.objects.filter(prompt=theirs).count(), 0)

        his = self.prompt_for(self.orla.sheet_data, private="A vision.", room="A hush.")
        elsewhere = self.make_room("The Road")
        self.hobb.location = elsewhere
        self.hobb.save()
        # A GM works from a GM character, which finds the prompt's subject wherever they stand.
        self.hobb.is_story_runner = True
        told = self.telnet(self.hobb, f"gm prompt send {his.pk}")
        self.assertIn("Narrate that prompt from the scene it happened in.", told)
        self.assertEqual(GMPromptNarration.objects.filter(prompt=his).count(), 0)
        his.refresh_from_db()
        self.assertEqual(his.status, GMPromptStatus.PENDING)

    def test_an_absent_subject_gets_the_private_line_when_the_prompt_closes(self) -> None:
        away_sheet = CharacterSheetFactory()
        self.watch(away_sheet.character)
        prompt = self.prompt_for(away_sheet, private="Only for you.", room="A hush falls.")
        # The private line's text goes only to non-web sessions (the web reads the
        # pushed frame), and a harness character has none; stand one in.
        on_telnet = patch(
            "world.scenes.interaction_services.non_web_sessions", return_value=[object()]
        )
        with on_telnet, self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.hobb, f"gm prompt send {prompt.pk}")
        self.assertIn("isn't here; their private line goes out on its own", told)
        self.assertTold(self.caddoc, "A hush falls.")
        self.assertTold(away_sheet.character, "Only for you.")
        self.assertEqual(GMPromptNarration.objects.filter(prompt=prompt).count(), 1)
        prompt.refresh_from_db()
        self.assertEqual(prompt.status, GMPromptStatus.DISMISSED)

    def test_dismissing_releases_the_authored_lines(self) -> None:
        prompt = self.prompt_for(self.orla.sheet_data, private="A vision.", room="A hush.")
        # A harness character has no session, and the released room line goes only to
        # non-web sessions; stand one in so the on-commit delivery has somewhere to land.
        on_telnet = patch(
            "world.scenes.interaction_services.non_web_sessions", return_value=[object()]
        )
        with on_telnet, self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.hobb, f"gm prompt dismiss {prompt.pk}")
        self.assertIn("Dismissed. The authored text goes out on its own.", told)
        self.assertTold(self.orla, "A vision.")
        self.assertTold(self.caddoc, "A hush.")
        self.assertEqual(Interaction.objects.filter(content="A hush.").count(), 1)
        prompt.refresh_from_db()
        self.assertEqual(prompt.status, GMPromptStatus.DISMISSED)
        self.assertEqual("No GM prompts are waiting.", self.telnet(self.hobb, "gm prompts").strip())

    def test_his_own_words_link_to_the_prompt_and_done_closes_it(self) -> None:
        prompt = self.prompt_for(self.orla.sheet_data, private="A vision.", room="A hush.")
        self.assertNotIn(
            "The floor groans.",
            self.telnet(self.orla, f"emit prompt={prompt.pk} The floor groans."),
        )
        self.assertEqual(GMPromptNarration.objects.filter(prompt=prompt).count(), 0)

        self.telnet(self.hobb, f"emit prompt={prompt.pk} The floor groans.")
        self.assertTold(self.caddoc, "The floor groans.")
        link = GMPromptNarration.objects.get(prompt=prompt)
        self.assertEqual(link.interaction.content, "The floor groans.")
        prompt.refresh_from_db()
        self.assertEqual(prompt.status, GMPromptStatus.NARRATED)
        self.assertIn(
            f"[{prompt.pk}] Crossing (narrated): Orla", self.telnet(self.hobb, "gm prompts")
        )
        self.assertIn("Narration prompts waiting: 1", self.telnet(self.hobb, "gm dashboard"))

        self.telnet(self.hobb, f"pemit prompt={prompt.pk} Orla=A whisper only you hear.")
        self.assertTold(self.orla, "A whisper only you hear.")
        self.assertNotTold(self.caddoc, "A whisper only you hear.")
        self.assertEqual(GMPromptNarration.objects.filter(prompt=prompt).count(), 2)

        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.hobb, f"gm prompt done {prompt.pk}")
        prompt.refresh_from_db()
        self.assertEqual(prompt.status, GMPromptStatus.DISMISSED)
        # Both legs were his own words, so nothing authored goes out on close.
        self.assertNotTold(self.orla, "A vision.")
        self.assertNotTold(self.caddoc, "A hush.")


class SuggestingADramaticMoment(JourneyCase):
    """The game suggests Ysmay's moment to Hobb, who confirms, dismisses, or tags one himself."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.caddoc = self.make_player("Caddoc", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.lantern)
        self.hobb_account = self.account_of(self.hobb)
        GMProfileFactory(account=self.hobb_account, level=GMLevel.GM)
        self.scene = SceneFactory(
            location=RoomProfileFactory(objectdb=self.lantern), is_active=True
        )
        SceneGMParticipationFactory(scene=self.scene, account=self.hobb_account)
        # A tag names a character who is part of the scene (#5327): her player joined it.
        for player in (self.ysmay, self.caddoc, self.bram):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(player))
        self.steel = ResonanceFactory(name="Steel")
        CharacterResonanceFactory(character_sheet=self.ysmay.sheet_data, resonance=self.steel)
        CharacterResonanceFactory(character_sheet=self.caddoc.sheet_data, resonance=self.steel)
        self.flourish = DramaticMomentTypeFactory(
            label="A Flourish of Steel", resonance=self.steel, per_scene_cap=1, resonance_amount=15
        )
        self.suggestion = GMPromptFactory(
            moment_type=self.flourish, character_sheet=self.ysmay.sheet_data, scene=self.scene
        )

    def test_a_suggestion_is_listed_for_the_gm_alone_and_confirmed_once(self) -> None:
        usage = "moment tag <target>=<moment> [resonance=<resonance>]"
        self.assertIn(usage, self.telnet(self.hobb, "moment"))
        self.assertIn(usage, self.telnet(self.hobb, "moment frobnicate"))
        listed = strip_ansi(self.telnet(self.hobb, "moment suggestions"))
        self.assertIn("Pending dramatic-moment suggestions:", listed)
        self.assertIn(f"#{self.suggestion.pk}: A Flourish of Steel", listed)
        self.assertIn("Ysmay", listed)
        for player in (self.ysmay, self.caddoc):
            told = self.telnet(player, "moment suggestions")
            self.assertIn("No pending dramatic-moment suggestions in this scene.", told)
            self.assertNotIn(str(self.suggestion.pk), told)

        self.assertIn("moment confirm <suggestion>", self.telnet(self.hobb, "moment confirm"))
        self.assertIn(
            "Only the scene's GM, owner, or staff may resolve dramatic-moment suggestions.",
            self.telnet(self.ysmay, f"moment confirm {self.suggestion.pk}"),
        )
        self.suggestion.refresh_from_db()
        self.assertEqual(self.suggestion.status, GMPromptStatus.PENDING)
        self.assertIn(
            "You confirm the 'A Flourish of Steel' dramatic-moment suggestion.",
            self.telnet(self.hobb, f"moment confirm {self.suggestion.pk}"),
        )
        self.suggestion.refresh_from_db()
        self.assertEqual(self.suggestion.status, GMPromptStatus.CONFIRMED)
        self.assertIsNotNone(self.suggestion.confirmed_tag_id)
        self.assertIn(
            "already", self.telnet(self.hobb, f"moment confirm {self.suggestion.pk}").lower()
        )
        self.assertIn(
            "No pending dramatic-moment suggestions in this scene.",
            self.telnet(self.hobb, "moment suggestions"),
        )

    @tag("regression")
    def test_a_masked_subject_is_named_by_the_mask_to_a_co_owner(self) -> None:
        """Regression for a list that named the person behind a mask to a scene's co-owner.

        Everybody present when a scene starts is a co-owner of it. The web queue names the
        mask to a co-owner, and the mask with who wears it to the scene's GM (ruling RF-2).
        """
        mask = create_mask(self.ysmay.sheet_data, name="Grey Mask")
        self.suggestion.subject_persona = mask
        self.suggestion.save(update_fields=["subject_persona"])
        SceneParticipation.objects.filter(
            scene=self.scene, account=self.account_of(self.caddoc)
        ).delete()
        SceneOwnerParticipationFactory(scene=self.scene, account=self.account_of(self.caddoc))

        listed = strip_ansi(self.telnet(self.caddoc, "moment suggestions"))
        self.assertIn(f"#{self.suggestion.pk}: A Flourish of Steel", listed)
        self.assertNotIn("Ysmay", listed)
        self.assertIn("Grey Mask", listed)
        for_the_gm = strip_ansi(self.telnet(self.hobb, "moment suggestions"))
        self.assertIn("Grey Mask", for_the_gm)
        self.assertIn("Ysmay", for_the_gm)

    def test_a_suggestion_is_dismissed_and_a_narration_prompt_is_not_a_suggestion(self) -> None:
        self.assertIn(
            "Only the scene's GM, owner, or staff may resolve dramatic-moment suggestions.",
            self.telnet(self.ysmay, f"moment dismiss {self.suggestion.pk}"),
        )
        self.assertIn(
            "You dismiss the 'A Flourish of Steel' dramatic-moment suggestion.",
            self.telnet(self.hobb, f"moment dismiss {self.suggestion.pk}"),
        )
        self.suggestion.refresh_from_db()
        self.assertEqual(self.suggestion.status, GMPromptStatus.DISMISSED)
        self.assertIsNone(self.suggestion.confirmed_tag_id)

        crossing = GMPromptFactory(
            kind=GMPromptKind.CROSSING,
            scene=self.scene,
            character_sheet=self.ysmay.sheet_data,
            addressed_to=GMProfileFactory().account,
            moment_type=None,
            success_level=None,
            room_text="A wonder occurs.",
        )
        which = "Which suggestion? Provide a suggestion id."
        self.assertIn(which, self.telnet(self.hobb, f"moment confirm {crossing.pk}"))
        self.assertIn(which, self.telnet(self.hobb, f"moment dismiss {crossing.pk}"))
        crossing.refresh_from_db()
        self.assertEqual(crossing.status, GMPromptStatus.PENDING)
        self.assertNotIn(f"#{crossing.pk}:", self.telnet(self.hobb, "moment suggestions"))

    def test_a_muted_group_and_a_room_with_no_scene_show_nothing(self) -> None:
        GMPromptFilterFactory(
            account=self.hobb_account, group=GMPromptGroup.DRAMATIC_MOMENT, enabled=False
        )
        told = self.telnet(self.hobb, "moment suggestions")
        self.assertIn("No pending dramatic-moment suggestions in this scene.", told)
        self.assertNotIn(str(self.suggestion.pk), told)
        self.hobb.location = self.make_room("The Road")
        self.hobb.save()
        self.assertIn(
            "There is no active scene here.", self.telnet(self.hobb, "moment suggestions")
        )
        self.assertIn("There is no active scene here.", self.telnet(self.hobb, "moment tag list"))

    @tag("regression")
    def test_the_type_list_shows_a_type_whose_grant_follows_the_characters_own(self) -> None:
        """Regression for #4323. Staff leave a moment type's resonance blank so its grant
        follows the character's own (the standoff ending table asks for exactly that), and
        the GM's list of types still lists it."""
        DramaticMomentTypeFactory(
            label="Standoff ending (journey)", resonance=None, resonance_amount=30
        )
        types = strip_ansi(self.telnet(self.hobb, "moment tag list"))
        self.assertIn("Standoff ending (journey)", types)
        self.assertIn("their own resonance (30)", types)
        self.assertIn("A Flourish of Steel", types)

    def test_the_gm_tags_a_moment_himself(self) -> None:
        self.assertIn(
            "Only the scene's GM, owner, or staff may list dramatic-moment types.",
            self.telnet(self.ysmay, "moment tag list"),
        )
        types = strip_ansi(self.telnet(self.hobb, "moment tag list"))
        self.assertIn("Available dramatic-moment types:", types)
        self.assertIn("A Flourish of Steel", types)
        self.assertIn("Steel (15)", types)
        usage = "moment tag <target>=<moment> [resonance=<resonance>]"
        self.assertIn(usage, self.telnet(self.hobb, "moment tag"))
        self.assertIn(usage, self.telnet(self.hobb, "moment tag Caddoc"))
        self.assertIn(
            "Only the scene's GM, owner, or staff may tag dramatic moments.",
            self.telnet(self.ysmay, "moment tag Caddoc=A Flourish of Steel"),
        )
        # Once, and typed with the structured frame, as every refusal is: the loud search
        # had sent Evennia's bare line and the command nothing of its own.
        box = self.mailbox(self.hobb)
        first_frame = len(box.calls)
        self.assertEqual(
            NOT_HERE.format("Nobody"),
            self.telnet(self.hobb, "moment tag Nobody=A Flourish of Steel").strip(),
        )
        self.assertEqual(
            box.calls[first_frame:],
            [
                (((NOT_HERE.format("Nobody"), {"type": "error"}),), {}),
                (
                    (None,),
                    {
                        "command_error": {
                            "error": NOT_HERE.format("Nobody"),
                            "command": "moment tag Nobody=A Flourish of Steel",
                        }
                    },
                ),
            ],
        )
        ObjectDBFactory(db_key="Pebble", location=self.lantern)
        self.assertIn(
            NOT_HERE.format("Pebble"),
            self.telnet(self.hobb, "moment tag Pebble=A Flourish of Steel"),
        )
        self.assertIn(
            NOT_HERE.format("Nothing"), self.telnet(self.hobb, "moment tag Caddoc=Nothing")
        )
        self.assertFalse(
            DramaticMomentTag.objects.filter(character_sheet=self.caddoc.sheet_data).exists()
        )

        self.assertIn(
            "You tagged Caddoc with 'A Flourish of Steel'. 15 Steel and renown awarded.",
            self.telnet(self.hobb, "moment tag Caddoc=A Flourish of Steel"),
        )
        tag = DramaticMomentTag.objects.get(
            character_sheet=self.caddoc.sheet_data, moment_type=self.flourish
        )
        self.assertEqual(tag.tagged_by_id, self.hobb_account.pk)
        self.assertEqual(tag.scene_id, self.scene.pk)
        self.assertIn(
            "This dramatic moment has already been awarded its maximum times this scene.",
            self.telnet(self.hobb, "moment tag Caddoc=A Flourish of Steel"),
        )
        # Bram never claimed Steel: the renown lands, the resonance does not.
        told = self.telnet(self.hobb, "moment tag Bram=A Flourish of Steel")
        self.assertIn(
            "You tagged Bram with 'A Flourish of Steel'. Renown awarded; no resonance", told
        )
        # An explicit resonance names what the moment draws on, and it need not be one in her
        # aura (#5327): Ysmay has no Ember, the tag pays it anyway, and she is told which.
        ResonanceFactory(name="Ember")
        with self.captureOnCommitCallbacks(execute=True):
            tagged = self.telnet(self.hobb, "moment tag Ysmay=A Flourish of Steel resonance=Ember")
        self.assertIn(
            "You tagged Ysmay with 'A Flourish of Steel'. 15 Ember and renown awarded.", tagged
        )
        self.assertIn(
            "The scene's GM tagged your pose: A Flourish of Steel. It paid you Ember.",
            "\n".join(
                NarrativeMessageDelivery.objects.filter(
                    recipient_character_sheet=self.ysmay.sheet_data
                ).values_list("message__body", flat=True)
            ),
        )
        self.assertIn(
            NOT_HERE.format("Nothing"),
            self.telnet(self.hobb, "moment tag Ysmay=A Flourish of Steel resonance=Nothing"),
        )


class ProclaimingToTheRealm(JourneyCase):
    """Marrow, staff, sends a gemit game-wide, to a society, to an organization."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.marrow = self.make_player("Marrow", room=self.lantern)
        staff(self, self.marrow)

    def test_a_gemit_goes_out_verbatim_to_its_reach(self) -> None:
        self.assertIn("is not available", self.telnet(self.ysmay, "gemit Hello."))
        self.assertIn("gemit <message>", self.telnet(self.marrow, "gemit"))
        self.assertIn(
            "Gemit sent game-wide.",
            self.telnet(self.marrow, "gemit |rWar|n has come to the realm."),
        )
        gemit = Gemit.objects.get()
        self.assertEqual(gemit.reach, GemitReach.GAME_WIDE)
        self.assertFalse(gemit.reach_societies.exists() or gemit.reach_organizations.exists())
        self.assertEqual(gemit.body, "|rWar|n has come to the realm.")

        society = SocietyFactory(name="The Compact")
        self.assertIn(
            "Gemit sent to the members of: The Compact.",
            strip_ansi(self.telnet(self.marrow, "gemit/society The Compact = The Compact stirs.")),
        )
        scoped = Gemit.objects.exclude(pk=gemit.pk).get()
        self.assertEqual(scoped.reach, GemitReach.SPECIFIED)
        self.assertEqual(list(scoped.reach_societies.all()), [society])
        self.assertEqual(scoped.body, "The Compact stirs.")

        wardens = OrganizationFactory(name="The Wardens")
        self.assertIn(
            "Gemit sent to the members of: The Wardens.",
            strip_ansi(self.telnet(self.marrow, "gemit/org The Wardens = Muster at dawn.")),
        )
        muster = Gemit.objects.latest("pk")
        self.assertEqual(muster.reach, GemitReach.SPECIFIED)
        self.assertEqual(list(muster.reach_organizations.all()), [wardens])

        self.assertIn(
            "'Nowhere' not found.", self.telnet(self.marrow, "gemit/society Nowhere = Hello.")
        )
        self.assertIn(
            "'Nowhere' not found.", self.telnet(self.marrow, "gemit/org Nowhere = Hello.")
        )
        self.assertIn(
            "gemit society <societies>=<message>",
            self.telnet(self.marrow, "gemit/society The Compact"),
        )
        self.assertIn(
            "gemit society <societies>=<message>",
            self.telnet(self.marrow, "gemit/society The Compact ="),
        )
        self.assertIn(
            "gemit society <societies>=<message>",
            self.telnet(self.marrow, "gemit/society = Hello."),
        )
        self.assertEqual(Gemit.objects.count(), 3)

    def test_a_gemit_reaches_its_audience(self) -> None:
        """Internal news goes to members: of an organization in the society named, or of the
        organization named, by the face each wears. A session playing nobody hears only what
        goes game-wide."""
        compact = SocietyFactory(name="The Compact")
        guild = OrganizationFactory(name="The Guild", society=compact)
        wardens = OrganizationFactory(name="The Wardens")
        hobb = self.make_player("Hobb", room=self.lantern)
        wat = self.make_player("Wat", room=self.lantern)
        OrganizationMembershipFactory(
            organization=guild, persona=self.ysmay.sheet_data.primary_persona
        )
        OrganizationMembershipFactory(organization=wardens, persona=hobb.sheet_data.primary_persona)
        people = {"ysmay": self.ysmay, "hobb": hobb, "wat": wat, "idle": None}
        sessions = {name: MagicMock(puppet=puppet) for name, puppet in people.items()}

        def heard(line: str) -> set[str]:
            for session in sessions.values():
                session.msg.reset_mock()
            with patch("evennia.SESSION_HANDLER") as handler:
                handler.get_sessions.return_value = list(sessions.values())
                self.telnet(self.marrow, line)
            body = line.rpartition("= ")[2].removeprefix("gemit ")
            return {
                name
                for name, session in sessions.items()
                if any(body in call.kwargs["text"][0] for call in session.msg.call_args_list)
            }

        self.assertEqual(heard("gemit War."), {"ysmay", "hobb", "wat", "idle"})
        self.assertEqual(heard("gemit/society The Compact = Stir."), {"ysmay"})
        self.assertEqual(heard("gemit/org The Wardens = Muster."), {"hobb"})
        # A mask holds no membership, so a member in one falls out of the audience.
        mask = PersonaFactory(
            character_sheet=self.ysmay.sheet_data,
            persona_type=PersonaType.TEMPORARY,
            is_fake_name=True,
        )
        set_active_persona(self.ysmay.sheet_data, mask)
        self.assertEqual(heard("gemit/society The Compact = Stir again."), set())

    def test_staff_send_a_gemit_from_the_web_and_any_player_can_read_it_later(self) -> None:
        address = "/api/narrative/gemits/"
        page = self.api(self.account_of(self.marrow))
        sent = page.post(address, {"body": "The gates open."}, format="json")
        self.assertEqual(sent.status_code, 201, sent.data)
        self.assertEqual(Gemit.objects.get(pk=sent.data["id"]).body, "The gates open.")
        for empty in ("", "   "):
            with self.subTest(empty):
                refused = page.post(address, {"body": empty}, format="json")
                self.assertEqual(refused.status_code, 400)
        siege = StoryFactory()
        page.post(address, {"body": "The siege begins.", "related_story": siege.pk}, format="json")

        def read(**filters: int) -> list[str]:
            rows = self.api(self.account_of(self.ysmay)).get(address, filters).data["results"]
            return sorted(row["body"] for row in rows)

        self.assertEqual(read(), ["The gates open.", "The siege begins."])
        self.assertEqual(read(related_story=siege.pk), ["The siege begins."])


class RunningTheTraps(JourneyCase):
    """Hobb runs the scene in the Trapped Hall and arms and disarms its trap by number."""

    def setUp(self) -> None:
        super().setUp()
        self.hall = self.make_room("The Trapped Hall")
        self.profile = RoomProfileFactory(objectdb=self.hall)
        self.hobb = self.make_player("Hobb", room=self.hall)
        self.ysmay = self.make_player("Ysmay", room=self.hall)
        GMProfileFactory(account=self.account_of(self.hobb), level=GMLevel.JUNIOR)
        scene = SceneFactory(location=self.profile, is_active=True)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.hobb), is_gm=True)
        self.trap = TrapFactory(room_profile=self.profile, name="Spike Pit", is_armed=True)

    def test_the_gm_lists_disarms_and_rearms_a_trap_by_its_number(self) -> None:
        listed = self.telnet(self.hobb, "gm trap list")
        self.assertIn(f"[{self.trap.pk}] Spike Pit - armed", listed)
        self.assertIn(
            "You disarm Spike Pit.", self.telnet(self.hobb, f"gm trap disarm {self.trap.pk}")
        )
        self.trap.refresh_from_db()
        self.assertFalse(self.trap.is_armed)
        self.assertIn("You arm Spike Pit.", self.telnet(self.hobb, f"gm trap arm {self.trap.pk}"))
        self.trap.refresh_from_db()
        self.assertTrue(self.trap.is_armed)

    def test_what_the_line_refuses(self) -> None:
        for line in ("gm trap arm", "gm trap frobnicate"):
            self.assertIn("gm trap arm <trap>", self.telnet(self.hobb, line), line)
        self.assertIn(
            "'trap' must be a whole number of 1 or more.",
            self.telnet(self.hobb, "gm trap arm banana"),
        )
        self.assertIn("There is no such trap here.", self.telnet(self.hobb, "gm trap arm 999999"))
        self.assertIn("GM trust required.", self.telnet(self.ysmay, "gm trap list"))


class MintingAStoryNpc(JourneyCase):
    """Hobb mints a Story NPC from the line; a player without GM standing cannot."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        GMProfileFactory(account=self.account_of(self.hobb), level=GMLevel.JUNIOR)
        GMLevelCapFactory(level=GMLevel.JUNIOR, max_story_npcs=2)

    def test_the_name_and_the_description_are_written_as_clauses(self) -> None:
        told = self.telnet(self.hobb, "gm npc name=Old Tom description=A grim watchman.")
        self.assertIn("Old Tom minted as a Story NPC", told)
        self.assertTrue(CharacterSheet.objects.filter(character__db_key="Old Tom").exists())

    def test_what_the_line_refuses(self) -> None:
        self.assertIn("gm npc name=<name>", self.telnet(self.hobb, "gm npc"))
        self.assertIn(
            "No statline preset named 'Nobody'.",
            self.telnet(self.hobb, "gm npc name=Old Tom preset=Nobody"),
        )
        self.assertIn("GM trust required.", self.telnet(self.ysmay, "gm npc name=Old Tom"))
