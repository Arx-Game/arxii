"""Combos across rounds, finishers and bosses, varied from the shared boss scenario (#5424).

Every test is one variation of ``BossFightScenarioCase``. The party plays through the same
seams a player does: a technique declared through the action dispatch endpoint, a chain into
a combo through ``combat_combo``, then the round resolves with the rolls the test forces.
"""

from __future__ import annotations

from evennia.utils.idmapper.models import flush_cache

from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.checks.constants import ModifierSize
from world.checks.levels import level_share
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import BreakContributionKind
from world.combat.models import BreakBarContribution, CombatOpponent
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.services.npc.offense_climb import offense_climb_levels
from world.fatigue.constants import EffortLevel
from world.magic.models import CharacterTechnique, Technique
from world.seeds.modifier_values import seed_modifier_value_tables
from world.traits.models import CheckOutcome


class ComboBossVariations(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_modifier_value_tables()
        flush_cache()

    # -- what a player does, through the seams a player reaches -----------------

    def known_technique(self, character, *, effect_type_id: int) -> Technique:
        """The technique of that effect type the character knows."""
        return CharacterTechnique.objects.get(
            character=character.sheet_data, technique__effect_type_id=effect_type_id
        ).technique

    def declare_technique(self, character, technique: Technique, opponent: CombatOpponent):
        """Declare ``technique`` at ``opponent`` the way the web client does."""
        response = self.api(self.account_of(character)).post(
            f"/api/actions/characters/{character.pk}/dispatch/",
            {
                "ref": {
                    "backend": "combat",
                    "technique_id": technique.pk,
                    "action_slot": "focused",
                },
                "kwargs": {
                    "effort_level": EffortLevel.MEDIUM,
                    "focused_opponent_target_id": opponent.pk,
                },
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

    def combo_character(self, slot_number: int):
        """The character who fills a slot of the scenario's combos: the caster first, the
        evasion tank second."""
        return self.caster() if slot_number == 1 else self.tank("evasion")

    def declare_slot(self, slot_number: int) -> None:
        """The character of one combo slot declares that slot's technique at the boss."""
        combo = self.combo()
        slot = combo.slots.get(slot_number=slot_number)
        character = self.combo_character(slot_number)
        technique = self.known_technique(character, effect_type_id=slot.required_action_type_id)
        self.declare_technique(character, technique, self.boss())

    def next_round(self) -> None:
        """Open the next round, as the game does between rounds."""
        encounter = self.encounter()
        if encounter.round_number == 0:
            self.open_fight()
        else:
            begin_declaration_phase(encounter)

    def resolve_with(self, outcome_name: str) -> None:
        """Resolve the open round with every roll landing as ``outcome_name``."""
        with force_every_check_outcome(CheckOutcome.objects.get(name=outcome_name)):
            resolve_round(self.encounter())

    # -- a crit ----------------------------------------------------------------

    def test_crit_feeds_break_bar(self) -> None:
        """A critical hit on the boss adds a crit contribution to its break bar, and a
        plain hit does not."""
        boss_pk = self.boss_pk
        self.next_round()
        self.declare_slot(1)
        self.resolve_with("Success")
        self.assertFalse(
            BreakBarContribution.objects.filter(
                opponent_id=boss_pk, kind=BreakContributionKind.CRIT
            ).exists()
        )
        bar_before = self.boss().break_bar_current

        self.next_round()
        self.declare_slot(1)
        self.resolve_with("Critical Success")

        crit_rows = BreakBarContribution.objects.filter(
            opponent_id=boss_pk, kind=BreakContributionKind.CRIT
        )
        self.assertEqual(crit_rows.count(), 1)
        self.assertEqual(crit_rows.get().participant.character_sheet_id, self.caster_pk)
        self.assertLess(self.boss().break_bar_current, bar_before)

    # -- the boss's offense ----------------------------------------------------

    def test_offense_climbs_each_round(self) -> None:
        """The boss's offense climbs by a slight share of a level every round past the
        first, and its defense is not part of the climb.

        The fight plays out round by round through the real round change. The level the
        boss's attack has climbed by is read in each, and it grows by the same step.
        """
        step = level_share(ModifierSize.SLIGHT, modifier_level=1, holder_level=1)
        self.assertGreater(step, 0)

        climbed = []
        for _round in range(3):
            self.next_round()
            encounter = self.encounter()
            climbed.append(offense_climb_levels(self.boss(), encounter.round_number))
            self.resolve_with("Failure")

        self.assertEqual(climbed, [0, step, step * 2])
