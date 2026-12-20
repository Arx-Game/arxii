from dataclasses import dataclass

from django.db import models

from world.checks.constants import ModifierSize


class TechniqueCategory(models.TextChoices):
    """Player-facing technique grouping (#2426).

    Formerly duplicated on the now-removed CG starter-technique-template
    model (#2426 Task 8); this is the sole surviving grouping.
    """

    ATTACK = "attack", "Attack"
    DEFENSE = "defense", "Defense"
    BUFF = "buff", "Buff"
    DEBUFF = "debuff", "Debuff"
    UTILITY = "utility", "Utility"


class ConsequencePoolScope(models.TextChoices):
    """``?scope=`` value for ConsequencePoolCatalogFilter (#3562).

    TECHNIQUE (default) keeps the viewset's narrow children-of-the-two-base-
    pools listing; BEAT widens it to every authored ConsequencePool for the
    beat-authoring stakes picker.
    """

    TECHNIQUE = "technique", "Technique"
    BEAT = "beat", "Beat"


class TechniqueFunction(models.TextChoices):
    """Fine-grained technique job labels (#2443, Layer 2 of the vow-power model).

    The SHARED vocabulary both per-vow specialties (#2443) and situational
    perks (#2536) target. Code-defined so data can link to labels with stable,
    validated meanings; WHICH labels a technique carries is content (lore repo).
    Extending this list is a deliberate one-line code change.
    """

    DAMAGE_BUFF_SELF = "damage_buff_self", "Self Damage Buff"
    DAMAGE_BUFF_ALLY = "damage_buff_ally", "Ally Damage Buff"
    DEFENSE_BUFF = "defense_buff", "Defense Buff"
    BARRIER = "barrier", "Barrier"
    CLEANSE = "cleanse", "Cleanse"
    MOBILITY = "mobility", "Mobility"
    CHARM = "charm", "Charm"
    DISTRACTION = "distraction", "Distraction"
    FEAR = "fear", "Fear"
    WEAKEN = "weaken", "Weaken"
    PERCEPTION = "perception", "Perception"
    CONCEALMENT = "concealment", "Concealment"
    HOLD = "hold", "Hold / Lock"
    STRIKE = "strike", "Strike"
    MEND = "mend", "Mend"


DETECT_CAST_CHECK_NAME = "Perception"
"""The CheckType an observer rolls to notice a cast worked in a concealed style (#2710).

Resolved by name, matching the established pattern (``world/npc_services/guard_services.py``
rolls "Stealth"; ``world/clues/constants.py`` names "Search"). The row itself is CONTENT
and belongs in the lore repo — arxii authors no seed for it. When it is absent,
``resolve_cast_audience`` fails CLOSED (nobody detects) rather than open: under ADR-0033
the unacceptable failure is leaking, and concealment defaults to 0 so this can only bite
a world that authored a concealment rating without authoring the check.
"""

CAST_DETECTION_ATTRIBUTION_LEVEL = 2
"""Success level at which a detecting observer learns WHO cast WHAT (#2710).

Below this and above zero the observer gets a vague, unattributed line: they know
something was worked, not by whom. Sized against the canonical -10..+10 outcome scale
(``world/checks/constants.py``). Tunable spine value, not engine logic.
"""


class StandingCapMode(models.TextChoices):
    """Mode for a StandingCapBand: hard clamp vs. soft diminish (#853)."""

    HARD = "HARD", "Hard (clamp to cap)"
    SOFT = "SOFT", "Soft (diminish excess above cap)"


class AlterationKind(models.TextChoices):
    """Discriminator on MagicalAlterationTemplate (MAGE_SCAR vs CORRUPTION_TWIST)."""

    MAGE_SCAR = "MAGE_SCAR", "Mage Scar"
    CORRUPTION_TWIST = "CORRUPTION_TWIST", "Corruption Twist"


class AlterationTier(models.IntegerChoices):
    """Severity tier for magical alterations. Higher = more dramatic."""

    COSMETIC_TOUCH = 1, "Cosmetic Touch"
    MARKED = 2, "Marked"
    TOUCHED = 3, "Touched"
    MARKED_PROFOUNDLY = 4, "Marked Profoundly"
    REMADE = 5, "Remade"


#: A Mage Scar of this tier or higher shows through clothing over its spot (#5403). So does
#: any scar with ``is_visible_at_rest`` set.
SCAR_SHOWS_THROUGH_CLOTHING_TIER = AlterationTier.MARKED_PROFOUNDLY


class PendingAlterationStatus(models.TextChoices):
    """Lifecycle status of a PendingAlteration."""

    OPEN = "open", "Open"
    RESOLVED = "resolved", "Resolved"
    STAFF_CLEARED = "staff_cleared", "Staff Cleared"


# Tier cap configuration. Keys are AlterationTier values.
# Each value is a dict with: social_cap, weakness_cap, resonance_cap,
# visibility_required (bool).
ALTERATION_TIER_CAPS: dict[int, dict[str, int | bool]] = {
    AlterationTier.COSMETIC_TOUCH: {
        "social_cap": 1,
        "weakness_cap": 1,
        "resonance_cap": 1,
        "visibility_required": False,
    },
    AlterationTier.MARKED: {
        "social_cap": 2,
        "weakness_cap": 2,
        "resonance_cap": 2,
        "visibility_required": False,
    },
    AlterationTier.TOUCHED: {
        "social_cap": 3,
        "weakness_cap": 3,
        "resonance_cap": 3,
        "visibility_required": False,
    },
    AlterationTier.MARKED_PROFOUNDLY: {
        "social_cap": 5,
        "weakness_cap": 5,
        "resonance_cap": 5,
        "visibility_required": True,
    },
    AlterationTier.REMADE: {
        "social_cap": 8,
        "weakness_cap": 8,
        "resonance_cap": 7,
        "visibility_required": True,
    },
}

# Minimum description length for player-authored alteration descriptions.
MIN_ALTERATION_DESCRIPTION_LENGTH = 40


class TargetKind(models.TextChoices):
    TRAIT = "TRAIT", "Trait"
    TECHNIQUE = "TECHNIQUE", "Technique"
    FACET = "FACET", "Facet"
    RELATIONSHIP_TRACK = "RELATIONSHIP_TRACK", "Relationship"
    RELATIONSHIP_CAPSTONE = "RELATIONSHIP_CAPSTONE", "Relationship Capstone"
    COVENANT_ROLE = "COVENANT_ROLE", "Covenant Role"
    MANTLE = "MANTLE", "Mantle"
    SANCTUM = "SANCTUM", "Sanctum"
    GIFT = "GIFT", "Gift"
    ORGANIZATION = "ORGANIZATION", "Organization"


class GiftKind(models.TextChoices):
    """Taxonomy axis on Gift (ADR-0050): Major = CG-chosen, Minor = shared/acquirable.

    Species abilities and acquirable powers are delivered as Minor Gifts. A gift
    is major or minor to everyone, not per-character — so `kind` lives on `Gift`,
    not on `CharacterGift`. Provenance (species-granted vs acquired) is a separate
    axis owned by #1580.
    """

    MAJOR = "MAJOR", "Major (CG-chosen)"
    MINOR = "MINOR", "Minor (shared, acquirable)"


class SanctumSlotKind(models.TextChoices):
    """Per-PC weaving slot rules for SANCTUM-target Threads (Plan 4 §F).

    Each persona has at most one ``PERSONAL_OWN`` Thread (active) and at
    most one ``COVENANT`` Thread (active). ``HELPER`` Threads are
    unlimited (only valid on Personal Sanctums; Covenant Sanctums admit
    only members-as-COVENANT).
    """

    PERSONAL_OWN = "PERSONAL_OWN", "Personal — own home"
    COVENANT = "COVENANT", "Covenant — sacred ground"
    HELPER = "HELPER", "Helper — invited ally on another's personal Sanctum"


#: The size of a pull effect at each pull tier, as a share of a level (#5424). A placeholder
#: the seed writes: a soft pull is a quarter of a level, a medium one half and a hard one a
#: full level. Staff set the real size on each ``ThreadPullEffect`` row.
PULL_TIER_SIZES: dict[int, int] = {
    1: ModifierSize.MODERATE,
    2: ModifierSize.LARGE,
    3: ModifierSize.FULL,
}

#: What an Abyssal caster's hasty fall adds to a burn, as a share of a level (#5424): reaching
#: for the Abyss by burning another affinity's resonance is several levels. A placeholder.
HASTY_FALL_BURN_SIZE: int = ModifierSize.HUGE


