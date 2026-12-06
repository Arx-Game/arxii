"""Tests for the round resolution orchestrator."""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.checks.types import CheckResult
from world.combat.constants import (
    ENTITY_TYPE_PC,
    ActionCategory,
    OpponentStatus,
    OpponentTier,
    ParticipantStatus,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ComboDefinitionFactory,
    ComboSlotFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import (
    BossPhase,
    CombatOpponent,
    CombatOpponentAction,
    CombatRoundAction,
    RoundChallengeDeclaration,
)
from world.combat.services import resolve_round, upgrade_action_to_combo
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import DamageSuccessLevelMultiplierFactory
from world.covenants.factories import CovenantRoleFactory
from world.fatigue.constants import EffortLevel
from world.fatigue.models import FatiguePool
from world.magic.factories import (
    CharacterAnimaFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueFactory,
)
from world.mechanics.constants import CapabilitySourceType
from world.mechanics.factories import (
    ChallengeApproachFactory,
    ChallengeInstanceFactory,
    CharacterEngagementFactory,
)
from world.mechanics.models import CharacterChallengeRecord
from world.mechanics.types import AvailableAction, CapabilitySource
from world.scenes.constants import InteractionMode, RoundStatus
from world.scenes.factories import SceneFactory
from world.scenes.models import Interaction
from world.traits.factories import CheckOutcomeFactory
from world.vitals.models import CharacterVitals


class ResolveRoundBasicTests(TestCase):
    """Basic round orchestrator tests — PCs attack mooks."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()
        from decimal import Decimal

        cls.effect_attack = EffectTypeFactory(name="Attack", base_power=20)
        cls.gift = GiftFactory()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )

    def _setup_encounter(self):
        """Create a simple encounter: 1 PC, 1 mook, declaration phase.

        Sets up the full magic pipeline requirements (CharacterAnima,
        CharacterEngagement, room location) so tests can pass an
        offense_check_fn to route through resolve_combat_technique.
        """
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        pool = ThreatPoolFactory()
        entry = ThreatPoolEntryFactory(pool=pool, base_damage=30)
        opponent = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.MOOK,
            health=50,
            max_health=50,
            threat_pool=pool,
        )
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet,
        )
        CharacterVitals.objects.create(character_sheet=sheet, health=100, max_health=100)
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        CharacterEngagementFactory(character=sheet)
        room = ObjectDBFactory(
            db_key="TestRoom",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        sheet.character.location = room
        sheet.character.save()

        technique = TechniqueFactory(
            gift=self.gift,
            effect_type=self.effect_attack,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        action = CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=opponent,
        )
        # NPC action targeting the PC
        npc_action = CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=1,
            threat_entry=entry,
        )
        npc_action.targets.add(participant)

        return encounter, participant, opponent, action, npc_action

    def test_basic_round_resolves(self) -> None:
        """A round with 1 PC and 1 NPC resolves successfully."""
        encounter, _participant, _opponent, _action, _npc_action = self._setup_encounter()

        result = resolve_round(encounter)

        self.assertEqual(result.round_number, 1)
        self.assertGreater(len(result.action_outcomes), 0)
        encounter.refresh_from_db()
        # Should transition to BETWEEN_ROUNDS or COMPLETED
        self.assertIn(
            encounter.status,
            [RoundStatus.BETWEEN_ROUNDS, RoundStatus.COMPLETED],
        )

    def test_pc_deals_damage(self) -> None:
        """PC's action deals damage to the opponent via the magic pipeline."""
        encounter, _participant, opponent, _action, _npc_action = self._setup_encounter()

        def mock_check_fn(*args, **kwargs):  # type: ignore[no-untyped-def]
            return make_check_result(2)

        resolve_round(
            encounter,
            offense_check_fn=mock_check_fn,
        )

        opponent.refresh_from_db()
        # A landed attack always deals damage (#5424): its amount is the damage range's.
        self.assertLess(opponent.health, 50)

    def test_npc_deals_damage_without_check_type(self) -> None:
        """Without defense_check_type, full base damage is applied."""
        encounter, participant, _opponent, _action, _npc_action = self._setup_encounter()

        resolve_round(encounter)

        vitals = CharacterVitals.objects.get(character_sheet=participant.character_sheet)
        # The NPC's blow is applied directly (no defense check), at its level (#5424).
        self.assertLess(vitals.health, 100)

    def test_pc_spell_deals_damage_when_check_type_sourced_from_template(self) -> None:
        """Regression: view calls resolve_round with no offense_check_type.

        When the production view calls resolve_round(encounter) without
        offense_check_type, _resolve_pc_action silently skips technique
        resolution (the `if offense_check_type is not None:` gate in
        services.py) and the opponent takes zero damage.  This test reproduces
        that call shape and asserts the correct outcome so that the fix is
        confirmed when the test goes green.
        """
        encounter, _participant, opponent, action, _npc = self._setup_encounter()
        template = ActionTemplateFactory(check_type=CheckTypeFactory())
        action.focused_action.action_template = template
        action.focused_action.save(update_fields=["action_template"])

        def mock_check_fn(*args, **kwargs):  # type: ignore[no-untyped-def]
            return make_check_result(2)

        # Called exactly as the production view calls it: NO offense_check_type.
        resolve_round(encounter, offense_check_fn=mock_check_fn)

        opponent.refresh_from_db()
        self.assertLess(opponent.health, 50)  # the damaging technique landed

    def test_wrong_status_raises(self) -> None:
        """Resolving a non-DECLARING encounter raises ValueError."""
        encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS,
            round_number=1,
        )
        with self.assertRaises(ValueError):
            resolve_round(encounter)

    def test_encounter_completes_when_opponent_defeated(self) -> None:
        """Encounter completes when all opponents are defeated."""
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        pool = ThreatPoolFactory()
        opponent = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.MOOK,
            health=1,
            max_health=10,
            threat_pool=pool,
        )
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet,
        )
        CharacterVitals.objects.create(character_sheet=sheet, health=100, max_health=100)
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        CharacterEngagementFactory(character=sheet)
        room = ObjectDBFactory(
            db_key="TestRoomComplete",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        sheet.character.location = room
        sheet.character.save()

        # Any landed attack deals at least 1, which is the opponent's whole health
        technique = TechniqueFactory(
            gift=self.gift,
            effect_type=self.effect_attack,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=opponent,
        )

        def mock_check_fn(*args, **kwargs):  # type: ignore[no-untyped-def]
            return make_check_result(2)

        result = resolve_round(
            encounter,
            offense_check_fn=mock_check_fn,
        )

        self.assertTrue(result.encounter_completed)
        encounter.refresh_from_db()
        self.assertEqual(encounter.status, RoundStatus.COMPLETED)
        opponent.refresh_from_db()
        self.assertEqual(opponent.status, OpponentStatus.DEFEATED)


class ResolveRoundComboTests(TestCase):
    """Tests for round resolution with combo upgrades."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.effect_attack = EffectTypeFactory(name="Attack", base_power=20)
        cls.effect_defense = EffectTypeFactory(name="Defense", base_power=10)
        cls.gift = GiftFactory()

    def test_combo_deals_bonus_damage_bypassing_soak(self) -> None:
        """A combo-upgraded action deals bonus damage that bypasses soak."""
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        pool = ThreatPoolFactory()
        opponent = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.BOSS,
            health=500,
            max_health=500,
            soak_value=80,
            threat_pool=pool,
        )
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet,
            covenant_role=CovenantRoleFactory(speed_rank=5),
        )
        CharacterVitals.objects.create(character_sheet=sheet, health=100, max_health=100)
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        technique = TechniqueFactory(
            gift=self.gift,
            effect_type=EffectTypeFactory(name="Utility (Combo Test)", base_power=None),
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        combo = ComboDefinitionFactory(
            bypass_soak=True,
            bonus_damage=100,
        )
        ComboSlotFactory(combo=combo, slot_number=1, required_action_type=technique.effect_type)
        ComboSlotFactory(combo=combo, slot_number=2, required_action_type=technique.effect_type)
        action = CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=opponent,
        )
        second_sheet = CharacterSheetFactory()
        second_participant = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=second_sheet,
            covenant_role=CovenantRoleFactory(speed_rank=4),
        )
        CharacterVitals.objects.create(character_sheet=second_sheet, health=100, max_health=100)
        CharacterAnimaFactory(character=second_sheet, current=20, maximum=20)
        CombatRoundAction.objects.create(
            participant=second_participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=opponent,
        )
        upgrade_action_to_combo(action, combo)

        def landed_check_fn(*_args, **_kwargs):  # type: ignore[no-untyped-def]
            return make_check_result(2)

        result = resolve_round(encounter, offense_check_fn=landed_check_fn)

        opponent.refresh_from_db()
        # Combo with bonus_damage=100: the rider needs the attack to land (#5424), and the
        # attacks themselves deal no damage here (the technique has no damage profile).
        self.assertEqual(opponent.health, 400)  # 500 - the upgraded action's 100 rider

        # Verify combo was noted in the outcome
        pc_outcomes = [o for o in result.action_outcomes if o.entity_type == ENTITY_TYPE_PC]
        self.assertEqual(len(pc_outcomes), 2)
        self.assertEqual(sum(outcome.combo_used == combo for outcome in pc_outcomes), 1)


class ResolveRoundDefenseCheckTests(TestCase):
    """Tests for round resolution with defensive checks."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()
        from decimal import Decimal

        cls.effect_attack = EffectTypeFactory(name="Attack", base_power=20)
        cls.gift = GiftFactory()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )

    def test_defense_check_reduces_damage(self) -> None:
        """With defense_check_type and a partial success, damage is reduced."""
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        pool = ThreatPoolFactory()
        entry = ThreatPoolEntryFactory(pool=pool, base_damage=100)
        opponent = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.MOOK,
            health=50,
            max_health=50,
            threat_pool=pool,
        )
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet,
        )
        CharacterVitals.objects.create(character_sheet=sheet, health=200, max_health=200)
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        CharacterEngagementFactory(character=sheet)
        room = ObjectDBFactory(
            db_key="TestRoomDefense",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        sheet.character.location = room
        sheet.character.save()
        technique = TechniqueFactory(
            gift=self.gift,
            effect_type=self.effect_attack,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=opponent,
        )
        npc_action = CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=1,
            threat_entry=entry,
        )
        npc_action.targets.add(participant)

        # Mock defense check to return partial success (success_level=1 → 50% damage)
        # A real check type and result: the defense roll is recorded from them (#4884).
        mock_check_type = CheckTypeFactory()
        mock_check = MagicMock(return_value=make_check_result(1, check_type=mock_check_type))
        offense_result = make_check_result(2)

        def mock_offense_check_fn(*args, **kwargs):  # type: ignore[no-untyped-def]
            return offense_result

        resolve_round(
            encounter,
            defense_check_type=mock_check_type,
            defense_check_fn=mock_check,
            offense_check_fn=mock_offense_check_fn,
        )

        vitals = CharacterVitals.objects.get(character_sheet=sheet)
        # A partial success on the defense roll halves the blow (#5424: the blow is the
        # opponent's level in its damage range).
        from world.combat.services.damage_level import npc_blow_damage

        full = npc_blow_damage(opponent, entry, sheet)
        self.assertGreater(full, 0)
        self.assertEqual(vitals.health, 200 - int(full * 0.5))


