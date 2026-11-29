"""Where a character stands against a place that tests their casts (#3771).

A pairing (``AffinityInteraction``) names a staged place condition and the Fortified condition
earned against it. This module is the only writer of a character's stage against a place: it
lays and clears the conditions, rolls the resist, and moves a character one level toward
Fortified or one stage worse. A running scene remembers the stage (``ScenePlaceStage``). With
no scene running, and in a large battle, the live condition alone holds it until the character
leaves, and nobody can earn Fortified. No affinity or condition is named here.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, NamedTuple

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction

from actions.constants import ActionCategory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import BOTCH_SUCCESS_LEVEL_MAX, CRITICAL_SUCCESS_TIER_MIN_LEVEL
from world.checks.services import difficulty_points, perform_check_with_modifiers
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
    PLACE_CONDITION_SOURCE,
    PLACE_FIRST_STAGE_SEVERITY,
    PLACE_SECOND_STAGE_SEVERITY,
    AffinityInteractionKind,
    PlaceStage,
    ResistResult,
)
from world.magic.models import AffinityInteraction, KindledStrengthTier, ScenePlaceStage
from world.magic.services.acting_aura import acting_aura
from world.magic.services.power_terms import kindled_cast_strength
from world.magic.services.resonance_charge import (
    place_charge_step,
    place_resonance,
    place_share_percent,
)
from world.magic.services.resonance_checks import affinity_skill_terms
from world.magic.services.resonance_environment import (
    get_resonance_environment_config,
    hold_until_she_leaves,
)
from world.magic.types.place_conditions import PlaceResist, PlaceTest
from world.scenes.interaction_services import get_active_scene

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from evennia.objects.models import ObjectDB

    from world.checks.types import ExtraTraitTerm
    from world.conditions.models import ConditionInstance, ConditionTemplate
    from world.magic.models import Resonance, ResonanceChargeStep
    from world.scenes.models import Scene

_UNCHANGED_LINE = "Your stage does not change."
_WEAKENED_LINE = "The place weakens this cast."
_NO_PENALTY_LINE = "This cast has no penalty."
_NOTHING_ADDED_LINE = "Nothing is added to this cast."
_FORTIFIED_LINE = "You are Fortified against this place for the rest of the scene."
_WORSE_ADDS_LINE = "The place weakens this cast more. From now on a failed resist adds the Abyss."
_WORSE_HARMS_LINE = "The place weakens this cast more. From now on a failed resist harms you."
_ADDED_LINE = "The Abyss is added to this cast."
_MORE_ADDED_LINE = "More of the Abyss is added to this cast."
_HARMED_LINE = "The place harms you."

_FAILURES = (ResistResult.FAILURE, ResistResult.CRITICAL_FAILURE)


class _ResultWords(NamedTuple):
    """The lines about what a roll does to the thing being tested; "" says nothing."""

    no_penalty: str
    weakened: str
    worse_adds: str
    worse_harms: str
    nothing_added: str


_CAST_WORDS = _ResultWords(
    no_penalty=_NO_PENALTY_LINE,
    weakened=_WEAKENED_LINE,
    worse_adds=_WORSE_ADDS_LINE,
    worse_harms=_WORSE_HARMS_LINE,
    nothing_added=_NOTHING_ADDED_LINE,
)
# A pull with no cast of its own: nothing is ever added to it.
_PULL_WORDS = _ResultWords(
    no_penalty="This pull has no penalty.",
    weakened="The place weakens this pull.",
    worse_adds="The place weakens this pull more.",
    worse_harms="The place weakens this pull more. From now on a failed resist harms you.",
    nothing_added="",
)


def _sheet_of(character: ObjectDB) -> CharacterSheet | None:  # noqa: OBJECTDB_PARAM - a character
    try:
        return character.sheet_data
    except CharacterSheet.DoesNotExist:
        return None


def _source_tag(room: ObjectDB, scene: Scene | None) -> str:  # noqa: OBJECTDB_PARAM - a room
    """The ``source_description`` of a condition ``room`` lays during ``scene`` (0: none)."""
    scene_id = scene.pk if scene is not None else 0
    return f"{PLACE_CONDITION_SOURCE} room={room.pk} scene={scene_id}"


def _running_scene(room: ObjectDB | None) -> Scene | None:  # noqa: OBJECTDB_PARAM - a room
    """The scene running in ``room``, or None. A cached scene that has finished is not one."""
    scene = get_active_scene(room)
    if scene is None or scene.is_finished:
        return None
    return scene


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


def _wanted_stage(
    sheet: CharacterSheet,
    pairing: AffinityInteraction,
    tag: str,
    scene: Scene | None,
) -> PlaceStage:
    """The stage the scene remembers, else the one a condition with ``tag`` holds, else first."""
    if scene is not None:
        remembered = (
            ScenePlaceStage.objects.filter(
                scene=scene,
                character_sheet=sheet,
                place_condition_id=pairing.place_condition_id,
            )
            .values_list("stage", flat=True)
            .first()
        )
        if remembered is not None:
            return PlaceStage(remembered)
    for instance in sheet.character.conditions.active():
        if instance.source_description != tag or instance.resolved_at is not None:
            continue
        if instance.condition_id == pairing.fortified_condition_id:
            return PlaceStage.FORTIFIED
        if instance.condition_id == pairing.place_condition_id:
            return _stage_of(instance)
    return PlaceStage.FIRST


def _tests_for(sheet: CharacterSheet, scene: Scene | None) -> list[PlaceTest]:
    """Every pairing that tests ``sheet``'s character where they stand, during ``scene``."""
    pairings = AffinityInteraction.objects.place_pairings()
    if not pairings:
        return []
    if get_resonance_environment_config().resist_check_type_id is None:
        return []
    character = sheet.character
    room = character.location
    if room is None:
        return []
    aura = acting_aura(sheet)
    if aura is None:
        return []
    tests: list[PlaceTest] = []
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
        stage = _wanted_stage(sheet, pairing, _source_tag(room, scene), scene)
        instance = (
            None
            if stage == PlaceStage.FORTIFIED
            else _live_instance(character, pairing.place_condition_id)
        )
        tests.append(PlaceTest(pairing=pairing, step=step, instance=instance, stage=stage))
    return tests


