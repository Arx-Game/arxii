"""Journeys for the yearly Fashion Review (#6166).

Seren puts Funeral Best up for the Review at the Whisper House in the month of Keeping. Orrin
votes for it in Ending, and on New Year's Day the list goes up.

The numbers are ApostateCD's from #6158: a nomination and a vote cost 100 gold each, every 500
gold donated adds 1 to the roll, a success gives 1 acclaim, a critical 2, a spectacular 4 and an
inhuman one 10, standing lifts a success by up to three tiers, and at the count the best outfit
gains 2 more and the next nine 1 more.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch

from integration_tests.harness import JourneyCase
from world.character_creation.factories import RealmFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import CheckCapture, force_check_outcome
from world.currency.constants import COPPERS_PER_GOLD
from world.currency.services import get_or_create_purse, get_or_create_treasury, transfer
from world.game_clock.factories import GameClockFactory
from world.game_clock.models import ScheduledTaskRecord
from world.game_clock.task_registry import run_due_tasks
from world.items.constants import FASHION_REVIEW_CHECK_TYPE_NAME
from world.items.factories import OutfitFactory
from world.items.models import FashionReview, FashionReviewSettings, FashionVote, Outfit
from world.items.services.outfit_acclaim import grant_outfit_acclaim
from world.roster.factories import KinspersonFactory
from world.scenes.services import create_persona, set_active_persona
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.constants import TitleTier
from world.societies.houses.models import Title
from world.traits.factories import CheckOutcomeFactory

KEEPING = datetime(1000, 11, 1, tzinfo=UTC)
ENDING = datetime(1000, 12, 1, tzinfo=UTC)
NEW_YEAR = datetime(1001, 1, 1, tzinfo=UTC)


class TheReview(JourneyCase):
    """Seren owns Funeral Best, which has 5 acclaim. Orrin is another player. Both are at the
    Whisper House with 1000 gold."""

    def setUp(self) -> None:
        super().setUp()
        self.only_task("fashion.review_tally")
        self.clock = GameClockFactory(anchor_ic_time=KEEPING, paused=True)
        self.house = self.make_room("The Whisper House")
        self.bank = OrganizationFactory(name="The House of Whispers")
        FashionReviewSettings.objects.create(room=self.house.room_profile, organization=self.bank)
        CheckTypeFactory(name=FASHION_REVIEW_CHECK_TYPE_NAME)
        self.seren = self._guest("Seren")
        self.orrin = self._guest("Orrin")
        self.outfit = self._outfit(self.seren, "Funeral Best")

    def _guest(self, name: str) -> object:
        guest = self.make_player(name, room=self.house)
        transfer(
            amount=1000 * COPPERS_PER_GOLD,
            reason="a purse",
            to_purse=get_or_create_purse(guest.sheet_data),
        )
        return guest

    def _outfit(self, owner: object, name: str, acclaim: int = 5) -> Outfit:
        outfit = OutfitFactory(character_sheet=owner.sheet_data, name=name)
        if acclaim:
            grant_outfit_acclaim(outfit, acclaim)
        return outfit

    def _date(self, when: datetime) -> None:
        self.clock.anchor_ic_time = when
        self.clock.save()

    def _gold(self, who: object) -> int:
        purse = get_or_create_purse(who.sheet_data)
        purse.refresh_from_db()
        return purse.balance // COPPERS_PER_GOLD

    def _vote(self, who: object, line: str, level: int = 1) -> tuple[str, CheckCapture]:
        """Vote, with the roll landing on this success level."""
        with force_check_outcome(CheckOutcomeFactory(success_level=level)) as roll:
            return self.telnet(who, f"fashion vote {line}"), roll

    def _page(self, who: object) -> dict:
        answer = self.api_as(who).get("/api/items/fashion-review/")
        self.assertEqual(answer.status_code, 200, answer.content)
        return answer.json()

    def _count_the_votes(self) -> None:
        due = ScheduledTaskRecord.objects.get(task_key="fashion.review_tally")
        due.last_run_at = None
        due.save()
        run_due_tasks()

    def test_a_year_from_nomination_to_the_list(self) -> None:
        self._date(datetime(1000, 10, 31, 23, tzinfo=UTC))
        said = self.telnet(self.seren, "fashion nominate Funeral Best")
        self.assertIn("Nominations for the Fashion Review are not open.", said)
        opens = "Nominations open on the First Day of Keeping (11/1/1000)."
        self.assertIn(opens, self.telnet(self.seren, "fashion"))
        self.assertEqual(self._page(self.seren)["summary"], opens)

        self._date(KEEPING)
        self.assertEqual(
            self._page(self.seren)["outfits_to_nominate"],
            [{"id": self.outfit.pk, "name": "Funeral Best"}],
        )
        self.assertTrue(
            self.web(self.seren, "nominate_outfit", outfit_id=self.outfit.pk).detail.success
        )
        self.assertEqual(self._gold(self.seren), 900)
        said = self.telnet(self.seren, "fashion nominate Funeral Best")
        self.assertIn("That outfit is already nominated.", said)
        said, _roll = self._vote(self.orrin, "Funeral Best")
        self.assertIn("Voting in the Fashion Review is not open yet.", said)

        self._date(ENDING)
        said, _roll = self._vote(self.seren, "Funeral Best")
        self.assertIn("You cannot vote for an outfit of your own.", said)
        said, _roll = self._vote(self.orrin, "Funeral Best")
        self.assertIn("It is worth 1 acclaim.", said)
        self.assertEqual((self._gold(self.seren), self._gold(self.orrin)), (900, 900))
        said, _roll = self._vote(self.orrin, "Funeral Best")
        self.assertIn("You have already voted in this Fashion Review.", said)
        self.assertEqual(self._page(self.orrin)["own_vote"]["acclaim"], 1)
        self.assertIsNone(self._page(self.seren)["own_vote"])
        said = self.telnet(self.seren, "outfit delete Funeral Best")
        self.assertIn("That outfit is nominated in the Fashion Review.", said)
        self._count_the_votes()
        self.assertIsNone(FashionReview.objects.get().tallied_at)

        self._date(NEW_YEAR)
        self._count_the_votes()
        self._count_the_votes()
        self.outfit.refresh_from_db()
        self.assertEqual(self.outfit.acclaim, 5 + 1 + 2)
        page = self._page(self.orrin)
        self.assertEqual(page["last_year"], 1000)
        self.assertEqual(
            [
                (row["outfit_name"], row["nominated_by"], row["acclaim_gained"])
                for row in page["acclaimed"]
            ],
            [("Funeral Best", "Seren", 3)],
        )
        self.assertIn("Funeral Best (Seren): +3", self.telnet(self.orrin, "fashion"))

    def test_only_acclaim_from_elsewhere_qualifies_for_the_next_review(self) -> None:
        self.telnet(self.seren, "fashion nominate Funeral Best")
        self._date(ENDING)
        self._vote(self.orrin, "Funeral Best")
        self._date(NEW_YEAR)
        self._count_the_votes()

        self._date(datetime(1001, 11, 1, tzinfo=UTC))
        said = self.telnet(self.seren, "fashion nominate Funeral Best")
        self.assertIn("That outfit has gained no acclaim since the last Fashion Review.", said)
        grant_outfit_acclaim(self.outfit, 1)
        said = self.telnet(self.seren, "fashion nominate Funeral Best")
        self.assertIn("You nominate Funeral Best for 100g.", said)

    def test_a_donation_adds_to_the_roll_and_reaches_the_house(self) -> None:
        self.telnet(self.seren, "fashion nominate Funeral Best")
        self._date(ENDING)
        said, _roll = self._vote(self.orrin, "Funeral Best donation=1000g")
        self.assertIn("You need 1100g for that.", said)
        self.assertEqual((self._gold(self.orrin), FashionVote.objects.count()), (1000, 0))
        (nomination,) = self._page(self.orrin)["nominations"]
        with force_check_outcome(CheckOutcomeFactory(success_level=1)) as roll:
            voted = self.web(
                self.orrin,
                "vote_fashion_review",
                nomination_id=nomination["id"],
                donation=900 * COPPERS_PER_GOLD,
            )
        self.assertTrue(voted.detail.success, voted.detail.message)
        self.assertEqual(roll.extra_modifiers, 1)
        self.assertEqual(self._gold(self.orrin), 0)
        treasury = get_or_create_treasury(self.bank)
        self.assertEqual(treasury.balance, 900 * COPPERS_PER_GOLD)

    def test_it_is_held_at_the_whisper_house_only(self) -> None:
        self.seren.location = self.make_room("The Street")
        said = self.telnet(self.seren, "fashion nominate Funeral Best")
        self.assertIn("You can only do that at the Whisper House.", said)
        self.assertFalse(self._page(self.seren)["is_here"])
        self.assertEqual(self._gold(self.seren), 1000)

    def test_a_crown_makes_a_success_inhuman_and_leaves_a_failure_alone(self) -> None:
        self.telnet(self.seren, "fashion nominate Funeral Best")
        self._date(ENDING)
        ysolde, brannic = self._guest("Ysolde"), self._guest("Brannic")
        for crowned in (ysolde, brannic):
            holder = KinspersonFactory(sheet=crowned.sheet_data)
            Title.objects.create(
                name=f"Crown of {crowned.key}",
                tier=TitleTier.KINGDOM,
                realm=RealmFactory(),
                holder=holder,
            )
        said, _roll = self._vote(ysolde, "Funeral Best")
        self.assertIn("It is worth 10 acclaim.", said)
        said, _roll = self._vote(brannic, "Funeral Best", level=-1)
        self.assertIn("It does not sway anyone.", said)

    def test_the_first_of_a_society_counts_only_among_ten(self) -> None:
        self.telnet(self.seren, "fashion nominate Funeral Best")
        self._date(ENDING)
        circle = OrganizationFactory()

        def join(who: object, prestige: int) -> None:
            face = who.sheet_data.primary_persona
            face.total_prestige = prestige
            face.save()
            OrganizationMembershipFactory(organization=circle, persona=face)

        for place in range(7):
            join(self.make_player(f"Courtier {place}", room=self.house), prestige=place)
        join(self.orrin, prestige=500)
        ysolde = self._guest("Ysolde")
        join(ysolde, prestige=900)
        said, _roll = self._vote(ysolde, "Funeral Best")
        self.assertIn("It is worth 1 acclaim.", said)

        join(self.make_player("Courtier 8", room=self.house), prestige=8)
        said, _roll = self._vote(self.orrin, "Funeral Best")
        self.assertIn("It is worth 4 acclaim.", said, "second of ten: lifted two tiers")
        nobody = self._guest("Nobody")
        join(nobody, prestige=0)
        said, _roll = self._vote(nobody, "Funeral Best")
        self.assertIn("It is worth 1 acclaim.", said, "no prestige: no standing")

    def test_a_vote_that_breaks_takes_no_gold_and_two_of_one_name_are_told_apart(self) -> None:
        self.telnet(self.seren, "fashion nominate Funeral Best")
        ysolde = self._guest("Ysolde")
        self._outfit(ysolde, "Funeral Best")
        self.telnet(ysolde, "fashion nominate Funeral Best")
        self._date(ENDING)
        said, _roll = self._vote(self.orrin, "Funeral Best")
        self.assertIn("Funeral Best (Seren)", said)
        self.assertIn("Funeral Best (Ysolde)", said)

        nomination = self._page(self.orrin)["nominations"][0]["id"]
        roll = "world.items.services.fashion_review.perform_check_with_modifiers"
        with patch(roll, side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.web(self.orrin, "vote_fashion_review", nomination_id=nomination)
        self.assertEqual(get_or_create_purse(self.orrin.sheet_data).balance, 1000 * 100)

    def test_the_list_names_the_face_that_nominated_and_nobody_else(self) -> None:
        mask = create_persona(
            self.seren.sheet_data, name="The Grey Widow", persona_type="established"
        )
        set_active_persona(self.seren.sheet_data, mask)
        self.telnet(self.seren, "fashion nominate Funeral Best")
        (row,) = self._page(self.orrin)["nominations"]
        self.assertEqual(
            row,
            {
                "id": row["id"],
                "outfit_name": "Funeral Best",
                "nominated_by": "The Grey Widow",
                "acclaim_gained": 0,
            },
        )
