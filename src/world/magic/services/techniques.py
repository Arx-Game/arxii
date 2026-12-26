"""Technique use / runtime stat service functions for the magic system."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from functools import partial
import logging
import math
from typing import TYPE_CHECKING

from django.db import transaction

from core.table_cache import cached_table_rows
from evennia_extensions.models import RoomProfile
from flows.constants import EventName
from flows.emit import emit_event
from flows.events.payloads import (
    TechniqueAffectedPayload,
    TechniqueCastPayload,
    TechniquePreCastPayload,
)
from world.magic.constants import (
    RESONANCE_ENVIRONMENT_LEDGER_LABEL,
    AffinityInteractionKind,
    PlaceRollScope,
    PowerStage,
    ResistResult,
)
from world.magic.models import CharacterAnima, IntensityTier, SoulfrayConfig
from world.magic.services.anima import deduct_anima
from world.magic.services.resonance_environment import (
    evaluate_resonance_environment,
    kindling_replaces_alignment,
    resonance_environment_for_cast,
)
from world.magic.services.soulfray import (
    _resolve_mishap,
    accumulate_soulfray,
    cast_shortfall_scope,
    get_soulfray_warning,
    roll_containment,
    select_mishap_pool,
)
from world.magic.services.surplus import (
    abyssal_affinity,
    burned_abyss_resonance,
    declared_combat_burn,
    safe_amount,
)
from world.magic.types import (
    AnimaCostResult,
    ResonanceInvolvement,
    RuntimeTechniqueStats,
    SoulfrayWarning,
    TechniqueUseResult,
)
from world.magic.types.burn import SurplusDraw
from world.magic.types.power_ledger import PowerLedger, PowerLedgerBuilder
from world.magic.types.pull import ResolvedPullEffect
from world.mechanics.constants import (
    TECHNIQUE_STAT_CATEGORY_NAME,
    TECHNIQUE_STAT_CONTROL,
    TECHNIQUE_STAT_INTENSITY,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence
    from typing import Any

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.combat.models import CombatPull
    from world.forms.models import FormCombatProfile
    from world.magic.models import Resonance, Restriction, Technique, Thread
    from world.magic.services.edges import CastEdge
    from world.magic.services.fury import FuryCast
    from world.magic.services.power_terms import ApplicableThread
    from world.magic.services.resonance_environment import ResonanceEnvironmentEffect
    from world.magic.types import MishapResult
    from world.magic.types.burn import BurnResult, SafeAmount
    from world.magic.types.magic_skills import CastCheck
    from world.magic.types.personalization import PricePayment
    from world.magic.types.place_conditions import PlaceResist
    from world.magic.types.pull import CastPullDeclaration, PowerPart, PullActionContext
    from world.magic.types.substance import SubstancePlan
    from world.mechanics.models import ModifierTarget
    from world.vitals.models import Wound


logger = logging.getLogger(__name__)
_STRAIN_INTEGER_ERROR = "Strain commitment must be an integer."
_STRAIN_NEGATIVE_ERROR = "Strain commitment cannot be negative."
#: The power ledger line for the resonance a failed resist adds to a cast (#3771). The
#: resonance is never named: she may not sense it.


def _get_technique_stat_targets() -> dict[str, ModifierTarget]:
    """Look up technique_stat ModifierTargets from the cached catalog (#1846).

    Returns a dict mapping target name to ModifierTarget instance.
    Missing keys mean no modifiers are configured for that stat.
    """
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415

    wanted = {TECHNIQUE_STAT_INTENSITY, TECHNIQUE_STAT_CONTROL}
    return {
        t.name: t
        for t in ModifierTarget.objects.cached_all()
        if t.category.name == TECHNIQUE_STAT_CATEGORY_NAME and t.name in wanted
    }


def _get_power_targets() -> list[ModifierTarget]:
    """Look up all 'power'-category ModifierTargets from the cached catalog (#1846).

    Returns all power targets (global, resonance-scoped, and damage-type-scoped).
    Caller filters by the technique's resonances and damage types.
    """
    from world.mechanics.constants import POWER_CATEGORY_NAME  # noqa: PLC0415
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415

    return [
        t for t in ModifierTarget.objects.cached_all() if t.category.name == POWER_CATEGORY_NAME
    ]


def _get_character_sheet(character: ObjectDB) -> CharacterSheet | None:
    """Get the CharacterSheet for a character, or None if not found."""
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    try:
        return CharacterSheet.objects.get(character=character)
    except CharacterSheet.DoesNotExist:
        return None


def _get_social_safety_bonus() -> int:
    """Return the social safety control bonus for unengaged characters.

    Staff-tunable via ``SoulfrayConfig.social_safety_bonus`` (default 10) — raising
    it lowers the effective anima cost of casting outside combat. Falls back to the
    model's own default when the singleton is missing (mirrors ``apply_anima_ritual_
    outcome``'s handling of the same config in ``anima.py``); the "soulfray-config"
    TUNING row on the required-content dashboard already reports that gap, so no
    separate guard is needed here.
    """
    from world.magic.models.soulfray import SoulfrayConfig  # noqa: PLC0415

    config = SoulfrayConfig.objects.cached_singleton()
    # Fallback matches SoulfrayConfig.social_safety_bonus's own field default.
    return 10 if config is None else config.social_safety_bonus


def _get_intensity_tier_control_modifier(runtime_intensity: int) -> int:
    """Look up the IntensityTier for a given intensity and return its control_modifier.

    Finds the highest tier whose threshold is <= runtime_intensity, scanning
    the cached catalog (#1846) in Python instead of an ORDER BY ... LIMIT 1
    query per call. Returns 0 if no tier matches.
    """
    candidates = [t for t in IntensityTier.objects.cached_all() if t.threshold <= runtime_intensity]
    if not candidates:
        return 0
    return max(candidates, key=lambda t: t.threshold).control_modifier


def _character_is_in_audere(character: ObjectDB) -> bool:
    """Return True if the character has an active Audere ConditionInstance."""
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.magic.audere import audere_condition_id  # noqa: PLC0415

    audere_id = audere_condition_id()
    if audere_id is None:
        return False
    return ConditionInstance.objects.filter(target=character, condition_id=audere_id).exists()


def _character_has_fatigue_collapse_immune(character: ObjectDB) -> bool:
    """Return True if the character has any active condition granting fatigue_collapse_immune."""
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.conditions.services import in_force_q  # noqa: PLC0415

    return ConditionInstance.objects.filter(
        in_force_q(),
        target=character,
        condition__properties__name="fatigue_collapse_immune",
    ).exists()


@dataclass
class _PullSpend:
    """Resonance one pull spent on a cast, for corruption (#4736).

    ``raw`` counts the pull cost plus any burn valued in its own affinity;
    ``hasty_fall_points`` are burned points that fell at the pair rate.
    """

    raw: int = 0
    hasty_fall_points: int = 0

    def add_burn(self, *, points: int, valued_points: int, hasty_fall: bool) -> None:
        if hasty_fall:
            self.hasty_fall_points += valued_points
        else:
            self.raw += points


def _pull_spends_for_cast(
    *,
    character: ObjectDB,
    cast_pull: CastPullDeclaration | None,
    cast_pull_spent: int,
    burn_result: BurnResult | None,
    read_combat_pulls: bool = True,
) -> dict[int, tuple[Resonance, _PullSpend]]:
    """Resonance pk -> what the pulls of this cast spent, burns included.

    Reads the character's active combat pulls for the round (combat casts and clash
    contributions) and the non-combat cast pull charged with this cast, so a pull's
    spend reaches corruption on both paths. The cast's burn is ``burn_result`` in either
    context: a fight's burn resolves with the cast it was declared for (#5347), so it is
    counted once, from there.

    ``read_combat_pulls=False`` skips the combat-pull read (one query per caster) when
    the caller knows no combat pull can add an involvement.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    spends: dict[int, tuple[Resonance, _PullSpend]] = {}
    active_pulls: list[CombatPull] = []
    if read_combat_pulls:
        try:
            active_pulls = character.combat_pulls.active()
        except ObjectDoesNotExist:
            # Character has no CharacterSheet (e.g., NPCs); treat as no active pulls.
            active_pulls = []
    for pull in active_pulls:
        _add_payer_spends(
            spends,
            pull.resonance_spent,
            [row.paying_resonance for row in pull.pull_threads.all()],
        )
    if cast_pull is not None:
        _add_payer_spends(
            spends,
            cast_pull_spent,
            [cast_pull.payer_for(thread) for thread in cast_pull.threads],
        )
    # The cast's own burn: a non-combat pull's, or a part a place forced into any cast
    # (#3771, #5347), which a cast with no pull, and a combat cast, carry too.
    if burn_result is not None:
        _add_burn_spends(
            spends,
            [
                (
                    part.resonance,
                    part.valuation.points,
                    part.valuation.valued_points,
                    part.valuation.hasty_fall,
                )
                for part in burn_result.parts
            ],
        )
    return spends


def _add_burn_spends(
    spends: dict[int, tuple[Resonance, _PullSpend]],
    burns: list[tuple[Resonance, int, int, bool]],
) -> None:
    """Add each burn part, ``(resonance, points, valued points, hasty fall)``, to its own
    resonance's spend (#5347). A part that burned nothing adds nothing."""
    for resonance, points, valued_points, hasty_fall in burns:
        if points > 0:
            spends.setdefault(resonance.pk, (resonance, _PullSpend()))[1].add_burn(
                points=points, valued_points=valued_points, hasty_fall=hasty_fall
            )


def _add_payer_spends(
    spends: dict[int, tuple[Resonance, _PullSpend]], spent: int, payers: list[Resonance]
) -> None:
    """Add what a pull paid to each of its threads' paying resonances (#5066, #5123).

    A pull may mix payers; each thread paid the same tier cost from its payer (maintainer
    ruling 2026-11-11), so the pull's recorded ``spent`` is split evenly over its threads
    (any remainder to the first) and charged to each thread's payer.
    """
    if not payers or spent <= 0:
        return
    each, remainder = divmod(spent, len(payers))
    for index, payer in enumerate(payers):
        share = each + (remainder if index == 0 else 0)
        entry = spends.setdefault(payer.pk, (payer, _PullSpend()))
        entry[1].raw += share


def _build_resonance_involvements(  # noqa: PLR0913 - the cast plus its charged pull
    *,
    character: ObjectDB,
    runtime_intensity: int,
    cast_resonance: Resonance | None,
    cast_pull: CastPullDeclaration | None = None,
    cast_pull_spent: int = 0,
    burn_result: BurnResult | None = None,
    combat_burn_for: str = "",
) -> tuple[ResonanceInvolvement, ...]:
    """Compute per-resonance involvement for one cast.

    A cast is worked in one resonance (#5231): the whole ``runtime_intensity`` goes to
    ``cast_resonance`` as its ``stat_bonus_contribution``. What a place forced into the cast
    is a burn part (#3771, #5347) and corrupts like every other burn.

    thread_pull_resonance_spent sums the resonance this cast's pulls spent: the
    character's active CombatPull rows and the non-combat ``cast_pull`` charged with
    the cast, each with the resonance burned raw beside it (#4736). A pull attaches to the
    resonance that paid for it, whichever resonance the cast is worked in, so a pull paid
    in Abyssal corrupts as it always did. Burned points that fell at the pair rate are
    carried as ``hasty_fall_points``.
    """
    spends = _pull_spends_for_cast(
        character=character,
        cast_pull=cast_pull,
        cast_pull_spent=cast_pull_spent,
        burn_result=burn_result,
        # Combat pulls exist only in a combat encounter, whose casts and clash
        # contributions name ``combat_burn_for``. Any other cast reads them only to add
        # to its resonance, so with none it skips the per-caster query (#1846).
        read_combat_pulls=cast_resonance is not None or bool(combat_burn_for),
    )
    if cast_resonance is None and not spends:
        return ()

    worked_in: dict[int, tuple[Resonance, int]] = {}
    if cast_resonance is not None:
        worked_in[cast_resonance.pk] = (cast_resonance, runtime_intensity)
    involved = list(worked_in.values())
    involved.extend((res, 0) for pk, (res, _spend) in spends.items() if pk not in worked_in)

    involvements = []
    for resonance, share in involved:
        spend = spends.get(resonance.pk, (resonance, _PullSpend()))[1]
        involvements.append(
            ResonanceInvolvement(
                resonance=resonance,
                stat_bonus_contribution=share,
                thread_pull_resonance_spent=spend.raw,
                hasty_fall_points=spend.hasty_fall_points,
            )
        )
    return tuple(involvements)


def _power_term_label(provider: Callable[..., int]) -> str:
    """Human-readable ledger label for a power-term provider function.

    ``level_power_term`` → "level power"; falls back to the cleaned name for
    any provider that does not follow the ``*_term`` convention.
    """
    name = provider.__name__
    name = name.removesuffix("_term")
    return name.replace("_", " ")


def _partition_power_targets(
    *,
    technique: Technique | None,
    character: object,
    cast_resonance: Resonance | None = None,
) -> tuple[ModifierTarget | None, ModifierTarget | None, list[ModifierTarget]]:
    """Split scope-matched power targets into (multiplier_target, team_lane_target, flat_targets).

    A target matches when it passes both scope gates (AND semantics; null = global):
    - Resonance: target_resonance is None, or matches the resonance the cast is worked in
      (``cast_working_resonances``: every Gift-thread resonance only when no cast resonance
      is given, #5231).
    - Damage-type: target_damage_type is None, or matches a technique damage profile.
    Untyped damage profiles (damage_type=None) never count as a damage-type match.

    ``team_lane_target`` (#2643) is the bounded ``team_damage_percent`` target — same
    "power" category as ``power_multiplier`` (so it's caught by ``_get_power_targets()``
    without a separate query), but bucketed OUT of ``flat_targets`` and read/clamped as
    its own lane in ``_apply_power_multiplier_stage``, never additively via the FLAT stage.
    """
    from world.mechanics.constants import (  # noqa: PLC0415
        POWER_MULTIPLIER_TARGET_NAME,
        TEAM_DAMAGE_PERCENT_TARGET_NAME,
    )

    technique_resonance_ids: set[int] = set()
    technique_damage_type_ids: set[int] = set()
    if technique is not None:
        from world.magic.specialization.services import cast_working_resonances  # noqa: PLC0415

        technique_resonance_ids = {
            r.id for r in cast_working_resonances(character, technique, cast_resonance)
        }
        technique_damage_type_ids = {
            p.damage_type_id
            for p in technique.damage_profiles.all()
            if p.damage_type_id is not None
        }

    multiplier_target: ModifierTarget | None = None
    team_lane_target: ModifierTarget | None = None
    flat_targets: list[ModifierTarget] = []
    for target in _get_power_targets():
        resonance_matches = (
            target.target_resonance_id is None
            or target.target_resonance_id in technique_resonance_ids
        )
        damage_type_matches = (
            target.target_damage_type_id is None
            or target.target_damage_type_id in technique_damage_type_ids
        )
        if not (resonance_matches and damage_type_matches):
            continue
        if target.name == POWER_MULTIPLIER_TARGET_NAME:
            multiplier_target = target
        elif target.name == TEAM_DAMAGE_PERCENT_TARGET_NAME:
            team_lane_target = target
        else:
            flat_targets.append(target)
    return multiplier_target, team_lane_target, flat_targets


_VOW_STACK_WEIGHTS: tuple[Decimal, ...] = (Decimal(1), Decimal("0.5"), Decimal("0.25"))


def vow_keyed_diminished_total(deltas_by_vow: dict[int | None, list[int]]) -> int:
    """Vow-keyed diminishing-returns total for the bounded team-damage-percent lane (#2643).

    Contributions sharing one ``source_vow`` key (including the ``None`` "no engaged
    role" key, which is its own group like any named vow) are sorted DESCENDING and
    weighted 100% / 50% / 25% / 25%... — the 4th-and-beyond contribution in a group all
    weight ×0.25, no further decay. Distinct vow groups stack FULLY against each other:
    diminishing returns only bites WITHIN a single vow's stack — the whole point is to
    reward multi-vow synergy over one vow spammed. (Today's identical-technique
    single-instance-per-(target,template) stacking rule already prevents one condition
    instance from appearing twice in a group's input list.)

    Pure function — performs no clamping; the caller clamps the returned total to the
    lane's band.
    """
    total = Decimal(0)
    for deltas in deltas_by_vow.values():
        for index, value in enumerate(sorted(deltas, reverse=True)):
            weight = _VOW_STACK_WEIGHTS[min(index, len(_VOW_STACK_WEIGHTS) - 1)]
            total += Decimal(value) * weight
    return int(total.to_integral_value(rounding=ROUND_HALF_UP))


def _team_lane_delta(
    sheet: CharacterSheet, team_lane_target: ModifierTarget
) -> tuple[int, list[str]]:
    """Bounded team-damage-percent lane read: vow-keyed DR, then clamp (#2643).

    Groups the lane's per-instance condition contributions
    (``get_condition_modifier_vow_contributions``) by ``source_vow_id`` and runs them
    through ``vow_keyed_diminished_total``, then clamps to
    ``±TEAM_BUFF_LANE_CAP_PERCENT``. Returns ``(clamped_delta, source_names)`` — the
    names feed the caller's combined ledger label.
    """
    from world.conditions.services import get_condition_modifier_vow_contributions  # noqa: PLC0415
    from world.magic.constants import TEAM_BUFF_LANE_CAP_PERCENT  # noqa: PLC0415

    contributions = get_condition_modifier_vow_contributions(sheet, team_lane_target)
    if not contributions:
        return 0, []

    deltas_by_vow: dict[int | None, list[int]] = {}
    names: list[str] = []
    for contribution in contributions:
        deltas_by_vow.setdefault(contribution.source_vow_id, []).append(contribution.value)
        names.append(contribution.source_name)

    raw_total = vow_keyed_diminished_total(deltas_by_vow)
    clamped = max(-TEAM_BUFF_LANE_CAP_PERCENT, min(TEAM_BUFF_LANE_CAP_PERCENT, raw_total))
    return clamped, names


def _apply_power_multiplier_stage(
    builder: PowerLedgerBuilder,
    *,
    sheet: CharacterSheet,
    multiplier_target: ModifierTarget | None,
    team_lane_target: ModifierTarget | None,
) -> None:
    """Add ONE aggregate MULTIPLIER entry (applies to base only) — the composition of
    the legacy unbounded ``power_multiplier`` target and the bounded
    ``team_damage_percent`` lane (#2643).

    **Composition — the ONLY buff-multiplier lane, forever (ADR-0158, the EQ2 lane
    guard: a second multiplicative stage would let two bounded lanes compound into an
    effectively-unbounded one).** The two targets are read SEPARATELY, using the same
    condition/CharacterModifier read helpers each already used, but folded into a
    SINGLE ``builder.multiply`` call::

        total_delta = lane_delta_clamped + legacy_delta

    ``lane_delta_clamped`` is ``team_damage_percent``'s summed delta after vow-keyed
    diminishing returns (see ``_team_lane_delta``), clamped to
    ``±TEAM_BUFF_LANE_CAP_PERCENT``. ``legacy_delta`` is the untouched
    ``power_multiplier`` aggregate — pre-existing percent sources on that target are
    intentionally left OUTSIDE the band for this issue's scope (folding them into the
    lane is flagged future within-lane tuning, not a #2643 requirement). Either target
    may be ``None`` (not present in this cast's scope-matched set); the entry is only
    added when at least one target IS present (guarded by the caller).
    """
    from world.conditions.services import (  # noqa: PLC0415
        get_condition_modifier_breakdown,
        get_condition_modifier_total,
    )
    from world.mechanics.services import get_modifier_breakdown  # noqa: PLC0415

    names: list[str] = []
    legacy_delta = 0
    if multiplier_target is not None:
        mult_breakdown = get_modifier_breakdown(sheet, multiplier_target)
        mult_condition_rows = get_condition_modifier_breakdown(sheet, multiplier_target)
        legacy_delta = mult_breakdown.total + get_condition_modifier_total(sheet, multiplier_target)
        names += [
            s.source_name
            for s in mult_breakdown.sources
            if s.source_name and not s.blocked_by_immunity
        ]
        names += [name for name, _value in mult_condition_rows if name]

    lane_delta_clamped = 0
    if team_lane_target is not None:
        lane_delta_clamped, lane_names = _team_lane_delta(sheet, team_lane_target)
        names += lane_names

    delta = lane_delta_clamped + legacy_delta
    label = ", ".join(names) if names else "power multipliers"
    builder.multiply(PowerStage.MULTIPLIER, label, delta)


def _environment_amplifies(environment: ResonanceEnvironmentEffect | None) -> bool:
    """True when the resonance environment adds power (ALIGNED AMPLIFY, positive magnitude).

    Only AMPLIFY adds power here. Double-count guards:
      - OPPOSED (REJECT/REPEL): NO power change — its penalty is the existing Step 10
        backfire; subtracting power here would double-count the same opposition.
      - ALIGNED persistent presence boon: applied as a ConditionInstance on move and
        already flows through the FLAT/condition stage; no entry here.
      - CORRUPT: deferred; no entry.
      - A place that kindles the caster's own affinity (#3771): kindling raises the
        resonance instead (``kindling_replaces_alignment``); no entry.
    """
    return (
        environment is not None
        and environment.kind == AffinityInteractionKind.AMPLIFY
        and environment.magnitude > 0
        and not kindling_replaces_alignment(environment)
    )


def _add_environment_stage(
    builder: PowerLedgerBuilder,
    *,
    environment: ResonanceEnvironmentEffect | None,
    substance_lines: Sequence[tuple[str, int]],
) -> None:
    """The ENVIRONMENT stage: the place's resonance reaction (#639) and her Primum (#5125).

    The lines read different things, so affinity is not counted twice: the first reads the
    room's resonances, the rest are one line per Primum source her gift's substance draws on.
    """
    if _environment_amplifies(environment):
        builder.add(
            PowerStage.ENVIRONMENT, RESONANCE_ENVIRONMENT_LEDGER_LABEL, environment.magnitude
        )
    for label, amount in substance_lines:
        if amount:
            builder.add(PowerStage.ENVIRONMENT, label, amount)


def _add_flat_stage(
    builder: PowerLedgerBuilder,
    *,
    sheet: CharacterSheet,
    flat_targets: Sequence[ModifierTarget],
) -> None:
    """Add one FLAT line per modifier source and condition on each flat power target."""
    from world.conditions.services import get_condition_modifier_breakdown  # noqa: PLC0415
    from world.mechanics.services import get_modifier_breakdown  # noqa: PLC0415

    for target in flat_targets:
        for source in get_modifier_breakdown(sheet, target).sources:
            if source.blocked_by_immunity:
                continue
            builder.add(PowerStage.FLAT_MODIFIER, source.source_name, source.final_value)
        for name, value in get_condition_modifier_breakdown(sheet, target):
            builder.add(PowerStage.FLAT_MODIFIER, name, value)


def _derive_power(  # noqa: PLR0913 — internal helper, one kwarg per orthogonal cast input
    *,
    channeled_intensity: int,
    technique: Technique | None,
    character: ObjectDB | None,
    applicable_threads: Sequence[ApplicableThread] | None = None,
    environment: ResonanceEnvironmentEffect | None = None,
    situation_ctx: object | None = None,
    target_sheet: CharacterSheet | None = None,
    price_payment: PricePayment | None = None,
    substance_lines: Sequence[tuple[str, int]] = (),
    cast_resonance: Resonance | None = None,
    resonance_worth_percent: int = 100,
    pulled_threads: Sequence[Thread] = (),
    cast_edge: CastEdge | None = None,
    announce: bool = True,
    base_level_points: int = 0,
) -> PowerLedger:
    """Derive effective power as an ordered ledger. NEVER stored — recomputed each cast.

    ``base_level_points`` (#5671): the part of ``channeled_intensity`` that raises the cast's
    damage and healing levels (``PowerLedgerEntry.level_points``). The rest of it is the
    technique's own intensity and the fight's, which those levels count by themselves.

    ``substance_lines`` (#5125): ``(label, power)`` per Primum source her gift's substance
    draws on, after any conjuring this cast makes, one ENVIRONMENT line each ("Surroundings:
    fire"). Computed once in ``use_technique`` from the cast's ``SubstancePlan``.

    ``cast_resonance`` (#5231): the one resonance the cast is worked in, forwarded into
    ``PowerTermContext`` for ``kindled_cast_power_term``. ``None`` (the default) adds nothing.

    ``resonance_worth_percent`` (#5308): what the cast resonance's affinity check made a
    kindled cast worth, forwarded into ``PowerTermContext`` for ``kindled_cast_power_term``.
    100 (the default, and every preview) scales nothing.

    ``pulled_threads`` (#5347): the threads this cast pulls, forwarded into ``PowerTermContext``
    so every other kindled resonance on them adds its power by its share of the thread.

    ``cast_edge`` (#5347): the cast's power split by affinity and what it is measured against,
    forwarded into ``PowerTermContext``. Each part whose affinity beats the target's gets its
    own TERM line (``affinity_edge_lines``). ``None`` (the default, and every preview) adds none.

    ``announce`` (#5347): False for a preview, so a vow perk that fires is counted but not
    announced to the room and nothing is written. Every real cast announces.

    ``price_payment`` (#4099): the cast's one price decision, forwarded unchanged into
    ``PowerTermContext`` for ``price_power_term``. ``None`` (the default, and every
    non-cast caller) adds no price power.

    ``situation_ctx`` (#2536, Task 4): forwarded unchanged into
    ``PowerTermContext`` for the TERM stage's ``vow_situational_power_term``
    provider — a ``CombatRoundContext`` when called from the combat cast path
    (``resolve_combat_technique`` → ``use_technique`` → here), ``None``
    otherwise. Defaulted so every existing caller (non-combat casts, every
    test in ``test_power_derivation.py``) is unaffected.

    ``target_sheet`` (#2536, Task 4 review fix): forwarded unchanged into
    ``PowerTermContext`` for the same TERM-stage provider — the cast's
    primary target's ``CharacterSheet``, or ``None`` for a targetless cast /
    an NPC-only target with no linked ``CharacterSheet``. Defaulted so every
    existing caller is unaffected.

    The returned :class:`PowerLedger` records every contribution as an entry; its
    ``total`` is the effective power (floored at 0). The numerics are identical to
    the prior int-returning implementation::

        flat   = Σ (additive power contributions)
        delta  = Σ (power_multiplier percent-delta contributions)   # 0 when none
        scaled = round(channeled_intensity * (100 + delta) / 100)
        power  = max(0, scaled + flat + Σ provider(ctx))

    **Stage ordering vs. display ordering.** The multiplier mathematically applies
    to the BASE channeled intensity ONLY (never to flats or terms), so to reproduce
    the single-round ``round(base * (100 + delta) / 100)`` exactly we apply the
    MULTIPLIER stage FIRST (one aggregate call, never per-source — per-source
    ``multiply`` would round repeatedly and drift), then per-source FLAT adds, then
    TERM adds. The ledger therefore *displays* MULTIPLIER before FLAT; this is
    intentional and required for numeric fidelity.

    **The bounded team-damage-percent lane (#2643)** rides the SAME MULTIPLIER stage —
    see ``_apply_power_multiplier_stage`` for the two-target composition (legacy
    unbounded ``power_multiplier`` + the vow-keyed-DR'd, clamped ``team_damage_percent``
    lane, folded into one ``delta`` before this single multiply). It is never a second
    multiplicative stage (ADR-0158).

    A target is matched when it passes both scope gates (AND semantics; null = global):
    - Resonance scope: target_resonance is None, or matches the resonance the cast is worked in
      (#5231; every gift resonance only for a caller that names no cast resonance).
    - Damage-type scope: target_damage_type is None, or matches a technique damage profile.
    Untyped damage profiles (damage_type=None) never count as a damage-type match.
    Power-scoped contributions raise landed effect only; channeled intensity
    (anima/mishap/Soulfray) is untouched by construction.
    """
    from world.magic.services.power_terms import (  # noqa: PLC0415
        PROVIDERS_COUNTED_IN_LEVELS,
        PowerTermContext,
        affinity_edge_lines,
        get_power_term_providers,
    )

    if character is None:
        return PowerLedgerBuilder(base=max(0, channeled_intensity)).build()
    sheet = _get_character_sheet(character)
    if sheet is None:
        return PowerLedgerBuilder(base=max(0, channeled_intensity)).build()

    multiplier_target, team_lane_target, flat_targets = _partition_power_targets(
        technique=technique, character=character, cast_resonance=cast_resonance
    )

    builder = PowerLedgerBuilder(
        base=channeled_intensity,
        base_level_points=base_level_points,
        resonance_worth_percent=resonance_worth_percent,
    )

    # --- MULTIPLIER stage (applies to base only; single aggregate call) ---
    if multiplier_target is not None or team_lane_target is not None:
        _apply_power_multiplier_stage(
            builder,
            sheet=sheet,
            multiplier_target=multiplier_target,
            team_lane_target=team_lane_target,
        )

    # --- FLAT stage (per source; addition does not round) ---
    _add_flat_stage(builder, sheet=sheet, flat_targets=flat_targets)

    # --- TERM stage (per provider) ---
    ctx = PowerTermContext(
        sheet=sheet,
        technique=technique,
        applicable_threads=applicable_threads or [],
        situation_ctx=situation_ctx,
        target_sheet=target_sheet,
        price_payment=price_payment,
        cast_resonance=cast_resonance,
        resonance_worth_percent=resonance_worth_percent,
        pulled_threads=tuple(pulled_threads),
        edge_parts=cast_edge.parts if cast_edge is not None else (),
        edge_target_affinity=cast_edge.target_affinity if cast_edge is not None else None,
        edge_target_is_wound=cast_edge.target_is_wound if cast_edge is not None else False,
        edge_worth_by_affinity=cast_edge.worth_by_affinity if cast_edge is not None else {},
        edge_target_skill_rank=cast_edge.target_skill_rank if cast_edge is not None else 0,
        announce=announce,
    )
    for provider in get_power_term_providers():
        builder.add(
            PowerStage.TERM,
            _power_term_label(provider),
            provider(ctx),
            raises_level=provider not in PROVIDERS_COUNTED_IN_LEVELS,
        )
    # An edge is an additive term too (ADR-0158), itemised per part so the caster reads which
    # part earned it.
    for line in affinity_edge_lines(ctx):
        builder.add(PowerStage.TERM, line.label, line.amount)

    _add_environment_stage(
        builder,
        environment=environment,
        substance_lines=substance_lines,
    )

    return builder.clamp_floor().build()


def get_runtime_technique_stats(
    technique: Technique,
    character: ObjectDB | None,
    *,
    apply_variant: bool = True,
    character_technique=None,
    preferred_resonance=None,
) -> RuntimeTechniqueStats:
    """Calculate runtime intensity and control for a technique.

    Combines base values with identity modifiers (from CharacterModifier),
    process modifiers (from CharacterEngagement), social safety bonus
    (when not engaged), and IntensityTier control modifier.

    ``apply_variant`` (default ``True``) controls whether the gift-technique
    variant is resolved.  Pass ``apply_variant=False`` to obtain the raw
    base-form stats, e.g. for cost-clamping in ``use_technique`` (#1581 Task 7).

    ``character_technique`` (#2022): when the technique was role-granted
    (``CharacterTechnique.role_source`` is set), the variant resolver uses the
    COVENANT_ROLE thread level instead of the GIFT thread level.

    ``preferred_resonance`` (#1619): when the character holds multiple GIFT
    threads at different resonances, the caller may pass the resonance the
    player chose at cast time. Forwarded to ``resolve_specialized_variant``.
    """
    if character is None:
        return RuntimeTechniqueStats(
            intensity=technique.intensity,
            control=technique.control,
        )

    # Fetch the sheet once here so both the variant resolver and the identity-stream
    # block below share the same result without a second DB round-trip (#1581 fix).
    sheet = _get_character_sheet(character)

    # #1581: gift techniques resolve to their resonance-specific variant once the
    # gift-thread crosses unlock_thread_level. _ResolvedTechnique transparently
    # exposes variant-adjusted intensity/control; all other reads pass through.
    # Pass the pre-fetched sheet to skip the redundant _get_character_sheet call
    # that would otherwise happen inside _resolve_technique_variant.
    if apply_variant:
        from world.magic.specialization.services import resolve_specialized_variant  # noqa: PLC0415

        technique = resolve_specialized_variant(
            entity=technique,
            character=character,
            character_technique=character_technique,
            preferred_resonance=preferred_resonance,
            _sheet=sheet,
        )

    return _caster_stream_stats(
        character, sheet, base_intensity=technique.intensity, base_control=technique.control
    )


def _caster_stream_stats(
    character: ObjectDB,
    sheet: CharacterSheet | None,
    *,
    base_intensity: int,
    base_control: int,
) -> RuntimeTechniqueStats:
    """The caster's own intensity and control streams on top of a base (#5018 split).

    Identity modifiers (CharacterModifier), process modifiers (her CharacterEngagement),
    the social safety bonus when she is not engaged, and the IntensityTier control
    modifier. A cast passes its technique's intensity and control as the base; the
    no-technique conjuring passes 0 and 0.
    """
    from world.mechanics.engagement import CharacterEngagement  # noqa: PLC0415
    from world.mechanics.services import get_modifier_total  # noqa: PLC0415

    # Identity stream
    identity_intensity = 0
    identity_control = 0
    if sheet is not None:
        stat_targets = _get_technique_stat_targets()
        if TECHNIQUE_STAT_INTENSITY in stat_targets:
            identity_intensity = get_modifier_total(sheet, stat_targets[TECHNIQUE_STAT_INTENSITY])
        if TECHNIQUE_STAT_CONTROL in stat_targets:
            identity_control = get_modifier_total(sheet, stat_targets[TECHNIQUE_STAT_CONTROL])

    # Process stream
    process_intensity = 0
    process_control = 0
    social_safety = 0
    try:
        engagement = CharacterEngagement.objects.get(character_id=character.pk)
        process_intensity = engagement.intensity_modifier
        process_control = engagement.control_modifier
    except CharacterEngagement.DoesNotExist:
        social_safety = _get_social_safety_bonus()

    # Sum
    runtime_intensity = base_intensity + identity_intensity + process_intensity
    runtime_control = base_control + identity_control + process_control + social_safety

    # IntensityTier control modifier
    tier_control = _get_intensity_tier_control_modifier(runtime_intensity)
    runtime_control += tier_control

    return RuntimeTechniqueStats(
        intensity=runtime_intensity,
        identity_intensity=identity_intensity,
        process_intensity=process_intensity,
        # Floored at 0 (#4738): control surrendered to Fury, round after round, can push the
        # engagement's control_modifier far down, and a negative figure would raise the
        # anima cost without limit. The old per-cast Fury penalty floored the same way.
        control=max(runtime_control, 0),
    )


def get_runtime_caster_stats(character: ObjectDB) -> RuntimeTechniqueStats:
    """Her own intensity and control with no technique (#5018): what prices a conjuring.

    The same identity, engagement and social-safety streams a cast adds on top of its
    technique, so outside a fight her control usually covers a small conjuring.
    """
    return _caster_stream_stats(
        character, _get_character_sheet(character), base_intensity=0, base_control=0
    )


def anima_cost_multiplier(gap: int) -> Decimal:
    """What a technique's base anima cost is multiplied by at ``gap`` levels of intensity over
    control (#5424).

    The ``AnimaCostMultiplier`` row at that gap. A gap past either end of the table reads the
    nearest end row: the highest row at or below the gap, else the lowest row. Nothing is
    interpolated. A table with no rows multiplies by 1 (the cost is the base), the way an
    unauthored impact or mitigation table is neutral.
    """
    from world.magic.models.anima import AnimaCostMultiplier  # noqa: PLC0415

    rows = cached_table_rows(
        AnimaCostMultiplier,
        "all",
        lambda: AnimaCostMultiplier.objects.order_by("gap").values_list("gap", "multiplier"),
    )
    if not rows:
        return Decimal(1)
    at_or_below = [multiplier for row_gap, multiplier in rows if row_gap <= gap]
    return Decimal(at_or_below[-1] if at_or_below else rows[0][1])


def calculate_effective_anima_cost(  # noqa: PLR0913
    *,
    base_cost: int,
    intensity_level: int,
    control_level: int,
    current_anima: int,
    lethal: bool = True,
    cost_multiplier: Decimal = Decimal(1),
) -> AnimaCostResult:
    """Calculate effective anima cost: the base cost times the multiplier at the level gap.

    Intensity and control are levels (#5424). ``effective_cost = ceil(base_cost x
    AnimaCostMultiplier(gap))`` where ``gap = intensity_level - control_level``. Each level of
    intensity over control multiplies the cost upward and each level of control over intensity
    cuts it, and the table's rows at very high control are 0, so such a cast is free. Every
    technique keeps its own base price, so two techniques at one gap cost different amounts.
    ``control_delta`` on the result is the gap read the other way round: control level minus
    intensity level. ``cost_multiplier`` is a further factor a caller applies before the
    rounding (a clash's effort, #5424); the default 1 changes nothing.

    deficit = max(effective_cost - current_anima, 0)

    ``lethal`` defaults to ``True`` so existing callers are unaffected. In a NON-LETHAL
    encounter (``lethal=False``) the effective cost is clamped to the caster's available
    anima, so the deficit here is always ``0`` (no overburn / life-force draw): it is the
    life-force draw, not Soulfray's shortfall. The charge takes the cost before this clamp
    (``AnimaCostResult.requested_cost``), and ``deduct_anima`` clamps the spend itself and
    reports the shortfall (#5397).
    """
    control_delta = control_level - intensity_level
    multiplier = anima_cost_multiplier(-control_delta) * cost_multiplier
    effective_cost = math.ceil(Decimal(max(base_cost, 0)) * multiplier)
    if not lethal:
        effective_cost = min(effective_cost, current_anima)
    deficit = max(effective_cost - current_anima, 0)

    return AnimaCostResult(
        base_cost=base_cost,
        effective_cost=effective_cost,
        control_delta=control_delta,
        current_anima=current_anima,
        deficit=deficit,
    )


def _evaluate_cast_environment(
    character: ObjectDB,
    caster_room: ObjectDB | None,
    technique: Technique,
    cast_resonance: Resonance | None = None,
) -> tuple[RoomProfile | None, ResonanceEnvironmentEffect | None]:
    """Resolve the caster's room profile and evaluate the resonance environment once.

    Returns ``(room_profile, environment_effect)``; both are ``None`` when the caster
    has no location or the location has no ``RoomProfile``.
    """
    if caster_room is None:
        return None, None
    try:
        room_profile = caster_room.room_profile
    except RoomProfile.DoesNotExist:
        return None, None
    environment_effect = evaluate_resonance_environment(
        caster=character, room=caster_room, technique=technique, cast_resonance=cast_resonance
    )
    return room_profile, environment_effect


def _reconcile_precast_ledger(pre_payload: TechniquePreCastPayload) -> PowerLedger:
    """Return the ledger reconciled against any pre-cast MODIFY_PAYLOAD power edit.

    Stage 6 (REACTIVE): when a hook edited ``payload.power``, the signed delta becomes a
    single REACTIVE entry so the ledger total matches the post-hook power. The ledger is
    the source of truth, so a hook driving power below 0 yields a floored (>=0) value.
    """
    effective_ledger = pre_payload.ledger
    if pre_payload.power == effective_ledger.total:
        return effective_ledger
    return (
        PowerLedgerBuilder.from_ledger(effective_ledger)
        .add(PowerStage.REACTIVE, "pre-cast edit", pre_payload.power - effective_ledger.total)
        .build()
    )


def _resolve_check_result(
    check_result: CheckResult | None,
    resolution_result: Any,
) -> CheckResult | None:
    """Return the explicit check_result, else pull it from the resolution result.

    Two resolve_fn contracts. The combat leg is STRUCTURAL by ratified spec
    (2026-04-30-combat-magic-pipeline-integration-design, quoted in
    ``CombatTechniqueResolution``'s docstring): the extractor accepts any
    result shape exposing top-level ``check_result`` — so that leg is a
    deliberate duck probe, not a silent-fail trap (pinned by
    ``test_extractor_reads_top_level_check_result``). The non-combat leg is
    our own ``PendingActionResolution`` and dispatches nominally.
    """
    from actions.types import PendingActionResolution  # noqa: PLC0415

    if check_result is not None:
        return check_result
    # Suppression justified: structural spec contract (see docstring).
    result = getattr(resolution_result, "check_result", None)  # noqa: GETATTR_LITERAL
    if result is not None:
        return result
    if isinstance(resolution_result, PendingActionResolution):
        main = resolution_result.main_result
        return main.check_result if main is not None else None
    return None


def _resolve_control_mishap(
    *,
    character: ObjectDB,
    stats: RuntimeTechniqueStats,
    check_result: CheckResult | None,
    surplus: SurplusDraw | None = None,
) -> MishapResult | None:
    """Step 8: resolve a control-deficit mishap rider, or ``None`` when none applies.

    The deficit is her intensity over her control plus the cast's surplus of the Abyss
    (#5347), so a surplus draws a pool at any anima. With a surplus the draw is rolled on the
    cast's one containment roll and not on the cast's own roll.
    """
    deficit = max(0, stats.intensity - stats.control) + (surplus.surplus if surplus else 0)
    if deficit <= 0:
        return None
    pool = select_mishap_pool(deficit)
    roll = surplus.containment if surplus and surplus.containment is not None else check_result
    if pool is None or roll is None:
        return None
    return _resolve_mishap(character, pool, roll, surplus)


def _apply_technique_fatigue_step(
    *,
    sheet: CharacterSheet | None,
    character: ObjectDB,
    technique: Technique,
    cost: AnimaCostResult,
) -> None:
    """Step 8b: accrue technique fatigue to the matching action-category pool.

    Collapse is suppressed when the character has the fatigue_collapse_immune condition.
    No-op for NPCs without a CharacterSheet or zero-cost casts.
    """
    if sheet is None or cost.effective_cost <= 0:
        return
    from world.fatigue.services import apply_technique_fatigue  # noqa: PLC0415

    apply_technique_fatigue(
        sheet,
        technique.action_category,
        cost.effective_cost,
        immune_to_fatigue_collapse=_character_has_fatigue_collapse_immune(character),
    )


# The mid-band ceiling is a module constant for now; if tuning proves volatile
# after shipping, move it into a staff-tunable config singleton
# (TechniqueBudgetConfig-style). Kept as a constant here to avoid scope-creep
# for the ASSUME_ALTERNATE_SELF path (#1604).
_SUCCESS_BAND_MID_CEILING = 5


def _select_profile_by_success_band(
    profiles: list[FormCombatProfile],
    success_level: int,
) -> tuple[FormCombatProfile, float]:
    """Select a form combat profile by cast-success band.

    Profiles are ordered by ``depth`` ascending.  The success band maps to
    index: failure/marginal -> lowest, ordinary success -> middle, crit ->
    highest.  ``instance_value`` is mapped directly from the success band
    regardless of how many profiles the form has: 1.0 / 1.5 / 2.0.
    """
    ordered = sorted(profiles, key=lambda p: p.depth)
    n = len(ordered)
    if success_level <= 0:
        index = 0
        instance_value = 1.0
    elif success_level <= _SUCCESS_BAND_MID_CEILING:
        index = n // 2
        instance_value = 1.5
    else:
        index = n - 1
        instance_value = 2.0
    index = max(0, min(index, n - 1))
    return ordered[index], instance_value


def _apply_assume_alternate_self_effects(
    *,
    sheet: CharacterSheet | None,
    resolved_effects: list[ResolvedPullEffect],
    check_result: CheckResult | None,
) -> None:
    """Step 8c/9: apply ASSUME_ALTERNATE_SELF pull effects from a completed cast.

    For each resolved ASSUME_ALTERNATE_SELF effect: select the target form's
    combat profile by the cast's success band, compute a per-instance variance,
    and trigger the alternate-self assumption through the shared cause-path seam.
    No-op when ``sheet`` is None (NPCs without sheets) or when the caster has no
    matching AlternateSelf grant for the form.
    """
    if sheet is None:
        return
    from world.forms.constants import TransformationCause  # noqa: PLC0415
    from world.forms.models import AlternateSelf, FormCombatProfile  # noqa: PLC0415
    from world.forms.services.transformation import trigger_transformation  # noqa: PLC0415
    from world.magic.constants import EffectKind  # noqa: PLC0415

    success_level = check_result.success_level if check_result is not None else 0
    for eff in resolved_effects:
        if eff.kind != EffectKind.ASSUME_ALTERNATE_SELF:
            continue
        if eff.inactive:
            # Combat-context-only effects pulled outside combat stay dormant.
            continue
        target_form = eff.target_form
        if target_form is None:
            continue
        profiles = list(FormCombatProfile.objects.filter(form=target_form))
        if not profiles:
            continue
        selected_profile, instance_value = _select_profile_by_success_band(profiles, success_level)
        alt = AlternateSelf.objects.filter(
            character=sheet,
            form=target_form,
            combat_profile=selected_profile,
        ).first()
        if alt is None:
            logger.warning(
                "ASSUME_ALTERNATE_SELF pull effect references form %r profile %r "
                "but character %s has no matching AlternateSelf grant; effect no-ops.",
                target_form.id,
                selected_profile.id,
                sheet.id,
            )
            continue
        trigger_transformation(
            sheet,
            alt,
            cause=TransformationCause.TECHNIQUE,
            instance_value=instance_value,
        )


def _accrue_cast_corruption(
    *,
    sheet: CharacterSheet | None,
    technique_result: TechniqueUseResult,
) -> None:
    """Step 9: per-cast corruption accrual. NPCs without a CharacterSheet skip silently."""
    if sheet is None:
        return
    from world.magic.services.corruption import accrue_corruption_for_cast  # noqa: PLC0415

    technique_result.corruption_summary = accrue_corruption_for_cast(
        caster_sheet=sheet,
        technique_use_result=technique_result,
    )


def _react_resonance_environment(
    *,
    sheet: CharacterSheet | None,
    room_profile: RoomProfile | None,
    environment_effect: ResonanceEnvironmentEffect | None,
    technique: Technique,
    technique_result: TechniqueUseResult,
) -> None:
    """Step 10: universal resonance-environment reaction (backfire + defilement).

    Reuses the hoisted environment_effect / room_profile (#639/#722). The sheet guard
    keeps backfire/defile gated to magically-active casters; inert when room_profile or
    environment_effect is None. Runs no flows/events of its own.
    """
    if sheet is None or room_profile is None or environment_effect is None:
        return
    from world.magic.services.defilement import defile_place_for_cast  # noqa: PLC0415

    resonance_environment_for_cast(
        caster_sheet=sheet,
        room_profile=room_profile,
        technique=technique,
        effect=environment_effect,
    )
    # Defilement: a CASTER_DOMINANT caster overpowering an opposed place degrades it,
    # spreads its taint, and accrues caster->world corruption (issue #525). Inert unless
    # the gate is met.
    defile_place_for_cast(
        caster_sheet=sheet,
        room_profile=room_profile,
        technique=technique,
        technique_result=technique_result,
        effect=environment_effect,
    )


def _emit_cast_events(  # noqa: PLR0913 - frozen event payload fields
    *,
    character: ObjectDB,
    technique: Technique,
    caster_room: ObjectDB | None,
    effective_targets: list,
    intensity: int,
    effective_power: int,
    effective_ledger: PowerLedger,
    resolution_result: Any,
) -> None:
    """Emit the frozen TECHNIQUE_CAST event and a TECHNIQUE_AFFECTED event per target."""
    if caster_room is not None:
        emit_event(
            EventName.TECHNIQUE_CAST,
            TechniqueCastPayload(
                caster=character,
                technique=technique,
                targets=effective_targets,
                intensity=intensity,
                power=effective_power,
                ledger=effective_ledger,
                result=resolution_result,
            ),
            location=caster_room,
        )

    for affected_target in effective_targets:
        target_room = affected_target.location
        if target_room is None:
            continue
        emit_event(
            EventName.TECHNIQUE_AFFECTED,
            TechniqueAffectedPayload(
                caster=character,
                technique=technique,
                target=affected_target,
                power=effective_power,
                ledger=effective_ledger,
                effect=resolution_result,
            ),
            location=target_room,
        )


def cast_pull_context(
    technique: Technique | None,
    cast_check: CastCheck | None,
    target: ObjectDB | None,
    location_id: int | None,
) -> PullActionContext:
    """The action a non-combat cast pull is matched against (#5363).

    The one builder the charge, the cast's applicable threads and the pull picker all use.
    The traits the cast rolls (#4450) are in it: a TRAIT thread on the caster's stat or
    skills, or on the technique skill, is in this action. So is the caster's room
    (``location_id``), which a SANCTUM thread anchors to. The roll's terms go with it, so
    a pull's worth check can borrow the Path's stat (#5394).
    """
    from world.magic.services.magic_skills import cast_involved_trait_ids  # noqa: PLC0415
    from world.magic.types.pull import PullActionContext, involved_rooms  # noqa: PLC0415

    return PullActionContext(
        combat_encounter=None,
        involved_techniques=(technique.pk,) if technique is not None else (),
        involved_objects=involved_rooms(location_id),
        involved_traits=cast_involved_trait_ids(cast_check),
        target=target,
        check_type=cast_check.check_type if cast_check is not None else None,
        extra_traits=cast_check.extra_traits if cast_check is not None else (),
    )


def _charge_cast_pull(  # noqa: PLR0913 - one pull charge, each argument is a distinct input
    *,
    character: ObjectDB,
    technique: Technique,
    cast_pull: CastPullDeclaration,
    effective_power: int,
    target: ObjectDB | None = None,
    cast_check: CastCheck | None = None,
    burn_result: BurnResult | None = None,
    worth_by_affinity: Mapping[int, int] | None = None,
) -> tuple[int, int, list[ResolvedPullEffect], int, Mapping[int, int]]:
    """Charge a non-combat cast pull and return resolved effects.

    ``burn_result`` (#4736) is the burn ``use_technique`` resolved for this pull; its
    reached amount is debited with the pull under the same lock, and the caster is told
    what she burned once the debit lands.

    Spends the resonance, iterates resolved effects, accumulates FLAT_BONUS into
    *pull_flat_bonus* (forwarded to ``resolve_fn`` as ``extra_modifiers``), and
    adds INTENSITY_BUMP to *effective_power* in-place.

    ``target`` is the live target this cast is directed at (#1831); threaded onto
    ``PullActionContext.target`` so ``resolve_pull_effects`` can apply
    ``court_regard_modulation`` for COVENANT_ROLE pulls. ``None`` for untargeted
    casts.

    ``cast_check`` is the check the cast actually rolls (#4450). A caller whose roll is not
    the caster's own cast check (an enhanced social action rolls its template's check)
    passes it, so the pull's involved traits match the roll; when ``None`` it is
    re-resolved with ``resolve_cast_check``.

    When ``cast_pull.beseech_bonus > 0``, resolves the shared emergency
    thread-bond draw (``world.combat.pull_helpers._resolve_emergency_draw``,
    #1718) before spending — the identical helper the in-combat path
    (``commit_combat_pull``) uses, so a non-combat ``beseech=N`` cast rolls the
    same Court-grant petition check and gets the same bonus/debt treatment.

    ``worth_by_affinity`` (#5308) is the worth ``use_technique`` already rolled for the cast
    resonance's affinity, so the pull scales by that check and one cast never rolls an
    affinity twice.

    Returns ``(pull_flat_bonus, effective_power, resolved_effects, resonance_spent,
    worth_by_affinity)`` (``resonance_spent`` is the pull's own cost, 0 when nothing was
    charged; ``worth_by_affinity`` is the worth the pull rolled for every affinity paying it,
    #5308, empty when nothing was charged) so callers can apply further post-resolution steps
    (e.g. ASSUME_ALTERNATE_SELF) without re-resolving.  Extracting this block reduces
    ``use_technique``'s cognitive complexity (C901).
    """
    from world.combat.pull_helpers import _resolve_emergency_draw  # noqa: PLC0415
    from world.magic.constants import EffectKind  # noqa: PLC0415
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415
    from world.magic.services.resonance import spend_resonance_for_pull  # noqa: PLC0415

    pull_flat_bonus = 0
    pull_sheet = _get_character_sheet(character)
    if pull_sheet is None:
        return pull_flat_bonus, effective_power, [], 0, {}

    beseech_bonus_thread_id = None
    applied_bonus = 0
    if cast_pull.beseech_bonus > 0:
        # Non-combat petition: no combat positioning exists, so no
        # `situation_ctx` is threaded (#2536). Combat-positioning situational
        # perks simply never hold here; DB-state perks are unaffected.
        beseech_bonus_thread_id, applied_bonus = _resolve_emergency_draw(pull_sheet, cast_pull)

    if cast_check is None:
        cast_check = resolve_cast_check(character, technique)
    pull_result = spend_resonance_for_pull(
        pull_sheet,
        cast_pull.tier,
        list(cast_pull.threads),
        cast_pull_context(technique, cast_check, target, character.db_location_id),
        beseech_bonus_thread_id=beseech_bonus_thread_id,
        beseech_bonus=applied_bonus,
        burn=burn_result,
        payers=cast_pull.payers,
        worth_by_affinity=worth_by_affinity,
    )
    if burn_result is not None:
        from world.magic.services.burn import announce_burn  # noqa: PLC0415

        announce_burn(character, burn_result)
    pull_intensity_bonus = 0
    for eff in pull_result.resolved_effects:
        if eff.inactive:
            continue
        if eff.kind == EffectKind.FLAT_BONUS:
            pull_flat_bonus += eff.scaled_value or 0
        elif eff.kind == EffectKind.INTENSITY_BUMP:
            pull_intensity_bonus += eff.scaled_value or 0
    effective_power += pull_intensity_bonus
    return (
        pull_flat_bonus,
        effective_power,
        pull_result.resolved_effects,
        pull_result.resonance_spent,
        pull_result.worth_by_affinity,
    )


def resist_place_for_affinities(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's game object, as use_technique
    affinity_ids: Collection[int],
    *,
    before_rolling: Callable[[], None] | None = None,
    pull_only: bool = False,
) -> tuple[PlaceResist, ...]:
    """Roll ``character``'s resist for what a cast or pull of ``affinity_ids`` uses (#3771).

    Makes the conditions places laid on them match the running scene, then rolls once against
    each place that tests one of those affinities. A test that rolls nothing (they are
    Fortified, say) adds nothing. Nothing is sent: a caller with no cast to follow settles
    the rolls with ``finish_place_resists``, a cast with ``settle_cast_place_resists``.

    ``before_rolling`` is called only when a place tests one of those affinities, before
    anything is written or rolled; what it raises passes through with nothing changed.
    ``pull_only`` marks the rolls of a pull with no cast of its own, which words their lines
    for a pull. With no affinity there is nothing to roll, so nothing is read or written.
    """
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        place_tests,
        reconcile_where_they_stand,
        resist,
    )

    if not affinity_ids:
        return ()
    sheet = _get_character_sheet(character)
    if sheet is None:
        return ()
    if before_rolling is not None and any(
        test.pairing.source_affinity_id in affinity_ids for test in place_tests(character)
    ):
        before_rolling()
    reconcile_where_they_stand(sheet)
    scope = PlaceRollScope.PULL if pull_only else PlaceRollScope.CAST
    rolled = [
        resist(character, test, scope=scope)
        for test in place_tests(character)
        if test.pairing.source_affinity_id in affinity_ids
    ]
    return tuple(result for result in rolled if result is not None)


def _resist_place_for_cast(  # noqa: PLR0913 - the cast, its pull and the rolls already made
    *,
    character: ObjectDB,
    technique: Technique,
    cast_resonance: Resonance | None,
    cast_pull: CastPullDeclaration | None,
    pull_target: ObjectDB | None,
    cast_check: CastCheck | None,
    burn_result: BurnResult | None,
    already_rolled: Sequence[PlaceResist],
) -> tuple[PlaceResist, ...]:
    """The resist of one deliberate cast (#3771): one roll for each affinity it uses, the cast
    resonance's and each pull payer's, so a cast and a pull paid in one affinity share it.

    ``already_rolled`` are the rolls the action's own pull made when it was paid, before this
    cast: they are the cast's too, so their affinities are not rolled again. Returns them
    followed by the new rolls. A cast pull that cannot be charged is refused here, before a
    roll it could not take back.
    """
    from world.magic.types.pull import pull_payer  # noqa: PLC0415

    affinity_ids: set[int] = set()
    if cast_resonance is not None:
        affinity_ids.add(cast_resonance.affinity_id)
    if cast_pull is not None:
        affinity_ids.update(
            pull_payer(thread, cast_pull.payers).affinity_id for thread in cast_pull.threads
        )
    affinity_ids -= {resisted.test.pairing.source_affinity_id for resisted in already_rolled}
    ensure_chargeable = None
    if cast_pull is not None:
        ensure_chargeable = partial(
            _ensure_cast_pull_chargeable,
            character=character,
            technique=technique,
            cast_pull=cast_pull,
            target=pull_target,
            cast_check=cast_check,
            burn_result=burn_result,
        )
    return (
        *already_rolled,
        *resist_place_for_affinities(character, affinity_ids, before_rolling=ensure_chargeable),
    )


def _ensure_cast_pull_chargeable(  # noqa: PLR0913 - what _charge_cast_pull is given
    *,
    character: ObjectDB,
    technique: Technique,
    cast_pull: CastPullDeclaration,
    target: ObjectDB | None,
    cast_check: CastCheck | None,
    burn_result: BurnResult | None,
) -> None:
    """Raise what ``_charge_cast_pull`` would refuse this pull with, spending nothing."""
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415
    from world.magic.services.resonance import ensure_pull_can_be_charged  # noqa: PLC0415

    sheet = _get_character_sheet(character)
    if sheet is None:
        return
    if cast_check is None:
        cast_check = resolve_cast_check(character, technique)
    ensure_pull_can_be_charged(
        sheet,
        cast_pull.tier,
        list(cast_pull.threads),
        cast_pull_context(technique, cast_check, target, character.db_location_id),
        burn=burn_result,
        payers=cast_pull.payers,
    )


def apply_place_second_stage(  # noqa: PLR0913 - one cast's inputs
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's game object, as use_technique
    technique: Technique,
    cast_resonance: Resonance | None,
    cast_check: CastCheck | None,
    place_resists: Sequence[PlaceResist],
    *,
    runtime_intensity: int | None = None,
) -> tuple[PlaceResist, ...]:
    """Settle the place resists of a cast that never goes through ``use_technique`` (#3771).

    Such a cast (a joust) has no burn of its own, so what a corrupting place forces into it
    (``place_forced_burn``) is burned on its own: one strain roll, and the reached points
    corrupt as a burn of that resonance does. The surplus's containment roll belongs to
    ``use_technique`` and is not rolled here. A place that does not corrupt harms the caster.
    Every roll's lines are sent.

    Args:
        character: The caster.
        technique: The technique being cast.
        cast_resonance: The resonance the cast is worked in, or None.
        cast_check: The check the cast rolls; unused, kept for the joust's call.
        place_resists: The cast's rolls (``resist_place_for_affinities``).
        runtime_intensity: The cast's intensity; read from the technique when None.

    Returns:
        ``place_resists`` in order, as the caster read them.
    """
    from world.magic.services.burn import announce_burn, resolve_burn  # noqa: PLC0415
    from world.magic.services.corruption import accrue_corruption_for_cast  # noqa: PLC0415
    from world.magic.services.forced_burn import with_forced_part  # noqa: PLC0415
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        place_forced_burn,
        resists_for_cast,
        settle_cast_place_resists,
    )

    del cast_check
    resists = resists_for_cast(
        place_resists, cast_resonance.affinity_id if cast_resonance is not None else None
    )
    sheet = _get_character_sheet(character)
    if sheet is not None and resists:
        if runtime_intensity is None:
            runtime_intensity = get_runtime_technique_stats(technique, character).intensity
        forced = place_forced_burn(sheet, resists, runtime_intensity)
        if forced is not None:
            burn = resolve_burn(
                sheet=sheet,
                parts=with_forced_part((), (forced,)),
                runtime_intensity=runtime_intensity,
                pull_costs={},
                forced=(forced,),
            )
            announce_burn(character, burn)
            current = CharacterAnima.objects.filter(character_id=character.pk).first()
            accrue_corruption_for_cast(
                caster_sheet=sheet,
                technique_use_result=TechniqueUseResult(
                    anima_cost=AnimaCostResult(
                        base_cost=0,
                        effective_cost=0,
                        control_delta=0,
                        current_anima=current.current if current is not None else 0,
                        deficit=0,
                    ),
                    technique=technique,
                    runtime_intensity=runtime_intensity,
                    was_audere=_character_is_in_audere(character),
                    resonance_involvements=_build_resonance_involvements(
                        character=character,
                        runtime_intensity=0,
                        cast_resonance=None,
                        burn_result=burn,
                    ),
                ),
            )
    return settle_cast_place_resists(character, resists)


def _unpenalised_place_ids(place_resists: tuple[PlaceResist, ...]) -> frozenset[int]:
    """The place conditions a Critical Success keeps off this cast's rolls (#3771)."""
    return frozenset(
        resisted.test.pairing.place_condition_id
        for resisted in place_resists
        if resisted.result == ResistResult.CRITICAL_SUCCESS
    )


@dataclass
class _CastPreparation:
    """Values produced between the pre-cast gate and anima deduction."""

    effective_targets: list
    caster_room: object
    room_profile: RoomProfile | None
    environment_effect: object
    effective_ledger: PowerLedger
    effective_power: int
    pull_flat_bonus: int
    pull_resolved_effects: list[ResolvedPullEffect]
    strain_power_bonus: int = 0
    #: The non-combat pull charged with this cast, what it cost, and the burn debited
    #: with it (#4736), so the cast's corruption counts what they spent.
    charged_pull: CastPullDeclaration | None = None
    charged_pull_spent: int = 0
    burn_result: BurnResult | None = None
    #: The combat action whose declared burn this cast carries (``PullBurnAction``).
    combat_burn_for: str = ""
    #: What the cast resonance's affinity check made the cast worth (#5308), affinity id to
    #: percent; empty when nothing rolled.
    worth_by_affinity: Mapping[int, int] = field(default_factory=dict)
    #: The safe amount of the Abyss for this cast and the surplus past it (#5347); None when
    #: the cast burns nothing (or has no sheet). ``surplus_burn`` and ``surplus_threads`` are
    #: what the surplus's draws read: the burn (non-combat, or rebuilt from the combat pull's
    #: audit rows) and the threads the cast pulled.
    safe: SafeAmount | None = None
    surplus_burn: BurnResult | None = None
    surplus_threads: tuple[Thread, ...] = ()
    #: What the pull added to the cast's power (#5347), and the edge inputs the cast was
    #: derived with, so the result can say where its power came from (``power_parts``).
    pull_power: int = 0
    cast_edge: CastEdge | None = None
    #: The cast resonance's affinity, which the roll's place condition modifiers match
    #: (#3771); None for a cast with no resonance.
    cast_affinity_id: int | None = None
    #: Place condition templates that add nothing to this cast's roll.
    place_exempt_ids: frozenset[int] = frozenset()
    #: The resists this cast rolled against the place she is in (#3771).
    place_resists: tuple[PlaceResist, ...] = ()
    #: What the cast's power rows read to split a charged place's part out of its kindled
    #: power (#5347): the cast's resonance, its worth and the round it resolves in.
    cast_resonance: Resonance | None = None
    resonance_worth_percent: int = 100
    situation_ctx: object | None = None


def _cast_power_parts(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster
    preparation: _CastPreparation,
) -> tuple[PowerPart, ...]:
    """The rows a finished cast reports its power in (#5347).

    The place rows name what the place holds, with "here": a charged place's part of the cast
    resonance's kindling ("Praedari here"), split out of the Kindled row, the place's
    resonance reaction, and each Primum source ("Fire here"). The split is read only for a
    cast the ledger shows kindled.
    """
    from world.magic.services.cast_preview import (  # noqa: PLC0415
        cast_power_parts,
        here_label,
        place_power_lines,
        place_resonance_name,
    )
    from world.magic.services.power_terms import (  # noqa: PLC0415
        PowerTermContext,
        kindled_cast_power_term,
        kindled_place_power,
    )
    from world.magic.services.resonance_environment import (  # noqa: PLC0415
        ResonanceEnvironmentEffect,
    )

    environment = preparation.environment_effect
    kindled_label = _power_term_label(kindled_cast_power_term)
    kindled_power = sum(
        entry.amount
        for entry in preparation.effective_ledger.entries
        if entry.source_label == kindled_label
    )
    resonance = preparation.cast_resonance
    sheet = _get_character_sheet(character) if kindled_power > 0 and resonance else None
    kindled_here = (
        kindled_place_power(
            PowerTermContext(
                sheet=sheet,
                technique=None,
                applicable_threads=[],
                situation_ctx=preparation.situation_ctx,
                cast_resonance=resonance,
                resonance_worth_percent=preparation.resonance_worth_percent,
            )
        )
        if sheet is not None
        else 0
    )
    kindled_here = min(kindled_here, kindled_power)
    place = [
        *([(here_label(resonance.name), kindled_here)] if kindled_here and resonance else []),
        *place_power_lines(
            preparation.effective_ledger,
            place_resonance_name(
                preparation.caster_room,
                environment if isinstance(environment, ResonanceEnvironmentEffect) else None,
            ),
        ),
    ]
    return cast_power_parts(
        total=preparation.effective_power,
        pull_power=preparation.pull_power,
        kindled_power=kindled_power - kindled_here,
        burn=preparation.surplus_burn,
        strain_power_bonus=preparation.strain_power_bonus,
        cast_edge=preparation.cast_edge,
        place=place,
    )


def _calculate_technique_cost(  # noqa: PLR0913
    *,
    character,
    technique,
    lethal: bool,
    apply_variant: bool,
    preferred_resonance,
    lines_cache=None,
    cost_multiplier: Decimal = Decimal(1),
):
    """Calculate runtime stats, anima cost and the substance plan.

    ``cost_multiplier`` scales the whole cost, the conjuring included, before rounding.

    ``lines_cache`` is passed through to ``plan_substance_conjuring`` by a caller pricing many
    techniques for one character in one room.

    #5125: the cast's conjuring of its gift's substance (only ever to Trace) is added to the
    technique's own cost before the multiplier is applied, so her control over intensity cuts
    both together. The plan is told the multiplier so the card shows what control takes off the
    conjuring. The card (``_cast_preview``) and the charge read this one function, so they agree.
    """
    from world.magic.services.substance import plan_substance_conjuring  # noqa: PLC0415

    stats = get_runtime_technique_stats(
        technique, character, apply_variant=apply_variant, preferred_resonance=preferred_resonance
    )
    base_stats = get_runtime_technique_stats(technique, character, apply_variant=False)
    multiplier = cost_multiplier * min(
        anima_cost_multiplier(stats.intensity - stats.control),
        anima_cost_multiplier(base_stats.intensity - base_stats.control),
    )
    plan = plan_substance_conjuring(
        character=character,
        gift=technique.gift,
        room=character.location,
        anima_multiplier=multiplier,
        to_trace_only=True,
        lines_cache=lines_cache,
    )
    total_base_cost = technique.anima_cost + plan.conjure_anima
    anima = CharacterAnima.objects.filter(character_id=character.pk).first()
    anima_current = anima.current if anima is not None else 0
    runtime_cost = calculate_effective_anima_cost(
        base_cost=total_base_cost,
        intensity_level=stats.intensity,
        control_level=stats.control,
        current_anima=anima_current,
        lethal=True,
        cost_multiplier=cost_multiplier,
    )
    base_cost = calculate_effective_anima_cost(
        base_cost=total_base_cost,
        intensity_level=base_stats.intensity,
        control_level=base_stats.control,
        current_anima=anima_current,
        lethal=True,
        cost_multiplier=cost_multiplier,
    )
    requested_cost = min(runtime_cost.effective_cost, base_cost.effective_cost)
    actual_cost = min(requested_cost, anima_current) if not lethal else requested_cost
    cost = AnimaCostResult(
        base_cost=total_base_cost,
        effective_cost=actual_cost,
        control_delta=runtime_cost.control_delta,
        current_anima=anima_current,
        deficit=max(actual_cost - anima_current, 0),
        requested_cost=requested_cost,
    )
    return stats, anima, cost, plan


def preview_technique_anima_cost(
    character: ObjectDB,
    technique: Technique,
    *,
    lethal: bool = True,
) -> AnimaCostResult:
    """What one cast of ``technique`` would cost ``character`` now, with no side effects.

    The same pricing ``use_technique`` charges (``_calculate_technique_cost``): out of a
    fight her control is higher and the cost is often 0 (#5066). Read by the move list and
    the dodge plan to show a movement power's per-use cost.
    """
    _stats, _anima, cost, _plan = _calculate_technique_cost(
        character=character,
        technique=technique,
        lethal=lethal,
        apply_variant=True,
        preferred_resonance=None,
    )
    return cost


def soulfray_warning_for_cast(
    character: ObjectDB,
    technique: Technique,
    *,
    lethal: bool = True,
    apply_variant: bool = True,
    preferred_resonance: Resonance | None = None,
) -> SoulfrayWarning | None:
    """The Soulfray warning ``use_technique`` would raise for this cast, with no side effects.

    Prices the cast the way the charge does, so a pre-flight gate (the scene cast, the combat
    declaration) and the gate inside ``use_technique`` agree: a cast that costs more anima
    than she has names the stage its shortfall would leave her in (#5397).
    """
    from world.magic.services import soulfray as soulfray_services  # noqa: PLC0415

    _stats, anima, cost, _plan = _calculate_technique_cost(
        character=character,
        technique=technique,
        lethal=lethal,
        apply_variant=apply_variant,
        preferred_resonance=preferred_resonance,
    )
    return soulfray_services.get_soulfray_warning(
        character, requested_cost=cost.cost_before_clamp, anima=anima, lethal=lethal
    )


def _burn_power(burn: BurnResult | None) -> int:
    """The power a burn adds to the cast's own: its strain units, with no curve of their own.

    The strain units are the burned points valued at the resonance's affinity (#4736). They
    name the burn's share of the cast in the power breakdown and the affinity edge. A burn
    reaches damage once, as the level points of the cast's starting power
    (``burn_level_points``), never through this number (#5424, #5671).
    """
    return burn.strain_units if burn is not None else 0


def _resolve_cast_burn(  # noqa: PLR0913 - the cast's burn inputs, all keyword
    *,
    character: ObjectDB,
    cast_pull: CastPullDeclaration | None,
    runtime_intensity: int,
    situation_ctx: object | None = None,
    place_resists: Sequence[PlaceResist] = (),
    cast_affinity_id: int | None = None,
) -> BurnResult | None:
    """Resolve the burn of a non-combat cast, or None when it burns nothing.

    The strain check reads situational perks like the combat burn does: the cast's own
    ``situation_ctx`` when the caller threaded one, else a context for the caster with
    no target and no live resolution (there is no combat round to read).

    A failed resist forces a burn part (#5347, #3771). A corrupting place she stands at the
    second stage of forces its own resonance into any deliberate cast, with or without a
    pull (``place_forced_burn``); a Compulsion that wants a resonance worked into her magic
    forces one of hers into a cast with a pulled thread. One resist roll per cast: the
    place's roll, when a place tested the cast, also decides the Compulsion. The two shares
    add (owner ruling 2026-11-30). They join her own parts under one ceiling and one strain
    roll.

    Raises ``ResonanceBurnUnavailable`` when no strain check is designated, so the
    cast is refused before anything is spent.
    """
    if cast_pull is None and not place_resists:
        # Nothing asks to burn and nothing can force a part: no place tested the cast, and a
        # Compulsion forces only into a cast with a pulled thread. No query for the sheet.
        return None
    sheet = _get_character_sheet(character)
    if sheet is None:
        return None
    from world.covenants.perks.context import SituationContext  # noqa: PLC0415
    from world.magic.services.burn import resolve_burn  # noqa: PLC0415
    from world.magic.services.forced_burn import (  # noqa: PLC0415
        compelled_burn,
        forcing,
        with_forced_part,
    )
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        place_forced_burn,
        place_roll_for_cast,
    )
    from world.magic.services.threads import pull_resonance_costs  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    place_forced = (
        place_forced_burn(sheet, place_resists, runtime_intensity) if place_resists else None
    )
    compulsion_forced = (
        compelled_burn(
            sheet,
            runtime_intensity=runtime_intensity,
            scene=get_active_scene(character.location),
            place_roll=place_roll_for_cast(place_resists, cast_affinity_id),
        )
        if cast_pull is not None
        else None
    )
    forced = forcing(place_forced, compulsion_forced)
    parts = with_forced_part(cast_pull.burn_parts if cast_pull is not None else (), forced)
    if not parts or sum(part.points for part in parts) <= 0:
        return None

    burn_ctx = (
        situation_ctx
        if isinstance(situation_ctx, SituationContext)
        else SituationContext(holder=sheet, subject=sheet, target=None, resolution=None)
    )
    return resolve_burn(
        sheet=sheet,
        parts=parts,
        runtime_intensity=runtime_intensity,
        pull_costs=(
            pull_resonance_costs(cast_pull.tier, cast_pull.threads, cast_pull.payers)
            if cast_pull is not None
            else {}
        ),
        situation_ctx=burn_ctx,
        # The forced line is told with the debit (announce_burn), never before it.
        forced=forced,
    )


