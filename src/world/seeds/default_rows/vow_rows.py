"""The vow for dealing damage at the front, and the kept vows' specialties, perks and picks.

The authoring guide gives each of these in full (#5669). A vow is found by its slug, which staff
do not change when they rename it. Names and announce lines are ``PLACEHOLDER`` and a few words,
and every number is a starting point for the owner to tune.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from world.checks.constants import ModifierSize
from world.conditions.models import ConditionTemplate, DamageType
from world.covenants.constants import (
    CovenantType,
    FocusPickLimitKind,
    VowEffectContext,
    VowEffectFrequency,
)
from world.covenants.models import (
    CovenantRole,
    CovenantRoleTechniqueSpecialty,
    VowAddedEffect,
    VowAddedEffectAppliedCondition,
    VowAddedEffectDamageProfile,
    VowAddedEffectRemovedCondition,
    VowFocusPick,
    VowSituationalPerk,
    VowSituationalPerkRung,
    VowSituationalPerkSituation,
    VowStatScaling,
)
from world.covenants.perks.constants import (
    PerkBeneficiary,
    PerkEffectKind,
    Situation,
    SituationOriginSide,
)
from world.magic.constants import TargetKind, TechniqueFunction
from world.magic.models import Gift, ThreadPerkLimit
from world.magic.models.techniques import ConditionTargetKind
from world.mechanics.constants import STAT_CATEGORY_NAME
from world.mechanics.models import ModifierTarget, Property
from world.seeds.default_rows.condition_building import by_condition, condition
from world.seeds.default_rows.specs import (
    PLACEHOLDER,
    ChangeSpec,
    DefaultSpec,
    Relation,
    RowSpec,
)

WARDEN, FULMINATION, AMBUSCADE = "warden-vow", "fulmination-vow", "ambuscade-vow"
CYNOSURE, SAGE, LIFEWARD, PATHFINDER = "cynosure-vow", "sage-vow", "lifeward-vow", "pathfinder-vow"
FRONT_LINE = "front-line-vow"

_SPECIALTIES = "Vow specialties"
_PERKS = "Vow perks"
_PICKS = "Vow picks"
_NEW_VOW = "Front-line vow"

_Fn = TechniqueFunction
_SELF, _ALLIES, _GROUP = (
    PerkBeneficiary.SELF,
    PerkBeneficiary.COVENANT_ALLIES,
    PerkBeneficiary.WHOLE_GROUP,
)
_POWER, _CHECK, _FLOOR = (
    PerkEffectKind.POWER_BONUS,
    PerkEffectKind.CHECK_BONUS,
    PerkEffectKind.TIER_FLOOR,
)
_ENEMY, _ALLY, _ONESELF = (
    ConditionTargetKind.ENEMY,
    ConditionTargetKind.ALLY,
    ConditionTargetKind.SELF,
)

#: The condition the Warden's level 20 pick puts on the ally it protects.
MARKING_WARD = f"{PLACEHOLDER} ward that marks its attacker"
_MARK, _HALO = "Signed", "Halo"


def by_vow(slug: str, column: str = "covenant_role") -> Relation:
    return Relation(column, CovenantRole, {"slug": slug})


# --------------------------------------------------------------------------- perks


@dataclass(frozen=True)
class _When:
    """A situation, with the settings it reads."""

    situation: Situation
    settings: Mapping[str, object] = field(default_factory=dict)
    #: The property a condition must carry, for the situations about one.
    carrying: str = ""

    @property
    def relations(self) -> list[Relation]:
        if not self.carrying:
            return []
        return [Relation("condition_property", Property, {"name": self.carrying})]


@dataclass(frozen=True)
class _Perk:
    """A vow's perk. ``says`` are the few words that name it and that its line announces."""

    vow: str
    says: str
    helps: PerkBeneficiary
    kind: PerkEffectKind
    when: _When
    magnitude: int = 10
    #: The result a roll cannot fall below, on a perk that sets one.
    floor: int | None = None
    #: A second step: its situation and the magnitude that takes the first one's place.
    then: tuple[Situation, int] | None = None

    @property
    def name(self) -> str:
        return f"{PLACEHOLDER} {self.says}"


