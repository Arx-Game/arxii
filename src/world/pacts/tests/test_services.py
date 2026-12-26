"""Being pact services (#4341): what a rolled-back transaction must leave behind.

What a pact asks, how its period is graded and what counts toward it are journeys and
properties: ``integration_tests.test_pacts_with_beings_journeys``,
``integration_tests.test_pact_terms_journeys`` and
``integration_tests.fuzz.test_pact_period_properties``.
"""

from __future__ import annotations

from contextlib import suppress
from datetime import timedelta

from django.db import transaction
from django.test import TestCase, tag
from django.utils import timezone

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.narrative.models import NarrativeMessageDelivery
from world.pacts.exceptions import PactOfferUnavailable
from world.pacts.factories import PactOfferCommitmentFactory, PactOfferFactory, make_pact_condition
from world.pacts.models import CharacterPact, PactPeriodDetails
from world.pacts.services import sign_being_pact
from world.projects.constants import ProjectStatus
from world.projects.services import scan_active_projects
from world.traits.factories import CheckOutcomeFactory
from world.worship.factories import WorshippedBeingFactory
from world.worship.models import DevotionStanding, PatronageValence


class _RolledBack(Exception):
    """Raised to roll a test's transaction back."""


@tag("postgres")
class PactRollbackTests(SeededLevelLadderMixin, TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.outcomes = {
            name: CheckOutcomeFactory(name=name, success_level=level)
            for name, level in (("Success", 1), ("Failure", -1))
        }
        cls.being = WorshippedBeingFactory(name="Hesk")
        cls.sheet = CharacterSheetFactory()

    def _told(self) -> str:
        return "\n".join(
            NarrativeMessageDelivery.objects.filter(
                recipient_character_sheet=self.sheet
            ).values_list("message__body", flat=True)
        )

    def test_a_resisted_condition_leaves_no_cached_patronage_behind(self) -> None:
        """A refused signing rolls back inside the atomic block; the cached standing keeps
        what the database kept, so the next accept still writes the PACT valence. No
        journey can resist the condition at the close (#4341 review, idmapper-cache)."""
        condition = make_pact_condition(name="Resistible pact")
        condition.resist_check_type = CheckTypeFactory(name="Pact resist")
        condition.resist_difficulty_level = 1
        condition.save(update_fields=["resist_check_type", "resist_difficulty_level"])
        offer = PactOfferFactory(being=self.being, name="Resistible", condition=condition)
        PactOfferCommitmentFactory(offer=offer, amount=8)
        standing = DevotionStanding.objects.create(character_sheet=self.sheet, being=self.being)

        with force_check_outcome(self.outcomes["Success"]), self.assertRaises(PactOfferUnavailable):
            sign_being_pact(self.sheet, offer)

        self.assertIsNone(standing.valence)
        self.assertIsNone(DevotionStanding.objects.get(pk=standing.pk).valence)
        self.assertFalse(CharacterPact.objects.filter(character_sheet=self.sheet).exists())

        with force_check_outcome(self.outcomes["Failure"]):
            sign_being_pact(self.sheet, offer)

        self.assertEqual(
            DevotionStanding.objects.get(pk=standing.pk).valence, PatronageValence.PACT
        )

    def test_a_rolled_back_tick_tells_her_nothing(self) -> None:
        """Her lines wait for the commit: a rolled-back grading reported no roll."""
        offer = PactOfferFactory(being=self.being, name="Hesk pact")
        PactOfferCommitmentFactory(offer=offer, amount=8)
        pact = sign_being_pact(self.sheet, offer)
        active = PactPeriodDetails.objects.filter(pact=pact, project__status=ProjectStatus.ACTIVE)
        project = active.get().project
        project.time_limit = timezone.now() - timedelta(minutes=1)
        project.save(update_fields=["time_limit"])

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with suppress(_RolledBack), transaction.atomic():
                scan_active_projects()
                self.assertEqual(self._told(), "")
                raise _RolledBack

        self.assertEqual(callbacks, [])
        self.assertEqual(self._told(), "")
        self.assertEqual(active.get().project.pk, project.pk)
