"""Dispatch tests for clash-contribution ActionRefs.

The happy-path clash declaration (writes ``ClashContributionDeclaration``) is
covered by the E2E journey test ``test_combat_clash_telnet_e2e.py``. These
tests retain only the error-path edge cases the journey does NOT cover:
forged clash/technique IDs, a technique the character does not know and a
missing technique_id kwarg.
"""

from django.test import TestCase, tag

from actions.errors import ActionDispatchError
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.types import ActionBackend, ActionRef
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import seed_doubling_ladder
from world.classes.factories import PathFactory
from world.combat.constants import ClashActionSlot, ClashStatus
from world.combat.factories import (
    ClashConfigFactory,
    ClashFactory,
    CombatEncounterFactory,
    CombatParticipantFactory,
)
from world.combat.models import ClashContributionDeclaration
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition
from world.magic.factories import (
    CharacterTechniqueFactory,
    StyleCapabilityRequirementFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
)
from world.progression.factories import CharacterPathHistoryFactory
from world.scenes.constants import RoundStatus


class ClashContributionDispatchTests(TestCase):
    """The dispatch handler routes clash-bearing refs to declare_clash_contribution."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.config = ClashConfigFactory()

    def test_forged_clash_id_raises_unknown_action_ref(self) -> None:
        """A clash_id that doesn't belong to the character's encounter is rejected."""
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
        technique = TechniqueFactory()

        # Build a clash on a *different* encounter the character is not part of.
        other_encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        forged_clash = ClashFactory(encounter=other_encounter, status=ClashStatus.ACTIVE)

        ref = ActionRef(
            backend=ActionBackend.COMBAT,
            clash_id=forged_clash.pk,
            clash_action_slot=ClashActionSlot.FOCUSED,
        )

        with self.assertRaises(ActionDispatchError) as ctx:
            dispatch_player_action(
                character=participant.character_sheet.character,
                ref=ref,
                kwargs={"technique_id": technique.pk},
            )
        self.assertEqual(ctx.exception.code, ActionDispatchError.UNKNOWN_ACTION_REF)
        self.assertFalse(
            ClashContributionDeclaration.objects.filter(participant=participant).exists()
        )

    def test_missing_technique_id_raises_unknown_action_ref(self) -> None:
        """Omitting technique_id from kwargs is rejected before any DB write."""
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
        clash = ClashFactory(encounter=encounter, status=ClashStatus.ACTIVE)

        ref = ActionRef(
            backend=ActionBackend.COMBAT,
            clash_id=clash.pk,
            clash_action_slot=ClashActionSlot.FOCUSED,
        )

        with self.assertRaises(ActionDispatchError) as ctx:
            dispatch_player_action(
                character=participant.character_sheet.character,
                ref=ref,
                kwargs={},  # no technique_id
            )
        self.assertEqual(ctx.exception.code, ActionDispatchError.UNKNOWN_ACTION_REF)
        self.assertFalse(
            ClashContributionDeclaration.objects.filter(participant=participant).exists()
        )

    def test_forged_technique_id_raises_unknown_action_ref_not_http404(self) -> None:
        """A technique_id pointing to a non-existent pk raises ActionDispatchError, not Http404."""
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
        clash = ClashFactory(encounter=encounter, status=ClashStatus.ACTIVE)

        ref = ActionRef(
            backend=ActionBackend.COMBAT,
            clash_id=clash.pk,
            clash_action_slot=ClashActionSlot.FOCUSED,
        )

        with self.assertRaises(ActionDispatchError) as ctx:
            dispatch_player_action(
                character=participant.character_sheet.character,
                ref=ref,
                kwargs={"technique_id": 999_999_999},  # pk that doesn't exist
            )
        self.assertEqual(ctx.exception.code, ActionDispatchError.UNKNOWN_ACTION_REF)
        self.assertFalse(
            ClashContributionDeclaration.objects.filter(participant=participant).exists()
        )

    @tag("regression")
    def test_technique_the_character_does_not_know_raises_unknown_action_ref(self) -> None:
        """Regression for #6235. A technique someone else knows cannot be put into a clash.

        The fight panel offers a character only their own combat techniques, and the telnet
        ``clash`` command refuses any other, so a hand-made request naming another
        character's technique is refused as a forged id is.
        """
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
        clash = ClashFactory(encounter=encounter, status=ClashStatus.ACTIVE)
        # A real combat technique, known by another character and not by this one.
        technique = TechniqueFactory(action_template=ActionTemplateFactory())
        CharacterTechniqueFactory(character=CharacterSheetFactory(), technique=technique)

        ref = ActionRef(
            backend=ActionBackend.COMBAT,
            clash_id=clash.pk,
            clash_action_slot=ClashActionSlot.FOCUSED,
        )

        with self.assertRaises(ActionDispatchError) as ctx:
            dispatch_player_action(
                character=participant.character_sheet.character,
                ref=ref,
                kwargs={"technique_id": technique.pk},
            )
        self.assertEqual(ctx.exception.code, ActionDispatchError.UNKNOWN_ACTION_REF)
        self.assertFalse(
            ClashContributionDeclaration.objects.filter(participant=participant).exists()
        )

    def test_technique_the_character_cannot_perform_now_raises_unknown_action_ref(self) -> None:
        """A silenced Incantation caster cannot put a known technique into a clash (ADR-0167)."""
        seed_doubling_ladder()
        speech = CapabilityTypeFactory(name="speech", innate_level_tenths=10)
        incantation = TechniqueStyleFactory(name="Incantation")
        StyleCapabilityRequirementFactory(style=incantation, capability=speech)
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        sheet = CharacterSheetFactory()
        CharacterPathHistoryFactory(character=sheet, path=PathFactory(style=incantation))
        participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
        clash = ClashFactory(encounter=encounter, status=ClashStatus.ACTIVE)
        technique = TechniqueFactory(action_template=ActionTemplateFactory())
        CharacterTechniqueFactory(character=sheet, technique=technique)
        ref = ActionRef(
            backend=ActionBackend.COMBAT,
            clash_id=clash.pk,
            clash_action_slot=ClashActionSlot.FOCUSED,
        )
        declared = ClashContributionDeclaration.objects.filter(participant=participant)

        gag = ConditionTemplateFactory(name="Silenced")
        ConditionCapabilityEffectFactory(condition=gag, capability=speech, level_tenths=-100)
        apply_condition(sheet.character, gag)

        with self.assertRaises(ActionDispatchError) as ctx:
            dispatch_player_action(
                character=sheet.character, ref=ref, kwargs={"technique_id": technique.pk}
            )
        self.assertEqual(ctx.exception.code, ActionDispatchError.UNKNOWN_ACTION_REF)
        self.assertFalse(declared.exists())
