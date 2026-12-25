"""Model-level constraint tests for boards (#3286)."""

from django.db import IntegrityError
from django.test import TestCase

from evennia_extensions.factories import RoomProfileFactory
from world.boards.models import Board
from world.societies.factories import OrganizationFactory


class BoardConstraintTests(TestCase):
    def test_neither_anchor_set_rejected(self) -> None:
        with self.assertRaises(IntegrityError):
            Board.objects.create(name="Orphan Board")

    def test_both_anchors_set_rejected(self) -> None:
        room_profile = RoomProfileFactory()
        organization = OrganizationFactory()
        with self.assertRaises(IntegrityError):
            Board.objects.create(
                name="Double Anchor",
                room_profile=room_profile,
                organization=organization,
            )
