"""Fuzz: what a player can type never breaks the command layer (#3657).

The parser every telnet command runs its input through (``split_switches``) and the command
handler itself are fed arbitrary text. The properties are the contracts the commands rely on,
not the parser's own output: a switch is lower-case and never empty, the rest of the line
survives, and an unknown line is answered, never raised.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import re
from types import SimpleNamespace
from typing import Any, ClassVar
import unittest
from unittest.mock import MagicMock, patch

from django.core.exceptions import ObjectDoesNotExist
from django.db import models
from django.test import tag
from evennia import CmdSet
from evennia.utils.ansi import strip_ansi
from hypothesis import assume, example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.base import Action
from actions.constants import CANNOT_SEE_THEM_MESSAGE
from actions.errors import TARGET_MISSING_MESSAGE, InputRefused
from actions.inputs.binding import bind_inputs
from actions.inputs.kinds import (
    Choice,
    Flag,
    InputKind,
    Number,
    Pair,
    PairValue,
    Record,
    Target,
    Text,
    Tool,
)
from actions.inputs.shapes import Shape
from actions.registry import ACTIONS_BY_KEY
from actions.types import ActionContext, ActionResult, TargetType
from commands.command import ArxCommand, split_switches
from commands.crafting import CmdCraft
from commands.default_cmdsets import CharacterCmdSet
from commands.syntax.forms import (
    Form,
    ParsedLine,
    Slot,
    _holds_text,
    _reads,
    _split_switches,
    _take_options,
    parse_line,
)
from commands.syntax.usage import usage_line, usage_lines
from integration_tests.harness import JourneyCase
from world.seeds.social_actions import ensure_social_action_templates

printable_lines = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",)), min_size=0, max_size=80
)
letters = st.characters(whitelist_categories=("Ll", "Lu"))
typed = st.characters(whitelist_categories=("Lu", "Ll", "Nd", "Po", "Zs"))
# What the database can hold. A Text input refuses the rest (#5759), which
# ``fuzz/test_player_words_fuzz.py`` asserts.
storable = st.characters(blacklist_categories=("Cs",), blacklist_characters="\0")


class SplitSwitchesHoldsItsContract(unittest.TestCase):
    @given(printable_lines)
    def test_never_raises_and_switches_are_clean(self, args: str) -> None:
        switches, rest = split_switches(args)
        for switch in switches:
            self.assertTrue(switch, "an empty switch")
            self.assertNotIn("/", switch)
            self.assertNotIn("=", switch)  # ``/sermon=The Tide`` is the switch ``sermon``
            self.assertEqual(switch, switch.lower())
        self.assertIsInstance(rest, str)

    @given(printable_lines)
    def test_input_without_a_leading_slash_comes_back_unchanged(self, args: str) -> None:
        assume(not args.startswith("/"))
        self.assertEqual(split_switches(args), ([], args))

    @given(
        st.lists(st.text(alphabet=letters, min_size=1), min_size=1, max_size=4),
        printable_lines,
    )
    def test_typed_switches_are_recovered_in_order(self, switches: list[str], rest: str) -> None:
        line = "/" + "/".join(switches) + (" " + rest if rest else "")
        got, got_rest = split_switches(line)
        self.assertEqual(got, [s.lower() for s in switches])
        if rest:
            self.assertEqual(got_rest.strip(), rest.strip())


class UnknownLinesAreAnsweredNeverRaised(HypothesisTestCase, JourneyCase):
    """The handler's own contract: whatever is typed, the player hears back."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room()
        self.ysmay = self.make_player("Ysmay", room=self.room)

    @given(st.text(alphabet=typed, min_size=1, max_size=40))
    def test_a_line_that_matches_no_command_is_refused_with_a_reply(self, line: str) -> None:
        # No command key or alias starts with "zzqx", so the typed line can
        # match nothing: this is the handler's no-match path and only that.
        assume(line.strip())
        told = self.telnet(self.ysmay, "zzqx" + line)
        self.assertIn("is not available", told, f"{line!r} was not refused: {told!r}")


# -- forms and the one parser (#5350) ------------------------------------------------
#
# Test-only commands, actions and shapes. A ``Called`` shape admits exactly the names it was
# given, so what a property asserts is the parser's rule, never a real shape's lookup.

NAMES = st.text(alphabet="abcdefgh", min_size=1, max_size=6)
# The letters ``abcdefgh`` cannot spell a clause word, ``to`` or ``'s``.
NAME_WITH_CLAUSE_WORD = st.lists(NAMES, min_size=1, max_size=3).map(" with ".join)
NAME_WITH_POSSESSIVE = st.lists(NAMES, min_size=1, max_size=3).map("'s ".join)


class Effort(StrEnum):
    LOW = "low"
    HIGH = "high"


@dataclass(frozen=True)
class Called(Shape):
    """A shape that admits exactly the names it holds, matched whole and without case."""

    names: frozenset[str]

    def admits(self, actor: Any, value: object, bound: dict[str, Any]) -> bool:
        del actor, bound
        return value in self.names

    def named(self, actor: Any, text: str, bound: dict[str, Any]) -> list[Any]:
        del actor, bound
        return [name for name in sorted(self.names) if name.lower() == text.strip().lower()]

    def lookup_id(self, actor: Any, raw_id: object, suffix: str = "id") -> object | None:
        del actor, raw_id, suffix
        return None


@dataclass(frozen=True)
class OwnedItem(Shape):
    """An item named through the owner already bound: admits only a (owner, item) pair it holds.

    It reads ``owner``, as ``ItemSeen`` does, so it can only be found once the
    owner has been resolved.
    """

    held: frozenset[tuple[str, str]]

    @property
    def reads(self) -> tuple[str, ...]:
        return ("owner",)

    def admits(self, actor: Any, value: object, bound: dict[str, Any]) -> bool:
        del actor
        return (bound.get("owner"), value) in self.held

    def named(self, actor: Any, text: str, bound: dict[str, Any]) -> list[Any]:
        del actor
        owner = bound.get("owner")
        return [
            item
            for who, item in sorted(self.held)
            if who == owner and item.lower() == text.strip().lower()
        ]

    def lookup_id(self, actor: Any, raw_id: object, suffix: str = "id") -> object | None:
        del actor, raw_id, suffix
        return None


def called(*names: str) -> Called:
    return Called(frozenset(names))


def fake_action(ident: str, declared: dict[str, InputKind]) -> type[Action]:
    """An action that declares ``declared`` and reports what it was given."""

    @dataclass
    class Fake(Action):
        key: str = ident
        name: str = "Probe"
        icon: str = "hand"
        category: str = "test"
        target_type: TargetType = TargetType.SINGLE
        inputs: ClassVar[dict[str, InputKind]] = declared

        def execute(
            self,
            actor: Any,
            context: ActionContext | None = None,
            **kwargs: Any,
        ) -> ActionResult:
            del actor, context
            seen = ", ".join(f"{key}={kwargs[key]!r}" for key in sorted(kwargs))
            return ActionResult(success=True, message=f"{self.key} got {seen}")

    return Fake


def fake_command(*forms: Form, key: str = "probe", doc: str | None = None) -> type[ArxCommand]:
    return type("CmdProbe", (ArxCommand,), {"key": key, "forms": forms, "__doc__": doc})


ACTOR: Any = SimpleNamespace(location=None, pk=1)


def parse(command: type[ArxCommand], line: str, switches: tuple[str, ...] = ()) -> ParsedLine:
    return parse_line(ACTOR, command(), line, list(switches))


def refusal_of(command: type[ArxCommand], line: str, switches: tuple[str, ...] = ()) -> str:
    try:
        parse(command, line, switches)
    except InputRefused as refused:
        return refused.user_message
    return ""


