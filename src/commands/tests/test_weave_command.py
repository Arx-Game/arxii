"""``thread weave`` typed through Evennia's command handler (#1337, #2033, #5350).

The line is read through the command's form and reaches ``WeaveThreadAction``. Whether an anchor
may be woven (unlock, ownership, clearance) is the ``weave_thread`` service's rule, covered in
``world/magic/tests/``; these tests prove which anchor a typed line names and what a line that
names none, or two, or something unknown, is answered with.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase

from evennia_extensions.factories import AccountFactory, CharacterFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.covenants.factories import CovenantRoleFactory
from world.items.factories import MantleFactory
from world.journals.factories import JournalEntryFactory
from world.magic.constants import TargetKind
from world.magic.factories import (
    CharacterThreadWeavingUnlockFactory,
    FacetFactory,
    ResonanceFactory,
    TechniqueFactory,
    ThreadWeavingUnlockFactory,
    WeavingCeremonyFactory,
)
from world.magic.models import PendingRitualEffect, Thread
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipCapstoneFactory,
    RelationshipLabelFactory,
    RelationshipTypeFactory,
)
from world.traits.factories import TraitFactory


def _played(name: str, room):
    """A character in ``room`` with a sheet and an account behind it."""
    character = CharacterFactory(db_key=name, location=room)
    # Evennia's command handler reads the account's nicks before it runs anything.
    character.db_account = AccountFactory(username=f"weave_{name.lower()}")
    character.save()
    sheet = CharacterSheetFactory(character=character)
    return character, sheet


def _typed(character, line: str) -> str:
    """Type ``line`` as ``character`` through Evennia's command handler; the replies joined."""
    with patch.object(character, "msg") as msg:
        character.execute_cmd(line)
    texts = [call.args[0] if call.args else call.kwargs.get("text") for call in msg.call_args_list]
    return "\n".join(str(text[0] if isinstance(text, tuple) else text) for text in texts if text)


