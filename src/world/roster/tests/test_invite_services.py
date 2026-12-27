"""Tests for game invite services (#2483)."""

from __future__ import annotations

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from world.registration.models import get_registration_config
from world.roster.factories import GameInviteFactory, PlayerDataFactory
from world.roster.models import GameInvite, InviteStatus
from world.roster.services.invite_services import (
    claim_game_invite,
    create_game_invite,
    get_invite_for_account,
)


def _set_registration_open(is_open: bool) -> None:
    config = get_registration_config()
    config.registration_open = is_open
    config.save(update_fields=["registration_open"])


class CreateGameInviteTests(TestCase):
    def setUp(self):
        _set_registration_open(True)

    def test_sets_expiry_when_expires_in_days_provided(self):
        """create_game_invite sets expires_at when expires_in_days is given."""
        player_data = PlayerDataFactory()
        invite = create_game_invite(
            inviter=player_data,
            message="Come play!",
            expires_in_days=7,
        )
        self.assertIsNotNone(invite.expires_at)


class ClaimGameInviteTests(TestCase):
    def setUp(self):
        _set_registration_open(True)

    def test_rejects_expired_and_persists_the_expiry_mark(self):
        """Regression for the idmapper-rollback-staleness fix (ADR-0008 addendum).

        The EXPIRED write happens right before the raise; before the fix it was
        rolled back along with everything else in the function's atomic block
        (the DB row reverted, but the cached instance kept lying). Verify both
        halves: the caller sees the expected error, AND the database itself —
        not just this in-process reference — durably recorded EXPIRED. Flushing
        the identity-map cache before re-fetching is the documented convention
        (django_notes.md's "Idmapper Rollback Staleness" section) for proving a
        write survived rather than reading back the same poisoned instance.
        """
        from evennia_extensions.factories import AccountFactory

        invite = GameInviteFactory(
            status=InviteStatus.PENDING,
            expires_at=timezone.now() - timedelta(days=1),
        )
        with self.assertRaises(ValueError):
            claim_game_invite(invite.token, AccountFactory())

        GameInvite.flush_instance_cache()
        reloaded = GameInvite.objects.get(token=invite.token)
        self.assertEqual(reloaded.status, InviteStatus.EXPIRED)


class GetInviteForAccountTests(TestCase):
    def test_returns_none_for_account_without_invite(self):
        """get_invite_for_account returns None for uninvited account."""
        from evennia_extensions.factories import AccountFactory

        account = AccountFactory()
        self.assertIsNone(get_invite_for_account(account))
