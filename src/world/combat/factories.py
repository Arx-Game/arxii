"""FactoryBoy factories for combat models."""

from decimal import Decimal

import factory
from factory import django as factory_django

from world.combat.constants import (
    DEFAULT_PACE_TIMER_MINUTES,
    DEFAULT_RISK_MULTIPLIERS,
    DEFAULT_STAKES_REQUIREMENTS,
    DEFAULT_TIER_TEMPLATES,
    SCALING_CONFIG_BASELINE_PARTY_SIZE,
    SCALING_CONFIG_PER_AVG_LEVEL_PCT,
    SCALING_CONFIG_PER_EXTRA_MEMBER_PCT,
    ActionCategory,
    BreakContributionKind,
    ClashActionSlot,
    ClashFlavor,
    ComboLearningMethod,
    DuelChallengeStatus,
    EncounterOutcome,
    EncounterType,
    EngagementLockStatus,
    LockInitiator,
    LockPcRole,
    OpponentMoveKind,
    OpponentTier,
    PaceMode,
    ParticipantStatus,
    RiskLevel,
    SelectionType,
    SpectacleKind,
    SpectacleReaction,
    StakesLevel,
    SurgeTriggerKind,
    SustainedKind,
    TargetingMode,
    TargetSelection,
)
from world.combat.models import (
    BossPhase,
    BreakBarConfig,
    BreakBarContribution,
    Clash,
    ClashConfig,
    ClashContribution,
    ClashRound,
    CombatEncounter,
    CombatOpponent,
    CombatOpponentAction,
    CombatOpponentMove,
    CombatParticipant,
    CombatPull,
    CombatPullResolvedEffect,
    CombatRoundAction,
    ComboDefinition,
    ComboLearning,
    ComboSlot,
    CreaturePhaseTemplate,
    CreatureTemplate,
    DuelChallenge,
    EncounterAftermathRule,
    EncounterScalingConfig,
    EngagementLock,
    EscalationCurve,
    OpponentTierTemplate,
    PendingOpponentAttack,
    PendingSelection,
    RiskScalingModifier,
    SocialManeuverConfig,
    SpectacleConfig,
    SpectacleReactionLine,
    SpectacleRecord,
    StakesLevelRequirement,
    StrainConfig,
    SurgeDegreeBand,
    SurgeTuning,
    SustainedAction,
    ThreatPool,
    ThreatPoolEntry,
    ThreatRecord,
    VowAddedEffectFiring,
)
from world.gm.constants import GMLevel
from world.magic.constants import EffectKind
from world.magic.factories import TechniqueFactory

# Factory-path string for the CharacterSheet sub-factory, referenced by
# multiple factories below. Centralized to avoid the duplicated-literal
# SonarCloud smell (python:S1192).
_CHARACTER_SHEET_FACTORY = "world.character_sheets.factories.CharacterSheetFactory"
_ROOM_TYPECLASS = "typeclasses.rooms.Room"
# Lazy model reference (Django app_label.ModelName) used as a factory Meta.model
# string, extracted to satisfy S1192.
_TRIGGER_DEFINITION_MODEL = "arxii.TriggerDefinition"
# SubFactory SelfAttribute path pulling the parent factory's own `encounter`
# attribute, referenced by several factories below (S1192).
_PARENT_ENCOUNTER_ATTR = "..encounter"


class CombatEncounterFactory(factory_django.DjangoModelFactory):
    """Factory for CombatEncounter."""

    class Meta:
        model = CombatEncounter

    encounter_type = EncounterType.PARTY_COMBAT
    pace_mode = PaceMode.TIMED
    pace_timer_minutes = DEFAULT_PACE_TIMER_MINUTES

    @factory.lazy_attribute
    def room(self) -> object:
        from evennia import create_object

        return create_object(_ROOM_TYPECLASS, key="Test Combat Room", nohome=True)

    @factory.lazy_attribute
    def scene(self) -> object:
        from world.scenes.factories import SceneFactory

        return SceneFactory(room=self.room)


class ThreatPoolFactory(factory_django.DjangoModelFactory):
    """Factory for ThreatPool."""

    class Meta:
        model = ThreatPool

    name = factory.Sequence(lambda n: f"Threat Pool {n}")


class ThreatPoolEntryFactory(factory_django.DjangoModelFactory):
    """Factory for ThreatPoolEntry."""

    class Meta:
        model = ThreatPoolEntry

    pool = factory.SubFactory(ThreatPoolFactory)
    name = factory.Sequence(lambda n: f"Attack {n}")
    attack_category = ActionCategory.PHYSICAL
    base_damage = 10
    damage_type = None
    weight = 10
    targeting_mode = TargetingMode.SINGLE
    target_selection = TargetSelection.SPECIFIC_ROLE


class CombatOpponentFactory(factory_django.DjangoModelFactory):
    """Factory for CombatOpponent.

    Default: ephemeral MOOK backed by a fresh CombatNPC at the encounter's room.
    When ``persona`` is supplied: uses the persona's character ObjectDB (non-ephemeral).

    Stores objectdb_id (FK integer, not the instance) to avoid caching an Evennia
    ObjectDB in the model's __dict__, which would break setUpTestData deepcopy
    (DbHolder is not deepcopyable).
    """

    class Meta:
        model = CombatOpponent

    encounter = factory.SubFactory(CombatEncounterFactory)
    tier = OpponentTier.MOOK
    name = factory.Sequence(lambda n: f"Opponent {n}")
    health = 50
    max_health = 50
    threat_pool = factory.SubFactory(ThreatPoolFactory)
    persona = None
    affinity = None

    @factory.lazy_attribute
    def objectdb_is_ephemeral(self) -> bool:
        return self.persona is None

    @factory.lazy_attribute
    def objectdb_id(self) -> int | None:  # type: ignore[override]
        if self.persona is not None:
            return self.persona.character_sheet.character_id

        from evennia import create_object
        from evennia.objects.models import ObjectDB

        from world.combat.typeclasses.combat_npc import CombatNPC

        # Fetch the room via PK rather than encounter.room to avoid caching an
        # Evennia ObjectDB instance on the encounter's FK cache, which would break
        # setUpTestData deepcopy (DbHolder is not deepcopyable).
        room_id = self.encounter.room_id
        room = ObjectDB.objects.get(pk=room_id) if room_id else None
        npc = create_object(CombatNPC, key=self.name, location=room, nohome=True)
        return npc.pk

    @factory.post_generation
    def stamp_standoff_profile(self, create: bool, extracted: object, **kwargs: object) -> None:
        """Stamp the template's standoff profile, as a real spawn does (#4361).

        A test that edits the template afterwards re-stamps with
        ``world.standoffs.factories.restamp_from_templates``.
        """
        if not create or self.creature_template_id is None:
            return
        from world.standoffs.services.placement import (
            placement_profile,
            stamp_opponent,
        )

        stamp_opponent(self, placement_profile(self.creature_template))


class BossOpponentFactory(CombatOpponentFactory):
    """Factory for a boss-tier CombatOpponent."""

    tier = OpponentTier.BOSS
    health = 500
    max_health = 500
    soak_value = 80
    probing_threshold = 50


class SwarmOpponentFactory(CombatOpponentFactory):
    """A swarm-tier opponent: count-based fodder, no soak.

    health/max_health are required columns but unused for swarms (damage
    routes through swarm_count). Defaults: 30 bodies, 5 damage per body,
    one outgoing attack per 6 bodies.
    """

    tier = OpponentTier.SWARM
    health = 1
    max_health = 1
    soak_value = 0
    swarm_count = 30
    max_swarm_count = 30
    body_toughness = 5
    bodies_per_attack = 6


class HeroKillerOpponentFactory(CombatOpponentFactory):
    """A Hero Killer: unbeatable endgame threat — PCs must flee."""

    tier = OpponentTier.HERO_KILLER
    health = 9999
    max_health = 9999
    soak_value = 200


class BossPhaseFactory(factory_django.DjangoModelFactory):
    """Factory for BossPhase."""

    class Meta:
        model = BossPhase

    opponent = factory.SubFactory(BossOpponentFactory)
    phase_number = factory.Sequence(lambda n: n + 1)
    threat_pool = factory.SubFactory(ThreatPoolFactory)


class CombatParticipantFactory(factory_django.DjangoModelFactory):
    """Factory for CombatParticipant."""

    class Meta:
        model = CombatParticipant

    encounter = factory.SubFactory(CombatEncounterFactory)
    character_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    status = ParticipantStatus.ACTIVE


class VowAddedEffectFiringFactory(factory_django.DjangoModelFactory):
    """Factory for VowAddedEffectFiring (#4581): one limited vow effect spent in round 1."""

    class Meta:
        model = VowAddedEffectFiring

    participant = factory.SubFactory(CombatParticipantFactory)
    effect = factory.SubFactory("world.covenants.factories.VowAddedEffectFactory")
    round_number = 1


class BreakBarContributionFactory(factory_django.DjangoModelFactory):
    """Factory for BreakBarContribution (#2642)."""

    class Meta:
        model = BreakBarContribution

    opponent = factory.SubFactory(BossOpponentFactory)
    participant = factory.SubFactory(CombatParticipantFactory)
    round_number = 1
    kind = BreakContributionKind.DAMAGE
    amount = 1


class ComboDefinitionFactory(factory_django.DjangoModelFactory):
    """Factory for ComboDefinition."""

    class Meta:
        model = ComboDefinition

    name = factory.Sequence(lambda n: f"Combo {n}")
    slug = factory.Sequence(lambda n: f"combo-{n}")
    description = "A powerful combo attack."
    bypass_soak = True
    bonus_damage = 50


class ComboSlotFactory(factory_django.DjangoModelFactory):
    """Factory for ComboSlot."""

    class Meta:
        model = ComboSlot

    combo = factory.SubFactory(ComboDefinitionFactory)
    slot_number = factory.Sequence(lambda n: n + 1)
    required_action_type = factory.SubFactory("world.magic.factories.EffectTypeFactory")


class ComboLearningFactory(factory_django.DjangoModelFactory):
    """Factory for ComboLearning."""

    class Meta:
        model = ComboLearning

    combo = factory.SubFactory(ComboDefinitionFactory)
    character_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    learned_via = ComboLearningMethod.TRAINING


