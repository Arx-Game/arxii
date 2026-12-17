"""Fuzz: a thing is struck by the words it is called (#5350).

``StrikeableThing`` finds a thing by what a player types: the whole key, the key without its
leading article, or any one word of it, in any case. A word that begins none of its names
finds nothing.
"""

from __future__ import annotations

from types import SimpleNamespace
import unittest

from hypothesis import assume, given, strategies as st

from actions.definitions.fight_shapes import _names_of_thing
from actions.inputs.shapes import best_named

words = st.text(alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz"), min_size=3, max_size=8)
articles = st.sampled_from(["a", "an", "the"])


def _find(key: str, typed: str) -> list[SimpleNamespace]:
    thing = SimpleNamespace(key=key)
    return best_named(typed, [thing], _names_of_thing)


class ThingNames(unittest.TestCase):
    @given(article=articles, name=st.lists(words, min_size=1, max_size=3))
    def test_every_word_of_a_thing_finds_it_in_any_case(
        self, article: str, name: list[str]
    ) -> None:
        key = f"{article} {' '.join(name)}"

        for word in name:
            self.assertEqual(len(_find(key, word.upper())), 1, (key, word))
        self.assertEqual(len(_find(key, " ".join(name))), 1)
        self.assertEqual(len(_find(key, key)), 1)

    @given(article=articles, name=st.lists(words, min_size=1, max_size=3), other=words)
    def test_a_word_that_begins_none_of_its_names_never_finds_it(
        self, article: str, name: list[str], other: str
    ) -> None:
        key = f"{article} {' '.join(name)}"
        names = [each.lower() for each in _names_of_thing(SimpleNamespace(key=key))]
        assume(not any(each.startswith(other) for each in names))

        self.assertEqual(_find(key, other), [])
