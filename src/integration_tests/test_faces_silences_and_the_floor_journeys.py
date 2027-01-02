"""Journeys for the scenes tranche (#3657, tranche 3, step 2): wearing another face,
keeping someone out, turning down the noise, taking the floor, and a GM narrating
in private. Each types what a player types or sends what the web client sends, and
asserts what the player, the room and the feed were told."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.test import override_settings, tag
from django.utils import timezone
from evennia.utils.ansi import strip_ansi
from rest_framework.test import APIClient

from actions.constants import ActionTargetType
from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import AccountFactory, CharacterFactory, RoomProfileFactory
from evennia_extensions.models import PlayerAllowList
from integration_tests.harness import JourneyCase
from web.api.mixins import ACTING_CHARACTER_HEADER
from world.areas.services import get_room_profile
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionTemplateFactory,
)
from world.consent.factories import SocialConsentCategoryFactory
from world.consent.models import SocialConsentBlacklist
from world.gm.factories import GMProfileFactory
from world.journals.factories import JournalEntryFactory
from world.roster.factories import RosterEntryFactory
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.action_models import SceneActionRequest
from world.scenes.block_services import create_block, lift_block
from world.scenes.factories import PersonaDiscoveryFactory, PlaceFactory
from world.scenes.friend_services import friender_accounts, is_friend
from world.scenes.models import Block, BlockContactFlag, Friendship, Mute, Persona, Scene
from world.scenes.mute_services import set_mute
from world.scenes.tasks import block_finalize_task
from world.stealth.services import start_sneaking
from world.traits.factories import CheckSystemSetupFactory


def active_scene(room) -> Scene | None:
    return Scene.objects.active_for_room(room).first()


def persona_named(character, name: str) -> Persona:
    return Persona.objects.get(character_sheet=character.sheet_data, name=name)


class WearingAnotherFace(JourneyCase):
    """Ysmay keeps a second identity and a mask; the room sees whichever face she wears."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.watch(self.hobb)

    def test_she_makes_a_second_identity_and_the_room_meets_it(self) -> None:
        told = strip_ansi(self.telnet(self.ysmay, "persona"))
        self.assertIn("Ysmay (Primary", told)
        self.assertIn("◄ active", told)

        told = self.telnet(self.ysmay, "persona create The Grey Lady")
        self.assertIn(
            "Created established identity 'The Grey Lady'. Switch with: persona The Grey Lady",
            told,
        )
        self.telnet(self.ysmay, "persona The Grey Lady")
        told = strip_ansi(self.telnet(self.ysmay, "persona list"))
        self.assertIn("The Grey Lady (Established", told)
        self.assertRegex(told, r"The Grey Lady \(Established[^\n]*◄ active")
        self.telnet(self.ysmay, "pose adjusts her veil.")
        self.assertTold(self.hobb, "The Grey Lady adjusts her veil.")

        self.telnet(self.ysmay, "persona Ysmay")
        self.telnet(self.ysmay, "pose smiles.")
        self.assertTold(self.hobb, "Ysmay smiles.")

        told = self.telnet(self.ysmay, "persona Nobody")
        self.assertIn("'Nobody' not found.", told)
        told = self.telnet(self.ysmay, "persona profile Nobody")
        self.assertIn("'Nobody' not found.", told)
        self.assertIn("persona create <name>", self.telnet(self.ysmay, "persona create"))

        # A face is matched by name in any case; two faces apart only by case are refused.
        self.telnet(self.ysmay, "persona the grey lady")
        self.telnet(self.ysmay, "pose nods.")
        self.assertTold(self.hobb, "The Grey Lady nods.")
        self.telnet(self.ysmay, "persona create Echo")
        self.telnet(self.ysmay, "persona create echo")
        self.assertIn(
            "More than one match for 'echo' (name the target more exactly):",
            self.telnet(self.ysmay, "persona echo"),
        )

    def test_a_mask_is_worn_the_moment_it_is_made(self) -> None:
        told = self.telnet(self.ysmay, "persona mask Crow Mask")
        self.assertIn("You don a mask: 'Crow Mask'. You are now presenting as it.", told)
        told = self.telnet(self.ysmay, "pose keeps to the shadows.")
        self.assertIn("Crow Mask keeps to the shadows.", told)
        # The room meets a stranger in the mask, never her name.
        self.assertTold(self.hobb, "a person wearing a Crow Mask keeps to the shadows.")
        self.assertNotTold(self.hobb, "Ysmay")

    def test_a_mask_reads_with_one_article_whether_or_not_she_typed_it(self) -> None:
        """#4802: "a person wearing a a scarred sellsword" doubled the article she typed."""
        self.telnet(self.ysmay, "persona mask a scarred sellsword")
        self.telnet(self.ysmay, "pose waits.")
        self.assertTold(self.hobb, "a person wearing a scarred sellsword waits.")

        self.telnet(self.ysmay, "persona mask scarred sellsword")
        self.telnet(self.ysmay, "pose waits again.")
        self.assertTold(self.hobb, "a person wearing a scarred sellsword waits again.")

        self.telnet(self.ysmay, "persona mask owl mask")
        self.telnet(self.ysmay, "pose hoots.")
        self.assertTold(self.hobb, "a person wearing an owl mask hoots.")

    @tag("regression")
    def test_a_mask_named_with_the_keeps_it_and_gets_no_other_article(self) -> None:
        """Regression for a mask called "the Stag" reading as "a person wearing a the Stag"."""
        self.telnet(self.ysmay, "persona mask the Stag")
        self.telnet(self.ysmay, "pose waits.")
        self.assertTold(self.hobb, "a person wearing the Stag waits.")

        self.telnet(self.ysmay, "persona mask theatre mask")
        self.telnet(self.ysmay, "pose bows.")
        self.assertTold(self.hobb, "a person wearing a theatre mask bows.")

    @override_settings(MAX_ESTABLISHED_PERSONAS_PER_SHEET=2)
    def test_established_identities_are_capped(self) -> None:
        self.telnet(self.ysmay, "persona create The Grey Lady")
        self.telnet(self.ysmay, "persona create Mother Hen")
        told = self.telnet(self.ysmay, "persona create One Too Many")
        self.assertIn("You already hold the most established identities allowed (2).", told)
        self.assertFalse(
            Persona.objects.filter(
                character_sheet=self.ysmay.sheet_data, name="One Too Many"
            ).exists()
        )

    def test_a_cover_identity_carries_its_own_bio(self) -> None:
        self.telnet(self.ysmay, "persona create The Grey Lady")
        told = self.telnet(self.ysmay, "persona profile The Grey Lady")
        self.assertIn("'The Grey Lady' has no guise bio yet.", told)

        told = self.telnet(
            self.ysmay,
            "persona profile The Grey Lady concept=A widow of means quote=Grief is a long road",
        )
        self.assertIn("Updated the guise bio for 'The Grey Lady': concept, quote.", told)
        told = strip_ansi(self.telnet(self.ysmay, "persona profile The Grey Lady"))
        self.assertIn("Guise bio for The Grey Lady:", told)
        self.assertIn("Concept: A widow of means", told)
        self.assertIn("Quote: Grief is a long road", told)
        # The three Actor's Sheet answers (never do, protect, fear) left with #5381.
        self.assertIn("Background: (unset)", told)
        self.assertNotIn("Fear:", told)

        told = self.telnet(self.ysmay, "persona profile Ysmay concept=Not a cover")
        self.assertIn(
            "You can't give your true face a cover bio. Edit your real sheet instead.", told
        )

    def test_the_web_switches_the_same_face(self) -> None:
        self.telnet(self.ysmay, "persona create The Grey Lady")
        grey = persona_named(self.ysmay, "The Grey Lady")
        result = self.web(self.ysmay, "set_active_persona", persona_id=grey.pk)
        self.assertTrue(result.detail.success, result.detail.message)
        self.telnet(self.ysmay, "pose adjusts her veil.")
        self.assertTold(self.hobb, "The Grey Lady adjusts her veil.")

        hobbs = persona_named(self.hobb, "Hobb")
        result = self.web(self.ysmay, "set_active_persona", persona_id=hobbs.pk)
        self.assertFalse(result.detail.success)