def _perk(group: str, perk: _Perk, *extra: Relation) -> list[DefaultSpec]:
    """The perk, its situation and its second step. ``extra`` is the pick it belongs to."""
    lookup = {"covenant_role__slug": perk.vow, "name": perk.name}
    on = Relation("perk", VowSituationalPerk, lookup)
    where = {f"perk__{column}": value for column, value in lookup.items()}
    situation = perk.when.situation
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{perk.name} (perk)",
            model=VowSituationalPerk,
            lookup=lookup,
            fields={
                "name": perk.name,
                "beneficiary": perk.helps,
                "effect_kind": perk.kind,
                "magnitude_tenths": perk.magnitude,
                "announce_template": f"{PLACEHOLDER} {{holder}}: {perk.says}",
                **({} if perk.floor is None else {"floor_success_level": perk.floor}),
            },
            relations=(by_vow(perk.vow), *extra),
        ),
        RowSpec(
            group=group,
            label=f"{perk.name}: {situation.label}",
            model=VowSituationalPerkSituation,
            lookup={**where, "situation": situation},
            fields={"situation": situation, **perk.when.settings},
            relations=(on, *perk.when.relations),
        ),
    ]
    if perk.then is not None:
        second, magnitude = perk.then
        specs.append(
            RowSpec(
                group=group,
                label=f"{perk.name}: step 2, {second.label}, {magnitude}",
                model=VowSituationalPerkRung,
                lookup={**where, "rung_number": 2},
                fields={
                    "rung_number": 2,
                    "extra_situation": second,
                    "magnitude_tenths": magnitude,
                },
                relations=(on,),
            )
        )
    return specs


# ------------------------------------------------------------------- added effects


@dataclass(frozen=True)
class _Applies:
    condition: str
    to: ConditionTargetKind = _ENEMY
    severity: int = 1


@dataclass(frozen=True)
class _Effect:
    """What a vow adds to a cast of one function."""

    vow: str
    function: TechniqueFunction
    applies: _Applies | None = None
    #: Conditions the cast lifts from an ally.
    lifts: tuple[str, ...] = ()
    damage: tuple[str, ModifierSize] | None = None
    #: The substance of the one Gift whose casts count.
    substance: str = ""
    #: The situation the cast must be in, and what the row sets besides its defaults.
    settings: Mapping[str, object] = field(default_factory=dict)


#: Damage is only dealt in a fight.
_IN_FIGHT = {"cast_context": VowEffectContext.IN_COMBAT}


def _added_effect(group: str, made: _Effect, pick: Relation | None = None) -> list[DefaultSpec]:
    """The effect and the rows it carries. A pick carries one, so its name says which."""
    if pick is None:
        lookup = {
            "covenant_role__slug": made.vow,
            "function": made.function,
            "focus_pick": None,
        }
        name = f"{made.vow}, {made.function.label}"
    else:
        (pick_name,) = pick.lookup.values()
        lookup = {"focus_pick__name": pick_name, "function": made.function}
        name = f"{pick_name}, {made.function.label}"
    relations = [by_vow(made.vow)]
    if made.substance:
        relations.append(Relation("gift", Gift, {"substance__name": made.substance}))
    if pick is not None:
        relations.append(pick)
    on = Relation("effect", VowAddedEffect, lookup)
    where = {f"effect__{column}": value for column, value in lookup.items()}
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{name} (added effect)",
            model=VowAddedEffect,
            lookup=lookup,
            fields={"function": made.function, "beneficiary": _SELF, **made.settings},
            relations=tuple(relations),
        )
    ]
    if made.applies is not None:
        put = made.applies
        specs.append(
            RowSpec(
                group=group,
                label=f"{name}: applies {put.condition}",
                model=VowAddedEffectAppliedCondition,
                lookup={**where, "condition__name": put.condition, "target_kind": put.to},
                fields={"target_kind": put.to, "base_severity": put.severity},
                relations=(on, by_condition(put.condition)),
            )
        )
    specs += [
        RowSpec(
            group=group,
            label=f"{name}: removes {lifted}",
            model=VowAddedEffectRemovedCondition,
            lookup={**where, "condition__name": lifted, "target_kind": _ALLY},
            fields={"target_kind": _ALLY},
            relations=(on, by_condition(lifted)),
        )
        for lifted in made.lifts
    ]
    if made.damage is not None:
        kind, size = made.damage
        specs.append(
            RowSpec(
                group=group,
                label=f"{name}: {size.label} {kind} damage",
                model=VowAddedEffectDamageProfile,
                lookup={**where, "damage_type__name": kind},
                fields={"damage_size": size},
                relations=(on, Relation("damage_type", DamageType, {"name": kind})),
            )
        )
    return specs