# =============================================================================
# Resonance Pivot Spec A — Phase 6: CombatPull + CombatPullResolvedEffect
# =============================================================================


class CombatPullFactory(factory_django.DjangoModelFactory):
    """Factory for CombatPull.

    Encounter defaults to ``participant.encounter`` so the unique_together
    constraint (participant, round_number) is satisfied without callers having
    to supply it. Override ``encounter=...`` if you need a mismatched pair
    (services/tests should normally not).
    """

    class Meta:
        model = CombatPull

    participant = factory.SubFactory(CombatParticipantFactory)
    encounter = factory.SelfAttribute("participant.encounter")
    round_number = 1
    tier = 1
    resonance_spent = 1
    anima_spent = 1


class CombatPullResolvedEffectFactory(factory_django.DjangoModelFactory):
    """Factory for CombatPullResolvedEffect (default: FLAT_BONUS shape).

    Defaults satisfy clean() and DB CheckConstraints out-of-the-box. Override
    ``kind`` plus the matching payload fields to test other shapes; mirror the
    ThreadPullEffectFactory trait pattern in tests if needed.

    NOTE: this factory does NOT call full_clean(); kind/payload alignment is
    enforced at the DB layer via CheckConstraints (matches ThreadFactory style).
    """

    class Meta:
        model = CombatPullResolvedEffect

    pull = factory.SubFactory(CombatPullFactory)
    source_thread = factory.SubFactory("world.magic.factories.ThreadFactory")
    kind = EffectKind.FLAT_BONUS
    authored_value = 2
    level_multiplier = 2
    scaled_value = 4
    vital_target = None
    source_thread_level = 2
    source_tier = 1
    granted_capability = None
    capability_grant_value = None
    narrative_snippet = ""


class CombatRoundActionFactory(factory_django.DjangoModelFactory):
    """Factory for CombatRoundAction."""

    class Meta:
        model = CombatRoundAction

    participant = factory.SubFactory(CombatParticipantFactory)
    round_number = 1
    focused_opponent_target = None
    focused_ally_target = None


class CombatOpponentActionFactory(factory_django.DjangoModelFactory):
    """Factory for CombatOpponentAction."""

    class Meta:
        model = CombatOpponentAction

    opponent = factory.SubFactory(CombatOpponentFactory)
    round_number = 1
    threat_entry = factory.SubFactory(ThreatPoolEntryFactory)


class CombatOpponentMoveFactory(factory_django.DjangoModelFactory):
    """Factory for CombatOpponentMove (#4607). Defaults to a plain ADVANCE plan."""

    class Meta:
        model = CombatOpponentMove

    opponent = factory.SubFactory(CombatOpponentFactory)
    round_number = 1
    kind = OpponentMoveKind.ADVANCE


class PendingOpponentAttackFactory(factory_django.DjangoModelFactory):
    """Factory for PendingOpponentAttack (#2637)."""

    class Meta:
        model = PendingOpponentAttack

    encounter = factory.SubFactory(CombatEncounterFactory)
    opponent = factory.SubFactory(CombatOpponentFactory)
    threat_entry = factory.SubFactory(ThreatPoolEntryFactory)
    target = None
    declared_round = 1
    resolves_round = 2
    called_out = False


class SustainedActionFactory(factory_django.DjangoModelFactory):
    """Factory for SustainedAction (#2705)."""

    class Meta:
        model = SustainedAction

    encounter = factory.SubFactory(CombatEncounterFactory)
    participant = factory.SubFactory(CombatParticipantFactory)
    sustained_kind = SustainedKind.TECHNIQUE
    technique = factory.SubFactory(TechniqueFactory)
    ritual = None
    declared_round = 1
    resolves_round = 2
    absorption_budget = 3


# =============================================================================
# Clash factories (Task 1.7)
# =============================================================================


class StrainConfigFactory(factory_django.DjangoModelFactory):
    """Factory for StrainConfig singleton (pk=1)."""

    class Meta:
        model = StrainConfig
        django_get_or_create = ("pk",)

    pk = 1
    base_anima_fatigue_ratio = 25
    strain_anima_fatigue_ratio = 50


class SocialManeuverConfigFactory(factory_django.DjangoModelFactory):
    """Factory for the SocialManeuverConfig singleton (pk=1, #4739).

    Every designation defaults to unset. A passed field is applied even when the
    row already exists (``update_or_create``), unlike a plain get-or-create factory.
    """

    class Meta:
        model = SocialManeuverConfig

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        kwargs.pop("pk", None)
        instance, _ = model_class.objects.update_or_create(pk=1, defaults=kwargs)
        return instance


class ClashConfigFactory(factory_django.DjangoModelFactory):
    """Factory for ClashConfig singleton (pk=1)."""

    class Meta:
        model = ClashConfig
        django_get_or_create = ("pk",)

    pk = 1


class ClashFactory(factory_django.DjangoModelFactory):
    """Factory for a CLASH-flavor Clash (the default flavor).

    CLASH is the only flavor that requires ``npc_win_threshold``; the other
    three flavors must have it null.  Per-flavor subclasses override the fields
    that change so that every row passes ``Clash.clean()``.

    Uses SubFactory for encounter and npc_opponent (mirrors CombatPullFactory).
    The npc_opponent is created without an ObjectDB to avoid the setUpTestData
    deepcopy restriction; this mirrors the inline creation pattern in
    ClashModelTests.setUp().
    """

    class Meta:
        model = Clash

    encounter = factory.SubFactory(CombatEncounterFactory)

    @factory.lazy_attribute
    def npc_opponent(self) -> CombatOpponent:
        return CombatOpponent.objects.create(
            encounter=self.encounter,
            tier=OpponentTier.MOOK,
            name=f"Clash NPC {self.encounter.pk}",
            health=50,
            max_health=50,
        )

    resolution_consequence_pool = factory.SubFactory("actions.factories.ConsequencePoolFactory")
    flavor = ClashFlavor.CLASH
    progress = 0
    pc_win_threshold = 5
    # CLASH flavor: npc_win_threshold required, lock_pc_role and ward_ends_on_round null
    npc_win_threshold = -5
    lock_pc_role = None
    ward_ends_on_round = None
    started_round = 1


class LockClashFactory(ClashFactory):
    """Factory for a LOCK-flavor Clash.

    Overrides flavor-coupled fields so the row passes Clash.clean():
    - flavor = LOCK
    - lock_pc_role = SUSTAINING (required for LOCK)
    - npc_win_threshold = None (must be null for non-CLASH flavors)
    """

    flavor = ClashFlavor.LOCK
    lock_pc_role = LockPcRole.SUSTAINING
    npc_win_threshold = None


class WardClashFactory(ClashFactory):
    """Factory for a WARD-flavor Clash.

    Overrides flavor-coupled fields so the row passes Clash.clean():
    - flavor = WARD
    - ward_ends_on_round = 5 (required for WARD)
    - npc_win_threshold = None (must be null for non-CLASH flavors)
    """

    flavor = ClashFlavor.WARD
    ward_ends_on_round = 5
    npc_win_threshold = None


class BreakClashFactory(ClashFactory):
    """Factory for a BREAK-flavor Clash.

    BREAK has no flavored field of its own; only npc_win_threshold must be null.
    """

    flavor = ClashFlavor.BREAK
    npc_win_threshold = None


class ClashRoundFactory(factory_django.DjangoModelFactory):
    """Factory for ClashRound."""

    class Meta:
        model = ClashRound

    clash = factory.SubFactory(ClashFactory)
    round_number = 1
    pc_progress_delta = 1
    npc_progress_delta = 0
    progress_after = 1


class ClashContributionFactory(factory_django.DjangoModelFactory):
    """Factory for ClashContribution."""

    class Meta:
        model = ClashContribution

    clash_round = factory.SubFactory(ClashRoundFactory)
    character = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    action_slot = ClashActionSlot.FOCUSED
    anima_committed = 10
    check_outcome = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    progress_delta = 1


class EncounterAftermathRuleFactory(factory_django.DjangoModelFactory):
    """Factory for EncounterAftermathRule (#876)."""

    class Meta:
        model = EncounterAftermathRule

    outcome = EncounterOutcome.DEFEAT
    risk_level = RiskLevel.MODERATE
    check_type = factory.SubFactory("world.checks.factories.CheckTypeFactory")
    base_difficulty_level = 2
    consequence_pool = None


# =============================================================================
# Encounter scaling factories (#566)
# =============================================================================


class OpponentTierTemplateFactory(factory_django.DjangoModelFactory):
    """Factory for OpponentTierTemplate (one row per tier)."""

    class Meta:
        model = OpponentTierTemplate
        django_get_or_create = ("tier",)

    tier = OpponentTier.MOOK
    base_health = 30
    base_soak = 0
    base_probing_threshold = None
    base_swarm_count = None
    body_toughness = None
    bodies_per_attack = None
    barrier_strength = None
    boss_phase_count = 1
    base_actions_per_round = 1


class CreatureTemplateFactory(factory_django.DjangoModelFactory):
    """Factory for CreatureTemplate."""

    class Meta:
        model = CreatureTemplate

    name = factory.Sequence(lambda n: f"Creature {n}")
    tier = OpponentTier.BOSS


class CreaturePhaseTemplateFactory(factory_django.DjangoModelFactory):
    """Factory for CreaturePhaseTemplate."""

    class Meta:
        model = CreaturePhaseTemplate

    creature_template = factory.SubFactory(CreatureTemplateFactory)
    phase_number = 1
    soak_value = 5
    health_trigger_percentage = 1.0


class BreakBarConfigFactory(factory_django.DjangoModelFactory):
    """Factory for BreakBarConfig."""

    class Meta:
        model = BreakBarConfig

    boss_phase = factory.SubFactory(CreaturePhaseTemplateFactory)
    max_threshold = 30
    vulnerability_rounds = 2
    intensity_bonus = 2


