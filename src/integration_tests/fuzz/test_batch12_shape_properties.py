"""Fuzz: the shapes the select, block, mute and friends lines find things with (#5350).

The rules, from the spec's shape list: an option of a pending selection is found by its number
in the order ``select`` prints, by its id or by its label, among the actor's own unresolved
selections only, and nothing pending is the shared state refusal, never a not-found
(``PendingOption``: ``select``). A row the actor holds about a face is found by that face's
name in any case, never another player's row, and a name nobody holds a row for finds nothing
(``OwnFaceRow``: ``block lift``, ``mute lift``, ``unfriend``).
"""

from __future__ import annotations

from django.utils import timezone
from evennia.objects.models import ObjectDB
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.blocking import MUTED
from actions.definitions.selection_inputs import PendingOption, SelectionChoice
from actions.definitions.tether_inputs import SinnerWaiting
from actions.errors import InputRefused, RefusalReason
from evennia_extensions.factories import AccountFactory, CharacterFactory, RoomProfileFactory
from evennia_extensions.models import PlayerData
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.factories import CombatParticipantFactory, PendingSelectionFactory
from world.scenes.mute_services import set_mute

EVERY_WORD = st.text(max_size=12)
OPTIONS = [
    {"id": "fire", "label": "Fire", "description": "Burns."},
    {"id": "frost", "label": "Frost Bite", "description": "Chills."},
    {"id": "gale", "label": "Gale", "description": "Blows."},
]


class PendingOptionProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        sheet = CharacterSheetFactory()
        cls.actor_pk = sheet.character.pk
        cls.mine = PendingSelectionFactory(
            participant=CombatParticipantFactory(character_sheet=sheet), options_json=OPTIONS
        )
        other = CharacterSheetFactory()
        cls.theirs = PendingSelectionFactory(
            participant=CombatParticipantFactory(character_sheet=other),
            options_json=[{"id": "secret", "label": "Secret", "description": "Hers."}],
        )
        cls.lonely_pk = CharacterSheetFactory().character.pk

    @given(number=st.integers(-3, 10))
    @settings(max_examples=30, deadline=None)
    def test_a_number_finds_the_option_it_numbers_in_her_own_selection_only(
        self, number: int
    ) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = PendingOption().named(actor, str(number), {})
        if 1 <= number <= len(OPTIONS):
            self.assertEqual([each.option_id for each in found], [OPTIONS[number - 1]["id"]])
            self.assertEqual({each.selection.pk for each in found}, {self.mine.pk})
        else:
            self.assertEqual(found, [])

    @given(typed=st.sampled_from(["fire", "FIRE", "Frost Bite", "frost bite", "gale", "ga"]))
    @settings(max_examples=12, deadline=None)
    def test_an_id_or_label_finds_its_option_in_any_case_or_by_its_start(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = PendingOption().named(actor, typed, {})
        self.assertEqual(len(found), 1)
        self.assertTrue(
            found[0].option_id.startswith(typed.lower())
            or found[0].label.lower().startswith(typed.lower())
        )

    @given(typed=EVERY_WORD)
    @settings(max_examples=40, deadline=None)
    def test_another_players_option_is_never_found(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        for each in PendingOption().named(actor, typed, {}):
            self.assertEqual(each.selection.pk, self.mine.pk)

    def test_an_option_of_another_players_selection_is_never_admitted(self) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        foreign = SelectionChoice(self.theirs, "secret", "Secret")
        own = SelectionChoice(self.mine, "fire", "Fire")
        self.assertFalse(PendingOption().admits(actor, foreign, {}))
        self.assertTrue(PendingOption().admits(actor, own, {}))

    @given(typed=EVERY_WORD)
    @settings(max_examples=20, deadline=None)
    def test_nothing_pending_is_the_state_refusal_whatever_is_typed(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.lonely_pk)
        with self.assertRaises(InputRefused) as caught:
            PendingOption().named(actor, typed, {})
        self.assertEqual(caught.exception.reason, RefusalReason.NO_PENDING_SELECTION)

    def test_a_resolved_selection_is_no_longer_offered(self) -> None:
        sheet = CharacterSheetFactory()
        PendingSelectionFactory(
            participant=CombatParticipantFactory(character_sheet=sheet),
            options_json=OPTIONS,
            resolved_at=timezone.now(),
        )
        actor = ObjectDB.objects.get(pk=sheet.character.pk)
        with self.assertRaises(InputRefused):
            PendingOption().named(actor, "1", {})


class OwnFaceRowProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        account = AccountFactory()
        cls.account_pk = account.pk
        sheet = CharacterSheetFactory()
        sheet.character.db_account = account
        sheet.character.save()
        cls.actor_pk = sheet.character.pk
        owner, _ = PlayerData.objects.get_or_create(account=account)
        cls.face = CharacterSheetFactory().primary_persona
        cls.row = set_mute(owner=owner, muted_persona=cls.face)
        stranger = AccountFactory()
        stranger_owner, _ = PlayerData.objects.get_or_create(account=stranger)
        cls.strangers_face = CharacterSheetFactory().primary_persona
        cls.strangers_row = set_mute(owner=stranger_owner, muted_persona=cls.strangers_face)

    def actor(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.actor_pk)

    @given(case=st.sampled_from(["lower", "upper", "title"]))
    @settings(max_examples=10, deadline=None)
    def test_the_face_name_finds_her_row_in_any_case(self, case: str) -> None:
        typed = {
            "lower": self.face.name.lower(),
            "upper": self.face.name.upper(),
            "title": self.face.name.title(),
        }[case]
        found = MUTED.named(self.actor(), typed, {})
        self.assertEqual([each.row.pk for each in found], [self.row.pk])

    @given(typed=EVERY_WORD)
    @settings(max_examples=40, deadline=None)
    def test_another_players_row_is_never_found_by_any_name(self, typed: str) -> None:
        for each in MUTED.named(self.actor(), typed, {}):
            self.assertNotEqual(each.row.pk, self.strangers_row.pk)

    def test_a_row_she_does_not_hold_is_never_admitted_or_looked_up_by_id(self) -> None:
        found = MUTED.named(self.actor(), self.face.name, {})[0]
        self.assertTrue(MUTED.admits(self.actor(), found, {}))
        foreign = type(found)(self.strangers_row, self.strangers_face)
        self.assertFalse(MUTED.admits(self.actor(), foreign, {}))
        self.assertIsNone(MUTED.lookup_id(self.actor(), self.row.pk))


class SinnerWaitingProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = RoomProfileFactory().objectdb
        cls.actor_pk = CharacterSheetFactory(
            character=CharacterFactory(db_key="Tamsin", location=room)
        ).pk
        cls.waiting = CharacterSheetFactory(character=CharacterFactory(db_key="Wyn", location=room))
        CharacterSheetFactory(character=CharacterFactory(db_key="Bystander", location=room))

    def shape(self, *, waiting: bool) -> SinnerWaiting:
        sheets = [self.waiting] if waiting else []
        return SinnerWaiting(lambda _actor: sheets, RefusalReason.NO_PENDING_OFFER)

    @given(typed=st.sampled_from(["Wyn", "wyn", "WYN", "wy"]))
    @settings(max_examples=8, deadline=None)
    def test_the_waiting_sinner_is_found_by_the_name_she_is_seen_under(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = self.shape(waiting=True).named(actor, typed, {})
        self.assertEqual([sheet.pk for sheet in found], [self.waiting.pk])

    @given(typed=EVERY_WORD)
    @settings(max_examples=40, deadline=None)
    def test_someone_with_nothing_waiting_is_never_found(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = self.shape(waiting=True).named(actor, typed, {})
        self.assertLessEqual({sheet.pk for sheet in found}, {self.waiting.pk})

    @given(typed=EVERY_WORD)
    @settings(max_examples=20, deadline=None)
    def test_with_nothing_waiting_at_all_the_line_is_the_state_refusal(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        with self.assertRaises(InputRefused) as caught:
            self.shape(waiting=False).named(actor, typed, {})
        self.assertEqual(caught.exception.reason, RefusalReason.NO_PENDING_OFFER)

    def test_the_web_id_finds_only_a_waiting_sinner(self) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        shape = self.shape(waiting=True)
        self.assertEqual(shape.lookup_id(actor, self.waiting.pk), self.waiting)
        self.assertEqual(shape.lookup_id(actor, str(self.waiting.pk)), self.waiting)
        self.assertIsNone(shape.lookup_id(actor, self.actor_pk))
        self.assertIsNone(self.shape(waiting=False).lookup_id(actor, self.waiting.pk))
