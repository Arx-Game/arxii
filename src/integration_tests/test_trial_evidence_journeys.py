"""Journeys for helping somebody who is held for trial (#5728).

Ysmay is held. Hobb and Isolde press the two buttons beside her name on the wanted board,
over the REST API the page calls.
"""

from __future__ import annotations

from django.test import tag
from evennia.objects.models import ObjectDB
from rest_framework.response import Response

from integration_tests.harness import JourneyCase
from world.areas.factories import AreaFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.justice.constants import FORGE_EVIDENCE_CHECK_NAME, CaseStatus
from world.justice.models import ExculpatoryEvidence, JusticeCase
from world.scenes.services import create_mask
from world.societies.factories import SocietyFactory
from world.traits.factories import CheckOutcomeFactory


@tag("regression")
class HelpingSomebodyHeldForTrial(JourneyCase):
    """The defense gains what each character's evidence is worth."""

    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Assize Steps")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        self.isolde = self.make_player("Isolde", room=room)
        self.case = self.held()

    def held(self) -> JusticeCase:
        """A case against Ysmay that needs 50 to release her without a trial."""
        return JusticeCase.objects.create(
            persona=self.ysmay.sheet_data.primary_persona,
            area=AreaFactory(),
            society=SocietyFactory(),
            prosecution_weight=100,
        )

    def help_her(
        self, helper: ObjectDB, *, forged: bool, case: JusticeCase | None = None
    ) -> Response:
        return self.api(self.account_of(helper)).post(
            "/api/justice/cases/evidence/",
            {"case": (case or self.case).pk, "manufactured": forged},
            format="json",
        )

    def total_ysmay_reads(self) -> int:
        """The defense total on the accused's own case panel."""
        read = self.api(self.account_of(self.ysmay)).get("/api/justice/my-case/")
        self.assertEqual(read.status_code, 200, read.content)
        return read.json()["case"]["evidence_total"]

    def test_a_forgery_is_worth_what_its_forger_rolled(self) -> None:
        """Regression for #5728. Each forgery is alone in its case, so its case's total is its
        worth."""
        CheckTypeFactory(name=FORGE_EVIDENCE_CHECK_NAME)

        for success_level, worth in ((-1, 0), (0, 4), (1, 8)):
            with self.subTest(success_level=success_level):
                case = self.held()
                outcome = CheckOutcomeFactory(
                    name=f"Forged at {success_level}", success_level=success_level
                )
                with force_check_outcome(outcome) as roll:
                    done = self.help_her(self.hobb, forged=True, case=case)
                self.assertEqual(done.status_code, 201, done.content)
                self.assertEqual([call.check_type.name for call in roll.calls], ["Forge Evidence"])
                self.assertEqual(done.json()["evidence_total"], worth)
                self.assertEqual(ExculpatoryEvidence.objects.get(case=case).weight, worth)

    def test_a_character_submits_real_evidence_once_in_a_case(self) -> None:
        """Regression for #5728. A mask is the same character, and another case is not this one."""
        first = self.help_her(self.hobb, forged=False)
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(first.json(), {"status": CaseStatus.AWAITING_TRIAL, "evidence_total": 10})
        self.assertEqual(self.total_ysmay_reads(), 10)

        again = {"detail": "You have already submitted evidence in this case."}
        second = self.help_her(self.hobb, forged=False)
        self.assertEqual(second.status_code, 400, second.content)
        self.assertEqual(second.json(), again)
        self.assertEqual(self.total_ysmay_reads(), 10)
        create_mask(self.hobb.sheet_data, name="A grey hood")
        masked = self.help_her(self.hobb, forged=False)
        self.assertEqual(masked.status_code, 400, masked.content)
        self.assertEqual(masked.json(), again)
        self.assertEqual(self.total_ysmay_reads(), 10)
        self.assertEqual(ExculpatoryEvidence.objects.filter(case=self.case).count(), 1)

        other = self.help_her(self.isolde, forged=False)
        self.assertEqual(other.status_code, 201, other.content)
        self.assertEqual(other.json()["evidence_total"], 20)
        elsewhere = self.help_her(self.hobb, forged=False, case=self.held())
        self.assertEqual(elsewhere.status_code, 201, elsewhere.content)
