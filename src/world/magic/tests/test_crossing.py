"""Tests for the crossing beat's neighbours: anchor labels and Soul Tether non-interference.

A crossing used to open a choice offer (#1990); the options are thread perks now, so what
remains here is the label a crossing's beat names and the guarantee that the beat leaves the
Hollow alone.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase, tag


class SoulTetherNonInterferenceTests(TestCase):
    """RELATIONSHIP_CAPSTONE crossing does not touch Soul Tether Hollow state."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import ResonanceFactory, ThreadFactory

        cls.sheet = CharacterSheetFactory()
        cls.resonance = ResonanceFactory()
        cls.thread = ThreadFactory(
            owner=cls.sheet,
            resonance=cls.resonance,
            as_capstone_thread=True,
            level=2,
            hollow_current=5,
        )

    def test_crossing_does_not_change_hollow_current(self) -> None:
        """The crossing ceremony must not touch hollow_current."""
        from world.magic.crossing.handlers import RelationshipCapstoneCrossingHandler

        self.thread.refresh_from_db()
        self.assertEqual(self.thread.hollow_current, 5)

        self.thread.level = 3
        with patch("world.magic.crossing.handlers.execute_ceremony_beat"):
            handler = RelationshipCapstoneCrossingHandler()
            handler.execute(thread=self.thread, starting_level=20, new_level=30)

        self.thread.refresh_from_db()
        self.assertEqual(self.thread.hollow_current, 5)


class AnchorLabelTests(TestCase):
    """anchor_label_for resolves relationship anchors correctly."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import ResonanceFactory, ThreadFactory

        cls.sheet = CharacterSheetFactory()
        cls.resonance = ResonanceFactory()
        cls.track_thread = ThreadFactory(
            owner=cls.sheet,
            resonance=cls.resonance,
            as_track_thread=True,
            level=2,
        )
        cls.capstone_thread = ThreadFactory(
            owner=cls.sheet,
            resonance=cls.resonance,
            as_capstone_thread=True,
            level=2,
        )

    def test_track_anchor_label_includes_partner_and_type(self) -> None:
        from world.magic.crossing.handlers import anchor_label_for
        from world.relationships.factories import RelationshipLabelFactory, RelationshipTypeFactory

        rel_type = RelationshipTypeFactory(name="Loyalty")
        RelationshipLabelFactory(relationship=self.track_thread.target_relationship, type=rel_type)

        label = anchor_label_for(self.track_thread)
        self.assertIn("bond with", label)
        self.assertIn(rel_type.name, label)

    def test_capstone_anchor_label_includes_title_and_partner(self) -> None:
        from world.magic.crossing.handlers import anchor_label_for

        label = anchor_label_for(self.capstone_thread)
        self.assertIn("capstone", label)
        cap = self.capstone_thread.target_capstone
        self.assertIn(cap.title, label)

    @tag("regression")
    def test_an_unnamed_covenant_role_thread_reads_as_its_role(self) -> None:
        """Regression for #6115. The thread read as the word "thread"."""
        from world.magic.crossing.handlers import thread_display_name
        from world.magic.factories import ThreadFactory

        thread = ThreadFactory(owner=self.sheet, as_covenant_role_thread=True, name="")
        self.assertEqual(thread_display_name(thread), thread.target_covenant_role.name)

    def test_track_anchor_label_skips_an_ended_label(self) -> None:
        """An ENDED label is never chosen while a later OPEN label exists (review
        round 2, N2) -- the ``ended_at`` filter moved from SQL to hand-rolled
        Python in ``anchor_label_for`` and nothing previously proved it fires."""
        from django.utils import timezone

        from world.magic.crossing.handlers import anchor_label_for
        from world.relationships.factories import RelationshipLabelFactory, RelationshipTypeFactory

        ended_type = RelationshipTypeFactory(name="Rivalry")
        RelationshipLabelFactory(
            relationship=self.track_thread.target_relationship,
            type=ended_type,
            ended_at=timezone.now(),
        )
        open_type = RelationshipTypeFactory(name="Loyalty")
        RelationshipLabelFactory(
            relationship=self.track_thread.target_relationship,
            type=open_type,
        )

        label = anchor_label_for(self.track_thread)
        self.assertIn(open_type.name, label)
        self.assertNotIn(ended_type.name, label)

    def test_track_anchor_label_names_a_companion_partner(self) -> None:
        from world.companions.factories import CompanionFactory
        from world.magic.constants import TargetKind
        from world.magic.crossing.handlers import anchor_label_for
        from world.magic.factories import ThreadFactory
        from world.relationships.factories import (
            CharacterRelationshipFactory,
            RelationshipLabelFactory,
            RelationshipTypeFactory,
        )

        companion = CompanionFactory(owner=self.sheet, name="Ash")
        relationship = CharacterRelationshipFactory(
            source=self.sheet, target=None, target_companion=companion
        )
        rel_type = RelationshipTypeFactory(name="Bonded")
        RelationshipLabelFactory(relationship=relationship, type=rel_type)
        thread = ThreadFactory(
            owner=self.sheet,
            resonance=self.resonance,
            level=2,
            target_kind=TargetKind.RELATIONSHIP_TRACK,
            target_relationship=relationship,
            target_trait=None,
        )
        label = anchor_label_for(thread)
        self.assertIn("Ash", label)
        self.assertIn(rel_type.name, label)


# ---------------------------------------------------------------------------
# MANTLE crossing tests (#1992)
# ---------------------------------------------------------------------------


class MantleAnchorLabelTests(TestCase):
    """anchor_label_for returns the mantle name for MANTLE threads."""

    @classmethod
    def setUpTestData(cls) -> None:
        from evennia_extensions.factories import CharacterFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.items.factories import MantleFactory
        from world.magic.constants import TargetKind
        from world.magic.factories import ResonanceFactory, ThreadFactory

        cls.character_obj = CharacterFactory(db_key="MantleAnchorChar")
        cls.sheet = CharacterSheetFactory(character=cls.character_obj, primary_persona=False)
        cls.resonance = ResonanceFactory()
        cls.mantle = MantleFactory(name="Dawnbringer")
        cls.thread = ThreadFactory(
            owner=cls.sheet,
            resonance=cls.resonance,
            level=3,
            target_kind=TargetKind.MANTLE,
            target_mantle=cls.mantle,
            target_trait=None,
        )

    def test_mantle_anchor_label_returns_mantle_name(self) -> None:
        from world.magic.crossing.handlers import anchor_label_for

        label = anchor_label_for(self.thread)
        self.assertEqual(label, "Dawnbringer")


class AnchorLabelSanctumTests(TestCase):
    """anchor_label_for returns a sanctum label for SANCTUM threads (#1993)."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import ResonanceFactory, ThreadFactory
        from world.magic.models import SanctumDetails
        from world.room_features.factories import RoomFeatureInstanceFactory

        cls.sheet = CharacterSheetFactory()
        cls.resonance = ResonanceFactory()
        cls.feature_instance = RoomFeatureInstanceFactory()
        cls.sanctum = SanctumDetails.objects.create(
            feature_instance=cls.feature_instance,
            resonance_type=cls.resonance,
            owner_mode="PERSONAL",
        )
        cls.thread = ThreadFactory(
            owner=cls.sheet,
            resonance=cls.resonance,
            target_kind="SANCTUM",
            target_sanctum_details=cls.sanctum,
            target_trait=None,
            slot_kind="PERSONAL_OWN",
        )

    def test_sanctum_anchor_label(self) -> None:
        from world.magic.crossing.handlers import anchor_label_for

        label = anchor_label_for(self.thread)
        self.assertIn("sanctum", label.lower())
