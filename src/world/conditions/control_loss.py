"""The control-loss trigger engine (#4802).

A character who carries a vulnerability condition (Lycan blood, a curse) is subject to the
``ControlLossTrigger`` rows hung on it. Three callers fire them: the moon sweep
(``world.species.moon_sensitivity``), the damage service (a wound crossing a threshold) and
the condition service (a vulnerability entering a stage). Each fired trigger rolls its
check, looks the outcome up in its bands and applies the band: an engagement shift, a
condition (Berserk), a forced battle form. Every number lives on the rows.

``has_compulsion`` and ``active_compulsion`` answer the other half: is the character
currently compelled, and by what.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import contextvars
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.message_text import as_written
from world.checks.services import (
    DifficultyTables,
    collect_check_modifiers,
    difficulty_points,
    difficulty_step_points,
    load_difficulty_tables,
)
from world.checks.types import ModifierBreakdown
from world.conditions.constants import BreakFreeMode, CompulsionWant, ControlLossFiresOn
from world.conditions.types import (
    CompulsionActionCost,
    CompulsionOption,
    CompulsionSummary,
    ControlLossOutcome,
    ForcedBurnBand,
)
from world.scenes.level_services import level_of

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.display import CheckCard
    from world.checks.types import CheckResult
    from world.combat.models import CombatEncounter
    from world.conditions.models import (
        Compulsion,
        CompulsionForbiddenAction,
        ConditionInstance,
        ConditionStage,
        ControlLossBand,
        ControlLossTrigger,
    )
    from world.covenants.perks.context import SituationContext
    from world.scenes.models import Scene


@dataclass(frozen=True)
class _HeldRoundLine:
    """A trigger's round line waiting for the narration of the action that set it off."""

    encounter: CombatEncounter
    character: ObjectDB
    line: str
    result: CheckResult


#: The trigger lines a resolving action has set off, held until that action's own
#: narration is out (cause before effect); None when no action is holding them.
_HELD_ROUND_LINES: contextvars.ContextVar[list[_HeldRoundLine] | None] = contextvars.ContextVar(
    "held_round_lines", default=None
)


@contextmanager
def trigger_lines_after_action() -> Iterator[None]:
    """Hold the round lines of triggers fired inside one action, then send them after it.

    Round resolution wraps each fighter's slot in this, so a wound trigger set off by a
    swing lands after the swing's own line, whichever damage path rolled it. Inside an
    outer hold it adds nothing: the outer one sends them. A slot that raises sends
    nothing, since the round rolls back with it.
    """
    if _HELD_ROUND_LINES.get() is not None:
        yield
        return
    held: list[_HeldRoundLine] = []
    token = _HELD_ROUND_LINES.set(held)
    try:
        yield
    finally:
        _HELD_ROUND_LINES.reset(token)
    for entry in held:
        _send_round_line(entry.encounter, entry.character, entry.line, entry.result)


def active_compulsion(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the cron and combat hold characters
    active_instances: Sequence[ConditionInstance] | None = None,
) -> tuple[Compulsion, ConditionInstance] | None:
    """The attack compulsion currently driving *character*: highest severity, ties by pk.

    Reads the condition handler's cached active list, then one query for the compulsion
    rows of those conditions. A caller that already holds the character's active
    instances (the encounter read preloads them) passes them as ``active_instances``.
    Only a compulsion that wants her to attack counts: the round lock charges a declaration
    against it, and a compulsion that wants a resonance worked into her magic is not one
    (#5347), so a heal is never charged because that one is the stronger.
    """
    return _active_of_want(character, active_instances, CompulsionWant.ATTACK_OPPONENT)


def active_resonance_compulsion(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a cast holds the caster's character
    active_instances: Sequence[ConditionInstance] | None = None,
) -> tuple[Compulsion, ConditionInstance] | None:
    """The compulsion that wants a resonance worked into her magic: highest severity first.

    The twin of ``active_compulsion`` for ``CompulsionWant.WORK_RESONANCE`` rows (#5347).
    The cast reads it to force part of her burn when she fails to resist.
    """
    return _active_of_want(character, active_instances, CompulsionWant.WORK_RESONANCE)


def _active_of_want(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the cron and combat hold characters
    active_instances: Sequence[ConditionInstance] | None,
    wants: str,
) -> tuple[Compulsion, ConditionInstance] | None:
    """The strongest compulsion of one want that is active on *character*."""
    if active_instances is None:
        active_instances = character.conditions.active()
    if not active_instances:
        return None
    return _strongest(active_instances, _compulsions_by_condition(active_instances, wants))


