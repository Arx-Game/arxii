"""Fuzz: the shapes the goal, stage, distinction and GM-desk lines find things with (#5350).

The rules, from the spec's shape list: a number finds the one thing it numbers and no other;
what is not the actor's is never found; a distinction is found by its slug in any case and an
inactive one is never found (``gm grant distinction``); a staff-only name is never found by
anyone else (``gm trust``, ``gm table transfer``).
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.distinctions import DistinctionBySlug
from actions.definitions.gm_props import KindledStrength
from actions.definitions.goals import OwnGoal, OwnQuirk, OwnRecord
from world.character_sheets.factories import CharacterSheetFactory
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import Distinction
from world.goals.constants import GoalStatus
from world.goals.factories import CharacterGoalFactory
from world.magic.factories import KindledStrengthTierFactory
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory

HELD = 3
EVERY_WORD = st.text(max_size=12)


class OwnGoalProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        sheet = CharacterSheetFactory()
        cls.actor_pk = sheet.character.pk
        cls.goals = [CharacterGoalFactory(character=sheet, ordinal=n) for n in range(1, HELD + 1)]
        cls.done = CharacterGoalFactory(
            character=sheet, ordinal=HELD + 1, status=GoalStatus.COMPLETED
        )
        cls.others = CharacterGoalFactory(character=CharacterSheetFactory(), ordinal=1)

    @given(number=st.integers(-3, 9))
    @settings(max_examples=30, deadline=None)
    def test_a_number_finds_the_active_goal_it_numbers_and_no_other(self, number: int) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = OwnGoal().named(actor, str(number), {})
        if 1 <= number <= HELD:
            self.assertEqual([goal.pk for goal in found], [self.goals[number - 1].pk])
        else:
            self.assertEqual(found, [])

    def test_a_goal_that_is_done_is_found_only_when_every_goal_is(self) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        number = str(self.done.ordinal)
        self.assertEqual(OwnGoal().named(actor, number, {}), [])
        self.assertEqual(
            [goal.pk for goal in OwnGoal(False).named(actor, number, {})], [self.done.pk]
        )

    @given(raw_id=st.one_of(st.integers(1, 10**6), EVERY_WORD))
    @settings(max_examples=30, deadline=None)
    def test_another_characters_goal_is_never_found(self, raw_id: object) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = OwnGoal().lookup_id(actor, raw_id)
        self.assertTrue(found is None or found.pk != self.others.pk)
        self.assertFalse(OwnGoal().admits(actor, self.others, {}))


class OwnQuirkAndRecordProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        sheet = CharacterSheetFactory()
        cls.actor_pk = sheet.character.pk
        cls.likes = [QuirkFactory(character=sheet, kind=QuirkKind.LIKE) for _ in range(HELD)]
        cls.struggle = QuirkFactory(character=sheet, kind=QuirkKind.STRUGGLE)
        cls.others = QuirkFactory(character=CharacterSheetFactory(), kind=QuirkKind.LIKE)

    @given(number=st.integers(-3, 9))
    @settings(max_examples=30, deadline=None)
    def test_a_number_finds_the_quirk_of_that_kind_it_numbers(self, number: int) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = OwnQuirk(QuirkKind.LIKE).named(actor, str(number), {})
        if 1 <= number <= HELD:
            self.assertEqual([quirk.pk for quirk in found], [self.likes[number - 1].pk])
        else:
            self.assertEqual(found, [])

    def test_a_quirk_of_the_other_kind_or_another_character_is_never_admitted(self) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        like = OwnQuirk(QuirkKind.LIKE)
        self.assertFalse(like.admits(actor, self.struggle, {}))
        self.assertFalse(like.admits(actor, self.others, {}))

    @given(typed=EVERY_WORD)
    @settings(max_examples=30, deadline=None)
    def test_no_text_finds_a_use_nobody_recorded(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        self.assertEqual(OwnRecord().named(actor, typed, {}), [])


class KindledStrengthProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.actor_pk = CharacterSheetFactory().character.pk
        cls.ranks = {tier.rank: tier for tier in KindledStrengthTierFactory.create_batch(2)}

    @given(number=st.integers(-3, 400))
    @settings(max_examples=30, deadline=None)
    def test_a_number_finds_the_strength_of_that_rank_and_no_other(self, number: int) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = KindledStrength().named(actor, str(number), {})
        wanted = self.ranks.get(number)
        self.assertEqual([tier.pk for tier in found], [wanted.pk] if wanted else [])


class DistinctionBySlugProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.actor_pk = CharacterSheetFactory().character.pk
        cls.live = DistinctionFactory(name="Silver Tongue", slug="silver-tongue")
        cls.retired = DistinctionFactory(name="Retired", slug="retired", is_active=False)

    def _shape(self) -> DistinctionBySlug:
        return DistinctionBySlug(
            Distinction, lambda _actor: Distinction.objects.filter(is_active=True)
        )

    @given(spelling=st.lists(st.booleans(), min_size=14, max_size=14))
    @settings(max_examples=30, deadline=None)
    def test_the_slug_is_found_in_any_case(self, spelling: list[bool]) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        typed = "".join(
            letter.upper() if upper else letter
            for letter, upper in zip("silver-tongue", spelling, strict=False)
        )
        found = self._shape().named(actor, typed, {})
        self.assertEqual([row.pk for row in found], [self.live.pk])

    @given(typed=st.sampled_from(["retired", "RETIRED", "Retired", "ret"]))
    @settings(max_examples=10, deadline=None)
    def test_an_inactive_distinction_is_never_found_or_admitted(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        self.assertEqual(self._shape().named(actor, typed, {}), [])
        self.assertFalse(self._shape().admits(actor, self.retired, {}))
        self.assertIsNone(self._shape().lookup_id(actor, self.retired.pk))
