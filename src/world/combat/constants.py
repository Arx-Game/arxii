"""
Constants and enums for the combat system.

TextChoices are defined here rather than in models.py to avoid circular
import issues when serializers need to reference them.
"""

from datetime import timedelta
from decimal import Decimal
from typing import Final

from django.db import models

# Canonical physical/social/mental axis lives in actions.constants;
# re-exported here for combat-local imports (explicit alias = intentional re-export).
from actions.constants import (
    ActionCategory as ActionCategory,  # noqa: PLC0414
)
from world import award_sizes
from world.areas.positioning.constants import CreatureTraversal
from world.gm.constants import GMLevel
from world.items.constants import GearArchetype

# #2051 — the combo invariant: combos are never solo. A combo definition must
# have at least this many slots, each filled by a distinct PC-controlled action.
COMBO_MIN_SLOTS: int = 2

# Aftermath digest attribution window (#3551): the conclusion's rows (aftermath
# ConsequenceOutcome, LegendEntry, BeatCompletion) all land inside complete_encounter's
# own transaction, so this window's upper edge only has to exclude a later fight
# in the same scene when a digest is rebuilt at read time. The same upper edge
# also bounds the conditions lookup (build_aftermath_digest filters
# applied_at__lt end), so a condition a later fight applies cannot bleed into
# an earlier encounter's digest either.
AFTERMATH_ATTRIBUTION_WINDOW = timedelta(minutes=1)


# ---------------------------------------------------------------------------
# Encounter enums
# ---------------------------------------------------------------------------


class CauseKind(models.TextChoices):
    """Why a kind of creature picks a fight when nothing else moves it."""

    NONE = "none", "None"
    PREDATION = "predation", "Predation"
    ORDERS = "orders", "Orders"
    HUNGER = "hunger", "Hunger"
    HATRED = "hatred", "Hatred"
    TERRITORY = "territory", "Territory"


class EncounterType(models.TextChoices):
    """The type of combat encounter."""

    PARTY_COMBAT = "party_combat", "Party Combat"
    OPEN_ENCOUNTER = "open_encounter", "Open Encounter"
    DUEL = "duel", "Duel"


class EncounterOutcome(models.TextChoices):
    """Typed result recorded when an encounter completes (#876)."""

    VICTORY = "victory", "Victory"
    DEFEAT = "defeat", "Defeat"
    FLED = "fled", "Fled"
    ABANDONED = "abandoned", "Abandoned"


class FightKind(models.TextChoices):
    """The kinds of fight a curve can be the suggested one for.

    The last three are ``world.stories.constants.ClimaxScope``: what the fight decides.
    """

    BOSS = "boss", "A fight with a boss"
    DUEL = "duel", "A duel"
    EPISODE = "episode", "A fight that decides an episode"
    CHAPTER = "chapter", "A fight that decides a chapter"
    STORY = "story", "A fight that decides a story"


class RiskLevel(models.TextChoices):
    """How dangerous the encounter is for participants."""

    LOW = "low", "Low"
    MODERATE = "moderate", "Moderate"
    HIGH = "high", "High"
    EXTREME = "extreme", "Extreme"
    LETHAL = "lethal", "Lethal"


#: How an encounter's risk level reads on the Legend danger ladder (#4599): Lethal is Extreme.
COMBAT_RISK_TO_LEGEND: dict[str, str] = {
    RiskLevel.LOW: "low",
    RiskLevel.MODERATE: "moderate",
    RiskLevel.HIGH: "high",
    RiskLevel.EXTREME: "extreme",
    RiskLevel.LETHAL: "extreme",
}

# Risk levels that require a target's explicit acknowledgement before a hostile
# cast can pull them into an existing encounter (#777). Only EXTREME and LETHAL
# gate; LOW/MODERATE/HIGH do not (fresh cast-seeded encounters are MODERATE).
RISK_LEVELS_REQUIRING_ACKNOWLEDGEMENT: frozenset[RiskLevel] = frozenset(
    {RiskLevel.EXTREME, RiskLevel.LETHAL}
)


class StakesLevel(models.TextChoices):
    """Narrative scope of the encounter's consequences."""

    LOCAL = "local", "Local"
    REGIONAL = "regional", "Regional"
    NATIONAL = "national", "National"
    CONTINENTAL = "continental", "Continental"
    WORLD = "world", "World"


class SurgeTriggerKind(models.TextChoices):
    """What dramatic beat produced a DramaticSurgeRecord (#2013)."""

    ALLY_FALLEN = "ally_fallen", "Ally Fallen"
    ALLY_STRUCK_DOWN = "ally_struck_down", "Ally Struck Down"
    ALLY_PERIL = "ally_peril", "Ally In Peril"
    HATED_FOE = "hated_foe", "Hated Foe"
    HIGH_STAKES = "high_stakes", "High Stakes"
    INTERFERENCE = "interference", "Interference"
    BOSS_PHASE = "boss_phase", "Boss Phase Transition"
    BOSS_ENRAGE = "boss_enrage", "Boss Enrage"
    BOSS_BREAK = "boss_break", "Boss Wall Broken"
    GM_MANUAL = "gm_manual", "GM Manual"
    TAUNT_RECEIVED = "taunt_received", "Taunt Received"
    RALLIED = "rallied", "Rallied"
    ALLY_HURT = "ally_hurt", "Ally Hurt"
    CONDITION_FED = "condition_fed", "Emotional Condition"
    DUG_DEEP = "dug_deep", "Dug deep"
    # A missed attack builds intensity (#4858): once a round, a fixed amount from the
    # maneuver effect catalog ("Miss: intensity gained").
    MISSED = "missed", "Missed"


