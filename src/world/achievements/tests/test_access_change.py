"""Tests for announce_access_change and announce_achievement (achievements/discovery.py)."""

from django.test import TestCase

from world.achievements.constants import AccessChangeSource
from world.achievements.factories import AchievementFactory
from world.achievements.models import CharacterAchievement
from world.character_sheets.factories import CharacterSheetFactory
from world.codex.models import CodexEntry
from world.magic.factories import PathGiftGrantFactory, TechniqueFactory
from world.narrative.models import NarrativeMessage, NarrativeMessageDelivery
from world.roster.factories import RosterEntryFactory, RosterTenureFactory


class AnnounceAccessChangeDiscoveryIdempotencyTest(TestCase):
    """Ceremony must fire at most once per character per achievement."""

    def test_regrant_discoverer_fires_ceremony_only_once(self):
        """Calling announce_access_change twice for the same discoverer must not re-fire the
        ceremony on the second call."""
        other = CharacterSheetFactory()
        RosterTenureFactory(roster_entry=RosterEntryFactory(character_sheet=other), end_date=None)
        ach = AchievementFactory(hidden=True)
        tech = TechniqueFactory(discovery_achievement=ach)
        sheet = CharacterSheetFactory()
        RosterTenureFactory(roster_entry=RosterEntryFactory(character_sheet=sheet), end_date=None)
        from world.achievements.discovery import announce_access_change

        # First call — should fire the first-ever gamewide ceremony.
        announce_access_change(
            sheet,
            gained=[tech],
            lost=[],
            source=AccessChangeSource.ASSUMED_ALTERNATE_SELF,
        )
        # Count deliveries to `other` (active sheet): only ceremony messages reach it, not
        # personal access-change messages.  This is the canary for ceremony re-fire.
        ceremony_deliveries_after_first = NarrativeMessageDelivery.objects.filter(
            recipient_character_sheet=other
        ).count()
        ca_count_after_first = CharacterAchievement.objects.filter(
            achievement=ach, character_sheet=sheet
        ).count()
        self.assertEqual(
            ca_count_after_first, 1, "CharacterAchievement should exist after first grant"
        )
        self.assertEqual(
            ceremony_deliveries_after_first, 1, "One gamewide ceremony delivery to other"
        )

        # Second call (same technique re-gained, e.g. assume→revert→assume) — must be a no-op for
        # the discovery ceremony.
        announce_access_change(
            sheet,
            gained=[tech],
            lost=[],
            source=AccessChangeSource.ASSUMED_ALTERNATE_SELF,
        )
        ceremony_deliveries_after_second = NarrativeMessageDelivery.objects.filter(
            recipient_character_sheet=other
        ).count()
        ca_count_after_second = CharacterAchievement.objects.filter(
            achievement=ach, character_sheet=sheet
        ).count()

        # The ceremony delivery count to `other` must not have grown.
        self.assertEqual(
            ceremony_deliveries_after_first,
            ceremony_deliveries_after_second,
            "No additional ceremony NarrativeMessageDelivery to 'other' on the second call.",
        )
        self.assertEqual(
            ca_count_after_second, 1, "CharacterAchievement must remain exactly one row."
        )

    def test_later_earner_gets_personal_not_gamewide_and_only_once(self):
        """A second character gaining the same discoverable technique gets a personal (not
        gamewide first-ever) message, and a third call for that same character fires nothing."""
        other = CharacterSheetFactory()
        RosterTenureFactory(roster_entry=RosterEntryFactory(character_sheet=other), end_date=None)
        ach = AchievementFactory(hidden=True)
        tech = TechniqueFactory(discovery_achievement=ach)
        first_discoverer = CharacterSheetFactory()
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=first_discoverer), end_date=None
        )
        second_earner = CharacterSheetFactory()
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=second_earner), end_date=None
        )
        from world.achievements.discovery import announce_access_change

        # First discoverer claims the first-ever ceremony.
        announce_access_change(
            first_discoverer,
            gained=[tech],
            lost=[],
            source=AccessChangeSource.ASSUMED_ALTERNATE_SELF,
        )

        # Second earner triggers a personal ceremony only.
        announce_access_change(
            second_earner,
            gained=[tech],
            lost=[],
            source=AccessChangeSource.ASSUMED_ALTERNATE_SELF,
        )
        # The most recent NarrativeMessage whose body is a ceremony (not an access-change list)
        # should be the personal ceremony for second_earner.  Filter by body content.
        ceremony_msgs = NarrativeMessage.objects.filter(body__icontains="manifested").order_by(
            "-id"
        )
        self.assertTrue(
            ceremony_msgs.exists(), "Expected at least one 'manifested' ceremony message"
        )
        personal_msg = ceremony_msgs.first()
        self.assertIn(
            "You have manifested",
            personal_msg.body,
            "Second earner should receive a personal 'You have manifested' message.",
        )
        self.assertNotIn(
            "for the first time",
            personal_msg.body,
            "Second earner must NOT receive the gamewide first-ever message body.",
        )
        # Delivery should be to second_earner only, not gamewide.
        self.assertTrue(
            NarrativeMessageDelivery.objects.filter(
                message=personal_msg, recipient_character_sheet=second_earner
            ).exists()
        )
        self.assertFalse(
            NarrativeMessageDelivery.objects.filter(
                message=personal_msg, recipient_character_sheet=other
            ).exists(),
            "Gamewide recipient (other) must NOT receive the personal message.",
        )

        # Count ceremony deliveries to `other` before and after the third call.
        ceremony_deliveries_before = NarrativeMessageDelivery.objects.filter(
            recipient_character_sheet=other
        ).count()
        # Third call for same second_earner — must be a no-op for the ceremony.
        announce_access_change(
            second_earner,
            gained=[tech],
            lost=[],
            source=AccessChangeSource.ASSUMED_ALTERNATE_SELF,
        )
        self.assertEqual(
            ceremony_deliveries_before,
            NarrativeMessageDelivery.objects.filter(recipient_character_sheet=other).count(),
            "No additional ceremony deliveries to 'other' on repeat call for second earner.",
        )


