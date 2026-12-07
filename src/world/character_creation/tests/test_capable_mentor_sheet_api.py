"""Capable Mentor's bonus on the sheets, read through the API (#5316).

A draft holds Capable Mentor, a secret card whose path aspect grant gives +5 on the
Path's stronger Aspect (Warfare here). The waiting sheet, the approved sheet read by its
owner, and the approved sheet read by a stranger with statistics public are each fetched
from their real endpoints. The owner reads "Capable Mentor" +5 on Warfare on both sheets;
the stranger reads the Warfare total of 5 with no line naming the card. A card with no
grant whose row has the same shape (an orphaned card row, #909) gives nothing anywhere.
"""

from __future__ import annotations

from django.test import TestCase
from evennia.accounts.models import AccountDB
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_creation.services import submit_draft_for_review
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.models import CharacterSheet
from world.character_sheets.types import SheetVisibility
from world.classes.factories import (
    AspectFactory,
    DistinctionPathAspectGrantFactory,
    PathAspectFactory,
)
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import CharacterDistinction
from world.mechanics.models import CharacterModifier, ModifierSource
from world.mechanics.services import ensure_aspect_target
from world.roster.models import RosterEntry

MENTOR = "Capable Mentor"


def _warfare_row(bonuses: list) -> dict | None:
    rows = [row for group in bonuses for row in group["rows"] if row["target"] == "warfare"]
    return rows[0] if rows else None


class CapableMentorOnTheSheetsTest(FinalizationTestMixin, TestCase):
    def setUp(self) -> None:
        self._flush_common_caches()
        self.account = AccountFactory(username="mentor_owner")
        self.staff = AccountFactory(username="mentor_staff", is_staff=True)
        self.stranger = AccountFactory(username="mentor_stranger")
        self._setup_finalization_base(self, prefix="Mentor", height_min=700, height_max=800)
        warfare = AspectFactory(name="Warfare")
        PathAspectFactory(character_path=self.path, aspect=warfare, weight=2)
        PathAspectFactory(character_path=self.path, aspect=AspectFactory(name="Martial"), weight=1)
        # Production makes an Aspect's target when staff save the Aspect (#4827).
        self.warfare_target = ensure_aspect_target(warfare)
        self.mentor = DistinctionFactory(name=MENTOR, cost_per_rank=0, secret_by_default=True)
        DistinctionPathAspectGrantFactory(distinction=self.mentor, value=5)

    def _draft_with(self, card) -> None:
        self.draft = self._create_base_draft(
            first_name="Vey",
            distinctions=[
                {"distinction_id": card.pk, "distinction_name": card.name, "rank": 1, "cost": 0}
            ],
        )

    def _client(self, account: AccountDB) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=account)
        return client

    def _submit_and_approve(self) -> tuple[list, int]:
        application = submit_draft_for_review(self.draft)
        waiting = self._client(self.account).get(
            f"/api/character-creation/drafts/{self.draft.pk}/sheet/"
        )
        self.assertEqual(waiting.status_code, 200, waiting.content)
        staff = self._client(self.staff)
        base = f"/api/character-creation/applications/{application.pk}"
        staff.post(f"{base}/claim/")
        self.assertEqual(staff.post(f"{base}/approve/").status_code, 200)
        entry = RosterEntry.objects.get(tenures__player_data__account=self.account)
        sheet = CharacterSheet.objects.get(pk=entry.character_sheet_id)
        sheet.stats_visibility = SheetVisibility.PUBLIC
        sheet.save(update_fields=["stats_visibility"])
        return waiting.data["bonuses"], entry.character_sheet_id

    def _bonuses(self, account: AccountDB, sheet_id: int) -> list:
        response = self._client(account).get(f"/api/character-sheets/{sheet_id}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.data["bonuses"]

    def test_the_owner_reads_it_on_both_sheets_and_a_stranger_reads_only_the_total(self) -> None:
        self._draft_with(self.mentor)
        waiting, sheet_id = self._submit_and_approve()

        waiting_row = _warfare_row(waiting)
        self.assertIsNotNone(waiting_row)
        self.assertEqual(waiting_row["total"], 5)
        self.assertEqual([(s["label"], s["value"]) for s in waiting_row["sources"]], [(MENTOR, 5)])

        owner_row = _warfare_row(self._bonuses(self.account, sheet_id))
        self.assertEqual(owner_row["total"], 5)
        self.assertEqual([(s["label"], s["value"]) for s in owner_row["sources"]], [(MENTOR, 5)])

        stranger_row = _warfare_row(self._bonuses(self.stranger, sheet_id))
        self.assertEqual(stranger_row["total"], 5)
        self.assertEqual(stranger_row["sources"], [])

    def test_an_orphaned_card_row_gives_nothing_on_the_sheet(self) -> None:
        plain = DistinctionFactory(name="Plain Card", cost_per_rank=0)
        self._draft_with(plain)
        _waiting, sheet_id = self._submit_and_approve()
        # The shape #909 leaves behind: a source naming the pick and no effect template.
        pick = CharacterDistinction.objects.get(character_id=sheet_id, distinction=plain)
        CharacterModifier.objects.create(
            character_id=sheet_id,
            target=self.warfare_target,
            value=5,
            source=ModifierSource.objects.create(character_distinction=pick),
        )

        self.assertIsNone(_warfare_row(self._bonuses(self.account, sheet_id)))
        self.assertIsNone(_warfare_row(self._bonuses(self.stranger, sheet_id)))
