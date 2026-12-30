"""What a character feels (#5614).

A player says what her character feels with a word from the staff's list (a ``MoodOption``),
on a pose or with ``feel``. Everything she says is a feeling, and a feeling needs a scene.

- With a reason, and a condition on the word, each level of depth lays one stack of that
  hidden, scene-long condition. The condition is what a resonance's feeling reads
  (``own_feeling_evidence``), and the reason is kept in a ``MoodDeclaration`` because the
  scene-end sweep deletes the condition's row.
- With no reason, or a word with no condition, the feeling is free and has no depth. It is
  kept in the memory of the room she said it in (``Room.line_cooldowns``,
  ``free_feeling_key``) until the scene finishes, and nothing is written to the database.

Her mood is never stored. It is every feeling she carries, deepest first (``feelings_felt``,
``mood_words``): her ``feel`` list, her sheet, a study of her and a look with aura sight all
read that. The study and the look show another character the same lines
(``sensed_feeling_lines``): the words and how deep each runs, never her reason.
``declare_mood`` is the one writer: the ``feel`` command, the REST pose and the websocket pose
all call it. It decides neither a condition (``apply_condition`` does) nor fatigue
(``apply_fatigue`` does).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from evennia.utils.utils import iter_to_str

from actions.errors import (
    TARGET_UNAVAILABLE_MESSAGE,
    InputRefused,
    RefusalReason,
    not_found_by_id,
)
from world.character_sheets.models import CharacterSheet, MoodOption
from world.conditions.constants import DurationType
from world.conditions.models import ConditionInstance, ConditionStage, ConditionTemplate
from world.conditions.services import (
    apply_condition,
    get_active_conditions,
    get_condition_instance,
    remove_condition,
)
from world.covenants.perks.constants import Situation
from world.fatigue.constants import EffortLevel
from world.fatigue.services import apply_fatigue, fatigue_cost_for
from world.magic.models import KindlingSituation, MoodDeclaration
from world.magic.services.kindling import get_kindling_config
from world.magic.types.moods import FeelingFelt, MoodChoice, MoodDeclared, PendingMood
from world.narrative.line_cooldowns import (
    FREE_FEELING,
    FREE_FEELING_MINUTES,
    LineCooldowns,
    free_feeling_key,
)
from world.scenes.level_services import level_of

if TYPE_CHECKING:
    from world.scenes.models import Scene

#: What another character reads of her mood, by an Empathy study or with aura sight.
SENSED_MOOD_LINE = "You sense that {name} feels {mood}."


def _refused() -> InputRefused:
    """The engine's shared line for an act that cannot be done now."""
    return InputRefused(TARGET_UNAVAILABLE_MESSAGE)


def _scene_here(sheet: CharacterSheet) -> Scene:
    """The scene running where she stands: a feeling needs one (owner ruling 2026-12-21).

    Raises:
        InputRefused: the shared "cannot be done now" line with the no-scene reason.
    """
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    scene = get_active_scene(sheet.character.location)
    if scene is None:
        raise InputRefused(TARGET_UNAVAILABLE_MESSAGE, RefusalReason.NO_SCENE)
    return scene


def _check_depth(reason: str, depth: int) -> None:
    """The one rule for how deep a declaration may ask: at least 1, and above 1 needs a reason.

    Both doors use it: the pose checks it before it posts (``pending_mood_from``) and
    ``declare_mood`` checks it again, so the ``feel`` command refuses the same way.

    Raises:
        InputRefused: the shared "cannot be done now" line.
    """
    if depth < 1 or (depth > 1 and not reason):
        raise _refused()


def _levels_open(sheet: CharacterSheet, mood: MoodOption) -> tuple[int, int]:
    """The depth she carries of the word's condition and the most it can reach.

    The depth is the condition's severity (each level of a word is one stack at one severity
    higher), and the cap is the condition's ``max_stacks``. A word with no condition has neither.
    """
    condition = mood.condition
    if condition is None:
        return 0, 0
    instance = get_condition_instance(sheet.character, condition)
    return (0 if instance is None else instance.severity), condition.max_stacks