def active_compulsions_for(
    characters: Sequence[ObjectDB],
) -> dict[int, tuple[Compulsion, ConditionInstance]]:
    """``active_compulsion`` for many characters, keyed by character pk, in one query.

    Each character's active instances come from its condition handler's cache; the
    compulsion rows of every carried condition are read together. A character with no
    compulsion is left out.
    """
    instances_by_character = {
        character.pk: character.conditions.active() for character in characters
    }
    every = [inst for insts in instances_by_character.values() for inst in insts]
    if not every:
        return {}
    by_condition = _compulsions_by_condition(every, CompulsionWant.ATTACK_OPPONENT)
    found = {}
    for pk, instances in instances_by_character.items():
        best = _strongest(instances, by_condition)
        if best is not None:
            found[pk] = best
    return found


def _compulsions_by_condition(
    instances: Sequence[ConditionInstance],
    wants: str,
) -> dict[int, Compulsion]:
    """The ``wants`` compulsion rows of the instances' conditions, by condition id (one query)."""
    from world.conditions.models import Compulsion  # noqa: PLC0415

    return {
        compulsion.condition_id: compulsion
        for compulsion in Compulsion.objects.filter(
            condition_id__in={inst.condition_id for inst in instances}, wants=wants
        ).select_related("condition", "check_type")
    }


def _strongest(
    instances: Sequence[ConditionInstance],
    by_condition: dict[int, Compulsion],
) -> tuple[Compulsion, ConditionInstance] | None:
    """The compelling instance with the highest severity; ties go to the lowest pk."""
    best: tuple[Compulsion, ConditionInstance] | None = None
    for instance in instances:
        compulsion = by_condition.get(instance.condition_id)
        if compulsion is None:
            continue
        if best is None or (instance.severity, -instance.pk) > (best[1].severity, -best[1].pk):
            best = (compulsion, instance)
    return best


def forbidden_rows_for(
    compulsions: Sequence[Compulsion],
) -> dict[int, dict[str, CompulsionForbiddenAction]]:
    """Each compulsion's forbidden rows by action, keyed by compulsion pk (one query)."""
    from world.conditions.models import CompulsionForbiddenAction  # noqa: PLC0415

    rows: dict[int, dict[str, CompulsionForbiddenAction]] = {c.pk: {} for c in compulsions}
    for row in CompulsionForbiddenAction.objects.filter(compulsion_id__in=list(rows)).order_by(
        "pk"
    ):
        rows[row.compulsion_id].setdefault(row.action, row)
    return rows


def forbidden_row(compulsion: Compulsion, forbidden: str) -> CompulsionForbiddenAction | None:
    """The compulsion's row naming *forbidden*, or None when it does not forbid it."""
    return compulsion.forbidden.filter(action=forbidden).order_by("pk").first()


def compulsion_difficulty(
    compulsion: Compulsion,
    instance: ConditionInstance,
    forbidden: str | None,
    *,
    row: CompulsionForbiddenAction | None = None,
    tables: DifficultyTables | None = None,
) -> int:
    """The resist roll's difficulty: base, plus per severity, plus a forbidden extra.

    ``forbidden`` is a ``CompulsionForbidden`` value; it adds that action's
    ``extra_difficulty`` only when the compulsion names it. A caller that already
    fetched the row passes it as ``row`` and no query is made. A caller costing many
    actions passes one ``tables`` (``load_difficulty_tables``) so the ladder rows load once.
    """
    if row is None and forbidden is not None:
        row = forbidden_row(compulsion, forbidden)
    return (
        difficulty_points(compulsion.base_difficulty_level, tables)
        + _forbidden_extra_points(compulsion, row, tables)
        + _step_points(
            compulsion.difficulty_per_severity_tenths * instance.severity, compulsion, tables
        )
    )


def _step_points(
    tenths: int, compulsion: Compulsion, tables: DifficultyTables | None = None
) -> int:
    """A compulsion's tenths of a level as points at its base difficulty's level (#5093)."""
    return difficulty_step_points(tenths, compulsion.base_difficulty_level, tables)


