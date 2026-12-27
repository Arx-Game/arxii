"""Fuzz: how a pact's period check moves its condition (#4341).

The rules are the period check in ``docs/systems/pacts.md``, for any terms staff author:

    Met: "severity eases by severity_per_miss * earned // required, at most twice
    severity_per_miss, never below the first stage's threshold. No roll."

    Short: "the rise is ceil(severity_per_miss * shortfall / required). When the rise would
    reach the next worse stage and that stage has a resist check, the check rolls first at
    the stage's resist_difficulty_level minus the favor band's ease ... A Botch is lifted
    to Failure." Critical Success adds nothing, Success adds up to one below the worse
    stage's threshold, Partial Success adds half the rise rounded up, Failure the full rise.
    "A short period that stays inside the current stage needs no roll."

    Breach: "When grading moves the condition onto its last stage, the pact ends in breach."

The oracle counts points against the four thresholds the pact condition is built with and
never reads the pact services. The stage's resist is level 2, which is 26 points on the
seeded ladder (``SeededLevelLadderMixin``: level 1 is 18 and each level is 8 wider), and
favor of 30 or more eases it by 15 (``docs/systems/worship.md``, ``DevotionConfig``).

The holder reads which stage a roll was for, and "when an ease moves her back a stage the
message says so ("Sworn now applies."), as a worsening does".
"""

from __future__ import annotations

from datetime import timedelta
from fractions import Fraction
import math

from django.utils import timezone
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.conditions.models import ConditionInstance, ConditionStage, ConditionTemplate
from world.conditions.services import advance_condition_severity
from world.narrative.models import NarrativeMessageDelivery
from world.pacts.constants import CharacterPactEnding
from world.pacts.factories import PactOfferCommitmentFactory, PactOfferFactory, make_pact_condition
from world.pacts.models import CharacterPact, PactPeriodDetails
from world.pacts.services import sign_being_pact
from world.projects.constants import ProjectStatus
from world.projects.models import Project
from world.projects.services import scan_active_projects
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome
from world.worship.models import DevotionStanding

#: The pact condition's stages, best to worst: Sworn, Strained, Soured, Breached.
THRESHOLDS = {"Sworn": 1, "Strained": 11, "Soured": 21, "Breached": 31}
RESIST_POINTS = 26
EASING_FAVOR, EASED_POINTS = 30, 15
OUTCOMES = {
    "Critical Success": 2,
    "Success": 1,
    "Partial Success": 0,
    "Failure": -1,
    "Critical Failure": -2,
}


def _stage_at(severity: int) -> str:
    return [name for name, threshold in THRESHOLDS.items() if severity >= threshold][-1]


def _next_worse(severity: int) -> int:
    return min(threshold for threshold in THRESHOLDS.values() if threshold > severity)


