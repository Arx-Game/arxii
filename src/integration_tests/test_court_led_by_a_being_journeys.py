"""Journeys for a Court led by a worshipped being's avatar (#4439).

The owner's rulings (2026-12-10): a Court master must be a PC or an NPC with an in-game
presence, "something that can manifest". A being qualifies through its avatar sheet, and
the avatar sheet is the master. Beyond that the master only has to be powerful enough,
which the induction gulf already enforces. A Chosen may serve her own patron's Court, and
"I'm always in favor of stacking and double-dipping".

- Staff seat a being's avatar as a Court master in the admin. An avatar at primary class
  level 11 saves. One at level 3 is power tier 1, so no servant could ever be sworn in
  and the page refuses it with a line that says so, saving no Court. A being with no
  avatar has no sheet, so the master picker never lists it.
- A level 4 character is inducted into that Court through the induction ritual, holds a
  Court Pact with the granted pull cap, and her Court role engages while she is on a
  mission from the NPC role that fronts the Court's organization. A level 11 character is
  refused with the gulf line.
- A Chosen of the same being joins the same Court. Her Chosen bonus on favor toward her
  patron is the same before and after, and her Court pull cap is the granted value.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from django.urls import reverse
from evennia.objects.models import ObjectDB

from integration_tests.harness import AdminJourneyCase, untouched_post
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.covenants.constants import CovenantType
from world.covenants.exceptions import CourtGulfViolationError
from world.covenants.factories import wire_court_role_powers_catalog
from world.covenants.handlers import can_engage_membership
from world.covenants.models import CharacterCovenantRole, Covenant
from world.covenants.services import (
    active_court_pact_for,
    evaluate_scene_engagement,
    induct_member_via_session,
)
from world.magic.constants import ParticipantState, ParticipationRule, ReferenceKind
from world.magic.factories import RitualFactory
from world.magic.models.sessions import (
    RitualSession,
    RitualSessionParticipant,
    RitualSessionReference,
)
from world.missions.constants import MissionStatus
from world.missions.factories import MissionInstanceFactory, MissionParticipantFactory
from world.npc_services.constants import OfferKind
from world.npc_services.factories import NPCRoleFactory, NPCServiceOfferFactory
from world.societies.factories import OrganizationFactory
from world.worship.factories import WorshippedBeingFactory, make_chosen
from world.worship.favor_services import ensure_being_modifier_targets

GRANTED_PULL_CAP = 3
AVATAR_LEVEL = 11
WEAK_AVATAR_LEVEL = 3
SERVANT_LEVEL = 4
TIER_ONE_REFUSAL = (
    "The master has primary class level 3, which is power tier 1. A Court needs servants at "
    "least one power tier lower, so give the master a primary class level above 5 and save "
    "again."
)


def set_primary_level(sheet: CharacterSheet, level: int) -> None:
    """Give ``sheet`` a primary class level of ``level``."""
    CharacterClassLevelFactory(
        character=sheet,
        character_class=CharacterClassFactory(),
        level=level,
        is_primary=True,
    )
    sheet.invalidate_class_level_cache()


class ABeingsCourt(AdminJourneyCase):
    """The spirit of the drowned city has an avatar at level 11; staff open the add page."""

    def setUp(self) -> None:
        super().setUp()
        self.city_avatar = CharacterSheetFactory(character__db_key="Drowned Queen")
        set_primary_level(self.city_avatar, AVATAR_LEVEL)
        self.city = WorshippedBeingFactory(name="Spirit of the Drowned City")
        self.city.avatar_sheet = self.city_avatar
        self.city.save(update_fields=["avatar_sheet"])

    def add_court(self, name: str, master: CharacterSheet | None):
        """Staff post the Add Covenant page for a Court under ``master``.

        The page asks for the Court's organization, so staff make one first.
        """
        organization = OrganizationFactory(name=name, society=None)
        url = reverse("admin:arxii_covenant_add")
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        data = untouched_post(page)
        data.update(
            {
                "name": name,
                "covenant_type": CovenantType.COURT,
                "sworn_objective": "Serve the drowned city.",
                "organization": str(organization.pk),
                "leader": "" if master is None else str(master.pk),
            }
        )
        return self.client.post(url, data)

    def court_of_the_city(self) -> Covenant:
        response = self.add_court("Court of the Drowned City", self.city_avatar)
        errors = response.context["adminform"].form.errors if response.status_code == 200 else ""
        self.assertEqual(response.status_code, 302, errors)
        return Covenant.objects.get(name="Court of the Drowned City")


class StaffSeatABeingsAvatarAsMaster(ABeingsCourt):
    def test_a_strong_avatar_saves_and_leads_the_court(self) -> None:
        court = self.court_of_the_city()

        self.assertEqual(court.leader_id, self.city_avatar.pk)
        self.assertEqual(court.covenant_type, CovenantType.COURT)

    def test_a_weak_avatar_is_refused_with_the_line_and_no_court_is_saved(self) -> None:
        weak_avatar = CharacterSheetFactory(character__db_key="Silt Child")
        set_primary_level(weak_avatar, WEAK_AVATAR_LEVEL)
        weak = WorshippedBeingFactory(name="Spirit of the Silt")
        weak.avatar_sheet = weak_avatar
        weak.save(update_fields=["avatar_sheet"])

        refused = self.add_court("Court of the Silt", weak_avatar)

        self.assertContains(refused, TIER_ONE_REFUSAL)
        self.assertFalse(Covenant.objects.filter(name="Court of the Silt").exists())

    def test_an_avatar_nobody_leveled_is_refused_and_leveling_it_lets_the_save_through(
        self,
    ) -> None:
        bare_avatar = CharacterSheetFactory(character__db_key="Unwritten Shade")
        bare = WorshippedBeingFactory(name="Spirit of the Unwritten")
        bare.avatar_sheet = bare_avatar
        bare.save(update_fields=["avatar_sheet"])

        refused = self.add_court("Court of the Unwritten", bare_avatar)

        self.assertContains(refused, "The master has primary class level 1, which is power tier 1.")
        self.assertFalse(Covenant.objects.filter(name="Court of the Unwritten").exists())

        set_primary_level(bare_avatar, AVATAR_LEVEL)
        saved = self.add_court("Court of the Unwritten", bare_avatar)

        self.assertEqual(saved.status_code, 302)
        self.assertEqual(
            Covenant.objects.get(name="Court of the Unwritten").leader_id, bare_avatar.pk
        )

    def test_a_being_with_no_avatar_is_never_in_the_master_picker(self) -> None:
        WorshippedBeingFactory(name="Whisper Under the Floor")
        picker = reverse("admin:autocomplete")
        query = {"app_label": "arxii", "model_name": "covenant", "field_name": "leader"}

        for term, expected in (("Drowned Queen", 1), ("Whisper Under the Floor", 0)):
            with self.subTest(term=term):
                found = self.client.get(picker, {**query, "term": term})
                self.assertEqual(found.status_code, 200)
                self.assertEqual(len(found.json()["results"]), expected)


class ServingABeingsCourt(ABeingsCourt):
    """A servant is inducted into the Court the spirit's avatar leads."""

    def setUp(self) -> None:
        super().setUp()
        self.court = self.court_of_the_city()
        self.role, _effects = wire_court_role_powers_catalog()
        self.room = self.make_room("Drowned Hall")

    def servant(self, name: str, level: int) -> ObjectDB:
        """A played character at ``level`` standing in the hall."""
        character = self.make_player(name, room=self.room)
        set_primary_level(character.sheet_data, level)
        return character

    def induction(self, candidate: CharacterSheet) -> RitualSession:
        """A fire-ready induction session: the avatar vouches, the candidate swears."""
        session = RitualSession.objects.create(
            ritual=RitualFactory(participation_rule=ParticipationRule.INDUCTION),
            initiator=self.city_avatar,
            session_kwargs={},
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        RitualSessionReference.objects.create(
            session=session,
            participant=None,
            kind=ReferenceKind.COVENANT,
            ref_covenant=self.court,
        )
        RitualSessionParticipant.objects.create(
            session=session, character_sheet=self.city_avatar, state=ParticipantState.ACCEPTED
        )
        participant = RitualSessionParticipant.objects.create(
            session=session,
            character_sheet=candidate,
            state=ParticipantState.ACCEPTED,
            participant_kwargs={"granted_pull_cap": GRANTED_PULL_CAP},
        )
        RitualSessionReference.objects.create(
            session=session,
            participant=participant,
            kind=ReferenceKind.COVENANT_ROLE,
            ref_covenant_role=self.role,
        )
        return session

    def membership(self, sheet: CharacterSheet) -> CharacterCovenantRole:
        return CharacterCovenantRole.objects.get(
            character_sheet=sheet, covenant=self.court, left_at__isnull=True
        )

    def start_mission(self, sheet: CharacterSheet) -> None:
        """The NPC role fronting the Court's organization gives ``sheet`` a mission."""
        npc_role = NPCRoleFactory(
            name=f"Steward of the Drowned City {self.court.pk}",
            faction_affiliation=self.court.organization,
        )
        offer = NPCServiceOfferFactory(role=npc_role, kind=OfferKind.MISSION)
        mission = MissionInstanceFactory(source_offer=offer, status=MissionStatus.ACTIVE)
        MissionParticipantFactory(instance=mission, character=sheet, is_contract_holder=True)


class AServantInductedIntoTheCourt(ServingABeingsCourt):
    def test_a_level_four_character_holds_a_court_pact_and_her_role_engages_on_a_mission(
        self,
    ) -> None:
        ilsa = self.servant("Ilsa", SERVANT_LEVEL)

        induct_member_via_session(session=self.induction(ilsa.sheet_data))

        pact = active_court_pact_for(covenant=self.court, servant_sheet=ilsa.sheet_data)
        self.assertIsNotNone(pact)
        self.assertEqual(pact.granted_pull_cap, GRANTED_PULL_CAP)
        membership = self.membership(ilsa.sheet_data)
        self.assertFalse(can_engage_membership(membership), "No mission yet, so no powers.")

        self.start_mission(ilsa.sheet_data)
        ilsa.sheet_data.character.covenant_roles.invalidate()
        evaluate_scene_engagement(character_sheet=ilsa.sheet_data, room=self.room)

        self.assertTrue(can_engage_membership(membership))
        membership.refresh_from_db()
        self.assertTrue(membership.engaged)

    def test_a_level_eleven_character_is_refused_with_the_gulf_line(self) -> None:
        tarn = self.servant("Tarn", AVATAR_LEVEL)

        with self.assertRaises(CourtGulfViolationError) as refused:
            induct_member_via_session(session=self.induction(tarn.sheet_data))

        self.assertIn("at least one power tier below", refused.exception.user_message)
        self.assertIsNone(active_court_pact_for(covenant=self.court, servant_sheet=tarn.sheet_data))


class AChosenServesHerOwnPatronsCourt(ServingABeingsCourt):
    def terms(self, character: ObjectDB) -> dict:
        response = self.api(self.account_of(character)).get(
            f"/api/worship/beings/{self.city.pk}/service-terms/",
            {"character_sheet": character.sheet_data.pk},
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["rate"]

    def test_her_chosen_bonus_and_her_court_pull_cap_both_apply(self) -> None:
        ensure_being_modifier_targets(self.city)
        maren = self.servant("Maren", SERVANT_LEVEL)
        make_chosen(maren.sheet_data, self.city, favor=44)
        before = self.terms(maren)
        self.assertEqual(before["chosen_bonus"], 100)

        induct_member_via_session(session=self.induction(maren.sheet_data))

        pact = active_court_pact_for(covenant=self.court, servant_sheet=maren.sheet_data)
        self.assertEqual(pact.granted_pull_cap, GRANTED_PULL_CAP)
        self.assertEqual(self.terms(maren), before)
