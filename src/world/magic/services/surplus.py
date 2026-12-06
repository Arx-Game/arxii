"""The safe amount, the surplus past it, and where the surplus spreads (#5347).

A cast has a safe amount of the Abyss she may burn into it. The Abyss she burns past that is
the surplus, and the surplus costs her a wider mishap range, one containment roll and an
infection that can land in the threads she pulled, in her aura and in her corruption.

The maintainer's rules (2026-11-29):

    "define how much resonance is -safe- for a thread/cast based on a character's control
    ... allow people to pour in more resonance than is safe for a pull/cast, in exchange for
    higher tier pull bonuses/+power/+intensity."

    "Think of it as an infection to different places: the aura could be infected, threads she
    used could be infected, and it's where it happens to spread."

    "Well, it'd cost resonance, right? That's probably enough for non-lethal."

Her affinity skill is not an input: it already counts in the worth roll. The thread's usual
share is the Abyss's share of everything imbued in the threads she pulled, and a thread tied to
another character the same account plays never counts, so one player cannot raise her own safe
amount through her other character.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
import logging
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist

from world.magic.constants import GainSource, TargetKind
from world.magic.exceptions import AffinityNotConfigured, ConversionMappingError
from world.magic.models.affinity import Affinity
from world.magic.models.aura import CharacterResonance
from world.magic.models.fall_redemption import ResonanceConversion
from world.magic.types.burn import (
    BurnPartRequest,
    BurnPartResult,
    BurnResult,
    SafeAmount,
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import WeightedConsequence
    from world.character_sheets.models import CharacterSheet
    from world.checks.constants import InfectionTarget
    from world.combat.models import CombatPull
    from world.magic.models import Resonance, Thread

logger = logging.getLogger(__name__)

_PERCENT = 100

#: The thread kinds whose anchor is a person (the other side of a relationship).
_PERSON_THREAD_KINDS = frozenset({TargetKind.RELATIONSHIP_TRACK, TargetKind.RELATIONSHIP_CAPSTONE})


def abyssal_affinity() -> Affinity | None:
    """The Abyssal affinity, or None on a game that has not configured one."""
    try:
        return Affinity.objects.get_abyssal_affinity()
    except AffinityNotConfigured:
        return None


def _own_character_thread_ids(sheet: CharacterSheet, threads: Sequence[Thread]) -> frozenset[int]:
    """The ids of ``threads`` tied to a character the same account plays as ``sheet``."""
    from world.magic.services.threads import relationship_side_from_row  # noqa: PLC0415
    from world.roster.services.npc_lending import current_player_ids  # noqa: PLC0415

    people: dict[int, int] = {}
    for thread in threads:
        if thread.target_kind not in _PERSON_THREAD_KINDS:
            continue
        row = thread.target_relationship or thread.target_capstone
        if row is None:
            continue
        person_id = relationship_side_from_row(row).target_id
        if person_id is not None:
            people[thread.pk] = person_id
    if not people:
        return frozenset()
    players = current_player_ids({sheet.pk, *people.values()})
    holder_player = players[sheet.pk]
    if holder_player is None:
        return frozenset()
    return frozenset(
        thread_id for thread_id, person_id in people.items() if players[person_id] == holder_player
    )


def thread_abyss_amounts(
    sheet: CharacterSheet, threads: Sequence[Thread], abyss: Affinity
) -> tuple[int, int]:
    """``(Abyssal points, all points)`` imbued in the counted ``threads``.

    Own-character threads are left out. The rows are read once, through the handler that
    already holds every thread's rows.
    """
    handler = sheet.character.threads
    held = {thread.pk: thread for thread in handler.all()}
    pulled = [held.get(thread.pk, thread) for thread in threads]
    skipped = _own_character_thread_ids(sheet, pulled)
    abyssal = total = 0
    for thread in pulled:
        if thread.pk in skipped:
            continue
        for resonance, amount in handler.rows_of(thread):
            total += amount
            if resonance.affinity_id == abyss.pk:
                abyssal += amount
    return abyssal, total


def safe_points(*, abyssal_in_threads: int, total_in_threads: int, reached: int, spare: int) -> int:
    """How many of the reached points are safe Abyss: the thread share of them, plus ``spare``.

    ``floor(Abyssal share of the threads x reached)`` is exact (no rounded percent in
    between). A thread holding nothing has no share. ``spare`` is already the spare control
    times what a spare point makes safe.
    """
    share_part = abyssal_in_threads * reached // total_in_threads if total_in_threads > 0 else 0
    return share_part + spare


def safe_amount(  # noqa: PLR0913 - one cast's inputs, all keyword
    *,
    sheet: CharacterSheet,
    threads: Sequence[Thread],
    burn: BurnResult | None,
    control: int,
    intensity: int,
    waived: bool,
) -> SafeAmount:
    """The safe amount of the Abyss for one cast and the surplus past it.

    With T the points the burn reached over every resonance and A the Abyssal points it
    reached, ``safe = floor(the Abyss's share of the pulled threads x T) + max(control -
    intensity, 0) x StrainConfig.safe_burn_per_spare_control`` and ``surplus = max(0, A -
    safe)``. Control and intensity are levels (#5424): the spare control is the levels of
    control over intensity, the same gap the anima cost and the containment roll read. A part a
    place forced into the cast (``from_place``, #3771) is all past the safe
    amount: it is left out of T and of the safe share, and its Abyssal points join the surplus
    whole. A cast that is ``waived`` (a non-lethal combat encounter) has no surplus. A game
    with no Abyssal affinity has none either.
    """
    from world.combat.services.encounter.config import get_strain_config  # noqa: PLC0415

    abyss = abyssal_affinity()
    spare_control = max(control - intensity, 0)
    spare = spare_control * get_strain_config().safe_burn_per_spare_control
    if abyss is None or burn is None:
        return SafeAmount(0, spare_control, spare, 0, 0, waived)
    in_threads, total = thread_abyss_amounts(sheet, threads, abyss)
    own = [part for part in burn.parts if not part.from_place]
    reached = sum(part.reached for part in own)
    own_abyss = sum(part.reached for part in own if part.resonance.affinity_id == abyss.pk)
    place_abyss = sum(
        part.reached
        for part in burn.parts
        if part.from_place and part.resonance.affinity_id == abyss.pk
    )
    safe = safe_points(
        abyssal_in_threads=in_threads, total_in_threads=total, reached=reached, spare=spare
    )
    return SafeAmount(
        thread_share_percent=in_threads * _PERCENT // total if total > 0 else 0,
        spare_control=spare_control,
        safe=safe,
        abyss_reached=own_abyss + place_abyss,
        surplus=0 if waived else max(0, own_abyss - safe) + place_abyss,
        waived=waived,
    )


def infection_points(surplus: int, percent: int | None) -> int:
    """The points one infection row moves: ``floor(surplus x percent / 100)``, at least 1."""
    return max(1, surplus * (percent or 0) // _PERCENT)


def burned_abyss_resonance(burn: BurnResult | None, abyss: Affinity) -> Resonance | None:
    """The resonance of the Abyssal part that reached the most points, or None.

    The origin of a Mage Scar the surplus queues and the resonance a corruption infection
    lands on. A tie goes to the part named first.
    """
    if burn is None:
        return None
    best: BurnPartResult | None = None
    for part in burn.parts:
        if part.resonance.affinity_id != abyss.pk or part.reached <= 0:
            continue
        if best is None or part.reached > best.reached:
            best = part
    return best.resonance if best is not None else None


def _declared_pulls(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the cast's character, a combat pull reads its sheet
    combat_burn_for: str,
) -> list[CombatPull]:
    """Her active combat pulls this round that ride the action ``combat_burn_for``: the one
    that declared a burn for it, and a pull that declared none."""
    if not combat_burn_for:
        return []
    try:
        pulls = character.combat_pulls.active()
    except ObjectDoesNotExist:
        return []
    return [pull for pull in pulls if pull.burned_for in (combat_burn_for, "")]


def declared_combat_burn(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the cast's character, a combat pull reads its sheet
    combat_burn_for: str,
) -> tuple[tuple[BurnPartRequest, ...], tuple[Thread, ...]]:
    """What a combat pull asked to stoke for the action ``combat_burn_for``, and its threads.

    A fight's burn is only recorded at declaration (``commit_combat_pull`` writes a
    ``PullBurnPart`` per resonance with what she asked); it resolves with the cast it was
    declared for, once (``techniques._fight_cast_burn``, #5347). ``((), ())`` when she
    pulled nothing for the action.
    """
    asked: list[BurnPartRequest] = []
    threads: list[Thread] = []
    for pull in _declared_pulls(character, combat_burn_for):
        if pull.burned_for == combat_burn_for:
            asked.extend(
                BurnPartRequest(resonance=row.resonance, points=row.requested)
                for row in pull.burn_parts.select_related("resonance")
                if not row.forced
            )
        threads.extend(row.thread for row in pull.pull_threads.select_related("thread"))
    return tuple(asked), tuple(threads)


def record_combat_burn(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the cast's character, a combat pull reads its sheet
    combat_burn_for: str,
    burn: BurnResult,
) -> None:
    """Bring the declared pull's ``PullBurnPart`` rows up to what the burn reached (#5347).

    Each part she stoked from her balance updates its resonance's row, or adds one for a
    part a Compulsion forced in another resonance. A part a place supplied is not hers and
    has no row.
    """
    from world.magic.models import PullBurnPart  # noqa: PLC0415

    pull = next(
        (
            row
            for row in _declared_pulls(character, combat_burn_for)
            if row.burned_for == combat_burn_for
        ),
        None,
    )
    if pull is None:
        return
    for part in burn.parts:
        if part.from_place:
            continue
        PullBurnPart.objects.update_or_create(
            combat_pull=pull,
            resonance=part.resonance,
            defaults={
                "reached": part.reached,
                "valued_points": part.valuation.valued_points,
                "strain_units": part.strain_units,
                "hasty_fall": part.hasty_fall,
                "forced": part.forced,
            },
            create_defaults={
                "requested": part.requested,
                "reached": part.reached,
                "valued_points": part.valuation.valued_points,
                "strain_units": part.strain_units,
                "hasty_fall": part.hasty_fall,
                "forced": part.forced,
            },
        )
    restep_pull_for_burn(pull, burn)


def restep_pull_for_burn(pull: CombatPull, burn: BurnResult) -> None:
    """Step a fight pull's sized boosts up for the resonance its burn reached (#5424).

    A fight's pull is committed at declaration, before its burn resolves, so the pull's size
    could not read the burn then. Now that the burn reached something, each sized boost of a
    thread whose resonance was burned is worth the next size up for every point it reached
    (``stepped_size``), the same as a scene cast's pull is. The stored points keep the payer's
    worth: they are scaled by how much the stepped size outgrows the size they were stored at.
    """
    from world.magic.services.pull_effects import get_pull_effects_for_thread  # noqa: PLC0415
    from world.magic.services.resonance import (  # noqa: PLC0415
        pull_extra_resonance,
        sized_boost_points,
        stepped_size,
    )
    from world.mechanics.level_terms import holder_level_of  # noqa: PLC0415

    extra = pull_extra_resonance(burn)
    if not extra:
        return
    holder_level = holder_level_of(pull.participant.character_sheet)
    for effect in pull.resolved_effects.select_related("source_thread"):
        thread = effect.source_thread
        steps = extra.get(thread.resonance_id, 0)
        if not steps or effect.authored_value is None or not effect.scaled_value:
            continue
        row = next(
            (
                candidate
                for candidate in get_pull_effects_for_thread(
                    thread,
                    thread.resonance,
                    tier=effect.source_tier,
                    effect_kind=effect.kind,
                    size=effect.authored_value,
                )
            ),
            None,
        )
        if row is None:
            continue
        before = sized_boost_points(thread, row, holder_level)
        after = sized_boost_points(thread, row, holder_level, steps)
        if not before or after is None:
            continue
        effect.scaled_value = round(effect.scaled_value * after / before)
        effect.authored_value = stepped_size(row.size, steps)
        effect.save(update_fields=["scaled_value", "authored_value"])
    pull.participant.character_sheet.character.combat_pulls.invalidate()


def without_infection_rows(
    consequences: Sequence[WeightedConsequence], surplus: int
) -> list[WeightedConsequence]:
    """``consequences`` with the rows that spread an infection dropped when ``surplus`` is 0.

    An infection row spreads the surplus, so a draw with none has nothing for it to do. One
    query finds the rows, however many there are.
    """
    if surplus > 0 or not consequences:
        return list(consequences)
    from world.checks.constants import EffectType  # noqa: PLC0415
    from world.checks.models import ConsequenceEffect  # noqa: PLC0415

    infecting = set(
        ConsequenceEffect.objects.filter(
            consequence_id__in=[wc.pk for wc in consequences if wc.pk is not None],
            effect_type=EffectType.INFECT_FROM_SURPLUS,
        ).values_list("consequence_id", flat=True)
    )
    return [wc for wc in consequences if wc.pk not in infecting]


def abyssal_counterparts(sources: Iterable[Resonance], abyss: Affinity) -> Mapping[int, Resonance]:
    """Each resonance of ``sources`` mapped (by pk) to its authored Abyssal counterpart.

    A resonance with no ``ResonanceConversion`` into the Abyss is missing from the result.
    """
    rows = ResonanceConversion.objects.filter(
        source_resonance__in=list(sources), target_affinity=abyss
    ).select_related("target_resonance")
    return {row.source_resonance_id: row.target_resonance for row in rows}


def _fall_rate_exists(source: Resonance, abyss: Affinity) -> bool:
    """Whether staff authored a Fall rate from ``source``'s affinity into the Abyss."""
    from world.magic.services.conversion import conversion_pair  # noqa: PLC0415

    try:
        conversion_pair(source.affinity, abyss)
    except ConversionMappingError:
        return False
    return True


def _leading_non_abyssal_rows(
    sheet: CharacterSheet, threads: Sequence[Thread], abyss: Affinity
) -> dict[int, tuple[Resonance, int]]:
    """Each thread's leading resonance that is not of the Abyss and its amount, by thread id;
    a thread that holds nothing but the Abyss is left out."""
    handler = sheet.character.threads
    leading: dict[int, tuple[Resonance, int]] = {}
    for thread in threads:
        row = next(
            (
                (res, amount)
                for res, amount in handler.rows_of(thread)
                if res.affinity_id != abyss.pk
            ),
            None,
        )
        if row is not None:
            leading[thread.pk] = row
    return leading


def spread_into_threads(
    sheet: CharacterSheet, threads: Sequence[Thread], points: int, abyss: Affinity
) -> list[str]:
    """Turn a trickle of each pulled thread's non-Abyssal resonance into the Abyss.

    ``points`` is split evenly over the threads, the remainder going to the first. A thread
    that is a Sanctum thread, holds nothing but the Abyss, or has no
    authored Fall rate moves nothing and is logged. Returns one sentence per thread moved.
    """
    from world.magic.crossing.handlers import thread_display_name  # noqa: PLC0415
    from world.magic.exceptions import ThreadResonanceChangeError  # noqa: PLC0415
    from world.magic.services.thread_resonance import (  # noqa: PLC0415
        change_thread_resonance,
        thread_resonance_refusal,
    )

    if not threads:
        logger.info("Surplus infection of threads: the cast pulled no thread.")
        return []
    # Read every thread's rows before the first move: a move clears the handler's cache.
    leading = _leading_non_abyssal_rows(sheet, threads, abyss)
    counterparts = abyssal_counterparts([res for res, _ in leading.values()], abyss)
    each, extra = divmod(points, len(threads))
    lines: list[str] = []
    for index, thread in enumerate(threads):
        share = each + (extra if index == 0 else 0)
        row = leading.get(thread.pk)
        refusal = thread_resonance_refusal(thread) if row is not None else ""
        if share <= 0 or row is None or refusal:
            logger.info("Surplus infection skipped thread %s: %s", thread.pk, refusal or "no row")
            continue
        source, amount = row
        target = counterparts.get(source.pk)
        if target is None or not _fall_rate_exists(source, abyss):
            logger.info("Surplus infection skipped thread %s: no Fall rate.", thread.pk)
            continue
        try:
            moved = change_thread_resonance(
                sheet,
                thread=thread,
                target_resonance=target,
                from_resonance=source,
                amount=min(share, amount),
            )
        except ThreadResonanceChangeError as exc:
            logger.info("Surplus infection skipped thread %s: %s", thread.pk, exc)
            continue
        lines.append(
            f"{moved.amount_moved} {source.name} in {thread_display_name(thread)} "
            f"turns to {target.name}."
        )
    return lines


def spread_into_aura(sheet: CharacterSheet, points: int, abyss: Affinity) -> list[str]:
    """Convert ``points`` of her non-Abyssal resonance with the most lifetime to the Abyss.

    The conversion is at the authored Fall rate. Nothing moves, and one line is logged, when
    she holds no such resonance or no Fall rate is authored. Returns the sentence for what
    landed (empty when nothing did).
    """
    from world.magic.services.conversion import (  # noqa: PLC0415
        conversion_pair,
        convert_resonance_amount,
    )

    source_row = (
        CharacterResonance.objects.filter(character_sheet=sheet, lifetime_earned__gt=0)
        .exclude(resonance__affinity=abyss)
        .select_related("resonance__affinity")
        .order_by("-lifetime_earned", "pk")
        .first()
    )
    if source_row is None:
        logger.info("Surplus infection of the aura: no resonance to convert.")
        return []
    source = source_row.resonance
    target = abyssal_counterparts([source], abyss).get(source.pk)
    try:
        pair = conversion_pair(source.affinity, abyss)
    except ConversionMappingError:
        pair = None
    if target is None or pair is None:
        logger.info("Surplus infection of the aura: no Fall rate from %s.", source.affinity_id)
        return []
    convert_resonance_amount(
        sheet,
        source_resonance=source,
        target_resonance=target,
        amount=min(points, source_row.lifetime_earned),
        multiplier=pair.conversion_multiplier,
        gain_source=GainSource.SURPLUS_INFECTION,
    )
    return ["The Abyss seeps into your aura."]


def spread_into_corruption(
    sheet: CharacterSheet, resonance: Resonance | None, points: int
) -> list[str]:
    """Accrue ``points`` of corruption on the resonance whose burn reached the most Abyss.

    Nothing accrues, and one line is logged, when no Abyssal part reached any points.
    """
    from world.magic.services.corruption import accrue_corruption  # noqa: PLC0415
    from world.magic.types.corruption import CorruptionSource  # noqa: PLC0415

    if resonance is None or points <= 0:
        logger.info("Surplus infection of corruption: no burned Abyssal resonance.")
        return []
    accrue_corruption(
        character_sheet=sheet,
        resonance=resonance,
        amount=points,
        source=CorruptionSource.SURPLUS_INFECTION,
    )
    return ["The Abyss adds to your corruption."]


def spread_surplus(
    sheet: CharacterSheet,
    *,
    target: InfectionTarget | str,
    points: int,
    threads: Sequence[Thread],
    burned_resonance: Resonance | None,
) -> list[str]:
    """Spread ``points`` of the surplus into ``target``; the sentences for what landed."""
    from world.checks.constants import InfectionTarget  # noqa: PLC0415

    abyss = abyssal_affinity()
    if abyss is None or points <= 0:
        return []
    if target == InfectionTarget.THREADS:
        return spread_into_threads(sheet, threads, points, abyss)
    if target == InfectionTarget.AURA:
        return spread_into_aura(sheet, points, abyss)
    if target == InfectionTarget.CORRUPTION:
        return spread_into_corruption(sheet, burned_resonance, points)
    return []
