"""Journeys: an approval that fails half way leaves nothing of the character behind.

Wren's player submits a character and the warden approves it. The mission their beginning
starts with has no first step yet, so the approval fails and the database takes everything
back. Hobb, who stands where new characters arrive, sees nobody new, and once staff have
written the step the same character is approved.
"""

from __future__ import annotations

from django.test import tag
from django.utils import timezone

from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.buildings.factories import BuildingKindFactory, PropertyGrantProfileFactory
from world.buildings.models import BuildingSizeTier
from world.character_creation.constants import ApplicationStatus
from world.character_creation.factories import OriginTemplateFactory
from world.character_creation.models import CharacterDraft, DraftApplication
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.models import CharacterSheet
from world.gm.factories import GMProfileFactory, GMTableFactory, seed_default_gm_level_caps
from world.mechanics.meters.publication import ensure_defaults
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.roster.constants import COMMONER_KIND_NAME
from world.roster.factories import FamilyFactory, FamilyKindFactory, KinSlotPoolFactory
from world.roster.models import Family, Kinsperson, ParentageEdge
from world.roster.models.choices import RosterType
from world.roster.seeds import ensure_rosters
from world.roster.services import kinship
from world.societies.factories import (
    OrganizationFactory,
    OrganizationTypeFactory,
    VacancyFactory,
)
from world.societies.houses.factories import HouseTemplateFactory
from world.societies.houses.services import house_for_family
from world.societies.membership_services import ensure_default_rank_ladder
from world.societies.models import CrewSlot, OrganizationMembership
from world.societies.turf_services import apply_turf_push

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
        refused = self._staff_step(application_id, "approve")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertIn("has no first step", str(refused.json()))
        self.assertFalse(CharacterSheet.objects.filter(character__db_key=name).exists())
        self.assertNotIn(name, self.telnet(self.hobb, "look"))

        MissionNodeFactory(template=self.mission, is_entry=True)
        response = self._staff_step(application_id, "approve")
        self.assertEqual(response.status_code, 200, response.content)
        application = DraftApplication.objects.get(pk=application_id)
        self.assertEqual(application.status, ApplicationStatus.APPROVED)
        # One character, and out of the room until their player first enters the game.
        self.assertEqual(CharacterSheet.objects.filter(character__db_key=name).count(), 1)
        self.assertNotIn(name, [each.key for each in self.hall.contents])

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

    def _approval_fails_late_then_succeeds(self, application_id: int) -> CharacterSheet:
        """The character is all but made when the approval fails: there is no active roster
        to move them to. Staff put it back and approve again."""
        MissionNodeFactory(template=self.mission, is_entry=True)
        self.take_away_roster(RosterType.ACTIVE)
        self.assertEqual(self._staff_step(application_id, "approve").status_code, 500)
        self.assertNotIn("Wren", self.telnet(self.hobb, "look"))
        ensure_rosters()
        response = self._staff_step(application_id, "approve")
        self.assertEqual(response.status_code, 200, response.content)
        return CharacterSheet.objects.get(character__db_key__startswith="Wren")

    def _claiming_draft(self, **seat) -> CharacterDraft:
        family = FamilyFactory(name="Marrow", origin_realm=self.realm)
        template = OriginTemplateFactory(
            beginning=self.beginnings, allows_name_family=False, allows_claim_family=True
        )
        template.claimable_kinds.add(family.kind)
        draft = self._create_base_draft(first_name="Wren")
        draft.selected_origin_template = template
        draft.family = family
        for name, value in seat.items():
            setattr(draft, name, value)
        draft.draft_data.pop("tarot_card_name", None)
        draft.save()
        return draft

    @tag("regression")
    def test_the_street_shows_no_door_to_a_house_that_was_not_granted(self) -> None:
        """Regression for a failed approval: the door of the granted house stayed in the
        street, and the next approval added a second one beside it."""
        ward = AreaFactory(level=AreaLevel.WARD, realm=self.realm)
        street = self.make_room("Candle Street")
        RoomProfileFactory(
            objectdb=street,
            area=ward,
            is_outdoor=True,
            is_public=True,
            published_at=timezone.now(),
        )
        walker = self.make_player("Sella", room=street)
        BuildingSizeTier.objects.get_or_create(tier=1, defaults={"space_budget": 50})
        self.beginnings.property_grant_profile = PropertyGrantProfileFactory(
            ward_area=ward, building_kind=BuildingKindFactory(name="Narrowhouse")
        )
        self.beginnings.save()
        MissionNodeFactory(template=self.mission, is_entry=True)
        application_id = self._in_review(self._create_base_draft(first_name="Wren"))
        self.take_away_roster(RosterType.ACTIVE)

        self.assertEqual(self._staff_step(application_id, "approve").status_code, 500)
        self.assertNotIn("Narrowhouse", self.telnet(walker, "look"))

        ensure_rosters()
        response = self._staff_step(application_id, "approve")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.telnet(walker, "look").count("Narrowhouse"), 1)

    @tag("regression")
    def test_a_crew_takes_its_corner_when_approved_the_second_time(self) -> None:
        """Regression for a failed approval: the corner stayed claimed by the crew that was
        taken back, so no later approval could claim it."""
        city = AreaFactory(level=AreaLevel.BARONY, realm=self.realm)
        neighborhood = AreaFactory(level=AreaLevel.NEIGHBORHOOD, parent=city)
        gang = OrganizationFactory(name="Ashfingers")
        ensure_default_rank_ladder(gang)
        apply_turf_push(gang, neighborhood, 60)
        slot = CrewSlot.objects.create(gang=gang, name="The Saltside corner")
        slot.rooms.add(RoomProfileFactory(area=neighborhood, is_outdoor=True))
        template = HouseTemplateFactory(
            name="A Crew",
            realm=self.realm,
            kind=FamilyKindFactory(name="Crime"),
            org_type=OrganizationTypeFactory(name="crew"),
            founds_a_crew=True,
        )
        draft = self._create_base_draft(
            first_name="Wren", new_family_name="Saltsiders", crew_slot_id=slot.pk
        )
        draft.selected_origin_template = OriginTemplateFactory(
            beginning=self.beginnings, family_templates=[template]
        )
        draft.draft_data.pop("tarot_card_name", None)
        draft.save()

        self._approval_fails_late_then_succeeds(self._in_review(draft))

        crew = house_for_family(Family.objects.get(name="Saltsiders"))
        self.assertEqual(CrewSlot.objects.get(pk=slot.pk).claimed_by, crew)

    @tag("regression")
    def test_the_last_opening_is_still_theirs_the_second_time(self) -> None:
        """Regression for a failed approval: the opening stayed filled, so the character was
        approved without the place their player chose."""
        family_org = OrganizationFactory(name="The Marrow House")
        draft = self._claiming_draft()
        family_org.family = draft.family
        family_org.save()
        pool = KinSlotPoolFactory(family=draft.family, count_remaining=1)
        vacancy = VacancyFactory(
            organization=family_org, name="The niece", kin_pool=pool, count_remaining=1
        )
        draft.selected_vacancy = vacancy
        draft.save()

        sheet = self._approval_fails_late_then_succeeds(self._in_review(draft))

        membership = OrganizationMembership.objects.get(persona__character_sheet=sheet)
        self.assertEqual(membership.vacancy, vacancy)

    @tag("regression")
    def test_the_chosen_place_in_the_family_is_still_theirs_the_second_time(self) -> None:
        """Regression for a failed approval: the place stayed claimed, so the character was
        approved outside the place their player chose."""
        draft = self._claiming_draft()
        place = kinship.create_person(name="Kathryn", family=draft.family)
        place.is_appable = True
        place.save(update_fields=["is_appable"])
        draft.claimed_kin_slot = place
        draft.save()

        sheet = self._approval_fails_late_then_succeeds(self._in_review(draft))

        self.assertEqual(Kinsperson.objects.get(sheet=sheet), place)

    @tag("regression")
    def test_the_last_place_of_a_pool_is_still_theirs_the_second_time(self) -> None:
        """Regression for a failed approval: the pool stayed empty, so the character was
        approved without one of its places."""
        draft = self._claiming_draft()
        parent = kinship.create_person(name="Alarysa", family=draft.family)
        pool = KinSlotPoolFactory(family=draft.family, count_remaining=1)
        pool.parents.add(parent)
        draft.claimed_kin_pool = pool
        draft.save()

        sheet = self._approval_fails_late_then_succeeds(self._in_review(draft))

        node = Kinsperson.objects.get(sheet=sheet)
        self.assertEqual(
            [edge.parent for edge in ParentageEdge.objects.filter(child=node)], [parent]
        )

    @tag("regression")
    def test_a_game_master_can_finish_the_character_the_second_time(self) -> None:
        """Regression for a failed creation by a game master: the draft kept the family that
        was taken back, so the character could not be finished."""
        gm = GMProfileFactory()
        seed_default_gm_level_caps()
        table = GMTableFactory(gm=gm)
        template = HouseTemplateFactory(
            name="Household",
            realm=self.realm,
            kind=FamilyKindFactory(name=COMMONER_KIND_NAME),
            org_type=OrganizationTypeFactory(name="commoner_family"),
        )
        draft = self._create_base_draft(first_name="Wren", new_family_name="Cisternwright")
        draft.account = gm.account
        draft.selected_origin_template = OriginTemplateFactory(
            beginning=self.beginnings, family_templates=[template]
        )
        draft.draft_data.pop("tarot_card_name", None)
        draft.save()
        client = self.api(gm.account)
        url = f"{CREATION}/drafts/{draft.pk}/finalize-gm/"
        body = {"target_table": table.pk, "story_title": "The Grand Design"}
        self.take_away_roster(RosterType.AVAILABLE)

        self.assertEqual(client.post(url, body, format="json").status_code, 500)
        self.assertFalse(CharacterSheet.objects.filter(character__db_key__startswith="Wren"))

        ensure_rosters()
        response = client.post(url, body, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        sheet = CharacterSheet.objects.get(character__db_key="Wren Cisternwright")
        self.assertEqual(sheet.family, Family.objects.get(name="Cisternwright"))