# Surge kinds resolved by a roll with degrees (#4737). Each has one SurgeTuning row
# and a band per outcome; every other kind is a fixed amount from the EscalationCurve.
ROLLED_SURGE_TRIGGER_KINDS: tuple[str, ...] = (
    SurgeTriggerKind.TAUNT_RECEIVED,
    SurgeTriggerKind.RALLIED,
    SurgeTriggerKind.ALLY_HURT,
    SurgeTriggerKind.DUG_DEEP,
)


class PaceMode(models.TextChoices):
    """How round timing is managed."""

    TIMED = "timed", "Timed"
    READY = "ready", "Ready"
    MANUAL = "manual", "Manual"


class ParticipantStatus(models.TextChoices):
    """Current status of a PC participant in an encounter."""

    ACTIVE = "active", "Active"
    FLED = "fled", "Fled"
    # Left of their own accord (combat leave); they may rejoin (#4794).
    REMOVED = "removed", "Removed"
    # Taken out by a GM; only a GM add brings them back, never a self-join (#4794).
    REMOVED_BY_GM = "removed_by_gm", "Removed by GM"


class CombatManeuver(models.TextChoices):
    """Special non-technique declarations a PC can make for a round."""

    FLEE = "flee", "Flee"
    COVER = "cover", "Cover"
    YIELD = "yield", "Yield"
    INTERPOSE = "interpose", "Interpose"
    SUCCOR = "succor", "Succor"
    ENGAGE = "engage", "Engage"
    DISENGAGE = "disengage", "Disengage"
    RALLY = "rally", "Rally"
    DEMORALIZE = "demoralize", "Demoralize"
    TAUNT = "taunt", "Taunt"
    PARLEY = "parley", "Parley"
    USE_ITEM = "use_item", "Use Item"
    CHARGE = "charge", "Charge"
    JOUST = "joust", "Joust"
    # The waiting strike (#4608): a melee strike held for an enemy that comes into
    # reach or attacks. It is the PC's one action for the round and fires at most once.
    AWAIT_OPENING = "await_opening", "Wait for an opening"
    # The basic Strike (#4858): an attack with an equipped weapon or bare hands and no
    # technique. A hit roll on the strike skill, then a damage roll if it lands.
    STRIKE = "strike", "Strike"


# ---------------------------------------------------------------------------
# The basic Strike (#4858)
# ---------------------------------------------------------------------------

# The check types a Strike's hit and damage rolls use, by name: production's attack
# checks. Each is authored content, composed of stats and (usually) the strike skill, the
# Melee, Ranged, Thrown or Unarmed Combat skill; the breakdown names the skill from the
# check type's own skill trait. The Required content dashboard lists a missing one, and a
# Strike that needs it is refused.
MELEE_STRIKE_CHECK_TYPE_NAME = "Melee Attack"
RANGED_STRIKE_CHECK_TYPE_NAME = "Ranged Attack"
THROWN_STRIKE_CHECK_TYPE_NAME = "Thrown Attack"
UNARMED_STRIKE_CHECK_TYPE_NAME = "Unarmed Attack"

STRIKE_CHECK_TYPE_NAMES: tuple[str, ...] = (
    MELEE_STRIKE_CHECK_TYPE_NAME,
    RANGED_STRIKE_CHECK_TYPE_NAME,
    THROWN_STRIKE_CHECK_TYPE_NAME,
    UNARMED_STRIKE_CHECK_TYPE_NAME,
)

# A weapon's gear kind picks the strike skill its Strike rolls. Bare hands are Unarmed.
STRIKE_CHECK_TYPE_BY_ARCHETYPE: dict[str, str] = {
    GearArchetype.MELEE_SMALL: MELEE_STRIKE_CHECK_TYPE_NAME,
    GearArchetype.MELEE_ONE_HAND: MELEE_STRIKE_CHECK_TYPE_NAME,
    GearArchetype.MELEE_TWO_HAND: MELEE_STRIKE_CHECK_TYPE_NAME,
    GearArchetype.SHIELD: MELEE_STRIKE_CHECK_TYPE_NAME,
    GearArchetype.LANCE: MELEE_STRIKE_CHECK_TYPE_NAME,
    GearArchetype.RANGED: RANGED_STRIKE_CHECK_TYPE_NAME,
    GearArchetype.THROWN: THROWN_STRIKE_CHECK_TYPE_NAME,
    GearArchetype.UNARMED: UNARMED_STRIKE_CHECK_TYPE_NAME,
}


# The source label of the to-hit contribution engagement intensity adds (#4858).
INTENSITY_MODIFIER_LABEL = "Intensity"

# How well a landed Strike hit, by the hit roll's success level (#4858): the word the
# result line ("Hit, good") and the narration ("A good hit") use. A hit at or below 0 is
# poor; above the highest listed level it is the last word.
STRIKE_HIT_QUALITY: tuple[tuple[int, str], ...] = (
    (0, "poor"),
    (1, "fair"),
    (2, "good"),
    (3, "great"),
)


#: The declared maneuvers whose own roll takes a strained compulsion resist's action
#: penalty (#4802, Ruling 22): the flee, social, interpose and succor rolls read
#: ``CombatRoundAction.compulsion_penalty``. A declared technique (no maneuver) takes it
#: too, on its offense roll, and so does a declared Rally (``rally_target``). Cover and Use
#: Item make no roll for it to land on.
COMPULSION_PENALISED_MANEUVERS: frozenset[str] = frozenset(
    {
        CombatManeuver.FLEE,
        CombatManeuver.PARLEY,
        CombatManeuver.TAUNT,
        CombatManeuver.DEMORALIZE,
        CombatManeuver.INTERPOSE,
        CombatManeuver.SUCCOR,
    }
)


