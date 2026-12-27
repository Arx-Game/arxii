"""Journeys for what counts toward a pact, and a Chosen who signs one (#4341).

The rules are ``docs/systems/pacts.md``: deeds reach a pact's being "under the one weekly
deed cap", counted once whether a pledge or the pact takes them; "a pact with no
FAVOR_EARNED commitment earns no deed favor"; and "a Chosen whose own patron added a pact
keeps her Chosen patronage when the pact ends" (rule D5).

The cap is 8 base favor a week (``DevotionConfig``). Hesk's pact asks for 8 favor a period.
Every total is read where a player reads it, on ``pact``. The base class is the one in
``integration_tests.test_pacts_with_beings_journeys``.
"""

from __future__ import annotations

from integration_tests.test_pacts_with_beings_journeys import PactJourneyBase
from world.checks.test_helpers import force_check_outcome
from world.conditions.services import advance_condition_severity
from world.pacts.constants import CharacterPactCommitmentKind, CharacterPactEnding
from world.pacts.factories import PactOfferCommitmentFactory, PactOfferFactory
from world.pacts.services import sign_being_pact
from world.worship.constants import BeingResonanceTier
from world.worship.factories import (
    BeingResonanceFactory,
    PledgeFactory,
    WorshippedBeingFactory,
    make_chosen,
)
from world.worship.models import PatronageValence
from world.worship.pledge_services import deed_favor_used_this_week, take_pledge
from world.worship.services import bump_devotion

WEEKLY_DEED_CAP = 8


class WhatCountsTowardThePact(PactJourneyBase):
    """Corwen holds Hesk's pact and does deeds in a resonance Hesk favors."""

    def setUp(self) -> None:
        super().setUp()
        self.sheet = self.corwen.sheet_data
        sign_being_pact(self.sheet, self.offer)

    def test_favor_with_another_being_does_not_count(self) -> None:
        bump_devotion(self.sheet, self.hesk, 3)
        bump_devotion(self.sheet, WorshippedBeingFactory(name="Ombrin"), 5)

        self.assertIn("Hesk - 3 of 8 favor this period", self.telnet(self.corwen, "pact"))

    def test_a_pledge_to_another_being_uses_up_the_weeks_deeds_first(self) -> None:
        ombrin = WorshippedBeingFactory(name="Ombrin")
        BeingResonanceFactory(
            being=ombrin, resonance=self.hesk_resonance, tier=BeingResonanceTier.FAVORED
        )
        take_pledge(self.sheet, PledgeFactory(being=ombrin, favor_target=20))

        self.deed(self.corwen, 6)  # Ombrin's pledge takes 6, Hesk's pact the 2 left
        self.assertIn("Hesk - 2 of 8 favor this period", self.telnet(self.corwen, "pact"))
        self.deed(self.corwen, 6)  # the week's deeds are spent

        self.assertIn("Hesk - 2 of 8 favor this period", self.telnet(self.corwen, "pact"))
        self.assertEqual(deed_favor_used_this_week(self.sheet), WEEKLY_DEED_CAP)

    def test_one_deed_for_a_pledge_and_a_pact_with_hesk_is_counted_once(self) -> None:
        take_pledge(self.sheet, PledgeFactory(being=self.hesk, favor_target=20))

        self.deed(self.corwen, 5)

        self.assertIn("Hesk - 5 of 8 favor this period", self.telnet(self.corwen, "pact"))
        self.assertEqual(deed_favor_used_this_week(self.sheet), 5)


class APromiseAlone(PactJourneyBase):
    def test_a_pact_that_asks_no_favor_earns_none_from_deeds(self) -> None:
        offer = PactOfferFactory(being=self.hesk, name="Promise only")
        PactOfferCommitmentFactory(
            offer=offer, kind=CharacterPactCommitmentKind.CUSTOM, amount=0, notes="[promise]"
        )
        sign_being_pact(self.corwen.sheet_data, offer)

        self.deed(self.corwen, 5)

        self.assertEqual(self.standing(self.corwen).favor, 0)
        self.assertEqual(deed_favor_used_this_week(self.corwen.sheet_data), 0)
        self.assertIn("Hesk (favor 0)", self.telnet(self.corwen, "invoke Hesk"))


class HesksChosenSignsHisPact(PactJourneyBase):
    """Corwen is Hesk's Chosen already when she signs with Hesk."""

    def setUp(self) -> None:
        super().setUp()
        make_chosen(self.corwen.sheet_data, self.hesk)
        self.pact = sign_being_pact(self.corwen.sheet_data, self.offer)

    def test_her_doubled_favor_still_spends_the_cap_at_its_base(self) -> None:
        """A Chosen earns at 200 percent; the weekly cap counts the favor before that."""
        self.deed(self.corwen, 5)
        self.assertEqual(deed_favor_used_this_week(self.corwen.sheet_data), 5)
        self.assertIn("Hesk - 10 of 8 favor this period", self.telnet(self.corwen, "pact"))

        self.deed(self.corwen, 5)  # 3 of the 8 are left: 6 more

        self.assertIn("Hesk - 16 of 8 favor this period", self.telnet(self.corwen, "pact"))
        self.assertEqual(deed_favor_used_this_week(self.corwen.sheet_data), WEEKLY_DEED_CAP)

    def test_she_stays_chosen_through_the_signing_and_the_breach(self) -> None:
        self.assertEqual(self.standing(self.corwen).valence, PatronageValence.DEVOTIONAL)
        self.watch(self.corwen)
        self.connect_telnet(self.corwen)
        advance_condition_severity(self.pact.condition_instance, 24)

        with force_check_outcome(self.outcomes["Failure"]):
            self.period_ends(self.corwen)

        self.pact.refresh_from_db()
        self.assertEqual(self.pact.dissolution_reason, CharacterPactEnding.BREACH)
        self.assertTold(self.corwen, "Your pact with Hesk has ended.")
        self.assertNotTold(self.corwen, "no longer your patron")
        standing = self.standing(self.corwen)
        self.assertEqual(standing.valence, PatronageValence.DEVOTIONAL)
        self.assertIsNone(standing.released_at)
