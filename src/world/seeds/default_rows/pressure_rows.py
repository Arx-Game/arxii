"""Surges, escalation curves, Berserk's compulsion, unsettled auras and two rites (#5660).

The game reads every table here. Production held no row in them, or a blank where the code
looks for a condition or a check, so none of these did anything in play. Every number is a
starting point for the owner to tune.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.models.flows import FlowDefinition, FlowStepDefinition
from flows.models.triggers import TriggerDefinition
from world.checks.models import Consequence
from world.combat.constants import FightKind, SurgeTriggerKind
from world.combat.models import EscalationCurve, SurgeDegreeBand, SurgeTuning
from world.conditions.berserk_content import (
    BERSERK_COMPULSION,
    BERSERK_FORBIDS,
    BERSERK_RESIST_BANDS,
    BERSERK_SEED_TEMPLATE_NAME,
    COMPULSION_RESIST_CHECK_NAME,
)
from world.conditions.constants import BreakFreeMode, DurationType
from world.conditions.models import (
    Compulsion,
    CompulsionForbiddenAction,
    CompulsionResistBand,
    ConditionCategory,
    ConditionTemplate,
)
from world.magic.constants import RitualExecutionKind
from world.magic.models import (
    DriftConfig,
    DriftCorrectionConfig,
    DriftCorrectionOutcomeShare,
    IntensityTier,
    Ritual,
    RitualComponentRequirement,
)
from world.magic.services.drift_correction import SETTLING_RITE_SERVICE_PATH
from world.magic.services.thread_resonance import THREAD_RESONANCE_SERVICE_PATH
from world.seeds.default_rows.building import (
    CRITICAL,
    CRITICAL_FAILURE,
    FAILURE,
    PARTIAL,
    SUCCESS,
    outcome,
    settings_row,
    tier_awards,
)
from world.seeds.default_rows.condition_building import (
    by_check,
    by_condition,
    check_modifier,
    condition,
)
from world.seeds.default_rows.condition_rows import WILLPOWER
from world.seeds.default_rows.named_rows import STRUGGLE
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    ChangeSpec,
    DefaultSpec,
    Relation,
    RowSpec,
)
from world.traits.constants import CANONICAL_OUTCOME_LEVELS

#: The five results a roll lands on, by success level.
_TIERS = {level: name for name, level in CANONICAL_OUTCOME_LEVELS.items()}
#: The condition a failed focus roll leaves, by the name the design gave it (#4732).
RESONANCE_CONFLICT = "Resonance Conflict"
SETTLING_RITE = f"{PLACEHOLDER} settling rite"
RETUNING_RITE = f"{PLACEHOLDER} retuning rite"
#: What a level 1 roll is made against, for a surge whose difficulty is stored in points.
_LEVEL_ONE_POINTS = 18


@dataclass(frozen=True)
class _Surge:
    """One surge: its check, its difficulty in points, and each result's intensity and control."""

    check: tuple[str, str]
    results: Mapping[str, tuple[int, int]]
    difficulty: int = 0


#: Rally and Taunt set their own difficulty, so theirs stays 0.
_SURGES: dict[SurgeTriggerKind, _Surge] = {
    SurgeTriggerKind.RALLIED: _Surge(
        ("Rally", "Social"),
        {
            CRITICAL_FAILURE: (0, 0),
            FAILURE: (0, 0),
            PARTIAL: (1, 0),
            SUCCESS: (3, 0),
            CRITICAL: (5, 0),
        },
    ),
    SurgeTriggerKind.TAUNT_RECEIVED: _Surge(
        ("Composure", "Social"),
        {
            CRITICAL_FAILURE: (1, -3),
            FAILURE: (1, -2),
            PARTIAL: (2, -1),
            SUCCESS: (3, 0),
            CRITICAL: (5, 0),
        },
    ),
    SurgeTriggerKind.ALLY_HURT: _Surge(
        WILLPOWER,
        {
            CRITICAL_FAILURE: (1, -3),
            FAILURE: (1, -2),
            PARTIAL: (2, -1),
            SUCCESS: (4, 0),
            CRITICAL: (6, 0),
        },
        difficulty=_LEVEL_ONE_POINTS,
    ),
    SurgeTriggerKind.DUG_DEEP: _Surge(
        WILLPOWER,
        {
            CRITICAL_FAILURE: (0, -2),
            FAILURE: (0, -1),
            PARTIAL: (2, 0),
            SUCCESS: (4, 0),
            CRITICAL: (6, 0),
        },
        difficulty=_LEVEL_ONE_POINTS,
    ),
}