# ---------------------------------------------------------------------------
# Mounted combat (#1843) — the unmounted-lance penalty + JOUST margin bands.
# A CHARGE's to-hit, damage and reach are maneuver effects (the catalog in
# world.mechanics, #4783), not constants.
# ---------------------------------------------------------------------------

# Check penalty, in tenths of a rank at the attacker's own level (#6099), for attacking
# with a LANCE-archetype weapon while not Mounted — applies to any attack, not just CHARGE/JOUST.
LANCE_UNMOUNTED_PENALTY: int = -10

# ---------------------------------------------------------------------------
# Movement on the battle map (#4607, slice 2 of #4576)
# ---------------------------------------------------------------------------

# A PC's hops per round are the whole levels of its effective movement capability,
# clamped to [1, MAX_HOPS_PER_ROUND] when the capability is above 0 (an unimpaired mortal's
# level 1 gives 1 hop; a rooted 0 gives none).

# Most hops anyone (PC or NPC) may take in one round. Same cap as a CHARGE.
MAX_HOPS_PER_ROUND: int = 5


class CreatureTactics(models.TextChoices):
    """How cleverly a creature fights, authored on its CreatureTemplate (#4607)."""

    MINDLESS = "mindless", "Mindless"
    CUNNING = "cunning", "Cunning"
    TACTICAL = "tactical", "Tactical"


class OpponentMoveKind(models.TextChoices):
    """What an opponent's movement plan for a round is (CombatOpponentMove.kind)."""

    ADVANCE = "advance", "Advance"
    SHELTER = "shelter", "Shelter"
    BASH = "bash", "Bash a barrier"
    RETREAT = "retreat", "Retreat"
    WAIT = "wait", "Wait for an opening"


# NPC tactics (#4609, slice 4 of #4576). Starting values for the staff tuning row
# (NpcTacticsConfig); the row, not these, is what the game reads.
# A group of opponents bashes a wall it can bring down within this many rounds.
BASH_ROUNDS_LIMIT: int = 3
# A broken opponent that has retreated this many rounds in a row leaves the fight.
RETREAT_ROUNDS_LIMIT: int = 2
# Morale an opponent loses each time an attacker it cannot answer hits it.
UNANSWERED_HIT_MORALE: int = 10

# Movement profile for an opponent with no CreatureTemplate.
NPC_DEFAULT_TACTICS: str = CreatureTactics.CUNNING
NPC_DEFAULT_HOPS: int = 1
NPC_DEFAULT_TRAVERSAL: str = CreatureTraversal.WALKS

# success_level gap bands for a JOUST's opposed pass. A gap >= DECISIVE is a
# clean unhorsing; a gap >= NARROW (but < DECISIVE) lands a lesser hit; a gap
# of 0 is a tie (both jarred, no damage).
JOUST_DECISIVE_MARGIN: int = 2
JOUST_NARROW_MARGIN: int = 1


class EngagementLockStatus(models.TextChoices):
    """Lifecycle status of an EngagementLock (#2020)."""

    ACTIVE = "active", "Active"
    BROKEN = "broken", "Broken"
    ENDED = "ended", "Ended"


class LockInitiator(models.TextChoices):
    """How an engagement lock was formed (#2020)."""

    THREAT = "threat", "Threat Threshold"
    PC_CHALLENGE = "pc_challenge", "PC Challenge"
    GM_DECLARED = "gm_declared", "GM Declared"


class LockBreakReason(models.TextChoices):
    """Why an engagement lock ended (#2020)."""

    DEFEAT = "defeat", "Opponent Defeated"
    FLEE = "flee", "Locked PC Fled"
    DISENGAGE = "disengage", "Deliberate Disengage"
    INTERFERENCE = "interference", "Interference Defeated"
    EXPIRED = "expired", "Expired"
    REMOVED = "removed", "Opponent Removed"


class DuelChallengeStatus(models.TextChoices):
    """Lifecycle of a PC-vs-PC duel challenge."""

    PENDING = "pending", "Pending"
    ACCEPTED = "accepted", "Accepted"
    DECLINED = "declined", "Declined"
    WITHDRAWN = "withdrawn", "Withdrawn"
    EXPIRED = "expired", "Expired"


DEFAULT_PACE_TIMER_MINUTES: int = 10


# ---------------------------------------------------------------------------
# Opponent enums
# ---------------------------------------------------------------------------


class OpponentTier(models.TextChoices):
    """Power tier of an NPC opponent."""

    SWARM = "swarm", "Swarm"
    MOOK = "mook", "Mook"
    ELITE = "elite", "Elite"
    BOSS = "boss", "Boss"
    HERO_KILLER = "hero_killer", "Hero Killer"


# Tiers that represent significant NPCs and are valid for a lethal duel
# (world.combat.duels.create_lethal_duel / create_lethal_duel_challenge, #3068)
# — the single source of truth both the service layer and the
# GM-proposal API contract (serializers.ProposeLethalDuelSerializer) validate
# against.
# An ordered tuple, NOT a set: the serializer iterates this into ChoiceField
# choices, which drf-spectacular serializes into the OpenAPI enum — set
# iteration order varies per process (hash seed), which made the generated
# api.d.ts enum order unstable and permanently flaked the api-types-drift CI
# check. Escalating-threat order.
SIGNIFICANT_NPC_TIERS: tuple[str, ...] = (
    OpponentTier.ELITE,
    OpponentTier.BOSS,
    OpponentTier.HERO_KILLER,
)

#: Opponent tiers that make a fight a boss fight.
NOTABLE_FOE_TIERS: tuple[str, ...] = (OpponentTier.BOSS, OpponentTier.HERO_KILLER)