def _forbidden_extra_points(
    compulsion: Compulsion,
    row: CompulsionForbiddenAction | None,
    tables: DifficultyTables | None = None,
) -> int:
    """What a forbidden-action row adds to the resist difficulty, in points."""
    if row is None:
        return 0
    return _step_points(row.extra_difficulty_tenths, compulsion, tables)


def compulsion_check_cards(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the roller's own character
    compulsion: Compulsion,
    difficulties: Sequence[int],
    *,
    breakdown: ModifierBreakdown | None = None,
    situation: SituationContext | None = None,
) -> dict[int, CheckCard]:
    """The card for *character*'s resist roll at each difficulty in points, the roller read
    once however many difficulties there are.

    A caller that already gathered the roller's ``breakdown`` or read the ``situation``
    (``struggle_situation``) passes it.
    """
    from world.checks.display import describe_checks  # noqa: PLC0415
    from world.conditions.services import struggle_situation  # noqa: PLC0415

    distinct = list(dict.fromkeys(difficulties))
    if not distinct:
        return {}
    # The resist roll (``world.combat.compulsion._resist``) passes this same situation.
    cards = describe_checks(
        character,
        compulsion.check_type,
        distinct,
        breakdown=breakdown,
        situation_ctx=situation if situation is not None else struggle_situation(character),
    )
    return dict(zip(distinct, cards, strict=True))


def compulsion_summary_for(  # noqa: PLR0913 - the compulsion read and its card fields, keyword past options
    character: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the forms and combat reads hold characters
    options: Sequence[CompulsionOption],
    active_instances: Sequence[ConditionInstance] | None = None,
    attack_target_name: str | None = None,
    *,
    found: tuple[Compulsion, ConditionInstance] | None = None,
    resonance_name: str | None = None,
) -> CompulsionSummary | None:
    """The character's compulsion and what each of *options* costs under it.

    The compulsion and its forbidden rows are read once; each option's cost is derived
    from them, and each carries the card for its resist roll, built from the one set of
    modifiers gathered for the character. A caller that already found the compulsion
    (``active_compulsion``) passes it as ``found`` and it is not looked up again.
    ``resonance_name`` is the resonance a resonance compulsion presses, when the caller knows it.
    """
    if character is None:
        return None
    if found is None:
        found = active_compulsion(character, active_instances)
    if found is None:
        return None
    compulsion, instance = found
    rows = {row.action: row for row in compulsion.forbidden.all()}
    tables = load_difficulty_tables() if options else None
    breakdown = _roller_breakdown(character, compulsion, active_instances) if options else None
    from world.conditions.services import struggle_situation  # noqa: PLC0415

    # The resist cards and the Break Free card are all read in this one situation.
    situation = struggle_situation(character) if options else None
    priced = []
    for option in options:
        row = rows.get(option.forbidden_key) if option.forbidden_key is not None else None
        difficulty = compulsion_difficulty(compulsion, instance, None, row=row, tables=tables)
        priced.append((option, row is not None, difficulty))
    # One card per distinct difficulty: options that cost the same share it.
    cards = compulsion_check_cards(
        character,
        compulsion,
        [difficulty for _option, _forbidden, difficulty in priced],
        breakdown=breakdown,
        situation=situation,
    )
    against = [
        CompulsionActionCost(
            action_key=option.action_key,
            label=option.label,
            check_card=cards[difficulty],
            forbidden=forbidden,
        )
        for option, forbidden, difficulty in priced
    ]
    return CompulsionSummary(
        condition_name=compulsion.condition.name,
        wants_label=compulsion.get_wants_display(),
        check_name=compulsion.check_type.name,
        attack_target_name=attack_target_name,
        against=against,
        wants=compulsion.wants,
        forced_burn_bands=_forced_burn_bands(compulsion),
        resonance_name=resonance_name,
        **_break_free_fields(instance, situation, active_instances),
    )


def _roller_breakdown(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the roller's own character
    compulsion: Compulsion,
    active_instances: Sequence[ConditionInstance] | None = None,
) -> ModifierBreakdown:
    """The modifiers *character* brings to the compulsion's resist check, gathered once."""
    sheet = character.character_sheet
    if sheet is None:
        return ModifierBreakdown()
    return collect_check_modifiers(sheet, compulsion.check_type, active_conditions=active_instances)