class ATextInputTakesTheRestOfTheLine(unittest.TestCase):
    """Spec: "A Text input takes the rest of the line as typed, so ``say I'll go with Bob`` is
    never read as a clause." """

    @given(
        before=st.text(alphabet=storable, min_size=1, max_size=20),
        after=st.text(alphabet=storable, min_size=1, max_size=20),
    )
    def test_text_input_takes_rest_of_line(self, before: str, after: str) -> None:
        line = f"{before} with {after}"
        assume(line.strip())
        command = fake_command(Form("<text>", fake_action("say", {"text": Text()})))
        self.assertEqual(parse(command, line).kwargs, {"text": line.strip()})

    @given(name=NAME_WITH_CLAUSE_WORD, rest=st.text(alphabet=storable, max_size=20))
    def test_text_after_a_head_word_is_not_split(self, name: str, rest: str) -> None:
        assume(rest.strip())
        action = fake_action("tell", {"target": Target(called(name)), "text": Text()})
        command = fake_command(Form("<target> to <text>", action))
        line = f"{name} to {rest} to {rest}"
        self.assertEqual(
            parse(command, line).kwargs, {"target": name, "text": f"{rest} to {rest}".strip()}
        )

    @given(
        rest=st.text(alphabet=storable.filter(lambda c: c not in "\r\n"), min_size=1, max_size=20),
        gap_before=st.sampled_from(["", " "]),
        gap_after=st.sampled_from(["", " "]),
    )
    def test_equals_splits_with_or_without_spaces(
        self, rest: str, gap_before: str, gap_after: str
    ) -> None:
        """``whisper Bob=hello`` (#5350): ``=`` splits whatever space stands beside it."""
        assume(rest.strip())
        action = fake_action("whisper", {"target": Target(called("Bob")), "text": Text()})
        command = fake_command(Form("<target>=<text>", action))
        line = f"Bob{gap_before}={gap_after}{rest}"
        self.assertEqual(parse(command, line).kwargs, {"target": "Bob", "text": rest.strip()})


class AnEqualsClauseSplitsWhateverSpaceStandsBesideIt(unittest.TestCase):
    """Spec: ``[=<input>]`` is a clause whose word is ``=``, "written against the input before
    it" (``<honorees>[=<being>]``), so ``Hobb=The Void`` and ``Hobb = The Void`` read alike."""

    ACTION = fake_action(
        "honor",
        {"honoree": Target(called("Hobb")), "being": Target(called("The Void"), optional=True)},
    )
    COMMAND = fake_command(Form("<honoree> [=<being>]", ACTION), key="honor")

    @given(gap_before=st.sampled_from(["", " "]), gap_after=st.sampled_from(["", " "]))
    def test_the_equals_clause_matches_with_or_without_space(
        self, gap_before: str, gap_after: str
    ) -> None:
        line = f"Hobb{gap_before}={gap_after}The Void"
        self.assertEqual(parse(self.COMMAND, line).kwargs, {"honoree": "Hobb", "being": "The Void"})

    def test_the_clause_may_be_left_out(self) -> None:
        self.assertEqual(parse(self.COMMAND, "Hobb").kwargs, {"honoree": "Hobb"})


class ATextHeadEndsAtANamedClause(unittest.TestCase):
    """Spec: a text placed last in the head takes the rest of the line, and the clauses a form
    adds after it are written as ``name=`` words, so only a word of that shape ends it
    (``stage situation challenge <template>=<target> [edge=<why>] [setback=<why>]``)."""

    ACTION = fake_action(
        "place",
        {
            "template": Target(called("Gate")),
            "target": Text(),
            "edge_reason": Text(optional=True),
            "setback_reason": Text(optional=True),
        },
    )
    COMMAND = fake_command(
        Form("<template>=<target> [edge=<edge_reason>] [setback=<setback_reason>]", ACTION),
        key="place",
    )

    @given(
        target=st.text(alphabet="abc de", min_size=1, max_size=12).filter(lambda t: t.strip()),
        why=st.text(alphabet="xyz yz", min_size=1, max_size=12).filter(lambda t: t.strip()),
    )
    def test_the_target_runs_to_the_clause_word(self, target: str, why: str) -> None:
        line = f"Gate={target} edge={why}"
        self.assertEqual(
            parse(self.COMMAND, line).kwargs,
            {"template": "Gate", "target": target.strip(), "edge_reason": why.strip()},
        )

    def test_the_target_alone_takes_the_whole_line(self) -> None:
        self.assertEqual(
            parse(self.COMMAND, "Gate=the barred gate").kwargs,
            {"template": "Gate", "target": "the barred gate"},
        )

    def test_both_reasons_are_read_in_either_order(self) -> None:
        self.assertEqual(
            parse(self.COMMAND, "Gate=door setback=it is worn edge=it is old").kwargs,
            {
                "template": "Gate",
                "target": "door",
                "setback_reason": "it is worn",
                "edge_reason": "it is old",
            },
        )


class ASubVerbFormOwnsTheRefusalOfItsLine(unittest.TestCase):
    """Spec: a form with a sub-verb is read when the line begins with that word, so when
    nothing is found the refusal quotes what the sub-verb was given, not the whole line a
    plain form read after it (``stage situation challenge Portcullis=the gate``)."""

    PLACE = fake_action("place", {"template": Target(called("Gate")), "target": Text()})
    SET = fake_action("set", {"situation": Target(called("Tide"))})
    PLACE2 = fake_action("place2", {"template": Target(called("Gate"))})
    COMMAND = fake_command(
        Form("<template>=<target>", PLACE, sub_verb="challenge"),
        Form("<situation>", SET),
        key="stage",
    )

    @given(missing=st.sampled_from(["Portcullis", "Moat", "Keep"]))
    def test_the_refusal_quotes_the_part_after_the_sub_verb(self, missing: str) -> None:
        self.assertEqual(
            refusal_of(self.COMMAND, f"challenge {missing}=the gate"), f"'{missing}' not found."
        )

    def test_a_sub_verb_given_nothing_to_read_is_shown_its_own_usage(self) -> None:
        self.assertEqual(
            refusal_of(self.COMMAND, "challenge Gate="), "stage challenge <template>=<target>"
        )

    def test_every_form_under_the_sub_verb_is_shown(self) -> None:
        command = fake_command(
            Form("clear", self.SET, sub_verb="intent"),
            Form("<template>", self.PLACE2, sub_verb="intent"),
            key="durance",
        )
        shown = refusal_of(command, "intent").split("\n")
        self.assertEqual(sorted(shown), ["durance intent <template>", "durance intent clear"])

    def test_a_plain_line_is_refused_by_the_plain_form(self) -> None:
        self.assertEqual(refusal_of(self.COMMAND, "Low Tide"), "'Low Tide' not found.")


class AnAliasWithFormsOfItsOwnReadsOnlyThose(unittest.TestCase):
    """Spec (the forms module): a line typed under an alias that names forms reads only those
    forms, presets the inputs they set, and is shown only their usage; every other verb never
    reads them."""

    ASK = fake_action("ask", {"target": Target(called("Gate")), "purpose": Text(optional=True)})
    COMMAND = fake_command(
        Form("<target>", ASK),
        Form("<target>", ASK, verb="sense", sets=(("purpose", "mood"),)),
        key="study",
    )

    def read(self, verb: str, line: str) -> ParsedLine:
        command = self.COMMAND()
        command.cmdname = verb
        return parse_line(ACTOR, command, line, [])

    @given(verb=st.sampled_from(["study", "STUDY", "other"]))
    def test_another_verb_reads_the_plain_forms_and_presets_nothing(self, verb: str) -> None:
        self.assertEqual(self.read(verb, "Gate").kwargs, {"target": "Gate"})

    def test_the_alias_presets_the_input_it_sets(self) -> None:
        self.assertEqual(self.read("Sense", "Gate").kwargs, {"target": "Gate", "purpose": "mood"})

    def test_the_alias_refuses_a_missing_name_and_a_bare_line_by_its_own_forms(self) -> None:
        with self.assertRaises(InputRefused) as missing:
            self.read("sense", "Moat")
        self.assertEqual(missing.exception.user_message, "'Moat' not found.")
        with self.assertRaises(InputRefused) as bare:
            self.read("sense", "")
        self.assertEqual(bare.exception.user_message, "sense <target>")