def _lay_levels(
    sheet: CharacterSheet, condition: ConditionTemplate, carried: int, wanted: int
) -> int:
    """Apply the condition once for each level, each call one severity higher; the levels
    that landed.

    A level that does not land (prevented, resisted, cancelled or not raising the severity)
    ends the run, so the stacks and the severity stay in step with the cap.
    """
    landed = 0
    severity = carried
    level = level_of(sheet.character)
    for _ in range(wanted):
        result = apply_condition(
            sheet.character,
            condition,
            severity=severity + 1,
            apply_build_rate=False,
            modifier_level=level,
        )
        instance = result.instance
        if not result.success or instance is None or instance.severity <= severity:
            break
        severity = instance.severity
        landed += 1
    return landed


@transaction.atomic
def declare_mood(
    sheet: CharacterSheet, mood: MoodOption, *, reason: str = "", depth: int = 1
) -> MoodDeclared:
    """Declare that the character feels ``mood``, and with a ``reason`` give it depth.

    A blank reason, or a word with no condition, is a free feeling with no depth: it kindles
    nothing, costs nothing and leaves a feeling she already carries as it is. Otherwise
    ``depth`` levels are asked for, at most as many as fit under the condition's ``max_stacks``
    beside the depth she carries. Each level is one ``apply_condition`` call and is charged one
    ``KindlingConfig.mood_fatigue_cost`` of the word's fatigue kind at medium effort (the level
    whose multiplier is 1), so the total is the levels that landed times what
    ``fatigue_cost_for`` gives one level. One ``MoodDeclaration`` records the reason. Nothing
    here refuses because she is tired.

    Raises:
        InputRefused: the shared "cannot be done now" line: no scene is running where she
            stands (with that reason), a depth below 1, a depth above 1 with no reason, no
            level fits under the cap, or none landed. Nothing is written or charged.
    """
    reason = reason.strip()
    _check_depth(reason, depth)
    scene = _scene_here(sheet)
    condition = mood.condition
    if not reason or condition is None:
        carried, cap = _levels_open(sheet, mood)
        if carried == 0:
            _remember_free_feeling(sheet, mood)
        return MoodDeclared(
            mood=mood, added=0, carried=carried, cap=cap, fatigue_charged=0, fatigue_kind=""
        )

    # Lock her sheet row (by key, so the identity-mapped instance stays the one in use) before
    # reading what she carries, so two requests at once cannot both pass the cap.
    locked = CharacterSheet.objects.select_for_update().filter(pk=sheet.pk)
    list(locked.values_list("pk", flat=True))
    carried, cap = _levels_open(sheet, mood)
    wanted = min(depth, cap - carried)
    landed = _lay_levels(sheet, condition, carried, wanted) if wanted > 0 else 0
    if landed <= 0:
        raise _refused()

    base_cost = get_kindling_config().mood_fatigue_cost
    charged = sum(
        apply_fatigue(sheet, mood.fatigue_category, base_cost, EffortLevel.MEDIUM)
        for _ in range(landed)
    )
    MoodDeclaration.objects.create(
        character_sheet=sheet, mood=mood, reason=reason, depth_added=landed, scene=scene
    )
    # Her word and reason for this feeling changed: her cached feelings are worked out again.
    sheet.character.feelings.invalidate()
    return MoodDeclared(
        mood=mood,
        added=landed,
        carried=carried + landed,
        cap=cap,
        fatigue_charged=charged,
        fatigue_kind=mood.fatigue_category,
    )


def _room_memory(sheet: CharacterSheet) -> LineCooldowns | None:
    """The in-memory record of the room she stands in, or None when she stands in no room."""
    room = sheet.character.location
    if room is None or not hasattr(room, "line_cooldowns"):
        return None
    return room.line_cooldowns


