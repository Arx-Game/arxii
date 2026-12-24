"""The other rolls of the shared boss scenario: heals, concentration and interpose (#5424).

Three rolls that are not an attack ride the same levels the attack does. A heal is the cast
roll: its grade adds a share of a level to the heal's level, and the amount is read from the
healing range at that level, as a blow's damage is from the damage range. A wind-up holds a
pool of damage sized by the technique's level, and each landing hit wears it by its damage. A
guard's interpose rolls against the level of the striker it answers, and the combat style's
skill adds to it like every combat roll. Every test is a variation of ``BossFightScenarioCase``.

Expected numbers come from the placeholder tables the test seeds, never from the code's output.
The healing range is the damage range (level 1 is 10 to 15, growing 1.5 times a level). The
barrier pool is 40 at level 3 and 60 at level 4. A check level is 18 points at level 1 and 8
more at each level after.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from unittest.mock import patch

from django.test import override_settings
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory
from integration_tests.test_boss_fight_damage_journeys import (
    ATTACK_LEVEL,
    CHARACTER_LEVEL,
    IMPACT_SHARE,
    STRENGTH,
    VOW_LEVELS,
    damage_bounds,
    range_midpoint,
)
from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.areas.positioning.plummet_content import ensure_catch_content
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.services import difficulty_points
from world.checks.test_helpers import (
    force_every_check_outcome,
    make_check_result,
)
from world.classes.factories import CharacterClassLevelFactory
from world.combat.constants import CONCENTRATION_CHECK_TYPE_NAME, ParticipantStatus
from world.combat.interpose_content import ensure_interpose_content
from world.combat.models import (
    CombatOpponentAction,
    CombatParticipant,
    CombatRoundAction,
    SustainedAction,
)
from world.combat.services import (
    _ensure_interpose_challenges,
    _mature_one_sustained_action,
    _resolve_npc_action,
    begin_declaration_phase,
    resolve_round,
)
from world.combat.test_helpers import hit_participant
from world.conditions.constants import TreatmentTargetKind
from world.conditions.factories import (
    ConditionCapabilityEffectFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.conditions.models import CapabilityType, ConditionInstance
from world.conditions.services import apply_condition
from world.covenants.factories import give_combat_style
from world.fatigue.constants import EffortLevel
from world.fatigue.models import FatiguePool
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterTechniqueFactory,
    GiftFactory,
    TechniqueFactory,
)
from world.magic.models import CharacterAnima, TechniqueTreatment
from world.magic.models.techniques import ConditionTargetKind
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.scenes.constants import RoundStatus
from world.seeds.combat_checks import seed_combat_check_content
from world.seeds.modifier_values import seed_check_level_baselines, seed_modifier_value_tables
from world.skills.factories import MagicSkillFactory
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.traits.models import CharacterTraitValue, CheckOutcome, Trait
from world.vitals.constants import WoundKind
from world.vitals.models import CharacterVitals, Wound

#: A wound big enough that its mend cap never limits a heal read here.
WOUND_DAMAGE = 10_000
#: Health room a heal can fill.
TANK_HEALTH = 500
TANK_MAX_HEALTH = 1000
#: Health that no blow of these tests can take.
HEALTH = 1000
#: The level of the foe whose blow is answered, and a much stronger one.
WEAK_FOE_LEVEL = 1
STRONG_FOE_LEVEL = 5
#: What one level of difficulty is wider than the one below it, in points.
LEVEL_WIDTH = 8
#: The pool a wind-up of level 3 holds on a Success: the barrier lane at level 3 is 40 and at
#: level 4 is 60, and a Success adds three tenths of a level.
WINDUP_LEVEL = 3
SUCCESS_POOL = 46
#: The level a harder wound is authored at, so its difficulty is above the easy one's.
WOUND_DIFFICULTY_LEVEL = 3
CHALLENGE_PERFORM_CHECK = "world.mechanics.challenge_resolution.perform_check"


class OtherRollVariations(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_modifier_value_tables()
        seed_combat_check_content()
        CheckTypeFactory(name=CONCENTRATION_CHECK_TYPE_NAME)
        strength = StatTraitFactory(name="strength")
        for pk in (cls.caster_pk, cls.unthreaded_pk, *cls.tank_pks.values()):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            CharacterClassLevelFactory(character=sheet, level=CHARACTER_LEVEL)
            sheet.invalidate_class_level_cache()
            CharacterTraitValueFactory(character=sheet, trait=strength, value=STRENGTH)
            vitals = CharacterVitals.objects.get(character_sheet=sheet)
            vitals.health = vitals.max_health = vitals.base_max_health = HEALTH
            vitals.save()
        flush_cache()

    # -- the round -------------------------------------------------------------------

    def start_round(self) -> None:
        """Open the first round, or the next one, with the party rested and their anima full."""
        encounter = self.encounter()
        if encounter.round_number == 0:
            self.open_fight()
        else:
            encounter.status = RoundStatus.BETWEEN_ROUNDS
            encounter.save(update_fields=["status"])
            begin_declaration_phase(encounter)
        for pk in (self.caster_pk, self.unthreaded_pk, *self.tank_pks.values()):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            pool = FatiguePool.objects.get(character_sheet=sheet)
            pool.physical_current = pool.mental_current = 0
            pool.save()
            anima = CharacterAnima.objects.get(character=sheet)
            anima.current = anima.maximum = 50
            anima.save()

    def participant(self, character: ObjectDB) -> CombatParticipant:
        return CombatParticipant.objects.get(
            character_sheet=character.sheet_data, encounter=self.encounter()
        )

    # -- heals --------------------------------------------------------------------------

    def give_mending(self) -> int:
        """Give the caster Binding Light, a technique that mends a wound, rolled on strength.
        Returns the technique's primary key."""
        check_type = CheckTypeFactory(name="Mending Cast")
        CheckTypeTraitFactory(
            check_type=check_type, trait=Trait.objects.get(name="strength"), weight=1
        )
        self.wound_condition = ConditionTemplateFactory(name="Torn Shoulder")
        self.binding = binding = TreatmentTemplateFactory(
            name="Binding the Wound",
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=self.wound_condition,
            check_type=CheckTypeFactory(),
            target_difficulty_level=0,
            scene_required=False,
            once_per_scene_per_helper=False,
            mend_on_success=5,
        )
        technique = TechniqueFactory(
            name="Binding Light",
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        TechniqueTreatment.objects.create(
            technique=technique,
            treatment_template=binding,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=1,
        )
        CharacterTechniqueFactory(character=self.caster().sheet_data, technique=technique)
        return technique.pk

    def wound(self, character: ObjectDB) -> Wound:
        """A fresh wound on ``character``, with room in their health for a heal to fill."""
        ConditionInstance.objects.filter(target=character, condition=self.wound_condition).delete()
        instance = ConditionInstanceFactory(
            target=character, condition=self.wound_condition, severity=1
        )
        vitals = CharacterVitals.objects.get(character_sheet=character.sheet_data)
        vitals.max_health = TANK_MAX_HEALTH
        vitals.health = TANK_HEALTH
        vitals.save()
        return Wound.objects.create(
            character_sheet=instance.target.sheet_data,
            kind=WoundKind.MAJOR,
            condition_instance=instance,
            damage_taken=WOUND_DAMAGE,
        )

    def heal(self, technique_pk: int, outcome: str) -> int:
        """Round of the caster casting Binding Light at the mitigation tank's fresh wound, every
        roll landing as ``outcome``. Returns how much of the wound it mended."""
        tank = self.tank("mitigation")
        caster = self.caster()
        self.watch(caster)
        self.start_round()
        wound = self.wound(tank)
        response = self.api(self.account_of(caster)).post(
            f"/api/actions/characters/{caster.pk}/dispatch/",
            {
                "ref": {
                    "backend": "combat",
                    "technique_id": technique_pk,
                    "action_slot": "focused",
                },
                "kwargs": {
                    "effort_level": EffortLevel.MEDIUM,
                    "focused_ally_target_id": self.participant(tank).pk,
                },
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        with force_every_check_outcome(CheckOutcome.objects.get(name=outcome)) as capture:
            resolve_round(self.encounter())
        self.heal_rolls = [c for c in capture.calls if c.check_type.name == "Mending Cast"]
        self.assertShownRow(caster, f"{caster.key} uses Binding Light.")
        return Wound.objects.get(pk=wound.pk).health_mended_total

    def test_heal_scales_like_damage(self) -> None:
        """A heal is the cast roll. A critical heal reads a higher level than a plain success of
        the same technique, so it mends more, and every amount falls in the healing range of
        its level: the caster's level, the level her vow adds and the share the grade adds."""
        technique_pk = self.give_mending()

        success = self.heal(technique_pk, "Success")
        crit = self.heal(technique_pk, "Critical Success")

        self.assertGreater(crit, success)
        for amount, grade in ((success, "Success"), (crit, "Critical Success")):
            level = ATTACK_LEVEL + VOW_LEVELS + Decimal(IMPACT_SHARE[grade])
            low, high = damage_bounds(level)
            self.assertGreaterEqual(amount, low, grade)
            self.assertLessEqual(amount, high, grade)
            self.assertEqual(amount, range_midpoint(level), "a forced roll reads the middle")

    def test_a_heal_rolls_against_its_wounds_difficulty(self) -> None:
        """The wound a heal mends sets the difficulty of the one cast roll, as an opponent's
        level sets a blow's. A treatment authored at a harder level makes that roll harder."""
        technique_pk = self.give_mending()

        self.heal(technique_pk, "Success")
        easy = self.heal_rolls[0].target_difficulty
        self.binding.target_difficulty_level = WOUND_DIFFICULTY_LEVEL
        self.binding.save()
        self.heal(technique_pk, "Success")
        hard = self.heal_rolls[0].target_difficulty

        self.assertEqual(easy, difficulty_points(0))
        self.assertEqual(hard, difficulty_points(WOUND_DIFFICULTY_LEVEL))
        self.assertGreater(hard, easy)

    # -- concentration ------------------------------------------------------------------

    def windup(self, character: ObjectDB) -> SustainedAction:
        """``character`` declares Slow Fire, a level 3 technique that winds up for a round, at
        the boss. Her Concentration roll lands as a Success, which sizes its pool."""
        check_type = CheckTypeFactory(name="Slow Fire Cast")
        CheckTypeTraitFactory(
            check_type=check_type, trait=Trait.objects.get(name="strength"), weight=1
        )
        technique = TechniqueFactory(
            name="Slow Fire",
            level=WINDUP_LEVEL,
            windup_rounds=1,
            anima_cost=1,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        CharacterTechniqueFactory(character=character.sheet_data, technique=technique)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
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
                        "focused_opponent_target_id": self.boss().pk,
                    },
                },
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.data)
        sustained = SustainedAction.objects.get(participant=self.participant(character))
        self.assertEqual(sustained.absorption_budget, SUCCESS_POOL)
        return sustained

    def hit(self, character: ObjectDB, *damages: int) -> int:
        """Each of ``damages`` lands on ``character`` as its own blow. Returns the health lost."""
        sheet = character.sheet_data
        before = CharacterVitals.objects.get(character_sheet=sheet).health
        for damage in damages:
            hit_participant(self.participant(character), damage, bypass_pre_apply=True)
        return before - CharacterVitals.objects.get(character_sheet=sheet).health

    def holds_after(self, *damages: int) -> bool:
        """Whether a wind-up of the Success pool is still held after ``damages`` land on it, one
        after the other, and the round turns."""
        character = self.unthreaded()
        self.start_round()
        sustained = self.windup(character)
        lost = self.hit(character, *damages)
        sustained = SustainedAction.objects.get(pk=sustained.pk)
        self.assertEqual(
            sustained.downgrades, min(lost, SUCCESS_POOL), "each hit wears it by its damage"
        )
        _mature_one_sustained_action(sustained, sustained.resolves_round)
        # A held wind-up goes off in the round it matures; a broken one never does.
        return CombatRoundAction.objects.filter(
            participant=self.participant(character), round_number=sustained.resolves_round
        ).exists()

    def test_concentration_worn_by_hit_size(self) -> None:
        """A wind-up holds a pool of damage. One blow as big as the pool breaks it, and so do
        several small blows that add up to the same total. A total well below the pool leaves it
        held, however many blows made it."""
        big = self.holds_after(50)
        several = self.holds_after(10, 10, 10, 10, 10)
        small = self.holds_after(5, 5, 5, 5)

        self.assertFalse(big, "one blow past the pool breaks the wind-up")
        self.assertFalse(several, "five small blows that add up past the pool break it too")
        self.assertTrue(small, "four small blows far short of the pool leave it held")

    # -- interpose ----------------------------------------------------------------------

    @override_settings(SEED_SAMPLE_CONTENT=True)  # ensure_interpose_content gates on #2698
    def ready_interposer(self, character: ObjectDB) -> None:
        """Let ``character`` interpose through telekinesis, a seeded Interpose capability."""
        seed_combat_check_content()
        ensure_interpose_content()
        ensure_catch_content()
        ensure_maneuver_effects()
        telekinetic = ConditionTemplateFactory(name="Telekinetic Reach")
        seed_check_level_baselines()
        ConditionCapabilityEffectFactory(
            condition=telekinetic,
            capability=CapabilityType.objects.get(name="telekinesis"),
            level_tenths=10,
        )
        apply_condition(character, telekinetic)
        for name, value in (("wits", 30), ("agility", 1), ("Melee Combat", 1)):
            CharacterTraitValue.objects.update_or_create(
                character=character.sheet_data,
                trait=Trait.objects.get(name=name),
                defaults={"value": value},
            )

    def foe_strikes_while_interposed(self, foe_level: int) -> dict[str, Any]:
        """The boss, at ``foe_level``, swings at the evasion tank while the unthreaded
        character stands in front of them. Returns the arguments of the interpose roll."""
        guard, tank = self.unthreaded(), self.tank("evasion")
        boss = self.boss()
        boss.level = foe_level
        boss.save()
        self.start_round()
        self.assertEqual(self.participant(guard).status, ParticipantStatus.ACTIVE)
        guard_seat = self.participant(guard)
        told = self.web(guard, "combat_interpose", ally_participant_id=self.participant(tank).pk)
        self.assertTrue(told.detail.success, told.detail.message)
        action = CombatOpponentAction.objects.create(
            opponent=self.boss(),
            round_number=self.encounter().round_number,
            threat_entry=self.threat("blow"),
        )
        action.targets.add(self.participant(tank))
        # The round has resolved from here: the pre-pass binds the guard's challenge to her ward,
        # and she answers a blow only while it does.
        encounter = self.encounter()
        _ensure_interpose_challenges(
            encounter,
            {
                guard_seat.pk: CombatRoundAction.objects.get(
                    participant=guard_seat, round_number=encounter.round_number
                )
            },
        )
        encounter.status = RoundStatus.RESOLVING
        encounter.save(update_fields=["status"])
        calls: list[dict[str, Any]] = []

        def block(*_args: object, **kwargs: Any):
            calls.append(kwargs)
            return make_check_result(1)

        with patch(CHALLENGE_PERFORM_CHECK, side_effect=block):
            _resolve_npc_action(self.boss(), action, None, lambda *_a, **_k: make_check_result(0))
        self.assertEqual(len(calls), 1, "the guard rolled once to stop the blow")
        return calls[0]

    def test_interpose_rolls_against_attacker(self) -> None:
        """A guard rolls against the level of the striker she answers: the same block against a
        level 5 foe is four levels harder than against a level 1 foe, each level 8 points."""
        self.ready_interposer(self.unthreaded())

        weak = self.foe_strikes_while_interposed(WEAK_FOE_LEVEL)
        strong = self.foe_strikes_while_interposed(STRONG_FOE_LEVEL)

        self.assertGreater(strong["target_difficulty"], weak["target_difficulty"])
        self.assertEqual(
            strong["target_difficulty"] - weak["target_difficulty"],
            (STRONG_FOE_LEVEL - WEAK_FOE_LEVEL) * LEVEL_WIDTH,
        )

    def test_style_skill_reaches_interpose(self) -> None:
        """The combat style's skill adds to a guard's interpose roll while she fights in it. With
        no style the roll adds no such term."""
        guard = self.unthreaded()
        self.ready_interposer(guard)
        skill = MagicSkillFactory(name="Guard Style Skill")

        without = self.foe_strikes_while_interposed(WEAK_FOE_LEVEL)
        give_combat_style(guard.sheet_data, name="Guard Style", skill=skill)
        with_style = self.foe_strikes_while_interposed(WEAK_FOE_LEVEL)

        def style_terms(call: dict[str, Any]) -> list[object]:
            return [term for term in call["extra_traits"] if term.trait.pk == skill.pk]

        self.assertEqual(style_terms(without), [])
        self.assertEqual(len(style_terms(with_style)), 1)