class KeepingSomeoneOut(JourneyCase):
    """Ysmay blocks Hobb: his pages stop reaching her and his poses leave her feed."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.lantern)
        self.watch(self.ysmay, self.hobb, self.bram)

    def bring_online(self, *characters) -> None:
        """Put these characters in the game, one session puppeting each: ``who`` lists
        Evennia's ``SESSION_HANDLER`` and ``page`` counts the character's own sessions. What
        each is told still lands in ``said``. Call it once a test.
        """
        from evennia import SESSION_HANDLER

        sessions = [MagicMock(puppet=each, cmd_last_visible=None) for each in characters]
        patches = [patch.object(SESSION_HANDLER, "get_sessions", return_value=sessions)]
        patches += [patch.object(each.sessions, "count", return_value=1) for each in characters]
        for each_patch in patches:
            each_patch.start()
            self.addCleanup(each_patch.stop)

    def feed_personas_for(self, viewer, scene) -> list[str]:
        response = self.api(self.account_of(viewer)).get(f"/api/interactions/?scene={scene.pk}")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        rows = data["results"] if isinstance(data, dict) else data
        return sorted(row["persona"]["name"] for row in rows)

    def test_a_block_stops_his_pages_and_hides_his_poses(self) -> None:
        self.bring_online(self.ysmay, self.hobb, self.bram)
        self.assertIn(
            "block[/persona][/confirm] <target>=<reason>",
            self.telnet(self.ysmay, "block Hobb"),
        )
        self.assertIn(
            "You cannot block your own character.",
            self.telnet(self.ysmay, "block/confirm Ysmay=Myself."),
        )

        # The first try blocks nobody: it says what a block is for, and what to use instead.
        reason = "He will not take no for an answer."
        told = self.telnet(self.ysmay, f"block Hobb={reason}")
        self.assertIn("A block is for harassment and abuse.", told)
        self.assertIn("use mute Hobb instead", told)
        self.assertIn("block/confirm Hobb=<reason>", told)
        self.assertIn("Blocked:\n  (none)", strip_ansi(self.telnet(self.ysmay, "block list")))

        told = self.telnet(self.ysmay, f"block/confirm Hobb={reason}")
        self.assertIn(
            "You have blocked Hobb. You and their player no longer see each other. "
            "Staff can read your reason.",
            told,
        )
        told = strip_ansi(self.telnet(self.ysmay, "block list"))
        self.assertIn("Blocked:\n  Hobb\n", told)

        told = self.telnet(self.hobb, "page Ysmay=Are you there?")
        self.assertIn("You page Ysmay: Are you there?", told)
        self.assertNotTold(self.ysmay, "Hobb pages: Are you there?")
        # His side reads as an ordinary send; the attempt is flagged for staff alone.
        self.assertTrue(
            BlockContactFlag.objects.filter(
                blocked_account=self.hobb.db_account, blocker_account=self.ysmay.db_account
            ).exists()
        )
        self.telnet(self.bram, "page Ysmay=Evening.")
        self.assertTold(self.ysmay, "Bram pages: Evening.")

        self.telnet(self.bram, "scene start")
        scene = active_scene(self.lantern)
        self.telnet(self.hobb, "pose looms.")
        self.telnet(self.bram, "pose nods.")
        self.assertEqual(self.feed_personas_for(self.bram, scene), ["Bram", "Hobb"])
        self.assertEqual(self.feed_personas_for(self.ysmay, scene), ["Bram"])

        told = self.telnet(self.ysmay, "block lift Hobb")
        self.assertIn(
            "Unblocking Hobb. The block ends in an hour. "
            "You cannot block them again for 7 days after that.",
            told,
        )
        self.assertIn("Hobb (lifting)", strip_ansi(self.telnet(self.ysmay, "block list")))
        self.assertIn("'Bram' not found.", self.telnet(self.ysmay, "block lift Bram"))

        # The grace holds for an hour; then his page lands.
        self.telnet(self.hobb, "page Ysmay=Still there?")
        self.assertNotTold(self.ysmay, "Hobb pages: Still there?")
        ended = timezone.now() - timedelta(minutes=1)
        lift_block(Block.objects.get(), finalize_at=ended)
        block_finalize_task()
        self.telnet(self.hobb, "page Ysmay=Now?")
        self.assertTold(self.ysmay, "Hobb pages: Now?")
        self.assertIn("Blocked:\n  (none)", strip_ansi(self.telnet(self.ysmay, "block list")))

        # She cannot block him again until the cooldown is over.
        told = self.telnet(self.ysmay, f"block/confirm Hobb={reason}")
        opens = ended + timedelta(days=7)
        self.assertIn(f"cannot block them again until {opens:%B} {opens.day}.", told)
        self.assertIn("Blocked:\n  (none)", strip_ansi(self.telnet(self.ysmay, "block list")))
        lift_block(Block.objects.get(), finalize_at=ended - timedelta(days=7))
        self.assertIn(
            "You have blocked Hobb.", self.telnet(self.ysmay, f"block/confirm Hobb={reason}")
        )

    def page(self, sender, text: str) -> tuple[bool, bool]:
        """Page Ysmay. Gives whether she seems online to the sender, and whether she read it."""
        self.mailbox(self.ysmay).lines.clear()
        told = strip_ansi(self.telnet(sender, f"page Ysmay={text}")).strip()
        sent = f"You page Ysmay: {text}"
        seems_away = "Ysmay does not seem to be online. This may not reach them."
        self.assertIn(told, {sent, f"{sent}\n{seems_away}"})
        return seems_away not in told, text in self.said(self.ysmay)

    @tag("regression")
    def test_a_page_to_somebody_who_is_away_says_so(self) -> None:
        """Regression for a page to an offline player reading as sent while the text was lost."""
        self.bring_online(self.hobb)
        seems_online, _ = self.page(self.hobb, "Are you there?")
        self.assertFalse(seems_online)

    @tag("regression")
    def test_staff_page_somebody_from_a_character_with_no_sheet(self) -> None:
        """Regression for a page that arrived and then raised for a sender with no sheet."""
        warden = CharacterFactory(db_key="Warden", location=self.lantern)
        warden.db_account = AccountFactory()
        warden.save()
        self.bring_online(self.ysmay, warden)
        self.assertEqual(self.page(warden, "Is the scene still on?"), (True, True))

    def test_a_page_that_opens_with_a_verb_reaches_its_reader_alone(self) -> None:
        """The words after ``=`` are the message, a say or a pose among them."""
        self.bring_online(self.ysmay, self.hobb, self.bram)
        for words in ("say nothing to her yet", "pose for the painter tomorrow"):
            self.assertEqual(self.page(self.hobb, words), (True, True))
            self.assertNotIn(words.split(maxsplit=1)[1], self.said(self.bram))
        self.assertIn("nothing at all", self.telnet(self.hobb, "say nothing at all"))
        self.assertIn("nothing at all", self.said(self.bram))

    def test_a_blocked_page_to_somebody_who_is_away_reaches_staff(self) -> None:
        self.bring_online(self.hobb)
        self.telnet(self.ysmay, "block/confirm Hobb=He will not take no for an answer.")

        self.assertEqual(self.page(self.hobb, "Are you there?"), (False, False))
        self.assertTrue(
            BlockContactFlag.objects.filter(
                blocked_account=self.hobb.db_account, blocker_account=self.ysmay.db_account
            ).exists()
        )

    @tag("regression")
    def test_a_page_says_what_the_sender_can_see_and_nothing_of_a_block(self) -> None:
        """Regression for a page whose answer told whether a masked or hidden Ysmay was online,
        and for one that told a blocked or muted sender of the block or the mute."""
        cole = self.make_player("Cole", room=self.lantern)
        self.bring_online(self.ysmay, self.hobb, self.bram, cole)
        self.telnet(self.ysmay, "block/confirm Hobb=He will not take no for an answer.")
        self.telnet(self.ysmay, "mute Bram=ooc")
        everyone = (self.hobb, self.bram, cole)

        def assert_seems_online(seems: bool) -> None:
            for sender in everyone:
                with self.subTest(sender=sender.db_key):
                    self.assertEqual(self.page(sender, "Now?"), (seems, sender == cole))

        assert_seems_online(True)

        self.telnet(self.ysmay, "persona mask the Stag")
        assert_seems_online(False)
        for sender in everyone:
            PersonaDiscoveryFactory(
                persona=self.ysmay.sheet_data.active_persona,
                linked_to=self.ysmay.sheet_data.primary_persona,
                discovered_by=sender.sheet_data,
            )
        assert_seems_online(True)

        self.telnet(self.ysmay, "persona Ysmay")
        ConditionTemplateFactory(
            name="Concealed",
            category=ConditionCategoryFactory(name="Concealed", conceals_from_perception=True),
        )
        self.assertTrue(start_sneaking(self.ysmay))
        assert_seems_online(False)
        for sender in everyone:
            self.telnet(self.ysmay, f"sneak/reveal {sender.db_key}")
        assert_seems_online(True)

    def test_a_page_needs_a_played_character_and_respects_quiet_mode(self) -> None:
        self.bring_online(self.ysmay, self.hobb, self.bram)
        self.assertIn("Usage: page <character>=<message>", self.telnet(self.hobb, "page Ysmay"))
        unplayed = CharacterFactory(db_key="Marrow", location=self.lantern)
        CharacterSheetFactory(character=unplayed)
        RosterEntryFactory(character_sheet=unplayed.sheet_data)
        self.assertIn(
            "Character 'Marrow' has no active player.",
            self.telnet(self.hobb, "page Marrow=Anyone home?"),
        )
        stranger = CharacterFactory(db_key="Wren", location=self.lantern)
        CharacterSheetFactory(character=stranger)
        self.assertIn(
            "Character 'Wren' is not on the roster.", self.telnet(self.hobb, "page Wren=Anyone?")
        )
        self.assertIn(
            "Only a character on the roster can change visibility.",
            self.telnet(stranger, "offline"),
        )

        # Hidden, she reads as offline to everyone but her allow-list, and can page
        # only them; the allow-list itself is a staff-set row.
        self.assertIn(
            "You are now hidden and appear offline.", strip_ansi(self.telnet(self.ysmay, "offline"))
        )
        self.assertEqual(self.page(self.hobb, "Are you there?"), (False, False))
        PlayerAllowList.objects.create(
            owner=self.ysmay.db_account.player_data, allowed_player=self.bram.db_account.player_data
        )
        self.telnet(self.bram, "page Ysmay=Evening.")
        self.assertTold(self.ysmay, "Bram pages: Evening.")
        self.assertIn(
            "You're hidden (appearing offline), so you can only page people on your allowlist.",
            self.telnet(self.ysmay, "page Hobb=Not now."),
        )
        self.assertNotTold(self.hobb, "Ysmay pages: Not now.")
        self.telnet(self.ysmay, "page Bram=Good evening.")
        self.assertTold(self.bram, "Ysmay pages: Good evening.")
        self.assertIn(
            "You are no longer hidden. You appear online again.", self.telnet(self.ysmay, "online")
        )
        self.telnet(self.hobb, "page Ysmay=There you are.")
        self.assertTold(self.ysmay, "Hobb pages: There you are.")

        # Away is a toggle that lives only for the session.
        self.assertIn(
            "You are now marked away. Type afk again when you're back.",
            strip_ansi(self.telnet(self.ysmay, "afk")),
        )
        self.assertTrue(self.ysmay.ndb.appear_afk)
        self.assertIn("You are no longer marked away.", self.telnet(self.ysmay, "afk"))
        self.assertFalse(self.ysmay.ndb.appear_afk)

    def test_a_block_on_one_face_can_be_widened_later(self) -> None:
        told = self.telnet(self.ysmay, "block/persona/confirm Hobb=Just this one.")
        self.assertIn("You have blocked Hobb (this character only).", told)
        self.assertIn("Use block share Hobb to block their player.", told)
        narrow = "Hobb (this character only)"
        told = self.telnet(self.ysmay, "block share Hobb")
        self.assertIn("You have not blocked Hobb's player yet. A block is for harassment", told)
        self.assertIn("type block share/confirm Hobb", told)
        self.assertIn(narrow, strip_ansi(self.telnet(self.ysmay, "block list")))
        self.assertIn(
            "You and the player of Hobb no longer see each other.",
            self.telnet(self.ysmay, "block share/confirm Hobb"),
        )
        self.assertNotIn(narrow, strip_ansi(self.telnet(self.ysmay, "block list")))
        self.assertIn("'Bram' not found.", self.telnet(self.ysmay, "block share Bram"))


class HisOtherCharacter(JourneyCase):
    """Hobb's player also plays Corin. A block covers Corin and a mute does not (ADR-6074)."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        RoomProfileFactory(objectdb=self.lantern, is_public=True, published_at=timezone.now())
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.make_room("The Mill"))
        self.bram = self.make_player("Bram", room=self.lantern)
        self.corin = self.make_player("Corin", room=self.lantern)
        tenure = self.corin.sheet_data.roster_entry.current_tenure
        tenure.player_data = self.account_of(self.hobb).player_data
        tenure.save()
        self.corin.db_account = self.account_of(self.hobb)
        self.corin.save()
        self.watch(self.ysmay, self.bram, self.corin)
        sessions = [
            MagicMock(puppet=each, cmd_last_visible=None)
            for each in (self.ysmay, self.bram, self.corin)
        ]
        from evennia import SESSION_HANDLER

        listed = patch.object(SESSION_HANDLER, "get_sessions", return_value=sessions)
        listed.start()
        self.addCleanup(listed.stop)

    def listings(self, viewer) -> list[str]:
        """What ``viewer`` reads in the room, in ``who`` and in ``where``."""
        return [strip_ansi(self.telnet(viewer, line)) for line in ("look", "who", "where")]

    def people_here(self, viewer) -> set[str]:
        url = f"/api/actions/characters/{viewer.pk}/people-here/"
        response = self.api(self.account_of(viewer)).get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return {row["name"] for row in response.json()}

    def test_a_block_takes_both_players_out_of_each_others_sight(self) -> None:
        for viewer, other in ((self.ysmay, "Corin"), (self.corin, "Ysmay")):
            for text in self.listings(viewer):
                self.assertIn(other, text)
            self.assertIn(other, self.people_here(viewer))

        create_block(
            blocker_account=self.account_of(self.ysmay),
            blocker_persona=self.ysmay.sheet_data.primary_persona,
            blocked_persona=self.hobb.sheet_data.primary_persona,
            reason="Threats.",
            account_level=True,
        )

        for viewer, other in ((self.ysmay, "Corin"), (self.corin, "Ysmay")):
            with self.subTest(viewer=viewer.key):
                for text in self.listings(viewer):
                    self.assertNotIn(other, text)
                    self.assertIn("Bram", text)
                self.assertNotIn(other, self.people_here(viewer))
        self.telnet(self.corin, "pose lifts a lantern.")
        self.telnet(self.corin, "ooc back in five")
        self.telnet(self.ysmay, "say Quiet tonight.")
        for line in ("lifts a lantern", "back in five", "Quiet tonight"):
            self.assertTold(self.bram, line)
        self.assertNotTold(self.ysmay, "lifts a lantern")
        self.assertShownRow(self.bram, "lifts a lantern")
        self.assertNotShownRow(self.ysmay, "lifts a lantern")
        self.assertNotTold(self.ysmay, "back in five")
        self.assertNotTold(self.corin, "Quiet tonight")

        # Her list names the one she blocked, and never the other character it covers.
        told = strip_ansi(self.telnet(self.ysmay, "block list"))
        self.assertIn("Hobb", told)
        self.assertNotIn("Corin", told)

    def test_adding_friends_does_not_give_his_other_character_away(self) -> None:
        create_block(
            blocker_account=self.account_of(self.ysmay),
            blocker_persona=self.ysmay.sheet_data.primary_persona,
            blocked_persona=self.hobb.sheet_data.primary_persona,
            reason="Threats.",
            account_level=True,
        )
        tenure = self.ysmay.sheet_data.roster_entry.current_tenure
        corins = self.corin.sheet_data.roster_entry.current_tenure

        # Corin is taken like any stranger, and the row does nothing while the block stands.
        for name in ("Bram", "Corin"):
            told = strip_ansi(self.telnet(self.ysmay, f"friend {name}"))
            self.assertIn(f"You added {name} as a friend", told)
        self.assertTrue(Friendship.objects.filter(friend_tenure=corins).exists())
        self.assertFalse(is_friend(owner_tenure=tenure, friend_tenure=corins))
        self.assertEqual(friender_accounts(corins, self.corin.sheet_data.primary_persona), [])

    def test_blocking_the_player_widens_a_block_on_one_face(self) -> None:
        for account_level in (False, True):
            block = create_block(
                blocker_account=self.account_of(self.ysmay),
                blocker_persona=self.ysmay.sheet_data.primary_persona,
                blocked_persona=self.hobb.sheet_data.primary_persona,
                reason="Threats.",
                account_level=account_level,
            )
            self.assertEqual(block.account_level, account_level)
        self.assertNotIn("Corin", self.listings(self.ysmay)[0])

    def test_a_mute_leaves_his_other_character_alone(self) -> None:
        set_mute(
            owner=self.account_of(self.ysmay).player_data,
            muted_persona=self.hobb.sheet_data.primary_persona,
        )
        self.telnet(self.corin, "ooc back in five")
        self.assertTold(self.ysmay, "<OOC> Corin says: back in five")
        for sheet in (self.hobb.sheet_data, self.corin.sheet_data):
            JournalEntryFactory(author=sheet, is_public=True)

        entries = self.api(self.account_of(self.ysmay)).get("/api/journals/entries/").json()

        self.assertEqual([row["author_name"] for row in entries["results"]], ["Corin"])


