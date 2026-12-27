"""Where a character stands against a place that tests their casts (#3771).

A pairing (``AffinityInteraction``) names a staged place condition and the Fortified condition
earned against it. This module is the only writer of a character's stage against a place: it
lays and clears the conditions, rolls the resist, and moves a character one level toward
Fortified or one stage worse. A running scene remembers the stage (``SceneConditionStage``). With
no scene running, and in a large battle, the live condition alone holds it until the character
leaves, and nobody can earn Fortified. No affinity or condition is named here.
"""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, cast

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction

from actions.constants import ActionCategory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import BOTCH_SUCCESS_LEVEL_MAX, CRITICAL_SUCCESS_TIER_MIN_LEVEL
from world.checks.services import difficulty_points, perform_check_with_modifiers
from world.conditions.constants import BreakFreeOutcome
from world.conditions.services import (
    advance_condition_severity,
    apply_condition,
    decay_condition_severity,
    get_condition_instance,
    remove_condition,
)
from world.fatigue.constants import EffortLevel
from world.fatigue.services import apply_fatigue, get_fatigue_penalty
from world.magic.constants import (
    PLACE_FIRST_STAGE_SEVERITY,
    PLACE_LINE_BAD_TONE,
    PLACE_LINE_FEED_KIND,
    PLACE_LINE_GOOD_TONE,
    PLACE_SECOND_STAGE_SEVERITY,
    AffinityInteractionKind,
    PlaceCardStyle,
    PlaceRollScope,
    PlaceStage,
    ResistResult,
)
from world.magic.models import AffinityInteraction, SceneConditionStage
from world.magic.services.acting_aura import acting_aura
from world.magic.services.resonance_charge import place_charge_step, place_resonance
from world.magic.services.resonance_checks import affinity_skill_terms
from world.magic.services.resonance_environment import (
    get_resonance_environment_config,
    hold_until_she_leaves,
)
from world.magic.types.place_conditions import PlaceLine, PlaceResist, PlaceTest
from world.scenes.interaction_services import get_active_scene, invalidate_active_scene_cache

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from datetime import datetime

    from evennia.objects.models import ObjectDB

    from world.checks.types import CheckResult, ExtraTraitTerm
    from world.conditions.models import ConditionInstance, ConditionTemplate
    from world.magic.models import ResonanceChargeStep
    from world.magic.services.forced_burn import ForcedBurn
    from world.magic.types.techniques import TechniqueUseResult
    from world.scenes.models import Scene

_UNCHANGED_LINE = "{condition} is unchanged."
_NO_PENALTY_LINE = "This cast has no penalty."
_NOTHING_ADDED_LINE = "Nothing is added to this cast."
_FORTIFIED_LINE = "You are Fortified against {condition} for the rest of the scene."
_WORSE_ADDS_LINE = "The Abyss is seeping into your magic. Persist at your peril."
_WORSE_HARMS_LINE = "The Abyss has begun to devour your magic. Persist at your peril."
# A pull that rides a cast of another affinity, or no cast, weakens nothing.
_LATER_ADDS_LINE = "From now on a failed resist adds the Abyss."
_LATER_HARMS_LINE = "From now on a failed resist harms you."
_HARM_LINE = "The Abyssal resonance here has attempted to devour you: {harm} damage."
_UNCONSCIOUS_LINE = "You fall unconscious."
_HEADING_LINE = "Resist: {result}"
_FATIGUE_LINE = "Mental fatigue +{amount}."

_FAILURES = (ResistResult.FAILURE, ResistResult.CRITICAL_FAILURE)


def _sheet_of(character: ObjectDB) -> CharacterSheet | None:  # noqa: OBJECTDB_PARAM - a character
    try:
        return character.sheet_data
    except CharacterSheet.DoesNotExist:
        return None


def _running_scene(room: ObjectDB | None) -> Scene | None:  # noqa: OBJECTDB_PARAM - a room
    """The scene running in ``room``, or None. A cached scene that has finished is not one.

    "No scene" is never left cached: a place is read on arrival, which can come before a scene
    starts by a route that clears no cache.
    """
    scene = get_active_scene(room)
    if scene is None:
        if room is not None:
            invalidate_active_scene_cache(room)
        return None
    return None if scene.is_finished else scene


def _stage_of(instance: ConditionInstance) -> PlaceStage:
    """The stage a live place condition is at, from its severity."""
    if instance.severity >= PLACE_SECOND_STAGE_SEVERITY:
        return PlaceStage.SECOND
    return PlaceStage.FIRST


def _live_instance(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    condition_id: int,
) -> ConditionInstance | None:
    """The unresolved instance of one condition the character carries, from the cache."""
    return next(
        (
            instance
            for instance in character.conditions.active()
            if instance.condition_id == condition_id and instance.resolved_at is None
        ),
        None,
    )


def _laid_here(
    instance: ConditionInstance,
    room_id: int,
    scene: Scene | None,
) -> bool:
    """Whether the place at ``room_id`` laid ``instance`` during ``scene`` (None: no scene)."""
    return instance.place_room_id == room_id and instance.place_scene_id == (
        scene.pk if scene is not None else None
    )


