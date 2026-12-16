"""Tests for combat encounter lifecycle service functions."""

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
import pytest

from actions.errors import ActionDispatchError
from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectType
from world.checks.factories import CheckTypeFactory, ConsequenceEffectFactory, ConsequenceFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.checks.types import CheckResult
from world.combat.constants import (
    ActionCategory,
    CombatManeuver,
    EncounterOutcome,
    EncounterType,
    OpponentStatus,
    OpponentTier,
    PaceMode,
    ParticipantStatus,
    RiskLevel,
    StakesLevel,
    TargetingMode,
    TargetSelection,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    EscalationCurveFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponentAction,
    CombatParticipant,
    CombatRoundAction,
    FleeConfig,
    FleeTierModifier,
)
from world.combat.services import (
    add_opponent,
    add_participant,
    begin_declaration_phase,
    declare_action,
    declare_cover,
    declare_flee,
    get_flee_config,
    join_encounter,
    leave_encounter,
    resolve_round,
    select_npc_actions,
    update_encounter_settings,
)
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.services import get_active_conditions
from world.covenants.factories import CovenantRoleFactory
from world.fatigue.constants import EffortLevel
from world.magic.factories import EffectTypeFactory, GiftFactory, TechniqueFactory
from world.mechanics.constants import ManeuverEffectKey
from world.mechanics.maneuver_effects import get_maneuver_effect
from world.scenes.constants import InteractionMode, RoundStatus
from world.scenes.models import Interaction
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder
from world.vitals.models import CharacterVitals