class _WeaveCase(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.room = RoomProfileFactory().objectdb
        cls.character, cls.sheet = _played("Rowan", cls.room)
        cls.resonance = ResonanceFactory(name="Embers")
        cls.weaving_ritual = WeavingCeremonyFactory()

    def setUp(self) -> None:
        # Each test needs a fresh PendingRitualEffect since the action consumes it.
        PendingRitualEffect.objects.get_or_create(character=self.sheet, ritual=self.weaving_ritual)

    def weave(self, args: str) -> str:
        return _typed(self.character, f"thread weave {args}")


class WeaveByTraitTests(_WeaveCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.trait = TraitFactory()
        unlock = ThreadWeavingUnlockFactory(target_kind=TargetKind.TRAIT, unlock_trait=cls.trait)
        CharacterThreadWeavingUnlockFactory(character=cls.sheet, unlock=unlock, xp_spent=100)

    def test_a_trait_is_named_by_its_number(self) -> None:
        told = self.weave(f"resonance=Embers trait={self.trait.pk}")
        self.assertIn("You weave a new thread channeling", told)
        self.assertTrue(Thread.objects.filter(owner=self.sheet, resonance=self.resonance).exists())

    def test_a_trait_is_named_by_its_name(self) -> None:
        self.weave(f"resonance=Embers trait={self.trait.name}")
        self.assertTrue(Thread.objects.filter(owner=self.sheet, resonance=self.resonance).exists())

    def test_the_thread_name_runs_to_the_end_of_the_line(self) -> None:
        self.weave(f"resonance=Embers trait={self.trait.pk} name=My Bright Thread")
        self.assertEqual(Thread.objects.get(owner=self.sheet).name, "My Bright Thread")

    def test_an_unknown_resonance_is_not_found(self) -> None:
        told = self.weave(f"resonance=Nope trait={self.trait.pk}")
        self.assertIn("'Nope' not found.", told)
        self.assertFalse(Thread.objects.filter(owner=self.sheet).exists())

    def test_an_unknown_trait_is_not_found(self) -> None:
        told = self.weave("resonance=Embers trait=99999")
        self.assertIn("'99999' not found.", told)
        self.assertFalse(Thread.objects.filter(owner=self.sheet).exists())

    def test_a_line_naming_no_anchor_is_a_target_left_out(self) -> None:
        self.assertIn("Choose a target first.", self.weave("resonance=Embers"))
        self.assertFalse(Thread.objects.filter(owner=self.sheet).exists())

    def test_two_anchors_are_not_a_valid_target(self) -> None:
        facet = FacetFactory()
        told = self.weave(f"resonance=Embers trait={self.trait.pk} facet={facet.pk}")
        self.assertIn("That is not a valid target.", told)
        self.assertFalse(Thread.objects.filter(owner=self.sheet).exists())

    def test_without_the_pending_rite_nothing_is_woven(self) -> None:
        PendingRitualEffect.objects.filter(
            character=self.sheet, ritual=self.weaving_ritual
        ).delete()
        told = self.weave(f"resonance=Embers trait={self.trait.pk}")
        self.assertIn("Rite of Weaving", told)
        self.assertFalse(Thread.objects.filter(owner=self.sheet).exists())


class WeaveByRelationshipTests(_WeaveCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.partner, cls.partner_sheet = _played("Marcus", cls.room)
        cls.rel_type = RelationshipTypeFactory(name="Trust")
        cls.relationship = CharacterRelationshipFactory(source=cls.sheet, target=cls.partner_sheet)
        # tier=2 clears the default RelationshipGrowthConfig.thread_min_tier gate.
        cls.relationship.tier = 2
        cls.relationship.invested_depth = 10
        cls.relationship.save()
        RelationshipLabelFactory(relationship=cls.relationship, type=cls.rel_type)
        unlock = ThreadWeavingUnlockFactory(
            target_kind=TargetKind.RELATIONSHIP_TRACK, unlock_trait=None, unlock_type=cls.rel_type
        )
        CharacterThreadWeavingUnlockFactory(character=cls.sheet, unlock=unlock, xp_spent=100)
        # A non-ritual capstone's title comes from its journal_entry (#3957).
        cls.capstone = RelationshipCapstoneFactory(
            relationship=cls.relationship,
            tier_claimed=1,
            xp_spent=10,
            is_ritual_capstone=False,
            journal_entry=JournalEntryFactory(author=cls.sheet, title="TheVow"),
        )

    def test_a_track_is_the_partner_here_and_the_kind_of_tie(self) -> None:
        self.weave("resonance=Embers track=Marcus:Trust")
        self.assertTrue(
            Thread.objects.filter(
                owner=self.sheet,
                target_kind=TargetKind.RELATIONSHIP_TRACK,
                target_relationship=self.relationship,
            ).exists()
        )

    def test_a_kind_of_tie_she_does_not_hold_is_not_a_valid_target(self) -> None:
        RelationshipTypeFactory(name="Respect")
        told = self.weave("resonance=Embers track=Marcus:Respect")
        self.assertIn("That is not a valid target.", told)
        self.assertFalse(Thread.objects.filter(owner=self.sheet).exists())

    def test_a_partner_who_is_not_here_is_not_found(self) -> None:
        told = self.weave("resonance=Embers track=Nobody:Trust")
        self.assertIn("'Nobody' not found.", told)
        self.assertFalse(Thread.objects.filter(owner=self.sheet).exists())

    def test_a_capstone_is_named_by_its_number(self) -> None:
        self.weave(f"resonance=Embers capstone={self.capstone.pk}")
        self.assertTrue(
            Thread.objects.filter(
                owner=self.sheet,
                target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
                target_capstone=self.capstone,
            ).exists()
        )

    def test_a_capstone_is_named_by_its_title(self) -> None:
        self.weave("resonance=Embers capstone=TheVow")
        self.assertTrue(Thread.objects.filter(target_capstone=self.capstone).exists())

    def test_an_unknown_capstone_is_not_found(self) -> None:
        told = self.weave("resonance=Embers capstone=99999")
        self.assertIn("'99999' not found.", told)
        self.assertFalse(Thread.objects.filter(owner=self.sheet).exists())


class WeaveAnchorKindTests(_WeaveCase):
    """Each anchor input names its own kind of thread target. The service is mocked: whether the
    anchor may be woven is its rule, not the line's."""

    def _anchor_of(self, args: str) -> tuple[str, object]:
        with patch("world.magic.services.weave_thread") as weave:
            self.weave(args)
        call = weave.call_args.kwargs
        return call["target_kind"], call["target"]

    def test_a_facet(self) -> None:
        facet = FacetFactory()
        self.assertEqual(
            self._anchor_of(f"resonance=Embers facet={facet.pk}"), (TargetKind.FACET, facet)
        )

    def test_a_technique(self) -> None:
        technique = TechniqueFactory()
        self.assertEqual(
            self._anchor_of(f"resonance=Embers technique={technique.pk}"),
            (TargetKind.TECHNIQUE, technique),
        )

    def test_a_covenant_role(self) -> None:
        role = CovenantRoleFactory()
        self.assertEqual(
            self._anchor_of(f"resonance=Embers role={role.pk}"), (TargetKind.COVENANT_ROLE, role)
        )

    def test_a_mantle(self) -> None:
        mantle = MantleFactory()
        self.assertEqual(
            self._anchor_of(f"resonance=Embers mantle={mantle.pk}"), (TargetKind.MANTLE, mantle)
        )

    def test_an_unknown_anchor_is_not_found(self) -> None:
        for kind in ("facet", "technique", "role", "mantle"):
            with self.subTest(kind=kind):
                told = self.weave(f"resonance=Embers {kind}=NoSuchRow")
                self.assertIn("'NoSuchRow' not found.", told)