class RiskScalingModifierFactory(factory_django.DjangoModelFactory):
    """Factory for RiskScalingModifier (one row per risk level)."""

    class Meta:
        model = RiskScalingModifier
        django_get_or_create = ("risk_level",)

    risk_level = RiskLevel.MODERATE
    multiplier = Decimal("1.00")


class StakesLevelRequirementFactory(factory_django.DjangoModelFactory):
    """Factory for StakesLevelRequirement (one row per stakes level)."""

    class Meta:
        model = StakesLevelRequirement
        django_get_or_create = ("stakes_level",)

    stakes_level = StakesLevel.LOCAL
    minimum_party_average_level = 0
    minimum_gm_level = GMLevel.STARTING


class EncounterScalingConfigFactory(factory_django.DjangoModelFactory):
    """Factory for EncounterScalingConfig singleton (pk=1)."""

    class Meta:
        model = EncounterScalingConfig
        django_get_or_create = ("pk",)

    pk = 1
    baseline_party_size = SCALING_CONFIG_BASELINE_PARTY_SIZE
    per_extra_member_pct = Decimal(SCALING_CONFIG_PER_EXTRA_MEMBER_PCT)
    per_avg_level_pct = Decimal(SCALING_CONFIG_PER_AVG_LEVEL_PCT)
    updated_by = None


def seed_scaling_defaults() -> EncounterScalingConfig:
    """Seed all four encounter-scaling config tables with authored defaults (#566).

    Idempotent on row identity (one row per enum value / the pk=1 singleton),
    but NOT edit-preserving: it uses update_or_create at every layer, so
    re-running RESETS every row to the authored defaults, overwriting any staff
    edits. This is intentional for pre-launch seeding from authored constants;
    do not call it where staff tuning must survive.

    Creates/updates:
    - One OpponentTierTemplate per OpponentTier (5 rows)
    - One RiskScalingModifier per RiskLevel (5 rows)
    - One StakesLevelRequirement per StakesLevel (5 rows)
    - EncounterScalingConfig pk=1 singleton

    Returns the EncounterScalingConfig singleton.
    """
    for tier, stats in DEFAULT_TIER_TEMPLATES.items():
        OpponentTierTemplate.objects.update_or_create(tier=tier, defaults=stats)

    for risk_level, multiplier in DEFAULT_RISK_MULTIPLIERS.items():
        RiskScalingModifier.objects.update_or_create(
            risk_level=risk_level,
            defaults={"multiplier": Decimal(multiplier)},
        )

    for stakes_level, reqs in DEFAULT_STAKES_REQUIREMENTS.items():
        StakesLevelRequirement.objects.update_or_create(
            stakes_level=stakes_level,
            defaults=reqs,
        )

    config, _ = EncounterScalingConfig.objects.update_or_create(
        pk=1,
        defaults={
            "baseline_party_size": SCALING_CONFIG_BASELINE_PARTY_SIZE,
            "per_extra_member_pct": Decimal(SCALING_CONFIG_PER_EXTRA_MEMBER_PCT),
            "per_avg_level_pct": Decimal(SCALING_CONFIG_PER_AVG_LEVEL_PCT),
        },
    )
    return config


# =============================================================================
# Playable combat scenario — composition helper, not a DjangoModelFactory.
# =============================================================================


from dataclasses import dataclass  # noqa: E402


@dataclass
class PlayableCombatScenario:
    """All the entities needed for a fully-playable combat encounter.

    Built by ``PlayableCombatScenarioFactory.create()``. Holds references
    to every entity in the scenario so tests / demo paths can interact
    with each one directly.
    """

    scene: object
    encounter: CombatEncounter
    participants: list[CombatParticipant]
    opponent: CombatOpponent
    clash: Clash
    threat_pool: ThreatPool
    threat_entry: ThreatPoolEntry


class PlayableCombatScenarioFactory:
    """Compose a complete combat scenario in one call.

    Wires a Scene + CombatEncounter (in DECLARING status) + 2 PC
    CombatParticipants (with character sheets, vitals, anima, a clash-capable
    technique) + 1 NPC CombatOpponent + an active Clash on a threat-entry.

    Used by:
      - The full UI round-trip integration test as a setUp.
      - The future ``just demo-combat`` recipe to spawn a playable scenario
        for a logged-in dev user.

    Sensible defaults; everything is overridable at the kwargs level via
    a subsequent customization pass.
    """

    @classmethod
    def create(
        cls,
        *,
        num_pcs: int = 2,
        npc_name: str = "Practice Dummy",
        round_number: int = 1,
    ) -> PlayableCombatScenario:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import (
            CharacterAnimaFactory,
            CharacterResonanceFactory,
            CharacterTechniqueFactory,
            ResonanceFactory,
            TechniqueFactory,
            ThreadFactory,
        )
        from world.scenes.constants import RoundStatus
        from world.scenes.factories import SceneFactory
        from world.vitals.models import CharacterVitals

        # Singletons (idempotent via django_get_or_create).
        ClashConfigFactory()
        StrainConfigFactory()

        # Scene + encounter.
        scene = SceneFactory()
        encounter = CombatEncounterFactory(
            scene=scene,
            status=RoundStatus.DECLARING,
            round_number=round_number,
        )

        # PCs.
        participants: list[CombatParticipant] = []
        resonance = ResonanceFactory()
        for _ in range(num_pcs):
            sheet = CharacterSheetFactory()
            CharacterVitals.objects.create(
                character_sheet=sheet,
                health=50,
                max_health=50,
                base_max_health=50,
            )
            CharacterAnimaFactory(character=sheet, current=10, maximum=10)
            CharacterResonanceFactory(character_sheet=sheet, resonance=resonance, balance=10)
            technique = TechniqueFactory(clash_capable=True)
            CharacterTechniqueFactory(character=sheet, technique=technique)
            ThreadFactory(owner=sheet, resonance=resonance)
            participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
            participants.append(participant)

        # NPC opponent.
        threat_pool = ThreatPoolFactory()
        threat_entry = ThreatPoolEntryFactory(pool=threat_pool, clash_capable=True)
        opponent = CombatOpponentFactory(
            encounter=encounter,
            name=npc_name,
            threat_pool=threat_pool,
            tier=OpponentTier.MOOK,
            health=30,
            max_health=30,
        )

        # Active clash, initiated by PC 1, targeting the opponent.
        clash = ClashFactory(
            encounter=encounter,
            npc_opponent=opponent,
            initiator=participants[0].character_sheet,
            triggering_threat_entry=threat_entry,
            started_round=round_number,
        )

        return PlayableCombatScenario(
            scene=scene,
            encounter=encounter,
            participants=participants,
            opponent=opponent,
            clash=clash,
            threat_pool=threat_pool,
            threat_entry=threat_entry,
        )


# =============================================================================
# Boss fight scenario — composition helper, not a DjangoModelFactory (#2095).
# =============================================================================


@dataclass
class BossFightScenario:
    """A fully-composed 3-PC-vs-boss encounter for the break-bar / vulnerability-
    window / phase-transition / enrage journey test.

    Built by ``BossFightScenarioFactory.create()``. The boss carries 3
    ``BossPhase`` rows, each with its own break bar (phase 1's config is also
    stamped directly onto the ``opponent``, mirroring what a real
    ``add_opponent``-driven spawn does for phase 1): phase 2 authors
    ``reinforcement_template``/``reinforcement_count`` (adds spawn on 1→2), and
    phase 3 authors an enraged ``damage_multiplier`` (stamped on 2→3). PCs 1-2
    share a learned combo (``ComboLearning`` already exists — the combo is
    known going in) whose ``bonus_damage`` both chips the break bar
    (``assess_break_bar``) and, bypassing soak, deals real HP damage. The
    threat pool's ``flat_entry`` carries a ``defense_check_type`` (required for
    ``opponent.damage_multiplier`` to apply — see ``resolve_npc_attack``) so
    the enrage delta is provable via a direct before/after damage comparison;
    ``condition_entry`` carries ``conditions_applied`` so an enemy-NPC attack
    landing a condition on a PC is provable via the resolution path.
    """

    scene: object
    encounter: CombatEncounter
    participants: list[CombatParticipant]
    techniques: list[object]
    opponent: CombatOpponent
    phases: list[BossPhase]
    combo: ComboDefinition
    threat_pool: ThreatPool
    flat_entry: ThreatPoolEntry
    condition_entry: ThreatPoolEntry
    condition_template: object
    reinforcement_template: CreatureTemplate
    defense_check_type: object
    # Filled only by ``create_full`` (#5424): one threat entry per attack shape beside the
    # main pool's ``flat_entry`` and ``condition_entry``, each in a pool of its own so a
    # test points the boss at one by changing ``opponent.threat_pool``; and a lieutenant.
    swarm_entry: ThreatPoolEntry | None = None
    blow_entry: ThreatPoolEntry | None = None
    hold_entry: ThreatPoolEntry | None = None
    lieutenant: CombatOpponent | None = None
    finisher: ComboDefinition | None = None


