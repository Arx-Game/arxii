"""Constants for the mechanics system."""

from django.db import models

# Re-export from checks app for backwards compatibility
from world.checks.constants import (  # noqa: F401
    EffectTarget,
    EffectType,
    ModifierLane,
    ModifierSize,
)

# The property whose ``PropertyDurability`` row says how tough a thing with no durable property
# of its own is (``default_level``, #5350): nothing is unbreakable. It is authored content,
# read by name (``default_durability``), and listed on the Required content dashboard.
DEFAULT_DURABILITY_PROPERTY_NAME: str = "Unreinforced Thing"

# ModifierCategory name constants (must match fixture data)
STAT_CATEGORY_NAME = "stat"
#: One target per ``Aspect`` row (#4827): a distinction's +N on an Aspect is a modifier on
#: every check that weights it, scaled by the check's aspect weight.
ASPECT_CATEGORY_NAME = "aspect"
# Goals (#5381). ``goal_percent`` holds one target, a percent on the bonus a goal gives a
# check. ``goal_points`` holds the flat numbers: the character's total of goal points, the
# most one goal may hold, a flat amount added to the goal named on a check, and how many
# times a day a goal's bonus may be drawn. All five are read in ``world.goals.services``
# through ``lever_total``; each reads as 0 until staff author its target. The four
# ``goal_points`` targets are in ``LEVER_TARGETS`` below; ``goal_percent/all`` is not, and
# keeps reading to a player as its category's percent on its own name.
GOAL_PERCENT_CATEGORY_NAME = "goal_percent"
GOAL_PERCENT_ALL_TARGET_NAME = "all"
GOAL_POINTS_CATEGORY_NAME = "goal_points"
GOAL_POINTS_TOTAL_TARGET_NAME = "total_points"
GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME = "per_goal_limit"
GOAL_POINTS_FLAT_BONUS_TARGET_NAME = "flat_bonus"
GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME = "applications_per_day"
# Reveries (#5381 rulings 34 and 39). ``reverie`` holds four flat numbers a card moves for
# one character: the most reveries held, and how many each of the three sources (likes,
# struggles, goals) pays in a game week. All four are read in ``world.quirks.services``
# through ``lever_total``, on top of the one-row ``QuirkConfig``; each reads as 0 until
# staff author its target. There is no lever for a weekly total: the total is only ever
# the sum of the three sources.
REVERIE_CATEGORY_NAME = "reverie"
REVERIE_HELD_LIMIT_TARGET_NAME = "held_limit"
REVERIE_LIKES_PER_WEEK_TARGET_NAME = "likes_per_week"
REVERIE_STRUGGLES_PER_WEEK_TARGET_NAME = "struggles_per_week"
REVERIE_GOALS_PER_WEEK_TARGET_NAME = "goals_per_week"
# A check its player says is about a like or a struggle (#5381 step 3). ``tagged_check_tier``
# holds two flat numbers a card moves for one character: how many difficulty tiers
# (``DIFFICULTY_BAND_STEP`` points each) such a check is harder, or with a negative total
# easier. Read in ``world.quirks.check_context.open_check_context`` through ``lever_total``;
# each reads as 0 until staff author its target.
TAGGED_CHECK_TIER_CATEGORY_NAME = "tagged_check_tier"
TAGGED_CHECK_TIER_LIKE_TARGET_NAME = "like"
TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME = "struggle"
# The crashout (#5381 rulings 25 and 26, step 5): what a failed roll about a goal, a like or
# a struggle costs. ``crashout`` holds one percent a card moves for one character: more or
# less of the flat fatigue a crashout adds (``QuirkConfig.crashout_fatigue``). Percentages
# add, so -50 and +200 on one character make 150 more. Read in
# ``world.quirks.check_context.crashout_fatigue_for`` through ``lever_total``; it reads as 0
# until staff author its target. It scales the fatigue only, never the conditions a
# crashout builds: each of those has its own build rate (the condition percents below).
CRASHOUT_CATEGORY_NAME = "crashout"
CRASHOUT_FATIGUE_PERCENT_TARGET_NAME = "fatigue_percent"
RESONANCE_CATEGORY_NAME = "resonance"
CHECK_CATEGORY_NAME = "check"
POWER_CATEGORY_NAME = "power"
POWER_MULTIPLIER_TARGET_NAME = "power_multiplier"
# #2643 — the bounded team-damage-percent lane's ModifierTarget name (same "power"
# category as power_multiplier, but read/clamped SEPARATELY — see
# world.magic.services.techniques._apply_power_multiplier_stage / ADR-0158).
TEAM_DAMAGE_PERCENT_TARGET_NAME = "team_damage_percent"
TECHNIQUE_STAT_CATEGORY_NAME = "technique_stat"
TECHNIQUE_STAT_INTENSITY = "intensity"
TECHNIQUE_STAT_CONTROL = "control"
# #4333 — favor with a being. Each being has one target in each category
# (ModifierTarget.target_being), plus one "any being" target per category.
# favor_invocation values are difficulty points eased on the invocation check;
# favor_earning values are percentage points added to the earning rate.
FAVOR_INVOCATION_CATEGORY_NAME = "favor_invocation"
FAVOR_EARNING_CATEGORY_NAME = "favor_earning"
FAVOR_CATEGORY_NAMES: frozenset[str] = frozenset(
    {FAVOR_INVOCATION_CATEGORY_NAME, FAVOR_EARNING_CATEGORY_NAME}
)
# #4394 — the five IC levers a distinction may pull (ruled allowed by ApostateCD
# 2026-09-07; XP and Kudos never). One category each, one reader each, through
# ``world.mechanics.levers``. Percent levers (income, reputation gain, relationship
# gain, fatigue cost) are integer percentage points on a computed amount, the
# ``favor_earning`` convention; comfort is a flat shift in comfort levels. Each
# category's target is named after the category; reputation gain also has one
# target per leg so a row can scale society regard or organization regard alone.
INCOME_CATEGORY_NAME = "income"
INCOME_TARGET_NAME = "income"
REPUTATION_GAIN_CATEGORY_NAME = "reputation_gain"
REPUTATION_GAIN_TARGET_NAME = "reputation_gain"
REPUTATION_GAIN_SOCIETY_TARGET_NAME = "reputation_gain_society"
REPUTATION_GAIN_ORGANIZATION_TARGET_NAME = "reputation_gain_organization"
RELATIONSHIP_GAIN_CATEGORY_NAME = "relationship_gain"
RELATIONSHIP_GAIN_TARGET_NAME = "relationship_gain"
COMFORT_CATEGORY_NAME = "comfort"
COMFORT_TARGET_NAME = "comfort"
FATIGUE_COST_CATEGORY_NAME = "fatigue_cost"
FATIGUE_COST_TARGET_NAME = "fatigue_cost"
# Fatigue by pool (#5381). A target named for one fatigue pool belongs to that pool alone.
# ``fatigue_cost`` holds the general target above, which every pool reads, and one target
# for each pool beside it (Shy is +50 on ``fatigue_cost`` / ``social``); a charge adds the
# two (``world.fatigue.services.fatigue_cost_for``).
# The names are the ``ActionCategory`` values (``actions.constants``), spelled here and not
# imported, as the disguise kinds below are, so this module keeps importing only the checks
# constants; ``world.fatigue.tests.test_recovery`` checks the two stay the same.
FATIGUE_POOL_TARGET_NAMES: tuple[str, ...] = ("physical", "social", "mental")
# Regain (#5381 rulings 56 and 66): a percent more or less of what one pool gets back, at
# the regain every 8 in-character hours and at a wipe by Sleep or Rest. Percentages add. A
# card moves it through a distinction effect, and a condition through a
# ``ConditionModifierEffect`` on the same target (Dismay's three levels cut mental regain
# by 25, 50 and 100). Read in ``world.fatigue.services.fatigue_regain_percent``; a target
# staff have not authored reads as 0.
FATIGUE_REGAIN_CATEGORY_NAME = "fatigue_regain"
# Capacity (#5381 ruling 62, "a card may raise capacity"): a flat number of points added
# to one pool's capacity, or taken from it; capacity never goes below 0. Read in
# ``world.fatigue.services.get_fatigue_capacities``; an unauthored target reads as 0.
FATIGUE_CAPACITY_CATEGORY_NAME = "fatigue_capacity"
# What gear gives (#5381, the card Cleans Up Well: "half again more allure and majesty from
# gear, rounded down"). ``gear_percent`` holds one percent for each quality a card scales:
# the lever target is named for the quality's own target (``allure``, ``majesty``), matched
# without regard to case because staff capitalise authored names. Only what worn crafted
# pieces give is scaled (``world.mechanics.services.gear_percent_bonus``), on the summed
# total and rounded down, so 5 from gear is 7 at +50; a card, the equipment walk and
# fashion are never scaled. An unauthored target reads as 0.
GEAR_PERCENT_CATEGORY_NAME = "gear_percent"
GEAR_PERCENT_TARGET_NAMES: tuple[str, ...] = ("allure", "majesty")
# One more percent in the same category (#6158): on what the materials and gems of worn
# pieces are worth, before that worth becomes prestige
# (``world.items.polish_services.fine_materials_value``).
FINE_MATERIALS_TARGET_NAME = "fine_materials"
# A social check made AGAINST the holder (#5381). ``social_defense`` holds three flat
# numbers of difficulty tiers (``DIFFICULTY_BAND_STEP`` points each; a negative total makes
# the check easier), read from the TARGET's cards in
# ``world.checks.social_target.social_defense_tiers`` and added on top of the difficulty the
# target's player set: ``tier`` on every social check against the holder (Painfully Naive
# -1, Cynical +1), ``subtle_tier`` only when the action is subtle (Oblivious +1: a scene
# action whose template defaults to a whisper, and the combat verbs Demoralize and Taunt),
# ``trusted_tier`` only when the holder has a live thread anchored on their own relationship
# toward the one acting (Trusting -2). A target with no sheet reads none of them.
SOCIAL_DEFENSE_CATEGORY_NAME = "social_defense"
SOCIAL_DEFENSE_TIER_TARGET_NAME = "tier"
SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME = "subtle_tier"
SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME = "trusted_tier"
SOCIAL_DEFENSE_TARGET_NAMES: tuple[str, ...] = (
    SOCIAL_DEFENSE_TIER_TARGET_NAME,
    SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME,
    SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME,
)
# What a thread anchored on a relationship costs its owner (#5381). ``thread_cost`` holds
# two numbers, both read in ``world.magic.services.threads`` and only for a thread on a
# relationship or on a capstone of one; a card changes what such a thread costs, never
# regard or a tie's depth. ``relationship_imbue_percent`` is a percent on the points each
# level costs to grow (Paranoid +25, Trusting -10; ``imbue_step_cost``).
# ``relationship_pull_flat`` is resonance added to what pulling each such thread costs
# (Cynical +1; ``relationship_pull_extras``). Neither takes a cost that was at least 1
# below 1.
THREAD_COST_CATEGORY_NAME = "thread_cost"
THREAD_COST_RELATIONSHIP_IMBUE_PERCENT_TARGET_NAME = "relationship_imbue_percent"
THREAD_COST_RELATIONSHIP_PULL_FLAT_TARGET_NAME = "relationship_pull_flat"
# Reputation lost (#5381, the card Shameless: "Every loss of renown the character takes is
# twice as big"; only regard with a society or an organization goes down today).
# ``reputation_loss`` / ``general`` is a percent on a NEGATIVE reputation change, +100
# doubling it and -100 or lower leaving nothing; a loss never becomes a gain. Read in
# ``world.societies.renown.reputation_loss_percent`` and applied exactly once to each loss
# from play: by the two bump functions for a raw change, and by the award loops that
# pre-scale their own changes. A staff edit, a creation seed and a ripple are not scaled.
REPUTATION_LOSS_CATEGORY_NAME = "reputation_loss"
REPUTATION_LOSS_TARGET_NAME = "general"
# Fame gained (#5381, the card Center of Attention: "accumulates fame half again faster").
# ``fame_gain`` / ``general`` is a percent on fame a persona GAINS, any part of a point
# dropped. One helper reads it, ``world.societies.renown.fame_gain_for``, called at the
# four places fame is added: a renown award, a spread deed, a mission report and a paid
# fame display. Fame that goes down (decay, a humble report) is never scaled.
FAME_GAIN_CATEGORY_NAME = "fame_gain"
FAME_GAIN_TARGET_NAME = "general"
# The roller's rank on a social check (#5381 call 102, the card Insufferably Smug: "makes
# every social check one rank higher"; the owner: "It's a benefit, they roll better").
# ``check_rank`` / ``social`` is a flat number of ranks added to the ROLLER's rank, before
# it is compared with the difficulty, on a check whose category is social
# (``CheckCategory.is_social``, never the category's name). Read in
# ``world.checks.services.social_rank_shift`` where a check works out the roller's rank;
# the points of the roll are not changed.
CHECK_RANK_CATEGORY_NAME = "check_rank"
CHECK_RANK_SOCIAL_TARGET_NAME = "social"
# Development from a tagged check (#5381 ruling 53, the card Real Winners Quit and its
# unnamed twin for a like: "The character gains development on a skill or specialization
# they successfully check for a Struggle. Each interaction gives 20 times (its nominations
# plus 1), up to 100 times the character's level a week"). ``tagged_development`` holds one
# flat number of development points for each kind of quirk: the points a successful roll
# about that kind pays, once for the roll and once more for each player who nominated its
# interaction. Paid in the weekly run, never at the roll, by
# ``world.quirks.rewards.process_weekly_tagged_development``; an unauthored target reads
# as 0 and pays nothing.
TAGGED_DEVELOPMENT_CATEGORY_NAME = "tagged_development"
TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME = "struggle"
TAGGED_DEVELOPMENT_LIKE_TARGET_NAME = "like"
# Resonance from a tagged check (#5381, the cards Voracious: "When a check tagged with a
# quirk gives resonance, the character gains one more point", and Rapacious, the same for a
# goal: "Voracious and Rapacious can both apply to one check"; one extra point a rank, once
# for the interaction). ``tagged_resonance`` holds one flat number of resonance for each
# kind of tag: ``quirk`` when the roll was about a like or a struggle, ``goal`` when it was
# about a goal. Added once to what marking the roll's recorded act pays, after the weekly
# table, in ``world.magic.services.marking.record_pending_mark`` (read through
# ``world.quirks.rewards.tagged_resonance_bonus``); an unauthored target reads as 0.
TAGGED_RESONANCE_CATEGORY_NAME = "tagged_resonance"
TAGGED_RESONANCE_QUIRK_TARGET_NAME = "quirk"
TAGGED_RESONANCE_GOAL_TARGET_NAME = "goal"
# Sight through a mask (#4396): one target per ``DisguiseKind`` value (``world.forms``), named
# by the kind. A positive total on a kind's target lets the character see who is behind a
# disguise of that kind without the identification contest; the names are spelled here
# rather than imported because forms depends on mechanics, never the reverse.
DISGUISE_SIGHT_CATEGORY_NAME = "disguise_sight"
DISGUISE_SIGHT_TARGET_NAMES: tuple[str, ...] = ("mundane", "magical")
# Studying someone (#5423): ``discreet_study`` makes the target's roll to notice the
# holder's invasive study harder; ``sense_being_studied`` makes the holder's own roll to
# notice someone studying her easier. Both are points on that notice roll, read by
# ``world.forms.services.study``. An unauthored target reads as 0.
STUDY_CATEGORY_NAME = "study"
STUDY_DISCREET_TARGET_NAME = "discreet_study"
STUDY_SENSE_TARGET_NAME = "sense_being_studied"
# Niche checks cannot backfire (#4386): a target in this category names one check type
# (``ModifierTarget.target_scope_check_type``) or one check category
# (``ModifierTarget.target_check_category``). A positive total on it, from any modifier
# source, means the character cannot botch at checks of that type or category.
BOTCH_IMMUNITY_CATEGORY_NAME = "botch_immunity"
# Teaching herself magic (#5326): a positive total on this target, from any modifier source,
# lets the character allocate weekly training on a Magic skill with no mentor. It is yes or
# no, so a larger value, a higher rank or a second source adds nothing. Read by
# ``world.mechanics.levers.self_teaching_granted``.
SELF_TEACHING_CATEGORY_NAME = "self_teaching"
SELF_TEACHING_TARGET_NAME = "self_teaching"
# Condition percents (#5381). Each category holds one target for each condition a card
# moves, and the target names its condition through ``ModifierTarget.target_condition``
# (a link, never the target's name, so renaming a condition keeps its lever). All four
# are percentage points and percentages add. Build rate scales every amount of severity
# the condition gains on the character (``apply_condition``, ``bulk_apply_conditions`` and
# ``advance_condition_severity`` in ``world.conditions.services``); a total of -100 or
# lower means the condition gains nothing, so it never lands. Penalty scales each check
# penalty the condition gives its bearer (``_check_modifier_for_target``). Fade rate
# (#5579) scales what the daily fade job takes off the condition's severity
# (``decay_all_conditions_tick`` and nothing else: a rally, a treatment or a cure is not
# a fade); a total of -100 or lower means the job takes nothing, so the condition never
# fades on that bearer. Control has a reader (``get_condition_control_percent_modifier``)
# that no rule calls yet. These are not in ``LEVER_TARGETS``: staff name each target, as
# they do a favor target for a being.
CONDITION_CONTROL_PERCENT_CATEGORY_NAME = "condition_control_percent"
CONDITION_FADE_PERCENT_CATEGORY_NAME = "condition_fade_percent"
CONDITION_INTENSITY_PERCENT_CATEGORY_NAME = "condition_intensity_percent"
CONDITION_PENALTY_PERCENT_CATEGORY_NAME = "condition_penalty_percent"
CONDITION_PERCENT_CATEGORY_NAMES: frozenset[str] = frozenset(
    {
        CONDITION_CONTROL_PERCENT_CATEGORY_NAME,
        CONDITION_FADE_PERCENT_CATEGORY_NAME,
        CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
        CONDITION_PENALTY_PERCENT_CATEGORY_NAME,
    }
)
LEVER_TARGETS: tuple[tuple[str, str], ...] = (
    (INCOME_CATEGORY_NAME, INCOME_TARGET_NAME),
    (REPUTATION_GAIN_CATEGORY_NAME, REPUTATION_GAIN_TARGET_NAME),
    (REPUTATION_GAIN_CATEGORY_NAME, REPUTATION_GAIN_SOCIETY_TARGET_NAME),
    (REPUTATION_GAIN_CATEGORY_NAME, REPUTATION_GAIN_ORGANIZATION_TARGET_NAME),
    (RELATIONSHIP_GAIN_CATEGORY_NAME, RELATIONSHIP_GAIN_TARGET_NAME),
    (COMFORT_CATEGORY_NAME, COMFORT_TARGET_NAME),
    (FATIGUE_COST_CATEGORY_NAME, FATIGUE_COST_TARGET_NAME),
    *((DISGUISE_SIGHT_CATEGORY_NAME, name) for name in DISGUISE_SIGHT_TARGET_NAMES),
    (STUDY_CATEGORY_NAME, STUDY_DISCREET_TARGET_NAME),
    (STUDY_CATEGORY_NAME, STUDY_SENSE_TARGET_NAME),
    (SELF_TEACHING_CATEGORY_NAME, SELF_TEACHING_TARGET_NAME),
    (GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_TOTAL_TARGET_NAME),
    (GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME),
    (GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_FLAT_BONUS_TARGET_NAME),
    (GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME),
    (REVERIE_CATEGORY_NAME, REVERIE_HELD_LIMIT_TARGET_NAME),
    (REVERIE_CATEGORY_NAME, REVERIE_LIKES_PER_WEEK_TARGET_NAME),
    (REVERIE_CATEGORY_NAME, REVERIE_STRUGGLES_PER_WEEK_TARGET_NAME),
    (REVERIE_CATEGORY_NAME, REVERIE_GOALS_PER_WEEK_TARGET_NAME),
    (TAGGED_CHECK_TIER_CATEGORY_NAME, TAGGED_CHECK_TIER_LIKE_TARGET_NAME),
    (TAGGED_CHECK_TIER_CATEGORY_NAME, TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME),
    (CRASHOUT_CATEGORY_NAME, CRASHOUT_FATIGUE_PERCENT_TARGET_NAME),
    *((FATIGUE_COST_CATEGORY_NAME, name) for name in FATIGUE_POOL_TARGET_NAMES),
    *((FATIGUE_REGAIN_CATEGORY_NAME, name) for name in FATIGUE_POOL_TARGET_NAMES),
    *((FATIGUE_CAPACITY_CATEGORY_NAME, name) for name in FATIGUE_POOL_TARGET_NAMES),
    *((GEAR_PERCENT_CATEGORY_NAME, name) for name in GEAR_PERCENT_TARGET_NAMES),
    (GEAR_PERCENT_CATEGORY_NAME, FINE_MATERIALS_TARGET_NAME),
    *((SOCIAL_DEFENSE_CATEGORY_NAME, name) for name in SOCIAL_DEFENSE_TARGET_NAMES),
    (THREAD_COST_CATEGORY_NAME, THREAD_COST_RELATIONSHIP_IMBUE_PERCENT_TARGET_NAME),
    (THREAD_COST_CATEGORY_NAME, THREAD_COST_RELATIONSHIP_PULL_FLAT_TARGET_NAME),
    (REPUTATION_LOSS_CATEGORY_NAME, REPUTATION_LOSS_TARGET_NAME),
    (FAME_GAIN_CATEGORY_NAME, FAME_GAIN_TARGET_NAME),
    (CHECK_RANK_CATEGORY_NAME, CHECK_RANK_SOCIAL_TARGET_NAME),
    (TAGGED_DEVELOPMENT_CATEGORY_NAME, TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME),
    (TAGGED_DEVELOPMENT_CATEGORY_NAME, TAGGED_DEVELOPMENT_LIKE_TARGET_NAME),
    (TAGGED_RESONANCE_CATEGORY_NAME, TAGGED_RESONANCE_QUIRK_TARGET_NAME),
    (TAGGED_RESONANCE_CATEGORY_NAME, TAGGED_RESONANCE_GOAL_TARGET_NAME),
)

