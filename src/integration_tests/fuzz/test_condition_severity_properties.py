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

from datetime import timedelta
from itertools import product
from unittest.mock import patch

from django.utils import timezone
from evennia.objects.models import ObjectDB
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import RoomProfileFactory
from flows.constants import EventName
from flows.emit import emit_event
from flows.events.payloads import ConditionStageChangedPayload
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import (
    CheckCapture,
    SeededLevelLadderMixin,
    force_check_outcome,
    seeded_rank_share,
)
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
from world.conditions.models import (
    ConditionInstance,
    ConditionStage,
    ConditionStageOnEntry,
    ConditionTemplate,
)
from world.conditions.services import (
    advance_condition_severity,
    apply_stage_entry_aftermath,
    attempt_break_free,
    decay_condition_severity,
)
from world.conditions.test_helpers import forget_rolled_back_rows
from world.conditions.types import (
    AdvancementOutcome,
    AdvancementResistFailureKind,
    BreakFreeResult,
)
from world.magic.factories import ResonanceFactory, with_corruption_at_stage
from world.magic.models.aura import CharacterResonance
from world.traits.factories import CheckOutcomeFactory

#: Each example builds its own people and rows, so half the usual number are drawn; the
#: written examples pin the boundaries.
FEWER = settings(max_examples=25)

#: Three stages by points; a stage that moves by time stands between the first two.
LADDERS = ((1, 10, 25), (1, 6, 25), (5, 10, 25), (10, 20, 40))
ladders = st.sampled_from(LADDERS)
AFTERMATH = 3


def _reached(ladder: tuple[int, ...], points: int) -> int:
    """How many thresholds ``points`` has reached; 0 is no stage."""
    return sum(1 for threshold in ladder if points >= threshold)


class StagedByPoints(HypothesisTestCase):
    """A condition with three stages by points, held at the stage its points reach."""

    def _staged(
        self, ladder: tuple[int, ...], points: int, **stage_fields: object
    ) -> tuple[ConditionInstance, list[ConditionStage | None]]:
        """The held condition and its stages, with no stage first."""
        forget_rolled_back_rows()
        condition = ConditionTemplateFactory(default_duration_type=DurationType.PERMANENT)
        stages: list[ConditionStage | None] = [None]
        for order, threshold in enumerate(ladder):
            stages.append(
                ConditionStageFactory(
                    condition=condition,
                    stage_order=2 * order + 1,
                    severity_threshold=threshold,
                    rounds_to_next=None,
                    **stage_fields,
                )
            )
        ConditionStageFactory(
            condition=condition, stage_order=2, severity_threshold=None, rounds_to_next=5
        )
        held = ConditionInstanceFactory(
            target=CharacterSheetFactory().character,
            condition=condition,
            severity=points,
            current_stage=stages[_reached(ladder, points)],
        )
        return held, stages

    def assert_kept(
        self, held: ConditionInstance, points: int, stage: ConditionStage | None
    ) -> None:
        """The saved row carries these points, stands at this stage, and is over only at 0."""
        row = ConditionInstance.objects.filter(pk=held.pk).values_list(
            "severity", "current_stage_id"
        )
        self.assertEqual(list(row), [(points, stage.pk if stage else None)])
        over = ConditionInstance.objects.filter(pk=held.pk, resolved_at__isnull=False)
        self.assertEqual(over.exists(), points == 0)