# --------------------------------------------------------------------- specialties


def _specialty(group: str, vow: str, function: TechniqueFunction, tenths: int) -> RowSpec:
    return RowSpec(
        group=group,
        label=f"{vow}: {function.label} {tenths}",
        model=CovenantRoleTechniqueSpecialty,
        lookup={"covenant_role__slug": vow, "function": function},
        fields={"function": function, "multiplier_tenths": tenths},
        relations=(by_vow(vow),),
    )


#: By vow and function: the value a specialty holds, None where the vow has none, and the one
#: it takes.
_TENTHS = (
    (WARDEN, _Fn.DEFENSE_BUFF, 10, 15),
    (WARDEN, _Fn.BARRIER, None, 15),
    (FULMINATION, _Fn.PERCEPTION, 3, 13),
    (FULMINATION, _Fn.STRIKE, None, 15),
    (AMBUSCADE, _Fn.CONCEALMENT, 10, 13),
    (AMBUSCADE, _Fn.STRIKE, None, 15),
    (CYNOSURE, _Fn.CHARM, 10, 15),
    (CYNOSURE, _Fn.HOLD, None, 15),
    (CYNOSURE, _Fn.WEAKEN, None, 13),
    (SAGE, _Fn.PERCEPTION, 10, 15),
    (SAGE, _Fn.WEAKEN, 3, 13),
    (SAGE, _Fn.DAMAGE_BUFF_ALLY, None, 13),
    (LIFEWARD, _Fn.CLEANSE, 10, 15),
    (LIFEWARD, _Fn.BARRIER, 5, 13),
    (LIFEWARD, _Fn.MEND, None, 15),
    (PATHFINDER, _Fn.PERCEPTION, 10, 15),
    (PATHFINDER, _Fn.CONCEALMENT, 5, 13),
)


def _specialties() -> list[DefaultSpec]:
    specs: list[DefaultSpec] = []
    for vow, function, old, new in _TENTHS:
        if old is None:
            specs.append(_specialty(_SPECIALTIES, vow, function, new))
            continue
        specs.append(
            ChangeSpec(
                group=_SPECIALTIES,
                label=f"{vow}: {function.label}",
                model=CovenantRoleTechniqueSpecialty,
                lookup={"covenant_role__slug": vow, "function": function},
                old={"multiplier_tenths": old},
                new={"multiplier_tenths": new},
            )
        )
    specs += [
        ChangeSpec(
            group=_SPECIALTIES,
            label=f"{SAGE}: {says}",
            model=CovenantRole,
            lookup={"slug": SAGE},
            old={column: False},
            new={column: True},
        )
        for column, says in (
            ("reveals_weakness", "reveals a weakness"),
            ("enhances_assessment", "enhances an assessment"),
        )
    ]
    return specs


# ------------------------------------------------------------------- the new vow


