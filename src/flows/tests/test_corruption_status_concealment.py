"""A disguise hides how corruption looks on the Status line, never what it triggers (#5403)."""

from django.test import TestCase, tag
from evennia.utils.ansi import strip_ansi

from actions.registry import get_action
from evennia_extensions.factories import RoomProfileFactory
from world.checks.factories import CheckTypeFactory
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_every_check_outcome
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.forms.factories import CharacterFormFactory
from world.forms.models import (
    ConcealmentLevel,
    DetailsBox,
    FormType,
    HiddenFeature,
    LookOutcomeAward,
)
from world.forms.services import apply_disguise
from world.magic.factories import ResonanceFactory
from world.roster.factories import RosterEntryFactory
from world.scenes.factories import SceneFactory
from world.scenes.services import create_mask
from world.traits.factories import CheckSystemSetupFactory, ensure_level_ladder
from world.traits.models import CheckOutcome

CORRUPTION_LINE = "<corruption shows on the skin>"
TIRED_LINE = "<looks worn out>"


@tag("regression")
class CorruptionStatusConcealmentTests(TestCase):
    """Regression for #5403.

    Alice carries corruption that shows on her body and a plain visible condition. Bob and
    Carol look at her in the Lantern, bare and then in a mask and a kit that conceals the most.
    """

    def setUp(self) -> None:
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        self.success = CheckOutcome.objects.get(name="Success")
        self.failure = CheckOutcome.objects.get(name="Failure")
        LookOutcomeAward.objects.create(outcome_tier=self.success, detail_chance_percent=100)
        room = RoomProfileFactory().objectdb
        self.bob = RosterEntryFactory().character_sheet.character
        self.bob.move_to(room, quiet=True)
        self.carol = RosterEntryFactory().character_sheet.character
        self.carol.move_to(room, quiet=True)
        self.alice_sheet = RosterEntryFactory().character_sheet
        self.alice = self.alice_sheet.character
        self.alice.move_to(room, quiet=True)
        SceneFactory(room=room)
        corruption = ConditionTemplateFactory(
            name="<corrupted>",
            is_visible_to_others=True,
            observer_description=CORRUPTION_LINE,
            corruption_resonance=ResonanceFactory(name="<corrupt resonance>"),
        )
        tired = ConditionTemplateFactory(
            name="<worn out>", is_visible_to_others=True, observer_description=TIRED_LINE
        )
        self.corruption = corruption
        ConditionInstanceFactory(target=self.alice, condition=corruption)
        ConditionInstanceFactory(target=self.alice, condition=tired)

    def _put_the_mask_on(self) -> None:
        create_mask(self.alice_sheet, name="Stag Mask")
        kit = CharacterFormFactory(
            character=self.alice_sheet, form_type=FormType.DISGUISE, is_player_created=True
        )
        apply_disguise(self.alice, kit, concealment_level=ConcealmentLevel.FULL)

    def _status(self, outcome: CheckOutcome, actor=None) -> str:
        with force_every_check_outcome(outcome):
            result = get_action("look").run(actor or self.bob, target=self.alice)
        message = strip_ansi(result.message)
        return next((line for line in message.splitlines() if line.startswith("Status:")), "")

    def test_a_disguise_hides_the_look_of_corruption_and_a_good_look_sees_through(self) -> None:
        bare = self._status(self.failure)
        self.assertIn(CORRUPTION_LINE, bare)
        self.assertIn(TIRED_LINE, bare)

        self._put_the_mask_on()

        hidden = self._status(self.failure)
        self.assertNotIn(CORRUPTION_LINE, hidden)
        self.assertIn(TIRED_LINE, hidden)
        self.assertEqual(self._status(self.failure), hidden)

        # One roll a scene: Bob's failed look stands, so Carol is the one who sees through.
        seen = self._status(self.success, actor=self.carol)
        self.assertIn(CORRUPTION_LINE, seen)
        self.assertIn(TIRED_LINE, seen)

        # She reads her own face whole.
        self.assertIn(CORRUPTION_LINE, self._status(self.failure, actor=self.alice))

    def test_a_plain_mask_that_says_how_hides_the_look_of_corruption(self) -> None:
        mask = create_mask(self.alice_sheet, name="Stag Mask")
        box = DetailsBox.objects.create(persona=mask)
        HiddenFeature.objects.create(
            box=box, corruption_condition=self.corruption, how="<under paint>"
        )

        hidden = self._status(self.failure)
        self.assertNotIn(CORRUPTION_LINE, hidden)
        self.assertIn(TIRED_LINE, hidden)

        seen = self._status(self.success, actor=self.carol)
        self.assertIn(CORRUPTION_LINE, seen)