def pressed_resonance_name(
    compulsion: Compulsion,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the forms and combat reads hold characters
    scene: Scene | None,
) -> str | None:
    """The resonance a resonance compulsion presses: its own, else the one laid in the scene."""
    if compulsion.wants != CompulsionWant.WORK_RESONANCE:
        return None
    from world.magic.services.forced_burn import compelled_resonance  # noqa: PLC0415

    sheet = character.character_sheet
    resonance = compelled_resonance(compulsion.resonance, sheet, scene)
    return resonance.name if resonance is not None else None


def _break_free_fields(
    instance: ConditionInstance,
    situation: SituationContext | None = None,
    active_instances: Sequence[ConditionInstance] | None = None,
) -> dict[str, str | CheckCard | None]:
    """How the bearer shakes the condition off, as the Break Free action rolls it.

    ``situation`` is ``struggle_situation`` for the bearer when the caller already read it,
    and ``active_instances`` the bearer's active conditions.
    """
    from world.checks.display import describe_check  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        break_free_check_type,
        break_free_difficulty,
        is_place_condition,
        loss_of_self_terms,
        rally_bonus_contributions,
        struggle_situation,
    )

    template = instance.condition
    mode = str(template.break_free_mode)
    check_type = break_free_check_type(template)
    if mode == BreakFreeMode.NONE or check_type is None:
        return {"break_free_mode": mode}
    # A place condition's Break Free rolls the place's resist check and spends no rally.
    bonus = instance.pending_rally_bonus
    if bonus > 0 and is_place_condition(template.pk):
        bonus = 0
    return {
        "break_free_mode": mode,
        "break_free_check_name": check_type.name,
        "break_free_card": describe_check(
            instance.target,
            check_type,
            break_free_difficulty(instance, check_type),
            extra_traits=loss_of_self_terms(template),
            extra_contributions=rally_bonus_contributions(bonus),
            active_conditions=active_instances,
            # Break Free (``attempt_break_free``) rolls in this same situation.
            situation_ctx=(
                situation if situation is not None else struggle_situation(instance.target)
            ),
        ),
    }


def _forced_burn_bands(compulsion: Compulsion) -> list[ForcedBurnBand]:
    """The outcomes that force part of her burn reach into a cast, the mildest miss first."""
    from world.conditions.models import ConditionStruggleBand  # noqa: PLC0415

    bands = ConditionStruggleBand.objects.filter(
        condition_id=compulsion.condition_id, forced_burn_percent__gt=0
    ).select_related("outcome")
    return [
        ForcedBurnBand(outcome_name=band.outcome.name, forced_burn_percent=band.forced_burn_percent)
        for band in sorted(bands, key=lambda b: -b.outcome.success_level)
    ]


def has_compulsion(character: ObjectDB) -> bool:  # noqa: OBJECTDB_PARAM
    """Whether *character* is currently compelled to attack by a condition.

    Only an attack Compulsion counts (``active_compulsion``). A Compulsion that wants a
    resonance worked into her magic is read by ``active_resonance_compulsion`` and does not
    count here (#5347).
    """
    return active_compulsion(character) is not None


def fire_control_loss_triggers(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the moon sweep and damage hold characters
    fires_on: str,
    *,
    moon_pull: int = 0,
    stage: ConditionStage | None = None,
) -> list[ControlLossOutcome]:
    """Fire every trigger of *fires_on* hung on a condition *character* carries.

    ``moon_pull`` gates a moon trigger (its ``min_moon_pull``); ``stage`` selects the
    CONDITION_STAGE triggers for that stage. A trigger that is exempt for the character's
    level rolls nothing and is left out of the result.
    """
    from world.conditions.models import ControlLossTrigger  # noqa: PLC0415

    sheet = _roller_sheet(character)
    if sheet is None:
        return []
    carried = _carried_vulnerabilities(character)
    if not carried:
        return []
    triggers = ControlLossTrigger.objects.filter(
        vulnerability_id__in=carried, fires_on=fires_on
    ).select_related("check_type", "relief_gift")
    if stage is not None:
        triggers = triggers.filter(stage=stage)
    outcomes: list[ControlLossOutcome] = []
    for trigger in triggers:
        outcome = _fire(character, sheet, trigger, moon_pull=moon_pull)
        if outcome is not None:
            outcomes.append(outcome)
    return outcomes