class AddParticipantTest(TestCase):
    """Tests for add_participant service function."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.role = CovenantRoleFactory(speed_rank=3)

    def test_adds_participant(self) -> None:
        encounter = CombatEncounterFactory()
        sheet = CharacterSheetFactory()
        p = add_participant(encounter, sheet)
        assert p.encounter == encounter
        assert p.character_sheet == sheet
        assert p.covenant_role is None

    def test_adds_participant_with_covenant_role(self) -> None:
        encounter = CombatEncounterFactory()
        sheet = CharacterSheetFactory()
        p = add_participant(encounter, sheet, covenant_role=self.role)
        assert p.covenant_role == self.role


class AddOpponentTest(TestCase):
    """Tests for add_opponent service function."""

    def setUp(self) -> None:
        super().setUp()
        self.encounter = CombatEncounterFactory()
        self.pool = ThreatPoolFactory()

    def test_adds_mook(self) -> None:
        opponent = add_opponent(
            self.encounter,
            name="Goblin",
            tier=OpponentTier.MOOK,
            max_health=50,
            threat_pool=self.pool,
        )
        self.assertEqual(opponent.tier, OpponentTier.MOOK)
        self.assertEqual(opponent.health, 50)
        self.assertEqual(opponent.max_health, 50)

    def test_adds_boss_with_soak(self) -> None:
        opponent = add_opponent(
            self.encounter,
            name="Dragon",
            tier=OpponentTier.BOSS,
            max_health=500,
            threat_pool=self.pool,
            soak_value=80,
            probing_threshold=50,
        )
        self.assertEqual(opponent.soak_value, 80)
        self.assertEqual(opponent.probing_threshold, 50)


class BeginDeclarationPhaseTest(TestCase):
    """Tests for begin_declaration_phase service function."""

    def test_advances_round_and_sets_status(self) -> None:
        encounter = CombatEncounterFactory()
        CombatOpponentFactory(encounter=encounter)
        self.assertEqual(encounter.round_number, 0)

        begin_declaration_phase(encounter)
        self.assertEqual(encounter.round_number, 1)
        self.assertEqual(encounter.status, RoundStatus.DECLARING)

    def test_subsequent_call_advances_to_round_2(self) -> None:
        encounter = CombatEncounterFactory()
        CombatOpponentFactory(encounter=encounter)

        begin_declaration_phase(encounter)
        self.assertEqual(encounter.round_number, 1)

        # Reset status to BETWEEN_ROUNDS before calling again
        encounter.status = RoundStatus.BETWEEN_ROUNDS
        encounter.save(update_fields=["status"])

        begin_declaration_phase(encounter)
        self.assertEqual(encounter.round_number, 2)
        self.assertEqual(encounter.status, RoundStatus.DECLARING)

    def test_rejects_non_between_rounds_status(self) -> None:
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING)
        CombatOpponentFactory(encounter=encounter)
        with self.assertRaises(ValueError, msg="expected 'Between Rounds'"):
            begin_declaration_phase(encounter)

    def test_rejects_completed_status(self) -> None:
        encounter = CombatEncounterFactory(status=RoundStatus.COMPLETED)
        CombatOpponentFactory(encounter=encounter)
        with self.assertRaises(ValueError):
            begin_declaration_phase(encounter)

    def test_rejects_no_opponents(self) -> None:
        encounter = CombatEncounterFactory(status=RoundStatus.BETWEEN_ROUNDS)
        with self.assertRaises(ValueError, msg="no active opponents"):
            begin_declaration_phase(encounter)


class SelectNpcActionsTest(TestCase):
    """Tests for select_npc_actions service function."""

    def setUp(self) -> None:
        super().setUp()
        self.encounter = CombatEncounterFactory(round_number=1, status=RoundStatus.DECLARING)
        self.pool = ThreatPoolFactory()
        self.entry = ThreatPoolEntryFactory(
            pool=self.pool,
            targeting_mode=TargetingMode.SINGLE,
            target_selection=TargetSelection.RANDOM,
        )
        self.participant = CombatParticipantFactory(
            encounter=self.encounter,
        )
        CharacterVitals.objects.create(
            character_sheet=self.participant.character_sheet,
            health=100,
            max_health=100,
        )

    def test_selects_action_for_each_opponent(self) -> None:
        opponent = CombatOpponentFactory(encounter=self.encounter, threat_pool=self.pool)
        actions = select_npc_actions(self.encounter)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0].opponent, opponent)
        self.assertEqual(actions[0].threat_entry, self.entry)

    def test_skips_defeated_opponents(self) -> None:
        CombatOpponentFactory(
            encounter=self.encounter,
            threat_pool=self.pool,
            status=OpponentStatus.DEFEATED,
        )
        actions = select_npc_actions(self.encounter)
        self.assertEqual(len(actions), 0)

    def test_targets_assigned_to_action(self) -> None:
        CombatOpponentFactory(encounter=self.encounter, threat_pool=self.pool)
        actions = select_npc_actions(self.encounter)
        self.assertEqual(len(actions), 1)
        targets = list(actions[0].targets.all())
        self.assertIn(self.participant, targets)

    def test_rejects_non_declaring_status(self) -> None:
        self.encounter.status = RoundStatus.BETWEEN_ROUNDS
        self.encounter.save(update_fields=["status"])
        with self.assertRaises(ValueError, msg="expected 'Declaring'"):
            select_npc_actions(self.encounter)

    def test_rejects_resolving_status(self) -> None:
        self.encounter.status = RoundStatus.RESOLVING
        self.encounter.save(update_fields=["status"])
        with self.assertRaises(ValueError):
            select_npc_actions(self.encounter)

    def test_cooldown_excludes_recently_used_entry(self) -> None:
        """An entry on cooldown should not be selected."""
        # Use round 3 so cooldown math is clear: cooldown=2 means
        # earliest_allowed = max(1, 3-2+1) = 2, and we used it at round 2.
        encounter = CombatEncounterFactory(round_number=3, status=RoundStatus.DECLARING)
        pool = ThreatPoolFactory()
        normal_entry = ThreatPoolEntryFactory(pool=pool, weight=1)
        cooldown_entry = ThreatPoolEntryFactory(
            pool=pool,
            cooldown_rounds=2,
            weight=1000,  # Would always be picked if eligible
        )
        cooldown_participant = CombatParticipantFactory(encounter=encounter)
        CharacterVitals.objects.create(
            character_sheet=cooldown_participant.character_sheet,
            health=100,
            max_health=100,
        )
        opponent = CombatOpponentFactory(encounter=encounter, threat_pool=pool)
        CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=2,
            threat_entry=cooldown_entry,
        )
        actions = select_npc_actions(encounter)
        self.assertEqual(len(actions), 1)
        # Should have picked normal_entry, not cooldown_entry
        self.assertEqual(actions[0].threat_entry, normal_entry)


class DeclareActionTest(TestCase):
    """Tests for declare_action service function."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.effect_type = EffectTypeFactory(name="Attack", base_power=20)
        cls.gift = GiftFactory()
        # A condition's capability effect is read as points on the check ladder (#5350).
        ensure_level_ladder()

    def setUp(self) -> None:
        super().setUp()
        self.encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        self.participant = CombatParticipantFactory(encounter=self.encounter)
        CharacterVitals.objects.create(
            character_sheet=self.participant.character_sheet,
            health=100,
            max_health=100,
        )
        self.technique = TechniqueFactory(gift=self.gift, effect_type=self.effect_type)
        self.opponent = CombatOpponentFactory(encounter=self.encounter)

    def test_declare_action_valid(self) -> None:
        """A valid action declaration creates a CombatRoundAction."""
        action = declare_action(
            self.participant,
            focused_action=self.technique,
            focused_category=ActionCategory.PHYSICAL,
            effort_level=EffortLevel.MEDIUM,
            focused_opponent_target=self.opponent,
        )
        self.assertEqual(action.participant, self.participant)
        self.assertEqual(action.round_number, 1)
        self.assertEqual(action.focused_action, self.technique)
        self.assertEqual(action.focused_category, ActionCategory.PHYSICAL)

    def test_declare_action_wrong_status(self) -> None:
        """Raises ValueError if encounter is not DECLARING."""
        self.encounter.status = RoundStatus.BETWEEN_ROUNDS
        self.encounter.save(update_fields=["status"])
        with self.assertRaises(ValueError, msg="expected 'Declaring'"):
            declare_action(
                self.participant,
                focused_action=self.technique,
                focused_category=ActionCategory.PHYSICAL,
                effort_level=EffortLevel.MEDIUM,
            )

    def test_declare_action_unconscious_participant(self) -> None:
        """Raises ValueError if the participant cannot act (Unconscious → awareness 0).

        Eligibility now gates on can_act (awareness capability), not the removed
        vitals.status field. Applying an Unconscious condition that zeroes the
        AWARENESS capability is the canonical incapacitation path.
        """
        from world.conditions.constants import FoundationalCapability
        from world.conditions.factories import (
            CapabilityTypeFactory,
            ConditionCapabilityEffectFactory,
            UnconsciousConditionFactory,
        )
        from world.conditions.services import apply_condition

        awareness = CapabilityTypeFactory(
            name=FoundationalCapability.AWARENESS, innate_level_tenths=10
        )
        condition = UnconsciousConditionFactory()
        ConditionCapabilityEffectFactory(
            condition=condition, capability=awareness, level_tenths=-100
        )
        apply_condition(target=self.participant.character_sheet.character, condition=condition)
        with self.assertRaisesRegex(ValueError, "dead or incapacitated"):
            declare_action(
                self.participant,
                focused_action=self.technique,
                focused_category=ActionCategory.PHYSICAL,
                effort_level=EffortLevel.MEDIUM,
            )

    def test_declare_action_passive_matches_focus_rejected(self) -> None:
        """Raises ValueError if physical passive provided when focused on physical."""
        other_technique = TechniqueFactory(gift=self.gift, effect_type=self.effect_type)
        with self.assertRaises(ValueError, msg="passive must be None"):
            declare_action(
                self.participant,
                focused_action=self.technique,
                focused_category=ActionCategory.PHYSICAL,
                effort_level=EffortLevel.MEDIUM,
                physical_passive=other_technique,
            )


