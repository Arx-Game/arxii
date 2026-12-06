"""Unit tests for ``_apply_passive_technique`` (#874).

A passive IS a Technique with authored ``TechniqueAppliedCondition`` rows. The
function applies those conditions with NO dice roll (fixed scaling at
``technique.intensity`` / each row's ``minimum_success_level``) and grants
combo-opening probing to active opponents.
"""

from django.test import TestCase

from world.combat.constants import ActionCategory
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ComboDefinitionFactory,
    ComboLearningFactory,
    ComboSlotFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import CombatOpponentAction, CombatRoundAction
from world.combat.services import (
    _apply_passive_technique,
    detect_available_combos,
    resolve_round,
)
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import DamageTypeFactory
from world.conditions.models import ConditionInstance, ConditionResistanceModifier
from world.distinctions.factories import DistinctionEffectFactory
from world.magic.factories import (
    BuffPassiveTechniqueFactory,
    ComboOpeningPassiveTechniqueFactory,
    DebuffPassiveTechniqueFactory,
    DefendPassiveTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models.techniques import ConditionTargetKind
from world.mechanics.constants import MANEUVER_EFFECT_CATEGORY_NAME, EffectKind
from world.mechanics.factories import (
    CharacterModifierFactory,
    DistinctionModifierSourceFactory,
    ModifierCategoryFactory,
    ModifierTargetFactory,
)
from world.scenes.constants import RoundStatus


class ApplyPassiveTechniqueSelfBuffTest(TestCase):
    def setUp(self):
        self.encounter = CombatEncounterFactory()
        self.participant = CombatParticipantFactory(encounter=self.encounter)
        self.tech = TechniqueFactory(action_category="physical", intensity=4)
        self.applied = TechniqueAppliedConditionFactory(
            technique=self.tech,
            target_kind="self",
            base_severity=2,
            minimum_success_level=1,
        )

    def test_applies_self_condition_to_actor(self):
        _apply_passive_technique(self.tech, self.participant, self.encounter)

        actor = self.participant.character_sheet.character
        instances = ConditionInstance.objects.filter(
            target=actor,
            condition=self.applied.condition,
            resolved_at__isnull=True,
        )
        self.assertTrue(instances.exists())
        # No-roll scaling: severity == compute_severity at intensity / min SL.
        expected_severity = self.applied.compute_severity(
            effective_power=self.tech.intensity,
            success_level=self.applied.minimum_success_level,
        )
        self.assertEqual(instances.first().severity, expected_severity)


class ApplyPassiveTechniqueDurationBonusTest(TestCase):
    """#4822: the actor's condition duration modifier reaches a passive's rounds (and not its
    severity). Read straight after ``_apply_passive_technique``, before any round ticks."""

    def setUp(self):
        self.encounter = CombatEncounterFactory()
        self.participant = CombatParticipantFactory(encounter=self.encounter)
        self.tech = TechniqueFactory(action_category="physical", intensity=4)
        self.applied = TechniqueAppliedConditionFactory(
            technique=self.tech,
            target_kind="self",
            base_severity=2,
            base_duration_rounds=3,
            minimum_success_level=1,
        )

    def _instance(self):
        return ConditionInstance.objects.get(
            target=self.participant.character_sheet.character,
            condition=self.applied.condition,
            resolved_at__isnull=True,
        )

    def test_control_without_a_modifier(self):
        _apply_passive_technique(self.tech, self.participant, self.encounter)

        instance = self._instance()
        self.assertEqual((instance.severity, instance.rounds_remaining), (2, 3))

    def test_duration_modifier_adds_rounds_and_leaves_severity(self):
        target = ModifierTargetFactory(
            category=ModifierCategoryFactory(name=MANEUVER_EFFECT_CATEGORY_NAME),
            name="Longer",
            scope_effect_kind=EffectKind.CONDITION_DURATION,
            scope_technique=self.tech,
        )
        CharacterModifierFactory(
            character=self.participant.character_sheet,
            target=target,
            value=1,
            source=DistinctionModifierSourceFactory(
                distinction_effect=DistinctionEffectFactory(target=target)
            ),
        )

        _apply_passive_technique(self.tech, self.participant, self.encounter)

        instance = self._instance()
        self.assertEqual((instance.severity, instance.rounds_remaining), (2, 3 + 1))


class ApplyPassiveTechniqueComboOpeningTest(TestCase):
    def setUp(self):
        self.encounter = CombatEncounterFactory()
        self.participant = CombatParticipantFactory(encounter=self.encounter)
        self.opponent = CombatOpponentFactory(encounter=self.encounter)
        self.tech = TechniqueFactory(
            action_category="physical",
            intensity=4,
            combo_opening_probing=3,
        )

    def test_grants_probing_to_active_opponent(self):
        before = self.opponent.probing_current
        _apply_passive_technique(self.tech, self.participant, self.encounter)
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.probing_current, before + 3)