def _front_line_vow() -> list[DefaultSpec]:
    vow = {"slug": FRONT_LINE}
    specs: list[DefaultSpec] = [
        RowSpec(
            group=_NEW_VOW,
            label="The front-line vow",
            model=CovenantRole,
            lookup=vow,
            fields={
                **vow,
                "name": f"{PLACEHOLDER} front-line vow",
                "covenant_type": CovenantType.DURANCE,
                "sword_weight": Decimal("0.700"),
                "shield_weight": Decimal("0.200"),
                "crown_weight": Decimal("0.100"),
                "speed_rank": 6,
            },
        ),
        _specialty(_NEW_VOW, FRONT_LINE, _Fn.STRIKE, 15),
        _specialty(_NEW_VOW, FRONT_LINE, _Fn.DAMAGE_BUFF_SELF, 13),
    ]
    for stat, bonus in (("strength", 2), ("stamina", 1)):
        target = {"name": stat, "category__name": STAT_CATEGORY_NAME}
        specs.append(
            RowSpec(
                group=_NEW_VOW,
                label=f"{FRONT_LINE}: {stat} {bonus:+} for each vow level",
                model=VowStatScaling,
                lookup={
                    "covenant_role__slug": FRONT_LINE,
                    **{f"modifier_target__{column}": value for column, value in target.items()},
                    "focus_pick": None,
                },
                fields={"bonus_per_level": bonus},
                relations=(by_vow(FRONT_LINE), Relation("modifier_target", ModifierTarget, target)),
            )
        )
    specs += _perk(
        _NEW_VOW,
        _Perk(
            FRONT_LINE,
            "hits harder in melee",
            _SELF,
            _POWER,
            _When(Situation.IN_MELEE),
            then=(Situation.ENEMY_HELD_BY_ALLY, 20),
        ),
    )
    specs += _perk(
        _NEW_VOW,
        _Perk(
            FRONT_LINE,
            "rolls better against a wounded enemy",
            _SELF,
            _CHECK,
            _When(Situation.TARGET_LOW_HEALTH, {"threshold_percent": 50}),
        ),
    )
    return specs


# --------------------------------------------------------------- perks of the kept vows

#: By vow and perk: the magnitude it holds and the one it takes.
_MAGNITUDES = (
    (FULMINATION, "The Payload", 20, 10),
    (AMBUSCADE, "Over Before It Begins", 40, 20),
    (AMBUSCADE, "From Inside the Smile", 30, 20),
    (AMBUSCADE, "The Finisher", 20, 10),
    (AMBUSCADE, "Backstab", 1, 10),
    (AMBUSCADE, "Opportunist's Strike", 1, 10),
)

_THEIRS = {"origin_side": SituationOriginSide.THEIRS}
_OURS = {"origin_side": SituationOriginSide.OURS}

_NEW_PERKS = (
    _Perk(
        WARDEN,
        "holds the line in melee",
        _SELF,
        _CHECK,
        _When(Situation.IN_MELEE),
        then=(Situation.SURROUNDED, 20),
    ),
    _Perk(
        WARDEN,
        "stands firm against a called wind-up",
        _SELF,
        _FLOOR,
        _When(Situation.ENEMY_WINDUP_CALLED_OUT),
        magnitude=0,
        floor=1,
    ),
    _Perk(
        FULMINATION,
        "allies hit a marked target harder",
        _ALLIES,
        _POWER,
        _When(Situation.TARGET_IS_MARKED_BY_ALLY),
    ),
    _Perk(
        CYNOSURE,
        "everyone hits harder after a parley",
        _GROUP,
        _POWER,
        _When(Situation.COMBAT_OPENED_FROM_PARLEY, _OURS),
    ),
    _Perk(
        SAGE,
        "allies hit a marked target harder",
        _ALLIES,
        _POWER,
        _When(Situation.TARGET_IS_MARKED_BY_ALLY),
    ),
    _Perk(
        LIFEWARD,
        "allies rally in an ambush",
        _ALLIES,
        _CHECK,
        _When(Situation.AMBUSH_UNDERWAY, _THEIRS),
    ),
)

