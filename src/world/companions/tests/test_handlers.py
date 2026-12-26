"""Tests for CharacterCompanionHandler (#672)."""

from __future__ import annotations

from django.test import TestCase

from world.companions.handlers import CharacterCompanionHandler


class CharacterCompanionHandlerTests(TestCase):
    def test_active_returns_empty_list_without_sheet(self) -> None:
        from evennia_extensions.factories import ObjectDBFactory

        sheetless = ObjectDBFactory()
        handler = CharacterCompanionHandler(sheetless)

        self.assertEqual(handler.active(), [])