class BossFightScenarioFactory:
    """Compose a full 3-PC-vs-boss scenario in one call (#2095).

    Wires a Scene + CombatEncounter (DECLARING status) + ``num_pcs`` PC
    ``CombatParticipant``s (character sheet, vitals, anima, fatigue,
    engagement, one technique each of a distinct ``EffectType``) + a
    BOSS-tier ``CombatOpponent`` with 3 authored ``BossPhase`` rows (break
    bar / reinforcement / enrage) + a learned 2-PC combo + a threat pool
    carrying both a flat-damage entry and a condition-applying entry.

    Used by the boss-fight journey test (``test_boss_fight_journey.py``) as
    its scenario builder — mirrors ``PlayableCombatScenarioFactory``'s
    composition style.

    Authored numbers are deterministic by design (not tuned by trial and
    error) — see the journey test's module docstring for the full derivation.
    """

    @classmethod
    def create(
        cls,
        *,
        num_pcs: int = 3,
        sheets: list[object] | None = None,
        encounter_status: str | None = None,
        round_number: int = 1,
        room: object | None = None,
    ) -> BossFightScenario:
        """Compose the scenario.

        ``sheets`` seats those character sheets as the PCs (``num_pcs`` is then their
        count) instead of making new ones, so a journey can hand in played characters.
        ``encounter_status`` defaults to DECLARING; ``create_full`` passes BETWEEN_ROUNDS
        and round 0 so a test opens round 1 itself. ``room`` is where the fight happens
        (a room is made when it is left out).
        """
        from actions.factories import ActionTemplateFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.checks.factories import CheckTypeFactory
        from world.combat.constants import ComboLearningMethod
        from world.conditions.factories import ConditionTemplateFactory
        from world.fatigue.models import FatiguePool
        from world.magic.factories import (
            CharacterAnimaFactory,
            CharacterTechniqueFactory,
            EffectTypeFactory,
            GiftFactory,
            TechniqueFactory,
        )
        from world.mechanics.factories import CharacterEngagementFactory
        from world.scenes.constants import RoundStatus
        from world.scenes.factories import SceneFactory
        from world.vitals.models import CharacterVitals

        if sheets is not None:
            num_pcs = len(sheets)
        room_kwargs = {} if room is None else {"room": room}
        scene = SceneFactory(**room_kwargs)
        encounter = CombatEncounterFactory(
            scene=scene,
            status=encounter_status or RoundStatus.DECLARING,
            round_number=round_number,
            **room_kwargs,
        )

        # --- Threat pool: a flat-damage entry (defense_check_type set so the
        # enrage damage_multiplier applies — see resolve_npc_attack) and a
        # conditions_applied entry (enemy-NPC condition application). ---
        threat_pool = ThreatPoolFactory(name="Boss Threat Pool")
        defense_check_type = CheckTypeFactory(name="Boss Attack Defense")
        # Long duration so the condition survives the multi-round journey rather
        # than decaying away (default ConditionTemplate duration is 3 rounds)
        # before the journey test gets to assert it landed.
        condition_template = ConditionTemplateFactory(
            name="Scorched (Boss Fight)", default_duration_value=50
        )
        flat_entry = ThreatPoolEntryFactory(
            pool=threat_pool,
            name="Claw Swipe",
            base_damage=12,
            defense_check_type=defense_check_type,
        )
        condition_entry = ThreatPoolEntryFactory(
            pool=threat_pool,
            name="Venom Bite",
            base_damage=8,
            defense_check_type=defense_check_type,
        )
        condition_entry.conditions_applied.add(condition_template)

        # --- Boss opponent: phase 1's break bar stamped directly (mirrors what
        # a real spawn does for phase 1 — see _stamp_phase_break_bar_config). ---
        opponent = BossOpponentFactory(
            encounter=encounter,
            name="Factory Boss",
            health=100,
            max_health=100,
            soak_value=15,
            threat_pool=threat_pool,
            current_phase=1,
            break_bar_threshold=10,
            break_bar_current=10,
            vulnerability_rounds=2,
            vulnerability_intensity_bonus=2,
        )

        pool_p2 = ThreatPoolFactory(name="Boss Threat Pool - Phase 2+")
        add_template = CreatureTemplate.objects.create(
            name="Boss Fight Add",
            tier=OpponentTier.MOOK,
            threat_pool=pool_p2,
        )
        phase1 = BossPhaseFactory(
            opponent=opponent,
            phase_number=1,
            threat_pool=threat_pool,
            soak_value=15,
            break_bar_threshold=10,
            vulnerability_rounds=2,
            vulnerability_intensity_bonus=2,
            damage_multiplier=Decimal("1.0"),
        )
        phase2 = BossPhaseFactory(
            opponent=opponent,
            phase_number=2,
            threat_pool=pool_p2,
            soak_value=20,
            health_trigger_percentage=0.70,
            break_bar_threshold=1,
            vulnerability_rounds=2,
            vulnerability_intensity_bonus=2,
            damage_multiplier=Decimal("1.0"),
            reinforcement_template=add_template,
            reinforcement_count=2,
        )
        phase3 = BossPhaseFactory(
            opponent=opponent,
            phase_number=3,
            threat_pool=pool_p2,
            soak_value=10,
            health_trigger_percentage=0.30,
            break_bar_threshold=1,
            vulnerability_rounds=2,
            vulnerability_intensity_bonus=2,
            damage_multiplier=Decimal("2.50"),
        )

        # --- PCs: one technique each of a distinct EffectType. ---
        gift = GiftFactory()
        participants: list[CombatParticipant] = []
        techniques: list[object] = []
        for i in range(num_pcs):
            sheet = sheets[i] if sheets is not None else CharacterSheetFactory()
            CharacterVitals.objects.get_or_create(
                character_sheet=sheet,
                defaults={"health": 100, "max_health": 100, "base_max_health": 100},
            )
            CharacterAnimaFactory(character=sheet, current=50, maximum=50)
            FatiguePool.objects.get_or_create(character_sheet=sheet)
            CharacterEngagementFactory(character=sheet)
            effect_type = EffectTypeFactory(name=f"Boss Fight Effect {i}", base_power=10)
            technique = TechniqueFactory(
                gift=gift,
                effect_type=effect_type,
                action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
            )
            CharacterTechniqueFactory(character=sheet, technique=technique)
            participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
            participants.append(participant)
            techniques.append(technique)

        # --- Learned combo between PCs 1-2 (already known — no discovery needed). ---
        combo = ComboDefinitionFactory(
            name="Boss Fight Combo",
            bonus_damage=10,
            bypass_soak=True,
        )
        ComboSlotFactory(
            combo=combo,
            slot_number=1,
            required_action_type=techniques[0].effect_type,
        )
        ComboSlotFactory(
            combo=combo,
            slot_number=2,
            required_action_type=techniques[1].effect_type,
        )
        ComboLearningFactory(
            combo=combo,
            character_sheet=participants[0].character_sheet,
            learned_via=ComboLearningMethod.TRAINING,
        )
        ComboLearningFactory(
            combo=combo,
            character_sheet=participants[1].character_sheet,
            learned_via=ComboLearningMethod.TRAINING,
        )

        return BossFightScenario(
            scene=scene,
            encounter=encounter,
            participants=participants,
            techniques=techniques,
            opponent=opponent,
            phases=[phase1, phase2, phase3],
            combo=combo,
            threat_pool=threat_pool,
            flat_entry=flat_entry,
            condition_entry=condition_entry,
            condition_template=condition_template,
            reinforcement_template=add_template,
            defense_check_type=defense_check_type,
        )

    @classmethod
    def create_full(cls, *, sheets: list[object], room: object | None = None) -> BossFightScenario:
        """The boss scenario a journey builds once and varies (#5424).

        ``sheets`` are the played characters, in order: the first two are the combo's
        learners and every sheet gets a participant and a technique. The encounter waits
        BETWEEN_ROUNDS at round 0, so the test opens round 1 itself (a cynosure bonus, a
        weakness hunt or an ambush warning can then run first). Beside ``create``'s main pool,
        the boss gets one entry per attack shape in a pool of its own (a swarm of small hits,
        one big blow and a hold) and a lieutenant that reinforces it.
        """
        from world.scenes.constants import RoundStatus

        scenario = cls.create(
            sheets=sheets,
            encounter_status=RoundStatus.BETWEEN_ROUNDS,
            round_number=0,
            room=room,
        )
        defense = scenario.defense_check_type
        entries = {}
        for kind, fields in (
            (
                "swarm",
                {
                    "name": "Swarm Of Cuts",
                    "base_damage": 3,
                    "targeting_mode": TargetingMode.ALL,
                },
            ),
            ("blow", {"name": "Crushing Blow", "base_damage": 40}),
            (
                "hold",
                {
                    "name": "Iron Grip",
                    "base_damage": 4,
                    "is_lock_applying": True,
                    "clash_capable": True,
                    "clash_break_free_force": 5,
                },
            ),
        ):
            pool = ThreatPoolFactory(name=f"Boss {kind} pool")
            entries[kind] = ThreatPoolEntryFactory(pool=pool, defense_check_type=defense, **fields)
        scenario.swarm_entry = entries["swarm"]
        scenario.blow_entry = entries["blow"]
        scenario.hold_entry = entries["hold"]
        scenario.lieutenant = CombatOpponentFactory(
            encounter=scenario.encounter,
            name="Boss Lieutenant",
            tier=OpponentTier.ELITE,
            reinforces=scenario.opponent,
        )
        scenario.finisher = cls._create_finisher(scenario)
        return scenario

    @staticmethod
    def _create_finisher(scenario: BossFightScenario) -> ComboDefinition:
        """A finisher the first two PCs build up over two rounds (#5424).

        Its build-up is a staged condition each PC carries until the end of the fight. Stage 1
        takes one landed set-up, stage 2 a second, and stage 2 is the stage the finisher needs.
        The locked-in stage carries a botch-immunity modifier that covers every check, so the
        finisher cannot botch. Every name is a placeholder staff replace.
        """
        from world.combat.constants import ComboLearningMethod
        from world.conditions.constants import DurationType
        from world.conditions.factories import (
            ConditionModifierEffectFactory,
            ConditionStageFactory,
            ConditionTemplateFactory,
        )
        from world.mechanics.constants import BOTCH_IMMUNITY_CATEGORY_NAME
        from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
        from world.mechanics.models import ModifierTarget

        build_up = ConditionTemplateFactory(
            name="<placeholder> Finisher Build-up",
            has_progression=True,
            default_duration_type=DurationType.UNTIL_END_OF_COMBAT,
            is_stackable=False,
        )
        ConditionStageFactory(
            condition=build_up,
            stage_order=1,
            name="<placeholder> Set up",
            severity_threshold=1,
            rounds_to_next=None,
            severity_multiplier=1,
        )
        locked_in = ConditionStageFactory(
            condition=build_up,
            stage_order=2,
            name="<placeholder> Locked in",
            severity_threshold=2,
            rounds_to_next=None,
            severity_multiplier=1,
        )
        all_checks = ModifierTargetFactory(
            category=ModifierCategoryFactory(name=BOTCH_IMMUNITY_CATEGORY_NAME),
            name="<placeholder> No botch on any check",
            scope_all_checks=True,
        )
        ConditionModifierEffectFactory(
            condition=None, stage=locked_in, modifier_target=all_checks, value=1
        )
        ModifierTarget.clear_trait_cache()

        finisher = ComboDefinitionFactory(
            name="Boss Fight Finisher",
            bonus_damage=10,
            bypass_soak=True,
            is_finisher=True,
            required_progress_condition=build_up,
            required_progress_stage=2,
        )
        for slot_number, technique in enumerate(scenario.techniques[:2], start=1):
            ComboSlotFactory(
                combo=finisher, slot_number=slot_number, required_action_type=technique.effect_type
            )
        for participant in scenario.participants[:2]:
            ComboLearningFactory(
                combo=finisher,
                character_sheet=participant.character_sheet,
                learned_via=ComboLearningMethod.TRAINING,
            )
        return finisher