class JoinEncounterTest(TestCase):
    """Tests for join_encounter service function."""

    def test_player_joins_active_encounter(self) -> None:
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        CombatOpponentFactory(encounter=encounter)
        sheet = CharacterSheetFactory()
        participant = join_encounter(encounter, sheet)
        assert participant.encounter == encounter
        assert participant.status == ParticipantStatus.ACTIVE

    def test_cannot_join_completed_encounter(self) -> None:
        encounter = CombatEncounterFactory(status=RoundStatus.COMPLETED)
        sheet = CharacterSheetFactory()
        with pytest.raises(ValueError, match="Can only join during declaration or between rounds"):
            join_encounter(encounter, sheet)

    def test_cannot_join_twice(self) -> None:
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        CombatOpponentFactory(encounter=encounter)
        sheet = CharacterSheetFactory()
        join_encounter(encounter, sheet)
        with pytest.raises(ValueError, match="Already participating"):
            join_encounter(encounter, sheet)

    def test_can_join_between_rounds(self) -> None:
        encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS,
        )
        CombatOpponentFactory(encounter=encounter)
        sheet = CharacterSheetFactory()
        participant = join_encounter(encounter, sheet)
        assert participant.status == ParticipantStatus.ACTIVE


class LeaveEncounterTest(TestCase):
    """Tests for leave_encounter service function."""

    def _make_between_rounds_encounter(self) -> tuple:
        encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS,
            encounter_type=EncounterType.OPEN_ENCOUNTER,
        )
        CombatOpponentFactory(encounter=encounter)
        participant = CombatParticipantFactory(
            encounter=encounter,
            status=ParticipantStatus.ACTIVE,
        )
        return encounter, participant

    def test_leave_marks_participant_removed(self) -> None:
        _encounter, participant = self._make_between_rounds_encounter()
        leave_encounter(participant)
        participant.refresh_from_db()
        assert participant.status == ParticipantStatus.REMOVED

    def test_leave_blocked_when_not_between_rounds(self) -> None:
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        CombatOpponentFactory(encounter=encounter)
        participant = CombatParticipantFactory(encounter=encounter)
        with pytest.raises(ValueError, match="Between Rounds"):
            leave_encounter(participant)

    def test_leave_last_participant_triggers_abandoned(self) -> None:
        encounter, participant = self._make_between_rounds_encounter()
        leave_encounter(participant)
        encounter.refresh_from_db()
        assert encounter.status == RoundStatus.COMPLETED
        assert encounter.outcome == EncounterOutcome.ABANDONED

    def test_leave_with_other_participants_encounter_continues(self) -> None:
        encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS,
            encounter_type=EncounterType.OPEN_ENCOUNTER,
        )
        CombatOpponentFactory(encounter=encounter)
        leaver = CombatParticipantFactory(encounter=encounter, status=ParticipantStatus.ACTIVE)
        _stayer = CombatParticipantFactory(encounter=encounter, status=ParticipantStatus.ACTIVE)
        leave_encounter(leaver)
        encounter.refresh_from_db()
        assert encounter.status == RoundStatus.BETWEEN_ROUNDS

    def test_leave_already_removed_raises(self) -> None:
        _encounter, participant = self._make_between_rounds_encounter()
        participant.status = ParticipantStatus.REMOVED
        participant.save(update_fields=["status"])
        with pytest.raises(ValueError, match="participant status"):
            leave_encounter(participant)

    def test_leave_blocked_when_party_combat(self) -> None:
        encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS,
            encounter_type=EncounterType.PARTY_COMBAT,
        )
        CombatOpponentFactory(encounter=encounter)
        participant = CombatParticipantFactory(encounter=encounter, status=ParticipantStatus.ACTIVE)
        with pytest.raises(ValueError, match="Open Encounter"):
            leave_encounter(participant)