def _surges() -> list[DefaultSpec]:
    group = "Surges"
    specs: list[DefaultSpec] = []
    for kind, surge in _SURGES.items():
        found = {"trigger_kind": kind}
        specs.append(
            RowSpec(
                group=group,
                label=f"{kind.label} rolls {surge.check[0]}",
                model=SurgeTuning,
                lookup=found,
                fields={**found, "potency_base": surge.difficulty},
                relations=(by_check(surge.check),),
            )
        )
        specs += [
            RowSpec(
                group=group,
                label=f"{kind.label}, {tier}: intensity +{intensity}, control {control:+}",
                model=SurgeDegreeBand,
                lookup={"tuning__trigger_kind": kind, "outcome__name": tier},
                fields={"intensity": intensity, "control_change": control},
                relations=(Relation("tuning", SurgeTuning, found), outcome(tier, "outcome")),
            )
            for tier, (intensity, control) in surge.results.items()
        ]
    return [*specs, *_hurt_ally_trigger(group)]


def _hurt_ally_trigger(group: str) -> list[DefaultSpec]:
    """What fires the hurt-ally surge. An escalating fight installs this trigger in its room by
    name, and without it no wound ever reaches the surge's roll."""
    flow = "escalation_ally_hurt_spike"
    trigger = "escalation_spike_on_damage"
    handler = "world.combat.escalation.ally_hurt_spike_handler"
    return [
        RowSpec(
            group=group,
            label=f"{flow} (flow)",
            model=FlowDefinition,
            lookup={"name": flow},
            fields={"name": flow},
        ),
        RowSpec(
            group=group,
            label=f"{flow}: rolls the hurt-ally surge",
            model=FlowStepDefinition,
            lookup={"flow__name": flow, "variable_name": handler},
            fields={
                "action": FlowActionChoices.CALL_SERVICE_FUNCTION,
                "variable_name": handler,
                "parameters": {"payload": "@payload"},
            },
            relations=(Relation("flow", FlowDefinition, {"name": flow}),),
        ),
        RowSpec(
            group=group,
            label=f"{trigger} (trigger)",
            model=TriggerDefinition,
            lookup={"name": trigger},
            fields={"name": trigger, "event_name": EventName.DAMAGE_APPLIED, "priority": 50},
            relations=(Relation("flow_definition", FlowDefinition, {"name": flow}),),
        ),
    ]


#: Each kind of fight's curve: its name, its climb a round and whether it can peak.
_CURVES: dict[FightKind, tuple[str, int, bool]] = {
    FightKind.BOSS: ("Boss Fight", 2, False),
    FightKind.DUEL: ("Duel", 1, False),
    FightKind.EPISODE: ("Episode Climax", 2, True),
    FightKind.CHAPTER: ("Chapter Climax", 3, True),
    FightKind.STORY: ("Story Climax", 4, True),
}


def _curves() -> list[DefaultSpec]:
    """The curve suggested for each kind of fight (#6175). A kind staff gave a curve of their
    own already has its row."""
    return [
        RowSpec(
            group="Escalation curves",
            label=f"{name}: +{step} a round, {'can' if can_peak else 'cannot'} peak",
            model=EscalationCurve,
            lookup={"suggested_for": kind},
            fields={
                "suggested_for": kind,
                "name": name,
                "intensity_step": step,
                "can_peak": can_peak,
                "spike_intensity_amount": 3,
                "spike_minimum_track_points": 5,
                "peril_spike_intensity_amount": 4,
                "hated_foe_spike_intensity_amount": 4,
            },
            relations=(by_check(("Escalation Pace", "Combat"), "pace_check_type"),),
        )
        for kind, (name, step, can_peak) in _CURVES.items()
    ]


def _berserk() -> list[DefaultSpec]:
    """Berserk's compulsion, as ``berserk_content`` describes it, and what the rage costs a
    flee or a parley. It leaves the category it is in first: a compulsion is refused on a
    condition whose category does not alter behavior."""
    group = "Berserk"
    berserk = BERSERK_SEED_TEMPLATE_NAME
    of_berserk = Relation("compulsion", Compulsion, {"condition__name": berserk})
    return [
        ChangeSpec(
            group=group,
            label=f"{berserk}: category Madness",
            model=ConditionTemplate,
            lookup={"name": berserk},
            old={"category__name": "Emotional"},
            targets=(Relation("category", ConditionCategory, {"name": "Madness"}),),
        ),
        RowSpec(
            group=group,
            label=f"{berserk} wants an attack on an opponent",
            model=Compulsion,
            lookup={"condition__name": berserk},
            fields=BERSERK_COMPULSION,
            relations=(by_condition(berserk), by_check((COMPULSION_RESIST_CHECK_NAME, "Species"))),
        ),
        *(
            RowSpec(
                group=group,
                label=f"{berserk}: {action.label.casefold()} is {extra} tenths harder",
                model=CompulsionForbiddenAction,
                lookup={"compulsion__condition__name": berserk, "action": action},
                fields={"action": action, "extra_difficulty_tenths": extra},
                relations=(of_berserk,),
            )
            for action, extra in BERSERK_FORBIDS
        ),
        *(
            RowSpec(
                group=group,
                label=f"{berserk}, {_TIERS[level]}: {result.label.casefold()}",
                model=CompulsionResistBand,
                lookup={"compulsion__condition__name": berserk, "outcome__name": _TIERS[level]},
                fields={"result": result, "action_penalty": penalty, "control_change": control},
                relations=(of_berserk, outcome(_TIERS[level], "outcome")),
            )
            for level, result, penalty, control in BERSERK_RESIST_BANDS
        ),
        *(
            check_modifier(group, berserk, check, -1, scales=True)
            for check in (("flee", "Combat"), ("Parley", "Social"))
        ),
    ]


