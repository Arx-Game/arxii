"""Journeys through likes, struggles and who can see them (#5381, rulings 9 to 21, call 94).

Kathryn writes what she likes and what rattles her, and says who may know. Hobb is the
other player: he reads her sheet, and learns a rumor about her the way any rumor is
learned, by listening at a social hub. Each journey sends what the web sends or types
what a player types, and asserts what was told and what the rows and the sheet hold.
"""

from __future__ import annotations

from django.test import override_settings, tag
from evennia.utils.ansi import strip_ansi

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.character_creation.factories import RealmFactory
from world.checks.test_helpers import force_check_outcome
from world.goals.models import CharacterGoal, GoalJournal
from world.quirks.constants import QuirkKind, QuirkStatus
from world.quirks.models import Quirk, QuirkJournalLink
from world.quirks.services import reveries_held
from world.secrets.constants import PLAYER_RUMOR_SEED_HEAT, SecretLevel, SecretProvenance
from world.secrets.models import Secret, SecretGossip, SecretKnowledge
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.social_checks import seed_social_check_content
from world.skills.factories import CharacterSpecializationValueFactory
from world.skills.models import Specialization
from world.societies.factories import SocietyFactory
from world.traits.factories import CheckOutcomeFactory

QUIRKS = "/api/quirks/my-quirks/"
QUIRK_JOURNALS = "/api/quirks/journals/"


