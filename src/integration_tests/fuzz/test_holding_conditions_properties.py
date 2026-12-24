"""Fuzz: which conditions someone holds after things land on them and come off.

The rules, from ``docs/systems/conditions.md`` and the services' docstrings:

- ``max_stacks``: "every application stops at max_stacks"; one row is held however often a
  condition lands. Stacks that raise intensity keep "the higher severity and never add to
  it"; stacks that raise duration add their rounds. At the maximum "a weaker application
  changes nothing" and any other refreshes the severity and the rounds.
- A pre-authored interaction (``ConditionInteractionOutcome``): a held condition may remove
  itself or refuse the other when that one lands, and a landing condition may remove a held
  one or refuse to land beside it. A suppressed condition takes no part, and a batch reads
  the same rules as one application at a time.
- Suppressed means held and doing nothing. ``has_condition``, ``get_active_conditions``, the
  cached handler and the resistance the handler sums agree at every moment.

The oracles below keep a plain dict of what should be held and never read the services.
"""

from __future__ import annotations

from dataclasses import dataclass

from evennia.objects.models import ObjectDB
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.conditions.constants import (
    ConditionInteractionOutcome as Outcome,
    ConditionInteractionTrigger as Trigger,
    DurationType,
    StackBehavior,
)
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionConditionInteractionFactory,
    ConditionResistanceModifierFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionInstance, ConditionTemplate, DamageType
from world.conditions.services import (
    apply_condition,
    bulk_apply_conditions,
    clear_all_conditions,
    get_active_conditions,
    has_condition,
    process_round_end,
    remove_condition,
    remove_conditions_by_category,
    suppress_condition,
    unsuppress_condition,
)
from world.conditions.test_helpers import forget_rolled_back_rows
from world.conditions.types import BulkConditionApplication
from world.traits.factories import CheckOutcomeFactory

#: Each example builds its own people and rows, so half the usual number are drawn; the
#: written examples pin the boundaries.
FEWER = settings(max_examples=25)

DEFAULT_ROUNDS = 3


@dataclass(frozen=True)
class Landing:
    """One application: how hard, how many stacks, and its rounds (None: the condition's)."""

    severity: int
    stacks: int = 1
    rounds: int | None = None


landings = st.lists(
    st.builds(
        Landing,
        severity=st.integers(1, 9),
        stacks=st.integers(1, 3),
        rounds=st.none() | st.integers(1, 9),
    ),
    min_size=1,
    max_size=5,
)


