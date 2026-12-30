"""The damage level, the impact roll against toughness, and mitigation (#5424).

Damage is a level, not a summed budget. Every source of damage adds a part of a level, the sum
is read once from the staff-set damage range, and a flat share comes off for the target's
toughness:

1. ``gather_damage_level`` adds the attacker's own points (as one level, where points become a
   level), the technique's size, the weapon's level and every boost (``collect_level_terms``).
2. ``roll_impact`` rolls the attacker against the target's toughness, averaged across the
   hit's damage types weighted by each part's size (``hit_toughness``). A landed attack floors the
   roll (``impact_floor``): a crit makes it at least a Success, a Success at least a Partial
   Success. The roll's grade adds a share of a level (``impact_share``).
3. ``resolve_impact`` reads the damage inside the range at the final level, partway given by
   the impact roll's own roll (``roll_fraction``, no new random roll), and takes off
   ``mitigation_percent(damage level - toughness)``.

An NPC never rolls. Its blow is its level plus the attack's own strength in levels
(``npc_damage_level``), and the defender's toughness takes the mitigation.

``toughness_level`` is the one place a target's toughness is worked out: a player character's
level and boosts, an NPC's level, tier offset, resistance profile and conditions, lowered by a
vulnerability window.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise
from typing import TYPE_CHECKING

from core.table_cache import cached_table_rows
from world.checks.constants import (
    CRITICAL_SUCCESS_TIER_MIN_LEVEL,
    LevelTarget,
    ModifierLane,
    ModifierSize,
    ModifierSourceKind,
)
from world.checks.exceptions import ModifierConfigError
from world.checks.levels import (
    LevelTerm,
    damage_range,
    level_share,
    points_to_level_share,
    points_to_rank,
    value_at_level,
)
from world.checks.modifier_values import load_baselines
from world.checks.types import round_half_up
from world.mechanics.level_terms import (
    LevelTermContext,
    collect_level_terms,
    holder_level_of,
    try_level_share,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from evennia.objects.models import ObjectDB

    from actions.models.consequence_pools import ConsequencePool
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.types import CheckResult, ExtraTraitTerm
    from world.combat.models import CombatEncounter, CombatOpponent, ThreatPoolEntry
    from world.conditions.models import DamageType
    from world.items.models import ItemInstance
    from world.magic.models import Technique
    from world.magic.models.techniques import AbstractDamageProfile

#: Where inside a damage range a hit lands when no roll sets it (an NPC's blow, a forced roll).
MIDDLE_OF_RANGE = Decimal("0.5")


@dataclass(frozen=True)
class DamageLevel:
    """The one level of a hit, and the slice of its damage range one part of the hit takes.

    ``terms`` are every source of the hit and ``total`` their sum. ``span`` is where this part
    sits inside the hit's damage, from 0 to 1: a hit of one part spans the whole range, and a
    hit of several gives each part the slice its own size earns (``DamageGatherer.levels``).
    """

    terms: tuple[LevelTerm, ...]
    total: Decimal
    span: tuple[Decimal, Decimal] = (Decimal(0), Decimal(1))

    @classmethod
    def of(cls, terms: list[LevelTerm]) -> DamageLevel:
        """The damage level the ``terms`` add up to, with the whole range."""
        return cls(terms=tuple(terms), total=sum((t.levels for t in terms), Decimal(0)))

    @property
    def share(self) -> Decimal:
        """The share of the hit's damage this part takes."""
        return self.span[1] - self.span[0]


@dataclass(frozen=True)
class DamagePart:
    """What one damage part adds to a hit on its own (#5424).

    ``terms`` are its own size: a technique profile's ``damage_size`` and a weapon's level.
    ``modifier_points`` are the points the damage modifiers that reach this part add (a vow's
    stat scaling, a perk's damage rows, a Charge, the target's property bonus).
    """

    terms: tuple[LevelTerm, ...] = ()
    modifier_points: int = 0

    @property
    def size(self) -> Decimal:
        """Its own size, in levels."""
        return sum((t.levels for t in self.terms), Decimal(0))


@dataclass(frozen=True)
class ImpactRoll:
    """What an impact roll gives the hit: its grade, and where in the damage range it lands."""

    success_level: int
    fraction: Decimal

    @classmethod
    def of(cls, result: CheckResult) -> ImpactRoll:
        """The grade of ``result`` and the place its own roll picks in a range."""
        return cls(success_level=result.success_level or 0, fraction=roll_fraction(result))


@dataclass(frozen=True)
class ImpactResult:
    """What one hit came to: its level, the damage read from it, and what mitigation took."""

    damage_level: Decimal
    raw_damage: int
    mitigation_percent: Decimal
    damage: int

    @property
    def unmitigated_ratio(self) -> Decimal:
        """How much larger the damage was before mitigation took its share (1 when none did)."""
        return unmitigated_ratio(self.raw_damage, self.damage)


def unmitigated_ratio(unmitigated: int, mitigated: int) -> Decimal:
    """``unmitigated`` over ``mitigated``: what a second holder of a blow is shown (#5424).

    A reflected, redirected or interposed blow reaches its second holder as the blow before the
    first holder's toughness took its share, so the second holder mitigates it once by its own
    toughness. 1 when either amount is 0 or less, or mitigation took nothing.
    """
    if unmitigated <= 0 or mitigated <= 0:
        return Decimal(1)
    return max(Decimal(1), Decimal(unmitigated) / Decimal(mitigated))


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