def wire_penetration_check_type():
    """Look up (or sample) the 'penetration' CheckType for the ward contest (#639, #767, #1706).

    ``checks.CheckCategory``/``CheckType``/``CheckTypeTrait`` and
    ``traits.Trait`` are content-repo-owned (#2698) — looked up via
    ``authored_or_sample()`` rather than invented unless ``SEED_SAMPLE_CONTENT``
    is on. No longer wipes and rewrites the composition on each run (#2698
    Part 1 — that reverted authored/staff-tuned weights on every Big Button
    press); ``authored_or_sample`` converges instead. Returns ``None`` when
    the category or the check type itself isn't authored. The check resolves
    through the shared rank/chart pipeline
    (ResultChart.get_chart_for_difference), so no per-CheckType chart row is
    needed; tests that need a concrete success level force it via
    force_check_outcome or an offense_check_fn override.

    Trait composition (willpower 1.00, intellect 0.50, Melee Combat 0.50):
    willpower mirrors the seeded magical_challenge check so a production
    caster rolls a real pool against the ward; the Melee Combat skill leg
    rewards martial awareness against warded foes (#1706).
    """
    from decimal import Decimal

    from world.checks.models import CheckCategory, CheckType, CheckTypeTrait
    from world.combat.constants import PENETRATION_CHECK_TYPE_NAME
    from world.seeds.combat_checks import ensure_melee_combat_skill
    from world.seeds.sample_content import authored_or_sample
    from world.traits.models import Trait, TraitCategory, TraitType

    category = authored_or_sample(CheckCategory, {}, name="Combat")
    if category is None:
        return None
    check_type = authored_or_sample(
        CheckType,
        {"description": "Penetrate a warded target's barrier (#639)."},
        name=PENETRATION_CHECK_TYPE_NAME,
        category=category,
    )
    if check_type is None:
        return None
    skill = ensure_melee_combat_skill()
    weight = Decimal("1.00")
    willpower = authored_or_sample(
        Trait,
        {"trait_type": TraitType.STAT, "category": TraitCategory.META, "is_public": True},
        name="willpower",
    )
    if willpower is not None:
        authored_or_sample(
            CheckTypeTrait, {"weight": weight}, check_type=check_type, trait=willpower
        )
    intellect = authored_or_sample(
        Trait,
        {"trait_type": TraitType.STAT, "category": TraitCategory.MENTAL, "is_public": True},
        name="intellect",
    )
    if intellect is not None:
        authored_or_sample(
            CheckTypeTrait, {"weight": Decimal("0.50")}, check_type=check_type, trait=intellect
        )
    if skill is not None:
        authored_or_sample(
            CheckTypeTrait, {"weight": Decimal("0.50")}, check_type=check_type, trait=skill
        )
    return check_type


def wire_penetration_modifier_target():
    """Look up the check-scoped 'penetration' ModifierTarget (#767).

    Links the mechanics ModifierTarget to the penetration CheckType through
    the target_check_type OneToOne, so "+penetration vs warded foes" buffs
    are ordinary CharacterModifier rows picked up by the CHARACTER source in
    collect_check_modifiers.

    ``mechanics.ModifierCategory``/``ModifierTarget`` are content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on. The penetration ``CheckType`` itself is unaffected — always seeded —
    since ``checks.CheckType`` is out of scope for this slice. Returns
    ``None`` when the ModifierCategory isn't authored.
    """
    from world.combat.constants import PENETRATION_CHECK_TYPE_NAME
    from world.mechanics.constants import CHECK_CATEGORY_NAME
    from world.mechanics.models import ModifierCategory, ModifierTarget
    from world.seeds.sample_content import authored_or_sample

    check_type = wire_penetration_check_type()
    category = authored_or_sample(ModifierCategory, {}, name=CHECK_CATEGORY_NAME)
    if category is None:
        return None
    return authored_or_sample(
        ModifierTarget,
        {
            "description": "Caster-side bonus to the penetration check vs warded targets.",
            "target_check_type": check_type,
            "is_active": True,
        },
        category=category,
        name=PENETRATION_CHECK_TYPE_NAME,
    )


def wire_flee_check_type():
    """Look up (or sample) the 'flee' CheckType for the flee-attempt check (#878, #1706).

    ``checks.CheckCategory``/``CheckType``/``CheckTypeTrait`` and
    ``traits.Trait`` are content-repo-owned (#2698) — looked up via
    ``authored_or_sample()`` rather than invented unless ``SEED_SAMPLE_CONTENT``
    is on. No longer wipes and rewrites the composition on each run (#2698
    Part 1 — that reverted authored/staff-tuned weights on every Big Button
    press); ``authored_or_sample`` converges instead. Returns ``None`` when
    the category or the check type itself isn't authored. The check resolves
    through the shared rank/chart pipeline
    (ResultChart.get_chart_for_difference), so no per-CheckType chart row is
    needed.

    Trait composition (agility 1.00, wits 0.50, Melee Combat 0.50): agility
    drives the raw physical escape burst; wits reflects situational reading
    and route choice under pressure; the Melee Combat skill leg rewards a
    trained fighter's situational reading (#1706). Both stats are seeded by
    the character seed helpers (_CHALLENGE_STAT_NAMES) so a production
    character rolls a real pool.
    """
    from decimal import Decimal

    from world.checks.models import CheckCategory, CheckType, CheckTypeTrait
    from world.combat.constants import FLEE_CHECK_TYPE_NAME
    from world.seeds.combat_checks import ensure_melee_combat_skill
    from world.seeds.sample_content import authored_or_sample
    from world.traits.models import Trait, TraitCategory, TraitType

    category = authored_or_sample(CheckCategory, {}, name="Combat")
    if category is None:
        return None
    check_type = authored_or_sample(
        CheckType,
        {"description": "Flee-attempt check rolled when a PC declares flee (#878)."},
        name=FLEE_CHECK_TYPE_NAME,
        category=category,
    )
    if check_type is None:
        return None
    skill = ensure_melee_combat_skill()
    agility = authored_or_sample(
        Trait,
        {"trait_type": TraitType.STAT, "category": TraitCategory.PHYSICAL, "is_public": True},
        name="agility",
    )
    if agility is not None:
        authored_or_sample(
            CheckTypeTrait, {"weight": Decimal("1.00")}, check_type=check_type, trait=agility
        )
    wits = authored_or_sample(
        Trait,
        {"trait_type": TraitType.STAT, "category": TraitCategory.MENTAL, "is_public": True},
        name="wits",
    )
    if wits is not None:
        authored_or_sample(
            CheckTypeTrait, {"weight": Decimal("0.50")}, check_type=check_type, trait=wits
        )
    if skill is not None:
        authored_or_sample(
            CheckTypeTrait, {"weight": Decimal("0.50")}, check_type=check_type, trait=skill
        )
    return check_type


def wire_flee_modifier_target():
    """Look up the check-scoped 'flee' ModifierTarget (#878).

    Links the mechanics ModifierTarget to the flee CheckType through
    the target_check_type OneToOne, so "+flee" buffs are ordinary
    CharacterModifier rows picked up by the CHARACTER source in
    collect_check_modifiers.

    ``mechanics.ModifierCategory``/``ModifierTarget`` are content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on. The flee ``CheckType`` itself is unaffected — always seeded — since
    ``checks.CheckType`` is out of scope for this slice. Returns ``None`` when
    the ModifierCategory isn't authored.
    """
    from world.combat.constants import FLEE_CHECK_TYPE_NAME
    from world.mechanics.constants import CHECK_CATEGORY_NAME
    from world.mechanics.models import ModifierCategory, ModifierTarget
    from world.seeds.sample_content import authored_or_sample

    check_type = wire_flee_check_type()
    category = authored_or_sample(ModifierCategory, {}, name=CHECK_CATEGORY_NAME)
    if category is None:
        return None
    return authored_or_sample(
        ModifierTarget,
        {
            "description": "Character-side bonus to the flee check (cover, boons, conditions).",
            "target_check_type": check_type,
            "is_active": True,
        },
        category=category,
        name=FLEE_CHECK_TYPE_NAME,
    )


def wire_melee_attack_action_template():
    """Seed the combat 'Melee Attack' ActionTemplate (#1706).

    The combat-flavored sibling of the magic standalone cast template
    (``seeds_cast.ensure_technique_cast_content``). Carries the seeded
    'Melee Combat' CheckType so physical techniques roll a combat check
    (skill + situational stat, default strength + Melee Combat) instead
    of the magic fallback (#2757: formerly 'Melee Attack'). Also carries the
    seeded 'Combat: Melee Offense' base ConsequencePool (#1995) — the combat
    sibling of the magic 'Magic: Technique Cast' base pool — so a standalone
    melee cast with no flavor chosen still resolves graded consequences rather
    than short-circuiting to check-only. Idempotent — ``get_or_create`` on the
    name; FK re-wiring ensures both links land even on a pre-existing row.

    ``checks.CheckCategory``/``CheckType`` are content-repo-owned (#2698) —
    looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is on. When
    neither the authored composition seed (``ensure_melee_attack_check_type``)
    nor the category/CheckType itself is available, the ActionTemplate is
    skipped entirely (returns ``None``) — ``check_type`` is a required FK.
    """
    from actions.constants import ActionTargetType, Pipeline
    from actions.models import ActionTemplate
    from world.checks.models import CheckCategory, CheckType
    from world.combat.seeds_offense import ensure_melee_offense_pool
    from world.seeds.sample_content import authored_or_sample

    # Resolve the 'Melee Combat' CheckType: prefer the authored seed
    # (seed_combat_check_content writes the full composition); fall back to a
    # gated lookup so the wire function is self-sufficient in test setups
    # that haven't run the combat_checks seed (mirrors how
    # get_standalone_cast_template self-seeds the magic template).
    category = authored_or_sample(CheckCategory, {}, name="Combat")
    if category is None:
        return None
    check_type = authored_or_sample(
        CheckType,
        {"description": "A melee combat roll: skill + situational stat (default strength)."},
        name="Melee Combat",
        category=category,
    )
    if check_type is None:
        return None
    pool = ensure_melee_offense_pool()
    template, _ = ActionTemplate.objects.get_or_create(
        name="Melee Attack",
        defaults={
            "check_type": check_type,
            "consequence_pool": pool,
            "category": "combat",
            "pipeline": Pipeline.SINGLE,
            "target_type": ActionTargetType.SINGLE,
            "description": "Standalone resolution spec for a melee attack.",
        },
    )
    changed = []
    if template.check_type_id != check_type.pk:
        template.check_type = check_type
        changed.append("check_type")
    if template.consequence_pool_id != pool.pk:
        template.consequence_pool = pool
        changed.append("consequence_pool")
    if changed:
        template.save(update_fields=changed)
    return template