def place_tests(character: ObjectDB) -> list[PlaceTest]:  # noqa: OBJECTDB_PARAM - a character
    """The pairings that test ``character`` where they stand, writing nothing.

    A pairing tests them when the room's charge in its place affinity reaches a step with a
    resist difficulty, staff have set the resist check, and the aura they act with holds any
    of the caster affinity.
    """
    sheet = _sheet_of(character)
    if sheet is None:
        return []
    return _tests_for(sheet, _running_scene(character.location))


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


def rally_eased_lines(
    rallier_name: str,
    ally_name: str,
    ally: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    place_condition: ConditionTemplate,
    reached: PlaceStage,
) -> tuple[str, str]:
    """What a Rally that moved ``ally`` one level tells ``(the rallier, the ally)``.

    Args:
        rallier_name: The name the ally reads.
        ally_name: The name the rallier reads.
        ally: Whose new stage is named.
        place_condition: The condition the Rally moved.
        reached: The stage ``move_one_level`` returned.
    """
    if reached == PlaceStage.FORTIFIED:
        fortified = "Fortified against this place for the rest of the scene."
        to_rallier = f"{ally_name} is {fortified}"
        to_ally = f"You are {fortified}"
    else:
        instance = strongest_place_instance(ally, condition_id=place_condition.pk)
        stage = instance.current_stage if instance is not None else None
        eased = f"{place_condition.name} eases"
        if stage is not None:
            eased = f"{eased} to {stage.name}"
        to_rallier = f"{ally_name}'s {eased}."
        to_ally = f"{eased}."
    return (
        f"Your Rally succeeds. {to_rallier}",
        f"{rallier_name} rallies you. {to_ally}",
    )