def _wanted_stage(
    sheet: CharacterSheet,
    pairing: AffinityInteraction,
    scene: Scene | None,
) -> PlaceStage:
    """The stage the scene remembers, else the one a condition this place laid during it
    holds, else first."""
    if scene is not None:
        remembered = (
            SceneConditionStage.objects.filter(
                scene=scene,
                character_sheet=sheet,
                condition_id=pairing.place_condition_id,
            )
            .values_list("stage", flat=True)
            .first()
        )
        if remembered is not None:
            return PlaceStage(remembered)
    # A character leaving the world loses their location while this is being read.
    location = sheet.character.location
    if location is None:
        return PlaceStage.FIRST
    room_id = location.pk
    for instance in sheet.character.conditions.active():
        if not _laid_here(instance, room_id, scene) or instance.resolved_at is not None:
            continue
        if instance.condition_id == pairing.fortified_condition_id:
            return PlaceStage.FORTIFIED
        if instance.condition_id == pairing.place_condition_id:
            return _stage_of(instance)
    return PlaceStage.FIRST


def _candidates(sheet: CharacterSheet) -> list[tuple[AffinityInteraction, ResonanceChargeStep]]:
    """Each pairing that tests ``sheet``'s character where they stand, with the room's step.

    Reads no scene, so a caller learns whether it needs one at all.
    """
    pairings = AffinityInteraction.objects.place_pairings()
    if not pairings:
        return []
    if get_resonance_environment_config().resist_check_type_id is None:
        return []
    room = sheet.character.location
    if room is None:
        return []
    aura = acting_aura(sheet)
    if aura is None:
        return []
    candidates: list[tuple[AffinityInteraction, ResonanceChargeStep]] = []
    steps: dict[int, ResonanceChargeStep | None] = {}
    for pairing in sorted(pairings, key=lambda row: row.pk):
        if aura.percent_for(pairing.source_affinity) <= 0:
            continue
        affinity_id = pairing.environment_affinity_id
        if affinity_id not in steps:
            steps[affinity_id] = place_charge_step(room, pairing.environment_affinity)
        step = steps[affinity_id]
        if step is None or step.resist_difficulty_level is None:
            continue
        candidates.append((pairing, step))
    return candidates


def _tests_from(
    sheet: CharacterSheet,
    candidates: Sequence[tuple[AffinityInteraction, ResonanceChargeStep]],
    scene: Scene | None,
) -> list[PlaceTest]:
    """``candidates`` as tests, each at the stage the character stands at during ``scene``."""
    character = sheet.character
    tests: list[PlaceTest] = []
    for pairing, step in candidates:
        stage = _wanted_stage(sheet, pairing, scene)
        instance = (
            None
            if stage == PlaceStage.FORTIFIED
            else _live_instance(character, pairing.place_condition_id)
        )
        tests.append(PlaceTest(pairing=pairing, step=step, instance=instance, stage=stage))
    return tests


def _tests_for(sheet: CharacterSheet, scene: Scene | None) -> list[PlaceTest]:
    """Every pairing that tests ``sheet``'s character where they stand, during ``scene``."""
    return _tests_from(sheet, _candidates(sheet), scene)


def place_tests(character: ObjectDB) -> list[PlaceTest]:  # noqa: OBJECTDB_PARAM - a character
    """The pairings that test ``character`` where they stand, writing nothing.

    A pairing tests them when the room's charge in its place affinity reaches a step with a
    resist difficulty, staff have set the resist check, and the aura they act with holds any
    of the caster affinity.
    """
    sheet = _sheet_of(character)
    if sheet is None:
        return []
    candidates = _candidates(sheet)
    if not candidates:
        return []
    return _tests_from(sheet, candidates, _running_scene(character.location))


def place_difficulty_floor(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    condition_id: int,
) -> int | None:
    """The difficulty, in points, the place ``character`` stands in sets for one place
    condition: what a Rally against it must at least meet. None when the place does not test
    them for it.
    """
    return max(
        (
            difficulty_points(test.step.resist_difficulty_level)
            for test in place_tests(character)
            if test.pairing.place_condition_id == condition_id
        ),
        default=None,
    )


def _what_eased(
    ally_name: str,
    ally: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    place_condition: ConditionTemplate,
    reached: PlaceStage,
) -> tuple[str, str]:
    """What a one-level move reads as ``(to the helper, to the one helped)``.

    Args:
        ally_name: The name the helper reads.
        ally: Whose new stage is named.
        place_condition: The condition that moved.
        reached: The stage ``move_one_level`` returned.
    """
    if reached == PlaceStage.FORTIFIED:
        fortified = f"Fortified against {place_condition.name} for the rest of the scene."
        return f"{ally_name} is {fortified}", f"You are {fortified}"
    instance = strongest_place_instance(ally, condition_id=place_condition.pk)
    stage = instance.current_stage if instance is not None else None
    eased = f"{place_condition.name} eases"
    if stage is not None:
        eased = f"{eased} to {stage.name}"
    return f"{ally_name}'s {eased}.", f"{eased}."


def eased_lines(
    ally_name: str,
    ally: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    place_condition: ConditionTemplate,
    reached: PlaceStage,
) -> tuple[str, str]:
    """What a one-level move reads as ``(to the helper, to the one helped)``, for a Rally
    (``world.conditions.rally``) that lists it beside the other holds it eased."""
    return _what_eased(ally_name, ally, place_condition, reached)


