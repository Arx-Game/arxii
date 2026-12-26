"""Fuzz: what counts toward a pledge, how it closes, and the answer it brings (#5697).

The rules come from ``docs/systems/worship.md`` ("pledges and sacrifices", "answers at the
close") and the docstrings of ``world.worship.pledge_services`` and ``answer_services``:

    Deeds: "base = amount x the percent" (100 for a FAVORED resonance, 50 for an ASSOCIATED
        one), "rounded down, at least 1, held to what is left of the week's cap" (8 base favor).
        "Favor comes only from a character's actions": a passive source earns none.
    Closing: "needs the target met and the span not over". "A first Failure or Critical Failure
        only counts the attempt (Ruling 17)." The awards are "8 / 5 / 3 / 2 / 0", paid "at the
        earning rate", and "add no progress".
    Lapse: "half the target or more pays the Partial Success CLOSING award, less pays nothing
        (Ruling 18)"; "earned favor is never taken back".
    The draw: "the pledge type's active rows at the closing tier, then the being's rows with no
        pledge type, then the same two steps one tier lower, down to the lowest", leaving out
        "answers the character already drew (delivered or held)".
    The parts: "fact text and fact clue on Success and Critical Success only, the follow-up clue
        on Partial Success and above"; the cost applies at every tier. "A short pool holds it";
        a vision costs the pool 10.
"""

from __future__ import annotations

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from integration_tests.fuzz.worship_rows import (
    CLOSING_AWARD,
    LEVELS,
    TIERS,
    every_case,
    forget_rows,
    make_shrine,
    tier,
)
from world.character_sheets.models import CharacterSheet
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.test_helpers import force_check_outcome
from world.clues.constants import ClueResolution, ClueTargetKind
from world.clues.factories import ClueFactory
from world.codex.constants import CodexKnowledgeStatus
from world.codex.factories import CodexEntryFactory
from world.codex.models import CharacterCodexKnowledge
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.distinctions.factories import CharacterDistinctionFactory
from world.magic.constants import GainSource
from world.magic.models import Resonance
from world.magic.services.resonance import grant_resonance
from world.missions.constants import MissionStatus
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.missions.models import MissionInstance
from world.projects.constants import ProjectStatus
from world.projects.services import scan_active_projects
from world.scenes.models import Scene
from world.worship.answer_services import deliver_held_answers, draw_answer
from world.worship.constants import BeingResonanceTier, PledgeCreditSource, PledgeState
from world.worship.exceptions import (
    NoOpenPledge,
    PledgeAlreadyOpen,
    PledgeNotReady,
    PledgeSpanEnded,
)
from world.worship.factories import (
    AnswerFactory,
    BeingResonanceFactory,
    PledgeFactory,
    VisionFactory,
    WorshippedBeingFactory,
)
from world.worship.models import (
    Answer,
    DevotionStanding,
    PendingAnswer,
    Pledge,
    PledgeCredit,
    PledgeDetails,
    Vision,
    WorshippedBeing,
    WorshipRitePerformance,
)
from world.worship.pledge_services import (
    close_pledge,
    open_pledge_for,
    pledge_card,
    take_pledge,
)

PASSIVE = (
    GainSource.DISTINCTION,
    GainSource.STAFF_GRANT,
    GainSource.DRIFT_CORRECTION,
    GainSource.SUCCUMB_BONUS,
    GainSource.SINEATER_FALL,
    GainSource.TRICKLE_HARVEST,
)


