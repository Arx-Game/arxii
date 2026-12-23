"""Magic system models.

This package was split from the original flat ``models.py`` per Scope 6 §4.4.
Public names are re-exported here so external callers continue to use
``from world.magic.models import X`` unchanged.

Submodules (see Scope 6 §4.4):
- affinity: Affinity, Resonance
- aura: CharacterAura, CharacterResonance
- anima: CharacterAnima, AnimaRitualPerformance
- gifts: Gift, CharacterGift, Tradition, CharacterTradition
- techniques: EffectType, TechniqueStyle, Restriction, IntensityTier, Technique,
  TechniqueAppliedCondition, TechniqueCapabilityGrant, TechniqueCapabilityRequirement,
  StyleCapabilityRequirement, TechniqueDamageProfile, TechniqueFunctionTag,
  CharacterTechnique, TechniqueOutcomeModifier
- technique_draft: TechniqueDraft, TechniqueDraftCapabilityGrant,
  TechniqueDraftDamageProfile, TechniqueDraftAppliedCondition
- specialization: TechniqueVariant, TechniqueVariantCapabilityGrant,
  TechniqueVariantDamageProfile, TechniqueVariantAppliedCondition
  (gift-technique specialization variants, #1578)
- manifestation: TechniqueManifestOption, CharacterManifestation (#4118)
- motifs: Facet, FacetEffectBonus, Motif, MotifResonance, MotifResonanceAssociation
- soulfray: SoulfrayConfig, MishapPoolTier, AnimaRitualBudgetAward,
  LethalDamageAnimaAward
- alterations: MagicalAlterationTemplate, PendingAlteration, MagicalAlterationEvent,
  CharacterScarLook
- threads: Thread, ThreadResonance, ThreadLevelUnlock, ThreadPullCost, ThreadXPLockedLevel,
  ThreadPullEffect
- weaving: ThreadWeavingUnlock, CharacterThreadWeavingUnlock,
  ThreadWeavingTeachingOffer
- rituals: Ritual, RitualComponentRequirement, ImbuingProseTemplate
- portals: PortalAnchorKind, PortalAnchor (#2222)
- burn: PullBurnPart (#5347)
- magic_activity: MagicActivitySkill (#4450)
- ritual_check_config: RitualCheckConfig
- ritual_pool: RitualAnimaContribution (#3001)
- reincarnation: Reincarnation
- grant: ResonanceGrant
- resonance_check: ResonanceCheckAward, ResonanceGainSourceStat (#5308)
- trickle: TrickleAccrual (#5308)
- kindling: KindlingSituation, KindledStrengthTier, KindlingConfig, KindledDeedAward,
  AnimaRitualResonanceAward (#5181), RallyKindlingStrength, Kindling (#5124),
  MoodDeclaration (#5614)
- recorded_act: RecordedAct, RecordedActSuggestion (#5327)
- reflection: Reflection, SettlingRite (#5124)
- progression_milestone: MagicProgressionMilestone
- drift: DriftCorrectionConfig, DriftCorrectionOutcomeShare, DriftConversionOffer,
  DriftConversionCap (#4733)
- substance: Substance, SubstanceRelation, PrimumStep, SubstancePowerStep, HarvestOutcome
  (#5125)
- primum: PlacePrimum, CreaturePrimum, PrimumConjuring, PrimumSighting (#5125)
- place_conditions: SceneConditionStage (#3771, #5347)
- perks: ThreadPerk, ThreadPerkLimit, ThreadPerkConfig, ThreadPerkHolding and the two cast
  payload tables (#4458)
- sanctum: SanctumDetails, SanctumOwnerMode, SanctumPendingPayout,
  SanctumHomecomingGainAward, SanctumPurgingRetentionAward,
  SanctumDissolutionRecoveryAward (#1207)

Additionally: ``AudereThreshold`` lives in ``world.magic.audere`` but is
re-exported here so Django's model registry sees it via the ``magic.models``
module import path — and so the ``from world.magic.models import AudereThreshold``
pattern used by historic callers keeps working.
"""

