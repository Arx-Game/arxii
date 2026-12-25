"""Fuzz: the rule trees that gate content (#870, #4145, #4361).

The grammar is the module docstring of ``world.predicates.predicates``:

    {} -> no gate, True. AND -> all (empty AND is True). OR -> any (empty OR is False).
    NOT -> not of its one operand.

``matched_leaves`` says which leaves let a character through: "AND returns every child's
leaves, OR the first true child's leaves, NOT and an empty rule []". ``evaluate`` and it
raise ``ValueError`` for an unknown ``op`` or a NOT without exactly one operand.

The validator is ``world.predicates.validation``: it "rejects malformed trees at author
time", because a malformed rule "crashes every later availability check that touches it".

The faction leaves are their docstrings and ``world.societies.association``: "at most" and
"at least" compare reputation tiers in order and never match without a reputation row; "a
member who left within former_member_years in-game years; an exile, always"; and
"work_missions missions completed in the last work_days in-game days".
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
import copy
from datetime import timedelta
from itertools import product
from typing import Any

from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.achievements.factories import AchievementFactory
from world.character_creation.factories import OriginTemplateFactory, OriginTemplateSlotFactory
from world.character_creation.models import CharacterOriginSlot
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.distinctions.factories import DistinctionFactory
from world.items.factories import ItemTemplateFactory
from world.missions.constants import MissionStatus
from world.missions.factories import MissionInstanceFactory
from world.npc_services.factories import NPCRoleFactory, NPCServiceOfferFactory
from world.predicates.catalog import leaf_catalog
from world.predicates.describe import describe_leaf
from world.predicates.predicates import CharacterPredicateContext, evaluate, matched_leaves
from world.predicates.types import PredicateContext
from world.predicates.validation import validate_predicate_tree
from world.societies.factories import (
    OrganizationFactory,
    OrganizationMembershipFactory,
    OrganizationReputationFactory,
    SocietyFactory,
    SocietyReputationFactory,
)
from world.societies.models import AssociationConfig, Organization, Society
from world.species.factories import SpeciesFactory

NAMES = ("a", "b", "c", "d")

#: For the properties whose every example writes rows; the written examples pin the edges.
FEWER = settings(max_examples=25)


def _leaf(name: str, /, **params: object) -> dict[str, Any]:
    return {"leaf": name, "params": params}


def _group(op: str, children: list[dict]) -> dict[str, Any]:
    return {"op": op, "of": children}


def _trees(leaves: st.SearchStrategy[dict]) -> st.SearchStrategy[dict]:
    """Every well-formed tree over ``leaves``."""
    return st.recursive(
        st.just({}) | leaves,
        lambda nodes: (
            st.builds(_group, st.sampled_from(("AND", "OR")), st.lists(nodes, max_size=3))
            | st.builds(lambda node: _group("NOT", [node]), nodes)
        ),
        max_leaves=8,
    )


class _Truths(PredicateContext):
    """A character for whom exactly the leaves named in ``true`` hold."""

    def __init__(self, true: set[str]) -> None:
        self.true = true

    def has_leaf(self, leaf: str, **_params: object) -> bool:
        return leaf in self.true


def _holds(node: dict, true: set[str]) -> bool:
    """The grammar table, read as Python's own boolean operators."""
    if not node:
        return True
    if "leaf" in node:
        return node["leaf"] in true
    values = [_holds(child, true) for child in node["of"]]
    return {"AND": all(values), "OR": any(values), "NOT": values != [True]}[node["op"]]


def _reasons(node: dict, true: set[str]) -> list[str]:
    """The leaves a person would give as the reason a rule that holds lets them through."""
    if not node or node.get("op") == "NOT":
        return []
    if "leaf" in node:
        return [node["leaf"]]
    holding = [child for child in node["of"] if _holds(child, true)]
    if node["op"] == "OR":
        holding = holding[:1]
    return [name for child in holding for name in _reasons(child, true)]


