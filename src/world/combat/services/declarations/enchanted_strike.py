"""A weapon technique cast into a Strike (#5026): an enchanted Strike.

A weapon technique (one with a damage profile that uses the equipped weapon) is cast into
one Strike, from the Strike's "Enchant with" row; there is no second way to cast one. It is
a per-hit cast: the technique's cost is paid through ``use_technique`` on every attack, hit
or miss, and an overspend goes through the existing deficit and soulfray path behind the
accept box. Nothing lasts past the attack.

Order (spec Decision 8): pay the cast (the ``use_technique`` envelope), roll the technique,
roll the hit with the technique's to-hit line in it, then on a hit roll the Strike's damage
and apply each part.

Two rolls (owner ruling). The **technique roll** is the technique's magic check (its check
type, its technique skill and the caster's Path stats (#5394), plus the combat pull),
unopposed, and nothing else: no intensity, bond, wind, effort, fatigue, style or
compulsion term, which all belong to the hit roll. Its power and success level set every
addition through the formulas techniques already use: the to-hit line
(``Technique.strike_to_hit_size`` valued from the to-hit lane at the cast's level) and each
typed damage part (its slice of the Strike's one damage level, which its profile's size
and the technique-scoped damage modifiers raise, read at the Strike's impact roll and
mitigated by the target's toughness, #5424). The **hit roll** is the Strike's own, unchanged,
plus that one labelled line.

A failed technique roll still pays; the additions that need a success do not appear, and
the Strike goes on as a plain Strike.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from world.checks.constants import CombatRollKind, ModifierLane, ModifierSourceKind
from world.checks.types import ModifierBreakdown, ModifierContribution
from world.combat.constants import ActionCategory, PullBurnAction
from world.traits.constants import TraitType

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.types import CheckResult, RollSnapshot
    from world.combat.models import CombatOpponent, CombatParticipant, CombatRoundAction
    from world.combat.services.damage_level import DamageGatherer, DamageLevel, ImpactRoll
    from world.combat.services.declarations.strike import StrikeLanding, StrikeRoll
    from world.combat.services.techniques.technique_resolver import (
        CombatTechniqueResolver,
        PartPlan,
        TechniqueDamageBonus,
    )
    from world.combat.types import ActionOutcome, StrikeWeapon
    from world.conditions.models import DamageType
    from world.magic.models import Resonance, Technique
    from world.magic.models.techniques import AbstractDamageProfile
    from world.magic.types import CastCheck
    from world.magic.types.power_ledger import PowerLedger


@dataclass(frozen=True)
class TypedPart:
    """One damage part an enchantment adds to a landed Strike (#5026).

    ``damage_type`` None means the part joins the weapon's (an untyped weapon profile).
    ``profile`` carries the authored per-hit controls (execute) a typed part is applied with,
    as the profile's own hit in a cast would be. A part that joins the weapon's takes them
    through ``StrikeEnchantment.weapon_pierce``.
    """

    amount: int
    damage_type: DamageType | None
    profile: AbstractDamageProfile
    mitigation_ratio: Decimal = Decimal(1)


@dataclass(frozen=True)
class WeaponPierce:
    """What an enchantment's weapon-using profiles do to the Strike's weapon part (#5424).

    The profile's authored controls reach the weapon part as they reach ``_apply_weapon_part``
    in a cast: ``ignores_toughness`` (the profile's ``ignores_soak``) takes no mitigation off,
    ``resistance_shift`` takes that many points off the target's resistance, and
    ``bypasses_wards`` skips the target's barrier pool.

    ``execute_missing_health_multiplier`` scales the weapon part up as the target's health
    runs low (#2643). An untyped weapon profile's damage joins the weapon's part and is
    applied with it; a typed one's multiplier reaches the weapon part as well as the typed
    part it adds.
    """

    ignores_toughness: bool = False
    resistance_shift: int = 0
    bypasses_wards: bool = False
    execute_missing_health_multiplier: Decimal = Decimal(0)


@dataclass
class StrikeEnchantment:
    """A technique cast into one Strike, rolled: what it adds to that Strike (#5026)."""

    technique: Technique
    display_name: str
    check_type: CheckType
    roll: CheckResult
    skill_name: str
    skill_rating: int | None
    to_hit: int
    resolver: CombatTechniqueResolver
    technique_bonus: TechniqueDamageBonus
    profiles: list[tuple[AbstractDamageProfile, int]]
    effective_power: int
    # What made the technique's cast stronger. It raises the Strike's damage level (#5671).
    power_ledger: PowerLedger
    # Set once the cast has settled, for the technique roll's row.
    anima_cost: int = 0
    added_types: list[str] = field(default_factory=list)
    # Each typed part's amount as the technique roll set it, before the target's armor and
    # resistance, by type word; filled when the Strike lands (``typed_parts``).
    part_amounts: dict[str, int] = field(default_factory=dict)
    # The caster's place condition penalty on the technique roll (#3771), as condition lines.
    place_lines: list[ModifierContribution] = field(default_factory=list)

    @property
    def to_hit_contribution(self) -> ModifierContribution:
        """The one line the technique adds to the hit roll, labelled with the technique."""
        return ModifierContribution(
            source_kind=ModifierSourceKind.TECHNIQUE,
            source_label=self.display_name,
            value=self.to_hit,
        )

    def weapon_pierce(self) -> WeaponPierce:
        """The controls of the profiles that deal the weapon's damage, joined into one.

        A profile uses the weapon when it has ``uses_equipped_weapon``: a typed one splits the
        weapon's part off and an untyped one joins it, and either way its controls belong to
        the weapon's part. The Strike has one weapon part, so any profile that ignores
        toughness or bypasses wards does, and the largest resistance shift counts.

        The execute multiplier of either kind scales the weapon's part, and the largest
        counts. A typed profile's own part keeps its own multiplier (``_apply_typed_parts``).
        """
        weapon_profiles = [
            profile
            for profile, _ in self.profiles
            if profile.uses_equipped_weapon
            and profile.deals_damage
            and self.roll.success_level >= profile.minimum_success_level
        ]
        return WeaponPierce(
            ignores_toughness=any(profile.ignores_soak for profile in weapon_profiles),
            resistance_shift=max(
                (profile.resistance_shift for profile in weapon_profiles), default=0
            ),
            bypasses_wards=any(profile.bypasses_wards for profile in weapon_profiles),
            execute_missing_health_multiplier=max(
                (profile.execute_missing_health_multiplier for profile in weapon_profiles),
                default=Decimal(0),
            ),
        )

    def typed_plans(
        self, target: CombatOpponent, weapon_type: DamageType | None, gatherer: DamageGatherer
    ) -> list[PartPlan]:
        """Each damage part the enchantment adds to a landed Strike on ``target``, before its
        level is read.

        One plan per profile that reaches its minimum success level on the technique roll. A
        plan carries what the part adds on its own, its technique's size and the
        technique-scoped damage modifiers. The Strike joins them with its weapon's part under
        the Strike's ``gatherer``, so the base level and the boosts count once and every part
        takes its share of one damage level (#5424).
        """
        success_level = self.roll.success_level
        self.technique_bonus.read_opponent(target.objectdb)
        return [
            self.resolver.plan_profile(
                profile,
                None,
                target,
                gatherer=gatherer,
                weapon_item=None,
                budget_bonus=budget_bonus,
                technique_bonus=self.technique_bonus,
                joined_type=weapon_type,
            )
            for profile, budget_bonus in self.profiles
            if success_level >= profile.minimum_success_level and profile.deals_damage
        ]

    def typed_parts(
        self,
        plans: list[PartPlan],
        levels: list[DamageLevel],
        target: CombatOpponent,
        impact: ImpactRoll,
    ) -> list[TypedPart]:
        """Each of the ``plans`` as the damage it deals: its slice of the hit's level read at
        the Strike's impact roll (``impact``) and mitigated by the target's toughness to its
        type.

        A profile with no damage type of its own that uses the weapon joins the weapon's part,
        so its type comes back as None.
        """
        parts: list[TypedPart] = []
        for plan, level in zip(plans, levels, strict=True):
            profile = plan.profile
            joins_weapon = profile.damage_type is None and profile.uses_equipped_weapon
            result = self.resolver.part_damage(plan, level, target, impact=impact)
            amount, part_type = result.amount, result.damage_type
            if amount <= 0:
                continue
            parts.append(
                TypedPart(
                    amount,
                    None if joins_weapon else part_type,
                    profile,
                    result.mitigation_ratio,
                )
            )
            if not joins_weapon and part_type is not None:
                word = part_type.name.lower()
                self.part_amounts[word] = self.part_amounts.get(word, 0) + amount
        return parts

    def roll_row(self) -> StrikeRoll:
        """The technique roll as the first of the Strike's recorded rows."""
        from world.checks.types import RollSnapshot  # noqa: PLC0415

        snapshot: RollSnapshot = RollSnapshot(
            weapon_label=self.display_name,
            weapon_kind="",
            stat_label=self.skill_name,
            against_label=str(self.anima_cost),
        )
        pull_lines = (
            [
                ModifierContribution(
                    source_kind=ModifierSourceKind.PULL,
                    source_label="Combat pull",
                    value=self.resolver.pull_flat_bonus,
                )
            ]
            if self.resolver.pull_flat_bonus
            else []
        )
        return (
            self.check_type,
            ModifierBreakdown(contributions=[*pull_lines, *self.place_lines]),
            self.result_line(),
            self.skill_rating,
            snapshot,
            CombatRollKind.TECHNIQUE,
            self.roll,
        )

    def result_line(self) -> str:
        """ "Success: +2 to hit, 4 fire", "Success: +2 to hit, fire damage" (a miss), or
        "Failure: nothing added"."""
        added: list[str] = []
        if self.to_hit:
            added.append(f"+{self.to_hit} to hit")
        # "4 fire" once the blow landed and the amount is known; "fire damage" on a miss.
        added.extend(
            f"{self.part_amounts[word]} {word}" if word in self.part_amounts else f"{word} damage"
            for word in self.added_types
        )
        outcome = self.roll.outcome_name
        return f"{outcome}: {', '.join(added)}" if added else f"{outcome}: nothing added"


def _technique_skill(sheet: object, cast_check: CastCheck) -> tuple[str, int | None]:
    """The technique skill the cast adds (its name and the caster's rating), or ("", None).

    The skill is the SKILL-type term, wherever it sits: a magic check's terms also carry
    the Path's stats (#5394), so it is never read by position.
    """
    from world.traits.models import CharacterTraitValue  # noqa: PLC0415

    trait = next(
        (
            term.trait
            for term in cast_check.extra_traits
            if term.trait.trait_type == TraitType.SKILL
        ),
        None,
    )
    if trait is None:
        return "", None
    rating = (
        CharacterTraitValue.objects.filter(character=sheet, trait=trait)
        .values_list("value", flat=True)
        .first()
    )
    return trait.name, rating


def _place_penalty_lines(
    sheet: CharacterSheet, check_type: CheckType
) -> list[ModifierContribution]:
    """What the caster's place condition adds to this cast's roll (#3771), one line for each
    condition, named as every condition line is. The only condition lines the technique roll
    takes. Empty outside the cast's ``place_cast_scope``."""
    from world.conditions.services import condition_contributions  # noqa: PLC0415
    from world.magic.models import AffinityInteraction  # noqa: PLC0415

    place_conditions = AffinityInteraction.objects.place_condition_affinities()
    if not place_conditions:
        return []
    place_instance_ids = {
        instance.pk
        for instance in sheet.character.conditions.active()
        if instance.condition_id in place_conditions
    }
    return [
        line
        for line in condition_contributions(sheet, check_type)
        if line.condition_instance_id in place_instance_ids and line.value
    ]


def strike_to_hit(technique: Technique, *, effective_power: int, success_level: int) -> int:
    """What ``technique`` adds to the Strike's hit roll (#5026): its ``strike_to_hit_size``
    valued from the to-hit lane at the level its cast resolves to, the same valuation a sized
    buff uses. 0 with no size, on a failed technique roll, or where no row covers it."""
    from world.checks.modifier_values import load_value_table  # noqa: PLC0415
    from world.magic.services.modifier_sizing import load_cast_level_table  # noqa: PLC0415

    size = technique.strike_to_hit_size
    if size is None or success_level < 1:
        return 0
    level = load_cast_level_table().level_for(
        effective_power=effective_power, success_level=success_level
    )
    if level is None:
        return 0
    return load_value_table(ModifierLane.TO_HIT).value(level, size) or 0


@dataclass
class EnchantedStrikeCast:
    """The ``resolve_fn`` ``use_technique`` runs once the cast is paid (#5026).

    Rolls the technique, then lands the Strike with what it added. Returns a
    ``CombatTechniqueResolution`` whose ``check_result`` is the technique roll, so a
    control mishap reads the cast's own roll.
    """

    participant: CombatParticipant
    action: CombatRoundAction
    target: CombatOpponent
    weapon: StrikeWeapon
    strike_check_type: CheckType
    cast_check: CastCheck
    display_name: str
    # The one resonance the cast is worked in (#5231), for resonance-scoped modifiers.
    cast_resonance: Resonance | None = None
    enchantment: StrikeEnchantment | None = None
    landing: StrikeLanding | None = None
    fired: list = field(default_factory=list)

    def __call__(
        self,
        *,
        power: int,  # noqa: ARG002 - the ledger carries it
        ledger: PowerLedger,
        extra_modifiers: int = 0,  # noqa: ARG002 - the pull is on the technique roll
    ) -> object:
        from world.combat.services.declarations.strike import land_strike  # noqa: PLC0415
        from world.combat.services.techniques.intensity import (  # noqa: PLC0415
            _sum_active_flat_bonuses,
        )
        from world.combat.services.techniques.technique_resolver import (  # noqa: PLC0415
            CombatTechniqueResolver,
            TechniqueDamageBonus,
        )
        from world.combat.types import CombatTechniqueResolution  # noqa: PLC0415
        from world.conditions.services import (  # noqa: PLC0415
            place_cast_scope,
            tapered_condition_total,
        )
        from world.covenants.added_effects import (  # noqa: PLC0415
            record_vow_effect_firings,
            vow_damage_profiles,
        )

        sheet = self.participant.character_sheet
        technique = self.action.focused_action
        resolver = CombatTechniqueResolver(
            participant=self.participant,
            action=self.action,
            pull_flat_bonus=_sum_active_flat_bonuses(
                self.participant, technique=technique, cast_check=self.cast_check
            ),
            fatigue_category=ActionCategory.PHYSICAL,
            offense_check_type=self.cast_check.check_type,
            offense_check_fn=None,
            cast_resonance=self.cast_resonance,
            offense_extra_traits=self.cast_check.extra_traits,
        )
        place_lines = _place_penalty_lines(sheet, self.cast_check.check_type)
        technique_roll = self._roll_technique(
            resolver, place_penalty=tapered_condition_total(place_lines)
        )
        fired = resolver._fired_vow_effects(technique_roll)  # noqa: SLF001 - the cast's vows
        self.fired = fired
        profiles = [
            (profile, 0)
            for profile in resolver._effective_damage_profiles()  # noqa: SLF001 - its profiles
        ]
        profiles.extend(vow_damage_profiles(fired))
        effective_power = ledger.total
        skill_name, skill_rating = _technique_skill(sheet, self.cast_check)
        self.enchantment = StrikeEnchantment(
            technique=technique,
            display_name=self.display_name,
            check_type=self.cast_check.check_type,
            roll=technique_roll,
            skill_name=skill_name,
            skill_rating=skill_rating,
            to_hit=strike_to_hit(
                technique,
                effective_power=effective_power,
                success_level=technique_roll.success_level,
            ),
            resolver=resolver,
            # Kind-wide damage modifiers reach the Strike once, through its weapon part.
            technique_bonus=TechniqueDamageBonus.for_cast(
                sheet,
                technique,
                technique_scoped_only=True,
                cast_resonance=self.cast_resonance,
            ),
            profiles=profiles,
            effective_power=effective_power,
            power_ledger=ledger,
            place_lines=place_lines,
        )
        # The hit roll is the weapon's, not the cast's: the technique roll above took the
        # place condition's penalty, so the Strike passes no affinity (#3771).
        with place_cast_scope(sheet.character.pk, None, frozenset()):
            self.landing = land_strike(
                self.participant,
                self.action,
                self.target,
                self.weapon,
                self.strike_check_type,
                self.enchantment,
            )
        applied: list = []
        removed: list = []
        morale_shifts: list = []
        # The technique's conditions and morale ride the blow: they land only when the
        # Strike does, at the technique roll's success level, as a cast's own do. A limited
        # vow effect is spent only by a Strike that landed it. A treatment among them rolls its
        # own check and mends its authored amounts: a Strike's technique roll is not a cast
        # roll a heal rides (#5424), so no ``cast_roll`` is passed.
        if self.landing.landed:
            applied, removed = resolver._apply_conditions(  # noqa: SLF001 - its conditions
                technique_roll, effective_power=effective_power, fired_vow_effects=fired
            )
            morale_shifts = resolver._apply_morale(  # noqa: SLF001 - its morale row
                technique_roll, effective_power=effective_power
            )
            if technique_roll.success_level >= 1:
                record_vow_effect_firings(fired, encounter=self.participant.encounter)
        if technique_roll.success_level >= 1:
            from world.magic.services.effect_handlers import (  # noqa: PLC0415
                manifest_bound_entity,
            )

            manifest_bound_entity(participant=self.participant, technique=technique)
        return CombatTechniqueResolution(
            check_result=technique_roll,
            damage_results=list(self.landing.damage_results),
            applied_conditions=applied,
            pull_flat_bonus=resolver.pull_flat_bonus,
            scaled_damage=self.landing.damage_dealt or 0,
            power_ledger=ledger,
            removed_conditions=removed,
            morale_shifts=morale_shifts,
        )

    def _roll_technique(
        self, resolver: CombatTechniqueResolver, *, place_penalty: int
    ) -> CheckResult:
        """The technique roll: the magic check, unopposed, with the combat pull, the
        check's own terms (the technique skill and the caster's Path stats, #5394) and
        the caster's place condition penalty (#3771) only (the
        "Counted once" table: every other term is the hit roll's).

        It is this attack's attack roll for a perk's "Applies to" (#5092), so a perk
        scoped to attack rolls answers here, and only such a perk; the hit roll then
        takes none. An unscoped or check-type perk and every outcome guarantee stay the
        hit roll's, counted once (ADR-5026).
        """
        from world.combat import services as _svc  # noqa: PLC0415
        from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
        from world.combat.services.techniques.technique_targets import (  # noqa: PLC0415
            _resolve_primary_target_sheet,
        )
        from world.covenants.perks.constants import PerkRollKind  # noqa: PLC0415
        from world.covenants.perks.context import SituationContext  # noqa: PLC0415

        sheet = self.participant.character_sheet
        return _svc.perform_check(
            sheet.character,
            self.cast_check.check_type,
            target_difficulty=0,
            extra_modifiers=resolver.pull_flat_bonus + place_penalty,
            extra_traits=self.cast_check.extra_traits,
            situation_ctx=SituationContext(
                holder=sheet,
                subject=sheet,
                target=_resolve_primary_target_sheet(self.action),
                resolution=CombatRoundContext(self.participant),
                roll_kind=PerkRollKind.ATTACK,
                roll_kind_perks_only=True,
            ),
        )


def resolve_enchanted_strike(
    participant: CombatParticipant,
    action: CombatRoundAction,
    outcome: ActionOutcome,
    weapon: StrikeWeapon,
    check_type: CheckType,
) -> ActionOutcome:
    """Resolve a Strike with a technique cast into it (#5026).

    The cast is paid through ``use_technique``, which runs the whole Strike inside its
    envelope: anima (and resonance where the cast takes it) on every attack, hit or miss;
    an overspend through the deficit and soulfray path. If the cast is stopped before it
    goes off (Soulfray worsened since the declaration and the risk was not accepted, or a
    pre-cast trigger), nothing is paid and the Strike goes on as a plain Strike.
    """
    from django.db import transaction  # noqa: PLC0415

    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.combat.services.combos.combo_outcome import _apply_combo_rider  # noqa: PLC0415
    from world.combat.services.damage.vulnerability import (  # noqa: PLC0415
        _vulnerability_intensity_bonus,
    )
    from world.combat.services.declarations.strike import (  # noqa: PLC0415
        finish_strike,
        land_strike,
    )
    from world.combat.services.techniques.intensity import is_miss  # noqa: PLC0415
    from world.combat.services.techniques.technique_targets import (  # noqa: PLC0415
        _build_affected_targets,
        _resolve_primary_target_sheet,
    )
    from world.magic.services import use_technique  # noqa: PLC0415
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415
    from world.magic.services.perk_casts import (  # noqa: PLC0415
        perk_intensity_delta,
    )
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        technique_display_name,
    )
    from world.magic.specialization.services import cast_resonance_for  # noqa: PLC0415

    character = participant.character_sheet.character
    technique = action.focused_action
    target = action.focused_opponent_target
    display_name = technique_display_name(character, technique)
    cast_check = resolve_cast_check(character, technique)
    if cast_check is None or technique.action_template_id is None:
        message = f"Your {display_name} cannot be cast into a Strike. You strike without it."
        transaction.on_commit(lambda: character.msg(message))
        landing = land_strike(participant, action, target, weapon, check_type)
        finish_strike(participant, action, outcome, weapon, target, landing)
        return outcome

    # A Strike names no resonance (#5231): an enchanted Strike is always worked in the default
    # one, the Gift thread's leading resonance or a worn alternate self's. The cast carries that
    # resonance so the effect's resonance-scoped targets follow it, and use_technique is given
    # none to prefer.
    cast = EnchantedStrikeCast(
        participant=participant,
        action=action,
        target=target,
        weapon=weapon,
        strike_check_type=check_type,
        cast_check=cast_check,
        display_name=display_name,
        cast_resonance=cast_resonance_for(character, technique),
    )
    use = use_technique(
        character=character,
        technique=technique,
        resolve_fn=cast,
        confirm_soulfray_risk=action.confirm_soulfray_risk,
        combat_burn_for=PullBurnAction.CAST,
        targets=_build_affected_targets(participant, action),
        lethal=participant.encounter.is_lethal,
        # #5347: the Abyss burned past the safe amount costs only resonance in a fight
        # nobody can die in.
        surplus_waived=not participant.encounter.is_lethal,
        cast_check=cast_check,
        power_intensity_bonus=perk_intensity_delta(character, technique)
        + _vulnerability_intensity_bonus(action),
        situation_ctx=CombatRoundContext(participant),
        target_sheet=_resolve_primary_target_sheet(action),
    )
    if not use.confirmed or cast.landing is None or cast.enchantment is None:
        # Stopped before it went off: nothing paid, and the blow lands plain.
        message = f"Your {display_name} falters before it can be cast. You strike without it."
        transaction.on_commit(lambda: character.msg(message))
        landing = land_strike(participant, action, target, weapon, check_type)
        finish_strike(participant, action, outcome, weapon, target, landing)
        return outcome

    enchantment = cast.enchantment
    enchantment.anima_cost = use.anima_cost.effective_cost
    enchantment.added_types = _authored_types(enchantment)
    # The technique roll's row is the first recorded; refresh it now the cost is known.
    cast.landing.rolls[0] = enchantment.roll_row()
    if action.combo_upgrade and target is not None and not is_miss(cast.landing.hit.success_level):
        # A combo slot this enchanted Strike filled adds its rider, as a cast's does, and
        # only when the Strike's hit roll landed (#5424).
        _apply_combo_rider(participant, action, target, outcome)
    finish_strike(
        participant,
        action,
        outcome,
        weapon,
        target,
        cast.landing,
        enchantment=display_name,
    )
    return outcome


def _authored_types(enchantment: StrikeEnchantment) -> list[str]:
    """The typed parts the enchantment adds, by its profiles' types, for a Strike that
    missed or dealt none of them: what the technique roll set up, not what landed."""
    words: list[str] = []
    for profile, _bonus in enchantment.profiles:
        if profile.damage_type is None:
            continue
        if enchantment.roll.success_level < profile.minimum_success_level:
            continue
        word = profile.damage_type.name.lower()
        if word not in words:
            words.append(word)
    return words
