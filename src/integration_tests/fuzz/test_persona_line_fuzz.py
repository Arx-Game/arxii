"""Fuzz: the rules for a perk or scar line told about a persona hold (#5403).

Players type these lines, so the filler is fed arbitrary text. The rules come from #5403:
call 97 ("templates fill ``{name} {they} {them} {their}`` and one verb in braces, which
agrees with the word before it"), call 72 (a persona with no pronouns uses they/them), and
the ``world.conditions.line_filler`` docstrings. Expected results are built beside the
generated text from plain string joins and a hand-written verb table, never by calling the
code under test:

- it never raises and returns None or a str, whatever the text, name and pronouns;
- literal text (each brace doubled), slots and verbs fill to the same pieces joined, a
  capital slot with a capital first letter, a verb agreeing with the subject slot before
  it, and a filled-in value never read again as markup;
- nothing else in braces runs: any other field or a stray brace is refused;
- a verb with no subject slot before it is refused;
- a line is refused at save exactly when it cannot be filled;
- a blank line, and a blank name or pronoun where one is used, give None.
"""

from __future__ import annotations

import unittest

from hypothesis import given, strategies as st

from world.conditions.line_filler import fill_persona_line, persona_line_problem

# (as written, after a singular subject, after the pronoun "they")
VERBS = (
    ("touches", "touches", "touch"),
    ("touch", "touches", "touch"),
    ("leaves", "leaves", "leave"),
    ("carries", "carries", "carry"),
    ("is", "is", "are"),
    ("are", "is", "are"),
    ("was", "was", "were"),
    ("has", "has", "have"),
    ("does", "does", "do"),
    ("goes", "goes", "go"),
    ("find", "finds", "find"),
    ("finds", "finds", "find"),
    ("bind", "binds", "bind"),
    ("binds", "binds", "bind"),
    ("feed", "feeds", "feed"),
    ("feeds", "feeds", "feed"),
    ("lay", "lays", "lay"),
    ("lays", "lays", "lay"),
    ("walked", "walked", "walked"),
    ("must", "must", "must"),
    ("will", "will", "will"),
)

# Slot as written -> which of the persona's words it takes.
SLOTS = {
    "name": "name",
    "they": "subject",
    "them": "object",
    "their": "possessive",
    "Name": "name",
    "They": "subject",
    "Them": "object",
    "Their": "possessive",
}
SUBJECT_SLOTS = ("name", "they", "Name", "They")
OTHER_SLOTS = ("them", "their", "Them", "Their")

WORD_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,!?'-;:{}"

# No whitespace, so joining pieces with one space leaves no edge whitespace to strip.
literals = st.text(alphabet=WORD_ALPHABET, min_size=1, max_size=10)
words = st.text(alphabet=WORD_ALPHABET + " ", min_size=1, max_size=12).filter(
    lambda value: value == value.strip()
)
pronoun_sets = st.fixed_dictionaries(
    {
        "subject": st.one_of(st.sampled_from(["they", "They", "she", "he", "xe", "it"]), words),
        "object": words,
        "possessive": words,
    }
)
good_pieces = st.lists(
    st.one_of(
        st.tuples(st.just("lit"), literals),
        st.tuples(st.just("slot"), st.sampled_from(list(SLOTS))),
        st.tuples(st.just("verb"), st.sampled_from(VERBS)),
    ),
    min_size=1,
    max_size=8,
)
bad_fields = st.sampled_from(
    [
        "{nobody}",
        "{bearer}",
        "{NAME}",
        "{Touches}",
        "{isn't}",
        "{name.__class__}",
        "{they[0]}",
        "{name!r}",
        "{their:>10}",
        "{touches!s}",
        "{name:}",
        "{They:}",
        "{their:}",
        "{touches:}",
        "{}",
        "{0}",
        "{ }",
        "{ name }",
        "{name{they}}",
        "{",
        "}",
    ]
)
slot_like_text = st.lists(
    st.sampled_from(
        ["{", "}", "name", "they", "Their", "them", "touches", "zzz", " ", "!r", ":", ".x"]
    ),
    max_size=12,
).map("".join)