class SelectionType(models.TextChoices):
    """Type of deferred player selection (#2665).

    Discriminates which resolver handles a PendingSelection.
    The first consumer is the Sage's weakness reading; future
    consumers (tarot mage, etc.) add their own values.
    """

    WEAKNESS = "weakness", "Weakness Reading"


# #2643 — enemy-side bound on the summed condition-driven damage_modifier_percent
# (Undermine's lane, ``_apply_condition_damage_interactions``). Mirrors
# ``TEAM_BUFF_LANE_CAP_PERCENT`` (world.magic.constants) — the EQ2 lane guard: a
# percentage lane must be bounded or a single-round unbounded stack trivializes the
# damage identity. Staff-tunable-in-code, not DB-authored (a hard engine rail, not
# game content).
ENEMY_LANE_CAP_PERCENT: int = 50

# #2643 — flagged seed pseudo-level table for opponents, who carry a tier instead of a
# CharacterSheet.current_level. Consumed by ``world.conditions.services
# .priced_percent_severity`` to price a percent-lane buff/debuff landing on an NPC
# target the same way it prices one landing on a PC (current_level). Values are a
# judgment call (roughly "how many PC levels is this tier worth"), not measured
# content — revisit once real level/tier balance data exists.
OPPONENT_TIER_LEVEL: dict[str, int] = {
    OpponentTier.SWARM: 1,
    OpponentTier.MOOK: 2,
    OpponentTier.ELITE: 4,
    OpponentTier.BOSS: 6,
    OpponentTier.HERO_KILLER: 8,
}


class OpponentStatus(models.TextChoices):
    """Current status of an opponent in an encounter."""

    ACTIVE = "active", "Active"
    DEFEATED = "defeated", "Defeated"
    FLED = "fled", "Fled"
    REMOVED = "removed", "Removed"
    WON_OVER = "won_over", "Won over"


class CombatAllegiance(models.TextChoices):
    """Which side a combatant fights on. Mutable: charm/switch-sides flips it."""

    ENEMY = "enemy", "Enemy"
    ALLY = "ally", "Ally"


# ---------------------------------------------------------------------------
# Action enums
# ---------------------------------------------------------------------------


class TargetingMode(models.TextChoices):
    """How many targets an action affects."""

    SINGLE = "single", "Single"
    MULTI = "multi", "Multi"
    ALL = "all", "All"


class StrikeDelivery(models.TextChoices):
    """How a ThreatPoolEntry's strike reaches its target (#2209 rampart interception)."""

    MELEE = "melee", "Melee"
    MISSILE = "missile", "Missile"


class AttackShape(models.TextChoices):
    """How many a strike reaches at once (#5424): a swarm of small hits or one blow."""

    SWARM = "swarm", "Swarm"
    BLOW = "blow", "Blow"


class TargetSelection(models.TextChoices):
    """How an NPC selects its target."""

    RANDOM = "random", "Random"
    HIGHEST_THREAT = "highest_threat", "Highest Threat"
    LOWEST_HEALTH = "lowest_health", "Lowest Health"
    SPECIFIC_ROLE = "specific_role", "Specific Role"


# ---------------------------------------------------------------------------
# Entity type identifiers for resolution order
# ---------------------------------------------------------------------------

ENTITY_TYPE_PC: str = "pc"
ENTITY_TYPE_NPC: str = "npc"

# ---------------------------------------------------------------------------
# Speed ranks — lower means faster.
#
# Covenant roles define speed_rank (world.covenants). PCs without a role
# resolve at NO_ROLE_SPEED_RANK. NPCs resolve at NPC_SPEED_RANK.
# ---------------------------------------------------------------------------

NO_ROLE_SPEED_RANK: int = 20
NPC_SPEED_RANK: int = 15

# ---------------------------------------------------------------------------
# Combo learning methods
# ---------------------------------------------------------------------------


class ComboLearningMethod(models.TextChoices):
    """How a character learned a combo."""

    TRAINING = "training", "Training"
    COMBAT = "combat", "Combat"
    RESEARCH = "research", "Research"


# Flat resonance amount granted per participant on first-ever combo discovery (#2017).
COMBO_DISCOVERY_GRANT = award_sizes.RESONANCE_LARGE


# ---------------------------------------------------------------------------
# Defense against an NPC attack (#5424)
#
# A player's defense roll at or above DEFENSE_AVOIDS_HIT_LEVEL (a Success) avoids the hit. Missing
# by one step counts as an NPC Success and missing by two or more as an NPC crit; that grade
# floors the player's toughness roll. A barrier defender's roll sets how much of the blow
# leaks past the pool instead (BARRIER_LEAK_PERCENT_BY_SUCCESS_LEVEL: placeholders, a Critical
# Success deflects the hit free).
# ---------------------------------------------------------------------------

DEFENSE_AVOIDS_HIT_LEVEL: int = 1

#: The percent of what a barrier would absorb that leaks through, by the defense roll's success
#: level: a Partial Success leaks 30, a Success 15; a roll below Partial Success leaks
#: ``BARRIER_LEAK_PERCENT_ON_FAILURE``. Placeholders staff tune.
BARRIER_LEAK_PERCENT_BY_SUCCESS_LEVEL: dict[int, int] = {0: 30, 1: 15}
BARRIER_LEAK_PERCENT_ON_FAILURE: int = 60

# ---------------------------------------------------------------------------
# Offensive check damage scaling
#
# Maps success_level from perform_check to damage outcome for PC attacks.
# success_level >= OFFENSE_FULL_THRESHOLD: full base_power
# success_level >= OFFENSE_HALF_THRESHOLD: half base_power
# success_level < OFFENSE_HALF_THRESHOLD: miss (0 damage)
# ---------------------------------------------------------------------------

