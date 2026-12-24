"""Fuzz: the crashout's arithmetic, as properties (#5381 step 5).

The maintainer's rules, from the issue:

    25. "When a check tagged with a goal, a like or a struggle fails, the character takes
        extra fatigue. ... It is a flat 10 and not a share of capacity ... It lands in the
        social pool for a social check and in the mental pool for any other. The same
        failure adds a small amount of Dismay."
    28. "A roll ... fails when it is Failure or worse. A Partial Success neither earns nor
        costs."
    65. "A crashout adds 2. Hubris adds 10 more on a failed goal check."

    26. "The player is told only the owner's line: 'You become more socially fatigued.
        <New state>.' No reason is given."
    89. An ephemeral scene keeps no record of the roll, and the roll still counts.

and the card rows: Easygoing "The penalty from a crashout is halved", Insufferably Smug
"Every crashout is three times as bad", and "Easygoing and Insufferably Smug together:
percentages add, so the crashout is 25 fatigue". A card's percent on a condition is the
build rate of #5381 step 7: "embarrassment advances twice as fast", and a rate of minus
100 percent means "the condition never gains a point on the character".

The oracles below are written from those sentences, never read back from the code. Where a
percent leaves a part of a point, the fatigue drops it (``crashout_fatigue_for``'s
docstring) and a condition's gain rounds it up (``severity_at_build_rate``'s docstring), so
each is stated as the exact share with less than one point of difference on that side.

The zones are ``docs/systems/fatigue.md``'s: Fresh under 41 percent of capacity, Strained
under 61, Tired under 81, Overexerted under 100, then Exhausted. Dismay's levels are Alas at
10, Alack at 30 and Woe at 90 (the amendments to rulings 65 and 67).
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.conditions.factories import ConditionStageFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.distinctions.models import DistinctionCrashoutCondition
from world.fatigue.models import FatiguePool
from world.fatigue.tests import setup_stat
from world.goals.factories import CharacterGoalFactory
from world.mechanics.constants import (
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
    CRASHOUT_CATEGORY_NAME,
    CRASHOUT_FATIGUE_PERCENT_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_condition_percent, grant_lever
from world.narrative.models import NarrativeMessageDelivery
from world.quirks.check_context import (
    crashout_fatigue_for,
    open_check_context,
    settle_check_context,
)
from world.quirks.factories import QuirkFactory
from world.quirks.models import SINGLETON_PK, QuirkConfig, TaggedCheck
from world.quirks.tests.roll_setup import make_player, make_room
from world.quirks.types import CheckContext
from world.traits.models import TraitCategory

#: Rule 25's flat fatigue and rule 65's Dismay, before any card.
BASE_FATIGUE = 10
BASE_DISMAY = 2
#: Rule 28: Failure or worse is a failure. These are the five result tiers' levels.
LEVELS = (-2, -1, 0, 1, 2)
FAILURE_OR_WORSE = -1

#: The cards a character might hold on the crashout lever: Easygoing is -50, Insufferably
#: Smug +200, and a card not yet written may be anything.
lever_cards = st.lists(st.integers(-150, 300), max_size=4)


def _forget_rolled_back_rows() -> None:
    """Drop the cached rows an earlier example wrote and its rollback took away.

    Each example runs in a transaction that is rolled back, and the identity map would
    go on holding its rows. Two are read back through that map by a key a later example
    reuses: the settings row, always at one key, and a character's fatigue pool.
    """
    QuirkConfig.flush_instance_cache(force=True)
    FatiguePool.flush_instance_cache(force=True)


def _held(sheet: object, cards: list[int]) -> None:
    for percent in cards:
        if percent:
            grant_lever(
                sheet, CRASHOUT_CATEGORY_NAME, CRASHOUT_FATIGUE_PERCENT_TARGET_NAME, percent
            )


def _assert_share_with_the_part_dropped(fatigue: int, percent_total: int) -> None:
    """``fatigue`` is the flat ten at ``percent_total`` more or less, a part of a point
    dropped, and never below nothing."""
    exact_hundredths = BASE_FATIGUE * (100 + percent_total)
    if exact_hundredths <= 0:
        assert fatigue == 0
        return
    assert fatigue * 100 <= exact_hundredths < fatigue * 100 + 100


class TheCrashoutLever(HypothesisTestCase):
    """Rule 25 and the two cards, for any cards a character holds."""

    @settings(max_examples=30)
    @given(cards=lever_cards)
    @example(cards=[])
    @example(cards=[-50])
    @example(cards=[200])
    @example(cards=[-50, 200])
    @example(cards=[-100])
    def test_percentages_add_and_scale_the_flat_ten(self, cards: list[int]) -> None:
        sheet = CharacterSheetFactory()
        _held(sheet, cards)

        fatigue = crashout_fatigue_for(sheet)

        _assert_share_with_the_part_dropped(fatigue, sum(cards))
        # The spec's own figures.
        if cards == []:
            assert fatigue == 10
        if cards == [-50]:
            assert fatigue == 5
        if cards == [200]:
            assert fatigue == 30
        if sorted(cards) == [-50, 200]:
            assert fatigue == 25

    @settings(max_examples=30)
    @given(one=st.integers(-150, 300), other=st.integers(-150, 300))
    def test_a_higher_percent_never_costs_less(self, one: int, other: int) -> None:
        low, high = sorted((one, other))
        lighter, heavier = CharacterSheetFactory(), CharacterSheetFactory()
        _held(lighter, [low])
        _held(heavier, [high])

        assert crashout_fatigue_for(lighter) <= crashout_fatigue_for(heavier)


class WhatOneRollCosts(HypothesisTestCase):
    """Rules 25 and 28 over any result, any kind of check and any state of the pools."""

    @settings(max_examples=30)
    @given(
        cards=lever_cards,
        social=st.booleans(),
        level=st.sampled_from(LEVELS),
        before=st.tuples(st.integers(0, 60), st.integers(0, 60), st.integers(0, 60)),
    )
    @example(cards=[], social=True, level=-2, before=(0, 0, 0))
    def test_only_a_failure_costs_and_only_the_social_or_the_mental_pool_pays(
        self, cards: list[int], social: bool, level: int, before: tuple[int, int, int]
    ) -> None:
        _forget_rolled_back_rows()
        sheet = CharacterSheetFactory()
        _held(sheet, cards)
        quirk = QuirkFactory(character=sheet)
        check_type = CheckTypeFactory(category=CheckCategoryFactory(is_social=social))
        social_before, mental_before, physical_before = before
        FatiguePool.objects.create(
            character_sheet=sheet,
            social_current=social_before,
            mental_current=mental_before,
            physical_current=physical_before,
        )

        opened = open_check_context(sheet, CheckContext(quirk=quirk), check_type=check_type)
        settle_check_context(opened, make_check_result(level, check_type=check_type))

        after = FatiguePool.objects.filter(character_sheet=sheet).values_list(
            "social_current", "mental_current", "physical_current"
        )[0]
        social_added = after[0] - social_before
        mental_added = after[1] - mental_before
        # Never the physical pool, whatever the roll.
        assert after[2] == physical_before
        if level > FAILURE_OR_WORSE:
            assert (social_added, mental_added) == (0, 0)
            return
        paid, spared = (social_added, mental_added) if social else (mental_added, social_added)
        assert spared == 0
        _assert_share_with_the_part_dropped(paid, sum(cards))


class TheConditionsACrashoutBuilds(HypothesisTestCase):
    """Rule 65 and the card rows, for any rows on any cards the character holds."""

    @settings(max_examples=30)
    @given(
        dismay_rows=st.lists(st.tuples(st.integers(1, 20), st.booleans()), max_size=3),
        other_rows=st.lists(st.tuples(st.integers(1, 20), st.booleans()), max_size=3),
        about_goal=st.booleans(),
        dismay_rate=st.integers(-150, 200),
    )
    @example(dismay_rows=[(10, True)], other_rows=[], about_goal=True, dismay_rate=0)
    @example(dismay_rows=[(10, True)], other_rows=[], about_goal=False, dismay_rate=0)
    @example(dismay_rows=[], other_rows=[], about_goal=False, dismay_rate=100)
    @example(dismay_rows=[], other_rows=[(1, False)], about_goal=False, dismay_rate=-100)
    def test_each_condition_gains_the_sum_of_what_applies_at_its_own_rate(
        self,
        dismay_rows: list[tuple[int, bool]],
        other_rows: list[tuple[int, bool]],
        about_goal: bool,
        dismay_rate: int,
    ) -> None:
        _forget_rolled_back_rows()
        sheet = CharacterSheetFactory()
        goal = CharacterGoalFactory(character=sheet, points=5)
        quirk = QuirkFactory(character=sheet)
        dismay = ConditionTemplateFactory()
        other = ConditionTemplateFactory()
        QuirkConfig.objects.create(pk=SINGLETON_PK, dismay_condition=dismay)
        for condition, rows in ((dismay, dismay_rows), (other, other_rows)):
            for amount, needs_goal_tag in rows:
                # One card for each row: a card holds one row for a condition and a
                # requirement, and a character may hold many cards.
                card = DistinctionFactory()
                CharacterDistinctionFactory(character=sheet, distinction=card)
                DistinctionCrashoutCondition.objects.create(
                    distinction=card,
                    condition=condition,
                    amount=amount,
                    needs_goal_tag=needs_goal_tag,
                )
        if dismay_rate:
            grant_condition_percent(
                sheet, CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, dismay, dismay_rate
            )

        context = CheckContext(goal=goal if about_goal else None, quirk=quirk)
        opened = open_check_context(sheet, context, check_type=None)
        settle_check_context(opened, make_check_result(FAILURE_OR_WORSE))

        gained = dict(
            ConditionInstance.objects.filter(target=sheet.character).values_list(
                "condition_id", "severity"
            )
        )

        def applies(rows: list[tuple[int, bool]]) -> int:
            return sum(amount for amount, needs_goal in rows if about_goal or not needs_goal)

        # Rule 65: the crashout's own 2, and a row that needs a goal only on a goal roll.
        dismay_asked = BASE_DISMAY + applies(dismay_rows)
        exact_hundredths = dismay_asked * (100 + dismay_rate)
        if exact_hundredths <= 0:
            # "The condition never gains a point on the character."
            assert dismay.pk not in gained
        else:
            # Built once from the sum: the exact share, a part of a point rounded up.
            landed = gained[dismay.pk]
            assert exact_hundredths <= landed * 100 < exact_hundredths + 100
        # A card's percent on Dismay is on Dismay alone.
        other_asked = applies(other_rows)
        if other_asked:
            assert gained[other.pk] == other_asked
        else:
            assert other.pk not in gained


#: Dismay's levels and the points each needs, and the fatigue zones by percent of capacity.
DISMAY_LEVELS = (("Alas", 10), ("Alack", 30), ("Woe", 90))
ZONES = ((41, "Fresh"), (61, "Strained"), (81, "Tired"), (100, "Overexerted"))


def _zone(points: int, capacity: int) -> str:
    return next((name for under, name in ZONES if points * 100 < under * capacity), "Exhausted")


class ARunOfCrashouts(HypothesisTestCase):
    """What is added each time, the line it is told in, and the level Dismay has reached."""

    @settings(max_examples=30)
    @given(
        crashouts=st.lists(st.tuples(st.booleans(), st.booleans()), min_size=1, max_size=6),
        stat=st.sampled_from([20, 50, 90]),
        flat=st.sampled_from([BASE_FATIGUE, 4]),
        dismay_points=st.sampled_from([BASE_DISMAY, 3, 25]),
        dismay_linked=st.booleans(),
        percent=st.sampled_from([0, -50, 200, -100]),
    )
    @example([(True, False)] * 5, 20, BASE_FATIGUE, BASE_DISMAY, True, 0)
    @example([(True, False), (False, True)], 90, BASE_FATIGUE, BASE_DISMAY, False, 0)
    @example([(False, True)], 20, BASE_FATIGUE, BASE_DISMAY, True, -100)
    @example([(True, False)], 20, 4, 25, True, 0)
    def test_each_adds_its_flat_points_says_the_new_zone_and_climbs_dismay(  # noqa: PLR0913 - one per rule
        self,
        crashouts: list[tuple[bool, bool]],
        stat: int,
        flat: int,
        dismay_points: int,
        dismay_linked: bool,
        percent: int,
    ) -> None:
        _forget_rolled_back_rows()
        kathryn = make_player("Kathryn", room=make_room("The Gilded Hall"))
        sheet = kathryn.sheet_data
        # Ten points of capacity for each ten of the stat, so the stat is the capacity.
        setup_stat(kathryn, "composure", stat, TraitCategory.SOCIAL)
        setup_stat(kathryn, "stability", stat, TraitCategory.MENTAL)
        dismay = ConditionTemplateFactory()
        levels = {
            threshold: ConditionStageFactory(
                condition=dismay,
                stage_order=order,
                name=name,
                severity_threshold=threshold,
                rounds_to_next=None,
            )
            for order, (name, threshold) in enumerate(DISMAY_LEVELS, start=1)
        }
        QuirkConfig.objects.create(
            pk=SINGLETON_PK,
            crashout_fatigue=flat,
            crashout_dismay=dismay_points,
            dismay_condition=dismay if dismay_linked else None,
        )
        _held(sheet, [percent])
        quirk = QuirkFactory(character=sheet)
        checks = {
            social: CheckTypeFactory(category=CheckCategoryFactory(is_social=social))
            for social in (True, False)
        }
        added = flat * (100 + percent) // 100

        pools = {True: 0, False: 0}
        said = []
        for number, (social, ephemeral) in enumerate(crashouts, start=1):
            with self.captureOnCommitCallbacks(execute=True):
                opened = open_check_context(
                    sheet, CheckContext(quirk=quirk), check_type=checks[social]
                )
                record = settle_check_context(
                    opened,
                    make_check_result(FAILURE_OR_WORSE, check_type=checks[social]),
                    ephemeral=ephemeral,
                )
            assert (record is None) == ephemeral
            pools[social] += added
            if added:
                # Said each time, whether or not the zone changed; and never when nothing
                # was added, because the line says she is more fatigued.
                word = "socially" if social else "mentally"
                said.append(f"You become more {word} fatigued. {_zone(pools[social], stat)}.")

            pool = FatiguePool.objects.filter(character_sheet=sheet).first()
            assert (
                (pool.social_current, pool.mental_current, pool.physical_current)
                if pool
                else (0, 0, 0)
            ) == (pools[True], pools[False], 0)
            instance = ConditionInstance.objects.filter(target=kathryn, condition=dismay).first()
            if not dismay_linked:
                assert instance is None
                continue
            points = dismay_points * number
            reached = [
                levels[threshold] for _name, threshold in DISMAY_LEVELS if points >= threshold
            ]
            assert (instance.severity, instance.current_stage) == (
                points,
                reached[-1] if reached else None,
            )

        assert (
            list(
                NarrativeMessageDelivery.objects.filter(recipient_character_sheet=sheet)
                .order_by("pk")
                .values_list("message__body", flat=True)
            )
            == said
        )
        assert TaggedCheck.objects.count() == sum(1 for _s, ephemeral in crashouts if not ephemeral)