class LandingAgain(HypothesisTestCase):
    """The same condition lands on one character several times."""

    def _land(self, template: ConditionTemplate, run: list[Landing]) -> ConditionInstance:
        character = CharacterSheetFactory().character
        for landing in run:
            (result,) = bulk_apply_conditions(
                [
                    BulkConditionApplication(
                        target=character,
                        template=template,
                        severity=landing.severity,
                        duration_rounds=landing.rounds,
                        stack_count=landing.stacks,
                    )
                ]
            )
            self.assertTrue(result.success)
        return ConditionInstance.objects.get(target=character, condition=template)

    @FEWER
    @given(run=landings, most=st.integers(2, 6), behavior=st.sampled_from(StackBehavior.values))
    @example(run=[Landing(2), Landing(5), Landing(1)], most=2, behavior="intensity")
    @example(run=[Landing(1), Landing(1)], most=5, behavior="duration")
    @example(run=[Landing(1), Landing(1, stacks=3)], most=6, behavior="both")
    @example(run=[Landing(3, stacks=2), Landing(2), Landing(4, rounds=1)], most=2, behavior="both")
    def test_stacks_add_up_to_the_maximum_and_bring_what_the_condition_says(
        self, run: list[Landing], most: int, behavior: str
    ) -> None:
        forget_rolled_back_rows()
        template = ConditionTemplateFactory(
            max_stacks=most,
            stack_behavior=behavior,
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=DEFAULT_ROUNDS,
        )

        held = self._land(template, run)

        stacks, severity, rounds = 0, 0, 0
        for landing in run:
            lasts = landing.rounds or DEFAULT_ROUNDS
            if stacks == most:  # no room: a weaker one changes nothing, any other refreshes
                if landing.severity >= severity:
                    severity, rounds = landing.severity, lasts
                continue
            if stacks == 0 or behavior != StackBehavior.DURATION:
                severity = max(severity, landing.severity)
            if stacks == 0 or behavior != StackBehavior.INTENSITY:
                rounds += lasts
            stacks = min(most, stacks + landing.stacks)
        self.assertEqual(
            (held.stacks, held.severity, held.rounds_remaining), (stacks, severity, rounds)
        )
        # A cure that takes one stack leaves the rest, and the last one ends it.
        for left in range(held.stacks - 1, -1, -1):
            self.assertTrue(remove_condition(held.target, template, remove_all_stacks=False))
            rows = ConditionInstance.objects.filter(target=held.target, condition=template)
            self.assertEqual(list(rows.values_list("stacks", flat=True)), [left] if left else [])

    @FEWER
    @given(run=landings)
    @example(run=[Landing(2, rounds=9), Landing(5, rounds=4)])
    @example(run=[Landing(5, rounds=4), Landing(2, rounds=9)])
    def test_one_that_does_not_stack_keeps_the_strongest_landing(self, run: list[Landing]) -> None:
        forget_rolled_back_rows()
        template = ConditionTemplateFactory(
            max_stacks=1,
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=DEFAULT_ROUNDS,
        )

        held = self._land(template, run)

        strongest = max(landing.severity for landing in run)
        latest = [landing for landing in run if landing.severity == strongest][-1]
        self.assertEqual((held.stacks, held.severity), (1, strongest))
        self.assertEqual(held.rounds_remaining, latest.rounds or DEFAULT_ROUNDS)

    @FEWER
    @given(
        batch=st.lists(
            st.tuples(st.integers(0, 1), st.integers(0, 1), st.integers(1, 9), st.integers(1, 9)),
            min_size=1,
            max_size=4,
            unique_by=lambda entry: entry[:2],
        )
    )
    @example(batch=[(0, 0, 3, 9), (1, 1, 1, 2)])
    @example(batch=[(0, 0, 3, 9), (0, 1, 1, 2)])
    def test_a_batch_gives_each_person_their_own(
        self, batch: list[tuple[int, int, int, int]]
    ) -> None:
        """Each entry: who, which condition, its severity and its rounds; one caster and
        one line of source for the whole batch."""
        forget_rolled_back_rows()
        people = [CharacterSheetFactory().character for _ in range(2)]
        templates = [
            ConditionTemplateFactory(default_duration_type=DurationType.ROUNDS) for _ in range(2)
        ]
        caster = CharacterSheetFactory().character

        bulk_apply_conditions(
            [
                BulkConditionApplication(
                    target=people[who],
                    template=templates[which],
                    severity=severity,
                    duration_rounds=rounds,
                )
                for who, which, severity, rounds in batch
            ],
            source_character=caster,
            source_description="spell hit",
        )

        held = ConditionInstance.objects.filter(target__in=people)
        self.assertEqual(
            set(held.values_list("target_id", "condition_id", "severity", "rounds_remaining")),
            {
                (people[who].pk, templates[which].pk, severity, rounds)
                for who, which, severity, rounds in batch
            },
        )
        self.assertEqual(
            set(held.values_list("source_character_id", "source_description")),
            {(caster.pk, "spell hit")},
        )