class TurningDownTheNoise(JourneyCase):
    """Ysmay mutes Hobb: his OOC lines skip her, his poses lose their text in her feed."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.lantern)
        self.watch(self.ysmay, self.bram)

    def feed_for(self, viewer, scene) -> list[tuple[str, bool]]:
        response = self.api(self.account_of(viewer)).get(f"/api/interactions/?scene={scene.pk}")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        rows = data["results"] if isinstance(data, dict) else data
        return sorted((row["persona"]["name"], row["is_muted"]) for row in rows)

    def test_a_mute_quiets_him_for_her_alone(self) -> None:
        self.assertIn("mute <target> [=<ic||ooc||both>]", self.telnet(self.ysmay, "mute"))
        self.assertIn("Muted Hobb (IC/OOC).", self.telnet(self.ysmay, "mute Hobb"))
        mute = Mute.objects.get(owner__account=self.ysmay.db_account)
        self.assertEqual((mute.mute_ic, mute.mute_ooc), (True, True))
        self.assertIn("Muted:\n  Hobb", strip_ansi(self.telnet(self.ysmay, "block list")))

        self.telnet(self.hobb, "ooc Anyone about?")
        self.assertTold(self.bram, "<OOC> Hobb says: Anyone about?")
        self.assertNotTold(self.ysmay, "Anyone about?")

        self.telnet(self.bram, "scene start")
        scene = active_scene(self.lantern)
        self.telnet(self.hobb, "pose looms.")
        self.telnet(self.bram, "pose nods.")
        self.assertEqual(self.feed_for(self.ysmay, scene), [("Bram", False), ("Hobb", True)])
        self.assertEqual(self.feed_for(self.bram, scene), [("Bram", False), ("Hobb", False)])

        self.assertIn("Unmuted Hobb.", self.telnet(self.ysmay, "mute lift Hobb"))
        self.assertFalse(Mute.objects.filter(owner__account=self.ysmay.db_account).exists())
        self.telnet(self.hobb, "ooc Still here.")
        self.assertTold(self.ysmay, "<OOC> Hobb says: Still here.")

    def test_a_mute_can_be_narrowed_to_one_kind_of_line(self) -> None:
        self.assertIn("Muted Hobb (OOC).", self.telnet(self.ysmay, "mute Hobb=ooc"))
        mute = Mute.objects.get(owner__account=self.ysmay.db_account)
        self.assertEqual((mute.mute_ic, mute.mute_ooc), (False, True))
        self.assertIn("Muted Hobb (IC).", self.telnet(self.ysmay, "mute Hobb=ic"))
        mute = Mute.objects.get(owner__account=self.ysmay.db_account)
        self.assertEqual((mute.mute_ic, mute.mute_ooc), (True, False))
        self.assertIn("'Nobody' not found.", self.telnet(self.ysmay, "mute Nobody"))

    @tag("regression")
    def test_a_mute_keeps_his_words_from_her_telnet_screen(self) -> None:
        """Regression for #6284. Only the browser hid them: telnet printed every line."""
        for player in (self.ysmay, self.bram):
            self.connect_telnet(player)
        self.telnet(self.bram, "scene start")
        self.telnet(self.ysmay, "mute Hobb=ic")
        lines = {
            "pose looms by the hearth.": "looms by the hearth",
            "say The ale is sour.": "The ale is sour",
            "mutter Bram=The cellar is open.": "cellar",
        }
        for typed, words in lines.items():
            self.telnet(self.hobb, typed)
            self.assertTold(self.bram, words)
            self.assertNotTold(self.ysmay, words)
        # A line at a place reaches the rest of the room by a second send.
        hearth = PlaceFactory(room=get_room_profile(self.lantern), name="The Hearth")
        self.assertIn("You join The Hearth.", self.telnet(self.hobb, "places join The Hearth"))
        for mode, words in (("pose", "stirs the embers."), ("emit", "Sparks leap up.")):
            self.web(self.hobb, mode, text=words, place=hearth.pk)
            self.assertTold(self.bram, words)
            self.assertNotTold(self.ysmay, words)
        self.telnet(self.ysmay, "mute lift Hobb")
        self.telnet(self.hobb, "pose nods to the room.")
        self.assertTold(self.ysmay, "nods to the room")


