"""Fuzz: a condition counted in points, its stages, and fighting it off.

From the docstrings of ``advance_condition_severity``, ``decay_condition_severity`` and
``set_stage_from_severity``: the stage is "the stage with the highest threshold at or below
the severity", a gain "can skip multiple stages", "stages with severity_threshold=None are
ignored", ``CONDITION_STAGE_CHANGED`` is emitted "only when the stage actually changes", and
``resolved_at`` is set "when severity reaches 0".

From ``apply_stage_entry_aftermath``: entering a stage by rising lays that stage's own
conditions, falling back takes none of them off, and one already at least as severe "is left
alone". A HOLD_OVERFLOW stage with a resist check: "Pass = stage holds (severity persists
over threshold). Fail = stage advances normally."

From ``docs/systems/conditions.md``, "Severity is the Break Free meter", and
``struggle_outcomes.default_break_free``: "a critical frees her, a success eases 1, a
critical failure worsens 1, anything else holds", and at zero she is free. The difficulty is
``break_free_difficulty_tenths`` plus ``break_free_tenths_per_severity`` a point of severity,
in tenths of a level, and a level is 8 points wide on the seeded ladder.
"""

from __future__ import annotations

from unittest.mock import patch

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import RoomProfileFactory
from flows.constants import EventName
from flows.emit import emit_event
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.conditions.constants import (
    BREAK_FREE_WORDS,
    BreakFreeMode,
    BreakFreeOutcome,
    DurationType,
)
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionStage, ConditionStageOnEntry
from world.conditions.services import (
    advance_condition_severity,
    attempt_break_free,
    decay_condition_severity,
)
from world.conditions.test_helpers import forget_rolled_back_rows
from world.conditions.types import AdvancementOutcome, AdvancementResistFailureKind
from world.magic.factories import ResonanceFactory, with_corruption_at_stage
from world.magic.models.aura import CharacterResonance
from world.traits.factories import CheckOutcomeFactory

#: Each example builds its own people and rows, so half the usual number are drawn; the
#: written examples pin the boundaries.
FEWER = settings(max_examples=25)

#: Three stages by points, with a stage that moves by time standing between the first two.
THRESHOLDS = (5, 12, 25)
AFTERMATH = 3


def _reached(points: int) -> int:
    """How many thresholds ``points`` has reached; 0 is no stage."""
    return sum(1 for threshold in THRESHOLDS if points >= threshold)


