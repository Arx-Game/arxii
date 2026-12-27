"""Fuzz: reveries and the lift they buy, as properties (#5381).

The maintainer's rules, from the issue:

    34. "A character holds up to 7. A new character holds none. A card may raise the limit."
    36. "One reverie can be spent on a roll. It lifts the final result one tier."
    37. "Two tiers are added above Critical Success: Spectacular Success, then Inhumanly
        Successful."
    38. "A character earns at most 3 a week: one for the first roll tagged with a like that
        succeeds, one for the first roll tagged with a struggle that succeeds, and one for the
        first written progress on a goal."
    39. "A card may raise how many reveries one of those three sources gives in a week. The
        weekly total is the sum of the three sources and never a separate number."
    41. "While a character holds 7, an earning is not used up. It waits until the character
        holds fewer than 7."

and its three stated properties: "A reverie lifts a result by one tier at most.", "A character
never holds more reveries than the limit." and "No source pays more reveries in a week than it
allows." The oracles below are written from those sentences, never read back from the code.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.services import perform_check
from world.checks.test_helpers import force_check_outcome
from world.game_clock.week_services import advance_game_week, get_current_game_week
from world.mechanics.constants import (
    REVERIE_CATEGORY_NAME,
    REVERIE_GOALS_PER_WEEK_TARGET_NAME,
    REVERIE_HELD_LIMIT_TARGET_NAME,
    REVERIE_LIKES_PER_WEEK_TARGET_NAME,
    REVERIE_STRUGGLES_PER_WEEK_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.quirks.constants import EntryKind
from world.quirks.models import ReverieEarning, ReveriePool
from world.quirks.services import (
    earn_reverie,
    reverie_limit,
    reveries_held,
    reveries_per_week,
    spend_reverie,
)
from world.traits.models import CheckOutcome

#: Rule 37 and the five tiers below it, worst to best, with the level each sits at.
LADDER: tuple[tuple[str, int], ...] = (
    ("Critical Failure", -2),
    ("Failure", -1),
    ("Partial Success", 0),
    ("Success", 1),
    ("Critical Success", 2),
    ("Spectacular Success", 3),
    ("Inhumanly Successful", 4),
)

BASE_LIMIT = 7
BASE_PER_WEEK = 1
SOURCES: tuple[str, ...] = (EntryKind.LIKE, EntryKind.STRUGGLE, EntryKind.GOAL)
SOURCE_LEVERS = {
    EntryKind.LIKE: REVERIE_LIKES_PER_WEEK_TARGET_NAME,
    EntryKind.STRUGGLE: REVERIE_STRUGGLES_PER_WEEK_TARGET_NAME,
    EntryKind.GOAL: REVERIE_GOALS_PER_WEEK_TARGET_NAME,
}

#: What a play session does to a character's reveries: an earning from one source, a
#: reverie spent on a roll, or the game week turning over.
steps = st.lists(
    st.one_of(
        st.sampled_from(SOURCES).map(lambda source: ("earn", source)),
        st.just(("spend", "")),
        st.just(("week", "")),
    ),
    max_size=30,
)


class ALiftMovesAResultByThatManyTiers(HypothesisTestCase):
    """Rule 36, for any set of tiers a database holds and any lift a caller passes."""

    @settings(max_examples=30)
    @given(
        present=st.sets(st.sampled_from(LADDER), min_size=1),
        data=st.data(),
        lift=st.integers(0, 5),
    )
    def test_the_result_moves_up_exactly_the_lift_and_stops_at_the_top(
        self, present: set[tuple[str, int]], data: st.DataObject, lift: int
    ) -> None:
        tiers = sorted(present, key=lambda tier: tier[1])
        rolled_index = data.draw(st.integers(0, len(tiers) - 1))
        rows = [
            CheckOutcome.objects.create(name=name, success_level=level) for name, level in tiers
        ]
        sheet = CharacterSheetFactory()
        check_type = CheckTypeFactory()

        with force_check_outcome(rows[rolled_index]):
            result = perform_check(sheet.character, check_type, outcome_lift=lift)

        # One tier for each point of lift, and never past the best tier there is.
        expected_index = min(rolled_index + lift, len(tiers) - 1)
        assert result.outcome == rows[expected_index]
        moved = rows.index(result.outcome) - rolled_index
        assert 0 <= moved <= lift
        if lift == 0:
            assert result.outcome == rows[rolled_index]


class ReveriesHeldAndEarned(HypothesisTestCase):
    """Rules 34, 38, 39 and 41 over any sequence of earnings, spends and new weeks."""

    @settings(max_examples=30)
    @given(
        steps=steps,
        limit_lever=st.integers(-9, 4),
        source_levers=st.fixed_dictionaries(dict.fromkeys(SOURCES, st.integers(-5, 2))),
        start_fraction=st.floats(0, 1),
    )
    @example(
        steps=[("earn", source) for source in SOURCES for _ in range(2)],
        limit_lever=0,
        source_levers={EntryKind.LIKE: 0, EntryKind.STRUGGLE: 0, EntryKind.GOAL: 0},
        start_fraction=0.0,
    )
    @example(
        steps=[("earn", EntryKind.LIKE)] * 3 + [("earn", EntryKind.STRUGGLE)] * 2,
        limit_lever=0,
        source_levers={EntryKind.LIKE: 1, EntryKind.STRUGGLE: 0, EntryKind.GOAL: 0},
        start_fraction=0.0,
    )
    @example(
        steps=[("earn", EntryKind.GOAL)],
        limit_lever=-9,
        source_levers={EntryKind.LIKE: 0, EntryKind.STRUGGLE: 0, EntryKind.GOAL: -5},
        start_fraction=0.0,
    )
    @example(
        steps=[("earn", EntryKind.GOAL)],
        limit_lever=0,
        source_levers={EntryKind.LIKE: 0, EntryKind.STRUGGLE: 0, EntryKind.GOAL: -5},
        start_fraction=0.0,
    )
    def test_a_character_never_holds_more_than_the_limit_or_is_paid_past_a_source(
        self,
        steps: list[tuple[str, str]],
        limit_lever: int,
        source_levers: dict[str, int],
        start_fraction: float,
    ) -> None:
        sheet = CharacterSheetFactory()
        if limit_lever:
            grant_lever(sheet, REVERIE_CATEGORY_NAME, REVERIE_HELD_LIMIT_TARGET_NAME, limit_lever)
        for source, lever in source_levers.items():
            if lever:
                grant_lever(sheet, REVERIE_CATEGORY_NAME, SOURCE_LEVERS[source], lever)

        # Rule 34 and rule 39, with what cards add: nothing counts below zero.
        limit = max(0, BASE_LIMIT + limit_lever)
        allowed = {source: max(0, BASE_PER_WEEK + source_levers[source]) for source in SOURCES}
        assert reverie_limit(sheet) == limit
        assert {source: reveries_per_week(sheet, source) for source in SOURCES} == allowed

        # She starts anywhere from none to her limit; a new character has no row at all.
        held = int(limit * start_fraction)
        if held:
            ReveriePool.objects.create(character=sheet, held=held)
        paid = dict.fromkeys(SOURCES, 0)

        for step, source in steps:
            if step == "week":
                advance_game_week()
                paid = dict.fromkeys(SOURCES, 0)
            elif step == "spend":
                # A reverie is spent only when one is held.
                assert spend_reverie(sheet) == (held > 0)
                held = max(0, held - 1)
            else:
                # Rule 38 and rule 41: a source pays while it has count left this week and
                # she holds fewer than her limit; otherwise nothing is used up.
                pays = held < limit and paid[source] < allowed[source]
                assert earn_reverie(sheet, source) == pays
                if pays:
                    held += 1
                    paid[source] += 1

            assert reveries_held(sheet) == held
            assert 0 <= held <= limit
            assert all(paid[source] <= allowed[source] for source in SOURCES)

        # What the last week's rows hold is what was paid in it, source by source.
        this_week = dict(
            ReverieEarning.objects.filter(
                character=sheet, game_week=get_current_game_week()
            ).values_list("source", "count")
        )
        assert this_week == {source: count for source, count in paid.items() if count}

        # Rule 39: every week's total is the sum of its three sources and nothing more,
        # and no source's row in any week is past what that source allows.
        for week_id in set(
            ReverieEarning.objects.filter(character=sheet).values_list("game_week_id", flat=True)
        ):
            rows = dict(
                ReverieEarning.objects.filter(character=sheet, game_week_id=week_id).values_list(
                    "source", "count"
                )
            )
            assert set(rows) <= set(SOURCES)
            assert all(rows[source] <= allowed[source] for source in rows)
            assert sum(rows.values()) <= sum(allowed.values())