def _remember_free_feeling(sheet: CharacterSheet, mood: MoodOption) -> None:
    """Keep a free feeling in the room's memory until the scene finishes."""
    memory = _room_memory(sheet)
    if memory is not None:
        memory.start(free_feeling_key(sheet.pk, mood.pk), timezone.now(), FREE_FEELING_MINUTES)


def _free_feelings(sheet: CharacterSheet) -> list[MoodOption]:
    """The words of her free feelings in the room she stands in, in the order she said them.

    Read from the room's memory and the identity map, so it costs no query for a word already
    loaded. A word staff deleted since is skipped.
    """
    memory = _room_memory(sheet)
    if memory is None:
        return []
    words: list[MoodOption] = []
    for _kind, sheet_pk, mood_pk in memory.waiting(FREE_FEELING, timezone.now()):
        if sheet_pk != sheet.pk:
            continue
        word = (
            MoodOption.get_cached_instance(mood_pk) or MoodOption.objects.filter(pk=mood_pk).first()
        )
        if word is not None:
            words.append(word)
    return words


def feelings_felt(sheet: CharacterSheet) -> list[FeelingFelt]:
    """Everything she feels now: her feelings with depth, deepest first, then the free ones.

    A feeling with depth is a condition a mood word names: its depth is the condition's
    severity, its cap the condition's ``max_stacks``, and when she declared into it it carries
    her word and her latest reason (``declarations_into``). One a GM laid on her goes by the
    first word that names the condition and has no reason. A free feeling has no depth, cap or
    reason, and is left out once she carries its word's condition. Her ``feel`` list, her
    conditions panel, her sheet and a study of her all read this.

    The names and reasons come from her cached feeling handler (``character.feelings``) and
    the rows from her cached condition handler, so once loaded this makes no query. It is
    worked out again when she declares or when her conditions change.
    """
    character = sheet.character
    names = character.feelings.named()
    named = [row for row in character.conditions.current() if row.pk in names]
    felt = sorted(
        (
            FeelingFelt(
                instance_id=instance.pk,
                name=names[instance.pk][0],
                depth=instance.severity,
                cap=instance.condition.max_stacks,
                reason=names[instance.pk][1],
            )
            for instance in named
        ),
        key=lambda feeling: (-feeling.depth, feeling.name),
    )
    carried = {instance.condition_id for instance in named}
    seen = {feeling.name for feeling in felt}
    for word in _free_feelings(sheet):
        if word.condition_id in carried or word.name in seen:
            continue
        seen.add(word.name)
        felt.append(FeelingFelt(instance_id=None, name=word.name, depth=0, cap=0, reason=""))
    return felt


def mood_words(sheet: CharacterSheet) -> list[str]:
    """Her mood: the word of every feeling she carries, deepest first. Never stored."""
    return [feeling.name for feeling in feelings_felt(sheet)]


def depth_line(feeling: FeelingFelt) -> str:
    """How deep one feeling runs, as she and anyone who senses it read it. Blank for a free
    feeling, which has no depth."""
    if feeling.instance_id is None:
        return ""
    return f"{feeling.name}: depth {feeling.depth}/{feeling.cap}."


def sensed_feeling_lines(sheet: CharacterSheet, name: str) -> list[str]:
    """What another character reads of her feelings (#5617): every word in one sentence,
    deepest first, then the depth of each feeling that has one. Empty when she feels nothing.

    ``name`` is the name of the face she shows. Her reason is never here (owner ruling
    2026-12-21). The caller decides whether the reading succeeds.
    """
    felt = feelings_felt(sheet)
    if not felt:
        return []
    words = iter_to_str([feeling.name.lower() for feeling in felt], endsep=", and")
    depths = [depth_line(feeling) for feeling in felt]
    return [SENSED_MOOD_LINE.format(name=name, mood=words), *(line for line in depths if line)]