def tier_toughness_levels(tier: str) -> Decimal:
    """The levels an opponent of ``tier`` adds to its toughness, read from the tier's row.

    A boss is extremely hard to damage outside a vulnerability window, though no harder to hit
    (#5424). The offset is the ``toughness_levels`` of the tier's ``OpponentTierTemplate``,
    read once and served from memory until a row is written. Raises ``ModifierConfigError``
    when the tier has no template row: nothing fills in a tier's offset.
    """
    from world.combat.models import OpponentTierTemplate  # noqa: PLC0415

    rows = cached_table_rows(
        OpponentTierTemplate,
        "toughness-levels",
        lambda: OpponentTierTemplate.objects.values_list("tier", "toughness_levels"),
    )
    for row_tier, levels in rows:
        if row_tier == tier:
            return Decimal(levels)
    msg = f"The opponent tier {tier!r} has no OpponentTierTemplate row."
    raise ModifierConfigError(msg)


def impact_share(success_level: int) -> Decimal:
    """The share of a level an impact roll of ``success_level`` adds to the damage level.

    The row at that success level, else the highest row below it; 0 with no row at or below.
    The table is read once and served from memory until a row is written.
    """
    from world.combat.models import ImpactGradeShare  # noqa: PLC0415

    rows = cached_table_rows(
        ImpactGradeShare,
        "all",
        lambda: ImpactGradeShare.objects.order_by("success_level").values_list(
            "success_level", "share"
        ),
    )
    at_or_below = [share for row_level, share in rows if row_level <= success_level]
    return Decimal(at_or_below[-1]) if at_or_below else Decimal(0)


def mitigation_percent(gap: Decimal) -> Decimal:
    """The percent of damage mitigation takes off, at ``gap`` (damage level minus toughness).

    Read between the two rows that bracket the gap, and held at the first or last row beyond
    the ends, so a hit far above toughness (or toughness lowered below nothing by a
    vulnerability) reads the bottom row. 0 with no rows. The table is read once and served from
    memory until a row is written.
    """
    from world.combat.models import MitigationByGap  # noqa: PLC0415

    rows = cached_table_rows(
        MitigationByGap,
        "all",
        lambda: MitigationByGap.objects.order_by("gap").values_list("gap", "percent"),
    )
    if not rows:
        return Decimal(0)
    if gap <= rows[0][0]:
        return Decimal(rows[0][1])
    if gap >= rows[-1][0]:
        return Decimal(rows[-1][1])
    for (low_gap, low_pct), (high_gap, high_pct) in pairwise(rows):
        if low_gap <= gap <= high_gap:
            span = Decimal(high_gap) - Decimal(low_gap)
            progress = (gap - Decimal(low_gap)) / span
            return Decimal(low_pct) + (Decimal(high_pct) - Decimal(low_pct)) * progress
    return Decimal(rows[-1][1])  # pragma: no cover - the bracket above always matches


def impact_floor(attack_success_level: int) -> int | None:
    """The lowest success level the impact roll may have after an attack of this grade.

    A crit on the attack makes the impact at least a Success; a Success makes it at least a
    Partial Success; a failed attack makes no impact roll at all.
    """
    if attack_success_level >= CRITICAL_SUCCESS_TIER_MIN_LEVEL:
        return 1
    if attack_success_level >= 1:
        return 0
    return None


def toughness_ceiling(npc_success_level: int) -> int | None:
    """The highest success level a defender's toughness roll may have against a blow of this grade.

    A blow that is an NPC Success caps the roll at Success, so it cannot crit; an NPC crit caps it
    at Partial Success, so the blow's damage level does not drop. A grade below Success caps
    nothing. A cap never helps the defender, the way ``impact_floor`` never helps her.
    """
    if npc_success_level >= CRITICAL_SUCCESS_TIER_MIN_LEVEL:
        return 0
    if npc_success_level >= 1:
        return 1
    return None


def roll_fraction(result: CheckResult) -> Decimal:
    """Where in a damage range a roll puts the hit: its own roll as a share of 100.

    A roll that carries none (a forced test outcome, an NPC's blow) lands in the middle.
    """
    if not result.effective_roll:
        return MIDDLE_OF_RANGE
    return min(Decimal(1), max(Decimal(0), Decimal(result.effective_roll) / Decimal(100)))