def fire_wound_triggers(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - damage holds characters
    *,
    health_before: int,
    health_after: int,
    max_health: int,
) -> list[ControlLossOutcome]:
    """Fire each WOUND_THRESHOLD trigger whose threshold this hit crossed downward.

    A threshold of N percent is crossed when ``health_before >= N% of max_health >
    health_after``. Nothing is stored between hits: each downward crossing fires. A
    character who cannot act (``can_act``) rolls nothing; the damage service already
    leaves out a killing hit. A hit into the knockout band rolls while the character can
    still act: the knockout check for that hit is rolled afterwards by its caller.
    """
    if max_health <= 0 or health_after >= health_before:
        return []
    from world.conditions.models import ControlLossTrigger  # noqa: PLC0415
    from world.vitals.services import can_act  # noqa: PLC0415

    sheet = _roller_sheet(character)
    if sheet is None:
        return []
    carried = _carried_vulnerabilities(character)
    if not carried or not can_act(sheet):
        return []
    outcomes: list[ControlLossOutcome] = []
    for trigger in ControlLossTrigger.objects.filter(
        vulnerability_id__in=carried, fires_on=ControlLossFiresOn.WOUND_THRESHOLD
    ).select_related("check_type", "relief_gift"):
        line = trigger.health_below_percent * max_health
        if health_before * 100 >= line > health_after * 100:
            outcome = _fire(character, sheet, trigger)
            if outcome is not None:
                outcomes.append(outcome)
    return outcomes


def fire_stage_triggers(instance: ConditionInstance) -> list[ControlLossOutcome]:
    """Fire the CONDITION_STAGE triggers of *instance*'s condition for the stage it is in."""
    if instance.current_stage_id is None:
        return []
    return fire_control_loss_triggers(
        instance.target,
        ControlLossFiresOn.CONDITION_STAGE,
        stage=instance.current_stage,
    )


def _carried_vulnerabilities(character: ObjectDB) -> set[int]:  # noqa: OBJECTDB_PARAM
    """The condition ids *character* carries, or none when a compulsion already drives them.

    Every trigger path (moon, wound, stage) skips a character who is already compelled
    (ruled 2026-10-31): a raging character does not re-roll on each crossing, and the
    compulsion they are under runs its course.
    """
    instances = character.conditions.active()
    if not instances or active_compulsion(character, instances) is not None:
        return set()
    return {inst.condition_id for inst in instances}


def display_name_of(character: ObjectDB) -> str:  # noqa: OBJECTDB_PARAM
    """The persona name others know *character* by; the key when there is no sheet."""
    from world.scenes.services import persona_names_for_sheets  # noqa: PLC0415

    sheet = character.character_sheet
    if sheet is None:
        return character.key
    return persona_names_for_sheets([sheet.pk]).get(sheet.pk, character.key)


def condition_source_name(instance: ConditionInstance) -> str | None:
    """The name players read for a condition's source, or None for no source (#5403).

    The face recorded when it was laid. A row with none (an older row, a source with no
    sheet) reads the face worn now, or the object's key.
    """
    if instance.source_persona_id is not None:
        return instance.source_persona.name
    source = instance.source_character
    return None if source is None else display_name_of(source)


def _roller_sheet(character: ObjectDB) -> CharacterSheet | None:  # noqa: OBJECTDB_PARAM
    """The sheet of a character who rolls: a player character only (NPCs are targets)."""
    from typeclasses.characters import Character  # noqa: PLC0415
    from world.roster.services.activity import is_player_character  # noqa: PLC0415

    if not isinstance(character, Character):
        return None
    sheet = character.character_sheet
    if sheet is None or not is_player_character(sheet):
        return None
    return sheet


def _fire(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    sheet: CharacterSheet,
    trigger: ControlLossTrigger,
    *,
    moon_pull: int = 0,
) -> ControlLossOutcome | None:
    """Roll one trigger and apply its band. None when the trigger does not roll."""
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415

    if trigger.fires_on == ControlLossFiresOn.MOON_PULL and (
        moon_pull <= 0 or moon_pull < (trigger.min_moon_pull or 0)
    ):
        return None
    level = sheet.current_level
    if (
        trigger.exempt_from_level is not None
        and level >= trigger.exempt_from_level
        and not _is_impaired(sheet, trigger)
    ):
        return None
    difficulty = _difficulty(sheet, trigger, moon_pull=moon_pull, level=level)
    result = perform_check_with_modifiers(
        character,
        trigger.check_type,
        target_difficulty=difficulty,
        extra_traits=_skill_terms(trigger),
    )
    band = _band_for(trigger, result)
    applied = _apply_band(character, sheet, band) if band is not None else None
    outcome = ControlLossOutcome(trigger=trigger, check_result=result, band=band, applied=applied)
    if band is not None and (applied is not None or band.control_change or band.intensity):
        _announce(character, outcome, band)
    return outcome