class TakingTheFloor(JourneyCase):
    """Ysmay opens a speaker queue in the Lantern; Hobb and Bram line up for their turns."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.lantern)

    def test_the_floor_passes_in_order(self) -> None:
        self.assertIn(
            "There is no active speaker queue here.",
            self.telnet(self.hobb, "queue"),
        )
        self.assertIn(
            "That cannot be done now. No speaker queue is open here.",
            self.telnet(self.hobb, "queue join"),
        )
        self.assertIn("A speaker queue is now open.", self.telnet(self.ysmay, "queue open"))
        self.assertIn("A speaker queue is already open here.", self.telnet(self.hobb, "queue open"))
        self.assertIn(
            "The speaker queue is open but empty.",
            self.telnet(self.ysmay, "queue status"),
        )

        self.assertIn("You are now in line at position 1.", self.telnet(self.hobb, "queue join"))
        self.assertIn("You are already in line.", self.telnet(self.hobb, "queue join"))
        self.assertIn("You are now in line at position 2.", self.telnet(self.bram, "queue join"))
        told = self.telnet(self.ysmay, "queue")
        self.assertIn("Speaker queue:\n > Hobb\n  2. Bram", told)

        told = self.telnet(self.bram, "queue next")
        self.assertIn("You are not able to do that.", told)
        self.assertIn("The queue advances. Bram is now up.", self.telnet(self.hobb, "queue next"))
        self.assertIn(
            "That cannot be done now. You are not in the speaker queue.",
            self.telnet(self.hobb, "queue leave"),
        )

        self.assertIn("You are now in line at position 2.", self.telnet(self.hobb, "queue join"))
        self.assertIn(
            "Bram is skipped. Hobb is now up.", self.telnet(self.ysmay, "queue skip Bram")
        )
        self.assertIn("queue skip <speaker>", self.telnet(self.ysmay, "queue skip"))
        self.assertIn("'Nobody' not found.", self.telnet(self.ysmay, "queue skip Nobody"))
        self.assertIn("You leave the speaker queue.", self.telnet(self.hobb, "queue leave"))
        self.assertIn("The queue is now empty.", self.telnet(self.ysmay, "queue next"))

        self.assertIn("You are not able to do that.", self.telnet(self.hobb, "queue close"))
        self.assertIn("The speaker queue is now closed.", self.telnet(self.ysmay, "queue close"))
        self.assertIn("queue skip <speaker>", self.telnet(self.ysmay, "queue dance"))

    def test_the_web_opens_and_joins_the_same_queue(self) -> None:
        result = self.web(self.ysmay, "open_speaker_queue")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, "A speaker queue is now open.")
        result = self.web(self.hobb, "join_speaker_queue")
        self.assertEqual(result.detail.message, "You are now in line at position 1.")
        self.assertIn("Speaker queue:\n > Hobb", self.telnet(self.bram, "queue"))

    @tag("regression")
    def test_a_scene_page_reads_the_line_and_the_room_hears_of_it(self) -> None:
        """Regression for #6129. The line, a refusal's words and the room again; a turn kept."""
        box = self.mailbox(self.hobb)
        self.connect_telnet(self.hobb)
        listed = f"/api/speaker-queues/?room={self.lantern.pk}"
        here = {"room_id": self.lantern.pk}
        clients = {}
        for person in (self.ysmay, self.hobb):
            clients[person] = APIClient(headers={ACTING_CHARACTER_HEADER: str(person.pk)})
            clients[person].force_authenticate(self.account_of(person))
        self.assertEqual(clients[self.hobb].get(listed).json(), [])

        box.calls.clear()
        with patch.object(type(self.hobb), "has_account", True):
            opened = clients[self.ysmay].post("/api/speaker-queues/open/", here, format="json")
        self.assertEqual(opened.status_code, 201, opened.content)
        frames = [kwargs["room_state"] for _args, kwargs in box.calls if "room_state" in kwargs]
        self.assertEqual(frames[-1][1]["room"]["dbref"], f"#{self.lantern.pk}")
        [line] = clients[self.hobb].get(listed).json()
        self.assertEqual((line["opened_by_name"], line["entries"]), ("Ysmay", []))

        refused = clients[self.hobb].post("/api/speaker-queues/open/", here, format="json")
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.json()["detail"], "A speaker queue is already open here.")

        # Two people press Next for the same speaker: Bram keeps his turn.
        self.telnet(self.hobb, "queue join")
        self.telnet(self.bram, "queue join")
        queue = f"/api/speaker-queues/{line['id']}"
        [line] = clients[self.hobb].get(listed).json()
        speaking = {"speaker_entry_id": line["entries"][0]["id"]}
        first = clients[self.hobb].post(f"{queue}/advance/", speaking, format="json")
        self.assertEqual([row["persona_name"] for row in first.json()["entries"]], ["Bram"])
        second = clients[self.ysmay].post(f"{queue}/advance/", speaking, format="json")
        self.assertEqual(second.json()["detail"], "That speaker is already done.")
        self.assertIn(" > Bram", self.telnet(self.ysmay, "queue"))

        # From another room the page may show the line, and changes nothing in either room.
        self.hobb.move_to(self.make_room("The Yard"), quiet=True)
        for url, body in ((f"{queue}/join/", {}), ("/api/speaker-queues/open/", here)):
            refused = clients[self.hobb].post(url, body, format="json")
            self.assertEqual(refused.json(), {"detail": "You are not in that room."}, url)
        self.assertIn("There is no active speaker queue here.", self.telnet(self.hobb, "queue"))