# ---------------------------------------------------------------------------
# The damage level
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DamageGatherer:
    """What every damage part of one attack shares, worked out once (#5424).

    ``base`` is the attacker's own level on the attack's check, and ``boosts`` are the boost
    terms (pulls, kindling, burned resonance, the vow's bonuses, a Charge). Each part of the
    attack (a weapon's, a technique's typed one) is a ``DamagePart``: what it adds on its own.
    ``levels`` joins the parts of one hit, so a cast at several targets with several parts reads
    the database once, not once per part.

    **Parts share one level** (maintainer ruling 2026-12-07). A hit has one damage level, and
    splitting a technique into parts never adds damage:

    - The hit's level is the base, every boost, the size of every part (a technique's
      ``damage_size``, a weapon's level) and the damage modifiers.
    - The hit's damage is read from the range of that level once. Each part takes the slice
      of it that its size earns: its own size over the sizes of all the parts. A part keeps
      its own damage type, so its slice meets that type's toughness and resistance alone.
    - A modifier that reaches a part counts in proportion to the part's slice, so a modifier
      every part carries (a Charge) counts once, and one that reaches a single part (a
      fire-only bonus) counts as that part's share.
    - A hit of one part gets exactly its own level and the whole range. Where no part has a
      size, the parts split the range evenly. A part with no size beside a part with one takes
      no slice.
    - The hit makes one impact roll, against the toughness of every part's type weighted by the
      same slices (``hit_toughness``), so the order the parts were authored in changes nothing.
    """

    sheet: CharacterSheet
    holder_level: int
    base: tuple[LevelTerm, ...]
    boosts: tuple[LevelTerm, ...]

    @classmethod
    def build(
        cls,
        sheet: CharacterSheet,
        context: LevelTermContext,
        *,
        check_type: CheckType,
        stat_override: str | int | None = None,
        extra_traits: tuple[ExtraTraitTerm, ...] = (),
    ) -> DamageGatherer:
        """The gatherer for ``sheet`` attacking by ``check_type`` in ``context``.

        The base is her own points on the check (stats, skills and the share a level gives,
        with no modifier), turned into a level once, so a boost counted as a term is never
        counted again inside it.
        """
        base = attacker_base_level(
            sheet, check_type, stat_override=stat_override, extra_traits=extra_traits
        )
        terms = (
            (LevelTerm(label="Attack", levels=base, source_kind=ModifierSourceKind.CHARACTER),)
            if base > 0
            else ()
        )
        return cls(
            sheet=sheet,
            holder_level=holder_level_of(sheet),
            base=terms,
            boosts=tuple(collect_level_terms(sheet, target=LevelTarget.DAMAGE, context=context)),
        )

    def part(
        self,
        *,
        technique: Technique | None = None,
        profile: AbstractDamageProfile | None = None,
        weapon: ItemInstance | None = None,
        weapon_percent: int = 100,
        modifier_points: int = 0,
    ) -> DamagePart:
        """One part's own sources:

        - ``technique``'s size at its level, when ``profile`` names a ``damage_size``;
        - ``weapon``'s level shifted by its quality, scaled by ``weapon_percent`` (a thrown
          weapon deals a share of it). A weapon adds to damage only; what it does to hit is
          an authored accuracy modifier on the attack roll;
        - ``modifier_points``: the points the character's damage modifiers add to this part,
          turned into a level at her level's width when the parts are joined.
        """
        terms = []
        technique_term = technique_level_term(technique, profile, self.holder_level)
        if technique_term is not None:
            terms.append(technique_term)
        weapon_term = weapon_level_term(weapon, self.holder_level, percent=weapon_percent)
        if weapon_term is not None:
            terms.append(weapon_term)
        return DamagePart(terms=tuple(terms), modifier_points=modifier_points)

    def levels(self, parts: Sequence[DamagePart]) -> list[DamageLevel]:
        """The damage level of each of a hit's ``parts``, in order: the one seam where parts join.

        Every part carries the hit's one level. Each also carries the slice of the hit's damage
        its size earns (``DamageLevel.span``), so the slices of all the parts fill the range
        exactly once.
        """
        if not parts:
            return []
        sizes = [part.size for part in parts]
        if not sum(sizes, Decimal(0)):
            sizes = [Decimal(1)] * len(parts)  # no part has a size: they split the range evenly
        spans = _spans(sizes)
        shares = [end - start for start, end in spans]
        terms = [*self.base]
        terms.extend(term for part in parts for term in part.terms)
        modifiers = sum(
            (
                share * points_to_level_share(part.modifier_points, holder_level=self.holder_level)
                for share, part in zip(shares, parts, strict=True)
                if part.modifier_points
            ),
            Decimal(0),
        )
        if modifiers:
            terms.append(
                LevelTerm(
                    label="Damage modifiers",
                    levels=modifiers,
                    source_kind=ModifierSourceKind.CHARACTER,
                )
            )
        terms.extend(self.boosts)
        hit = DamageLevel.of(terms)
        return [dataclasses.replace(hit, span=span) for span in spans]


def _spans(sizes: Sequence[Decimal]) -> list[tuple[Decimal, Decimal]]:
    """The slices of a range from 0 to 1, one for each size in order, in proportion to the sizes.

    Each end is the sizes so far over all of them, so the last slice ends at exactly 1.
    """
    total = sum(sizes, Decimal(0))
    spans = []
    taken = Decimal(0)
    for size in sizes:
        start = taken / total
        taken += size
        spans.append((start, taken / total))
    return spans


def attacker_base_level(
    attacker: CharacterSheet,
    check_type: CheckType,
    *,
    stat_override: str | int | None = None,
    extra_traits: tuple[ExtraTraitTerm, ...] = (),
) -> Decimal:
    """The level ``attacker``'s own points on ``check_type`` reach: points become a level once.

    The rating is the check's own points: her stat, skill and level-share points, with the
    capability and aspect points the check type adds. The gathered modifiers are not in it
    (they ride the roll as ``extra_modifiers``) and a boost counted as a level term is never
    counted again here. Raises ``ModifierConfigError`` where the check ladder has no rows, or
    the rating lies past its top: an undefined level is an error, never 0 (#5350), and
    ``Action.run`` logs it and answers in the shared "cannot be done now" line.
    """
    from world.checks.services import compute_check_rating  # noqa: PLC0415

    rating = compute_check_rating(
        attacker.character, check_type, stat_override=stat_override, extra_traits=extra_traits
    )
    return points_to_rank(rating)