OFFENSE_FULL_THRESHOLD: int = 2
OFFENSE_HALF_THRESHOLD: int = 1

# ---------------------------------------------------------------------------
# Flee-check wiring (#878)
#
# Name of the seeded CheckType rolled for flee attempts. Difficulty starts
# FleeConfig.base_difficulty_level levels above the strongest active enemy (else the scene's
# level), plus the max FleeTierModifier over active
# enemies; each ally covering this round adds that ally's Cover escape bonus
# (the maneuver effect catalog, #4783).
# ---------------------------------------------------------------------------

FLEE_CHECK_TYPE_NAME: str = "flee"
FLEE_BASE_DIFFICULTY_LEVEL: int = 0

# Partial Success's canonical success_level. At or above it the fleer escapes; at or
# below it the selected pool consequence applies (Partial Success = escape at a cost;
# Failure and Critical Failure = stays in the fight, consequence still lands). A plain
# Failure (-1) is not an escape (#5424).
FLEE_PARTIAL_SUCCESS_LEVEL: int = 0

# ---------------------------------------------------------------------------
# Elevation advantage (#2011)
#
# Name of the seeded ModifierTarget for the offensive-only elevation bonus.
# When an attacker is at an ELEVATED or AERIAL position and the target is
# not, this flat bonus feeds into the combat check's extra_modifiers.
# Lives in the 'stat' category (same as weapon_damage/armor_soak).
# ---------------------------------------------------------------------------

ELEVATION_ADVANTAGE_TARGET_NAME: str = "elevation_advantage"

# ---------------------------------------------------------------------------
# Interpose
# ---------------------------------------------------------------------------

# Base fatigue cost charged to the interposer ONLY when the interpose fires
# (i.e. dispatch_interpose returns a result). Armed-but-never-triggered
# interpose declarations cost nothing. Scaled by the action's effort_level
# multiplier inside apply_fatigue (same formula as other combat actions).
INTERPOSE_BASE_FATIGUE_COST: int = 3

# ---------------------------------------------------------------------------
# Reaction economy (#2639)
# ---------------------------------------------------------------------------

# Per-moment absorption cap: how many interceptors may answer ONE
# DamagePreApplyPayload (one landing hit) before further interceptors
# decline, tracked via DamagePreApplyPayload.answers_consumed. Standing
# defenses (absorb/reflect/blink conditions) are deliberately outside this
# cap — they carry their own reactive costs (flagged judgment call).
ABSORPTION_CAP_PER_MOMENT: int = 2

# ---------------------------------------------------------------------------
# Telegraphed enemy wind-ups (#2637)
# ---------------------------------------------------------------------------

# downgrades >= this many fully cancels a winding-up attack (the "perfect
# chain" — wreck is a downgrade, cancel is earned, never automatic).
WINDUP_FIZZLE_DOWNGRADES: int = 3

# Each interception downgrade scales matured damage down by this fraction
# (x(1 - WINDUP_DOWNGRADE_STEP * downgrades)), floored at
# WINDUP_MIN_DAMAGE_SCALE.
WINDUP_DOWNGRADE_STEP: float = 0.25
WINDUP_MIN_DAMAGE_SCALE: float = 0.25

# A called-out wind-up's interception adds this many downgrades per landing
# hit instead of the blind default of 1 (called-out beats blind, F-6c).
WINDUP_CALLED_OUT_DOWNGRADE: int = 2
WINDUP_BLIND_DOWNGRADE: int = 1

# Fallback telegraph text when ThreatPoolEntry.windup_telegraph is blank.
# {opponent} is substituted with the opponent's display name, {target} with the
# targeted character's name.
WINDUP_GENERIC_TELEGRAPH: str = "{opponent} begins something enormous, bearing down on {target}..."
# Appended to an authored ``windup_telegraph`` that carries no ``{target}`` placeholder, so
# authored prose never silently hides whom the blow is aimed at (#3572).
WINDUP_TARGET_CLAUSE: str = " It is aimed at {target}."
WINDUP_NO_TARGET_LABEL: str = "no one in particular"

# ---------------------------------------------------------------------------
# PC sustained actions (#2705) — extends ADR-0161's shape to the PC side
# ---------------------------------------------------------------------------


class SustainedKind(models.TextChoices):
    """What kind of commitment a SustainedAction is holding together."""

    RITUAL = "RITUAL", "Ritual"
    TECHNIQUE = "TECHNIQUE", "Technique"


# Name of the authored CheckType rolled once at declaration to set the budget.
CONCENTRATION_CHECK_TYPE_NAME: str = "Concentration"

# A held commitment's pool of damage is read from the barrier-pool lane at its level, plus the
# share its Concentration roll's grade adds (``roll_sustained_absorption_budget``, #5424).

# Fallback telegraph when the technique/ritual authors no line.
# {character} and {subject} are substituted at broadcast time.
SUSTAINED_GENERIC_TELEGRAPH: str = "{character} begins {subject}, holding it together..."

# ---------------------------------------------------------------------------
# Sent flying (#2638) — the plummet-pattern's first "in-flight" consequence
# ---------------------------------------------------------------------------

# An unanswered Sent Flying marker's hard-landing impact is this fraction of
# the triggering hit's damage (world.combat.services._resolve_sent_flying_markers),
# floored to an int. Batch-3 gate F-6d's authored tunable — documented here
# rather than a literal in engine code.
SENT_FLYING_IMPACT_FRACTION: float = 0.5

# ---------------------------------------------------------------------------
# Succor (#1744)
# ---------------------------------------------------------------------------

