"""Boosts as level terms: what pulls, kindling, burn, the vow and the charge add (#5424).

Every number that measures strength is a level. A boost is a sized modifier worth a share of a
level (``level_share``), and this module is where each boost source says how many levels it adds
to one thing on the combat ladder (a ``LevelTarget``). ``collect_level_terms`` gathers them for a
character; a check turns a term into points with ``levels_to_points`` at its holder's level width,
and the damage level adds the terms as levels.

Where each source reaches:

- A committed pull reaches ATTACK, DEFENSE, DAMAGE, TOUGHNESS and HEALING: it modifies everything
  its thread would (#5424 ruling 25). The hit and defense rolls read it here as a level and turn
  it into points at the holder's width (``pull_roll_points``), never as a second flat bonus.
- Kindling and burned resonance reach DAMAGE and HEALING: they make a cast's own power greater.
- Everything else that made the cast stronger reaches DAMAGE and HEALING too (#5671): a vow's
  perks and specialties, a touchstone, a price, an affinity edge, the surroundings and any other
  line of the cast's power ledger. Each line says how many points it raises a level by
  (``PowerLedgerEntry.level_points``), so nothing is worked out a second time.
- Fight intensity reaches DAMAGE and HEALING, at the points it is worth on the hit roll.
- A covenant vow's role and level bonuses reach the targets the bonus row is authored on
  (``COVENANT_LEVEL_TARGETS``: attack, defense, toughness, damage, healing and the barrier
  pool), while the character is engaged, scaled by the gear blend.
- A Charge reaches DAMAGE here. Its to-hit already rides the hit roll as points.

The damage level (``world.combat.services.damage_level``) reads these terms and nothing else for
a boost, so a pull, a burn and a Charge reach damage once: the damage budget and the
``effective_power`` route they used to ride are retired. A burned part's strain units go through
no curve: they are a level term here and the cast's burn power elsewhere.

Points become a level once. A pull's points and a burn's strain units turn into levels by
dividing by the holder's level width (``points_to_level_share``), with no curve of their own.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from world.checks.constants import LevelTarget, ModifierSourceKind
from world.checks.exceptions import ModifierConfigError
from world.checks.levels import LevelTerm, level_share, points_to_level_share
from world.magic.constants import EffectKind

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.combat.models import CombatEncounter, CombatPull, CombatPullResolvedEffect
    from world.conditions.models import DamageType
    from world.magic.models import Resonance, Technique, Thread
    from world.magic.types.power_ledger import PowerLedger
    from world.magic.types.pull import PullActionContext
    from world.magic.types.techniques import CastCheck
    from world.scenes.models import Scene

#: The modifier target names whose covenant bonuses are level terms, and the combat target each
#: reaches. ``weapon_damage`` and ``armor_soak`` are the gear stats the vow's gear blend reads, so
#: a bonus authored there shrinks in gear the vow does not cover; the others have no gear stat.
#: A sized covenant bonus on any other target stays a points modifier on that target.
COVENANT_LEVEL_TARGETS: dict[str, str] = {
    "weapon_damage": LevelTarget.DAMAGE,
    "armor_soak": LevelTarget.TOUGHNESS,
    "attack": LevelTarget.ATTACK,
    "defense": LevelTarget.DEFENSE,
    "toughness": LevelTarget.TOUGHNESS,
    "damage": LevelTarget.DAMAGE,
    "healing": LevelTarget.HEALING,
    "barrier": LevelTarget.BARRIER,
}

#: The combat targets a committed pull's levels reach (see the module note).
PULL_LEVEL_TARGETS: frozenset[str] = frozenset(
    {
        LevelTarget.ATTACK,
        LevelTarget.DEFENSE,
        LevelTarget.DAMAGE,
        LevelTarget.TOUGHNESS,
        LevelTarget.HEALING,
    }
)

#: The pull effect kinds whose frozen points are a boost: a flat bonus and an intensity bump.
_BOOST_KINDS: frozenset[str] = frozenset({EffectKind.FLAT_BONUS, EffectKind.INTENSITY_BUMP})

#: The targets a pull declared in a scene reaches: the strike's damage and toughness. Its points
#: already ride the roll they were declared with, so no roll's target is read here.
SCENE_PULL_LEVEL_TARGETS: frozenset[str] = frozenset({LevelTarget.DAMAGE, LevelTarget.TOUGHNESS})

#: The targets kindling, burned resonance, the cast's power ledger and fight intensity reach:
#: a cast's own damage and healing.
CAST_POWER_LEVEL_TARGETS: frozenset[str] = frozenset({LevelTarget.DAMAGE, LevelTarget.HEALING})


@dataclass(frozen=True)
class LevelTermContext:
    """What a gather of level terms is for.

    ``encounter`` and ``round_number`` say which fight and round a pull or burn is read from
    (the encounter's current round when ``round_number`` is None); ``technique`` is the cast the
    terms are for, which decides what a pull reaches; ``damage_type`` is the type being dealt
    or resisted.

    The fields after ``damage_type`` are what a cast's kindling reads and what a Charge reads:
    the resonance the cast is worked in, the threads it pulls, the live resolution context a
    kindling situation and the fight's intensity are read in, the cast's own check (a pull's
    traits are matched against it) and whether the action is a Charge. ``power_ledger`` is what
    made the cast stronger, with what its affinity check made the resonance worth. ``pull_use``
    is the use a pull is matched against when it is not a cast (a Strike's hit roll: the traits
    it rolls and the style's skill). All default to a plain action with none of them.
    """

    encounter: CombatEncounter | None = None
    technique: Technique | None = None
    round_number: int | None = None
    damage_type: DamageType | None = None
    cast_resonance: Resonance | None = None
    pulled_threads: tuple[Thread, ...] = ()
    power_ledger: PowerLedger | None = None
    situation_ctx: object | None = None
    cast_check: CastCheck | None = None
    charge: bool = False
    pull_use: PullActionContext | None = None
    scene: Scene | None = None


def holder_level_of(sheet: CharacterSheet) -> int:
    """The level a sheet's boosts are read at: its current level, at least 1.

    A character with no class level (a fresh test character, an NPC with no class) is read
    as level 1, so a level width always exists.
    """
    return max(1, sheet.current_level)


def try_level_share(size: int | None, *, modifier_level: int, holder_level: int) -> Decimal | None:
    """``level_share``, or None when there is no size or the check lane is not seeded.

    None keeps a source on its old flat number, the way a modifier with no size or no table
    row keeps its authored value (``ValueTable.signed_value``): a database whose check lane is
    not seeded never raises from a boost.
    """
    if size is None:
        return None
    try:
        return level_share(size, modifier_level=modifier_level, holder_level=holder_level)
    except ModifierConfigError:
        return None


def size_is_readable(size: int | None) -> bool:
    """Whether ``size`` can be valued now: it is set and the check lane has its row.

    A source that moves from flat points to a level term gives up its points only while this
    holds, so an unseeded lane never leaves a boost with neither.
    """
    return try_level_share(size, modifier_level=1, holder_level=1) is not None


def collect_level_terms(
    sheet: CharacterSheet, *, target: str, context: LevelTermContext
) -> list[LevelTerm]:
    """Every boost's term for ``target`` on ``sheet``, each in levels.

    A source with no size, or one that does not reach ``target``, adds nothing, so a character
    with no threads, kindling, burn or covenant has an empty list. The list is the breakdown a
    caller shows; its levels add.
    """
    terms: list[LevelTerm] = []
    terms.extend(covenant_level_terms(sheet, target=target))
    if target in PULL_LEVEL_TARGETS:
        terms.extend(pull_level_terms(sheet, context=context))
        if (
            context.encounter is None
            and context.scene is not None
            and target in SCENE_PULL_LEVEL_TARGETS
        ):
            terms.extend(scene_pull_level_terms(sheet, scene=context.scene))
    if target in CAST_POWER_LEVEL_TARGETS:
        terms.extend(kindled_level_terms(sheet, context=context))
        terms.extend(burn_level_terms_for_round(sheet, context=context))
        terms.extend(power_ledger_level_terms(sheet, ledger=context.power_ledger))
        terms.extend(fight_intensity_level_terms(sheet, context=context))
    if target == LevelTarget.DAMAGE and context.charge:
        terms.extend(charge_level_terms(sheet, target=target))
    return terms


def covenant_level_terms(sheet: CharacterSheet, *, target: str) -> list[LevelTerm]:
    """The vow's role and level bonus terms for ``target``, while the character is engaged."""
    from world.mechanics.services import (  # noqa: PLC0415
        covenant_level_level_terms,
        covenant_role_level_terms,
    )

    return [
        *covenant_role_level_terms(sheet, target=target),
        *covenant_level_level_terms(sheet, target=target),
    ]


def covenant_roll_points(sheet: CharacterSheet, *, target: str) -> int:
    """What the engaged vow's role and level bonuses on ``target`` add to one roll, as points.

    A sized covenant bonus on a combat target is a level term and adds no points through the
    modifier seam (``covenant_role_bonus`` and ``covenant_level_bonus`` return 0 for it), so the
    roll that target belongs to counts it here, at the holder's own level width: ATTACK on a hit
    roll and DEFENSE on a defense roll. Toughness is read once, as her toughness level. 0 for a
    character who is not engaged.
    """
    from world.checks.levels import levels_to_points  # noqa: PLC0415

    terms = covenant_level_terms(sheet, target=target)
    if not terms:
        return 0
    return levels_to_points(
        sum((term.levels for term in terms), Decimal(0)), holder_level=holder_level_of(sheet)
    )


def charge_level_terms(sheet: CharacterSheet, *, target: str) -> list[LevelTerm]:
    """A Charge's damage term. Its to-hit rides the hit roll as points, so only DAMAGE reads it."""
    from world.mechanics.constants import ManeuverEffectKey  # noqa: PLC0415
    from world.mechanics.effect_targets import effect_levels  # noqa: PLC0415

    if target != LevelTarget.DAMAGE:
        return []
    levels = effect_levels(sheet, ManeuverEffectKey.CHARGE_DAMAGE, lance=_wields_lance(sheet))
    if levels is None or levels == 0:
        return []
    return [
        LevelTerm(label="Charge damage", levels=levels, source_kind=ModifierSourceKind.CHARACTER)
    ]


def _wields_lance(sheet: CharacterSheet) -> bool:
    """Whether the character's equipped weapon is a lance, which doubles a Charge."""
    from world.combat.services.equipment.equipped_weapon import (  # noqa: PLC0415
        _equipped_weapon_archetype,
    )
    from world.items.constants import GearArchetype  # noqa: PLC0415

    return _equipped_weapon_archetype(sheet.character) == GearArchetype.LANCE


def _active_pulls(sheet: CharacterSheet, context: LevelTermContext) -> list[CombatPull]:
    """The character's committed pulls of the context's fight and round."""
    encounter = context.encounter
    if encounter is None:
        return []
    pulls = sheet.character.combat_pulls.active_for_encounter(encounter)
    if context.round_number is None:
        return pulls
    return [pull for pull in pulls if pull.round_number == context.round_number]


def _pull_use(pull: CombatPull, context: LevelTermContext) -> PullActionContext:
    """The use a pull is matched against: the one the context names, else the cast of its
    technique, else any use of the holder's (a pull declared on its own)."""
    from world.combat.pull_helpers import (  # noqa: PLC0415
        pull_action_context,
        pull_alone_context,
    )

    if context.pull_use is not None:
        return context.pull_use
    if context.technique is not None:
        return pull_action_context(
            pull.participant,
            encounter=pull.encounter,
            technique_id=context.technique.pk,
            cast_check=context.cast_check,
        )
    return pull_alone_context(pull.participant)


def pull_level_terms(sheet: CharacterSheet, *, context: LevelTermContext) -> list[LevelTerm]:
    """One term for each pulled thread that reaches the use: that thread's boost in levels.

    A thread's effects are tiers of one boost, so its term is the largest of the effects that
    reach the use, never their sum. The effects' points were frozen at commit (a sized row's
    levels at the holder's width, scaled by the payer's worth), so the levels are those points
    at the holder's level width. A pull reaches the use by the same test its hit roll used
    (``_effect_reaches`` over the use's action context).
    """
    pulls = [
        pull
        for pull in _active_pulls(sheet, context)
        if any(_is_boost_effect(eff) for eff in pull.resolved_effects_cached)
    ]
    if not pulls:
        return []
    holder_level = holder_level_of(sheet)
    terms: list[LevelTerm] = []
    for pull in pulls:
        best_by_source = _best_boost_by_source(pull, _pull_use(pull, context))
        for label, points in best_by_source.values():
            terms.append(
                LevelTerm(
                    label=label,
                    levels=points_to_level_share(points, holder_level=holder_level),
                    source_kind=ModifierSourceKind.PULL,
                )
            )
    return terms


def scene_pull_level_terms(sheet: CharacterSheet, *, scene: Scene) -> list[LevelTerm]:
    """One term for each pull the sheet declared and paid in ``scene``, outside a fight (#5350).

    A scene pull keeps what it paid as the points of its flat bonus (``charged_flat_bonus``),
    set when it was charged, so a pull still waiting for its answer adds nothing yet. The
    points become a share of a level at the holder's width, as a combat pull's frozen points do.
    A damage or toughness read counts them as a level; the roll the declaration rode counted
    them as points on that roll, and the two are different acts.
    """
    from world.scenes.action_models import SceneActionPullDeclaration  # noqa: PLC0415

    holder_level = holder_level_of(sheet)
    return [
        LevelTerm(
            label="Pull",
            levels=points_to_level_share(declaration.charged_flat_bonus, holder_level=holder_level),
            source_kind=ModifierSourceKind.PULL,
        )
        for declaration in SceneActionPullDeclaration.objects.filter(
            request__scene=scene,
            request__initiator_persona__character_sheet=sheet,
            charged_flat_bonus__gt=0,
        )
    ]


def _is_boost_effect(eff: CombatPullResolvedEffect) -> bool:
    """Whether a frozen pull effect is a boost with points in it, the kind a level term reads."""
    return eff.kind in _BOOST_KINDS and bool(eff.scaled_value)


def _boost_source(eff: CombatPullResolvedEffect, pull: CombatPull) -> tuple[object, str]:
    """The source a pull effect's boost belongs to, and the label its term carries.

    A distinction's bonus folded into the pull has no thread of its own: it is its own
    source, so it adds to the thread's boost as it does on the hit roll.
    """
    if eff.authored_value is None:
        return ("pull", pull.pk), "Pull"
    label = f"Pull: {eff.source_thread.name}" if eff.source_thread.name else "Pull"
    return eff.source_thread_id, label


def _best_boost_by_source(
    pull: CombatPull, use: PullActionContext
) -> dict[object, tuple[str, int]]:
    """The largest boost of each source among the pull's effects that reach ``use``.

    A thread's effects are tiers of one boost, so each source keeps its largest, never a sum.
    The value is the term's label and its points.
    """
    from world.combat.pull_helpers import _effect_reaches  # noqa: PLC0415

    best_by_source: dict[object, tuple[str, int]] = {}
    for eff in pull.resolved_effects_cached:
        if not _is_boost_effect(eff) or not _effect_reaches(eff, pull, use):
            continue
        key, label = _boost_source(eff, pull)
        current = best_by_source.get(key)
        if current is None or eff.scaled_value > current[1]:
            best_by_source[key] = (label, eff.scaled_value)
    return best_by_source


def kindled_level_terms(sheet: CharacterSheet, *, context: LevelTermContext) -> list[LevelTerm]:
    """The cast's kindled resonances as terms: each tier's size, as levels (see power_terms)."""
    from world.magic.services.power_terms import (  # noqa: PLC0415
        PowerTermContext,
        kindled_cast_level_parts,
    )

    if context.cast_resonance is None:
        return []
    power_ctx = PowerTermContext(
        sheet=sheet,
        technique=context.technique,
        applicable_threads=(),
        situation_ctx=context.situation_ctx,
        cast_resonance=context.cast_resonance,
        resonance_worth_percent=(
            context.power_ledger.resonance_worth_percent if context.power_ledger else 100
        ),
        pulled_threads=context.pulled_threads,
    )
    return [
        LevelTerm(
            label=f"Kindled: {part.resonance.name}",
            levels=part.levels,
            source_kind=ModifierSourceKind.PULL,
        )
        for part in kindled_cast_level_parts(power_ctx)
    ]


def power_ledger_level_terms(
    sheet: CharacterSheet, *, ledger: PowerLedger | None
) -> list[LevelTerm]:
    """One term for each line of the cast's power ledger that raises or lowers a level (#5671).

    A line's points become a share of a level at the caster's width, as a pull's do. A line the
    levels count by themselves has none, and neither does an action with no cast behind it.
    """
    if ledger is None:
        return []
    holder_level = holder_level_of(sheet)
    return [
        LevelTerm(
            label=entry.source_label,
            levels=points_to_level_share(entry.level_points, holder_level=holder_level),
            source_kind=ModifierSourceKind.CHARACTER,
        )
        for entry in ledger.entries
        if entry.level_points
    ]


def fight_intensity_level_terms(
    sheet: CharacterSheet, *, context: LevelTermContext
) -> list[LevelTerm]:
    """What her intensity in this fight adds, at the points it is worth on a hit roll (#5671)."""
    from world.combat.constants import INTENSITY_MODIFIER_LABEL  # noqa: PLC0415
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.combat.services.techniques.intensity import intensity_points  # noqa: PLC0415

    if not isinstance(context.situation_ctx, CombatRoundContext):
        return []
    points = intensity_points(context.situation_ctx.participant)
    if points <= 0:
        return []
    return [
        LevelTerm(
            label=INTENSITY_MODIFIER_LABEL,
            levels=points_to_level_share(points, holder_level=holder_level_of(sheet)),
            source_kind=ModifierSourceKind.CHARACTER,
        )
    ]


def burn_level_terms_for_round(
    sheet: CharacterSheet, *, context: LevelTermContext
) -> list[LevelTerm]:
    """The terms of the burn a pull committed this round carries, read from its parts."""
    from world.magic.services.burn import burn_part_level_terms  # noqa: PLC0415

    holder_level = holder_level_of(sheet)
    terms: list[LevelTerm] = []
    for pull in _active_pulls(sheet, context):
        terms.extend(
            term
            for part in pull.burn_parts.select_related("resonance")
            for term in burn_part_level_terms(
                resonance=part.resonance,
                strain_units=part.strain_units,
                hasty_fall=part.hasty_fall and part.reached > 0,
                holder_level=holder_level,
            )
        )
    return terms
