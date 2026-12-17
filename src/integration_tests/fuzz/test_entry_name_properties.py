"""Fuzz: the name of a kind of quirk is written in one place on the server (#5381).

The rule, from the owner's ruling of 2026-12-05 that renamed the negative quirk from
"Hang-up" to "Struggle", and from the maintainer's rule he relayed with it:

    "A cosmetic change such as a name should be incredibly simple, and when it is not,
    the architecture is wrong."

and as ``world.secrets.constants.EntryNames`` states it:

    "Every sentence, label, heading, help text and telnet word that names a kind is put
    together from them, so giving a kind another name for players is a change to its one
    row here."

So for any other name, a kind renamed in its one row reads renamed in every text below,
and nothing else about the text changes. The oracle is the text as it read before, with
the old name swapped for the new one by hand; a sentence that typed the name out would
keep the old one and fail.

What this cannot reach is a text built when its module loads: the labels of ``QuirkKind``
and ``EntryKind``, a model's help text, the admin labels in ``world.progression.types``
and ``SecretProvenance``, the seeded copy rows and a command's aliases. Each of those is
written from the same rows in its source, and ``FixedAtLoadTests`` checks the ones a
player or staff member reads against the rows as they stand.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from django.test import SimpleTestCase
from hypothesis import given, settings, strategies as st

from commands.account.sheet import CmdSheet, sheet_help
from commands.goals import CmdGoal, goal_help
from commands.quirks import CmdLike, CmdQuirk, CmdStruggle, kind_words, quirk_help, quirk_list_lines
from world.mechanics import levers
from world.mechanics.constants import (
    REVERIE_CATEGORY_NAME,
    REVERIE_LIKES_PER_WEEK_TARGET_NAME,
    REVERIE_STRUGGLES_PER_WEEK_TARGET_NAME,
    TAGGED_CHECK_TIER_CATEGORY_NAME,
    TAGGED_CHECK_TIER_LIKE_TARGET_NAME,
    TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME,
    TAGGED_DEVELOPMENT_CATEGORY_NAME,
    TAGGED_DEVELOPMENT_LIKE_TARGET_NAME,
    TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME,
    TAGGED_RESONANCE_CATEGORY_NAME,
    TAGGED_RESONANCE_QUIRK_TARGET_NAME,
)
from world.progression.types import DevelopmentSource
from world.quirks.constants import (
    TAGGED_DEVELOPMENT_DESCRIPTION,
    TAGGED_NOMINATION_DESCRIPTION,
    EntryKind,
    QuirkKind,
)
from world.quirks.models import Quirk, QuirkConfig
from world.quirks.types import QuirkError
from world.secrets.constants import (
    GOAL_ENTRY_NAMES,
    LIKE_ENTRY_NAMES,
    STRUGGLE_ENTRY_NAMES,
    EntryNames,
    SecretProvenance,
)
from world.seeds.character_creation import CG_EXPLANATION_COPY
from world.seeds.levers import category_descriptions

# The levers whose words name a kind of quirk, and the lever categories whose staff
# description does.
QUIRK_LEVERS = (
    (REVERIE_CATEGORY_NAME, REVERIE_LIKES_PER_WEEK_TARGET_NAME),
    (REVERIE_CATEGORY_NAME, REVERIE_STRUGGLES_PER_WEEK_TARGET_NAME),
    (TAGGED_CHECK_TIER_CATEGORY_NAME, TAGGED_CHECK_TIER_LIKE_TARGET_NAME),
    (TAGGED_CHECK_TIER_CATEGORY_NAME, TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME),
    (TAGGED_DEVELOPMENT_CATEGORY_NAME, TAGGED_DEVELOPMENT_LIKE_TARGET_NAME),
    (TAGGED_DEVELOPMENT_CATEGORY_NAME, TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME),
    (TAGGED_RESONANCE_CATEGORY_NAME, TAGGED_RESONANCE_QUIRK_TARGET_NAME),
)
QUIRK_LEVER_CATEGORIES = (
    REVERIE_CATEGORY_NAME,
    TAGGED_CHECK_TIER_CATEGORY_NAME,
    "crashout",
    TAGGED_DEVELOPMENT_CATEGORY_NAME,
    TAGGED_RESONANCE_CATEGORY_NAME,
)

# "Goals can be changed as often as you like." is the goal help's own sentence, and its
# "like" is not the Like. Swapping the name by hand would change it, so the help is left
# out when the Like is the kind renamed.
TEXTS_WITH_AN_UNRELATED_LIKE = frozenset({"telnet: help goal"})


@contextmanager
def renamed(names: EntryNames, singular: str, plural: str) -> Iterator[None]:
    """Give one kind another name for the length of the block, in its one row.

    The row is a frozen dataclass every module holds by reference, so the change is made
    in place and put back, the way an edit to the row's line would reach them all.
    """
    before = (names.singular, names.plural)
    object.__setattr__(names, "singular", singular)
    object.__setattr__(names, "plural", plural)
    try:
        yield
    finally:
        object.__setattr__(names, "singular", before[0])
        object.__setattr__(names, "plural", before[1])


def texts_people_read() -> dict[str, str]:
    """Every text put together at the moment it is read, by where a person meets it."""
    readings = levers._build_readings()
    descriptions = category_descriptions()
    texts = {
        "refusal: unknown kind": QuirkError.unknown_kind().user_message,
        "refusal: unknown quirk": QuirkError.unknown_quirk().user_message,
        "refusal: quirk not active": QuirkError.quirk_not_active().user_message,
        "refusal: unknown reverie source": QuirkError.unknown_reverie_source().user_message,
        "telnet: help quirk": quirk_help(),
        "telnet: help goal": goal_help(),
        "telnet: help sheet": sheet_help(),
        "telnet: the list": "\n".join(quirk_list_lines([])),
        "telnet: the words typed": " ".join(kind_words()),
    }
    for kind in EntryKind:
        texts[f"XP record: {kind.value}"] = TAGGED_NOMINATION_DESCRIPTION.format(
            entry=kind.names.with_article
        )
    for kind in QuirkKind:
        texts[f"development record: {kind.value}"] = TAGGED_DEVELOPMENT_DESCRIPTION.format(
            entry=kind.names.with_article
        )
    for category, target in QUIRK_LEVERS:
        texts[f"lever reading: {category}/{target}"] = readings[(category, target)].words
    for category in QUIRK_LEVER_CATEGORIES:
        texts[f"lever description: {category}"] = descriptions[category]
    return texts


def one_spacing(text: str) -> str:
    """A help text pads its columns to the words' length; the spacing is not the wording."""
    return " ".join(text.split())