class PointsAndStages(StagedByPoints):
    @FEWER
    @given(
        ladder=ladders,
        start=st.integers(1, 30),
        gains=st.lists(st.integers(1, 50), min_size=1, max_size=3),
    )
    @example(ladder=(5, 10, 25), start=7, gains=[1])
    @example(ladder=(1, 10, 25), start=1, gains=[5])
    @example(ladder=(1, 10, 25), start=1, gains=[12])
    # Past the stage that moves by time and the second one, straight to the last.
    @example(ladder=(1, 10, 25), start=1, gains=[30, 50])
    def test_a_gain_reaches_the_highest_threshold(
        self, ladder: tuple[int, ...], start: int, gains: list[int]
    ) -> None:
        held, stages = self._staged(ladder, start)
        points = start
        for gain in gains:
            old, new = _reached(ladder, points), _reached(ladder, points + gain)
            points += gain

            result = advance_condition_severity(held, gain)

            self.assertEqual((result.previous_stage, result.new_stage), (stages[old], stages[new]))
            self.assertEqual(result.total_severity, points)
            self.assertEqual(result.stage_changed, old != new)
            self.assertEqual(
                result.outcome,
                AdvancementOutcome.ADVANCED if new > old else AdvancementOutcome.NO_CHANGE,
            )
            self.assert_kept(held, points, stages[new])

    @FEWER
    @given(
        ladder=ladders, start=st.integers(1, 30), gain=st.integers(0, 30), fade=st.integers(1, 40)
    )
    @example(ladder=(1, 6, 25), start=3, gain=0, fade=1)
    @example(ladder=(1, 6, 25), start=6, gain=0, fade=1)
    # The way up and the way down are one rule: she is back where she began.
    @example(ladder=(1, 6, 25), start=3, gain=4, fade=4)
    def test_a_fade_falls_back_to_the_threshold_still_reached(
        self, ladder: tuple[int, ...], start: int, gain: int, fade: int
    ) -> None:
        held, stages = self._staged(ladder, start)
        if gain:
            advance_condition_severity(held, gain)
        left = max(0, start + gain - fade)

        result = decay_condition_severity(held, fade)

        was, now = _reached(ladder, start + gain), _reached(ladder, left)
        self.assertEqual((result.previous_stage, result.new_stage), (stages[was], stages[now]))
        self.assertEqual((result.new_severity, result.resolved), (left, left == 0))
        self.assert_kept(held, left, stages[now])

    @FEWER
    @given(
        ladder=ladders, start=st.integers(1, 30), past=st.integers(0, 20), back=st.integers(1, 30)
    )
    @example(ladder=(1, 6, 25), start=1, past=0, back=1)
    @example(ladder=(1, 6, 25), start=2, past=8, back=1)
    def test_at_nothing_it_is_over_and_a_gain_brings_it_back(
        self, ladder: tuple[int, ...], start: int, past: int, back: int
    ) -> None:
        held, stages = self._staged(ladder, start)

        result = decay_condition_severity(held, start + past)

        self.assertEqual((result.new_severity, result.resolved), (0, True))
        self.assert_kept(held, 0, None)

        gained = advance_condition_severity(held, back)
        self.assertEqual(gained.total_severity, back)
        self.assert_kept(held, back, stages[_reached(ladder, back)])

    @FEWER
    @given(
        ladder=ladders,
        start=st.integers(1, 30),
        changes=st.lists(st.integers(-25, 30).filter(bool), min_size=1, max_size=4),
    )
    @example(ladder=(10, 20, 40), start=1, changes=[5])
    @example(ladder=(10, 20, 40), start=1, changes=[15])
    @example(ladder=(1, 6, 25), start=6, changes=[-1])
    @example(ladder=(1, 6, 25), start=1, changes=[-1])
    def test_the_change_of_stage_is_told_once_and_only_when_it_happens(
        self, ladder: tuple[int, ...], start: int, changes: list[int]
    ) -> None:
        held, stages = self._staged(ladder, start)
        held.target.location = RoomProfileFactory().objectdb
        points = start
        for change in changes:
            old = _reached(ladder, points)
            points = max(0, points + change)
            new = _reached(ladder, points)

            with patch("world.conditions.services.emit_event", side_effect=emit_event) as emitted:
                if change > 0:
                    advance_condition_severity(held, change)
                else:
                    decay_condition_severity(held, -change)

            told = [
                (heard.instance, heard.old_stage, heard.new_stage)
                for name, heard in (call.args[:2] for call in emitted.call_args_list)
                if name == EventName.CONDITION_STAGE_CHANGED
            ]
            self.assertEqual(told, [(held, stages[old], stages[new])] if old != new else [])