def tell_treatment_eased(
    helper_sheet: CharacterSheet,
    patient_sheet: CharacterSheet,
    place_condition: ConditionTemplate,
    reached: PlaceStage,
    treated_with: str,
) -> None:
    """Tell both of them what a treatment that moved the patient one level eased.

    Args:
        helper_sheet: Who treated.
        patient_sheet: Who was treated.
        place_condition: The condition that moved.
        reached: The stage ``move_one_level`` returned.
        treated_with: The name of the technique or treatment the patient reads.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    helper_name = active_persona_for_sheet(helper_sheet).name
    patient = patient_sheet.character
    to_helper, to_patient = _what_eased(
        active_persona_for_sheet(patient_sheet).name, patient, place_condition, reached
    )
    tell_condition_change(
        helper_sheet.character,
        f"Your treatment succeeds. {to_helper}",
        tone=PLACE_LINE_GOOD_TONE,
    )
    tell_condition_change(
        patient,
        f"{helper_name} treats you with {treated_with}. {to_patient}",
        tone=PLACE_LINE_GOOD_TONE,
    )


def tell_treatment_failed(
    helper_sheet: CharacterSheet,
    patient_sheet: CharacterSheet,
    treated_with: str,
) -> None:
    """Tell both of them that a treatment a cast carried failed its roll.

    The sibling of ``tell_treatment_eased``, sent the same way. A helper who treats herself
    reads one line.

    Args:
        helper_sheet: Who treated.
        patient_sheet: Who was treated.
        treated_with: The name of the technique the patient reads.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    tell_condition_change(helper_sheet.character, "Your treatment fails.", tone=PLACE_LINE_BAD_TONE)
    if helper_sheet.pk == patient_sheet.pk:
        return
    helper_name = active_persona_for_sheet(helper_sheet).name
    tell_condition_change(
        patient_sheet.character,
        f"{helper_name} treats you with {treated_with}. The treatment fails.",
        tone=PLACE_LINE_BAD_TONE,
    )


def _keep_attempts(sheet: CharacterSheet, instance: ConditionInstance) -> None:
    """Keep a place condition's Break Free and Rally times with the scene that laid it, so
    coming back to the place during that scene does not reset either wait."""
    if instance.last_resist_attempt_at is None and instance.last_rally_attempt_at is None:
        return
    if instance.condition_id not in AffinityInteraction.objects.place_condition_affinities():
        return
    scene = instance.place_scene
    if scene is None or scene.is_finished:
        return
    row, _created = SceneConditionStage.objects.get_or_create(
        scene=scene,
        character_sheet=sheet,
        condition=instance.condition,
        defaults={"stage": _stage_of(instance)},
    )
    row.last_resist_attempt_at = instance.last_resist_attempt_at
    row.last_rally_attempt_at = instance.last_rally_attempt_at
    row.save(update_fields=["last_resist_attempt_at", "last_rally_attempt_at"])


def _later(first: datetime | None, second: datetime | None) -> datetime | None:
    """The later of two times, either of which may be blank."""
    return max((time for time in (first, second) if time is not None), default=None)


def _mark_laid(
    sheet: CharacterSheet,
    instance: ConditionInstance,
    scene: Scene | None,
) -> None:
    """Record that the place the character stands in laid ``instance`` during ``scene``.

    A condition coming to another scene first keeps its Break Free and Rally times with the
    scene it leaves, then takes any later time the new scene remembers, so neither wait is
    reset by going and coming back.
    """
    location = sheet.character.location
    if location is None:
        return
    room_id = location.pk
    if _laid_here(instance, room_id, scene):
        return
    fields = ["place_room", "place_scene"]
    if instance.place_scene_id != (scene.pk if scene is not None else None):
        _keep_attempts(sheet, instance)
        row = None
        if scene is not None:
            row = SceneConditionStage.objects.filter(
                scene=scene, character_sheet=sheet, condition_id=instance.condition_id
            ).first()
        if row is not None:
            instance.last_resist_attempt_at = _later(
                instance.last_resist_attempt_at, row.last_resist_attempt_at
            )
            instance.last_rally_attempt_at = _later(
                instance.last_rally_attempt_at, row.last_rally_attempt_at
            )
            fields += ["last_resist_attempt_at", "last_rally_attempt_at"]
    instance.place_room_id = room_id
    instance.place_scene = scene
    instance.save(update_fields=fields)


def _move_to_stage(instance: ConditionInstance, stage: PlaceStage) -> None:
    """Move a live place condition's severity to ``stage``. Fortified sets no severity."""
    if stage == PlaceStage.FORTIFIED:
        return
    wanted = (
        PLACE_SECOND_STAGE_SEVERITY if stage == PlaceStage.SECOND else PLACE_FIRST_STAGE_SEVERITY
    )
    if instance.severity < wanted:
        advance_condition_severity(instance, wanted - instance.severity, apply_build_rate=False)
    elif instance.severity > wanted:
        decay_condition_severity(instance, instance.severity - wanted)


def _lay(
    sheet: CharacterSheet,
    template: ConditionTemplate,
    stage: PlaceStage,
    scene: Scene | None,
) -> None:
    """Make the character carry ``template`` at ``stage``, marked as laid by the place they
    stand in and held until they leave.

    The condition's player description is sent only when they carried no instance of it.
    It is sent here, in the place's tone: the line ``apply_condition`` tells for a
    condition that lands is not sent for one a place laid (``tell_condition_landed``).
    """
    character = sheet.character
    instance = get_condition_instance(
        character, template, include_suppressed=True, include_faded=True
    )
    if instance is not None and instance.resolved_at is not None:
        remove_condition(character, template, include_suppressed=True)
        instance = None
    newly_carried = instance is None
    if instance is None:
        applied = apply_condition(
            character,
            template,
            severity=PLACE_FIRST_STAGE_SEVERITY,
            apply_build_rate=False,
            laid_by_place=True,
        )
        if not applied.success or applied.instance is None:
            return
        instance = applied.instance
    _move_to_stage(instance, stage)
    _mark_laid(sheet, instance, scene)
    hold_until_she_leaves(instance)
    if newly_carried and template.player_description:
        tone = PLACE_LINE_GOOD_TONE if stage == PlaceStage.FORTIFIED else ""
        tell_condition_change(character, template.player_description, tone=tone)