# ModifierSource.source_type return values
SOURCE_TYPE_DISTINCTION = "distinction"
SOURCE_TYPE_RESIDENCE_COMFORT = "residence_comfort"
SOURCE_TYPE_ACHIEVEMENT_REWARD = "achievement_reward"
SOURCE_TYPE_UNKNOWN = "unknown"
SOURCE_TYPE_FORM = "form"
# A striking feature (#5283): the source names the form trait or the marking.
SOURCE_TYPE_FEATURE = "feature"
#: A striking feature's source as anyone but the owner and staff reads it (#5283): a
#: roll's modifier line and the Bonuses band shown to another player say what kind of
#: source it is, never which eye colour or which scar.
FEATURE_SOURCE_LABEL = "Striking feature"


#: Categories whose every target's number is a percent (#5337). A lever's unit comes from
#: ``world.mechanics.levers.lever_reading``; ``reads_as_for`` reads both.
PERCENT_CATEGORY_NAMES: frozenset[str] = frozenset(
    {
        GOAL_PERCENT_CATEGORY_NAME,
        "development",
        *CONDITION_PERCENT_CATEGORY_NAMES,
    }
)


class TargetTextField(models.TextChoices):
    """The texts of a modifier target that keep earlier versions (#5654).

    Each value is the column's own name on ``ModifierTarget``.
    """

    PLAYER_WORDS = "player_words", "Player words"
    DESCRIPTION = "description", "Description"