def _difficulty(
    sheet: CharacterSheet, trigger: ControlLossTrigger, *, moon_pull: int, level: int
) -> int:
    """base + per-pull * pull - per-level * level - thread relief, floored at 0."""
    anchor = trigger.base_difficulty_level
    total = (
        difficulty_points(anchor)
        + difficulty_step_points((trigger.difficulty_per_pull_tenths or 0) * moon_pull, anchor)
        - difficulty_step_points(trigger.relief_per_level_tenths * level, anchor)
        - _thread_relief(sheet, trigger)
    )
    return max(0, total)


def _thread_relief(sheet: CharacterSheet, trigger: ControlLossTrigger) -> int:
    """Relief from the character's thread on the trigger's relief gift, capped."""
    from world.magic.models import Thread  # noqa: PLC0415

    if trigger.relief_gift_id is None or not trigger.relief_per_thread_level_tenths:
        return 0
    thread = (
        Thread.objects.filter(
            owner=sheet, target_gift_id=trigger.relief_gift_id, retired_at__isnull=True
        )
        .order_by("pk")
        .first()
    )
    if thread is None:
        return 0
    anchor = trigger.base_difficulty_level
    relief = difficulty_step_points(thread.level * trigger.relief_per_thread_level_tenths, anchor)
    if trigger.relief_cap_tenths is None:
        return relief
    return min(difficulty_step_points(trigger.relief_cap_tenths, anchor), relief)


def _is_impaired(sheet: CharacterSheet, trigger: ControlLossTrigger) -> bool:
    """Condition-driven willpower at or below ``-impaired_willpower_drop`` (ruled 2026-07-31)."""
    from world.conditions.services import get_condition_modifier_total  # noqa: PLC0415
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415
    from world.traits.constants import PrimaryStat, TraitType  # noqa: PLC0415

    if not trigger.impaired_willpower_drop:
        return False
    target = (
        ModifierTarget.objects.filter(
            target_trait__name=PrimaryStat.WILLPOWER, target_trait__trait_type=TraitType.STAT
        )
        .order_by("pk")
        .first()
    )
    if target is None:
        return False
    return get_condition_modifier_total(sheet, target) <= -trigger.impaired_willpower_drop


def _skill_terms(trigger: ControlLossTrigger) -> tuple:
    """Magic skills staff mapped to the moon-control activity ride the moon's roll.

    Moon-only today: ``MagicActivity.MOON_CONTROL`` is the one activity slot that maps to a
    trigger kind, so wound and stage triggers carry no skill terms.
    """
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415

    if trigger.fires_on != ControlLossFiresOn.MOON_PULL:
        return ()
    return tuple(activity_skill_terms(MagicActivity.MOON_CONTROL))


def _band_for(trigger: ControlLossTrigger, result: CheckResult) -> ControlLossBand | None:
    """The trigger's band for the roll's outcome, if staff authored one."""
    if result.outcome is None:
        return None
    bands = trigger.bands.filter(outcome_id=result.outcome.pk)
    return bands.select_related("applies").order_by("pk").first()


def _apply_band(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    sheet: CharacterSheet,
    band: ControlLossBand,
) -> ConditionInstance | None:
    """Apply a band: engagement shift, forced form, then the condition it names."""
    from world.conditions.services import apply_condition  # noqa: PLC0415

    if band.intensity or band.control_change:
        _shift_engagement_of(character, band)
    if band.forces_form:
        _force_battle_form_shift(character, sheet)
    if band.applies is None:
        return None
    return apply_condition(
        character,
        band.applies,
        severity=band.severity,
        duration_rounds=band.duration_rounds,
        source_character=character,
        modifier_level=level_of(character),
    ).instance


def _shift_engagement_of(character: ObjectDB, band: ControlLossBand) -> None:  # noqa: OBJECTDB_PARAM
    """Land the band's intensity and control on the character's engagement, if any."""
    from world.magic.services.fury import engagement_of, shift_engagement  # noqa: PLC0415

    engagement = engagement_of(character)
    if engagement is None:
        return
    shift_engagement(
        engagement, intensity=band.intensity, control=band.control_change, surrendered=0
    )