class EffectKind(models.TextChoices):
    FLAT_BONUS = "FLAT_BONUS", "Flat Bonus"
    INTENSITY_BUMP = "INTENSITY_BUMP", "Intensity Bump"
    VITAL_BONUS = "VITAL_BONUS", "Vital Bonus"
    CAPABILITY_GRANT = "CAPABILITY_GRANT", "Capability Grant"
    NARRATIVE_ONLY = "NARRATIVE_ONLY", "Narrative Only"
    CORRUPTION_RESISTANCE = "CORRUPTION_RESISTANCE", "Corruption Resistance"
    ASSUME_ALTERNATE_SELF = "ASSUME_ALTERNATE_SELF", "Assume Alternate Self"
    RESISTANCE = "RESISTANCE", "Damage-Type Resistance"


class RegardPolarity(models.TextChoices):
    """How a pull effect responds to the reference persona's signed regard for the
    target (#1831). OFFENSIVE empowered by negative regard, PROTECTIVE by positive,
    NEUTRAL by either. Only consulted by Court-role (COVENANT_ROLE) pull modulation."""

    OFFENSIVE = "offensive", "Offensive (empowered vs. disfavored target)"
    PROTECTIVE = "protective", "Protective (empowered vs. favored target)"
    NEUTRAL = "neutral", "Neutral / social (empowered by either sign)"


COURT_REGARD_PULL_K = 1.0
"""PLACEHOLDER tuning constant (#1831): empower scale at |regard|=REGARD_MAX.

Court-role pull modulation bonus = base_scaled * (abs(regard) / REGARD_MAX) * K.
Tunable via playtest.
"""


class VitalBonusTarget(models.TextChoices):
    """What a ``VITAL_BONUS`` ``ThreadPullEffect`` row raises (#1175, #2736).

    The first five are *character* vitals, read by ``CharacterThreadHandler
    .passive_vital_bonuses`` and by ``survivability_baseline``'s per-target
    ``ThreadSurvivabilityTuning`` row.

    ``SHIP_*`` are the odd ones out: they name the three stats of a **vessel**, not
    of a person, and are read only by ``world/ships/sanctum_bonus.py``'s
    ``ship_sanctum_bonus`` off ``TargetKind.SANCTUM`` rows (#2736). They live on this
    enum rather than a parallel one because a ship's sanctum grant is authored on the
    same ``ThreadPullEffect`` row as its capability grant — one mapping table, one
    content pass. The character-side reader skips them explicitly; see
    ``SHIP_VITAL_BONUS_TARGETS`` below.
    """

    MAX_HEALTH = "MAX_HEALTH", "Max Health"
    DAMAGE_TAKEN_REDUCTION = "DAMAGE_TAKEN_REDUCTION", "Damage Taken Reduction"
    DEATH_SAVE = "DEATH_SAVE", "Death Save"
    KNOCKOUT_RESIST = "KNOCKOUT_RESIST", "Knockout Resist"
    PERMANENT_WOUND_RESIST = "PERMANENT_WOUND_RESIST", "Permanent Wound Resist"
    SHIP_HULL = "SHIP_HULL", "Ship Hull"
    SHIP_HANDLING = "SHIP_HANDLING", "Ship Handling"
    SHIP_ARMAMENT = "SHIP_ARMAMENT", "Ship Armament"


#: The ``VitalBonusTarget`` members that describe a vessel rather than a person (#2736).
#: A character-side vital reader must skip these — a character who wove a Sanctum thread
#: onto a ship owns that thread personally, so without the skip a ship-stat row would be
#: read as a personal bonus.
SHIP_VITAL_BONUS_TARGETS: frozenset[str] = frozenset(
    {
        VitalBonusTarget.SHIP_HULL,
        VitalBonusTarget.SHIP_HANDLING,
        VitalBonusTarget.SHIP_ARMAMENT,
    }
)


class RitualExecutionKind(models.TextChoices):
    SERVICE = "SERVICE", "Service"
    FLOW = "FLOW", "Flow"
    SCENE_ACTION = "SCENE_ACTION", "Scene Action"
    CEREMONY = "CEREMONY", "Ceremony"


class ParticipationRule(models.TextChoices):
    SINGLE_ACTOR = "SINGLE_ACTOR", "Single Actor"
    FORMATION = "FORMATION", "Formation (all must accept, ≥2)"
    INDUCTION = "INDUCTION", "Induction (majority of respondents)"
    BILATERAL = "BILATERAL", "Bilateral (exactly 2, both must accept)"


class ParticipantState(models.TextChoices):
    INVITED = "INVITED", "Invited"
    ACCEPTED = "ACCEPTED", "Accepted"
    DECLINED = "DECLINED", "Declined"


class AnimaContributionKind(models.TextChoices):
    """How anima entered a ritual's pool (#3001)."""

    CHANNEL = "CHANNEL", "Channel (own anima)"
    PRICK = "PRICK", "Prick (a drop of blood)"
    GASH = "GASH", "Gash (a serious bleed)"
    SACRIFICE = "SACRIFICE", "Sacrifice (a victim drained)"


class ReferenceKind(models.TextChoices):
    COVENANT = "COVENANT", "Covenant"
    COVENANT_ROLE = "COVENANT_ROLE", "Covenant Role"
    ORGANIZATION = "ORGANIZATION", "Organization"


class SoulTetherRole(models.TextChoices):
    SINEATER = "SINEATER", "Sineater"
    SINNER = "SINNER", "Sinner"


class GainSource(models.TextChoices):
    """Discriminator for ResonanceGrant audit rows. Identifies which
    typed source FK is populated on a given grant row."""

    POSE_ENDORSEMENT = "POSE_ENDORSEMENT", "Pose endorsement"
    SCENE_ENTRY = "SCENE_ENTRY", "Scene entry endorsement"
    ROOM_RESIDENCE = "ROOM_RESIDENCE", "Room residence trickle"
    OUTFIT_TRICKLE = "OUTFIT_TRICKLE", "Outfit trickle"
    STAFF_GRANT = "STAFF_GRANT", "Staff grant"
    # Plan 4 — Sanctum income + Project contribution attribution
    SANCTUM_WEAVING = "SANCTUM_WEAVING", "Sanctum weaving payout"
    SANCTUM_OWNER_BONUS = "SANCTUM_OWNER_BONUS", "Sanctum owner/member bonus"
    PROJECT_CONTRIBUTION = "PROJECT_CONTRIBUTION", "Project contribution payout"
    # Plan 4 — recovered resonance from a Ritual of Dissolution (tiered by check outcome)
    SANCTUM_DISSOLUTION_RECOVERY = (
        "SANCTUM_DISSOLUTION_RECOVERY",
        "Sanctum dissolution recovery",
    )
    # #544/#545 — social action flourishing and staff-tagged dramatic moments
    ENTRY_FLOURISH = "ENTRY_FLOURISH", "Entry flourishing"
    DRAMATIC_MOMENT = "DRAMATIC_MOMENT", "Dramatic moment"
    # #1152 — style presentation endorsement gain
    STYLE_PRESENTATION = "STYLE_PRESENTATION", "Style presentation"
    # #1737 — missions deed rewards
    MISSION_REWARD = "MISSION_REWARD", "Mission reward"
    # #1753 — resonance granted by a mission-report style (humble → Bene, embellish →
    # Insidia). No typed source FK (like STAFF_GRANT); the run is recorded on the instance.
    MISSION_REPORT = "MISSION_REPORT", "Mission report style"
    # #1770 PR3 — stakes-contract WIN reward line. No typed source FK (like
    # MISSION_REPORT); provenance lives on the stories side (StakeOutcome +
    # StakeRewardLine rows).
    STAKE_REWARD = "STAKE_REWARD", "Stake reward"
    # #1834 — distinctions grant resonance
    DISTINCTION = "DISTINCTION", "Distinction"
    # #2017 — combo discovery reward
    COMBO_DISCOVERY = "COMBO_DISCOVERY", "Combo discovery"
    # #1583 — Fall/Redemption: compromising acts grant non-native resonance
    COMPROMISE = "COMPROMISE", "Moral compromise"
    FALL_CONVERSION = "FALL_CONVERSION", "Fall/Redemption conversion"
    # #3777: a worship rite performed in a scene
    WORSHIP_RITE = "WORSHIP_RITE", "Worship rite"
    # #4733: a drift correction moves some of one resonance into another the
    # character chose; no typed source FK (like COMPROMISE).
    DRIFT_CORRECTION = "DRIFT_CORRECTION", "Drift correction"
    CORRUPTION_CLEANSING = "CORRUPTION_CLEANSING", "Corruption cleansing payout"
    SINEATING = "SINEATING", "Sineating payout"
    # #5123: the resonance seeded from a new character's creation points. No typed
    # source FK (like STAFF_GRANT); the creation seed writes its own lifetime-only path.
    CHARACTER_CREATION = "CHARACTER_CREATION", "Character creation"
    # #5124: a deed a kindled resonance fed (typed source: the KindlingSituation that held),
    # and an embraced deed that a settling rite grew (typed sources: the rite and the
    # reflection). Embraced deeds are not deeds: they re-count one already done.
    KINDLED_DEED = "KINDLED_DEED", "Kindled deed"
    EMBRACED_DEED = "EMBRACED_DEED", "Embraced deed"
    # #5177: settling the Mire. The Sineater's reward for purifying (no typed source FK); the
    # Sinner's resonance arriving in a Sineater's own aura when they succumb (typed sources:
    # the rite and the burden reflection, like EMBRACED_DEED; it IS a deed, so it can be
    # reflected on and atoned for); the Sinner's payout when a Sineater succumbs; and the
    # Sinners' payout when a Sineater falls to the Abyss (the last two: no typed source FK).
    MIRE_PURIFIED = "MIRE_PURIFIED", "Mire purified"
    SUCCUMBED = "SUCCUMBED", "Succumbed to the Mire"
    SUCCUMB_BONUS = "SUCCUMB_BONUS", "Sineater succumbed bonus"
    SINEATER_FALL = "SINEATER_FALL", "Sineater fell"
    # #5181: the resonance an Anima ritual with a partner earns, a deed the character did;
    # it names no typed source row.
    ANIMA_RITUAL = "ANIMA_RITUAL", "Anima ritual"
    # #5308: the trickles a character's days piled up (residence, worn pieces) turned into
    # resonance by an anima ritual. A deed the character did; no typed source row.
    TRICKLE_HARVEST = "TRICKLE_HARVEST", "Trickle harvest"
    # #5327: the gain a player marks on a pose or journal entry by pointing it at an act her
    # character took. A deed the character did; no typed source row (the act's own row holds
    # the link back to the grant).
    MARKED_ACT = "MARKED_ACT", "Marked act"
    # #5347: the part of a cast's surplus that spreads into her aura or her threads, moved
    # at the authored Fall rate (resonance only converted, like FALL_CONVERSION; no typed
    # source row), and the resonance a condition pushes into the bearer's aura each round or
    # settled tick (newly earned, so the earn rate and bonus roll apply; no typed source row).
    SURPLUS_INFECTION = "SURPLUS_INFECTION", "Surplus infection"
    CONDITION_EFFECT = "CONDITION_EFFECT", "Condition effect"