class ReadsAs(models.TextChoices):
    """How a player reads a modifier target's number (#5337).

    Most targets read as a signed number. A lever whose code reads its total as a percent
    reads with a percent sign, and one whose code reads it as yes or no reads as a sentence
    with no number. ``world.mechanics.levers.lever_reading`` decides which, beside the code
    that reads the lever.
    """

    NUMBER = "number", "Number"
    PERCENT = "percent", "Percent"
    YES_OR_NO = "yes_or_no", "Yes or no"


class ChallengeType(models.TextChoices):
    """Whether a challenge blocks actions or actively causes harm."""

    INHIBITOR = "inhibitor", "Inhibitor (blocks actions/progress)"
    THREAT = "threat", "Threat (actively causes harm)"


class DiscoveryType(models.TextChoices):
    """Whether a challenge approach is immediately visible or must be discovered."""

    OBVIOUS = "obvious", "Obvious (visible if capability met)"
    DISCOVERABLE = "discoverable", "Discoverable (must be learned)"


class ResolutionType(models.TextChoices):
    """What happens to a challenge when resolved."""

    DESTROY = "destroy", "Destroy (removed for everyone)"
    PERSONAL = "personal", "Personal (resolved for this character only)"
    TEMPORARY = "temporary", "Temporary (suppressed for N rounds)"