def _lay(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    template: ConditionTemplate,
    stage: PlaceStage,
    tag: str,
) -> None:
    """Make the character carry ``template`` at ``stage``, tagged and held until they leave.

    The condition's player description is sent only when they carried no instance of it.
    """
    instance = get_condition_instance(character, template, include_suppressed=True)
    if instance is not None and instance.resolved_at is not None:
        remove_condition(character, template, include_suppressed=True)
        instance = None
    newly_carried = instance is None
    if instance is None:
        applied = apply_condition(
            character,
            template,
            severity=PLACE_FIRST_STAGE_SEVERITY,
            source_description=tag,
        )
        if not applied.success or applied.instance is None:
            return
        instance = applied.instance
    if stage != PlaceStage.FORTIFIED:
        wanted = (
            PLACE_SECOND_STAGE_SEVERITY
            if stage == PlaceStage.SECOND
            else PLACE_FIRST_STAGE_SEVERITY
        )
        if instance.severity < wanted:
            advance_condition_severity(instance, wanted - instance.severity)
        elif instance.severity > wanted:
            decay_condition_severity(instance, instance.severity - wanted)
    if instance.source_description != tag:
        instance.source_description = tag
        instance.save(update_fields=["source_description"])
    hold_until_she_leaves(instance)
    if newly_carried and template.player_description:
        character.msg(template.player_description)


def reconcile_place_conditions(sheet: CharacterSheet, *, scene: Scene | None) -> None:
    """Make the conditions places laid on ``sheet``'s character match where they stand.

    Removes each one no current test wants, then lays or adjusts the place condition or the
    Fortified condition of each test. Writes only a difference.

    Args:
        sheet: Whose conditions to reconcile.
        scene: The scene running in their room (``get_active_scene``), or None. A finished
            scene counts as none.
    """
    if scene is not None and scene.is_finished:
        scene = None
    character = sheet.character
    wanted: list[tuple[ConditionTemplate, PlaceStage]] = []
    for test in _tests_for(sheet, scene):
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
        instance.condition
        for instance in character.conditions.active()
        if instance.source_description.startswith(PLACE_CONDITION_SOURCE)
        and instance.condition_id not in wanted_ids
    ]
    if not unwanted and not wanted:
        return
    with transaction.atomic():
        for template in unwanted:
            remove_condition(character, template)
        for template, stage in wanted:
            _lay(character, template, stage, _source_tag(character.location, scene))


