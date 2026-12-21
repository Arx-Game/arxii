"""Slice-4 end-to-end: Berserk rage blocks self-revert; RestoreSense unblocks it (#1111).

Proves the decoupled control invariant holds against the REAL Fury/Berserk +
RestoreSense system -- not a synthetic ``alters_behavior`` stand-in.

Tagged ``postgres`` because ``apply_condition(Berserk)`` hits the DISTINCT ON
path in ``conditions/services._build_bulk_context``.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import TestCase, tag
from evennia.objects.models import ObjectDB

from actions.constants import ResolutionPhase
from actions.definitions.forms import RevertFormAction, ShiftFormAction
from actions.definitions.social import RestoreSenseAction
from actions.types import PendingActionResolution, StepResult
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.test_helpers import (
    SeededLevelLadderMixin,
    force_check_outcome,
    make_check_double_recordable,
)
from world.conditions.constants import CompulsionResult
from world.conditions.factories import CompulsionFactory, CompulsionResistBandFactory
from world.conditions.services import apply_condition, has_condition
from world.forms.factories import (
    AlternateSelfFactory,
    CharacterFormFactory,
    CharacterFormStateFactory,
)
from world.forms.models import ActiveAlternateSelf, CharacterFormState, FormType
from world.forms.tests.test_views import _grant_at_will_shifting
from world.magic.factories import (
    BerserkConditionTemplateFactory,
    RestoreToSenseActionTemplateFactory,
)
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.traits.services import ensure_canonical_check_outcome


def _make_pending_resolution(*, success: bool = True) -> PendingActionResolution:
    """Minimal PendingActionResolution so the mocked check chain has a main_result."""
    check_result = MagicMock()
    check_result.success_level = 1 if success else -1
    check_result.outcome_name = "Success" if success else "Failure"
    check_result.outcome = None
    make_check_double_recordable(check_result)
    main_result = StepResult(step_label="main", check_result=check_result, consequence_id=None)
    return PendingActionResolution(
        template_id=1,
        character_id=1,
        target_difficulty=10,
        resolution_context_data={"character_id": 1, "challenge_instance_id": None},
        current_phase=ResolutionPhase.COMPLETE,
        main_result=main_result,
    )


@tag("postgres")
class AltSelfRageEndToEndTests(SeededLevelLadderMixin, TestCase):
    """shift -> rage -> a failed revert roll holds -> calm-down -> revert goes free."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # Calming down names a person, found among the people in the room, so she stands in one.
        room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        cls.character: ObjectDB = CharacterFactory(location=room)
        cls.sheet = CharacterSheetFactory(character=cls.character)

        # ShiftFormAction is gated behind the at_will_shifting capability (#1604).
        # This test uses the shift as scaffolding (not testing the gate), so grant
        # it up front — mirroring test_views.py.
        _grant_at_will_shifting(cls.sheet)

        # True form + state so assume/revert have return anchors.
        cls.true_form = CharacterFormFactory(
            character=cls.sheet, name="True", form_type=FormType.TRUE
        )
        CharacterFormStateFactory(character=cls.character.sheet_data, active_form=cls.true_form)

        # Alternate persona to shift into.
        cls.alt_persona = PersonaFactory(
            character_sheet=cls.sheet,
            persona_type=PersonaType.ALTERNATE,
            name="the Beast",
        )
        cls.alt_self = AlternateSelfFactory(character=cls.sheet, persona=cls.alt_persona)

        # REAL Berserk condition + Restore-to-Sense calm-down action.
        # Only a player character rolls against a compulsion; an NPC changes back freely.
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=cls.sheet), end_date=None
        )
        cls.berserk = BerserkConditionTemplateFactory()
        cls.failure = ensure_canonical_check_outcome("Failure")
        CompulsionResistBandFactory(
            compulsion=CompulsionFactory(condition=cls.berserk),
            outcome=cls.failure,
            result=CompulsionResult.COMPULSION_ACTS,
        )
        cls.check_cat = CheckCategoryFactory(name="Social")
        cls.check_type = CheckTypeFactory(name="Willpower", category=cls.check_cat)
        RestoreToSenseActionTemplateFactory(check_type=cls.check_type)

    def setUp(self):
        self.accrue_patcher = patch("world.scenes.action_services.accrue")
        self.accrue_patcher.start()
        self.addCleanup(self.accrue_patcher.stop)

    @patch("actions.effects.conditions.perform_check")
    @patch("world.scenes.action_services.start_action_resolution")
    def test_a_failed_revert_roll_holds_while_raging_and_calm_down_frees_it(
        self,
        mock_resolve: MagicMock,
        mock_check: MagicMock,
    ):
        """Full slice-4 lifecycle with the real Fury + RestoreSense system."""
        # The Calm effect reads the roll's outcome row to find a band; a mocked roll has none.
        mock_check.return_value = MagicMock(success_level=1, outcome=None)
        mock_resolve.return_value = _make_pending_resolution(success=True)

        # 1. Shift into the alt-self -- NOT in_control-gated; succeeds.
        shift = ShiftFormAction().run(self.character, alternate_self_id=self.alt_self.pk)
        self.assertTrue(shift.success, shift.message)

        self.sheet.refresh_from_db()
        self.assertEqual(self.sheet.active_persona, self.alt_persona)
        active = ActiveAlternateSelf.objects.get(character=self.sheet)
        self.assertEqual(active.alternate_self, self.alt_self)

        # 2. Apply the REAL Berserk condition (rage).
        result = apply_condition(
            self.character,
            self.berserk,
            severity=3,
            duration_rounds=3,
        )
        self.assertTrue(result.success, "apply_condition(Berserk) should succeed.")
        self.assertTrue(has_condition(self.character, self.berserk))
        self.assertFalse(self.character.sheet_data.in_control)

        # 3. The rage is a compulsion (#4802): changing back is a resist roll, never a
        # refusal, and a failed roll holds the shape.
        with force_check_outcome(self.failure):
            revert = RevertFormAction().run(self.character)
        self.assertFalse(revert.success, "a failed resist roll must hold the shape.")
        active = ActiveAlternateSelf.objects.get(character=self.sheet)
        self.assertEqual(active.alternate_self, self.alt_self)

        # 4. Calm-down: RestoreSenseAction removes Berserk. Since #1603 a social
        # execute() returns an ActionResult wrapping the PendingActionResolution
        # in ``data["resolution"]``; assert the resolution completed (the calm-down
        # ran to done). We don't assert ``calm.success`` because the resolution's
        # main-check tier is a real roll here, and the behavioral guarantee we
        # care about is the Berserk removal below (driven by the live
        # ``RemoveConditionOnCheck`` effect, not the resolution tier).
        calm = RestoreSenseAction().run(self.character, target=self.character)
        self.assertEqual(calm.data["resolution"].current_phase, ResolutionPhase.COMPLETE)

        self.assertFalse(has_condition(self.character, self.berserk))
        # Assert on the ``sheet_data`` instance the action dispatched on. ``in_control``
        # is a plain property reading the character's ``CharacterConditionHandler``
        # cache, which ``remove_condition`` invalidated, so it re-derives fresh here
        # without any manual cache-pop.
        assert_sheet = self.character.sheet_data
        self.assertTrue(assert_sheet.in_control)

        # 5. Revert now goes ahead with no roll: the compulsion went with Berserk.
        revert2 = RevertFormAction().run(self.character)
        self.assertTrue(revert2.success, revert2.message)

        state = CharacterFormState.objects.get(character=self.character.sheet_data)
        self.assertEqual(state.active_form, self.true_form)
        self.sheet.refresh_from_db()
        self.assertEqual(self.sheet.active_persona, self.sheet.primary_persona)
        active = ActiveAlternateSelf.objects.get(character=self.sheet)
        self.assertIsNone(active.alternate_self)