def reconcile_place_conditions(sheet: CharacterSheet, *, scene: Scene | None) -> None:
    """Make the conditions places laid on ``sheet``'s character match where they stand.

    Removes each one no current test wants, then lays or adjusts the place condition or the
    Fortified condition of each test. Writes only a difference.

    Args:
        sheet: Whose conditions to reconcile.
        scene: The scene running in their room, or None. A finished scene counts as none.
            A caller that has not read it yet uses ``reconcile_where_they_stand``.
    """
    if scene is not None and scene.is_finished:
        scene = None
    _reconcile(sheet, _candidates(sheet), scene)


def reconcile_where_they_stand(sheet: CharacterSheet) -> Scene | None:
    """``reconcile_place_conditions`` against the scene running in their room.

    The scene is read only when some pairing can test them there, so an ordinary room costs
    no scene lookup.

    Returns:
        The scene reconciled against, or None.
    """
    candidates = _candidates(sheet)
    scene = _running_scene(sheet.character.location) if candidates else None
    _reconcile(sheet, candidates, scene)
    return scene


def _reconcile(
    sheet: CharacterSheet,
    candidates: Sequence[tuple[AffinityInteraction, ResonanceChargeStep]],
    scene: Scene | None,
) -> None:
    character = sheet.character
    wanted: list[tuple[ConditionTemplate, PlaceStage]] = []
    for test in _tests_from(sheet, candidates, scene):
        template = (
            test.pairing.fortified_condition
            if test.stage == PlaceStage.FORTIFIED
            else test.pairing.place_condition
        )
        if template is not None:
            wanted.append((template, test.stage))
    wanted_ids = {template.pk for template, _stage in wanted}
    # Removals come first: a Fortified condition left over would prevent its place condition.
    unwanted = [
        instance
        for instance in character.conditions.active()
        if instance.place_room_id is not None and instance.condition_id not in wanted_ids
    ]
    if not unwanted and not wanted:
        return
    with transaction.atomic():
        for instance in unwanted:
            _keep_attempts(sheet, instance)
            remove_condition(character, instance.condition)
        for template, stage in wanted:
            _lay(sheet, template, stage, scene)


def _remember(
    sheet: CharacterSheet,
    pairing: AffinityInteraction,
    scene: Scene | None,
    stage: PlaceStage,
) -> None:
    """Keep ``stage`` for the rest of ``scene``; with no scene there is nothing to keep it."""
    if scene is None:
        return
    SceneConditionStage.objects.update_or_create(
        scene=scene,
        character_sheet=sheet,
        condition=pairing.place_condition,
        defaults={"stage": stage},
    )


def _ease(
    sheet: CharacterSheet,
    pairing: AffinityInteraction,
    instance: ConditionInstance,
    scene: Scene | None,
) -> PlaceStage | None:
    """One level toward Fortified from a live place condition, or None when it cannot move."""
    if instance.resolved_at is not None:
        return None
    if _stage_of(instance) == PlaceStage.SECOND:
        decay_condition_severity(instance, instance.severity - PLACE_FIRST_STAGE_SEVERITY)
        _remember(sheet, pairing, scene, PlaceStage.FIRST)
        return PlaceStage.FIRST
    if scene is None or pairing.fortified_condition is None:
        return None
    character = sheet.character
    # The authored interaction on the Fortified condition removes the place condition.
    applied = apply_condition(character, pairing.fortified_condition, laid_by_place=True)
    if not applied.success or applied.instance is None:
        return None
    _mark_laid(sheet, applied.instance, scene)
    hold_until_she_leaves(applied.instance)
    _remember(sheet, pairing, scene, PlaceStage.FORTIFIED)
    return PlaceStage.FORTIFIED


def _deepen(
    sheet: CharacterSheet,
    pairing: AffinityInteraction,
    instance: ConditionInstance,
    scene: Scene | None,
) -> PlaceStage | None:
    """The second stage for a live place condition, or None when it is resolved."""
    if instance.resolved_at is not None:
        return None
    if instance.severity < PLACE_SECOND_STAGE_SEVERITY:
        advance_condition_severity(
            instance, PLACE_SECOND_STAGE_SEVERITY - instance.severity, apply_build_rate=False
        )
    stage = _stage_of(instance)
    _remember(sheet, pairing, scene, stage)
    return stage


def _reconciled_instance(
    sheet: CharacterSheet,
    place_condition: ConditionTemplate,
) -> tuple[AffinityInteraction, ConditionInstance, Scene | None] | None:
    """Reconcile, then the pairing, live instance and scene for ``place_condition``."""
    character = sheet.character
    scene = reconcile_where_they_stand(sheet)
    pairing = next(
        (
            row
            for row in AffinityInteraction.objects.place_pairings()
            if row.place_condition_id == place_condition.pk
        ),
        None,
    )
    if pairing is None:
        return None
    instance = _live_instance(character, place_condition.pk)
    if instance is None:
        return None
    return pairing, instance, scene


