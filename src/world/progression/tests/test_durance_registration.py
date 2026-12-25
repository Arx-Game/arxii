"""Opening an intake registration at a training site (#2479).

The registration rite itself is ``integration_tests/test_walking_the_durance_journeys``.
"""

from django.test import TestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.factories import (
    RitualFactory,
)
from world.progression.models import DuranceTrainingSite
from world.progression.models.durance_cohort import CohortEnrollment, DuranceCohort
from world.progression.services.advancement import (
    _DURANCE_REGISTRATION_SERVICE_PATH,
    convene_durance_registration_at_site,
)
from world.progression.services.durance_registration import enroll_in_durance_cohort
from world.societies.factories import OrganizationFactory


def _place_in_room(sheet, room) -> None:
    """Move a character into *room* (ObjectDB) and persist the change."""
    sheet.character.location = room
    sheet.character.save()


class TestDuranceRegistrationServices(TestCase):
    def test_enroll_idempotent(self):
        sheet = CharacterSheetFactory()
        persona = sheet.primary_persona
        academy = OrganizationFactory(name="Shroudwatch Academy")
        cohort = DuranceCohort.objects.create(organization=academy)

        first = enroll_in_durance_cohort(persona=persona, cohort=cohort)
        second = enroll_in_durance_cohort(persona=persona, cohort=cohort)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(CohortEnrollment.objects.count(), 1)
        sheet.refresh_from_db()
        self.assertEqual(sheet.durance_cohort, cohort)

    def test_convene_registration_at_site(self):
        officiant = CharacterSheetFactory()
        inductee = CharacterSheetFactory()
        room = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
        _place_in_room(officiant, room)
        _place_in_room(inductee, room)
        OrganizationFactory(name="Shroudwatch Academy")
        RitualFactory(
            name="Ritual of the Durance: Registration",
            service_function_path=_DURANCE_REGISTRATION_SERVICE_PATH,
        )
        DuranceTrainingSite.objects.create(
            room_profile=room.room_profile,
            officiant=officiant,
            training_path=None,
            is_active=True,
        )
        session = convene_durance_registration_at_site(
            inductee_sheet=inductee,
            room=room,
        )
        self.assertEqual(
            session.ritual.service_function_path,
            _DURANCE_REGISTRATION_SERVICE_PATH,
        )
        self.assertEqual(session.session_kwargs.get("registration"), "1")