class PointsAndStages(HypothesisTestCase):
    @FEWER
    @given(
        start=st.integers(1, 30),
        changes=st.lists(st.integers(-25, 30).filter(bool), min_size=1, max_size=6),
    )
    @example(start=1, changes=[5, 12, 30, -30, 20])
    @example(start=1, changes=[29])
    @example(start=12, changes=[-1])
    @example(start=5, changes=[-5, 1])
    @example(start=2, changes=[-10])
    @example(start=3, changes=[4, -4])
    @example(start=5, changes=[8, -8, 8])
    def test_the_stage_is_the_highest_threshold_the_points_reach(
        self, start: int, changes: list[int]
    ) -> None:
        forget_rolled_back_rows()
        character = CharacterSheetFactory().character
        character.location = RoomProfileFactory().objectdb
        condition = ConditionTemplateFactory(default_duration_type=DurationType.PERMANENT)
        stages: list[ConditionStage | None] = [None]
        laid = []
        for order, threshold in enumerate(THRESHOLDS):
            stage = ConditionStageFactory(
                condition=condition,
                stage_order=2 * order + 1,
                severity_threshold=threshold,
                rounds_to_next=None,
            )
            stages.append(stage)
            aftermath = ConditionTemplateFactory(default_duration_type=DurationType.PERMANENT)
            ConditionStageOnEntry.objects.create(
                stage=stage, condition=aftermath, severity=AFTERMATH
            )
            laid.append(aftermath)
        ConditionStageFactory(
            condition=condition, stage_order=2, severity_threshold=None, rounds_to_next=5
        )
        held = ConditionInstanceFactory(
            target=character,
            condition=condition,
            severity=start,
            current_stage=stages[_reached(start)],
        )
        points, entered = start, set()

        for change in changes:
            before = points
            points = max(0, points + change)
            old, new = _reached(before), _reached(points)
            with patch("world.conditions.services.emit_event", side_effect=emit_event) as emitted:
                if change > 0:
                    result = advance_condition_severity(held, change)
                    self.assertEqual(result.stage_changed, old != new)
                    self.assertEqual(
                        result.outcome,
                        AdvancementOutcome.ADVANCED if new > old else AdvancementOutcome.NO_CHANGE,
                    )
                    self.assertEqual(result.total_severity, points)
                else:
                    result = decay_condition_severity(held, -change)
                    self.assertEqual(result.new_severity, points)
                    self.assertEqual(result.resolved, points == 0)
            self.assertEqual((result.previous_stage, result.new_stage), (stages[old], stages[new]))
            heard = [
                (call.args[1].old_stage, call.args[1].new_stage)
                for call in emitted.call_args_list
                if call.args[0] == EventName.CONDITION_STAGE_CHANGED
                and call.args[1].instance == held
            ]
            self.assertEqual(heard, [(stages[old], stages[new])] if old != new else [])

            row = ConditionInstance.objects.filter(pk=held.pk).values(
                "severity", "current_stage_id", "resolved_at"
            )[0]
            self.assertEqual(row["severity"], points)
            self.assertEqual(row["current_stage_id"], stages[new].pk if new else None)
            self.assertEqual(row["resolved_at"] is not None, points == 0)

            if new > old:
                entered.add(new - 1)
            for index, aftermath in enumerate(laid):
                left = ConditionInstance.objects.filter(
                    target=character, condition=aftermath, resolved_at__isnull=True
                ).values_list("severity", flat=True)
                self.assertEqual(list(left), [AFTERMATH] if index in entered else [])

    @FEWER
    @given(level=st.integers(-2, 2), gated=st.booleans(), rolls=st.booleans())
    @example(level=1, gated=True, rolls=True)
    @example(level=-1, gated=True, rolls=True)
    @example(level=1, gated=True, rolls=False)
    def test_a_passed_resist_holds_the_stage_and_keeps_the_points(
        self, level: int, gated: bool, rolls: bool
    ) -> None:
        forget_rolled_back_rows()
        condition = ConditionTemplateFactory()
        kind = (
            AdvancementResistFailureKind.HOLD_OVERFLOW
            if gated
            else AdvancementResistFailureKind.ADVANCE_AT_THRESHOLD
        )
        first, second = (
            ConditionStageFactory(
                condition=condition,
                stage_order=order,
                severity_threshold=threshold,
                rounds_to_next=None,
                advancement_resist_failure_kind=kind,
                resist_check_type=CheckTypeFactory() if rolls else None,
            )
            for order, threshold in ((1, 5), (2, 12))
        )
        held = ConditionInstanceFactory(
            target=CharacterSheetFactory().character,
            condition=condition,
            severity=7,
            current_stage=first,
        )
        outcome = CheckOutcomeFactory(name=f"<at {level}>", success_level=level)

        with force_check_outcome(outcome) as roll:
            result = advance_condition_severity(held, 5)

        self.assertEqual(len(roll.calls), 1 if gated and rolls else 0)
        holds = gated and rolls and level >= 0
        self.assertEqual(
            result.outcome, AdvancementOutcome.HELD if holds else AdvancementOutcome.ADVANCED
        )
        held = ConditionInstance.objects.get(pk=held.pk)
        self.assertEqual((held.severity, held.current_stage), (12, first if holds else second))


class CorruptionFollowsItsCondition(HypothesisTestCase):
    @FEWER
    @given(stage=st.integers(1, 5), fade=st.integers(1, 2000))
    @example(stage=2, fade=10)
    @example(stage=2, fade=300)
    def test_a_fade_lowers_what_she_carries_now_and_never_what_she_ever_gained(
        self, stage: int, fade: int
    ) -> None:
        """Spec 3.4: "corruption_lifetime is monotonic"."""
        forget_rolled_back_rows()
        CharacterResonance.flush_instance_cache(force=True)
        sheet, resonance = CharacterSheetFactory(), ResonanceFactory()
        held = with_corruption_at_stage(sheet, resonance, stage=stage)
        carried = held.severity

        decay_condition_severity(held, fade)

        row = CharacterResonance.objects.filter(character_sheet=sheet, resonance=resonance)
        self.assertEqual(
            row.values_list("corruption_current", "corruption_lifetime")[0],
            (max(0, carried - fade), carried),
        )

    @FEWER
    @given(fade=st.integers(1, 80))
    def test_an_ordinary_condition_touches_no_resonance(self, fade: int) -> None:
        forget_rolled_back_rows()
        held = ConditionInstanceFactory(target=CharacterSheetFactory().character, severity=50)

        decay_condition_severity(held, fade)

        self.assertFalse(CharacterResonance.objects.exists())


#: What each result does to her hold: the outcome, and the change in severity (None: free).
RESULTS = {
    2: (BreakFreeOutcome.SHATTERED, None),
    1: (BreakFreeOutcome.WEAKENED, -1),
    0: (BreakFreeOutcome.HELD, 0),
    -1: (BreakFreeOutcome.HELD, 0),
    -2: (BreakFreeOutcome.STRENGTHENED, 1),
}
LEVEL_WIDTH = 8