class ResolveRoundBossPhaseTests(TestCase):
    """Tests for boss phase transitions during round resolution."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()
        from decimal import Decimal

        cls.effect_attack = EffectTypeFactory(name="Attack", base_power=200)
        cls.gift = GiftFactory()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )

    def test_boss_phase_advances_during_round(self) -> None:
        """Boss phase transitions when health drops below trigger."""
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        pool_p1 = ThreatPoolFactory(name="Boss Phase 1")
        pool_p2 = ThreatPoolFactory(name="Boss Phase 2")
        boss = CombatOpponent.objects.create(
            encounter=encounter,
            tier=OpponentTier.BOSS,
            name="Dragon",
            health=351,
            max_health=500,
            soak_value=0,
            threat_pool=pool_p1,
        )
        BossPhase.objects.create(
            opponent=boss,
            phase_number=2,
            threat_pool=pool_p2,
            soak_value=50,
            probing_threshold=30,
            health_trigger_percentage=0.7,
        )
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet,
            covenant_role=CovenantRoleFactory(speed_rank=1),
        )
        CharacterVitals.objects.create(character_sheet=sheet, health=500, max_health=500)
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        CharacterEngagementFactory(character=sheet)
        room = ObjectDBFactory(
            db_key="TestRoomBoss",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        sheet.character.location = room
        sheet.character.save()

        technique = TechniqueFactory(
            gift=self.gift,
            effect_type=self.effect_attack,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=boss,
        )

        def mock_check_fn(*args, **kwargs):  # type: ignore[no-untyped-def]
            return make_check_result(2)

        result = resolve_round(
            encounter,
            offense_check_fn=mock_check_fn,
        )

        boss.refresh_from_db()
        # Any landed hit takes 351/500 to at most 350/500 = 70%, the 70% trigger
        self.assertEqual(boss.current_phase, 2)
        self.assertEqual(boss.threat_pool, pool_p2)
        self.assertEqual(boss.soak_value, 50)
        self.assertEqual(len(result.phase_transitions), 1)


class ResolveRoundOffenseCheckTests(TestCase):
    """Tests for PC offensive checks and fatigue during round resolution."""

    @classmethod
    def setUpTestData(cls) -> None:
        from decimal import Decimal

        cls.effect_attack = EffectTypeFactory(name="Attack", base_power=20)
        cls.gift = GiftFactory()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )

    def _setup_encounter(self) -> tuple:
        """Create encounter: 1 PC, 1 mook, PC action declared."""
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        pool = ThreatPoolFactory()
        opponent = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.MOOK,
            health=500,
            max_health=500,
            threat_pool=pool,
        )
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet,
            covenant_role=CovenantRoleFactory(speed_rank=1),
        )
        CharacterVitals.objects.create(character_sheet=sheet, health=100, max_health=100)
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        CharacterEngagementFactory(character=sheet)
        room = ObjectDBFactory(
            db_key="TestRoomOffense",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        sheet.character.location = room
        sheet.character.save()
        technique = TechniqueFactory(
            gift=self.gift,
            effect_type=self.effect_attack,
            anima_cost=5,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            effort_level=EffortLevel.MEDIUM,
            focused_action=technique,
            focused_opponent_target=opponent,
        )
        return encounter, participant, opponent

    def test_pc_miss_deals_no_damage(self) -> None:
        """PC check with success_level=0 deals no damage."""
        encounter, _participant, opponent = self._setup_encounter()

        mock_check = MagicMock(return_value=make_check_result(0))

        resolve_round(
            encounter,
            offense_check_fn=mock_check,
        )

        opponent.refresh_from_db()
        # Miss: no damage dealt, health unchanged
        self.assertEqual(opponent.health, 500)

    def test_fatigue_applied_after_action(self) -> None:
        """Fatigue pool increases after PC action resolves."""
        encounter, participant, _opponent = self._setup_encounter()

        # Ensure fatigue pool starts at 0
        pool, _ = FatiguePool.objects.get_or_create(
            character_sheet=participant.character_sheet,
        )
        self.assertEqual(pool.physical_current, 0)

        resolve_round(encounter)

        pool.refresh_from_db()
        # anima_cost=5, medium effort multiplier=1.0 -> cost=5
        self.assertGreater(pool.physical_current, 0)


def _make_dummy_capability_source(capability_id: int = 1) -> CapabilitySource:
    """Build a minimal CapabilitySource for patching get_available_actions.

    A trait source: a technique source must name a real Technique (#4450).
    """
    return CapabilitySource(
        capability_name="fire_control",
        capability_id=capability_id,
        value=10,
        source_type=CapabilitySourceType.TRAIT,
        source_name="Test Trait",
        source_id=1,
    )


def _make_available_action(
    challenge_instance_id: int,
    approach_id: int,
    capability_source: CapabilitySource,
) -> AvailableAction:
    """Build a minimal AvailableAction for patching."""
    return AvailableAction(
        application_id=1,
        application_name="Test Application",
        capability_source=capability_source,
        challenge_instance_id=challenge_instance_id,
        challenge_name="Test Challenge",
        approach_id=approach_id,
        check_type_name="test_check",
        display_name="Test Action",
        custom_description="",
    )


class ResolveDeclaredChallengesTests(TestCase):
    """Post-pass: RoundChallengeDeclarations resolve after combat actions."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()
        cls.check_outcome = CheckOutcomeFactory(name="ChallengeSuccess", success_level=2)

    def _make_mock_check_result(self) -> CheckResult:
        """Return a CheckResult with a real CheckOutcome and check type for FK compatibility."""
        return CheckResult(
            check_type=CheckTypeFactory(),
            outcome=self.check_outcome,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )

    def _setup_declaring_encounter(
        self,
    ) -> tuple[object, object]:
        """Create a DECLARING encounter with one ACTIVE participant."""
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet,
            status=ParticipantStatus.ACTIVE,
        )
        CharacterVitals.objects.create(character_sheet=sheet, health=100, max_health=100)
        return encounter, participant

    def test_challenge_declaration_resolves_and_bridge_row_deleted(self) -> None:
        """Participant with RoundChallengeDeclaration (no CombatRoundAction):
        after resolve_round, CharacterChallengeRecord exists and bridge row deleted.
        """
        encounter, participant = self._setup_declaring_encounter()
        challenge_instance = ChallengeInstanceFactory()
        approach = ChallengeApproachFactory(
            challenge_template=challenge_instance.template,
        )

        RoundChallengeDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant,
            challenge_instance=challenge_instance,
            challenge_approach=approach,
        )

        cap_source = _make_dummy_capability_source()
        available = _make_available_action(
            challenge_instance_id=challenge_instance.pk,
            approach_id=approach.pk,
            capability_source=cap_source,
        )

        with patch(
            "world.mechanics.services.get_available_actions",
            return_value=[available],
        ):
            with patch(
                "world.mechanics.challenge_resolution.perform_check",
                side_effect=lambda *_a, **_kw: self._make_mock_check_result(),
            ):
                resolve_round(encounter)

        # Bridge row must be deleted
        self.assertFalse(
            RoundChallengeDeclaration.objects.filter(
                encounter=encounter,
                round_number=1,
            ).exists(),
            "RoundChallengeDeclaration should be deleted after resolve_round",
        )

        # CharacterChallengeRecord must be created (resolve_challenge creates it)
        character = participant.character_sheet.character
        self.assertTrue(
            CharacterChallengeRecord.objects.filter(
                character=character.sheet_data,
                challenge_instance=challenge_instance,
            ).exists(),
            "CharacterChallengeRecord should exist after challenge was resolved",
        )

    def test_challenge_outcomes_on_result(self) -> None:
        """resolve_round result carries challenge_outcomes for the resolved declaration."""
        encounter, participant = self._setup_declaring_encounter()
        challenge_instance = ChallengeInstanceFactory()
        approach = ChallengeApproachFactory(
            challenge_template=challenge_instance.template,
        )

        RoundChallengeDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant,
            challenge_instance=challenge_instance,
            challenge_approach=approach,
        )

        cap_source = _make_dummy_capability_source()
        available = _make_available_action(
            challenge_instance_id=challenge_instance.pk,
            approach_id=approach.pk,
            capability_source=cap_source,
        )

        with patch(
            "world.mechanics.services.get_available_actions",
            return_value=[available],
        ):
            with patch(
                "world.mechanics.challenge_resolution.perform_check",
                side_effect=lambda *_a, **_kw: self._make_mock_check_result(),
            ):
                result = resolve_round(encounter)

        self.assertEqual(len(result.challenge_outcomes), 1)
        self.assertEqual(
            result.challenge_outcomes[0].challenge_instance_id,
            challenge_instance.pk,
        )

    def test_challenge_resolution_broadcasts_outcome_narration(self) -> None:
        """A resolved declared challenge broadcasts a Narrator OUTCOME line (#644).

        The challenge-only participant has no combat action and there is no NPC,
        so the sole OUTCOME interaction is the challenge narration.
        """
        encounter, participant = self._setup_declaring_encounter()
        encounter.scene = SceneFactory()
        encounter.save(update_fields=["scene"])
        challenge_instance = ChallengeInstanceFactory()
        approach = ChallengeApproachFactory(
            challenge_template=challenge_instance.template,
        )

        RoundChallengeDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant,
            challenge_instance=challenge_instance,
            challenge_approach=approach,
        )

        cap_source = _make_dummy_capability_source()
        available = _make_available_action(
            challenge_instance_id=challenge_instance.pk,
            approach_id=approach.pk,
            capability_source=cap_source,
        )

        with patch(
            "world.mechanics.services.get_available_actions",
            return_value=[available],
        ):
            with patch(
                "world.mechanics.challenge_resolution.perform_check",
                side_effect=lambda *_a, **_kw: self._make_mock_check_result(),
            ):
                resolve_round(encounter)

        outcomes = Interaction.objects.filter(
            mode=InteractionMode.OUTCOME, content__icontains="attempts"
        )
        self.assertEqual(outcomes.count(), 1, "Expected one challenge OUTCOME narration line.")

    def test_two_participants_both_challenges_resolve(self) -> None:
        """Two participants with challenge declarations both resolve post-combat."""
        encounter, participant1 = self._setup_declaring_encounter()
        sheet2 = CharacterSheetFactory()
        participant2 = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet2,
            status=ParticipantStatus.ACTIVE,
        )
        CharacterVitals.objects.create(character_sheet=sheet2, health=100, max_health=100)

        ci1 = ChallengeInstanceFactory()
        approach1 = ChallengeApproachFactory(challenge_template=ci1.template)
        ci2 = ChallengeInstanceFactory()
        approach2 = ChallengeApproachFactory(challenge_template=ci2.template)

        RoundChallengeDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant1,
            challenge_instance=ci1,
            challenge_approach=approach1,
        )
        RoundChallengeDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant2,
            challenge_instance=ci2,
            challenge_approach=approach2,
        )

        cap_source = _make_dummy_capability_source()

        def patched_get_available_actions(
            character: object, location: object, capability_sources: object = None
        ) -> list[AvailableAction]:
            """Return the appropriate AvailableAction by challenge instance location."""
            if character == participant1.character_sheet.character:
                return [
                    _make_available_action(
                        challenge_instance_id=ci1.pk,
                        approach_id=approach1.pk,
                        capability_source=cap_source,
                    )
                ]
            if character == participant2.character_sheet.character:
                return [
                    _make_available_action(
                        challenge_instance_id=ci2.pk,
                        approach_id=approach2.pk,
                        capability_source=cap_source,
                    )
                ]
            return []

        with patch(
            "world.mechanics.services.get_available_actions",
            side_effect=patched_get_available_actions,
        ):
            with patch(
                "world.mechanics.challenge_resolution.perform_check",
                side_effect=lambda *_a, **_kw: self._make_mock_check_result(),
            ):
                result = resolve_round(encounter)

        # Both bridge rows deleted
        self.assertFalse(
            RoundChallengeDeclaration.objects.filter(encounter=encounter).exists(),
            "All RoundChallengeDeclarations should be deleted after resolve_round",
        )

        # Both characters resolved
        self.assertTrue(
            CharacterChallengeRecord.objects.filter(
                character=participant1.character_sheet,
            ).exists(),
            "Participant 1 challenge should be resolved",
        )
        self.assertTrue(
            CharacterChallengeRecord.objects.filter(
                character=participant2.character_sheet,
            ).exists(),
            "Participant 2 challenge should be resolved",
        )

        # Both outcomes on result
        self.assertEqual(len(result.challenge_outcomes), 2)

    def test_combat_action_resolves_before_challenge_post_pass(self) -> None:
        """Combat damage applies independently, challenge post-pass runs after.

        One participant declares a COMBAT action, another declares a CHALLENGE.
        After resolve_round:
        - combat damage is applied to the opponent
        - challenge is resolved (CharacterChallengeRecord exists)
        Both must succeed — demonstrating post-pass runs after combat resolution.
        """
        from decimal import Decimal

        EffectTypeFactory(name="AttackChallenge", base_power=20)
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="FullC"
        )
        gift = GiftFactory()

        encounter, participant_challenge = self._setup_declaring_encounter()

        pool = ThreatPoolFactory()
        opponent = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.MOOK,
            health=50,
            max_health=50,
            threat_pool=pool,
        )
        sheet_combat = CharacterSheetFactory()
        participant_combat = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet_combat,
            status=ParticipantStatus.ACTIVE,
        )
        CharacterVitals.objects.create(character_sheet=sheet_combat, health=100, max_health=100)
        CharacterAnimaFactory(character=sheet_combat, current=20, maximum=20)
        CharacterEngagementFactory(character=sheet_combat)
        room = ObjectDBFactory(
            db_key="TestRoomChalPost",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        sheet_combat.character.location = room
        sheet_combat.character.save()

        effect_attack = EffectTypeFactory(name="AttackChallenge2", base_power=20)
        technique = TechniqueFactory(
            gift=gift,
            effect_type=effect_attack,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        CombatRoundAction.objects.create(
            participant=participant_combat,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=opponent,
        )

        ci = ChallengeInstanceFactory()
        approach = ChallengeApproachFactory(challenge_template=ci.template)
        RoundChallengeDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant_challenge,
            challenge_instance=ci,
            challenge_approach=approach,
        )

        cap_source = _make_dummy_capability_source()
        available = _make_available_action(
            challenge_instance_id=ci.pk,
            approach_id=approach.pk,
            capability_source=cap_source,
        )

        mock_check_result = self._make_mock_check_result()

        def mock_offense_check(*args: object, **kwargs: object) -> object:
            return mock_check_result

        with patch(
            "world.mechanics.services.get_available_actions",
            return_value=[available],
        ):
            with patch(
                "world.mechanics.challenge_resolution.perform_check",
                side_effect=lambda *_a, **_kw: mock_check_result,
            ):
                resolve_round(encounter, offense_check_fn=mock_offense_check)

        # Combat damage applied to opponent
        opponent.refresh_from_db()
        self.assertLess(
            opponent.health,
            50,
            "Combat participant should have dealt damage to opponent",
        )

        # Challenge post-pass resolved
        self.assertTrue(
            CharacterChallengeRecord.objects.filter(
                character=participant_challenge.character_sheet,
                challenge_instance=ci,
            ).exists(),
            "Challenge participant's resolution record should exist",
        )

    def test_ineligible_declaration_skipped_no_exception(self) -> None:
        """Declaration skipped gracefully when character has no matching capability at resolution.

        get_available_actions returns empty → no CharacterChallengeRecord created,
        no exception raised. Bridge row still deleted after the post-pass.
        """
        encounter, participant = self._setup_declaring_encounter()
        challenge_instance = ChallengeInstanceFactory()
        approach = ChallengeApproachFactory(
            challenge_template=challenge_instance.template,
        )

        RoundChallengeDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant,
            challenge_instance=challenge_instance,
            challenge_approach=approach,
        )

        # get_available_actions returns empty → ineligible
        with patch(
            "world.mechanics.services.get_available_actions",
            return_value=[],
        ):
            resolve_round(encounter)  # Must not raise

        # Bridge row deleted even on skip
        self.assertFalse(
            RoundChallengeDeclaration.objects.filter(
                encounter=encounter,
                round_number=1,
            ).exists(),
            "Bridge row should be deleted even for skipped (ineligible) declarations",
        )

        # No CharacterChallengeRecord — challenge was skipped
        character = participant.character_sheet.character
        self.assertFalse(
            CharacterChallengeRecord.objects.filter(
                character=character.sheet_data,
                challenge_instance=challenge_instance,
            ).exists(),
            "CharacterChallengeRecord should NOT exist when declaration was skipped",
        )

    def test_ineligible_skip_does_not_block_other_declarations(self) -> None:
        """Ineligible skip for one participant does not prevent others from resolving."""
        encounter, participant_ineligible = self._setup_declaring_encounter()
        sheet2 = CharacterSheetFactory()
        participant_eligible = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet2,
            status=ParticipantStatus.ACTIVE,
        )
        CharacterVitals.objects.create(character_sheet=sheet2, health=100, max_health=100)

        ci_ineligible = ChallengeInstanceFactory()
        approach_ineligible = ChallengeApproachFactory(
            challenge_template=ci_ineligible.template,
        )
        ci_eligible = ChallengeInstanceFactory()
        approach_eligible = ChallengeApproachFactory(
            challenge_template=ci_eligible.template,
        )

        RoundChallengeDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant_ineligible,
            challenge_instance=ci_ineligible,
            challenge_approach=approach_ineligible,
        )
        RoundChallengeDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant_eligible,
            challenge_instance=ci_eligible,
            challenge_approach=approach_eligible,
        )

        cap_source = _make_dummy_capability_source()

        def patched_get_available_actions(
            character: object, location: object, capability_sources: object = None
        ) -> list[AvailableAction]:
            if character == participant_eligible.character_sheet.character:
                return [
                    _make_available_action(
                        challenge_instance_id=ci_eligible.pk,
                        approach_id=approach_eligible.pk,
                        capability_source=cap_source,
                    )
                ]
            # participant_ineligible gets empty list → skipped
            return []

        with patch(
            "world.mechanics.services.get_available_actions",
            side_effect=patched_get_available_actions,
        ):
            with patch(
                "world.mechanics.challenge_resolution.perform_check",
                side_effect=lambda *_a, **_kw: self._make_mock_check_result(),
            ):
                resolve_round(encounter)  # Must not raise

        # Ineligible: no record
        self.assertFalse(
            CharacterChallengeRecord.objects.filter(
                character=participant_ineligible.character_sheet,
            ).exists(),
        )

        # Eligible: record exists
        self.assertTrue(
            CharacterChallengeRecord.objects.filter(
                character=participant_eligible.character_sheet,
            ).exists(),
        )