def _fight_cast_burn(  # noqa: PLR0913 - the cast's burn inputs, all keyword
    *,
    character: ObjectDB,
    combat_burn_for: str,
    place_resists: Sequence[PlaceResist],
    runtime_intensity: int,
    situation_ctx: object | None,
    cast_affinity_id: int | None,
) -> tuple[BurnResult | None, tuple[Thread, ...]]:
    """A fight cast's burn, resolved once as the cast resolves (#4736, #5347).

    The declaration recorded what she asked to burn (``PullBurnPart`` rows) and paid only
    the pull. Here, as a scene cast does, the parts she asked for and every forced part are
    resolved together: one ceiling, one strain roll. The forced parts come from the cast's
    one resist roll: the place's share, supplied by the place, plus a resonance Compulsion's
    share when she pulled a thread this round (they add, owner ruling 2026-11-30). The pull
    was paid at declaration, so the balances read now are what is left to burn.
    """
    from world.covenants.perks.context import SituationContext  # noqa: PLC0415
    from world.magic.services.burn import resolve_burn  # noqa: PLC0415
    from world.magic.services.forced_burn import (  # noqa: PLC0415
        compelled_burn,
        forcing,
        with_forced_part,
    )
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        place_forced_burn,
        place_roll_for_cast,
    )
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    asked, threads = declared_combat_burn(character, combat_burn_for)
    sheet = _get_character_sheet(character)
    if sheet is None:
        return None, threads
    place = place_forced_burn(sheet, place_resists, runtime_intensity) if place_resists else None
    compulsion = None
    if _pulled_this_round(character):
        compulsion = compelled_burn(
            sheet,
            runtime_intensity=runtime_intensity,
            scene=get_active_scene(character.location),
            place_roll=place_roll_for_cast(place_resists, cast_affinity_id),
        )
    forced = forcing(place, compulsion)
    parts = with_forced_part(asked, forced)
    if not parts or sum(part.points for part in parts) <= 0:
        return None, threads
    burn_ctx = (
        situation_ctx
        if isinstance(situation_ctx, SituationContext)
        else SituationContext(holder=sheet, subject=sheet, target=None, resolution=None)
    )
    result = resolve_burn(
        sheet=sheet,
        parts=parts,
        runtime_intensity=runtime_intensity,
        pull_costs={},
        situation_ctx=burn_ctx,
        forced=forced,
    )
    return result, threads