class NarratingInPrivate(JourneyCase):
    """Ravenna, an approved GM, narrates to two players without the third hearing."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ravenna = self.make_player("Ravenna", room=self.lantern)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.lantern)
        self.watch(self.ysmay, self.hobb, self.bram)
        self.telnet(self.ravenna, "scene start")
        self.scene = active_scene(self.lantern)

    def feed_for(self, viewer) -> list[str]:
        response = self.api(self.account_of(viewer)).get(
            f"/api/interactions/?scene={self.scene.pk}"
        )
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        rows = data["results"] if isinstance(data, dict) else data
        return [row["content"] for row in rows]

    def test_only_the_named_players_hear_the_narration(self) -> None:
        self.assertIn(
            "GM trust required.", self.telnet(self.ysmay, "pemit Hobb=The shadows lengthen.")
        )
        GMProfileFactory(account=self.ravenna.db_account)

        self.assertIn(
            "pemit [prompt=<number>] <receivers>=<text>", self.telnet(self.ravenna, "pemit Hobb")
        )
        self.assertIn("'Nobody' not found.", self.telnet(self.ravenna, "pemit Nobody=Boo."))

        told = self.telnet(
            self.ravenna, "pemit Ysmay,Hobb=A cold draft finds the back of your neck."
        )
        self.assertIn("You narrate to Ysmay, Hobb: A cold draft finds the back of your neck.", told)
        self.assertTold(self.ysmay, "A cold draft finds the back of your neck.")
        self.assertTold(self.hobb, "A cold draft finds the back of your neck.")
        self.assertNotTold(self.bram, "A cold draft")

        self.assertIn("A cold draft finds the back of your neck.", self.feed_for(self.hobb))
        self.assertNotIn("A cold draft finds the back of your neck.", self.feed_for(self.bram))


# A roll of 95 lands in the top band of every chart CheckSystemSetupFactory builds.
ROLL_WELL = patch("world.checks.services.random.randint", return_value=95)


class KeepingAFriendsList(JourneyCase):
    """Ysmay keeps an out-of-character friends list, one character at a time or all at once."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)

    def friends_of(self, character) -> int:
        return Friendship.objects.filter(
            friender_tenure__roster_entry__character_sheet__character=character
        ).count()

    def test_a_friend_is_added_listed_and_removed(self) -> None:
        self.assertIn(
            "+friend[/all] <target>",
            self.telnet(self.ysmay, "friend"),
        )
        self.assertIn(
            "This character has no friends listed.", strip_ansi(self.telnet(self.ysmay, "friends"))
        )
        self.assertIn(
            "You added Hobb as a friend (from this character).",
            self.telnet(self.ysmay, "friend Hobb"),
        )
        self.assertEqual(self.friends_of(self.ysmay), 1)
        self.assertIn(
            "Friends (this character): Hobb", strip_ansi(self.telnet(self.ysmay, "friends"))
        )
        # The keyed spellings (`+friends`, `+unfriend`) are the same lines.
        self.assertIn(
            "Friends (this character): Hobb", strip_ansi(self.telnet(self.ysmay, "+friends"))
        )
        self.assertIn(
            "You removed Hobb as a friend (from this character).",
            self.telnet(self.ysmay, "+unfriend Hobb"),
        )
        self.assertEqual(self.friends_of(self.ysmay), 0)
        self.assertIn("+unfriend <friend>", self.telnet(self.ysmay, "unfriend"))
        self.assertIn("'Nobody' not found.", self.telnet(self.ysmay, "friend Nobody"))
        self.assertIn(
            "All your characters now count Hobb as a friend.",
            self.telnet(self.ysmay, "friend/all Hobb"),
        )
        self.assertEqual(self.friends_of(self.ysmay), 1)

    def test_the_one_who_keeps_the_list_is_told_when_her_friend_comes_and_goes(self) -> None:
        self.telnet(self.ysmay, "friend Hobb")
        ysmays, hobbs = self.account_of(self.ysmay), self.account_of(self.hobb)
        self.watch(ysmays, hobbs)

        self.hobb.at_post_unpuppet(account=hobbs)
        self.assertTold(ysmays, "Hobb has gone offline.")
        self.hobb.at_post_puppet()
        self.assertTold(ysmays, "Hobb has come online.")

        self.ysmay.at_post_unpuppet(account=ysmays)
        self.ysmay.at_post_puppet()
        self.assertNotIn("[Friends]", self.said(hobbs))

    def test_someone_she_has_blocked_cannot_be_her_friend(self) -> None:
        self.telnet(self.ysmay, "block/confirm Hobb=He will not take no for an answer.")
        refusal = "That character is not available to add as a friend right now."
        told = self.telnet(self.ysmay, "friend Hobb")
        self.assertIn(refusal, told)
        self.assertNotIn("block", told.lower())
        self.assertIn(refusal, self.telnet(self.ysmay, "friend/all Hobb"))
        self.assertEqual(Friendship.objects.count(), 0)