# Base fatigue cost charged to the succorer ONLY the first time Succor resolves
# this round (fatigue is charged once per round, not once per hazard row — a
# Succor declaration protects the target against every round-ticked hazard that
# round, per the approved spec's Decision 8). Mirrors INTERPOSE_BASE_FATIGUE_COST.
SUCCOR_BASE_FATIGUE_COST: int = 3

# ---------------------------------------------------------------------------
# Party-NPC morale (#2015)
#
# A first-class depletable resource on CombatOpponent, mirroring war-scale
# BattleUnit.morale (battles/constants.py:119). status is DERIVED via
# morale_state_for (world.combat.morale) — never stored. Mindless opponents
# (OpponentTierTemplate.has_morale=False) impose MINDLESS_MORALE_RESISTANCE on
# morale checks, not an immunity — a powerful enough roll breaks through (Arx's
# "power can do the impossible" tenet).
# ---------------------------------------------------------------------------
DEFAULT_OPPONENT_MORALE: int = 70
MAX_OPPONENT_MORALE: int = 100
FALTER_MORALE_THRESHOLD: int = 50  # at/below: faltering
BREAK_MORALE_THRESHOLD: int = 25  # at/below: broken -> FLED

# Party-scale social-combat tuning (#2015). Values mirror the war-scale
# ROUT/RALLY per-level magnitudes (battles/constants.py:131); adjust freely
# during playtesting. Rally's morale per level is the "Rally: morale" maneuver
# effect (#4783).
DEMORALIZE_MORALE_PER_LEVEL: int = 15
TAUNT_THREAT_PER_LEVEL: int = 25
PARLEY_DISPOSITION_FLOOR: int = 20
MINDLESS_MORALE_RESISTANCE: int = 30

# Success-level thresholds for social-combat verb outcomes (#2015).
RALLY_GREAT_SUCCESS_LEVEL: int = 3  # great success: restore ally morale
# Parley thresholds sit on the canonical check outcome scale (seeds/checks.py _OUTCOMES):
# Failure -1, Partial 0, Success 1, Critical Success 2 (#4149).
PARLEY_DECISIVE_SUCCESS_LEVEL: int = 1  # Success (SL 1): calm the opponent
PARLEY_CRITICAL_SUCCESS_LEVEL: int = 2  # Critical Success (SL 2): a broken foe yields


class SpectacleKind(models.TextChoices):
    """What kind of earned display shook the witnesses (#4147)."""

    AUDERE_ENTRY = "audere_entry", "Audere entry"
    ULTIMATE = "ultimate", "Ultimate"
    CROSSING = "crossing", "Crossing"
    CRITICAL_TECHNIQUE = "critical_technique", "Critical technique"
    DEVASTATING_ACTION = "devastating_action", "Devastating action"


class SpectacleReaction(models.TextChoices):
    """How a witness group reacted, for picking an authored flavour line (#4147).

    SHAKEN: morale fell but the state did not change. HEARTENED: allies gained morale.
    """

    SHAKEN = "shaken", "Shaken"
    FALTERING = "faltering", "Faltering"
    BROKEN = "broken", "Broken"
    HEARTENED = "heartened", "Heartened"


# ---------------------------------------------------------------------------
# Clash enums
# ---------------------------------------------------------------------------


class ClashFlavor(models.TextChoices):
    """Which variant of the Clash mechanic this instance represents."""

    CLASH = "CLASH", "Clash"
    LOCK = "LOCK", "Lock"
    WARD = "WARD", "Ward"
    BREAK = "BREAK", "Break"


class LockPcRole(models.TextChoices):
    """A PC's role within a LOCK-flavored Clash."""

    SUSTAINING = "SUSTAINING", "Sustaining"
    ESCAPING = "ESCAPING", "Escaping"


class ClashStatus(models.TextChoices):
    """Lifecycle status of a Clash."""

    ACTIVE = "ACTIVE", "Active"
    RESOLVED = "RESOLVED", "Resolved"


class ClashActionSlot(models.TextChoices):
    """Which action slot a PC commits to a Clash each round."""

    FOCUSED = "FOCUSED", "Focused"
    PASSIVE = "PASSIVE", "Passive"


class ClashResolution(models.TextChoices):
    """Outcome tier when a Clash resolves.

    CLASH uses all five tiers (PC_DECISIVE … NPC_DECISIVE) plus ABANDONED.
    BREAK uses PC_DECISIVE, PC_MARGINAL, and ABANDONED.
    LOCK and WARD map onto subsets of these values.
    """

    PC_DECISIVE = "PC_DECISIVE", "PC Decisive"
    PC_MARGINAL = "PC_MARGINAL", "PC Marginal"
    MUTUAL = "MUTUAL", "Mutual"
    NPC_MARGINAL = "NPC_MARGINAL", "NPC Marginal"
    NPC_DECISIVE = "NPC_DECISIVE", "NPC Decisive"
    ABANDONED = "ABANDONED", "Abandoned"


# ---------------------------------------------------------------------------
# Encounter scaling defaults (#566)
#
# These dicts seed OpponentTierTemplate, RiskScalingModifier, and
# StakesLevelRequirement via seed_scaling_defaults() in factories.py.
# All values are tunable by staff through admin; these are the authored
# starting points.
# ---------------------------------------------------------------------------