def _pulled_this_round(character: ObjectDB) -> bool:
    """Whether she declared a thread pull in her fight this round (a Compulsion forces only a
    cast she makes with a pulled thread)."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        return bool(character.combat_pulls.active())
    except ObjectDoesNotExist:
        return False


def _charge_unpulled_burn(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's game object, as use_technique
    burn: BurnResult,
    combat_burn_for: str = "",
) -> None:
    """Debit and tell a burn no pull of this cast carries.

    A fight cast's burn, resolved as the cast resolves, and a burn a place forced into a scene
    cast with no pull. A place's part debits nothing. A fight's declaration rows are brought
    up to what the burn reached (``record_combat_burn``).
    """
    from world.magic.services.burn import announce_burn, debit_burn_parts  # noqa: PLC0415
    from world.magic.services.surplus import record_combat_burn  # noqa: PLC0415

    sheet = _get_character_sheet(character)
    if sheet is not None:
        debit_burn_parts(sheet, burn)
    if combat_burn_for:
        record_combat_burn(character, combat_burn_for, burn)
    announce_burn(character, burn)


def _cast_burns(  # noqa: PLR0913 - the cast's burn inputs, all keyword
    *,
    character: ObjectDB,
    cast_pull: CastPullDeclaration | None,
    combat_burn_for: str,
    runtime_intensity: int,
    situation_ctx: object | None,
    place_resists: Sequence[PlaceResist],
    cast_affinity_id: int | None,
) -> tuple[BurnResult | None, tuple[Thread, ...]]:
    """``(the cast's burn, the threads a fight's pull pulled)``, resolved once, now.

    Outside a fight the burn rides the cast's pull (``_resolve_cast_burn``). A fight's burn
    was only recorded at declaration and resolves here the same way
    (``_fight_cast_burn``): one ceiling and one strain roll in either context.
    """
    if not combat_burn_for:
        burn = _resolve_cast_burn(
            character=character,
            cast_pull=cast_pull,
            runtime_intensity=runtime_intensity,
            situation_ctx=situation_ctx,
            place_resists=place_resists,
            cast_affinity_id=cast_affinity_id,
        )
        return burn, ()
    return _fight_cast_burn(
        character=character,
        combat_burn_for=combat_burn_for,
        place_resists=place_resists,
        runtime_intensity=runtime_intensity,
        situation_ctx=situation_ctx,
        cast_affinity_id=cast_affinity_id,
    )


def _cast_resonance_worth(  # noqa: PLR0913 - one roll's inputs, all keyword
    *,
    character: ObjectDB,
    technique: Technique,
    cast_resonance: Resonance | None,
    cast_pull: CastPullDeclaration | None,
    cast_check: CastCheck | None,
    situation_ctx: object | None,
    rolled_worth: Mapping[int, int],
) -> int:
    """What the cast resonance's affinity check made this cast worth, in percent (#5308).

    One check, rolled only when something here has a strength to scale: a thread of the cast's
    pull is paid by this affinity, or the resonance is kindled now. Any other cast, a caster
    with no sheet and a cast with no resonance is worth 100 and rolls nothing. The check uses
    the stat of the cast's own roll. The result scales the pull and the kindled cast term
    alike, so one cast never rolls an affinity twice: one the action's own pull already
    rolled (``rolled_worth``) is read from there.
    """
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.magic.services.kindling import kindled_strength_now  # noqa: PLC0415
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415
    from world.magic.services.resonance_checks import (  # noqa: PLC0415
        FULL_WORTH_PERCENT,
        act_stat,
        roll_spend_worth,
    )
    from world.magic.types.pull import pull_payer  # noqa: PLC0415

    if cast_resonance is None:
        return FULL_WORTH_PERCENT
    sheet = _get_character_sheet(character)
    if sheet is None:
        return FULL_WORTH_PERCENT
    pulled_here = cast_pull is not None and any(
        pull_payer(thread, cast_pull.payers).affinity_id == cast_resonance.affinity_id
        for thread in cast_pull.threads
    )
    if not pulled_here:
        resolution = situation_ctx if isinstance(situation_ctx, CombatRoundContext) else None
        if kindled_strength_now(sheet, cast_resonance, resolution=resolution) is None:
            return FULL_WORTH_PERCENT
    if cast_resonance.affinity_id in rolled_worth:
        return rolled_worth[cast_resonance.affinity_id]
    if cast_check is None:
        cast_check = resolve_cast_check(character, technique)
    stat = (
        act_stat(cast_check.check_type, cast_check.extra_traits) if cast_check is not None else None
    )
    return roll_spend_worth(sheet, cast_resonance.affinity, stat=stat)


def _build_cast_edge(  # noqa: PLR0913 - one edge's inputs, all keyword
    *,
    character: ObjectDB,
    technique: Technique,
    target: ObjectDB | None,
    cast_resonance: Resonance | None,
    resonance_worth_percent: int,
    channeled_power: int,
    strain_power_bonus: int,
    burn: BurnResult | None,
    cast_check: CastCheck | None,
    chosen_wound: Wound | None = None,
) -> CastEdge | None:
    """What this cast's affinity edge is made of, or None when it has none (#5347).

    The power is split by the affinity each part was worked in, and measured against the
    target's affinity (the wound's, for a Mend). Only an affinity whose edge applies is rolled,
    once: the cast resonance's own worth is the one already rolled for it, and any other part's
    affinity rolls its worth with the stat of the cast's own roll. A cast with no sheet, no
    target affinity or no part that beats it returns None and rolls nothing.
    """
    from world.magic.services.edges import (  # noqa: PLC0415
        CastEdge,
        edge_parts_for_cast,
        edge_target_for_cast,
        roll_edge_worths,
    )
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415
    from world.magic.services.resonance_checks import act_stat  # noqa: PLC0415

    # The target is read first: most casts have none with an affinity, and those return here
    # before the caster's sheet is looked up.
    target_affinity, is_wound, skill_rank = edge_target_for_cast(technique, target, chosen_wound)
    if target_affinity is None:
        return None
    sheet = _get_character_sheet(character)
    if sheet is None:
        return None
    parts = edge_parts_for_cast(
        cast_resonance=cast_resonance,
        channeled_power=channeled_power,
        strain_power_bonus=strain_power_bonus,
        burn=burn,
    )
    if not parts:
        return None
    known = {cast_resonance.affinity_id: resonance_worth_percent} if cast_resonance else {}
    resolved_check = (
        cast_check if cast_check is not None else resolve_cast_check(character, technique)
    )
    stat = (
        act_stat(resolved_check.check_type, resolved_check.extra_traits)
        if resolved_check is not None
        else None
    )
    worth = roll_edge_worths(
        sheet=sheet, parts=parts, target_affinity=target_affinity, known=known, stat=stat
    )
    return CastEdge(
        parts=parts,
        target_affinity=target_affinity,
        target_is_wound=is_wound,
        worth_by_affinity=worth,
        target_skill_rank=skill_rank,
    )


def _environment_lines(substance_plan: SubstancePlan | None) -> list[tuple[str, int]]:
    """The labelled ENVIRONMENT power lines of a cast: her Primum sources (#5125)."""
    from world.magic.services.substance import source_power_lines  # noqa: PLC0415

    if substance_plan is None:
        return []
    return [(source.label, power) for source, power in source_power_lines(substance_plan)]


def _base_level_points(
    character: ObjectDB,
    stats: RuntimeTechniqueStats,
    *,
    power_intensity_bonus: int,
    burn: BurnResult | None,
    in_fight: bool,
) -> int:
    """The points of a cast's starting power that raise its damage and healing levels (#5671).

    Her identity modifiers, her thread perks with a boss's open window
    (``power_intensity_bonus``), the resonance she burned, asked for or forced, and her
    engagement's intensity, Fury's among it. The intensity of a fight's own engagement is left
    out: ``fight_intensity_level_terms`` counts it, at its worth on a roll. A challenge or a
    mission she was already in when the fight began keeps its engagement, and that one counts
    here.
    """
    from world.combat.services.encounter.engagement import (  # noqa: PLC0415
        active_combat_engagement_for,
    )
    from world.magic.services.burn import burn_level_points  # noqa: PLC0415

    points = stats.identity_intensity + max(power_intensity_bonus, 0)
    if not in_fight or active_combat_engagement_for(character) is None:
        points += stats.process_intensity
    sheet = _get_character_sheet(character)
    if burn is not None and sheet is not None:
        points += burn_level_points(sheet, burn)
    return points


def _prepare_technique_cast(  # noqa: PLR0913
    *,
    character,
    technique,
    targets,
    stats,
    applicable_threads,
    power_intensity_bonus,
    strain_power_bonus,
    situation_ctx,
    target_sheet,
    cast_pull,
    pull_target,
    price_payment=None,
    cast_check=None,
    burn_result: BurnResult | None = None,
    substance_plan: SubstancePlan | None = None,
    cast_resonance: Resonance | None = None,
    resonance_worth_percent: int = 100,
    pulled_threads: Sequence[Thread] = (),
    cast_edge: CastEdge | None = None,
    combat_burn_for: str = "",
) -> _CastPreparation | None:
    """Run the pre-cast event and prepare power and pull effects."""
    effective_targets = targets or []
    caster_room = character.location
    room_profile, environment_effect = _evaluate_cast_environment(
        character, caster_room, technique, cast_resonance
    )
    seed_ledger = _derive_power(
        channeled_intensity=stats.intensity + max(power_intensity_bonus, 0) + strain_power_bonus,
        technique=technique,
        character=character,
        applicable_threads=applicable_threads,
        environment=environment_effect,
        situation_ctx=situation_ctx,
        target_sheet=target_sheet,
        price_payment=price_payment,
        cast_resonance=cast_resonance,
        substance_lines=_environment_lines(substance_plan),
        resonance_worth_percent=resonance_worth_percent,
        pulled_threads=pulled_threads,
        cast_edge=cast_edge,
        base_level_points=_base_level_points(
            character,
            stats,
            power_intensity_bonus=power_intensity_bonus,
            burn=burn_result,
            in_fight=bool(combat_burn_for),
        ),
    )
    pre_payload = TechniquePreCastPayload(
        caster=character,
        technique=technique,
        targets=effective_targets,
        intensity=stats.intensity,
        power=seed_ledger.total,
        ledger=seed_ledger,
    )
    if caster_room is not None:
        stack = emit_event(EventName.TECHNIQUE_PRE_CAST, pre_payload, location=caster_room)
        if stack.was_cancelled():
            return None
    effective_ledger = _reconcile_precast_ledger(pre_payload)
    effective_power = effective_ledger.total
    pull_flat_bonus = 0
    pull_resolved_effects: list[ResolvedPullEffect] = []
    pull_spent = 0
    pull_power = 0
    # What the cast's own resonance check made the cast worth, then, once a pull is charged, the
    # worth it rolled for each affinity paying it: the caster is told every one (#5308).
    worth_by_affinity: dict[int, int] = (
        {cast_resonance.affinity_id: resonance_worth_percent} if cast_resonance is not None else {}
    )
    if cast_edge is not None:
        # The worth an edge already rolled for an affinity stands for the pull too (#5347).
        worth_by_affinity = {**cast_edge.worth_by_affinity, **worth_by_affinity}
    if cast_pull is not None:
        from world.magic.services.power_terms import thread_power_term  # noqa: PLC0415

        power_before_pull = effective_power
        (
            pull_flat_bonus,
            effective_power,
            pull_resolved_effects,
            pull_spent,
            pull_worth,
        ) = _charge_cast_pull(
            character=character,
            technique=technique,
            cast_pull=cast_pull,
            effective_power=effective_power,
            target=pull_target or (targets[0] if targets else None),
            cast_check=cast_check,
            burn_result=burn_result,
            worth_by_affinity=worth_by_affinity or None,
        )
        worth_by_affinity = {**worth_by_affinity, **pull_worth}
        pull_power = effective_power - power_before_pull
        # The pull's intensity is counted here and only here (``thread_power_term`` skips
        # pulled threads); itemise it so the ledger's total is the cast's power.
        effective_ledger = (
            PowerLedgerBuilder.from_ledger(effective_ledger)
            .add(
                PowerStage.TERM,
                _power_term_label(thread_power_term),
                effective_power - power_before_pull,
            )
            .build()
        )
    elif burn_result is not None:
        # A burn no pull of this cast carries: a fight cast's, resolved now, or one a failed
        # resist forced into a scene cast (#3771, #5347). Charged and told here, once the
        # pre-cast event has let the cast through.
        _charge_unpulled_burn(character, burn_result, combat_burn_for)
    return _CastPreparation(
        effective_targets,
        caster_room,
        room_profile,
        environment_effect,
        effective_ledger,
        effective_power,
        pull_flat_bonus,
        pull_resolved_effects,
        strain_power_bonus=0,
        charged_pull=cast_pull,
        charged_pull_spent=pull_spent,
        burn_result=burn_result,
        worth_by_affinity=worth_by_affinity,
        pull_power=pull_power,
    )


def _withdraw_unpaid_price(preparation: _CastPreparation, price: Restriction) -> None:
    """Take a price's power back out of a cast that turned out not to pay it.

    The decision is made before the power is derived; if the component is gone by
    settlement (``confirm_price_payment``), the ledger gets an explicit negative TERM
    entry and the effective power drops by the same bonus, floored at 0.
    """
    if not price.power_bonus:
        return
    preparation.effective_ledger = (
        PowerLedgerBuilder.from_ledger(preparation.effective_ledger)
        .add(PowerStage.TERM, "price unpaid", -price.power_bonus)
        .build()
    )
    preparation.effective_power = max(0, preparation.effective_power - price.power_bonus)


def _resolve_and_settle_price(
    *,
    character: ObjectDB,
    technique: Technique,
    resolve_fn: Callable[..., Any],
    preparation: _CastPreparation,
    price_payment: PricePayment | None,
) -> tuple[Any, PricePayment | None]:
    """Resolve the cast and settle its price in ONE savepoint (#4099).

    Only ``resolve_fn`` and the settlement share the transaction, so a paid price is
    consumed exactly when the cast resolves and rolls back with it, while post-cast
    emits, Audere offers and notifications behave the same for paid and unpaid casts.
    An unpaid cast opens no savepoint. The decision is re-locked and re-checked first;
    a component spent elsewhere in the meantime settles the cast unpaid, without
    raising, and withdraws the price's power before ``resolve_fn`` sees it.

    ``resolve_fn`` runs inside ``place_cast_scope`` (#3771), so its rolls read the caster's
    place condition for the cast's affinity.
    """
    from world.conditions.services import place_cast_scope  # noqa: PLC0415
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        confirm_price_payment,
        settle_price_payment,
    )

    with transaction.atomic() if price_payment is not None else nullcontext():
        confirmed = confirm_price_payment(character, price_payment)
        if price_payment is not None and confirmed is None:
            _withdraw_unpaid_price(preparation, price_payment.price)
        with place_cast_scope(
            character.pk, preparation.cast_affinity_id, preparation.place_exempt_ids
        ):
            resolution_result = resolve_fn(
                power=preparation.effective_power,
                ledger=preparation.effective_ledger,
                extra_modifiers=preparation.pull_flat_bonus,
            )
        settle_price_payment(character=character, technique=technique, payment=confirmed)
    return resolution_result, confirmed