class TrickleSource(models.TextChoices):
    """What a waiting resonance trickle came from (#5308).

    A daily tick writes one ``TrickleAccrual`` row per source; the next anima ritual
    harvests them into resonance.
    """

    ROOM_RESIDENCE = "ROOM_RESIDENCE", "Room residence"
    OUTFIT_TRICKLE = "OUTFIT_TRICKLE", "Worn piece"


# ADR-0041 total classification of GainSource: which sources are eligible for the
# distinction earn-rate accelerator (perception/presence-driven gains a character
# actively performs to be seen/witnessed) vs. which are not (authored/system grants,
# including the DISTINCTION seed itself — accelerating a distinction's own seed grant
# would be circular). `grant_resonance` (services/resonance.py) reads this split;
# a total-classification test guards that every GainSource member lands in exactly
# one of the two sets.
ACCELERATED_GAIN_SOURCES: frozenset[str] = frozenset(
    {
        GainSource.POSE_ENDORSEMENT,
        GainSource.SCENE_ENTRY,
        GainSource.ENTRY_FLOURISH,
        GainSource.DRAMATIC_MOMENT,
        GainSource.STYLE_PRESENTATION,
        GainSource.OUTFIT_TRICKLE,
        GainSource.ROOM_RESIDENCE,
        # #5308: the harvest of those same trickles.
        GainSource.TRICKLE_HARVEST,
    }
)

NON_ACCELERATED_GAIN_SOURCES: frozenset[str] = frozenset(
    {
        GainSource.DISTINCTION,
        GainSource.STAFF_GRANT,
        GainSource.MISSION_REWARD,
        GainSource.MISSION_REPORT,
        GainSource.STAKE_REWARD,
        GainSource.PROJECT_CONTRIBUTION,
        GainSource.SANCTUM_WEAVING,
        GainSource.SANCTUM_OWNER_BONUS,
        GainSource.SANCTUM_DISSOLUTION_RECOVERY,
        GainSource.COMBO_DISCOVERY,
        GainSource.COMPROMISE,
        GainSource.FALL_CONVERSION,
        # #3777: a rite pays off the performer's own roll against an authored
        # award table; a live scene is its prerequisite, not its witness, and
        # its resonance is uncapped, so it is never accelerated.
        GainSource.WORSHIP_RITE,
        # #4733: a correction converts resonance the character already holds;
        # accelerating it would mint resonance from a move.
        GainSource.DRIFT_CORRECTION,
        GainSource.SINEATING,
        GainSource.CORRUPTION_CLEANSING,
        # #5123: seeded from the character's own creation picks, never witnessed.
        GainSource.CHARACTER_CREATION,
        # #5124: a kindled deed earns through the strength tier's earn_percent, and an
        # embraced deed re-counts a deed already counted; neither takes the distinction rate.
        GainSource.KINDLED_DEED,
        GainSource.EMBRACED_DEED,
        # #5177: Sineating and settling the Mire pay off rolls and authored percentages of
        # what was moved; none of it is perceived or witnessed, so none takes the distinction
        # rate (SINEATING above is the precedent). Succumbing re-counts Mire already carried.
        GainSource.MIRE_PURIFIED,
        GainSource.SUCCUMBED,
        GainSource.SUCCUMB_BONUS,
        GainSource.SINEATER_FALL,
        # #5181: the ritual pays off its own roll; it is not witnessed, so it does not take the
        # distinction rate.
        GainSource.ANIMA_RITUAL,
        # #5327: a mark pays through the strength's earn share and the player's own word;
        # nobody perceived it, so the distinction rate does not apply (KINDLED_DEED's reason).
        GainSource.MARKED_ACT,
        # #5347: a conversion moves resonance she holds, and a condition's push is nobody's
        # witnessed deed, so neither takes the distinction rate.
        GainSource.SURPLUS_INFECTION,
        GainSource.CONDITION_EFFECT,
    }
)

# #4733 (slice 4 of #4672): total classification of GainSource into DEEDS (things
# a character did or had witnessed, whose resonance their conduct earned) vs
# NON-DEEDS (passive trickles, staff and system grants, and conversions). A
# total-classification test guards that every GainSource member lands in exactly
# one of the two sets.
DEED_GAIN_SOURCES: frozenset[str] = frozenset(
    {
        GainSource.POSE_ENDORSEMENT,
        GainSource.SCENE_ENTRY,
        GainSource.ENTRY_FLOURISH,
        GainSource.DRAMATIC_MOMENT,
        GainSource.STYLE_PRESENTATION,
        GainSource.MISSION_REWARD,
        GainSource.MISSION_REPORT,
        GainSource.STAKE_REWARD,
        GainSource.PROJECT_CONTRIBUTION,
        GainSource.COMBO_DISCOVERY,
        GainSource.WORSHIP_RITE,
        GainSource.KINDLED_DEED,
        # #5177: the Sineater chose to succumb, and the player can reflect on it and atone.
        GainSource.SUCCUMBED,
        # #5181: an Anima ritual the character performed.
        GainSource.ANIMA_RITUAL,
        # #5327: a deed her player marked on a pose or journal entry.
        GainSource.MARKED_ACT,
    }
)

# #5181: the sources the per-affinity earn rate never scales. Each is a grant staff or the system
# makes, or resonance only being moved, converted or re-counted (settling an aura, embracing a
# deed, a fall, cleansing, succumbing, a dissolved sanctum), not resonance newly earned.
# DISTINCTION is here too: ``distinction_resonance`` reconciles the distinction's seed against the
# sum of its ledger rows, so a scaled row would make it over- or under-grant on the next pass.
AFFINITY_RATE_EXEMPT_SOURCES: frozenset[str] = frozenset(
    {
        GainSource.STAFF_GRANT,
        GainSource.CHARACTER_CREATION,
        GainSource.DRIFT_CORRECTION,
        GainSource.FALL_CONVERSION,
        GainSource.EMBRACED_DEED,
        GainSource.CORRUPTION_CLEANSING,
        GainSource.SANCTUM_DISSOLUTION_RECOVERY,
        GainSource.SUCCUMBED,
        GainSource.DISTINCTION,
        # #5347: infection moves resonance she already holds, like a fall.
        GainSource.SURPLUS_INFECTION,
    }
)