class DuelChallengeFactory(factory_django.DjangoModelFactory):
    """Factory for DuelChallenge.

    Creates a PENDING duel challenge between two fresh CharacterSheets.
    Override challenger_sheet/challenged_sheet to test uniqueness constraints.
    The room FK mirrors CombatEncounterFactory's lazy_attribute pattern —
    creates a Room ObjectDB only when needed; pass room=None to omit it.
    """

    class Meta:
        model = DuelChallenge

    challenger_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    challenged_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    status = DuelChallengeStatus.PENDING

    @factory.lazy_attribute
    def room(self) -> object:
        from evennia import create_object

        return create_object(_ROOM_TYPECLASS, key="Duel Challenge Room", nohome=True)


class PvpDuelFactory:
    """Compose a symmetric PvP duel encounter in one call.

    Not a DjangoModelFactory (the duel setup is a service, not a single model).
    Wraps ``create_pvp_duel`` for use in tests and seed paths.

    Usage::

        duel = PvpDuelFactory.create(challenger_sheet=a, challenged_sheet=b, room=room)
        # duel is a CombatEncounter in DECLARING status.
    """

    @classmethod
    def create(
        cls,
        *,
        challenger_sheet: object | None = None,
        challenged_sheet: object | None = None,
        room: object | None = None,
        risk_level: str = RiskLevel.MODERATE,
    ) -> CombatEncounter:
        from evennia import create_object

        from world.character_sheets.factories import CharacterSheetFactory
        from world.combat.duels import create_pvp_duel

        if challenger_sheet is None:
            challenger_sheet = CharacterSheetFactory()
        if challenged_sheet is None:
            challenged_sheet = CharacterSheetFactory()
        if room is None:
            room = create_object(_ROOM_TYPECLASS, key="Duel Room", nohome=True)
        return create_pvp_duel(challenger_sheet, challenged_sheet, room, risk_level=risk_level)


class LethalDuelFactory:
    """Compose a lethal PC-vs-significant-NPC duel encounter in one call.

    Not a DjangoModelFactory (the setup is a service, not a single model).
    Wraps ``create_lethal_duel``; creates a fresh ThreatPool when none is
    supplied so callers can omit ``opponent_kwargs`` entirely.

    Usage::

        duel = LethalDuelFactory.create(pc_sheet=sheet, room=room)
        # duel is a CombatEncounter with risk_level=LETHAL in DECLARING status.

        # Custom NPC stats:
        pool = ThreatPoolFactory()
        duel = LethalDuelFactory.create(
            pc_sheet=sheet,
            room=room,
            opponent_kwargs={"name": "The Champion", "max_health": 300, "threat_pool": pool},
            tier=OpponentTier.BOSS,
        )
    """

    @classmethod
    def create(
        cls,
        *,
        pc_sheet: object | None = None,
        room: object | None = None,
        opponent_kwargs: dict | None = None,
        tier: str = OpponentTier.ELITE,
    ) -> CombatEncounter:
        from evennia import create_object

        from world.character_sheets.factories import CharacterSheetFactory
        from world.combat.duels import create_lethal_duel

        if pc_sheet is None:
            pc_sheet = CharacterSheetFactory()
        if room is None:
            room = create_object(_ROOM_TYPECLASS, key="Lethal Duel Room", nohome=True)
        if opponent_kwargs is None:
            opponent_kwargs = {
                "name": "Dueling Master",
                "max_health": 200,
                "threat_pool": ThreatPoolFactory(),
            }
        return create_lethal_duel(pc_sheet, opponent_kwargs, room, tier=tier)


def ensure_escalation_pace_check_type() -> object | None:
    """Look up (or sample) the 'Escalation Pace' CheckType (#872, extracted for #2013 reuse).

    ``checks.CheckCategory``/``CheckType``/``CheckTypeTrait`` and
    ``traits.Trait`` are content-repo-owned (#2698) — looked up rather than
    invented unless ``SEED_SAMPLE_CONTENT`` is on. Returns ``None`` when the
    category or the check type itself isn't authored.
    """
    from decimal import Decimal

    from world.checks.models import CheckCategory, CheckType, CheckTypeTrait
    from world.seeds.sample_content import authored_or_sample
    from world.traits.models import Trait, TraitCategory, TraitType

    category = authored_or_sample(CheckCategory, {}, name="Combat")
    if category is None:
        return None
    check = authored_or_sample(
        CheckType,
        {"description": "Keep control in pace with rising intensity."},
        name="Escalation Pace",
        category=category,
    )
    if check is None:
        return None
    # #1706 — seed the Escalation Pace check's wits stat leg (split-second
    # reading of rising combat intensity).
    wits = authored_or_sample(
        Trait,
        {"trait_type": TraitType.STAT, "category": TraitCategory.MENTAL, "is_public": True},
        name="wits",
    )
    if wits is None:
        return check
    authored_or_sample(CheckTypeTrait, {"weight": Decimal("1.00")}, check_type=check, trait=wits)
    return check


class EscalationCurveFactory(factory_django.DjangoModelFactory):
    """Factory for EscalationCurve. Doubles as seed content for staff authoring."""

    class Meta:
        model = EscalationCurve

    name = factory.Sequence(lambda n: f"Escalation Curve {n}")
    start_round = 2
    intensity_step = 1
    pace_difficulty_base_level = 0
    pace_difficulty_per_level_tenths = 0
    control_step_on_success = 1
    control_step_on_partial = 0
    control_step_on_botch = -1
    spike_intensity_amount = 2
    spike_minimum_track_points = 1
    peril_spike_intensity_amount = 3
    hated_foe_spike_intensity_amount = 3
    boss_phase_spike_intensity_amount = 2
    boss_enrage_spike_intensity_amount = 4
    boss_break_spike_intensity_amount = 4

    @factory.lazy_attribute
    def pace_check_type(self) -> object:
        """Factory-owned CheckType — not the gated #872 seed (#2698).

        ``ensure_escalation_pace_check_type()`` is content-repo-gated
        (``authored_or_sample``) and returns ``None`` when SEED_SAMPLE_CONTENT
        is off, which would violate this FK's NOT NULL constraint. A test
        factory must always produce a valid object regardless of that setting.

        It must also produce a *complete* one: the seed carries a wits leg
        (#1706 — resist-style checks roll their named stat), and a CheckType
        with no ``CheckTypeTrait`` rows resolves with zero trait points, so a
        hollow fixture would silently turn any check rolled through it into a
        coin flip. Reuses the existing row when one is already present, so a
        test that seeds and then builds a curve gets one composition, not two.
        """
        from decimal import Decimal

        from world.checks.models import CheckCategory, CheckType, CheckTypeTrait
        from world.traits.models import Trait, TraitCategory, TraitType

        category, _ = CheckCategory.objects.get_or_create(
            name="Combat", defaults={"description": "Checks involving physical combat."}
        )
        check_type, _ = CheckType.objects.get_or_create(
            name="Escalation Pace",
            category=category,
            defaults={"description": "Keep control in pace with rising intensity."},
        )
        wits, _ = Trait.objects.get_or_create(
            name="wits",
            defaults={
                "trait_type": TraitType.STAT,
                "category": TraitCategory.MENTAL,
                "is_public": True,
            },
        )
        CheckTypeTrait.objects.get_or_create(
            check_type=check_type, trait=wits, defaults={"weight": Decimal("1.00")}
        )
        return check_type


class SurgeTuningFactory(factory_django.DjangoModelFactory):
    """Factory for SurgeTuning (#4737). Pass ``trigger_kind``; it is unique per row."""

    class Meta:
        model = SurgeTuning

    trigger_kind = SurgeTriggerKind.TAUNT_RECEIVED
    check_type = factory.SubFactory("world.checks.factories.CheckTypeFactory")
    potency_base = 0
    potency_per_depth = 0


class SurgeDegreeBandFactory(factory_django.DjangoModelFactory):
    """Factory for SurgeDegreeBand (#4737)."""

    class Meta:
        model = SurgeDegreeBand

    tuning = factory.SubFactory(SurgeTuningFactory)
    outcome = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    intensity = 1
    control_change = 0
    condition = None