# Per-tier stat defaults.  ``toughness_levels`` is the levels a tier adds to an opponent's
# toughness (a placeholder staff tune).  SWARM uses count/body mechanics; base_health is 0
# because individual bodies have toughness, not a single HP pool.
DEFAULT_TIER_TEMPLATES: dict[str, dict] = {
    OpponentTier.SWARM: {
        "base_health": 0,
        "base_soak": 0,
        "base_probing_threshold": None,
        "base_swarm_count": 20,
        "body_toughness": 5,
        "bodies_per_attack": 4,
        "barrier_strength": None,
        "boss_phase_count": 1,
        "toughness_levels": Decimal(0),
    },
    OpponentTier.MOOK: {
        "base_health": 30,
        "base_soak": 0,
        "base_probing_threshold": None,
        "base_swarm_count": None,
        "body_toughness": None,
        "bodies_per_attack": None,
        "barrier_strength": None,
        "boss_phase_count": 1,
        "toughness_levels": Decimal(0),
    },
    OpponentTier.ELITE: {
        "base_health": 80,
        "base_soak": 3,
        "base_probing_threshold": None,
        "base_swarm_count": None,
        "body_toughness": None,
        "bodies_per_attack": None,
        "barrier_strength": None,
        "boss_phase_count": 1,
        "toughness_levels": Decimal(1),
    },
    OpponentTier.BOSS: {
        "base_health": 300,
        "base_soak": 8,
        "base_probing_threshold": 5,
        "base_swarm_count": None,
        "body_toughness": None,
        "bodies_per_attack": None,
        "barrier_strength": None,  # authored per-fight
        "boss_phase_count": 3,
        "toughness_levels": Decimal(2),
    },
    OpponentTier.HERO_KILLER: {
        "base_health": 9999,
        "base_soak": 50,
        "base_probing_threshold": 30,
        "base_swarm_count": None,
        "body_toughness": None,
        "bodies_per_attack": None,
        "barrier_strength": None,
        "boss_phase_count": 1,
        "toughness_levels": Decimal(3),
    },
}

# Risk multipliers: how much to scale stat budgets up/down by encounter danger.
DEFAULT_RISK_MULTIPLIERS: dict[str, str] = {
    RiskLevel.LOW: "0.70",
    RiskLevel.MODERATE: "1.00",
    RiskLevel.HIGH: "1.30",
    RiskLevel.EXTREME: "1.60",
    RiskLevel.LETHAL: "2.00",
}

# Stakes requirements: minimum party level + GM level (world.gm.constants.GMLevel)
# to run at that scope.
#
# Format: stakes_level → {"minimum_party_average_level": int, "minimum_gm_level": GMLevel}
DEFAULT_STAKES_REQUIREMENTS: dict[str, dict] = {
    StakesLevel.LOCAL: {
        "minimum_party_average_level": 0,
        "minimum_gm_level": GMLevel.STARTING,
    },
    StakesLevel.REGIONAL: {
        "minimum_party_average_level": 5,
        "minimum_gm_level": GMLevel.JUNIOR,
    },
    StakesLevel.NATIONAL: {
        "minimum_party_average_level": 10,
        "minimum_gm_level": GMLevel.GM,
    },
    StakesLevel.CONTINENTAL: {
        "minimum_party_average_level": 15,
        "minimum_gm_level": GMLevel.EXPERIENCED,
    },
    StakesLevel.WORLD: {
        "minimum_party_average_level": 20,
        "minimum_gm_level": GMLevel.SENIOR,
    },
}

# EncounterScalingConfig singleton defaults.
SCALING_CONFIG_BASELINE_PARTY_SIZE: int = 4
SCALING_CONFIG_PER_EXTRA_MEMBER_PCT: str = "0.15"
SCALING_CONFIG_PER_AVG_LEVEL_PCT: str = "0.05"


# ---------------------------------------------------------------------------
# Wind-as-mechanic (#1555) — the combat consumer of the WIND exposure axis
# (world.locations.services.felt_exposure, StatKey.WIND, #1522). Bands are
# authored thresholds on felt WIND, not raw per-point scaling — raw scaling
# was rejected as illegible (see ADR — docs/adr/).
# ---------------------------------------------------------------------------

WIND_BAND_BREEZY_THRESHOLD: int = 15
WIND_BAND_WINDY_THRESHOLD: int = 40
WIND_BAND_GALE_THRESHOLD: int = 70

# In tenths of a rank at the shooter's own level (#6099).
WIND_PENALTY_BREEZY: int = -5
WIND_PENALTY_WINDY: int = -10
WIND_PENALTY_GALE: int = -20


def wind_penalty(felt: int) -> int:
    """The missile check penalty for a room's felt WIND exposure, in tenths of a rank (#1555).

    Banded, not linear: CALM (<15) -> 0, BREEZY (15-39) -> -5, WINDY (40-69) -> -10,
    GALE (70+) -> -20. Pure function of the already-resolved felt exposure value
    (``world.locations.services.felt_exposure``) — no room/DB access here, so callers
    control when the (enclosure-gated) exposure lookup happens.
    """
    if felt >= WIND_BAND_GALE_THRESHOLD:
        return WIND_PENALTY_GALE
    if felt >= WIND_BAND_WINDY_THRESHOLD:
        return WIND_PENALTY_WINDY
    if felt >= WIND_BAND_BREEZY_THRESHOLD:
        return WIND_PENALTY_BREEZY
    return 0


# ---------------------------------------------------------------------------
# Boss-fight structure (#2642) — diversity-weighted break-bar accrual, the
# lieutenant gate, and the pacing floor. Numbers are the batch-3 transcript
# rulings (design/2026-07-22-vow-transcripts-batch-3.md F-6a/b, F-7a) — every
# value here is a tunable, not a hardcoded magic number scattered in services.py.
# ---------------------------------------------------------------------------


