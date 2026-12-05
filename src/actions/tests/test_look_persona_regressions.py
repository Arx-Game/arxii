"""What a look or glance must refuse (#5403).

A face that is not the one worn is not connected to the one that is, and a look a reaction
cancels rolls nothing and shows nothing.
"""

from django.test import TestCase, tag

from actions.definitions.perception import LOOK_NOT_VISIBLE_MESSAGE
from actions.persona_menu import build_persona_menu
from actions.registry import get_action
from evennia_extensions.factories import AccountFactory, ObjectDBFactory, RoomProfileFactory
from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.factories import (
    FlowDefinitionFactory,
    FlowStepDefinitionFactory,
    TriggerDefinitionFactory,
    TriggerFactory,
)
from world.checks.factories import CheckTypeFactory
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_every_check_outcome
from world.forms.constants import MarkingKind
from world.forms.models import DetailsBox, HiddenFeature, LookOutcomeAward, LookResult
from world.forms.services.markings import grant_marking
from world.items.constants import BodyRegion
from world.roster.factories import RosterEntryFactory
from world.scenes.factories import SceneFactory
from world.scenes.services import create_mask, record_persona_discovery
from world.traits.factories import CheckSystemSetupFactory, ensure_level_ladder
from world.traits.models import CheckOutcome


@tag("regression")
class OldFaceLookTests(TestCase):
    """Regression for #5403.

    Rook is remembered by two faces in the Lantern: his own, on an old pose, and a stag
    mask. Wren can click either.
    """

    def setUp(self) -> None:
        room = RoomProfileFactory().objectdb
        self.viewer_sheet = RosterEntryFactory().character_sheet
        self.viewer = self.viewer_sheet.character
        self.viewer.move_to(room, quiet=True)
        self.sheet = RosterEntryFactory().character_sheet
        self.rook = self.sheet.character
        self.rook.move_to(room, quiet=True)
        self.own_face = self.sheet.primary_persona

    def _wear_the_mask(self):
        return create_mask(self.sheet, name="Stag Mask")

    def _take_it_off(self) -> None:
        self.sheet.active_persona = self.own_face
        self.sheet.save(update_fields=["active_persona"])

    def _run(self, key: str, actor, persona):
        return get_action(key).run(actor, target_persona_id=persona.pk)

    def _assert_refused(self, persona) -> None:
        for key in ("look", "glance"):
            result = self._run(key, self.viewer, persona)
            self.assertFalse(result.success, key)
            self.assertEqual(result.message, LOOK_NOT_VISIBLE_MESSAGE)
            self.assertFalse(result.data)
        menu = build_persona_menu(self.viewer, persona)
        self.assertEqual([item.key for item in menu.items], ["look", "mute", "block"])
        self.assertFalse(menu.items[0].available)
        self.assertEqual(menu.items[0].reason, LOOK_NOT_VISIBLE_MESSAGE)

    def test_his_own_face_does_not_show_the_mask_he_wears(self) -> None:
        self._wear_the_mask()
        self._assert_refused(self.own_face)

    def test_an_old_mask_does_not_show_the_face_under_it(self) -> None:
        mask = self._wear_the_mask()
        self._take_it_off()
        self._assert_refused(mask)

    def test_the_face_he_wears_is_answered(self) -> None:
        mask = self._wear_the_mask()
        self.assertTrue(self._run("look", self.viewer, mask).success)
        self.assertTrue(build_persona_menu(self.viewer, mask).items[0].available)

    def test_he_staff_and_a_viewer_who_knows_both_are_answered(self) -> None:
        mask = self._wear_the_mask()
        self.assertTrue(self._run("look", self.rook, self.own_face).success)

        staff = RosterEntryFactory().character_sheet.character
        staff.move_to(self.rook.location, quiet=True)
        staff.db_account = AccountFactory(is_staff=True)
        self.assertTrue(self._run("look", staff, self.own_face).success)

        record_persona_discovery(mask, self.own_face, self.viewer_sheet)
        self.assertTrue(self._run("look", self.viewer, self.own_face).success)
        self.assertTrue(build_persona_menu(self.viewer, self.own_face).items[0].available)

    def test_an_unseen_target_is_never_named(self) -> None:
        self.rook.move_to(RoomProfileFactory().objectdb, quiet=True)
        for key in ("look", "glance"):
            result = get_action(key).run(self.viewer, target=self.rook)
            self.assertEqual(result.message, LOOK_NOT_VISIBLE_MESSAGE)


@tag("regression")
class CancelledExamineTests(TestCase):
    """Regression for #5403.

    A reaction in the Lantern cancels examining Rook, whose mask hides a marking.
    """

    def setUp(self) -> None:
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        self.success = CheckOutcome.objects.get(name="Success")
        LookOutcomeAward.objects.create(outcome_tier=self.success, detail_chance_percent=100)
        room = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
        self.viewer = RosterEntryFactory().character_sheet.character
        self.viewer.move_to(room, quiet=True)
        sheet = RosterEntryFactory().character_sheet
        self.rook = sheet.character
        self.rook.move_to(room, quiet=True)
        marking = grant_marking(
            sheet, body_region=BodyRegion.NECK, kind=MarkingKind.TATTOO, name="<marking>"
        )
        box = DetailsBox.objects.create(persona=create_mask(sheet, name="Stag Mask"))
        HiddenFeature.objects.create(box=box, marking=marking, how="<how>")
        SceneFactory(room=room)

        flow = FlowDefinitionFactory()
        FlowStepDefinitionFactory(
            flow=flow,
            parent_id=None,
            action=FlowActionChoices.CANCEL_EVENT,
            parameters={},
            variable_name="",
        )
        definition = TriggerDefinitionFactory(
            event_name=EventName.EXAMINE_PRE, flow_definition=flow
        )
        TriggerFactory(trigger_definition=definition, obj=room)
        room.trigger_handler.refresh()

    def _run(self, key: str):
        with force_every_check_outcome(self.success):
            return get_action(key).run(self.viewer, target=self.rook)

    def test_a_cancelled_look_rolls_nothing(self) -> None:
        result = self._run("look")
        self.assertEqual((result.success, result.message), (True, ""))
        self.assertFalse(LookResult.objects.exists())

    def test_a_cancelled_glance_shows_nothing(self) -> None:
        result = self._run("glance")
        self.assertEqual((result.success, result.message), (True, ""))
        self.assertFalse(result.data)