class ClausesComeInAnyOrder(unittest.TestCase):
    """Spec: "Clauses. Each is a word and an input, and they come in any order." """

    ACTION = fake_action(
        "strike",
        {
            "opponent": Target(called("a", "b", "c")),
            "weapon": Tool(called("d", "e"), optional=True),
            "technique": Tool(called("f", "g"), optional=True),
        },
    )
    COMMAND = fake_command(
        Form("<opponent> [with <weapon>] [using <technique>]", ACTION), key="strike"
    )

    @given(
        opponent=st.sampled_from(["a", "b", "c"]),
        weapon=st.sampled_from(["d", "e"]),
        technique=st.sampled_from(["f", "g"]),
        order=st.lists(st.sampled_from(["with", "using"]), unique=True, max_size=2),
    )
    def test_clause_order_is_free(
        self, opponent: str, weapon: str, technique: str, order: list[str]
    ) -> None:
        values = {"with": weapon, "using": technique}
        line = " ".join([opponent, *(f"{word} {values[word]}" for word in order)])
        expected = {"opponent": opponent}
        if "with" in order:
            expected["weapon"] = weapon
        if "using" in order:
            expected["technique"] = technique
        self.assertEqual(parse(self.COMMAND, line).kwargs, expected)

    @given(
        weapon=st.sampled_from(["d", "e"]),
        technique=st.sampled_from(["f", "g"]),
        order=st.permutations(["with", "using"]),
    )
    def test_both_orders_give_equal_kwargs(
        self, weapon: str, technique: str, order: list[str]
    ) -> None:
        values = {"with": weapon, "using": technique}
        forward = parse(self.COMMAND, f"a with {weapon} using {technique}").kwargs
        shuffled = parse(self.COMMAND, "a " + " ".join(f"{w} {values[w]}" for w in order)).kwargs
        self.assertEqual(forward, shuffled)

    @given(target=NAME_WITH_CLAUSE_WORD, sight=NAME_WITH_CLAUSE_WORD, with_sight=st.booleans())
    @example(target="Dance with Shadows", sight="x", with_sight=False)
    def test_a_repeated_clause_word_is_split_from_the_left(
        self, target: str, sight: str, with_sight: bool
    ) -> None:
        """ "Dance with Shadows": the first split whose first input resolves is kept."""
        action = fake_action(
            "study", {"target": Target(called(target)), "sight": Tool(called(sight), optional=True)}
        )
        command = fake_command(Form("<target> [with <sight>]", action))
        line = f"{target} with {sight}" if with_sight else target
        expected = {"target": target, **({"sight": sight} if with_sight else {})}
        self.assertEqual(parse(command, line).kwargs, expected)


class APossessiveNeedsAnOwnerAnItemAndASpace(unittest.TestCase):
    """Spec (the forms module): a word written against the input before it, as the ``'s`` of
    ``<owner>'s <item>``, "ends that input's text, with no space before it", in any case. It is
    a possessive only with an owner before it and an item after it, a space between. Anything
    else is no possessive, and a line no form reads is answered with the command's usage."""

    @staticmethod
    def command() -> type[ArxCommand]:
        action = fake_action(
            "look_at", {"owner": Target(called("alice")), "item": Target(called("sword"))}
        )
        return fake_command(Form("<owner>'s <item>", action), key="look")

    def usage(self) -> str:
        return "\n".join(usage_lines(self.command()))

    @given(s=st.sampled_from(["s", "S"]), shout=st.booleans())
    def test_the_s_and_the_names_are_read_in_any_case(self, s: str, shout: bool) -> None:
        line = f"alice'{s} sword"
        parsed = parse(self.command(), line.upper() if shout else line)
        self.assertEqual(parsed.kwargs, {"owner": "alice", "item": "sword"})

    @given(item=NAMES)
    def test_an_s_with_a_letter_straight_after_it_is_a_contraction_not_a_possessive(
        self, item: str
    ) -> None:
        self.assertEqual(refusal_of(self.command(), f"alice's{item}"), self.usage())

    @given(item=NAMES, gap=st.sampled_from(["", " ", "  "]))
    def test_an_apostrophe_s_with_no_owner_before_it_is_no_possessive(
        self, item: str, gap: str
    ) -> None:
        self.assertEqual(refusal_of(self.command(), f"{gap}'s {item}"), self.usage())

    @given(gap=st.sampled_from(["", " ", "   "]))
    def test_a_possessive_with_no_item_after_it_is_no_possessive(self, gap: str) -> None:
        self.assertEqual(refusal_of(self.command(), f"alice's{gap}"), self.usage())


class APossessiveIsSplitFromTheLeft(unittest.TestCase):
    @given(words=st.lists(NAMES, min_size=2, max_size=4))
    def test_when_several_splits_resolve_the_leftmost_is_kept(self, words: list[str]) -> None:
        """Spec: "each split point is tried from the left. The first split whose first input
        resolves is kept." Here every split's owner resolves, so only the order decides."""
        owners = {"'s ".join(words[:count]) for count in range(1, len(words))}
        item = "'s ".join(words[1:])
        action = fake_action(
            "look_at", {"owner": Target(Called(frozenset(owners))), "item": Target(called(item))}
        )
        command = fake_command(Form("<owner>'s <item>", action), key="look")
        self.assertEqual(
            parse(command, f"{words[0]}'s {item}").kwargs,
            {"owner": words[0], "item": item},
        )

    @given(words=st.lists(NAMES, min_size=2, max_size=4))
    def test_a_clause_word_splits_from_the_left_too(self, words: list[str]) -> None:
        targets = {" with ".join(words[:count]) for count in range(1, len(words) + 1)}
        sight = " with ".join(words[1:])
        action = fake_action(
            "study",
            {
                "target": Target(Called(frozenset(targets))),
                "sight": Tool(called(sight), optional=True),
            },
        )
        command = fake_command(Form("<target> [with <sight>]", action))
        self.assertEqual(
            parse(command, " with ".join(words)).kwargs, {"target": words[0], "sight": sight}
        )

    @given(owner=NAME_WITH_POSSESSIVE, item=NAME_WITH_POSSESSIVE)
    @example(owner="L'Aurelia", item="cape")
    def test_possessive_split_from_left(self, owner: str, item: str) -> None:
        """``L'Aurelia's cape`` binds the owner whole: each ``'s`` is tried from the left."""
        action = fake_action(
            "look_at", {"owner": Target(called(owner)), "item": Target(called(item))}
        )
        command = fake_command(Form("<owner>'s <item>", action), key="look")
        self.assertEqual(parse(command, f"{owner}'s {item}").kwargs, {"owner": owner, "item": item})

    def test_the_apostrophe_name_of_the_review_focus(self) -> None:
        action = fake_action(
            "look_at",
            {"owner": Target(called("L'Aurelia")), "item": Target(called("cape"))},
        )
        command = fake_command(Form("<owner>'s <item>", action), key="look")
        self.assertEqual(
            parse(command, "L'Aurelia's cape").kwargs, {"owner": "L'Aurelia", "item": "cape"}
        )


class TheDecidingInputIsTheFirstTheActionDeclares(unittest.TestCase):
    """Spec: "A form is taken once its words match and its deciding input resolves. The deciding
    input is the head input the action declares first." An item cannot resolve before its
    owner has, so ``<item> on <owner>`` is decided by the owner although the item is typed
    first."""

    @staticmethod
    def command(owners: list[str], held: set[tuple[str, str]]) -> type[ArxCommand]:
        action = fake_action(
            "look_at",
            {"owner": Target(called(*owners)), "item": Target(OwnedItem(frozenset(held)))},
        )
        return fake_command(
            Form("<owner>'s <item>", action), Form("<item> on <owner>", action), key="look"
        )

    @given(owner=NAMES, item=NAMES)
    def test_item_first_and_owner_first_forms_agree(self, owner: str, item: str) -> None:
        command = self.command([owner], {(owner, item)})
        item_first = parse(command, f"{item} on {owner}").kwargs
        owner_first = parse(command, f"{owner}'s {item}").kwargs
        self.assertEqual(item_first, {"owner": owner, "item": item})
        self.assertEqual(owner_first, item_first)

    @given(owner=NAMES, item=NAMES, stranger=NAMES)
    def test_a_form_whose_owner_is_unknown_is_not_taken(
        self, owner: str, item: str, stranger: str
    ) -> None:
        assume(stranger != owner)
        line = f"{item} on {stranger}"
        plain = fake_action("plain", {"target": Target(called(line))})
        worn = self.command([owner], {(owner, item)})
        command = fake_command(*worn.forms, Form("<target>", plain), key="look")
        parsed = parse(command, line)
        self.assertIs(parsed.action, plain)
        self.assertEqual(parsed.kwargs, {"target": line})

    @given(first=NAMES, second=NAMES, owner=NAMES)
    def test_the_split_keeps_the_first_owner_that_resolves(
        self, first: str, second: str, owner: str
    ) -> None:
        """``ring on chain on Bob`` with only Bob an owner: the item is "ring on chain"."""
        item = f"{first} on {second}"
        assume(owner not in (first, second))
        command = self.command([owner], {(owner, item)})
        self.assertEqual(
            parse(command, f"{item} on {owner}").kwargs, {"owner": owner, "item": item}
        )

    @given(owner=NAMES, item=NAMES)
    def test_a_head_input_may_not_wait_on_a_clause(self, owner: str, item: str) -> None:
        action = fake_action(
            "look_at",
            {"owner": Target(called(owner)), "item": Target(OwnedItem(frozenset({(owner, item)})))},
        )
        with self.assertRaises(ValueError):
            Form("<item> [on <owner>]", action)


