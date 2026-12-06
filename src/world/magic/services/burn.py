"""Burning resonance as a Strain option (#4736, #4672 decisions 14-15, #5347).

A character who strains while pulling a thread may also burn resonance. The burn is a list
of parts, one per resonance she burns into the cast (any resonance she holds, #5347). It
rides the pull: it is declared on ``CastPullDeclaration.burn_parts``. Outside a fight it is
debited with the pull under the same lock in ``spend_resonance_for_pull``. A fight records the
request on ``CombatPull.burn_parts`` at declaration (``declared_burn``) and resolves it once with
the cast, at resolution, where it is debited (``debit_burn_parts``) and its rows updated.

``resolve_burn`` decides how much of a request is reached:

1. Each part is capped by the balance left in its own resonance once the pull's cost is
   paid. The capped total is capped by one ceiling,
   ``floor(runtime intensity x StrainConfig.burn_per_intensity)``, shared by the parts in
   proportion to what each asked.
2. One strain check (``StrainConfig.strain_check_type`` with the ``PUSHING_HARD`` skill
   terms) selects an outcome tier, whose authored ``StrainBurnReach.reach_percent`` of each
   part is what she reaches. Only the reached amount is debited.
3. Reached points become strain units at the burned resonance's
   ``Affinity.burn_value``. An Abyssal caster burning Celestial or Primal resonance makes a
   hasty fall: the points are first converted at the Fall pair rate
   (``conversion_pair(source, abyssal).conversion_multiplier``) and valued as Abyssal.

The reached amount is also a boost in levels (#5424): ``burn_level_terms`` reads each part's
strain units as a share of a level at the caster's level width, with no curve of its own, and an
Abyssal caster's hasty fall adds ``HASTY_FALL_BURN_SIZE`` on top. The strain units go through no
curve: the damage level reads the terms once, and the cast's power shows the units as they are
(``use_technique``'s burn power).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db import transaction

from world.checks.constants import ModifierSourceKind
from world.checks.levels import LevelTerm
from world.magic.constants import HASTY_FALL_BURN_SIZE, MagicActivity
from world.magic.exceptions import AffinityNotConfigured, ResonanceBurnUnavailable
from world.magic.models.affinity import Affinity
from world.magic.models.aura import CharacterResonance
from world.magic.services.acting_aura import acting_aura
from world.magic.types.burn import (
    BurnPartPreview,
    BurnPartRequest,
    BurnPartResult,
    BurnPreview,
    BurnResult,
    BurnValuation,
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.combat.models import StrainConfig
    from world.covenants.perks.context import SituationContext
    from world.magic.models import Resonance, Technique
    from world.magic.services.forced_burn import ForcedBurn
    from world.traits.models import CheckOutcome

_PERCENT = 100


def burn_ceiling(runtime_intensity: int, config: StrainConfig) -> int:
    """The most resonance a cast at ``runtime_intensity`` may burn (floored)."""
    return int(Decimal(max(runtime_intensity, 0)) * config.burn_per_intensity)


def _caster_affinity(sheet: CharacterSheet) -> Affinity | None:
    """The caster's affinity: her acting aura's dominant affinity, or None."""
    aura = acting_aura(sheet)
    return aura.dominant_affinity if aura is not None else None


def _hasty_fall_affinity(sheet: CharacterSheet, resonance: Resonance) -> Affinity | None:
    """The Abyssal affinity when burning ``resonance`` is a hasty fall, else None.

    A hasty fall is an Abyssal caster (by her acting aura's dominant affinity) burning
    resonance of any other affinity.
    """
    caster_affinity = _caster_affinity(sheet)
    if caster_affinity is None:
        return None
    try:
        abyssal = Affinity.objects.get_abyssal_affinity()
    except AffinityNotConfigured:
        return None
    if caster_affinity.pk != abyssal.pk or resonance.affinity_id == abyssal.pk:
        return None
    return abyssal


def _burn_rate(sheet: CharacterSheet, resonance: Resonance) -> tuple[Decimal, Decimal, bool]:
    """``(conversion, burn_value, hasty_fall)`` for one point of ``resonance``.

    Raises:
        ConversionMappingError: A hasty fall with no Fall pair authored.
    """
    abyssal = _hasty_fall_affinity(sheet, resonance)
    if abyssal is None:
        return Decimal(1), resonance.affinity.burn_value, False
    from world.magic.services.conversion import conversion_pair  # noqa: PLC0415

    pair = conversion_pair(resonance.affinity, abyssal)
    return pair.conversion_multiplier, abyssal.burn_value, True


def value_burn(sheet: CharacterSheet, resonance: Resonance, points: int) -> BurnValuation:
    """What ``points`` of burned ``resonance`` are worth to ``sheet``'s caster.

    Raises:
        ConversionMappingError: A hasty fall with no Fall pair authored.
    """
    conversion, burn_value, hasty_fall = _burn_rate(sheet, resonance)
    valued_points = int(Decimal(points) * conversion)
    return BurnValuation(
        points=points,
        valued_points=valued_points,
        strain_units=int(Decimal(valued_points) * burn_value),
        hasty_fall=hasty_fall,
    )


def _reach_percent(outcome: CheckOutcome | None) -> int:
    """The authored reach for ``outcome``; 0 when the tier has no row (a probe lists it)."""
    from world.combat.models import StrainBurnReach  # noqa: PLC0415

    if outcome is None:
        return 0
    row = StrainBurnReach.objects.filter(outcome_tier=outcome).first()
    return row.reach_percent if row is not None else 0


def _available_balance(sheet: CharacterSheet, resonance: Resonance, pull_cost: int) -> int:
    """The balance left for burning once the pull's own cost is paid (unlocked read)."""
    row = CharacterResonance.objects.filter(character_sheet=sheet, resonance=resonance).first()
    balance = row.balance if row is not None else 0
    return max(balance - pull_cost, 0)


def _shared_amounts(capped_by_part: Sequence[int], ceiling: int) -> list[int]:
    """Share one ``ceiling`` between parts in proportion to what each can burn.

    Each share is floored, then the remainder goes one point at a time in part order to a
    part that still has room under its own cap. A total already under the ceiling is kept.
    """
    total = sum(capped_by_part)
    if total <= ceiling:
        return list(capped_by_part)
    shares = [capped * ceiling // total for capped in capped_by_part]
    remainder = ceiling - sum(shares)
    while remainder > 0:
        for index, capped in enumerate(capped_by_part):
            if remainder > 0 and shares[index] < capped:
                shares[index] += 1
                remainder -= 1
    return shares


def _capped_shares(
    sheet: CharacterSheet,
    parts: Sequence[BurnPartRequest],
    ceiling: int,
    pull_costs: Mapping[int, int],
) -> list[int]:
    """What each part burns once its own balance and the one shared ceiling cap it.

    A place's forced part is not hers, so no balance caps it: only the ceiling does.
    """
    capped_by_part = [
        max(
            part.points
            if part.from_place
            else min(
                part.points,
                _available_balance(sheet, part.resonance, pull_costs.get(part.resonance.pk, 0)),
            ),
            0,
        )
        for part in parts
    ]
    return _shared_amounts(capped_by_part, ceiling)


def resolve_burn(  # noqa: PLR0913 - the burn inputs, all keyword
    *,
    sheet: CharacterSheet,
    parts: Sequence[BurnPartRequest],
    runtime_intensity: int,
    pull_costs: Mapping[int, int],
    situation_ctx: SituationContext | None = None,
    forced: tuple[ForcedBurn, ...] = (),
) -> BurnResult:
    """Cap, share, roll and value a burn of several resonances. Debits nothing.

    ``pull_costs`` is what the pull's own cost takes from each resonance (resonance id to
    points), so a part never burns what the pull needs. ``forced`` is every burn a failed
    resist added, carried on the result for ``announce_burn`` to tell. The caller passes each part's
    ``reached`` to ``spend_resonance_for_pull``, which debits it with the pull under the
    same lock and refuses if a balance no longer covers it.

    Raises:
        ResonanceBurnUnavailable: No strain check type is designated.
        ConversionMappingError: A hasty fall with no Fall pair authored; the whole burn is
            refused before anything is rolled.
    """
    from world.checks.services import (  # noqa: PLC0415
        difficulty_points,
        perform_check_with_modifiers,
    )
    from world.combat.services.encounter.config import get_strain_config  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415

    config = get_strain_config()
    if config.strain_check_type_id is None:
        raise ResonanceBurnUnavailable
    # Refuse a hasty fall with no Fall pair before anything is rolled.
    for part in parts:
        _burn_rate(sheet, part.resonance)

    ceiling = burn_ceiling(runtime_intensity, config)
    shares = _capped_shares(sheet, parts, ceiling, pull_costs)
    check_result = None
    reach_percent = 0
    if sum(shares) > 0:
        check_result = perform_check_with_modifiers(
            sheet.character,
            config.strain_check_type,
            target_difficulty=difficulty_points(config.strain_check_difficulty_level),
            situation_ctx=situation_ctx,
            extra_traits=activity_skill_terms(MagicActivity.PUSHING_HARD),
        )
        reach_percent = _reach_percent(check_result.outcome)
    results = []
    for part, share in zip(parts, shares, strict=True):
        reached = share * reach_percent // _PERCENT
        results.append(
            BurnPartResult(
                resonance=part.resonance,
                requested=part.points,
                capped=share,
                reached=reached,
                valuation=value_burn(sheet, part.resonance, reached),
                forced=part.forced,
                from_place=part.from_place,
            )
        )
    return BurnResult(
        parts=tuple(results),
        ceiling=ceiling,
        capped=sum(shares),
        reach_percent=reach_percent,
        check_result=check_result,
        forced=forced,
    )


def declared_burn(*, sheet: CharacterSheet, parts: Sequence[BurnPartRequest]) -> BurnResult:
    """A burn as declared in a fight, before it resolves: what she asked, nothing reached.

    Refuses now what ``resolve_burn`` would refuse later, so a declaration never stands that
    cannot resolve. Rolls nothing and debits nothing (#5347).

    Raises:
        ResonanceBurnUnavailable: No strain check type is designated.
        ConversionMappingError: A hasty fall with no Fall pair authored.
    """
    from world.combat.services.encounter.config import get_strain_config  # noqa: PLC0415

    if get_strain_config().strain_check_type_id is None:
        raise ResonanceBurnUnavailable
    return BurnResult(
        parts=tuple(
            BurnPartResult(
                resonance=part.resonance,
                requested=part.points,
                capped=0,
                reached=0,
                valuation=value_burn(sheet, part.resonance, 0),
                forced=part.forced,
                from_place=part.from_place,
            )
            for part in parts
        ),
        ceiling=0,
        capped=0,
        reach_percent=0,
    )


def _priced(sheet: CharacterSheet, resonance: Resonance, points: int) -> BurnValuation:
    """``value_burn``, but a hasty fall with no Fall pair is worth nothing (a preview prices it)."""
    from world.magic.exceptions import ConversionMappingError  # noqa: PLC0415

    try:
        return value_burn(sheet, resonance, points)
    except ConversionMappingError:
        return BurnValuation(points=points, valued_points=0, strain_units=0, hasty_fall=True)


def capped_burn(
    *,
    sheet: CharacterSheet,
    parts: Sequence[BurnPartRequest],
    runtime_intensity: int,
    pull_costs: Mapping[int, int],
) -> BurnResult:
    """What a burn of ``parts`` comes to when the strain roll reaches all of the capped points.

    A preview's burn: the same balances, the one ceiling and the same valuation as
    ``resolve_burn``, with the reach taken as the full 100 percent so nothing is rolled and
    nothing is debited. A part whose hasty fall has no Fall pair is worth nothing.
    """
    from world.combat.services.encounter.config import get_strain_config  # noqa: PLC0415

    ceiling = burn_ceiling(runtime_intensity, get_strain_config())
    shares = _capped_shares(sheet, parts, ceiling, pull_costs)
    return BurnResult(
        parts=tuple(
            BurnPartResult(
                resonance=part.resonance,
                requested=part.points,
                capped=share,
                reached=share,
                valuation=_priced(sheet, part.resonance, share),
                forced=part.forced,
                from_place=part.from_place,
            )
            for part, share in zip(parts, shares, strict=True)
        ),
        ceiling=ceiling,
        capped=sum(shares),
        reach_percent=_PERCENT,
    )


def burn_message(result: BurnResult, part: BurnPartResult) -> str:
    """The one system line that tells the caster what one part of her burn did.

    A part that reached nothing says why: the ceiling at her intensity is 0, she has no
    balance left once the pull is paid, or her strain check reached none of it.
    """
    name = part.resonance.name
    if part.reached == 0 and part.requested > 0:
        if result.ceiling == 0:
            reason = "you can stoke none of it at this intensity"
        elif part.capped == 0:
            reason = f"you have no {name} resonance left once the pull is paid"
        else:
            reason = "your strain check reached none of it"
        return f"You stoke none of the {part.requested} {name} resonance you asked for: {reason}."
    line = f"You stoke {part.reached} of {part.requested} {name} resonance"
    if part.hasty_fall and part.reached > 0:
        return f"{line}; it falls at the pair rate to {part.valuation.valued_points}."
    return f"{line}."


def debit_burn_parts(sheet: CharacterSheet, result: BurnResult) -> None:
    """Debit a burn no pull carries: each part's reached points from her balance (#5347).

    For a Compulsion's part forced into a fight cast at resolution, after the pull was
    already paid at declaration. A place's part (``from_place``) debits nothing. The rows are
    locked, and a part never takes more than the balance holds now.
    """
    owed = {
        part.resonance.pk: part.reached
        for part in result.parts
        if part.reached > 0 and not part.from_place
    }
    if not owed:
        return
    with transaction.atomic():
        for row in (
            CharacterResonance.objects.select_for_update()
            .filter(character_sheet=sheet, resonance_id__in=owed)
            .order_by("resonance_id")
        ):
            row.balance -= min(row.balance, owed[row.resonance_id])
            row.save(update_fields=["balance"])


def announce_burn(character: ObjectDB, result: BurnResult) -> None:
    """Tell the caster what she burned, one line per part, once the debit commits.

    Sent on commit, so a declaration or cast that rolls back tells her nothing. A burn a
    Compulsion forced into the cast is told first, and only here: this is called once the
    burn is charged, so a cast that was cancelled or refused never says the Abyss was burned
    (#5347).
    """
    from world.magic.services.forced_burn import announce_forced_burn  # noqa: PLC0415

    announce_forced_burn(character, result.forced)
    messages = [burn_message(result, part) for part in result.parts]

    def _send() -> None:
        for message in messages:
            character.msg(message)

    transaction.on_commit(_send)


def burn_part_level_terms(
    *, resonance: Resonance, strain_units: int, hasty_fall: bool, holder_level: int
) -> list[LevelTerm]:
    """The level terms of one burned resonance: its strain units, and a hasty fall's reach.

    The strain units already carry the affinity's ``burn_value`` (and the Fall pair rate on a
    hasty fall), so they become levels once, at the holder's level width. A part that reached
    nothing has no strain units and adds nothing. A hasty fall that reached something adds
    ``HASTY_FALL_BURN_SIZE`` of a level.
    """
    from world.checks.levels import points_to_level_share  # noqa: PLC0415
    from world.mechanics.level_terms import try_level_share  # noqa: PLC0415

    terms: list[LevelTerm] = []
    if strain_units > 0:
        # TODO(5424-copy): the breakdown label for a burned resonance's term.
        terms.append(
            LevelTerm(
                label=f"Burned: {resonance.name}",
                levels=points_to_level_share(strain_units, holder_level=holder_level),
                source_kind=ModifierSourceKind.PULL,
            )
        )
    if hasty_fall:
        fall = try_level_share(
            HASTY_FALL_BURN_SIZE, modifier_level=holder_level, holder_level=holder_level
        )
        if fall:
            # TODO(5424-copy): the breakdown label for an Abyssal caster's hasty fall.
            terms.append(
                LevelTerm(
                    label=f"Fall: {resonance.name}",
                    levels=fall,
                    source_kind=ModifierSourceKind.PULL,
                )
            )
    return terms


def burn_level_terms(sheet: CharacterSheet, result: BurnResult) -> list[LevelTerm]:
    """The level terms of a resolved burn, one set for each part that reached something."""
    from world.mechanics.level_terms import holder_level_of  # noqa: PLC0415

    holder_level = holder_level_of(sheet)
    return [
        term
        for part in result.parts
        for term in burn_part_level_terms(
            resonance=part.resonance,
            strain_units=part.strain_units,
            hasty_fall=part.hasty_fall and part.reached > 0,
            holder_level=holder_level,
        )
    ]


def _intensity_tier_name(runtime_intensity: int) -> str | None:
    """The name of the highest ``IntensityTier`` she has reached, or None below them all."""
    from world.magic.models import IntensityTier  # noqa: PLC0415

    reached = [t for t in IntensityTier.objects.cached_all() if t.threshold <= runtime_intensity]
    if not reached:
        return None
    return max(reached, key=lambda t: t.threshold).name


def _corruption_affinity(resonance: Resonance, hasty_fall_into: Affinity | None) -> Affinity | None:
    """The affinity whose corruption a burn of ``resonance`` leaves, or None.

    A hasty fall leaves the Abyssal corruption it fell into; a raw burn leaves its own
    affinity's corruption, unless that affinity never corrupts (coefficient 0).
    """
    if hasty_fall_into is not None:
        return hasty_fall_into
    if resonance.affinity.corruption_coefficient > 0:
        return resonance.affinity
    return None


def _preview_part(
    sheet: CharacterSheet,
    part: BurnPartRequest,
    *,
    intensity_ceiling: int,
    pull_cost: int,
    capped: int,
) -> tuple[BurnPartPreview, bool]:
    """One resonance's preview row, and whether its burn can be priced at all."""
    from world.magic.exceptions import ConversionMappingError  # noqa: PLC0415

    resonance = part.resonance
    caster_affinity = _caster_affinity(sheet)
    off_affinity = caster_affinity is not None and caster_affinity.pk != resonance.affinity_id
    corruption_affinity = _corruption_affinity(resonance, _hasty_fall_affinity(sheet, resonance))
    corruption_affinity_name = corruption_affinity.name if corruption_affinity is not None else None
    balance = _available_balance(sheet, resonance, pull_cost)
    try:
        conversion, burn_value, hasty_fall = _burn_rate(sheet, resonance)
    except ConversionMappingError:
        return (
            BurnPartPreview(
                resonance_id=resonance.pk,
                ceiling=0,
                strain_units_per_point=Decimal(0),
                hasty_fall=True,
                resonance_name=resonance.name,
                off_affinity=off_affinity,
                corruption_affinity_name=corruption_affinity_name,
                balance=balance,
                requested=part.points,
                capped=0,
            ),
            False,
        )
    return (
        BurnPartPreview(
            resonance_id=resonance.pk,
            ceiling=min(intensity_ceiling, balance),
            strain_units_per_point=conversion * burn_value,
            hasty_fall=hasty_fall,
            resonance_name=resonance.name,
            off_affinity=off_affinity,
            corruption_affinity_name=corruption_affinity_name,
            balance=balance,
            requested=part.points,
            capped=capped,
        ),
        True,
    )


def preview_burn(
    sheet: CharacterSheet,
    parts: Sequence[BurnPartRequest],
    technique: Technique,
    pull_costs: Mapping[int, int],
) -> BurnPreview:
    """The burn numbers and labels the pull preview shows for ``technique``.

    One row per resonance in ``parts``. The points asked are read only for ``requested`` and
    ``capped`` (what they come to after each balance and the one shared ceiling).
    """
    from world.combat.services.encounter.config import get_strain_config  # noqa: PLC0415
    from world.magic.services.techniques import get_runtime_technique_stats  # noqa: PLC0415

    config = get_strain_config()
    stats = get_runtime_technique_stats(technique, sheet.character)
    intensity_ceiling = burn_ceiling(stats.intensity, config)
    shares = _capped_shares(sheet, parts, intensity_ceiling, pull_costs)
    rows = [
        _preview_part(
            sheet,
            part,
            intensity_ceiling=intensity_ceiling,
            pull_cost=pull_costs.get(part.resonance.pk, 0),
            capped=share,
        )
        for part, share in zip(parts, shares, strict=True)
    ]
    return BurnPreview(
        ceiling=intensity_ceiling,
        available=config.strain_check_type_id is not None and all(ok for _row, ok in rows),
        parts=tuple(row for row, _ok in rows),
        ceiling_tier_name=_intensity_tier_name(stats.intensity),
        capped=sum(row.capped for row, _ok in rows),
    )