_NEW_EFFECTS = (
    _Effect(
        WARDEN,
        _Fn.DEFENSE_BUFF,
        applies=_Applies(_HALO, _ONESELF),
        settings={**_IN_FIGHT, "frequency": VowEffectFrequency.ONCE_PER_ROUND},
    ),
    _Effect(
        CYNOSURE,
        _Fn.WEAKEN,
        damage=("Psychic", ModifierSize.SLIGHT),
        settings={**_IN_FIGHT, "damage_tenths": 1},
    ),
)


def _kept_vow_perks() -> list[DefaultSpec]:
    group = _PERKS
    specs: list[DefaultSpec] = [
        ChangeSpec(
            group=group,
            label=f"{perk}: magnitude",
            model=VowSituationalPerk,
            lookup={"covenant_role__slug": vow, "name": perk},
            old={"magnitude_tenths": old},
            new={"magnitude_tenths": new},
        )
        for vow, perk, old, new in _MAGNITUDES
    ]
    held = {"covenant_role__slug": AMBUSCADE, "name": "Opportunist's Strike"}
    specs += [
        ChangeSpec(
            group=group,
            label="The Payload: step 2",
            model=VowSituationalPerkRung,
            lookup={
                "perk__covenant_role__slug": FULMINATION,
                "perk__name": "The Payload",
                "rung_number": 2,
            },
            old={"extra_situation": Situation.TARGET_FOCUSED_ELSEWHERE, "magnitude_tenths": 20},
            # Ranged damage is much stronger when someone protects the shooter. "Shielded by
            # Ally" would ask whether the target is shielded, and an enemy never is.
            new={"extra_situation": Situation.ALLY_INTERCEPTED_FOR_ME, "magnitude_tenths": 30},
        ),
        ChangeSpec(
            group=group,
            label="Every Eye Finds Me: who it helps",
            model=VowSituationalPerk,
            lookup={"covenant_role__slug": CYNOSURE, "name": "Every Eye Finds Me"},
            old={"beneficiary": _SELF},
            new={"beneficiary": _GROUP},
        ),
        # Its line says an ally holds the target, and with no situation it counted on every
        # check its holder made.
        RowSpec(
            group=group,
            label="Opportunist's Strike: only while an ally holds the enemy",
            model=VowSituationalPerkSituation,
            lookup={
                **{f"perk__{column}": value for column, value in held.items()},
                "situation": Situation.ENEMY_HELD_BY_ALLY,
            },
            fields={"situation": Situation.ENEMY_HELD_BY_ALLY},
            relations=(Relation("perk", VowSituationalPerk, held),),
        ),
    ]
    for perk in _NEW_PERKS:
        specs += _perk(group, perk)
    for made in _NEW_EFFECTS:
        specs += _added_effect(group, made)
    return specs


# ------------------------------------------------------------------------- picks


@dataclass(frozen=True)
class _Pick:
    """A choice on a vow's thread, the limit that lowers its price, and the one row it
    carries. ``says`` are the few words that name an effect; a perk has its own."""

    level: int
    carries: _Perk | _Effect
    says: str = ""
    limit: tuple[FocusPickLimitKind, int] | None = None

    @property
    def name(self) -> str:
        made = self.carries
        says = made.says if isinstance(made, _Perk) else self.says
        return f"{PLACEHOLDER} {made.vow.removesuffix('-vow')} {says}"


