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
from datetime import timedelta

from django.db import connection
from django.utils import timezone
from evennia.objects.models import ObjectDB
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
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
    ConditionModifierEffectFactory,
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
    get_condition_modifier_total,
    has_condition,
    process_round_end,
    remove_condition,
    remove_conditions_by_category,
    suppress_condition,
    unsuppress_condition,
)
from world.conditions.test_helpers import forget_rolled_back_rows
from world.conditions.types import ApplyConditionResult, BulkConditionApplication
from world.mechanics.factories import ModifierTargetFactory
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

    def _land(
        self, template: ConditionTemplate, run: list[Landing]
    ) -> tuple[ConditionInstance, list[ApplyConditionResult]]:
        """Land every one in turn: one stack through ``apply_condition``, more through a batch."""
        character = CharacterSheetFactory().character
        results = []
        for landing in run:
            if landing.stacks == 1:
                result = apply_condition(
                    character,
                    template,
                    severity=landing.severity,
                    duration_rounds=landing.rounds,
                )
            else:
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
            results.append(result)
        return ConditionInstance.objects.get(target=character, condition=template), results

    @FEWER
    @given(run=landings, most=st.integers(2, 6), behavior=st.sampled_from(StackBehavior.values))
    @example(run=[Landing(1), Landing(1)], most=5, behavior="intensity")
    @example(run=[Landing(1), Landing(1), Landing(1)], most=2, behavior="intensity")
    @example(run=[Landing(1), Landing(1, stacks=3)], most=10, behavior="intensity")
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

        held, results = self._land(template, run)

        stacks, severity, rounds = 0, 0, 0
        for landing, result in zip(run, results, strict=True):
            lasts = landing.rounds or DEFAULT_ROUNDS
            if stacks == most:  # no room: a weaker one changes nothing, any other refreshes
                if landing.severity >= severity:
                    severity, rounds = landing.severity, lasts
                self.assertEqual(result.stacks_added, 0)
                continue
            if stacks == 0 or behavior != StackBehavior.DURATION:
                severity = max(severity, landing.severity)
            if stacks == 0 or behavior != StackBehavior.INTENSITY:
                rounds += lasts
            added = min(landing.stacks, most - stacks)
            self.assertEqual(result.stacks_added, added)
            if stacks:
                self.assertIn(f"stacked to {stacks + added}", result.message)
            stacks += added
        self.assertEqual(
            (held.stacks, held.severity, held.rounds_remaining), (stacks, severity, rounds)
        )

    @FEWER
    @given(stacks=st.integers(1, 5), every_stack=st.booleans())
    @example(stacks=3, every_stack=False)
    @example(stacks=3, every_stack=True)
    @example(stacks=1, every_stack=False)
    def test_a_cure_takes_one_stack_or_every_stack(self, stacks: int, every_stack: bool) -> None:
        """ "remove_all_stacks: If False, only remove one stack"; the last one ends it."""
        forget_rolled_back_rows()
        template = ConditionTemplateFactory(max_stacks=5)
        held, _results = self._land(template, [Landing(1, stacks=stacks)])

        self.assertTrue(remove_condition(held.target, template, remove_all_stacks=every_stack))

        left = 0 if every_stack else stacks - 1
        rows = ConditionInstance.objects.filter(target=held.target, condition=template)
        self.assertEqual(list(rows.values_list("stacks", flat=True)), [left] if left else [])
        self.assertEqual(has_condition(held.target, template), left > 0)

    @FEWER
    @given(run=landings)
    @example(run=[Landing(2), Landing(5)])
    @example(run=[Landing(2, rounds=9), Landing(5, rounds=4)])
    @example(run=[Landing(5, rounds=4), Landing(2, rounds=9)])
    def test_one_that_does_not_stack_keeps_the_strongest_landing(self, run: list[Landing]) -> None:
        forget_rolled_back_rows()
        template = ConditionTemplateFactory(
            max_stacks=1,
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=DEFAULT_ROUNDS,
        )

        held, results = self._land(template, run)

        strongest_yet = run[0].severity
        for landing, result in zip(run[1:], results[1:], strict=True):
            self.assertEqual("refreshed" in result.message, landing.severity >= strongest_yet)
            self.assertEqual(result.stacks_added, 0)
            strongest_yet = max(strongest_yet, landing.severity)
        strongest = max(landing.severity for landing in run)
        latest = [landing for landing in run if landing.severity == strongest][-1]
        self.assertEqual((held.stacks, held.severity), (1, strongest))
        self.assertEqual(held.rounds_remaining, latest.rounds or DEFAULT_ROUNDS)

    @FEWER
    @given(
        severity=st.integers(1, 9),
        rounds=st.none() | st.integers(1, 12),
        cast=st.booleans(),
    )
    @example(severity=1, rounds=None, cast=False)
    @example(severity=5, rounds=None, cast=False)
    @example(severity=1, rounds=10, cast=False)
    @example(severity=1, rounds=None, cast=True)
    def test_one_landing_is_what_was_asked_for(
        self, severity: int, rounds: int | None, cast: bool
    ) -> None:
        """Its severity, its rounds (the condition's own when none are given) and who did it."""
        forget_rolled_back_rows()
        template = ConditionTemplateFactory(
            default_duration_type=DurationType.ROUNDS, default_duration_value=DEFAULT_ROUNDS
        )
        character = CharacterSheetFactory().character
        caster = CharacterSheetFactory().character if cast else None
        words = "Fireball spell" if cast else ""

        result = apply_condition(
            character,
            template,
            severity=severity,
            duration_rounds=rounds,
            source_character=caster,
            source_description=words,
        )

        self.assertEqual((result.success, result.stacks_added), (True, 1))
        row = ConditionInstance.objects.get(target=character)
        self.assertEqual((result.instance, row.condition), (row, template))
        self.assertEqual((row.severity, row.rounds_remaining), (severity, rounds or 3))
        self.assertEqual((row.source_character, row.source_description), (caster, words))
        self.assertIsNone(row.source_vow, "nobody here has engaged a vow to record")

    @FEWER
    @given(
        batch=st.lists(
            st.tuples(st.integers(0, 1), st.integers(0, 1), st.integers(1, 9), st.integers(1, 9)),
            max_size=4,
            unique_by=lambda entry: entry[:2],
        )
    )
    @example(batch=[])
    @example(batch=[(0, 0, 1, 3), (1, 0, 1, 3)])
    @example(batch=[(0, 0, 3, 9), (0, 1, 1, 2)])
    @example(batch=[(0, 0, 3, 10), (1, 1, 1, 2)])
    def test_a_batch_gives_each_person_their_own(
        self, batch: list[tuple[int, int, int, int]]
    ) -> None:
        """Each entry: who, which condition, its severity and its rounds; one caster and
        one line of source for the whole batch. A batch of nothing does nothing."""
        forget_rolled_back_rows()
        people = [CharacterSheetFactory().character for _ in range(2)]
        templates = [
            ConditionTemplateFactory(default_duration_type=DurationType.ROUNDS) for _ in range(2)
        ]
        caster = CharacterSheetFactory().character

        results = bulk_apply_conditions(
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

        self.assertEqual([result.success for result in results], [True] * len(batch))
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
            {(caster.pk, "spell hit")} if batch else set(),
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
    @example(level=0, difficulty=1, resistible=True, batched=False)
    @example(level=1, difficulty=1, resistible=False, batched=False)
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
            self.assertEqual(roll.extra_traits, ())
        kept_off = resistible and level > 0
        self.assertEqual((result.success, result.message == "resisted"), (not kept_off, kept_off))
        self.assertEqual(result.instance is None, kept_off)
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
            results = bulk_apply_conditions(
                [BulkConditionApplication(who, template) for who in people]
            )

        self.assertEqual(len(roll.calls), len(levels))
        self.assertEqual(
            [result.message == "resisted" for result in results], [level > 0 for level in levels]
        )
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
    """Four conditions with authored rules between them land in some order. In a batch the
    first lands alone, so the rest meet one condition held before and those landing with them."""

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
    # One held before the batch refuses only the one it is written against.
    @example(rules=[(0, 2, Outcome.PREVENT_OTHER)], order=[0, 1, 2], suppressed=None, batched=True)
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
            entries = [BulkConditionApplication(character, templates[index]) for index in order]
            results = bulk_apply_conditions(entries[:1]) + bulk_apply_conditions(entries[1:])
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
#: What each adds to one number on the sheet while it is active.
FOCUS = (35, 50, -20, 7)
#: The conditions filed under the first category, and the ones staff ticked harmful.
FIRST_CATEGORY = {0, 1}
HARMFUL = {1, 2}

ONE_CONDITION = ("apply", "batch", "remove", "suppress", "unsuppress")
CURES_MANY = ("remove category", "clear category", "clear harmful", "clear")

type Step = tuple[str, int | None]

#: Who holds the conditions: a character with a sheet, one with none, or a room.
HER, SHEETLESS, ROOM = "a character", "a character with no sheet", "a room"
BODIES = (HER, SHEETLESS, ROOM)
bodies = st.sampled_from(BODIES)


def _steps(*names: str, longest: int = 4) -> st.SearchStrategy[list[Step]]:
    """Runs of the named steps; one that names a condition draws which."""
    one = [st.tuples(st.just(name), indexes) for name in names if name in ONE_CONDITION]
    many = [st.tuples(st.just(name), st.none()) for name in names if name not in ONE_CONDITION]
    return st.lists(st.one_of(*one, *many), min_size=1, max_size=longest)


class _Bearer:
    """Someone who holds conditions, beside a plain record of what they should hold."""

    def __init__(self, case: HypothesisTestCase, kind: str) -> None:
        self.case = case
        self.kind = kind
        self.body: ObjectDB = {
            HER: lambda: CharacterSheetFactory().character,
            SHEETLESS: CharacterFactory,
            ROOM: lambda: ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room"),
        }[kind]()
        self.fire: DamageType = DamageTypeFactory()
        self.focus = ModifierTargetFactory()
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
        for template, fire, focus in zip(self.templates, FIRE, FOCUS, strict=True):
            ConditionResistanceModifierFactory(
                condition=template, damage_type=self.fire, modifier_value=fire
            )
            ConditionModifierEffectFactory(
                condition=template, modifier_target=self.focus, value=focus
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

    def take(self, steps: list[Step]) -> None:
        """Every step in turn, with every reader asked before (a warm cache) and after."""
        self.assert_every_reader_agrees()
        for step, index in steps:
            if index is None:
                self.everything(step)
            else:
                self.one_condition(step, index)
            self.assert_every_reader_agrees()

    def assert_every_reader_agrees(self) -> None:
        body, active = self.body, self._named(self.active)
        for index, template in enumerate(self.templates):
            self.case.assertEqual(has_condition(body, template), template in active)
            self.case.assertEqual(
                has_condition(body, template, include_suppressed=True), index in self.rounds
            )
            self.case.assertEqual(body.conditions.has_template(template), template in active)
            self.case.assertEqual(
                [row.condition for row in get_active_conditions(body, condition=template)],
                [template] if template in active else [],
            )
        self.case.assertEqual({row.condition for row in body.conditions.active()}, active)
        self.case.assertEqual({row.condition for row in get_active_conditions(body)}, active)
        self.case.assertEqual(
            {row.condition for row in get_active_conditions(body, include_suppressed=True)},
            self._named(set(self.rounds)),
        )
        filed = get_active_conditions(body, category=self.categories[0])
        self.case.assertEqual(
            {row.condition for row in filed}, self._named(self.active & FIRST_CATEGORY)
        )
        ends = body.conditions.instances_for_templates({self.templates[0], self.templates[-1]})
        self.case.assertEqual(
            {row.condition for row in ends}, self._named(self.active & {0, COUNT - 1})
        )
        if self.kind != ROOM:
            self.case.assertEqual(
                body.conditions.resistance_modifier(self.fire),
                sum(FIRE[index] for index in self.active),
            )
        if self.kind == HER:
            self.case.assertEqual(
                get_condition_modifier_total(body.sheet_data, self.focus),
                sum(FOCUS[index] for index in self.active),
            )


class WhatIsHeldNow(HypothesisTestCase):
    """Conditions come and go; every reader agrees on what is active after each step. A
    character and a room keep their conditions the same way."""

    def _bearer(self, kind: str) -> _Bearer:
        forget_rolled_back_rows()
        return _Bearer(self, kind)

    def test_someone_who_holds_nothing_answers_no_to_everything(self) -> None:
        for kind in BODIES:
            with self.subTest(kind=kind):
                bearer = self._bearer(kind)

                self.assertEqual(bearer.body.conditions.active(), [])
                bearer.take([("remove", 0), ("suppress", 0), ("unsuppress", 0)])
                bearer.take([(cure, None) for cure in CURES_MANY])

    @FEWER
    @given(steps=_steps("apply", "batch"), kind=bodies)
    @example(steps=[("apply", 0)], kind=HER)
    @example(steps=[("apply", 0)], kind=ROOM)
    @example(steps=[("batch", 0)], kind=HER)
    @example(steps=[("apply", 0), ("apply", 2)], kind=HER)
    def test_what_lands_is_seen_at_once(self, steps: list[Step], kind: str) -> None:
        self._bearer(kind).take(steps)

    @FEWER
    @given(steps=_steps("apply", "remove"), kind=bodies)
    @example(steps=[("apply", 0), ("remove", 0)], kind=HER)
    @example(steps=[("apply", 0), ("remove", 0)], kind=ROOM)
    def test_what_is_cured_stops_at_once(self, steps: list[Step], kind: str) -> None:
        self._bearer(kind).take(steps)

    @FEWER
    @given(
        landed=st.sets(indexes),
        held_back=st.none() | indexes,
        cure=st.sampled_from(CURES_MANY),
        kind=bodies,
    )
    @example(landed={0, 1, 2}, held_back=None, cure="remove category", kind=HER)
    @example(landed={0, 1}, held_back=None, cure="clear", kind=HER)
    @example(landed={0, 1}, held_back=None, cure="clear harmful", kind=HER)
    @example(landed={0, 2}, held_back=None, cure="clear category", kind=HER)
    # Clearing takes a suppressed one too; removing a category takes only what is active.
    @example(landed={0, 1}, held_back=0, cure="clear", kind=HER)
    @example(landed={0, 1}, held_back=0, cure="remove category", kind=HER)
    def test_a_cure_for_many_takes_only_what_it_names(
        self, landed: set[int], held_back: int | None, cure: str, kind: str
    ) -> None:
        steps: list[Step] = [("apply", index) for index in sorted(landed)]
        if held_back is not None:
            steps.append(("suppress", held_back))
        self._bearer(kind).take([*steps, (cure, None)])

    @FEWER
    @given(steps=_steps("apply", "suppress", "unsuppress"), kind=bodies)
    @example(steps=[("apply", 0), ("suppress", 0), ("unsuppress", 0)], kind=HER)
    @example(steps=[("apply", 0), ("suppress", 0), ("unsuppress", 0)], kind=ROOM)
    @example(steps=[("apply", 0), ("apply", 1), ("apply", 2), ("suppress", 1)], kind=ROOM)
    @example(steps=[("apply", 0), ("apply", 1), ("suppress", 1)], kind=HER)
    def test_a_suppressed_one_is_held_and_does_nothing(self, steps: list[Step], kind: str) -> None:
        self._bearer(kind).take(steps)

    def test_a_suppression_that_has_run_out_holds_nothing_back(self) -> None:
        """Active is "not suppressed, OR suppression has expired (suppressed_until is non-null
        and in the past)", from the handler's docstring."""
        for kind in BODIES:
            with self.subTest(kind=kind):
                bearer = self._bearer(kind)
                bearer.take([("apply", 0)])
                suppress_condition(bearer.body, bearer.templates[0], duration_rounds=2)
                bearer.suppressed = {0}
                bearer.assert_every_reader_agrees()

                row = ConditionInstance.objects.get(target=bearer.body)
                row.suppressed_until = timezone.now() - timedelta(hours=1)
                row.save(update_fields=["suppressed_until"])

                self.assertTrue(row.is_suppressed)
                bearer.suppressed = set()
                bearer.assert_every_reader_agrees()

    @FEWER
    @given(steps=_steps("apply", "batch", "suppress", "round", longest=6), kind=bodies)
    @example(steps=[("apply", 0), ("round", None), ("round", None)], kind=HER)
    @example(steps=[("batch", 0), ("round", None), ("round", None)], kind=ROOM)
    def test_a_round_ends_what_has_no_rounds_left(self, steps: list[Step], kind: str) -> None:
        self._bearer(kind).take(steps)

    @FEWER
    @given(steps=_steps(*ONE_CONDITION, "round", *CURES_MANY, longest=10), kind=bodies)
    @example(steps=[("apply", 0), ("apply", 2), ("apply", 3)], kind=HER)
    @example(steps=[("apply", 0), ("batch", 2), ("remove", 0)], kind=SHEETLESS)
    @example(
        steps=[("apply", 1), ("apply", 3), ("clear harmful", None), ("clear", None)], kind=ROOM
    )
    def test_every_reader_agrees_after_every_step(self, steps: list[Step], kind: str) -> None:
        self._bearer(kind).take(steps)

    def test_invalidating_makes_the_next_read_a_fresh_one(self) -> None:
        """ "drop the rows; the next read reloads". The row goes behind the handler's back, in
        plain SQL, so only the reload can notice."""
        for kind in BODIES:
            with self.subTest(kind=kind):
                bearer = self._bearer(kind)
                bearer.take([("apply", 0)])
                table = connection.ops.quote_name(ConditionInstance._meta.db_table)
                with connection.cursor() as cursor:
                    cursor.execute(f"DELETE FROM {table} WHERE target_id = %s", [bearer.body.pk])  # noqa: S608
                self.assertEqual(len(bearer.body.conditions.active()), 1)

                bearer.body.conditions.invalidate()

                self.assertEqual(bearer.body.conditions.active(), [])