class PressingSomeoneInAScene(JourneyCase):
    """Ysmay moves to intimidate Hobb in a scene; the game waits on his answer."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.lantern)
        self.menace = SocialConsentCategoryFactory(key="menace", name="Menace")
        ActionTemplateFactory(
            name="Intimidate",
            category="social",
            target_type=ActionTargetType.SINGLE,
            check_type=CheckTypeFactory(name="Intimidation"),
            consent_category=self.menace,
        )
        self.telnet(self.ysmay, "scene start")
        self.watch(self.hobb)

    def pending_for(self, character) -> list[SceneActionRequest]:
        return list(
            SceneActionRequest.objects.filter(
                target_persona=character.sheet_data.primary_persona,
                status=ActionRequestStatus.PENDING,
            ).order_by("pk")
        )

    def test_a_threat_waits_on_its_target(self) -> None:
        self.assertIn("intimidate <target> [aim=<aim>]", self.telnet(self.ysmay, "intimidate"))
        self.assertIn("'Nobody' not found.", self.telnet(self.ysmay, "intimidate Nobody"))
        # A word that only ends in "aim" is no aim clause, so the whole word is looked for.
        self.assertIn("'Claim=x' not found.", self.telnet(self.ysmay, "intimidate Claim=x"))
        self.assertEqual(self.pending_for(self.hobb), [])
        self.assertIn("You have no pending action to respond to.", self.telnet(self.hobb, "deny"))

        told = self.telnet(self.ysmay, "intimidate Hobb")
        (request,) = self.pending_for(self.hobb)
        self.assertIn(
            f"You try to intimidate Hobb. Awaiting their response (request #{request.pk}).", told
        )
        self.assertEqual(request.initiator_persona, self.ysmay.sheet_data.primary_persona)
        self.assertEqual(request.action_key, "intimidate")
        self.assertIn("You deny the action against you.", self.telnet(self.hobb, "deny"))
        self.assertEqual(
            SceneActionRequest.objects.get(pk=request.pk).status, ActionRequestStatus.DENIED
        )

        self.telnet(self.ysmay, "intimidate Hobb")
        (request,) = self.pending_for(self.hobb)
        with ROLL_WELL:
            told = self.telnet(self.hobb, "accept")
        self.assertIn("You accept the action against you.", told)
        self.assertNotEqual(
            SceneActionRequest.objects.get(pk=request.pk).status, ActionRequestStatus.PENDING
        )
        self.assertEqual(self.pending_for(self.hobb), [])

    def test_an_answer_names_its_request_and_may_bar_the_asker(self) -> None:
        self.telnet(self.ysmay, "intimidate Hobb")
        self.telnet(self.bram, "intimidate Hobb")
        first, second = self.pending_for(self.hobb)
        with ROLL_WELL:
            self.assertIn(
                "You accept the action against you.",
                self.telnet(self.hobb, f"accept/hard {first.pk}"),
            )
        self.assertEqual(
            SceneActionRequest.objects.get(pk=second.pk).status, ActionRequestStatus.PENDING
        )
        # A deny with a blacklist bars the asker only once Hobb's rule for the category
        # reads all-but-blacklist; under the default ("everyone") the entry is written and
        # bars nobody, though the reply says otherwise (recorded on #3657).
        self.assertIn(
            "Menace set to all-but-blacklist.",
            self.telnet(self.hobb, "consent category menace=blacklist"),
        )
        told = self.telnet(self.hobb, "deny/blacklist")
        self.assertIn("You deny the action against you.", told)
        self.assertIn("They can no longer target you with actions of this kind.", told)
        self.assertEqual(
            SceneActionRequest.objects.get(pk=second.pk).status, ActionRequestStatus.DENIED
        )
        # The entry is on Hobb's list, keyed by the two players' tenures. It keeps Bram off
        # the web's target picker for this category; the typed verb opens a request all the
        # same, since create_action_request consults no consent rule (recorded on #3657).
        self.assertTrue(
            SocialConsentBlacklist.objects.filter(
                owner_tenure=self.hobb.sheet_data.roster_entry.current_tenure,
                blocked_tenure=self.bram.sheet_data.roster_entry.current_tenure,
                category=self.menace,
            ).exists()
        )

    def test_a_threat_needs_a_scene(self) -> None:
        yard = self.make_room("The Yard")
        tam = self.make_player("Tam", room=yard)
        self.make_player("Pim", room=yard)
        self.assertIn("You are not in an active scene.", self.telnet(tam, "intimidate Pim"))
        self.assertEqual(SceneActionRequest.objects.count(), 0)