class CapabilitySourceType(models.TextChoices):
    """Where a character's capability comes from."""

    TECHNIQUE = "technique", "Technique"
    TRAIT = "trait", "Trait"
    CONDITION = "condition", "Condition"
    # A carried item's ItemCapabilityGrant, mundane or magical (#4445, ADR-4445).
    ITEM = "item", "Item"
    # The sheet's CharacterModifier rows aimed at the capability's ModifierTarget
    # (species gifts, distinctions, alternate forms), summed into one source (#4663).
    MODIFIER = "modifier", "Modifier"


class EngagementType(models.TextChoices):
    """What kind of stakes-bearing activity a character is engaged in."""

    CHALLENGE = "challenge", "Challenge"
    COMBAT = "combat", "Combat"
    MISSION = "mission", "Mission"


class PropertyHolder(models.TextChoices):
    """Which entity holds the property being checked by a Prerequisite."""

    SELF = "self", "Character (self)"
    TARGET = "target", "Target object"
    LOCATION = "location", "Location (room)"


# Identifies which ModifierCategory values can receive equipment-driven contributions.
# get_modifier_total walks equipment only when target.category is in this set.
EQUIPMENT_RELEVANT_CATEGORIES: frozenset[str] = frozenset(
    {
        "stat",
        "magic",
        "affinity",
        "resonance",
        # #4333: favor targets take covenant role, covenant level and vow bonuses.
        # For these two the walk counts a covenant role once (see
        # world.mechanics.services.equipment_walk_total).
        "favor_invocation",
        "favor_earning",
        # #4783: listing this lets the equipment walk reach a maneuver-effect target:
        # the vow stat scaling part and the crossing-choice conditions of worn facets and
        # mantles, and a worn facet's own FacetEffectBonus rows (#4815). Distinctions,
        # crafted recipe modifiers and active conditions reach it without this entry. A
        # facet's tier-0 FLAT_BONUS pull does not (it needs a resonance on the target).
        # This set matches categories by name, the existing practice for it, accepted
        # knowingly here.
        "maneuver_effect",
        # Add more as PR3 lands combat stats. Items reach capabilities by their own
        # ItemCapabilityGrant source (#4445), never through this walk.
    }
)


