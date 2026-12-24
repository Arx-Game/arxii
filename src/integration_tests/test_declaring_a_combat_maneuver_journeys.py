"""Journeys for the typed ``combat`` maneuver lines (#5350): use, joust, yield, disengage,
interpose and combo.

Mira and Tomas are played fighters in one declaring round-1 party fight in "The Road", against
a Bandit Captain. Mira holds a Tonic and knows the technique Lance Strike. Each line is typed
through the command handler, so the shared parser reads it and the action answers.
"""

from __future__ import annotations

from django.test import tag

from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.combat.constants import CombatManeuver, ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ComboDefinitionFactory,
)
from world.combat.models import CombatRoundAction
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.magic.factories import CharacterTechniqueFactory, TechniqueFactory
from world.scenes.constants import RoundStatus
from world.scenes.persona_display import resolve_display_for_viewer
from world.scenes.services import create_mask
from world.vitals.models import CharacterVitals

# actions.definitions.combat_maneuvers and .duels
NOT_IN_A_DUEL = "You are not in a duel."
NOT_ENGAGED = "You are not engaged in a duel."
NO_ACTION_YET = "You have not declared an action yet."
ONLY_IN_A_DUEL = "Cannot joust: only valid in a duel."
NOT_YOURSELF = "Cannot interpose yourself."


class DeclaringACombatManeuver(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.road = self.make_room("The Road")
        self.mira = self.make_player("Mira", room=self.road)
        self.tomas = self.make_player("Tomas", room=self.road)
        for player in (self.mira, self.tomas):
            CharacterVitals.objects.create(
                character_sheet=player.sheet_data, health=100, max_health=100, base_max_health=100
            )
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.road
        )
        self.mira_seat = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.mira.sheet_data,
            status=ParticipantStatus.ACTIVE,
        )
        self.tomas_seat = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.tomas.sheet_data,
            status=ParticipantStatus.ACTIVE,
        )
        self.captain = CombatOpponentFactory(encounter=self.encounter, name="Bandit Captain")
        self.tonic = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Tonic"),
            game_object=ObjectDBFactory(db_key="Tonic", location=self.mira),
        )
        self.lance_strike = TechniqueFactory(name="Lance Strike")
        CharacterTechniqueFactory(character=self.mira.sheet_data, technique=self.lance_strike)

    def declared(self) -> CombatRoundAction | None:
        return CombatRoundAction.objects.filter(participant=self.mira_seat, round_number=1).first()

    def test_using_an_item_declares_it_with_no_target_an_ally_or_an_opponent(self) -> None:
        self.assertIn("You use Tonic.", self.telnet(self.mira, "combat use Tonic"))
        action = self.declared()
        self.assertEqual(action.maneuver, CombatManeuver.USE_ITEM)
        self.assertIsNone(action.focused_ally_target)
        self.assertIsNone(action.focused_opponent_target)

        self.assertIn("You use Tonic.", self.telnet(self.mira, "combat use Tonic on Tomas"))
        action = self.declared()
        self.assertEqual(action.focused_ally_target, self.tomas_seat)
        self.assertIsNone(action.focused_opponent_target)

        told = self.telnet(self.mira, "combat use Tonic on Bandit Captain")
        self.assertIn("You use Tonic.", told)
        action = self.declared()
        self.assertEqual(action.focused_opponent_target, self.captain)
        self.assertIsNone(action.focused_ally_target)

    def test_using_what_is_not_held_or_on_no_one_is_refused_by_name(self) -> None:
        self.assertIn("'Elixir' not found.", self.telnet(self.mira, "combat use Elixir"))
        self.assertIn("'Nobody' not found.", self.telnet(self.mira, "combat use Tonic on Nobody"))
        self.assertIsNone(self.declared())
        self.assertIn("combat use <item> [on <who>]", self.telnet(self.mira, "combat use"))

    def test_a_joust_reads_with_or_without_the_word_with_and_waits_on_a_duel(self) -> None:
        for line in ("combat joust with Lance Strike", "combat joust Lance Strike"):
            with self.subTest(line=line):
                self.assertIn(ONLY_IN_A_DUEL, self.telnet(self.mira, line))
        self.assertIn("'Nothing' not found.", self.telnet(self.mira, "combat joust Nothing"))
        self.assertIn("combat joust", self.telnet(self.mira, "combat joust"))
        self.assertIsNone(self.declared())

    def test_yielding_and_disengaging_outside_a_duel_are_refused(self) -> None:
        self.assertIn(NOT_IN_A_DUEL, self.telnet(self.mira, "combat yield"))
        self.assertIn(NOT_ENGAGED, self.telnet(self.mira, "combat disengage"))

    def test_interposing_names_an_ally_or_none_and_never_yourself(self) -> None:
        self.assertIn("You stand ready to interpose.", self.telnet(self.mira, "combat interpose"))
        told = self.telnet(self.mira, "combat interpose Tomas")
        self.assertIn("You stand ready to interpose.", told)
        self.assertEqual(self.declared().focused_ally_target, self.tomas_seat)
        self.assertIn(NOT_YOURSELF, self.telnet(self.mira, "combat interpose Mira"))
        self.assertIn("'Nobody' not found.", self.telnet(self.mira, "combat interpose Nobody"))

    @tag("regression")
    def test_a_masked_ally_answers_to_the_words_the_room_list_shows(self) -> None:
        """Regression for #5703. The words shown for a mask named nobody in a fight."""
        mask = create_mask(self.tomas.sheet_data, name="Grey Mask")
        shown, _ = resolve_display_for_viewer(mask, viewer_sheet=self.mira.sheet_data)
        self.assertIn("wearing a Grey Mask", shown)
        for name in (shown, "Grey Mask"):
            with self.subTest(name=name):
                told = self.telnet(self.mira, f"combat interpose {name}")
                self.assertIn("You stand ready to interpose.", told)
                self.assertEqual(self.declared().focused_ally_target, self.tomas_seat)
                CombatRoundAction.objects.all().delete()
        self.assertIn("'Tomas' not found.", self.telnet(self.mira, "combat interpose Tomas"))

    def test_a_combo_needs_a_combo_that_exists_and_an_action_declared(self) -> None:
        self.assertIn("'Whirlwind' not found.", self.telnet(self.mira, "combat combo Whirlwind"))
        ComboDefinitionFactory(name="Whirlwind")
        self.assertIn(NO_ACTION_YET, self.telnet(self.mira, "combat combo Whirlwind"))
        self.assertIn("combat combo <combo>", self.telnet(self.mira, "combat combo"))