class ResolveRoundAppliesPassiveTest(TestCase):
    """Integration: ``resolve_round`` applies declared passives this round.

    A PC declares a self-buff passive (no focused action). After ``resolve_round``
    drives the round, the passive's authored ``ConditionInstance`` must exist on
    the PC's character — proving passives land at the resolution layer, before
    focused/NPC actions resolve.
    """

    def setUp(self):
        from world.vitals.models import CharacterVitals

        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        self.participant = CombatParticipantFactory(encounter=self.encounter)
        CharacterVitals.objects.create(
            character_sheet=self.participant.character_sheet,
            health=100,
            max_health=100,
        )
        self.opponent = CombatOpponentFactory(encounter=self.encounter)

        self.passive = TechniqueFactory(action_category="physical", intensity=4)
        self.applied = TechniqueAppliedConditionFactory(
            technique=self.passive,
            target_kind="self",
            base_severity=2,
            minimum_success_level=1,
        )

        CombatRoundAction.objects.create(
            participant=self.participant,
            round_number=1,
            focused_category=None,
            focused_action=None,
            physical_passive=self.passive,
        )

    def test_resolve_round_applies_declared_passive_condition(self):
        resolve_round(self.encounter)

        actor = self.participant.character_sheet.character
        instances = ConditionInstance.objects.filter(
            target=actor,
            condition=self.applied.condition,
            resolved_at__isnull=True,
        )
        self.assertTrue(
            instances.exists(),
            "resolve_round must apply the declared passive's condition to the PC.",
        )
        expected_severity = self.applied.compute_severity(
            effective_power=self.passive.intensity,
            success_level=self.applied.minimum_success_level,
        )
        self.assertEqual(instances.first().severity, expected_severity)


class PassiveArchetypeFactoryTest(TestCase):
    """Each authored passive archetype is a valid Technique with the right rows.

    These are the four #874 Done-when archetypes (factories-as-seed-data). They
    must each build a real ``Technique`` carrying the correct
    ``TechniqueAppliedCondition`` target_kind and/or ``combo_opening_probing``.
    """

    def test_defend_archetype_self_resistance(self):
        damage_type = DamageTypeFactory()
        tech = DefendPassiveTechniqueFactory(
            defend_condition__resist_amount=20,
            defend_condition__damage_type=damage_type,
        )
        row = tech.condition_applications.get()
        self.assertEqual(row.target_kind, ConditionTargetKind.SELF)
        # The applied condition carries the real damage-mitigation row.
        mod = ConditionResistanceModifier.objects.get(condition=row.condition)
        self.assertEqual(mod.modifier_value, 20)
        self.assertEqual(mod.damage_type_id, damage_type.pk)

    def test_buff_archetype_self_modifier(self):
        tech = BuffPassiveTechniqueFactory(buff_condition__value=12)
        row = tech.condition_applications.get()
        self.assertEqual(row.target_kind, ConditionTargetKind.SELF)
        self.assertTrue(row.condition.conditionmodifiereffect_set.filter(value=12).exists())

    def test_debuff_archetype_enemy_modifier(self):
        tech = DebuffPassiveTechniqueFactory(debuff_condition__value=-15)
        row = tech.condition_applications.get()
        self.assertEqual(row.target_kind, ConditionTargetKind.ENEMY)
        self.assertTrue(row.condition.conditionmodifiereffect_set.filter(value=-15).exists())

    def test_combo_opener_archetype_grants_probing(self):
        tech = ComboOpeningPassiveTechniqueFactory()
        self.assertEqual(tech.combo_opening_probing, 3)
        # No condition required for the bare opener.
        self.assertFalse(tech.condition_applications.exists())

    def test_combo_opener_archetype_with_debuff(self):
        tech = ComboOpeningPassiveTechniqueFactory(opener_debuff=True)
        self.assertEqual(tech.combo_opening_probing, 3)
        row = tech.condition_applications.get()
        self.assertEqual(row.target_kind, ConditionTargetKind.ENEMY)