class BreakingFree(SeededLevelLadderMixin, HypothesisTestCase):
    def _held(self, **template: object) -> ConditionInstance:
        return ConditionInstanceFactory(
            target=CharacterSheetFactory().character,
            condition=ConditionTemplateFactory(
                **{
                    "break_free_mode": BreakFreeMode.SELF_INITIATED,
                    "break_free_check_type": CheckTypeFactory(),
                    **template,
                }
            ),
            severity=5,
            is_aware=True,
        )

    @FEWER
    @given(
        level=st.integers(-2, 2),
        severity=st.integers(1, 9),
        base=st.integers(0, 4),
        per_point=st.integers(0, 2),
        rallied=st.integers(0, 20),
        helped=st.integers(0, 20),
        in_combat=st.booleans(),
    )
    @example(level=2, severity=5, base=2, per_point=0, rallied=0, helped=0, in_combat=False)
    @example(level=1, severity=1, base=2, per_point=0, rallied=15, helped=10, in_combat=False)
    @example(level=1, severity=5, base=2, per_point=1, rallied=0, helped=0, in_combat=True)
    @example(level=-2, severity=5, base=2, per_point=0, rallied=0, helped=0, in_combat=True)
    def test_the_roll_and_what_its_result_does_to_the_hold(  # noqa: PLR0913 - one per input
        self,
        level: int,
        severity: int,
        base: int,
        per_point: int,
        rallied: int,
        helped: int,
        in_combat: bool,
    ) -> None:
        forget_rolled_back_rows()
        held = self._held(
            break_free_difficulty_tenths=10 * base, break_free_tenths_per_severity=10 * per_point
        )
        held.severity, held.pending_rally_bonus = severity, rallied
        held.save()
        outcome = CheckOutcomeFactory(name=f"<at {level}>", success_level=level)

        with force_check_outcome(outcome) as roll:
            result = attempt_break_free(held, helper_bonus=helped, in_combat_tick=in_combat)

        self.assertEqual(roll.target_difficulty, LEVEL_WIDTH * (base + per_point * severity))
        self.assertEqual(roll.extra_modifiers, rallied + helped)
        named, change = RESULTS[level]
        after = 0 if change is None else severity + change
        if level == min(RESULTS):
            # What she reads, in the words the team chose for it (``BREAK_FREE_WORDS``, #5381).
            tightens = f"Your attempt to {BREAK_FREE_WORDS} only tightens the effect's grip!"
            self.assertTrue(result.message.startswith(tightens), result.message)
            self.assertNotIn("struggle", result.message.lower())
        self.assertEqual((result.outcome, result.broke_free), (named, after == 0))
        row = ConditionInstance.objects.filter(pk=held.pk, resolved_at__isnull=True)
        kept = row.values_list("severity", "pending_rally_bonus")
        # A rally's bonus is spent on one try.
        self.assertEqual(list(kept), [(after, 0)] if after else [])
        if not after:
            return
        # A fight's own turns never use up the try she may make herself.
        stamped = ConditionInstance.objects.filter(pk=held.pk, last_resist_attempt_at=None)
        self.assertEqual(stamped.exists(), in_combat)
        # One try a minute outside a fight; the fight's own turns are its clock.
        with force_check_outcome(outcome) as again:
            second = attempt_break_free(
                ConditionInstance.objects.get(pk=held.pk), in_combat_tick=in_combat
            )
        self.assertEqual((second.attempted, len(again.calls)), (in_combat, int(in_combat)))

    def test_whoever_laid_it_holds_it_against_her(self) -> None:
        """#5093: "plus the caster's opposition"."""
        difficulties = []
        for caster in (None, CharacterSheetFactory().character):
            held = self._held(break_free_difficulty_tenths=20)
            held.source_character = caster
            held.save(update_fields=["source_character"])
            with force_check_outcome(CheckOutcomeFactory(name="Held", success_level=0)) as roll:
                attempt_break_free(held)
            difficulties.append(roll.target_difficulty)

        alone, opposed = difficulties
        self.assertEqual(alone, 2 * LEVEL_WIDTH)
        self.assertGreater(opposed, alone)

    def test_she_cannot_fight_what_she_has_not_noticed_or_what_has_no_way_out(self) -> None:
        unnoticed = self._held()
        unnoticed.is_aware = False
        unnoticed.save(update_fields=["is_aware"])
        endless = self._held(break_free_mode=BreakFreeMode.NONE)

        with force_check_outcome(CheckOutcomeFactory(success_level=2)) as roll:
            for held in (unnoticed, endless):
                self.assertFalse(attempt_break_free(held).attempted)
        self.assertEqual(roll.calls, [])
        self.assertIn("notice", attempt_break_free(unnoticed).message.lower())
