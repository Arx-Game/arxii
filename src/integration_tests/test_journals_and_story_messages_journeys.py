"""Two writers, a reader and somebody who is muted, around one journal entry (#5796).

Ysmay writes, Hobb praises and Cass reads. Dov also answers, and Ysmay mutes them. Every
step goes through the requests the Reading Room sends or the line a player types, and the
page is opened again in the same process, which is where a list kept on a shared entry goes
stale. Ysmay's player also plays Wren, who has story messages of their own.

Expected values come from #5796 and from the maintainer's rulings it rests on: a mute
changes only what the one who muted sees (#2996), and a page about another of the player's
characters names that character (ADR-5593).
"""

from __future__ import annotations

from django.test import tag
from django.urls import reverse
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import CharacterFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.game_clock.factories import GameClockFactory
from world.journals.models import JournalEntry
from world.narrative.factories import (
    NarrativeMessageDeliveryFactory,
    NarrativeMessageFactory,
)
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.societies.factories import (
    LegendEntryFactory,
    OrganizationFactory,
    OrganizationMembershipFactory,
)

ENTRIES = "/api/journals/entries/"
MESSAGES = "/api/narrative/my-messages/"


class TheReadingRoomAndItsAnswers(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        GameClockFactory()
        room = cls.make_room("The Lantern")
        ysmay = cls.make_player("Ysmay", room=room)
        wren = CharacterFactory(db_key="Wren", location=room)
        wren_sheet = CharacterSheetFactory(character=wren)
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=wren_sheet),
            player_data=cls.account_of(ysmay).player_data,
            end_date=None,
        )
        dov = cls.make_player("Dov", room=room)
        cls.ysmay_pk = ysmay.pk
        cls.hobb_pk = cls.make_player("Hobb", room=room).pk
        cls.cass_pk = cls.make_player("Cass", room=room).pk
        cls.dov_pk = dov.pk
        cls.wren_pk = wren.pk
        cls.dov_persona_pk = dov.sheet_data.primary_persona.pk

    # -- who is who ------------------------------------------------------------

    def who(self, pk: int) -> ObjectDB:
        return ObjectDB.objects.get(pk=pk)

    def write(self, pk: int, **body: object) -> int:
        payload = {"title": "The quay", "body": "The cog is in.", "is_public": True, **body}
        written = self.api_as(self.who(pk)).post(ENTRIES, payload, format="json")
        self.assertEqual(written.status_code, 201, written.data)
        return written.data["id"]

    def opened(self, pk: int, entry_id: int) -> dict:
        """The entry as ``pk`` sees it when they open its row."""
        page = self.api_as(self.who(pk)).get(f"{ENTRIES}{entry_id}/")
        self.assertEqual(page.status_code, 200, page.data)
        return page.data

    def answers(self, pk: int, entry_id: int) -> list[str]:
        return sorted(row["title"] for row in self.opened(pk, entry_id)["responses"])

    def praise(self, pk: int, entry_id: int, title: str) -> int:
        told = self.api_as(self.who(pk)).post(
            f"{ENTRIES}{entry_id}/respond/",
            {"title": title, "body": "Well said.", "response_type": "praise"},
            format="json",
        )
        self.assertEqual(told.status_code, 201, told.data)
        return told.data["id"]

    def mute_dov(self) -> None:
        muted = self.api_as(self.who(self.ysmay_pk)).post(
            "/api/mutes/",
            {
                "muted_persona": self.dov_persona_pk,
                "mute_ic": True,
                "mute_ooc": True,
                "account_level": True,
            },
            format="json",
        )
        self.assertEqual(muted.status_code, 201, muted.data)

    def tag_names(self, entry_id: int) -> list[str]:
        return sorted(tag_row["name"] for tag_row in self.opened(self.cass_pk, entry_id)["tags"])

    # -- answers under an entry ------------------------------------------------

    @tag("regression")
    def test_a_praise_shows_under_an_entry_somebody_had_already_opened(self) -> None:
        """Regression for #5796. The praise was saved and counted, and no page showed it."""
        entry_id = self.write(self.ysmay_pk)
        self.assertEqual(self.answers(self.cass_pk, entry_id), [])

        self.telnet(
            self.who(self.hobb_pk),
            f"journal respond {entry_id}=praise title=Hear hear body=Well said.",
        )

        self.assertEqual(self.answers(self.cass_pk, entry_id), ["Hear hear"])

    @tag("regression")
    def test_an_answer_staff_remove_or_move_leaves_the_entry(self) -> None:
        """Regression for #5796. What staff do in the admin reaches the next look too."""
        first = self.write(self.ysmay_pk)
        second = self.write(self.ysmay_pk, title="The mill")
        removed = self.praise(self.hobb_pk, first, "Removed")
        moved = self.praise(self.cass_pk, first, "Moved")
        flush_cache()  # both entries as a server that has just started reads them
        self.assertEqual(self.answers(self.cass_pk, first), ["Moved", "Removed"])
        self.assertEqual(self.answers(self.cass_pk, second), [])
        self.sign_in_staff()

        url = reverse("admin:arxii_journalentry_delete", args=[removed])
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 302)
        row = JournalEntry.objects.get(pk=moved)
        row.parent = JournalEntry.objects.get(pk=second)
        row.save(update_fields=["parent"])

        self.assertEqual(self.answers(self.cass_pk, first), [])
        self.assertEqual(self.answers(self.cass_pk, second), ["Moved"])

    @tag("regression")
    def test_a_mute_changes_only_what_the_one_who_muted_sees(self) -> None:
        """Regression for #5796. Opening her own entry took the answer from every reader."""
        entry_id = self.write(self.ysmay_pk)
        self.praise(self.hobb_pk, entry_id, "From Hobb")
        self.praise(self.dov_pk, entry_id, "From Dov")
        self.mute_dov()
        flush_cache()  # the entry as a server that has just started reads it

        self.assertEqual(self.answers(self.ysmay_pk, entry_id), ["From Hobb"])

        self.assertEqual(self.answers(self.cass_pk, entry_id), ["From Dov", "From Hobb"])

    @tag("regression")
    def test_an_answer_carries_its_in_character_date(self) -> None:
        """Regression for #5796. An entry had a date in the world and an answer had none."""
        entry_id = self.write(self.ysmay_pk)

        answer = self.opened(self.cass_pk, self.praise(self.hobb_pk, entry_id, "Dated"))

        self.assertIsNotNone(answer["ic_timestamp"])
        self.assertTrue(answer["ic_timestamp_display"])

    # -- tags ------------------------------------------------------------------

    @tag("regression")
    def test_one_tag_for_two_spellings_from_the_web(self) -> None:
        """Regression for #5796. "War" beside "war" was a server error and no entry."""
        entry_id = self.write(self.ysmay_pk, tags=["War", " war ", "Grain"])
        blank = self.write(self.ysmay_pk, title="Blank", tags=["levy", "  ", ""])

        self.assertEqual(self.tag_names(entry_id), ["grain", "war"])
        self.assertEqual(self.tag_names(blank), ["levy"])

    @tag("regression")
    def test_one_tag_for_two_spellings_typed(self) -> None:
        """Regression for #5796. The typed line failed the same way."""
        self.telnet(
            self.who(self.ysmay_pk),
            "journal/public write title=Levy body=Grain goes north. tags=War, war , ,Grain",
        )

        entry = JournalEntry.objects.get(title="Levy")
        self.assertEqual(self.tag_names(entry.pk), ["grain", "war"])

    # -- story messages and tidings --------------------------------------------

    @tag("regression")
    def test_another_characters_sheet_lists_that_characters_messages(self) -> None:
        """Regression for #5796. Wren's sheet showed the messages of whoever was played."""
        for pk, body in ((self.ysmay_pk, "For Ysmay."), (self.wren_pk, "For Wren.")):
            NarrativeMessageDeliveryFactory(
                recipient_character_sheet=self.who(pk).sheet_data,
                message=NarrativeMessageFactory(body=body),
            )
        played = self.api_as(self.who(self.ysmay_pk))

        listed = played.get(MESSAGES, {"character_sheet": self.wren_pk})

        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertEqual([row["message"]["body"] for row in listed.data["results"]], ["For Wren."])
        other = self.api(AccountDB.objects.get(pk=self.who(self.hobb_pk).db_account.pk))
        self.assertEqual(other.get(MESSAGES, {"character_sheet": self.wren_pk}).status_code, 404)

    @tag("regression")
    def test_the_server_names_every_tiding(self) -> None:
        """Regression for #5796. A house's page printed the stored word for the kind."""
        house = OrganizationFactory(name="Katta")
        ysmay = self.who(self.ysmay_pk).sheet_data.primary_persona
        OrganizationMembershipFactory(organization=house, persona=ysmay)
        LegendEntryFactory(persona=ysmay, title="Held the bridge")

        feed = self.api_as(self.who(self.ysmay_pk)).get(
            f"/api/societies/organizations/{house.pk}/feed/"
        )

        self.assertEqual(feed.status_code, 200, feed.data)
        self.assertEqual([row["category"] for row in feed.data], ["Deed"])
