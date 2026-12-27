"""A player's writing outlives the sheet it is about."""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.journals.factories import JournalEntryFactory


class AboutAndConsentColumnsTest(TestCase):
    def test_deleting_the_subject_keeps_the_entry(self) -> None:
        subject = CharacterSheetFactory()
        entry = JournalEntryFactory(about=subject)
        subject.delete()
        # flush_from_cache(): the collector's SET_NULL is a bulk UPDATE, which never
        # touches this identity-mapped Python instance, and refresh_from_db() alone
        # would just short-circuit back to the same cached (stale) instance (idmapper
        # quirk documented for e.g. world/magic/tests/test_audere_majora_offer.py).
        entry.flush_from_cache()
        entry.refresh_from_db()
        self.assertIsNone(entry.about_id)