class _Served(HypothesisTestCase):
    """Ombrin's Chosen, who earns at 200%, at his shrine."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.rows = make_shrine()

    def _sheet(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.rows.sheet)

    def _take(self) -> PledgeDetails:
        return take_pledge(self._sheet(), Pledge.objects.get(pk=self.rows.pledge))

    def _close(self, result: str):
        with force_check_outcome(tier(result)):
            return close_pledge(self._sheet(), scene=Scene.objects.get(pk=self.rows.scene))

    def _favor(self) -> int:
        return DevotionStanding.objects.values_list("favor", flat=True).get(
            character_sheet=self.rows.sheet, being=self.rows.being
        )


class DeedsDoneWhilePledged(_Served):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # Another being's favored resonance is worth nothing to this one.
        cls.unlisted = BeingResonanceFactory(
            being=WorshippedBeingFactory(), tier=BeingResonanceTier.FAVORED
        ).resonance_id

    @settings(max_examples=30)
    @given(
        pledged=st.sampled_from([True, True, True, False]),
        grants=st.lists(
            st.tuples(
                st.sampled_from(["favored", "associated", "unlisted"]),
                st.integers(1, 12),
                st.sampled_from([GainSource.COMPROMISE] * 6 + list(PASSIVE)),
            ),
            min_size=1,
            max_size=5,
        ),
    )
    @example(
        pledged=True,
        grants=[
            ("favored", 3, GainSource.COMPROMISE),
            ("associated", 3, GainSource.COMPROMISE),
            ("unlisted", 5, GainSource.COMPROMISE),
            ("favored", 10, GainSource.COMPROMISE),
            ("favored", 5, GainSource.COMPROMISE),
        ],
    )
    @example(pledged=True, grants=[("associated", 1, GainSource.COMPROMISE)])
    @example(pledged=False, grants=[("favored", 3, GainSource.COMPROMISE)])
    @example(pledged=True, grants=[("favored", 3, source) for source in PASSIVE])
    def test_a_deed_in_a_resonance_the_being_values_counts_up_to_the_weeks_cap(
        self, pledged: bool, grants: list[tuple[str, int, str]]
    ) -> None:
        forget_rows()
        if pledged:
            self._take()
        left, counted = 8, []
        for value, amount, source in grants:
            resonance = Resonance.objects.get(
                pk=self.unlisted if value == "unlisted" else getattr(self.rows, value)
            )
            typed = (
                {
                    "source_character_distinction": CharacterDistinctionFactory(
                        character=self._sheet()
                    )
                }
                if source == GainSource.DISTINCTION
                else {}
            )
            grant_resonance(self._sheet(), resonance, amount, source=source, **typed)
            base = {"favored": amount, "associated": max(1, amount // 2), "unlisted": 0}[value]
            base = min(base, left) if pledged and source not in PASSIVE else 0
            left -= base
            if base:
                counted.append(base)
        deeds = PledgeCredit.objects.filter(source=PledgeCreditSource.DEED).order_by("pk")
        assert list(deeds.values_list("base", "credited")) == [(b, 2 * b) for b in counted]
        assert PledgeCredit.objects.count() == len(counted)
        assert self._favor() == 2 * sum(counted)
        if pledged:
            assert open_pledge_for(self._sheet()).project.current_progress == 2 * sum(counted)


class ClosingAPledge(_Served):
    @staticmethod
    def _stands_as(pk: int, progress: int, *, expired: bool, result: str | None) -> None:
        """What is on record: ``result`` is the closing rite's, None when none closed it."""
        stored = PledgeDetails.objects.get(pk=pk)
        assert stored.project.current_progress == progress
        if expired:
            state = PledgeState.LAPSED
            kept = progress >= 20
        else:
            state = PledgeState.CLOSED if result else PledgeState.OPEN
            kept = {"Success": True, "Critical Failure": False}.get(result)
        assert pledge_card(stored).state == state
        assert (stored.project.status == ProjectStatus.ACTIVE) == (state == PledgeState.OPEN)
        if state == PledgeState.CLOSED:
            assert stored.closing_performance == WorshipRitePerformance.objects.latest("pk")
        if kept is not None:
            assert stored.project.status == (
                ProjectStatus.COMPLETED if kept else ProjectStatus.FAILED
            )
        assert WorshipRitePerformance.objects.exists() == (result is not None)
        # A closing rite pays its closing award in place of the rite's own.
        for performance in WorshipRitePerformance.objects.all():
            assert (performance.resonance_granted, performance.favor_granted) == (0, 0)

    @settings(max_examples=30)
    @given(
        progress=st.integers(0, 30),
        expired=st.booleans(),
        results=st.tuples(st.sampled_from(TIERS), st.sampled_from(TIERS)),
    )
    @example(progress=19, expired=False, results=("Success", "Success"))
    @example(progress=20, expired=False, results=("Success", "Success"))
    @example(progress=20, expired=False, results=("Partial Success", "Success"))
    @example(progress=20, expired=False, results=("Failure", "Critical Failure"))
    @example(progress=20, expired=False, results=("Failure", "Failure"))
    @example(progress=20, expired=False, results=("Critical Failure", "Critical Success"))
    @example(progress=9, expired=True, results=("Success", "Success"))
    @example(progress=10, expired=True, results=("Success", "Success"))
    @example(progress=20, expired=True, results=("Success", "Success"))
    def test_the_rites_result_or_the_lapse_pays_its_award_once(
        self, progress: int, expired: bool, results: tuple[str, str]
    ) -> None:
        forget_rows()
        details = self._take()
        project = details.project
        assert project.threshold_target == 20
        assert abs(project.time_limit - project.started_at - timedelta(days=14)) < timedelta(
            seconds=1
        )
        with self.assertRaises(PledgeAlreadyOpen):
            take_pledge(self._sheet(), PledgeFactory())
        project.current_progress = progress
        if expired:
            project.time_limit = timezone.now() - timedelta(minutes=1)
        project.save(update_fields=["current_progress", "time_limit"])

        paid = result = None
        if expired:
            with self.assertRaises(PledgeSpanEnded):
                self._close(results[0])
            scan_active_projects()
            if progress >= 10:
                paid = (PledgeCreditSource.LAPSE, CLOSING_AWARD["Partial Success"])
            resolved = True
        else:
            scan_active_projects()  # a pledge at its target waits for its rite
            assert open_pledge_for(self._sheet()).pk == details.pk
            if progress < 20:
                with self.assertRaises(PledgeNotReady):
                    self._close(results[0])
                resolved = False
            else:
                result = results[0]
                closed = self._close(result)
                if LEVELS[result] < 0:
                    assert (closed.resolved, closed.award) == (False, 0)
                    assert self._favor() == 0
                    waiting = open_pledge_for(self._sheet())
                    assert waiting.close_attempts == 1
                    assert pledge_card(waiting).retry_available
                    result = results[1]
                    closed = self._close(result)
                    assert PledgeDetails.objects.get(pk=details.pk).close_attempts == 2
                award = CLOSING_AWARD[result]
                assert closed.resolved
                assert (closed.award_base, closed.award) == (award, 2 * award)
                paid = (PledgeCreditSource.CLOSING, award) if award else None
                resolved = True

        credits_paid = PledgeCredit.objects.values_list("source", "base", "credited")
        assert list(credits_paid) == ([(*paid, 2 * paid[1])] if paid else [])
        assert self._favor() == (2 * paid[1] if paid else 0)
        self._stands_as(details.pk, progress, expired=expired, result=result if resolved else None)
        if resolved:
            with self.assertRaises(NoOpenPledge):
                self._close("Success")