# Keep Django's model registry aware of AudereThreshold by importing it via
# the magic.models package load path. Historic callers also import the name
# directly from world.magic.models.
from world.magic.audere import AbstractPendingOffer, AudereThreshold, PendingAudereOffer
from world.magic.audere_majora import (
    AudereMajoraCrossing,
    AudereMajoraThreshold,
    PendingAudereMajoraOffer,
)

# entry-flourish offer (#1140, re-exported so Django's model registry sees it)
from world.magic.entry_flourish import PendingEntryFlourishOffer
from world.magic.models.affinity import (
    Affinity,
    AffinityManager,
    Resonance,
    ResonanceManager,
    ResonanceTier,
)
from world.magic.models.alterations import (
    CharacterScarLook,
    MagicalAlterationEvent,
    MagicalAlterationTemplate,
    PendingAlteration,
)
from world.magic.models.anima import (
    AnimaConfig,
    AnimaCostMultiplier,
    AnimaRitualPerformance,
    CharacterAnima,
)
from world.magic.models.appetites import (
    AppetitePeriod,
    AppetiteUpkeep,
    AppetiteUpkeepReceipt,
    FeedingRecord,
    FeedingRestraintAward,
)
from world.magic.models.aura import (
    AuraAffinityThreshold,
    CharacterAura,
    CharacterAuraShare,
    CharacterResonance,
    aura_shares_prefetch,
)
from world.magic.models.burn import PullBurnPart
from world.magic.models.commitments import CommittingDeclaration  # noqa: F401
from world.magic.models.corruption_config import CorruptionConfig
from world.magic.models.crossings import ThreadCrossingThreshold
from world.magic.models.dramatic_moment import (
    DramaticMomentTag,
    DramaticMomentType,
)
from world.magic.models.drift import (
    DriftConfig,
    DriftConversionCap,
    DriftConversionOffer,
    DriftCorrectionConfig,
    DriftCorrectionOutcomeShare,
)
from world.magic.models.endorsement import (
    EntryFlourishRecord,
    PoseEndorsement,
    PoseResonanceReach,
    PresentationEndorsement,
    SceneEntryEndorsement,
    StylePresentationEndorsement,
)
from world.magic.models.fall_redemption import (
    CompromiseActType,
    ConversionType,
    FallRedemptionConfig,
    FallRedemptionRecord,
    ResonanceConversion,
)
from world.magic.models.fury import FuryConfig, FuryDegreeShare, FuryTier
from world.magic.models.gain_config import ResonanceGainConfig, WeeklyMarkReturn
from world.magic.models.ghost_tutor import GhostTutelage
from world.magic.models.gift_unlocks import (
    CharacterGiftUnlock,
    GiftAcquisitionConfig,
    GiftUnlock,
    TechniqueTeachingOffer,
)
from world.magic.models.gifts import (
    CharacterGift,
    CharacterTradition,
    Gift,
    GiftManager,
    Tradition,
    TraditionManager,
)
from world.magic.models.glimpse import (
    CharacterGlimpseTag,
    GlimpseTag,
)
from world.magic.models.grant import ResonanceGrant
from world.magic.models.grants import (
    BeginningsRitualGrant,
    CodexEntryRitualGrant,
    DistinctionResonanceGrant,
    DistinctionResonanceRankThreshold,
    DistinctionRitualGrant,
    PathGiftGrant,
    PathRitualGrant,
    TraditionGiftGrant,
    TraditionRitualGrant,
)
from world.magic.models.impulse import ImpulseShown
from world.magic.models.kindling import (
    AnimaRitualResonanceAward,
    KindledDeedAward,
    KindledStrengthTier,
    Kindling,
    KindlingConfig,
    KindlingSituation,
    MoodDeclaration,
    RallyKindlingStrength,
)
from world.magic.models.knowledge import CharacterRitualKnowledge
from world.magic.models.liturgy import RitualLiturgy
from world.magic.models.magic_activity import MagicActivitySkill
from world.magic.models.manifestation import CharacterManifestation, TechniqueManifestOption
from world.magic.models.modifier_level import CastOutcomeLevelShift, CastPowerLevel
from world.magic.models.motifs import (
    Facet,
    FacetAlias,
    FacetEffectBonus,
    FacetManager,
    Motif,
    MotifResonance,
    MotifResonanceAssociation,
    MotifResonanceStyle,
)
from world.magic.models.perks import (
    ThreadPerk,
    ThreadPerkAppliedCondition,
    ThreadPerkConfig,
    ThreadPerkDamageProfile,
    ThreadPerkHolding,
    ThreadPerkLimit,
    ThreadPerkShown,
)

