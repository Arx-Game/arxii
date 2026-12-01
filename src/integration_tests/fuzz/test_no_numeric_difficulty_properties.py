"""Fuzz: no difficulty a player reads is a bare number (#5373).

Rule 1 of the issue, in the maintainer's words: "Numbers divorced of context have no meaning
to players - names can help guide them to what things *should* be." A difficulty is read as a
word and the whole rank gap, "Hard (-1)", never as a count of points.

Each example rolls a check at a generated difficulty with generated modifiers and then writes
the roll every way a player reads it: the card before the roll, the telnet card line, the
roll's line, the line that calls for the check, the wheel's title and heading, and the web
payloads of the card and the wheel. Check, roller and label names here hold no digits, and a
chart's name is staff's own word, so a digit anywhere in a line outside the parenthesised gap
is a point total that leaked. The seeded check tables live once in ``setUpTestData`` (a
Hypothesis test's own ``setUp`` runs outside any transaction, so it would leak rows between
examples).
"""

from __future__ import annotations

import re

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSourceKind
from world.checks.display import describe_check
from world.checks.factories import CheckTypeFactory
from world.checks.serializers import CheckCardSerializer
from world.checks.services import perform_check_with_modifiers
from world.checks.text import call_text, card_text, result_text
from world.checks.theater import build_wheel_payload
from world.checks.types import ModifierContribution
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import ResultChart

KINDS = tuple(ModifierSourceKind)

#: A gap as the text form writes it: "0", "+3" or "−3", in parentheses.
GAP = re.compile(r"\((?:0|[+−]\d+)\)")

#: Keys that would carry a difficulty as points, in any payload a player is sent.
POINT_KEYS = frozenset(
    {
        "difficulty",
        "target_difficulty",
        "resolved_difficulty",
        "extra_difficulty",
        "break_free_difficulty",
        "base_difficulty",
        "difficulty_points",
        "difficulty_value",
        "total_points",
        "modifier_total",
        "band",
        "band_label",
    }
)

difficulties = st.integers(min_value=0, max_value=600)
contributions = st.lists(
    st.tuples(st.sampled_from(KINDS), st.integers(min_value=-60, max_value=120)),
    max_size=4,
)
extra_points = st.integers(min_value=-60, max_value=120)


def keys_in(value: object) -> set[str]:
    """Every dictionary key anywhere inside ``value``."""
    if isinstance(value, dict):
        found = set(value)
        for inner in value.values():
            found |= keys_in(inner)
        return found
    if isinstance(value, (list, tuple)):
        found = set()
        for inner in value:
            found |= keys_in(inner)
        return found
    return set()


class NoDifficultyIsABareNumber(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        cls.character = CharacterFactory(db_key="Kell")
        CharacterSheetFactory(character=cls.character)
        cls.check_type = CheckTypeFactory(name="<test check>")

    def assert_only_the_gap_has_digits(self, text: str, where: str) -> None:
        """``text`` has no digit once its parenthesised gap is taken out."""
        self.assertEqual(re.findall(r"\d", GAP.sub("", text)), [], f"{where}: {text!r}")

    @given(difficulties, contributions, extra_points)
    @example(0, [], 0)
    @example(18, [], 0)
    @example(600, [], 0)
    @example(40, [(ModifierSourceKind.CONDITION, 120)], -60)
    @settings(max_examples=60, deadline=None)
    def test_no_line_or_payload_a_player_reads_carries_a_point_number(
        self, difficulty: int, rows: list[tuple[str, int]], extra: int
    ) -> None:
        """A player never sees a difficulty as a bare number (rule 1)."""
        labelled = [
            ModifierContribution(source_kind=kind, source_label=f"<modifier {index}>", value=value)
            for index, (kind, value) in enumerate(rows)
        ]
        card = describe_check(
            self.character,
            self.check_type,
            difficulty,
            extra_modifiers=extra,
            extra_contributions=labelled,
        )
        result = perform_check_with_modifiers(
            self.character,
            self.check_type,
            difficulty,
            extra,
            extra_contributions=labelled,
        )
        wheel = build_wheel_payload(
            title="<test check>",
            check_result=result,
            rows=(),
            selected=None,
            landed_outcome=result.outcome,
            hidden_ids=frozenset(),
            roller=None,
        )

        self.assert_only_the_gap_has_digits(card_text(card, title="<Climb>"), "telnet card")
        self.assert_only_the_gap_has_digits(
            result_text(result, who="Kell", outcome_label="<Fall>"), "roll line"
        )
        self.assert_only_the_gap_has_digits(
            call_text(
                "<test check>",
                card.difficulty_word,
                card.rank_gap,
                caller="Ravenna",
            ),
            "call line",
        )
        self.assert_only_the_gap_has_digits(
            call_text("<test check>", None, None, caller="Ravenna", targets=["Kell"]),
            "room's call line",
        )
        for field in ("title", "check_name", "difficulty_word"):
            self.assertEqual(re.findall(r"\d", str(wheel[field] or "")), [], f"wheel {field}")
        self.assertEqual(re.findall(r"\d", card.difficulty_word or ""), [], "card word")

        card_payload = CheckCardSerializer(card).data
        for name, payload in (("card", card_payload), ("wheel", wheel)):
            self.assertEqual(keys_in(payload) & POINT_KEYS, set(), f"{name} payload")
            self.assertIsInstance(payload["rank_gap"], (int, type(None)), f"{name} gap")