# #5181: every other source, each one resonance newly earned. ``grant_resonance`` reads only the
# exempt set above; this one is written out so a test can insist that a new ``GainSource`` member
# is classified as one or the other, and cannot be scaled (or left unscaled) by accident.
AFFINITY_RATE_SCALED_SOURCES: frozenset[str] = frozenset(
    {
        GainSource.POSE_ENDORSEMENT,
        GainSource.SCENE_ENTRY,
        GainSource.ROOM_RESIDENCE,
        GainSource.OUTFIT_TRICKLE,
        GainSource.SANCTUM_WEAVING,
        GainSource.SANCTUM_OWNER_BONUS,
        GainSource.PROJECT_CONTRIBUTION,
        GainSource.ENTRY_FLOURISH,
        GainSource.DRAMATIC_MOMENT,
        GainSource.STYLE_PRESENTATION,
        GainSource.MISSION_REWARD,
        GainSource.MISSION_REPORT,
        GainSource.STAKE_REWARD,
        GainSource.COMBO_DISCOVERY,
        GainSource.COMPROMISE,
        GainSource.WORSHIP_RITE,
        GainSource.SINEATING,
        GainSource.KINDLED_DEED,
        GainSource.MIRE_PURIFIED,
        GainSource.SUCCUMB_BONUS,
        GainSource.SINEATER_FALL,
        GainSource.ANIMA_RITUAL,
        # #5308: the harvest of the waiting trickles, earned like any other gain.
        GainSource.TRICKLE_HARVEST,
        # #5327: newly earned resonance, so the affinity's earn rate applies.
        GainSource.MARKED_ACT,
        # #5347: a condition's push is newly earned, so the earn rate applies.
        GainSource.CONDITION_EFFECT,
    }
)

# #5308: how each source meets the bonus resonance check (the check rolled on top of every earned
# gain, once per affinity it pays). EXEMPT sources never roll: staff and system grants, resonance
# only moved, converted or re-counted, and a deed already rolled elsewhere. ROLLED sources have
# ``grant_resonance`` roll the check itself. CALLER-ROLLED sources pay several resonances from one
# act, so the caller rolls once per affinity and passes each result in as ``gain_bonus``. A total-
# classification test guards that every ``GainSource`` member lands in exactly one of the three.
GAIN_BONUS_EXEMPT_SOURCES: frozenset[str] = frozenset(
    {
        # No longer written (the daily trickles accrue and are harvested instead).
        GainSource.ROOM_RESIDENCE,
        GainSource.OUTFIT_TRICKLE,
        GainSource.STAFF_GRANT,
        GainSource.SANCTUM_DISSOLUTION_RECOVERY,
        GainSource.DISTINCTION,
        GainSource.FALL_CONVERSION,
        # #5347: infection only moves resonance she holds.
        GainSource.SURPLUS_INFECTION,
        GainSource.DRIFT_CORRECTION,
        GainSource.CORRUPTION_CLEANSING,
        GainSource.CHARACTER_CREATION,
        GainSource.EMBRACED_DEED,
        GainSource.SUCCUMBED,
    }
)

GAIN_BONUS_CALLER_ROLLED_SOURCES: frozenset[str] = frozenset(
    {
        GainSource.KINDLED_DEED,
        GainSource.ANIMA_RITUAL,
        GainSource.TRICKLE_HARVEST,
    }
)

GAIN_BONUS_ROLLED_SOURCES: frozenset[str] = frozenset(
    {
        GainSource.POSE_ENDORSEMENT,
        GainSource.SCENE_ENTRY,
        GainSource.SANCTUM_WEAVING,
        GainSource.SANCTUM_OWNER_BONUS,
        GainSource.PROJECT_CONTRIBUTION,
        GainSource.ENTRY_FLOURISH,
        GainSource.DRAMATIC_MOMENT,
        GainSource.STYLE_PRESENTATION,
        GainSource.MISSION_REWARD,
        GainSource.MISSION_REPORT,
        GainSource.STAKE_REWARD,
        GainSource.COMBO_DISCOVERY,
        GainSource.COMPROMISE,
        GainSource.WORSHIP_RITE,
        GainSource.SINEATING,
        GainSource.MIRE_PURIFIED,
        GainSource.SUCCUMB_BONUS,
        GainSource.SINEATER_FALL,
        # #5327: one mark pays one resonance, so ``grant_resonance`` rolls it once.
        GainSource.MARKED_ACT,
        # #5347: one condition effect pays one resonance, so ``grant_resonance`` rolls it once.
        GainSource.CONDITION_EFFECT,
    }
)

# #5177: the grants that count as a character INDULGING a Compulsion. A Compulsion lifts for the
# scene once the character EARNS the compelled resonance there by a deed they did themselves: a
# kindled deed she chose from a mission option, or (#5327) a gain her player marked on a pose
# or journal entry. A grant that lands from another player (a pose endorsement settled weekly, a
# scene entry), a GM, a mission or a cron is not the character giving in, and neither is
# succumbing to the Mire. An Anima ritual (ANIMA_RITUAL) does not, since a Compulsion lifts when
# the deed is done.
COMPULSION_INDULGING_SOURCES: frozenset[str] = frozenset(
    {GainSource.KINDLED_DEED, GainSource.MARKED_ACT}
)

NON_DEED_GAIN_SOURCES: frozenset[str] = frozenset(
    {
        GainSource.ROOM_RESIDENCE,
        GainSource.OUTFIT_TRICKLE,
        GainSource.STAFF_GRANT,
        GainSource.SANCTUM_WEAVING,
        GainSource.SANCTUM_OWNER_BONUS,
        GainSource.SANCTUM_DISSOLUTION_RECOVERY,
        GainSource.DISTINCTION,
        GainSource.COMPROMISE,
        GainSource.FALL_CONVERSION,
        GainSource.DRIFT_CORRECTION,
        GainSource.SINEATING,
        GainSource.CORRUPTION_CLEANSING,
        GainSource.CHARACTER_CREATION,
        GainSource.EMBRACED_DEED,
        # #5177: payouts from a Sineater's settling are not the receiver's own deed.
        GainSource.MIRE_PURIFIED,
        GainSource.SUCCUMB_BONUS,
        GainSource.SINEATER_FALL,
        # #5308: a passive trickle harvested, like the trickles it replaces.
        GainSource.TRICKLE_HARVEST,
        # #5347: infection and a condition's push are nothing she chose to do.
        GainSource.SURPLUS_INFECTION,
        GainSource.CONDITION_EFFECT,
    }
)


# COVENANT_ROLE anchor cap tuning (use-based; issue #517).
# Additive: covenant component + legend-in-role // legend_divisor + days-held // days_divisor.
ANCHOR_CAP_COVENANT_LEVEL_MULTIPLIER: int = 10
ANCHOR_CAP_COVENANT_LEGEND_DIVISOR: int = 50
ANCHOR_CAP_COVENANT_DAYS_DIVISOR: int = 30


# FACET anchor cap tuning (Spec D §6.1)
ANCHOR_CAP_FACET_DIVISOR: int = 50
"""Divisor applied to lifetime_earned(resonance) to derive FACET anchor cap.

500 lifetime resonance → cap level 10. Tunable via playtest.
"""

PATH_LEVEL_CAP_MULTIPLIER: int = 10
"""Stored points per character level, for caps keyed on character level.

Thread level cap: ``get_character_path_level(character) * PATH_LEVEL_CAP_MULTIPLIER``
(#4585), so a level-4 character's threads stop at stored 40 (shown 4). The sanctum
Homecoming cap (``services/sanctum_lvm.py``) reads the same constant.
"""


class ResonanceValence(models.TextChoices):
    ALIGNED = "aligned", "Aligned (amplifies)"
    OPPOSED = "opposed", "Opposed"


class ResonanceDirection(models.TextChoices):
    ENVIRONMENT_DOMINANT = "environment", "Environment affects the caster/working"
    CASTER_DOMINANT = "caster", "Caster affects the place (defilement)"
    BALANCED = "balanced", "Mutual backlash"


