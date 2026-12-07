"""CombatTechniqueResolver: resolves a technique cast inside combat."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING

from world.checks.constants import ModifierSourceKind
from world.checks.services import level_opposition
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
from world.combat.services.encounter.check_types import get_penetration_check_type
from world.combat.services.equipment.equipped_weapon import (
    _equipped_weapon_archetype,
    _weapon_augmented_budget,
    _wear_equipped_weapon,
    effective_weapon_profile,
    splits_weapon_part,
    weapon_damage_with_bonus,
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
from world.magic.constants import EffectKind
from world.mechanics.constants import EffectKind as MechanicsEffectKind, ManeuverEffectKey
from world.mechanics.derived_amounts import DerivedInputs
from world.mechanics.effect_targets import (
    TechniqueConditionBonus,
    effect_modifier_total,
    opponent_facts,
    opponent_targets_exist,
    technique_effect_context,
    technique_effect_targets,
    technique_effect_total,
)
from world.mechanics.maneuver_effects import get_maneuver_effect
from world.mechanics.types import OpponentFacts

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
    from world.covenants.style_fit import StyleFit
    from world.covenants.types import FiredVowEffect
    from world.magic.models import Resonance, Technique
    from world.magic.models.techniques import AbstractDamageProfile
    from world.magic.types.power_ledger import PowerLedger
    from world.mechanics.models import ModifierTarget
    from world.mechanics.types import TechniqueEffectContext
    from world.quirks.types import OpenedCheckContext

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
    base = get_maneuver_effect(key).base_value
    modifiers = effect_modifier_total(sheet, key, kind_wide=kind_wide, inputs=inputs)
    return max(0, (base * 2 if lance else base) + modifiers)


def _amplified(amount: int, percent: int) -> int:
    """``amount`` scaled by ``percent`` / 100 as a whole number, halves rounding up (#4154).

    100 leaves the amount as it is, so a cast that is not amplified takes no detour.
    """
    return (amount * percent + 50) // 100


def _profile_hit_type(
    profile: AbstractDamageProfile, weapon: WeaponContribution | None
) -> DamageType | None:
    """The damage type a profile's own hit lands as (#5026): its own type; an untyped weapon
    profile with a weapon in hand takes the weapon's; None is Physical."""
    if profile.damage_type is not None:
        return profile.damage_type
    if profile.uses_equipped_weapon and weapon is not None:
        return weapon.damage_type
    return None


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
        """Roll the offense check; return it and the modifiers it was rolled with."""
        check_fn = self.offense_check_fn or _svc.perform_check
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
                        value=LANCE_UNMOUNTED_PENALTY,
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
                        value=wind_mod,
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
        # #2707: the first time an attack has been rolled against anything but
        # zero. The focused opponent's level (and its aspect match on this
        # offense check) sets the difficulty via level_opposition — a stab at
        # a level 5 adept used to roll against a difficulty of 0 no matter who
        # she was. No focused opponent (untargeted/ally-targeted technique)
        # stays unopposed at 0.
        focused = self.action.focused_opponent_target
        target_difficulty = (
            level_opposition(
                self.offense_check_type,
                level=focused.level,
                character=focused.objectdb,
            )
            if focused is not None
            else 0
        ) + context_difficulty
        stat_override = self._stat_override(character, style_fit)
        # A Strike's hit roll is its own (#5026): a technique cast into it never floors it.
        ultimate_source = None if self.strike_weapon is not None else self.action.focused_action
        # #5381: the lift is bound only when a reverie was taken, so a roll with no lift
        # calls the check function exactly as it did before.
        roll = partial(check_fn, outcome_lift=context_lift) if context_lift else check_fn
        result = roll(
            character,
            self.offense_check_type,
            target_difficulty=target_difficulty,
            extra_modifiers=extra_modifiers,
            effort_level=self.action.effort_level,
            fatigue_penalty=penalty,
            situation_ctx=situation_ctx,
            stat_override=stat_override,
            extra_traits=offense_traits,
        )
        spend_contributing_conditions(breakdown)
        from world.magic.services.ultimates import floor_ultimate_check  # noqa: PLC0415

        return floor_ultimate_check(result, ultimate_source), breakdown

    def _sum_intensity_bump_pulls(self) -> int:
        """This round's INTENSITY_BUMP pull effects that relate to this cast (#5066).

        The cast is the focused technique rolled on ``offense_check_type`` with
        ``offense_extra_traits``; ``round_pull_bonus`` keeps only the effects whose
        threads are in that action. Nothing without a technique.
        """
        from world.combat.pull_helpers import round_pull_bonus  # noqa: PLC0415
        from world.magic.types.magic_skills import CastCheck  # noqa: PLC0415

        technique = self.action.focused_action
        if technique is None:
            return 0
        return round_pull_bonus(
            self.participant,
            kind=EffectKind.INTENSITY_BUMP,
            technique_id=technique.pk,
            cast_check=CastCheck(
                check_type=self.offense_check_type, extra_traits=self.offense_extra_traits
            ),
        )

    def _resolved_opponent_targets(self) -> list[CombatOpponent]:
        """Return the ordered list of CombatOpponents to act on for this action.

        - AREA: returns ALL non-DEFEATED opponents in the encounter, enumerated
          directly from the encounter (one query, no join table required).
          The client does NOT need to enumerate them at declaration time —
          the encounter is the source of truth for "who is targetable".
        - FILTERED_GROUP: returns only the opponents stored in the
          ``CombatRoundActionTarget`` join table (the explicitly-stored subset).
          Falls back to the single ``focused_opponent_target`` when no join rows
          exist (e.g. direct callers that bypass dispatch).
        - SINGLE / SELF (default): returns a one-element list containing only
          ``focused_opponent_target``, preserving pre-AoE behavior exactly.

        DEFEATED opponents are NOT filtered here for FILTERED_GROUP / SINGLE —
        callers skip them individually so that per-target status checks are fresh
        after each preceding target's damage write.  AREA is the exception: it
        pre-filters to exclude DEFEATED so clients never need to enumerate the
        full list.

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

    def _apply_profiles_to_target(  # noqa: PLR0913
        self,
        target: CombatOpponent,
        profiles: list[tuple[AbstractDamageProfile, int]],
        weapon: WeaponContribution | None,
        *,
        sl: int,
        multiplier: Decimal,
        effective_power: int,
        technique_bonus: TechniqueDamageBonus,
        amplify_percent: int = 100,
    ) -> tuple[list[OpponentDamageResult], bool]:
        """Apply each damage profile to a single target, returning results and weapon-hit flag.

        Each entry pairs a profile with the flat budget bonus it carries: 0 for the
        technique's own and its signature's profiles, the fired row's
        ``damage_bonus`` for a vow added effect's (#4581).

        ``technique_bonus`` is the cast's technique-scoped damage modifiers (#4822), built
        once per cast by ``_apply_damage``.

        ``amplify_percent`` scales every amount the cast deals to this target, the weapon's
        part included, before the target's soak and resistance come off (#4154: a blast the
        object's own kind amplifies). 100 leaves the cast's damage as it is.

        Skips profiles that deal zero damage and aborts early if the target is
        defeated mid-loop (can happen when a preceding profile triggers a kill).
        """
        results: list[OpponentDamageResult] = []
        weapon_landed = False
        # What the target carries is read before its first profile lands (#4823), so a
        # condition one profile consumes does not change the next profile's bonus.
        technique_bonus.read_opponent(target.objectdb)
        # The weapon's part is dealt once per target (#5026): never once per typed weapon
        # profile, and not at all when an untyped weapon profile already folds it in.
        weapon_part_due = not any(
            profile.uses_equipped_weapon and profile.damage_type is None for profile, _ in profiles
        )
        for profile, budget_bonus in profiles:
            if (
                weapon is not None
                and weapon_part_due
                and sl >= profile.minimum_success_level
                and splits_weapon_part(profile, weapon)
            ):
                weapon_part_due = False
                # A typed weapon profile deals the weapon's damage as the weapon's own type,
                # its own part apart (#5026): each meets the soak and resistance for its type.
                weapon_result = self._apply_weapon_part(
                    target, profile, weapon, multiplier, amplify_percent
                )
                if weapon_result is not None:
                    results.append(weapon_result)
                    weapon_landed = True
            # The soak (#4892) is read per profile: it is what stands against this hit, and a
            # duelist's armor an earlier profile broke no longer counts. It is the soak for
            # this profile's own damage type (#5026).
            scaled, profile_damage_type = self._profile_damage(
                profile,
                weapon,
                target,
                sl=sl,
                multiplier=multiplier,
                effective_power=effective_power,
                budget_bonus=budget_bonus,
                technique_bonus=technique_bonus,
                target_soak=target_soak_of(target, _profile_hit_type(profile, weapon)),
            )
            scaled = _amplified(scaled, amplify_percent)
            if scaled <= 0:
                continue
            target.refresh_from_db()
            if target.status == OpponentStatus.DEFEATED:
                break
            results.append(
                _svc.apply_damage_to_opponent(
                    target,
                    scaled,
                    damage_type=profile_damage_type,
                    ignores_soak=profile.ignores_soak,
                    resistance_shift=profile.resistance_shift,
                    source_sheet=self.participant.character_sheet,
                    # #2643: the profile IS in hand here — the cleanest seam to thread
                    # execute from (mirrors how damage_intensity_multiplier reaches
                    # compute_damage_budget above, in _profile_damage).
                    execute_missing_health_multiplier=profile.execute_missing_health_multiplier,
                )
            )
            weapon_landed = weapon_landed or (profile.uses_equipped_weapon and weapon is not None)
        return results, weapon_landed

    def _apply_weapon_part(
        self,
        target: CombatOpponent,
        profile: AbstractDamageProfile,
        weapon: WeaponContribution,
        multiplier: Decimal,
        amplify_percent: int = 100,
    ) -> OpponentDamageResult | None:
        """Deal the equipped weapon's part of a typed weapon profile (#5026): the weapon's
        damage and the weapon-damage bonus, scaled by the cast's success multiplier, as the
        weapon's own type. None when it comes to nothing or the target is already down."""
        from world.conditions.services import (  # noqa: PLC0415
            resolved_damage_type,
            scaled_outgoing_damage,
        )

        weapon_type = resolved_damage_type(weapon.damage_type)
        amount = _amplified(
            scaled_outgoing_damage(
                self.participant.character_sheet.character,
                int(
                    weapon_damage_with_bonus(weapon, self.participant.character_sheet) * multiplier
                ),
                weapon_type,
            ),
            amplify_percent,
        )
        if amount <= 0:
            return None
        target.refresh_from_db()
        if target.status == OpponentStatus.DEFEATED:
            return None
        return _svc.apply_damage_to_opponent(
            target,
            amount,
            damage_type=weapon_type,
            ignores_soak=profile.ignores_soak,
            source_sheet=self.participant.character_sheet,
            execute_missing_health_multiplier=profile.execute_missing_health_multiplier,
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

    def _apply_damage(
        self,
        check_result: CheckResult,
        *,
        effective_power: int,
        profiles: list[tuple[AbstractDamageProfile, int]] | None = None,
    ) -> list[OpponentDamageResult]:
        """Iterate technique.damage_profiles against all resolved opponent targets.

        For AREA / FILTERED_GROUP techniques every opponent in the join table is
        attacked separately with the same profile contest (per-target soak /
        resistance applies independently).  SINGLE / SELF techniques are unchanged
        — only ``focused_opponent_target`` is used.

        Combines the technique's own profiles with the damage profiles of the active
        thread perks on its thread, if any (#1728, #4458) — both are
        ``AbstractDamageProfile`` subclasses, so weapon-augment, SL-multiplier,
        property-bonus, and multi-target all apply uniformly to both.

        ``profiles`` includes the fired vow added effects' damage profiles, each with
        its row's ``damage_bonus`` (``vow_damage_profiles``, #4581). They follow
        the technique's and the perks' profiles (which carry no bonus) through
        the same per-target loop, so a technique with no damage of its own still
        deals a vow's.

        Per opponent:
        - skip if DEFEATED (checked fresh after each preceding write)
        - for each damage profile: compute budget, apply SL multiplier, call
          apply_damage_to_opponent (subtracts soak + resistance)

        Returns one OpponentDamageResult per successfully applied profile×target
        combination.
        """
        from world.conditions.services import get_damage_multiplier  # noqa: PLC0415

        if self.action.volatile_object_target_id is not None:
            return self._set_off_volatile_object(
                check_result, effective_power=effective_power, profiles=profiles
            )
        targets = self._resolved_opponent_targets()
        if not targets:
            return []
        attacker = self.participant.character_sheet.character
        if profiles is None:
            profiles = [(profile, 0) for profile in self._effective_damage_profiles()]
        if not profiles:
            return []

        sl = check_result.success_level
        multiplier = get_damage_multiplier(sl)
        if multiplier <= 0:
            return []
        weapon, technique_bonus = self._cast_damage_inputs()
        any_weapon_landed = False

        results: list[OpponentDamageResult] = []
        for target in targets:
            target.refresh_from_db()
            if target.status == OpponentStatus.DEFEATED:
                continue
            target_results, weapon_landed = self._apply_profiles_to_target(
                target,
                profiles,
                weapon,
                sl=sl,
                multiplier=multiplier,
                effective_power=effective_power,
                technique_bonus=technique_bonus,
            )
            results.extend(target_results)
            any_weapon_landed = any_weapon_landed or weapon_landed

        if any_weapon_landed:
            _wear_equipped_weapon(attacker)
        return results

    def _cast_damage_inputs(self) -> tuple[WeaponContribution | None, TechniqueDamageBonus]:
        """What every target of this cast is hit with besides the success-level multiplier:
        the attacker's equipped weapon, and the cast's technique-scoped damage modifiers
        (#4822), worked out once per damage type however many profiles and opponents the cast
        has."""
        return (
            effective_weapon_profile(self.participant.character_sheet.character),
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
        effective_power: int,
        profiles: list[tuple[AbstractDamageProfile, int]] | None,
    ) -> list[OpponentDamageResult]:
        """A cast aimed at a volatile object sets it off when the cast succeeds (#4154).

        The shared detonation service catches the enemies at the object's spot, applies the
        pool tier's non-damage effects and spends the object. The damage each caught enemy
        takes is this cast's own, worked out by the cast's own profile path for that enemy
        (same budget, target property bonus and success-level multiplier; a technique that
        uses the equipped weapon is a strike and is refused before it can aim at an object,
        so no weapon part ever reaches here) and
        multiplied by the object kind's ``amplify_percent``, then dealt through
        ``apply_damage_to_opponent`` so the enemy's soak and resistance apply. The charge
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
        from world.combat.services.techniques.cast_audience import (  # noqa: PLC0415
            _resolve_combat_cast_audience,
        )
        from world.conditions.services import get_damage_multiplier  # noqa: PLC0415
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
        multiplier = get_damage_multiplier(sl)
        _weapon, technique_bonus = self._cast_damage_inputs()
        amplify_percent = obj_property.property.detonation.amplify_percent

        def cast_damage(opponent: CombatOpponent) -> list[OpponentDamageResult]:
            opponent.refresh_from_db()
            if opponent.status == OpponentStatus.DEFEATED or multiplier <= 0 or not profiles:
                return []
            results, _landed = self._apply_profiles_to_target(
                opponent,
                profiles,
                None,
                sl=sl,
                multiplier=multiplier,
                effective_power=effective_power,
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
            audience=_resolve_combat_cast_audience(self.participant, self.action.focused_action),
        )
        return detonation.damage_results

    def _profile_damage(  # noqa: PLR0913
        self,
        profile: AbstractDamageProfile,
        weapon: WeaponContribution | None,
        target: CombatOpponent,
        *,
        sl: int,
        multiplier: Decimal,
        effective_power: int,
        budget_bonus: int = 0,
        technique_bonus: TechniqueDamageBonus,
        target_soak: int = 0,
    ) -> tuple[int, DamageType | None]:
        """Scaled damage + effective damage_type for one profile (0 if it skips).

        Returns ``(0, None)`` when the profile's minimum_success_level exceeds
        ``sl``; otherwise folds the equipped weapon's contribution, a CHARGE
        maneuver's Charge damage effect (#1843, #4783; the base doubled for a LANCE),
        the caster's modifiers on this technique's damage (#4822), and the target's
        Property-driven damage bonus (#1793) into the formula budget, then applies the
        success-level multiplier and the attacker's
        condition damage-dealt percent for the profile's type (#4742). Budget
        is floored at 0 after the (possibly negative) property bonus, and the
        result at 0 after the (possibly negative) percent.

        ``budget_bonus`` is a flat amount added to the budget right after the
        weapon augment, before the CHARGE and property bonuses and the floor: a
        vow added effect's thread-level ``damage_bonus`` (#4581). Default 0.

        ``technique_bonus`` is the cast's modifiers on this technique's damage (#4822), built once
        per cast by ``_apply_damage``. A modifier counts when every scope it sets matches the
        cast and this profile's resolved damage type, once per profile, so a technique with two
        profiles gains it twice.

        ``target_soak`` is ``target``'s soak (``target_soak_of``, #4892), read before each
        profile by ``_apply_profiles_to_target``: a modifier with the target's soak input reads
        it, in the technique's damage and in a Charge's.
        """
        from world.conditions.services import (  # noqa: PLC0415
            resolved_damage_type,
            scaled_outgoing_damage,
        )
        from world.mechanics.services import property_damage_bonus  # noqa: PLC0415

        if sl < profile.minimum_success_level:
            return 0, None
        budget = profile.compute_damage_budget(
            effective_power=effective_power,
            success_level=sl,
        )
        budget, profile_damage_type = _weapon_augmented_budget(
            profile, budget, weapon, self.participant.character_sheet
        )
        budget += budget_bonus
        # A cast at a volatile object is never a charge (#4154), whatever the row's maneuver.
        if (
            self.action.maneuver == CombatManeuver.CHARGE
            and self.action.volatile_object_target_id is None
        ):
            from world.items.constants import GearArchetype  # noqa: PLC0415

            character = self.participant.character_sheet.character
            budget += _charge_effect(
                self.participant.character_sheet,
                ManeuverEffectKey.CHARGE_DAMAGE,
                lance=_equipped_weapon_archetype(character) == GearArchetype.LANCE,
                kind_wide=False,
                inputs=DerivedInputs(target_soak=target_soak),
            )
        # Untyped damage is Physical (#4742), for the bonus below and the attacker's
        # own damage-dealt rows (a smoke form's Physical -75 leaves Fire untouched).
        profile_damage_type = resolved_damage_type(profile_damage_type)
        technique_total = technique_bonus.for_type(
            profile_damage_type.pk if profile_damage_type is not None else None,
            target.objectdb,
            target_soak,
        )
        budget = max(
            0,
            budget + technique_total + property_damage_bonus(target.objectdb, profile_damage_type),
        )
        scaled = scaled_outgoing_damage(
            self.participant.character_sheet.character,
            int(budget * multiplier),
            profile_damage_type,
        )
        return scaled, profile_damage_type

    def _apply_conditions(
        self,
        check_result: CheckResult,
        *,
        effective_power: int,
        fired_vow_effects: Sequence[FiredVowEffect] = (),
    ) -> tuple[list[AppliedConditionResult], list[RemovedConditionResult]]:
        """Apply technique-authored conditions to appropriate targets.

        Resolves each ConditionTargetKind (SELF/ALLY/ENEMY) to a concrete list
        of ObjectDBs, builds the ``targets_by_kind`` mapping, and delegates to
        the shared ``apply_technique_conditions`` service — then runs the
        ``remove_technique_conditions`` dispel sibling over the same resolved
        targets (#1585).

        For AREA / FILTERED_GROUP techniques the ENEMY slot is expanded to ALL
        active (non-DEFEATED) opponents in ``_resolved_opponent_targets()`` rather
        than just the single ``focused_opponent_target``.

        ``effective_power`` is the cast's power (the power ledger's total, pull bumps included)
        computed by ``__call__`` and forwarded here.

        ``fired_vow_effects`` are the vow added effects riding this cast (#4581).
        Their conditions, treatments and removals run through
        ``apply_vow_effect_payloads`` over the same ``targets_by_kind``, after
        the technique's own treatments and before its own removals; their
        applied and removed results join the returned lists.

        Returns:
            ``(applied, removed)`` — the apply results and the dispel results, both
            over the same resolved ``targets_by_kind``.
        """
        from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415
        from world.magic.services.condition_application import (  # noqa: PLC0415
            apply_technique_conditions,
            remove_technique_conditions,
        )

        technique = self.action.focused_action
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

    def _apply_penetration(self, combat_ledger: PowerLedger) -> tuple[PowerLedger, bool]:
        """Run the penetration-vs-resistance contest (#639) against the ward.

        The penetration difficulty is the focused opponent's
        ``barrier_strength`` (the ward ONLY — damage-type resistance is soaked
        once downstream in ``apply_damage_to_opponent``; never consumed here).

        Caster-side modifiers flow through ``collect_check_modifiers`` (the
        same seam as the offense check), so condition/equipment and
        check-scoped CharacterModifier sources all apply (#767).

        Returns ``(ledger, bounced)``:

        - No focused opponent / no barrier (None or 0) → UNOPPOSED: returns
          the ledger unchanged and ``bounced=False``, rolls NO check, adds NO
          entry. Inert for every existing combat path (those targets carry no
          barrier) — a zero-power unwarded cast still flows to its base_damage.
        - factor == 0 → bounce: a PENETRATION ``set 0`` entry and
          ``bounced=True`` (the caller short-circuits damage/conditions).
        - pct == 0 (factor 1.00, clean penetration) → a PENETRATION ``set``
          entry with the unchanged total and ``bounced=False``. Power is
          unmodified, but the entry lets narration distinguish a
          warded-but-cleanly-penetrated cast from an unwarded one.
        - pct != 0 (partial or overpenetration) → a PENETRATION ``multiply``
          entry by ``(factor - 1) * 100`` pct and ``bounced=False``.
        """
        from world.conditions.services import get_penetration_factor  # noqa: PLC0415
        from world.magic.constants import PowerStage  # noqa: PLC0415
        from world.magic.types.power_ledger import PowerLedgerBuilder  # noqa: PLC0415

        target = self.action.focused_opponent_target
        ward = (target.barrier_strength or 0) if target is not None else 0
        if ward <= 0:
            return combat_ledger, False

        caster = self.participant.character_sheet.character
        pen_check_type = get_penetration_check_type()
        # The penetration roll keeps its own check type and adds only the cast's skill
        # terms (the technique skill), the same terms the offense roll carries.
        pen_extra_traits = self.offense_extra_traits
        # Mirror _roll_check: route through the shared modifier seam so the
        # penetration contest honors condition / rollmod / equipment
        # and CHARACTER (#767, e.g. "+penetration vs warded foes") sources.
        # Effort and pull bonuses stay offense-only, exactly as #639 decided.
        pen_breakdown = _svc.collect_check_modifiers(
            self.participant.character_sheet,
            pen_check_type,
            scene=self.participant.encounter.scene,
            extra_traits=pen_extra_traits,
        )
        # #2536 Task 5 review fix: thread the same live round context the
        # offense check gets (_roll_check) — same class, same self.participant,
        # same target resolution. A future CHECK_BONUS perk scoped to the
        # penetration CheckType must not silently never fire just because this
        # sibling roll skipped the seam every other combat check now honors.
        from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
        from world.covenants.perks.context import SituationContext  # noqa: PLC0415

        situation_ctx = SituationContext(
            holder=self.participant.character_sheet,
            subject=self.participant.character_sheet,
            target=_resolve_primary_target_sheet(self.action),
            resolution=CombatRoundContext(self.participant),
        )
        # #2707 decision 6: additive on top of the authored ward -- the level
        # term never replaces barrier_strength. A warded high-level mage is
        # harder to penetrate than a warded low-level one with the identical ward.
        pen_result = _svc.perform_check(
            caster,
            pen_check_type,
            target_difficulty=ward
            + level_opposition(pen_check_type, level=target.level, character=target.objectdb),
            extra_modifiers=pen_breakdown.extra_modifiers_total,
            situation_ctx=situation_ctx,
            extra_traits=pen_extra_traits,
        )
        spend_contributing_conditions(pen_breakdown)
        factor = get_penetration_factor(pen_result.success_level)
        builder = PowerLedgerBuilder.from_ledger(combat_ledger)
        if factor == 0:
            return builder.set_value(PowerStage.PENETRATION, "ward (bounced)", 0).build(), True
        pct = round((float(factor) - 1.0) * 100)
        if pct == 0:
            # Clean full penetration: record the event without changing power so
            # narration can distinguish a warded-but-cleanly-penetrated cast from
            # an unwarded one (which records NO entry at all).
            return (
                builder.set_value(
                    PowerStage.PENETRATION, "ward (penetrated)", combat_ledger.total
                ).build(),
                False,
            )
        return builder.multiply(PowerStage.PENETRATION, "ward", pct).build(), False

    def _fired_vow_effects(self, check_result: CheckResult) -> list[FiredVowEffect]:
        """The covenant vow added effects riding this cast (#4581).

        Read before the ward check so eligible vow profiles can bypass wards.
        This read spends nothing; firings are recorded only after an unbounced cast.
        ``[]`` when the action carries no technique, and ``[]`` below success
        level 1: the same gate that spends a once-per-round or once-per-fight
        row, so a cast that could not spend a row cannot use it either (a
        payload row authored with ``minimum_success_level=0`` would otherwise
        land on every partial success without ever being spent).
        """
        technique = self.action.focused_action
        if technique is None or (check_result.success_level or 0) < 1:
            return []
        from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
        from world.covenants.added_effects import vow_added_effects_for_cast  # noqa: PLC0415

        return vow_added_effects_for_cast(
            self.participant.character_sheet,
            technique,
            resolution=CombatRoundContext(self.participant),
            target=_resolve_primary_target_sheet(self.action),
        )

    def __call__(
        self,
        *,
        power: int,  # noqa: ARG002
        ledger: PowerLedger,
        extra_modifiers: int = 0,  # noqa: ARG002
    ) -> CombatTechniqueResolution:
        """Resolve the combat technique inner step.

        ``power`` is injected by ``use_technique`` after the PRE_CAST envelope
        (it equals stats.intensity including identity modifiers, and may have
        been further modified by a pre-cast MODIFY_PAYLOAD hook).  INTENSITY_BUMP
        pull bonuses from the current round are added on top inside this method
        so the final effective intensity = power + pull intensity bumps.

        ``ledger`` is the per-cast :class:`PowerLedger` carrying all stages up
        to and including the environment power-shift.  The resolver appends a
        ``COMBAT_PULL`` stage for the INTENSITY_BUMP bonuses sourced from active
        :class:`~world.combat.models.CombatPull` rows and builds a per-target
        ledger whose ``total`` equals the final effective intensity forwarded to
        damage and condition resolution.
        """
        from world.magic.constants import PowerStage  # noqa: PLC0415
        from world.magic.types.power_ledger import PowerLedgerBuilder  # noqa: PLC0415

        pull_bonus = self._sum_intensity_bump_pulls()
        combat_ledger = (
            PowerLedgerBuilder.from_ledger(ledger)
            .add(PowerStage.COMBAT_PULL, "combat pulls", pull_bonus)
            .build()
        )
        check_result = self._roll_check()

        # Penetration-vs-resistance contest (#639): if the focused target has a
        # ward (barrier_strength > 0), the caster rolls a penetration check
        # against the ward and the resulting factor SCALES power before it
        # enters the unchanged damage/condition path. Unwarded targets are
        # unopposed — no check, no ledger entry, behavior identical to pre-#639.
        from world.covenants.added_effects import (  # noqa: PLC0415
            record_vow_effect_firings,
            vow_damage_profiles,
        )

        fired = self._fired_vow_effects(check_result)
        profiles = [(profile, 0) for profile in self._effective_damage_profiles()]
        profiles.extend(vow_damage_profiles(fired))
        bounced = False
        if not any(profile.bypasses_wards for profile, _ in profiles):
            combat_ledger, bounced = self._apply_penetration(combat_ledger)
        effective_power = combat_ledger.total

        if bounced:
            # Bounced off the ward: no damage, no conditions. The returned
            # ledger still records the bounce so narration can pose it. (A
            # legitimately zero-power UNWARDED cast does NOT take this path —
            # it still flows to base_damage downstream.)
            return CombatTechniqueResolution(
                check_result=check_result,
                damage_results=[],
                applied_conditions=[],
                pull_flat_bonus=self.pull_flat_bonus,
                scaled_damage=0,
                power_ledger=combat_ledger,
            )

        damage_results = self._apply_damage(
            check_result, effective_power=effective_power, profiles=profiles
        )
        applied_conditions, removed_conditions = self._apply_conditions(
            check_result, effective_power=effective_power, fired_vow_effects=fired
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
            power_ledger=combat_ledger,
            removed_conditions=removed_conditions,
            morale_shifts=morale_shifts,
        )
