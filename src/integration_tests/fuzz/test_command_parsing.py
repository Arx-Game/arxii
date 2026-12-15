"""Fuzz: what a player can type never breaks the command layer (#3657).

The parsers every telnet command runs its input through (``split_switches``,
``parse_greedy_kwargs``) and the command handler itself are fed arbitrary
text. The properties are the contracts the commands rely on, not the
parsers' own output: a switch is lower-case and never empty, a key never
holds ``=``, the rest of the line survives, and an unknown line is answered,
never raised.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from types import SimpleNamespace
from typing import Any, ClassVar
import unittest
from unittest.mock import patch

from evennia import CmdSet
from hypothesis import assume, example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.base import Action
from actions.errors import InputRefused
from actions.inputs.kinds import Choice, Flag, InputKind, Number, Target, Text, Tool
from actions.inputs.shapes import Shape
from actions.registry import ACTIONS_BY_KEY
from actions.types import ActionContext, ActionResult, TargetType
from commands.command import ArxCommand, parse_greedy_kwargs, split_switches
from commands.syntax.forms import Form, ParsedLine, parse_line
from commands.syntax.usage import usage_lines
from integration_tests.harness import JourneyCase

printable_lines = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",)), min_size=0, max_size=80
)
letters = st.characters(whitelist_categories=("Ll", "Lu"))
lower = st.characters(whitelist_categories=("Ll",))
word = st.characters(whitelist_categories=("Ll", "Nd"))
typed = st.characters(whitelist_categories=("Lu", "Ll", "Nd", "Po", "Zs"))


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


class ParseGreedyKwargsHoldsItsContract(unittest.TestCase):
    @given(printable_lines, st.one_of(st.none(), st.text(min_size=1, max_size=8)))
    def test_never_raises_and_keys_never_hold_equals(self, args: str, greedy: str | None) -> None:
        out = parse_greedy_kwargs(args, greedy_key=greedy)
        for key, value in out.items():
            self.assertNotIn("=", key)
            self.assertIsInstance(value, str)

    @given(
        st.text(alphabet=lower, min_size=1, max_size=6),
        st.text(alphabet=word, min_size=1, max_size=6),
        st.lists(st.text(alphabet=word, min_size=1, max_size=6), max_size=4),
    )
    def test_the_greedy_key_takes_the_rest_of_the_line(
        self, key: str, first: str, more: list[str]
    ) -> None:
        line = f"{key}={first} " + " ".join(more)
        out = parse_greedy_kwargs(line, greedy_key=key)
        self.assertEqual(out[key], " ".join([first, *more]).strip())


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


# -- forms and the one parser (#5350, Task 4) ------------------------------------------------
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

    It reads ``owner``, as ``ItemSeen`` and ``WornBy`` do, so it can only be found once the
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

    @given(before=st.text(min_size=1, max_size=20), after=st.text(min_size=1, max_size=20))
    def test_text_input_takes_rest_of_line(self, before: str, after: str) -> None:
        line = f"{before} with {after}"
        assume(line.strip())
        command = fake_command(Form("<text>", fake_action("say", {"text": Text()})))
        self.assertEqual(parse(command, line).kwargs, {"text": line.strip()})

    @given(name=NAME_WITH_CLAUSE_WORD, rest=st.text(max_size=20))
    def test_text_after_a_head_word_is_not_split(self, name: str, rest: str) -> None:
        assume(rest.strip())
        action = fake_action("tell", {"target": Target(called(name)), "text": Text()})
        command = fake_command(Form("<target> to <text>", action))
        line = f"{name} to {rest} to {rest}"
        self.assertEqual(
            parse(command, line).kwargs, {"target": name, "text": f"{rest} to {rest}".strip()}
        )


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


class ATextInputIsNeverAClause(unittest.TestCase):
    """A ``Text`` input takes the rest of the line, which a clause word cuts short: so it may
    only be the last input of the head, and a form that places one has no clauses."""

    ACTION = fake_action("tell", {"target": Target(called("a")), "text": Text()})

    def test_text_in_a_clause_is_refused_when_the_form_is_built(self) -> None:
        with self.assertRaises(ValueError):
            Form("<target> [for <text>]", self.ACTION)

    def test_text_before_another_input_is_refused_when_the_form_is_built(self) -> None:
        with self.assertRaises(ValueError):
            Form("<text> to <target>", self.ACTION)

    def test_a_form_that_places_text_has_no_clauses(self) -> None:
        action = fake_action(
            "tell", {"target": Target(called("a")), "text": Text(), "sight": Tool(called("b"))}
        )
        with self.assertRaises(ValueError):
            Form("<target> to <text> [with <sight>]", action)

    def test_text_last_in_the_head_is_fine(self) -> None:
        self.assertEqual(Form("<target> to <text>", self.ACTION).placed, ("target", "text"))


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
