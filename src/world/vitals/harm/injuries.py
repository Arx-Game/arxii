"""The injuries a harm makes: the wound, the death check and the knockout.

Called by ``deal_harm`` alone, once health is lowered. Each step that fires resolves through a
consequence pool (tiered, weighted, character-loss filtered), and the health meter says which
fire and in what order.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING, cast

from world.checks.services import collect_check_modifiers
from world.conditions.constants import ReactiveMoment, SpendNarration
from world.conditions.reactive_narration import narrate_reactive_moment
from world.conditions.services import (
    knockout_preventing_instance,
    resolved_damage_type,
    spend_condition_use,
    spend_contributing_conditions,
)
from world.mechanics.meters import Transition, advance, definition, keys as meter_keys, preview
from world.scenes.level_services import level_for_character_scene
from world.vitals.harm.types import Harm, HarmResult
from world.vitals.services import (
    _ensure_death_check_type,
    _ensure_endurance_check_type,
    _stamp_unconscious_wake_deadline,
    calculate_death_difficulty,
    calculate_knockout_difficulty,
    calculate_wound_difficulty,
    get_vitals_consequence_config,
    is_dead,
    resolve_vitals_consequence,
    roll_death_check,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from evennia.objects.models import ObjectDB

    from actions.models.consequence_pools import ConsequencePool
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType, ConsequenceEffect
    from world.checks.types import ModifierBreakdown, PendingResolution
    from world.conditions.models import ConditionTemplate, DamageType
    from world.magic.models.affinity import Affinity
    from world.magic.types import ThreadSurvivabilitySaves
    from world.scenes.models import Interaction
    from world.vitals.models import CharacterVitals, Wound


def roll_injuries(
    sheet: CharacterSheet, vitals: CharacterVitals, harm: Harm, result: HarmResult
) -> None:
    """Roll the injuries ``harm`` makes onto ``result``, in the order the health meter publishes.

    The steps are the wound, the death check and the knockout; the dead roll none. The wound is
    judged by the whole blow (major or minor, and how hard its check is), and its size is the
    health the harm took (``result.health_lost``), so a heal never gives back what a rule
    absorbed (ADR-0156). The death check is skipped when nothing took health below 0.
    Health is read here and not from ``result``: a fight's reactions may have changed it.

    The death check applies Bleeding-Out, which ``advance_bleed_out`` drives toward death. A
    pool that is not seeded skips its step, so a fight never crashes on one.
    """
    from world.magic.services import survivability_save_baselines  # noqa: PLC0415

    # Untyped damage is Physical (#4742), so it routes to Physical's wound and death pools.
    damage_type = resolved_damage_type(harm.damage_type)
    dealt = result.damage_dealt
    spec = definition(vitals, "health")
    facts = {
        "points": vitals.health,
        "maximum": vitals.max_health,
        "amount": dealt,
        "dead": is_dead(sheet),
        "spared": not result.death_eligible,
    }

    def selected(event: str) -> tuple[str, ...]:
        return preview(spec, event, vitals.health, facts=facts).effects

    @cache
    def saves() -> ThreadSurvivabilitySaves:
        return survivability_save_baselines(sheet.character)

    health_pct = vitals.health_percentage
    raw_health_pct = vitals.health / vitals.max_health if vitals.max_health > 0 else 0.0
    finished = False

    def exempt(_change: Transition) -> None:
        nonlocal finished
        finished = True
        result.message = "Character is dead"

    def wound(_change: Transition) -> None:
        if finished:
            return
        _process_wound_tier(
            major=meter_keys.MAJOR in selected("wound"),
            character_sheet=sheet,
            result=result,
            damage_dealt=dealt,
            wound_size=result.health_lost,
            damage_type=damage_type,
            harm=harm,
            vitals=vitals,
            saves=saves(),
        )

    def death(_change: Transition) -> None:
        nonlocal finished
        if finished or meter_keys.CHECK not in selected("death"):
            return
        finished = _process_death_tier(
            character_sheet=sheet,
            result=result,
            damage_type=damage_type,
            harm=harm,
            raw_health_pct=raw_health_pct,
            saves=saves(),
        )

    def knockout(_change: Transition) -> None:
        if finished or meter_keys.CHECK not in selected("knockout"):
            return
        _process_knockout_tier(
            character_sheet=sheet,
            result=result,
            harm=harm,
            health_pct=health_pct,
            saves=saves(),
        )

    # Evaluate the selected operations in publication order, in the same transaction as their
    # receipt. A death check that leaves the character dying ends the chain.
    advance(
        vitals,
        "health",
        "survival",
        vitals.health,
        facts=facts,
        actor=harm.cause,
        operations={"exempt": exempt, "wound": wound, "death": death, "knockout": knockout},
    )


def _wound_pool(damage_type: DamageType | None) -> ConsequencePool | None:
    """Resolve the wound pool for a damage type, falling back to the config default."""
    cfg = get_vitals_consequence_config()
    return (damage_type.wound_pool if damage_type else None) or cfg.default_wound_pool


def _death_pool(damage_type: DamageType | None) -> ConsequencePool | None:
    """Resolve the death pool for a damage type, falling back to the config default."""
    cfg = get_vitals_consequence_config()
    return (damage_type.death_pool if damage_type else None) or cfg.default_death_pool


def _knockout_pool() -> ConsequencePool | None:
    """Return the global knockout pool from the vitals consequence config."""
    return get_vitals_consequence_config().knockout_pool


def _record_combat_outcome(  # noqa: PLR0913 - mirrors record_consequence_outcome's context fields
    character_sheet: CharacterSheet,
    check_type: CheckType,
    pool: ConsequencePool,
    pending: PendingResolution,
    breakdown: ModifierBreakdown,
    interaction: Interaction | None,
    summary: str,
) -> None:
    """Persist one survivability tier's resolution as a ConsequenceOutcome.

    No-op when ``interaction`` is None (e.g. the mechanics effect_handlers path): the
    exactly-one-source constraint forbids a sourceless record. Otherwise the roll is
    recorded against the Interaction the tier drew on, so it shows as a check line when
    that Interaction is pushed.

    Side-effect only (the existing return values are untouched). The selected
    Consequence is unwrapped from the pending resolution; an unsaved fallback
    consequence persists as a null selected_consequence (the outcome still
    records the pool + modifier provenance).
    """
    if interaction is None:
        return

    from world.checks.consequence_resolution import selected_consequence_row  # noqa: PLC0415
    from world.checks.services import record_consequence_outcome  # noqa: PLC0415

    record_consequence_outcome(
        character_sheet,
        check_type,
        pool,
        selected_consequence_row(pending),
        breakdown,
        combat_interaction=interaction,
        summary=summary,
        check_result=pending.check_result,
    )


def _apply_condition_effects(pending: PendingResolution) -> Iterator[ConsequenceEffect]:
    """Yield APPLY_CONDITION effects (with a condition_template) from the selected consequence."""
    from world.checks.consequence_resolution import selected_consequence_row  # noqa: PLC0415
    from world.checks.constants import EffectType  # noqa: PLC0415

    c = selected_consequence_row(pending)
    if c is None:
        return
    for effect in c.effects.all():
        if (
            effect.effect_type == EffectType.APPLY_CONDITION
            and effect.condition_template is not None
        ):
            yield effect


def _applied_condition_names(pending: PendingResolution) -> set[str]:
    """Return the names of every ConditionTemplate applied by the selected consequence.

    Inspects the selected consequence's APPLY_CONDITION ConsequenceEffects. Unwraps a
    WeightedConsequence to its underlying Consequence model (mirrors apply_resolution).
    Returns an empty set for unsaved (fallback) consequences.
    """
    return {e.condition_template.name for e in _apply_condition_effects(pending)}


def _applied_bleed_out(pending: PendingResolution) -> bool:
    """True if the selected consequence applied the Bleeding-Out condition.

    Bleeding Out is the template ``VitalsConsequenceConfig.bleed_out_condition`` names
    (#4739); an unset designation applies nothing that counts.
    """
    from world.vitals.peril_designations import bleed_out_condition_id  # noqa: PLC0415

    bleed_out_id = bleed_out_condition_id()
    if bleed_out_id is None:
        return False
    return any(e.condition_template_id == bleed_out_id for e in _apply_condition_effects(pending))


def _maybe_danger_round_on_bleed_out(character_sheet: CharacterSheet) -> None:
    """Outside combat, dropping into Bleeding-Out ensures a STRICT scene round among
    present characters that ticks the peril (acute, action-driven). In combat, combat
    drives the tick, so this is a no-op."""
    from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415

    if resolve_combat_round_context(character_sheet) is not None:
        return
    from world.scenes.round_services import ensure_round_for_acute_condition  # noqa: PLC0415

    ensure_round_for_acute_condition(character_sheet)


def _applied_unconscious(pending: PendingResolution) -> bool:
    """True if the selected consequence applied the Unconscious condition."""
    from world.conditions.constants import (  # noqa: PLC0415
        UNCONSCIOUS_CONDITION_NAME,
    )

    return UNCONSCIOUS_CONDITION_NAME in _applied_condition_names(pending)


def _wounds_from(pending: PendingResolution) -> list[ConditionTemplate]:
    """Return the ConditionTemplates applied by the selected wound consequence.

    A wound pool's consequences apply permanent-wound ConditionTemplates via
    APPLY_CONDITION effects — every applied template is a wound by construction.
    """
    return [e.condition_template for e in _apply_condition_effects(pending)]


def _wound_source_affinity(
    damage_type: DamageType | None,
    source_character: ObjectDB | None,  # noqa: OBJECTDB_PARAM - any attacker object, sheet or not
) -> Affinity | None:
    """The affinity of what caused a wound, or None when nothing named one (#5347).

    A damage type with a resonance names its affinity. Otherwise the attacker's own affinity
    answers (a character's aura, or an NPC opponent's authored affinity). Steel with no
    attacker affinity has none.
    """
    if damage_type is not None and damage_type.resonance_id is not None:
        return damage_type.resonance.affinity
    from world.magic.services.entity_affinity import entity_affinity  # noqa: PLC0415

    return entity_affinity(source_character)


def _record_major_wound(
    character_sheet: CharacterSheet,
    templates: list[ConditionTemplate],
    wound_size: int,
    *,
    source_affinity: Affinity | None,
) -> Wound | None:
    """Record the major wound one hit at or past the threshold makes (#5436).

    Every such hit that took health is a wound of its own, whether or not its wound check
    applied a condition: a second blow never adds to an earlier wound, so each goes stale on
    its own schedule. ``wound_size`` is the health the hit took; a hit that took none (all of
    it absorbed at 0 health) leaves no wound. ``templates`` are the wound conditions the check
    applied (empty when it passed); the wound links to the active instance ``apply_condition``
    just made for the first of them (synchronous: ``apply_resolution`` has already run by
    now), or to no condition. The wound is stamped with the fight and round it landed in, if
    any.
    """
    if wound_size <= 0:
        return None
    from world.conditions.services import get_active_conditions  # noqa: PLC0415
    from world.vitals.constants import WoundKind  # noqa: PLC0415
    from world.vitals.models import Wound  # noqa: PLC0415

    instance = None
    for template in templates:
        instance = get_active_conditions(character_sheet.character, condition=template).first()
        if instance is not None:
            break
    wound = Wound.objects.create(
        character_sheet=character_sheet,
        kind=WoundKind.MAJOR,
        condition_instance=instance,
        damage_taken=wound_size,
        source_affinity=source_affinity,
    )
    # A wound landing in a fight records its fight and round (#4810).
    from world.combat.services.damage.damage import (  # noqa: PLC0415
        stamp_combat_wound_origin,
    )

    stamp_combat_wound_origin(wound, character_sheet)
    return wound


def _apply_wound_tier(  # noqa: PLR0913 - one keyword arg per resolved tier input
    *,
    character_sheet: CharacterSheet,
    result: HarmResult,
    wound_check_type: CheckType,
    wound_difficulty: int,
    wound_pool: ConsequencePool,
    extra_modifiers: int,
    harm: Harm,
    wound_size: int,
    damage_type: DamageType | None,
) -> None:
    """Resolve the permanent-wound tier and record any wounds onto ``result``."""
    wound_breakdown = collect_check_modifiers(character_sheet, wound_check_type)
    interaction = harm.interaction()
    pending = resolve_vitals_consequence(
        character_sheet,
        wound_check_type,
        wound_difficulty,
        wound_pool,
        extra_modifiers=extra_modifiers + wound_breakdown.extra_modifiers_total,
        interaction=interaction,
    )
    spend_contributing_conditions(wound_breakdown)
    wounds = _wounds_from(pending)
    if wounds:
        result.wounds_applied.extend(wounds)
        result.modifier_breakdown = wound_breakdown
    _record_major_wound(
        character_sheet,
        wounds,
        wound_size,
        source_affinity=_wound_source_affinity(damage_type, harm.cause),
    )
    _record_combat_outcome(
        character_sheet,
        wound_check_type,
        wound_pool,
        pending,
        wound_breakdown,
        interaction,
        "permanent wound" if wounds else "wound check",
    )


def _apply_death_tier(  # noqa: PLR0913 - one keyword arg per resolved tier input
    *,
    character_sheet: CharacterSheet,
    result: HarmResult,
    health_pct: float,
    death_pool: ConsequencePool,
    extra_modifiers: int,
    harm: Harm,
) -> bool:
    """Resolve the death tier; return True if processing should stop (character dying).

    The roll is ``roll_death_check`` at the vitals base above the scene's level plus the depth
    scaling of ``health_pct``; the death pool is then drawn with that roll.
    """
    interaction = harm.interaction()
    check_result = roll_death_check(
        character_sheet,
        difficulty_level=None,
        health_pct=health_pct,
        extra_modifiers=extra_modifiers,
    )
    # ``roll_death_check`` always attaches the breakdown it gathered.
    death_breakdown = cast("ModifierBreakdown", check_result.breakdown)
    pending = resolve_vitals_consequence(
        character_sheet,
        check_result.check_type,
        0,
        death_pool,
        source_character=harm.cause,
        interaction=interaction,
        rolled=check_result,
    )
    result.modifier_breakdown = death_breakdown
    dying = _applied_bleed_out(pending)
    _record_combat_outcome(
        character_sheet,
        check_result.check_type,
        death_pool,
        pending,
        death_breakdown,
        interaction,
        "lethal hit" if dying else "death check",
    )
    if dying:
        result.dying = True
        result.message = "took a lethal hit and is dying"
        _maybe_danger_round_on_bleed_out(character_sheet)
        return True
    return False


def _apply_knockout_tier(  # noqa: PLR0913 - one keyword arg per resolved tier input
    *,
    character_sheet: CharacterSheet,
    result: HarmResult,
    ko_check_type: CheckType,
    knockout_difficulty: int,
    knockout_pool: ConsequencePool,
    extra_modifiers: int,
    harm: Harm,
) -> None:
    """Resolve the knockout tier and record an unconscious outcome onto ``result``."""
    ko_breakdown = collect_check_modifiers(character_sheet, ko_check_type)
    interaction = harm.interaction()
    pending = resolve_vitals_consequence(
        character_sheet,
        ko_check_type,
        knockout_difficulty,
        knockout_pool,
        extra_modifiers=extra_modifiers + ko_breakdown.extra_modifiers_total,
        interaction=interaction,
    )
    spend_contributing_conditions(ko_breakdown)
    result.modifier_breakdown = ko_breakdown
    knocked_out = _applied_unconscious(pending)
    if knocked_out:
        result.knocked_out = True
        result.message = "was knocked unconscious"
        _stamp_unconscious_wake_deadline(character_sheet)
    _record_combat_outcome(
        character_sheet,
        ko_check_type,
        knockout_pool,
        pending,
        ko_breakdown,
        interaction,
        "knockout" if knocked_out else "knockout check",
    )


def _process_wound_tier(  # noqa: PLR0913
    *,
    major: bool,
    character_sheet: CharacterSheet,
    result: HarmResult,
    damage_dealt: int,
    wound_size: int,
    damage_type: DamageType | None,
    harm: Harm,
    vitals: CharacterVitals,
    saves: ThreadSurvivabilitySaves,
) -> None:
    """Resolve the permanent-wound tier of a damage event.

    ``damage_dealt`` is the whole blow: the caller judged major or minor by it, and it sets
    how hard the wound check is. ``wound_size`` is the health the blow took, and is what the
    wound records (ADR-0156): a blow that took none leaves no wound, though its check still
    rolls.

    A hit below the major-wound threshold adds to the character's minor wound for the
    round (#5436). A hit at or past it makes a major wound of its own. The wound check
    is skipped when wound difficulty is non-positive, the pool is missing, or the
    endurance CheckType is unauthored (seeding gap), and the hit still makes its major
    wound, with no condition.
    """
    from world.vitals.wounds import record_minor_damage  # noqa: PLC0415

    if not major:
        record_minor_damage(character_sheet, wound_size)
        return
    wound_difficulty = calculate_wound_difficulty(
        selected=True,
        damage=damage_dealt,
        max_health=vitals.max_health,
        level=level_for_character_scene(character_sheet.character),
    )
    wound_pool = _wound_pool(damage_type)
    endurance_check_type = (
        _ensure_endurance_check_type() if wound_difficulty > 0 and wound_pool is not None else None
    )
    if endurance_check_type is None or wound_pool is None:
        _record_major_wound(
            character_sheet,
            [],
            wound_size,
            source_affinity=_wound_source_affinity(damage_type, harm.cause),
        )
        return
    _apply_wound_tier(
        character_sheet=character_sheet,
        result=result,
        wound_check_type=endurance_check_type,
        wound_difficulty=wound_difficulty,
        wound_pool=wound_pool,
        extra_modifiers=saves.wound,
        harm=harm,
        wound_size=wound_size,
        damage_type=damage_type,
    )


def _process_death_tier(  # noqa: PLR0913
    *,
    character_sheet: CharacterSheet,
    result: HarmResult,
    damage_type: DamageType | None,
    harm: Harm,
    raw_health_pct: float,
    saves: ThreadSurvivabilitySaves,
) -> bool:
    """Resolve the death tier of a damage event.

    Returns True when the character is dying (caller should short-circuit).
    Skips when death difficulty is non-positive, the pool is missing, or the
    death CheckType is unauthored (seeding gap).
    """
    death_difficulty = calculate_death_difficulty(
        selected=True,
        health_pct=raw_health_pct,
        level=level_for_character_scene(character_sheet.character),
    )
    death_pool = _death_pool(damage_type)
    if death_difficulty <= 0 or death_pool is None:
        return False
    if _ensure_death_check_type() is None:
        return False
    return _apply_death_tier(
        character_sheet=character_sheet,
        result=result,
        health_pct=raw_health_pct,
        death_pool=death_pool,
        extra_modifiers=saves.death,
        harm=harm,
    )


def _process_knockout_tier(
    *,
    character_sheet: CharacterSheet,
    result: HarmResult,
    harm: Harm,
    health_pct: float,
    saves: ThreadSurvivabilitySaves,
) -> None:
    """Resolve the knockout tier of a damage event.

    Skips when knockout difficulty is non-positive, the pool is missing, or the
    endurance CheckType is unauthored (seeding gap).

    A grace condition (``prevents_knockout``, #4584) stops the roll: it is looked up
    only after those guards, so it is used only when a knockout roll would actually
    happen, and spent through ``spend_condition_use`` (an ``UNTIL_USED`` grace stops
    one knockout and ends; a ``ROUNDS`` grace stops every knockout while it lasts). The
    grace is told when it holds (#4587): its ``grace_narration``, else a plain line, to
    the fight's room when the bearer is in one and the grace is not hidden or the bearer
    or source concealed, otherwise to the bearer and source privately.
    ``CHARACTER_INCAPACITATED`` still fires on entering the knockout band, because it
    marks the band, not the knockout. NPC opponents have no knockout tier (they have
    no ``CharacterSheet``), so the flag has nothing to stop on them.
    """
    knockout_difficulty = calculate_knockout_difficulty(
        selected=True,
        health_pct=health_pct,
        level=level_for_character_scene(character_sheet.character),
    )
    knockout_pool = _knockout_pool()
    if knockout_difficulty <= 0 or knockout_pool is None:
        return
    endurance_check_type = _ensure_endurance_check_type()
    if endurance_check_type is None:
        return
    grace = knockout_preventing_instance(character_sheet.character)
    if grace is not None:
        narrate_reactive_moment(grace, ReactiveMoment.GRACE)
        spend_condition_use(grace, narration=SpendNarration.AUTHORED_ONLY)
        return
    _apply_knockout_tier(
        character_sheet=character_sheet,
        result=result,
        ko_check_type=endurance_check_type,
        knockout_difficulty=knockout_difficulty,
        knockout_pool=knockout_pool,
        extra_modifiers=saves.knockout,
        harm=harm,
    )