@transaction.atomic
def move_one_level(
    sheet: CharacterSheet,
    place_condition: ConditionTemplate,
) -> PlaceStage | None:
    """Move a character one level toward Fortified against ``place_condition``.

    The second stage becomes the first. The first becomes Fortified, only while a scene runs.

    Returns:
        The stage reached, or None when nothing moved.
    """
    found = _reconciled_instance(sheet, place_condition)
    if found is None:
        return None
    pairing, instance, scene = found
    return _ease(sheet, pairing, instance, scene)


@transaction.atomic
def worsen(sheet: CharacterSheet, place_condition: ConditionTemplate) -> PlaceStage | None:
    """Put a character at the second stage of ``place_condition``.

    Returns:
        The stage they are now at, or None when they carry no such condition here.
    """
    found = _reconciled_instance(sheet, place_condition)
    if found is None:
        return None
    pairing, instance, scene = found
    return _deepen(sheet, pairing, instance, scene)


def _result_of(success_level: int) -> ResistResult:
    if success_level >= CRITICAL_SUCCESS_TIER_MIN_LEVEL:
        return ResistResult.CRITICAL_SUCCESS
    if success_level >= 0:
        return ResistResult.SUCCESS
    if success_level > BOTCH_SUCCESS_LEVEL_MAX:
        return ResistResult.FAILURE
    return ResistResult.CRITICAL_FAILURE


def _stage_name(instance: ConditionInstance) -> str:
    stage = instance.current_stage
    return stage.name if stage is not None else instance.condition.name


def _good(text: str, card_style: PlaceCardStyle = PlaceCardStyle.PLAIN) -> PlaceLine:
    return PlaceLine(text, PLACE_LINE_GOOD_TONE, card_style)


def _bad(text: str, card_style: PlaceCardStyle = PlaceCardStyle.PLAIN) -> PlaceLine:
    return PlaceLine(text, PLACE_LINE_BAD_TONE, card_style)


def _worsened_lines(resisted: PlaceResist) -> list[PlaceLine]:
    """What a roll that moved the character to a worse stage reads. It warns only of an
    effect a later failed resist here can have."""
    test = resisted.test
    changed = _bad(resisted.change_line)
    if not (test.adds_on_failure or test.harms_on_failure):
        return [changed]
    if resisted.scope == PlaceRollScope.CAST:
        return [changed, _bad(_WORSE_ADDS_LINE if test.adds_on_failure else _WORSE_HARMS_LINE)]
    if test.harms_on_failure:
        return [changed, _bad(_LATER_HARMS_LINE)]
    if resisted.scope == PlaceRollScope.OTHER_CAST:
        return [changed, _bad(_LATER_ADDS_LINE)]
    return [changed]


def _unchanged_line(resisted: PlaceResist) -> str:
    """The line naming the place condition a roll left as it was."""
    return _UNCHANGED_LINE.format(condition=resisted.test.pairing.place_condition.name)


def _outcome_lines(resisted: PlaceResist) -> list[PlaceLine]:
    """What the roll did to the stage, and what a failed second stage drew or dealt."""
    own_cast = resisted.scope == PlaceRollScope.CAST
    adds = resisted.test.pairing.kind == AffinityInteractionKind.CORRUPT
    if resisted.result == ResistResult.CRITICAL_SUCCESS:
        change = (
            _good(resisted.change_line)
            if resisted.change_line
            else PlaceLine(_unchanged_line(resisted))
        )
        return [_good(_NO_PENALTY_LINE), change] if own_cast else [change]
    if resisted.change_line:
        return _worsened_lines(resisted)
    second = resisted.stage_before == PlaceStage.SECOND
    lines = [] if second else [PlaceLine(_unchanged_line(resisted))]
    lines.extend(resisted.effect_lines)
    # A pull with no cast has nothing the Abyss could have been added to.
    rides_a_cast = resisted.scope != PlaceRollScope.PULL
    if second and adds and rides_a_cast and resisted.result == ResistResult.SUCCESS:
        lines.append(_good(_NOTHING_ADDED_LINE))
    return lines


def _heading_line(result: ResistResult) -> PlaceLine:
    """The result's name, in the tone of the result."""
    text = _HEADING_LINE.format(result=ResistResult(result).label)
    if result in (ResistResult.CRITICAL_SUCCESS, ResistResult.SUCCESS):
        return _good(text)
    if result == ResistResult.CRITICAL_FAILURE:
        return _bad(text)
    return PlaceLine(text)


def _compose(resisted: PlaceResist) -> tuple[PlaceLine, ...]:
    """What the character reads about a roll, in the order they read it.

    A Break Free names only the stage; its caller adds the result. A cast or pull reads the
    result, the outcome and the fatigue.
    """
    if resisted.scope == PlaceRollScope.BREAK_FREE:
        return (PlaceLine(resisted.change_line or _unchanged_line(resisted)),)
    lines = [_heading_line(resisted.result), *_outcome_lines(resisted)]
    if resisted.fatigue_charged:
        fatigue = _FATIGUE_LINE.format(amount=resisted.fatigue_charged)
        lines.append(PlaceLine(fatigue, card_style=PlaceCardStyle.MUTED))
    return tuple(lines)


def _recomposed(resisted: PlaceResist, **changes: object) -> PlaceResist:
    """``resisted`` with ``changes`` applied and its lines composed again."""
    changed = cast("PlaceResist", replace(resisted, **changes))
    return cast("PlaceResist", replace(changed, toned_lines=_compose(changed)))