class AffinityInteractionKind(models.TextChoices):
    AMPLIFY = "amplify", "Amplify"
    REJECT = "reject", "Reject"
    REPEL = "repel", "Repel"
    CORRUPT = "corrupt", "Corrupt"


class AffinityInteractionAggressor(models.TextChoices):
    ENVIRONMENT = "environment", "Environment"
    CASTER = "caster", "Caster"


# CheckType name for the OPPOSED backfire endurance roll.
# Must exactly match the seeded authored name in world/seeds/game_content/magic.py
# (_seed_endure_hallowed_ground_check). Fetched via CheckType.objects.get() — never
# get_or_create — so a missing seed propagates loudly rather than silently creating
# a chartless CheckType that would break the resolution pipeline.
ENDURE_HALLOWED_GROUND_CHECK_TYPE_NAME: str = "endure_hallowed_ground"

# Name the bootstrap seed and the test factories give the Soulfray condition template
# they create. Game logic never reads it: Soulfray is whichever template
# ``SoulfrayConfig.condition`` names (#4122), so staff can rename it freely.
SOULFRAY_SEED_TEMPLATE_NAME: str = "Soulfray"

# Names the test factories give the Audere and Audere Majora condition templates they
# create. Game logic never reads them: each is whichever template
# ``AudereThreshold.audere_condition`` / ``audere_majora_condition`` names (#4739).
AUDERE_SEED_TEMPLATE_NAME: str = "Audere"
AUDERE_MAJORA_SEED_TEMPLATE_NAME: str = "Audere Majora"


class RestrictionKind(models.TextChoices):
    """What a ``Restriction`` row is for (#4099).

    DESIGN rows limit a technique design and refund its builder budget. PRICE rows are a
    visible cost a caster chooses for their own hold of a technique, which adds power to
    every cast (ADR-4099).
    """

    DESIGN = "design", "Design restriction"
    PRICE = "price", "Price a caster pays"


#: Highest thread level a creation pick may start a thread at, or unlock early.
#: A new character is level 1 and a thread never exceeds ten times its character's level
#: (``compute_level_cap``, #4585), so a creation pick stops at 10. That also keeps it below
#: the first crossing (thread level 30, ``is_thread_crossing_level``, #4099, #5091).
CREATION_PERSONALIZATION_MAX_LEVEL = 10
CUSTOM_TECHNIQUE_NAME_MAX_LENGTH = 80
CUSTOM_TECHNIQUE_DESCRIPTION_MAX_LENGTH = 2000


class PowerStage(models.TextChoices):
    BASE = "base", "Channeled intensity"
    FLAT_MODIFIER = "flat_modifier", "Power modifier"
    MULTIPLIER = "multiplier", "Power multiplier"
    TERM = "term", "Power term"
    ENVIRONMENT = "environment", "Environment"
    REACTIVE = "reactive", "Pre-cast reactive edit"
    COMBAT_PULL = "combat_pull", "Combat pull"
    CLAMP = "clamp", "Floor / cap"


class PowerLineKind(models.TextChoices):
    """What a line of the cast panel's power preview is for (#5347)."""

    TECHNIQUE = "technique", "Technique"
    PULL = "pull", "Pull"
    KINDLED = "kindled", "Kindled"
    BURN = "burn", "Burn"
    EDGE = "edge", "Edge"
    PLACE = "place", "Place"


class LedgerOp(models.TextChoices):
    ADD = "add", "Add"
    MULTIPLY = "multiply", "Multiply (percent)"
    SET = "set", "Set"


# #1919: the kinds a social action's pull cannot use. A Gift thread is always in a cast, where
# its technique is the anchor, but no technique anchors a social action. The social charge, the
# pull preview and the pull picker all read this one set.
SOCIAL_PULL_EXCLUDED_KINDS: frozenset[str] = frozenset({TargetKind.GIFT})


class InapplicabilityReason(models.TextChoices):
    """Stable enum of reasons a thread pull cannot apply to an action context.

    Per design spec §5 — used as a chip label on the inapplicable-row UI.
    """

    WRONG_AFFINITY = "wrong_affinity", "Wrong affinity for this action"
    ANCHOR_TARGET_NOT_PRESENT = (
        "anchor_target_not_present",
        "This thread is tied to someone or something not in this scene.",
    )
    ANCHORED_ON_OTHER_TECHNIQUE = (
        "anchored_on_other_technique",
        "This thread is tied to a technique you are not using.",
    )
    ANCHORED_ON_OTHER_TRAIT = (
        "anchored_on_other_trait",
        "This thread is tied to a skill or stat this roll does not use.",
    )
    COVENANT_ROLE_NOT_ENGAGED = (
        "covenant_role_not_engaged",
        "You're not currently fulfilling this covenant role.",
    )
    ANCHOR_NOT_INVOLVED = "anchor_not_involved", "This thread is not part of this action."
    PREREQUISITE_UNMET = "prerequisite_unmet", "Prerequisite condition unmet"
    LOCATION_MISMATCH = "location_mismatch", "You are not in that thread's sanctum."
    THREAD_RETIRED = "thread_retired", "Thread is retired"
    COURT_LEADER_NO_STAKE = "court_leader_no_stake", "Court pull has no effect on this target"
    RELATIONSHIP_NO_STAKE = (
        "relationship_no_stake",
        "Relationship pull has no effect on this target",
    )
    OTHER = "other", "Other (see details)"


class AuthoringContext(models.TextChoices):
    """Who is authoring a technique, which selects the AuthoringPolicy.

    STAFF = unrestricted (budget advisory). PLAYER = research-unlocked,
    budget enforced. GM = level-scaled, enforced (calibration is a seam).
    CG = reserved for future character-creation from-scratch design.
    """

    STAFF = "staff", "Staff"
    GM = "gm", "Game Master"
    PLAYER = "player", "Player"
    CG = "cg", "Character Creation"


class MagicMilestoneKind(models.TextChoices):
    RESONANCE_DISCOVERY = "resonance_discovery", "Resonance Discovery"
    THREAD_WEAVING = "thread_weaving", "Thread Weaving"
    MOTIF = "motif", "Motif"
    TECHNIQUE_DEVELOPMENT = "technique_development", "Technique Development"
    ANIMA_RITUAL = "anima_ritual", "Anima Ritual"
    SECOND_GIFT = "second_gift", "Second Gift"
    STAGE_CROSSING = "stage_crossing", "Stage Crossing"


class MilestoneDiscoveryTier(models.TextChoices):
    KNOWN = "known", "Known"
    UNCOVERED = "uncovered", "Uncovered"
    UNKNOWN = "unknown", "Unknown"


class MilestoneEligibility(models.TextChoices):
    ALREADY_HAVE = "already_have", "Already Have"
    ELIGIBLE = "eligible", "Eligible"
    LOCKED = "locked", "Locked"


class TechniqueReach(models.TextChoices):
    SAME = "same", "Same position"
    ADJACENT = "adjacent", "Adjacent position"
    ANY = "any", "Anywhere in room"
    REACH_N = "reach_n", "N-hop reach"


class FuryCheckTrait(models.TextChoices):
    COMPOSURE = "composure", "Composure"
    WILLPOWER = "willpower", "Willpower"


class ReflectionChoice(models.TextChoices):
    """What a player's writing does with a deed or an unsettling resonance (#5124)."""

    EMBRACE = "EMBRACE", "Embrace"
    DISOWN = "DISOWN", "Disown"
    # #5177: what a Sineater does with the Mire they carry for one Sinner. These fit only a
    # burden; Embrace and Disown fit only a deed or the unsettling resonance.
    ABSOLVE = "ABSOLVE", "Absolve"
    CONDEMN = "CONDEMN", "Condemn"
    SUCCUMB = "SUCCUMB", "Succumb"


# The choices a burden takes, and the two a deed or the unsettling resonance takes (#5177).
BURDEN_REFLECTION_CHOICES: tuple[str, ...] = (
    ReflectionChoice.ABSOLVE,
    ReflectionChoice.CONDEMN,
    ReflectionChoice.SUCCUMB,
)
DEED_REFLECTION_CHOICES: tuple[str, ...] = (
    ReflectionChoice.EMBRACE,
    ReflectionChoice.DISOWN,
)


class ReflectionTargetKind(models.TextChoices):
    """What a "Reflecting on" row can name (#5124, #5177): one deed, the unsettling resonance,
    or the Mire a Sineater carries for one Sinner (a burden)."""

    DEED = "deed", "Deed"
    RESONANCE = "resonance", "Resonance"
    BURDEN = "burden", "Burden"


