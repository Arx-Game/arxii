"""Fuzz: ``@`` reads the longest name of somebody here that the line spells out in full (#5703).

The rule, from the issue:

    "After ``@``, the longest name of somebody here that the line spells out in full is the
    target. Upper and lower case do not matter. When no full name fits, ``@`` reads one word,
    as it does today. A list still works."

The names are drawn from a few words, so one name is often the start of another ("Ser",
"Ser Aldric", "Ser Aldric Vane") and the line often goes on with a word that would make a
longer one. "As it does today" is held against the pattern the parser used before #5703.
"""

from __future__ import annotations

import re
import unittest

from hypothesis import example, given, strategies as st

from commands.parsing import read_target_list

WORDS = ("Ser", "Aldric", "Vane", "Nyx", "Vanes", "of", "Éowyn", "Jean-Luc")
words = st.sampled_from(WORDS)
# Whole names: words, and a masked name in its brackets.
plain_names = st.lists(words, min_size=1, max_size=3).map(" ".join)
names = st.one_of(plain_names, plain_names.map(lambda name: f"<{name}>"))
people = st.lists(names, min_size=1, max_size=6, unique_by=str.lower)
rests = st.lists(words, min_size=1, max_size=4).map(" ".join)
cases = st.sampled_from((str, str.lower, str.upper))

# The one-word list the parser read before #5703.
ONE_WORD_LIST = re.compile(r"^(@[\w-]+(?:\s*,\s*@[\w-]+)*)\s+(.*)", re.DOTALL)


def spelled_by(line: str, here: list[str]) -> list[str]:
    """The names of ``here`` that ``line`` opens with, word for word (the oracle)."""
    typed = line.lower().split()
    return [name for name in here if typed[: len(name.split())] == name.lower().split()]


class TargetListProperties(unittest.TestCase):
    @given(people, st.data(), rests, cases)
    def test_the_longest_name_spelled_in_full_is_the_target(
        self, here: list[str], data: st.DataObject, rest: str, case
    ) -> None:
        typed = case(data.draw(st.sampled_from(here)))
        line = f"{typed} {rest}"
        listed = read_target_list(f"@{line}", here)
        # A name the whole line spells leaves no words to say, so the line opens with no list.
        longest = max(spelled_by(line, here), key=len)
        if longest.lower() == line.lower():
            self.assertIsNone(listed)
            return
        assert listed is not None
        remaining, [target] = listed
        self.assertEqual(target.lower(), longest.lower())
        self.assertEqual(f"{target} {remaining}", line)

    @given(st.lists(names, min_size=1, max_size=4), st.sampled_from((",", ", ", " , ")), cases)
    def test_a_list_names_each_of_them(self, here: list[str], comma: str, case) -> None:
        typed = [case(name) for name in here]
        line = comma.join(f"@{name}" for name in typed) + " waves."
        self.assertEqual(read_target_list(line, here), ("waves.", typed))

    @given(
        st.lists(st.sampled_from((*WORDS, "@", ",", " ", "'s", ".", "<", ">")), max_size=9).map(
            "".join
        )
    )
    @example("Bob ,@ waves")
    @example("Bob ,@Nyx.x waves")
    @example("Bob's sword")
    def test_with_nobody_named_in_full_one_word_is_read_as_before(self, text: str) -> None:
        line = f"@{text}"
        before = ONE_WORD_LIST.match(line)
        expected = before and (
            before.group(2).strip(),
            [name.strip().lstrip("@") for name in before.group(1).split(",")],
        )
        self.assertEqual(read_target_list(line, []), expected)

    @given(people, rests)
    def test_a_name_ends_where_the_word_does(self, here: list[str], rest: str) -> None:
        # Nobody's name has these letters, so no name of ``here`` is spelled in full.
        for name in here:
            listed = read_target_list(f"@{name}zz {rest}", [name])
            if listed is not None:
                self.assertNotIn(name.lower(), [target.lower() for target in listed[1]])