def _announce(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    outcome: ControlLossOutcome,
    band: ControlLossBand,
) -> None:
    """Tell the character and the room a roll moved their control or applied a condition.

    The line reads cause, roll, then onset, every part from rows: "Garrick falls below
    50% health. Garrick fights to keep control. [Hold the rage · Hard (-1)] Garrick:
    Failure. Garrick loses control: Berserk, severity 3, for 3 rounds · Control -6 ·
    Intensity +4." The roll part is ``result_text`` of the roll.

    The room hears the persona name the rest of combat uses, never the character key.
    Inside a combat round (the character's encounter is RESOLVING: a wound from a swing,
    a stage reached by the round tick) the line goes out as one of the round's narration
    rows, so it persists in the scene log and keeps its place among the round's lines;
    the character reads the same row, and the roll is recorded against it. Outside a round
    the lines go out once the surrounding transaction commits (a hit that rolls back tells
    nobody about a roll that never happened), through ``tell_roll_outside_round``.
    """
    from django.db import transaction  # noqa: PLC0415

    from world.checks.text import result_text  # noqa: PLC0415

    trigger, applied, result = outcome.trigger, outcome.applied, outcome.check_result
    onset = _onset_summary(band, applied)
    name = display_name_of(character)
    seen = " ".join(
        part
        for part in (
            _cause(trigger, name, own=False),
            f"{name} fights to keep control. {result_text(result, who=name)}",
            f"{name} loses control: {onset}" if applied is not None else onset,
        )
        if part
    )
    encounter = _resolving_encounter_of(character)
    if encounter is not None:
        _narrate_in_round(encounter, character, seen, result)
        return
    own = " ".join(
        part
        for part in (
            _cause(trigger, name, own=True),
            f"You fight to keep control. {result_text(result, who='You')}",
            f"You lose control: {onset}" if applied is not None else onset,
        )
        if part
    )
    transaction.on_commit(
        lambda: tell_roll_outside_round(character, result, seen=seen, own=own, color="|r")
    )


def tell_roll_outside_round(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the roller's own character
    result: CheckResult,
    *,
    seen: str,
    own: str | None = None,
    color: str = "",
) -> None:
    """Tell the room, and the roller, a roll made outside a combat round.

    ``seen`` is the line the room reads (the persona name, never "you"); ``own`` is the
    roller's own wording, or None when the roller is told nothing here. ``color`` is a
    telnet colour code each text is wrapped in.

    Where the room has an active scene the roll is one OUTCOME interaction in it (the web
    feed), recorded with its result through ``roll_recorder``, and the non-web sessions of
    everyone in the room are sent their text. With no scene the room hears ``seen`` as a
    plain message and the roller hears ``own``.
    """
    from actions.definitions.scene_checks import roll_recorder  # noqa: PLC0415
    from world.magic.services.kindling_moments import kindle_room_roll  # noqa: PLC0415
    from world.scenes.constants import InteractionMode  # noqa: PLC0415
    from world.scenes.interaction_services import (  # noqa: PLC0415
        get_active_scene,
        non_web_sessions,
        record_interaction,
    )

    def colored(text: str) -> str:
        return f"{color}{text}|n" if color else text

    room = character.location
    sheet = character.character_sheet
    scene = get_active_scene(room)
    if room is None or sheet is None or scene is None:
        if room is not None:
            room.msg_contents(as_written(colored(seen)), exclude=[character])
        if own is not None:
            character.msg(colored(own))
        return
    interaction = record_interaction(
        character=character,
        content=seen,
        mode=InteractionMode.OUTCOME,
        scene=scene,
        on_created=roll_recorder(sheet, result),
    )
    # No row in an active scene: it is ephemeral, and the room still saw the roll.
    if interaction is None:
        kindle_room_roll(room, result)
    for obj in room.contents:
        text = own if obj.pk == character.pk else seen
        sessions = non_web_sessions(obj)
        if text is not None and sessions:
            obj.msg(colored(text), session=sessions)


def _cause(trigger: ControlLossTrigger, name: str, *, own: bool) -> str:
    """What set the character off, from the trigger's kind and its own column.

    Empty when the kind's column is unset, so no part of the line is guessed.
    """
    if trigger.fires_on == ControlLossFiresOn.WOUND_THRESHOLD:
        if trigger.health_below_percent is None:
            return ""
        who = "You fall" if own else f"{name} falls"
        return f"{who} below {trigger.health_below_percent}% health."
    if trigger.fires_on == ControlLossFiresOn.CONDITION_STAGE:
        if trigger.stage is None:
            return ""
        return f"{trigger.stage.condition.name} reaches {trigger.stage.name}."
    if trigger.fires_on == ControlLossFiresOn.MOON_PULL:
        return f"The moon pulls at {'you' if own else name}."
    return ""


