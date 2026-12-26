"""Journeys for helping somebody who is held for trial (#5728).

Ysmay is held. Hobb and Isolde press the two buttons beside her name on the wanted board,
over the REST API the page calls.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import re
import threading
from unittest.mock import patch

from django.db import connection
from django.test import TransactionTestCase, tag
from django.urls import reverse
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from rest_framework.response import Response

from integration_tests.harness import AdminJourneyCase, JourneyCase
from world.areas.factories import AreaFactory
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckType
from world.checks.test_helpers import force_check_outcome
from world.justice.constants import FORGE_EVIDENCE_CHECK_NAME, CaseStatus
from world.justice.models import ExculpatoryEvidence, JusticeCase
from world.justice.pipeline import _roll_levels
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

    def held(self, *, weight: int = 100) -> JusticeCase:
        """A case against Ysmay that needs half its ``weight`` to release her without a trial."""
        return JusticeCase.objects.create(
            persona=self.ysmay.sheet_data.primary_persona,
            area=AreaFactory(),
            society=SocietyFactory(),
            prosecution_weight=weight,
        )

    def help_her(
        self, helper: ObjectDB, *, forged: bool, case: JusticeCase | None = None
    ) -> Response:
        return self.help_as(self.account_of(helper), helper, forged=forged, case=case)

    def help_as(
        self,
        account: AccountDB,
        helper: ObjectDB,
        *,
        forged: bool,
        case: JusticeCase | None = None,
    ) -> Response:
        return self.api(account).post(
            "/api/justice/cases/evidence/",
            {"case": (case or self.case).pk, "manufactured": forged},
            format="json",
            HTTP_X_CHARACTER_ID=str(helper.pk),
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

    def test_a_character_submits_once_whichever_button_they_press(self) -> None:
        """Regression for #5728. A forgery could be sent again and again, and beside real
        evidence."""
        CheckTypeFactory(name=FORGE_EVIDENCE_CHECK_NAME)
        forged_well = CheckOutcomeFactory(name="Forged well", success_level=1)

        for first, total in ((True, 8), (False, 10)):
            case = self.held()
            with force_check_outcome(forged_well):
                self.help_her(self.hobb, forged=first, case=case)
            for again in (True, False):
                with self.subTest(first_forged=first, then_forged=again):
                    with force_check_outcome(forged_well) as roll:
                        refused = self.help_her(self.hobb, forged=again, case=case)
                    self.assertEqual(refused.status_code, 400, refused.content)
                    self.assertEqual(
                        refused.json(),
                        {"detail": "You have already submitted evidence in this case."},
                    )
                    self.assertEqual(roll.calls, [])
            self.assertEqual(ExculpatoryEvidence.objects.get(case=case).weight, total)

    def test_a_players_other_character_gives_no_evidence_for_the_accused(self) -> None:
        """Regression for #5728. Ysmay's player also plays Edda, who could help Ysmay."""
        edda = self.make_player("Edda", room=self.ysmay.location)
        entry = edda.sheet_data.roster_entry
        tenure = entry.current_tenure
        tenure.player_data = self.ysmay.sheet_data.roster_entry.current_tenure.player_data
        tenure.save()
        entry.invalidate_tenure_cache()

        for forged in (False, True):
            with self.subTest(forged=forged):
                refused = self.help_as(self.account_of(self.ysmay), edda, forged=forged)
                self.assertEqual(refused.status_code, 400, refused.content)
                self.assertEqual(
                    refused.json(),
                    {"detail": "You play the accused, so your other characters cannot help."},
                )
        self.assertEqual(self.total_ysmay_reads(), 0)

        # Ysmay still speaks for herself.
        own = self.help_as(self.account_of(self.ysmay), self.ysmay, forged=False)
        self.assertEqual(own.status_code, 201, own.content)
        self.assertEqual(self.total_ysmay_reads(), 10)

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


@tag("regression")
class StaffSeeThatTheForgeryCheckIsMissing(AdminJourneyCase):
    def forge_row(self) -> str:
        """What the required content page says about the Forge Evidence check, as text."""
        page = self.client.get(reverse("admin_ops_required_content")).content.decode()
        start = page.find("Forge Evidence check type")
        row = page[start : page.find("</tr>", start)] if start >= 0 else ""
        return " ".join(re.sub(r"<[^>]+>", " ", row).split())

    def test_the_page_says_what_a_missing_check_does_to_forgeries(self) -> None:
        """Regression for #5728. Every forgery then counted 4, and no page said so."""
        CheckType.objects.filter(name=FORGE_EVIDENCE_CHECK_NAME).delete()
        self.assertIn("Every forgery counts 4", self.forge_row())
        CheckTypeFactory(name=FORGE_EVIDENCE_CHECK_NAME)
        self.assertNotIn("Every forgery counts 4", self.forge_row())


@tag("postgres", "regression")
class HelpThatComesDuringTheTrial(TransactionTestCase):
    """Two requests on two database connections, over the same assize.

    ``JourneyCase`` keeps a test inside one transaction, which a second connection cannot
    see, so this class holds the assize as ``self.assize`` and commits it.
    """

    def setUp(self) -> None:
        super().setUp()
        self.assize = HelpingSomebodyHeldForTrial()
        self.assize.setUp()
        self.addCleanup(self.assize.doCleanups)

    def test_evidence_that_comes_during_the_trial_is_too_late(self) -> None:
        """Regression for #5728. The evidence released Ysmay while her trial was heard."""
        case = self.assize.held(weight=20)
        ysmay, hobb = self.assize.ysmay, self.assize.hobb
        speaking, answered = threading.Event(), threading.Event()

        def speak(*args, **kwargs) -> list[int]:
            # Ysmay speaks until Hobb is answered, or for two seconds if he has to wait.
            speaking.set()
            answered.wait(timeout=2)
            return _roll_levels(*args, **kwargs)

        def stand_trial() -> Response:
            try:
                return self.assize.api(self.assize.account_of(ysmay)).post(
                    "/api/justice/cases/trial/", {"case": case.pk}, format="json"
                )
            finally:
                connection.close()

        def help_her() -> Response:
            try:
                speaking.wait(timeout=10)
                return self.assize.help_her(hobb, forged=False, case=case)
            finally:
                answered.set()
                connection.close()

        with (
            patch("world.justice.pipeline._roll_levels", speak),
            ThreadPoolExecutor(2) as pool,
        ):
            trial, late = (pool.submit(act) for act in (stand_trial, help_her))
            self.assertEqual(trial.result().status_code, 200, trial.result().content)
            self.assertEqual(late.result().status_code, 400, late.result().content)
        self.assertEqual(late.result().json(), {"detail": "That case is closed."})
        self.assertEqual(
            JusticeCase.objects.values_list("status", flat=True).get(pk=case.pk), CaseStatus.TRIED
        )
        self.assertFalse(ExculpatoryEvidence.objects.filter(case=case).exists())