# ---------------------------------------------------------------------------
# Maneuver effects (#4783)
# ---------------------------------------------------------------------------

# The ModifierCategory a maneuver-effect target lives in. Created by migration 0334, and
# in code by name (``ensure_maneuver_effects``) for a schema built without migrations.
MANEUVER_EFFECT_CATEGORY_NAME = "maneuver_effect"


class ManeuverEffectKey(models.TextChoices):
    """One named part of a combat maneuver, each with one number (#4783)."""

    CHARGE_TO_HIT = "charge_to_hit", "Charge: to hit"
    CHARGE_DAMAGE = "charge_damage", "Charge: damage"
    CHARGE_REACH = "charge_reach", "Charge: reach"
    COVER_ESCAPE_BONUS = "cover_escape_bonus", "Cover: escape bonus"
    SUCCOR_PARTIAL_PROTECTION = (
        "succor_partial_protection",
        "Succor: partial protection",
    )
    INTERPOSE_PARTIAL_PROTECTION = (
        "interpose_partial_protection",
        "Interpose: partial protection",
    )
    RALLY_MORALE = "rally_morale", "Rally: morale"
    RALLY_SURGE_INTENSITY = "rally_surge_intensity", "Rally: surge intensity"
    # The basic Strike (#4858).
    STRIKE_BASE_DAMAGE = "strike_base_damage", "Strike: base damage"
    STRIKE_BARE_HANDS_DAMAGE = "strike_bare_hands_damage", "Strike: bare-hands damage"
    # A missed attack builds intensity, and intensity adds to hit (#4858).
    MISS_INTENSITY = "miss_intensity", "Miss: intensity gained"
    INTENSITY_TO_HIT = "intensity_to_hit", "Intensity: to hit per point"
    # The share of its own damage a thrown weapon deals (#5026).
    STRIKE_THROWN_DAMAGE = "strike_thrown_damage", "Strike: thrown damage"


