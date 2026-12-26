"""Who may change a submitted draft, a resting covenant and a summons (#5034)."""

from __future__ import annotations

from django.test import tag
from django.utils import timezone

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_creation.constants import ApplicationStatus, StartingAreaAccessLevel
from world.character_creation.factories import (
    BeginningsFactory,
    CharacterDraftFactory,
    DraftApplicationFactory,
    StartingAreaFactory,
)
from world.covenants.constants import BattleBinding, CovenantType
from world.covenants.exceptions import NotACovenantMemberError
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.gm.factories import GMProfileFactory
from world.magic.constants import ReferenceKind
from world.magic.factories import BattleCovenantRiseRitualFactory, RitualOfTheDuranceFactory
from world.missions.factories import MissionNodeFactory
from world.npc_services.constants import OfferKind, ReactionMetric, SummonsStatus
from world.npc_services.factories import (
    MissionOfferDetailsFactory,
    NPCRoleFactory,
    NPCServiceOfferFactory,
)
from world.npc_services.models import NPCReactionLine, OfferSummons
from world.npc_services.summons import create_summons
from world.progression.exceptions import AdvancementRequirementsNotMet
from world.species.factories import SpeciesFactory


class ADraftUnderReview(JourneyCase):
    """Ysmay's player submits a character and then tries to change it."""

    def setUp(self) -> None:
        super().setUp()
        self.player = AccountFactory(username="ysmays_player")
        self.area = StartingAreaFactory()
        self.beginning = BeginningsFactory(starting_area=self.area)
        self.species = SpeciesFactory()
        self.beginning.allowed_species.add(self.species)
        self.draft = CharacterDraftFactory(
            account=self.player,
            selected_area=self.area,
            selected_beginnings=self.beginning,
            draft_data={"first_name": "Ysmay"},
        )
        self.url = f"/api/character-creation/drafts/{self.draft.pk}/"

    def _rename(self, name: str):
        body = {"draft_data": {"first_name": name}}
        return self.api(self.player).patch(self.url, body, format="json")

    @tag("regression")
    def test_a_submitted_draft_waits_until_it_is_taken_back(self) -> None:
        """Regression for #5034. A submitted draft could still be edited."""
        DraftApplicationFactory(draft=self.draft, status=ApplicationStatus.SUBMITTED)
        refused = self._rename("Mallory")
        self.assertEqual(refused.status_code, 403, refused.content)
        self.assertIn("Un-submit it on the Review page", refused.json()["detail"])
        read = self.api(self.player).get(self.url)
        self.assertEqual(read.json()["draft_data"]["first_name"], "Ysmay")

        taken_back = self.api(self.player).post(f"{self.url}unsubmit/")
        self.assertEqual(taken_back.status_code, 200, taken_back.content)
        saved = self._rename("Ysolde")
        self.assertEqual(saved.status_code, 200, saved.content)
        self.assertEqual(saved.json()["draft_data"]["first_name"], "Ysolde")

    @tag("regression")
    def test_a_draft_takes_only_the_origins_open_to_its_player(self) -> None:
        """Regression for #5034. The area, beginning and species were saved unchecked."""
        staff_area = StartingAreaFactory(access_level=StartingAreaAccessLevel.STAFF_ONLY)
        retired = BeginningsFactory(starting_area=self.area, is_active=False)
        foreign = SpeciesFactory()
        for field, choice in (
            ("selected_area_id", staff_area),
            ("selected_beginnings_id", retired),
            ("selected_species_id", foreign),
        ):
            with self.subTest(field=field):
                refused = self.api(self.player).patch(self.url, {field: choice.pk}, format="json")
                self.assertEqual(refused.status_code, 400, refused.content)
                self.assertIn(field, refused.json())
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.selected_area, self.area)
        self.assertEqual(self.draft.selected_beginnings, self.beginning)
        self.assertIsNone(self.draft.selected_species)

        chosen = self.api(self.player).patch(
            self.url, {"selected_species_id": self.species.pk}, format="json"
        )
        self.assertEqual(chosen.status_code, 200, chosen.content)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.selected_species, self.species)


