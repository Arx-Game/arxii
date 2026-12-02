"""Magic system type declarations (thematic submodule split — Scope 6 §4.4).

Public surface is preserved for the flat-module era: importers that use
``from world.magic.types import <name>`` continue to work unchanged.
Submodules:

- ``aura``        — aura percentages and share types
- ``ritual``      — ritual-related enums, RitualOutcome, and AnimaRegenTickSummary
- ``threads``     — thread axis enum and Imbuing / XP-lock result types
- ``techniques``  — runtime stats, anima cost, soulfray, mishap, use-technique results
- ``alterations`` — Mage Scar exception classes and pending/resolution results
- ``kindling``    — KindlingAct, KindlingEvidence, KindledResonance (#5124)
- ``drift``       — QualifyingComponent: an item counting toward a drift-correction offering (#4733)
- ``magic_skills`` — CastCheck: a cast's check type plus its skill terms (#4450)
- ``perks``       — PerkPoints and OpenPerk: a thread's perk points and open perk list (#4458)
- ``pull``        — resonance-pull action context and resolved / preview results
- ``ultimates``   — Audere ultimate reveal cards/groups and owner-facing state (#4098)
"""

from world.magic.types.alterations import (
    AlterationGateError,
    AlterationResolutionError,
    AlterationResolutionResult,
    PendingAlterationResult,
    PendingAlterationTierReduction,
)
from world.magic.types.aura import AffinityShare, AuraDrift, AuraPercentages
from world.magic.types.drift import QualifyingComponent
from world.magic.types.gain import (
    ResonanceDailyTickSummary,
    ResonanceWeeklySettlementSummary,
    SettlementResult,
)
from world.magic.types.kindling import (
    KindledResonance,
    KindlingAct,
    KindlingEvidence,
    PendingReach,
)
from world.magic.types.magic_skills import CastCheck
from world.magic.types.perks import OpenPerk, PerkPoints
from world.magic.types.pull import (
    PayerOption,
    PullActionContext,
    PullPreviewResult,
    ResolvedPullEffect,
    ResonancePullResult,
    ThreadPayerPreview,
)
from world.magic.types.ritual import (
    AnimaRegenTickSummary,
    AnimaRitualCategory,
    AnimaRitualChoices,
    HarvestedTrickle,
    RitualBond,
    RitualEarningParts,
    RitualOutcome,
    SoulfrayContent,
)
from world.magic.types.techniques import (
    AnimaCostResult,
    MishapResult,
    ResonanceInvolvement,
    RuntimeTechniqueStats,
    SoulfrayResult,
    SoulfrayReveal,
    SoulfrayStageSummary,
    SoulfrayWarning,
    TechniqueUseResult,
)
from world.magic.types.threads import (
    ThreadAxis,
    ThreadImbueResult,
    ThreadSurvivabilitySaves,
    ThreadXPLockProspect,
)
from world.magic.types.ultimates import (
    AudereUltimateState,
    UltimateReveal,
    UltimateRevealCard,
    UltimateRevealGroup,
)

__all__ = [
    "AffinityShare",
    "AlterationGateError",
    "AlterationResolutionError",
    "AlterationResolutionResult",
    "AnimaCostResult",
    "AnimaRegenTickSummary",
    "AnimaRitualCategory",
    "AnimaRitualChoices",
    "AudereUltimateState",
    "AuraDrift",
    "AuraPercentages",
    "CastCheck",
    "HarvestedTrickle",
    "KindledResonance",
    "KindlingAct",
    "KindlingEvidence",
    "MishapResult",
    "OpenPerk",
    "PayerOption",
    "PendingAlterationResult",
    "PendingAlterationTierReduction",
    "PendingReach",
    "PerkPoints",
    "PullActionContext",
    "PullPreviewResult",
    "QualifyingComponent",
    "ResolvedPullEffect",
    "ResonanceDailyTickSummary",
    "ResonanceInvolvement",
    "ResonancePullResult",
    "ResonanceWeeklySettlementSummary",
    "RitualBond",
    "RitualEarningParts",
    "RitualOutcome",
    "RuntimeTechniqueStats",
    "SettlementResult",
    "SoulfrayContent",
    "SoulfrayResult",
    "SoulfrayReveal",
    "SoulfrayStageSummary",
    "SoulfrayWarning",
    "TechniqueUseResult",
    "ThreadAxis",
    "ThreadImbueResult",
    "ThreadPayerPreview",
    "ThreadSurvivabilitySaves",
    "ThreadXPLockProspect",
    "UltimateReveal",
    "UltimateRevealCard",
    "UltimateRevealGroup",
]