class DeclareFleeTest(TestCase):
    """Tests for declare_flee service function."""

    def _make_participant(
        self, status: str = RoundStatus.DECLARING, health: int = 50
    ) -> CombatParticipant:
        encounter = CombatEncounterFactory(status=status, round_number=1)
        participant = CombatParticipantFactory(encounter=encounter)
        CharacterVitals.objects.create(
            character_sheet=participant.character_sheet,
            health=health,
            max_health=100,
        )
        return participant

    def test_declares_flee_action(self) -> None:
        participant = self._make_participant()
        action = declare_flee(participant)
        assert action.focused_action is None
        assert action.focused_category is None
        assert action.is_ready is True

    def test_declare_flee_sets_maneuver_not_fled_status(self) -> None:
        """declare_flee sets maneuver=FLEE and leaves participant ACTIVE (no immediate FLED)."""
        participant = self._make_participant()
        action = declare_flee(participant)
        assert action.maneuver == CombatManeuver.FLEE
        participant.refresh_from_db()
        assert participant.status == ParticipantStatus.ACTIVE

    def test_cannot_flee_outside_declaring(self) -> None:
        participant = self._make_participant(status=RoundStatus.BETWEEN_ROUNDS)
        with pytest.raises(ValueError, match="expected 'Declaring'"):
            declare_flee(participant)

    def test_cannot_flee_when_dead(self) -> None:
        """Dead characters (life_state=DEAD) cannot declare flee."""
        from world.vitals.constants import CharacterLifeState

        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        participant = CombatParticipantFactory(encounter=encounter)
        CharacterVitals.objects.create(
            character_sheet=participant.character_sheet,
            health=0,
            max_health=100,
            life_state=CharacterLifeState.DEAD,
        )
        with pytest.raises(ValueError, match="dead"):
            declare_flee(participant)

    def test_cannot_flee_when_already_fled(self) -> None:
        """A participant who has already fled (status=FLED) cannot declare flee again."""
        participant = self._make_participant()
        participant.status = ParticipantStatus.FLED
        participant.save(update_fields=["status"])
        with pytest.raises(ValueError, match="no longer active"):
            declare_flee(participant)

    def test_redeclare_action_after_flee_clears_maneuver(self) -> None:
        """Calling declare_action after declare_flee resets maneuver to None."""
        effect_type = EffectTypeFactory(name="FleeReDeclare", base_power=20)
        gift = GiftFactory()
        participant = self._make_participant()
        opponent = CombatOpponentFactory(encounter=participant.encounter)
        technique = TechniqueFactory(gift=gift, effect_type=effect_type)

        declare_flee(participant)
        action = declare_action(
            participant,
            focused_action=technique,
            focused_category=ActionCategory.PHYSICAL,
            effort_level=EffortLevel.MEDIUM,
            focused_opponent_target=opponent,
        )
        assert action.maneuver is None

    def test_redeclare_flee_after_cover_clears_ally_target(self) -> None:
        """Re-declaring flee after cover sets maneuver=FLEE and focused_ally_target=None."""
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        participant = CombatParticipantFactory(encounter=encounter)
        ally = CombatParticipantFactory(encounter=encounter)
        CharacterVitals.objects.create(
            character_sheet=participant.character_sheet, health=50, max_health=100
        )
        CharacterVitals.objects.create(
            character_sheet=ally.character_sheet, health=50, max_health=100
        )

        declare_cover(participant, ally)
        action = declare_flee(participant)
        assert action.focused_ally_target is None
        assert action.maneuver == CombatManeuver.FLEE


class DeclareCoverTest(TestCase):
    """Tests for declare_cover service function."""

    def setUp(self) -> None:
        super().setUp()
        self.encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        self.participant = CombatParticipantFactory(encounter=self.encounter)
        self.ally = CombatParticipantFactory(encounter=self.encounter)
        CharacterVitals.objects.create(
            character_sheet=self.participant.character_sheet, health=50, max_health=100
        )
        CharacterVitals.objects.create(
            character_sheet=self.ally.character_sheet, health=50, max_health=100
        )

    def test_declare_cover_sets_maneuver_and_ally(self) -> None:
        """declare_cover creates an action with maneuver=COVER, the ally target, is_ready=True."""
        action = declare_cover(self.participant, self.ally)
        assert action.maneuver == CombatManeuver.COVER
        assert action.focused_ally_target == self.ally
        assert action.is_ready is True
        self.participant.refresh_from_db()
        assert self.participant.status == ParticipantStatus.ACTIVE

    def test_declare_cover_rejects_self(self) -> None:
        """Cannot cover yourself."""
        with pytest.raises(ValueError, match="Cannot cover yourself"):
            declare_cover(self.participant, self.participant)

    def test_declare_cover_rejects_inactive_or_foreign_ally(self) -> None:
        """Ally must be active and in the same encounter."""
        # Inactive ally (FLED) in the same encounter
        self.ally.status = ParticipantStatus.FLED
        self.ally.save(update_fields=["status"])
        with pytest.raises(ValueError, match="active participant in this encounter"):
            declare_cover(self.participant, self.ally)

        # Foreign encounter ally
        other_encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        foreign_ally = CombatParticipantFactory(encounter=other_encounter)
        CharacterVitals.objects.create(
            character_sheet=foreign_ally.character_sheet, health=50, max_health=100
        )
        with pytest.raises(ValueError, match="active participant in this encounter"):
            declare_cover(self.participant, foreign_ally)

    def test_declare_cover_rejects_outside_declaring(self) -> None:
        """Cannot cover outside DECLARING status."""
        self.encounter.status = RoundStatus.BETWEEN_ROUNDS
        self.encounter.save(update_fields=["status"])
        with pytest.raises(ValueError, match="expected 'Declaring'"):
            declare_cover(self.participant, self.ally)

    def test_cannot_cover_when_already_fled(self) -> None:
        """A participant who has already fled (status=FLED) cannot declare cover."""
        self.participant.status = ParticipantStatus.FLED
        self.participant.save(update_fields=["status"])
        with pytest.raises(ValueError, match="no longer active"):
            declare_cover(self.participant, self.ally)


class GetFleeConfigTest(TestCase):
    """Tests for get_flee_config service function."""

    def test_raises_does_not_exist_when_unseeded(self) -> None:
        """get_flee_config raises FleeConfig.DoesNotExist when no row exists."""
        FleeConfig.objects.filter(pk=1).delete()
        with pytest.raises(FleeConfig.DoesNotExist):
            get_flee_config()

    def test_returns_row_when_present(self) -> None:
        """get_flee_config returns the singleton when seeded."""
        check_type = CheckTypeFactory(name="flee-test")
        FleeConfig.objects.filter(pk=1).delete()
        config = FleeConfig.objects.create(pk=1, check_type=check_type)
        result = get_flee_config()
        assert result.pk == config.pk
        assert result.check_type == check_type