class ARestingBattleCovenant(JourneyCase):
    """The Lantern Guard rests. Ysmay belongs to it, Hobb left it and Tomas never joined."""

    def setUp(self) -> None:
        super().setUp()
        hall = self.make_room("The Hall")
        self.ysmay, self.hobb, self.tomas, self.brenna = (
            self.make_player(name, room=hall) for name in ("Ysmay", "Hobb", "Tomas", "Brenna")
        )
        role = CovenantRoleFactory(covenant_type=CovenantType.BATTLE)
        self.guard = CovenantFactory(
            covenant_type=CovenantType.BATTLE,
            battle_binding=BattleBinding.STANDING,
            is_dormant=True,
        )
        for hero, left_at in ((self.ysmay, None), (self.hobb, timezone.now())):
            CharacterCovenantRoleFactory(
                character_sheet=hero.sheet_data,
                covenant=self.guard,
                covenant_role=role,
                left_at=left_at,
            )
        self.rite = BattleCovenantRiseRitualFactory()

    def _gather_the_rite(self, caller) -> int:
        """The caller drafts the rite of the banners and Brenna joins it."""
        return self._gather(
            caller,
            ritual_id=self.rite.pk,
            session_references=[{"kind": ReferenceKind.COVENANT, "ref_covenant_id": self.guard.pk}],
        )

    def _gather(self, caller, **rite) -> int:
        sessions = "/api/magic/rituals/sessions/"
        drafted = self.api(self.account_of(caller)).post(
            sessions, {"invitee_ids": [self.brenna.sheet_data.pk], **rite}, format="json"
        )
        self.assertEqual(drafted.status_code, 201, drafted.content)
        session = drafted.json()["id"]
        joined = self.api(self.account_of(self.brenna)).post(
            f"{sessions}{session}/accept/", {}, format="json"
        )
        self.assertEqual(joined.status_code, 200, joined.content)
        return session

    def _call_the_banners(self, caller):
        """The caller gathers the rite and performs it."""
        fired = self._fire(caller, self._gather_the_rite(caller))
        self.guard.refresh_from_db()
        return fired

    def _fire(self, caller, session: int):
        return self.api(self.account_of(caller)).post(
            f"/api/magic/rituals/sessions/{session}/fire/", {}, format="json"
        )

    @tag("regression")
    def test_only_a_member_calls_the_banners(self) -> None:
        """Regression for #5034. Anybody could call a resting covenant back into service."""
        for outsider in (self.tomas, self.hobb):
            with self.subTest(caller=outsider.db_key):
                refused = self._call_the_banners(outsider)
                self.assertEqual(refused.status_code, 400, refused.content)
                self.assertTrue(self.guard.is_dormant)
        corvin = self.make_player("Corvin", room=self.tomas.location)
        told = self.telnet(corvin, f"ritual fire {self._gather_the_rite(corvin)}")
        self.assertIn(NotACovenantMemberError.user_message, told)
        self.guard.refresh_from_db()
        self.assertTrue(self.guard.is_dormant)

        called = self._call_the_banners(self.ysmay)
        self.assertEqual(called.status_code, 200, called.content)
        self.assertFalse(self.guard.is_dormant)

    @tag("regression")
    def test_a_durance_that_cannot_advance_says_why(self) -> None:
        """Regression for #5034. The Fire button answered a refused Durance with a server error."""
        durance = self._gather(self.ysmay, ritual_id=RitualOfTheDuranceFactory().pk)
        refused = self._fire(self.ysmay, durance)
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json()["detail"], AdvancementRequirementsNotMet.user_message)


class ASummonsAndTheReactionLines(JourneyCase):
    """Ravenna sends a summons. Corvin is another GM, and the warden is staff."""

    def setUp(self) -> None:
        super().setUp()
        self.ravenna = GMProfileFactory()
        self.corvin = GMProfileFactory()
        self.warden = AccountFactory(username="lines_warden", is_staff=True)
        offer = NPCServiceOfferFactory(kind=OfferKind.MISSION)
        details = MissionOfferDetailsFactory(offer=offer)
        MissionNodeFactory(template=details.mission_template, is_entry=True)
        hall = self.make_room("The Hall")
        self.ysmay, self.tomas = (self.make_player(name, room=hall) for name in ("Ysmay", "Tomas"))
        self.summons = create_summons(
            offer,
            self.ysmay.sheet_data.primary_persona,
            message="Come at once.",
            created_by=self.ravenna,
        )
        self.line = NPCReactionLine.objects.create(
            role=NPCRoleFactory(), metric=ReactionMetric.ALLURE, band_floor=0, template="A nod."
        )

    @tag("regression")
    def test_a_summons_is_changed_by_the_gm_who_sent_it(self) -> None:
        """Regression for #5034. Any GM could rewrite or remove another GM's summons."""
        url = f"/api/npc-services/summons/{self.summons.pk}/"
        body = {"message": "Come tonight."}
        edited = self.api(self.corvin.account).patch(url, body, format="json")
        self.assertEqual(edited.status_code, 403, edited.content)
        deleted = self.api(self.corvin.account).delete(url)
        self.assertEqual(deleted.status_code, 403, deleted.content)
        read = self.api(self.ravenna.account).get(url)
        self.assertEqual(read.json()["message"], "Come at once.")

        own = self.api(self.ravenna.account).patch(url, body, format="json")
        self.assertEqual(own.status_code, 200, own.content)
        self.assertEqual(own.json()["message"], "Come tonight.")
        removed = self.api(self.warden).delete(url)
        self.assertEqual(removed.status_code, 204, removed.content)
        self.assertFalse(OfferSummons.objects.filter(pk=self.summons.pk).exists())

    @tag("regression")
    def test_a_summons_is_answered_by_the_one_it_is_for(self) -> None:
        """Regression for #5034. The web never asked whom a summons was for."""

        def decline(hero):
            return self.api(self.account_of(hero)).post(
                f"/api/npc-services/summons/{self.summons.pk}/respond/",
                {"accept": False},
                format="json",
            )

        refused = decline(self.tomas)
        self.assertEqual(refused.status_code, 404, refused.content)
        self.summons.refresh_from_db()
        self.assertEqual(self.summons.status, SummonsStatus.PENDING)
        answered = decline(self.ysmay)
        self.assertEqual(answered.status_code, 200, answered.content)
        self.assertTrue(answered.json()["success"], answered.content)
        self.summons.refresh_from_db()
        self.assertEqual(self.summons.status, SummonsStatus.DECLINED)

    @tag("regression")
    def test_reaction_lines_are_written_by_staff(self) -> None:
        """Regression for #5034. Any GM could rewrite the lines every NPC speaks."""
        url = f"/api/npc-services/reaction-lines/{self.line.pk}/"
        body = {"template": "A bow."}
        refused = self.api(self.ravenna.account).patch(url, body, format="json")
        self.assertEqual(refused.status_code, 403, refused.content)
        self.line.refresh_from_db()
        self.assertEqual(self.line.template, "A nod.")
        written = self.api(self.warden).patch(url, body, format="json")
        self.assertEqual(written.status_code, 200, written.content)
        self.assertEqual(written.json()["template"], "A bow.")
