"""A declared mood with a reason kindles a resonance (#5614).

A player names what her character feels and why. The word is a ``MoodOption``; with a reason
and a condition on the word, each level of depth lays one stack of that hidden, scene-long
condition, and the condition is what the resonance's feeling reads (``own_feeling_evidence``).
The reason is kept in a ``MoodDeclaration``, because the scene-end sweep deletes the condition's
row. ``declare_mood`` is the one writer: the ``feel`` command, the REST pose and the websocket
pose all call it. It decides neither a condition (``apply_condition`` does) nor fatigue
(``apply_fatigue`` does).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.db.models import Q

from actions.errors import (
    TARGET_UNAVAILABLE_MESSAGE,
    InputRefused,
    not_found_by_id,
)
from world.character_sheets.models import CharacterSheet, MoodOption
from world.conditions.models import ConditionStage, ConditionTemplate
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
from world.magic.services.kindling import declarations_into, get_kindling_config
from world.magic.types.moods import MoodChoice, MoodDeclared, PendingMood

if TYPE_CHECKING:
    from world.conditions.models import ConditionInstance


def _refused() -> InputRefused:
    """The engine's shared line for an act that cannot be done now."""
    return InputRefused(TARGET_UNAVAILABLE_MESSAGE)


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
    for _ in range(wanted):
        result = apply_condition(
            sheet.character, condition, severity=severity + 1, apply_build_rate=False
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
    """Declare ``mood`` for the character, and with a ``reason`` lay its feeling on her.

    A blank reason, or a word with no condition, sets the word only: it is free, kindles
    nothing and leaves a feeling she already carries as it is. Otherwise ``depth`` levels are
    asked for, at most as many as fit under the condition's ``max_stacks`` beside the depth she
    carries. Each level is one ``apply_condition`` call and is charged one
    ``KindlingConfig.mood_fatigue_cost`` of the word's fatigue kind at medium effort (the level
    whose multiplier is 1), so the total is the levels that landed times what
    ``fatigue_cost_for`` gives one level. One ``MoodDeclaration`` records the reason. Nothing
    here refuses because she is tired.

    Raises:
        InputRefused: the shared "cannot be done now" line: a depth below 1, a depth above 1
            with no reason, no level fits under the cap, or none landed. Nothing is written or
            charged, and the word is not changed.
    """
    reason = reason.strip()
    _check_depth(reason, depth)
    condition = mood.condition
    if not reason or condition is None:
        carried, cap = _levels_open(sheet, mood)
        sheet.current_mood = mood
        sheet.save(update_fields=["current_mood"])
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
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    MoodDeclaration.objects.create(
        character_sheet=sheet,
        mood=mood,
        reason=reason,
        depth_added=landed,
        scene=get_active_scene(sheet.character.location),
    )
    # The word is written last, so a failure above leaves the shared sheet as it was.
    sheet.current_mood = mood
    sheet.save(update_fields=["current_mood"])
    return MoodDeclared(
        mood=mood,
        added=landed,
        carried=carried + landed,
        cap=cap,
        fatigue_charged=charged,
        fatigue_kind=mood.fatigue_category,
    )


def _declared_feelings(sheet: CharacterSheet) -> list[ConditionInstance]:
    """The feeling conditions she carries that she declared into, for a word naming each."""
    named = list(
        get_active_conditions(sheet.character, include_suppressed=True)
        .filter(condition__mood_options__isnull=False)
        .distinct()
    )
    hers = declarations_into(sheet, named)
    return [instance for instance in named if instance.pk in hers]


@transaction.atomic
def clear_moods(sheet: CharacterSheet) -> None:
    """Let go of the feelings she declared, then clear the word.

    Only a feeling she declared into goes (``declarations_into``): one a GM laid on her stays,
    and so does a feeling she carries from an earlier scene's declaration she never made again.
    Fatigue is not returned. The word is cleared last, so a failure leaves it as it was.
    """
    for instance in _declared_feelings(sheet):
        remove_condition(sheet.character, instance.condition, include_suppressed=True)
    sheet.current_mood = None
    sheet.save(update_fields=["current_mood"])


def pending_mood_from(sheet: CharacterSheet, params: Mapping[str, Any]) -> PendingMood | None:
    """The mood a pose asked for, checked, or None when it asked for none.

    ``params`` is the action's kwargs or a serializer's validated data: ``mood_id``,
    ``mood_reason`` and ``mood_depth``. Nothing is written.

    Raises:
        InputRefused: the word is unknown or inactive (the shared not-found line), a reason or
            depth came with no word, a depth above 1 came with no reason, or the word is
            already at its cap (the shared "cannot be done now" line).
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
    "clear_moods",
    "declare_mood",
    "mood_choices_for",
    "pending_mood_from",
    "record_pending_mood",
]