class ResolveFleeTest(SeededLevelLadderMixin, TestCase):
    """Tests for _resolve_flee inside resolve_round (#878).

    Flee resolves as a graded check during round resolution: PARTIAL or
    better escapes (PARTIAL at a cost via the consequence pool);
    FAILURE/BOTCH stays ACTIVE. Difficulty = base + max active-opponent
    tier modifier; covering allies add the catalog's Cover escape bonus each.
    """

    # Levels above the strongest enemy (level 1), or above the scene's level 1 with none.
    BASE_DIFFICULTY_LEVEL = 4
    BASE_DIFFICULTY = 50  # level 5's baseline: 18 + 8 x 4
    COVER_ESCAPE = 7

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # Lower speed rank than NPC_SPEED_RANK (15) → the fleer resolves first.
        cls.fast_role = CovenantRoleFactory(speed_rank=3)

    def _make_encounter(
        self,
        opponent_tiers: tuple[str, ...] = (OpponentTier.MOOK,),
    ) -> tuple:
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        opponents = [
            CombatOpponentFactory(encounter=encounter, tier=tier) for tier in opponent_tiers
        ]
        return encounter, opponents

    def _add_pc(self, encounter, role=None) -> CombatParticipant:
        sheet = CharacterSheetFactory()
        CharacterVitals.objects.create(character_sheet=sheet, health=100, max_health=100)
        return CombatParticipantFactory(
            encounter=encounter,
            character_sheet=sheet,
            covenant_role=role,
        )

    def _seed_config(self, **overrides) -> FleeConfig:
        FleeConfig.objects.filter(pk=1).delete()
        defaults = {
            "check_type": CheckTypeFactory(),
            "base_difficulty_level": self.BASE_DIFFICULTY_LEVEL,
        }
        defaults.update(overrides)
        return FleeConfig.objects.create(pk=1, **defaults)

    def _partial_pool_with_condition(self, success_level: int) -> tuple:
        """Build a pool with one consequence at the given tier that applies a condition."""
        tier_outcome = CheckOutcomeFactory(
            name=f"FleeTier{success_level}", success_level=success_level
        )
        condition_template = ConditionTemplateFactory(
            name=f"FleeCost{success_level}", has_progression=False
        )
        consequence = ConsequenceFactory(outcome_tier=tier_outcome, character_loss=False)
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.APPLY_CONDITION,
            condition_template=condition_template,
            target="self",
        )
        pool = ConsequencePoolFactory()
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        return pool, consequence, condition_template, tier_outcome

    def test_flee_success_marks_fled_without_consequence(self) -> None:
        """Forced SUCCESS (level 0) → FLED; the roll is recorded with no pool or consequence."""
        encounter, _ = self._make_encounter()
        participant = self._add_pc(encounter, role=self.fast_role)
        self._seed_config()
        declare_flee(participant)

        success = CheckOutcomeFactory(name="FleeTestSuccess", success_level=0)
        with force_check_outcome(success):
            resolve_round(encounter)

        participant.refresh_from_db()
        assert participant.status == ParticipantStatus.FLED
        roll = ConsequenceOutcome.objects.get()
        assert roll.outcome == success
        assert roll.pool is None
        assert roll.selected_consequence is None

    def test_flee_partial_escapes_at_a_cost(self) -> None:
        """Forced Partial Success (level 0) → FLED + pool consequence applied and recorded."""
        encounter, _ = self._make_encounter()
        participant = self._add_pc(encounter, role=self.fast_role)
        pool, consequence, condition_template, partial = self._partial_pool_with_condition(0)
        self._seed_config(consequence_pool=pool)
        declare_flee(participant)

        with force_check_outcome(partial):
            resolve_round(encounter)

        participant.refresh_from_db()
        assert participant.status == ParticipantStatus.FLED

        # The consequence APPLIED — its condition is active on the character.
        character = participant.character_sheet.character
        assert get_active_conditions(character, condition=condition_template).exists()

        # Provenance recorded against the flee ACTION interaction.
        outcome = ConsequenceOutcome.objects.get()
        assert outcome.character == participant.character_sheet
        assert outcome.pool == pool
        assert outcome.selected_consequence == consequence
        assert outcome.combat_interaction is not None

    def test_flee_narration_uses_persona_name_not_sheet_for(self) -> None:
        """Both the flee ACTION line and the FLED encounter line name the ACTIVE
        persona, never ``str(CharacterSheet)``'s "Sheet for {key}" (#4091 fix round 2).

        A single fleeing PC with no other participants completes the encounter
        as FLED, so this exercises both ``actor_label`` sites: the per-action
        flee narration (``_resolve_flee``) and the top-level encounter outcome
        line (``_broadcast_encounter_outcome``).
        """
        encounter, _ = self._make_encounter()
        participant = self._add_pc(encounter, role=self.fast_role)
        self._seed_config()
        persona = participant.character_sheet.primary_persona
        persona.name = "The Masked Flight Risk"
        persona.save(update_fields=["name"])
        declare_flee(participant)

        success = CheckOutcomeFactory(name="FleePersonaTestSuccess", success_level=0)
        with force_check_outcome(success):
            resolve_round(encounter)

        contents = " ".join(
            Interaction.objects.filter(
                scene=encounter.scene, mode=InteractionMode.OUTCOME
            ).values_list("content", flat=True)
        )
        assert "The Masked Flight Risk" in contents
        assert "Sheet for" not in contents

    def test_flee_failure_stays_active(self) -> None:
        """Forced FAILURE (level -2) → participant stays ACTIVE."""
        encounter, _ = self._make_encounter()
        participant = self._add_pc(encounter, role=self.fast_role)
        self._seed_config()
        declare_flee(participant)

        failure = CheckOutcomeFactory(name="FleeTestFailure", success_level=-2)
        with force_check_outcome(failure):
            resolve_round(encounter)

        participant.refresh_from_db()
        assert participant.status == ParticipantStatus.ACTIVE

    def test_flee_difficulty_uses_max_active_tier_modifier(self) -> None:
        """Difficulty = base + the worst (max) tier modifier among ACTIVE opponents."""
        encounter, _ = self._make_encounter(
            opponent_tiers=(OpponentTier.BOSS, OpponentTier.MOOK),
        )
        participant = self._add_pc(encounter, role=self.fast_role)
        self._seed_config()
        FleeTierModifier.objects.create(tier=OpponentTier.BOSS, difficulty_modifier_tenths=30)
        FleeTierModifier.objects.create(tier=OpponentTier.MOOK, difficulty_modifier_tenths=10)
        declare_flee(participant)

        success = CheckOutcomeFactory(name="FleeTestDifficulty", success_level=0)
        with force_check_outcome(success) as capture:
            resolve_round(encounter)

        # BOSS's 30 tenths of a level's width (8) is 24 points over the base
        assert capture.target_difficulty == self.BASE_DIFFICULTY + 24

    def test_flee_difficulty_is_base_with_no_active_opponents(self) -> None:
        """Zero ACTIVE opponents → difficulty is base alone (no auto-success term)."""
        encounter, opponents = self._make_encounter()
        opponents[0].status = OpponentStatus.DEFEATED
        opponents[0].save(update_fields=["status"])
        participant = self._add_pc(encounter, role=self.fast_role)
        self._seed_config()
        # A modifier row for the defeated opponent's tier must NOT contribute.
        FleeTierModifier.objects.create(tier=OpponentTier.MOOK, difficulty_modifier_tenths=10)
        declare_flee(participant)

        success = CheckOutcomeFactory(name="FleeTestNoOpponents", success_level=0)
        with force_check_outcome(success) as capture:
            resolve_round(encounter)

        assert capture.target_difficulty == self.BASE_DIFFICULTY

    def test_flee_cover_adds_bonus_per_covering_ally(self) -> None:
        """Two same-round COVER declarations targeting the fleer each add the catalog bonus."""
        encounter, _ = self._make_encounter()
        fleer = self._add_pc(encounter, role=self.fast_role)
        ally_one = self._add_pc(encounter)
        ally_two = self._add_pc(encounter)
        config = self._seed_config()
        escape = get_maneuver_effect(ManeuverEffectKey.COVER_ESCAPE_BONUS)
        escape.base_value = self.COVER_ESCAPE
        escape.save()

        declare_cover(ally_one, fleer)
        declare_cover(ally_two, fleer)
        declare_flee(fleer)

        success = CheckOutcomeFactory(name="FleeTestCover", success_level=0)
        forced_result = CheckResult(
            check_type=config.check_type,
            outcome=success,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )
        with patch(
            "world.checks.consequence_resolution.perform_check",
            return_value=forced_result,
        ) as mock_check:
            resolve_round(encounter)

        mock_check.assert_called_once()
        extra_modifiers = mock_check.call_args.args[3]
        assert extra_modifiers == 2 * self.COVER_ESCAPE

        fleer.refresh_from_db()
        assert fleer.status == ParticipantStatus.FLED

    def test_successful_flee_protects_from_same_round_npc_action(self) -> None:
        """A fleer who escapes before the NPC acts takes no damage this round."""
        encounter, opponents = self._make_encounter()
        opponent = opponents[0]
        participant = self._add_pc(encounter, role=self.fast_role)
        self._seed_config()

        entry = ThreatPoolEntryFactory(pool=opponent.threat_pool)
        npc_action = CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=1,
            threat_entry=entry,
        )
        npc_action.targets.add(participant)
        declare_flee(participant)

        success = CheckOutcomeFactory(name="FleeTestProtection", success_level=0)
        with force_check_outcome(success):
            result = resolve_round(encounter)

        participant.refresh_from_db()
        assert participant.status == ParticipantStatus.FLED

        vitals = CharacterVitals.objects.get(character_sheet=participant.character_sheet)
        assert vitals.health == 100

        npc_outcomes = [o for o in result.action_outcomes if o.entity_type == "npc"]
        assert all(not o.damage_results for o in npc_outcomes)