def _surplus_draw(
    *,
    character: ObjectDB,
    preparation: _CastPreparation,
    stats: RuntimeTechniqueStats,
    config: SoulfrayConfig | None,
) -> SurplusDraw | None:
    """The surplus the mishap and Soulfray stage draws of this cast spread, or None.

    None unless the cast burned Abyss past its safe amount. Rolls the one containment roll
    here (None with no Soulfray configuration naming a resilience check, so each draw falls
    back to the cast's own roll).
    """
    safe = preparation.safe
    if safe is None or safe.surplus <= 0:
        return None
    abyss = abyssal_affinity()
    if abyss is None:
        return None
    containment = (
        roll_containment(
            character,
            abyss_affinity=abyss,
            control=stats.control,
            intensity=stats.intensity,
            config=config,
        )
        if config is not None and config.resilience_check_type_id is not None
        else None
    )
    return SurplusDraw(
        surplus=safe.surplus,
        containment=containment,
        burned_resonance=burned_abyss_resonance(preparation.surplus_burn, abyss),
        pulled_threads=preparation.surplus_threads,
    )


def _containment_outcome_name(draw: SurplusDraw | None) -> str:
    """The outcome tier the cast's one containment roll landed in; empty when it made none."""
    if draw is None or draw.containment is None or draw.containment.outcome is None:
        return ""
    return draw.containment.outcome.name