def _unsettled_auras() -> list[DefaultSpec]:
    group = "Unsettled auras"
    focus = ("Concentration", "Mental")
    return [
        condition(
            group,
            RESONANCE_CONFLICT,
            STRUGGLE,
            lasts=DurationType.SCENE,
            rounds=1,
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            relations=(by_check(focus, "break_free_check_type"),),
        ),
        check_modifier(group, RESONANCE_CONFLICT, ("Technique Cast", "Magic"), -1, scales=True),
        *settings_row(
            group,
            DriftConfig,
            "Drift settings",
            relations=(
                by_check(focus, "focus_check_type"),
                by_condition(RESONANCE_CONFLICT, "conflict_condition"),
            ),
        ),
    ]


def _rite(group: str, name: str, path: str) -> list[DefaultSpec]:
    """A rite performed on its own screen, which takes one item tied to the resonance.

    It is found by the function it runs, as the code finds it, so a rite staff already made
    under another name gets no twin.
    """
    rite = {"service_function_path": path}
    return [
        RowSpec(
            group=group,
            label=f"{name} (ritual)",
            model=Ritual,
            lookup=rite,
            fields={
                **rite,
                "name": name,
                "description": PLACEHOLDER,
                "narrative_prose": PLACEHOLDER,
                "execution_kind": RitualExecutionKind.SERVICE,
                "client_hosted": True,
            },
        ),
        RowSpec(
            group=group,
            label=f"{name} takes an item tied to the resonance",
            model=RitualComponentRequirement,
            lookup={"ritual__service_function_path": path, "matches_target_resonance": True},
            fields={"matches_target_resonance": True, "quantity": 1},
            relations=(Relation("ritual", Ritual, rite),),
        ),
    ]


def _rites() -> list[DefaultSpec]:
    group = "Settling rite"
    path = SETTLING_RITE_SERVICE_PATH
    return [
        *_rite(group, SETTLING_RITE, path),
        *settings_row(
            group,
            DriftCorrectionConfig,
            "Settling settings",
            fields={"check_difficulty_level": 1},
            relations=(
                Relation("rite", Ritual, {"service_function_path": path}),
                by_check(WILLPOWER),
            ),
        ),
        *tier_awards(
            group,
            DriftCorrectionOutcomeShare,
            "converted_share",
            {
                CRITICAL_FAILURE: Decimal("0.00"),
                FAILURE: Decimal("0.25"),
                PARTIAL: Decimal("0.50"),
                SUCCESS: Decimal("0.75"),
                CRITICAL: Decimal("1.00"),
            },
            "share converted",
        ),
        *_rite("Retuning rite", RETUNING_RITE, THREAD_RESONANCE_SERVICE_PATH),
    ]


def _intensity_tiers() -> list[DefaultSpec]:
    """Casting harder never lowers control (#4727 decision 5)."""
    return [
        ChangeSpec(
            group="Intensity tiers",
            label=f"The tier at intensity {threshold}: control",
            model=IntensityTier,
            lookup={"threshold": threshold},
            old={"control_modifier": lowered},
            new={"control_modifier": 0},
        )
        for threshold, lowered in ((10, -2), (15, -5))
    ]


def _flee_results() -> list[DefaultSpec]:
    """The results a flee roll draws, moved off the leftover tiers no roll lands on."""
    moves = (
        ("Winded escape", "flee_partial", PARTIAL),
        ("Cornered", "flee_failure", FAILURE),
        ("Stumbled badly", "flee_botch", CRITICAL_FAILURE),
    )
    return [
        ChangeSpec(
            group="Flee results",
            label=f"{label}: drawn on {tier}",
            model=Consequence,
            lookup={"label": label},
            old={"outcome_tier__name": leftover},
            targets=(outcome(tier),),
        )
        for label, leftover, tier in moves
    ]


def pressure_rows() -> list[DefaultSpec]:
    """The settings of surges, Berserk, unsettled auras and the two rites."""
    return [
        *_surges(),
        *_curves(),
        *_berserk(),
        *_unsettled_auras(),
        *_rites(),
        *_intensity_tiers(),
        *_flee_results(),
    ]