def _remember(
    sheet: CharacterSheet,
    pairing: AffinityInteraction,
    scene: Scene | None,
    stage: PlaceStage,
) -> None:
    """Keep ``stage`` for the rest of ``scene``; with no scene there is nothing to keep it."""
    if scene is None:
        return
    ScenePlaceStage.objects.update_or_create(
        scene=scene,
        character_sheet=sheet,
        place_condition=pairing.place_condition,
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
    applied = apply_condition(
        character,
        pairing.fortified_condition,
        source_description=_source_tag(character.location, scene),
    )
    if not applied.success or applied.instance is None:
        return None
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
        advance_condition_severity(instance, PLACE_SECOND_STAGE_SEVERITY - instance.severity)
    stage = _stage_of(instance)
    _remember(sheet, pairing, scene, stage)
    return stage


def _reconciled_instance(
    sheet: CharacterSheet,
    place_condition: ConditionTemplate,
) -> tuple[AffinityInteraction, ConditionInstance, Scene | None] | None:
    """Reconcile, then the pairing, live instance and scene for ``place_condition``."""
    character = sheet.character
    scene = _running_scene(character.location)
    reconcile_place_conditions(sheet, scene=scene)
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


def _resist_lines(
    test: PlaceTest,
    result: ResistResult,
    stage_after: PlaceStage,
    *,
    casting: bool,
    pull_only: bool,
) -> tuple[str, ...]:
    """What the character reads about a roll. ``casting`` adds what happens to the cast, and
    ``pull_only`` words it for a pull with no cast, which gets nothing added."""
    instance = test.instance
    words = _PULL_WORDS if pull_only else _CAST_WORDS
    adds = test.pairing.kind == AffinityInteractionKind.CORRUPT
    moved = stage_after != test.stage
    lines: list[str] = []
    if result == ResistResult.CRITICAL_SUCCESS:
        if casting:
            lines.append(words.no_penalty)
        if stage_after == PlaceStage.FORTIFIED:
            lines.append(_FORTIFIED_LINE)
        elif moved:
            lines.append(f"{instance.condition.name} eases to {_stage_name(instance)}.")
        else:
            lines.append(_UNCHANGED_LINE)
    elif moved:
        lines.append(f"{instance.condition.name} worsens to {_stage_name(instance)}.")
        if casting:
            lines.append(words.worse_adds if adds else words.worse_harms)
    elif not casting:
        lines.append(_UNCHANGED_LINE)
    else:
        if test.stage == PlaceStage.FIRST:
            lines.append(_UNCHANGED_LINE)
        elif adds and result == ResistResult.SUCCESS:
            lines.append(words.nothing_added)
        lines.append(words.weakened)
    return tuple(line for line in lines if line)


@transaction.atomic
def resist(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    test: PlaceTest,
    *,
    check_type_terms: Sequence[ExtraTraitTerm] = (),
    casting: bool = True,
    pull_only: bool = False,
) -> PlaceResist | None:
    """Roll ``character``'s resist against one place test and apply the result.

    Reconciles first, so the roll reads the stage the running scene holds. The roll adds the
    caster affinity's skill and the mental fatigue penalty, and charges the staff fatigue cost
    good roll or bad. A Critical Success moves one level toward Fortified (the first stage
    needs a running scene). A Critical Failure in the first stage worsens it. Anything else
    holds.

    Args:
        character: Who rolls.
        test: One of ``place_tests(character)``; only its pairing is trusted.
        check_type_terms: Further skill terms the roll adds.
        casting: True for a cast or pull: the lines also say what happens to it, and each is
            sent to the character. False (Break Free): the lines name only the stage and
            nothing is sent, so the caller reports them.
        pull_only: True for a thread pull with no cast of its own: the lines say "pull" and
            mention no addition.

    Returns:
        The roll, or None when nothing was rolled: the place no longer tests them for this
        pairing, they are Fortified, or the place condition could not be laid.
    """
    sheet = _sheet_of(character)
    if sheet is None:
        return None
    scene = _running_scene(character.location)
    reconcile_place_conditions(sheet, scene=scene)
    current = next(
        (row for row in _tests_for(sheet, scene) if row.pairing.pk == test.pairing.pk), None
    )
    if current is None or current.instance is None:
        return None
    config = get_resonance_environment_config()
    check = perform_check_with_modifiers(
        character,
        config.resist_check_type,
        difficulty_points(current.step.resist_difficulty_level),
        fatigue_penalty=get_fatigue_penalty(sheet, ActionCategory.MENTAL),
        extra_traits=(
            *affinity_skill_terms(current.pairing.source_affinity),
            *check_type_terms,
        ),
    )
    charged = 0
    # ``apply_fatigue`` charges at least one point, so a cost of none must not reach it.
    if config.resist_fatigue_cost:
        charged = apply_fatigue(
            sheet, ActionCategory.MENTAL, config.resist_fatigue_cost, EffortLevel.MEDIUM
        )
    result = _result_of(check.success_level)
    moved_to = None
    if result == ResistResult.CRITICAL_SUCCESS:
        moved_to = _ease(sheet, current.pairing, current.instance, scene)
    elif result == ResistResult.CRITICAL_FAILURE and current.stage == PlaceStage.FIRST:
        moved_to = _deepen(sheet, current.pairing, current.instance, scene)
    stage_after = moved_to or current.stage
    lines = _resist_lines(current, result, stage_after, casting=casting, pull_only=pull_only)
    if casting:
        for line in lines:
            character.msg(line)
    return PlaceResist(
        test=current,
        result=result,
        stage_before=current.stage,
        stage_after=stage_after,
        severe=current.stage == PlaceStage.SECOND and result in _FAILURES,
        lines=lines,
        fatigue_charged=charged,
    )


def _tell(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    resisted: PlaceResist,
    line: str,
) -> PlaceResist:
    """Send ``line`` to the character and return ``resisted`` carrying it."""
    character.msg(line)
    return replace(resisted, lines=(*resisted.lines, line))


def abyss_for_cast(
    sheet: CharacterSheet,
    resisted: PlaceResist,
) -> tuple[Resonance, int] | None:
    """The resonance a failed resist adds to a cast, and the cast power it adds.

    The resonance is the one of the place's affinity the room holds most of. The power is its
    kindled cast power at the strength of the room's step, counted at the character's share of
    that affinity there (``place_share_percent``, which may pass 100). A Critical Failure
    reads the next strength rank up, or the step's own when none is written above it.

    The caller decides whether the roll adds anything (``severe`` on a pairing that
    corrupts) and scales the power by the affinity's worth roll.

    Returns:
        None when the room holds no such resonance, its step kindles none, or the place adds
        no share to the character.
    """
    room = sheet.character.location
    if room is None:
        return None
    resonance = place_resonance(room, resisted.test.pairing.environment_affinity)
    tier = resisted.test.step.kindled_strength
    if resonance is None or tier is None:
        return None
    share = place_share_percent(sheet, resonance.affinity)
    if share is None:
        return None
    if resisted.result == ResistResult.CRITICAL_FAILURE:
        higher = [row for row in KindledStrengthTier.objects.all() if row.rank > tier.rank]
        tier = min(higher, key=lambda row: row.rank, default=tier)
    return resonance, kindled_cast_strength(resonance, tier) * share // 100


def tell_abyss_added(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    resisted: PlaceResist,
) -> PlaceResist:
    """Tell the character the Abyss is added to their cast; more of it on a Critical Failure."""
    critical = resisted.result == ResistResult.CRITICAL_FAILURE
    return _tell(character, resisted, _MORE_ADDED_LINE if critical else _ADDED_LINE)


def harm_from_place(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    resisted: PlaceResist,
) -> int:
    """Deal the harm the step sets for this result, which never kills.

    A Critical Failure costs the step's ``botch_harm`` and any other result its
    ``failure_harm``; a blank one is no harm. The caller decides whether the roll harms at
    all (``severe`` on a pairing that does not corrupt).

    Returns:
        The damage dealt: 0 with no harm set, no vitals, health already at 0 or below, or all
        of it absorbed.
    """
    step = resisted.test.step
    critical = resisted.result == ResistResult.CRITICAL_FAILURE
    amount = step.botch_harm if critical else step.failure_harm
    sheet = _sheet_of(character)
    if not amount or sheet is None:
        return 0
    try:
        _ = sheet.vitals
    except ObjectDoesNotExist:
        return 0
    from world.mechanics.effect_handlers import apply_resolved_damage  # noqa: PLC0415

    config = get_resonance_environment_config()
    return apply_resolved_damage(character, amount, config.harm_damage_type, lethal=False)


def harm_for_severe_resists(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    resists: Sequence[PlaceResist],
) -> tuple[PlaceResist, ...]:
    """Harm the character for each failed second-stage resist of a place that does not corrupt.

    Returns:
        ``resists`` in order; each one that dealt damage now carries the line saying so, which
        has been sent.
    """
    harmed: list[PlaceResist] = []
    for resisted in resists:
        if (
            resisted.severe
            and resisted.test.pairing.kind != AffinityInteractionKind.CORRUPT
            and harm_from_place(character, resisted) > 0
        ):
            harmed.append(_tell(character, resisted, _HARMED_LINE))
        else:
            harmed.append(resisted)
    return tuple(harmed)


def reset_place_stages_for_room(room: ObjectDB) -> None:  # noqa: OBJECTDB_PARAM - a room
    """Reconcile everyone in ``room`` as with no scene running, when its scene finishes.

    The cached active scene is not read: it may still hold the scene that is finishing.
    """
    for occupant in room.contents:
        sheet = occupant.character_sheet
        if sheet is not None:
            reconcile_place_conditions(sheet, scene=None)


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