# a scene's memory of a character's stage against a place condition (#3771)
from world.magic.models.place_conditions import SceneConditionStage
from world.magic.models.portals import PortalAnchor, PortalAnchorKind
from world.magic.models.power_config import (
    AuraPowerConfig,
    CapabilityPowerConfig,
    CovenantRoleBlendConfig,
    LevelPowerConfig,
    StandingCapBand,
)

# prepared per-character Audere text (#4101)
from world.magic.models.prepared_text import CharacterCrossingText, CharacterSurgeText
from world.magic.models.primum import (
    CreaturePrimum,
    PlacePrimum,
    PrimumConjuring,
    PrimumSighting,
)
from world.magic.models.progression_milestone import MagicProgressionMilestone
from world.magic.models.recorded_act import RecordedAct, RecordedActSuggestion
from world.magic.models.reflection import Reflection, SettlingRite
from world.magic.models.reincarnation import Reincarnation
from world.magic.models.relationship_bond_pull_tuning import RelationshipBondPullTuning
from world.magic.models.resonance_check import ResonanceCheckAward, ResonanceGainSourceStat
from world.magic.models.resonance_environment import (
    AffinityInteraction,
    ResonanceAlignmentBoonTier,
    ResonanceChargeStep,
    ResonanceEnvironmentConfig,
)
from world.magic.models.ritual_check_config import RitualCheckConfig
from world.magic.models.ritual_pool import RitualAnimaContribution
from world.magic.models.rituals import (
    ImbuingProseTemplate,
    PendingRitualEffect,
    Ritual,
    RitualComponentRequirement,
)
from world.magic.models.sanctum import (
    SanctumDetails,
    SanctumDissolutionRecoveryAward,
    SanctumHomecomingGainAward,
    SanctumOwnerMode,
    SanctumPendingPayout,
    SanctumPurgingRetentionAward,
)
from world.magic.models.sessions import (
    RitualSession,
    RitualSessionParticipant,
    RitualSessionReference,
)
from world.magic.models.soul_tether import (
    MireHolding,
    PendingStageAdvanceOffer,
    Sineating,
    SineatingPendingOffer,
    SoulTetherRescue,
)
from world.magic.models.soul_tether_config import SineatingOutcomeAward, SoulTetherConfig
from world.magic.models.soulfray import (
    AnimaRitualBudgetAward,
    LethalDamageAnimaAward,
    MishapPoolTier,
    SoulfrayConfig,
)
from world.magic.models.substance import (
    HarvestOutcome,
    PrimumStep,
    Substance,
    SubstancePowerStep,
    SubstanceRelation,
)
from world.magic.models.teaching import TraditionTeachingConfig
from world.magic.models.technique_builder import (
    TechniqueBudgetConfig,
    TechniqueTierBudget,
)
from world.magic.models.technique_draft import (
    TechniqueDraft,
    TechniqueDraftAppliedCondition,
    TechniqueDraftCapabilityGrant,
    TechniqueDraftDamageProfile,
    TechniqueDraftMoraleEffect,
    TechniqueDraftRemovedCondition,
    TechniqueDraftTreatment,
)
from world.magic.models.technique_grant import TechniqueGrant
from world.magic.models.technique_progress import (
    TechniqueProgress,
    TechniqueProgressWeekly,
)
from world.magic.models.techniques import (
    CharacterTechnique,
    EffectType,
    EffectTypeManager,
    IntensityTier,
    PriceComponentRequirement,
    Restriction,
    RestrictionManager,
    StyleCapabilityRequirement,
    Technique,
    TechniqueAppliedCondition,
    TechniqueCapabilityGrant,
    TechniqueCapabilityRequirement,
    TechniqueDamageProfile,
    TechniqueFunctionTag,
    TechniqueFunctionTagManager,
    TechniqueMoraleEffect,
    TechniqueOutcomeModifier,
    TechniqueRemovedCondition,
    TechniqueStyle,
    TechniqueStyleManager,
    TechniqueTreatment,
)
from world.magic.models.threads import (
    Thread,
    ThreadLevelUnlock,
    ThreadPullCost,
    ThreadPullEffect,
    ThreadResonance,
    ThreadSurvivabilityTuning,
    ThreadXPLockedLevel,
)
from world.magic.models.touchstone_config import TouchstoneCastConfig
from world.magic.models.training_outcome import LessonOutcomeAward, TrainingOutcomeAward
from world.magic.models.trickle import TrickleAccrual
from world.magic.models.ultimates import KnownUltimate
from world.magic.models.weaving import (
    CharacterThreadWeavingUnlock,
    ThreadWeavingTeachingOffer,
    ThreadWeavingUnlock,
)
from world.magic.specialization.models import (
    TechniqueVariant,
    TechniqueVariantAppliedCondition,
    TechniqueVariantCapabilityGrant,
    TechniqueVariantDamageProfile,
)