def _onset_summary(band: ControlLossBand, applied: ConditionInstance | None) -> str:
    """The band's onset as told: the condition it applied, then its control and intensity.

    "Berserk, severity 3, for 3 rounds · Control -6 · Intensity +4." A part whose band
    value is zero is left out; empty when nothing is left.
    """
    parts: list[str] = []
    if applied is not None:
        condition = [applied.condition.name]
        if band.severity:
            condition.append(f"severity {band.severity}")
        if band.duration_rounds:
            rounds = "round" if band.duration_rounds == 1 else "rounds"
            condition.append(f"for {band.duration_rounds} {rounds}")
        parts.append(", ".join(condition))
    if band.control_change:
        parts.append(f"Control {band.control_change:+d}")
    if band.intensity:
        parts.append(f"Intensity +{band.intensity}")
    return " · ".join(parts) + "." if parts else ""


def _resolving_encounter_of(character: ObjectDB) -> CombatEncounter | None:  # noqa: OBJECTDB_PARAM
    """The encounter *character* sits in whose round is resolving now, if any."""
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    sheet = character.character_sheet
    if sheet is None:
        return None
    seat = (
        CombatParticipant.objects.filter(
            character_sheet=sheet,
            encounter__status=RoundStatus.RESOLVING,
        )
        .select_related("encounter")
        .order_by("pk")
        .first()
    )
    return seat.encounter if seat is not None else None


def _narrate_in_round(
    encounter: CombatEncounter,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    line: str,
    result: CheckResult,
) -> None:
    """Send a trigger line as a round narration row, the seam the compulsion lines use.

    Inside an action's hold (``trigger_lines_after_action``) the row waits for the
    action's own narration. With no room the row is still kept in the scene log and the
    character is told directly. The roll in ``result`` is recorded against the row.
    """
    held = _HELD_ROUND_LINES.get()
    if held is not None:
        held.append(
            _HeldRoundLine(encounter=encounter, character=character, line=line, result=result)
        )
        return
    _send_round_line(encounter, character, line, result)


def _send_round_line(
    encounter: CombatEncounter,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    line: str,
    result: CheckResult,
) -> None:
    """Persist and push one trigger round line now, recording its roll against the row."""
    from world.combat.interaction_services import (  # noqa: PLC0415
        broadcast_action_outcome,
        combat_roll_recorder,
    )

    sheet = character.character_sheet
    broadcast_action_outcome(
        encounter=encounter,
        narration=line,
        target_personas=[],
        on_created=combat_roll_recorder(sheet, result) if sheet is not None else None,
    )
    if encounter.room is None:
        character.msg(line)


def _force_battle_form_shift(character: ObjectDB, sheet: CharacterSheet) -> None:  # noqa: OBJECTDB_PARAM
    """Shift into the battle form via the built involuntary seam, moon-scaled.

    Moon-only today: the battle form is the lycan's, provisioned by ``moon_provisioning``,
    and ``ControlLossBand.clean`` allows ``forces_form`` on a moon-pull trigger only.

    Skips silently when an alternate self is already active (a voluntary shift preempts the
    forced one: the rage takes over the shape they already wear). A missing battle form is
    provisioned first.
    """
    from world.forms.constants import TransformationCause  # noqa: PLC0415
    from world.forms.models import ActiveAlternateSelf, AlternateSelf  # noqa: PLC0415
    from world.forms.services.transformation import trigger_transformation  # noqa: PLC0415
    from world.species.moon_provisioning import ensure_lycan_battle_form  # noqa: PLC0415
    from world.species.moon_pull import moon_clarity_instance_value  # noqa: PLC0415

    if ActiveAlternateSelf.objects.filter(character=sheet).exists():
        return
    alt = (
        AlternateSelf.objects.filter(character=sheet, combat_profile__isnull=False)
        .order_by("pk")
        .first()
    )
    if alt is None:
        alt = ensure_lycan_battle_form(sheet)
    clarity = moon_clarity_instance_value(character, character.location)
    trigger_transformation(sheet, alt, cause=TransformationCause.MOON, instance_value=clarity)