def resists_for_cast(
    resists: Sequence[PlaceResist],
    cast_affinity_id: int | None,
) -> tuple[PlaceResist, ...]:
    """``resists`` worded for a cast of ``cast_affinity_id``: a roll of another affinity (a
    pull that rides the cast) never says the cast has no penalty."""
    return tuple(
        _recomposed(
            resisted,
            scope=PlaceRollScope.CAST
            if resisted.test.pairing.source_affinity_id == cast_affinity_id
            else PlaceRollScope.OTHER_CAST,
        )
        for resisted in resists
    )


def _roll_resist(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    sheet: CharacterSheet,
    test: PlaceTest,
    check_type_terms: Sequence[ExtraTraitTerm] = (),
) -> tuple[CheckResult, int]:
    """Roll the place's resist check for ``test`` and charge its fatigue: ``(roll, charged)``.

    The one roll a place makes, for a cast, a pull and Break Free alike. It adds the caster
    affinity's skill and the mental fatigue penalty, and charges the staff fatigue cost good
    roll or bad.
    """
    config = get_resonance_environment_config()
    check = perform_check_with_modifiers(
        character,
        config.resist_check_type,
        difficulty_points(test.step.resist_difficulty_level),
        fatigue_penalty=get_fatigue_penalty(sheet, ActionCategory.MENTAL),
        extra_traits=(
            *affinity_skill_terms(test.pairing.source_affinity),
            *check_type_terms,
        ),
    )
    charged = 0
    # ``apply_fatigue`` charges at least one point, so a cost of none must not reach it.
    if config.resist_fatigue_cost:
        charged = apply_fatigue(
            sheet, ActionCategory.MENTAL, config.resist_fatigue_cost, EffortLevel.MEDIUM
        )
    return check, charged


_EASES = (BreakFreeOutcome.SHATTERED, BreakFreeOutcome.WEAKENED)


@transaction.atomic
def resist(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    test: PlaceTest,
    *,
    check_type_terms: Sequence[ExtraTraitTerm] = (),
    scope: PlaceRollScope = PlaceRollScope.CAST,
) -> PlaceResist | None:
    """Roll ``character``'s resist against one place test and apply the result.

    Reconciles first, so the roll reads the stage the running scene holds. What the outcome
    does to the stage is the place condition's struggle row (``ConditionStruggleBand``), the
    same rows Break Free reads, else the place's own rule (``default_place_break_free``): one
    level toward Fortified only on a Critical Success (the first stage needs a running scene),
    a Critical Failure in the first stage worsens it, anything else holds. Nothing is sent:
    the caller sends the lines once it knows what followed (``finish_place_resists``,
    ``settle_cast_place_resists``, ``tell_place_resists``).

    Args:
        character: Who rolls.
        test: One of ``place_tests(character)``; only its pairing is trusted.
        check_type_terms: Further skill terms the roll adds.
        scope: What the roll is for, which decides what its lines may say.

    Returns:
        The roll, or None when nothing was rolled: the place no longer tests them for this
        pairing, they are Fortified, or the place condition could not be laid.
    """
    from world.conditions.struggle_outcomes import place_break_free_effect  # noqa: PLC0415

    sheet = _sheet_of(character)
    if sheet is None:
        return None
    scene = reconcile_where_they_stand(sheet)
    current = next(
        (row for row in _tests_for(sheet, scene) if row.pairing.pk == test.pairing.pk), None
    )
    if current is None or current.instance is None:
        return None
    check, charged = _roll_resist(character, sheet, current, check_type_terms)
    result = _result_of(check.success_level)
    effect, _amount = place_break_free_effect(
        current.pairing.place_condition_id, check.outcome, check.success_level
    )
    moved_to = None
    if effect in _EASES:
        moved_to = _ease(sheet, current.pairing, current.instance, scene)
    elif effect == BreakFreeOutcome.STRENGTHENED and current.stage == PlaceStage.FIRST:
        moved_to = _deepen(sheet, current.pairing, current.instance, scene)
    stage_after = moved_to or current.stage
    change_line = ""
    if stage_after == PlaceStage.FORTIFIED != current.stage:
        change_line = _FORTIFIED_LINE.format(condition=current.instance.condition.name)
    elif stage_after != current.stage:
        verb = "eases" if effect in _EASES else "worsens"
        instance = current.instance
        change_line = f"{instance.condition.name} {verb} to {_stage_name(instance)}."
    return _recomposed(
        PlaceResist(
            test=current,
            result=result,
            stage_before=current.stage,
            stage_after=stage_after,
            severe=current.stage == PlaceStage.SECOND and result in _FAILURES,
            fatigue_charged=charged,
            change_line=change_line,
            check_result=check,
        ),
        scope=scope,
    )


def tell_condition_change(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    line: str,
    *,
    tone: str = "",
) -> None:
    """Send a place's line about a change to the character's conditions.

    The web draws it as a warning, in the colour of ``tone`` when one is given (a
    ``PlaceLine`` tone), and re-reads the conditions. Telnet prints the text alone. The line
    is sent once the surrounding transaction commits, so the page re-reads saved conditions
    and a rolled-back change says nothing.
    """
    transaction.on_commit(partial(character.msg, condition_change_message(line, tone=tone)))


def condition_change_message(line: str, *, tone: str = "") -> tuple[str, dict[str, str | bool]]:
    """The message that carries ``line`` as a change to the reader's conditions.

    ``tell_condition_change`` sends it for a place, and ``world.conditions.services`` for a
    condition that lands or reaches a stage (#5560).
    """
    frame: dict[str, str | bool] = {"type": PLACE_LINE_FEED_KIND, "conditions_changed": True}
    if tone:
        frame["tone"] = tone
    return line, frame