class AmountInput(models.TextChoices):
    """What a modifier row's amount is derived from (#4878, the owner's shared menu on #4824).

    The row's own amount is the amount per step; the total is that amount times the input
    divided by the row's "per N" step, held at its cap. Blank means no input: the row keeps
    its own fixed scaling (rank, severity, size). The target's soak (#4892) is the soak of the
    opponent a technique damage hit lands on, so only a damage modifier takes it.
    """

    NONE = "", "No input"
    CHARACTER_LEVEL = "character_level", "Character level"
    THREAD_LEVEL = "thread_level", "Thread level (per 10 levels)"
    CHECK_RANK = "check_rank", "Check rank"
    TARGET_SOAK = "target_soak", "Target's soak"


class EffectKind(models.TextChoices):
    """What sort of number a maneuver effect is; a broad target names a kind (#4783).

    Each kind fixes the unit of every modifier that targets it.
    """

    TO_HIT = "to_hit", "To hit"
    DAMAGE = "damage", "Damage"
    REACH = "reach", "Reach"
    ESCAPE_BONUS = "escape_bonus", "Escape bonus"
    PARTIAL_PROTECTION = "partial_protection", "Partial protection"
    MORALE = "morale", "Morale"
    SURGE_INTENSITY = "surge_intensity", "Surge intensity"
    # Points added to an engagement's intensity (#4858). Surge intensity is a percentage.
    INTENSITY = "intensity", "Intensity"
    CONDITION_SEVERITY = "condition_severity", "Condition severity"
    CONDITION_DURATION = "condition_duration", "Condition duration"
    # A percent of some other damage (#5026), so a flat damage modifier never adds to it.
    DAMAGE_SHARE = "damage_share", "Damage share (percent)"