class WhoARuleLetsThrough(SimpleTestCase):
    @given(tree=_trees(st.sampled_from(NAMES).map(_leaf)), true=st.sets(st.sampled_from(NAMES)))
    @example(tree={}, true=set())
    @example(tree=_leaf("a"), true={"a"})
    @example(tree=_leaf("a"), true=set())
    @example(tree=_group("AND", [_leaf("a"), _leaf("b")]), true={"a", "b"})
    @example(tree=_group("AND", [_leaf("a"), _leaf("b")]), true={"a"})
    @example(tree=_group("AND", []), true=set())
    @example(tree=_group("OR", []), true=set())
    @example(tree=_group("OR", [_leaf("a"), _leaf("b"), _leaf("c")]), true={"b", "c"})
    @example(tree=_group("OR", [_leaf("a"), _leaf("b"), _leaf("c")]), true=set())
    @example(tree=_group("NOT", [_leaf("a")]), true=set())
    @example(tree=_group("NOT", [_leaf("a")]), true={"a"})
    def test_a_rule_holds_by_its_grammar_and_names_the_leaves_that_met_it(
        self, tree: dict, true: set[str]
    ) -> None:
        context = _Truths(true)
        self.assertEqual(evaluate(tree, context), _holds(tree, true))
        matched = matched_leaves(tree, context)
        if _holds(tree, true):
            self.assertEqual(matched, [_leaf(name) for name in _reasons(tree, true)])
        else:
            self.assertIsNone(matched)

    @given(
        op=st.text(max_size=5).filter(lambda op: op not in ("AND", "OR", "NOT")),
        operands=st.integers(0, 4).filter(lambda count: count != 1),
    )
    @example(op="XOR", operands=0)
    @example(op="XOR", operands=2)
    def test_an_unknown_operator_or_a_not_without_one_operand_raises(
        self, op: str, operands: int
    ) -> None:
        for tree in (_group(op, []), _group(op, [{}]), _group("NOT", [{}] * operands)):
            for read in (evaluate, matched_leaves):
                with self.assertRaises(ValueError):
                    read(tree, _Truths(set()))


CATALOG = {entry["name"]: entry["params"] for entry in leaf_catalog()}


@st.composite
def _authored_leaves(draw: st.DrawFn) -> dict:
    """A leaf from the builder's own palette, every blank filled the way its type asks."""
    name = draw(st.sampled_from(sorted(CATALOG)))
    values = {"int": st.integers(-5, 5), "float": st.floats(0, 9), "bool": st.booleans()}
    return _leaf(
        name,
        **{
            param["name"]: draw(
                st.sampled_from(param["choices"])
                if "choices" in param
                else values.get(param["type"], st.text(min_size=1, max_size=8))
            )
            for param in CATALOG[name]
        },
    )


LEVEL = _leaf("min_character_level", level=3)
TIER = _leaf("min_org_reputation", org="Guild", tier="honored")
#: Each group the mistake may sit in, outermost first: (operator, how many good siblings
#: stand before it). The first is no group: the mistake is the whole rule.
WRAPPINGS: tuple[tuple[tuple[str, int], ...], ...] = (
    (),
    (("AND", 0),),
    (("AND", 1),),
    (("OR", 2),),
    (("NOT", 0),),
    (("OR", 1), ("NOT", 0), ("AND", 2)),
)


def _wrap(bad: object, wrapping: Sequence[tuple[str, int]]) -> tuple[object, str]:
    """``bad`` inside those groups, and the place its error should name."""
    tree: object = copy.deepcopy(bad)
    place = ""
    for op, siblings in reversed(wrapping):
        before = [] if op == "NOT" else [LEVEL] * siblings
        tree = _group(op, [*before, tree])
        place = f".{op}[{len(before)}]{place}"
    return tree, f"root{place}: "


