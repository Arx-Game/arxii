"""Journeys for IC missives (#3289): a letter written to a persona, carried by a messenger,
read, and what came with it accepted or refused.

Each types what a player types, sends what the web client dispatches, or reads the REST
list the missives page reads, and asserts what each player was told and shown. The
journeys send by a journey-local "Courier" that arrives the moment it is sent, so the
real clock is never patched; the arrival sweep (``deliver_due_missives``) is run by hand
where the scheduler would run it.
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB

from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.currency.services import get_or_create_purse, transfer
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.models import ItemInstance
from world.messengers.factories import TransmissionMethodFactory
from world.messengers.models import Missive
from world.messengers.seeds import ensure_messenger_method
from world.messengers.services import deliver_due_missives
from world.scenes.block_services import create_block
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory

MISSIVES_URL = "/api/missives/"
ROW_FIELDS = {
    "id",
    "direction",
    "counterpart_name",
    "own_persona_id",
    "own_persona_name",
    "method_name",
    "body",
    "ic_date",
    "sent_at",
    "is_read",
    "in_reply_to",
    "attachments",
}
UNREAD_URL = "/api/missives/unread-count/"


def sheet_of(character):
    return character.sheet_data


def face_of(character):
    return sheet_of(character).primary_persona


def give_coppers(character, amount: int) -> None:
    transfer(
        amount=amount, reason="journey seed", to_purse=get_or_create_purse(sheet_of(character))
    )


def purse_balance(character) -> int:
    purse = get_or_create_purse(sheet_of(character))
    purse.refresh_from_db()
    return purse.balance


def held_item(character, name: str) -> ItemInstance:
    """An item in *character*'s hands: a game object in their inventory and a row they hold."""
    return ItemInstanceFactory(
        template=ItemTemplateFactory(name=name),
        game_object=ObjectDBFactory(db_key=name, location=character),
        holder_character_sheet=sheet_of(character),
    )


def holder_of(item: ItemInstance) -> int | None:
    return ItemInstance.objects.filter(pk=item.pk).values_list("holder_character_sheet_id").get()[0]


def in_transit(test, item: ItemInstance, old_object_pk: int) -> None:
    """The item rides with the letter: its row is kept, held by nobody, with no game object,
    and the object it had in the sender's hands is gone, not left lying anywhere."""
    row = ItemInstance.objects.filter(pk=item.pk).values(
        "game_object_id", "holder_character_sheet_id"
    )
    test.assertEqual(list(row), [{"game_object_id": None, "holder_character_sheet_id": None}])
    test.assertFalse(ObjectDB.objects.filter(pk=old_object_pk).exists())


def carries(character, item: ItemInstance) -> bool:
    character.carried_items.invalidate()
    return item.pk in {carried.pk for carried in character.carried_items.all()}


def arrival_frames(box) -> list[dict]:
    """The ``missive_arrived`` payloads pushed to one character's browser."""
    frame = "missive_arrived"
    return [kwargs[frame][1] for _args, kwargs in box.calls if frame in kwargs]