class PactPeriodProperties(SeededLevelLadderMixin, HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        for name, level in OUTCOMES.items():
            CheckOutcomeFactory(name=name, success_level=level)

    def _pact_at(
        self, severity: int, per_miss: int, required: int, *, favored: bool
    ) -> CharacterPact:
        """Someone whose pact stands at ``severity``, with the favor that eases a roll or none."""
        for model in (ConditionInstance, ConditionStage, ConditionTemplate, CharacterPact, Project):
            model.flush_instance_cache(force=True)
        offer = PactOfferFactory(
            condition=make_pact_condition(resist_difficulty_level=2), severity_per_miss=per_miss
        )
        PactOfferCommitmentFactory(offer=offer, amount=required)
        sheet = CharacterSheetFactory()
        pact = sign_being_pact(sheet, offer)
        if favored:
            standing = DevotionStanding.objects.get(character_sheet=sheet, being=offer.being)
            standing.favor = EASING_FAVOR
            standing.save(update_fields=["favor"])
        if severity > 1:
            advance_condition_severity(pact.condition_instance, severity - 1)
        return pact

    @settings(max_examples=30)
    @given(
        severity=st.integers(1, 30),
        per_miss=st.integers(1, 20),
        required=st.integers(1, 20),
        earned=st.integers(0, 45),
        rolled=st.sampled_from(sorted(OUTCOMES)),
        favored=st.booleans(),
    )
    # The demo's pact: 8 favor a period, 10 severity for a missed one.
    @example(severity=15, per_miss=10, required=8, earned=9, rolled="Success", favored=False)
    @example(severity=25, per_miss=10, required=8, earned=16, rolled="Success", favored=False)
    # 24 earned would ease 30; the most is 20.
    @example(severity=30, per_miss=10, required=8, earned=24, rolled="Success", favored=False)
    @example(severity=5, per_miss=10, required=8, earned=24, rolled="Success", favored=False)
    @example(severity=5, per_miss=10, required=8, earned=3, rolled="Critical Success", favored=True)
    @example(severity=5, per_miss=10, required=8, earned=3, rolled="Success", favored=True)
    @example(severity=5, per_miss=10, required=8, earned=3, rolled="Partial Success", favored=True)
    @example(severity=5, per_miss=10, required=8, earned=3, rolled="Failure", favored=True)
    @example(severity=5, per_miss=10, required=8, earned=3, rolled="Critical Failure", favored=True)
    @example(severity=25, per_miss=10, required=8, earned=0, rolled="Failure", favored=False)
    def test_a_period_eases_or_worsens_by_the_pacts_terms(  # noqa: PLR0913 - the pact's terms
        self, severity: int, per_miss: int, required: int, earned: int, rolled: str, favored: bool
    ) -> None:
        pact = self._pact_at(severity, per_miss, required, favored=favored)
        sheet = pact.character_sheet
        project = Project.objects.get(pact_period_details__pact=pact)
        project.current_progress = earned
        project.time_limit = timezone.now() - timedelta(minutes=1)
        project.save(update_fields=["current_progress", "time_limit"])

        with (
            force_check_outcome(CheckOutcome.objects.get(name=rolled)) as roll,
            self.captureOnCommitCallbacks(execute=True),
        ):
            scan_active_projects()
        told = "\n".join(
            NarrativeMessageDelivery.objects.filter(recipient_character_sheet=sheet).values_list(
                "message__body", flat=True
            )
        )

        rises_to_a_worse_stage = False
        if earned >= required:
            ease = min(math.floor(Fraction(per_miss * earned, required)), 2 * per_miss)
            after = max(severity - ease, THRESHOLDS["Sworn"])
        else:
            rise = math.ceil(Fraction(per_miss * (required - earned), required))
            worse = _next_worse(severity)
            rises_to_a_worse_stage = severity + rise >= worse
            if rises_to_a_worse_stage:
                rise = {
                    "Critical Success": 0,
                    "Success": worse - 1 - severity,
                    "Partial Success": math.ceil(Fraction(rise, 2)),
                }.get(rolled, rise)
            after = severity + rise

        graded = PactPeriodDetails.objects.get(project=project)
        self.assertEqual(graded.severity_change, after - severity)
        self.assertEqual(graded.stage_after.name, _stage_at(after))
        self.assertEqual(len(roll.calls), 1 if rises_to_a_worse_stage else 0)
        if rises_to_a_worse_stage:
            eased = EASED_POINTS if favored else 0
            self.assertEqual(roll.target_difficulty, RESIST_POINTS - eased)
            lifted = "Failure" if rolled == "Critical Failure" else rolled
            self.assertEqual(graded.resist_outcome.name, lifted)
            self.assertIn(f"reach {_stage_at(worse)}", told)
        else:
            self.assertIsNone(graded.resist_outcome)
            self.assertNotIn("Resist check", told)
        moved = _stage_at(after) != _stage_at(severity)
        self.assertEqual(f"{_stage_at(after)} now applies." in told, moved)
        self.assertEqual(
            Project.objects.get(pk=project.pk).status,
            ProjectStatus.COMPLETED if earned >= required else ProjectStatus.FAILED,
        )
        pact = CharacterPact.objects.get(pk=pact.pk)
        if after >= THRESHOLDS["Breached"]:
            self.assertEqual(pact.dissolution_reason, CharacterPactEnding.BREACH)
        else:
            self.assertIsNone(pact.dissolved_at)
            # The next period opens with the same promise to keep.
            opened = Project.objects.get(
                pact_period_details__pact=pact, pact_period_details__severity_change__isnull=True
            )
            self.assertEqual((opened.current_progress, opened.threshold_target), (0, required))