class WhatAnAuthorMaySave(SimpleTestCase):
    @given(tree=_trees(_authored_leaves()))
    @example(tree={})
    @example(tree=LEVEL)
    @example(tree=TIER)
    @example(
        tree=_group(
            "AND",
            [
                _leaf("min_trait", trait="strength", value=2),
                _group("NOT", [_leaf("has_distinction", slug="craven")]),
                _group("OR", []),
            ],
        )
    )
    @example(
        tree=_group(
            "AND",
            [
                _leaf("min_org_rank", org="Guild", rank=2),
                _leaf("min_resonance_level", resonance="Umbra", amount=5),
                _leaf("is_member_of_society", society="The Compact"),
            ],
        )
    )
    @example(
        tree=_group(
            "AND",
            [_leaf("has_species", species_id=3), _leaf("has_upbringing", origin_template_id=4)],
        )
    )
    def test_every_tree_the_builder_can_make_is_accepted(self, tree: dict) -> None:
        self.assertEqual(validate_predicate_tree(tree), [])

    def _assert_told_once(self, *mistakes: tuple[object, str]) -> None:
        """Each mistake, wherever it sits, is one error that says what is wrong and where."""
        for bad, words in mistakes:
            for wrapping in WRAPPINGS:
                with self.subTest(bad=bad, wrapping=wrapping):
                    tree, place = _wrap(bad, wrapping)

                    (error,) = validate_predicate_tree(tree)

                    self.assertIn(words, error)
                    self.assertTrue(error.startswith(place), error)

    def test_a_node_is_empty_a_group_or_a_leaf(self) -> None:
        self._assert_told_once(
            (["not", "a", "node"], "must be an object"),
            ("bogus", "must be an object"),
            ({"banana": True}, "empty, an op group, or a leaf"),
        )

    def test_a_group_has_a_known_operator_and_the_operands_it_takes(self) -> None:
        self._assert_told_once(
            (_group("XOR", []), "unknown op"),
            ({"op": "AND", "of": "nope"}, "'of' must be a list"),
            (_group("NOT", [{}, {}]), "exactly one operand"),
            (_group("NOT", []), "exactly one operand"),
        )

    def test_a_leaf_is_named_and_known(self) -> None:
        self._assert_told_once(
            (_leaf("no_such_leaf"), "unknown leaf"),
            (_leaf(""), "non-empty string"),
        )

    def test_a_leaf_has_every_blank_filled_and_no_others(self) -> None:
        self._assert_told_once(
            ({"leaf": "min_character_level", "params": [1]}, "must be an object"),
            (_leaf("min_character_level"), "is required"),
            (_leaf("has_distinction", slug=""), "is required"),
            (_leaf("min_character_level", level=1, bogus=1), "unexpected param"),
        )

    def test_a_blank_takes_only_its_own_type(self) -> None:
        """Python counts ``True`` as a whole number; an author's rule must not."""
        self._assert_told_once(
            (_leaf("min_character_level", level="3"), "must be of type int"),
            (_leaf("min_character_level", level=True), "must be of type int"),
        )

    def test_a_tier_is_one_of_the_written_ones(self) -> None:
        """A tier in the wrong case would raise inside every later availability check."""
        self._assert_told_once(
            (_leaf("min_org_reputation", org="Guild", tier="Honored"), "must be one of"),
            (_leaf("max_org_reputation", org="Guild", tier="beloved"), "must be one of"),
            (_leaf("min_society_standing", society="S", tier="bogus"), "must be one of"),
            (_leaf("max_society_standing", society="S", tier="bogus"), "must be one of"),
        )

    @given(
        wrapping=st.lists(
            st.tuples(st.sampled_from(("AND", "OR", "NOT")), st.integers(0, 3)), max_size=4
        )
    )
    @example(wrapping=[("AND", 1)])
    def test_the_error_names_the_place_of_the_bad_node(
        self, wrapping: list[tuple[str, int]]
    ) -> None:
        tree, place = _wrap(_leaf("no_such_leaf"), wrapping)

        (error,) = validate_predicate_tree(tree)

        self.assertEqual(error.split("unknown leaf")[0], place)


#: Each tier's lowest value, lowest tier first (``ReputationTier.range_description``).
TIERS = (
    ("reviled", -1000),
    ("despised", -749),
    ("disliked", -499),
    ("disfavored", -249),
    ("unknown", -99),
    ("favored", 100),
    ("liked", 250),
    ("honored", 500),
    ("revered", 750),
)
TIER_NAMES = [name for name, _lowest in TIERS]


def _rank(value: int) -> int:
    return max(rank for rank, (_name, lowest) in enumerate(TIERS) if value >= lowest)