class TheAnswerABeingGives(_Served):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.other_pledge = PledgeFactory(being_id=cls.rows.being).pk
        cls.entry = CodexEntryFactory(learn_threshold=5).pk
        cls.fact = ClueFactory(
            target_codex_entry_id=cls.entry, resolution_mode=ClueResolution.AUTOMATIC
        ).pk
        mission = MissionTemplateFactory()
        MissionNodeFactory(template=mission, key="entry", is_entry=True)
        cls.mission = mission.pk
        cls.follow_up = ClueFactory(
            target_kind=ClueTargetKind.MISSION,
            target_codex_entry=None,
            target_mission=mission,
            resolution_mode=ClueResolution.AUTOMATIC,
        ).pk
        cls.condition = ConditionTemplateFactory(name="Marked by Ombrin").pk

    @settings(max_examples=30)
    @given(
        result=st.sampled_from(TIERS),
        written=st.lists(
            st.tuples(
                st.sampled_from(["pledge", "general", "other pledge"]),
                st.sampled_from(TIERS),
                st.sampled_from(["fresh", "fresh", "retired", "sent", "held"]),
            ),
            max_size=6,
        ),
    )
    @example("Success", [("general", "Failure", "fresh"), ("pledge", "Partial Success", "fresh")])
    @example("Success", [("pledge", "Partial Success", "fresh"), ("general", "Success", "fresh")])
    @example("Success", [("general", "Success", "fresh"), ("pledge", "Success", "fresh")])
    @example("Critical Success", [("pledge", "Success", "fresh")])
    @example(
        "Failure", [("general", "Critical Success", "fresh"), ("other pledge", "Failure", "fresh")]
    )
    @example(
        "Success",
        [
            ("pledge", "Success", "sent"),
            ("pledge", "Success", "retired"),
            ("pledge", "Success", "held"),
            ("general", "Success", "fresh"),
        ],
    )
    def test_the_draw_prefers_the_pledges_own_then_falls_a_tier(
        self, result: str, written: list[tuple[str, str, str]]
    ) -> None:
        forget_rows()
        details = self._take()
        pledges = {"pledge": self.rows.pledge, "general": None, "other pledge": self.other_pledge}
        open_to_her: dict[tuple[int, str], set[int]] = {}
        held = False
        for scope, name, state in written:
            answer = AnswerFactory(
                being_id=self.rows.being,
                pledge_id=pledges[scope],
                outcome_tier=tier(name),
                is_active=state != "retired",
            )
            if state == "sent":
                VisionFactory(recipient=self._sheet(), being=answer.being, answer=answer)
            elif state == "held" and not held:
                # One answer at a time waits on a pledge.
                held = True
                PendingAnswer.objects.create(
                    character_sheet=self._sheet(), answer=answer, pledge_details=details
                )
            elif state != "retired":
                open_to_her.setdefault((LEVELS[name], scope), set()).add(answer.pk)

        expected: set[int] = set()
        for level in range(LEVELS[result], -3, -1):
            for scope in ("pledge", "general"):
                expected = expected or open_to_her.get((level, scope), set())

        drawn = draw_answer(details, tier(result))

        assert (drawn.pk in expected) if expected else (drawn is None)

    @every_case(result=TIERS, concealed=[True, False], short=[True, False])
    def test_the_tier_decides_which_parts_reach_her(
        self, result: str, concealed: bool, short: bool
    ) -> None:
        forget_rows()
        pool = ConsequencePoolFactory()
        cost = ConsequenceFactory(outcome_tier=tier(result))
        ConsequenceEffectFactory(consequence=cost, condition_template_id=self.condition)
        ConsequencePoolEntryFactory(pool=pool, consequence=cost)
        answer = Answer.objects.create(
            being_id=self.rows.being,
            pledge_id=self.rows.pledge,
            outcome_tier=tier(result),
            delay_text="[delay]",
            answer_text="[answer]",
            fact_text="[fact]",
            fact_clue_id=self.fact,
            cost_text="[cost]",
            cost_pool=pool,
            follow_up_text="[follow-up]",
            follow_up_clue_id=self.follow_up,
            conceals_source=concealed,
        )
        states_fact, follows_up = LEVELS[result] >= 1, LEVELS[result] >= 0
        refused = (set() if states_fact else {"fact_text", "fact_clue"}) | (
            set() if follows_up else {"follow_up_clue"}
        )
        try:
            answer.full_clean()
        except ValidationError as error:
            assert set(error.message_dict) == refused
        else:
            assert not refused

        being = WorshippedBeing.objects.get(pk=self.rows.being)
        being.resonance_pool = 5 if short else 50
        being.save(update_fields=["resonance_pool"])
        project = self._take().project
        project.current_progress = 20
        project.save(update_fields=["current_progress"])
        closed = self._close(result)
        if LEVELS[result] < 0:
            assert not Vision.objects.exists()  # a first failure leaves one retry
            closed = self._close(result)

        def reached_her() -> tuple[bool, bool, bool]:
            return (
                CharacterCodexKnowledge.objects.filter(
                    entry=self.entry, status=CodexKnowledgeStatus.KNOWN
                ).exists(),
                MissionInstance.objects.filter(
                    template=self.mission,
                    status=MissionStatus.ACTIVE,
                    participants__character_id=self.rows.sheet,
                ).exists(),
                ConditionInstance.objects.filter(
                    target_id=self.rows.sheet, condition=self.condition
                ).exists(),
            )

        assert closed.delivery.held == short
        if short:
            assert not Vision.objects.exists()
            assert reached_her() == (False, False, False)
            assert deliver_held_answers() == 0
            being.resonance_pool = 50
            being.save(update_fields=["resonance_pool"])
            assert deliver_held_answers() == 1
        assert not PendingAnswer.objects.exists()

        vision = Vision.objects.get()
        parts = ["[delay]", "[answer]", "[cost]", "[follow-up]"]
        if states_fact:
            parts.insert(2, "[fact]")
        assert vision.body == "\n\n".join(parts)
        assert vision.answer_id == answer.pk
        assert vision.sent_by is None
        assert vision.clue_id == (self.fact if states_fact else None)
        assert reached_her() == (states_fact, follows_up, True)
        assert vision.reveal_source == (not concealed)
        assert ("source concealed" in vision.message.ooc_note) == concealed
        assert ("You know whose vision this is" in vision.message.body) == (not concealed)
        stored = WorshippedBeing.objects.filter(pk=self.rows.being)
        assert stored.values_list("resonance_pool", flat=True).get() == 40