class OffenseCheckSourceTests(TestCase):
    """#2014, #5394: the offense check is the shared magic check when the caster has a Path."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()
        from decimal import Decimal

        cls.effect_attack = EffectTypeFactory(name="Attack", base_power=20)
        cls.gift = GiftFactory()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )

    def _setup_encounter(self):
        """Create a simple encounter: 1 PC, 1 mook, declaration phase.

        Copied from ResolveRoundBasicTests._setup_encounter — sets up the full
        magic pipeline requirements (CharacterAnima, CharacterEngagement, room
        location) so tests can pass an offense_check_fn to route through
        resolve_combat_technique.
        """
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        pool = ThreatPoolFactory()
        entry = ThreatPoolEntryFactory(pool=pool, base_damage=30)
        opponent = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.MOOK,
            health=50,
            max_health=50,
            threat_pool=pool,
        )
        sheet = CharacterSheetFactory()
        participant = CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet,
        )
        CharacterVitals.objects.create(character_sheet=sheet, health=100, max_health=100)
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        CharacterEngagementFactory(character=sheet)
        room = ObjectDBFactory(
            db_key="TestRoomOffenseCheckSource",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        sheet.character.location = room
        sheet.character.save()

        technique = TechniqueFactory(
            gift=self.gift,
            effect_type=self.effect_attack,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        action = CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=opponent,
        )
        # NPC action targeting the PC
        npc_action = CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=1,
            threat_entry=entry,
        )
        npc_action.targets.add(participant)

        return encounter, participant, opponent, action, npc_action

    def _recording_check_fn(self, captured):
        """Wrap this file's existing offense_check_fn fake so it also records."""

        def inner(*args, **kwargs):  # type: ignore[no-untyped-def]
            return make_check_result(2)

        def check_fn(character, check_type, extra_modifiers=0, fatigue_penalty=0, **kwargs):
            captured.append(check_type)
            return inner(
                character,
                check_type,
                extra_modifiers=extra_modifiers,
                fatigue_penalty=fatigue_penalty,
                **kwargs,
            )

        return check_fn

    def test_pc_with_no_path_rolls_template_check(self) -> None:
        encounter, _participant, _opponent, action, _npc_action = self._setup_encounter()
        technique = action.focused_action
        captured = []
        resolve_round(encounter, offense_check_fn=self._recording_check_fn(captured))
        # The attack roll and the impact roll are both made on the cast's check.
        self.assertEqual(set(captured), {technique.action_template.check_type})

    def test_pc_with_a_path_rolls_the_magic_check(self) -> None:
        from world.classes.factories import PathFactory
        from world.magic.seeds_cast import get_magic_check_type
        from world.progression.factories import CharacterPathHistoryFactory

        encounter, participant, _opponent, action, _npc_action = self._setup_encounter()
        technique = action.focused_action
        CharacterPathHistoryFactory(character=participant.character_sheet, path=PathFactory())

        captured = []
        resolve_round(encounter, offense_check_fn=self._recording_check_fn(captured))
        self.assertEqual(set(captured), {get_magic_check_type()})
        self.assertNotEqual(get_magic_check_type(), technique.action_template.check_type)