class ResistingALanding(SeededLevelLadderMixin, HypothesisTestCase):
    """ "Success (SL > 0) means the target resisted: no instance is created", with
    "message=resisted"; "resist_check_type=None (the default) means unconditional application"."""

    @FEWER
    @given(
        level=st.integers(-2, 2),
        difficulty=st.integers(1, 5),
        resistible=st.booleans(),
        batched=st.booleans(),
    )
    @example(level=1, difficulty=1, resistible=True, batched=False)
    @example(level=0, difficulty=1, resistible=True, batched=True)
    @example(level=1, difficulty=1, resistible=False, batched=True)
    def test_a_success_keeps_it_off_and_anything_less_lets_it_land(
        self, level: int, difficulty: int, resistible: bool, batched: bool
    ) -> None:
        forget_rolled_back_rows()
        check = CheckTypeFactory()
        template = ConditionTemplateFactory(
            resist_check_type=check if resistible else None, resist_difficulty_level=difficulty
        )
        character = CharacterSheetFactory().character
        outcome = CheckOutcomeFactory(name=f"<at {level}>", success_level=level)

        with force_check_outcome(outcome) as roll:
            if batched:
                (result,) = bulk_apply_conditions([BulkConditionApplication(character, template)])
            else:
                result = apply_condition(character, template)

        self.assertEqual(len(roll.calls), int(resistible))
        if resistible:
            self.assertEqual(roll.check_type, check)
            # Level 1 is 18 points on the seeded ladder and each level is 8 more.
            self.assertEqual(roll.target_difficulty, 18 + 8 * (difficulty - 1))
        kept_off = resistible and level > 0
        self.assertEqual((result.success, result.message == "resisted"), (not kept_off, kept_off))
        self.assertEqual(has_condition(character, template), not kept_off)

    @FEWER
    @given(levels=st.lists(st.integers(-2, 2), min_size=2, max_size=4))
    @example(levels=[1, 0])
    def test_everyone_in_a_batch_resists_for_themselves(self, levels: list[int]) -> None:
        forget_rolled_back_rows()
        template = ConditionTemplateFactory(
            resist_check_type=CheckTypeFactory(), resist_difficulty_level=1
        )
        people = [CharacterSheetFactory().character for _ in levels]
        outcomes = [CheckOutcomeFactory(name=f"<at {n}>", success_level=n) for n in levels]

        with force_check_outcome(*outcomes) as roll:
            bulk_apply_conditions([BulkConditionApplication(who, template) for who in people])

        self.assertEqual(len(roll.calls), len(levels))
        self.assertEqual(
            [has_condition(who, template) for who in people], [level <= 0 for level in levels]
        )


COUNT = 4
indexes = st.integers(0, COUNT - 1)
#: What a held condition does when the other lands, and what a landing one does.
WHEN_OTHER_LANDS = (Outcome.REMOVE_SELF, Outcome.PREVENT_OTHER)
WHEN_IT_LANDS = (Outcome.REMOVE_OTHER, Outcome.PREVENT_SELF)
#: One authored rule: (whose rule, about which other, what it does).
rules = st.lists(
    st.tuples(indexes, indexes, st.sampled_from(WHEN_OTHER_LANDS + WHEN_IT_LANDS)).filter(
        lambda rule: rule[0] != rule[1]
    ),
    max_size=5,
    unique_by=lambda rule: (rule[0], rule[1], rule[2] in WHEN_IT_LANDS),
)


