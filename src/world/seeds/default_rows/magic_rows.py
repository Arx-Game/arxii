"""The settings magic reads: kindling, checks, award tables and thresholds (#5640).

The numbers the owner has not ruled on are starting points; the issue lists which.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from decimal import Decimal

from django.db import models

from actions.constants import Pipeline
from actions.models import ActionTemplate
from world.checks.constants import ModifierLane
from world.checks.models import CheckType
from world.checks.modifier_models import ModifierLevelBaseline
from world.classes.models import Path, PathStage
from world.combat.models import StrainBurnReach, StrainConfig
from world.conditions.models import (
    ApplicationResistAward,
    BreakFreeOutcomeAward,
    ConditionStage,
    ConditionTemplate,
    RallyOutcomeAward,
)
from world.conditions.struggle_outcomes import (
    default_application_resist,
    default_break_free,
    default_feeding_restraint,
    default_rally,
)
from world.covenants.perks.constants import Situation, SituationOriginSide
from world.magic.audere_majora import AudereMajoraThreshold
from world.magic.constants import (
    IMBUING_RITUAL_NAME,
    SOULFRAY_SEED_TEMPLATE_NAME,
    WEAVING_RITUAL_NAME,
    EffectKind,
    GainSource,
    ParticipationRule,
    RitualExecutionKind,
    TargetKind,
)
from world.magic.models import (
    CapabilityPowerConfig,
    FeedingRestraintAward,
    Gift,
    IntensityTier,
    KindlingSituation,
    LethalDamageAnimaAward,
    PathGiftGrant,
    Resonance,
    ResonanceEnvironmentConfig,
    ResonanceGainConfig,
    ResonanceGainSourceStat,
    Ritual,
    SoulTetherConfig,
    ThreadPullEffect,
    WeeklyMarkReturn,
)
from world.mechanics.models import Property
from world.seeds.default_rows.building import (
    CRITICAL,
    CRITICAL_FAILURE,
    FAILURE,
    PARTIAL,
    SUCCESS,
    check_type,
    outcome,
    settings_row,
    tier_awards,
)
from world.seeds.default_rows.facts import Facts
from world.seeds.default_rows.first_rows import MANCY_GIFTS, NAMED_GIFT_SUBSTANCES
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    DefaultSpec,
    FillSpec,
    Relation,
    RowSpec,
)
from world.seeds.modifier_values import LETHAL_DAMAGE_ANIMA_BY_RESULT
from world.traits.constants import CANONICAL_OUTCOME_LEVELS, LIFTED_OUTCOME_LEVELS
from world.traits.models import Trait

MAGIC = "Magic"

#: The levels a character may stop at until she crosses, with the Path stage across each.
_CROSSINGS = (
    (5, PathStage.PUISSANT),
    (10, PathStage.TRUE),
    (15, PathStage.GRAND),
    (20, PathStage.TRANSCENDENT),
)

#: The stat that weighs a gain with no roll of its own (proposed, one for each kind).
_GAIN_STATS: Mapping[GainSource, str] = {
    GainSource.POSE_ENDORSEMENT: "charm",
    GainSource.SCENE_ENTRY: "presence",
    GainSource.SANCTUM_WEAVING: "intellect",
    GainSource.SANCTUM_OWNER_BONUS: "stability",
    GainSource.PROJECT_CONTRIBUTION: "willpower",
    GainSource.ENTRY_FLOURISH: "presence",
    GainSource.DRAMATIC_MOMENT: "presence",
    GainSource.STYLE_PRESENTATION: "charm",
    GainSource.MISSION_REWARD: "wits",
    GainSource.MISSION_REPORT: "charm",
    GainSource.STAKE_REWARD: "willpower",
    GainSource.COMBO_DISCOVERY: "intellect",
    GainSource.COMPROMISE: "willpower",
    GainSource.WORSHIP_RITE: "willpower",
    GainSource.SINEATING: "willpower",
    GainSource.MIRE_PURIFIED: "willpower",
    GainSource.SUCCUMB_BONUS: "composure",
    GainSource.SINEATER_FALL: "composure",
    GainSource.MARKED_ACT: "willpower",
    GainSource.CONDITION_EFFECT: "stability",
    GainSource.KINDLED_DEED: "willpower",
}


def _kindling_row(
    resonance: str,
    situation: Situation,
    *,
    strength: int | None = None,
    feeling: str = "",
    **settings: object,
) -> RowSpec:
    """One situation that kindles ``resonance``. ``feeling`` is the condition property it reads."""
    relations = [Relation("resonance", Resonance, {"name": resonance})]
    lookup: dict[str, object] = {"situation": situation, "resonance__name": resonance}
    if feeling:
        relations.append(Relation("condition_property", Property, {"name": feeling}))
        lookup["condition_property__name"] = feeling
    about = f" ({feeling})" if feeling else ""
    return RowSpec(
        group="Kindling",
        label=f"{resonance}: {situation.label}{about}",
        model=KindlingSituation,
        lookup=lookup,
        fields={"situation": situation, "strength": strength, **settings},
        relations=tuple(relations),
    )


def _kindling() -> list[DefaultSpec]:
    crowd = Situation.ENEMIES_WITH_CONDITION_PROPERTY_NEARBY
    target = Situation.TARGET_HAS_CONDITION_PROPERTY
    parley = Situation.COMBAT_OPENED_FROM_PARLEY
    ambush = Situation.AMBUSH_UNDERWAY
    return [
        _kindling_row("Fera", Situation.OWN_FEELING),
        _kindling_row("Arderi", Situation.OWN_FEELING),
        _kindling_row("Audax", Situation.ROLL_AT_LONG_ODDS, strength=2, threshold_percent=35),
        _kindling_row("Tremora", crowd, strength=2, feeling="fearful", count_threshold=2),
        _kindling_row("Tremora", target, strength=1, feeling="fearful"),
        _kindling_row("Praedari", crowd, strength=2, feeling="in agony", count_threshold=2),
        _kindling_row("Saevus", Situation.THREAD_ANCHOR_PRESENT, enemies_only=True),
        _kindling_row("Perfidus", parley, strength=3, origin_side=SituationOriginSide.OURS),
        _kindling_row("Perfidus", ambush, strength=2, origin_side=SituationOriginSide.OURS),
        _kindling_row("Maligna", target, strength=1, feeling="humiliated"),
        _kindling_row("Despari", crowd, strength=2, feeling="demoralized", count_threshold=2),
        # It kindles the resonances of the holder's own thread, so it names none.
        RowSpec(
            group="Kindling",
            label=f"{Situation.COVENANT_IN_BAD_SHAPE.label}: below 50 percent health, strength 2",
            model=KindlingSituation,
            lookup={"situation": Situation.COVENANT_IN_BAD_SHAPE},
            fields={
                "situation": Situation.COVENANT_IN_BAD_SHAPE,
                "threshold_percent": 50,
                "strength": 2,
            },
        ),
    ]


#: Each clear moment (#5618) with the resonance it kindles, the strength it starts at and,
#: where it counts only at small odds, the chance in percent. ``_kindling`` lists the row for
#: a roll at long odds.
_MOMENT_ROWS: tuple[tuple[Situation, str, int, int | None], ...] = (
    (Situation.WEAKNESS_FOUND, "Medita", 2, None),
    (Situation.INSIGHT_IN_FIGHT, "Medita", 2, None),
    (Situation.FOE_SIZED_UP, "Medita", 1, None),
    (Situation.GROUP_READ, "Medita", 2, None),
    (Situation.HIDDEN_CONDITION_FOUND, "Medita", 2, None),
    (Situation.MASKED_FACE_NAMED, "Medita", 2, None),
    (Situation.CLUE_FOUND, "Medita", 2, None),
    (Situation.SECRET_LEARNED, "Medita", 2, None),
    (Situation.GREAT_DISPLAY, "Vola", 2, None),
    (Situation.EXTREME_BOTCH, "Vola", 2, None),
    (Situation.UNLIKELY_CRITICAL, "Vola", 2, 10),
    (Situation.MAGIC_GOT_AWAY, "Vola", 2, None),
    (Situation.SOMEONE_SENT_FLYING, "Vola", 1, None),
    (Situation.VISION_CAME, "Vola", 2, None),
    (Situation.GOAL_ROLL, "Civitas", 1, None),
    (Situation.GOAL_COMPLETED, "Civitas", 2, None),
    (Situation.LIKE_SUCCEEDED, "Arderi", 1, None),
    (Situation.TRIED_AGAIN, "Firma", 1, None),
    (Situation.DUG_DEEP, "Firma", 1, None),
)


def _moment_kindling() -> list[DefaultSpec]:
    """One row for each clear moment, found by the situation alone.

    A row staff moved to another resonance, gave another strength or switched off counts as
    present. The reason a player reads stays blank, so the panel names only what kindled the
    resonance, such as an insight.
    """
    return [
        RowSpec(
            group="Moment kindling",
            label=f"{situation.value} on {resonance}",
            model=KindlingSituation,
            lookup={"situation": situation},
            fields={
                "situation": situation,
                "strength": strength,
                **({} if percent is None else {"threshold_percent": percent}),
            },
            relations=(Relation("resonance", Resonance, {"name": resonance}),),
        )
        for situation, resonance, strength, percent in _MOMENT_ROWS
    ]


def _path_grants(facts: Facts) -> list[DefaultSpec]:
    """One empty grant for each first-stage Path, on each listed Gift no Path grants yet."""
    gifts: list[tuple[str, Mapping[str, object]]] = [
        (name, {"substance__name": substance})
        for name, substance in MANCY_GIFTS
        if substance not in facts.granted_gifts
    ]
    gifts += [
        (name, {"name": name})
        for name, substance in NAMED_GIFT_SUBSTANCES
        if not facts.granted_gifts & {name.casefold(), substance}
    ]
    return [
        RowSpec(
            group="Path grants",
            label=f"{path.name} may take {name}",
            model=PathGiftGrant,
            lookup={"path": path.pk, **{f"gift__{key}": value for key, value in gift.items()}},
            relations=(Relation("path", Path, {"pk": path.pk}), Relation("gift", Gift, gift)),
        )
        for name, gift in gifts
        for path in facts.first_stage_paths
    ]


def _thread_perk_points() -> list[DefaultSpec]:
    lane = ModifierLane.THREAD_PERK_POINTS
    return [
        RowSpec(
            group="Thread perk points",
            label=f"Level {level}: {5 + level} points",
            model=ModifierLevelBaseline,
            lookup={"lane": lane, "level": level},
            fields={"lane": lane, "level": level, "baseline": 5 + level},
        )
        for level in range(31)
    ]


def _check(column: str, name: str, category: str = MAGIC) -> Relation:
    return Relation(column, CheckType, {"name": name, "category__name": category})


def _sineating() -> list[DefaultSpec]:
    group = "Sineating"
    return [
        *check_type(group, "Sineating", MAGIC, {"willpower": "1.00", "composure": "1.00"}),
        *settings_row(
            group,
            SoulTetherConfig,
            "Soul Tether settings",
            fields={"sineating_difficulty_level": 1},
            relations=(_check("sineating_check_type", "Sineating"),),
        ),
    ]


def _bonus_rolls() -> list[DefaultSpec]:
    group = "Bonus rolls"
    return [
        *check_type(group, "Resonance bonus", MAGIC, {"willpower": "1.00"}),
        *settings_row(
            group,
            ResonanceGainConfig,
            "Resonance gain settings",
            fields={"bonus_difficulty_level": 1},
            relations=(_check("bonus_check_type", "Resonance bonus"),),
        ),
        *(
            RowSpec(
                group=group,
                label=f"{source.label} rolls {stat}",
                model=ResonanceGainSourceStat,
                lookup={"source": source},
                fields={"source": source},
                relations=(Relation("stat", Trait, {"name": stat}),),
            )
            for source, stat in _GAIN_STATS.items()
        ),
    ]


def _weekly_marks() -> list[DefaultSpec]:
    return [
        RowSpec(
            group="Weekly marks",
            label=f"From {gained} gained in the week, a mark pays {percent} percent",
            model=WeeklyMarkReturn,
            lookup={"gained_at_least": gained},
            fields={"gained_at_least": gained, "percent_paid": percent},
        )
        for gained, percent in ((0, 100), (25, 75), (50, 50), (100, 25))
    ]


def _strain() -> list[DefaultSpec]:
    group = "Strain"
    return [
        *check_type(group, "Strain", MAGIC, {"willpower": "1.00", "stamina": "0.50"}),
        *settings_row(
            group,
            StrainConfig,
            "Strain settings",
            fields={"intensity_per_control_surrendered": Decimal("1.50")},
            relations=(_check("strain_check_type", "Strain"),),
        ),
        *tier_awards(
            group,
            StrainBurnReach,
            "reach_percent",
            {CRITICAL_FAILURE: 10, FAILURE: 35, PARTIAL: 65, SUCCESS: 100, CRITICAL: 100},
            "percent of the stoke",
        ),
    ]


def _struggle_awards() -> list[DefaultSpec]:
    """The four tables a roll reads a row of, each written as the code reads a missing one."""
    tables: tuple[tuple[type[models.Model], str, Callable[[int], dict[str, object]]], ...] = (
        (BreakFreeOutcomeAward, "Break Free", default_break_free),
        (RallyOutcomeAward, "Rally", default_rally),
        (ApplicationResistAward, "Resisting a condition", default_application_resist),
        (FeedingRestraintAward, "Restraint while feeding", default_feeding_restraint),
    )
    levels = {**CANONICAL_OUTCOME_LEVELS, **LIFTED_OUTCOME_LEVELS}
    return [
        RowSpec(
            group="Struggle results",
            label=f"{name} on {tier}",
            model=model,
            lookup={"outcome_tier__name": tier},
            fields=default_for(level),
            relations=(outcome(tier),),
        )
        for model, name, default_for in tables
        for tier, level in levels.items()
    ]


def _holds() -> list[DefaultSpec]:
    group = "Holds"
    persuasion = {"name": "Persuasion", "category__name": "Social"}
    specs: list[DefaultSpec] = [
        FillSpec(
            group=group,
            label=f"{condition}: the roll that breaks the hold when its holder strikes",
            model=ConditionTemplate,
            lookup={"name": condition},
            column="allegiance_break_check_type",
            target=Relation("allegiance_break_check_type", CheckType, persuasion),
        )
        for condition in ("Charmed", "Calm")
    ]
    specs.append(
        RowSpec(
            group=group,
            label="Settle (social action)",
            model=ActionTemplate,
            lookup={"settles_allegiance": True},
            fields={
                "name": "Settle",
                "category": "social",
                "pipeline": Pipeline.SINGLE,
                "target_type": "single",
                "icon": "handshake",
                "settles_allegiance": True,
            },
            relations=(Relation("check_type", CheckType, persuasion),),
        )
    )
    return specs


def _audere_majora() -> list[DefaultSpec]:
    """The gates at levels 5, 10, 15 and 20, open at the same burn and strain as Audere."""
    return [
        RowSpec(
            group="Audere Majora thresholds",
            label=f"Level {level}, crossing to {stage.label}",
            model=AudereMajoraThreshold,
            lookup={"boundary_level": level},
            fields={
                "boundary_level": level,
                "target_stage": stage,
                "vision_text": PLACEHOLDER,
                "manifestation_text": PLACEHOLDER,
            },
            relations=(
                Relation("minimum_intensity_tier", IntensityTier, {"name": "Major"}),
                Relation(
                    "minimum_warp_stage",
                    ConditionStage,
                    {"condition__name": SOULFRAY_SEED_TEMPLATE_NAME, "stage_order": 3},
                ),
            ),
        )
        for level, stage in _CROSSINGS
    ]


def _charged_places() -> list[DefaultSpec]:
    group = "Charged places"
    name = "Resist a charged place"
    return [
        *check_type(group, name, MAGIC, {"willpower": "1.00"}),
        *settings_row(
            group,
            ResonanceEnvironmentConfig,
            "Resonance environment settings",
            fields={"resist_fatigue_cost": 2},
            relations=(_check("resist_check_type", name),),
        ),
    ]


def _organization_threads(facts: Facts) -> list[DefaultSpec]:
    return [
        RowSpec(
            group="Organization threads",
            label=f"{resonance.name}: intensity bump 3",
            model=ThreadPullEffect,
            lookup={
                "target_kind": TargetKind.ORGANIZATION,
                "resonance": resonance.pk,
                "tier": 0,
                "min_thread_level": 0,
            },
            fields={
                "target_kind": TargetKind.ORGANIZATION,
                "tier": 0,
                "min_thread_level": 0,
                "effect_kind": EffectKind.INTENSITY_BUMP,
                "intensity_bump_amount": 3,
            },
            relations=(Relation("resonance", Resonance, {"pk": resonance.pk}),),
        )
        for resonance in facts.resonances
    ]


def _anima_against_lethal_damage() -> list[DefaultSpec]:
    """Per roll result, the percent of lethal damage blocked and the anima per 10 points (#5664)."""
    return [
        RowSpec(
            group="Anima against lethal damage",
            label=f"{tier}: blocks {blocked} percent, {per_ten} anima per 10",
            model=LethalDamageAnimaAward,
            lookup={"outcome_tier__name": tier},
            fields={"percent_blocked": blocked, "anima_per_ten_blocked": per_ten},
            relations=(outcome(tier),),
        )
        for tier, blocked, per_ten in LETHAL_DAMAGE_ANIMA_BY_RESULT
    ]


def _thread_rites() -> list[DefaultSpec]:
    """The two ceremonies the code finds by name: weaving and imbuing a thread need them."""
    return [
        RowSpec(
            group="Thread rites",
            label=f"{name} (ritual)",
            model=Ritual,
            lookup={"name": name},
            fields={
                "name": name,
                "description": PLACEHOLDER,
                "narrative_prose": PLACEHOLDER,
                "execution_kind": RitualExecutionKind.CEREMONY,
                "participation_rule": ParticipationRule.SINGLE_ACTOR,
                "client_hosted": True,
            },
        )
        for name in (WEAVING_RITUAL_NAME, IMBUING_RITUAL_NAME)
    ]


def _capability_curve() -> list[DefaultSpec]:
    return settings_row("Capability curve", CapabilityPowerConfig, "Capability power settings")


def magic_rows(facts: Facts) -> list[DefaultSpec]:
    """The magic settings, in the order a press makes them."""
    return [
        *_kindling(),
        *_moment_kindling(),
        *_thread_rites(),
        *_path_grants(facts),
        *_thread_perk_points(),
        *_sineating(),
        *_bonus_rolls(),
        *_weekly_marks(),
        *_strain(),
        *_struggle_awards(),
        *_holds(),
        *_audere_majora(),
        *_charged_places(),
        *_organization_threads(facts),
        *_capability_curve(),
        *_anima_against_lethal_damage(),
    ]