def technique_level_term(
    technique: Technique | None, profile: AbstractDamageProfile | None, holder_level: int
) -> LevelTerm | None:
    """The technique's damage as a share of a level at its own level, or None.

    The share is the size a damage profile names (``damage_size``); a profile with none, or a
    cast with no technique, adds nothing beyond the attacker's own level.
    """
    size = profile.damage_size if profile is not None else None
    if technique is None or size is None:
        return None
    share = try_level_share(size, modifier_level=max(1, technique.level), holder_level=holder_level)
    if not share:
        return None
    return LevelTerm(label=technique.name, levels=share, source_kind=ModifierSourceKind.TECHNIQUE)


def item_level_share(item: ItemInstance, size: int, holder_level: int) -> Decimal | None:
    """A share of a level at ``item``'s own level, shifted up or down by its quality.

    ``size`` is the share at the item's level (``level_share``, so a low-level item is worth
    less to a higher-level holder); the quality tier's multiplier then moves it. None when the
    item has no level of its own or the check lane is not seeded.
    """
    level = item.template.item_level
    if level is None:
        return None
    share = try_level_share(size, modifier_level=level, holder_level=holder_level)
    if share is None:
        return None
    return share * item._quality_multiplier()  # noqa: SLF001 - the quality shift is the item's own


def weapon_level_term(
    weapon: ItemInstance | None, holder_level: int, *, percent: int = 100
) -> LevelTerm | None:
    """The wielded weapon's damage: a full share of its own level, shifted by quality.

    None for bare hands, a weapon with no level, or a broken one. ``percent`` scales it (a
    thrown weapon deals a share of its own damage).
    """
    if weapon is None or weapon.is_broken:
        return None
    share = item_level_share(weapon, ModifierSize.FULL, holder_level)
    if not share:
        return None
    return LevelTerm(
        label=weapon.display_name,
        levels=share * Decimal(percent) / Decimal(100),
        source_kind=ModifierSourceKind.EQUIPMENT,
    )


def npc_damage_level(opponent: CombatOpponent, entry: ThreatPoolEntry) -> DamageLevel:
    """An NPC attack's damage level: its level plus the attack's own strength in levels.

    The attack's strength is a sized modifier authored on the entry (``attack_size``, a share
    of a level at the NPC's level), and the NPC's rising pressure adds a share more each round
    of the fight. An NPC never rolls, so nothing else is added.
    """
    from world.combat.services.npc.offense_climb import offense_climb_levels  # noqa: PLC0415

    level = max(1, opponent.level)
    terms = [
        LevelTerm(
            label=opponent.name, levels=Decimal(level), source_kind=ModifierSourceKind.CHARACTER
        )
    ]
    share = try_level_share(entry.attack_size, modifier_level=level, holder_level=level)
    if share:
        terms.append(
            LevelTerm(label=entry.name, levels=share, source_kind=ModifierSourceKind.CHARACTER)
        )
    climb = offense_climb_levels(opponent, opponent.encounter.round_number)
    if climb:
        terms.append(
            LevelTerm(label="Escalation", levels=climb, source_kind=ModifierSourceKind.CHARACTER)
        )
    return DamageLevel.of(terms)


@dataclass(frozen=True)
class NpcBlow:
    """What an NPC blow comes to against one target before a barrier or a defense roll.

    ``raw`` is the damage read at the middle of the blow's level range, ``percent`` the share
    toughness mitigates, ``multiplier`` the opponent's own damage multiplier (a boss enrage) and
    ``damage_scale`` the wind-up ladder's scale.
    """

    level: Decimal
    raw: int
    percent: Decimal
    multiplier: Decimal
    damage_scale: float

    def scaled(self, amount: int) -> int:
        """``amount`` after the opponent's multiplier and the wind-up scale, in two steps so the
        Decimal multiplier never meets the float scale in one multiplication."""
        return int(int(amount * self.multiplier) * self.damage_scale)

    def mitigate(self, amount: int) -> int:
        """``amount`` less the share toughness mitigates; a blow that lands never does less
        than 1, and nothing in means nothing out."""
        if amount <= 0:
            return 0
        return max(1, round_half_up(Decimal(amount) * (Decimal(100) - self.percent) / Decimal(100)))

    @property
    def unmitigated_ratio(self) -> Decimal:
        """How much larger the blow was before toughness mitigated it (1 when it took none)."""
        return unmitigated_ratio(self.raw, self.mitigate(self.raw))

    @property
    def unmitigated(self) -> int:
        """The blow as it reaches a barrier: scaled, with no mitigation taken off."""
        return self.scaled(self.raw)

    @property
    def damage(self) -> int:
        """The blow with no barrier in the way: mitigated, then scaled."""
        return self.scaled(self.mitigate(self.raw))