def wire_flee_config():
    """Seed the FleeConfig singleton (pk=1) + tier modifier rows + starter pool (#878).

    Idempotent — get_or_create at every layer; staff edits to base_difficulty
    or individual tier modifiers are preserved on re-runs. (Cover's escape bonus is
    the maneuver effect catalog's "Cover: escape bonus" row, #4783.)

    Starter pool has three label-only consequences (no APPLY_CONDITION effects)
    covering PARTIAL/FAILURE/BOTCH tiers.  APPLY_CONDITION effects are deferred
    until authored ConditionTemplate content lands (#878).

    Tier modifiers seeded:
        SWARM:      -5   (easy to flee a horde)
        MOOK:        0   (baseline)
        ELITE:      +5
        BOSS:       +10
        HERO_KILLER: +20 (nearly impossible solo)
    """
    from actions.models import ConsequencePool, ConsequencePoolEntry
    from world.checks.models import Consequence
    from world.combat.constants import (
        FLEE_BASE_DIFFICULTY_LEVEL,
        FLEE_PARTIAL_SUCCESS_LEVEL,
    )
    from world.combat.models import FleeConfig, FleeTierModifier, OpponentTier
    from world.traits.services import ensure_check_outcome

    # --- Outcome tiers for the starter pool ---
    # The canonical tiers a flee roll actually lands on (#5424): Partial Success is the
    # escape-at-cost threshold (FLEE_PARTIAL_SUCCESS_LEVEL = 0), and Failure and Critical
    # Failure mean the fleer stays in the fight. Written through ``ensure_check_outcome``
    # so the rows carry the canonical levels whichever seed ran first.
    partial_outcome = ensure_check_outcome("Partial Success", FLEE_PARTIAL_SUCCESS_LEVEL)
    failure_outcome = ensure_check_outcome("Failure", -1)
    botch_outcome = ensure_check_outcome("Critical Failure", -2)

    # --- Starter consequence pool ---
    pool, _ = ConsequencePool.objects.get_or_create(
        name="Flee Starter Pool",
        defaults={"description": "Starter consequence pool for flee-check outcomes (#878)."},
    )

    # Pool entries — (outcome_tier, label) is the stable natural key.
    # Note: if an outcome row is deleted and recreated, its new pk will cause
    # stale consequence rows to accumulate; avoid deleting seeded outcome rows.
    # label-only consequences: no APPLY_CONDITION effects until authored
    # ConditionTemplate content lands (#878).
    for outcome, label in [
        (partial_outcome, "Winded escape"),
        (failure_outcome, "Cornered"),
        (botch_outcome, "Stumbled badly"),
    ]:
        consequence, _ = Consequence.objects.get_or_create(
            outcome_tier=outcome,
            label=label,
            defaults={
                "weight": 1,
                "character_loss": False,
            },
        )
        ConsequencePoolEntry.objects.get_or_create(
            pool=pool,
            consequence=consequence,
        )

    # --- FleeConfig singleton ---
    # checks.CheckType is content-repo-owned (#2698); check_type is a required
    # FK, so the singleton is skipped entirely (never created with a null FK)
    # when the "flee" CheckType isn't authored and FleeConfig doesn't already
    # exist. FleeConfig's own docstring already anticipates a missing
    # singleton — "services use cached_singleton() and let DoesNotExist
    # propagate loudly" — so callers are expected to handle its absence.
    check_type = wire_flee_check_type()
    config = FleeConfig.objects.filter(pk=1).first()
    if config is None and check_type is not None:
        config, _ = FleeConfig.objects.get_or_create(
            pk=1,
            defaults={
                "check_type": check_type,
                "base_difficulty_level": FLEE_BASE_DIFFICULTY_LEVEL,
                "consequence_pool": pool,
            },
        )

    # --- Tier modifier rows ---
    for tier, modifier in [
        (OpponentTier.SWARM, -10),
        (OpponentTier.MOOK, 0),
        (OpponentTier.ELITE, 10),
        (OpponentTier.BOSS, 20),
        (OpponentTier.HERO_KILLER, 40),
    ]:
        FleeTierModifier.objects.get_or_create(
            tier=tier,
            defaults={"difficulty_modifier_tenths": modifier},
        )

    return config


# Sentinel parameter value resolved by the flows pipeline to the live event
# payload at dispatch time (FlowExecution variable_mapping seeds "payload";
# "@payload" is the @variable reference). Mirrors world.magic.factories.
_PAYLOAD_PARAM = "@payload"


def _build_escalation_spike_flow() -> object:
    """Look up the FlowDefinition with one CALL_SERVICE_FUNCTION step for the spike handler.

    The step calls ``relationship_spike_handler`` with the event payload.
    Shared by both escalation spike TriggerDefinitions (#872).

    ``flows.FlowDefinition``/``FlowStepDefinition`` are content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on. Returns ``None`` when the FlowDefinition isn't authored.
    """
    from flows.consts import FlowActionChoices
    from flows.models import FlowDefinition, FlowStepDefinition
    from world.seeds.sample_content import authored_or_sample

    flow = authored_or_sample(FlowDefinition, {}, name="escalation_relationship_spike")
    if flow is None:
        return None
    if not flow.steps.exists():
        authored_or_sample(
            FlowStepDefinition,
            {
                "action": FlowActionChoices.CALL_SERVICE_FUNCTION,
                "parameters": {"payload": _PAYLOAD_PARAM},
            },
            flow=flow,
            variable_name="world.combat.escalation.relationship_spike_handler",
            parent=None,
        )
    return flow


class EscalationSpikeOnIncapacitatedTriggerDefinitionFactory(factory_django.DjangoModelFactory):
    """TriggerDefinition for the CHARACTER_INCAPACITATED escalation spike (#872).

    Installed on encounter rooms by ``install_escalation_room_triggers``; calls
    the relationship spike handler so bonded co-combatants surge in intensity.
    """

    class Meta:
        model = _TRIGGER_DEFINITION_MODEL
        django_get_or_create = ("name",)

    name = "escalation_spike_on_incapacitated"
    event_name = "character_incapacitated"
    flow_definition = factory.LazyFunction(_build_escalation_spike_flow)
    priority = 50
    base_filter_condition = None  # all filtering happens in the service function


class EscalationSpikeOnKilledTriggerDefinitionFactory(factory_django.DjangoModelFactory):
    """TriggerDefinition for the CHARACTER_KILLED escalation spike (#872)."""

    class Meta:
        model = _TRIGGER_DEFINITION_MODEL
        django_get_or_create = ("name",)

    name = "escalation_spike_on_killed"
    event_name = "character_killed"
    flow_definition = factory.LazyFunction(_build_escalation_spike_flow)
    priority = 50
    base_filter_condition = None  # all filtering happens in the service function


def _build_peril_spike_flow() -> object:
    """Look up the FlowDefinition with one CALL_SERVICE_FUNCTION step for the peril handler (#2013).

    ``flows.FlowDefinition``/``FlowStepDefinition`` are content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on. Returns ``None`` when the FlowDefinition isn't authored.
    """
    from flows.consts import FlowActionChoices
    from flows.models import FlowDefinition, FlowStepDefinition
    from world.seeds.sample_content import authored_or_sample

    flow = authored_or_sample(FlowDefinition, {}, name="escalation_peril_spike")
    if flow is None:
        return None
    if not flow.steps.exists():
        authored_or_sample(
            FlowStepDefinition,
            {
                "action": FlowActionChoices.CALL_SERVICE_FUNCTION,
                "parameters": {"payload": _PAYLOAD_PARAM},
            },
            flow=flow,
            variable_name="world.combat.escalation.peril_spike_handler",
            parent=None,
        )
    return flow


class EscalationSpikeOnMortalPerilTriggerDefinitionFactory(factory_django.DjangoModelFactory):
    """TriggerDefinition for the CONDITION_APPLIED mortal-peril spike (#2013).

    Installed on encounter rooms by ``install_escalation_room_triggers``
    alongside the two existing spike triggers; all filtering happens in
    ``peril_spike_handler``.
    """

    class Meta:
        model = _TRIGGER_DEFINITION_MODEL
        django_get_or_create = ("name",)

    name = "escalation_spike_on_mortal_peril"
    event_name = "condition_applied"
    flow_definition = factory.LazyFunction(_build_peril_spike_flow)
    priority = 50
    base_filter_condition = None  # all filtering happens in the service function


def _build_ally_hurt_spike_flow() -> object:
    """Look up the FlowDefinition with one CALL_SERVICE_FUNCTION step for the hurt-ally handler.

    ``flows.FlowDefinition``/``FlowStepDefinition`` are content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on. Returns ``None`` when the FlowDefinition isn't authored (#4737).
    """
    from flows.consts import FlowActionChoices
    from flows.models import FlowDefinition, FlowStepDefinition
    from world.seeds.sample_content import authored_or_sample

    flow = authored_or_sample(FlowDefinition, {}, name="escalation_ally_hurt_spike")
    if flow is None:
        return None
    if not flow.steps.exists():
        authored_or_sample(
            FlowStepDefinition,
            {
                "action": FlowActionChoices.CALL_SERVICE_FUNCTION,
                "parameters": {"payload": _PAYLOAD_PARAM},
            },
            flow=flow,
            variable_name="world.combat.escalation.ally_hurt_spike_handler",
            parent=None,
        )
    return flow


class EscalationSpikeOnDamageTriggerDefinitionFactory(factory_django.DjangoModelFactory):
    """TriggerDefinition for the DAMAGE_APPLIED hurt-ally surge (#4737).

    Installed on encounter rooms by ``install_escalation_room_triggers``; all filtering
    happens in ``ally_hurt_spike_handler``.
    """

    class Meta:
        model = _TRIGGER_DEFINITION_MODEL
        django_get_or_create = ("name",)

    name = "escalation_spike_on_damage"
    event_name = "damage_applied"
    flow_definition = factory.LazyFunction(_build_ally_hurt_spike_flow)
    priority = 50
    base_filter_condition = None  # all filtering happens in the service function


def _build_encounter_beat_flow() -> object:
    """Look up the FlowDefinition with one CALL_SERVICE_FUNCTION step for the beat handler.

    The step calls ``encounter_completed_beat_handler`` with the ENCOUNTER_COMPLETED
    payload. Drives the combat → story-beat auto-wire (#1746).

    ``flows.FlowDefinition``/``FlowStepDefinition`` are content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on. Returns ``None`` when the FlowDefinition isn't authored.
    """
    from flows.consts import FlowActionChoices
    from flows.models import FlowDefinition, FlowStepDefinition
    from world.combat.beat_wiring import ENCOUNTER_BEAT_TRIGGER_NAME
    from world.seeds.sample_content import authored_or_sample

    flow = authored_or_sample(FlowDefinition, {}, name=ENCOUNTER_BEAT_TRIGGER_NAME)
    if flow is None:
        return None
    if not flow.steps.exists():
        authored_or_sample(
            FlowStepDefinition,
            {
                "action": FlowActionChoices.CALL_SERVICE_FUNCTION,
                "parameters": {"payload": _PAYLOAD_PARAM},
            },
            flow=flow,
            variable_name="world.combat.beat_wiring.encounter_completed_beat_handler",
            parent=None,
        )
    return flow


