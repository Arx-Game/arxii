"""Tests for distinction removal and XP cost computation (#2607)."""

from __future__ import annotations

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.distinctions.factories import (
    CharacterDistinctionFactory,
    DistinctionFactory,
)
from world.distinctions.types import (
    DistinctionOrigin,
    SheetUpdateRequestStatus,
    SheetUpdateRequestType,
)


class RemoveDistinctionTests(TestCase):
    def test_remove_raises_on_non_approved_request(self):
        from world.distinctions.exceptions import SheetUpdateRequestError
        from world.distinctions.models import SheetUpdateRequest
        from world.distinctions.services import remove_distinction

        sheet = CharacterSheetFactory()
        char_distinction = CharacterDistinctionFactory(character=sheet)
        req = SheetUpdateRequest.objects.create(
            character_sheet=sheet,
            request_type=SheetUpdateRequestType.DISTINCTION_REMOVE,
            target_character_distinction=char_distinction,
            justification="Test",
            xp_cost=0,
            status=SheetUpdateRequestStatus.DENIED,
            origin=DistinctionOrigin.UNLOCK_PURCHASE,
        )
        with self.assertRaises(SheetUpdateRequestError):
            remove_distinction(char_distinction, sheet_update_request=req)

    def test_remove_raises_on_mismatched_target(self):
        from world.distinctions.exceptions import SheetUpdateRequestError
        from world.distinctions.models import SheetUpdateRequest
        from world.distinctions.services import remove_distinction

        sheet = CharacterSheetFactory()
        other_sheet = CharacterSheetFactory()
        char_distinction = CharacterDistinctionFactory(character=sheet)
        other_distinction = CharacterDistinctionFactory(character=other_sheet)
        req = SheetUpdateRequest.objects.create(
            character_sheet=other_sheet,
            request_type=SheetUpdateRequestType.DISTINCTION_REMOVE,
            target_character_distinction=other_distinction,
            justification="Test",
            xp_cost=0,
            status=SheetUpdateRequestStatus.APPROVED,
            origin=DistinctionOrigin.UNLOCK_PURCHASE,
        )
        with self.assertRaises(SheetUpdateRequestError):
            remove_distinction(char_distinction, sheet_update_request=req)


class ApproveSheetUpdateRequestTests(TestCase):
    def setUp(self):
        from unittest.mock import patch

        from evennia_extensions.factories import AccountFactory
        from world.progression.models.rewards import ExperiencePointsData
        from world.roster.factories import (
            PlayerDataFactory,
            RosterEntryFactory,
            RosterTenureFactory,
        )

        self.sheet = CharacterSheetFactory()
        self.account = AccountFactory()
        # The player is offline: a live tenure and no puppet, so ``character.account`` is
        # None. Approval must still bill the tenure's account (#4132).
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=self.sheet),
            player_data=PlayerDataFactory(account=self.account),
            end_date=None,
        )
        assert self.sheet.character.account is None
        self.gm_account = AccountFactory()
        self.xp_tracker, _ = ExperiencePointsData.objects.get_or_create(
            account=self.account,
            defaults={"total_earned": 100, "total_spent": 0},
        )
        self._patcher = patch("world.magic.services.alterations.enforce_advancement_gate")
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()

    def test_approve_add_grants_distinction_and_debits_xp(self):
        from world.distinctions.models import CharacterDistinction, SheetUpdateRequest
        from world.distinctions.services import approve_sheet_update_request
        from world.progression.models.rewards import XPTransaction

        dist = DistinctionFactory(cost_per_rank=10, max_rank=1)
        req = SheetUpdateRequest.objects.create(
            character_sheet=self.sheet,
            request_type=SheetUpdateRequestType.DISTINCTION_ADD,
            target_distinction=dist,
            justification="Test",
            xp_cost=10,
            origin=DistinctionOrigin.UNLOCK_PURCHASE,
        )
        approve_sheet_update_request(req, self.gm_account)

        req.refresh_from_db()
        assert req.status == SheetUpdateRequestStatus.APPROVED
        assert req.reviewed_by == self.gm_account
        assert req.reviewed_at is not None

        cd = CharacterDistinction.objects.get(character=self.sheet, distinction=dist)
        assert cd.origin == DistinctionOrigin.UNLOCK_PURCHASE

        self.xp_tracker.refresh_from_db()
        assert self.xp_tracker.total_spent == 10

        txn = XPTransaction.objects.get(account=self.account, amount=-10)
        assert "Distinction" in txn.description

    def test_approve_fails_on_already_processed(self):
        from world.distinctions.exceptions import SheetUpdateRequestError
        from world.distinctions.models import SheetUpdateRequest
        from world.distinctions.services import approve_sheet_update_request

        dist = DistinctionFactory(cost_per_rank=10, max_rank=1)
        req = SheetUpdateRequest.objects.create(
            character_sheet=self.sheet,
            request_type=SheetUpdateRequestType.DISTINCTION_ADD,
            target_distinction=dist,
            justification="Test",
            xp_cost=10,
            status=SheetUpdateRequestStatus.APPROVED,
            origin=DistinctionOrigin.UNLOCK_PURCHASE,
        )
        with self.assertRaises(SheetUpdateRequestError):
            approve_sheet_update_request(req, self.gm_account)


class DeleteCharacterDistinctionTests(TestCase):
    """The teardown ``remove_distinction`` and the beta progress reset share (#3055)."""

    def test_modifiers_sources_secret_and_row_all_go(self):
        from world.distinctions.models import CharacterDistinction
        from world.distinctions.services import (
            delete_character_distinction,
            mint_distinction_secret,
        )
        from world.mechanics.factories import CharacterModifierFactory
        from world.mechanics.models import CharacterModifier, ModifierSource
        from world.secrets.models import Secret

        held = CharacterDistinctionFactory(
            character=CharacterSheetFactory(), distinction=DistinctionFactory()
        )
        secret = mint_distinction_secret(held)
        modifier = CharacterModifierFactory(
            character=held.character, source__character_distinction=held
        )
        source_pk = modifier.source_id
        bystander = CharacterDistinctionFactory(
            character=held.character, distinction=DistinctionFactory()
        )

        delete_character_distinction(held)

        assert not CharacterDistinction.objects.filter(pk=held.pk).exists()
        assert not CharacterModifier.objects.filter(pk=modifier.pk).exists()
        assert not ModifierSource.objects.filter(pk=source_pk).exists()
        assert not Secret.objects.filter(pk=secret.pk).exists()
        assert CharacterDistinction.objects.filter(pk=bystander.pk).exists()