_TARGET, _TIMING, _EXPOSURE = (
    FocusPickLimitKind.TARGET,
    FocusPickLimitKind.TIMING,
    FocusPickLimitKind.EXPOSURE,
)
#: A limit on whom the pick works against that is often met, in tenths, and two that are
#: sometimes met.
_COMMON_TARGET, _UNCOMMON_TARGET, _UNCOMMON_TIMING = (_TARGET, 6), (_TARGET, 5), (_TIMING, 5)
#: Two enemies in agony near the holder.
_CARNAGE = _When(
    Situation.ENEMIES_WITH_CONDITION_PROPERTY_NEARBY, {"count_threshold": 2}, "in agony"
)
_GROWS = {"severity_tenths": 1}

_VOW_PICKS = (
    _Pick(10, _Perk(WARDEN, "hits harder in melee", _SELF, _POWER, _When(Situation.IN_MELEE))),
    _Pick(
        10,
        _Perk(
            WARDEN,
            "steadies surrounded allies",
            _ALLIES,
            _FLOOR,
            _When(Situation.SURROUNDED),
            magnitude=0,
            floor=0,
        ),
        limit=(_EXPOSURE, 2),
    ),
    _Pick(
        20,
        _Effect(WARDEN, _Fn.BARRIER, applies=_Applies(MARKING_WARD, _ALLY)),
        "barrier marks its attacker",
        _UNCOMMON_TARGET,
    ),
    _Pick(
        10,
        _Effect(
            FULMINATION,
            _Fn.STRIKE,
            applies=_Applies("Shocked"),
            damage=("Lightning", ModifierSize.MINOR),
            substance="lightning",
            settings={**_IN_FIGHT, **_GROWS, "damage_tenths": 2},
        ),
        "lightning strike shocks",
    ),
    _Pick(
        10,
        _Effect(
            FULMINATION,
            _Fn.STRIKE,
            applies=_Applies("Bleeding"),
            substance="blood",
            settings=_GROWS,
        ),
        "blood strike bleeds",
    ),
    _Pick(
        30,
        _Effect(
            FULMINATION,
            _Fn.STRIKE,
            applies=_Applies("Cowed", severity=2),
            settings={"situation": Situation.ENEMY_HELD_BY_ALLY},
        ),
        "strike cows a held enemy",
        _UNCOMMON_TARGET,
    ),
    _Pick(
        10,
        _Effect(AMBUSCADE, _Fn.STRIKE, applies=_Applies("Bleeding"), settings=_GROWS),
        "strike bleeds",
    ),
    _Pick(
        10,
        _Effect(
            AMBUSCADE,
            _Fn.STRIKE,
            applies=_Applies("Frightened", severity=2),
            settings={"situation": Situation.AMBUSH_UNDERWAY, **_OURS},
        ),
        "strike frightens from ambush",
        _UNCOMMON_TIMING,
    ),
    _Pick(
        20,
        _Perk(
            AMBUSCADE,
            "allies hit a swayed target harder",
            _ALLIES,
            _POWER,
            _When(Situation.TARGET_SWAYED_BY_ALLY),
        ),
        limit=_UNCOMMON_TARGET,
    ),
    _Pick(
        30,
        _Perk(
            AMBUSCADE,
            "finishes a wounded target",
            _SELF,
            _POWER,
            _When(Situation.TARGET_LOW_HEALTH, {"threshold_percent": 25}),
            magnitude=30,
        ),
        limit=_UNCOMMON_TARGET,
    ),
    _Pick(
        10,
        _Perk(FRONT_LINE, "grows with enemies in agony", _SELF, _POWER, _CARNAGE),
        limit=_COMMON_TARGET,
    ),
    _Pick(
        10,
        _Effect(CYNOSURE, _Fn.WEAKEN, applies=_Applies("Despair"), settings=_GROWS),
        "weakening brings despair",
    ),
    _Pick(
        10,
        _Effect(CYNOSURE, _Fn.HOLD, applies=_Applies("Cowed"), settings={"duration_tenths": 1}),
        "hold lasts and cows",
    ),
    _Pick(
        20,
        _Effect(
            CYNOSURE,
            _Fn.HOLD,
            applies=_Applies("Betrayed", severity=2),
            settings={"situation": Situation.TARGET_SWAYED_BY_ALLY},
        ),
        "hold betrays a swayed target",
        _UNCOMMON_TARGET,
    ),
    _Pick(
        30,
        _Effect(
            CYNOSURE,
            _Fn.CHARM,
            applies=_Applies("Doubt", severity=2),
            # Not "outside a fight": a charm on someone unwilling opens one.
            settings={"situation": Situation.COMBAT_OPENED_FROM_PARLEY},
        ),
        "charm after a parley plants doubt",
        _UNCOMMON_TIMING,
    ),
    _Pick(
        10,
        _Effect(SAGE, _Fn.PERCEPTION, applies=_Applies("Craving"), settings=_GROWS),
        "perception brings craving",
    ),
    _Pick(
        10,
        _Effect(SAGE, _Fn.PERCEPTION, applies=_Applies("Exposed"), settings=_GROWS),
        "perception exposes",
    ),
    _Pick(
        30,
        _Perk(
            SAGE,
            "allies hit a tempted target harder",
            _ALLIES,
            _POWER,
            _When(Situation.TARGET_HAS_CONDITION_PROPERTY, carrying="tempted"),
            magnitude=20,
        ),
        limit=_UNCOMMON_TARGET,
    ),
    _Pick(
        10,
        _Effect(LIFEWARD, _Fn.MEND, lifts=("Frightened", "Charmed", "Immobilized", "Slowed")),
        "mending frees an ally",
    ),
    _Pick(
        20,
        _Effect(LIFEWARD, _Fn.BARRIER, applies=_Applies(_HALO, _ALLY)),
        "barrier crowns an ally",
        _UNCOMMON_TARGET,
    ),
    _Pick(
        20,
        _Perk(LIFEWARD, "grows with enemies in agony", _SELF, _POWER, _CARNAGE, magnitude=20),
        limit=_COMMON_TARGET,
    ),
)