class ATextClauseNeedsANameWord(unittest.TestCase):
    """A ``Text`` input is placed in the head, last, with no clauses or only named ones, or in
    a clause whose word is a name ending in ``=`` (``note=``), and then every clause of the form
    is such a name. A plain word (``for``, ``with``) or the bare ``=`` would cut a sentence
    that holds it."""

    ACTION = fake_action("tell", {"target": Target(called("a")), "text": Text()})

    @given(word=st.sampled_from(["for", "with", "to", "on"]))
    def test_a_text_clause_needs_a_name_word(self, word: str) -> None:
        action = fake_action(
            "tell", {"x": Target(called("a")), "words": Text(), "tool": Tool(called("b"))}
        )
        with self.assertRaises(ValueError):
            Form(f"<x> [{word} <words>]", action)
        with self.assertRaises(ValueError):
            Form(f"<x> [note=<words>] [{word} <tool>]", action)
        with self.assertRaises(ValueError):
            Form("<x> [=<tool>] [note=<words>]", action)
        built = Form("<x> [note=<words>] [tool=<tool>]", action)
        self.assertEqual(built.placed, ("x", "words", "tool"))
        self.assertTrue(all(clause.named for clause in built.clauses))

    def test_a_pair_with_a_text_half_counts_as_text(self) -> None:
        action = fake_action(
            "tell", {"x": Target(called("a")), "both": Pair(Text(), Number(minimum=1))}
        )
        with self.assertRaises(ValueError):
            Form("<x> [for <both>]", action)
        self.assertEqual(Form("<x> [note=<both>]", action).placed, ("x", "both"))

    def test_text_before_another_input_is_refused_when_the_form_is_built(self) -> None:
        with self.assertRaises(ValueError):
            Form("<text> to <target>", self.ACTION)

    def test_a_head_text_form_has_only_named_clauses(self) -> None:
        action = fake_action(
            "tell", {"target": Target(called("a")), "text": Text(), "sight": Tool(called("b"))}
        )
        with self.assertRaises(ValueError):
            Form("<target> to <text> [with <sight>]", action)
        with self.assertRaises(ValueError):
            Form("<target> to <text> [=<sight>]", action)
        self.assertEqual(
            Form("<target> to <text> [sight=<sight>]", action).placed, ("target", "text", "sight")
        )

    def test_text_last_in_the_head_is_fine(self) -> None:
        self.assertEqual(Form("<target> to <text>", self.ACTION).placed, ("target", "text"))


# Words a typed text is made of: none can start a ``note=``, ``reason=`` or ``tier=`` word.
WORDS = st.text(alphabet="abcdefgh.,'!?", min_size=1, max_size=8)


def _spaced(words: list[str], gaps: list[str]) -> str:
    """``words`` joined by ``gaps`` (runs of spaces), kept as typed."""
    text = words[0]
    for gap, each in zip(gaps, words[1:], strict=False):
        text += gap + each
    return text


TEXTS = st.integers(1, 4).flatmap(
    lambda count: st.tuples(
        st.lists(WORDS, min_size=count, max_size=count),
        st.lists(st.sampled_from([" ", "  ", "   "]), min_size=count, max_size=count),
    ).map(lambda pair: _spaced(*pair))
)


class ANamedTextRunsToTheNextNameWord(unittest.TestCase):
    """Spec: a free text typed ``name=<words>`` runs to the next ``name=`` word of the form or
    the end of the line, and keeps its spacing: a multi-word key consumes tokens until the next
    ``key=`` token."""

    ACTION = fake_action(
        "noted",
        {
            "target": Target(called("bob")),
            "note": Text(optional=True),
            "reason": Text(optional=True),
            "tier": Number(minimum=0, maximum=9, optional=True),
        },
    )
    COMMAND = fake_command(Form("<target> [note=<note>] [reason=<reason>]", ACTION), key="noted")

    @given(first=TEXTS, second=TEXTS, reason_first=st.booleans())
    def test_a_named_text_reads_back_what_was_typed(
        self, first: str, second: str, reason_first: bool
    ) -> None:
        line = (
            f"bob reason={second} note={first}"
            if reason_first
            else f"bob note={first} reason={second}"
        )
        self.assertEqual(
            parse(self.COMMAND, line).kwargs,
            {"target": "bob", "note": first, "reason": second},
        )

    @given(first=TEXTS, tier=st.integers(0, 9), where=st.sampled_from(["before", "after"]))
    def test_an_option_is_never_part_of_a_named_text(
        self, first: str, tier: int, where: str
    ) -> None:
        """``tier=n`` is an option wherever it stands: the note holds the words around it."""
        line = (
            f"bob tier={tier} note={first}"
            if where == "before"
            else f"bob note={first} tier={tier}"
        )
        self.assertEqual(
            parse(self.COMMAND, line).kwargs, {"target": "bob", "note": first, "tier": tier}
        )

    @given(left=WORDS, right=WORDS, tier=st.integers(0, 9))
    def test_an_option_inside_the_words_is_cut_out_where_it_stands(
        self, left: str, right: str, tier: int
    ) -> None:
        parsed = parse(self.COMMAND, f"bob note={left} tier={tier} {right}").kwargs
        self.assertEqual(parsed, {"target": "bob", "note": f"{left} {right}", "tier": tier})


class CraftCreateKeepsEveryCapabilityOfItsOldLine(unittest.TestCase):
    """``craft create`` was typed ``<template>=<name>, <description> [for=<persona>]
    [from=<item id>]`` on ``main``. Its form reads the same five things, the four clauses in any
    order, with commas and spaces inside the name and the description."""

    FORM = next(each for each in CmdCraft.forms if each.sub_verb == "create")

    @given(
        template=TEXTS,
        name=TEXTS,
        description=TEXTS,
        made_for=WORDS,
        worked_from=st.integers(1, 10**6).map(str),
        order=st.permutations(["name", "description", "for", "from"]),
        left_out=st.sets(st.sampled_from(["name", "description", "for", "from"])),
    )
    def test_every_clause_is_read_in_any_order(  # noqa: PLR0913 - one value per clause
        self,
        template: str,
        name: str,
        description: str,
        made_for: str,
        worked_from: str,
        order: list[str],
        left_out: set[str],
    ) -> None:
        given_ = {
            "name": name,
            "description": description,
            "for": made_for,
            "from": worked_from,
        }
        words = [word for word in order if word not in left_out]
        line = " ".join([template, *(f"{word}={given_[word]}" for word in words)])
        expected = {"output_template": template} | {
            {
                "name": "custom_name",
                "description": "custom_description",
                "for": "made_for",
                "from": "worked_from",
            }[word]: given_[word]
            for word in words
        }
        self.assertEqual(next(_reads(self.FORM, line)), expected)

    def test_the_form_prints_the_clauses_the_old_line_had(self) -> None:
        self.assertIn(
            "craft create <template> [name=<name>] [description=<description>]"
            " [for=<person>] [from=<source>]",
            usage_lines(CmdCraft),
        )


class Region(StrEnum):
    LEFT_ARM = "left_arm"
    TORSO = "torso"


class Layer(models.TextChoices):
    SKIN_DEEP = "skin_deep", "Skin Deep"
    OUTER = "outer", "Outer Layer"