class OneConditionMeetsAnother(HypothesisTestCase):
    """Four conditions with authored rules between them land in some order."""

    @FEWER
    @given(
        rules=rules,
        order=st.lists(indexes, min_size=1, max_size=5),
        suppressed=st.none() | indexes,
        batched=st.booleans(),
    )
    # Wet puts out Burning; Burning keeps Frozen from landing.
    @example(
        rules=[(0, 1, Outcome.REMOVE_SELF), (0, 2, Outcome.PREVENT_OTHER)],
        order=[0, 2, 1, 2],
        suppressed=None,
        batched=False,
    )
    # What the first of a batch removes is gone for the second, and can land again.
    @example(
        rules=[(1, 0, Outcome.REMOVE_OTHER), (0, 2, Outcome.PREVENT_OTHER)],
        order=[0, 1, 2, 0],
        suppressed=None,
        batched=True,
    )
    # A suppressed condition refuses nothing.
    @example(rules=[(0, 1, Outcome.PREVENT_OTHER)], order=[1], suppressed=0, batched=True)
    def test_what_is_held_follows_the_authored_rules(
        self,
        rules: list[tuple[int, int, str]],
        order: list[int],
        suppressed: int | None,
        batched: bool,
    ) -> None:
        forget_rolled_back_rows()
        character = CharacterSheetFactory().character
        templates = [ConditionTemplateFactory() for _ in range(COUNT)]
        for owner, other, outcome in rules:
            ConditionConditionInteractionFactory(
                condition=templates[owner],
                other_condition=templates[other],
                trigger=(
                    Trigger.ON_SELF_APPLIED
                    if outcome in WHEN_IT_LANDS
                    else Trigger.ON_OTHER_APPLIED
                ),
                outcome=outcome,
            )
        if suppressed is not None:
            apply_condition(character, templates[suppressed])
            suppress_condition(character, templates[suppressed])
            order = [index for index in order if index != suppressed]

        if batched:
            results = bulk_apply_conditions(
                [BulkConditionApplication(target=character, template=templates[i]) for i in order]
            )
        else:
            results = [apply_condition(character, templates[index]) for index in order]

        held: set[int] = set()
        for lands, result in zip(order, results, strict=True):
            refused = any(
                (owner in held and other == lands and outcome == Outcome.PREVENT_OTHER)
                or (owner == lands and other in held and outcome == Outcome.PREVENT_SELF)
                for owner, other, outcome in rules
            )
            self.assertEqual((result.success, result.was_prevented), (not refused, refused))
            if refused:
                self.assertIn(result.prevented_by, {templates[index] for index in held})
                continue
            gone = {
                owner
                for owner, other, outcome in rules
                if owner in held and other == lands and outcome == Outcome.REMOVE_SELF
            } | {
                other
                for owner, other, outcome in rules
                if owner == lands and other in held and outcome == Outcome.REMOVE_OTHER
            }
            self.assertEqual(set(result.removed_conditions), {templates[i] for i in gone})
            held = (held - gone) | {lands}
        self.assertEqual(
            {row.condition for row in get_active_conditions(character)},
            {templates[index] for index in held},
        )


#: The resistance to fire each condition gives while it is active.
FIRE = (10, -15, 5, 40)
#: The conditions filed under the first category, and the ones staff ticked harmful.
FIRST_CATEGORY = {0, 1}
HARMFUL = {1, 2}

actions = st.lists(
    st.tuples(st.sampled_from(("apply", "batch", "remove", "suppress", "unsuppress")), indexes)
    | st.tuples(
        st.sampled_from(("round", "remove category", "clear category", "clear harmful", "clear")),
        st.none(),
    ),
    min_size=1,
    max_size=10,
)


