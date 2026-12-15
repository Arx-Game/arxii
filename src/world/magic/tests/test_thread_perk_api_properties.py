"""Properties of what the thread perk screen reads (#4458).

Rules from the spec:

    "The list shows the thread's points as earned, spent and free, and free is earned less
    spent."

    "A perk the player can buy has no points short."

    "The sheet's held perks come in one read whose query count does not grow with the number
    of threads."

    "A name or description longer than the field allows is a field error."

    "New perks are open on this thread when the new level opens a perk the old level did not."
"""

from __future__ import annotations

import contextlib

from django.db import connection
from django.test.utils import CaptureQueriesContext
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.table_cache import forget_all_table_reads
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierLevelBaseline
from world.magic.exceptions import ThreadPerkError
from world.magic.factories import (
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models.perks import ThreadPerkHolding
from world.magic.serializers import (
    HeldThreadPerksSerializer,
    ThreadPerkBuySerializer,
    ThreadPerkListSerializer,
    ThreadPerkRenameSerializer,
)
from world.magic.services.perks import (
    CUSTOM_DESCRIPTION_MAX_LENGTH,
    CUSTOM_NAME_MAX_LENGTH,
    buy_thread_perk,
    held_perks_for_sheet,
    new_perks_open,
    perk_lines_after_imbue,
    thread_perk_listing,
)

EARNED_AT_20 = 12

#: Text without control or surrogate characters, which a text field refuses for other reasons.
PLAIN_CHARACTERS = st.characters(blacklist_categories=("Cs", "Cc"))


def _write_baselines(*rows: tuple[int, int]) -> None:
    for level, baseline in rows:
        ModifierLevelBaseline.objects.update_or_create(
            lane=ModifierLane.THREAD_PERK_POINTS,
            level=level,
            defaults={"baseline": baseline},
        )


class ListPointsAndAvailabilityTests(HypothesisTestCase):
    """The list's counters add up and its buy flag agrees with its shortfall."""

    @given(
        values=st.lists(st.integers(1, 9), min_size=1, max_size=5),
        bought=st.lists(st.integers(0, 4), max_size=4),
    )
    @settings(max_examples=25, deadline=None)
    def test_free_is_earned_less_spent_and_buyable_rows_have_no_shortfall(
        self, values: list[int], bought: list[int]
    ) -> None:
        _write_baselines((10, 6), (20, EARNED_AT_20))
        thread = ThreadFactory(level=20)
        perks = [ThreadPerkFactory(value=value, min_thread_level=10) for value in values]
        for index in bought:
            with contextlib.suppress(ThreadPerkError):
                buy_thread_perk(thread, perks[index % len(perks)])

        data = ThreadPerkListSerializer(thread_perk_listing(thread)).data

        points = data["points"]
        assert points["earned"] == EARNED_AT_20
        assert points["free"] == max(0, points["earned"] - points["spent"])
        assert points["spent"] == sum(row["points_spent"] for row in data["owned"])
        for row in data["available"]:
            assert row["can_buy"] == (row["points_short"] == 0 and row["requires_held"])
            assert row["points_short"] == max(0, row["cost"] - points["free"])
        owned_ids = {row["perk_id"] for row in data["owned"]}
        assert owned_ids.isdisjoint(row["perk_id"] for row in data["available"])


class HeldReadQueryCountTests(HypothesisTestCase):
    """The sheet's held perks cost the same queries for one thread as for many."""

    @given(extra_threads=st.integers(1, 4), needs_resonance=st.booleans())
    @settings(max_examples=10, deadline=None)
    def test_query_count_does_not_grow_with_threads(
        self, extra_threads: int, needs_resonance: bool
    ) -> None:
        _write_baselines((10, 6), (20, EARNED_AT_20))
        sheet = CharacterSheetFactory()

        def add_thread() -> None:
            thread = ThreadFactory(owner=sheet, level=20)
            perk = ThreadPerkFactory(
                min_thread_level=10,
                resonance=thread.resonance if needs_resonance else None,
                required_resonance_points=1 if needs_resonance else 0,
            )
            ThreadPerkHoldingFactory(thread=thread, perk=perk, points_spent=1)

        add_thread()
        # The table reads are served from memory once read, so the first read would cost
        # the fill and the second would not; both start cold to compare the per-thread cost.
        forget_all_table_reads()
        with CaptureQueriesContext(connection) as one:
            held_perks_for_sheet(sheet)
        for _ in range(extra_threads):
            add_thread()
        forget_all_table_reads()
        with CaptureQueriesContext(connection) as many:
            groups = HeldThreadPerksSerializer(held_perks_for_sheet(sheet), many=True).data

        assert len(groups) == extra_threads + 1
        assert len(many) == len(one)

    def test_threads_without_perks_and_refunded_perks_are_left_out(self) -> None:
        _write_baselines((10, 6), (20, EARNED_AT_20))
        sheet = CharacterSheetFactory()
        ThreadFactory(owner=sheet, level=20)
        refunded_on = ThreadFactory(owner=sheet, level=20)
        ThreadPerkHoldingFactory(
            thread=refunded_on, perk=ThreadPerkFactory(), refunded_at="2026-01-01T00:00:00Z"
        )

        assert held_perks_for_sheet(sheet) == []
        assert ThreadPerkHolding.objects.filter(thread=refunded_on).count() == 1


class TextLengthTests(HypothesisTestCase):
    """A name or description past its field's length is a field error, and none is otherwise."""

    @given(
        name=st.text(PLAIN_CHARACTERS, max_size=CUSTOM_NAME_MAX_LENGTH + 40),
        description=st.text(PLAIN_CHARACTERS, max_size=60),
    )
    @settings(max_examples=60, deadline=None)
    def test_a_long_name_is_a_name_error(self, name: str, description: str) -> None:
        for serializer in (
            ThreadPerkRenameSerializer(
                data={"custom_name": name, "custom_description": description}
            ),
            ThreadPerkBuySerializer(
                data={
                    "thread": 1,
                    "perk": 1,
                    "custom_name": name,
                    "custom_description": description,
                }
            ),
        ):
            valid = serializer.is_valid()
            assert valid == (len(name.strip()) <= CUSTOM_NAME_MAX_LENGTH)
            if not valid:
                assert set(serializer.errors) == {"custom_name"}

    def test_a_long_description_is_a_description_error(self) -> None:
        serializer = ThreadPerkRenameSerializer(
            data={"custom_description": "x" * (CUSTOM_DESCRIPTION_MAX_LENGTH + 1)}
        )

        assert not serializer.is_valid()
        assert set(serializer.errors) == {"custom_description"}

    def test_the_name_limit_is_the_holdings_own_column_length(self) -> None:
        column = ThreadPerkHolding._meta.get_field("custom_name")

        assert column.max_length == CUSTOM_NAME_MAX_LENGTH


class NewPerksOpenTests(HypothesisTestCase):
    """New perks are open exactly when the climb crosses a perk's level."""

    @given(
        levels=st.lists(st.integers(1, 30), min_size=1, max_size=4),
        old=st.integers(0, 30),
        new=st.integers(0, 30),
    )
    @settings(max_examples=40, deadline=None)
    def test_true_exactly_when_a_perk_level_lies_in_the_climb(
        self, levels: list[int], old: int, new: int
    ) -> None:
        thread = ThreadFactory(level=new)
        for level in levels:
            ThreadPerkFactory(min_thread_level=level)

        crossed = any(old < level <= new for level in levels)

        assert new_perks_open(thread, old) == crossed

    @given(
        per_ten=st.integers(0, 9),
        old=st.integers(0, 30),
        new=st.integers(0, 30),
    )
    @settings(max_examples=40, deadline=None)
    def test_the_imbue_line_names_the_points_the_climb_earned(
        self, per_ten: int, old: int, new: int
    ) -> None:
        """The demo's imbue result reads "10 perk points earned." for a climb that earned 10."""
        # One row per thread level: nothing fills in a level between two rows.
        _write_baselines(*((level, level // 10 * per_ten) for level in range(31)))
        thread = ThreadFactory(level=new)

        gained = max(0, (new // 10 - old // 10) * per_ten)
        _opened, text = perk_lines_after_imbue(thread, old)

        if gained == 0:
            assert "earned" not in text
        elif gained == 1:
            assert text.startswith("1 perk point earned.")
        else:
            assert text.startswith(f"{gained} perk points earned.")