def _tell_containment(
    character: ObjectDB,
    safe: SafeAmount | None,
    draw: SurplusDraw | None,
    power_texts: tuple[str, ...],
) -> tuple[str, ...]:
    """The sentences about this cast's surplus, and tell the caster them after the cast.

    The first says how far past safe she went; the rest say what landed from each infection.
    The web cast result carries the same sentences. The caster is also told her cast's power,
    one line for each part and then the total, and the tier the containment roll landed in,
    which the web panel shows beside them.
    """
    if safe is None or draw is None:
        return ()
    pushed = "You pushed the Abyss past the safe margin. You roll to contain it."
    lines = (pushed, *draw.lines)
    outcome = _containment_outcome_name(draw)
    told = (
        *power_texts,
        pushed,
        *((f"Containment roll: {outcome}.",) if outcome else ()),
        *draw.lines,
    )
    transaction.on_commit(lambda: [character.msg(line) for line in told if line])
    return lines


def _complete_technique_cast(  # noqa: PLR0913
    *,
    character,
    technique,
    resolve_fn,
    check_result,
    cost,
    lethal,
    anima,
    stats,
    preparation,
    soulfray_warning,
    price_payment=None,
    defer_soulfray_reveal: bool = False,
    substance_plan: SubstancePlan | None = None,
    cast_resonance: Resonance | None,
    defer_place_lines: bool = False,
) -> TechniqueUseResult:
    """Deduct anima, resolve the cast, and emit all post-cast effects."""
    # The cost before a non-lethal clamp: deduct_anima clamps the spend itself and reports the
    # shortfall, which Soulfray counts (#5397).
    deficit = deduct_anima(character, cost.cost_before_clamp, lethal=lethal)
    # #5125: the conjuring's anima rode the one deduct above; now its conjuring row and the
    # room's line, before the cast resolves.
    substance_conjuring = None
    if substance_plan is not None and substance_plan.conjures:
        from world.magic.services.substance import apply_substance_plan  # noqa: PLC0415

        conjure_sheet = _get_character_sheet(character)
        if conjure_sheet is not None:
            substance_conjuring = apply_substance_plan(substance_plan, sheet=conjure_sheet)
    # Unsettled (#4732, #5123): one focus roll per cast, on every cast path, before
    # resolve_fn gathers the cast's modifiers so a conflict it applies reaches this roll.
    from world.magic.services.drift import check_resonance_focus  # noqa: PLC0415
    from world.magic.services.impulses import safe_refresh_impulses_for_character  # noqa: PLC0415

    # #5177: the Compulsion's condition goes on before this cast's modifiers are gathered.
    safe_refresh_impulses_for_character(character)
    focus_outcome = check_resonance_focus(character, technique)
    # A treatment the cast performs charges its own anima; its shortfall joins the one
    # accrual below (#5023).
    with cast_shortfall_scope(character.pk) as shortfall:
        resolution_result, price_payment = _resolve_and_settle_price(
            character=character,
            technique=technique,
            resolve_fn=resolve_fn,
            preparation=preparation,
            price_payment=price_payment,
        )
    effective_check_result = _resolve_check_result(check_result, resolution_result)
    soulfray_config = SoulfrayConfig.objects.cached_singleton()
    surplus_draw = _surplus_draw(
        character=character, preparation=preparation, stats=stats, config=soulfray_config
    )
    soulfray_result = accumulate_soulfray(
        character=character,
        anima=anima,
        deficit=deficit + shortfall.deficit,
        soulfray_config=soulfray_config,
        check_result=effective_check_result,
        lethal=lethal,
        defer_reveal=defer_soulfray_reveal,
        surplus=surplus_draw,
    )
    # An ultimate never mishaps (#4147): it may vary good to spectacular, never go wrong.
    mishap = (
        None
        if technique.is_ultimate
        else _resolve_control_mishap(
            character=character,
            stats=stats,
            check_result=effective_check_result,
            surplus=surplus_draw,
        )
    )
    from world.magic.services.cast_preview import power_part_texts  # noqa: PLC0415

    power_parts = _cast_power_parts(character, preparation)
    containment_lines = _tell_containment(
        character,
        preparation.safe,
        surplus_draw,
        power_part_texts(power_parts, preparation.effective_power),
    )
    sheet = _get_character_sheet(character)
    _apply_technique_fatigue_step(
        sheet=sheet,
        character=character,
        technique=technique,
        cost=cost,
    )
    _apply_assume_alternate_self_effects(
        sheet=sheet,
        resolved_effects=preparation.pull_resolved_effects,
        check_result=effective_check_result,
    )
    resonance_involvements = _build_resonance_involvements(
        character=character,
        runtime_intensity=stats.intensity,
        cast_resonance=cast_resonance,
        cast_pull=preparation.charged_pull,
        cast_pull_spent=preparation.charged_pull_spent,
        burn_result=preparation.burn_result,
        combat_burn_for=preparation.combat_burn_for,
    )
    technique_result = TechniqueUseResult(
        anima_cost=cost,
        soulfray_warning=soulfray_warning,
        confirmed=True,
        resolution_result=resolution_result,
        soulfray_result=soulfray_result,
        mishap=mishap,
        technique=technique,
        was_deficit=cost.deficit > 0,
        was_mishap=mishap is not None,
        was_audere=_character_is_in_audere(character),
        resonance_involvements=resonance_involvements,
        strain_power_bonus=preparation.strain_power_bonus,
        price_paid=price_payment.price if price_payment is not None else None,
        runtime_intensity=stats.intensity,
        substance_conjuring=substance_conjuring,
        focus=focus_outcome,
        worth_by_affinity=preparation.worth_by_affinity,
        safe=preparation.safe,
        containment_lines=containment_lines,
        containment_outcome=_containment_outcome_name(surplus_draw),
        power_parts=power_parts,
        power_total=preparation.effective_power,
        place_resists=preparation.place_resists,
    )
    from world.magic.audere import maybe_create_audere_offer  # noqa: PLC0415

    # stats.control is the control as cast, after any control surrendered to Fury: high
    # control lets the offer open at an earlier Soulfray stage (#4740).
    maybe_create_audere_offer(
        character, stats.intensity, runtime_control=stats.control, sheet=sheet
    )
    from world.magic.audere_majora import maybe_create_audere_majora_offer  # noqa: PLC0415

    maybe_create_audere_majora_offer(character, stats.intensity, sheet=sheet)
    _accrue_cast_corruption(sheet=sheet, technique_result=technique_result)
    _react_resonance_environment(
        sheet=sheet,
        room_profile=preparation.room_profile,
        environment_effect=preparation.environment_effect,
        technique=technique,
        technique_result=technique_result,
    )
    _emit_cast_events(
        character=character,
        technique=technique,
        caster_room=preparation.caster_room,
        effective_targets=preparation.effective_targets,
        intensity=stats.intensity,
        effective_power=preparation.effective_power,
        effective_ledger=preparation.effective_ledger,
        resolution_result=resolution_result,
    )
    if sheet is not None:
        from world.missions.constants import ExternalAct  # noqa: PLC0415
        from world.missions.services.external_acts import notify_external_act  # noqa: PLC0415

        notify_external_act(sheet, ExternalAct.TECHNIQUE_CAST)
    from world.magic.services.place_conditions import settle_cast_place_resists  # noqa: PLC0415

    # A place's harm lands here, once the cast has happened, so the cast still happens.
    technique_result.place_resists = settle_cast_place_resists(
        character, technique_result.place_resists, tell=not defer_place_lines
    )
    return technique_result