class MissiveJourneyCase(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.study = self.make_room("Ysmay's Study")
        self.counting_house = self.make_room("The Counting House")
        self.ysmay = self.make_player("Ysmay", room=self.study)
        self.hobb = self.make_player("Hobb", room=self.counting_house)
        # Record from the start, so a push the sweep sends lands in a mailbox; one opened
        # after the push would hold nothing and every "was told" assertion would be blind.
        self.watch(self.ysmay, self.hobb)
        # Sorts before the seed "Messenger", so it is the default way to send.
        self.courier = TransmissionMethodFactory(name="Courier", ic_delay_minutes=0)

    def sweep(self) -> None:
        """The arrival sweep the scheduler runs, with its after-commit pushes."""
        with self.captureOnCommitCallbacks(execute=True):
            deliver_due_missives()

    def rows(self, character, **query: str) -> list[dict]:
        response = self.api(self.account_of(character)).get(MISSIVES_URL, query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.data["results"]

    def unread(self, character) -> int:
        response = self.api(self.account_of(character)).get(UNREAD_URL)
        self.assertEqual(response.status_code, 200, response.content)
        return response.data["count"]

    def only_missive(self) -> Missive:
        return Missive.objects.get()


class SendingAndAccepting(MissiveJourneyCase):
    """Ysmay sends Hobb a brooch and some coin by telnet; he reads and accepts it."""

    def test_a_letter_with_coin_and_a_brooch_reaches_hobb_and_he_keeps_them(self) -> None:
        give_coppers(self.ysmay, 100)
        brooch = held_item(self.ysmay, "Moth Brooch")
        brooch_object_pk = brooch.game_object.pk
        self.connect_telnet(self.hobb)

        # Coin is typed as give takes it: 5s is fifty coppers.
        told = self.telnet(
            self.ysmay, "missive/send Hobb coin=5s item=Moth Brooch body=Wear it to the masque."
        )
        self.assertIn("Your missive to Hobb is on its way.", told)
        self.assertEqual(purse_balance(self.ysmay), 50)
        self.assertFalse(carries(self.ysmay, brooch))
        in_transit(self, brooch, brooch_object_pk)
        letter = self.only_missive()
        self.assertEqual(arrival_frames(self.mailbox(self.hobb)), [])

        self.sweep()
        self.assertEqual(
            arrival_frames(self.mailbox(self.hobb)),
            [
                {
                    "missive_id": letter.pk,
                    "recipient_persona_name": "Hobb",
                    "sender_display": "Ysmay",
                }
            ],
        )
        # The telnet twin names the way it came, the face written to, and the writer.
        self.assertTold(
            self.hobb,
            f"A courier brings you a missive for Hobb from Ysmay. (missive/read {letter.pk})",
        )

        # The missives page shows each of them the letter from where they stand.
        [sent] = self.rows(self.ysmay)
        [received] = self.rows(self.hobb)
        for row, direction, other, own, is_read in (
            (sent, "sent", "Hobb", self.ysmay, True),
            (received, "received", "Ysmay", self.hobb, False),
        ):
            self.assertEqual(set(row), ROW_FIELDS)
            self.assertEqual((row["id"], row["direction"]), (letter.pk, direction))
            self.assertEqual(row["counterpart_name"], other)
            self.assertEqual(
                (row["own_persona_id"], row["own_persona_name"]), (face_of(own).pk, own.key)
            )
            self.assertEqual((row["method_name"], row["is_read"]), ("Courier", is_read))
            self.assertEqual(row["body"], "Wear it to the masque.")
            self.assertEqual(row["ic_date"], "")  # no game clock runs here
            self.assertIsNone(row["in_reply_to"])
            self.assertEqual(
                [(a["kind"], a["label"], a["resolution"]) for a in row["attachments"]],
                [("coin", "5s", "pending"), ("item", "Moth Brooch", "pending")],
            )
        self.assertEqual(self.rows(self.ysmay, direction="received"), [])
        self.assertEqual(self.rows(self.ysmay, direction="sent"), [sent])
        self.assertEqual(self.rows(self.hobb, unread="true"), [received])
        self.assertEqual((self.unread(self.ysmay), self.unread(self.hobb)), (0, 1))

        told = self.telnet(self.hobb, f"missive/read {letter.pk}")
        self.assertIn("From Ysmay to Hobb", told)
        self.assertIn("Wear it to the masque.", told)
        self.assertIn("5s (Waiting)", told)
        self.assertIn("Moth Brooch (Waiting)", told)
        self.assertEqual(self.unread(self.hobb), 0)
        self.assertEqual(self.rows(self.hobb, unread="true"), [])
        self.assertTrue(self.rows(self.hobb)[0]["is_read"])

        self.connect_telnet(self.ysmay)
        with self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.hobb, f"missive/accept {letter.pk}")
        self.assertIn("You accept what came with the missive.", told)
        self.assertTold(self.ysmay, "Hobb accepted what you sent with your missive.")
        self.assertEqual(purse_balance(self.hobb), 50)
        self.assertEqual(holder_of(brooch), sheet_of(self.hobb).pk)
        self.assertTrue(carries(self.hobb, brooch))


class RefusingByTheWeb(MissiveJourneyCase):
    """Hobb refuses what came with a letter from the missives page; Ysmay gets it back."""

    def test_refused_coin_and_brooch_go_home_and_ysmay_hears_why(self) -> None:
        give_coppers(self.ysmay, 100)
        brooch = held_item(self.ysmay, "Moth Brooch")
        brooch_object_pk = brooch.game_object.pk
        result = self.web(
            self.ysmay,
            "send_missive",
            recipient_persona_id=face_of(self.hobb).pk,
            body="A small token.",
            coin_amount=50,
            item_ids=[brooch.pk, brooch.pk],  # picked twice, it rides once
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("Your missive to Hobb is on its way.", result.detail.message)
        letter_id = result.detail.data["missive_id"]
        in_transit(self, brooch, brooch_object_pk)
        self.sweep()
        self.assertEqual(
            arrival_frames(self.mailbox(self.hobb)),
            [
                {
                    "missive_id": letter_id,
                    "recipient_persona_name": "Hobb",
                    "sender_display": "Ysmay",
                }
            ],
        )

        # The notice reaches a sender someone is playing right now.
        self.connect_telnet(self.ysmay)
        with self.captureOnCommitCallbacks(execute=True):
            result = self.web(self.hobb, "refuse_missive", missive_id=letter_id)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("You refuse it; the messenger takes it back.", result.detail.message)
        self.assertTold(self.ysmay, "Hobb refused what you sent; it has been returned to you.")
        self.assertEqual(purse_balance(self.ysmay), 100)
        self.assertEqual(holder_of(brooch), sheet_of(self.ysmay).pk)
        self.assertTrue(carries(self.ysmay, brooch))

        [row] = self.rows(self.ysmay)
        self.assertEqual(
            [(a["kind"], a["resolution"]) for a in row["attachments"]],
            [("coin", "refused"), ("item", "refused")],
        )

        # What came back can be sent again, and this time by owl.
        self.connect_telnet(self.hobb)
        result = self.web(
            self.ysmay,
            "send_missive",
            recipient_persona_id=face_of(self.hobb).pk,
            body="I insist.",
            item_ids=[brooch.pk],
            method_id=TransmissionMethodFactory(name="Owl", ic_delay_minutes=0).pk,
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.sweep()
        self.assertTold(self.hobb, "An owl brings you a missive for Hobb from Ysmay.")


class WritingToAMask(MissiveJourneyCase):
    """Hobb writes to the Gray Fox; Ysmay answers as the Fox and never as herself."""

    def test_the_fox_answers_and_hobb_never_learns_who_it_is(self) -> None:
        fox = PersonaFactory(
            character_sheet=sheet_of(self.ysmay),
            name="the Gray Fox",
            persona_type=PersonaType.ESTABLISHED,
            is_fake_name=False,
        )
        told = self.telnet(self.hobb, "missive/send the Gray Fox body=Who are you?")
        self.assertIn("Your missive to the Gray Fox is on its way.", told)
        question = self.only_missive()
        self.sweep()
        self.assertEqual(
            arrival_frames(self.mailbox(self.ysmay)),
            [
                {
                    "missive_id": question.pk,
                    "recipient_persona_name": "the Gray Fox",
                    "sender_display": "Hobb",
                }
            ],
        )

        told = self.telnet(self.ysmay, f"missive/reply {question.pk} body=A friend of the docks.")
        self.assertIn("Your missive to Hobb is on its way.", told)
        answer = Missive.objects.exclude(pk=question.pk).get()
        self.assertEqual(answer.sender_persona, fox)
        self.sweep()

        told = self.telnet(self.hobb, f"missive/read {answer.pk}")
        self.assertIn("From the Gray Fox to Hobb", told)
        self.assertNotIn("Ysmay", told)

        rows = {row["id"]: row for row in self.rows(self.hobb)}
        self.assertEqual(rows[question.pk]["direction"], "sent")
        self.assertEqual(rows[question.pk]["counterpart_name"], "the Gray Fox")
        self.assertEqual(rows[answer.pk]["direction"], "received")
        self.assertEqual(rows[answer.pk]["counterpart_name"], "the Gray Fox")
        self.assertEqual(rows[answer.pk]["in_reply_to"], question.pk)
        # Every field that holds an id is pinned to what it must be: the row itself, the
        # letter it answers, and the reader's own face. With the field set exact, no other
        # field can carry the Fox's persona, Ysmay's sheet or her character.
        # (A raw value-intersection would be wrong: pks of different tables can coincide.)
        for row in rows.values():
            self.assertEqual(set(row), ROW_FIELDS)
            self.assertIn(row["id"], {question.pk, answer.pk})
            self.assertIn(row["in_reply_to"], {None, question.pk})
            self.assertEqual(row["attachments"], [])
            self.assertEqual(row["own_persona_id"], face_of(self.hobb).pk)
            self.assertNotEqual(row["own_persona_id"], fox.pk)
            self.assertEqual(row["own_persona_name"], "Hobb")
            self.assertNotIn("Ysmay", str(row))

        # Her own rows show her own face, the Fox, and the same closed set of fields.
        for row in self.rows(self.ysmay):
            self.assertEqual(set(row), ROW_FIELDS)
            self.assertEqual(row["own_persona_id"], fox.pk)
            self.assertEqual(row["own_persona_name"], "the Gray Fox")
            self.assertEqual(row["counterpart_name"], "Hobb")


class ABlockedLetter(MissiveJourneyCase):
    """Hobb's player has blocked Ysmay's; her letter goes out like any other and never lands."""

    def test_the_sender_sees_a_normal_send_and_the_recipient_sees_nothing(self) -> None:
        told = self.telnet(self.ysmay, "missive/send Hobb body=Before the quarrel.")
        self.assertIn("Your missive to Hobb is on its way.", told)
        before = self.only_missive()
        self.sweep()
        [before_row] = self.rows(self.ysmay)

        create_block(
            blocker_account=self.account_of(self.hobb),
            blocker_persona=face_of(self.hobb),
            blocked_persona=face_of(self.ysmay),
            reason="Too many letters.",
            account_level=True,
        )
        told = self.telnet(self.ysmay, "missive/send Hobb body=Please, one more word.")
        self.assertIn("Your missive to Hobb is on its way.", told)
        after = Missive.objects.exclude(pk=before.pk).get()
        self.sweep()

        rows = {row["id"]: row for row in self.rows(self.ysmay)}
        varying = {"id", "body", "sent_at"}
        self.assertEqual(
            {k: v for k, v in rows[after.pk].items() if k not in varying},
            {k: v for k, v in before_row.items() if k not in varying},
        )
        self.assertEqual([row["id"] for row in self.rows(self.hobb)], [before.pk])
        self.assertEqual(self.unread(self.hobb), 1)
        self.assertEqual(
            [frame["missive_id"] for frame in arrival_frames(self.mailbox(self.hobb))],
            [before.pk],
        )
        self.assertNotIn("Please, one more word.", self.telnet(self.hobb, "missive"))


class WhoCanSeeALetter(MissiveJourneyCase):
    """Nobody but the two correspondents sees a letter, and the recipient only once it lands."""

    def test_a_stranger_sees_nothing_and_the_recipient_waits_for_the_messenger(self) -> None:
        tam = self.make_player("Tam", room=self.counting_house)
        result = self.web(
            self.ysmay,
            "send_missive",
            recipient_persona_id=face_of(self.hobb).pk,
            body="By the slow road.",
            method_id=ensure_messenger_method().pk,
        )
        self.assertTrue(result.detail.success, result.detail.message)
        letter_id = result.detail.data["missive_id"]
        self.sweep()

        self.assertEqual([row["id"] for row in self.rows(self.ysmay)], [letter_id])
        self.assertEqual(self.rows(self.hobb), [])
        self.assertEqual(self.unread(self.hobb), 0)
        self.assertEqual(arrival_frames(self.mailbox(self.hobb)), [])
        result = self.web(self.hobb, "read_missive", missive_id=letter_id)
        self.assertFalse(result.detail.success)
        self.assertIn(f"'{letter_id}' not found.", result.detail.message)

        self.assertEqual(self.rows(tam), [])
        self.assertEqual(self.unread(tam), 0)
        result = self.web(tam, "read_missive", missive_id=letter_id)
        self.assertFalse(result.detail.success)
        self.assertIn(f"'{letter_id}' not found.", result.detail.message)


class TypingAMissive(MissiveJourneyCase):
    """What a typed line says when a name, a number or an item is not there."""

    def test_an_unknown_recipient_missive_item_or_coin_is_refused_in_the_shared_lines(self) -> None:
        for line, reply in (
            ("missive/send Nobody body=Hello.", "'Nobody' not found."),
            ("missive/send Hobb item=Moth Brooch body=Hello.", "'Moth Brooch' not found."),
            ("missive/send Hobb coin=lots body=Hello.", "'coin' must be a whole number"),
            ("missive/send", "missive send <recipient>"),
            ("missive/read 99999", "'99999' not found."),
            ("missive/reply 99999 body=Hello.", "'99999' not found."),
            ("missive/accept soon", "'soon' not found."),
            ("missive/refuse", "missive refuse <missive>"),
            ("missive/send Hobb", "Write something first."),
        ):
            self.assertIn(reply, self.telnet(self.ysmay, line), line)
        self.assertFalse(Missive.objects.exists())
        self.assertIn("You have no missives.", self.telnet(self.ysmay, "missive"))

    def test_the_listing_marks_what_is_unread(self) -> None:
        self.telnet(self.ysmay, "missive/send Hobb body=Come at once, the tide is turning.")
        self.sweep()
        self.assertIn("To Hobb - Come at once", self.telnet(self.ysmay, "missive/list"))
        self.assertIn("* #", self.telnet(self.hobb, "missive"))