def clear_free_feelings(sheet: CharacterSheet) -> None:
    """Drop her free feelings. The feelings with depth stay.

    A feeling with depth comes down only by calming: her own Calm roll, or another character's
    Calm (owner ruling 2026-12-21).
    """
    memory = _room_memory(sheet)
    if memory is None:
        return
    for key in memory.waiting(FREE_FEELING, timezone.now()):
        if key[1] == sheet.pk:
            memory.forget(key)


def end_feelings_with_scene(scene: Scene, took_part: Iterable[CharacterSheet]) -> None:
    """Every feeling ends with the scene (owner ruling 2026-12-21).

    The scene forgets the free feelings kept in its room's memory when it finishes
    (``Scene.finish_scene``). A feeling with depth is a scene-long condition, and the scene's
    own sweep reaches only the characters who posed; ``feel`` is silent, so a character can
    carry one here without posing. This reaches them, every character who declared a feeling
    into the scene and every played character in its room, and ends the scene-long conditions
    a mood word names. A feeling needs no calming to
    end. Called by ``finish_scene_full``.
    """
    from world.roster.services.npc_lending import played_sheets_in_room  # noqa: PLC0415

    sheet_ids = {sheet.pk for sheet in took_part}
    sheet_ids.update(sheet.pk for sheet in played_sheets_in_room(scene.room))
    sheet_ids.update(
        MoodDeclaration.objects.filter(scene=scene).values_list("character_sheet_id", flat=True)
    )
    if not sheet_ids:
        return
    # A sheet shares its character's primary key, so the sheet ids are the targets.
    feelings = (
        ConditionInstance.objects.filter(
            target_id__in=sheet_ids,
            condition__mood_options__isnull=False,
            condition__default_duration_type=DurationType.SCENE,
        )
        .select_related("condition", "target")
        .distinct()
    )
    for instance in feelings:
        remove_condition(instance.target, instance.condition, include_suppressed=True)


def pending_mood_from(sheet: CharacterSheet, params: Mapping[str, Any]) -> PendingMood | None:
    """The mood a pose asked for, checked, or None when it asked for none.

    ``params`` is the action's kwargs or a serializer's validated data: ``mood_id``,
    ``mood_reason`` and ``mood_depth``. Nothing is written.

    Raises:
        InputRefused: the word is unknown or inactive (the shared not-found line), a reason or
            depth came with no word, a depth above 1 came with no reason, no scene is running
            where she stands, or the word is already at its cap (the shared "cannot be done
            now" line).
    """
    raw = params.get("mood_id")
    reason = str(params.get("mood_reason") or "").strip()
    raw_depth = params.get("mood_depth")
    if raw is None or raw == "":
        if reason or raw_depth not in (None, ""):
            raise _refused()
        return None
    try:
        pk = int(raw)
        depth = 1 if raw_depth in (None, "") else int(raw_depth)
    except (TypeError, ValueError, OverflowError) as exc:
        raise not_found_by_id(raw) from exc
    mood = MoodOption.objects.filter(pk=pk, is_active=True).select_related("condition").first()
    if mood is None:
        raise not_found_by_id(raw)
    _check_depth(reason, depth)
    _scene_here(sheet)
    if reason and mood.condition is not None:
        carried, cap = _levels_open(sheet, mood)
        if cap - carried <= 0:
            raise _refused()
    return PendingMood(mood_id=mood.pk, reason=reason, depth=depth)


def record_pending_mood(sheet: CharacterSheet, pending: PendingMood) -> MoodDeclared:
    """Carry out a ``pending_mood_from`` result once the pose is down.

    Raises:
        InputRefused: as ``declare_mood``; the pose stands.
    """
    mood = MoodOption.objects.select_related("condition").get(pk=pending.mood_id)
    return declare_mood(sheet, mood, reason=pending.reason, depth=pending.depth)