class KindlingSource(models.TextChoices):
    """How a stored ``Kindling`` row came to be: a Rally, a GM, or a player's moment.

    A Rally and a GM came with #5124. A moment (#5614) is a player naming a roll or a pose as
    the moment her character feels it, or a roll at long odds reading as one; the two are one
    source, so the stronger counts and they do not add to each other.
    """

    RALLY = "RALLY", "Rally"
    GM = "GM", "GM"
    MOMENT = "MOMENT", "Moment"


class KindlingKind(models.TextChoices):
    """The kind of source a kindling comes from (#3771): different kinds add, one kind does not."""

    PEOPLE = "people", "People"
    YOURSELF = "yourself", "Yourself"
    PLACE = "place", "Place"
    STORY = "story", "Story"


class KindlingActKind(models.TextChoices):
    """What kind of act a ``KindlingAct`` describes (#5124), for the situations that feed on it."""

    ATTACK = "attack", "Attack"
    DEFEND = "defend", "Defend"
    TECHNIQUE = "technique", "Technique"
    AID = "aid", "Aid"
    MISSION_OPTION = "mission_option", "Mission option"
    SOCIAL = "social", "Social"
    OTHER = "other", "Other"


# PLACEHOLDER anima band labels (#1446 bundle 2) — Apostate rewrite pending.
# Qualitative anima vocabulary for status surfaces (player-facing anima is narrative,
# not numerical). Mirrors vitals.constants.WOUND_DESCRIPTIONS: (min_ratio, label),
# descending, first match wins.
ANIMA_BANDS: tuple[tuple[float, str], ...] = (
    (0.95, "brimming"),
    (0.75, "vibrant"),
    (0.5, "steady"),
    (0.3, "dimmed"),
    (0.1, "guttering"),
    (0.0, "spent"),
)


def anima_band_for(current: int, maximum: int) -> str:
    """The qualitative band for an anima pool — the word status surfaces show."""
    if maximum <= 0:
        return ANIMA_BANDS[-1][1]
    ratio = current / maximum
    for threshold, label in ANIMA_BANDS:
        if ratio >= threshold:
            return label
    return ANIMA_BANDS[-1][1]


# The Rite of Imbuing's two identities (2026-07 audit). The CANONICAL seeded
# ritual is CEREMONY-kind with an empty service path, identified by NAME — the
# same identity the ImbueAction finisher and PendingRitualEffectPrerequisite
# already match on. IMBUING_SERVICE_PATH additionally marks a staff-authored
# SERVICE-dispatch variant, which RitualPerformView special-cases (thread_id
# resolution). RitualSerializer.is_imbuing exposes the combined predicate so
# web clients can find the ritual without the API leaking service paths (the
# old frontend filtered on a field the serializer never sent, making web
# imbuing unreachable on every server).
IMBUING_RITUAL_NAME = "Rite of Imbuing"
IMBUING_SERVICE_PATH = "world.magic.services.spend_resonance_for_imbuing"


def is_imbuing_ritual(*, name: str, service_function_path: str) -> bool:
    """Single predicate for "is this the Rite of Imbuing" — serializer + view share it."""
    return name.casefold() == IMBUING_RITUAL_NAME.casefold() or (
        service_function_path == IMBUING_SERVICE_PATH
    )


GHOST_TUTOR_SERVICE_PATH = "world.magic.services.ghost_tutor.summon_ghost_tutor"


def is_ghost_tutor_ritual(*, name: str, service_function_path: str) -> bool:  # noqa: ARG001
    """Whether a Ritual is the ghost-tutor summoning ritual (#2460).

    Matches on the service function path, not the name (which is
    content-authorable). Mirrors ``is_imbuing_ritual``. The ``name``
    parameter is kept for signature parity with ``is_imbuing_ritual``.
    """
    return service_function_path == GHOST_TUTOR_SERVICE_PATH


# Unbound magic-learning AP surcharge (#2442). Shared contract between the seed
# (world.seeds.character_creation.wire_magic_learning_ap_cost_target /
# ensure_unbound_drawback_distinction) and the live read at the technique-acquisition
# seam (world.magic.services.gift_acquisition.charge_and_learn). Lives here (not
# world.character_creation.constants) so the magic app — the more general/foundational
# side per ADR-0010's FK-direction rule — doesn't depend on character_creation to
# resolve its own live-play modifier.
MAGIC_LEARNING_AP_COST_TARGET_NAME = "magic_learning_ap_cost"
MAGIC_MODIFIER_CATEGORY_NAME = "magic"


# #2643 — the bounded team-damage-percent lane (Uplift's team-wide %). The EQ2 lane
# guard: a percent-buff lane left unbounded trivializes the damage identity once two
# or three buffs stack in one round (the legacy ``power_multiplier`` target's known
# failure mode — see ADR-0158). ``TEAM_BUFF_LANE_CAP_PERCENT`` is this lane's summed
# ceiling (vow-keyed-DR'd contributions, clamped, folded into the single MULTIPLIER
# stage alongside the untouched legacy aggregate — see
# ``world.magic.services.techniques._apply_power_multiplier_stage``).
# ``PCT_PER_POWER_TENTHS`` is the pricing rate: how many percent (in tenths, so 10 =
# 1.0) one point of effective cast power buys per point of the buffed target's level —
# see ``world.conditions.services.priced_percent_severity``. Both staff-tunable knobs,
# not DB-authored (mechanics/engine config, not game content).
TEAM_BUFF_LANE_CAP_PERCENT = 50
PCT_PER_POWER_TENTHS = 10


class GlimpseTagAxis(models.TextChoices):
    """Narrative axis of a GlimpseTag (#2427): the guided glimpse steps."""

    TONE = "TONE", "Tone"
    CONSEQUENCE = "CONSEQUENCE", "Consequence"
    WITNESS = "WITNESS", "Witness & Secrecy"
    SENSORY = "SENSORY", "Sensory & Discovery"
    TRIGGER = "TRIGGER", "Trigger"
    CHOOSING = "CHOOSING", "The Choosing"
    REFLECTION = "REFLECTION", "The Reflection"


class GlimpseState(models.TextChoices):
    """Deferral/progress state of a character's Glimpse (#2427).

    A cache of prose+tag truth on CharacterAura, maintained exclusively by
    world.magic.services.glimpse — never written directly.
    """

    NOT_STARTED = "NOT_STARTED", "Not started"
    TAGS_ONLY = "TAGS_ONLY", "Tags chosen, story unwritten"
    COMPLETE = "COMPLETE", "Complete"


class GlimpseMemory(models.TextChoices):
    """How much of the Glimpse the character remembers (#5292).

    A draft holds any of the four. A character (``CharacterAura.glimpse_memory``) holds
    one of the first three: a Glimpse left for later is stored as remembered, because
    ``glimpse_state`` already says it is unwritten. An offer line
    (``DistinctionOffer.glimpse_memory``) names ``BLACKED_OUT`` or ``NO_MEMORY``, the two
    states marked by a card.
    """

    REMEMBERED = "remembered", "Remembered"
    BLACKED_OUT = "blacked_out", "Blacked out"
    NO_MEMORY = "no_memory", "No memory"
    LATER = "later", "Written later"


#: The memory states a card marks, so the ones an offer line may name (#5292).
GLIMPSE_MEMORY_MARKED = (GlimpseMemory.BLACKED_OUT, GlimpseMemory.NO_MEMORY)

#: The choices a character's aura takes: every state but ``LATER`` (#5292).
GLIMPSE_MEMORY_HELD_CHOICES = [
    (value, label) for value, label in GlimpseMemory.choices if value != GlimpseMemory.LATER
]


@dataclass(frozen=True)
class GlimpseAxisRule:
    """Select-arity + rendering rule for one glimpse axis (#2427).

    ``gives_card`` (#5292): an answer of this axis may carry a Glimpse card, and an
    offer line under an answer of any other axis is refused. ``lost_in_blackout``
    (#5292): a character who blacked out has no answer to this axis.
    """

    multi: bool
    prose_prompt: bool
    gives_card: bool = False
    lost_in_blackout: bool = False


