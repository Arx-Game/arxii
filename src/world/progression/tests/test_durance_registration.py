"""Opening an intake registration at a training site (#2479).

The registration rite itself is ``integration_tests/test_walking_the_durance_journeys``.
"""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.progression.models.durance_cohort import CohortEnrollment, DuranceCohort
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