@override_settings(SEED_SAMPLE_CONTENT=True)  # the Gossip check's content gates on it
class LikesStrugglesAndRumors(JourneyCase):
    """Kathryn and Hobb stand in the Bazaar, a social hub in a street of the Low Ward."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        seed_social_check_content()
        realm = RealmFactory()
        SocietyFactory(realm=realm)
        self.ward = AreaFactory(name="Low Ward", level=AreaLevel.WARD, realm=realm)
        street = AreaFactory(
            name="Bazaar Street", level=AreaLevel.NEIGHBORHOOD, parent=self.ward, realm=realm
        )
        self.bazaar = RoomProfileFactory(area=street, is_social_hub=True).objectdb
        self.kathryn = self.make_player("Kathryn", room=self.bazaar)
        self.hobb = self.make_player("Hobb", room=self.bazaar)
        self.wat = self.make_player("Wat", room=self.bazaar)
        gossip = Specialization.objects.get(name="Gossip", parent_skill__name="Persuasion")
        CharacterSpecializationValueFactory(
            character=self.hobb.sheet_data, specialization=gossip, value=10
        )
        self.heard = CheckOutcomeFactory(name="gossip heard", success_level=2)
        self.name = self.kathryn.sheet_data.primary_persona.name

    # -- what the web sends ----------------------------------------------------

    def _as_kathryn(self, method: str, url: str = QUIRKS, **data: object):
        client = self.api(self.account_of(self.kathryn))
        send = getattr(client, method)
        # The sheet page names the character the entries are about.
        url = f"{url}{'&' if '?' in url else '?'}character_sheet={self.kathryn.pk}"
        if method in {"get", "delete"}:
            return send(url)
        return send(url, data, format="json")

    def _sheet(self, viewer) -> dict:
        response = self.api(self.account_of(viewer)).get(
            f"/api/character-sheets/{self.kathryn.pk}/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.data

    def _known_for(self, viewer) -> list[tuple[str, str, str]]:
        return [
            (row["entry_kind"], row["name"], row["public_reach"])
            for row in self._sheet(viewer)["known_for"]
        ]

    def test_a_like_and_a_struggle_are_written_and_one_is_made_a_rumor(self) -> None:
        like = self._as_kathryn(
            "post", kind="like", name="Being admired", description="A room that turns to look."
        )
        self.assertEqual(like.status_code, 201, like.data)
        struggle = self._as_kathryn(
            "post", kind="struggle", name="Taking the bait", description="She never refuses a dare."
        )
        self.assertEqual(struggle.status_code, 201, struggle.data)
        self.assertEqual(
            (struggle.data["visibility"], struggle.data["public_reach"], struggle.data["status"]),
            ("private", "", "active"),
        )
        self.assertFalse(Secret.objects.filter(subject_sheet=self.kathryn.sheet_data).exists())

        # Nobody else is sent a private entry, and she reads both.
        self.assertEqual(self._known_for(self.hobb), [])
        self.assertEqual(self._sheet(self.hobb)["quirks"], [])
        self.assertEqual(
            [(q["kind"], q["name"], q["visibility"]) for q in self._sheet(self.kathryn)["quirks"]],
            # Likes first, then struggles (``CharacterSheet.quirk_rows``).
            [("like", "Being admired", "private"), ("struggle", "Taking the bait", "private")],
        )

        # She makes the struggle a rumor and names no level: it is Uncommon Knowledge.
        rumor = self._as_kathryn(
            "patch",
            f"{QUIRKS}{struggle.data['id']}/",
            visibility="public",
            public_reach="rumor",
        )
        self.assertEqual(rumor.status_code, 200, rumor.data)
        self.assertEqual(
            (rumor.data["visibility"], rumor.data["public_reach"], rumor.data["secret_level"]),
            ("public", "rumor", SecretLevel.UNCOMMON_KNOWLEDGE),
        )
        secret = Secret.objects.get(subject_sheet=self.kathryn.sheet_data)
        self.assertEqual(
            (secret.level, secret.provenance, secret.content),
            (
                SecretLevel.UNCOMMON_KNOWLEDGE,
                SecretProvenance.PERSONAL_ENTRY,
                f"{self.name}: Taking the bait. She never refuses a dare.",
            ),
        )
        # Heard from the first day: seeded at her street, and its heat carries it to the ward.
        row = SecretGossip.objects.get(secret=secret)
        self.assertEqual((row.area, row.heat), (self.ward, PLAYER_RUMOR_SEED_HEAT))
        # The rumor is one of her own secrets on her sheet, and still not Hobb's to read.
        self.assertIn(secret.content, [s["content"] for s in self._sheet(self.kathryn)["secrets"]])
        self.assertEqual(self._known_for(self.hobb), [])

        # The like is made well known, and now everyone reads it on her sheet.
        known = self._as_kathryn(
            "patch", f"{QUIRKS}{like.data['id']}/", visibility="public", public_reach="well_known"
        )
        self.assertEqual(known.status_code, 200, known.data)
        for viewer in (self.hobb, self.wat):
            self.assertEqual(self._known_for(viewer), [("like", "Being admired", "well_known")])
        # Her own sheet keeps the full lists and sends her no "known for".
        self.assertEqual(self._known_for(self.kathryn), [])

        # Hidden, it is nobody else's to read; deleted, it is gone.
        self._as_kathryn("patch", f"{QUIRKS}{like.data['id']}/", status="hidden")
        self.assertEqual(self._known_for(self.hobb), [])
        deleted = self._as_kathryn("delete", f"{QUIRKS}{like.data['id']}/")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(
            list(
                Quirk.objects.filter(character=self.kathryn.sheet_data).values_list("kind", "name")
            ),
            [(QuirkKind.STRUGGLE, "Taking the bait")],
        )

        listed = self._as_kathryn("get")
        self.assertEqual([q["name"] for q in listed.data["quirks"]], ["Taking the bait"])

        refused = self._as_kathryn("post", kind="like", name="Flattery", visibility="public")
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.data["detail"], "A public entry is a rumor or well known.")

    def test_another_character_learns_the_rumor_by_gossip_and_then_sees_it_on_the_sheet(
        self,
    ) -> None:
        self.assertIn(
            "Struggle added: Taking the bait.",
            self.telnet(
                self.kathryn,
                "struggle add name=Taking the bait description=She never refuses a dare.",
            ),
        )
        told = strip_ansi(self.telnet(self.kathryn, "struggle rumor 1"))
        self.assertIn("Struggle changed: Taking the bait.", told)
        secret = Secret.objects.get(subject_sheet=self.kathryn.sheet_data)
        self.assertEqual(self._known_for(self.hobb), [])

        # Hobb listens at the hub and overhears it, named and in her own words.
        with force_check_outcome(self.heard):
            overheard = strip_ansi(self.telnet(self.hobb, "gossip seek"))
        self.assertIn(
            f"You overhear a rumor: {self.name}: Taking the bait. She never refuses a dare.",
            overheard,
        )
        self.assertTrue(
            SecretKnowledge.objects.filter(
                roster_entry=self.hobb.sheet_data.roster_entry, secret=secret
            ).exists()
        )
        # Now it is on her sheet for him, and for nobody who has not learned it.
        self.assertEqual(self._known_for(self.hobb), [("struggle", "Taking the bait", "rumor")])
        self.assertEqual(self._known_for(self.wat), [])
        self.assertEqual(self._sheet(self.hobb)["quirks"], [])

        # She rewords it: the rumor follows, and he still knows it.
        self.telnet(self.kathryn, "struggle set 1 name=Rising to a dare")
        self.assertEqual(
            Secret.objects.get(pk=secret.pk).content,
            f"{self.name}: Rising to a dare. She never refuses a dare.",
        )
        self.assertEqual(self._known_for(self.hobb), [("struggle", "Rising to a dare", "rumor")])

        # She takes it back: private again, the secret is let go and he is sent nothing.
        self.telnet(self.kathryn, "struggle private 1")
        self.assertFalse(Secret.objects.filter(pk=secret.pk).exists())
        self.assertEqual(self._known_for(self.hobb), [])
        struggle = Quirk.objects.get(character=self.kathryn.sheet_data)
        self.assertEqual((struggle.visibility, struggle.rumor_secret_id), ("private", None))

    # -- what a player types ---------------------------------------------------

    def test_likes_and_struggles_are_kept_from_telnet(self) -> None:
        told = strip_ansi(self.telnet(self.kathryn, "quirk"))
        self.assertIn("Likes", told)
        self.assertIn("Struggles", told)
        self.assertEqual(told.count("None written."), 2)
        self.assertIn("Reveries held: 0 of 7.", told)

        self.assertIn(
            "Like added: Being admired.",
            self.telnet(
                self.kathryn, "like add name=Being admired description=A room that turns to look."
            ),
        )
        self.assertIn(
            "Struggle added: Flattery.",
            self.telnet(self.kathryn, "quirk add kind=struggle name=Flattery"),
        )
        told = strip_ansi(self.telnet(self.kathryn, "quirks"))
        self.assertIn("[like:1] Being admired", told)
        self.assertIn("A room that turns to look.", told)
        self.assertIn("[struggle:1] Flattery", told)
        # ``like`` lists the likes alone.
        told = strip_ansi(self.telnet(self.kathryn, "like"))
        self.assertIn("[like:1] Being admired", told)
        self.assertNotIn("Flattery", told)

        # Who can see each, and the list's mark for anything that is not private.
        self.telnet(self.kathryn, "like wellknown 1")
        self.telnet(self.kathryn, "quirk rumor struggle:1 level=3")
        told = strip_ansi(self.telnet(self.kathryn, "quirk"))
        self.assertIn("[like:1] Being admired (Well known)", told)
        self.assertIn("[struggle:1] Flattery (Rumor: Carefully Kept)", told)
        flattery = Quirk.objects.get(character=self.kathryn.sheet_data, kind=QuirkKind.STRUGGLE)
        self.assertEqual(
            Secret.objects.get(pk=flattery.rumor_secret_id).level, SecretLevel.CAREFULLY_KEPT
        )
        # Above level 1 a rumor is not gossiped.
        self.assertFalse(SecretGossip.objects.filter(secret_id=flattery.rumor_secret_id).exists())
        self.telnet(self.kathryn, "struggle/shareable private 1")
        self.assertIn(
            "[struggle:1] Flattery (Shareable)", strip_ansi(self.telnet(self.kathryn, "struggle"))
        )

        # Set aside, hidden and taken up again; a hidden quirk keeps its number.
        self.telnet(self.kathryn, "like inactive 1")
        self.assertIn(
            "[like:1] Being admired (Well known) (Inactive)",
            strip_ansi(self.telnet(self.kathryn, "like")),
        )
        self.telnet(self.kathryn, "like hide 1")
        self.assertNotIn("Being admired", strip_ansi(self.telnet(self.kathryn, "like")))
        self.assertIn(
            "[like:1] Being admired (Well known) (Hidden)",
            strip_ansi(self.telnet(self.kathryn, "like/all")),
        )
        self.telnet(self.kathryn, "like active 1")
        like = Quirk.objects.get(character=self.kathryn.sheet_data, kind=QuirkKind.LIKE)
        self.assertEqual(like.status, QuirkStatus.ACTIVE)

        self.assertIn("Like deleted: Being admired.", self.telnet(self.kathryn, "like drop 1"))
        self.assertFalse(Quirk.objects.filter(pk=like.pk).exists())

        # What she is told when a line cannot be read.
        self.assertIn("name is required.", self.telnet(self.kathryn, "like add"))
        self.assertIn(
            "'kind' must be one of: like, struggle.",
            self.telnet(self.kathryn, "quirk add name=Rest"),
        )
        self.assertIn("'9' not found.", self.telnet(self.kathryn, "struggle set 9 name=Rest"))
        self.assertIn("'Dancing' not found.", self.telnet(self.kathryn, "quirk rumor Dancing"))
        self.assertIn(
            "'level' must be a whole number from 1 to 4.",
            self.telnet(self.kathryn, "struggle rumor 1 level=9"),
        )
        self.assertIn(
            "'level' must be a whole number of 1 or more.",
            self.telnet(self.kathryn, "struggle rumor 1 level=deep"),
        )
        self.assertIn("quirk record <quirk>", self.telnet(self.kathryn, "quirk frobnicate"))

    def test_she_writes_about_a_like_and_a_struggle_as_she_would_a_goal(self) -> None:
        """Owner ruling 2026-12-06: a like or a struggle can be journaled about. One
        journal: the entries share the week's XP with goal entries and earn no reverie,
        an entry is about one thing, and a quirk with an entry on it is never deleted."""
        self.telnet(self.kathryn, "like add name=Being admired")
        self.telnet(self.kathryn, "struggle add name=Flattery")
        self.telnet(self.kathryn, "goal add title=Keep the favorites close points=10")
        like = Quirk.objects.get(character=self.kathryn.sheet_data, kind=QuirkKind.LIKE)
        struggle = Quirk.objects.get(character=self.kathryn.sheet_data, kind=QuirkKind.STRUGGLE)

        # From telnet, with the verb that writes a goal entry.
        self.assertIn(
            "You write about your like: A room that turned.",
            self.telnet(
                self.kathryn,
                "goal/public log like=1 title=A room that turned content=They all looked.",
            ),
        )
        entry = GoalJournal.objects.get(character=self.kathryn.sheet_data)
        self.assertEqual(
            (entry.goal_id, entry.content, entry.is_public, entry.xp_awarded),
            (None, "They all looked.", True, 1),
        )
        self.assertEqual(QuirkJournalLink.objects.get(journal=entry).quirk_id, like.pk)
        # Written progress on a goal earns a reverie; an entry about a quirk earns none.
        self.assertEqual(reveries_held(self.kathryn.sheet_data), 0)

        # From the web, about the struggle; then a goal entry, the week's third paid one.
        written = self._as_kathryn(
            "post",
            QUIRK_JOURNALS,
            quirk=struggle.pk,
            title="Won over again",
            content="He only had to say it nicely.",
        )
        self.assertEqual(written.status_code, 201, written.data)
        self.assertEqual(
            (written.data["quirk_name"], written.data["quirk_kind"], written.data["xp_awarded"]),
            ("Flattery", "struggle", 1),
        )
        self.assertIn(
            "You log progress: A step.",
            self.telnet(self.kathryn, "goal log goal=1 title=A step content=Tea with the queen."),
        )
        # One cap for the week across every entry: the fourth is recorded and pays nothing.
        self.telnet(self.kathryn, "goal log struggle=1 title=And again content=Twice in a day.")
        fourth = GoalJournal.objects.get(character=self.kathryn.sheet_data, title="And again")
        self.assertEqual(fourth.xp_awarded, 0)

        # The list of entries about quirks holds none about a goal.
        everything = self._as_kathryn("get", QUIRK_JOURNALS)
        self.assertEqual(
            [row["title"] for row in everything.data["results"]],
            ["And again", "Won over again", "A room that turned"],
        )
        # She reads the entries under each quirk.
        about_struggle = self._as_kathryn("get", f"{QUIRK_JOURNALS}?quirk={struggle.pk}")
        self.assertEqual(
            [row["title"] for row in about_struggle.data["results"]],
            ["And again", "Won over again"],
        )
        likes = self._as_kathryn("get", f"{QUIRK_JOURNALS}?kind=like")
        self.assertEqual([row["title"] for row in likes.data["results"]], ["A room that turned"])

        # Who else reads one is the entry's own: Hobb reads the public entry, which names
        # no quirk, and none of the private ones.
        # His own public entry is not among hers.
        self.telnet(self.hobb, "goal/public log title=His own content=A quiet day.")
        self.assertTrue(GoalJournal.objects.get(title="His own").is_public)
        public = self.api(self.account_of(self.hobb)).get(
            f"/api/goals/journals/public/?character_id={self.kathryn.sheet_data.pk}"
        )
        self.assertEqual([row["title"] for row in public.data["results"]], ["A room that turned"])
        self.assertNotIn("quirk", public.data["results"][0])

        # A quirk with an entry about it is kept: it can be hidden, never dropped.
        self.assertIn(
            "It has a record and cannot be deleted. Make it inactive or hide it.",
            self.telnet(self.kathryn, "like drop 1"),
        )
        self.assertTrue(Quirk.objects.filter(pk=like.pk).exists())

        # What she is told when a line cannot be read.
        self.assertIn(
            "An entry is about one thing: a goal, a like or a struggle.",
            self.telnet(self.kathryn, "goal log goal=1 like=1 title=Both content=No."),
        )
        self.assertIn(
            "An entry is about one thing: a goal, a like or a struggle.",
            self.telnet(self.kathryn, "goal log like=1 struggle=1 title=Both content=No."),
        )
        self.assertIn(
            "'9' not found.",
            self.telnet(self.kathryn, "goal log like=9 title=Lost content=No."),
        )
        self.assertFalse(
            GoalJournal.objects.filter(character=self.kathryn.sheet_data, title="Both").exists()
        )

    def test_the_telnet_sheet_shows_her_own_entries_and_what_she_is_known_for(self) -> None:
        """Her ``sheet`` lists her likes, struggles and goals as their own commands do;
        another player reads ``sheet/known``, by the rule the web sheet's list follows."""
        self.telnet(
            self.kathryn, "like add name=Being admired description=A room that turns to look."
        )
        self.telnet(self.kathryn, "struggle add name=Taking the bait")
        self.telnet(self.kathryn, "struggle add name=Flattery")
        self.telnet(self.kathryn, "goal add title=Keep the favorites close points=10")
        self.telnet(self.kathryn, "like wellknown 1")
        self.telnet(self.kathryn, "struggle rumor 1")
        self.telnet(self.kathryn, "struggle hide 2")

        own = strip_ansi(self.telnet(self.kathryn, "sheet"))
        self.assertIn("[like:1] Being admired (Well known)", own)
        self.assertIn("A room that turns to look.", own)
        self.assertIn("[struggle:1] Taking the bait (Rumor: Uncommon Knowledge)", own)
        self.assertIn("[1] Keep the favorites close - 10 pts", own)
        # A hidden quirk stays off the sheet, as it stays off the plain list.
        self.assertNotIn("Flattery", own)
        self.assertNotIn("None written.", own)

        # Hobb is not shown her sheet. What she is known for is the well known like.
        self.assertIn(
            "You can only view character sheets for your own characters.",
            self.telnet(self.hobb, "sheet Kathryn"),
        )
        known = strip_ansi(self.telnet(self.hobb, "sheet/known Kathryn"))
        self.assertIn("Known for", known)
        self.assertIn("Like: Being admired", known)
        self.assertIn("A room that turns to look.", known)
        self.assertNotIn("Taking the bait", known)
        self.assertNotIn("Flattery", known)
        self.assertNotIn("Keep the favorites close", known)

        # He overhears the rumor: now it is in the list for him, and not for Wat.
        with force_check_outcome(self.heard):
            self.telnet(self.hobb, "gossip seek")
        known = strip_ansi(self.telnet(self.hobb, "sheet/known Kathryn"))
        self.assertIn("Struggle: Taking the bait (Rumor)", known)
        self.assertNotIn(
            "Taking the bait", strip_ansi(self.telnet(self.wat, "sheet/known Kathryn"))
        )

        # With nothing public she is known for nothing, and a sheet with no entry at
        # all prints no heading for them.
        self.telnet(self.kathryn, "like private 1")
        self.telnet(self.kathryn, "struggle private 1")
        self.assertIn(
            "Nothing you know of.", strip_ansi(self.telnet(self.hobb, "sheet/known Kathryn"))
        )
        hobbs_own = strip_ansi(self.telnet(self.hobb, "sheet"))
        self.assertNotIn("Likes", hobbs_own)
        self.assertNotIn("Goals", hobbs_own)

    @tag("regression")
    def test_what_she_is_known_for_is_not_read_through_a_mask(self) -> None:
        """Regression for #5381. ``sheet/known`` must not tie a face she shows to her likes.
        The mask's name, or another face's, lists nothing. Her real name is answered as when
        she is unmasked and elsewhere, with the list on her roster page, which a mask changes
        nothing on: a refusal would tell Hobb she is disguised (#5403, ADR-5403-F)."""
        on_her_page = [("like", "Being admired", "well_known")]
        self.telnet(self.kathryn, "like add name=Being admired")
        self.telnet(self.kathryn, "like wellknown 1")
        self.kathryn.move_to(self.make_room("The Docks"), quiet=True)
        elsewhere = strip_ansi(self.telnet(self.hobb, "sheet/known Kathryn"))
        self.assertIn("Like: Being admired", elsewhere)
        self.kathryn.move_to(self.bazaar, quiet=True)

        self.telnet(self.kathryn, "persona mask Stag Mask")
        self.assertEqual(strip_ansi(self.telnet(self.hobb, "sheet/known Kathryn")), elsewhere)
        known = strip_ansi(self.telnet(self.hobb, "sheet/known Stag Mask"))
        self.assertNotIn("Being admired", known)
        self.assertIn("Nothing you know of.", known)
        self.assertEqual(self._known_for(self.hobb), on_her_page)
        # She still reads her own list from behind the mask.
        self.assertIn("Like: Being admired", strip_ansi(self.telnet(self.kathryn, "sheet/known")))

        # A named face of her own hides the link as a mask does.
        self.telnet(self.kathryn, "persona create The Grey Lady")
        self.telnet(self.kathryn, "persona The Grey Lady")
        self.assertEqual(strip_ansi(self.telnet(self.hobb, "sheet/known Kathryn")), elsewhere)
        known = strip_ansi(self.telnet(self.hobb, "sheet/known The Grey Lady"))
        self.assertNotIn("Being admired", known)
        self.assertIn("Nothing you know of.", known)
        self.assertEqual(self._known_for(self.hobb), on_her_page)

        self.telnet(self.kathryn, f"persona {self.name}")
        self.assertEqual(strip_ansi(self.telnet(self.hobb, "sheet/known Kathryn")), elsewhere)
        self.assertEqual(self._known_for(self.hobb), on_her_page)

    def test_a_goal_is_made_a_rumor_and_well_known_from_telnet(self) -> None:
        self.telnet(self.kathryn, "goal add title=Keep the favorites close points=10")
        told = strip_ansi(self.telnet(self.kathryn, "goal rumor 1 level=2"))
        self.assertIn("[1] Keep the favorites close - 10 pts (Rumor: Whispers)", told)
        goal = CharacterGoal.objects.get(character=self.kathryn.sheet_data)
        secret = Secret.objects.get(pk=goal.rumor_secret_id)
        self.assertEqual(
            (secret.level, secret.content),
            (SecretLevel.WHISPERS, f"{self.name}: Keep the favorites close"),
        )
        self.assertEqual(self._known_for(self.hobb), [])

        told = strip_ansi(self.telnet(self.kathryn, "goal wellknown 1"))
        self.assertIn("[1] Keep the favorites close - 10 pts (Well known)", told)
        self.assertFalse(Secret.objects.filter(pk=secret.pk).exists())
        self.assertEqual(
            self._known_for(self.hobb), [("goal", "Keep the favorites close", "well_known")]
        )
        # Her own list of goals still goes to her alone.
        self.assertEqual(self._sheet(self.hobb)["goals"], [])
        self.assertEqual(len(self._sheet(self.kathryn)["goals"]), 1)

        # An edit that says nothing about who can see it keeps it well known.
        self.telnet(self.kathryn, "goal set 1 points=12")
        self.assertIn(
            "[1] Keep the favorites close - 12 pts (Well known)",
            strip_ansi(self.telnet(self.kathryn, "goal")),
        )
        told = strip_ansi(self.telnet(self.kathryn, "goal/shareable private 1"))
        self.assertIn("[1] Keep the favorites close - 12 pts (Shareable)", told)
        self.assertEqual(self._known_for(self.hobb), [])
        self.assertIn("goal rumor <goal>", self.telnet(self.kathryn, "goal rumor"))