class DefensivePassiveLowersNpcAttackTest(TestCase):
    """Headline #874 Done-when: a defensive passive measurably lowers NPC damage.

    Two ``resolve_round`` runs with an IDENTICAL deterministic setup — the NPC
    deals fixed ``base_damage`` of a fixed ``damage_type`` and no defense check is
    rolled (``defense_check_type`` defaults to ``None``), so the damage path is
    purely arithmetic: ``apply_damage_to_participant`` subtracts
    ``character.conditions.resistance_modifier(damage_type)`` from the incoming
    damage. The runs differ ONLY by whether the PC declared the
    ``DefendPassiveTechniqueFactory`` passive (which applies a SELF
    ``ConditionResistanceModifier``). Passives resolve before NPC actions, so the
    resistance is live when the NPC hit lands the SAME round — the PC must take
    strictly less damage in the passive case.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    NPC_DAMAGE = 40
    RESIST_AMOUNT = 4

    def _build_round(self, *, with_passive: bool):
        """Build an identical encounter; declare the defensive passive iff asked."""
        from world.vitals.models import CharacterVitals

        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        participant = CombatParticipantFactory(encounter=encounter)
        CharacterVitals.objects.create(
            character_sheet=participant.character_sheet,
            health=100,
            max_health=100,
        )

        # Fixed-damage, fixed-type NPC attack targeting the PC.
        pool = ThreatPoolFactory()
        entry = ThreatPoolEntryFactory(
            pool=pool,
            base_damage=self.NPC_DAMAGE,
            damage_type=self.damage_type,
        )
        opponent = CombatOpponentFactory(encounter=encounter, threat_pool=pool)
        npc_action = CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=1,
            threat_entry=entry,
        )
        npc_action.targets.add(participant)

        action_kwargs = {}
        if with_passive:
            passive = DefendPassiveTechniqueFactory(
                defend_condition__resist_amount=self.RESIST_AMOUNT,
                defend_condition__damage_type=self.damage_type,
            )
            action_kwargs["physical_passive"] = passive
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=None,
            focused_action=None,
            **action_kwargs,
        )
        return encounter, participant

    def setUp(self):
        # One shared DamageType so both runs hit the same resistance lookup.
        self.damage_type = DamageTypeFactory()

    def _damage_taken(self, *, with_passive: bool) -> int:
        from world.vitals.models import CharacterVitals

        encounter, participant = self._build_round(with_passive=with_passive)
        resolve_round(encounter)
        vitals = CharacterVitals.objects.get(character_sheet=participant.character_sheet)
        return 100 - vitals.health

    def test_defensive_passive_reduces_incoming_npc_damage(self):
        baseline = self._damage_taken(with_passive=False)
        defended = self._damage_taken(with_passive=True)

        # Baseline takes the whole blow (the opponent's level in its damage range, #5424), so
        # it is larger than the resistance; the defensive passive takes RESIST_AMOUNT off it.
        self.assertGreater(baseline, self.RESIST_AMOUNT)
        self.assertEqual(defended, baseline - self.RESIST_AMOUNT)
        self.assertLess(
            defended,
            baseline,
            "A declared defensive passive must measurably lower the NPC attack's "
            "damage the same round.",
        )


class ComboOpeningPassiveUnlocksGatedComboTest(TestCase):
    """End-to-end (#874): a combo-opening passive raises probing and unlocks a combo.

    Closes the combo-opening archetype loop: a passive whose ``Technique`` carries
    ``combo_opening_probing`` feeds the per-opponent probing counter at the
    resolution layer, and that probing then satisfies a ``ComboDefinition``'s
    ``minimum_probing`` gate in ``detect_available_combos`` — so the combo becomes
    available on the following round.
    """

    def setUp(self):
        from world.vitals.models import CharacterVitals

        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        self.participant = CombatParticipantFactory(encounter=self.encounter)
        CharacterVitals.objects.create(
            character_sheet=self.participant.character_sheet,
            health=100,
            max_health=100,
        )
        # Active opponent starts with zero probing (factory/model default ACTIVE).
        self.opponent = CombatOpponentFactory(encounter=self.encounter)
        self.assertEqual(self.opponent.probing_current, 0)

        # Round-1 passive: a bare technique carrying combo-opening probing (no
        # focused action needed — only the combo_opening_probing column matters).
        self.passive = TechniqueFactory(
            action_category="physical",
            intensity=4,
            combo_opening_probing=3,
        )
        CombatRoundAction.objects.create(
            participant=self.participant,
            round_number=1,
            focused_category=None,
            focused_action=None,
            physical_passive=self.passive,
        )

    def test_passive_raises_probing_and_unlocks_gated_combo(self):
        # --- Drive the round: passives resolve before focused/NPC actions. ---
        resolve_round(self.encounter)

        # 1) Probing rose to the passive's combo_opening_probing on the opponent.
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.probing_current, 3)

        # 2) A probing-gated combo is now available. Build a 2-slot combo the
        #    PC knows, gated at minimum_probing == 3, and declare next-round
        #    focused actions whose effect types fill both slots (combos require
        #    >=2 distinct PC actions — #2051).
        effect_type = EffectTypeFactory(name="Combo Opener Attack")
        effect_type_2 = EffectTypeFactory(name="Combo Opener Defense")
        combo = ComboDefinitionFactory(
            discoverable_via_combat=False,
            minimum_probing=3,
        )
        ComboSlotFactory(
            combo=combo,
            slot_number=1,
            required_action_type=effect_type,
        )
        ComboSlotFactory(
            combo=combo,
            slot_number=2,
            required_action_type=effect_type_2,
        )
        ComboLearningFactory(
            combo=combo,
            character_sheet=self.participant.character_sheet,
        )

        # Add a second participant whose action fills the second slot.
        from world.vitals.models import CharacterVitals

        participant_2 = CombatParticipantFactory(encounter=self.encounter)
        CharacterVitals.objects.create(
            character_sheet=participant_2.character_sheet,
            health=100,
            max_health=100,
        )
        next_round = self.encounter.round_number + 1
        focused = TechniqueFactory(
            gift=GiftFactory(),
            effect_type=effect_type,
        )
        focused_2 = TechniqueFactory(
            gift=GiftFactory(),
            effect_type=effect_type_2,
        )
        CombatRoundAction.objects.create(
            participant=self.participant,
            round_number=next_round,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=focused,
        )
        CombatRoundAction.objects.create(
            participant=participant_2,
            round_number=next_round,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=focused_2,
        )

        available = detect_available_combos(self.encounter, next_round)
        available_combos = {ac.combo for ac in available}
        self.assertIn(
            combo,
            available_combos,
            "Probing raised to 3 by the passive must satisfy the combo's "
            "minimum_probing gate and make it available.",
        )