class WhatAStageLeavesBehind(StagedByPoints):
    """Each stage by points lays one condition of its own, ``AFTERMATH`` severe."""

    def _laid_by(self, stages: list[ConditionStage | None]) -> list[ConditionTemplate]:
        laid = []
        for stage in stages[1:]:
            aftermath = ConditionTemplateFactory(default_duration_type=DurationType.PERMANENT)
            ConditionStageOnEntry.objects.create(
                stage=stage, condition=aftermath, severity=AFTERMATH
            )
            laid.append(aftermath)
        return laid

    def assert_lying(
        self, target: ObjectDB, laid: list[ConditionTemplate], expected: dict[int, int]
    ) -> None:
        """``expected``: the place of the stage that laid it, and how severe it is."""
        lying = ConditionInstance.objects.filter(
            target=target, condition__in=laid, resolved_at__isnull=True
        ).values_list("condition_id", "severity")
        self.assertEqual(
            sorted(lying), sorted((laid[place - 1].pk, hurt) for place, hurt in expected.items())
        )

    def test_only_rising_into_a_stage_lays_its_aftermath_and_only_once(self) -> None:
        """Every pair of stages, no stage among them (0): rising, falling and standing still."""
        held, stages = self._staged((1, 10, 25), 1)
        laid = self._laid_by(stages)
        for old, new in product(range(4), repeat=2):
            target = CharacterSheetFactory().character
            entry = ConditionStageChangedPayload(
                target=target, instance=held, old_stage=stages[old], new_stage=stages[new]
            )
            with self.subTest(old=old, new=new):
                for _again in range(2):
                    apply_stage_entry_aftermath(entry)
                    self.assert_lying(target, laid, {new: AFTERMATH} if new > old else {})

    def test_an_aftermath_already_there_is_raised_and_never_lowered(self) -> None:
        held, stages = self._staged((1, 10, 25), 1)
        laid = self._laid_by(stages)
        for before, after in ((1, 3), (3, 3), (5, 5)):
            target = CharacterSheetFactory().character
            ConditionInstanceFactory(target=target, condition=laid[1], severity=before)
            with self.subTest(before=before):
                apply_stage_entry_aftermath(
                    ConditionStageChangedPayload(
                        target=target, instance=held, old_stage=stages[1], new_stage=stages[2]
                    )
                )
                self.assert_lying(target, laid, {2: after})

    @FEWER
    @given(
        ladder=ladders, start=st.integers(1, 30), gain=st.integers(1, 30), fade=st.integers(1, 60)
    )
    @example(ladder=(1, 6, 25), start=3, gain=4, fade=5)
    def test_falling_back_takes_none_of_it_off(
        self, ladder: tuple[int, ...], start: int, gain: int, fade: int
    ) -> None:
        held, stages = self._staged(ladder, start)
        laid = self._laid_by(stages)
        old, new = _reached(ladder, start), _reached(ladder, start + gain)
        lies = {new: AFTERMATH} if new > old else {}

        advance_condition_severity(held, gain)
        self.assert_lying(held.target, laid, lies)
        decay_condition_severity(held, fade)
        self.assert_lying(held.target, laid, lies)


class ResistingTheNextStage(StagedByPoints):
    def test_a_passed_resist_holds_the_stage_and_keeps_the_points(self) -> None:
        """Severity 7 and 5 more cross the second threshold, 10, whatever is rolled."""
        for level, gated, rolls in product(range(-2, 3), (True, False), (True, False)):
            held, stages = self._staged((5, 10, 25), 7)
            # Only the stage she would enter asks: the one she stands in is written to ask too, and
            # never does.
            stages[1].advancement_resist_failure_kind = AdvancementResistFailureKind.HOLD_OVERFLOW
            stages[1].resist_check_type = CheckTypeFactory()
            stages[1].save()
            stages[2].advancement_resist_failure_kind = (
                AdvancementResistFailureKind.HOLD_OVERFLOW
                if gated
                else AdvancementResistFailureKind.ADVANCE_AT_THRESHOLD
            )
            stages[2].resist_check_type = CheckTypeFactory() if rolls else None
            stages[2].save()
            outcome = CheckOutcomeFactory(name=f"<at {level}>", success_level=level)
            with self.subTest(level=level, gated=gated, rolls=rolls):
                with force_check_outcome(outcome) as roll:
                    result = advance_condition_severity(held, 5)

                self.assertEqual(len(roll.calls), 1 if gated and rolls else 0)
                holds = gated and rolls and level >= 0
                self.assertEqual(
                    result.outcome,
                    AdvancementOutcome.HELD if holds else AdvancementOutcome.ADVANCED,
                )
                stage = stages[1] if holds else stages[2]
                self.assertEqual((result.stage_changed, result.new_stage), (not holds, stage))
                self.assertEqual(result.total_severity, 12)
                self.assert_kept(held, 12, stage)


