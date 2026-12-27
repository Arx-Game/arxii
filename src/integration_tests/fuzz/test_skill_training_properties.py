"""Fuzz: what training pays, where it stops, and the one weekly purse it spends (#5697).

The rules come from ``docs/systems/skills.md`` and the docstrings of
``world.skills.services`` and ``world.progression.services.dev_cost``:

    "base_gain = 5 x AP x path_level", "mentor_bonus = (AP + teaching) x (mentor_skill /
        student_skill) x (relationship_tier + 1)", added and truncated. A specialization reads
        the parent skill and the specialization together. "The mentor bonus counts only for a
        mentor who agreed"; a character with no class level trains at 1, and a student with no
        skill counts as 1.
    Every step in a level's band costs a tenth of the band, and a band costs 100, growing by
        half each level: 10 points a step from 10, 15 from 20, 22 from 30, 33 from 40, 50 from 50.
    "XP Boundaries (19, 29, 39, 49)": development stops there. Rust is paid first, always.
        What is left over at a stop dissipates and is never banked, and the player is told.
        The band's skill cap is a stop of the same kind.
    ``points_to_next_boundary``: "Development the skill can take before it parks", so with
        ``stop_at_boundary`` "none dissipates" and "the caller keeps" the excess. ``None``
        "where no stop lies ahead".
    "Specializations have no XP boundaries, but the band's skill cap binds them".
    One purse: "the character's standing allocations, training AND ties, share one weekly
        purse", so together they never pass the week's action points.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import floor

from django.utils import timezone
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.action_points.factories import ActionPointConfigFactory
from world.action_points.models import ActionPointConfig
from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import CharacterClassLevelFactory
from world.classes.models import PathStage
from world.progression.models import MaturationStatCap
from world.progression.models.rewards import DevelopmentPoints, DevelopmentTransaction
from world.progression.types import DevelopmentSource
from world.relationships.models import RelationshipAllocation
from world.relationships.services import get_or_create_side
from world.skills.factories import (
    CharacterSpecializationValueFactory,
    SkillFactory,
    SkillRatingFactory,
    SpecializationFactory,
)
from world.skills.models import CharacterSpecializationValue, SkillPointBudget, TrainingAllocation
from world.skills.services import (
    calculate_training_development,
    create_training_allocation,
    develop_specialization,
    points_to_next_boundary,
    remove_training_allocation,
    train_skill,
    update_training_allocation,
)
from world.traits.models import CharacterTraitValue

#: What one step costs, by the ten its starting value is in.
STEP = {1: 10, 2: 15, 3: 22, 4: 33, 5: 50, 6: 75}
BOUNDARIES = (19, 29, 39, 49)

ratings = st.integers(0, 60)
caps = st.none() | st.sampled_from([20, 30, 40, 50, 60])


def _forget_rolled_back_rows() -> None:
    """Drop the cached rows an earlier example wrote and its rollback took away."""
    for model in (
        ActionPointConfig,
        CharacterSpecializationValue,
        CharacterTraitValue,
        DevelopmentPoints,
        MaturationStatCap,
        SkillPointBudget,
        TrainingAllocation,
    ):
        model.flush_instance_cache(force=True)


def _ledger_at(value: int) -> int:
    """Every step from 10 up to ``value``."""
    return sum(STEP[step // 10] for step in range(10, value))


def _stop_ahead(value: int, cap: int | None) -> int | None:
    """Where development from ``value`` parks: the next boundary or the cap, or nowhere."""
    if cap is not None and value >= cap:
        return value
    ahead = [stop for stop in (*BOUNDARIES, cap) if stop is not None and stop >= value]
    return min(ahead, default=None)


class WhatAWeekOfTrainingPays(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        ap=st.integers(1, 80),
        level=st.none() | st.integers(1, 20),
        student=st.tuples(ratings, st.integers(0, 40)),
        mentor=st.none() | st.tuples(ratings, st.integers(0, 40), st.integers(0, 50)),
        agreed=st.booleans(),
        specialized=st.booleans(),
    )
    @example(ap=20, level=5, student=(40, 0), mentor=(100, 0, 20), agreed=True, specialized=False)
    @example(ap=20, level=5, student=(40, 0), mentor=(100, 0, 20), agreed=False, specialized=False)
    @example(ap=20, level=5, student=(30, 10), mentor=(50, 50, 20), agreed=True, specialized=True)
    @example(ap=10, level=1, student=(0, 0), mentor=(100, 0, 20), agreed=True, specialized=False)
    @example(ap=10, level=None, student=(20, 0), mentor=None, agreed=False, specialized=False)
    def test_it_is_the_formula_and_a_waiting_mentor_adds_nothing(  # noqa: PLR0913 - one argument per term of the formula
        self,
        ap: int,
        level: int | None,
        student: tuple[int, int],
        mentor: tuple[int, int, int] | None,
        agreed: bool,
        specialized: bool,
    ) -> None:
        _forget_rolled_back_rows()
        skill, teaching = SkillFactory(), SkillFactory()
        spec = SpecializationFactory(parent_skill=skill)
        budget = SkillPointBudget.get_active_budget()
        budget.teaching_skill = teaching
        budget.save()

        def rated(in_skill: int, in_spec: int, in_teaching: int = 0):
            sheet = CharacterSheetFactory()
            for trait, value in ((skill, in_skill), (teaching, in_teaching)):
                if value:
                    SkillRatingFactory(character=sheet, skill=trait, value=value)
            if in_spec:
                CharacterSpecializationValueFactory(
                    character=sheet, specialization=spec, value=in_spec
                )
            return sheet

        her = rated(*student)
        if level is not None:
            CharacterClassLevelFactory(character=her, level=level)
        allocation = TrainingAllocation.objects.create(
            character=her,
            skill=None if specialized else skill,
            specialization=spec if specialized else None,
            mentor=rated(*mentor).primary_persona if mentor else None,
            mentor_accepted_at=timezone.now() if mentor and agreed else None,
            ap_amount=ap,
        )

        exact = Fraction(5 * ap * (level or 1))
        divides_exactly = True
        if mentor and agreed:
            m_skill, m_spec, m_teaching = mentor
            hers = student[0] + (student[1] if specialized else 0)
            theirs = m_skill + (m_spec if specialized else 0) + m_teaching
            exact += Fraction((ap + m_teaching) * theirs, max(1, hers))
            divides_exactly = Fraction(theirs / max(1, hers)) == Fraction(theirs, max(1, hers))
        # The game divides in floating point, so a whole number can truncate one point low
        # (1 AP, Teaching 10, mentor 39, student 11 pays 53 of 54); anything else is the exact
        # formula, truncated.
        paid = calculate_training_development(allocation)
        assert floor(exact - Fraction(1, 10**6)) <= paid <= floor(exact)
        if divides_exactly:
            assert paid == floor(exact)


class WhereDevelopmentStops(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        value=st.none() | st.integers(10, 60),
        banked_share=st.fractions(0, Fraction(9, 10)),
        rust=st.integers(0, 60),
        points=st.integers(1, 400),
        cap=caps,
        keep_excess=st.booleans(),
    )
    # A skill she has never had starts at 10; two steps of 10.
    @example(value=None, banked_share=Fraction(0), rust=0, points=20, cap=None, keep_excess=False)
    # Parked at 19: rust is paid and the rest dissipates, or is kept.
    @example(value=19, banked_share=Fraction(0), rust=50, points=80, cap=None, keep_excess=False)
    @example(value=19, banked_share=Fraction(0), rust=50, points=80, cap=None, keep_excess=True)
    @example(value=19, banked_share=Fraction(0), rust=60, points=40, cap=None, keep_excess=False)
    # Levelling onto the boundary loses what is over.
    @example(value=18, banked_share=Fraction(0), rust=0, points=150, cap=None, keep_excess=False)
    @example(
        value=15, banked_share=Fraction(6, 10), rust=50, points=400, cap=None, keep_excess=True
    )
    # Each later boundary stops her as 19 does.
    @example(value=28, banked_share=Fraction(0), rust=0, points=200, cap=None, keep_excess=False)
    @example(value=38, banked_share=Fraction(0), rust=0, points=200, cap=None, keep_excess=False)
    @example(value=48, banked_share=Fraction(0), rust=0, points=200, cap=None, keep_excess=False)
    @example(value=49, banked_share=Fraction(0), rust=0, points=200, cap=None, keep_excess=True)
    # Above 49 only a cap stops her.
    @example(value=52, banked_share=Fraction(0), rust=0, points=120, cap=None, keep_excess=True)
    @example(value=57, banked_share=Fraction(4, 10), rust=0, points=400, cap=60, keep_excess=True)
    @example(value=60, banked_share=Fraction(0), rust=12, points=50, cap=60, keep_excess=False)
    @example(value=55, banked_share=Fraction(0), rust=0, points=50, cap=50, keep_excess=True)
    # Below a cap, the boundary still comes first.
    @example(value=10, banked_share=Fraction(0), rust=0, points=400, cap=60, keep_excess=True)
    def test_rust_then_steps_then_a_stop_and_nothing_is_banked_past_it(  # noqa: PLR0913 - one argument per drawn part of the ledger
        self,
        value: int | None,
        banked_share: Fraction,
        rust: int,
        points: int,
        cap: int | None,
        keep_excess: bool,
    ) -> None:
        _forget_rolled_back_rows()
        sheet, skill = CharacterSheetFactory(), SkillFactory()
        if cap is not None:
            MaturationStatCap.objects.create(
                path_stage=PathStage.PROSPECT, stat_cap=50, skill_cap=cap
            )
        start = value or 10
        stop = _stop_ahead(start, cap)
        # A parked skill never holds banked points.
        banked = 0 if stop == start else floor(STEP[start // 10] * banked_share)
        if value is not None:
            SkillRatingFactory(character=sheet, skill=skill, value=value)
        ledger = DevelopmentPoints.objects.create(
            character_sheet=sheet,
            trait=skill,
            total_earned=_ledger_at(start) + banked,
            rust_debt=rust,
        )

        # What it can take: the rust, then every step to the stop less what is banked.
        room = None if stop is None else rust + _ledger_at(stop) - _ledger_at(start) - banked
        assert points_to_next_boundary(ledger) == room
        applied = points if room is None or not keep_excess else min(points, room)

        result = train_skill(
            sheet, skill, points, description="A week", stop_at_boundary=keep_excess
        )

        paid_rust = min(applied, rust)
        earned = _ledger_at(start) + banked + applied - paid_rust
        lost = 0 if stop is None else max(0, earned - _ledger_at(stop))
        earned -= lost
        reached = start
        while _ledger_at(reached + 1) <= earned:
            reached += 1

        assert (result.old_value, result.new_value) == (start, reached)
        assert result.points_applied == applied
        rating = CharacterTraitValue.objects.get(character=sheet, trait=skill)
        assert rating.value == reached
        ledger = DevelopmentPoints.objects.get(character_sheet=sheet, trait=skill)
        assert (ledger.total_earned, ledger.rust_debt) == (earned, rust - paid_rust)
        # She is told exactly when something was lost, and kept points are never lost.
        assert (result.plateau_message is not None) == (lost > 0)
        assert not (keep_excess and lost)
        row = DevelopmentTransaction.objects.get(character_sheet=sheet)
        assert (row.trait_id, row.source, row.amount) == (
            skill.pk,
            DevelopmentSource.TRAINING,
            applied,
        )
        assert row.game_week is not None
        assert row.description.startswith("A week")
        if lost:
            assert row.description.endswith(result.plateau_message)
            capped = cap is not None and reached >= cap
            assert (f"is at threshold {reached + 1}." in result.plateau_message) == (not capped)

    @settings(max_examples=30)
    @given(
        value=st.none() | st.integers(10, 60),
        banked_share=st.fractions(0, Fraction(9, 10)),
        points=st.integers(1, 400),
        cap=caps,
        source=st.sampled_from([DevelopmentSource.TRAINING, DevelopmentSource.TAGGED_CHECK]),
    )
    # No boundary at 19: she walks straight past it.
    @example(value=18, banked_share=Fraction(0), points=30, cap=None, source="training")
    @example(value=59, banked_share=Fraction(8, 10), points=400, cap=60, source="training")
    @example(value=10, banked_share=Fraction(4, 10), points=9, cap=None, source="training")
    @example(value=None, banked_share=Fraction(0), points=3, cap=None, source="tagged_check")
    def test_a_specialization_passes_every_boundary_and_stops_at_the_cap(
        self,
        value: int | None,
        banked_share: Fraction,
        points: int,
        cap: int | None,
        source: str,
    ) -> None:
        _forget_rolled_back_rows()
        sheet, spec = CharacterSheetFactory(), SpecializationFactory()
        if cap is not None:
            MaturationStatCap.objects.create(
                path_stage=PathStage.PROSPECT, stat_cap=50, skill_cap=cap
            )
        reached = value or 10
        capped = cap is not None and reached >= cap
        held = 0 if capped or value is None else floor(STEP[reached // 10] * banked_share)
        if value is not None:
            CharacterSpecializationValueFactory(
                character=sheet, specialization=spec, value=value, development_points=held
            )

        message = develop_specialization(sheet, spec, points, description="A week", source=source)

        held += points
        while not (cap is not None and reached >= cap) and held >= STEP[reached // 10]:
            held -= STEP[reached // 10]
            reached += 1
        lost = held if cap is not None and reached >= cap else 0
        row = CharacterSpecializationValue.objects.get(character=sheet, specialization=spec)
        assert (row.value, row.development_points) == (reached, held - lost)
        assert (message is not None) == (lost > 0)
        # Recorded against the parent skill, whose own ledger is untouched.
        audit = DevelopmentTransaction.objects.get(character_sheet=sheet)
        assert (audit.trait_id, audit.source, audit.amount) == (
            spec.parent_skill_id,
            source,
            points,
        )
        assert audit.game_week is not None
        assert not DevelopmentPoints.objects.filter(character_sheet=sheet).exists()


@dataclass(frozen=True)
class Step:
    """One thing she does to her week: train a skill, change what she gave it, or drop it."""

    kind: str
    which: int
    ap: int


ADD, CHANGE, DROP = "add", "change", "drop"
plans = st.lists(
    st.builds(
        Step,
        kind=st.sampled_from([ADD, ADD, CHANGE, DROP]),
        which=st.integers(0, 2),
        ap=st.integers(-1, 60),
    ),
    max_size=7,
)


class OneWeeklyPurse(HypothesisTestCase):
    @settings(max_examples=30)
    @given(purse=st.integers(10, 100), ties=st.integers(0, 60), steps=plans)
    # Exactly what the ties left, and one more.
    @example(purse=100, ties=97, steps=[Step(ADD, 0, 4), Step(ADD, 0, 3)])
    @example(purse=100, ties=98, steps=[Step(ADD, 0, 2), Step(CHANGE, 0, 3), Step(CHANGE, 0, 2)])
    @example(purse=50, ties=0, steps=[Step(ADD, 0, 50), Step(CHANGE, 0, 51), Step(ADD, 1, 1)])
    @example(
        purse=50,
        ties=0,
        steps=[
            Step(ADD, 0, 0),
            Step(ADD, 0, 10),
            Step(CHANGE, 0, 0),
            Step(CHANGE, 0, 20),
            Step(DROP, 0, 0),
        ],
    )
    def test_training_and_ties_never_pass_the_weeks_action_points(
        self, purse: int, ties: int, steps: list[Step]
    ) -> None:
        _forget_rolled_back_rows()
        ActionPointConfigFactory(is_active=True, weekly_regen=purse)
        sheet = CharacterSheetFactory()
        if ties:
            side = get_or_create_side(
                source=sheet.primary_persona, target=CharacterSheetFactory().primary_persona
            )
            RelationshipAllocation.objects.create(relationship=side, ap_amount=ties)
        skills = [SkillFactory() for _ in range(3)]
        plan: dict[int, int] = {}

        for step in steps:
            row = TrainingAllocation.objects.filter(
                character=sheet, skill=skills[step.which]
            ).first()
            if step.kind == DROP:
                if row is not None:
                    remove_training_allocation(row)
                    del plan[step.which]
            elif (step.kind == ADD) == (row is None):
                others = ties + sum(ap for which, ap in plan.items() if which != step.which)
                allowed = step.ap > 0 and others + step.ap <= purse
                try:
                    if row is None:
                        create_training_allocation(
                            sheet.character, step.ap, skill=skills[step.which]
                        )
                    else:
                        update_training_allocation(row, ap_amount=step.ap)
                except ValueError:
                    saved = False
                else:
                    saved = True
                    plan[step.which] = step.ap
                assert saved == allowed, step
            TrainingAllocation.flush_instance_cache(force=True)
            stored = TrainingAllocation.objects.filter(character=sheet)
            assert dict(stored.values_list("skill_id", "ap_amount")) == {
                skills[which].pk: ap for which, ap in plan.items()
            }