def npc_blow(  # noqa: PLR0913 - the blow, its target, and what a roll took off it
    opponent: CombatOpponent,
    entry: ThreatPoolEntry,
    target: CharacterSheet | CombatOpponent,
    *,
    damage_scale: float = 1.0,
    defended_levels: Decimal = Decimal(0),
    resistance_shift: int = 0,
) -> NpcBlow:
    """An NPC blow on ``target``: its level plus the attack's own strength, read at the middle of
    that level's range, less the toughness mitigation (#5424).

    An NPC never rolls, so its damage level is ``npc_damage_level``. ``defended_levels`` is what
    the player's own toughness roll takes off that level (``impact_share`` of its grade), the
    way an attacker's impact roll adds to it. The target's toughness to the entry's damage type
    sets the mitigation percent. ``resistance_shift`` is the points a form's roll did not soften
    (``toughness_level``).
    """
    level = npc_damage_level(opponent, entry).total - defended_levels
    low, high = damage_range(level)
    raw = round_half_up(Decimal(low) + (Decimal(high) - Decimal(low)) * MIDDLE_OF_RANGE)
    percent = mitigation_percent(
        level
        - toughness_level(
            target,
            damage_type=entry.damage_type,
            encounter=opponent.encounter,
            resistance_shift=resistance_shift,
        )
    )
    return NpcBlow(
        level=level,
        raw=raw,
        percent=percent,
        multiplier=Decimal(opponent.damage_multiplier),
        damage_scale=damage_scale,
    )


def npc_blow_damage(
    opponent: CombatOpponent,
    entry: ThreatPoolEntry,
    target: CharacterSheet | CombatOpponent,
    *,
    damage_scale: float = 1.0,
    resistance_shift: int = 0,
) -> int:
    """What an NPC blow deals to ``target`` after its toughness, before any defense roll
    (``npc_blow(...).damage``)."""
    return npc_blow(
        opponent, entry, target, damage_scale=damage_scale, resistance_shift=resistance_shift
    ).damage


def npc_attack_amount(opponent: CombatOpponent, entry: ThreatPoolEntry) -> int:
    """What one blow of ``entry`` is worth with no target in play: the middle of the damage range
    at its level, times the opponent's damage multiplier (#5424).

    The amount a wall takes off (a bash) or a taunt-less comparison reads. At least 1, and 0
    for a taunt, which does no damage.
    """
    if entry.taunt_potency is not None:
        return 0
    low, high = damage_range(npc_damage_level(opponent, entry).total)
    raw = round_half_up(Decimal(low) + (Decimal(high) - Decimal(low)) * MIDDLE_OF_RANGE)
    return max(1, int(raw * Decimal(opponent.damage_multiplier)))


# ---------------------------------------------------------------------------
# Toughness
# ---------------------------------------------------------------------------


