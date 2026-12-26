"""Each CurrencyTransfer snapshots who its holders were (#4467).

The snapshot is what lets the ledger keep reading correctly once a character sheet or
organization is gone; ``test_holder_deletion`` covers the delete itself.
"""

from django.db import IntegrityError, transaction
from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.currency.models import CurrencyTransfer
from world.currency.services import get_or_create_purse, transfer


class HolderSnapshotTests(TestCase):
    def test_a_sheet_with_no_primary_persona_still_moves_money(self) -> None:
        sheet = CharacterSheetFactory()
        sheet.personas.all().delete()
        row = transfer(amount=5, reason="mint", to_purse=get_or_create_purse(sheet))
        self.assertEqual(row.to_holder_name, f"Character {sheet.pk}")

    def test_a_later_save_keeps_the_name_the_holder_had_at_the_time(self) -> None:
        sheet = CharacterSheetFactory()
        row = transfer(amount=5, reason="mint", to_purse=get_or_create_purse(sheet))
        before = row.to_holder_name
        persona = sheet.primary_persona
        persona.name = "Renamed Afterwards"
        persona.save()
        row.save()
        self.assertEqual(CurrencyTransfer.objects.get(pk=row.pk).to_holder_name, before)

    def test_a_transfer_with_no_end_at_all_is_still_refused(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            CurrencyTransfer.objects.create(amount=5, reason="void")
