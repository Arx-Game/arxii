"""Journeys for a roster character passing from the shelf to a player and on to the next.

Marisol waits on the Available shelf. Ysmay's player reads her page and applies, Wren
(staff) answers, and the character is played, given up, or handed back after a long
absence, and taken up again (#671, #2728, #3265, #3412, #3996). Players stay anonymous
throughout: a character's second player is only ever "2nd player of Marisol".
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import Mock, patch

from django.test import override_settings
from django.utils import timezone
import evennia
from evennia.accounts.models import AccountDB
from rest_framework.response import Response

from evennia_extensions.factories import AccountFactory, CharacterFactory, EmailAddressFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory, GenderFactory
from world.character_sheets.models import CharacterSheet
from world.character_sheets.types import LifecycleState
from world.covenants.constants import CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.roster.factories import (
    PlayerDataFactory,
    RosterApplicationFactory,
    RosterEntryFactory,
    RosterTenureFactory,
)
from world.roster.models import RosterApplication, RosterEntry, RosterTenure
from world.roster.models.choices import ActivityRequirement, CreationProvenance, RosterType
from world.roster.seeds import ensure_rosters
from world.roster.services.activity import sweep_activity_states
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.species.factories import SpeciesFactory

ENTRIES = "/api/roster/entries/"
MINE = f"{ENTRIES}mine/"
SELECT = f"{ENTRIES}select/"
QUEUE = "/api/roster/applications/"
WHY = "I would like to play this character because they seem interesting to me."


class RosterCase(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.shelves = ensure_rosters()
        self.wren = PlayerDataFactory(account__is_staff=True).account
        self.ysmay = self._player("ysmay")
        self.hobb = self._player("hobb")
        self.marisol = self._character("Marisol")

    def _player(self, username: str) -> AccountDB:
        """An account with its email verified, which applying needs."""
        account = AccountFactory(username=username)
        PlayerDataFactory(account=account)
        EmailAddressFactory(user=account, email=account.email, verified=True, primary=True)
        return account

    def _character(self, name: str, shelf: str = RosterType.AVAILABLE, **fields) -> RosterEntry:
        fields.setdefault("creation_provenance", CreationProvenance.STAFF)
        fields.setdefault("activity_requirement", ActivityRequirement.NONE)
        sheet = CharacterSheetFactory(character=CharacterFactory(db_key=name))
        return RosterEntryFactory(character_sheet=sheet, roster=self.shelves[shelf], **fields)

    def _apply(self, account: AccountDB, entry: RosterEntry, message: str = WHY) -> Response:
        return self.api(account).post(
            f"{ENTRIES}{entry.pk}/apply/", {"message": message}, format="json"
        )

    def _answer(self, action: str, notes: str = "") -> Response:
        """Wren answers the newest application."""
        newest = RosterApplication.objects.latest("pk")
        return self.api(self.wren).post(
            f"{QUEUE}{newest.pk}/review/",
            {"action": action, "review_notes": notes},
            format="json",
        )

    def _take_up(self, account: AccountDB, entry: RosterEntry) -> RosterTenure:
        applied = self._apply(account, entry)
        self.assertEqual(applied.status_code, 204, applied.content)
        answered = self._answer("approve")
        self.assertEqual(answered.status_code, 200, answered.content)
        return RosterTenure.objects.get(
            roster_entry=entry, player_data=account.player_data, end_date=None
        )

    def _give_up(self, account: AccountDB, entry: RosterEntry) -> Response:
        return self.api(account).post(f"{ENTRIES}{entry.pk}/give-up/")

    def _shelf(self, entry: RosterEntry) -> str:
        entry.refresh_from_db()
        return entry.roster.roster_type

    def _names(self, account: AccountDB) -> list[str]:
        return [row["name"] for row in self.api(account).get(MINE).json()]

    def _can_apply(self, account: AccountDB | None, entry: RosterEntry) -> bool:
        return self.api(account).get(f"{ENTRIES}{entry.pk}/").json()["can_apply"]


class ApplyingForACharacter(RosterCase):
    def test_who_may_apply_and_what_refuses_them(self) -> None:
        self.assertTrue(self._can_apply(self.ysmay, self.marisol))
        self.assertFalse(self._can_apply(None, self.marisol))
        self.assertIn(self._apply_signed_out().status_code, (401, 403))
        unverified = PlayerDataFactory().account
        refused = self._apply(unverified, self.marisol)
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(
            refused.json()["detail"], "Email verification required before applying for characters."
        )

        mine = self._character("Corin")
        self._take_up(self.ysmay, mine)
        theirs = self._character("Brannoc")
        self._take_up(self.hobb, theirs)
        closed = self._character("Aldous", RosterType.ACTIVE)
        self.assertEqual(self._apply(self.ysmay, self.marisol).status_code, 204)
        for entry, words in (
            (mine, "You are already playing this character"),
            (theirs, "Character is already being played"),
            (closed, "Player not allowed to apply to this roster type"),
            (self.marisol, "You already have a pending application for this character"),
        ):
            with self.subTest(refusal=words):
                refused = self._apply(self.ysmay, entry)
                self.assertEqual(refused.status_code, 400, refused.content)
                self.assertIn(words, refused.content.decode())
        self.assertFalse(self._can_apply(self.ysmay, theirs))
        pending = RosterApplication.objects.filter(status="pending")
        self.assertEqual([a.player_data.account for a in pending], [self.ysmay])

    def _apply_signed_out(self) -> Response:
        return self.api().post(f"{ENTRIES}{self.marisol.pk}/apply/", {"message": WHY})

    def test_staff_read_what_waits_and_what_stands_in_its_way(self) -> None:
        restricted = self._character("Isolde", RosterType.RESTRICTED)
        self._take_up(self.ysmay, self._character("Corin"))
        self._apply(self.ysmay, self.marisol)
        self._apply(self.hobb, restricted)
        staff = self.api(self.wren)

        # The oldest waits at the top, and Corin's, already approved, is not counted.
        self.assertEqual(staff.get(f"{QUEUE}pending-count/").json(), {"count": 2})
        rows = staff.get(QUEUE).json()["results"]
        self.assertEqual([row["character_name"] for row in rows], ["Marisol", "Isolde"])
        first = staff.get(f"{QUEUE}{rows[0]['id']}/").json()
        self.assertEqual((first["application_text"], first["status"]), (WHY, "pending"))
        self.assertEqual(
            first["policy_review_info"],
            {
                "basic_eligibility": "Passed",
                "policy_issues": [],
                "requires_staff_review": False,
                "auto_approvable": True,
                "player_current_characters": ["Corin"],
                "character_previous_players": 0,
            },
        )
        second = staff.get(f"{QUEUE}{rows[1]['id']}/").json()["policy_review_info"]
        self.assertEqual(
            second,
            {
                "basic_eligibility": "Passed",
                "policy_issues": [
                    {
                        "code": "restricted_requires_review",
                        "message": "Character requires special approval",
                    }
                ],
                "requires_staff_review": True,
                "auto_approvable": False,
                "player_current_characters": [],
                "character_previous_players": 0,
            },
        )

    def test_a_denial_keeps_its_reason_and_the_player_may_try_again(self) -> None:
        self._apply(self.hobb, self.marisol)
        self.assertEqual(self._answer("deny", "Not a fit.").status_code, 200)

        staff = self.api(self.wren)
        denied = staff.get(QUEUE, {"status": "denied"}).json()["results"]
        self.assertEqual([row["character_name"] for row in denied], ["Marisol"])
        # The queue opens on pending; the staff list's All asks for every one.
        self.assertEqual(staff.get(QUEUE).json()["results"], [])
        every = staff.get(QUEUE, {"all": "true"}).json()["results"]
        self.assertEqual([row["id"] for row in every], [denied[0]["id"]])
        read = staff.get(f"{QUEUE}{denied[0]['id']}/").json()
        self.assertEqual(read["review_notes"], "Not a fit.")
        answered = RosterApplication.objects.get()
        self.assertEqual(answered.reviewed_by.account, self.wren)
        self.assertIsNotNone(answered.reviewed_date)
        again = self._answer("approve")
        self.assertEqual(again.status_code, 400)
        self.assertIn("Application is already denied", again.content.decode())
        self.assertFalse(RosterTenure.objects.filter(roster_entry=self.marisol).exists())

        self.assertEqual(self._apply(self.hobb, self.marisol).status_code, 204)
        withdrawn = RosterApplication.objects.latest("pk")
        self.assertTrue(withdrawn.withdraw())
        withdrawn.refresh_from_db()
        self.assertEqual(withdrawn.status, "withdrawn")
        self.assertIsNotNone(withdrawn.reviewed_date)
        self.assertEqual(self._apply(self.hobb, self.marisol).status_code, 204)
        self.assertEqual(RosterApplication.objects.count(), 3)

    def test_an_answered_application_is_never_answered_again(self) -> None:
        """The review page refuses first, so the application itself is asked."""
        staff = self.wren.player_data
        for status in ("denied", "approved", "withdrawn"):
            entry = self._character(f"The {status} one")
            application = RosterApplicationFactory(character=entry.character_sheet, status=status)
            for answer in (
                lambda asked: asked.approve(staff),
                lambda asked: asked.deny(staff, "Reason"),
                lambda asked: asked.withdraw(),
            ):
                with self.subTest(status=status):
                    self.assertIs(answer(application), False)
                    application.refresh_from_db()
                    self.assertEqual(application.status, status)
            self.assertFalse(entry.tenures.exists())

    @override_settings(CHARACTER_SLOTS_BASELINE=1)
    def test_a_slot_filled_since_applying_stops_the_approval(self) -> None:
        """The application itself never counts against its own approval (#3996)."""
        self._apply(self.ysmay, self.marisol)
        taken = RosterTenureFactory(
            roster_entry=self._character("Corin"), player_data=self.ysmay.player_data
        )
        refused = self._answer("approve")
        self.assertEqual(refused.status_code, 400)
        self.assertIn("slots_full", refused.content.decode())
        self.assertEqual(self._names(self.ysmay), ["Corin"])
        self.assertEqual(RosterApplication.objects.get().status, "pending")

        taken.end_date = timezone.now()
        taken.save()
        self.assertEqual(self._answer("approve").status_code, 200)
        self.assertEqual(self._names(self.ysmay), ["Marisol"])

    def test_only_one_character_that_expects_activity(self) -> None:
        self._take_up(
            self.ysmay, self._character("Corin", activity_requirement=ActivityRequirement.HIGH)
        )
        busy = self._character("Isolde", activity_requirement=ActivityRequirement.LOW)
        refused = self._apply(self.ysmay, busy)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("activity_slot_full", refused.content.decode())
        self.assertIn("Corin", refused.content.decode())
        self.assertEqual(self._apply(self.ysmay, self.marisol).status_code, 204)


class PassingACharacterOn(RosterCase):
    def test_an_approval_seats_the_player(self) -> None:
        tenure = self._take_up(self.ysmay, self.marisol)
        self.assertEqual(tenure.display_name, "1st player of Marisol")
        self.assertEqual(tenure.approved_by.account, self.wren)
        application = RosterApplication.objects.get()
        self.assertEqual(
            (application.status, application.reviewed_by.account), ("approved", self.wren)
        )
        self.assertIsNotNone(application.reviewed_date)
        self.assertEqual(self._shelf(self.marisol), RosterType.ACTIVE)
        self.assertEqual(self._names(self.ysmay), ["Marisol"])

    def test_giving_a_character_up_puts_her_back_on_the_shelf(self) -> None:
        self.assertEqual(self._names(self.ysmay), [])
        tenure = self._take_up(self.ysmay, self.marisol)
        self._take_up(self.ysmay, self._character("Corin"))
        self.assertCountEqual(self._names(self.ysmay), ["Marisol", "Corin"])

        given_up = self._give_up(self.ysmay, self.marisol)
        self.assertEqual(given_up.status_code, 200)
        self.assertEqual(given_up.json()["roster_type"], RosterType.AVAILABLE)
        self.assertEqual(self._names(self.ysmay), ["Corin"])
        self.assertEqual(self._shelf(self.marisol), RosterType.AVAILABLE)
        # The tenure is ended, never deleted.
        tenure.refresh_from_db()
        self.assertIsNotNone(tenure.end_date)

    def test_the_next_player_is_only_the_next_number(self) -> None:
        first = self._take_up(self.ysmay, self.marisol)
        self._give_up(self.ysmay, self.marisol)
        self._apply(self.hobb, self.marisol)
        newest = RosterApplication.objects.latest("pk")
        read = self.api(self.wren).get(f"{QUEUE}{newest.pk}/").json()
        self.assertEqual(read["policy_review_info"]["character_previous_players"], 1)
        self._answer("approve")

        second = RosterTenure.objects.get(roster_entry=self.marisol, end_date=None)
        self.assertNotEqual(second.pk, first.pk)
        self.assertEqual(second.display_name, "2nd player of Marisol")
        self.assertEqual(self.marisol.tenures.count(), 2)
        self.assertEqual(self._names(self.hobb), ["Marisol"])
        self.assertEqual(self._names(self.ysmay), [])
        # She is held by the second player, not by whoever held her once.
        self.assertEqual(self._give_up(self.ysmay, self.marisol).status_code, 400)
        self.assertEqual(self._give_up(self.hobb, self.marisol).status_code, 200)

    def test_a_returning_player_keeps_their_number(self) -> None:
        """The same person, so still the first player."""
        first = self._take_up(self.ysmay, self.marisol)
        self._give_up(self.ysmay, self.marisol)
        returned = self._take_up(self.ysmay, self.marisol)
        self.assertEqual((returned.pk, returned.player_number), (first.pk, 1))
        self.assertEqual(self.marisol.tenures.count(), 1)

        self._give_up(self.ysmay, self.marisol)
        self._take_up(self.hobb, self.marisol)
        self._give_up(self.hobb, self.marisol)
        self.assertEqual(self._take_up(self.ysmay, self.marisol).player_number, 1)
        self.assertEqual(self.marisol.tenures.count(), 2)

    def test_a_character_in_the_world_cannot_be_given_up(self) -> None:
        self._take_up(self.ysmay, self.marisol)
        character = self.marisol.character_sheet.character
        evennia.SESSION_HANDLER[4242] = Mock(sessid=4242)
        self.addCleanup(evennia.SESSION_HANDLER.pop, 4242, None)
        with patch.object(character.sessions, "count", return_value=1):
            refused = self._give_up(self.ysmay, self.marisol)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("Leave the world as this character first.", refused.content.decode())
        self.assertEqual(self._names(self.ysmay), ["Marisol"])

    def test_a_long_absence_hands_a_roster_character_to_the_next_player(self) -> None:
        self.marisol.activity_requirement = ActivityRequirement.HIGH
        self.marisol.save(update_fields=["activity_requirement"])
        self._take_up(self.ysmay, self.marisol)
        self.ysmay.last_login = timezone.now() - timedelta(days=30)
        self.ysmay.save(update_fields=["last_login"])
        self.assertFalse(self._can_apply(self.hobb, self.marisol))

        self.assertEqual(sweep_activity_states()["released"], 1)

        self.assertEqual(self._names(self.ysmay), [])
        self.assertTrue(self._can_apply(self.hobb, self.marisol))
        free = CharacterSheet.objects.claimable().values_list("pk", flat=True)
        self.assertEqual(list(free), [self.marisol.character_sheet_id])
        self.assertEqual(self._take_up(self.hobb, self.marisol).player_number, 2)


class ChoosingWhoToPlay(RosterCase):
    """Choosing is not entering the world: nothing is puppeted (#3412)."""

    def setUp(self) -> None:
        super().setUp()
        self._take_up(self.ysmay, self.marisol)
        self.player = self.api(self.ysmay)

    def _select(self, body: dict) -> Response:
        return self.player.post(SELECT, body, format="json")

    def test_a_player_selects_a_character_they_hold(self) -> None:
        tenures = RosterTenure.objects.count()
        chosen = self._select({"entry_id": self.marisol.pk})
        self.assertEqual(chosen.status_code, 200)
        self.assertEqual(chosen.json()["selected_entry_id"], self.marisol.pk)
        entry = chosen.json()["selected_entry"]
        self.assertEqual((entry["id"], entry["name"]), (self.marisol.pk, "Marisol"))
        self.assertEqual(self._selected(), self.marisol.pk)

        self.assertEqual(entry["session_count"], 0)
        self.assertFalse(self.ysmay.sessions.all())
        self.marisol.refresh_from_db()
        self.assertIsNone(self.marisol.last_puppeted)
        self.assertEqual(RosterTenure.objects.count(), tenures)

    def test_nobody_selects_what_is_not_theirs(self) -> None:
        self._select({"entry_id": self.marisol.pk})
        theirs = self._character("Brannoc")
        self._take_up(self.hobb, theirs)
        unheld = self._character("Aldous")
        for body in ({"entry_id": theirs.pk}, {"entry_id": unheld.pk}, {"entry_id": 999999}, {}):
            with self.subTest(body=body):
                self.assertEqual(self._select(body).status_code, 400)
                self.assertEqual(self._selected(), self.marisol.pk)
        signed_out = self.api().post(SELECT, {"entry_id": self.marisol.pk}, format="json")
        self.assertIn(signed_out.status_code, (401, 403))

    def test_the_selection_can_always_be_cleared(self) -> None:
        nobody = {"selected_entry_id": None, "selected_entry": None}
        # With nothing chosen yet it is not an error.
        untouched = self._select({"entry_id": None})
        self.assertEqual((untouched.status_code, untouched.json()), (200, nobody))
        self._select({"entry_id": self.marisol.pk})
        self.assertEqual(self._selected(), self.marisol.pk)
        cleared = self._select({"entry_id": None})
        self.assertEqual((cleared.status_code, cleared.json()), (200, nobody))
        self.assertIsNone(self._selected())

    def _selected(self) -> int | None:
        return self.api(self.ysmay).get("/api/user/").json()["selected_entry_id"]

    def test_my_characters_say_who_they_are(self) -> None:
        sheet = self.marisol.character_sheet
        row = self.player.get(MINE).json()[0]
        self.assertEqual((row["id"], row["name"]), (self.marisol.pk, "Marisol"))
        self.assertEqual(row["character_id"], sheet.pk)
        self.assertEqual((row["character_type"], row["lifecycle_state"]), ("PC", "ALIVE"))
        own_face = sheet.primary_persona.pk
        self.assertEqual(
            (row["primary_persona_id"], row["active_persona_id"]), (own_face, own_face)
        )
        self.assertIsNone(row["profile_picture_url"])

    def test_my_characters_show_the_face_they_wear_and_what_befell_them(self) -> None:
        sheet = self.marisol.character_sheet
        own_face = sheet.primary_persona.pk
        mask = PersonaFactory(character_sheet=sheet, persona_type=PersonaType.ESTABLISHED)
        sheet.active_persona = mask
        sheet.lifecycle_state = LifecycleState.CAPTURED
        sheet.save(update_fields=["active_persona", "lifecycle_state"])
        row = self.player.get(MINE).json()[0]
        self.assertEqual((row["primary_persona_id"], row["active_persona_id"]), (own_face, mask.pk))
        self.assertEqual(row["lifecycle_state"], "CAPTURED")


class ReadingTheRoster(RosterCase):
    """What a visitor with no account can look through before applying."""

    def test_the_public_shelves_in_order(self) -> None:
        for place, shelf in enumerate((RosterType.AVAILABLE, RosterType.ACTIVE)):
            self.shelves[shelf].sort_order = place
            self.shelves[shelf].save(update_fields=["sort_order"])
        for shelf in (RosterType.INACTIVE, RosterType.RESTRICTED):
            self.shelves[shelf].sort_order = 5
            self.shelves[shelf].save(update_fields=["sort_order"])
        # A shelf that is public but not in use is not shown to anybody.
        self.shelves[RosterType.PENDING].is_public = True
        self.shelves[RosterType.PENDING].save(update_fields=["is_public"])

        def shelves(account=None) -> list[str]:
            return [row["name"] for row in self.api(account).get("/api/roster/rosters/").json()]

        # Ties read alphabetically; Frozen and NPC are not public.
        self.assertEqual(
            shelves(),
            [
                "Available Characters",
                "Active Characters",
                "Inactive Characters",
                "Restricted Characters",
            ],
        )
        self.assertEqual(set(shelves(self.wren)) - set(shelves()), {"Frozen Characters", "NPCs"})
        available = self.shelves[RosterType.AVAILABLE].pk
        self.assertEqual(self.api().get(f"/api/roster/rosters/{available}/").status_code, 200)

    def test_finding_a_character_by_name(self) -> None:
        brannoc = self._character("Brannoc")
        everybody = self.api().get(ENTRIES)
        self.assertEqual(everybody.status_code, 200)
        self.assertEqual(
            [row["id"] for row in everybody.json()["results"]], [brannoc.pk, self.marisol.pk]
        )
        found = self.api().get(ENTRIES, {"name": "mariso"}).json()
        self.assertEqual([row["id"] for row in found["results"]], [self.marisol.pk])

    def test_a_characters_page(self) -> None:
        sheet = self.marisol.character_sheet
        elves = SpeciesFactory(name="Elven")
        sheet.species = SpeciesFactory(name="Rexalfar", parent=elves)
        sheet.gender = GenderFactory(key="female", display_name="Female")
        sheet.matured_years, sheet.withered_years = 28, 2
        sheet.concept, sheet.vocation, sheet.social_rank = "Skilled diplomat", "Knight-Captain", 7
        sheet.background, sheet.quote = "Trained from a young age.", "Honor above all"
        sheet.save()
        display = sheet.character.item_data._get_display_data()
        display.longname = "Dame Marisol the Bold"
        display.permanent_description = "A stalwart knight."
        display.save()
        page = self.api().get(f"{ENTRIES}{self.marisol.pk}/").json()
        self.assertEqual(
            (page["fullname"], page["quote"], page["description"]),
            ("Dame Marisol the Bold", "Honor above all", "A stalwart knight."),
        )
        character = page["character"]
        expected = {
            "id": sheet.pk,
            "name": "Marisol",
            "age": 30,
            "gender": "Female",
            "concept": "Skilled diplomat",
            "family": "",
            "vocation": "Knight-Captain",
            "social_rank": 7,
            "background": "Trained from a young age.",
            "relationships": [],
            # Not on the page yet.
            "char_class": None,
            "level": None,
        }
        self.assertEqual({key: character[key] for key in expected}, expected)
        species = character["race"]["species"]
        self.assertEqual((species["name"], species["parent"]["name"]), ("Rexalfar", "Elven"))
        self.assertEqual(species["id"], sheet.species.pk)

    def test_the_page_of_a_character_staff_have_written_nothing_about(self) -> None:
        sheet = self.marisol.character_sheet
        sheet.concept = sheet.background = sheet.vocation = ""
        sheet.species = None
        sheet.save()

        def character() -> dict:
            return self.api().get(f"{ENTRIES}{self.marisol.pk}/").json()["character"]

        blank = {"concept": "", "background": "", "vocation": "", "family": "", "relationships": []}
        page = character()
        self.assertEqual({key: page[key] for key in blank}, blank)
        self.assertEqual(page["race"], {"species": None})
        # A people that is nobody's branch is named alone.
        sheet.species = SpeciesFactory(name="Elven")
        sheet.save()
        species = character()["race"]["species"]
        self.assertEqual(species["name"], "Elven")
        self.assertNotIn("parent", species)

    def test_the_page_names_the_covenant_the_character_is_sworn_to(self) -> None:
        """Only a lasting covenant, and only while sworn: a battle pact is not who they are."""
        sheet = self.marisol.character_sheet

        def covenant() -> dict | None:
            page = self.api().get(f"{ENTRIES}{self.marisol.pk}/")
            return page.json()["character"]["covenant"]

        self.assertIsNone(covenant())
        CharacterCovenantRoleFactory(
            character_sheet=sheet,
            covenant=CovenantFactory(covenant_type=CovenantType.BATTLE),
            covenant_role=CovenantRoleFactory(covenant_type=CovenantType.BATTLE),
        )
        self.assertIsNone(covenant())
        sworn = CharacterCovenantRoleFactory(character_sheet=sheet)
        self.assertEqual(
            covenant(),
            {
                "id": sworn.covenant.pk,
                "name": sworn.covenant.name,
                "role": sworn.covenant_role.name,
            },
        )
        sworn.left_at = timezone.now()
        sworn.save(update_fields=["left_at"])
        self.assertIsNone(covenant())