class _Bearer:
    """Someone who holds conditions, beside a plain record of what they should hold."""

    def __init__(self, case: HypothesisTestCase, body: ObjectDB, fire: DamageType) -> None:
        self.case = case
        self.body = body
        self.fire = fire
        self.categories = [ConditionCategoryFactory(), ConditionCategoryFactory()]
        self.templates = [
            ConditionTemplateFactory(
                category=self.categories[0 if index in FIRST_CATEGORY else 1],
                is_negative=index in HARMFUL,
                default_duration_type=DurationType.ROUNDS,
                default_duration_value=2,
            )
            for index in range(COUNT)
        ]
        for template, value in zip(self.templates, FIRE, strict=True):
            ConditionResistanceModifierFactory(
                condition=template, damage_type=fire, modifier_value=value
            )
        #: Each held condition's rounds left, and which of them are suppressed.
        self.rounds: dict[int, int] = {}
        self.suppressed: set[int] = set()

    @property
    def active(self) -> set[int]:
        return set(self.rounds) - self.suppressed

    def _named(self, held: set[int]) -> set[ConditionTemplate]:
        return {self.templates[index] for index in held}

    def _let_go(self, gone: set[int]) -> None:
        self.rounds = {index: left for index, left in self.rounds.items() if index not in gone}
        self.suppressed -= gone

    def one_condition(self, step: str, index: int) -> None:
        """A step that names one condition; each answers whether it found it."""
        template = self.templates[index]
        found = index in self.rounds
        if step in ("apply", "batch"):
            if index in self.suppressed:
                return  # what a landing does to a suppressed one is written down nowhere
            if step == "apply":
                apply_condition(self.body, template)
            else:
                bulk_apply_conditions([BulkConditionApplication(self.body, template)])
            self.rounds[index] = 2
        elif step == "remove":
            self.case.assertEqual(remove_condition(self.body, template), index in self.active)
            self._let_go({index} & self.active)
        elif step == "suppress":
            self.case.assertEqual(suppress_condition(self.body, template), found)
            self.suppressed |= {index} & set(self.rounds)
        else:
            self.case.assertEqual(unsuppress_condition(self.body, template), found)
            self.suppressed -= {index}

    def everything(self, step: str) -> None:
        """A step over all they hold: a round passing, or a cure that clears many at once."""
        if step == "round":
            process_round_end(self.body)
            for index in self.active:
                self.rounds[index] -= 1
            self._let_go({index for index, left in self.rounds.items() if left == 0})
            return
        if step == "remove category":
            gone = self.active & FIRST_CATEGORY
            removed = remove_conditions_by_category(self.body, self.categories[0])
            self.case.assertEqual(set(removed), self._named(gone))
        else:
            reach = {"clear category": FIRST_CATEGORY, "clear harmful": HARMFUL}
            gone = set(self.rounds) & reach.get(step, set(self.rounds))
            cleared = clear_all_conditions(
                self.body,
                only_negative=step == "clear harmful",
                only_category=self.categories[0] if step == "clear category" else None,
            )
            self.case.assertEqual(cleared, len(gone))
        self._let_go(gone)

    def assert_every_reader_agrees(self) -> None:
        body, active = self.body, self._named(self.active)
        for index, template in enumerate(self.templates):
            self.case.assertEqual(has_condition(body, template), template in active)
            self.case.assertEqual(
                has_condition(body, template, include_suppressed=True), index in self.rounds
            )
            self.case.assertEqual(body.conditions.has_template(template), template in active)
        self.case.assertEqual({row.condition for row in body.conditions.active()}, active)
        self.case.assertEqual({row.condition for row in get_active_conditions(body)}, active)
        filed = get_active_conditions(body, category=self.categories[0])
        self.case.assertEqual(
            {row.condition for row in filed}, self._named(self.active & FIRST_CATEGORY)
        )


class WhatIsHeldNow(HypothesisTestCase):
    """Conditions come and go; every reader agrees on what is active after each step."""

    @FEWER
    @given(steps=actions, on_character=st.booleans())
    @example(steps=[("apply", 0), ("suppress", 0), ("unsuppress", 0)], on_character=True)
    @example(steps=[("batch", 0), ("round", None), ("round", None)], on_character=True)
    @example(
        steps=[("apply", 1), ("apply", 3), ("clear harmful", None), ("clear", None)],
        on_character=False,
    )
    def test_every_reader_agrees_after_every_step(
        self, steps: list[tuple[str, int | None]], on_character: bool
    ) -> None:
        forget_rolled_back_rows()
        body = (
            CharacterSheetFactory().character
            if on_character
            else ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
        )
        fire = DamageTypeFactory()
        bearer = _Bearer(self, body, fire)

        for step, index in steps:
            body.conditions.active()  # a warm cache is what a write must drop
            if index is None:
                bearer.everything(step)
            else:
                bearer.one_condition(step, index)
            bearer.assert_every_reader_agrees()
            if on_character:
                self.assertEqual(
                    body.conditions.resistance_modifier(fire),
                    sum(FIRE[index] for index in bearer.active),
                )
