"""A player with two characters open acts as each one from its own tab (#5593).

One account plays Kestrel and Marlow, and Kestrel is its saved selection. Each browser tab
sends its own character in the ``X-Character-ID`` header. The ships page is the page the
player opens here, because each character owns one ship.

Expected values come from ADR-0302 ("two tabs reading as two characters get two answers
from one account", "falls back to the column when absent") and from the maintainer's ruling
on #5593 that a forged header must never act for a character the account does not play.
Who an account can act as is the Hall's rule (#2287): played now, on an active roster, and
not a dead character who has been released. A lent NPC is played by its borrower, and not by
its owner while it is lent (#4418). Staff act as the characters they play, like anyone else
(#5593, call 11 of the spec), and may still name any sheet on the anima ritual pages.
"""

from __future__ import annotations

from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework import status
from rest_framework.response import Response

from evennia_extensions.factories import AccountFactory, CharacterFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.roster.constants import NPCLoanStatus
from world.roster.factories import NPCLoanFactory, RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import SelectionError
from world.ships.factories import ShipDetailsFactory
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory

SHIPS_URL = "/api/ships/ships/"
JOURNALS_URL = "/api/journals/entries/"
RITUAL_PICKS_URL = "/api/magic/anima-ritual/resonances/"


class TwoTabsTwoCharactersJourney(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = cls.make_room("The Lantern")
        kestrel = cls.make_player("Kestrel", room=room)
        account = cls.account_of(kestrel)
        marlow = CharacterFactory(db_key="Marlow", location=room)
        marlow_sheet = CharacterSheetFactory(character=marlow)
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=marlow_sheet),
            player_data=account.player_data,
            end_date=None,
        )
        stranger = cls.make_player("Stranger", room=room)

        cls.account_pk = account.pk
        cls.kestrel_pk = kestrel.pk
        cls.marlow_pk = marlow.pk
        cls.stranger_pk = stranger.pk
        cls.kestrel_ship_pk = ShipDetailsFactory(
            building__owner_persona=kestrel.sheet_data.primary_persona
        ).pk
        cls.marlow_ship_pk = ShipDetailsFactory(
            building__owner_persona=marlow_sheet.primary_persona
        ).pk
        flush_cache()

    def ships_as(self, character_id: object | None, account: AccountDB | None = None) -> Response:
        """The ships page as one tab asks for it. ``None`` is a tab with no identity yet."""
        client = self.api(account or AccountDB.objects.get(pk=self.account_pk))
        if character_id is None:
            return client.get(SHIPS_URL)
        return client.get(SHIPS_URL, headers={"X-Character-ID": str(character_id)})

    def listed(self, response: Response) -> list[int]:
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return [row["id"] for row in response.data["results"]]

    def test_each_tab_lists_its_own_characters_ships(self) -> None:
        self.assertEqual(self.listed(self.ships_as(self.marlow_pk)), [self.marlow_ship_pk])
        self.assertEqual(self.listed(self.ships_as(self.kestrel_pk)), [self.kestrel_ship_pk])

    def test_a_tab_with_no_identity_acts_as_the_saved_selection(self) -> None:
        self.assertEqual(self.listed(self.ships_as(None)), [self.kestrel_ship_pk])

    def test_a_header_for_a_character_the_account_does_not_play_is_refused(self) -> None:
        unknown_pk = self.stranger_pk + 100_000
        for character_id in (self.stranger_pk, unknown_pk, "\u00b2", "abc"):
            with self.subTest(character_id=character_id):
                response = self.ships_as(character_id)
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(response.data["detail"], SelectionError.user_message)

    def test_a_journal_is_written_by_the_character_of_its_tab(self) -> None:
        """Kestrel is the saved selection, so the mistake would be her signing Marlow's page."""
        client = self.api(AccountDB.objects.get(pk=self.account_pk))
        written = client.post(
            JOURNALS_URL,
            {"title": "Word from the quay", "body": "The cog is loaded.", "is_public": False},
            format="json",
            headers={"X-Character-ID": str(self.marlow_pk)},
        )
        self.assertEqual(written.status_code, status.HTTP_201_CREATED, written.data)

        for character_id, titles in (
            (self.marlow_pk, ["Word from the quay"]),
            (self.kestrel_pk, []),
        ):
            with self.subTest(character_id=character_id):
                own = client.get(
                    f"{JOURNALS_URL}mine/", headers={"X-Character-ID": str(character_id)}
                )
                self.assertEqual(own.status_code, status.HTTP_200_OK)
                self.assertEqual([entry["title"] for entry in own.data["results"]], titles)

    def test_a_lent_character_acts_for_the_borrower_and_not_for_the_owner(self) -> None:
        owner = AccountDB.objects.get(pk=self.account_pk)
        borrower = AccountFactory()
        NPCLoanFactory(
            roster_entry=CharacterSheet.objects.get(pk=self.marlow_pk).roster_entry,
            borrower=borrower,
            offered_by=owner,
            status=NPCLoanStatus.ACTIVE,
        )

        self.assertEqual(
            self.listed(self.ships_as(self.marlow_pk, borrower)), [self.marlow_ship_pk]
        )
        refused = self.ships_as(self.marlow_pk, owner)
        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(refused.data["detail"], SelectionError.user_message)

    def test_staff_act_only_as_a_character_they_play(self) -> None:
        """Naming a sheet to look at is still open to staff; acting as its character is not."""
        staff = AccountFactory(is_staff=True)

        refused = self.ships_as(self.kestrel_pk, staff)
        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(refused.data["detail"], SelectionError.user_message)

        picks = self.api(staff).get(RITUAL_PICKS_URL, {"character_sheet": self.kestrel_pk})
        self.assertEqual(picks.status_code, status.HTTP_200_OK)

    def test_an_account_that_plays_nobody_gets_an_empty_list(self) -> None:
        """A new account has no character to act as: list pages load and are empty."""
        response = self.api(AccountFactory()).get(SHIPS_URL)

        self.assertEqual(self.listed(response), [])

    def test_a_released_dead_character_is_neither_offered_nor_accepted(self) -> None:
        """Marlow dies and is released. The account stops being offered her, so no tab sends
        her; a tab that still does is refused like any character the account cannot act as."""
        marlow_sheet = CharacterSheet.objects.get(pk=self.marlow_pk)
        # Set on the row, not through the factory: it reuses a row the sheet already has.
        vitals = CharacterVitalsFactory(character_sheet=marlow_sheet)
        vitals.life_state = CharacterLifeState.DEAD
        vitals.retired_at = timezone.now()
        vitals.save(update_fields=["life_state", "retired_at"])

        account = AccountDB.objects.get(pk=self.account_pk)
        offered = self.api(account).get("/api/user/").json()["available_characters"]

        self.assertEqual([character["id"] for character in offered], [self.kestrel_pk])
        refused = self.ships_as(self.marlow_pk)
        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(refused.data["detail"], SelectionError.user_message)

    def test_a_tab_with_no_identity_acts_as_nobody_once_the_saved_character_is_released(
        self,
    ) -> None:
        """The saved selection is Kestrel. She dies and is released, so a tab that names
        nobody has no character to act as: its list is empty, never a refusal."""
        kestrel_sheet = CharacterSheet.objects.get(pk=self.kestrel_pk)
        vitals = CharacterVitalsFactory(character_sheet=kestrel_sheet)
        vitals.life_state = CharacterLifeState.DEAD
        vitals.retired_at = timezone.now()
        vitals.save(update_fields=["life_state", "retired_at"])

        self.assertEqual(self.listed(self.ships_as(None)), [])
