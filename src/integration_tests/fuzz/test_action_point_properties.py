"""Fuzz: what an action point pool holds after any run of spends, refunds and regains (#5697).

The rules come from ``docs/systems/action_points.md`` and the docstrings of
``world.action_points.models``:

    spend: "True if successful, False if insufficient AP."
    unbank: "When an offer is cancelled, the banked AP returns to current. If current is
        already at or near maximum, excess is lost", and it "respects modifier-adjusted
        maximum (e.g., Efficient increases cap)".
    consume_banked: "Unlike unbank, this removes from banked without returning to current."
    Effective maximum: "base + modifiers, minimum 1".
    Regeneration: the rate moves with its modifier and is "floored at 0", is capped at the
        effective maximum, and "Banked is separate and does not block regeneration".
    Config: a pool starts full at the active config's maximum. With no active config the
        numbers are 200 to hold, 5 a day and 100 a week.

A negative amount changes nothing. The model below is plain arithmetic on two numbers.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.action_points.factories import ActionPointConfigFactory, ActionPointPoolFactory
from world.action_points.models import ActionPointConfig, ActionPointPool
from world.character_sheets.factories import CharacterSheetFactory
from world.game_clock.tasks import batch_ap_daily_regen, batch_ap_weekly_regen
from world.mechanics.test_helpers import grant_lever, lever_target

AP_CATEGORY = "action_points"
SPEND, UNBANK, CONSUME = "spend", "unbank", "consume"

amounts = st.integers(-20, 120)
steps = st.lists(st.tuples(st.sampled_from([SPEND, UNBANK, CONSUME]), amounts), max_size=8)
levers = st.integers(-300, 150)


def _forget_rolled_back_rows() -> None:
    """Drop the cached rows an earlier example wrote and its rollback took away."""
    ActionPointPool.flush_instance_cache(force=True)
    ActionPointConfig.flush_instance_cache(force=True)


def _held(pool: ActionPointPool) -> tuple[int, int]:
    """What the database holds: the points to spend and the points banked."""
    return ActionPointPool.objects.filter(pk=pool.pk).values_list("current", "banked").get()


class APoolThroughAnyRunOfSteps(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        start=st.tuples(st.integers(0, 100), st.integers(0, 60)),
        lever=st.integers(-150, 60),
        steps=steps,
    )
    # Exactly what is held is affordable; one more is not.
    @example(start=(50, 0), lever=0, steps=[(SPEND, 50), (SPEND, 1)])
    @example(start=(0, 50), lever=0, steps=[(CONSUME, 50), (CONSUME, 1)])
    # 20 points of room take 20 of the 50 refunded; the rest is lost.
    @example(start=(80, 50), lever=0, steps=[(UNBANK, 50)])
    # Efficient raises the cap, so the whole refund fits.
    @example(start=(80, 50), lever=60, steps=[(UNBANK, 50)])
    # Asking for more than is banked gives back what is banked.
    @example(start=(10, 30), lever=0, steps=[(UNBANK, 50)])
    @example(start=(40, 30), lever=0, steps=[(SPEND, -1), (UNBANK, -1), (CONSUME, -1)])
    @example(start=(100, 50), lever=0, steps=[(UNBANK, 50)])
    @example(start=(0, 10), lever=-150, steps=[(UNBANK, 5)])
    def test_every_step_moves_exactly_what_its_rule_says(
        self, start: tuple[int, int], lever: int, steps: list[tuple[str, int]]
    ) -> None:
        _forget_rolled_back_rows()
        sheet = CharacterSheetFactory()
        if lever:
            grant_lever(sheet, AP_CATEGORY, "ap_maximum", lever)
        current, banked = start
        pool = ActionPointPoolFactory(character=sheet, current=current, banked=banked, maximum=100)
        cap = max(1, 100 + lever)
        assert pool.get_effective_maximum() == cap

        for kind, amount in steps:
            if kind == SPEND:
                if amount >= 0:
                    assert pool.can_afford(amount) == (amount <= current)
                paid = pool.spend(amount)
                assert paid == (0 <= amount <= current)
                current -= amount if paid else 0
            elif kind == CONSUME:
                taken = pool.consume_banked(amount)
                assert taken == (0 <= amount <= banked)
                banked -= amount if taken else 0
            else:
                leaving = min(max(0, amount), banked)
                fits = min(leaving, max(0, cap - current))
                assert pool.unbank(amount) == fits
                banked -= leaving
                current += fits
            assert _held(pool) == (current, banked), (kind, amount)
            assert (pool.current, pool.banked) == (current, banked)


class WhatThePoolRegains(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        weekly=st.booleans(),
        base=st.integers(0, 120),
        rate_lever=st.integers(-150, 60),
        max_lever=levers,
        held=st.tuples(st.integers(0, 100), st.integers(0, 60)),
    )
    @example(weekly=False, base=5, rate_lever=3, max_lever=0, held=(50, 20))
    @example(weekly=True, base=100, rate_lever=-20, max_lever=100, held=(50, 0))
    @example(weekly=True, base=5, rate_lever=-10, max_lever=0, held=(50, 0))
    def test_a_regain_adds_the_moved_rate_up_to_the_moved_maximum(
        self,
        weekly: bool,
        base: int,
        rate_lever: int,
        max_lever: int,
        held: tuple[int, int],
    ) -> None:
        _forget_rolled_back_rows()
        current, banked = held
        regained, untouched = (
            ("weekly_regen", "daily_regen") if weekly else ("daily_regen", "weekly_regen")
        )
        # The other clock's rate is far off, so reading the wrong one shows.
        ActionPointConfigFactory(is_active=True, **{regained: base, untouched: base + 500})
        sheet = CharacterSheetFactory()
        # Both targets are authored, as in the game: with one missing the batch reads neither.
        for target in (f"ap_{regained}", "ap_maximum"):
            lever_target(AP_CATEGORY, target)
        if rate_lever:
            grant_lever(sheet, AP_CATEGORY, f"ap_{regained}", rate_lever)
        if max_lever:
            grant_lever(sheet, AP_CATEGORY, "ap_maximum", max_lever)
        pool = ActionPointPoolFactory(character=sheet, current=current, banked=banked, maximum=100)

        (batch_ap_weekly_regen if weekly else batch_ap_daily_regen)()

        cap = max(1, 100 + max_lever)
        rate = max(0, base + rate_lever)
        # A pool already over a lowered maximum keeps what it holds.
        assert _held(pool) == (max(current, min(cap, current + rate)), banked)


class ThePoolANewCharacterGets(HypothesisTestCase):
    @settings(max_examples=30)
    @given(maximum=st.integers(1, 1000), daily=st.integers(0, 99), weekly=st.integers(0, 500))
    def test_it_starts_full_at_the_active_configs_numbers(
        self, maximum: int, daily: int, weekly: int
    ) -> None:
        _forget_rolled_back_rows()
        ActionPointConfigFactory(
            is_active=False, default_maximum=maximum + 1, daily_regen=daily + 1, weekly_regen=1
        )
        ActionPointConfigFactory(
            is_active=True, default_maximum=maximum, daily_regen=daily, weekly_regen=weekly
        )
        character = CharacterSheetFactory().character

        pool = ActionPointPool.get_or_create_for_character(character)

        assert (pool.current, pool.maximum, pool.banked) == (maximum, maximum, 0)
        assert ActionPointConfig.get_daily_regen() == daily
        assert ActionPointConfig.get_weekly_regen() == weekly
        # Asking again hands back the same pool, spent points and all.
        assert pool.spend(1)
        again = ActionPointPool.get_or_create_for_character(character)
        assert (again.pk, again.current) == (pool.pk, maximum - 1)

    def test_with_no_active_config_it_is_200_5_and_100(self) -> None:
        _forget_rolled_back_rows()
        ActionPointConfigFactory(is_active=False, default_maximum=7, daily_regen=7, weekly_regen=7)
        pool = ActionPointPool.get_or_create_for_character(CharacterSheetFactory().character)

        assert (pool.current, pool.maximum) == (200, 200)
        assert ActionPointConfig.get_daily_regen() == 5
        assert ActionPointConfig.get_weekly_regen() == 100

    def test_an_actor_with_no_sheet_has_no_pool(self) -> None:
        """ "Returns None for sheet-less actors ... they have no AP economy" (#2608)."""
        assert ActionPointPool.get_or_create_for_character(CharacterFactory()) is None
