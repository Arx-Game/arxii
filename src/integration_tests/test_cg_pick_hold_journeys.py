"""Journeys: a pick in character creation is held for its application (#6162).

The scenario is House Katta, a family open to claim through two named slots, a pool with
one place and a counted opening at a neighboring house, and an unclaimed county with two
loose baronies in the same realm. Three applications sit in the Lineage stage of joining
Katta, each otherwise complete: Amy's and Ben's on player accounts (Amy's made first, so
it is the older) and one on a staff account. Every journey goes through the draft API
the wizard uses.

The rule the journeys check, from the owner's rulings on the issue: another application
is not offered a pick a live application holds, and saving one is refused with the line
the game already uses. A hold is live until the application is approved, denied or
withdrawn, and while its account is staff, staff have it, or its player was active
within the week. Of two live applications sharing a pick, the older keeps it.

The class keeps primary keys only and the last line of ``setUpTestData`` flushes the
idmapper, so every accessor reads its row afresh (``docs/testing/README.md``). A later
part of #6162 extends this scenario with the family and Almanach reads.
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
from world.character_creation.holds import is_live, live_drafts
from world.character_creation.models import CharacterDraft
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.roster.factories import FamilyFactory, KinSlotPoolFactory
from world.roster.services import kinship
from world.societies.factories import OrganizationFactory, VacancyFactory
from world.societies.houses.almanach import batch_unclaimed, plant_rung
from world.societies.houses.constants import TitleTier

#: The lines the game already reads when a place is gone (#6162 reuses each one).
POSITION_CLAIMED = "That position was already claimed."
OPENING_FILLED = "That opening has been filled."
HOUSE_BEING_DEFINED = "Another application is defining that house."

#: A week and a day: one day past the hold.
IDLE = timedelta(days=8)


class _Builder(FinalizationTestMixin):
    """Holds the creation content ``FinalizationTestMixin`` builds, off the test class."""


class PickHoldScenarioCase(JourneyCase):
    """House Katta and three applications joining it; see the module docstring."""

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
        katta = FamilyFactory(name="Katta", origin_realm=base.realm)
        OrganizationFactory(name="House Katta", family=katta)
        cls.slot_pks = {}
        for name in ("Kathryn", "Kael"):
            slot = kinship.create_person(name=name, family=katta)
            slot.is_appable = True
            slot.save(update_fields=["is_appable"])
            cls.slot_pks[name] = slot.pk
        cls.pool_pk = KinSlotPoolFactory(family=katta, count_remaining=1).pk
        # A counted opening at a neighboring house, offered on any path.
        ashe = FamilyFactory(name="Ashe", origin_realm=base.realm)
        cls.vacancy_pk = VacancyFactory(
            organization=OrganizationFactory(name="House Ashe", family=ashe), count_remaining=1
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
            draft.family = katta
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


class APickIsHeldForItsApplication(PickHoldScenarioCase):
    """Walkthrough rows 1, 2, 9 and 10: a pick is gone for everyone else at once."""

    def test_a_held_slot_is_refused_to_another_account(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Kathryn"])
        self.assert_refused(
            "ben", "claimed_kin_slot_id", self.slot_pks["Kathryn"], POSITION_CLAIMED
        )
        self.assertEqual(self.open_application("amy"), [])

    def test_the_last_place_in_a_pool_is_refused_to_another_account(self) -> None:
        self.pick("amy", "claimed_kin_pool_id", self.pool_pk)
        self.assert_refused("ben", "claimed_kin_pool_id", self.pool_pk, POSITION_CLAIMED)

    def test_the_last_counted_opening_is_refused_to_another_account(self) -> None:
        self.pick("amy", "selected_vacancy_id", self.vacancy_pk)
        self.assert_refused("ben", "selected_vacancy_id", self.vacancy_pk, OPENING_FILLED)

    def test_a_held_land_and_the_baronies_it_takes_are_refused(self) -> None:
        self.pick("amy", "claimed_title_id", self.county_pk)
        self.assert_refused("ben", "claimed_title_id", self.county_pk, HOUSE_BEING_DEFINED)
        for barony_pk in self.barony_pks:
            self.assert_refused("ben", "claimed_title_id", barony_pk, HOUSE_BEING_DEFINED)

    def test_a_barony_picked_first_stays_with_its_own_application(self) -> None:
        """Ruling 5: the county takes only the baronies nobody has taken."""
        first, second = self.barony_pks
        self.pick("ben", "claimed_title_id", first)
        self.pick("amy", "claimed_title_id", self.county_pk)
        # Neither has lost a land (each still has to pick a place in Katta).
        self.assertNotIn(HOUSE_BEING_DEFINED, self.open_application("ben"))
        self.assertNotIn(HOUSE_BEING_DEFINED, self.open_application("amy"))
        self.assert_refused("staff", "claimed_title_id", first, HOUSE_BEING_DEFINED)
        self.assert_refused("staff", "claimed_title_id", second, HOUSE_BEING_DEFINED)

    def test_a_new_pick_frees_the_old_one(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Kathryn"])
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Kael"])
        self.pick("ben", "claimed_kin_slot_id", self.slot_pks["Kathryn"])
        self.assert_refused("ben", "claimed_kin_slot_id", self.slot_pks["Kael"], POSITION_CLAIMED)


class AHoldEndsOrLasts(PickHoldScenarioCase):
    """Walkthrough rows 3 to 8: an idle week ends a hold; staff and a submission keep it."""

    def test_a_week_idle_frees_the_pick_and_a_return_takes_it_back(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Kathryn"])
        self.go_idle("amy")
        self.assertFalse(is_live(self.draft("amy")))

        self.assertEqual(self.open_application("amy"), [])
        self.assertTrue(is_live(self.draft("amy")))
        self.assert_refused(
            "ben", "claimed_kin_slot_id", self.slot_pks["Kathryn"], POSITION_CLAIMED
        )

    def test_a_player_back_from_a_week_away_reads_that_the_place_was_taken(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Kathryn"])
        self.go_idle("amy")
        self.pick("ben", "claimed_kin_slot_id", self.slot_pks["Kathryn"])

        self.assertEqual(self.open_application("amy"), [POSITION_CLAIMED])
        # Coming back does not take the place back: Amy stays idle until she picks again.
        self.assertFalse(is_live(self.draft("amy")))
        self.assertEqual(self.submit("amy").status_code, 400)
        self.assertEqual(self.open_application("ben"), [])

        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Kael"])
        self.assertTrue(is_live(self.draft("amy")))
        self.assertEqual(self.open_application("amy"), [])

    def test_a_submitted_application_holds_past_a_week(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Kathryn"])
        self.application("amy", ApplicationStatus.SUBMITTED)
        self.go_idle("amy")
        self.assert_refused(
            "ben", "claimed_kin_slot_id", self.slot_pks["Kathryn"], POSITION_CLAIMED
        )

    def test_a_staff_accounts_application_holds_past_a_week(self) -> None:
        self.pick("staff", "claimed_kin_slot_id", self.slot_pks["Kathryn"])
        self.go_idle("staff")
        self.assert_refused(
            "ben", "claimed_kin_slot_id", self.slot_pks["Kathryn"], POSITION_CLAIMED
        )

    def test_revisions_requested_lets_the_week_run(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Kathryn"])
        self.application("amy", ApplicationStatus.REVISIONS_REQUESTED)
        self.go_idle("amy")
        self.pick("ben", "claimed_kin_slot_id", self.slot_pks["Kathryn"])

    def test_a_denied_application_frees_its_pick(self) -> None:
        self.pick("amy", "claimed_kin_slot_id", self.slot_pks["Kathryn"])
        self.application("amy", ApplicationStatus.DENIED)
        self.pick("ben", "claimed_kin_slot_id", self.slot_pks["Kathryn"])

    def test_a_withdrawn_application_frees_its_land(self) -> None:
        self.pick("amy", "claimed_title_id", self.county_pk)
        self.application("amy", ApplicationStatus.WITHDRAWN)
        self.pick("ben", "claimed_title_id", self.county_pk)


class TwoApplicationsShareAPick(PickHoldScenarioCase):
    """Call 9: two applications that already share a pick on ship day; the older keeps it."""

    def test_the_older_application_keeps_the_pick(self) -> None:
        for who in ("amy", "ben"):
            draft = self.draft(who)
            draft.claimed_kin_slot_id = self.slot_pks["Kathryn"]
            draft.save(update_fields=["claimed_kin_slot"])

        self.assertEqual(self.open_application("amy"), [])
        self.assertEqual(self.open_application("ben"), [POSITION_CLAIMED])
        self.assertEqual(self.submit("ben").status_code, 400)
        self.assertEqual(self.submit("amy").status_code, 201)


class WhichHoldsAreLive(PickHoldScenarioCase):
    """``live_drafts`` and ``is_live`` give the same answer, and it is the rule's."""

    def test_the_queryset_and_the_single_check_agree_with_the_rule(self) -> None:
        self.go_idle("amy")
        self.go_idle("staff")
        self.application("ben", ApplicationStatus.REVISIONS_REQUESTED)
        idle_submitted = self._extra_draft("hold_cara", ApplicationStatus.SUBMITTED)
        denied = self._extra_draft("hold_dov", ApplicationStatus.DENIED)
        approved = self._extra_draft("hold_eli", ApplicationStatus.APPROVED)
        drafts = [
            self.draft("amy"),
            self.draft("ben"),
            self.draft("staff"),
            idle_submitted,
            denied,
            approved,
        ]
        # Amy is idle; Ben is sent back for revisions but active today; staff never lapse;
        # staff have Cara's however long it sits; denied and approved hold nothing.
        expected = {self.draft_pks["ben"], self.draft_pks["staff"], idle_submitted.pk}
        self.assertEqual({draft.pk for draft in drafts if is_live(draft)}, expected)
        self.assertEqual(
            set(
                live_drafts()
                .filter(pk__in=[draft.pk for draft in drafts])
                .values_list("pk", flat=True)
            ),
            expected,
        )

    def _extra_draft(self, username: str, status: str) -> CharacterDraft:
        draft = CharacterDraft.objects.create(
            account=AccountFactory(username=username),
            last_active_on=timezone.localdate() - IDLE,
        )
        DraftApplicationFactory(draft=draft, status=status)
        return draft