class AChoiceIsNamedByItsValueOrItsLabel(unittest.TestCase):
    """A choice is read by its value or its label, in any case and with spaces where the value
    holds underscores: ``left_arm``, ``left arm`` and ``Left Arm`` are one member."""

    @given(
        member=st.sampled_from(Region),
        gaps=st.lists(st.sampled_from([" ", "_", "  ", " _"]), min_size=3, max_size=3),
        flips=st.lists(st.booleans(), min_size=1, max_size=6),
        padding=st.sampled_from(["", " "]),
    )
    def test_a_choice_reads_its_value_with_spaces_in_any_case(
        self, member: Region, gaps: list[str], flips: list[bool], padding: str
    ) -> None:
        typed = member.value.replace("_", gaps[0])
        typed = "".join(
            char.upper() if flips[index % len(flips)] else char.lower()
            for index, char in enumerate(typed)
        )
        action = fake_action("pick", {"region": Choice(Region)})
        command = fake_command(Form("<region>", action), key="pick")
        self.assertEqual(parse(command, padding + typed).kwargs, {"region": member})

    @given(
        member=st.sampled_from(Layer),
        flips=st.lists(st.booleans(), min_size=1, max_size=6),
        gap=st.sampled_from([" ", "  ", "\t"]),
    )
    def test_a_choice_reads_its_label_in_any_case(
        self, member: Layer, flips: list[bool], gap: str
    ) -> None:
        typed = member.label.replace(" ", gap)
        typed = "".join(
            char.upper() if flips[index % len(flips)] else char.lower()
            for index, char in enumerate(typed)
        )
        action = fake_action("pick", {"layer": Choice(Layer)})
        command = fake_command(Form("<layer>", action), key="pick")
        self.assertEqual(parse(command, typed).kwargs, {"layer": member})

    @given(typed=st.text(alphabet="xyz ", min_size=1, max_size=8))
    def test_a_word_that_is_no_member_lists_what_is_valid(self, typed: str) -> None:
        assume(typed.strip())
        action = fake_action("pick", {"region": Choice(Region)})
        command = fake_command(Form("<region>", action), key="pick")
        self.assertEqual(refusal_of(command, typed), "'region' must be one of: left_arm, torso.")


class AHeadTextTakesTheWholeLine(unittest.TestCase):
    """Spec: "A Text input takes the rest of the line as typed", ``note=`` words included."""

    COMMAND = fake_command(Form("<text>", fake_action("say", {"text": Text()})), key="say")

    @given(
        before=st.text(alphabet="abc de", max_size=10),
        after=st.text(alphabet="abc de", max_size=10),
        word=st.sampled_from(["note=", "reason=", "tier=", "x=y"]),
    )
    def test_a_head_text_takes_the_whole_line(self, before: str, after: str, word: str) -> None:
        line = f"{before} {word}{after}"
        self.assertEqual(parse(self.COMMAND, line).kwargs, {"text": line.strip()})


class ARequiredNamedTextLeftOutShowsThatFormsUsage(unittest.TestCase):
    """Spec, fourth signature: a named text the form needs that was not typed is answered with the
    usage line of the form taken, never with another form's, nor the missing-target line."""

    DRAMATIC = fake_action("dramatic", {"target": Target(called("bob")), "reason": Text()})
    NOTED = fake_action("noted", {"target": Target(called("bob")), "note": Text(optional=True)})
    COMMAND = fake_command(
        Form("<target> [reason=<reason>]", DRAMATIC, sub_verb="dramatic"),
        Form("<target> [note=<note>]", NOTED, sub_verb="noted"),
        key="gm",
    )

    @given(shout=st.booleans(), text=TEXTS)
    def test_a_required_named_text_left_out_shows_that_forms_usage(
        self, shout: bool, text: str
    ) -> None:
        word = "DRAMATIC" if shout else "dramatic"
        expected = "gm dramatic <target> reason=<reason>"
        self.assertEqual(refusal_of(self.COMMAND, f"{word} bob"), expected)
        self.assertEqual(
            parse(self.COMMAND, f"{word} bob reason={text}").kwargs,
            {"target": "bob", "reason": text},
        )
        # The other form leaves its text out and is read as it is.
        self.assertEqual(parse(self.COMMAND, "noted bob").kwargs, {"target": "bob"})

    def test_the_usage_line_prints_a_required_clause_without_brackets(self) -> None:
        self.assertEqual(
            usage_lines(self.COMMAND),
            ["gm dramatic <target> reason=<reason>", "gm noted <target> [note=<note>]"],
        )


class TheOneRuleThatPicksAForm(unittest.TestCase):
    """Spec, "The one rule that picks a form": a form is taken once its words match and its
    first input resolves, and its refusals are final from then on."""

    COINS = fake_action(
        "give_coins", {"amount": Number(minimum=1), "recipient": Target(called("bob"))}
    )
    ITEM = fake_action("give", {"item": Target(called("cape")), "recipient": Target(called("bob"))})
    COMMAND = fake_command(
        Form("<amount> to <recipient>", COINS),
        Form("<item> to <recipient>", ITEM),
        key="give",
    )

    @given(amount=st.integers(1, 10**6))
    def test_the_first_form_whose_first_input_resolves_is_taken(self, amount: int) -> None:
        parsed = parse(self.COMMAND, f"{amount} to bob")
        self.assertIs(parsed.action, self.COINS)
        self.assertEqual(parsed.kwargs, {"amount": amount, "recipient": "bob"})
        later = parse(self.COMMAND, "cape to bob")
        self.assertIs(later.action, self.ITEM)

    @given(amount=st.integers(1, 10**6), who=NAMES)
    def test_a_taken_forms_refusals_are_final(self, amount: int, who: str) -> None:
        """ "5 to nobody" is the coin form's refusal; the item form is never tried."""
        assume(who != "bob")
        self.assertEqual(refusal_of(self.COMMAND, f"{amount} to {who}"), f"'{who}' not found.")

    @given(first=NAMES, who=NAMES)
    def test_with_none_taken_the_last_form_whose_words_matched_refuses(
        self, first: str, who: str
    ) -> None:
        assume(first not in ("cape", "bob"))
        assume(not first.isdigit())
        # Neither first input resolves: the refusal is the item form's, the last that matched.
        self.assertEqual(refusal_of(self.COMMAND, f"{first} to {who}"), f"'{first}' not found.")

    @given(line=st.text(alphabet="abcdefgh ", max_size=30))
    def test_no_words_match_gives_usage(self, line: str) -> None:
        """No ``to`` anywhere (the alphabet cannot spell it): the usage lines, joined."""
        self.assertEqual(refusal_of(self.COMMAND, line), "\n".join(usage_lines(self.COMMAND)))
        self.assertEqual(
            usage_lines(self.COMMAND),
            ["give <amount> to <recipient>", "give <item> to <recipient>"],
        )


class FlagsAreSwitchesAndOptionsAreNamedValues(unittest.TestCase):
    ACTION = fake_action(
        "strike",
        {
            "opponent": Target(called("a")),
            "weapon": Tool(called("d"), optional=True),
            "thrown": Flag(),
            "soulfray": Flag(),
            "effort": Choice(Effort, optional=True),
            "wound": Number(minimum=1, maximum=3, optional=True),
        },
    )
    COMMAND = fake_command(Form("<opponent> [with <weapon>]", ACTION), key="strike")

    @given(
        flags=st.lists(st.sampled_from(["thrown", "soulfray"]), unique=True, max_size=2),
        effort=st.booleans(),
        wound=st.integers(1, 3),
        slot=st.integers(0, 3),
        shout=st.booleans(),
    )
    def test_switches_and_options_come_in_any_order(
        self, flags: list[str], effort: bool, wound: int, slot: int, shout: bool
    ) -> None:
        tokens = ["a", "with", "d"]
        tokens.insert(slot, f"wound={wound}")
        if effort:
            tokens.insert(slot % 2, "effort=HIGH" if shout else "effort=high")
        expected: dict[str, Any] = {"opponent": "a", "weapon": "d", "wound": wound}
        expected.update(dict.fromkeys(flags, True))
        if effort:
            expected["effort"] = Effort.HIGH
        parsed = parse(self.COMMAND, " ".join(tokens), tuple(flags))
        self.assertEqual(parsed.kwargs, expected)

    @given(switch=st.text(alphabet="abcdefgh", min_size=1, max_size=6))
    def test_a_switch_that_is_no_flag_gives_usage(self, switch: str) -> None:
        self.assertEqual(
            refusal_of(self.COMMAND, "a", (switch,)), "\n".join(usage_lines(self.COMMAND))
        )

    @given(wound=st.integers(-5, 10))
    def test_a_bad_option_refuses_in_the_command_line(self, wound: int) -> None:
        assume(not 1 <= wound <= 3)
        self.assertIn(
            "'wound' must be a whole number", refusal_of(self.COMMAND, f"a wound={wound}")
        )
        self.assertEqual(
            refusal_of(self.COMMAND, "a effort=sideways"), "'effort' must be one of: low, high."
        )

    def test_the_usage_line_shows_the_switches_and_the_options(self) -> None:
        self.assertEqual(
            usage_lines(self.COMMAND),
            [
                "strike[/thrown][/soulfray] <opponent> [with <weapon>] "
                "[effort=<low|high>] [wound=<number>]"
            ],
        )


