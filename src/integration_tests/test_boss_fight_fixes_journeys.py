"""Fix variations of the shared boss scenario (#5424, the fixes after the defense task).

Four decisions, each a variation of ``BossFightScenarioCase``:

1. The grade of an NPC blow caps the toughness roll the defender answers it with; it never
   floors it. An NPC Success caps the roll at Success, so it cannot crit. An NPC crit caps it at
   Partial Success, so the damage level does not drop.
2. A fall and a resolved trap's harm are flat amounts that meet toughness, as a poison's tick
   does. Exhaustion strain is a cost the character pays, not a blow, and does not.
3. A botch immunity is yes or no. A condition stage's severity multiplier below 1 never lowers it
   to nothing.

What is expected comes from those decisions: two rolls that are capped to the same grade deal
the same damage, a mitigated amount is less than the amount, and an exact amount is exact.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.test import override_settings, tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.areas.positioning.constants import PositionKind
from world.areas.positioning.models import Position
from world.areas.positioning.plummet import begin_plummet
from world.areas.positioning.plummet_content import ensure_fall_content
from world.areas.positioning.services import force_move_to_position
from world.checks.constants import BOTCH_SUCCESS_LEVEL_MAX, ModifierSize
from world.checks.factories import CheckTypeFactory
from world.checks.services import perform_check
from world.checks.test_helpers import force_check_outcome, make_check_result
from world.classes.factories import CharacterClassLevelFactory
from world.combat.models import CombatOpponentAction, CombatParticipant
from world.combat.services import _resolve_npc_action
from world.conditions.factories import ConditionInstanceFactory, ConditionStageFactory
from world.conditions.models import ConditionModifierEffect
from world.covenants.models import CharacterCovenantRole, CovenantRoleBonus
from world.fatigue.services import apply_exhaustion_damage
from world.magic.factories import wire_audere_power_multipliers
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import ModifierTarget
from world.seeds.modifier_values import seed_modifier_value_tables
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

CHARACTER_LEVEL = 3
STRENGTH = 30
#: Health that no blow of these tests can take: only what a blow took is read.
HEALTH = 1000
#: The level of the foe whose blow it is.
FOE_LEVEL = 4
SUCCESS, PARTIAL, FAILURE, CRIT = 1, 0, -1, 2
#: A defense roll that misses by one step makes the NPC blow a Success, by two a crit.
NPC_SUCCESS_DEFENSE, NPC_CRIT_DEFENSE = PARTIAL, FAILURE
#: What each level of a fall costs. Three levels (the starting one and two descents) come to 30,
#: a damage level a level 3 character's toughness meets.
FALL_PER_LEVEL = 10
FALL_LEVELS = 3


class FixVariations(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_modifier_value_tables()
        strength = StatTraitFactory(name="strength")
        for pk in (cls.unthreaded_pk, *cls.tank_pks.values()):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            CharacterClassLevelFactory(character=sheet, level=CHARACTER_LEVEL)
            sheet.invalidate_class_level_cache()
            CharacterTraitValueFactory(character=sheet, trait=strength, value=STRENGTH)
            vitals = CharacterVitals.objects.get(character_sheet=sheet)
            vitals.health = vitals.max_health = vitals.base_max_health = HEALTH
            vitals.save()
        flush_cache()

    # -- helpers ------------------------------------------------------------------------

    def health(self, character) -> int:
        return CharacterVitals.objects.get(character_sheet=character.sheet_data).health

    def reset_health(self, character) -> None:
        vitals = CharacterVitals.objects.get(character_sheet=character.sheet_data)
        vitals.health = HEALTH
        vitals.save(update_fields=["health"])

    def toughen(self, character) -> None:
        """A vow bonus on toughness, the largest size, on the character's engaged role."""
        role = CharacterCovenantRole.objects.get(
            character_sheet=character.sheet_data, engaged=True
        ).covenant_role
        CovenantRoleBonus.objects.create(
            covenant_role=role,
            modifier_target=ModifierTargetFactory(
                name="toughness", category=ModifierCategoryFactory(name="combat")
            ),
            bonus_per_level=1,
            size=ModifierSize.MASSIVE,
        )
        flush_cache()

    def blow_taken(self, character, *, defense: int, toughness: int) -> int:
        """Health ``character`` loses to the boss's blow when her defense roll lands at
        ``defense`` and the toughness roll she answers a landed blow with lands at ``toughness``."""
        for level in (FAILURE, PARTIAL, SUCCESS, CRIT):
            make_check_result(level)  # every grade a roll can be capped to has an outcome row
        rolls = iter((defense, toughness))

        def roll(*_args: object, **_kwargs: Any):
            return make_check_result(next(rolls))

        self.reset_health(character)
        shown_before = len(self.mailbox(character).rows)
        encounter = self.encounter()
        action = CombatOpponentAction.objects.create(
            opponent=self.boss(),
            round_number=encounter.round_number,
            threat_entry=self.threat("blow"),
        )
        participant = CombatParticipant.objects.get(
            character_sheet=character.sheet_data, encounter=encounter
        )
        action.targets.add(participant)
        _resolve_npc_action(self.boss(), action, None, roll)
        taken = HEALTH - self.health(character)
        shown = self.mailbox(character).rows[shown_before:]
        self.assertTrue(
            any(f"strikes {character.key} for {taken} damage." in row for row in shown),
            f"the line naming {taken} damage was never shown. Shown: {shown}",
        )
        return taken

    def open_fight_at_foe_level(self) -> None:
        boss = self.boss()
        boss.level = FOE_LEVEL
        boss.save()
        self.open_fight()

    # -- decision 1: the NPC grade caps the toughness roll ------------------------------

    @tag("regression")
    def test_npc_crit_caps_toughness_roll(self) -> None:
        """Regression for #5424.

        An NPC crit caps the defender's toughness roll at Partial Success: a roll of Success
        or a crit deals what a Partial Success deals, and a roll that failed is not lifted. An
        NPC Success caps it at Success: a crit deals what a Success deals, and the Success still
        takes damage off a Partial Success. The NPC's grade never changes the damage level."""
        character = self.unthreaded()
        self.open_fight_at_foe_level()

        crit_partial = self.blow_taken(character, defense=NPC_CRIT_DEFENSE, toughness=PARTIAL)
        crit_success = self.blow_taken(character, defense=NPC_CRIT_DEFENSE, toughness=SUCCESS)
        crit_crit = self.blow_taken(character, defense=NPC_CRIT_DEFENSE, toughness=CRIT)
        crit_failure = self.blow_taken(character, defense=NPC_CRIT_DEFENSE, toughness=FAILURE)
        success_partial = self.blow_taken(character, defense=NPC_SUCCESS_DEFENSE, toughness=PARTIAL)
        success_success = self.blow_taken(character, defense=NPC_SUCCESS_DEFENSE, toughness=SUCCESS)
        success_crit = self.blow_taken(character, defense=NPC_SUCCESS_DEFENSE, toughness=CRIT)

        self.assertEqual(crit_success, crit_partial, "an NPC crit caps a Success at Partial")
        self.assertEqual(crit_crit, crit_partial, "an NPC crit caps a crit at Partial")
        self.assertEqual(crit_failure, crit_partial, "a failed roll is not floored to a Success")
        self.assertEqual(success_crit, success_success, "an NPC Success caps a crit at Success")
        self.assertLess(success_success, success_partial, "a Success still takes damage off")
        self.assertEqual(
            success_partial, crit_partial, "the NPC's grade does not change the damage level"
        )

    # -- decision 2: falls and resolved harm meet toughness --------------------------

    @override_settings(SEED_SAMPLE_CONTENT=True, FALL_IMPACT_PER_LEVEL=FALL_PER_LEVEL)
    @tag("regression")
    def test_fall_damage_meets_toughness(self) -> None:
        """Regression for #5424.

        A fall is a flat amount of the depth fallen times the per-level cost. It meets the
        faller's toughness: the character with no vow loses less than the amount, and the one
        whose vow toughens her loses less than that."""
        ensure_fall_content()
        bare, sworn = self.unthreaded(), self.tank("mitigation")
        self.toughen(sworn)
        room = bare.location
        ground = Position.objects.create(room=room, name="the ground", kind=PositionKind.PRIMARY)
        ledge = Position.objects.create(
            room=room, name="the ledge", kind=PositionKind.CHASM, elevation_anchor=ground
        )
        rim = Position.objects.create(
            room=room, name="the rim", kind=PositionKind.CHASM, elevation_anchor=ledge
        )
        lost = {}
        for name, character in (("bare", bare), ("sworn", sworn)):
            self.reset_health(character)
            force_move_to_position(character, rim)
            begin_plummet(character, rim, allow_catch=False)
            lost[name] = HEALTH - self.health(character)
        whole_fall = FALL_LEVELS * FALL_PER_LEVEL

        self.assertGreater(lost["bare"], 0)
        self.assertLess(lost["bare"], whole_fall, "toughness takes a share off the fall")
        self.assertLess(lost["sworn"], lost["bare"], "more toughness takes more off")

    @tag("regression")
    def test_exhaustion_strain_is_not_mitigated(self) -> None:
        """Regression for #5424.

        Strain from a fatigue collapse is a cost the character pays, not a blow: it takes
        the whole amount whatever her toughness."""
        bare, sworn = self.unthreaded(), self.tank("mitigation")
        self.toughen(sworn)
        strain = 40
        for character in (bare, sworn):
            self.reset_health(character)
            apply_exhaustion_damage(character.sheet_data, strain)

            self.assertEqual(HEALTH - self.health(character), strain)

    # -- decision 3: botch immunity is yes or no -----------------------------------------

    @tag("regression")
    def test_audere_immunity_holds_at_low_severity_stage(self) -> None:
        """Regression for #5424.

        The Audere seed grants botch immunity on every check, to Audere and to Audere Majora.
        A character in a stage of Audere whose severity multiplier is below 1 still cannot
        botch any check: an immunity is not worth less at a lesser stage."""
        audere, majora = wire_audere_power_multipliers()
        no_botch = ModifierTarget.objects.get(name="Audere: no botch on any check")
        self.assertTrue(no_botch.scope_all_checks)
        for template in (audere, majora):
            self.assertTrue(
                ConditionModifierEffect.objects.filter(
                    condition=template, modifier_target=no_botch
                ).exists()
            )

        weak_stage = ConditionStageFactory(
            condition=audere,
            stage_order=1,
            name="<placeholder> Flickering",
            severity_multiplier=Decimal("0.4"),
            severity_threshold=1,
            rounds_to_next=None,
        )
        character = self.unthreaded()
        ConditionInstanceFactory(condition=audere, target=character, current_stage=weak_stage)
        botch = CheckOutcome.objects.filter(success_level__lte=BOTCH_SUCCESS_LEVEL_MAX).first()

        for name in ("Scenario Fix Check One", "Scenario Fix Check Two"):
            with force_check_outcome(botch):
                result = perform_check(character, CheckTypeFactory(name=name), target_difficulty=0)
            self.assertGreater(result.success_level, BOTCH_SUCCESS_LEVEL_MAX, name)