class EncounterBeatTriggerDefinitionFactory(factory_django.DjangoModelFactory):
    """TriggerDefinition for the ENCOUNTER_COMPLETED → beat consumer (#1746).

    Installed on encounter rooms by ``install_encounter_beat_trigger``;
    dispatches the ENCOUNTER_COMPLETED event to ``encounter_completed_beat_handler``,
    which resolves any linked OUTCOME_TIER beat.
    """

    class Meta:
        model = _TRIGGER_DEFINITION_MODEL
        django_get_or_create = ("name",)

    name = "encounter_completed_beat_wiring"
    event_name = "encounter_completed"
    flow_definition = factory.LazyFunction(_build_encounter_beat_flow)
    priority = 40
    base_filter_condition = None


def wire_weapon_damage_modifier_target():
    """Seed the equipment-relevant 'weapon_damage' ModifierTarget (#985).

    Lives in the 'stat' category (EQUIPMENT_RELEVANT_CATEGORIES) so the
    covenant-role equipment walk fires for it. item_mundane_stat_for_target
    returns the equipped item's effective_weapon_damage for this target.
    Idempotent via django_get_or_create on (category, name).
    """
    from world.items.constants import WEAPON_DAMAGE_TARGET_NAME
    from world.mechanics.constants import STAT_CATEGORY_NAME
    from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory

    return ModifierTargetFactory(
        name=WEAPON_DAMAGE_TARGET_NAME,
        category=ModifierCategoryFactory(name=STAT_CATEGORY_NAME),
        description="Equipped-weapon mundane damage + covenant-role weapon bonus.",
        is_active=True,
    )


def wire_armor_soak_modifier_target():
    """Seed the equipment-relevant 'armor_soak' ModifierTarget (#985).

    Lives in the 'stat' category (EQUIPMENT_RELEVANT_CATEGORIES) so the
    covenant-role equipment walk fires for it. item_mundane_stat_for_target
    returns the equipped item's effective_armor_soak for this target.
    Idempotent via django_get_or_create on (category, name).
    """
    from world.items.constants import ARMOR_SOAK_TARGET_NAME
    from world.mechanics.constants import STAT_CATEGORY_NAME
    from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory

    return ModifierTargetFactory(
        name=ARMOR_SOAK_TARGET_NAME,
        category=ModifierCategoryFactory(name=STAT_CATEGORY_NAME),
        description="Equipped-armor mundane soak + covenant-role soak bonus.",
        is_active=True,
    )


def wire_elevation_advantage_modifier_target():
    """Look up the 'elevation_advantage' ModifierTarget (#2011).

    A flat stat-category bonus read positionally at combat time: when an
    attacker is ELEVATED/AERIAL and the target is not, the bonus feeds into
    the combat check's extra_modifiers. Offensive-only — no penalty for
    firing up. Staff authors CharacterModifier rows against this target to
    set the magnitude.

    ``mechanics.ModifierCategory``/``ModifierTarget`` are content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on. Returns ``None`` when the ModifierCategory isn't authored.
    """
    from world.combat.constants import ELEVATION_ADVANTAGE_TARGET_NAME
    from world.mechanics.constants import STAT_CATEGORY_NAME
    from world.mechanics.models import ModifierCategory, ModifierTarget
    from world.seeds.sample_content import authored_or_sample

    category = authored_or_sample(ModifierCategory, {}, name=STAT_CATEGORY_NAME)
    if category is None:
        return None
    return authored_or_sample(
        ModifierTarget,
        {
            "description": "Offensive-only elevation bonus (ELEVATED/AERIAL attacker firing down).",
            "is_active": True,
        },
        category=category,
        name=ELEVATION_ADVANTAGE_TARGET_NAME,
    )


def wire_escalation_content() -> None:
    """Seed the escalation spike trigger definitions (idempotent).

    Looks up:
    - "escalation_relationship_spike" FlowDefinition (one CALL_SERVICE_FUNCTION
      step -> world.combat.escalation.relationship_spike_handler)
    - "escalation_spike_on_incapacitated" TriggerDefinition
    - "escalation_spike_on_killed" TriggerDefinition
    - "escalation_peril_spike" FlowDefinition + "escalation_spike_on_mortal_peril"
      TriggerDefinition (#2013)
    - "escalation_ally_hurt_spike" FlowDefinition + "escalation_spike_on_damage"
      TriggerDefinition (#4737)

    ``flows.FlowDefinition``/``FlowStepDefinition``/``TriggerDefinition`` are
    all content-repo-owned (#2698) — looked up rather than invented unless
    ``SEED_SAMPLE_CONTENT`` is on. Each TriggerDefinition is skipped
    individually when its backing FlowDefinition isn't authored — the reactive
    subscriber it would install just doesn't exist for this deployment.
    ``install_escalation_room_triggers`` already tolerates a missing
    TriggerDefinition.

    Doubles as integration-test setup and staff seed content. Safe to call
    multiple times — does not create duplicates.
    """
    from flows.models import TriggerDefinition
    from world.seeds.sample_content import authored_or_sample

    relationship_spike_flow = _build_escalation_spike_flow()
    if relationship_spike_flow is not None:
        authored_or_sample(
            TriggerDefinition,
            {
                "event_name": "character_incapacitated",
                "flow_definition": relationship_spike_flow,
                "priority": 50,
                "base_filter_condition": None,
            },
            name="escalation_spike_on_incapacitated",
        )
        authored_or_sample(
            TriggerDefinition,
            {
                "event_name": "character_killed",
                "flow_definition": relationship_spike_flow,
                "priority": 50,
                "base_filter_condition": None,
            },
            name="escalation_spike_on_killed",
        )

    peril_spike_flow = _build_peril_spike_flow()
    if peril_spike_flow is not None:
        authored_or_sample(
            TriggerDefinition,
            {
                "event_name": "condition_applied",
                "flow_definition": peril_spike_flow,
                "priority": 50,
                "base_filter_condition": None,
            },
            name="escalation_spike_on_mortal_peril",
        )

    ally_hurt_flow = _build_ally_hurt_spike_flow()
    if ally_hurt_flow is not None:
        authored_or_sample(
            TriggerDefinition,
            {
                "event_name": "damage_applied",
                "flow_definition": ally_hurt_flow,
                "priority": 50,
                "base_filter_condition": None,
            },
            name="escalation_spike_on_damage",
        )


class ThreatRecordFactory(factory_django.DjangoModelFactory):
    """Factory for ThreatRecord (#2020)."""

    class Meta:
        model = ThreatRecord

    encounter = factory.SubFactory(CombatEncounterFactory)
    opponent = factory.SubFactory(
        CombatOpponentFactory, encounter=factory.SelfAttribute(_PARENT_ENCOUNTER_ATTR)
    )
    participant = factory.SubFactory(
        CombatParticipantFactory, encounter=factory.SelfAttribute(_PARENT_ENCOUNTER_ATTR)
    )
    threat_value = 0


class EngagementLockFactory(factory_django.DjangoModelFactory):
    """Factory for EngagementLock (#2020)."""

    class Meta:
        model = EngagementLock

    encounter = factory.SubFactory(CombatEncounterFactory)
    opponent = factory.SubFactory(
        CombatOpponentFactory, encounter=factory.SelfAttribute(_PARENT_ENCOUNTER_ATTR)
    )
    participant = factory.SubFactory(
        CombatParticipantFactory, encounter=factory.SelfAttribute(_PARENT_ENCOUNTER_ATTR)
    )
    status = EngagementLockStatus.ACTIVE
    initiated_by = LockInitiator.THREAT
    started_round = 1


class PendingSelectionFactory(factory_django.DjangoModelFactory):
    """Factory for PendingSelection (#2665)."""

    class Meta:
        model = PendingSelection

    participant = factory.SubFactory(CombatParticipantFactory)
    encounter = factory.LazyAttribute(lambda obj: obj.participant.encounter)
    selection_type = SelectionType.WEAKNESS
    options_json = [
        {"id": "Test Weakness", "label": "Test Weakness", "description": "A test weakness."}
    ]
    target_opponent = factory.SubFactory(
        CombatOpponentFactory, encounter=factory.SelfAttribute(_PARENT_ENCOUNTER_ATTR)
    )


class SpectacleConfigFactory(factory_django.DjangoModelFactory):
    class Meta:
        model = SpectacleConfig
        django_get_or_create = ("id",)

    id = 1


class SpectacleRecordFactory(factory_django.DjangoModelFactory):
    class Meta:
        model = SpectacleRecord

    opponent = factory.SubFactory(CombatOpponentFactory)
    caster = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    kind = SpectacleKind.AUDERE_ENTRY


class SpectacleReactionLineFactory(factory_django.DjangoModelFactory):
    class Meta:
        model = SpectacleReactionLine

    reaction = SpectacleReaction.FALTERING
    text = "The <group> give ground before <actor>'s <display>."


def combat_result_for(resolution):
    """What ``resolve_combat_technique`` returns for a confirmed cast whose inner resolver
    produced ``resolution`` (a ``CombatTechniqueResolution``), for tests that patch it.

    The real function always wraps the resolution in a ``CombatTechniqueResult`` carrying
    the cast's ``TechniqueUseResult`` (``_build_combat_result``); a double that returns the
    bare resolution skips the use result every caller reads.
    """
    from world.combat.services.techniques.technique_resolution import (
        _build_combat_result,
    )
    from world.magic.types import AnimaCostResult, TechniqueUseResult

    use_result = TechniqueUseResult(
        anima_cost=AnimaCostResult(
            base_cost=0, effective_cost=0, control_delta=0, current_anima=0, deficit=0
        ),
        confirmed=True,
        resolution_result=resolution,
    )
    return _build_combat_result(use_result, None)