def _line_and_expected(pieces: list, name: str, pronouns: dict[str, str]) -> tuple[str, str]:
    """The typed line for ``pieces`` and what filling it must give.

    A verb with no subject slot before it is left out of both.
    """
    forms = {"name": name, **pronouns}
    plural_they = pronouns["subject"].lower() == "they"
    subject = None
    typed: list[str] = []
    filled: list[str] = []
    for kind, value in pieces:
        if kind == "lit":
            typed.append(value.replace("{", "{{").replace("}", "}}"))
            filled.append(value)
        elif kind == "slot":
            typed.append("{" + value + "}")
            word = forms[SLOTS[value]]
            filled.append(word[0].upper() + word[1:] if value[0].isupper() else word)
            if value in SUBJECT_SLOTS:
                subject = value.lower()
        elif subject is not None:
            written, singular, plural = value
            typed.append("{" + written + "}")
            filled.append(plural if subject == "they" and plural_they else singular)
    return " ".join(typed), " ".join(filled)


class FillingAPersonaLineHoldsItsContract(unittest.TestCase):
    @given(
        st.text(max_size=60),
        st.text(max_size=10),
        st.fixed_dictionaries(
            dict.fromkeys(("subject", "object", "possessive"), st.text(max_size=6))
        ),
    )
    def test_it_never_raises_and_gives_none_or_text(self, text, name, pronouns) -> None:
        result = fill_persona_line(text, name, pronouns)

        self.assertTrue(result is None or isinstance(result, str))
        self.assertIsInstance(persona_line_problem(text), str)

    @given(good_pieces, words, pronoun_sets)
    def test_slots_and_verbs_fill_to_the_pieces_joined(self, pieces, name, pronouns) -> None:
        line, expected = _line_and_expected(pieces, name, pronouns)

        self.assertEqual(persona_line_problem(line), "")
        self.assertEqual(fill_persona_line(line, name, pronouns), expected or None)

    @given(good_pieces, words)
    def test_a_persona_with_no_pronouns_uses_they_them(self, pieces, name) -> None:
        they = {"subject": "they", "object": "them", "possessive": "their"}
        line, expected = _line_and_expected(pieces, name, they)

        self.assertEqual(fill_persona_line(line, name), expected or None)

    @given(good_pieces, words, pronoun_sets, bad_fields, st.integers(min_value=0, max_value=8))
    def test_anything_else_in_braces_is_refused(
        self, pieces, name, pronouns, bad, position
    ) -> None:
        line, _expected = _line_and_expected(pieces, name, pronouns)
        parts = line.split(" ")
        parts.insert(min(position, len(parts)), bad)
        line = " ".join(parts)

        self.assertNotEqual(persona_line_problem(line), "")
        self.assertIsNone(fill_persona_line(line, name, pronouns))

    @given(
        st.lists(st.sampled_from(["Frost", *("{" + slot + "}" for slot in OTHER_SLOTS)])),
        st.sampled_from(VERBS),
        st.sampled_from(SUBJECT_SLOTS),
    )
    def test_a_verb_with_no_subject_before_it_is_refused(self, before, verb, subject) -> None:
        line = " ".join([*before, "{" + verb[0] + "}", "{" + subject + "}"])

        self.assertNotEqual(persona_line_problem(line), "")
        self.assertIsNone(fill_persona_line(line, "Rook"))

    @given(slot_like_text)
    def test_a_line_is_refused_exactly_when_it_cannot_be_filled(self, text) -> None:
        refused = persona_line_problem(text) != ""
        unfillable = bool(text.strip()) and fill_persona_line(text, "Rook") is None

        self.assertEqual(refused, unfillable)

    @given(st.sampled_from(list(SLOTS)), st.text(alphabet=" \t\n", max_size=3))
    def test_a_blank_word_where_one_is_used_gives_none(self, slot, blank) -> None:
        words_of = {"name": "Rook", "subject": "she", "object": "her", "possessive": "her"}
        words_of[SLOTS[slot]] = blank
        name = words_of.pop("name")

        self.assertIsNone(fill_persona_line("Frost {" + slot + "}", name, words_of))

    @given(st.text(alphabet=" \t\n\r", max_size=10))
    def test_a_blank_line_saves_and_gives_none(self, text) -> None:
        self.assertEqual(persona_line_problem(text), "")
        self.assertIsNone(fill_persona_line(text, "Rook"))