class HowAFactionSeesHer(HypothesisTestCase):
    """The reputation and association leaves, against real rows."""

    @classmethod
    def setUpTestData(cls) -> None:
        society = SocietyFactory(name="PLACEHOLDER Quay Folk")
        cls.society_pk = society.pk
        cls.org_pk = OrganizationFactory(name="PLACEHOLDER Company", society=society).pk
        cls.sheet_pk = CharacterSheetFactory().pk
        AssociationConfig.load()
        flush_cache()

    @property
    def society(self) -> Society:
        return Society.objects.get(pk=self.society_pk)

    @property
    def org(self) -> Organization:
        return Organization.objects.get(pk=self.org_pk)

    @property
    def sheet(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.sheet_pk)

    def _true(self, rule: dict) -> bool:
        context = CharacterPredicateContext(
            self.sheet.character, presented_persona=self.sheet.primary_persona
        )
        return evaluate(rule, context)

    def _tier_rules(self) -> Iterator[tuple[int, dict, dict]]:
        for rank, tier in enumerate(TIER_NAMES):
            org, society = self.org.name, self.society.name
            yield (
                rank,
                _leaf("min_org_reputation", org=org, tier=tier),
                _leaf("max_org_reputation", org=org, tier=tier),
            )
            yield (
                rank,
                _leaf("min_society_standing", society=society, tier=tier),
                _leaf("max_society_standing", society=society, tier=tier),
            )

    @FEWER
    @given(value=st.integers(-1000, 1000))
    @example(value=-600)
    @example(value=600)
    @example(value=-750)
    @example(value=-749)
    @example(value=-100)
    @example(value=-99)
    @example(value=99)
    @example(value=100)
    @example(value=749)
    @example(value=750)
    def test_at_least_and_at_most_read_her_tier_in_order(self, value: int) -> None:
        flush_cache()
        persona = self.sheet.primary_persona
        OrganizationReputationFactory(persona=persona, organization=self.org, value=value)
        SocietyReputationFactory(persona=persona, society=self.society, value=value)

        for rank, at_least, at_most in self._tier_rules():
            self.assertEqual(self._true(at_least), _rank(value) >= rank, (value, at_least))
            self.assertEqual(self._true(at_most), _rank(value) <= rank, (value, at_most))

    def test_a_faction_that_has_no_opinion_of_her_matches_neither(self) -> None:
        for _tier, *rules in self._tier_rules():
            for rule in rules:
                self.assertFalse(self._true(rule), rule)

    def _associated(self) -> bool:
        with_org = self._true(_leaf("associated_with_org", org=self.org.name))
        with_society = self._true(_leaf("associated_with_society", society=self.society.name))
        self.assertEqual(with_org, with_society)
        return with_org

    @FEWER
    @given(
        years=st.integers(0, 5),
        left_days_ago=st.none() | st.integers(1, 365 * 7),
        exiled=st.booleans(),
        below=st.integers(0, 2),
    )
    @example(years=2, left_days_ago=200, exiled=False, below=0)
    @example(years=2, left_days_ago=365 * 3, exiled=False, below=0)
    @example(years=2, left_days_ago=365 * 10, exiled=True, below=0)
    @example(years=2, left_days_ago=None, exiled=False, below=0)
    @example(years=2, left_days_ago=None, exiled=False, below=1)
    @example(years=2, left_days_ago=None, exiled=False, below=2)
    def test_membership_ties_her_for_the_authored_years_and_exile_for_good(
        self, years: int, left_days_ago: int | None, exiled: bool, below: int
    ) -> None:
        flush_cache()
        self.assertFalse(self._associated())
        config = AssociationConfig.load()
        config.former_member_years = years
        config.save()
        org = self.org
        for _step in range(below):
            org = OrganizationFactory(parent_org=org, society=self.society)
        # An hour short of the day, so the edge of the last year is still inside it.
        left_at = (
            timezone.now() - timedelta(days=left_days_ago, hours=-1)
            if left_days_ago is not None
            else None
        )
        OrganizationMembershipFactory(
            persona=self.sheet.primary_persona,
            organization=org,
            left_at=left_at,
            exiled_at=left_at if exiled else None,
        )

        current = left_days_ago is None
        lately = left_days_ago is not None and left_days_ago <= 365 * years
        self.assertEqual(self._associated(), current or lately or exiled)

    @FEWER
    @given(
        missions=st.integers(1, 4),
        days=st.integers(1, 120),
        done_days_ago=st.lists(st.integers(1, 200), max_size=5),
    )
    @example(missions=3, days=90, done_days_ago=[5, 5])
    @example(missions=3, days=90, done_days_ago=[5, 5, 5])
    @example(missions=3, days=90, done_days_ago=[5, 5, 100])
    def test_enough_recent_work_for_its_people_ties_her(
        self, missions: int, days: int, done_days_ago: list[int]
    ) -> None:
        flush_cache()
        config = AssociationConfig.load()
        config.work_missions, config.work_days = missions, days
        config.save()
        offer = NPCServiceOfferFactory(role=NPCRoleFactory(faction_affiliation=self.org))
        for ago in done_days_ago:
            MissionInstanceFactory(
                source_offer=offer,
                accepted_as_persona=self.sheet.primary_persona,
                status=MissionStatus.COMPLETE,
                completed_at=timezone.now() - timedelta(days=ago, hours=-1),
            )

        recent = sum(1 for ago in done_days_ago if ago <= days)
        self.assertEqual(self._associated(), recent >= missions)