def toughness_level(
    target: CharacterSheet | CombatOpponent | ObjectDB,
    *,
    damage_type: DamageType | None,
    encounter: CombatEncounter | None = None,
    resistance_shift: int = 0,
    is_area: bool = False,
) -> Decimal:
    """``target``'s toughness against a hit of ``damage_type``, as a level.

    A player character: her level, worked as points become a level once, plus her toughness
    boosts and her worn armor. An NPC: its level, its tier's offset, the extra levels its
    resistance profile gives against the damage type, its conditions and its soak, less a level
    while a vulnerability window is open. A duel mirror is the duelist it mirrors.

    Resistance counts as extra levels of toughness for every target (#5424): the damage-type
    resistance its conditions carry (a vulnerability is negative) and, for a character, its gift
    threads, as points turned into a share of a level at the target's own level
    (``resistance_levels``). ``resistance_shift`` is points a hit takes off that resistance, a
    technique's ``resistance_shift`` or what a form's roll did not soften. May be below 0.

    ``is_area`` says the hit is an area strike, which an NPC's or a thing's resistance profile may
    be weak or strong against (``ResistanceProfile.area_extra_levels``, #5350).
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    from world.combat.models import CombatOpponent  # noqa: PLC0415

    if isinstance(target, CombatOpponent):
        return _opponent_toughness(target, damage_type, encounter, resistance_shift, is_area)
    if isinstance(target, ObjectDB):
        return _thing_toughness(target, damage_type, is_area)
    return _sheet_toughness(target, damage_type, encounter, resistance_shift)


def _thing_toughness(
    thing: ObjectDB,  # noqa: OBJECTDB_PARAM - any object can be struck: a door, a wall, a vase
    damage_type: DamageType | None,
    is_area: bool,
) -> Decimal:
    """The toughness level of a struck thing (``thing_toughness_level``)."""
    from world.combat.services.thing_damage import thing_toughness_level  # noqa: PLC0415

    return thing_toughness_level(thing, damage_type=damage_type, is_area=is_area)


def hit_toughness(
    target: CharacterSheet | CombatOpponent | ObjectDB,
    parts: Sequence[tuple[DamageLevel, DamageType | None]],
    *,
    encounter: CombatEncounter | None = None,
    is_area: bool = False,
) -> Decimal:
    """The toughness a hit's one impact roll is made against (#5424): the target's toughness
    to each part's damage type, averaged with each part weighted by the slice of the hit it takes.

    ``parts`` pairs each part's ``DamageLevel`` (from ``DamageGatherer.levels``, whose ``span``
    is the slice of the range the part's own size earns) with its damage type. The roll uses
    the same weights that split the range, so the order the parts were authored in never
    changes it: a hit of 80 percent fire and 20 percent physical against fire toughness 6 and
    physical toughness 4 is rolled against 5.6. A hit of one part is rolled against that part's
    toughness exactly. Mitigation and resistance stay with each part; a technique's resistance
    shift is taken off the part's own mitigation, never off this roll.
    """
    return sum(
        (
            level.share
            * toughness_level(target, damage_type=damage_type, encounter=encounter, is_area=is_area)
            for level, damage_type in parts
        ),
        Decimal(0),
    )


def toughness_difficulty_points(toughness: Decimal) -> int:
    """The points an impact roll must beat for a toughness level: its value on the toughness
    lane, partway between rows. 0 at or below level 0."""
    if toughness <= 0:
        return 0
    return round_half_up(value_at_level(toughness, ModifierLane.TOUGHNESS))


def resistance_levels(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a player character or an NPC's object: any thing that can carry conditions
    *,
    holder_level: int,
    damage_type: DamageType | None,
    shift_points: int = 0,
    gift_threads: bool = False,
) -> Decimal:
    """The levels of toughness ``character``'s resistance to ``damage_type`` is worth (#5424).

    The one place a flat resistance becomes toughness, read the same for a player character and
    an NPC. The points are the damage-type resistance its conditions carry (the
    ``ConditionResistanceModifier`` rows: resistance positive, vulnerability negative) and, for
    a player character (``gift_threads``), the resistance its gift threads give; an NPC has no
    threads. ``shift_points`` is what this hit takes off. The net points turn into a signed
    share of a level at ``holder_level`` (``points_to_level_share``), so the same number counts
    for less against a higher level.
    Untyped damage is Physical. 0 with no resistance or no Physical row. Raises
    ``ModifierConfigError`` when the ladder cannot place the points: the CHECK lane has no
    baseline rows, or the resistance reaches past the top authored level. An undefined level is
    an error, never a silent 0 (#5350): the action seam logs it and refuses in the shared line.
    """
    from world.conditions.services import resolved_damage_type  # noqa: PLC0415

    resolved = resolved_damage_type(damage_type)
    if resolved is None:
        return Decimal(0)
    points = character.conditions.resistance_modifier(resolved)
    if gift_threads:
        from world.magic.services import gift_thread_resistance  # noqa: PLC0415

        points += gift_thread_resistance(character, resolved)
    points -= shift_points
    if not points:
        return Decimal(0)
    return points_to_level_share(points, holder_level=holder_level)


def _sheet_toughness(
    sheet: CharacterSheet,
    damage_type: DamageType | None,
    encounter: CombatEncounter | None,
    resistance_shift: int = 0,
) -> Decimal:
    from world.checks.services import level_points  # noqa: PLC0415

    holder_level = holder_level_of(sheet)
    total = points_to_rank(level_points(holder_level))
    terms = collect_level_terms(
        sheet,
        target=LevelTarget.TOUGHNESS,
        context=LevelTermContext(encounter=encounter, damage_type=damage_type),
    )
    total += sum((t.levels for t in terms), Decimal(0))
    armor = _armor_toughness_levels(sheet, holder_level, damage_type)
    resistance = resistance_levels(
        sheet.character,
        holder_level=holder_level,
        damage_type=damage_type,
        shift_points=resistance_shift,
        gift_threads=True,
    )
    return total + armor + resistance


def _armor_toughness_levels(
    sheet: CharacterSheet, holder_level: int, damage_type: DamageType | None = None
) -> Decimal:
    """What the best worn armor adds to toughness against ``damage_type``: a fraction of a
    level at the armor's level, shifted by quality (mundane armor adds only a fraction).

    Armor stands only against the types it covers (ADR-5026-B): every piece stops Physical, and
    another type meets only the pieces whose template lists it in ``also_protects_against``.
    The wearer's combat style says how much of her armor counts (``armor_share_tenths``), so an
    evasion style counts part of it and a mitigation style all of it.
    """
    from world.combat.services.equipment.armor_soak import _templates_covering  # noqa: PLC0415
    from world.covenants.defense import defense_style_for  # noqa: PLC0415
    from world.items.constants import ARMOR_ARCHETYPES, GearArchetype  # noqa: PLC0415

    pieces = [
        equipped.item_instance
        for equipped in sheet.character.equipped_items
        if equipped.item_instance.template.gear_archetype in ARMOR_ARCHETYPES
        and equipped.item_instance.template.gear_archetype != GearArchetype.SHIELD
        and not equipped.item_instance.is_broken
    ]
    if not pieces:
        return Decimal(0)
    covering = _templates_covering({item.template_id for item in pieces}, damage_type)
    best = Decimal(0)
    for item in pieces:
        if item.template_id not in covering:
            continue
        share = item_level_share(item, item.template.toughness_size, holder_level)
        if share is not None and share > best:
            best = share
    tenths = defense_style_for(sheet.character).armor_share_tenths
    return best * Decimal(tenths) / Decimal(10)


def _opponent_toughness(
    opponent: CombatOpponent,
    damage_type: DamageType | None,
    encounter: CombatEncounter | None,
    resistance_shift: int = 0,
    is_area: bool = False,
) -> Decimal:
    from world.combat.models import ResistanceProfileEntry  # noqa: PLC0415
    from world.combat.services.damage.soak import opponent_soak_against  # noqa: PLC0415
    from world.combat.services.damage.vulnerability import _is_vulnerable  # noqa: PLC0415
    from world.conditions.services import resolved_damage_type  # noqa: PLC0415

    if opponent.is_duel_mirror and opponent.mirrors_participant is not None:
        mirrored = opponent.mirrors_participant.character_sheet
        return _sheet_toughness(mirrored, damage_type, encounter, resistance_shift)
    level = max(1, opponent.level)
    total = Decimal(level) + tier_toughness_levels(opponent.tier)
    resolved = resolved_damage_type(damage_type)
    template = opponent.creature_template
    if template is not None and template.resistance_profile_id is not None and resolved is not None:
        entry = ResistanceProfileEntry.objects.filter(
            profile_id=template.resistance_profile_id, damage_type=resolved
        ).first()
        if entry is not None:
            total += Decimal(entry.extra_levels)
    if template is not None and template.resistance_profile_id is not None and is_area:
        total += Decimal(template.resistance_profile.area_extra_levels)
    total += _condition_toughness_levels(opponent, level)
    if opponent.objectdb is not None:
        total += resistance_levels(
            opponent.objectdb,
            holder_level=level,
            damage_type=damage_type,
            shift_points=resistance_shift,
        )
    soak = opponent_soak_against(opponent, resolved)
    if soak:
        total += _points_as_toughness(soak, level)
    if _is_vulnerable(opponent):
        total -= level_share(ModifierSize.FULL, modifier_level=level, holder_level=level)
    return total


def _points_as_toughness(points: int, level: int) -> Decimal:
    """``points`` of flat toughness (an opponent's soak) as a share of a level at ``level``.

    Raises ``ModifierConfigError`` where the check ladder has no width for the level or the
    points lie past its top: an undefined level is an error, never 0 (#5350).
    """
    return points_to_level_share(points, holder_level=level)


def _condition_toughness_levels(opponent: CombatOpponent, level: int) -> Decimal:
    """What the opponent's active conditions add to its toughness, as levels.

    Read from the conditions' modifiers on the toughness check type, when staff have authored
    one, at the opponent's own level width. 0 with no check type or no object to carry them.
    """
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import level_opposition  # noqa: PLC0415

    if opponent.objectdb is None:
        return Decimal(0)
    check_type = CheckType.objects.filter(name=TOUGHNESS_CHECK_TYPE_NAME, is_active=True).first()
    if check_type is None:
        return Decimal(0)
    # level_opposition at level 0 is only the opponent's conditions and aspect match.
    points = level_opposition(check_type, level=0, character=opponent.objectdb)
    return points_to_level_share(points, holder_level=level) if points else Decimal(0)


#: The name of the check type whose condition modifiers raise or lower an opponent's toughness.
TOUGHNESS_CHECK_TYPE_NAME = "Toughness"


# ---------------------------------------------------------------------------
# The impact roll and the hit
# ---------------------------------------------------------------------------


def roll_impact(  # noqa: PLR0913 - the roll's inputs: who, what, against what
    attacker: CharacterSheet,
    check_type: CheckType,
    *,
    toughness: Decimal,
    attack: CheckResult,
    stat_override: str | int | None = None,
    extra_traits: tuple[ExtraTraitTerm, ...] = (),
    fatigue_penalty: int = 0,
    check_fn: Callable[..., CheckResult] | None = None,
) -> CheckResult:
    """The impact roll of a landed attack: ``check_type`` against ``toughness``.

    The attack's grade floors it (``impact_floor``, through ``floor_check_outcome``). The roll
    takes the same skill terms as the attack (the style's skill included, in ``extra_traits``)
    and no effort: the attack roll already counted it.
    """
    from world.checks.services import floor_check_outcome, perform_check  # noqa: PLC0415

    result = (check_fn or perform_check)(
        attacker.character,
        check_type,
        target_difficulty=toughness_difficulty_points(toughness),
        fatigue_penalty=fatigue_penalty,
        stat_override=stat_override,
        extra_traits=extra_traits,
    )
    floor = impact_floor(attack.success_level)
    return floor_check_outcome(result, floor) if floor is not None else result


def resolve_impact(
    damage_level: DamageLevel,
    *,
    impact: ImpactRoll,
    toughness: Decimal,
    ignores_toughness: bool = False,
) -> ImpactResult:
    """The damage of one hit: read from its level, less what toughness mitigates.

    The impact roll's grade adds its share of a level. The damage is read inside the range at
    that level, ``impact.fraction`` of the way from the minimum to the maximum. Mitigation is a
    flat percent set by how far the damage level sits above ``toughness``; a hit that
    ``ignores_toughness`` (a technique profile's ``ignores_soak``) is mitigated by nothing. A hit
    that lands never does less than 1.
    """
    level = damage_level.total + impact_share(impact.success_level)
    return _read_damage(
        level,
        impact.fraction,
        toughness,
        span=damage_level.span,
        ignores_toughness=ignores_toughness,
    )


def _read_damage(
    level: Decimal,
    fraction: Decimal,
    toughness: Decimal,
    *,
    span: tuple[Decimal, Decimal] = (Decimal(0), Decimal(1)),
    ignores_toughness: bool = False,
) -> ImpactResult:
    """The damage at ``level``, ``fraction`` of the way through its range, less mitigation.

    The hit's damage is read from the range once and the parts of the hit divide it between
    them: a part's raw damage is the slice of it that lies inside its ``span``, each cut
    rounded where it falls, so the parts' raw damage always adds up to the one read. A part
    with no slice deals nothing.
    """
    low, high = damage_range(level)
    whole = round_half_up(Decimal(low) + (Decimal(high) - Decimal(low)) * fraction)
    raw = round_half_up(whole * span[1]) - round_half_up(whole * span[0])
    percent = Decimal(0) if ignores_toughness else mitigation_percent(level - toughness)
    damage = round_half_up(Decimal(raw) * (Decimal(100) - percent) / Decimal(100))
    if span[1] > span[0]:
        damage = max(1, damage)
    return ImpactResult(
        damage_level=level, raw_damage=raw, mitigation_percent=percent, damage=damage
    )


def level_of_damage_amount(amount: int) -> Decimal:
    """The damage level whose range holds a flat ``amount``: the level whose middle is it.

    A flat amount (a damage-over-time tick, a fall, a reflected blow) carries no damage level of
    its own, so its level is read back from the damage ranges (#5424). Below the middle of level
    1 it reads level 1, and above the top row the lane's last width carries it on.
    """
    previous_level = 1
    previous_middle = _middle_of_range(Decimal(previous_level))
    if amount <= previous_middle:
        return Decimal(previous_level)
    top = max(load_baselines(ModifierLane.DAMAGE_MAX).levels)
    for level in range(2, top + 1):
        middle = _middle_of_range(Decimal(level))
        if amount <= middle:
            progress = (Decimal(amount) - previous_middle) / (middle - previous_middle)
            return Decimal(previous_level) + progress
        previous_level, previous_middle = level, middle
    step = _middle_of_range(Decimal(top)) - _middle_of_range(Decimal(top - 1))
    return Decimal(top) + (Decimal(amount) - previous_middle) / step


def _middle_of_range(level: Decimal) -> Decimal:
    low = value_at_level(level, ModifierLane.DAMAGE_MIN)
    high = value_at_level(level, ModifierLane.DAMAGE_MAX)
    return (low + high) / 2


def damage_grown_to_level(amount: int, level: int) -> int:
    """A flat ``amount`` meant for level 1, grown to ``level`` as the damage ranges grow.

    With no damage ranges seeded the amount stands, as in ``mitigate_flat_damage``.
    """
    try:
        growth = _middle_of_range(Decimal(level)) / _middle_of_range(Decimal(1))
    except ModifierConfigError:
        return amount
    return round_half_up(amount * growth)


def mitigate_flat_damage(  # noqa: PLR0913 - the amount, its target, and what shapes the mitigation
    amount: int,
    target: CharacterSheet | CombatOpponent | ObjectDB,
    *,
    damage_type: DamageType | None,
    encounter: CombatEncounter | None = None,
    resistance_shift: int = 0,
    ignores_toughness: bool = False,
) -> int:
    """What a flat ``amount`` comes to once ``target``'s toughness mitigates it (#5424).

    Every flat-amount path (a damage-over-time tick, a fall, a reflected or redirected blow, a
    retaliation, a combo's or a detonation's damage) meets toughness the way a hit does: the amount
    is read back as a damage level (``level_of_damage_amount``) and the flat percent that level's
    gap to the target's toughness sets comes off. Nothing is immune: a landed amount does at
    least 1. An amount of 0 or less stays 0. A flat amount also lands outside a fight (a poison
    tick in a scene, a fall), so a game whose damage lanes are not seeded has no level ladder to
    read it against and the amount stands whole, rather than raising mid-round as a blow's damage
    read does. ``ignores_toughness`` (a combo that bypasses soak) takes nothing off, and
    ``resistance_shift`` is the points a form's roll did not soften (``toughness_level``).
    """
    if amount <= 0 or ignores_toughness:
        return amount
    try:
        level = level_of_damage_amount(amount)
    except ModifierConfigError:
        return amount
    percent = mitigation_percent(
        level
        - toughness_level(
            target,
            damage_type=damage_type,
            encounter=encounter,
            resistance_shift=resistance_shift,
        )
    )
    return max(1, round_half_up(Decimal(amount) * (Decimal(100) - percent) / Decimal(100)))


def resistance_shift_levels(shift: int, target: CharacterSheet | CombatOpponent) -> Decimal:
    """A technique profile's ``resistance_shift`` (points) as levels of toughness it takes off.

    The points turn into a share of a level at the target's level width, the one place points
    become a level. 0 when there is no shift or the check ladder has no width for the level.
    """
    from world.combat.models import CombatOpponent  # noqa: PLC0415

    if not shift:
        return Decimal(0)
    level = max(1, target.level) if isinstance(target, CombatOpponent) else holder_level_of(target)
    try:
        return points_to_level_share(shift, holder_level=level)
    except ModifierConfigError:
        return Decimal(0)


def fire_crit_pool(
    attacker: CharacterSheet, pool: ConsequencePool | None, target: CombatOpponent
) -> None:
    """Fire a weapon's or technique's crit pool on a critical attack (#5424).

    Deterministic, the way an NPC attack's on-hit pool is: the hit already landed, so the
    consequences are the crit's extras. Nothing when no pool is authored or the target has no
    object to carry them.
    """
    from world.checks.consequence_resolution import apply_pool_deterministically  # noqa: PLC0415
    from world.checks.types import ResolutionContext  # noqa: PLC0415

    objectdb = target.objectdb
    if pool is None or objectdb is None:
        return
    apply_pool_deterministically(
        pool=pool, context=ResolutionContext(character=attacker.character, target=objectdb)
    )
