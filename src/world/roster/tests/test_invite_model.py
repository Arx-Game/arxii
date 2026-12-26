"""Tests for the GameInvite model."""

from __future__ import annotations

from django.test import TestCase

from world.roster.factories import PlayerDataFactory
from world.roster.models import GameInvite, InviteStatus


class GameInviteModelTests(TestCase):
    def test_is_usable_true_for_pending(self):
        """A pending invite is usable."""
        player_data = PlayerDataFactory()
        invite = GameInvite.objects.create(
            inviter=player_data,
            token="test-token-456",
            message="Come play!",
        )
        self.assertTrue(invite.is_usable)

    def test_is_usable_false_after_claimed(self):
        """A claimed invite is not usable."""
        player_data = PlayerDataFactory()
        invite = GameInvite.objects.create(
            inviter=player_data,
            token="test-token-789",
            message="Come play!",
            status=InviteStatus.CLAIMED,
        )
        self.assertFalse(invite.is_usable)

    def test_is_usable_false_after_revoked(self):
        """A revoked invite is not usable."""
        player_data = PlayerDataFactory()
        invite = GameInvite.objects.create(
            inviter=player_data,
            token="test-token-revoked",
            message="Come play!",
            status=InviteStatus.REVOKED,
        )
        self.assertFalse(invite.is_usable)
