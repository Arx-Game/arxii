"""Fuzz: the board-posting shape and the battle aim shape find only what they admit (#5350).

The rules, from the approved spec's shape list:

- A board posting is typed as the number its listing shows: a number in the listing finds that
  posting and no other; any other typed text finds nothing.
- A battle aim is found only for someone fighting in a battle, and only when its first word is
  a battle action kind. Text that is no kind is refused as not found, quoting the first word,
  and any text typed by someone in no battle is refused with "That cannot be done now.", so no
  half-read line reaches the action.
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.battle_shapes import BattleAim, BattleAimShape
from actions.definitions.board_shapes import BoardPostNumbered
from actions.errors import TARGET_UNAVAILABLE_MESSAGE, InputRefused
from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from world.battles.constants import BattleActionKind
from world.battles.factories import BattleFactory, BattleParticipantFactory, BattleSideFactory
from world.boards.factories import BoardPostFactory
from world.boards.services import get_or_create_location_board
from world.character_sheets.factories import CharacterSheetFactory
from world.room_features.constants import RoomFeatureServiceStrategy
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory

POSTINGS = 3


class BoardPostShapeProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        profile = RoomProfileFactory()
        kind = RoomFeatureKindFactory(service_strategy=RoomFeatureServiceStrategy.NOTICE_BOARD)
        RoomFeatureInstanceFactory(room_profile=profile, feature_kind=kind)
        board = get_or_create_location_board(profile)
        sheet = CharacterSheetFactory()
        sheet.character.location = profile.objectdb
        sheet.character.save()
        for number in range(POSTINGS):
            BoardPostFactory(board=board, title=f"Notice {number}")
        cls.actor_pk = sheet.character.pk
        flush_cache()

    @given(number=st.integers(-5, 12))
    @settings(max_examples=40, deadline=None)
    def test_a_number_finds_the_posting_it_numbers_and_no_other(self, number: int) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = BoardPostNumbered().named(actor, str(number), {})
        if 1 <= number <= POSTINGS:
            self.assertEqual(len(found), 1)
        else:
            self.assertEqual(found, [])

    @given(typed=st.text(max_size=12).filter(lambda text: not text.strip().isdigit()))
    @settings(max_examples=40, deadline=None)
    def test_text_that_is_no_number_finds_no_posting(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        self.assertEqual(BoardPostNumbered().named(actor, typed, {}), [])


class BattleAimShapeProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        battle = BattleFactory()
        side = BattleSideFactory(battle=battle)
        fighter = CharacterSheetFactory()
        BattleParticipantFactory(battle=battle, side=side, character_sheet=fighter)
        bystander = CharacterSheetFactory()
        cls.fighter_pk = fighter.character.pk
        cls.bystander_pk = bystander.character.pk
        ObjectDBFactory(db_key="Elsewhere", db_typeclass_path="typeclasses.rooms.Room")
        flush_cache()

    @given(
        kind=st.sampled_from(BattleActionKind.values),
        rest=st.text(alphabet="abcxyz ", max_size=10),
    )
    @settings(max_examples=60, deadline=None)
    def test_someone_in_no_battle_is_never_aimed(self, kind: str, rest: str) -> None:
        actor = ObjectDB.objects.get(pk=self.bystander_pk)
        with self.assertRaises(InputRefused) as refused:
            BattleAimShape().named(actor, f"{kind} {rest}", {})
        self.assertEqual(refused.exception.line, TARGET_UNAVAILABLE_MESSAGE)

    @given(word=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=10))
    @settings(max_examples=60, deadline=None)
    def test_a_first_word_that_is_no_kind_is_never_aimed(self, word: str) -> None:
        if word in BattleActionKind.values:
            return
        actor = ObjectDB.objects.get(pk=self.fighter_pk)
        with self.assertRaises(InputRefused) as refused:
            BattleAimShape().named(actor, f"{word} side", {})
        self.assertEqual(refused.exception.user_message, f"'{word}' not found.")

    def test_a_kind_with_no_target_names_the_whole_battle(self) -> None:
        actor = ObjectDB.objects.get(pk=self.fighter_pk)
        (aim,) = BattleAimShape().named(actor, BattleActionKind.SET_ENVIRONMENT, {})
        self.assertIsInstance(aim, BattleAim)
        self.assertEqual(aim.kind, BattleActionKind.SET_ENVIRONMENT)
