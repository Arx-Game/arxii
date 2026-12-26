"""Journeys for a request that names somebody else's character (#5690).

Ysmay and Hobb are two players. Each journey sends a request over the REST API as the one
whose character it is not, reads the refusal, and then sends the same request as the right
player, so a check that refuses everybody fails here too.
"""

from __future__ import annotations

from django.test import tag
from evennia.objects.models import ObjectDB
from rest_framework.response import Response

from commands import pending_actions
from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointPool
from world.areas.factories import AreaFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.estates.constants import BequestKind
from world.estates.models import Bequest, Will, WillExecutor
from world.estates.services import open_settlement
from world.justice.constants import ADVOCACY_CHECK_TYPE_NAME, CaseStatus, Verdict
from world.justice.models import JusticeCase
from world.missions.factories import MissionNodeFactory
from world.npc_services.constants import OfferKind, SummonsStatus
from world.npc_services.factories import MissionOfferDetailsFactory, NPCServiceOfferFactory
from world.npc_services.models import OfferSummons
from world.npc_services.summons import create_summons
from world.roster.constants import NPCLoanStatus
from world.roster.factories import NPCLoanFactory, RosterTenureFactory
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.societies.factories import LegendEntryFactory, SocietyFactory
from world.societies.models import LegendSpread
from world.traits.factories import CheckOutcomeFactory