def tell_place_resists(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    resists: Sequence[PlaceResist],
) -> None:
    """Send every roll's lines to the character, in order."""
    for resisted in resists:
        for line in resisted.toned_lines:
            tell_condition_change(character, line.text, tone=line.tone)


def tell_deferred_place_resists(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    technique_result: TechniqueUseResult | None,
) -> None:
    """Send the lines a ``use_technique(defer_place_lines=True)`` caller held back, after the
    line that shows the cast. A cast that did not happen was told at the time."""
    if technique_result is not None and technique_result.confirmed:
        tell_place_resists(character, technique_result.place_resists)


def place_forced_burn(
    sheet: CharacterSheet,
    resists: Sequence[PlaceResist],
    runtime_intensity: int,
) -> ForcedBurn | None:
    """What a place forces into a cast as a burn part (#3771, #5347), or None.

    One way a place puts its resonance into a cast: the forced burn. A resist against a
    corrupting place's second stage reads its place condition's struggle row for the roll's
    outcome; that row's ``forced_burn_percent`` of ``burn_ceiling(runtime_intensity)`` is
    forced into the cast whether she meant it or not. The place supplies the resonance (the
    one of the place's affinity the room holds most of), so she need hold none of it and
    nothing is debited from her balance. The part joins the burn's one ceiling and one
    strain roll, and all of it is past the safe amount, so the containment roll settles it.
    She is told the same line as a Compulsion's forced burn, naming the resonance (the owner
    ruled on 2026-11-30 that this supersedes #3771's never-name rule).
    A cast takes one forced part: the largest a roll forces. None when no roll forces any,
    no strain check is designated (a burn would refuse the cast), or the room holds no
    resonance of the place's affinity.
    """
    from world.combat.services.encounter.config import get_strain_config  # noqa: PLC0415
    from world.conditions.struggle_outcomes import condition_band_for  # noqa: PLC0415
    from world.magic.services.burn import burn_ceiling  # noqa: PLC0415
    from world.magic.services.forced_burn import FORCED_LINE, ForcedBurn  # noqa: PLC0415

    room = sheet.character.location
    config = get_strain_config()
    if room is None or config.strain_check_type_id is None:
        return None
    best: ForcedBurn | None = None
    for resisted in resists:
        pairing = resisted.test.pairing
        check = resisted.check_result
        if (
            check is None
            or pairing.kind != AffinityInteractionKind.CORRUPT
            or resisted.stage_before != PlaceStage.SECOND
        ):
            continue
        band = condition_band_for(pairing.place_condition_id, check.outcome)
        percent = band.forced_burn_percent if band is not None else 0
        points = burn_ceiling(runtime_intensity, config) * percent // 100
        resonance = place_resonance(room, pairing.environment_affinity)
        if points <= 0 or resonance is None or (best is not None and best.points >= points):
            continue
        best = ForcedBurn(
            resonance=resonance,
            points=points,
            check_result=check,
            band=None,
            line=FORCED_LINE.format(resonance=resonance.name),
            from_place=True,
        )
    return best


def place_roll_for_cast(
    resists: Sequence[PlaceResist], affinity_id: int | None
) -> CheckResult | None:
    """The roll a place made against this cast, which also decides a Compulsion (#5347).

    One resist roll per cast: when a place tested the cast, its roll is the one roll, and a
    Compulsion on her reads its band from that outcome instead of rolling its own. The roll
    for the cast resonance's affinity is preferred, else the first the cast made.
    """
    rolled = [resisted for resisted in resists if resisted.check_result is not None]
    match = next(
        (row for row in rolled if row.test.pairing.source_affinity_id == affinity_id),
        rolled[0] if rolled else None,
    )
    return match.check_result if match is not None else None


def harm_from_place(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    resisted: PlaceResist,
) -> int:
    """Apply the pairing's harm condition, at the severity the step sets for this result.

    A Critical Failure applies it at the step's ``botch_harm`` and any other result at its
    ``failure_harm``; a blank one, or a pairing with no harm condition, harms nothing. The
    condition's own trigger deals the damage (``deal_condition_harm``), which never kills.
    The caller decides whether the roll harms at all (``severe`` on a pairing that does not
    corrupt).

    Returns:
        The health actually lost.
    """
    step = resisted.test.step
    critical = resisted.result == ResistResult.CRITICAL_FAILURE
    severity = step.botch_harm if critical else step.failure_harm
    condition = resisted.test.pairing.harm_condition
    sheet = _sheet_of(character)
    if not severity or condition is None or sheet is None:
        return 0
    try:
        vitals = sheet.vitals
    except ObjectDoesNotExist:
        return 0
    before = vitals.health
    apply_condition(character, condition, severity=severity)
    return max(before - sheet.vitals.health, 0)


def _harm_lines(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    resisted: PlaceResist,
) -> tuple[PlaceLine, ...]:
    """Harm the character for one failed resist and say what it did; empty when it did
    nothing. A knockout is said even when no health was left to lose."""
    sheet = _sheet_of(character)
    if sheet is None:
        return ()
    from world.vitals.services import unconscious_instance  # noqa: PLC0415

    was_unconscious = unconscious_instance(sheet) is not None
    harm = harm_from_place(character, resisted)
    lines: list[PlaceLine] = []
    if harm > 0:
        lines.append(_bad(_HARM_LINE.format(harm=harm), PlaceCardStyle.HARM))
    if not was_unconscious and unconscious_instance(sheet) is not None:
        lines.append(_bad(_UNCONSCIOUS_LINE, PlaceCardStyle.STRONG))
    return tuple(lines)