# The kinds a technique scope can narrow: the ones a technique's cast reads (#4822).
TECHNIQUE_SCOPE_KINDS: tuple[str, ...] = (
    EffectKind.DAMAGE,
    EffectKind.CONDITION_SEVERITY,
    EffectKind.CONDITION_DURATION,
)

# The kinds a sized modifier can target, and the lane each is valued in (#4876, the owner's
# "likely grants only" ruling on #4824). A kind missing here takes flat amounts only.
EFFECT_KIND_LANE: dict[str, str] = {
    EffectKind.DAMAGE: ModifierLane.DAMAGE,
    EffectKind.TO_HIT: ModifierLane.TO_HIT,
    EffectKind.PARTIAL_PROTECTION: ModifierLane.PARTIAL_PROTECTION,
}

MANEUVER_EFFECT_KIND: dict[str, str] = {
    ManeuverEffectKey.CHARGE_TO_HIT: EffectKind.TO_HIT,
    ManeuverEffectKey.CHARGE_DAMAGE: EffectKind.DAMAGE,
    ManeuverEffectKey.CHARGE_REACH: EffectKind.REACH,
    ManeuverEffectKey.COVER_ESCAPE_BONUS: EffectKind.ESCAPE_BONUS,
    ManeuverEffectKey.SUCCOR_PARTIAL_PROTECTION: EffectKind.PARTIAL_PROTECTION,
    ManeuverEffectKey.INTERPOSE_PARTIAL_PROTECTION: EffectKind.PARTIAL_PROTECTION,
    ManeuverEffectKey.RALLY_MORALE: EffectKind.MORALE,
    ManeuverEffectKey.RALLY_SURGE_INTENSITY: EffectKind.SURGE_INTENSITY,
    ManeuverEffectKey.STRIKE_BASE_DAMAGE: EffectKind.DAMAGE,
    ManeuverEffectKey.STRIKE_BARE_HANDS_DAMAGE: EffectKind.DAMAGE,
    ManeuverEffectKey.MISS_INTENSITY: EffectKind.INTENSITY,
    ManeuverEffectKey.INTENSITY_TO_HIT: EffectKind.TO_HIT,
    ManeuverEffectKey.STRIKE_THROWN_DAMAGE: EffectKind.DAMAGE_SHARE,
}