def _cast_place_resists(  # noqa: PLR0913 - the cast, its pull and the rolls already made
    *,
    character: ObjectDB,
    technique: Technique,
    cast_resonance: Resonance | None,
    cast_pull: CastPullDeclaration | None,
    pull_target: ObjectDB | None,
    cast_check: CastCheck | None,
    prior_place_resists: Sequence[PlaceResist],
    deliberate: bool,
) -> tuple[PlaceResist, ...]:
    """The place resists that test this cast (#3771): the rolls already made, plus a deliberate
    cast's own, kept to those that test the cast's affinity."""
    from world.magic.services.place_conditions import resists_for_cast  # noqa: PLC0415

    place_resists = tuple(prior_place_resists)
    if deliberate:
        place_resists = _resist_place_for_cast(
            character=character,
            technique=technique,
            cast_resonance=cast_resonance,
            cast_pull=cast_pull,
            pull_target=pull_target,
            cast_check=cast_check,
            burn_result=None,
            already_rolled=place_resists,
        )
    cast_affinity_id = cast_resonance.affinity_id if cast_resonance is not None else None
    return resists_for_cast(place_resists, cast_affinity_id)


def _cast_safe_amount(
    character: ObjectDB,
    *,
    burn: BurnResult | None,
    threads: Sequence[Thread],
    stats: RuntimeTechniqueStats,
    waived: bool,
) -> SafeAmount | None:
    """The safe amount of the Abyss for a cast that burns (#5347); None when it burns nothing
    or the caster has no sheet."""
    sheet = _get_character_sheet(character) if burn is not None else None
    if sheet is None:
        return None
    return safe_amount(
        sheet=sheet,
        threads=threads,
        burn=burn,
        control=stats.control,
        intensity=stats.intensity,
        waived=waived,
    )