class ASubVerbIsAWordOrASwitch(unittest.TestCase):
    ACTION = fake_action("finish", {"order": Target(called("heron"))})
    COMMAND = fake_command(Form("<order>", ACTION, sub_verb="finish"), key="market")

    @given(shout=st.booleans())
    def test_either_spelling_reaches_the_form(self, shout: bool) -> None:
        word = "FINISH" if shout else "finish"
        self.assertEqual(parse(self.COMMAND, f"{word} heron").kwargs, {"order": "heron"})
        self.assertEqual(parse(self.COMMAND, "heron", (word.lower(),)).kwargs, {"order": "heron"})
        self.assertEqual(usage_lines(self.COMMAND), ["market finish <order>"])


class HelpPrintsTheGeneratedUsageAndTheOldDescription(unittest.TestCase):
    @given(first=NAMES, rest=NAMES)
    def test_the_description_is_kept_and_the_old_usage_block_is_left_out(
        self, first: str, rest: str
    ) -> None:
        doc = f"{first} things.\n\n    Usage:\n      old-usage-line\n\n    {rest} remains.\n    "
        action = fake_action("probe", {"target": Target(called("a"))})
        command = fake_command(Form("<target>", action), doc=doc)
        text = command().get_help(None, None)
        self.assertIn(f"{first} things.", text)
        self.assertIn(f"{rest} remains.", text)
        self.assertNotIn("old-usage-line", text)
        self.assertNotIn("Usage:", text)
        self.assertIn("probe <target>", text)


def _printed_line_filled(command: type[ArxCommand], form: Form) -> tuple[str, dict[str, str]]:
    """The line a player would type by following ``form``'s usage line, and what each input
    shown on it is given: ``<name>`` becomes a word made from the name, a choice its first
    member, a number ``1``. Brackets are dropped, as a player drops them."""
    printed = usage_line(command, form)
    typed = printed[len(form.verb or command.key) + sum(len(f"[/{flag}]") for flag in form.flags) :]
    given: dict[str, str] = {}

    def fill(found: re.Match[str]) -> str:
        shown = found["shown"]
        if shown == "number":
            return "1"
        if "|" in shown:
            return shown.split("|")[0]
        given[shown] = "v" + shown.replace("_", "")
        return given[shown]

    typed = re.sub(r"<(?P<shown>[^<>]+)>", fill, typed)
    return typed.replace("[", "").replace("]", "").strip(), given


def _forms_commands() -> list[type[ArxCommand]]:
    return sorted(
        {
            type(each)
            for each in CharacterCmdSet().commands
            if isinstance(each, ArxCommand) and each.forms
        },
        key=lambda each: each.__name__,
    )


class AUsageLineIsReadTheWayItIsPrinted(unittest.TestCase):
    """A player who follows a usage line is read as the line shows. Options a usage line prints
    before the words (``emit [prompt=<number>] <text>``) are read there; an option printed after
    a head text would be sent to the room as part of the text. Each input a line shows is read
    where the line shows it, for every form of every command. A line leaves an option out only
    when another form of the same action places it as a word (#5614: ``feel <mood> because
    <reason>`` prints no ``depth=``, because ``feel <mood> depth <depth> because <reason>``
    words it)."""

    def test_a_usage_line_is_read_the_way_it_is_printed(self) -> None:
        checked = 0
        for command in _forms_commands():
            for form in command.forms:
                line, given = _printed_line_filled(command, form)
                with self.subTest(command=command.__name__, form=form.pattern):
                    split = _split_switches(form, list(form.flags), line)
                    self.assertIsNotNone(split, line)
                    _, text = split
                    options, text = _take_options(form, text)
                    self.assertLessEqual(set(options), set(form.options), line)
                    for left_out in set(form.options) - set(options):
                        self.assertTrue(
                            any(
                                other is not form
                                and other.action is form.action
                                and left_out in other.placed
                                for other in command.forms
                            ),
                            f"{line!r} prints no {left_out}=, and no other form words it",
                        )
                    reads = list(_reads(form, text))
                    shown = {name: given[name] for name in form.placed if name in given}
                    self.assertTrue(
                        any(shown.items() <= read.items() for read in reads),
                        f"{line!r} reads as {reads}, not as {shown}",
                    )
                checked += 1
        self.assertGreater(checked, 0)

    @given(first=NAMES, second=NAMES)
    def test_an_option_printed_before_a_head_text_is_read_before_it(
        self, first: str, second: str
    ) -> None:
        action = fake_action("emit", {"prompt": Number(minimum=1, optional=True), "text": Text()})
        command = fake_command(Form("<text>", action), key="emit")
        self.assertEqual(usage_lines(command), ["emit [prompt=<number>] <text>"])
        self.assertEqual(
            parse(command, f"prompt=12 {first} {second}").kwargs,
            {"prompt": 12, "text": f"{first} {second}"},
        )


# -- many and Pair (#5350, the council ruling on ``cast``) --------------------------------------
#
# Spec: any input may be ``many`` (typed comma-separated, sent as a list, bound to a list), and a
# ``Pair`` is typed ``a:b`` and bound to ``PairValue(first, second)``. Each entry, and each half,
# is found and checked as a single value would be; the first entry that fails refuses with its
# own line.

THREADS = ("Ember Strand", "Old Oath")
RESONANCES = ("Wrath", "Joy")
MISSING = st.text(alphabet="xyz", min_size=1, max_size=6)


@dataclass(frozen=True)
class Listed(Shape):
    """A shape over a fixed list of names; a web id is a place in the list."""

    names: tuple[str, ...]

    def admits(self, actor: Any, value: object, bound: dict[str, Any]) -> bool:
        del actor, bound
        return value in self.names

    def named(self, actor: Any, text: str, bound: dict[str, Any]) -> list[Any]:
        del actor, bound
        return [name for name in self.names if name.lower() == text.strip().lower()]

    def lookup_id(self, actor: Any, raw_id: object, suffix: str = "id") -> object | None:
        del actor, suffix
        if isinstance(raw_id, int) and 0 <= raw_id < len(self.names):
            return self.names[raw_id]
        return None


class Quirk(StrEnum):
    LIKE = "like"
    DISLIKE = "dislike"


PULL = Pair(
    Tool(Listed(THREADS), kwarg_for_web="thread_id"),
    Record(Listed(RESONANCES), kwarg_for_web="resonance_id"),
    optional_second=True,
    many=True,
    optional=True,
)
BURN = Pair(
    Record(Listed(RESONANCES), kwarg_for_web="resonance_id"),
    Number(minimum=0, kwarg_for_web="points"),
    many=True,
    optional=True,
)
PAIR_ACTION = fake_action("pairs", {"target": Target(called("bob")), "pull": PULL, "burn": BURN})
PAIR_COMMAND = fake_command(Form("<target> [pull=<pull>] [burn=<burn>]", PAIR_ACTION), key="pairs")
PULLS = st.lists(
    st.tuples(st.sampled_from(THREADS), st.none() | st.sampled_from(RESONANCES)),
    min_size=1,
    max_size=3,
)
BURNS = st.lists(st.tuples(st.sampled_from(RESONANCES), st.integers(0, 9)), min_size=1, max_size=3)


def _pull_text(pulls: list[tuple[str, str | None]]) -> str:
    return ",".join(thread if payer is None else f"{thread}:{payer}" for thread, payer in pulls)


def _burn_text(burns: list[tuple[str, int]]) -> str:
    return ",".join(f"{resonance}:{points}" for resonance, points in burns)