class BreakContributionKind(models.TextChoices):
    """What kind of feed chipped a boss's break bar this round (#2642).

    Persisted per-row on ``BreakBarContribution`` (mirrors ``ClashContribution``'s
    audit shape). DAMAGE/COMBO are the pre-#2642 feeds; HOLD/DEBUFF/SUPPRESSION
    are new non-damage feeds that let a "suppress the court" round matter even
    when no PC lands damage on the boss itself.
    """

    DAMAGE = "damage", "Damage"
    COMBO = "combo", "Combo"
    HOLD = "hold", "Hold"  # PC-side LOCK-clash win against the boss this round.
    DEBUFF = "debuff", "Debuff"  # New behavior-altering condition landed on the boss.
    SUPPRESSION = "suppression", "Suppression"  # A lieutenant became suppressed.
    CRIT = "crit", "Crit"  # A PC's attack roll was a critical success (#5424).


# Pacing-floor scaling factor (used only by minimum_break_bar_threshold): the
# assumed average break-bar units a round depletes, so the pacing floor can be
# sized in "rounds of runway" terms rather than a bare unit count. NOT a
# per-contribution multiplier — a qualifying (actor, kind) pair chips a flat 1
# unit/round in the initial boss_break pressure rule.
# Replaces the old flat "≥2 distinct PCs x ≥2 distinct effect types = 1 chip"
# gate (ruled dead — see ADR-0160).
BAR_UNITS_PER_ROUND: int = 2

# Pacing floor: a boss's break_bar_threshold is clamped to at least
# (soulfray_stage_count + 2) x BAR_UNITS_PER_ROUND so the anima -> Soulfray ->
# audere arc has room to play out before the wall breaks (median 6-8 rounds,
# tail ~10, per batch-3 F-7a). The "+2" pads for the suppress-the-court and
# earned-one-shot acts on either side of the Soulfray climb.
PACING_FLOOR_ROUND_PADDING: int = 2

# Boss sway resistance (#2642): a BOSS-tier opponent resists a decisive Parley
# calm by requiring one success-level step above the normal decisive threshold
# (court-tier NPCs calm on Success, SL 1; a boss needs Critical Success, SL 2).
BOSS_PARLEY_RESISTANCE_STEP: int = 1


# ---------------------------------------------------------------------------
# Room lines for engine state the table could not otherwise see (#3552).
# ---------------------------------------------------------------------------

PHASE_SHIFT_NARRATION = "{name} shifts - the fight changes."
ENRAGE_NARRATION = "{name} is enraged."
HELD_BACK_NARRATION = "{name} holds back."


class WaitingStrikeReason(models.TextChoices):
    """Why a waiting strike is asked to fire (#4608, slice 3 of #4576).

    ARRIVED: the mover just ended a hop in the waiter's reach. ATTACKING: the mover is
    about to attack the waiter. Arrival comes first in time, so an enemy that walks in
    and then attacks draws the strike on arrival and the spent strike does not fire
    again on its attack.
    """

    ARRIVED = "arrived", "Arrived in reach"
    ATTACKING = "attacking", "Attacking"


WAITING_STRIKE_NARRATION = "{name} meets {mover} with a waiting strike."
WAITING_STRIKE_LAPSED_NARRATION = "{name} sees the opening, but cannot pay for the strike."
WAITING_STRIKE_NEVER_CAME_NARRATION = "{name} waited for an opening that never came."
STOPPED_BEFORE_STRIKING_NARRATION = "{name} is stopped before striking."
# Label tag on the ActionOutcome of a waiting strike in the round's outcome list.
WAITING_STRIKE_LABEL_TAG = "(waiting strike)"

# NPC tactics round-log lines (#4609). ``{barrier}`` is ``barrier_label(edge)``.
STRAINS_AGAINST_NARRATION = "{name} strains against {barrier}."
BATTERS_BARRIER_NARRATION = "{name} batters {barrier}."
BARRIER_GIVES_WAY_NARRATION = "{barrier} gives way."
NPC_WAITS_NARRATION = "{name} waits for an opening."
NPC_FLEES_NARRATION = "{name} flees the fight."


class HeldGroundPassOutcome(models.TextChoices):
    """How a roll to get past held ground went (#4663, ``held_ground_pass.attempt_pass``).

    CLEAN and PARTIAL are past (PARTIAL with whatever the challenge's partial consequence
    authors); STOPPED is in the held place with no movement left this round.
    """

    CLEAN = "clean", "Past cleanly"
    PARTIAL = "partial", "Past, not cleanly"
    STOPPED = "stopped", "Stopped"


# What the player is told after a roll to get past held ground (#4663), by outcome.
HELD_GROUND_GOT_PAST: Final = "You get past {name}."
HELD_GROUND_GOT_PAST_PARTLY: Final = "You get past {name}, but not cleanly."
HELD_GROUND_STOPS_YOU: Final = "{name} stops you."
# What the room is told of the same roll (#4663): the roller, the holder, the place.
HELD_GROUND_ROOM_GOT_PAST: Final = "{name} gets past {holder} into {place}."
HELD_GROUND_ROOM_GOT_PAST_PARTLY: Final = "{name} gets past {holder} into {place}, but not cleanly."
HELD_GROUND_ROOM_STOPPED: Final = "{holder} stops {name} in {place}."
# Why a roll to get past held ground is refused (#4663), one message per cause.
HELD_GROUND_NOT_IN_FIGHT: Final = "There is no fight here to get past anyone in."
HELD_GROUND_NO_CHALLENGE: Final = "There is no way past them."
HELD_GROUND_NOT_HELD: Final = "No one holds that place."
HELD_GROUND_NO_CAPABILITY: Final = "You have no way past them."
HELD_GROUND_NOT_THAT_WAY: Final = "You cannot get past them that way."


class PullBurnAction(models.TextChoices):
    """Which declared action a combat pull's resonance burn strains (#4736).

    A burn is a strain cost paid once: it strains only the action it was declared with,
    never a second action in the same round.
    """

    CAST = "cast", "Focused cast"
    CLASH = "clash", "Clash contribution"