def _pick(group: str, pick: _Pick) -> list[DefaultSpec]:
    """The pick, its limit, and the perk or effect only its buyers get."""
    lookup = {"name": pick.name}
    belongs = Relation("focus_pick", VowFocusPick, lookup)
    specs: list[DefaultSpec] = [
        RowSpec(
            group=group,
            label=f"{pick.name} (pick, thread level {pick.level})",
            model=VowFocusPick,
            lookup=lookup,
            fields={
                **lookup,
                "target_kind": TargetKind.COVENANT_ROLE,
                "min_thread_level": pick.level,
                "value": 4,
            },
            relations=(by_vow(pick.carries.vow, "target_covenant_role"),),
        )
    ]
    if pick.limit is not None:
        kind, amount = pick.limit
        column = "reduction" if kind is _EXPOSURE else "frequency_tenths"
        specs.append(
            RowSpec(
                group=group,
                label=f"{pick.name}: {kind.label} limit, {amount}",
                model=ThreadPerkLimit,
                lookup={"perk__name": pick.name, "kind": kind},
                fields={"kind": kind, column: amount},
                relations=(Relation("perk", VowFocusPick, lookup),),
            )
        )
    if isinstance(pick.carries, _Perk):
        return [*specs, *_perk(group, pick.carries, belongs)]
    return [*specs, *_added_effect(group, pick.carries, belongs)]


def _picks() -> list[DefaultSpec]:
    ward = condition(
        _PICKS,
        MARKING_WARD,
        "Reactive",
        is_negative=False,
        relations=(Relation("retaliation_condition", ConditionTemplate, {"name": _MARK}),),
    )
    return [ward, *(spec for pick in _VOW_PICKS for spec in _pick(_PICKS, pick))]


def vow_rows() -> list[DefaultSpec]:
    """Every write about vows. The new vow comes first, because one of the picks is on it."""
    return [*_front_line_vow(), *_specialties(), *_kept_vow_perks(), *_picks()]
