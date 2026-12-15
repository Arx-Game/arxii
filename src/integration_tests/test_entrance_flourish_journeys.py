"""Journeys for the entrance and its flourish (#1339, #2183, #5350): ``entry``,
``entry <technique>[=<aim>]`` and ``entry flourish <resonance>``.

Kit makes an entrance in the Lantern during a scene. A good entrance opens an offer to
declare a resonance, and ``entry flourish Embers`` pays it out. The lines are typed through the
command handler, so the shared parser reads them.
"""

from __future__ import annotations

from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_check_outcome
from world.combat.models import CombatEncounter
from world.magic.entry_flourish import PendingEntryFlourishOffer
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    ResonanceFactory,
    TechniqueFactory,
)
from world.magic.models import CharacterResonance
from world.scenes.factories import InteractionFactory, SceneFactory, SceneParticipationFactory
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome

NO_OFFER = "You have no pending flourish offer."


class MakingAnEntrance(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.room = self.make_room("The Lantern")
        self.kit = self.make_player("Kit", room=self.room)
        self.fighter = self.make_player("Fighter", room=self.room)
        self.scene = SceneFactory(is_active=True, room=self.room)
        for player in (self.kit, self.fighter):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(player))
        # A target is in the scene once she has posed in it (#5288).
        InteractionFactory(persona=self.fighter.sheet_data.primary_persona, scene=self.scene)

        self.embers = ResonanceFactory(name="Embers")
        CharacterResonanceFactory(character_sheet=self.kit.sheet_data, resonance=self.embers)
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        ActionTemplateFactory(name="Entrance", check_type=check_type, grants_entry_flourish=True)
        self.technique = TechniqueFactory(
            name="Cinder Bow",
            anima_cost=1,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        CharacterTechniqueFactory(character=self.kit.sheet_data, technique=self.technique)
        CharacterAnimaFactory(character=self.kit.sheet_data, current=20, maximum=30)

    def balance(self) -> int:
        return CharacterResonance.objects.get(
            character_sheet=self.kit.sheet_data, resonance=self.embers
        ).balance

    def offers(self) -> int:
        return PendingEntryFlourishOffer.objects.filter(character_sheet=self.kit.sheet_data).count()

    def test_a_good_entrance_opens_an_offer_and_the_flourish_pays_it(self) -> None:
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            told = self.telnet(self.kit, "entry")
        self.assertIn("Use |wentry flourish <resonance>|n to declare your entrance.", told)
        self.assertEqual(self.offers(), 1)

        told = self.telnet(self.kit, "entry flourish Embers")

        self.assertIn("Your Embers fills the room as you announce your arrival.", told)
        self.assertGreater(self.balance(), 0)
        self.assertEqual(self.offers(), 0)

    def test_a_flourish_with_no_offer_is_refused_and_writes_no_grant(self) -> None:
        self.assertIn(NO_OFFER, self.telnet(self.kit, "entry flourish Embers"))
        self.assertEqual(self.balance(), 0)

    def test_a_flourish_names_a_resonance_that_exists(self) -> None:
        PendingEntryFlourishOffer.objects.create(character_sheet=self.kit.sheet_data)
        self.assertIn("'Nonesuch' not found.", self.telnet(self.kit, "entry flourish Nonesuch"))
        self.assertEqual(self.offers(), 1)

    def test_an_entrance_names_a_technique_she_knows_and_a_face_in_the_scene(self) -> None:
        self.assertIn("'NotATechnique' not found.", self.telnet(self.kit, "entry NotATechnique"))
        self.assertIn("'Nobody' not found.", self.telnet(self.kit, "entry Cinder Bow=Nobody"))
        self.assertEqual(self.offers(), 0)

    def test_a_known_technique_is_the_entrance_and_a_face_in_the_scene_is_its_aim(self) -> None:
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            told = self.telnet(self.kit, "entry Cinder Bow")
        self.assertIn("Your entrance commands the room.", told)
        self.assertEqual(self.offers(), 1)

        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            told = self.telnet(self.kit, "entry Cinder Bow=Fighter")
        self.assertIn("Your entrance erupts into open combat!", told)
        self.assertTrue(CombatEncounter.objects.filter(scene=self.scene).exists())

    def test_a_flourish_names_a_resonance_by_number_or_in_any_case(self) -> None:
        for typed in (str(self.embers.pk), "embers", "EMBERS"):
            with self.subTest(typed=typed):
                PendingEntryFlourishOffer.objects.update_or_create(
                    character_sheet=self.kit.sheet_data, defaults={"scene": None}
                )
                told = self.telnet(self.kit, f"entry flourish {typed}")
                self.assertIn("Your Embers fills the room", told)
        self.assertIn("'999999' not found.", self.telnet(self.kit, "entry flourish 999999"))

    def test_a_flourish_may_name_a_resonance_she_has_not_claimed_yet(self) -> None:
        """The flourish earns it (#5308), so the line binds it rather than refusing."""
        ResonanceFactory(name="Frost")
        PendingEntryFlourishOffer.objects.create(character_sheet=self.kit.sheet_data)
        told = self.telnet(self.kit, "entry flourish Frost")
        self.assertIn("Your Frost fills the room as you announce your arrival.", told)