class SceneParticipationOnCombatEntryTest(TestCase):
    """Tests that add_participant creates SceneParticipation when encounter has a scene."""

    def setUp(self) -> None:
        from evennia_extensions.factories import ObjectDBFactory
        from world.roster.factories import RosterEntryFactory, RosterTenureFactory

        self.room = ObjectDBFactory(
            db_key="CombatRoom",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.character_sheet = CharacterSheetFactory()
        entry = RosterEntryFactory(character_sheet=self.character_sheet)
        tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
        self.account = tenure.player_data.account

    def test_add_participant_creates_scene_participation(self) -> None:
        from world.scenes.factories import SceneFactory
        from world.scenes.interaction_services import _get_account_for_character
        from world.scenes.models import SceneParticipation

        scene = SceneFactory(room=self.room)
        enc = CombatEncounterFactory(scene=scene, room=self.room)
        add_participant(enc, self.character_sheet)

        account_id = _get_account_for_character(self.character_sheet.character.pk)
        self.assertTrue(
            SceneParticipation.objects.filter(scene=scene, account_id=account_id).exists()
        )


class MaybePauseEncounterForDisconnectTests(TestCase):
    def test_pauses_live_encounter(self) -> None:
        from world.combat.services import maybe_pause_encounter_for_disconnect

        encounter = CombatEncounterFactory()
        sheet = CharacterSheetFactory()
        CombatParticipantFactory(
            encounter=encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )

        maybe_pause_encounter_for_disconnect(sheet)

        encounter.refresh_from_db()
        assert encounter.is_paused is True

    def test_no_active_participant_is_a_noop(self) -> None:
        from world.combat.services import maybe_pause_encounter_for_disconnect

        sheet = CharacterSheetFactory()
        # No CombatParticipant row at all — must not raise.
        maybe_pause_encounter_for_disconnect(sheet)

    def test_completed_encounter_is_not_paused(self) -> None:
        from django.utils import timezone

        from world.combat.services import maybe_pause_encounter_for_disconnect

        encounter = CombatEncounterFactory(completed_at=timezone.now())
        sheet = CharacterSheetFactory()
        CombatParticipantFactory(
            encounter=encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )

        maybe_pause_encounter_for_disconnect(sheet)

        encounter.refresh_from_db()
        assert encounter.is_paused is False

    def test_fled_participant_is_not_paused(self) -> None:
        from world.combat.services import maybe_pause_encounter_for_disconnect

        encounter = CombatEncounterFactory()
        sheet = CharacterSheetFactory()
        CombatParticipantFactory(
            encounter=encounter, character_sheet=sheet, status=ParticipantStatus.FLED
        )

        maybe_pause_encounter_for_disconnect(sheet)

        encounter.refresh_from_db()
        assert encounter.is_paused is False


class ResolveRoundClimacticMomentBlockTests(TestCase):
    def test_blocks_when_active_participant_mid_crossing(self) -> None:
        from world.magic.factories import wire_audere_power_multipliers
        from world.magic.tests.majora_fixtures import build_crossing_world

        wire_audere_power_multipliers()
        (_character, mid_crossing_sheet, _threshold, _prospect, _puissant, _offer) = (
            build_crossing_world(5, "_resolveblock")
        )
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        CombatParticipantFactory(
            encounter=encounter,
            character_sheet=mid_crossing_sheet,
            status=ParticipantStatus.ACTIVE,
        )

        with self.assertRaises(ActionDispatchError) as ctx:
            resolve_round(encounter)
        assert ctx.exception.code == ActionDispatchError.PARTICIPANT_MID_CROSSING

    def test_does_not_block_when_is_paused_false_and_no_one_mid_crossing(self) -> None:
        """Proves the hard block is a separate check from is_paused, not
        accidentally gated by it — must still allow resolution normally when
        nobody is mid-crossing, regardless of is_paused state."""
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, is_paused=False
        )
        sheet = CharacterSheetFactory()
        CombatParticipantFactory(
            encounter=encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        CharacterVitals.objects.get_or_create(
            character_sheet=sheet, defaults={"health": 100, "max_health": 100}
        )

        resolve_round(encounter)  # Must not raise PARTICIPANT_MID_CROSSING.

    def test_does_not_block_after_crossing_resolves(self) -> None:
        """A resolved crossing (Majora condition, no pending offer) must not freeze
        the encounter: the crosser keeps fighting (#4098 decision 9, scenario 3)."""
        from world.magic.audere_majora import PendingAudereMajoraOffer
        from world.magic.factories import wire_audere_power_multipliers
        from world.magic.tests.majora_fixtures import build_crossing_world

        _audere, majora = wire_audere_power_multipliers()
        (character, sheet, _t, _p, _q, _offer) = build_crossing_world(5, "_postcross")
        PendingAudereMajoraOffer.objects.filter(character_sheet=sheet).delete()
        ConditionInstanceFactory(target=character, condition=majora)
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        CombatParticipantFactory(
            encounter=encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        CharacterVitals.objects.get_or_create(
            character_sheet=sheet, defaults={"health": 100, "max_health": 100}
        )

        resolve_round(encounter)  # must not raise PARTICIPANT_MID_CROSSING


class BlockIfParticipantMidCrossingQueryScalingTests(TestCase):
    """Regression (#1899 whole-branch review): the caller-side sheet-list build
    must not reintroduce a per-participant N+1 that the batched
    ``any_character_mid_audere_majora_crossing`` check exists to avoid (see
    ``world/magic/tests/test_audere_majora_crossing.py::
    test_batched_check_is_bounded_query_count``)."""

    def test_guard_query_count_bounded_regardless_of_participant_count(self) -> None:
        from world.combat.services import _block_if_participant_mid_audere_majora_crossing

        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        sheet_ids = [CharacterSheetFactory().pk for _ in range(12)]
        for sheet_id in sheet_ids:
            CombatParticipantFactory(
                encounter=encounter,
                character_sheet_id=sheet_id,
                status=ParticipantStatus.ACTIVE,
            )

        # 1 query for the select_related participant+sheet join, 1 for the
        # batched crossing check (PendingAudereMajoraOffer only — the block
        # covers the undecided-offer window, not the Majora condition; #4098
        # Task 5) — bounded regardless of participant count. A regression
        # that drops select_related would instead cost 1 + 12 (one per
        # participant) + 1.
        with self.assertNumQueries(2):
            _block_if_participant_mid_audere_majora_crossing(encounter)


class UpdateEncounterSettingsTests(TestCase):
    """Tests for update_encounter_settings (#3383, escalation curve tri-state #3552)."""

    def setUp(self) -> None:
        super().setUp()
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS,
            pace_mode=PaceMode.MANUAL,
            risk_level=RiskLevel.MODERATE,
            stakes_level=StakesLevel.LOCAL,
            round_number=1,
        )

    def test_updates_each_field_in_isolation(self) -> None:
        update_encounter_settings(self.encounter, stakes_level=StakesLevel.WORLD)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.stakes_level, StakesLevel.WORLD)
        self.assertEqual(self.encounter.risk_level, RiskLevel.MODERATE)

        update_encounter_settings(self.encounter, risk_level=RiskLevel.LETHAL)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.risk_level, RiskLevel.LETHAL)
        self.assertEqual(self.encounter.stakes_level, StakesLevel.WORLD)

        update_encounter_settings(self.encounter, pace_timer_minutes=25)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.pace_timer_minutes, 25)
        # pace_mode untouched (still MANUAL) — no side effects from unrelated fields.
        self.assertEqual(self.encounter.pace_mode, PaceMode.MANUAL)

    def test_updates_all_fields_combined(self) -> None:
        update_encounter_settings(
            self.encounter,
            stakes_level=StakesLevel.NATIONAL,
            risk_level=RiskLevel.HIGH,
            pace_mode=PaceMode.READY,
            pace_timer_minutes=30,
        )
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.stakes_level, StakesLevel.NATIONAL)
        self.assertEqual(self.encounter.risk_level, RiskLevel.HIGH)
        self.assertEqual(self.encounter.pace_mode, PaceMode.READY)
        self.assertEqual(self.encounter.pace_timer_minutes, 30)

    def test_omitted_fields_are_left_unchanged(self) -> None:
        update_encounter_settings(self.encounter)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.pace_mode, PaceMode.MANUAL)
        self.assertEqual(self.encounter.risk_level, RiskLevel.MODERATE)
        self.assertEqual(self.encounter.stakes_level, StakesLevel.LOCAL)

    def test_entering_timed_while_declaring_resets_round_started_at(self) -> None:
        """Decision 5: TIMED-entry resets round_started_at only while DECLARING."""
        self.encounter.status = RoundStatus.DECLARING
        self.encounter.round_started_at = timezone.now() - timedelta(hours=1)
        self.encounter.save(update_fields=["status", "round_started_at"])
        stale_started_at = self.encounter.round_started_at

        update_encounter_settings(self.encounter, pace_mode=PaceMode.TIMED)

        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.pace_mode, PaceMode.TIMED)
        self.assertGreater(self.encounter.round_started_at, stale_started_at)

    def test_entering_timed_while_between_rounds_leaves_round_started_at_alone(self) -> None:
        """Decision 5: no reset outside DECLARING (encounter stays BETWEEN_ROUNDS)."""
        self.assertEqual(self.encounter.status, RoundStatus.BETWEEN_ROUNDS)
        self.assertIsNone(self.encounter.round_started_at)

        update_encounter_settings(self.encounter, pace_mode=PaceMode.TIMED)

        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.pace_mode, PaceMode.TIMED)
        self.assertIsNone(self.encounter.round_started_at)

    def test_flipping_timed_to_manual_drops_out_of_the_timed_sweep(self) -> None:
        """Decision 4: no explicit teardown needed — the sweep query just stops
        matching once pace_mode leaves TIMED."""
        self.encounter.pace_mode = PaceMode.TIMED
        self.encounter.status = RoundStatus.DECLARING
        self.encounter.round_started_at = timezone.now() - timedelta(hours=1)
        self.encounter.save(update_fields=["pace_mode", "status", "round_started_at"])

        update_encounter_settings(self.encounter, pace_mode=PaceMode.MANUAL)

        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.pace_mode, PaceMode.MANUAL)
        candidate_ids = list(
            CombatEncounter.objects.filter(
                status=RoundStatus.DECLARING,
                pace_mode=PaceMode.TIMED,
                round_started_at__isnull=False,
            ).values_list("pk", flat=True)
        )
        self.assertNotIn(self.encounter.pk, candidate_ids)

    def test_flipping_to_ready_resolves_when_everyone_is_already_ready(self) -> None:
        """Decision 6: maybe_resolve_on_ready fires in the same call."""
        self.encounter.status = RoundStatus.DECLARING
        self.encounter.save(update_fields=["status"])
        first = CombatParticipantFactory(encounter=self.encounter, status=ParticipantStatus.ACTIVE)
        second = CombatParticipantFactory(encounter=self.encounter, status=ParticipantStatus.ACTIVE)
        for participant in (first, second):
            CharacterVitals.objects.create(
                character_sheet=participant.character_sheet, health=100, max_health=100
            )
            CombatRoundAction.objects.create(
                participant=participant,
                round_number=self.encounter.round_number,
                is_ready=True,
            )

        update_encounter_settings(self.encounter, pace_mode=PaceMode.READY)

        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.pace_mode, PaceMode.READY)
        self.assertNotEqual(self.encounter.status, RoundStatus.DECLARING)

    def test_flipping_to_ready_does_not_resolve_when_someone_is_not_ready(self) -> None:
        self.encounter.status = RoundStatus.DECLARING
        self.encounter.save(update_fields=["status"])
        first = CombatParticipantFactory(encounter=self.encounter, status=ParticipantStatus.ACTIVE)
        second = CombatParticipantFactory(encounter=self.encounter, status=ParticipantStatus.ACTIVE)
        CharacterVitals.objects.create(
            character_sheet=first.character_sheet, health=100, max_health=100
        )
        CharacterVitals.objects.create(
            character_sheet=second.character_sheet, health=100, max_health=100
        )
        CombatRoundAction.objects.create(
            participant=first, round_number=self.encounter.round_number, is_ready=True
        )
        CombatRoundAction.objects.create(
            participant=second, round_number=self.encounter.round_number, is_ready=False
        )

        update_encounter_settings(self.encounter, pace_mode=PaceMode.READY)

        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.pace_mode, PaceMode.READY)
        self.assertEqual(self.encounter.status, RoundStatus.DECLARING)

    def test_sets_escalation_curve(self) -> None:
        curve = EscalationCurveFactory()
        update_encounter_settings(self.encounter, escalation_curve=curve)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.escalation_curve_id, curve.pk)

    def test_omitted_curve_is_unchanged(self) -> None:
        curve = EscalationCurveFactory()
        self.encounter.escalation_curve = curve
        self.encounter.save(update_fields=["escalation_curve"])
        update_encounter_settings(self.encounter, stakes_level=StakesLevel.WORLD)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.escalation_curve_id, curve.pk)

    def test_clearing_curve_removes_room_triggers(self) -> None:
        curve = EscalationCurveFactory()
        self.encounter.escalation_curve = curve
        self.encounter.save(update_fields=["escalation_curve"])
        with patch("world.combat.escalation.remove_escalation_room_triggers") as mock_remove:
            update_encounter_settings(self.encounter, escalation_curve=None)
        self.encounter.refresh_from_db()
        self.assertIsNone(self.encounter.escalation_curve_id)
        mock_remove.assert_called_once_with(self.encounter)