class WhoSheIs(TestCase):
    """The leaves #4145 gave upbringings: her species, and the origin she answered."""

    def test_a_rule_matches_her_species_and_the_one_she_was_born(self) -> None:
        """ "A Human Vampire matches both Human and Vampire"."""
        species = [SpeciesFactory() for _ in range(3)]
        for hers, born in product(range(3), (None, 0, 1, 2)):
            with self.subTest(hers=hers, born=born):
                sheet = CharacterSheetFactory(
                    species=species[hers],
                    base_species=species[born] if born is not None else None,
                )
                context = CharacterPredicateContext(sheet.character)
                for index, row in enumerate(species):
                    matches = evaluate(_leaf("has_species", species_id=row.pk), context)
                    self.assertEqual(matches, index in (hers, born))

    def test_a_rule_matches_only_the_upbringing_she_answered(self) -> None:
        """ "True if the character answered a slot of this origin template"."""
        slots = [OriginTemplateSlotFactory() for _ in range(3)]
        for answered in (None, 0, 1, 2):
            with self.subTest(answered=answered):
                sheet = CharacterSheetFactory()
                if answered is not None:
                    CharacterOriginSlot.objects.create(sheet=sheet, slot=slots[answered], value="x")
                context = CharacterPredicateContext(sheet.character)
                for index, slot in enumerate(slots):
                    rule = _leaf("has_upbringing", origin_template_id=slot.template_id)
                    self.assertEqual(evaluate(rule, context), index == answered)


#: The name staff give a row: the first letter seen, no control characters.
row_names = st.text(st.characters(categories=("L", "Nd")), min_size=1, max_size=20)


class WhyARuleLetHerThrough(HypothesisTestCase):
    """ "A short second-person line ("you are Cinderi") ... composed from the authored row's
    own display name" (``world.predicates.describe``). The words before the name are the
    ones players read today, carried over from the unit tests this replaced."""

    @FEWER
    @given(name=row_names)
    @example(name="Cinderi")
    def test_the_reason_is_the_rows_own_name_in_the_second_person(self, name: str) -> None:
        looked_up = (
            SpeciesFactory,
            OriginTemplateFactory,
            DistinctionFactory,
            AchievementFactory,
            ItemTemplateFactory,
        )
        # Another row stands before and after each one, and neither lends it a name.
        for factory in looked_up:
            factory()
        reasons = (
            (_leaf("has_species", species_id=SpeciesFactory(name=name).pk), f"you are {name}"),
            (
                _leaf(
                    "has_upbringing",
                    origin_template_id=OriginTemplateFactory(name=f"{name} upbringing").pk,
                ),
                f"your upbringing: {name} upbringing",
            ),
            (
                _leaf(
                    "has_distinction",
                    slug=DistinctionFactory(name=f"{name} mark", slug="mark").slug,
                ),
                f"you have {name} mark",
            ),
            (
                _leaf(
                    "has_achievement",
                    slug=AchievementFactory(name=f"{name} feat", slug="feat").slug,
                ),
                f"you have {name} feat",
            ),
            (
                _leaf("has_item", template_id=ItemTemplateFactory(name=f"{name} item").pk),
                f"you have {name} item",
            ),
            (_leaf("is_member_of_org", org=name), f"you belong to {name}"),
            (_leaf("min_org_rank", org=name, rank=2), f"you belong to {name}"),
            (_leaf("is_member_of_society", society=name), f"your standing in {name}"),
            (
                _leaf("min_society_standing", society=name, tier="liked"),
                f"your standing in {name}",
            ),
            (_leaf("has_codex_entry", subject="S", name=name), f"you have {name}"),
            (_leaf("has_skill", skill=name), f"you have {name}"),
            (_leaf("min_trait", trait=name, value=3), f"you have {name}"),
            (_leaf("has_resonance", name=name), f"you have {name}"),
            (_leaf("has_capability", name=name), f"you have {name}"),
        )
        for factory in looked_up:
            factory()
        for leaf, reason in reasons:
            self.assertEqual(describe_leaf(leaf), reason)

    def test_a_leaf_with_no_wording_or_no_row_gives_no_reason(self) -> None:
        for leaf in (
            _leaf("has_thread"),
            _leaf("min_character_level", level=3),
            _leaf("has_species", species_id=0),
            _leaf("has_distinction", slug="nope"),
        ):
            self.assertIsNone(describe_leaf(leaf))