class AListOfPairsIsTypedAsCommasAndColons(unittest.TestCase):
    """Spec: ``pull=Ember Strand:Wrath,Old Oath`` binds two pairs, the second with no second
    half; ``burn=Wrath:3,Joy:1`` binds two pairs of a resonance and a number."""

    def test_the_pull_and_the_burn_of_the_ruling(self) -> None:
        bound = parse(
            PAIR_COMMAND, "bob pull=Ember Strand:Wrath,Old Oath burn=Wrath:3,Joy:1"
        ).kwargs
        self.assertEqual(
            bound["pull"],
            [PairValue("Ember Strand", "Wrath"), PairValue("Old Oath", None)],
        )
        self.assertEqual(bound["burn"], [PairValue("Wrath", 3), PairValue("Joy", 1)])

    @given(pulls=PULLS, burns=BURNS)
    def test_every_entry_binds_in_the_order_typed(
        self, pulls: list[tuple[str, str | None]], burns: list[tuple[str, int]]
    ) -> None:
        line = f"bob pull={_pull_text(pulls)} burn={_burn_text(burns)}"
        bound = parse(PAIR_COMMAND, line).kwargs
        self.assertEqual(bound["pull"], [PairValue(thread, payer) for thread, payer in pulls])
        self.assertEqual(bound["burn"], [PairValue(res, points) for res, points in burns])

    @given(pulls=PULLS)
    def test_the_clauses_come_in_either_order(self, pulls: list[tuple[str, str | None]]) -> None:
        forward = parse(PAIR_COMMAND, f"bob pull={_pull_text(pulls)} burn=Joy:2").kwargs
        reverse = parse(PAIR_COMMAND, f"bob burn=Joy:2 pull={_pull_text(pulls)}").kwargs
        self.assertEqual(forward, reverse)

    @given(quirk=st.sampled_from(Quirk), points=st.integers(0, 9))
    def test_a_choice_and_a_number_bind_as_one_pair(self, quirk: Quirk, points: int) -> None:
        """``like:3``: neither half is a shaped input, each is read by its own kind."""
        action = fake_action("quirk", {"quirk": Pair(Choice(Quirk), Number(minimum=0))})
        command = fake_command(Form("<quirk>", action), key="quirk")
        self.assertEqual(
            parse(command, f"{quirk.value.upper()}:{points}").kwargs,
            {"quirk": PairValue(quirk, points)},
        )

    @given(thread=st.sampled_from(THREADS), missing=MISSING)
    def test_a_half_that_is_not_found_is_quoted_alone(self, thread: str, missing: str) -> None:
        """The refusal quotes the half that was not found, not the entry it sat in."""
        self.assertEqual(
            refusal_of(PAIR_COMMAND, f"bob pull={thread}:{missing}"), f"'{missing}' not found."
        )
        self.assertEqual(
            refusal_of(PAIR_COMMAND, f"bob pull={missing}:Wrath"), f"'{missing}' not found."
        )
        self.assertEqual(
            refusal_of(PAIR_COMMAND, f"bob burn={missing}:3"), f"'{missing}' not found."
        )

    @given(first=MISSING, second=MISSING)
    def test_the_first_entry_that_fails_gives_the_line(self, first: str, second: str) -> None:
        line = f"bob pull=Ember Strand:Wrath,{first},Old Oath:{second}"
        self.assertEqual(refusal_of(PAIR_COMMAND, line), f"'{first}' not found.")
        line = f"bob pull=Ember Strand:Wrath,Old Oath:{second},{first}"
        self.assertEqual(refusal_of(PAIR_COMMAND, line), f"'{second}' not found.")

    def test_a_pair_missing_its_required_second_half_is_refused(self) -> None:
        self.assertEqual(
            refusal_of(PAIR_COMMAND, "bob burn=Wrath"),
            "'burn' must be a whole number of 0 or more.",
        )

    @given(thread=st.sampled_from(THREADS), payer=st.sampled_from(RESONANCES))
    def test_a_name_that_holds_a_colon_is_found_whole_first(self, thread: str, payer: str) -> None:
        """Spec (council): the whole entry is tried as a name first, so a thread whose name
        holds a colon still resolves."""
        colon_thread = f"{thread}: Third"
        action = fake_action(
            "pairs2",
            {
                "target": Target(called("bob")),
                "pull": Pair(
                    Tool(Listed((colon_thread, thread))),
                    Record(Listed(RESONANCES)),
                    optional_second=True,
                    many=True,
                ),
            },
        )
        command = fake_command(Form("<target> [pull=<pull>]", action), key="pairs2")
        self.assertEqual(
            parse(command, f"bob pull={colon_thread}").kwargs["pull"],
            [PairValue(colon_thread, None)],
        )
        self.assertEqual(
            parse(command, f"bob pull={thread}:{payer}").kwargs["pull"],
            [PairValue(thread, payer)],
        )


class TheWebDictBindsEqualToTheTelnetLine(unittest.TestCase):
    """Spec: a Pair arrives on the web as a two-key dict, a list of them when ``many``, and
    binds equal to what the same pair typed on telnet binds."""

    @given(pulls=PULLS, burns=BURNS)
    def test_dict_form_equals_telnet_form(
        self, pulls: list[tuple[str, str | None]], burns: list[tuple[str, int]]
    ) -> None:
        telnet = parse(
            PAIR_COMMAND, f"bob pull={_pull_text(pulls)} burn={_burn_text(burns)}"
        ).kwargs
        web = bind_inputs(
            PAIR_ACTION(),
            ACTOR,
            {
                "target": "bob",
                "pull": [
                    {"thread_id": THREADS.index(thread)}
                    | ({} if payer is None else {"resonance_id": RESONANCES.index(payer)})
                    for thread, payer in pulls
                ],
                "burn": [
                    {"resonance_id": RESONANCES.index(res), "points": points}
                    for res, points in burns
                ],
            },
        )
        self.assertEqual(web["pull"], telnet["pull"])
        self.assertEqual(web["burn"], telnet["burn"])

    @given(missing=st.integers(10, 99), points=st.integers(0, 9))
    def test_a_web_id_nobody_has_quotes_what_was_sent(self, missing: int, points: int) -> None:
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(
                PAIR_ACTION(),
                ACTOR,
                {"target": "bob", "burn": [{"resonance_id": missing, "points": points}]},
            )
        self.assertEqual(caught.exception.user_message, f"'{missing}' not found.")


def _one_command_set(command_class: type[ArxCommand]) -> type[CmdSet]:
    class OneCommandSet(CmdSet):
        key = f"probe_{command_class.key}"

        def at_cmdset_creation(self) -> None:
            self.add(command_class())

    return OneCommandSet


class AFormsCommandRunsThroughDispatch(JourneyCase):
    """The typed line reaches the command handler, the parser, dispatch and ``run()``."""

    def setUp(self) -> None:
        super().setUp()
        room = self.make_room()
        self.ysmay = self.make_player("Ysmay", room=room)
        action = fake_action(
            "forms_probe",
            {
                "target": Target(called("anvil")),
                "weapon": Tool(called("rope"), optional=True),
                "thrown": Flag(),
            },
        )
        command = fake_command(Form("<target> [with <weapon>]", action), key="formsprobe")
        patcher = patch.dict(ACTIONS_BY_KEY, {"forms_probe": action()})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ysmay.cmdset.add(_one_command_set(command))

    def test_a_line_binds_every_input_and_the_action_runs(self) -> None:
        told = self.telnet(self.ysmay, "formsprobe/thrown anvil with rope")
        self.assertIn("forms_probe got target='anvil', thrown=True, weapon='rope'", told)

    def test_a_refusal_is_the_shared_line_and_the_action_never_runs(self) -> None:
        told = self.telnet(self.ysmay, "formsprobe nowhere")
        self.assertIn("'nowhere' not found.", told)
        self.assertNotIn("forms_probe got", told)

    def test_an_unmatched_line_is_answered_with_the_usage(self) -> None:
        told = self.telnet(self.ysmay, "formsprobe/nonsense anvil")
        self.assertIn("formsprobe[/thrown] <target> [with <weapon>]", told)


class AGluedEqualsIsPrintedWithNothingAfterIt(unittest.TestCase):
    """A usage line prints a head written ``<receivers>=<text>`` as it is typed: nothing between
    the ``=`` and what follows it, for every form of every command."""

    def test_a_form_with_a_glued_equals_prints_no_space_after_it(self) -> None:
        action = fake_action("probe", {"receivers": Target(called("a")), "text": Text()})
        command = fake_command(Form("<receivers>=<text>", action), key="say")
        self.assertEqual(usage_lines(command), ["say <receivers>=<text>"])

    def test_no_printed_usage_line_has_a_space_after_an_equals(self) -> None:
        offenders = [
            line for command in _forms_commands() for line in usage_lines(command) if "= " in line
        ]
        self.assertEqual(offenders, [])