#: Axis → arity/rendering config (#2427). Every axis takes one answer (#5292, owner
#: ruling 2026-11-24: an answer carries one bonus, and a part that takes several is
#: "probably generally bad"). The several-answers path (``multi=True``, and
#: ``GlimpseTag.stands_alone`` with it) stays in the code and unused, as the way back.
#: SENSORY renders as prose prompts in the writing step rather than hard tags
#: (authored SENSORY tags remain possible without a migration).
#: CHOOSING (#2694) is the Chosen-only "how did it claim you?" step — its
#: tags are all path-scoped, so the axis renders only when the draft's path
#: matches. REFLECTION (#2694) is the "what did you see in yourself?" step: a quality
#: of the aspirational could-be self shown in the reflective surface.
#: TRIGGER, REFLECTION, TONE and CONSEQUENCE each give one Glimpse card; a blackout
#: takes REFLECTION and TONE together (#5292).
GLIMPSE_AXIS_CONFIG: dict[GlimpseTagAxis, GlimpseAxisRule] = {
    GlimpseTagAxis.TONE: GlimpseAxisRule(
        multi=False, prose_prompt=False, gives_card=True, lost_in_blackout=True
    ),
    GlimpseTagAxis.CONSEQUENCE: GlimpseAxisRule(multi=False, prose_prompt=False, gives_card=True),
    GlimpseTagAxis.WITNESS: GlimpseAxisRule(multi=False, prose_prompt=False),
    GlimpseTagAxis.SENSORY: GlimpseAxisRule(multi=False, prose_prompt=True),
    GlimpseTagAxis.TRIGGER: GlimpseAxisRule(multi=False, prose_prompt=False, gives_card=True),
    GlimpseTagAxis.CHOOSING: GlimpseAxisRule(multi=False, prose_prompt=False),
    GlimpseTagAxis.REFLECTION: GlimpseAxisRule(
        multi=False, prose_prompt=False, gives_card=True, lost_in_blackout=True
    ),
}

#: The order the parts of the Glimpse are asked in (#5292): what set it off, how it
#: claimed you (the Chosen only), what you saw, how it felt, what it left, who saw.
GLIMPSE_AXIS_ORDER = (
    GlimpseTagAxis.TRIGGER,
    GlimpseTagAxis.CHOOSING,
    GlimpseTagAxis.REFLECTION,
    GlimpseTagAxis.TONE,
    GlimpseTagAxis.CONSEQUENCE,
    GlimpseTagAxis.WITNESS,
    GlimpseTagAxis.SENSORY,
)

#: The axes whose answers may carry a Glimpse card (#5292).
GLIMPSE_CARD_AXES = frozenset(axis for axis, rule in GLIMPSE_AXIS_CONFIG.items() if rule.gives_card)


def glimpse_axes_asked(memory: str) -> frozenset[GlimpseTagAxis]:
    """The axes a character in this memory state has an answer to (#5292).

    Every axis when the Glimpse is remembered, every axis but the two a blackout takes
    after one, none with no memory or a Glimpse left for later. Read by character
    creation (which answers of a draft count) and by play (which axes a player may write).
    """
    if memory in (GlimpseMemory.NO_MEMORY, GlimpseMemory.LATER):
        return frozenset()
    if memory == GlimpseMemory.BLACKED_OUT:
        return frozenset(
            axis for axis, rule in GLIMPSE_AXIS_CONFIG.items() if not rule.lost_in_blackout
        )
    return frozenset(GlimpseTagAxis)


class AcquisitionOrigin(models.TextChoices):
    """How a character came to hold a CharacterTechnique or CharacterGift (#3055).

    The ``DistinctionOrigin`` pattern (``world.distinctions.types``) generalized to
    the two magic-acquisition models that lacked any discriminator. A single shared
    enum (not one per model) because the vocabulary overlaps heavily and both models
    answer the same question — "how did this land on the sheet" — for the same
    acquisition-provenance ledger; neither model is expected to use every value
    (e.g. species provisioning grants the ``CharacterGift`` while CG-selected
    techniques from that gift use ``SPECIES_GRANT`` on their ``CharacterTechnique`` link).
    Named after the real creation sites, inventoried against code, not invented:

    - ``CHARACTER_CREATION`` — CG finalize links the catalog pick (gift stage).
    - ``PATH_GRANT`` — ``grant_path_magic`` at a path-crossing threshold.
    - ``SPECIES_GRANT`` — ``provision_species_gifts`` (Minor Gift from species).
    - ``TRAINED`` — the shared ``learn_technique`` mint seam (ritual ``TechniqueGrant``
      dispatch or a completed ``TechniqueProgress`` training meter) for techniques;
      ``charge_and_learn``'s implicit first-gift acquisition for gifts — both are the
      "acquired via training/teaching investment" family.
    - ``ROLE_GRANT`` — a covenant role's ``granted_gifts`` auto-grant
      (``_grant_role_gifts_and_techniques``); auto-revoked on disengage.
    - ``ORGANIZATION_GRANT`` — weaving an ORGANIZATION thread mints the org's
      acquired-gift techniques at the thread's resonance (technique-only).
    - ``ALTERNATE_SELF_GRANT`` — an alt-self's ability-suite grant
      (``world.forms.services``), tied to a ``ModifierSource`` and revoked on revert
      (technique-only).
    - ``AUTHORED`` — the technique-authoring budget builder mints a brand-new
      ``Technique`` and binds it to its designer (``author_technique``, technique-only).
    - ``GM_GRANT`` — reserved for the JUNIOR-gated GM story-reward surface (#3055
      slice 1c, not yet built); included now so 1c needs no further migration.
    - ``TRIAL`` — a Critical Success trial's "grant outright"
      (``TECHNIQUE_TRAINING`` effect, #4501). Unlike ``GM_GRANT`` it does NOT skip
      ``enforce_technique_prerequisites``: only the training is waived, never a gate.
    """

    CHARACTER_CREATION = "character_creation", "Character Creation"
    PATH_GRANT = "path_grant", "Path Grant"
    SPECIES_GRANT = "species_grant", "Species Grant"
    TRAINED = "trained", "Trained"
    ROLE_GRANT = "role_grant", "Covenant Role Grant"
    ORGANIZATION_GRANT = "organization_grant", "Organization Grant"
    ALTERNATE_SELF_GRANT = "alternate_self_grant", "Alternate Self Grant"
    AUTHORED = "authored", "Authored"
    GM_GRANT = "gm_grant", "GM Grant"
    TRIAL = "trial", "Trial"


class UltimateSource(models.TextChoices):
    """Where an ultimate comes from at the reveal (#4098 decision 1)."""

    OWNED = "owned", "Owned"
    PATRON = "patron", "Patron"
    COMPANION = "companion", "Companion"
    GIFT = "gift", "Gift"
    ALTERNATE_SELF = "alternate_self", "Alternate self"


class UltimateCardKind(models.TextChoices):
    """How a reveal card presents (#4098 decision 2)."""

    KNOWN = "known", "Known"
    UPGRADE = "upgrade", "Upgrade"
    CATEGORY = "category", "Undiscovered"


class AudereCeremony(models.TextChoices):
    """Which ceremony a reveal belongs to (#4098 decision 12)."""

    AUDERE = "audere", "Audere"
    AUDERE_MAJORA = "audere_majora", "Audere Majora"


class PreparedByRole(models.TextChoices):
    """Who authored a prepared-text row, surfaced instead of an account name (#4101).

    Never an account name in player-facing output (memory rule) — the API exposes
    only this role, never ``prepared_by``'s username.
    """

    STAFF = "staff", "Staff"
    TABLE_GM = "table_gm", "Table GM"


class SineatingPoseRole(models.TextChoices):
    """Which part of a Sineating the writer of a pose plays (#5177)."""

    ENTREAT = "entreat", "Entreat a Sineater"
    PERFORM = "perform", "Perform Sineating"


class ImpulseKind(models.TextChoices):
    """Which impulse a character was told of in a scene (#5177)."""

    INTRUSIVE = "intrusive", "Intrusive Thoughts"
    COMPULSION = "compulsion", "Compulsion"