@tag("regression")
class OnlyYourOwnCharacter(JourneyCase):
    """Hobb's player asks for things that are Ysmay's, and Ysmay's player asks for them too."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Long Gallery")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.as_ysmay = self.api(self.account_of(self.ysmay))
        self.as_hobb = self.api(self.account_of(self.hobb))

    @staticmethod
    def face(character: ObjectDB) -> int:
        """The pk of the character's own persona."""
        return character.sheet_data.primary_persona.pk

    def will_of(self, character: ObjectDB) -> Will:
        return Will.objects.create(character_sheet=character.sheet_data)

    def assert_answered_as_missing(self, response: Response, field: str, named: int) -> None:
        """The request was refused as if what ``field`` names were not there."""
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(list(response.json()), [field])
        self.assertRegex(response.json()[field][0], r"^That [a-z ]+ was not found\.$")
        self.assertNotIn(str(named), response.json()[field][0])

    # -- wills ------------------------------------------------------------------

    def test_a_will_is_written_by_the_characters_own_player(self) -> None:
        """Regression for #5690."""
        url = "/api/estates/wills/"
        body = {"character_sheet": self.ysmay.pk, "testament_text": "All to the crows."}

        self.assert_answered_as_missing(
            self.as_hobb.post(url, body, format="json"), "character_sheet", self.ysmay.pk
        )
        self.assertFalse(Will.objects.filter(character_sheet=self.ysmay.sheet_data).exists())

        written = self.as_ysmay.post(url, body, format="json")
        self.assertEqual(written.status_code, 201, written.content)

        # Hobb is told the same once she has a will. Ysmay is told she already wrote one.
        self.assert_answered_as_missing(
            self.as_hobb.post(url, body, format="json"), "character_sheet", self.ysmay.pk
        )
        again = self.as_ysmay.post(url, body, format="json")
        self.assertEqual(again.json(), {"character_sheet": ["This field must be unique."]})

    def test_an_executor_is_named_by_the_characters_own_player(self) -> None:
        """Regression for #5690."""
        will = self.will_of(self.ysmay)
        url = "/api/estates/executors/"
        body = {"will": will.pk, "persona": self.face(self.hobb)}

        self.assert_answered_as_missing(
            self.as_hobb.post(url, body, format="json"), "will", will.pk
        )
        self.assertFalse(WillExecutor.objects.filter(will=will).exists())

        named = self.as_ysmay.post(url, body, format="json")
        self.assertEqual(named.status_code, 201, named.content)

        # Hobb is told the same once he is her executor. Ysmay is told she already named him.
        self.assert_answered_as_missing(
            self.as_hobb.post(url, body, format="json"), "will", will.pk
        )
        again = self.as_ysmay.post(url, body, format="json")
        self.assertEqual(again.status_code, 400, again.content)
        self.assertIn("non_field_errors", again.json())

    def test_a_bequest_is_made_by_the_characters_own_player(self) -> None:
        """Regression for #5690."""
        will = self.will_of(self.ysmay)
        url = "/api/estates/bequests/"
        body = {
            "will": will.pk,
            "kind": BequestKind.ALL_COIN,
            "recipient_persona": self.face(self.hobb),
        }

        self.assert_answered_as_missing(
            self.as_hobb.post(url, body, format="json"), "will", will.pk
        )
        self.assertFalse(Bequest.objects.filter(will=will).exists())

        made = self.as_ysmay.post(url, body, format="json")
        self.assertEqual(made.status_code, 201, made.content)

    def test_a_saved_row_stays_with_its_own_will(self) -> None:
        """Regression for #5690. Hobb's player edits Hobb's rows. An edit that names Ysmay is
        refused, and one that names another character of the same player moves nothing."""
        hers = self.will_of(self.ysmay)
        his = self.will_of(self.hobb)
        bequest = Bequest.objects.create(
            will=his, kind=BequestKind.ALL_COIN, recipient_persona_id=self.face(self.hobb)
        )
        executor = WillExecutor.objects.create(will=his, persona_id=self.face(self.hobb))
        his_player = self.hobb.sheet_data.roster_entry.current_tenure.player_data
        his_other, unwilled = (
            RosterTenureFactory(player_data=his_player, end_date=None).roster_entry.character_sheet
            for _ in range(2)
        )
        others = Will.objects.create(character_sheet=his_other)
        isolde = self.make_player("Isolde", room=self.room)

        for url, field, not_his, also_his in (
            (f"/api/estates/bequests/{bequest.pk}/", "will", hers.pk, others.pk),
            (f"/api/estates/executors/{executor.pk}/", "will", hers.pk, others.pk),
            (f"/api/estates/wills/{his.pk}/", "character_sheet", isolde.pk, unwilled.pk),
        ):
            with self.subTest(url=url):
                self.assert_answered_as_missing(
                    self.as_hobb.patch(url, {field: not_his}, format="json"), field, not_his
                )
                kept = self.as_hobb.patch(url, {field: also_his}, format="json")
                self.assertEqual(kept.status_code, 200, kept.content)
        self.assertEqual(Bequest.objects.values_list("will_id", flat=True).get(), his.pk)
        self.assertEqual(WillExecutor.objects.values_list("will_id", flat=True).get(), his.pk)
        self.assertEqual(
            Will.objects.values_list("character_sheet_id", flat=True).get(pk=his.pk), self.hobb.pk
        )

    def test_a_sealed_will_keeps_its_rows(self) -> None:
        """Regression for #5690. Once an estate is being settled its will takes no edit, and
        nothing can be removed from it either."""
        his = self.will_of(self.hobb)
        bequest = Bequest.objects.create(
            will=his, kind=BequestKind.ALL_COIN, recipient_persona_id=self.face(self.ysmay)
        )
        executor = WillExecutor.objects.create(will=his, persona_id=self.face(self.ysmay))
        spare = WillExecutor.objects.create(will=his, persona_id=self.face(self.hobb))
        self.assertEqual(
            self.as_hobb.delete(f"/api/estates/executors/{spare.pk}/").status_code, 204
        )

        open_settlement(self.hobb.sheet_data)
        for url in (
            f"/api/estates/bequests/{bequest.pk}/",
            f"/api/estates/executors/{executor.pk}/",
            f"/api/estates/wills/{his.pk}/",
        ):
            with self.subTest(url=url):
                refused = self.as_hobb.delete(url)
                self.assertEqual(refused.status_code, 400, refused.content)
                self.assertEqual(
                    refused.json(), ["That will is sealed; its estate is being settled."]
                )
        self.assertTrue(Bequest.objects.filter(pk=bequest.pk).exists())
        self.assertTrue(WillExecutor.objects.filter(pk=executor.pk).exists())

    def test_a_borrower_keeps_the_will_they_wrote(self) -> None:
        """Regression for #5690. Captain Vael is lent to Hobb's player, who wrote his will and
        was then told that there is no such will."""
        vael = self.make_player("Captain Vael", room=self.room)
        loan = NPCLoanFactory(
            roster_entry=vael.sheet_data.roster_entry,
            borrower=self.account_of(self.hobb),
            status=NPCLoanStatus.ACTIVE,
        )
        url = "/api/estates/wills/"
        written = self.as_hobb.post(
            url, {"character_sheet": vael.pk, "testament_text": "All to the crew."}, format="json"
        )
        self.assertEqual(written.status_code, 201, written.content)

        listed = self.as_hobb.get(url).json()["results"]
        self.assertEqual([will["character_sheet"] for will in listed], [vael.pk])
        his = f"{url}{written.json()['id']}/"
        edited = self.as_hobb.patch(his, {"testament_text": "All to the sea."}, format="json")
        self.assertEqual(edited.status_code, 200, edited.content)

        # The loan ends, and the will is the holder's alone again.
        loan.status = NPCLoanStatus.ENDED
        loan.save()
        self.assertEqual(self.as_hobb.get(url).json()["results"], [])
        self.assertEqual(self.as_hobb.delete(his).status_code, 404)
        self.assertEqual(self.api(self.account_of(vael)).delete(his).status_code, 204)

    # -- a summons --------------------------------------------------------------

    def test_a_summons_is_answered_by_the_character_it_was_sent_to(self) -> None:
        """Regression for #5690."""
        offer = NPCServiceOfferFactory(kind=OfferKind.MISSION)
        details = MissionOfferDetailsFactory(offer=offer)
        MissionNodeFactory(template=details.mission_template, is_entry=True)
        summons = create_summons(offer, self.ysmay.sheet_data.primary_persona)
        url = f"/api/npc-services/summons/{summons.pk}/respond/"
        stored = OfferSummons.objects.filter(pk=summons.pk).values_list("status", flat=True)

        for accept in (False, True):
            with self.subTest(accept=accept):
                refused = self.as_hobb.post(
                    url, {"accept": accept, "acknowledge_risk": True}, format="json"
                )
                self.assertEqual(refused.status_code, 404, refused.content)
                self.assertEqual(refused.json(), {"detail": "That summons was not found."})
                self.assertEqual(stored.get(), SummonsStatus.PENDING)

        answered = self.as_ysmay.post(url, {"accept": False}, format="json")
        self.assertEqual(answered.status_code, 200, answered.content)
        self.assertEqual(answered.json()["message"], "You decline the summons.")
        self.assertEqual(stored.get(), SummonsStatus.DECLINED)

    # -- a trial ------------------------------------------------------------------

    def test_a_trial_hears_only_the_accused(self) -> None:
        """Regression for #5690. Hobb never agreed to speak at Ysmay's trial."""
        CheckTypeFactory(name=ADVOCACY_CHECK_TYPE_NAME)
        # One speaker's roll falls short of this case and two speakers' rolls win it.
        case = JusticeCase.objects.create(
            persona=self.ysmay.sheet_data.primary_persona,
            area=AreaFactory(),
            society=SocietyFactory(),
            prosecution_weight=20,
        )
        with force_every_check_outcome(CheckOutcomeFactory(name="Well argued", success_level=2)):
            heard = self.as_ysmay.post(
                "/api/justice/cases/trial/",
                {"case": case.pk, "helpers": [self.face(self.hobb)]},
                format="json",
            )
        self.assertEqual(heard.status_code, 200, heard.content)
        self.assertNotEqual(heard.json()["verdict"], Verdict.ACQUITTED)
        self.assertEqual(
            JusticeCase.objects.values_list("status", flat=True).get(pk=case.pk), CaseStatus.TRIED
        )

    # -- a tale -------------------------------------------------------------------

    def test_a_tale_is_told_by_the_characters_own_player(self) -> None:
        """Regression for #5690. Hobb is in the scene and Ysmay is not."""
        scene = SceneFactory(room=self.room, participants=[self.account_of(self.hobb)])
        deed = LegendEntryFactory(persona=self.ysmay.sheet_data.primary_persona, base_value=50)
        pool = ActionPointPool.get_or_create_for_character(self.ysmay)
        pool.current = 200
        pool.save()
        # Her player acts from the web with nobody logged in as her.
        account = self.account_of(self.ysmay)
        self.ysmay.db_account = None
        self.ysmay.save()

        def tell() -> dict:
            told = self.api(account).post(
                f"/api/actions/characters/{self.ysmay.pk}/dispatch/",
                {
                    "ref": {"backend": "scene_adaptive", "registry_key": "spread_tale"},
                    "kwargs": {
                        "scene_id": scene.pk,
                        "deed_id": deed.pk,
                        "requester_account_id": self.account_of(self.hobb).pk,
                    },
                },
                format="json",
            )
            self.assertEqual(told.status_code, 200, told.content)
            # The next try is not held back by the wait between acts in a scene.
            pending_actions._LAST_ACTED.pop(self.ysmay.pk, None)
            return told.json()

        self.assertEqual(tell()["message"], "You are not a participant in this scene.")
        self.assertFalse(LegendSpread.objects.filter(legend_entry=deed).exists())

        # She joins the scene, and tells it as herself.
        SceneParticipationFactory(scene=scene, account=account)
        with force_every_check_outcome(CheckOutcomeFactory(name="Told well", success_level=2)):
            self.assertEqual(tell()["message"], f"You spread the tale of {deed.title}.")
        self.assertTrue(LegendSpread.objects.filter(legend_entry=deed).exists())
