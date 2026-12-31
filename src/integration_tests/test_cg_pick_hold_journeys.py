"""Journeys: a pick in character creation is held for its application (#6162).

The scenario is House Brask, a family open to claim through two named slots and a pool
with one place; House Vell, whose one seat is a named slot; House Orme, whose one seat is
a pool with two places; a counted and a standing opening at a neighboring house; and an
unclaimed county with two loose baronies in the same realm, with a Family Template to
define a house on it. Three applications sit in the Lineage stage of joining Brask, each
otherwise complete: Amy's and Ben's on player accounts (Amy's made first, so it is the
older) and one on a staff account. Every journey goes through the API the wizard uses:
the draft, the family list and its seats, the openings, the lands, the house claim and
the Almanach ladder.

The rule the journeys check, from the owner's rulings on the issue: another application
is not offered a pick a live application holds, and saving one is refused with the line
the game already uses. A hold is live until the application is approved, denied or
withdrawn, and while its account is staff, staff have it, or its player was active
within the week. Of two live applications sharing a pick, the older keeps it.

The class keeps primary keys only and the last line of ``setUpTestData`` flushes the
idmapper, so every accessor reads its row afresh (``docs/testing/README.md``).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework.response import Response

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_creation.constants import ApplicationStatus, Parentage, Stage
from world.character_creation.factories import DraftApplicationFactory, OriginTemplateFactory
from world.character_creation.models import CharacterDraft, DraftApplication
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.roster.constants import NOBLE_KIND_NAME
from world.roster.factories import FamilyFactory, FamilyKindFactory, KinSlotPoolFactory
from world.roster.services import kinship
from world.societies.factories import OrganizationFactory, VacancyFactory
from world.societies.houses.almanach import batch_unclaimed, plant_rung
from world.societies.houses.constants import TitleTier
from world.societies.houses.creator import reject_house_claim
from world.societies.houses.factories import HouseTemplateFactory
from world.societies.houses.models import HouseClaim

#: The lines the game already reads when a place is gone (#6162 reuses each one).
POSITION_CLAIMED = "That position was already claimed."
OPENING_FILLED = "That opening has been filled."
HOUSE_BEING_DEFINED = "Another application is defining that house."

#: A week and a day: one day past the hold.
IDLE = timedelta(days=8)


class _Builder(FinalizationTestMixin):
    """Holds the creation content ``FinalizationTestMixin`` builds, off the test class."""


class PickHoldScenarioCase(JourneyCase):
    """House Brask and three applications joining it; see the module docstring."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        FinalizationTestMixin._flush_common_caches()
        base = _Builder()
        base._setup_finalization_base(base, prefix="Hold", height_min=700, height_max=800)
        template = OriginTemplateFactory(
            beginning=base.beginnings,
            allows_claim_family=True,
            allows_name_family=False,
            allows_no_family=False,
            parentage=Parentage.KNOWN,
        )
        brask = FamilyFactory(name="Brask", origin_realm=base.realm)
        OrganizationFactory(name="House Brask", family=brask)
        cls.slot_pks = {}
        for name in ("Maren", "Kael"):
            slot = kinship.create_person(name=name, family=brask)
            slot.is_appable = True
            slot.save(update_fields=["is_appable"])
            cls.slot_pks[name] = slot.pk
        cls.pool_pk = KinSlotPoolFactory(family=brask, count_remaining=1).pk
        # Vell's one seat is a named slot; Orme's is a pool with two places.
        vell = FamilyFactory(name="Vell", origin_realm=base.realm)
        vesna = kinship.create_person(name="Vesna", family=vell)
        vesna.is_appable = True
        vesna.save(update_fields=["is_appable"])
        cls.slot_pks["Vesna"] = vesna.pk
        cls.family_pks = {"Brask": brask.pk, "Vell": vell.pk}
        orme = FamilyFactory(name="Orme", origin_realm=base.realm)
        cls.family_pks["Orme"] = orme.pk
        cls.wide_pool_pk = KinSlotPoolFactory(family=orme, count_remaining=2).pk
        # A counted opening and a standing one at a neighboring house, offered on any path.
        ashe = FamilyFactory(name="Ashe", origin_realm=base.realm)
        house_ashe = OrganizationFactory(name="House Ashe", family=ashe)
        cls.vacancy_pk = VacancyFactory(organization=house_ashe, count_remaining=1).pk
        cls.standing_vacancy_pk = VacancyFactory(organization=house_ashe, count_remaining=None).pk
        cls.realm_pk = base.realm.pk
        cls.house_template_pk = HouseTemplateFactory(
            realm=base.realm, kind=FamilyKindFactory(name=NOBLE_KIND_NAME)
        ).pk
        county = plant_rung(realm=base.realm, tier=TitleTier.COUNTY, name="Hold County")
        cls.county_pk = county.pk
        cls.barony_pks = [
            barony.pk
            for barony in batch_unclaimed(parent_title=county, tier=TitleTier.BARONY, count=2)
        ]
        cls.account_pks = {
            "amy": AccountFactory(username="hold_amy").pk,
            "ben": AccountFactory(username="hold_ben").pk,
            "staff": AccountFactory(username="hold_staff", is_staff=True).pk,
        }
        cls.draft_pks = {}
        for who in ("amy", "ben", "staff"):
            base.account = AccountDB.objects.get(pk=cls.account_pks[who])
            draft = base._create_base_draft(first_name=who.title())
            draft.selected_origin_template = template
            draft.family = brask
            draft.draft_data.pop("tarot_card_name", None)
            draft.save()
            cls.draft_pks[who] = draft.pk
        flush_cache()

    # -- accessors --------------------------------------------------------------

    def account(self, who: str) -> AccountDB:
        return AccountDB.objects.get(pk=self.account_pks[who])

    def draft(self, who: str) -> CharacterDraft:
        return CharacterDraft.objects.get(pk=self.draft_pks[who])

    # -- acting through the draft API -------------------------------------------

    def _url(self, who: str) -> str:
        return f"/api/character-creation/drafts/{self.draft_pks[who]}/"

    def patch(self, who: str, body: dict[str, Any]) -> Response:
        """``who`` saves ``body`` on their own draft, as the wizard does."""
        return self.api(self.account(who)).patch(self._url(who), body, format="json")

    def pick(self, who: str, field: str, pk: int) -> None:
        """``who`` makes a pick the game accepts."""
        response = self.patch(who, {field: pk})
        self.assertEqual(response.status_code, 200, response.content)

    def leave_family(self, who: str) -> None:
        """``who`` presses "Define a house": the builder shows only with no family joined."""
        response = self.patch(who, {"family_id": None})
        self.assertEqual(response.status_code, 200, response.content)

    def claim_land(self, who: str, pk: int) -> None:
        """``who`` leaves the family and claims the land ``pk`` in the house builder."""
        self.leave_family(who)
        self.pick(who, "claimed_title_id", pk)

    def assert_refused(self, who: str, field: str, pk: int, line: str) -> None:
        """``who``'s pick is refused with ``line`` on that field."""
        response = self.patch(who, {field: pk})
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()[field], [line])

    def open_application(self, who: str) -> list[str]:
        """``who`` opens character creation; the Lineage stage's errors it reads."""
        response = self.api(self.account(who)).get("/api/character-creation/drafts/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()[0]["stage_errors"].get(str(int(Stage.LINEAGE)), [])

    def submit(self, who: str) -> Response:
        return self.api(self.account(who)).post(f"{self._url(who)}submit/", {}, format="json")

    def go_idle(self, who: str) -> None:
        """``who`` last worked on the application a week and a day ago."""
        draft = self.draft(who)
        draft.last_active_on = timezone.localdate() - IDLE
        draft.save(update_fields=["last_active_on"])

    def application(self, who: str, status: str) -> None:
        DraftApplicationFactory(draft=self.draft(who), status=status)

    # -- what an account is offered ----------------------------------------------

    def read(self, who: str, url: str) -> Any:
        response = self.api(self.account(who)).get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def open_seat(self, who: str, family: str) -> bool:
        """The family list's ``has_open_seat`` for ``family``, as ``who`` reads it."""
        rows = self.read(who, "/api/roster/families/")
        return next(row["has_open_seat"] for row in rows if row["name"] == family)

    def families_with_a_seat(self, who: str) -> set[str]:
        """The families the ``has_open_kin_slots`` filter offers ``who``."""
        rows = self.read(who, "/api/roster/families/?has_open_kin_slots=true")
        return {row["name"] for row in rows}

    def seats(self, who: str, family: str) -> dict[str, Any]:
        """``family``'s ``slots`` response for ``who``: slot pks and pool counts."""
        pk = self.family_pks[family]
        body = self.read(who, f"/api/roster/families/{pk}/slots/")
        return {
            "slots": {row["id"] for row in body["slots"]},
            "pools": {row["id"]: row["count_remaining"] for row in body["pools"]},
        }

    def openings(self, who: str) -> set[int]:
        rows = self.read(who, f"/api/character-creation/vacancies/?draft={self.draft_pks[who]}")
        return {row["id"] for row in rows}

    def lands(self, who: str) -> set[int]:
        return {row["id"] for row in self.read(who, "/api/character-creation/house-titles/")}

    def ladder(self, who: str, cut: str = "founder") -> dict[str, Any]:
        return self.read(who, f"/api/almanach/realms/{self.realm_pk}/ladder/?for={cut}")

    def on_ladder(self, who: str, cut: str = "founder") -> set[int]:
        return {row["title_id"] for row in self.ladder(who, cut)["rows"]}

    def file_house(self, who: str, **overrides: Any) -> Response:
        """``who`` sends a house on the county to staff, as the house builder does."""
        body = {
            "title": self.county_pk,
            "template": self.house_template_pk,
            "house_name": f"{who.title()}wood",
            "backstory": "An old line of the hold.",
            "words": "We Hold",
            "colors": "grey and gold",
            "sigil_description": "A tower on a grey field.",
            "facets": [],
            "mercy": 0,
            "method": 0,
            "status": 0,
            "change": 0,
            "allegiance": 0,
            "power": 0,
            **overrides,
        }
        self.leave_family(who)
        return self.api(self.account(who)).post(
            f"{self._url(who)}house-claim/", body, format="json"
        )


class APickIsHeldForItsApplication(PickHoldScenarioCase):
    """Walkthrough rows 1, 2, 9 and 10: a pick is gone for everyone else at once."""

    def test_a_held_slot_is_refused_to_another_account(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Maren"])
        self.assert_refused("ben", "claimed_kin_slot_id", self.slot_pks["Maren"], POSITION_CLAIMED)
        self.assertEqual(self.open_application("amy"), [])

    def test_the_last_place_in_a_pool_is_refused_to_another_account(self) -> None:
        self.pick("amy", "claimed_kin_pool_id", self.pool_pk)
        self.assert_refused("ben", "claimed_kin_pool_id", self.pool_pk, POSITION_CLAIMED)

    def test_the_last_counted_opening_is_refused_to_another_account(self) -> None:
        self.pick("amy", "selected_vacancy_id", self.vacancy_pk)
        self.assert_refused("ben", "selected_vacancy_id", self.vacancy_pk, OPENING_FILLED)

    def test_a_held_land_and_the_baronies_it_takes_are_refused(self) -> None:
        self.claim_land("amy", self.county_pk)
        self.assert_refused("ben", "claimed_title_id", self.county_pk, HOUSE_BEING_DEFINED)
        for barony_pk in self.barony_pks:
            self.assert_refused("ben", "claimed_title_id", barony_pk, HOUSE_BEING_DEFINED)

    def test_a_barony_picked_first_stays_with_its_own_application(self) -> None:
        """Ruling 5: the county takes only the baronies nobody has taken."""
        first, second = self.barony_pks
        self.claim_land("ben", first)
        self.claim_land("amy", self.county_pk)
        # Neither has lost a land (each still has to pick a place in Brask).
        self.assertNotIn(HOUSE_BEING_DEFINED, self.open_application("ben"))
        self.assertNotIn(HOUSE_BEING_DEFINED, self.open_application("amy"))
        self.assert_refused("staff", "claimed_title_id", first, HOUSE_BEING_DEFINED)
        self.assert_refused("staff", "claimed_title_id", second, HOUSE_BEING_DEFINED)

    def test_a_new_pick_frees_the_old_one(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Maren"])
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Kael"])
        self.pick("ben", "claimed_kin_slot_id", self.slot_pks["Maren"])
        self.assert_refused("ben", "claimed_kin_slot_id", self.slot_pks["Kael"], POSITION_CLAIMED)

    def test_dropping_the_upbringing_lets_go_of_a_land(self) -> None:
        """Walkthrough row 2: the land goes with the other picks when the route is dropped."""
        self.claim_land("amy", self.county_pk)
        self.assertNotIn(self.county_pk, self.lands("ben"))

        response = self.patch("amy", {"selected_origin_template_id": None})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(self.draft("amy").claimed_title_id)
        self.assertIn(self.county_pk, self.lands("ben"))


class AHoldEndsOrLasts(PickHoldScenarioCase):
    """Walkthrough rows 3 to 8: an idle week ends a hold; staff and a submission keep it."""

    def test_a_week_idle_frees_the_pick_and_a_return_takes_it_back(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Maren"])
        self.go_idle("amy")
        self.assertEqual(self.open_application("amy"), [])
        self.assert_refused("ben", "claimed_kin_slot_id", self.slot_pks["Maren"], POSITION_CLAIMED)

    def test_a_player_back_from_a_week_away_reads_that_the_place_was_taken(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Maren"])
        self.go_idle("amy")
        self.pick("ben", "claimed_kin_slot_id", self.slot_pks["Maren"])

        self.assertEqual(self.open_application("amy"), [POSITION_CLAIMED])
        # Coming back does not take the place back: Amy stays idle until she picks again.
        self.assertEqual(self.submit("amy").status_code, 400)
        self.assert_refused(
            "staff", "claimed_kin_slot_id", self.slot_pks["Maren"], POSITION_CLAIMED
        )
        self.assertEqual(self.open_application("ben"), [])

        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Kael"])
        self.assertEqual(self.open_application("amy"), [])

    def test_a_submitted_application_holds_past_a_week(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Maren"])
        self.application("amy", ApplicationStatus.SUBMITTED)
        self.go_idle("amy")
        self.assert_refused("ben", "claimed_kin_slot_id", self.slot_pks["Maren"], POSITION_CLAIMED)

    def test_a_staff_accounts_application_holds_past_a_week(self) -> None:
        self.pick("staff", "claimed_kin_slot_id", self.slot_pks["Maren"])
        self.go_idle("staff")
        self.assert_refused("ben", "claimed_kin_slot_id", self.slot_pks["Maren"], POSITION_CLAIMED)

    def test_revisions_requested_lets_the_week_run(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Maren"])
        self.application("amy", ApplicationStatus.REVISIONS_REQUESTED)
        self.go_idle("amy")
        self.pick("ben", "claimed_kin_slot_id", self.slot_pks["Maren"])

    def test_a_denied_application_frees_its_pick(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Maren"])
        self.application("amy", ApplicationStatus.DENIED)
        self.pick("ben", "claimed_kin_slot_id", self.slot_pks["Maren"])

    def test_a_withdrawn_application_frees_its_land(self) -> None:
        self.claim_land("amy", self.county_pk)
        self.application("amy", ApplicationStatus.WITHDRAWN)
        self.claim_land("ben", self.county_pk)

    def test_joining_a_family_lets_go_of_a_land_not_yet_filed(self) -> None:
        self.claim_land("amy", self.county_pk)
        self.assert_refused("ben", "claimed_title_id", self.county_pk, HOUSE_BEING_DEFINED)

        self.pick("amy", "family_id", self.family_pks["Vell"])
        self.claim_land("ben", self.county_pk)


class TwoApplicationsShareAPick(PickHoldScenarioCase):
    """Call 9: two applications that already share a pick on ship day; the older keeps it."""

    def test_the_older_application_keeps_the_last_place_in_a_pool(self) -> None:
        for who in ("amy", "ben"):
            draft = self.draft(who)
            draft.claimed_kin_pool_id = self.pool_pk
            draft.save(update_fields=["claimed_kin_pool"])

        self.assertEqual(self.open_application("amy"), [])
        self.assertEqual(self.open_application("ben"), [POSITION_CLAIMED])
        self.assertEqual(self.seats("amy", "Brask")["pools"], {self.pool_pk: 1})
        self.assertEqual(self.seats("ben", "Brask")["pools"], {})

    def test_the_older_application_keeps_the_pick(self) -> None:
        for who in ("amy", "ben"):
            draft = self.draft(who)
            draft.claimed_kin_slot_id = self.slot_pks["Maren"]
            draft.save(update_fields=["claimed_kin_slot"])

        self.assertEqual(self.open_application("amy"), [])
        self.assertEqual(self.open_application("ben"), [POSITION_CLAIMED])
        self.assertEqual(self.submit("ben").status_code, 400)
        self.assertEqual(self.submit("amy").status_code, 201)

    def test_staff_can_approve_the_older_application(self) -> None:
        """The younger application's pick does not count against the one being approved."""
        for who in ("amy", "ben"):
            draft = self.draft(who)
            draft.claimed_kin_slot_id = self.slot_pks["Maren"]
            draft.save(update_fields=["claimed_kin_slot"])
        self.assertEqual(self.submit("amy").status_code, 201)
        application = DraftApplication.objects.get(draft_id=self.draft_pks["amy"])
        staff = self.api(self.account("staff"))
        url = f"/api/character-creation/applications/{application.pk}/"

        claimed = staff.post(f"{url}claim/", {}, format="json")
        self.assertEqual(claimed.status_code, 200, claimed.content)
        approved = staff.post(f"{url}approve/", {}, format="json")

        self.assertEqual(approved.status_code, 200, approved.content)


class AHeldPlaceIsNotOffered(PickHoldScenarioCase):
    """Walkthrough rows 1, 2 and 9 through the reads: a held place is absent, a count lower."""

    def test_a_held_slot_leaves_the_family_list_and_its_seats(self) -> None:
        vesna = self.slot_pks["Vesna"]
        self.assertTrue(self.open_seat("ben", "Vell"))
        self.pick("amy", "claimed_kin_slot_id", vesna)

        self.assertFalse(self.open_seat("ben", "Vell"))
        self.assertNotIn("Vell", self.families_with_a_seat("ben"))
        self.assertEqual(self.seats("ben", "Vell")["slots"], set())
        # Amy's own pick is not held against her.
        self.assertTrue(self.open_seat("amy", "Vell"))
        self.assertEqual(self.seats("amy", "Vell")["slots"], {vesna})

        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Maren"])
        self.assertTrue(self.open_seat("ben", "Vell"))
        self.assertIn("Vell", self.families_with_a_seat("ben"))
        self.assertEqual(self.seats("ben", "Vell")["slots"], {vesna})

    def test_a_pools_count_drops_by_one_for_each_other_application(self) -> None:
        pool = self.wide_pool_pk
        self.assertEqual(self.seats("ben", "Orme")["pools"], {pool: 2})
        self.pick("amy", "claimed_kin_pool_id", pool)
        self.assertEqual(self.seats("ben", "Orme")["pools"], {pool: 1})
        self.assertEqual(self.seats("amy", "Orme")["pools"], {pool: 2})

        self.pick("staff", "claimed_kin_pool_id", pool)
        self.assertEqual(self.seats("ben", "Orme")["pools"], {})
        self.assertFalse(self.open_seat("ben", "Orme"))
        self.assertNotIn("Orme", self.families_with_a_seat("ben"))
        # Amy's place is still hers: her own seat card reads the one place she has.
        self.assertEqual(self.seats("amy", "Orme")["pools"], {pool: 1})

    def test_a_counted_opening_leaves_the_openings_and_a_standing_one_stays(self) -> None:
        self.assertTrue({self.vacancy_pk, self.standing_vacancy_pk} <= self.openings("ben"))
        self.pick("amy", "selected_vacancy_id", self.vacancy_pk)
        self.assertNotIn(self.vacancy_pk, self.openings("ben"))
        self.assertIn(self.vacancy_pk, self.openings("amy"))

        self.pick("amy", "selected_vacancy_id", self.standing_vacancy_pk)
        self.pick("staff", "selected_vacancy_id", self.standing_vacancy_pk)
        self.assertIn(self.standing_vacancy_pk, self.openings("ben"))
        self.assertIn(self.vacancy_pk, self.openings("ben"))

    def test_a_submitted_or_staff_slot_stays_absent_after_eight_idle_days(self) -> None:
        """Verification 5, through the family reads."""
        vesna = self.slot_pks["Vesna"]
        self.pick("amy", "claimed_kin_slot_id", vesna)
        self.application("amy", ApplicationStatus.SUBMITTED)
        self.go_idle("amy")
        self.assertFalse(self.open_seat("ben", "Vell"))
        self.assertEqual(self.seats("ben", "Vell")["slots"], set())

        self.pick("staff", "claimed_kin_slot_id", self.slot_pks["Maren"])
        self.go_idle("staff")
        self.assertNotIn(self.slot_pks["Maren"], self.seats("ben", "Brask")["slots"])


class AHeldLandIsNotOffered(PickHoldScenarioCase):
    """Walkthrough rows 1, 7 and 10 for lands, and verifications 6 and 7."""

    def test_a_held_land_leaves_the_lands_and_the_ladder(self) -> None:
        county = self.county_pk
        before = self.ladder("ben")["unclaimed_by_tier"][TitleTier.COUNTY]
        self.claim_land("amy", county)

        self.assertNotIn(county, self.lands("ben"))
        for barony_pk in self.barony_pks:
            self.assertNotIn(barony_pk, self.lands("ben"))
        self.assertIn(county, self.lands("amy"))
        self.assertNotIn(county, self.on_ladder("ben"))
        self.assertEqual(self.ladder("ben")["unclaimed_by_tier"][TitleTier.COUNTY], before - 1)
        self.assertIn(county, self.on_ladder("amy"))
        self.assertIn(county, self.on_ladder("staff", cut="staff"))

    def test_a_filed_house_holds_its_land(self) -> None:
        response = self.file_house("amy")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.draft("amy").claimed_title_id, self.county_pk)
        self.assertNotIn(self.county_pk, self.lands("ben"))
        self.assertEqual(self.file_house("ben").json(), {"detail": HOUSE_BEING_DEFINED})

    def test_a_refused_house_frees_its_land(self) -> None:
        """Staff refuse the house, the application stays live, and the land is offered again."""
        self.assertEqual(self.file_house("amy").status_code, 201)
        claim = HouseClaim.objects.get(draft_id=self.draft_pks["amy"])
        reject_house_claim(claim, reviewer=self.account("staff"))

        self.assertIn(self.county_pk, self.lands("ben"))
        self.assertIsNone(self.draft("amy").claimed_title_id)

    def test_a_filed_house_left_for_a_family_stops_holding_its_land(self) -> None:
        """The land counts only while the house is in use; leaving the family takes it back."""
        self.assertEqual(self.file_house("amy").status_code, 201)
        self.pick("amy", "family_id", self.family_pks["Vell"])
        self.assertIn(self.county_pk, self.lands("ben"))

        self.leave_family("amy")
        self.assertNotIn(self.county_pk, self.lands("ben"))

    def test_a_filed_house_whose_land_was_taken_does_not_block_joining_a_family(self) -> None:
        self.assertEqual(self.file_house("amy").status_code, 201)
        self.application("amy", ApplicationStatus.REVISIONS_REQUESTED)
        self.go_idle("amy")
        self.claim_land("ben", self.county_pk)

        self.assertEqual(self.open_application("amy"), [HOUSE_BEING_DEFINED])
        self.pick("amy", "family_id", self.family_pks["Vell"])
        self.assertNotIn(HOUSE_BEING_DEFINED, self.open_application("amy"))

    def test_a_denied_application_frees_its_land_for_a_second_filing(self) -> None:
        """Verification 6: a denied house no longer blocks its land."""
        self.assertEqual(self.file_house("amy").status_code, 201)
        self.application("amy", ApplicationStatus.DENIED)
        self.assertIn(self.county_pk, self.lands("ben"))
        self.claim_land("ben", self.county_pk)
        response = self.file_house("ben")
        self.assertEqual(response.status_code, 201, response.content)

    def test_a_withdrawn_application_frees_its_land_for_a_second_filing(self) -> None:
        """Verification 6, withdrawn."""
        self.assertEqual(self.file_house("amy").status_code, 201)
        self.application("amy", ApplicationStatus.WITHDRAWN)
        self.claim_land("ben", self.county_pk)
        response = self.file_house("ben")
        self.assertEqual(response.status_code, 201, response.content)

    def test_a_county_leaves_out_a_barony_picked_first(self) -> None:
        """Verification 7: Ben's barony stays his; Amy's county takes the other."""
        first, second = self.barony_pks
        self.claim_land("ben", first)
        self.claim_land("amy", self.county_pk)

        amy_ladder = self.on_ladder("amy")
        self.assertNotIn(first, amy_ladder)
        self.assertIn(second, amy_ladder)
        refused = self.file_house("amy", lands=[{"title": first, "land_name": "Eastmere"}])
        self.assertEqual(refused.json(), {"detail": "That land is not part of this claim."})
        filed = self.file_house("amy", lands=[{"title": second, "land_name": "Westmere"}])
        self.assertEqual(filed.status_code, 201, filed.content)

        # A third account is offered no barony there, and no county.
        self.assertTrue({self.county_pk, first, second}.isdisjoint(self.lands("staff")))
        self.assertTrue({self.county_pk, first, second}.isdisjoint(self.on_ladder("staff")))