def _harmed(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    resists: Sequence[PlaceResist],
) -> tuple[PlaceResist, ...]:
    """Harm the character for each failed second-stage resist of a place that does not
    corrupt, and return ``resists`` in order, each saying what it dealt."""
    return tuple(_harmed_one(character, resisted) for resisted in resists)


def _harmed_one(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    resisted: PlaceResist,
) -> PlaceResist:
    if not resisted.severe or resisted.test.pairing.kind == AffinityInteractionKind.CORRUPT:
        return resisted
    dealt = _harm_lines(character, resisted)
    return _recomposed(resisted, effect_lines=dealt) if dealt else resisted


def finish_place_resists(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    resists: Sequence[PlaceResist],
) -> tuple[PlaceResist, ...]:
    """Settle the rolls of a thread pull that no cast follows, and send their lines.

    A failed second-stage resist of a place that does not corrupt harms now. Nothing is added
    to a pull.

    Returns:
        ``resists`` in order, as the character read them.
    """
    settled = _harmed(
        character,
        tuple(_recomposed(resisted, scope=PlaceRollScope.PULL) for resisted in resists),
    )
    tell_place_resists(character, settled)
    return settled


def settle_cast_place_resists(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    resists: Sequence[PlaceResist],
    *,
    tell: bool = True,
) -> tuple[PlaceResist, ...]:
    """Settle the rolls of a cast that happened, and send their lines.

    A failed second-stage resist of a place that does not corrupt harms the caster now,
    after the cast. What a corrupting place forced into the cast is told with the burn
    (``announce_burn``), not here.

    Args:
        character: The caster.
        resists: The cast's rolls, already worded for it (``resists_for_cast``).
        tell: False when the caller sends the lines itself (``tell_place_resists``), after
            the line that shows the cast.

    Returns:
        ``resists`` in order, as the caster read them.
    """
    settled = _harmed(character, resists)
    if tell:
        tell_place_resists(character, settled)
    return settled


def reset_place_stages_for_room(room: ObjectDB) -> None:  # noqa: OBJECTDB_PARAM - a room
    """Reconcile everyone in ``room`` as with no scene running, when its scene finishes.

    The cached active scene is not read: it may still hold the scene that is finishing.
    """
    for occupant in room.contents:
        sheet = occupant.character_sheet
        if sheet is not None:
            reconcile_place_conditions(sheet, scene=None)


def end_scene_place_stages(scene: Scene) -> None:
    """A finished scene's place stages end with it: whoever is still in its room starts over,
    and the stages it remembered are deleted (a scene with no room included)."""
    room = scene.room
    if room is not None:
        reset_place_stages_for_room(room)
    SceneConditionStage.objects.filter(scene=scene).delete()


def remember_shaken_off(instance: ConditionInstance) -> None:
    """Record that the bearer shook a Compulsion off for the rest of the scene (#5347).

    The one "shaken off for the rest of the scene" record is a Fortified
    ``SceneConditionStage`` row, the same one a place condition reaches. Breaking free of a
    Compulsion (Break Free, or a Rally that frees her) writes it, and corruption does not lay
    that Compulsion again while the scene runs (``shaken_off_in_scene``). Nothing is written
    for a condition with no Compulsion, a bearer with no sheet, or with no scene running.
    """
    from world.conditions.models import Compulsion  # noqa: PLC0415

    if not Compulsion.objects.filter(condition_id=instance.condition_id).exists():
        return
    sheet = _sheet_of(instance.target)
    if sheet is None:
        return
    scene = _running_scene(instance.target.location)
    if scene is None:
        return
    SceneConditionStage.objects.update_or_create(
        scene=scene,
        character_sheet=sheet,
        condition_id=instance.condition_id,
        defaults={"stage": PlaceStage.FORTIFIED},
    )


def shaken_off_in_scene(sheet: CharacterSheet, condition_id: int, scene: Scene) -> bool:
    """Whether ``sheet``'s character is Fortified against ``condition_id`` for ``scene``."""
    return SceneConditionStage.objects.filter(
        scene=scene,
        character_sheet=sheet,
        condition_id=condition_id,
        stage=PlaceStage.FORTIFIED,
    ).exists()


def worst_place_instance(
    instances: Iterable[ConditionInstance],
    *,
    condition_id: int | None = None,
) -> ConditionInstance | None:
    """The place condition among one character's ``instances`` at the worse stage, or None.

    Args:
        instances: Active condition instances of one character, already read.
        condition_id: Consider only this condition template. Equal stages go to the lowest
            template id.
    """
    place_ids = AffinityInteraction.objects.place_condition_affinities()
    carried = [
        instance
        for instance in instances
        if instance.condition_id in place_ids
        and instance.resolved_at is None
        and (condition_id is None or instance.condition_id == condition_id)
    ]
    return min(
        carried,
        key=lambda instance: (-instance.severity, instance.condition_id),
        default=None,
    )


def strongest_place_instance(
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    *,
    condition_id: int | None = None,
) -> ConditionInstance | None:
    """The place condition ``target`` carries at the worse stage, or None
    (``worst_place_instance`` over their active conditions).
    """
    return worst_place_instance(target.conditions.active(), condition_id=condition_id)