class AnnounceAccessChangeCgCatalogExclusionTest(TestCase):
    def _tenured_sheet(self):
        roster_entry = RosterEntryFactory()
        RosterTenureFactory(roster_entry=roster_entry, end_date=None)
        return roster_entry.character_sheet

    def test_pk_collision_between_technique_and_codex_entry_does_not_cross_exclude(self):
        """A catalog-linked Technique and a non-catalog CodexEntry that happen to share a
        numeric pk (different tables, independent auto-increment counters) must not
        cross-contaminate the exclusion set (#2899 fix-round).

        The colliding ``CodexEntry`` is built with ``CodexEntry()`` — a bare constructor
        call with no pk supplied — and only THEN has `.pk` set to force the collision.
        Evennia's idmapper (`SharedMemoryModelBase.__call__`) only registers an instance
        in the class-wide instance cache when a pk can be inferred from the constructor
        args/kwargs; with none supplied here, `_get_cache_key` returns None and the
        instance is built without ever touching the cache, so it is never saved and never
        cached under any key. Mutating `.pk` on a live, DB-created instance (which idmapper
        already cached under its real pk) would instead leave a stale cache entry that
        outlives this test's transaction rollback — that unsafe pattern is what this
        replaces.
        """
        catalog_ach = AchievementFactory(hidden=True)
        catalog_tech = TechniqueFactory(discovery_achievement=catalog_ach)
        PathGiftGrantFactory(gift=catalog_tech.gift).starter_techniques.add(catalog_tech)

        entry_ach = AchievementFactory(hidden=True)
        entry = CodexEntry()
        entry.discovery_achievement = entry_ach
        entry.name = "Colliding Entry"
        entry.pk = catalog_tech.pk

        sheet = self._tenured_sheet()
        from world.achievements.discovery import announce_access_change

        announce_access_change(
            sheet,
            gained=[catalog_tech, entry],
            lost=[],
            source=AccessChangeSource.CODEX_LEARNING,
        )

        self.assertFalse(
            CharacterAchievement.objects.filter(
                character_sheet=sheet, achievement=catalog_ach
            ).exists(),
            "Catalog-linked Technique must still be excluded.",
        )
        self.assertTrue(
            CharacterAchievement.objects.filter(
                character_sheet=sheet, achievement=entry_ach
            ).exists(),
            "Non-catalog CodexEntry must still fire even though it shares a pk (in-memory, "
            "post-override) with a catalog-linked Technique.",
        )
