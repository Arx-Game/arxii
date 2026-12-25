"""Journeys: an approval that fails half way leaves nothing of the character behind.

Wren's player submits a character and the warden approves it. The mission their beginning
starts with has no first step yet, so the approval fails and the database takes everything
back. Hobb, who stands where new characters arrive, sees nobody new, and once staff have
written the step the same character is approved.
"""

from __future__ import annotations

from django.test import tag

from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.character_creation.constants import ApplicationStatus
from world.character_creation.factories import OriginTemplateFactory
from world.character_creation.models import CharacterDraft, DraftApplication
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.models import CharacterSheet
from world.mechanics.meters.publication import ensure_defaults
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.roster.constants import COMMONER_KIND_NAME
from world.roster.factories import FamilyKindFactory
from world.roster.models import Family
from world.societies.factories import OrganizationTypeFactory
from world.societies.houses.factories import HouseTemplateFactory

CREATION = "/api/character-creation"


class AnApprovalThatFails(FinalizationTestMixin, JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        ensure_defaults()  # a game that already has characters has published its meters
        self._setup_finalization_base(self, prefix="Fail", height_min=700, height_max=800)
        self.hall = self.make_room("Arrival Hall")
        self.hobb = self.make_player("Hobb", room=self.hall)
        self.area.default_starting_room = RoomProfileFactory(objectdb=self.hall)
        self.area.save()
        self.mission = MissionTemplateFactory(name="First steps")
        self.beginnings.prelude_mission = self.mission
        self.beginnings.save()
        self.account = AccountFactory(username="wrens_player")
        self.wren = self.api(self.account)
        self.staff = self.api(AccountFactory(username="warden", is_staff=True))

    def _in_review(self, draft: CharacterDraft) -> int:
        response = self.wren.post(f"{CREATION}/drafts/{draft.pk}/submit/", {}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        application_id = response.json()["id"]
        self.assertEqual(self._staff_step(application_id, "claim").status_code, 200)
        return application_id

    def _staff_step(self, application_id: int, step: str):
        return self.staff.post(f"{CREATION}/applications/{application_id}/{step}/", format="json")

    def _assert_fails_then_succeeds(self, application_id: int, name: str) -> None:
        self.assertEqual(self._staff_step(application_id, "approve").status_code, 500)
        self.assertFalse(CharacterSheet.objects.filter(character__db_key=name).exists())
        self.assertNotIn(name, self.telnet(self.hobb, "look"))

        MissionNodeFactory(template=self.mission, is_entry=True)
        response = self._staff_step(application_id, "approve")
        self.assertEqual(response.status_code, 200, response.content)
        application = DraftApplication.objects.get(pk=application_id)
        self.assertEqual(application.status, ApplicationStatus.APPROVED)
        self.assertEqual([each.key for each in self.hall.contents].count(name), 1)

    @tag("regression")
    def test_nobody_sees_the_character_that_was_not_made(self) -> None:
        """Regression for a failed approval: the character stayed in the room for everybody."""
        application_id = self._in_review(self._create_base_draft(first_name="Wren"))
        self._assert_fails_then_succeeds(application_id, "Wren Fatui")

    @tag("regression")
    def test_a_character_with_a_new_family_is_approved_the_second_time(self) -> None:
        """Regression for a failed approval: the draft kept the family that was taken back, so
        the character could not be approved until the server was started again."""
        template = HouseTemplateFactory(
            name="Household",
            realm=self.realm,
            kind=FamilyKindFactory(name=COMMONER_KIND_NAME),
            org_type=OrganizationTypeFactory(name="commoner_family"),
        )
        draft = self._create_base_draft(first_name="Wren", new_family_name="Cisternwright")
        draft.selected_origin_template = OriginTemplateFactory(
            beginning=self.beginnings, family_templates=[template]
        )
        draft.draft_data.pop("tarot_card_name", None)
        draft.save()
        application_id = self._in_review(draft)
        self._assert_fails_then_succeeds(application_id, "Wren Cisternwright")
        sheet = CharacterSheet.objects.get(character__db_key="Wren Cisternwright")
        self.assertEqual(sheet.family, Family.objects.get(name="Cisternwright"))