class MagicActivity(models.TextChoices):
    """A kind of magical roll that adds staff-chosen skills (#4450).

    Staff map each member to skills in ``MagicActivitySkill``. A new magical roll
    joins by adding a member here and passing its terms; no skill is named in code.
    """

    ANIMA_RITUAL = "anima_ritual", "Anima ritual"
    TECHNIQUE_LEARNING = "technique_learning", "Technique learning"
    RITUAL_WORKING = "ritual_working", "Ritual working"
    SUSTAINING_MAGIC = "sustaining_magic", "Sustaining magic"
    DISPELLING = "dispelling", "Dispelling"
    MAGICAL_TREATMENT = "magical_treatment", "Magical treatment"
    SOULFRAY_RESILIENCE = "soulfray_resilience", "Soulfray resilience"
    RESISTING_LOSS_OF_SELF = "resisting_loss_of_self", "Resisting loss of self"
    SOUL_TETHER_RESCUE = "soul_tether_rescue", "Soul tether rescue"
    COURT_PETITION = "court_petition", "Court petition"
    FURY_CONTROL = "fury_control", "Fury control"
    MOON_CONTROL = "moon_control", "Moon control"
    ENDURING_HOSTILE_RESONANCE = "enduring_hostile_resonance", "Enduring hostile resonance"
    FEEDING_RESTRAINT = "feeding_restraint", "Feeding restraint"
    SENSING_MAGIC = "sensing_magic", "Sensing magic"
    WORSHIP_RITE = "worship_rite", "Worship rite"
    INVOCATION = "invocation", "Invocation"
    CEREMONY = "ceremony", "Ceremony"
    COMPANION_BINDING = "companion_binding", "Companion binding"
    DREAM_PERIL = "dream_peril", "Dream peril"
    PUSHING_HARD = "pushing_hard", "Pushing hard by burning resonance"
    KEEPING_FOCUS = "keeping_focus", "Keeping focus against carried drift"
    SINEATING = "sineating", "Performing Sineating"
    THREAD_WEAVING = "thread_weaving", "Thread weaving"
    GIFT_LEARNING = "gift_learning", "Gift learning"


# Names of the three canonical Affinity rows. Looked up by the
# ``Affinity.objects.get_*_affinity()`` getters; never matched anywhere else.
AFFINITY_CELESTIAL = "Celestial"
AFFINITY_PRIMAL = "Primal"
AFFINITY_ABYSSAL = "Abyssal"


class AnimaRitualEndorsement(models.TextChoices):
    """Where a partner's answer to an anima ritual stands (#5280)."""

    NOT_ASKED = "not_asked", "Not asked"
    PENDING = "pending", "Pending"
    ENDORSED = "endorsed", "Endorsed"
    WITHHELD = "withheld", "Withheld"
    LAPSED = "lapsed", "Lapsed"


class FeedingTaintRole(models.TextChoices):
    """Which feeding-taint rule a CompromiseActType row stands for."""

    MURDER = "murder", "Murder"
    SEDUCTION_DECEPTION = "seduction_deception", "Seduction by deception"
    SEDUCTION_PREDATION = "seduction_predation", "Seduction by predation"


#: The most resonance one burn may ask for (#4736): the PositiveIntegerField ceiling the
#: request is stored in (a pending cast's pull declaration). The intensity ceiling and the
#: balance cap a real burn far below it; this only refuses absurd input.
MAX_RESONANCE_BURN = 2**31 - 1


class ComponentMode(models.TextChoices):
    """The route by which an item counts toward a target-resonance ritual component (#4733).

    Checked in this order; an item qualifies at most once, under the first that matches.
    """

    MATERIAL = "material", "Tied to the resonance"
    FACET = "facet", "Carries a motif facet of the resonance"
    KEEPSAKE = "keepsake", "Means enough to the performer"


class SubstanceDirection(models.TextChoices):
    """Which way a gift's substance grows along its room reading (#5018).

    Shadow grows as lighting FALLS; water, wind and fire grow as wet, wind and heat RISE.
    """

    RISING = "rising", "Higher (wetter, windier or hotter, e.g. water, wind or fire)"
    FALLING = "falling", "Lower (darker, e.g. shadow)"


class SubstanceRelationKind(models.TextChoices):
    """How two substances stand to one another (#5125).

    Related: a caster of one gets a share of the other's benefit. Opposed: the other works
    against the caster's own. A pair with no row has no standing at all, and relations never
    chain (A related to B and B related to C gives A nothing from C).
    """

    RELATED = "related", "Related"
    OPPOSED = "opposed", "Opposed"


class PrimumLineKind(models.TextChoices):
    """Where a Primum power line comes from: the place the cast is made in or a carried item."""

    PLACE = "place", "A place"
    ITEM = "item", "A carried item"


#: The starter Primum steps as ``(rank, name, starts_at, points)`` (#5125): how much Primum a
#: place or creature holds before it reads as that step, and the power points that step is
#: worth. Staff own the real rows; ``seed_primum_tuning`` writes these where none exist.
STARTER_PRIMUM_STEPS: tuple[tuple[int, str, int, int], ...] = (
    (1, "Trace", 1, 2),
    (2, "Some", 10, 4),
    (3, "Rich", 30, 7),
    (4, "Massive", 100, 10),
)

#: The starter resonance charge steps as ``(rank, name, starts_at)`` (#3771): how charged a
#: room is in a resonance before it reads as that step. Every effect a step can have is left
#: blank, which means off. Placeholders: staff own the real rows;
#: ``seed_resonance_charge_tuning`` writes these where none exist.
STARTER_RESONANCE_CHARGE_STEPS: tuple[tuple[int, str, int], ...] = (
    (1, "<Charge Step 1>", 1),
    (2, "<Charge Step 2>", 25),
    (3, "<Charge Step 3>", 60),
    (4, "<Charge Step 4>", 100),
)


class PlaceStage(models.TextChoices):
    """Where a character stands against a place condition (#3771)."""

    FIRST = "first", "First stage"
    SECOND = "second", "Second stage"
    FORTIFIED = "fortified", "Fortified"


class ResistResult(models.TextChoices):
    """How a roll to resist a place came out (#3771)."""

    CRITICAL_SUCCESS = "critical_success", "Critical Success"
    SUCCESS = "success", "Success"
    FAILURE = "failure", "Failure"
    CRITICAL_FAILURE = "critical_failure", "Critical Failure"


class PlaceRollScope(models.TextChoices):
    """What a roll to resist a place was made for, which decides what it may say (#3771)."""

    CAST = "cast", "A cast of the tested affinity"
    OTHER_CAST = "other_cast", "A pull paid in another affinity than its cast"
    PULL = "pull", "A pull with no cast"
    BREAK_FREE = "break_free", "Break Free"


#: The severities a place condition's two stages sit at (#3771).
PLACE_FIRST_STAGE_SEVERITY = 1
PLACE_SECOND_STAGE_SEVERITY = 2

#: The feed kind a line about a place that tests casts is sent as (#3771), and the tones
#: that mark one as good news (a successful resist, Fortified, an eased condition) or as
#: harm (a worse stage, corruption, damage). A line with neither tone is a plain warning.
PLACE_LINE_FEED_KIND = "warning"
PLACE_LINE_GOOD_TONE = "good"
PLACE_LINE_BAD_TONE = "bad"


class PlaceCardStyle(models.TextChoices):
    """How the cast card draws a line about a place (#3771). The game feed goes by tone."""

    PLAIN = "plain", "Plain"
    STRONG = "strong", "Bold"
    MUTED = "muted", "Muted"
    GAIN = "gain", "Bold, good news"
    HARM = "harm", "Bold, harm"


#: The starter power curve as ``(points_reached, power)`` (#5125): the power a caster's summed
#: Primum points reach. Each extra point buys less than the one before.
STARTER_POWER_CURVE: tuple[tuple[int, int], ...] = (
    (2, 2),
    (4, 4),
    (7, 6),
    (10, 8),
    (15, 10),
    (20, 11),
)


#: The power-ledger label of a place's resonance reaction (#639). Narration reads it to say
#: "the place's resonance swells the working"; a gift's substance line (#5018) shares the
#: ENVIRONMENT stage but is not the place's resonance, so narration must tell them apart.
RESONANCE_ENVIRONMENT_LEDGER_LABEL = "resonance environment"


class LossRisk(models.TextChoices):
    """How dire a Soulfray stage's risk of losing the character reads (#5424).

    Read from the stage pool's own rows, never from computed odds: ``HIGH`` when rows that can
    lose the character hold half or more of the pool's weight, ``RISK`` below that.
    """

    RISK = "risk", "Warning: risk of character loss"
    HIGH = "high", "WARNING: HIGH risk of character loss"


#: The share of a stage pool's weight, in percent, at which its loss risk reads HIGH.
LOSS_RISK_HIGH_PERCENT = 50


#: The longest entry line a Mage Scar carries, the room's or the bearer's (#5422). A placeholder.
SCAR_ENTRY_LINE_MAX_LENGTH = 500
#: How long a Mage Scar's entry line, and its bearer, wait in a room after the line fires there
#: (#5422, PR #5505). A placeholder number; the wait is kept in the room's memory.
SCAR_ENTRY_LINE_WAIT_MINUTES = 60