class ARequiredClauseMustBeTyped(unittest.TestCase):
    """A clause written without brackets (``name=<words>``) must be typed, though its action
    takes the input optionally for the web: left out, the line is refused with the usage line,
    and nothing runs."""

    @given(first=st.integers(1, 99), second=st.integers(1, 99), words=NAMES)
    def test_a_form_needing_name_refuses_a_line_without_it_with_the_usage_line(
        self, first: int, second: int, words: str
    ) -> None:
        action = fake_action(
            "probe",
            {
                "first": Number(minimum=1),
                "second": Number(minimum=1),
                "label": Text(optional=True),
            },
        )
        command = fake_command(Form("rename <first>=<second> name=<label>", action))
        usage = "probe rename <first>=<second> name=<label>"
        self.assertEqual(usage_lines(command), [usage])
        self.assertEqual(refusal_of(command, f"rename {first}={second}"), usage)
        parsed = parse(command, f"rename {first}={second} name={words}")
        self.assertEqual(parsed.kwargs, {"first": first, "second": second, "label": words})


class NamedClausesBindEachOnTheirOwn(unittest.TestCase):
    """A ``name=<value>`` clause binds to its own value, however many are typed and in whatever
    order (#5350: ``cast ... pull=T burn=R:2 variant=V`` read each, and a ``resonance=R`` that is
    no clause of the form is refused with the usage line, not folded into the clause before it)."""

    CLAUSES: ClassVar[dict[str, tuple[str, ...]]] = {
        "pull": ("a thread", "strand"),
        "burn": ("devotion", "cruelty"),
        "variant": ("wrath", "grief"),
        "position": ("the door", "the hearth"),
    }
    ACTION = fake_action(
        "cast",
        {
            "technique": Tool(called("flare", "ember lash")),
            **{name: Tool(called(*values), optional=True) for name, values in CLAUSES.items()},
        },
    )
    COMMAND = fake_command(
        Form("<technique> " + " ".join(f"[{name}=<{name}>]" for name in CLAUSES), ACTION),
        key="cast",
    )

    @given(
        technique=st.sampled_from(["flare", "ember lash"]),
        chosen=st.lists(st.sampled_from(sorted(CLAUSES)), unique=True, max_size=len(CLAUSES)),
        data=st.data(),
    )
    def test_n_named_clauses_in_any_order_bind_to_n_values(
        self, technique: str, chosen: list[str], data: st.DataObject
    ) -> None:
        values = {name: data.draw(st.sampled_from(self.CLAUSES[name])) for name in chosen}
        line = " ".join([technique, *(f"{name}={values[name]}" for name in chosen)])
        self.assertEqual(parse(self.COMMAND, line).kwargs, {"technique": technique, **values})

    @given(
        name=st.sampled_from(sorted(CLAUSES)),
        stray=st.sampled_from(["resonance", "tier_", "wound"]),
        value=st.sampled_from(["a thread", "wrath"]),
    )
    def test_a_name_word_the_form_lacks_is_refused_with_the_usage_line(
        self, name: str, stray: str, value: str
    ) -> None:
        usage = usage_line(self.COMMAND, self.COMMAND.forms[0])
        self.assertEqual(refusal_of(self.COMMAND, f"flare {name}={value} {stray}=x"), usage)


@tag("regression")
class ABareLineNamesWhatItNeeds(unittest.TestCase):
    """Regression for #5350. A form that places a person or thing in its head is not read from a
    line that names none, though the action takes the input optionally for the web (a client that
    sends the other of two inputs). Read, a bare ``study`` reached the action with no target and
    answered "You can't see them from here." where the usage lines belong. A text left out is the
    action's own prompt ("Say what?"), and a target that has a default is read, so those are
    still read. A bare line also names a clause its action requires, as ``thread imbue`` does
    (it answered "Choose a target first.")."""

    OPTIONAL_PERSON = fake_action("study", {"target": Target(called("bob"), optional=True)})
    REQUIRED_CLAUSE = fake_action(
        "imbue",
        {"thread": Target(called("ember")), "resonance": Target(called("a"), optional=True)},
    )
    WITH_DEFAULT = fake_action(
        "look", {"target": Target(called("bob"), default=called("here"), optional=True)}
    )
    WORDS = fake_action("say", {"text": Text(optional=True)})
    COMMAND = fake_command(Form("<target>", OPTIONAL_PERSON), key="study")

    @given(st.text(alphabet=" \t", max_size=6))
    def test_a_line_naming_nobody_gives_the_usage_lines(self, blank: str) -> None:
        self.assertEqual(refusal_of(self.COMMAND, blank), "\n".join(usage_lines(self.COMMAND)))

    @given(st.text(alphabet=" \t", max_size=6))
    def test_a_target_with_a_default_and_a_text_may_be_left_out(self, blank: str) -> None:
        for action in (self.WITH_DEFAULT, self.WORDS):
            command = fake_command(
                Form("<target>" if action is self.WITH_DEFAULT else "<text>", action)
            )
            self.assertEqual(parse(command, blank).kwargs, {})

    @given(st.text(alphabet=" \t", max_size=6))
    def test_a_bare_line_is_shown_the_usage_when_a_clause_it_needs_is_left_out(
        self, blank: str
    ) -> None:
        command = fake_command(
            Form("[thread=<thread>] [resonance=<resonance>]", self.REQUIRED_CLAUSE), key="imbue"
        )
        usage = "imbue thread=<thread> [resonance=<resonance>]"
        self.assertEqual(usage_lines(command), [usage])
        self.assertEqual(refusal_of(command, blank), usage)
        self.assertEqual(parse(command, "thread=ember").kwargs, {"thread": "ember"})

    def test_no_form_of_any_command_reads_a_bare_line_through_a_head_input_it_must_name(
        self,
    ) -> None:
        reached = []
        for command in _forms_commands():
            for form in command.forms:
                if _split_switches(form, [], "") is None:
                    continue  # a sub-verb form is never read from a line that has no sub-verb
                for part in form.head:
                    kind = form.action.inputs[part.name] if isinstance(part, Slot) else None
                    if kind is None or _holds_text(kind):
                        continue
                    if isinstance(kind, Target) and kind.default is not None:
                        continue
                    if list(_reads(form, "")):
                        reached.append(f"{command.key}: {form.pattern}")
        self.maxDiff = None
        self.assertEqual(reached, [])


@tag("regression")
class EveryBareCommandAnswersWithItsUsageOrAStateRefusal(JourneyCase):
    """Regression for #5350. Each forms command typed with nothing after it prints its usage
    lines, or the state it is refused in ("You are not carrying anything."), never the line of
    a target that was never named: "You can't see them from here.", "Choose a target first." or
    "You must specify a target." """

    NAMES_NOBODY = (CANNOT_SEE_THEM_MESSAGE, TARGET_MISSING_MESSAGE, "You must specify a target.")

    def test_a_bare_line_never_answers_for_a_target_it_was_not_given(self) -> None:
        room = self.make_room()
        ysmay = self.make_player("Ysmay", room=room)
        ensure_social_action_templates()
        offenders: list[str] = []
        for command in _forms_commands():
            try:
                told = self.telnet(ysmay, command.key)
            except ObjectDoesNotExist:
                # Content this test database was never seeded with (a specialization), met
                # before any line was read: no answer to judge.
                continue
            if any(line in told for line in self.NAMES_NOBODY):
                offenders.append(f"{command.key}: {told!r}")
        self.assertEqual(offenders, [])


@tag("regression")
class AUsageLineKeepsItsBarsOnTheScreen(JourneyCase):
    """Regression for #5350. Evennia reads ``|m`` and ``|h`` in what a player is sent as colour
    codes, so the usage line of ``cast`` reached telnet as ``[effort=<very_low|lowediumigh|
    extreme>]``: the bar and the letter after it were eaten. The generated usage, in help and in
    a refusal, is sent with each ``|`` doubled, which Evennia prints as one."""

    CHOICES = "very_low|low|medium|high|extreme"

    def setUp(self) -> None:
        super().setUp()
        room = self.make_room()
        self.ysmay = self.make_player("Ysmay", room=room)
        # Evennia's ``help`` pages its text to a session, and a journey character has none.
        session = MagicMock(protocol_key="telnet")
        session.protocol_flags = {"SCREENWIDTH": {0: 78}, "SCREENHEIGHT": {0: 100}}
        screen = patch.object(self.ysmay.sessions, "get", return_value=[session])
        screen.start()
        self.addCleanup(screen.stop)

    def test_help_prints_the_choices_with_their_bars(self) -> None:
        told = strip_ansi(self.telnet(self.ysmay, "help cast"))

        self.assertIn(f"[effort=<{self.CHOICES}>]", told)

    def test_a_usage_refusal_prints_the_choices_with_their_bars(self) -> None:
        told = strip_ansi(self.telnet(self.ysmay, "cast/nonsense x"))

        self.assertIn(f"[effort=<{self.CHOICES}>]", told)
