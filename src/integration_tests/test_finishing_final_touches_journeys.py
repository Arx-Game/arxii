"""Journey: a player finishes Final Touches with likes, struggles and a goal, is approved,
and reads them on the new character's sheet (#5381).

Kathryn's player writes a like, two struggles and one goal on Final Touches and says who
may know each: the like is well known, one struggle is a rumor, the other struggle and the
goal are private. She submits, staff approve, and the character is hers. Her own sheet
then lists every entry with who can see it, her own endpoints list them for the sheet's
sections, and the rumor is among her secrets. Hobb, another player, reads the same sheet
and is sent the well known like and nothing else.

What is expected comes from the issue's rulings, never from the code's output: a draft's
entries become the character's at finalize (spec step 2, "Finish the draft. Expect the
goals, likes and struggles on the new character's sheet."); the player's own sheet shows
everything of theirs (owner ruling, "own sheet = everything but GM and staff notes");
"Private entries go to the player and staff. A rumor goes to those who learned its secret.
Only a well known entry is sent to everyone."; only active goals count toward the 30
points; a rumor's text names her and repeats the entry's own words.
"""

from __future__ import annotations

from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.character_creation.models import DraftApplication
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin

MINE = "/api/roster/entries/mine/"
QUIRKS = "/api/quirks/my-quirks/"
GOALS = "/api/goals/my-goals/"

PRIVATE = {"visibility": "private", "is_shareable": False, "public_reach": "", "secret_level": None}

# What the Final Touches page sends in its one save: the entries in the order written.
LIKE = {
    "kind": "like",
    "name": "Risking herself",
    "description": "An absolute daredevil who loves going all out.",
    "visibility": "public",
    "is_shareable": False,
    "public_reach": "well_known",
    "secret_level": None,
}
BAIT = {
    "kind": "struggle",
    "name": "Taking the bait",
    "description": "Challenge her and she will rise to it, whatever it costs.",
    "visibility": "public",
    "is_shareable": False,
    "public_reach": "rumor",
    "secret_level": 1,
}
WAITING = {
    "kind": "struggle",
    "name": "Being told to wait",
    "description": "",
    **PRIVATE,
}
TOURNEY = {
    "title": "Win the summer tourney",
    "description": "Before the court leaves for the coast.",
    "points": 10,
    **PRIVATE,
}


class FinishingFinalTouches(FinalizationTestMixin, JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.account = AccountFactory(username="kathryn_player")
        self.staff = AccountFactory(username="final_touches_staff", is_staff=True)
        self.hobb = self.make_player("Hobb", room=self.make_room("The Gilded Hart"))
        self._setup_finalization_base(self, prefix="Touches", height_min=700, height_max=800)
        # A level 1 rumor is seeded with gossip where the new character stands.
        self.area.default_starting_room = RoomProfileFactory()
        self.area.save()
        self.draft = self._create_base_draft(first_name="Kathryn")
        self.player = self.api(self.account)

    def _draft_url(self) -> str:
        return f"/api/character-creation/drafts/{self.draft.pk}/"

    def _approve(self) -> None:
        """She submits; staff take the application up and approve it."""
        submitted = self.player.post(f"{self._draft_url()}submit/")
        self.assertEqual(submitted.status_code, 201, submitted.content)
        application = DraftApplication.objects.get(draft=self.draft)
        staff = self.api(self.staff)
        claimed = staff.post(f"/api/character-creation/applications/{application.pk}/claim/")
        self.assertEqual(claimed.status_code, 200, claimed.content)
        approved = staff.post(f"/api/character-creation/applications/{application.pk}/approve/")
        self.assertEqual(approved.status_code, 200, approved.content)

    def _her_character_id(self) -> int:
        """The character the approval gave her, as the web learns it."""
        response = self.player.get(MINE)
        self.assertEqual(response.status_code, 200, response.content)
        (entry,) = response.json()
        self.assertTrue(entry["name"].startswith("Kathryn"), entry["name"])
        return entry["character_id"]

    def test_what_she_wrote_on_final_touches_is_on_her_sheet_once_she_is_approved(self) -> None:
        saved = self.player.patch(
            self._draft_url(),
            {"draft_data": {"quirks": [LIKE, BAIT, WAITING], "goals": [TOURNEY]}},
            format="json",
        )
        self.assertEqual(saved.status_code, 200, saved.content)
        draft = saved.json()
        self.assertEqual(
            [quirk["name"] for quirk in draft["draft_data"]["quirks"]],
            ["Risking herself", "Taking the bait", "Being told to wait"],
        )
        # The page counts her goals against the draft's own total: 30 with no card.
        self.assertEqual(draft["goal_points"]["total"], 30)

        self._approve()
        character_id = self._her_character_id()

        # Her own sheet: every entry, private ones included, each with who can see it.
        response = self.player.get(f"/api/character-sheets/{character_id}/")
        self.assertEqual(response.status_code, 200, response.content)
        sheet = response.json()
        self.assertEqual(
            [
                (
                    quirk["kind"],
                    quirk["name"],
                    quirk["status"],
                    quirk["visibility"],
                    quirk["public_reach"],
                    quirk["secret_level"],
                )
                for quirk in sheet["quirks"]
            ],
            [
                ("like", "Risking herself", "active", "public", "well_known", None),
                ("struggle", "Taking the bait", "active", "public", "rumor", 1),
                ("struggle", "Being told to wait", "active", "private", "", None),
            ],
        )
        self.assertEqual(
            [
                (goal["ordinal"], goal["title"], goal["points"], goal["status"], goal["visibility"])
                for goal in sheet["goals"]
            ],
            [(1, "Win the summer tourney", 10, "active", "private")],
        )
        # Her own page lists her entries itself, so the list for other readers is empty.
        self.assertEqual(sheet["known_for"], [])
        # The rumor is a secret about her: her name, then the entry's own words.
        self.assertIn(
            f"{sheet['identity']['name']}: Taking the bait. "
            "Challenge her and she will rise to it, whatever it costs.",
            [secret["content"] for secret in sheet["secrets"]],
        )

        # The sheet's sections read and write through her own endpoints, named by the
        # character in the header.
        headers = {"X-Character-ID": str(character_id)}
        quirks = self.player.get(QUIRKS, headers=headers)
        self.assertEqual(quirks.status_code, 200, quirks.content)
        self.assertEqual(
            [(quirk["kind"], quirk["name"]) for quirk in quirks.json()["quirks"]],
            [
                ("like", "Risking herself"),
                ("struggle", "Taking the bait"),
                ("struggle", "Being told to wait"),
            ],
        )
        goals = self.player.get(GOALS, headers=headers)
        self.assertEqual(goals.status_code, 200, goals.content)
        self.assertEqual(
            [(goal["title"], goal["description"]) for goal in goals.json()["goals"]],
            [("Win the summer tourney", "Before the court leaves for the coast.")],
        )
        self.assertEqual(
            (goals.json()["points_used"], goals.json()["points_total"]),
            (10, 30),
        )

        # Hobb reads the same sheet: the well known like, and nothing of the rest. He has
        # not learned the rumor, and the private struggle and the goal are hers alone.
        response = self.api(self.account_of(self.hobb)).get(
            f"/api/character-sheets/{character_id}/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        theirs = response.json()
        self.assertEqual(
            [(row["entry_kind"], row["name"], row["public_reach"]) for row in theirs["known_for"]],
            [("like", "Risking herself", "well_known")],
        )
        self.assertEqual(theirs["quirks"], [])
        self.assertEqual(theirs["goals"], [])
        self.assertEqual(theirs["secrets"], [])