def _withdraw_cancelled_cast(
    character: ObjectDB,
    *,
    fury: FuryCast | None,
    place_resists: Sequence[PlaceResist],
    result: TechniqueUseResult,
) -> TechniqueUseResult:
    """A cast cancelled before it resolved: withdraw its Fury, tell the place resists it
    rolled, and return the unconfirmed *result*."""
    from world.magic.services.place_conditions import tell_place_resists  # noqa: PLC0415

    if fury is not None:
        fury.withdraw()
    tell_place_resists(character, place_resists)
    return result


def use_technique(  # noqa: PLR0913
    *,
    character: ObjectDB,
    technique: Technique,
    resolve_fn: Callable[..., Any],
    confirm_soulfray_risk: bool = True,
    check_result: CheckResult | None = None,
    targets: list | None = None,
    applicable_threads: Sequence[ApplicableThread] | None = None,
    cast_pull: CastPullDeclaration | None = None,
    pull_target: ObjectDB | None = None,
    power_intensity_bonus: int = 0,
    lethal: bool = True,
    apply_variant: bool = True,
    preferred_resonance=None,
    situation_ctx: object | None = None,
    target_sheet: CharacterSheet | None = None,
    burn_power_enabled: bool = True,
    cost_multiplier: Decimal = Decimal(1),
    defer_soulfray_reveal: bool = False,
    cast_check: CastCheck | None = None,
    combat_burn_for: str = "",
    fury: FuryCast | None = None,
    surplus_waived: bool = False,
    deliberate: bool = True,
    prior_place_resists: Sequence[PlaceResist] = (),
    prior_worth_by_affinity: Mapping[int, int] | None = None,
    defer_place_lines: bool = False,
    chosen_wound: Wound | None = None,
) -> TechniqueUseResult:
    """Orchestrate technique use from cost validation through post-cast events.

    ``surplus_waived`` (#5347) is True only for a cast in a non-lethal combat encounter, where
    the Abyss burned past the safe amount costs only the resonance. A scene cast with no
    encounter passes False even though it runs ``lethal=False``: that flag only guards death.

    ``burn_power_enabled=False`` keeps a burn's strain units out of the cast's power: a scene
    action's power comes from its own check, and the burn still counts as level terms.

    ``cost_multiplier`` (default 1) scales the cast's anima cost before rounding, so the
    Soulfray warning, the deficit and the spend all see it. A clash passes its effort here.

    ``fury`` (#4738) is the Fury declared with this cast. It surrenders (rolls and lands
    its trade on her engagement) only once the Soulfray gate has passed, and the runtime
    stats are re-read so this cast channels it; a ``TECHNIQUE_PRE_CAST`` cancel withdraws
    the trade; a cast that proceeds settles it (her message on commit, Berserk).

    Burning resonance (#4736): a non-combat ``cast_pull`` with burn parts is resolved
    here (ceiling, strain check, reach) once the Soulfray gate passes. Its strain units are
    the cast's burn power, and it reaches damage once, as level terms (#5424). A combat burn is
    only recorded at declaration with the round's pull; a combat caller names the action it
    resolves as
    ``combat_burn_for`` (``PullBurnAction``), and the burn declared for that action
    resolves here, once, with every forced part: one ceiling and one strain roll, as a
    scene cast's does (#5347).

    ``chosen_wound`` (#5436) is the wound a heal was aimed at; a Mend cast reads its edge from
    it, as the treatment mends it, else from the target's most healable wound.

    ``cast_check`` is the check this cast rolls, when the caller already holds it (#4450);
    a paid cast pull builds its involved traits from it. ``None`` re-resolves the caster's
    own cast check.

    ``defer_soulfray_reveal=True`` holds a dramatic Soulfray stage draw's outcome
    wheel on ``result.soulfray_result.reveal`` instead of sending it on commit
    (#4089). Only a caller that plays the reveal itself, in order with its own
    wheels (the scene action path), passes it; that caller must never drop it.

    The cast is worked in one resonance (#5231), ``cast_resonance_for`` of the technique and
    the caller's ``preferred_resonance``. It is read before anything is charged, so a named
    resonance the Gift's thread does not hold refuses the cast with nothing spent.

    A place that tests casts (#3771) is resisted once the Soulfray gate has passed, one roll
    for each affinity the cast and its pull use, before the burn, the worth roll and the
    power. A cast pull that cannot be charged is refused before that roll. ``prior_place_resists``
    are the rolls the action's thread pull made when it was paid, before this call: the cast
    shares them, so those affinities are not rolled again. The place's roll is the cast's one
    resist roll (#5347): against a corrupting place's second stage its outcome forces a burn
    part of the place's own resonance (``place_forced_burn``), which joins the burn's one
    ceiling and strain roll, is all past the safe amount and is settled by the containment
    roll; a Compulsion on her reads its band from the same outcome. A failed second-stage
    resist of a place that does not corrupt harms the caster after the cast, never killing.
    The rolls' lines are sent once the cast is over. A cast a ``TECHNIQUE_PRE_CAST`` trigger
    then cancels keeps the change of stage and the fatigue, and harms nothing.
    ``prior_worth_by_affinity`` (#5308) is the worth that same pull rolled, so the cast rolls
    none of those affinities again. ``deliberate=False`` marks a
    reflexive cast, which a place does not test. ``defer_place_lines=True`` leaves the lines of
    a cast that happened unsent on ``result.place_resists``. Only a caller that shows the cast
    in a line of its own passes it; that caller sends them after that line
    (``tell_place_resists``) and must never drop them.
    """
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        finish_place_resists,
    )
    from world.magic.specialization.services import cast_resonance_for  # noqa: PLC0415

    cast_resonance = cast_resonance_for(character, technique, preferred_resonance)
    stats, anima, cost, substance_plan = _calculate_technique_cost(
        character=character,
        technique=technique,
        lethal=lethal,
        apply_variant=apply_variant,
        preferred_resonance=preferred_resonance,
        cost_multiplier=cost_multiplier,
    )
    # The cost before a non-lethal clamp: a cast that costs more than she has starts Soulfray,
    # and the warning names the stage that shortfall would leave her in (#5397).
    soulfray_warning = get_soulfray_warning(
        character, requested_cost=cost.cost_before_clamp, anima=anima, lethal=lethal
    )
    if soulfray_warning and not confirm_soulfray_risk:
        # A pull this action already paid for was rolled, and no cast follows it now.
        finish_place_resists(character, prior_place_resists)
        return TechniqueUseResult(
            anima_cost=cost,
            soulfray_warning=soulfray_warning,
            confirmed=False,
            technique=technique,
        )
    if fury is not None and fury.surrender():
        # The trade is on her engagement now; this cast reads it like any later one.
        stats, anima, cost, substance_plan = _calculate_technique_cost(
            character=character,
            technique=technique,
            lethal=lethal,
            apply_variant=apply_variant,
            preferred_resonance=preferred_resonance,
            cost_multiplier=cost_multiplier,
        )
    # #4099: the ONE decision whether this cast pays the caster's price. Made here, at
    # resolution (combat calls use_technique when the round resolves, not when the
    # action is declared), and threaded to the power term, the settlement after
    # resolve_fn, and TechniqueUseResult.price_paid for every narration seam.
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        price_paid_for_cast,
    )

    price_payment = price_paid_for_cast(character, technique)
    # The place's resist comes first (#3771): its roll is the cast's one resist roll, and what
    # it forces joins the burn (#5347). A pull that cannot be charged is refused before it.
    place_resists = _cast_place_resists(
        character=character,
        technique=technique,
        cast_resonance=cast_resonance,
        cast_pull=cast_pull,
        pull_target=pull_target or (targets[0] if targets else None),
        cast_check=cast_check,
        prior_place_resists=prior_place_resists,
        deliberate=deliberate,
    )
    cast_affinity_id = cast_resonance.affinity_id if cast_resonance is not None else None
    burn_result, combat_threads = _cast_burns(
        character=character,
        cast_pull=cast_pull,
        combat_burn_for=combat_burn_for,
        runtime_intensity=stats.intensity,
        situation_ctx=situation_ctx,
        place_resists=place_resists,
        cast_affinity_id=cast_affinity_id,
    )
    surplus_burn = burn_result
    strain_power_bonus = _burn_power(surplus_burn) if burn_power_enabled else 0
    rolled_worth = prior_worth_by_affinity or {}
    resonance_worth_percent = _cast_resonance_worth(
        character=character,
        technique=technique,
        cast_resonance=cast_resonance,
        cast_pull=cast_pull,
        cast_check=cast_check,
        situation_ctx=situation_ctx,
        rolled_worth=rolled_worth,
    )
    surplus_threads = tuple(cast_pull.threads) if cast_pull is not None else combat_threads
    cast_edge = _build_cast_edge(
        character=character,
        technique=technique,
        target=targets[0] if targets else pull_target,
        cast_resonance=cast_resonance,
        resonance_worth_percent=resonance_worth_percent,
        channeled_power=stats.intensity + max(power_intensity_bonus, 0) + strain_power_bonus,
        strain_power_bonus=strain_power_bonus,
        burn=surplus_burn,
        cast_check=cast_check,
        chosen_wound=chosen_wound,
    )
    preparation = _prepare_technique_cast(
        character=character,
        technique=technique,
        targets=targets,
        stats=stats,
        applicable_threads=applicable_threads,
        power_intensity_bonus=power_intensity_bonus,
        strain_power_bonus=strain_power_bonus,
        situation_ctx=situation_ctx,
        target_sheet=target_sheet,
        cast_pull=cast_pull,
        pull_target=pull_target,
        price_payment=price_payment,
        cast_check=cast_check,
        burn_result=burn_result,
        substance_plan=substance_plan,
        cast_resonance=cast_resonance,
        resonance_worth_percent=resonance_worth_percent,
        pulled_threads=surplus_threads,
        cast_edge=cast_edge,
        combat_burn_for=combat_burn_for,
    )
    if preparation is None:
        return _withdraw_cancelled_cast(
            character,
            fury=fury,
            place_resists=place_resists,
            result=TechniqueUseResult(
                anima_cost=cost,
                confirmed=False,
                technique=technique,
                strain_power_bonus=strain_power_bonus,
                place_resists=place_resists,
            ),
        )
    if fury is not None:
        fury.settle()
    preparation.strain_power_bonus = strain_power_bonus
    preparation.combat_burn_for = combat_burn_for
    preparation.surplus_burn = surplus_burn
    preparation.surplus_threads = surplus_threads
    preparation.cast_edge = cast_edge
    preparation.safe = _cast_safe_amount(
        character, burn=surplus_burn, threads=surplus_threads, stats=stats, waived=surplus_waived
    )
    preparation.cast_affinity_id = cast_affinity_id
    preparation.place_resists = place_resists
    preparation.cast_resonance = cast_resonance
    preparation.resonance_worth_percent = resonance_worth_percent
    preparation.situation_ctx = situation_ctx
    preparation.place_exempt_ids = _unpenalised_place_ids(place_resists)
    # Resolution may supply an explicit check result; retain it over extraction.
    # The price settles with resolve_fn in one savepoint (_resolve_and_settle_price).
    return _complete_technique_cast(
        character=character,
        technique=technique,
        resolve_fn=resolve_fn,
        check_result=check_result,
        cost=cost,
        lethal=lethal,
        anima=anima,
        stats=stats,
        preparation=preparation,
        soulfray_warning=soulfray_warning,
        price_payment=price_payment,
        defer_soulfray_reveal=defer_soulfray_reveal,
        substance_plan=substance_plan,
        cast_resonance=cast_resonance,
        defer_place_lines=defer_place_lines,
    )