class CorruptionFollowsItsCondition(HypothesisTestCase):
    def setUp(self) -> None:
        super().setUp()
        CharacterResonance.flush_instance_cache(force=True)

    @FEWER
    @given(stage=st.integers(1, 5), fade=st.integers(1, 2000))
    # The second stage carries 200.
    @example(stage=2, fade=5)
    @example(stage=2, fade=10)
    @example(stage=2, fade=300)
    def test_a_fade_lowers_what_she_carries_now_and_never_what_she_ever_gained(
        self, stage: int, fade: int
    ) -> None:
        """Spec 3.4: "corruption_lifetime is monotonic"; the condition itself fades once."""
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
        faded = ConditionInstance.objects.filter(pk=held.pk).values_list("severity", flat=True)
        self.assertEqual(list(faded), [max(0, carried - fade)])

    def test_an_ordinary_condition_touches_no_resonance(self) -> None:
        sheet = CharacterSheetFactory()
        with_corruption_at_stage(sheet, ResonanceFactory(), stage=2)
        held = ConditionInstanceFactory(target=sheet.character, severity=50)

        decay_condition_severity(held, 10)

        rows = CharacterResonance.objects.values_list("corruption_current", "corruption_lifetime")
        self.assertEqual(list(rows), [(200, 200)])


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
    def _held(
        self, *, severity: int = 5, rallied: int = 0, **template: object
    ) -> ConditionInstance:
        return ConditionInstanceFactory(
            target=CharacterSheetFactory().character,
            condition=ConditionTemplateFactory(
                **{
                    "break_free_mode": BreakFreeMode.SELF_INITIATED,
                    "break_free_check_type": CheckTypeFactory(),
                    **template,
                }
            ),
            severity=severity,
            pending_rally_bonus=rallied,
            is_aware=True,
        )

    def _attempt(
        self, held: ConditionInstance, level: int = 0, **brought: object
    ) -> tuple[BreakFreeResult, CheckCapture]:
        """One try at the saved hold, whose roll comes out at ``level``."""
        outcome = CheckOutcomeFactory(name=f"<at {level}>", success_level=level)
        with force_check_outcome(outcome) as roll:
            result = attempt_break_free(ConditionInstance.objects.get(pk=held.pk), **brought)
        return result, roll

    def test_what_the_result_of_the_roll_does_to_the_hold(self) -> None:
        for level, severity in product(RESULTS, (1, 5)):
            named, change = RESULTS[level]
            after = 0 if change is None else severity + change
            held = self._held(severity=severity)
            with self.subTest(level=level, severity=severity):
                result, _roll = self._attempt(held, level)

                self.assertEqual((result.outcome, result.broke_free), (named, after == 0))
                left = ConditionInstance.objects.filter(pk=held.pk, resolved_at__isnull=True)
                self.assertEqual(
                    list(left.values_list("severity", flat=True)), [after] if after else []
                )
                if change is None:
                    self.assertFalse(ConditionInstance.objects.filter(pk=held.pk).exists())

    def test_a_bad_miss_is_told_in_the_words_the_team_chose(self) -> None:
        """``BREAK_FREE_WORDS`` (#5381)."""
        result, _roll = self._attempt(self._held(), -2)

        tightens = f"Your attempt to {BREAK_FREE_WORDS} only tightens the effect's grip!"
        self.assertTrue(result.message.startswith(tightens), result.message)
        self.assertNotIn("struggle", result.message.lower())

    @FEWER
    @given(severity=st.integers(1, 9), base=st.integers(0, 4), per_point=st.integers(0, 2))
    @example(severity=5, base=2, per_point=0)
    @example(severity=5, base=2, per_point=1)
    def test_the_difficulty_is_the_shares_of_a_level_written_on_it(
        self, severity: int, base: int, per_point: int
    ) -> None:
        forget_rolled_back_rows()
        held = self._held(
            severity=severity,
            break_free_difficulty_tenths=10 * base,
            break_free_tenths_per_severity=10 * per_point,
        )

        _result, roll = self._attempt(held)

        self.assertEqual(roll.target_difficulty, LEVEL_WIDTH * (base + per_point * severity))

    @FEWER
    @given(rallied=st.integers(0, 20), helped=st.integers(0, 20), in_combat=st.booleans())
    @example(rallied=15, helped=0, in_combat=False)
    @example(rallied=0, helped=10, in_combat=False)
    @example(rallied=15, helped=10, in_combat=True)
    def test_a_rally_and_a_helper_count_and_the_rally_is_spent(
        self, rallied: int, helped: int, in_combat: bool
    ) -> None:
        forget_rolled_back_rows()
        held = self._held(rallied=rallied)

        _result, roll = self._attempt(held, helper_bonus=helped, in_combat_tick=in_combat)

        self.assertEqual(
            roll.extra_modifiers, seeded_rank_share(rallied) + seeded_rank_share(helped)
        )
        left = ConditionInstance.objects.filter(pk=held.pk)
        self.assertEqual(left.values_list("pending_rally_bonus", flat=True)[0], 0)

    def test_one_try_a_minute_outside_a_fight(self) -> None:
        held = self._held()
        self.assertTrue(self._attempt(held)[0].attempted)
        again, roll = self._attempt(held)
        self.assertEqual((again.attempted, roll.calls), (False, []))
        for seconds, allowed in ((50, False), (61, True)):
            with self.subTest(seconds=seconds):
                held = ConditionInstance.objects.get(pk=held.pk)
                held.last_resist_attempt_at = timezone.now() - timedelta(seconds=seconds)
                held.save(update_fields=["last_resist_attempt_at"])
                result, roll = self._attempt(held)
                self.assertEqual((result.attempted, len(roll.calls)), (allowed, int(allowed)))

    def test_a_fights_own_turns_are_its_clock_and_never_use_up_her_own_try(self) -> None:
        held = self._held()
        for _turn in range(2):
            result, roll = self._attempt(held, in_combat_tick=True)
            self.assertEqual((result.attempted, len(roll.calls)), (True, 1))
            stamps = ConditionInstance.objects.filter(pk=held.pk)
            self.assertIsNone(stamps.values_list("last_resist_attempt_at", flat=True)[0])
        self.assertTrue(self._attempt(held)[0].attempted)

    def test_whoever_laid_it_holds_it_against_her(self) -> None:
        """#5093: "plus the caster's opposition"."""
        difficulties = []
        for caster in (None, CharacterSheetFactory().character):
            held = self._held(break_free_difficulty_tenths=20)
            held.source_character = caster
            held.save(update_fields=["source_character"])
            difficulties.append(self._attempt(held)[1].target_difficulty)

        alone, opposed = difficulties
        self.assertEqual(alone, 2 * LEVEL_WIDTH)
        self.assertGreater(opposed, alone)

    def test_she_cannot_fight_what_she_has_not_noticed(self) -> None:
        held = self._held()
        held.is_aware = False
        held.save(update_fields=["is_aware"])

        result, roll = self._attempt(held, 2)

        self.assertEqual((result.attempted, roll.calls), (False, []))
        self.assertIn("notice", result.message.lower())

    def test_she_cannot_fight_what_has_no_way_out(self) -> None:
        result, roll = self._attempt(self._held(break_free_mode=BreakFreeMode.NONE), 2)

        self.assertEqual((result.attempted, roll.calls), (False, []))
