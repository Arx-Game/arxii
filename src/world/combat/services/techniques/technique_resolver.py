"""CombatTechniqueResolver: resolves a technique cast inside combat."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING

from world.checks.constants import CRITICAL_SUCCESS_TIER_MIN_LEVEL, ModifierSourceKind
from world.checks.levels import levels_to_points
from world.checks.services import level_opposition, own_level_points
from world.checks.types import ModifierContribution
from world.combat import services as _svc
from world.combat.constants import (
    LANCE_UNMOUNTED_PENALTY,
    CombatAllegiance,
    CombatManeuver,
    OpponentStatus,
    wind_penalty,
)
from world.combat.models import (
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    SpectacleConfig,
)
from world.combat.morale import (
    apply_morale_damage,
    mindless_share,
    morale_state_for,
    tier_morale_map,
)
from world.combat.services.damage.soak import target_soak_of
from world.combat.services.damage_level import (
    DamageGatherer,
    DamageLevel,
    DamagePart,
    ImpactResult,
    ImpactRoll,
    fire_crit_pool,
    hit_toughness,
    resistance_shift_levels,
    resolve_impact,
    roll_impact,
    toughness_level,
)
from world.combat.services.defenselessness import landed_without_roll, needs_no_attack_roll
from world.combat.services.equipment.equipped_weapon import (
    _equipped_weapon_archetype,
    _select_equipped_weapon,
    _wear_equipped_weapon,
    effective_weapon_profile,
    splits_weapon_part,
    weapon_damage_bonus_points,
)
from world.combat.services.techniques.technique_targets import (
    _resolve_condition_target,
    _resolve_enemy_condition_targets,
    _resolve_primary_target_sheet,
    aoe_opponent_candidates,
    opponents_in_reach,
)
from world.combat.types import CombatTechniqueResolution, OpponentDamageResult, SpectacleShift
from world.conditions.constants import Allegiance
from world.conditions.services import spend_contributing_conditions
from world.fatigue.services import get_fatigue_penalty
from world.mechanics.constants import EffectKind as MechanicsEffectKind, ManeuverEffectKey
from world.mechanics.derived_amounts import DerivedInputs
from world.mechanics.effect_targets import (
    TechniqueConditionBonus,
    effect_levels,
    effect_modifier_total,
    opponent_facts,
    opponent_targets_exist,
    technique_effect_context,
    technique_effect_targets,
    technique_effect_total,
)
from world.mechanics.level_terms import LevelTermContext, holder_level_of
from world.mechanics.maneuver_effects import get_maneuver_effect
from world.mechanics.types import OpponentFacts
from world.progression.services.skill_development import get_character_path_level

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from evennia.objects.models import ObjectDB

    from typeclasses.characters import Character
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.types import CheckResult, ExtraTraitTerm, ModifierBreakdown
    from world.combat.types import StrikeWeapon, WeaponContribution
    from world.conditions.models import DamageType
    from world.conditions.types import (
        AppliedConditionResult,
        CastApplied,
        RemovedConditionResult,
    )
    from world.covenants.perks.context import SituationContext
    from world.covenants.style_fit import StyleFit
    from world.covenants.types import FiredVowEffect
    from world.items.models import ItemInstance
    from world.magic.models import Resonance, Technique, Thread
    from world.magic.models.techniques import AbstractDamageProfile
    from world.magic.services.healing import CastRoll
    from world.magic.types.power_ledger import PowerLedger
    from world.mechanics.models import ModifierTarget
    from world.mechanics.types import TechniqueEffectContext
    from world.quirks.types import OpenedCheckContext
    from world.vitals.models import Wound

    PerformCheckFn = Callable[..., CheckResult]


def _charge_effect(
    sheet: CharacterSheet,
    key: str,
    *,
    lance: bool,
    kind_wide: bool = True,
    inputs: DerivedInputs | None = None,
) -> int:
    """A charge's to-hit or damage for ``sheet`` (#4783): the catalog base, doubled by a
    lance, plus every modifier on top, floored at 0 once. A lance doubles only the base; a
    +3 stays +3 and a -8 stays -8. ``inputs`` carries the soak of the opponent the damage
    lands on (#4892).

    ``kind_wide=False`` leaves out the modifiers that name only the kind of effect: for
    Charge damage those already reach the hit through the technique's own damage (#4822),
    so counting them here too would add them twice."""
    modifiers = effect_modifier_total(sheet, key, kind_wide=kind_wide, inputs=inputs)
    if key == ManeuverEffectKey.CHARGE_TO_HIT:
        # A sized to-hit is a share of a level, read as points at the holder's level width
        # (#5424); the lance doubles the share, as it doubles a flat base.
        levels = effect_levels(sheet, key, lance=lance)
        if levels is not None:
            points = levels_to_points(levels, holder_level=holder_level_of(sheet))
            return max(0, points + modifiers)
    if key == ManeuverEffectKey.CHARGE_DAMAGE and effect_levels(sheet, key) is not None:
        # A sized Charge damage is a damage level term (``charge_level_terms``), so its flat
        # base is not added to the budget as well; its modifiers still are.
        return max(0, modifiers)
    base = get_maneuver_effect(key).base_value
    return max(0, (base * 2 if lance else base) + modifiers)


def _amplified(amount: int, percent: int) -> int:
    """``amount`` scaled by ``percent`` / 100 as a whole number, halves rounding up (#4154).

    100 leaves the amount as it is, so a cast that is not amplified takes no detour.
    """
    return (amount * percent + 50) // 100


def _is_technique_scoped(target: ModifierTarget) -> bool:
    """Whether a damage target narrows to a cast by its technique, gift, function,
    resonance or damage type, rather than naming only the kind of effect."""
    return bool(
        target.scope_technique_id
        or target.scope_gift_id
        or target.scope_technique_function
        or target.scope_resonance_id
        or target.scope_damage_type_id
    )


@dataclass(frozen=True)
class TechniqueDamageBonus:
    """The caster's modifiers on one cast's damage, by resolved damage type (#4822).

    Built once per cast by ``for_cast``. ``for_type`` answers "what do the matching modifiers
    add to a hit of this resolved damage type", worked out once per distinct type and reused
    by every later profile and opponent of the cast. ``none`` is a bonus of 0 for a caller
    with no modifiers to read.
    """

    sheet: CharacterSheet | None
    context: TechniqueEffectContext | None
    targets: list[ModifierTarget]
    totals: dict[tuple[int | None, int | None, int], int] = field(default_factory=dict)
    facts: dict[int | None, OpponentFacts] = field(default_factory=dict)
    # Whether any damage target is narrowed by the opponent (#4823), worked out once per cast.
    narrowed: bool = False

    @classmethod
    def none(cls) -> TechniqueDamageBonus:
        return cls(sheet=None, context=None, targets=[])

    @classmethod
    def for_cast(
        cls,
        sheet: CharacterSheet,
        technique: Technique,
        *,
        technique_scoped_only: bool = False,
        cast_resonance: Resonance | None = None,
    ) -> TechniqueDamageBonus:
        """The bonus for ``sheet`` casting ``technique``; with no damage-kind modifier
        target in the game there is nothing to match, so no context is built.

        ``technique_scoped_only`` leaves out the targets that name only the kind "damage"
        (#5026): an enchanted Strike's typed part counts only modifiers scoped to the
        technique, its gift, function, resonance or damage type, because a kind-wide damage
        modifier already reaches the Strike through "Strike: base damage".

        ``cast_resonance`` is the resonance the cast is worked in (#5231).
        """
        targets = technique_effect_targets(MechanicsEffectKind.DAMAGE)
        if technique_scoped_only:
            targets = [target for target in targets if _is_technique_scoped(target)]
        if not targets:
            return cls.none()
        return cls(
            sheet=sheet,
            context=technique_effect_context(sheet, technique, cast_resonance=cast_resonance),
            targets=targets,
            narrowed=opponent_targets_exist(targets),
        )

    def read_opponent(
        self,
        opponent: ObjectDB | None,  # noqa: OBJECTDB_PARAM - an opponent may have no object
    ) -> OpponentFacts:
        """What ``opponent`` carries (#4823), read once per opponent per cast and only when
        a damage target is narrowed by it. Call before an opponent's first profile lands, so a
        condition one profile consumes still counts for the rest of the same hit."""
        key = opponent.pk if opponent is not None else None
        if key not in self.facts:
            self.facts[key] = opponent_facts(opponent) if self.narrowed else OpponentFacts()
        return self.facts[key]

    def for_type(
        self,
        damage_type_id: int | None,
        opponent: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM - an opponent may have no object
        target_soak: int = 0,
    ) -> int:
        """The unclamped bonus on a hit of resolved damage type ``damage_type_id`` against
        ``opponent``, whose soak is ``target_soak`` (#4892), worked out once per distinct
        type and soak, or per (type, opponent) pair when a damage target is narrowed by the
        opponent."""
        context = self.context
        if context is None:
            return 0
        # Without an opponent scope every opponent with the same soak gets the same answer.
        opponent_key = opponent.pk if self.narrowed and opponent is not None else None
        key = (damage_type_id, opponent_key, target_soak)
        if key not in self.totals:
            hit = context.landing_on(self.read_opponent(opponent), damage_type_id)
            self.totals[key] = technique_effect_total(
                self.sheet, hit, self.targets, DerivedInputs(target_soak=target_soak)
            )
        return self.totals[key]


# ---------------------------------------------------------------------------
# CombatTechniqueResolver - Damage and condition resolution for combat techniques
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ProfilePart:
    """One damage profile's part of a cast: its amount, its damage type, and how much larger it
    was before the target's toughness mitigated it (``ImpactResult.unmitigated_ratio``)."""

    amount: int
    damage_type: DamageType | None
    mitigation_ratio: Decimal = Decimal(1)


@dataclass(frozen=True)
class PartPlan:
    """One damage part of a hit before its level is read (#5424): the profile whose controls
    it carries, the damage type it meets the toughness of, and what it adds on its own.
    ``DamageGatherer.levels`` joins the plans of a hit, so the parts share one level."""

    profile: AbstractDamageProfile
    damage_type: DamageType | None
    part: DamagePart


@dataclass(frozen=True)
class OffenseInputs:
    """What one cast's attack roll adds, gathered once and rolled against any target (#5424)."""

    breakdown: ModifierBreakdown
    extra_modifiers: int
    offense_traits: tuple[ExtraTraitTerm, ...]
    style_fit: StyleFit
    situation_ctx: SituationContext
    penalty: int
    stat_override: str | int | None
    # #5381: the points a tagged like or struggle moves the difficulty, and the tiers a
    # spent reverie lifts the result. Both 0 with no check context.
    difficulty_shift: int = 0
    outcome_lift: int = 0

    def with_extra_roll_terms(
        self, extra_modifiers: int, extra_traits: tuple[ExtraTraitTerm, ...]
    ) -> OffenseInputs:
        """These inputs with more flat points and more skill terms added to the roll."""
        return OffenseInputs(
            breakdown=self.breakdown,
            extra_modifiers=self.extra_modifiers + extra_modifiers,
            offense_traits=self.offense_traits + extra_traits,
            style_fit=self.style_fit,
            situation_ctx=self.situation_ctx,
            penalty=self.penalty,
            stat_override=self.stat_override,
            difficulty_shift=self.difficulty_shift,
            outcome_lift=self.outcome_lift,
        )


@dataclass(frozen=True)
class CombatTechniqueResolver:
    """Resolves the inner step of a combat-cast technique. Single class
    handles both damage and condition application; behavior differences
    live in technique-authored data (base_power, TechniqueAppliedCondition rows).
    """

    participant: CombatParticipant
    action: CombatRoundAction
    pull_flat_bonus: int
    fatigue_category: str
    offense_check_type: CheckType
    offense_check_fn: PerformCheckFn | None
    # Skill terms the cast adds to the offense roll (the technique skill, #4450).
    offense_extra_traits: tuple[ExtraTraitTerm, ...] = ()
    # A basic Strike's chosen weapon (#4858). Set, the roll reads this weapon (bare hands
    # when its item is None) instead of the strongest one equipped.
    strike_weapon: StrikeWeapon | None = None
    # The attacker's combat style on this roll (#4884). None: worked out from the weapon
    # the roll is made with; a Strike passes the fit it already read for its record.
    style_fit: StyleFit | None = None
    # Labelled lines a Strike adds to its hit roll (#5026): what a technique cast into it
    # adds to hit, set by the technique roll. Nothing else adds them.
    extra_hit_contributions: tuple[ModifierContribution, ...] = ()
    # The hit roll of an enchanted Strike (#5092): its technique roll is the attack's
    # attack roll for a perk's "Applies to", so this roll takes none (counted once).
    enchanted_hit: bool = False
    # The one resonance the cast is worked in (#5231), so a resonance-scoped damage or
    # condition modifier matches only it. None: the cast is not worked in a resonance.
    cast_resonance: Resonance | None = None
    # The player's check context for this action, opened by the caller (#5381): the goal,
    # like or struggle the roll is about and a spent reverie. None: the roll has none.
    check_context: OpenedCheckContext | None = None

    def _roll_check(self) -> CheckResult:
        """Roll the offense check with effort + pull-bonus modifiers."""
        return self.roll_check_with_breakdown()[0]

    def _check_context_terms(self) -> tuple[int, int, int]:
        """What the player's check context adds to the offense roll (#5381).

        The goal's bonus in points, the points a tagged like or struggle moves the
        difficulty, and the tiers a spent reverie lifts the result. All 0 with no context.
        """
        opened = self.check_context
        if opened is None:
            return 0, 0, 0
        return opened.extra_modifiers, opened.difficulty_shift, opened.outcome_lift

    def _weapon_archetype(self, character: Character) -> str | None:
        """The gear kind this roll is made with: the Strike's chosen weapon, else the
        strongest equipped weapon's."""
        if self.strike_weapon is not None:
            return self.strike_weapon.gear_archetype
        return _equipped_weapon_archetype(character)

    def _attack_style_fit(self, character: Character) -> StyleFit:
        """The attacker's style on this roll: the one passed in, else read for the weapon."""
        if self.style_fit is not None:
            return self.style_fit
        from world.covenants.style_fit import style_fit_for_attack  # noqa: PLC0415

        return style_fit_for_attack(character, self._weapon_archetype(character))

    def _stat_override(self, character: Character, fit: StyleFit) -> str | int | None:
        """The stat the roll uses in place of the check's default.

        A Strike hits with its style's hit stat, lapsed or not (#4884), else its weapon's
        stat. A technique keeps its weapon stat: the style adds its skill only (owner
        ruling, 2026-11-01).
        """
        from world.combat.stat_mapping import (  # noqa: PLC0415
            weapon_stat_for,
            weapon_stat_override,
        )

        if self.strike_weapon is not None:
            hit_stat = fit.hit_stat_name
            if hit_stat is not None:
                return hit_stat
            from world.items.constants import GearArchetype  # noqa: PLC0415

            # A throw rolls a thrown weapon's stat unless the weapon's class sets one (#5026).
            return weapon_stat_for(
                self.strike_weapon.item_instance,
                GearArchetype.THROWN if self.strike_weapon.thrown else None,
            )
        return weapon_stat_override(character)

    def _roll_kind(self) -> str:
        """What kind of roll this offense roll is, for a perk's "Applies to" (#5092).

        An attack on an opponent (``is_attack_on_opponent``: a Strike, a technique cast
        at an opponent, a joust pass) is an attack roll, once per attack: an enchanted
        Strike's hit roll is not, because its technique roll (``EnchantedStrikeCast``)
        already took the attack-roll perks.
        """
        from world.combat.services.techniques.intensity import (  # noqa: PLC0415
            is_attack_on_opponent,
        )
        from world.covenants.perks.constants import PerkRollKind  # noqa: PLC0415

        if not self.enchanted_hit and is_attack_on_opponent(self.action):
            return PerkRollKind.ATTACK
        return PerkRollKind.ANY

    def roll_check_with_breakdown(self) -> tuple[CheckResult, ModifierBreakdown]:
        """Roll the offense check; return it and the modifiers it was rolled with.

        The attack roll against the focused opponent. Its modifiers are gathered once
        (``_offense_inputs``); a cast at several targets rolls each of the others against
        the same gathered inputs (``_attack_rolls``) and spends nothing twice.
        """
        result, inputs = self.attack_with_inputs()
        return result, inputs.breakdown

    def attack_with_inputs(self) -> tuple[CheckResult, OffenseInputs]:
        """The attack roll against the focused opponent, with the inputs it was rolled with.

        What a Strike reads to roll its impact with the same stat and skill terms. The
        conditions the roll's modifiers spent are spent here, once.
        """
        inputs = self._offense_inputs()
        target = self.action.focused_opponent_target
        result = self._roll_against(inputs, target)
        if not self._skips_attack_roll(target):
            spend_contributing_conditions(inputs.breakdown)
        return result, inputs

    def _offense_inputs(self) -> OffenseInputs:
        """Everything the attack roll adds, gathered once: its modifiers, skill terms, the
        style, the situation and the fatigue penalty. No roll is made here."""
        penalty = get_fatigue_penalty(
            self.participant.character_sheet,
            self.fatigue_category,
        )

        # Route the combat-pull flat bonus through the shared modifier seam so
        # the combat check honors condition + rollmod sources (the #851
        # individualization lever) and the recorded ModifierBreakdown is exhaustive:
        # every point that shifts the roll is a labeled contribution, so the
        # provenance UI can attribute it.  breakdown.extra_modifiers_total alone is the
        # roll shift from outside perform_check (CAPABILITY points are in the breakdown
        # for provenance but perform_check adds them itself, #4453) — no out-of-band
        # additive the breakdown can't see.
        # Effort is NOT folded in here (#3066) — it is threaded straight into
        # check_fn's own effort_level parameter below, which applies the exact
        # same EFFORT_CHECK_MODIFIER internally (perform_check._compute_check_breakdown)
        # AND is perform_check's own signal for check-based development-point
        # accrual (#3039). Folding it into extra_contributions here as well would
        # double-count the roll bonus.
        extra_contributions: list[ModifierContribution] = list(self.extra_hit_contributions)
        if self.pull_flat_bonus:
            extra_contributions.append(
                ModifierContribution(
                    source_kind=ModifierSourceKind.PULL,
                    source_label="Combat pull",
                    value=self.pull_flat_bonus,
                )
            )
        # Bond combat bonus (#2021): relationship co-combatant passive.
        from world.relationships.services import bond_combat_bonus  # noqa: PLC0415

        extra_contributions.extend(
            bond_combat_bonus(
                self.participant.character_sheet,
                self.participant.encounter,
            )
        )

        # Mounted-combat bonuses/penalties (#1843), composed at the same seam
        # as every other check contribution — provenance stays exhaustive.
        from world.items.constants import GearArchetype  # noqa: PLC0415

        character = self.participant.character_sheet.character
        weapon_archetype = self._weapon_archetype(character)

        # Intensity adds to hit (#4858): misses build it, and it counts on every attack.
        from world.combat.services.techniques.intensity import (  # noqa: PLC0415
            intensity_to_hit_contribution,
        )

        intensity_contribution = intensity_to_hit_contribution(self.participant, self.action)
        if intensity_contribution is not None:
            extra_contributions.append(intensity_contribution)

        if self.action.maneuver == CombatManeuver.CHARGE:
            charge_bonus = _charge_effect(
                self.participant.character_sheet,
                ManeuverEffectKey.CHARGE_TO_HIT,
                lance=weapon_archetype == GearArchetype.LANCE,
            )
            extra_contributions.append(
                ModifierContribution(
                    source_kind=ModifierSourceKind.CHARACTER,
                    source_label="Charge",
                    value=charge_bonus,
                )
            )

        if weapon_archetype == GearArchetype.LANCE:
            from world.companions.mount_content import MOUNTED_CONDITION_NAME  # noqa: PLC0415
            from world.conditions.models import ConditionTemplate  # noqa: PLC0415
            from world.conditions.services import has_condition  # noqa: PLC0415

            mounted_template = ConditionTemplate.get_by_name(MOUNTED_CONDITION_NAME)
            if not has_condition(character, mounted_template):
                extra_contributions.append(
                    ModifierContribution(
                        source_kind=ModifierSourceKind.CHARACTER,
                        source_label="Unmounted Lance",
                        value=own_level_points(
                            LANCE_UNMOUNTED_PENALTY, get_character_path_level(character)
                        ),
                    )
                )

        # Wind-as-mechanic (#1555): a banded SCENE penalty on missile attacks
        # only. Guarded cheaply — skip the felt_exposure room lookup entirely
        # for melee/lance attacks, which stay untouched.
        if (
            weapon_archetype in (GearArchetype.RANGED, GearArchetype.THROWN)
            and self.participant.encounter.room is not None
        ):
            from world.locations.constants import StatKey  # noqa: PLC0415
            from world.locations.services import felt_exposure  # noqa: PLC0415

            wind_mod = wind_penalty(
                felt_exposure(self.participant.encounter.room, stat_key=StatKey.WIND)
            )
            if wind_mod:
                extra_contributions.append(
                    ModifierContribution(
                        source_kind=ModifierSourceKind.SCENE,
                        source_label="Wind",
                        value=own_level_points(wind_mod, get_character_path_level(character)),
                    )
                )

        # #5018: a surroundings restriction the room fails is one named SCENE penalty.
        from world.magic.services.surroundings import (  # noqa: PLC0415
            surroundings_contributions,
        )

        extra_contributions.extend(
            surroundings_contributions(character, self.action.focused_action)
        )

        # The style skill (#4884) joins the cast's own skill terms while the character
        # fights the style's way: the weapon and every held vow on the style.
        style_fit = self._attack_style_fit(character)
        offense_traits = (
            *self.offense_extra_traits,
            *style_fit.extra_traits(self.offense_check_type, counted=self.offense_extra_traits),
        )
        breakdown = _svc.collect_check_modifiers(
            self.participant.character_sheet,
            self.offense_check_type,
            scene=self.participant.encounter.scene,
            extra_contributions=extra_contributions,
            extra_traits=offense_traits,
        )
        # A strained compulsion resist (#4802) lands its penalty on this roll.
        from world.combat.compulsion import attack_compulsion_penalty  # noqa: PLC0415

        # #5381: the goal's bonus, the tag's difficulty step and the reverie's lift.
        context_bonus, context_difficulty, context_lift = self._check_context_terms()
        extra_modifiers = (
            breakdown.extra_modifiers_total - attack_compulsion_penalty(self.action) + context_bonus
        )

        # #2536 Task 5: thread the live round context so CHECK_BONUS situational
        # perks can fire on the technique's own offense check — the check-side
        # sibling of resolve_combat_technique's POWER_BONUS threading above.
        # holder/subject are both the checking character's own sheet (perform_check
        # only reads .resolution/.target off this); target mirrors the cast's
        # POWER_BONUS target resolution (_resolve_primary_target_sheet) so the same
        # target-keyed situations are reachable for CHECK_BONUS perks too.
        from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
        from world.covenants.perks.context import SituationContext  # noqa: PLC0415

        situation_ctx = SituationContext(
            holder=self.participant.character_sheet,
            subject=self.participant.character_sheet,
            target=_resolve_primary_target_sheet(self.action),
            resolution=CombatRoundContext(self.participant),
            roll_kind=self._roll_kind(),
        )
        return OffenseInputs(
            breakdown=breakdown,
            extra_modifiers=extra_modifiers,
            offense_traits=tuple(offense_traits),
            style_fit=style_fit,
            situation_ctx=situation_ctx,
            penalty=penalty,
            stat_override=self._stat_override(character, style_fit),
            difficulty_shift=context_difficulty,
            outcome_lift=context_lift,
        )

    def _is_ranged(self) -> bool:
        """Whether this attack reaches anywhere in the room: a bow or a thrown weapon, or a
        technique whose reach is any position."""
        from world.combat.services.declarations.strike import RANGED_ARCHETYPES  # noqa: PLC0415
        from world.magic.constants import TechniqueReach  # noqa: PLC0415

        if self.strike_weapon is not None:
            return self.strike_weapon.gear_archetype in RANGED_ARCHETYPES
        technique = self.action.focused_action
        return technique is not None and technique.reach == TechniqueReach.ANY

    def _is_area(self) -> bool:
        """Whether this cast is an area strike, which a resistance profile may be weak or
        strong against (#5350)."""
        from actions.constants import ActionTargetType  # noqa: PLC0415

        technique = self.action.focused_action
        return technique is not None and technique.target_type == ActionTargetType.AREA

    def _skips_attack_roll(self, target: CombatOpponent | None) -> bool:
        """Whether the attack at ``target`` needs no roll (#5350).

        True for a target that cannot defend itself, which lands as a critical hit, and for a
        ranged blow at the attacker's own position, which lands as an ordinary hit unless the
        target also cannot defend (``landed_without_roll``). An opponent with no game object
        carries no conditions and holds no position, so it is neither. No roll means
        nothing the roll would have used up is spent.
        """
        if target is None or target.objectdb is None:
            return False
        character = self.participant.character_sheet.character
        return needs_no_attack_roll(character, target.objectdb, ranged=self._is_ranged())

    def _roll_against(
        self,
        inputs: OffenseInputs,
        target: CombatOpponent | None,
        *,
        unopposed_difficulty: int = 0,
    ) -> CheckResult:
        """The attack roll of ``inputs`` against ``target``'s evasion.

        #2707: the opponent's level (and its aspect match on this offense check) sets the
        difficulty via level_opposition. No opponent (an untargeted or ally-targeted
        technique) stays unopposed at ``unopposed_difficulty``: 0, or the hardest wound a
        heal cast mends (#5424).
        """
        check_fn = self.offense_check_fn or _svc.perform_check
        character = self.participant.character_sheet.character
        if self._skips_attack_roll(target):
            return landed_without_roll(self.offense_check_type, target.objectdb)
        target_difficulty = (
            level_opposition(
                self.offense_check_type,
                level=target.level,
                character=target.objectdb,
            )
            if target is not None
            else unopposed_difficulty
        ) + inputs.difficulty_shift
        # A Strike's hit roll is its own (#5026): a technique cast into it never floors it.
        ultimate_source = None if self.strike_weapon is not None else self.action.focused_action
        # #5381: the lift is bound only when a reverie was taken, so a roll with no lift
        # calls the check function exactly as it did before.
        roll = (
            partial(check_fn, outcome_lift=inputs.outcome_lift) if inputs.outcome_lift else check_fn
        )
        result = roll(
            character,
            self.offense_check_type,
            target_difficulty=target_difficulty,
            extra_modifiers=inputs.extra_modifiers,
            effort_level=self.action.effort_level,
            fatigue_penalty=inputs.penalty,
            situation_ctx=inputs.situation_ctx,
            stat_override=inputs.stat_override,
            extra_traits=inputs.offense_traits,
        )
        from world.magic.services.ultimates import floor_ultimate_check  # noqa: PLC0415

        return floor_ultimate_check(result, ultimate_source)

    def _resolved_opponent_targets(self) -> list[CombatOpponent]:
        """Return the ordered list of CombatOpponents to act on for this action.

        - AREA: returns ALL ACTIVE opponents in the encounter, enumerated
          directly from the encounter (one query, no join table required).
          The client does NOT need to enumerate them at declaration time —
          the encounter is the source of truth for "who is targetable".
        - FILTERED_GROUP: returns only the opponents stored in the
          ``CombatRoundActionTarget`` join table (the explicitly-stored subset)
          that are still ACTIVE. Falls back to the single ``focused_opponent_target``
          when no join rows exist (e.g. direct callers that bypass dispatch).
        - SINGLE / SELF (default): returns a one-element list containing only
          ``focused_opponent_target``, preserving pre-AoE behavior exactly.

        An opponent that is no longer ACTIVE (defeated, fled, or removed by a GM)
        is out of the fight and is left out of an AREA or FILTERED_GROUP list here.
        A SINGLE target is NOT filtered here. Callers also test each target's status
        themselves, fresh after each preceding target's damage write, and skip one
        that is not ACTIVE.

        AREA and FILTERED_GROUP additionally run technique.target_prerequisites
        through ``aoe_opponent_candidates`` (silent filter, #1793) — the
        SINGLE/SELF branch does not, since that case is hard-gated pre-flight by
        ``_check_combat_target_prerequisites`` in ``resolve_combat_technique``
        before this method is ever reached for an AoE-independent enumeration.

        AREA additionally drops any opponent whose EFFECTIVE allegiance is
        ALLY_OF_CASTER (a summon, or a charmed NPC) — a PC's AoE spares the party's
        own side (Decision 4, #4091); a TURNED or calmed opponent stays in the AoE
        set, since neither fights for the party.

        AREA and FILTERED_GROUP finally keep only the opponents ``technique_can_reach``
        allows from the caster's live position (#4607); an opponent with no game object
        or either side unplaced stays (lenient).

        A cast at a volatile object (#4154) acts on no opponent directly: the blast reaches
        the enemies at the object's spot, through ``_set_off_volatile_object``.
        """
        from actions.constants import ActionTargetType  # noqa: PLC0415

        if self.action.volatile_object_target_id is not None:
            return []
        technique = self.action.focused_action
        if technique is None:
            primary = self.action.focused_opponent_target
            return [primary] if primary is not None else []

        target_type = technique.target_type
        if target_type in (ActionTargetType.AREA, ActionTargetType.FILTERED_GROUP):
            # Reach is checked live (#4607): a target that moved out of reach since
            # the declaration drops out of the area, silently, like a failed prerequisite.
            return opponents_in_reach(
                self.participant.character_sheet.character,
                technique,
                aoe_opponent_candidates(self.participant, self.action, technique),
            )

        # SINGLE / SELF: single target only
        primary = self.action.focused_opponent_target
        return [primary] if primary is not None else []

    def pulled_threads(self) -> tuple[Thread, ...]:
        """The threads the caster pulled this round, each once."""
        pulls = self.participant.character_sheet.character.combat_pulls.active_for_encounter(
            self.participant.encounter
        )
        threads = {thread.pk: thread for pull in pulls for thread in pull.threads.all()}
        return tuple(threads.values())

    def _level_context(self, ledger: PowerLedger | None) -> LevelTermContext:
        """What this cast's boost terms are read in (#5424): its technique, resonance, its
        own check, the threads it pulled this round, whether it is a Charge, and ``ledger``,
        everything else that made it stronger (#5671)."""
        from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
        from world.magic.types.magic_skills import CastCheck  # noqa: PLC0415

        participant = self.participant
        return LevelTermContext(
            encounter=participant.encounter,
            technique=self.action.focused_action,
            cast_resonance=self.cast_resonance,
            pulled_threads=self.pulled_threads(),
            power_ledger=ledger,
            situation_ctx=CombatRoundContext(participant),
            cast_check=CastCheck(
                check_type=self.offense_check_type, extra_traits=self.offense_extra_traits
            ),
            charge=(
                self.action.maneuver == CombatManeuver.CHARGE
                and self.action.volatile_object_target_id is None
            ),
        )

    def damage_gatherer(
        self, *, inputs: OffenseInputs | None, ledger: PowerLedger | None
    ) -> DamageGatherer:
        """The cast's shared damage sources, worked out once for all its parts and targets.

        ``inputs`` carries the attack roll's stat and skill terms (the style's skill
        included), so the attacker's own level is read through the same terms the roll used.
        An enchanted Strike's typed parts have no attack inputs: they read the technique's own
        check.
        """
        return DamageGatherer.build(
            self.participant.character_sheet,
            self._level_context(ledger),
            check_type=self.offense_check_type,
            stat_override=inputs.stat_override if inputs is not None else None,
            extra_traits=inputs.offense_traits if inputs is not None else self.offense_extra_traits,
        )

    def impact_roll_against(
        self,
        inputs: OffenseInputs | None,
        attack: CheckResult,
        toughness: Decimal,
    ) -> CheckResult:
        """The impact roll of a landed attack (#5424): the cast's own skill against the
        ``toughness`` of the hit (``hit_toughness``: the target's toughness to each part's
        damage type, weighted by the part's size), floored by the attack's grade. It takes the
        same stat and skill terms as the attack roll, the style's skill included, and no
        effort."""
        return roll_impact(
            self.participant.character_sheet,
            self.offense_check_type,
            toughness=toughness,
            attack=attack,
            stat_override=inputs.stat_override if inputs is not None else None,
            extra_traits=inputs.offense_traits if inputs is not None else self.offense_extra_traits,
            fatigue_penalty=inputs.penalty if inputs is not None else 0,
            check_fn=self.offense_check_fn,
        )

    def _attack_rolls(
        self,
        inputs: OffenseInputs,
        primary_roll: CheckResult,
        targets: list[CombatOpponent],
    ) -> dict[int, CheckResult]:
        """One attack roll for each target, against its own evasion (#5424).

        The focused target reads the roll the cast already made; every other target of an
        area or group cast rolls on its own, against the same gathered modifiers. Nothing is
        paid again: the cast's costs and the conditions its roll spent were settled once.
        """
        focused = self.action.focused_opponent_target
        focused_id = focused.pk if focused is not None else None
        return {
            target.pk: (
                primary_roll if target.pk == focused_id else self._roll_against(inputs, target)
            )
            for target in targets
        }

    def _apply_profiles_to_target(  # noqa: PLR0913
        self,
        target: CombatOpponent,
        profiles: list[tuple[AbstractDamageProfile, int]],
        weapon: WeaponContribution | None,
        *,
        attack: CheckResult,
        inputs: OffenseInputs,
        gatherer: DamageGatherer,
        weapon_item: ItemInstance | None,
        technique_bonus: TechniqueDamageBonus,
        amplify_percent: int = 100,
    ) -> tuple[list[OpponentDamageResult], bool]:
        """Apply each damage profile to a single target, returning results and weapon-hit flag.

        Each entry pairs a profile with the flat bonus it carries (in points): 0 for the
        technique's own and its signature's profiles, the fired row's ``damage_bonus`` for a
        vow added effect's (#4581).

        The attack roll against this target (``attack``) gates each profile by its minimum
        success level. A target that is hit gets one impact roll against its toughness averaged
        across the parts' damage types, each weighted by its part's size (#5424); every part
        then reads its damage inside its damage level's range, with its own mitigation.
        ``amplify_percent`` scales every amount the cast deals to this target, the weapon's part
        included (#4154: a blast the object's own kind amplifies). 100 leaves the cast's damage
        as it is.

        Skips profiles that deal zero damage and aborts early if the target is
        defeated mid-loop (can happen when a preceding profile triggers a kill).
        """
        # What the target carries is read before its first profile lands (#4823), so a
        # condition one profile consumes does not change the next profile's bonus.
        technique_bonus.read_opponent(target.objectdb)
        sl = attack.success_level or 0
        hits = [
            (profile, bonus)
            for profile, bonus in profiles
            if sl >= profile.minimum_success_level and profile.deals_damage
        ]
        if not hits:
            return [], False
        plans = self._plan_hit_parts(
            hits,
            weapon,
            target,
            gatherer=gatherer,
            weapon_item=weapon_item,
            technique_bonus=technique_bonus,
        )
        levels = gatherer.levels([plan.part for plan, _ in plans])
        # One impact roll for the hit, against the toughness of every part's type weighted by
        # the slice of the hit it takes, so the order the parts were authored in changes nothing.
        impact = ImpactRoll.of(
            self.impact_roll_against(
                inputs,
                attack,
                hit_toughness(
                    target,
                    [
                        (level, plan.damage_type)
                        for (plan, _), level in zip(plans, levels, strict=True)
                    ],
                    encounter=self.participant.encounter,
                    is_area=self._is_area(),
                ),
            )
        )
        results, weapon_landed = self._land_parts(
            target,
            plans,
            levels,
            impact=impact,
            weapon=weapon,
            amplify_percent=amplify_percent,
        )
        if results:
            self._fire_crit_pools(attack, target, weapon_item)
        return results, weapon_landed

    def _land_parts(  # noqa: PLR0913
        self,
        target: CombatOpponent,
        plans: list[tuple[PartPlan, bool]],
        levels: list[DamageLevel],
        *,
        impact: ImpactRoll,
        weapon: WeaponContribution | None,
        amplify_percent: int,
    ) -> tuple[list[OpponentDamageResult], bool]:
        """Land each planned part on ``target`` at its damage level, in order.

        Returns the damage results and whether a part that uses the equipped weapon landed. A
        part that scales to no damage is skipped, and landing stops once the target is
        no longer ACTIVE (a preceding part defeated it).
        """
        results: list[OpponentDamageResult] = []
        weapon_landed = False
        for (plan, is_weapon_part), level in zip(plans, levels, strict=True):
            if is_weapon_part:
                # A typed weapon profile deals the weapon's damage as the weapon's own type,
                # its own part apart (#5026): each meets the toughness for its type.
                weapon_result = self._apply_weapon_part(
                    target, plan, level, impact=impact, amplify_percent=amplify_percent
                )
                if weapon_result is not None:
                    results.append(weapon_result)
                    weapon_landed = True
                continue
            profile = plan.profile
            part = self.part_damage(plan, level, target, impact=impact)
            profile_damage_type = part.damage_type
            scaled = _amplified(part.amount, amplify_percent)
            if scaled <= 0:
                continue
            target.refresh_from_db()
            if target.status != OpponentStatus.ACTIVE:
                break
            results.append(
                _svc.apply_damage_to_opponent(
                    target,
                    scaled,
                    damage_type=profile_damage_type,
                    source_sheet=self.participant.character_sheet,
                    # #2643: the profile IS in hand here, the cleanest seam to thread
                    # execute from.
                    execute_missing_health_multiplier=profile.execute_missing_health_multiplier,
                    bypass_wards=profile.bypasses_wards,
                    mitigation_ratio=part.mitigation_ratio,
                )
            )
            weapon_landed = weapon_landed or (profile.uses_equipped_weapon and weapon is not None)
        return results, weapon_landed

    def _plan_hit_parts(  # noqa: PLR0913
        self,
        hits: list[tuple[AbstractDamageProfile, int]],
        weapon: WeaponContribution | None,
        target: CombatOpponent,
        *,
        gatherer: DamageGatherer,
        weapon_item: ItemInstance | None,
        technique_bonus: TechniqueDamageBonus,
    ) -> list[tuple[PartPlan, bool]]:
        """Plan every part of a hit on ``target``, each with whether it is the weapon's part."""
        # The weapon's part is dealt once per target (#5026): never once per typed weapon
        # profile, and not at all when an untyped weapon profile already folds it in.
        weapon_part_due = not any(
            profile.uses_equipped_weapon and profile.damage_type is None for profile, _ in hits
        )
        # Every part of the hit is planned before any lands, so the parts share one damage
        # level (#5424): the weapon's typed part comes before the profile that splits it off.
        plans: list[tuple[PartPlan, bool]] = []
        for profile, budget_bonus in hits:
            if weapon is not None and weapon_part_due and splits_weapon_part(profile, weapon):
                weapon_part_due = False
                plans.append(
                    (
                        self.plan_weapon_part(
                            profile, weapon, gatherer=gatherer, weapon_item=weapon_item
                        ),
                        True,
                    )
                )
            plans.append(
                (
                    self.plan_profile(
                        profile,
                        weapon,
                        target,
                        gatherer=gatherer,
                        weapon_item=weapon_item,
                        budget_bonus=budget_bonus,
                        technique_bonus=technique_bonus,
                    ),
                    False,
                )
            )
        return plans

    def _fire_crit_pools(
        self, attack: CheckResult, target: CombatOpponent, weapon_item: ItemInstance | None
    ) -> None:
        """A critical attack fires its weapon's crit pool and its technique's (#5424)."""
        if (attack.success_level or 0) < CRITICAL_SUCCESS_TIER_MIN_LEVEL:
            return
        sheet = self.participant.character_sheet
        if weapon_item is not None:
            fire_crit_pool(sheet, weapon_item.template.crit_pool, target)
        technique = self.action.focused_action
        if technique is not None:
            fire_crit_pool(sheet, technique.crit_pool, target)

    def plan_weapon_part(
        self,
        profile: AbstractDamageProfile,
        weapon: WeaponContribution,
        *,
        gatherer: DamageGatherer,
        weapon_item: ItemInstance | None,
    ) -> PartPlan:
        """The equipped weapon's part of a typed weapon profile (#5026): the weapon's level and
        the weapon-damage bonus, as the weapon's own type."""
        from world.conditions.services import resolved_damage_type  # noqa: PLC0415

        return PartPlan(
            profile=profile,
            damage_type=resolved_damage_type(weapon.damage_type),
            part=gatherer.part(
                weapon=weapon_item,
                modifier_points=weapon_damage_bonus_points(self.participant.character_sheet),
            ),
        )

    def _apply_weapon_part(
        self,
        target: CombatOpponent,
        plan: PartPlan,
        level: DamageLevel,
        *,
        impact: ImpactRoll,
        amplify_percent: int = 100,
    ) -> OpponentDamageResult | None:
        """Deal the equipped weapon's part of a typed weapon profile (#5026), planned by
        ``plan_weapon_part`` and read from its slice of the hit's ``level``, as the weapon's
        own type. None when it comes to nothing or the target is no longer ACTIVE."""
        from world.conditions.services import scaled_outgoing_damage  # noqa: PLC0415

        result = self._impact_result(level, impact, target, plan.damage_type, plan.profile)
        amount = _amplified(
            scaled_outgoing_damage(
                self.participant.character_sheet.character, result.damage, plan.damage_type
            ),
            amplify_percent,
        )
        if amount <= 0:
            return None
        target.refresh_from_db()
        if target.status != OpponentStatus.ACTIVE:
            return None
        return _svc.apply_damage_to_opponent(
            target,
            amount,
            damage_type=plan.damage_type,
            source_sheet=self.participant.character_sheet,
            execute_missing_health_multiplier=plan.profile.execute_missing_health_multiplier,
            bypass_wards=plan.profile.bypasses_wards,
            mitigation_ratio=result.unmitigated_ratio,
        )

    def _impact_result(
        self,
        level: DamageLevel,
        impact: ImpactRoll,
        target: CombatOpponent,
        damage_type: DamageType | None,
        profile: AbstractDamageProfile | None = None,
    ) -> ImpactResult:
        """The damage of a part at ``level``: read from its range at the impact roll's grade,
        less what ``target``'s toughness to ``damage_type`` mitigates (#5424).

        A profile that ``ignores_soak`` is mitigated by nothing, and one with a
        ``resistance_shift`` takes that many points (as levels at the target's width) off the
        target's toughness for this hit.
        """
        toughness = toughness_level(
            target,
            damage_type=damage_type,
            encounter=self.participant.encounter,
            is_area=self._is_area(),
        )
        if profile is not None:
            toughness -= resistance_shift_levels(profile.resistance_shift, target)
        return resolve_impact(
            level,
            impact=impact,
            toughness=toughness,
            ignores_toughness=profile is not None and profile.ignores_soak,
        )

    def _effective_damage_profiles(self) -> list[AbstractDamageProfile]:
        """Collect resolved technique and active signature rows for this cast."""
        from world.magic.services.perk_casts import (  # noqa: PLC0415
            perk_damage_profiles,
        )
        from world.magic.specialization.services import (  # noqa: PLC0415
            resolve_specialized_variant,
        )

        attacker = self.participant.character_sheet.character
        technique = resolve_specialized_variant(
            entity=self.action.focused_action,
            character=attacker,
            _sheet=self.participant.character_sheet,
        )
        return [
            *technique.cached_damage_profiles,
            *perk_damage_profiles(attacker, technique),
        ]

    def _apply_damage(  # noqa: PLR0913 - the cast's rolls, targets, parts and power lines
        self,
        *,
        attacks: dict[int, CheckResult],
        targets: list[CombatOpponent],
        inputs: OffenseInputs,
        ledger: PowerLedger | None,
        profiles: list[tuple[AbstractDamageProfile, int]] | None = None,
        check_result: CheckResult | None = None,
    ) -> list[OpponentDamageResult]:
        """Iterate technique.damage_profiles against all resolved opponent targets.

        Each target was rolled against on its own (``attacks``, keyed by opponent pk): a
        target the attack misses takes nothing, and one it lands on gets its own impact roll
        and damage (#5424). SINGLE / SELF techniques are unchanged: only
        ``focused_opponent_target`` is used.

        Combines the technique's own profiles with the damage profiles of the active
        thread perks on its thread, if any (#1728, #4458), and the fired vow added effects'
        profiles, each with its row's ``damage_bonus`` (``vow_damage_profiles``, #4581).
        ``ledger`` is what made the cast stronger: it raises the damage level (#5671).

        Per opponent:
        - skip unless ACTIVE (checked fresh after each preceding write): a target that
          was defeated, fled or was removed since the declaration takes nothing, as a
          Strike at it is dropped (``_resolve_strike``)
        - for each damage profile: build its damage level, read its range, take mitigation
          off, call apply_damage_to_opponent

        Returns one OpponentDamageResult per successfully applied profile x target
        combination.
        """
        if self.action.volatile_object_target_id is not None:
            if check_result is None:  # no roll was made, so nothing sets the object off
                return []
            return self._set_off_volatile_object(
                check_result, inputs=inputs, profiles=profiles, ledger=ledger
            )
        if not targets:
            return []
        attacker = self.participant.character_sheet.character
        if profiles is None:
            profiles = [(profile, 0) for profile in self._effective_damage_profiles()]
        if not profiles:
            return []

        weapon, weapon_item, technique_bonus = self._cast_damage_inputs()
        gatherer = self.damage_gatherer(inputs=inputs, ledger=ledger)
        any_weapon_landed = False

        results: list[OpponentDamageResult] = []
        for target in targets:
            target.refresh_from_db()
            if target.status != OpponentStatus.ACTIVE:
                continue
            target_results, weapon_landed = self._apply_profiles_to_target(
                target,
                profiles,
                weapon,
                attack=attacks[target.pk],
                inputs=inputs,
                gatherer=gatherer,
                weapon_item=weapon_item,
                technique_bonus=technique_bonus,
            )
            results.extend(target_results)
            any_weapon_landed = any_weapon_landed or weapon_landed

        if any_weapon_landed:
            _wear_equipped_weapon(attacker)
        return results

    def _cast_damage_inputs(
        self,
    ) -> tuple[WeaponContribution | None, ItemInstance | None, TechniqueDamageBonus]:
        """What every target of this cast is hit with besides the attacker's own level: the
        attacker's equipped weapon (its contribution and the item), and the cast's
        technique-scoped damage modifiers (#4822), worked out once per damage type however
        many profiles and opponents the cast has."""
        character = self.participant.character_sheet.character
        return (
            effective_weapon_profile(character),
            _select_equipped_weapon(character),
            TechniqueDamageBonus.for_cast(
                self.participant.character_sheet,
                self.action.focused_action,
                cast_resonance=self.cast_resonance,
            ),
        )

    def _set_off_volatile_object(
        self,
        check_result: CheckResult,
        *,
        inputs: OffenseInputs,
        ledger: PowerLedger | None,
        profiles: list[tuple[AbstractDamageProfile, int]] | None,
    ) -> list[OpponentDamageResult]:
        """A cast aimed at a volatile object sets it off when the cast succeeds (#4154).

        The shared detonation service catches the enemies at the object's spot, applies the
        pool tier's non-damage effects and spends the object. The damage each caught enemy
        takes is this cast's own, worked out by the cast's own profile path for that enemy
        (the cast's roll is the attack on each, then each enemy's own impact roll, damage
        level and mitigation; a technique that uses the equipped weapon is a strike and is
        refused before it can aim at an object, so no weapon part ever reaches here) and
        multiplied by the object kind's ``amplify_percent``, then dealt through
        ``apply_damage_to_opponent``. The charge
        bonus never applies: a cast at an object is never a charge. A failed cast sets
        nothing off and the object stays; an object already spent this round (an earlier
        cast, or the guardian redirect, went first) leaves a cast with no target.

        The pool's tier is picked by the cast's own outcome. Returns the damage results, so
        spectacle counts the blast as the cast's damage.
        """
        from world.combat.services.detonation import (  # noqa: PLC0415
            ALREADY_GONE_LINE,
            detonate_volatile_object,
            tell_setter,
            volatile_target_name,
            volatile_target_of,
        )
        from world.magic.services.technique_personalization import (  # noqa: PLC0415
            technique_display_name,
        )
        from world.mechanics.services import volatile_object_property  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        sl = check_result.success_level or 0
        if sl < 1:
            return []
        attacker = self.participant.character_sheet.character
        target = volatile_target_of(self.action)
        obj_property = volatile_object_property(target) if target is not None else None
        if obj_property is None:
            # Spent already this round, or the object no longer exists: the caster is told.
            tell_setter(attacker, ALREADY_GONE_LINE, volatile_target_name(self.action))
            if target is None:
                # A deleted object: drop the stale link, so the round row saves cleanly.
                self.action.volatile_object_target = None
            return []
        if profiles is None:
            profiles = [(profile, 0) for profile in self._effective_damage_profiles()]
        _weapon, _weapon_item, technique_bonus = self._cast_damage_inputs()
        gatherer = self.damage_gatherer(inputs=inputs, ledger=ledger)
        amplify_percent = obj_property.property.detonation.amplify_percent

        def cast_damage(opponent: CombatOpponent) -> list[OpponentDamageResult]:
            opponent.refresh_from_db()
            if opponent.status != OpponentStatus.ACTIVE or not profiles:
                return []
            results, _landed = self._apply_profiles_to_target(
                opponent,
                profiles,
                None,
                attack=check_result,
                inputs=inputs,
                gatherer=gatherer,
                weapon_item=None,
                technique_bonus=technique_bonus,
                amplify_percent=amplify_percent,
            )
            return results

        persona = active_persona_for_sheet(self.participant.character_sheet).name
        technique_name = technique_display_name(attacker, self.action.focused_action)
        detonation = detonate_volatile_object(
            self.participant.encounter,
            obj_property,
            outcome_tier=check_result.outcome,
            actor_label=persona,
            with_technique=technique_name,
            setter_sheet=self.participant.character_sheet,
            pool_damage=False,
            cast_damage=cast_damage,
            # A concealed caster stays concealed: only who can name them read the
            # attributed line; the lower tiers read the blast with no one named.
            audience=self.action.cast_notice.audience,
        )
        return detonation.damage_results

    def plan_profile(  # noqa: PLR0913
        self,
        profile: AbstractDamageProfile,
        weapon: WeaponContribution | None,
        target: CombatOpponent,
        *,
        gatherer: DamageGatherer,
        weapon_item: ItemInstance | None,
        budget_bonus: int = 0,
        technique_bonus: TechniqueDamageBonus,
        joined_type: DamageType | None = None,
    ) -> PartPlan:
        """One profile's part of a hit before its level is read: its effective damage type and
        what it adds on its own (#5424).

        Its own size is its technique's ``damage_size`` and, when it uses the equipped weapon
        with no type of its own, the weapon's level. The points its modifiers add are a
        CHARGE maneuver's Charge damage (#1843, #4783; the base doubled for a LANCE), the
        caster's modifiers on this technique's damage (#4822), the target's Property-driven
        damage bonus (#1793) and the fired vow effect's ``budget_bonus`` (#4581). The parts of a
        hit are then joined by ``DamageGatherer.levels``, which gives them one level.

        ``technique_bonus`` is the cast's modifiers on this technique's damage (#4822), built
        once per cast. A modifier counts when every scope it sets matches the cast and this
        profile's resolved damage type.

        ``joined_type`` is the weapon's damage type for an enchanted Strike's untyped weapon
        profile (#5026): the weapon's part is dealt by the Strike itself, so no weapon is
        passed, but this part still meets the toughness to the weapon's type.
        """
        from world.conditions.services import resolved_damage_type  # noqa: PLC0415
        from world.mechanics.services import property_damage_bonus  # noqa: PLC0415

        joins_weapon = (
            profile.uses_equipped_weapon and weapon is not None and profile.damage_type is None
        )
        if joins_weapon:
            part_type = weapon.damage_type
        elif profile.uses_equipped_weapon and profile.damage_type is None:
            part_type = joined_type
        else:
            part_type = profile.damage_type
        damage_type = resolved_damage_type(part_type)
        # The soak input of a damage modifier (#4892) is the target's own soak against this
        # type: only a modifier can still read it, nothing subtracts it any more.
        target_soak = target_soak_of(target, damage_type)
        points = budget_bonus
        # A cast at a volatile object is never a charge (#4154), whatever the row's maneuver.
        if (
            self.action.maneuver == CombatManeuver.CHARGE
            and self.action.volatile_object_target_id is None
        ):
            from world.items.constants import GearArchetype  # noqa: PLC0415

            character = self.participant.character_sheet.character
            points += _charge_effect(
                self.participant.character_sheet,
                ManeuverEffectKey.CHARGE_DAMAGE,
                lance=_equipped_weapon_archetype(character) == GearArchetype.LANCE,
                kind_wide=False,
                inputs=DerivedInputs(target_soak=target_soak),
            )
        if joins_weapon:
            points += weapon_damage_bonus_points(self.participant.character_sheet)
        points += technique_bonus.for_type(
            damage_type.pk if damage_type is not None else None, target.objectdb, target_soak
        ) + property_damage_bonus(target.objectdb, damage_type)
        return PartPlan(
            profile=profile,
            damage_type=damage_type,
            part=gatherer.part(
                technique=self.action.focused_action,
                profile=profile,
                weapon=weapon_item if joins_weapon else None,
                modifier_points=points,
            ),
        )

    def part_damage(
        self,
        plan: PartPlan,
        level: DamageLevel,
        target: CombatOpponent,
        *,
        impact: ImpactRoll,
    ) -> ProfilePart:
        """One part's damage: its slice of the hit's ``level`` read at the impact roll's grade,
        less the target's toughness mitigation to its type, then scaled by the attacker's
        condition damage-dealt percent for that type (#4742)."""
        from world.conditions.services import scaled_outgoing_damage  # noqa: PLC0415

        result = self._impact_result(level, impact, target, plan.damage_type, plan.profile)
        scaled = scaled_outgoing_damage(
            self.participant.character_sheet.character, result.damage, plan.damage_type
        )
        return ProfilePart(scaled, plan.damage_type, result.unmitigated_ratio)

    def condition_targets(self) -> dict[str, list]:
        """The cast's condition targets by kind: SELF and ALLY single, ENEMY every opponent an
        area cast reaches. Worked out before the roll too, so a heal's wounds set its difficulty
        (#5424)."""
        from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415

        caster_od = self.participant.character_sheet.character
        targets_by_kind: dict[str, list] = {}

        # SELF and ALLY resolve to a single target (unchanged)
        for kind in (ConditionTargetKind.SELF, ConditionTargetKind.ALLY):
            target = _resolve_condition_target(kind, self.action, caster_od)
            if target is not None:
                targets_by_kind[kind] = [target]

        # ENEMY: expand to all resolved opponents for AoE; single for SINGLE/SELF
        enemy_objectdbs = _resolve_enemy_condition_targets(
            self._resolved_opponent_targets(), self.action, caster_od
        )
        if enemy_objectdbs:
            targets_by_kind[ConditionTargetKind.ENEMY] = enemy_objectdbs
        return targets_by_kind

    def chosen_wounds(self) -> dict[int, Wound]:
        """The wound a declared heal names, keyed by its patient's ObjectDB pk (#5436).

        Empty when the declaration names none. The wound is the focused ally's (declaration
        refuses any other), and a character sheet shares its character's pk, so the key needs
        no query. A wound that has since closed is still passed: the treatment falls back to
        the ally's most healable wound when the named one is no longer open.
        """
        action = self.action
        if action.focused_wound_id is None or action.focused_ally_target_id is None:
            return {}
        return {action.focused_ally_target.character_sheet_id: action.focused_wound}

    def _apply_conditions(
        self,
        check_result: CheckResult,
        *,
        effective_power: int,
        fired_vow_effects: Sequence[FiredVowEffect] = (),
        targets_by_kind: dict[str, list] | None = None,
        cast_roll: CastRoll | None = None,
    ) -> tuple[list[AppliedConditionResult], list[RemovedConditionResult]]:
        """Apply technique-authored conditions to appropriate targets.

        Resolves each ConditionTargetKind (SELF/ALLY/ENEMY) to a concrete list
        of ObjectDBs, builds the ``targets_by_kind`` mapping, and delegates to
        the shared ``apply_technique_conditions`` service — then runs the
        ``remove_technique_conditions`` dispel sibling over the same resolved
        targets (#1585).

        For AREA / FILTERED_GROUP techniques the ENEMY slot is expanded to ALL
        ACTIVE opponents in ``_resolved_opponent_targets()`` rather than just the
        single ``focused_opponent_target``.

        ``effective_power`` is the combined effective intensity (injected power + pull bumps)
        computed by ``__call__`` and forwarded here.

        ``targets_by_kind`` is the map ``condition_targets`` made before the roll (worked out
        here when absent). ``cast_roll`` (#5424) is the roll a heal rides.

        ``fired_vow_effects`` are the vow added effects riding this cast (#4581).
        Their conditions, treatments and removals run through
        ``apply_vow_effect_payloads`` over the same ``targets_by_kind``, after
        the technique's own treatments and before its own removals; their
        applied and removed results join the returned lists.

        Returns:
            ``(applied, removed)`` — the apply results and the dispel results, both
            over the same resolved ``targets_by_kind``.
        """
        from world.magic.services.condition_application import (  # noqa: PLC0415
            apply_technique_conditions,
            remove_technique_conditions,
        )

        technique = self.action.focused_action
        caster_od = self.participant.character_sheet.character
        if targets_by_kind is None:
            targets_by_kind = self.condition_targets()

        position_params: dict[str, int] = {}
        if self.action.cast_destination_id:
            position_params["destination_position_id"] = self.action.cast_destination_id
        if self.action.cast_position_a_id and self.action.cast_position_b_id:
            position_params["position_a_id"] = self.action.cast_position_a_id
            position_params["position_b_id"] = self.action.cast_position_b_id

        # The caster's condition severity and duration modifiers (#4822), worked out per
        # target so an opponent scope reads who each condition lands on (#4823), ride the
        # technique's own rows only; the signature and vow rows below keep their own sources.
        condition_bonus = TechniqueConditionBonus.for_cast(
            self.participant.character_sheet, technique, cast_resonance=self.cast_resonance
        )
        # #5403: one record for the whole cast, so a perk or vow row never counts as a
        # later cast of a sight the technique's own row just applied.
        cast_applied: CastApplied = set()
        applied = apply_technique_conditions(
            technique=technique,
            success_level=check_result.success_level,
            effective_power=effective_power,
            targets_by_kind=targets_by_kind,
            source_character=caster_od,
            position_params=position_params or None,
            soulfray_consented=self.action.confirm_soulfray_risk,
            target_bonus=condition_bonus.for_target,
            cast_applied=cast_applied,
        )
        # Thread perks (#4458): apply every active perk's cast conditions through the SAME
        # shared seam, over the same resolved targets. No-op when the thread holds no
        # active perk or none carries a condition row.
        from world.magic.services.perk_casts import (  # noqa: PLC0415
            apply_perk_conditions,
        )

        applied.extend(
            apply_perk_conditions(
                character=caster_od,
                technique=technique,
                success_level=check_result.success_level,
                effective_power=effective_power,
                targets_by_kind=targets_by_kind,
                source_character=caster_od,
                soulfray_consented=self.action.confirm_soulfray_risk,
                cast_applied=cast_applied,
            )
        )
        # Technique treatment (#2668): perform bounded-mend treatments on resolved
        # targets. Fires BEFORE remove_technique_conditions. No-op when the
        # technique has no treatment rows.
        from world.magic.services.condition_application import (  # noqa: PLC0415
            apply_technique_treatments,
        )

        apply_technique_treatments(
            technique=technique,
            success_level=check_result.success_level,
            effective_power=effective_power,
            targets_by_kind=targets_by_kind,
            source_character=caster_od,
            scene=self.participant.encounter.scene,
            cast_roll=cast_roll,
            chosen_wounds=self.chosen_wounds(),
        )
        # Vow added effects (#4581): the payloads of the covenant vow rows riding this
        # cast, over the same resolved targets (SELF is the caster). An NPC enemy is
        # an ObjectDB in targets_by_kind, so a vow's enemy condition lands on it. After
        # the technique's treatments and before its removals: the seam runs every vow
        # treatment before any vow removal, so all treatments precede all removals.
        vow_removed: list[RemovedConditionResult] = []
        if fired_vow_effects:
            from world.covenants.added_effects import (  # noqa: PLC0415
                apply_vow_effect_payloads,
            )

            vow_applied, vow_removed = apply_vow_effect_payloads(
                fired_vow_effects,
                technique=technique,
                success_level=check_result.success_level,
                effective_power=effective_power,
                targets_by_kind=targets_by_kind,
                source_character=caster_od,
                scene=self.participant.encounter.scene,
                soulfray_consented=self.action.confirm_soulfray_risk,
                cast_applied=cast_applied,
                cast_roll=cast_roll,
            )
            applied.extend(vow_applied)
        # Dispel/cleanse sibling (#1585): strip technique-authored conditions from
        # the same resolved targets. No-op when the technique has no
        # removed_conditions rows.
        removed = remove_technique_conditions(
            technique=technique,
            success_level=check_result.success_level,
            effective_power=effective_power,
            targets_by_kind=targets_by_kind,
            source_character=caster_od,
        )
        removed.extend(vow_removed)
        return applied, removed

    def _apply_morale(
        self, check_result: CheckResult, *, effective_power: int
    ) -> list[SpectacleShift]:
        """Shake each enemy the cast resolved on by the technique's own morale row (#4619).

        Reads the cast's existing ``check_result``; it adds no roll. Nothing
        happens below the row's ``minimum_success_level`` or when the row scales
        to no morale. Runs after damage, so an opponent this cast defeated (or
        one already fled or removed) is skipped by its status. AREA keeps
        TURNED and NEUTRAL opponents and ally-side summons in the resolved set,
        so the side is filtered here: only a combat ENEMY whose effective
        allegiance is not ALLY_OF_CASTER is shaken. A mindless tier takes
        ``SpectacleConfig.mindless_percent`` of the hit. A ward bounce never
        reaches here (``__call__`` returns first), so it shakes nothing.

        Returns:
            One ``SpectacleShift`` per opponent whose morale state changed, its
            state before and after. An opponent already past the floor (or one
            the hit leaves in the same state) records none.
        """
        from world.npc_services.allegiance import effective_allegiances  # noqa: PLC0415

        row = self.action.focused_action.cached_morale_effect
        success_level = check_result.success_level
        if row is None or success_level < row.minimum_success_level:
            return []
        amount = row.compute_morale(effective_power=effective_power, success_level=success_level)
        if amount <= 0:
            return []
        targets = self._resolved_opponent_targets()
        if not targets:
            return []
        allegiances = effective_allegiances(targets)
        has_morale = tier_morale_map()
        mindless_percent = SpectacleConfig.load().mindless_percent
        shifts: list[SpectacleShift] = []
        for opponent in targets:
            if (
                opponent.status != OpponentStatus.ACTIVE
                or opponent.allegiance != CombatAllegiance.ENEMY
                or allegiances[opponent.pk] == Allegiance.ALLY_OF_CASTER
            ):
                continue
            hit = amount
            if not has_morale.get(opponent.tier, True):
                hit = mindless_share(amount, mindless_percent=mindless_percent)
            before = morale_state_for(opponent)
            apply_morale_damage(opponent, hit)
            after = morale_state_for(opponent)
            if after != before:
                shifts.append(SpectacleShift(opponent.pk, before.value, after.value))
        return shifts

    def _vow_effects_riding(self) -> list[FiredVowEffect]:
        """The covenant vow added effects that would ride this cast (#4581), before its roll.

        Read before the ward check so eligible vow profiles can bypass wards. This read spends
        nothing; firings are recorded only after an unbounced cast. ``[]`` when the action
        carries no technique. Whether they fire is ``_fired_vow_effects``'s gate on the roll.
        """
        technique = self.action.focused_action
        if technique is None:
            return []
        from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
        from world.covenants.added_effects import vow_added_effects_for_cast  # noqa: PLC0415

        return vow_added_effects_for_cast(
            self.participant.character_sheet,
            technique,
            resolution=CombatRoundContext(self.participant),
            target=_resolve_primary_target_sheet(self.action),
        )

    def _fired_vow_effects(
        self, check_result: CheckResult, riding: list[FiredVowEffect] | None = None
    ) -> list[FiredVowEffect]:
        """The vow effects riding this cast that fire on ``check_result``: ``[]`` below success
        level 1, the same gate that spends a once-per-round or once-per-fight row, so a cast
        that could not spend a row cannot use it either (a payload row authored with
        ``minimum_success_level=0`` would otherwise land on every partial success without ever
        being spent). ``riding`` is ``_vow_effects_riding()`` when the caller read it already."""
        if (check_result.success_level or 0) < 1:
            return []
        return self._vow_effects_riding() if riding is None else riding

    def __call__(
        self,
        *,
        power: int,  # noqa: ARG002
        ledger: PowerLedger,
        extra_modifiers: int = 0,  # noqa: ARG002
    ) -> CombatTechniqueResolution:
        """Resolve the combat technique inner step.

        ``power`` is injected by ``use_technique`` after the PRE_CAST envelope (it equals
        stats.intensity including identity modifiers, and may have been further modified by a
        pre-cast MODIFY_PAYLOAD hook). ``ledger`` is the per-cast :class:`PowerLedger` carrying
        all stages up to and including the environment power-shift; its ``total`` is the
        intensity the cast's conditions and morale are read at. A pull's boost is a level term
        on the rolls and on damage (#5424), never a second addition to this intensity.

        Order (#5424): the attack roll against each target's evasion, then for each target it
        lands on one impact roll against that target's toughness and a damage level read from
        the staff-set range, less the target's mitigation.
        """
        from world.covenants.added_effects import (  # noqa: PLC0415
            record_vow_effect_firings,
            vow_damage_profiles,
        )

        # The attack roll, once for the cast and once for each further target it reaches
        # (#5424): each is against that target's own evasion. The cast's costs and the
        # conditions its roll spent were settled once, by the first roll.
        inputs = self._offense_inputs()
        # A heal makes only this roll (#5424): its patients' wounds, bonds and the Magical
        # treatment skills ride it, and its grade and roll set the amount healed.
        from world.magic.services.condition_application import heal_roll_inputs  # noqa: PLC0415
        from world.magic.services.healing import CastRoll  # noqa: PLC0415

        condition_targets = self.condition_targets()
        riding = self._vow_effects_riding()
        heal = heal_roll_inputs(
            technique=self.action.focused_action,
            targets_by_kind=condition_targets,
            source_character=self.participant.character_sheet.character,
            vow_effects=riding,
            chosen_wounds=self.chosen_wounds(),
        )
        # The heal's bond bonus and skills ride the first roll only: the attacks on the other
        # targets of a mixed cast keep the cast's own inputs. Its wound sets the difficulty only
        # when no opponent is targeted, since an opponent's evasion sets the difficulty then.
        heal_inputs = inputs.with_extra_roll_terms(heal.extra_modifiers, heal.extra_traits)
        check_result = self._roll_against(
            heal_inputs,
            self.action.focused_opponent_target,
            unopposed_difficulty=heal.difficulty_points,
        )
        if not self._skips_attack_roll(self.action.focused_opponent_target):
            spend_contributing_conditions(inputs.breakdown)
        targets = self._resolved_opponent_targets()
        attacks = self._attack_rolls(inputs, check_result, targets)
        effective_power = ledger.total

        fired = self._fired_vow_effects(check_result, riding)
        profiles = [(profile, 0) for profile in self._effective_damage_profiles()]
        profiles.extend(vow_damage_profiles(fired))

        damage_results = self._apply_damage(
            attacks=attacks,
            targets=targets,
            inputs=inputs,
            profiles=profiles,
            check_result=check_result,
            ledger=ledger,
        )
        applied_conditions, removed_conditions = self._apply_conditions(
            check_result,
            effective_power=effective_power,
            fired_vow_effects=fired,
            targets_by_kind=condition_targets,
            cast_roll=CastRoll(
                result=check_result,
                extra_traits=heal_inputs.offense_traits,
                context=self._level_context(ledger),
                stat_override=heal_inputs.stat_override,
            ),
        )
        morale_shifts = self._apply_morale(check_result, effective_power=effective_power)
        # A manifesting technique brings the caster's bound entity into the fight (#4118),
        # but only on a successful, unbounced cast: a failed roll manifests nothing.
        if (check_result.success_level or 0) >= 1:
            # A once-per-round or once-per-fight vow effect is spent only by a cast
            # that landed (#4581): a failed roll, like a bounce (returned above),
            # leaves it for the holder's next cast. ``fired`` is empty below this
            # same gate, so the effects used and the effects spent always agree.
            record_vow_effect_firings(fired, encounter=self.participant.encounter)
            from world.magic.services.effect_handlers import (  # noqa: PLC0415
                manifest_bound_entity,
            )

            manifest_bound_entity(
                participant=self.participant, technique=self.action.focused_action
            )
        return CombatTechniqueResolution(
            check_result=check_result,
            damage_results=damage_results,
            applied_conditions=applied_conditions,
            pull_flat_bonus=self.pull_flat_bonus,
            scaled_damage=sum(r.damage_dealt for r in damage_results),
            power_ledger=ledger,
            removed_conditions=removed_conditions,
            morale_shifts=morale_shifts,
        )