def _feeling_resonance_names(
    sheet: CharacterSheet, conditions: dict[int, ConditionTemplate]
) -> dict[int, tuple[str, ...]]:
    """Condition id -> the names of the resonances in her aura whose feeling it carries.

    A resonance is listed only when the word would really kindle it: it is in her aura, its
    ``feeling`` property is carried by the condition (on its template or one of its stages) and
    an active ``OWN_FEELING`` kindling row reaches it, one that names it or its whole affinity.
    Three reads for all the words, however many there are.
    """
    held = [row.resonance for row in sheet.cached_resonances if row.resonance.feeling_id]
    if held:
        reached = KindlingSituation.objects.filter(
            Q(resonance__in=held) | Q(for_affinity_id__in={r.affinity_id for r in held}),
            situation=Situation.OWN_FEELING,
            is_active=True,
        ).values_list("resonance_id", "for_affinity_id")
        named = {resonance_id for resonance_id, _ in reached if resonance_id is not None}
        affinities = {affinity_id for _, affinity_id in reached if affinity_id is not None}
        held = [r for r in held if r.pk in named or r.affinity_id in affinities]
    if not held or not conditions:
        return {}
    feeling_ids = {resonance.feeling_id for resonance in held}
    carried: dict[int, set[int]] = {}
    for condition_id, property_id in ConditionTemplate.objects.filter(
        pk__in=conditions, properties__in=feeling_ids
    ).values_list("pk", "properties"):
        carried.setdefault(condition_id, set()).add(property_id)
    for condition_id, property_id in ConditionStage.objects.filter(
        condition__in=conditions, properties__in=feeling_ids
    ).values_list("condition_id", "properties"):
        carried.setdefault(condition_id, set()).add(property_id)
    return {
        condition_id: tuple(
            resonance.name for resonance in held if resonance.feeling_id in property_ids
        )
        for condition_id, property_ids in carried.items()
    }


def mood_choices_for(sheet: CharacterSheet) -> list[MoodChoice]:
    """The Feeling row's words for this character, in the staff's order.

    Each active word with what one level costs her (``fatigue_cost_for`` at medium effort,
    which already carries her cost levers), the resonances in her aura it kindles, the depth
    she carries and the cap. A plain word (no condition) has a blank fatigue kind, no cost and
    no cap. The reads are bounded by the number of fatigue kinds, never by the number of words.
    """
    moods = list(MoodOption.objects.filter(is_active=True).select_related("condition"))
    conditions = {mood.condition_id: mood.condition for mood in moods if mood.condition_id}
    depth_by_condition: dict[int, int] = (
        dict(
            get_active_conditions(sheet.character)
            .filter(condition_id__in=list(conditions))
            .values_list("condition_id", "severity")
        )
        if conditions
        else {}
    )
    names = _feeling_resonance_names(sheet, conditions)
    base_cost = get_kindling_config().mood_fatigue_cost
    cost_by_category = {
        category: fatigue_cost_for(sheet, category, base_cost, EffortLevel.MEDIUM)
        for category in {mood.fatigue_category for mood in moods if mood.condition_id}
    }
    return [
        MoodChoice(
            id=mood.pk,
            name=mood.name,
            fatigue_category=mood.fatigue_category if mood.condition_id else "",
            level_cost=cost_by_category.get(mood.fatigue_category, 0) if mood.condition_id else 0,
            description=mood.description,
            resonance_names=names.get(mood.condition_id, ()) if mood.condition_id else (),
            carried=depth_by_condition.get(mood.condition_id, 0) if mood.condition_id else 0,
            cap=mood.condition.max_stacks if mood.condition_id else 0,
        )
        for mood in moods
    ]


__all__ = [
    "clear_free_feelings",
    "declare_mood",
    "end_feelings_with_scene",
    "feelings_felt",
    "mood_choices_for",
    "mood_words",
    "pending_mood_from",
    "record_pending_mood",
]