__all__ = [
    # audere (re-exported from world.magic.audere)
    "AbstractPendingOffer",
    # affinity
    "Affinity",
    # resonance-environment
    "AffinityInteraction",
    "AffinityManager",
    # anima
    "AnimaConfig",
    "AnimaCostMultiplier",
    # soulfray (#1207)
    "AnimaRitualBudgetAward",
    "AnimaRitualPerformance",
    "AnimaRitualResonanceAward",
    # appetites (#2853)
    "AppetitePeriod",
    "AppetiteUpkeep",
    "AppetiteUpkeepReceipt",
    # audere majora (re-exported from world.magic.audere_majora)
    "AudereMajoraCrossing",
    "AudereMajoraThreshold",
    # audere (re-exported from world.magic.audere)
    "AudereThreshold",
    # aura affinity threshold-crossing achievements (#1737)
    "AuraAffinityThreshold",
    # power config (#768)
    "AuraPowerConfig",
    # knowledge layer grants (Anima Ritual UI spec §Decision 6)
    "BeginningsRitualGrant",
    # geometric capability power curve config (#2708)
    "CapabilityPowerConfig",
    "CastOutcomeLevelShift",
    "CastPowerLevel",
    "CharacterAnima",
    "CharacterAura",
    "CharacterAuraShare",
    # prepared per-character Audere text (#4101)
    "CharacterCrossingText",
    # gifts
    "CharacterGift",
    "CharacterGiftUnlock",
    # Glimpse guided flow (#2427)
    "CharacterGlimpseTag",
    "CharacterManifestation",
    "CharacterResonance",
    # knowledge layer (Anima Ritual UI spec §Decision 6)
    "CharacterRitualKnowledge",
    # a character's own Mage Scar spot and sight text (#5403)
    "CharacterScarLook",
    # prepared per-character Audere text (#4101)
    "CharacterSurgeText",
    # techniques
    "CharacterTechnique",
    # weaving
    "CharacterThreadWeavingUnlock",
    "CharacterTradition",
    "CodexEntryRitualGrant",
    # fall/redemption compromise act types (#1583)
    "CompromiseActType",
    # crossing catalog (#1990 — generalized from #1989)
    "ConversionType",
    # corruption config (Scope 7 §2.3)
    "CorruptionConfig",
    # covenant-role blend power term tuning (#2529)
    "CovenantRoleBlendConfig",
    "CreaturePrimum",
    # currency-knob sidecar (#1834)
    "DistinctionResonanceGrant",
    # reverse currency-knob sidecar (#2037)
    "DistinctionResonanceRankThreshold",
    # dramatic moment tagging (#545)
    "DistinctionRitualGrant",
    "DramaticMomentTag",
    "DramaticMomentType",
    "DriftConfig",
    # drift correction (#4733)
    "DriftConversionCap",
    "DriftConversionOffer",
    "DriftCorrectionConfig",
    "DriftCorrectionOutcomeShare",
    "EffectType",
    "EffectTypeManager",
    # endorsement — entry flourish (#545)
    "EntryFlourishRecord",
    "Facet",
    "FacetAlias",
    "FacetEffectBonus",
    "FacetManager",
    "FallRedemptionConfig",
    "FallRedemptionRecord",
    "FeedingRecord",
    "FeedingRestraintAward",
    # fury lever
    "FuryConfig",
    "FuryDegreeShare",
    "FuryTier",
    # ghost-tutor tutelage (#2460)
    "GhostTutelage",
    "Gift",
    "GiftAcquisitionConfig",
    "GiftManager",
    "GiftUnlock",
    # Glimpse guided flow (#2427)
    "GlimpseTag",
    "HarvestOutcome",
    # rituals
    "ImbuingProseTemplate",
    # impulses (#5177)
    "ImpulseShown",
    "IntensityTier",
    # kindled resonances (#5124)
    "KindledDeedAward",
    "KindledStrengthTier",
    "Kindling",
    "KindlingConfig",
    "KindlingSituation",
    # known ultimates (#4098)
    "KnownUltimate",
    # power config (#637)
    "LessonOutcomeAward",
    "LethalDamageAnimaAward",
    "LevelPowerConfig",
    # activity-to-skill table (#4450)
    "MagicActivitySkill",
    # progression dashboard (#536)
    "MagicProgressionMilestone",
    # alterations
    "MagicalAlterationEvent",
    "MagicalAlterationTemplate",
    # soul tether Mire (#5177)
    "MireHolding",
    # soulfray
    "MishapPoolTier",
    # declared moods (#5614)
    "MoodDeclaration",
    "Motif",
    "MotifResonance",
    "MotifResonanceAssociation",
    "MotifResonanceStyle",
    "PathGiftGrant",
    "PathRitualGrant",
    "PendingAlteration",
    # audere majora offer (#543, re-exported from world.magic.audere_majora)
    "PendingAudereMajoraOffer",
    # audere offer surface (#873, re-exported from world.magic.audere)
    "PendingAudereOffer",
    # crossing offer (#1990 — generalized from #1989)
    # entry-flourish offer (#1140, re-exported from world.magic.entry_flourish)
    "PendingEntryFlourishOffer",
    # CEREMONY-kind ritual in-progress effect (#1342)
    "PendingRitualEffect",
    # soul tether (Spec B §14.1, §15.1 — Task 1.7)
    "PendingStageAdvanceOffer",
    "PlacePrimum",
    # portal travel (#2222)
    "PortalAnchor",
    "PortalAnchorKind",
    # endorsement (Spec C §2.2)
    "PoseEndorsement",
    "PoseResonanceReach",
    # endorsement (Outfits Phase C §2.2 — #514)
    "PresentationEndorsement",
    # reincarnation
    "PriceComponentRequirement",
    "PrimumConjuring",
    "PrimumSighting",
    "PrimumStep",
    # burn parts of a thread pull (#5347)
    "PullBurnPart",
    "RallyKindlingStrength",
    # recorded acts and their suggestions (#5327)
    "RecordedAct",
    "RecordedActSuggestion",
    "Reflection",
    "Reincarnation",
    # relationship bond pull modulation (#1849)
    "RelationshipBondPullTuning",
    # renown award config abstract base (#953)
    "Resonance",
    # resonance-environment config
    "ResonanceAlignmentBoonTier",
    "ResonanceChargeStep",
    # bonus resonance check awards (#5308)
    "ResonanceCheckAward",
    "ResonanceConversion",
    "ResonanceEnvironmentConfig",
    # gain config (Spec C §2.1)
    "ResonanceGainConfig",
    "ResonanceGainSourceStat",
    # gain ledger (Spec C §2.4)
    "ResonanceGrant",
    "ResonanceManager",
    # ordered potency tier for resonance-tied items/touchstones (#707)
    "ResonanceTier",
    "Restriction",
    "RestrictionManager",
    "Ritual",
    # ritual anima pool contributions (#3001)
    "RitualAnimaContribution",
    "RitualCheckConfig",
    "RitualComponentRequirement",
    "RitualLiturgy",
    # sessions (Slice B §4.2–§4.4)
    "RitualSession",
    "RitualSessionParticipant",
    "RitualSessionReference",
    # sanctum (Plan 4 Subsystem F)
    "SanctumDetails",
    "SanctumDissolutionRecoveryAward",
    "SanctumHomecomingGainAward",
    "SanctumOwnerMode",
    "SanctumPendingPayout",
    "SanctumPurgingRetentionAward",
    # a scene's memory of a stage against a condition (#3771, #5347)
    "SceneConditionStage",
    # endorsement (Spec C §2.3)
    "SceneEntryEndorsement",
    "SettlingRite",
    # signature motif bonuses (#1582)
    # soul tether (Spec B §14.1, §15.1)
    "Sineating",
    "SineatingOutcomeAward",
    "SineatingPendingOffer",
    "SoulTetherConfig",
    "SoulTetherRescue",
    "SoulfrayConfig",
    # power config — per-level standing cap bands (#853)
    "StandingCapBand",
    # caster-scoped style casting requirements (#2700)
    "StyleCapabilityRequirement",
    # endorsement (Spec C style presentation — #1152)
    "StylePresentationEndorsement",
    "Substance",
    "SubstancePowerStep",
    "SubstanceRelation",
    "Technique",
    "TechniqueAppliedCondition",
    # technique builder config (#537)
    "TechniqueBudgetConfig",
    "TechniqueCapabilityGrant",
    "TechniqueCapabilityRequirement",
    "TechniqueDamageProfile",
    # technique draft authoring state (#1496)
    "TechniqueDraft",
    "TechniqueDraftAppliedCondition",
    "TechniqueDraftCapabilityGrant",
    "TechniqueDraftDamageProfile",
    "TechniqueDraftMoraleEffect",
    "TechniqueDraftRemovedCondition",
    "TechniqueDraftTreatment",
    # fine-grained technique function tags (#2443)
    "TechniqueFunctionTag",
    "TechniqueFunctionTagManager",
    "TechniqueGrant",
    "TechniqueManifestOption",
    "TechniqueMoraleEffect",
    "TechniqueOutcomeModifier",
    "TechniqueProgress",
    "TechniqueProgressWeekly",
    "TechniqueRemovedCondition",
    "TechniqueStyle",
    "TechniqueStyleManager",
    "TechniqueTeachingOffer",
    "TechniqueTierBudget",
    "TechniqueTreatment",
    # gift-technique specialization variants (#1578)
    "TechniqueVariant",
    "TechniqueVariantAppliedCondition",
    "TechniqueVariantCapabilityGrant",
    "TechniqueVariantDamageProfile",
    # threads
    "Thread",
    "ThreadCrossingThreshold",
    "ThreadLevelUnlock",
    # thread perks (#4458)
    "ThreadPerk",
    "ThreadPerkAppliedCondition",
    "ThreadPerkConfig",
    "ThreadPerkDamageProfile",
    "ThreadPerkHolding",
    "ThreadPerkLimit",
    "ThreadPerkShown",
    "ThreadPullCost",
    "ThreadPullEffect",
    "ThreadResonance",
    "ThreadSurvivabilityTuning",
    "ThreadWeavingTeachingOffer",
    "ThreadWeavingUnlock",
    "ThreadXPLockedLevel",
    # touchstone combat resonance config (#2023)
    "TouchstoneCastConfig",
    "Tradition",
    "TraditionGiftGrant",
    "TraditionManager",
    "TraditionRitualGrant",
    "TraditionTeachingConfig",
    # training outcome awards (#2727)
    "TrainingOutcomeAward",
    # waiting resonance trickles (#5308)
    "TrickleAccrual",
    # weekly table that cuts repeat marks (#5327)
    "WeeklyMarkReturn",
    "aura_shares_prefetch",
]