# Staff help for an effect whose base value needs more than its kind's unit to read (#5026).
# A key with no entry shows the generic help on the base value.
MANEUVER_EFFECT_BASE_HELP: dict[str, str] = {
    ManeuverEffectKey.STRIKE_THROWN_DAMAGE: (
        "Percent of the weapon's own damage a thrown attack deals. One number for every "
        "throwable weapon; 75 is a placeholder. A flat damage bonus never adds to this share."
    ),
}

# Today's number for each effect: what a maneuver gives with no modifier anywhere.
# Charge hops, Cover per coverer, partial protection and surge intensity are
# percentages or counts as their kind says; morale is per success level. A Strike's base
# damage is the least a landed Strike deals; bare hands are the weakest Unarmed weapon and
# their own floor. Intensity to hit is check points per point of engagement intensity.
MANEUVER_EFFECT_DEFAULTS: dict[str, int] = {
    ManeuverEffectKey.CHARGE_TO_HIT: 10,
    ManeuverEffectKey.CHARGE_DAMAGE: 5,
    ManeuverEffectKey.CHARGE_REACH: 5,
    ManeuverEffectKey.COVER_ESCAPE_BONUS: 10,
    ManeuverEffectKey.SUCCOR_PARTIAL_PROTECTION: 50,
    ManeuverEffectKey.INTERPOSE_PARTIAL_PROTECTION: 50,
    ManeuverEffectKey.RALLY_MORALE: 15,
    ManeuverEffectKey.RALLY_SURGE_INTENSITY: 100,
    ManeuverEffectKey.STRIKE_BASE_DAMAGE: 3,
    ManeuverEffectKey.STRIKE_BARE_HANDS_DAMAGE: 2,
    ManeuverEffectKey.MISS_INTENSITY: 1,
    ManeuverEffectKey.INTENSITY_TO_HIT: 1,
    # Percent of the weapon's own damage a throw deals; a placeholder, tuned in the catalog.
    ManeuverEffectKey.STRIKE_THROWN_DAMAGE: 75,
}

# The size a maneuver effect carries when it is a share of a level and not a flat number
# (#5424). Only the Charge reaches the level ladder so far: its to-hit is an attack term and
# its damage a damage term. A placeholder, tuned in the catalog. An effect missing here keeps
# its flat base value.
MANEUVER_EFFECT_DEFAULT_SIZES: dict[str, int] = {
    ManeuverEffectKey.CHARGE_TO_HIT: ModifierSize.MODERATE,
    ManeuverEffectKey.CHARGE_DAMAGE: ModifierSize.MODERATE,
}

# An action a technique opens names what its cast costs (#5503), as a blink entry does
# (BLINK_ENTRY_PAID); a free cast keeps the action's own name.
CAST_ENTRY_PAID = "{name} ({cost} anima)"


class WayOfPerceiving(models.TextChoices):
    """What an ``Application`` says its capability does for perceiving (#5350).

    A source that matches the application perceives this way: SEES sees the room and what is
    in it, so it satisfies ``look`` as sight does. FOLLOWS_SPEECH follows what is said, so it
    stands in for hearing, and lip reading and mind reading are authored as capabilities that
    carry it. Blank is not about perceiving.
    """

    SEES = "sees", "Sees"
    FOLLOWS_SPEECH = "follows_speech", "Follows speech"


# ---------------------------------------------------------------------------
# Which boxes of a modifier target go with which category (#5622)
# ---------------------------------------------------------------------------

#: For each category-bound link of a ``ModifierTarget``, the names of the categories whose
#: targets use it. The admin form shows a link's box when the picked category is one of
#: these, and always when the box holds a value.
#:
#: ``ModifierTarget.clean`` enforces the category for the being, the patron, the botch
#: immunity scopes and the condition. For the other seven the category is the custom the
#: field's help text states, and a target of any category may still carry one: the check
#: seam finds a target by its check type or Aspect whatever its category, and the
#: ``roll_modifier`` targets that reach one check are the standing example. The form
#: therefore keeps one link that shows every box.
MODIFIER_TARGET_LINK_CATEGORIES: dict[str, frozenset[str]] = {
    "target_trait": frozenset({STAT_CATEGORY_NAME, "language"}),
    "target_affinity": frozenset({"affinity"}),
    "target_resonance": frozenset({RESONANCE_CATEGORY_NAME}),
    "target_capability": frozenset({"capability"}),
    "target_check_type": frozenset({CHECK_CATEGORY_NAME, "roll_modifier"}),
    "target_aspect": frozenset({ASPECT_CATEGORY_NAME}),
    "target_damage_type": frozenset({"resistance"}),
    "target_being": FAVOR_CATEGORY_NAMES,
    "targets_patron": FAVOR_CATEGORY_NAMES,
    "target_check_category": frozenset({BOTCH_IMMUNITY_CATEGORY_NAME}),
    "target_scope_check_type": frozenset({BOTCH_IMMUNITY_CATEGORY_NAME}),
    "target_condition": CONDITION_PERCENT_CATEGORY_NAMES,
}