# A name that starts with a consonant keeps the article "a", so the swap by hand stays a
# swap of the one word. Small letters after a capital, as a name is written.
other_names = st.builds(
    lambda first, rest: first.upper() + rest,
    st.sampled_from("bcdfgmnprtvz"),
    st.text(alphabet="aeiounrstm", min_size=3, max_size=8),
).filter(
    lambda name: all(
        row.lower not in name.lower() and name.lower() not in row.plural_lower
        for row in (LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES, GOAL_ENTRY_NAMES)
    )
)


class ARenamedKindReadsRenamedEverywhere(SimpleTestCase):
    """One row holds a kind's name; every text read at the time follows it."""

    @settings(max_examples=25, deadline=None)
    @given(
        names=st.sampled_from([LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES]),
        new_name=other_names,
    )
    def test_every_text_follows_the_one_row(self, names: EntryNames, new_name: str) -> None:
        old_name = names.singular
        before = texts_people_read()
        with renamed(names, new_name, f"{new_name}s"):
            after = texts_people_read()
        named_it = 0
        for where, text in before.items():
            if names is LIKE_ENTRY_NAMES and where in TEXTS_WITH_AN_UNRELATED_LIKE:
                continue
            by_hand = text.replace(old_name, new_name).replace(old_name.lower(), new_name.lower())
            with self.subTest(where=where, renamed=f"{old_name} to {new_name}"):
                self.assertEqual(one_spacing(after[where]), one_spacing(by_hand))
            named_it += by_hand != text
        # The check above passes for a text that never named the kind, so make sure the
        # texts gathered here do name it.
        self.assertGreaterEqual(named_it, 12)

    def test_the_names_are_back_after_the_block(self) -> None:
        with renamed(STRUGGLE_ENTRY_NAMES, "Vexation", "Vexations"):
            self.assertEqual(QuirkKind.STRUGGLE.names.with_article, "a vexation")
        self.assertEqual(texts_people_read()["telnet: the words typed"], "like struggle")


class FixedAtLoadTests(SimpleTestCase):
    """Texts built when their module loads are written from the same rows."""

    def test_a_kinds_label_is_its_rows_name(self) -> None:
        for kind in EntryKind:
            self.assertEqual(kind.label, kind.names.singular)
        for kind in QuirkKind:
            self.assertEqual(kind.label, EntryKind(kind.value).label)

    def test_the_command_answers_to_the_words_of_each_kind(self) -> None:
        # Evennia keeps a command's aliases in an order of its own.
        self.assertCountEqual(
            [
                *CmdQuirk.aliases,
                *CmdLike.aliases,
                *CmdStruggle.aliases,
                CmdLike.key,
                CmdStruggle.key,
            ],
            ["quirks", *(word for kind in QuirkKind for word in _typed(kind.names))],
        )
        for command, text in (
            (CmdQuirk, quirk_help),
            (CmdLike, quirk_help),
            (CmdStruggle, quirk_help),
            (CmdGoal, goal_help),
            (CmdSheet, sheet_help),
        ):
            self.assertEqual(command.__doc__, text())

    def test_the_seeded_headings_and_the_staff_labels_use_the_rows(self) -> None:
        self.assertEqual(
            CG_EXPLANATION_COPY["finaltouches_struggles_heading"], STRUGGLE_ENTRY_NAMES.plural
        )
        self.assertEqual(CG_EXPLANATION_COPY["finaltouches_likes_heading"], LIKE_ENTRY_NAMES.plural)
        self.assertEqual(DevelopmentSource.TAGGED_CHECK.label, "Like or Struggle")
        self.assertEqual(
            SecretProvenance.PERSONAL_ENTRY.label, "Personal entry (a like, a struggle or a goal)"
        )
        self.assertEqual(Quirk._meta.get_field("kind").help_text, "A like or a struggle.")
        self.assertIn(
            STRUGGLE_ENTRY_NAMES.plural_lower,
            QuirkConfig._meta.get_field("struggle_reveries_per_week").help_text,
        )


def _typed(names: EntryNames) -> tuple[str, str]:
    return names.typed_word, names.typed_plural
