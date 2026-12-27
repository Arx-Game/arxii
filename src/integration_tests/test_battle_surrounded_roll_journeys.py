"""Journey for the roll made when a character in a battle is isolated (#1733, #5373).

Mira fights in a battle and stands in a room with an open scene. Her Strike fails, and being
isolated she rolls the Surrounded entry pool. The roll is forced to Success so the journey
runs on the fast tier (a Failure applies the Surrounded condition, which needs Postgres).
The room reads the roll as a row of the scene with the roll's check line, as for every other
pool roll, and Surrounded does not apply.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import override_settings

from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from world.battles.constants import BattleActionKind, BattleSideRole
from world.battles.resolution import resolve_battle_round
from world.battles.services import (
    add_place,
    add_side,
    add_unit,
    begin_battle_round,
    create_battle,
    declare_battle_action,
    enlist_participant,
)
from world.checks.test_helpers import force_check_outcome, make_check_result
from world.conditions.services import get_active_conditions
from world.magic.factories import CharacterAnimaFactory, CharacterTechniqueFactory, TechniqueFactory
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckOutcome, ResultChart
from world.vitals.factories import CharacterVitalsFactory, ensure_surrounded_content


@override_settings(SEED_SAMPLE_CONTENT=True)  # ensure_surrounded_content gates on #2698
class AnIsolatedFighterRollsToBeSurrounded(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.content = ensure_surrounded_content()
        self.room = self.make_room("The Gates")
        self.mira = self.make_player("Mira", room=self.room)
        self.wren = self.make_player("Wren", room=self.room)
        self.scene = SceneFactory(room=self.room)
        SceneParticipationFactory(scene=self.scene, account=self.account_of(self.mira))
        SceneParticipationFactory(scene=self.scene, account=self.account_of(self.wren))
        self.watch(self.mira, self.wren)
        sheet = self.mira.sheet_data
        CharacterVitalsFactory(character_sheet=sheet)
        technique = TechniqueFactory(action_template=ActionTemplateFactory(), damage_profile=False)
        CharacterTechniqueFactory(character=sheet, technique=technique)
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        battle = create_battle(name="The Gates Fall")
        side = add_side(battle=battle, role=BattleSideRole.ATTACKER)
        place = add_place(battle=battle, name="The Gates")
        unit = add_unit(battle=battle, side=side, name="Foes", descriptor="infantry")
        participant = enlist_participant(
            battle=battle, character_sheet=sheet, side=side, place=place
        )
        self.battle_round = begin_battle_round(battle=battle)
        declare_battle_action(
            participant=participant,
            action_kind=BattleActionKind.STRIKE,
            technique=technique,
            target_unit=unit,
        )

    def test_the_room_reads_the_entry_roll_as_a_row_with_its_check_line(self) -> None:
        success = CheckOutcome.objects.get(name="Success")
        with (
            patch("world.battles.resolution.resolve_battle_technique") as strike,
            force_check_outcome(success),
        ):
            strike.return_value = make_check_result(-10)
            resolve_battle_round(battle_round=self.battle_round)

        for onlooker in (self.mira, self.wren):
            frames = [
                kwargs["interaction"][1]
                for _args, kwargs in self.mailbox(onlooker).calls
                if "interaction" in kwargs
            ]
            lines = [line for frame in frames for line in frame["check_lines"]]
            self.assertEqual(len(lines), 1, f"{onlooker.key}: {frames}")
            self.assertEqual(lines[0]["success_level_name"], "Success")
        self.assertFalse(
            get_active_conditions(self.mira, condition=self.content["condition"]).exists()
        )
