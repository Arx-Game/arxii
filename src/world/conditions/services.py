"""
Condition Service Layer

Provides the interface for applying, removing, and querying conditions on targets.
Handles all interaction processing, modifier calculations, and round-based updates.

Design principles:
- Everything is math (no binary immunity)
- Intensity - Resistance = Net Value
- Bidirectional modifiers (conditions can be good or bad depending on context)
"""

from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
import logging
import math
from operator import attrgetter
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import F, Q, QuerySet, Sum
from django.utils import timezone

from evennia_extensions.cached_property import fill_cold_lists
from flows.constants import EventName
from flows.emit import emit_event
from flows.events.payloads import (
    ConditionAppliedPayload,
    ConditionPreApplyPayload,
    ConditionRemovedPayload,
    ConditionStageChangedPayload,
)
from flows.models.triggers import Trigger
from flows.trigger_handler import fill_trigger_rows
from world.achievements.constants import ConditionEventType
from world.checks.constants import ModifierLane, ModifierSourceKind, size_for_severity
from world.checks.levels import levels_to_points, points_to_level, value_at_level
from world.checks.models import CheckType
from world.checks.modifier_values import (
    ValueTable,
    load_baselines,
    load_taper_rules,
    load_value_table,
)
from world.checks.services import (
    compute_obstacle_rating,
    difficulty_points,
    difficulty_step_points,
    level_opposition,
    perform_check_with_modifiers,
)
from world.checks.types import ModifierBreakdown, ModifierContribution, round_half_up
from world.conditions import severity_meters
from world.conditions.constants import (
    BREAK_FREE_WORDS,
    POISON_CATEGORY_NAME,
    POISON_DAMAGE_TYPE_NAME,
    POISONED_CONDITION_NAME,
    SLOW_POISON_CONDITION_NAME,
    STOPS_CHECK_POINTS,
    TARGET_EFFECT_ALTERATION,
    TARGET_EFFECT_CONDITION,
    TARGET_EFFECT_WOUND,
    TENTHS_PER_LEVEL,
    UNCONSCIOUS_CONDITION_NAME,
    BreakFreeMode,
    BreakFreeOutcome,
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
    DamageTickTiming,
    DurationType,
    ReactiveMoment,
    ResonanceEffectAction,
    SpendNarration,
    StackBehavior,
    TreatmentTargetKind,
)
from world.conditions.exceptions import TreatmentError
from world.conditions.models import (
    BreathHoldConfig,
    BreathHoldDurationAward,
    CapabilityType,
    ConditionCapabilityEffect,
    ConditionCategory,
    ConditionCheckModifier,
    ConditionConditionInteraction,
    ConditionDamageDealtModifier,
    ConditionDamageInteraction,
    ConditionDamageOverTime,
    ConditionInstance,
    ConditionInstanceDetection,
    ConditionModifierEffect,
    ConditionResistanceModifier,
    ConditionResonanceEffect,
    ConditionStage,
    ConditionStageOnEntry,
    ConditionTemplate,
    DamageType,
    SettleConfig,
    TreatmentAttempt,
    TreatmentTemplate,
)
from world.conditions.sight import is_sight
from world.conditions.types import (
    AdvancementOutcome,
    AdvancementResistFailureKind,
    ApplyConditionResult,
    BreakFreeResult,
    BulkConditionApplication,
    CapabilityStatus,
    CastApplied,
    CheckModifierResult,
    ChronicTickSummary,
    ConditionCapabilityContribution,
    ConditionStageAdvanceCheckPayload,
    DamageInteractionResult,
    DecayTickSummary,
    InteractionResult,
    PendingInteractionResult,
    PlaceCastScope,
    ResistanceModifierResult,
    RoundTickResult,
    SettledTickSummary,
    SeverityAdvanceResult,
    SeverityDecayResult,
    TreatmentContext,
    TreatmentOutcome,
)
from world.game_clock.services import get_ic_now
from world.mechanics.constants import (
    CONDITION_CONTROL_PERCENT_CATEGORY_NAME,
    CONDITION_FADE_PERCENT_CATEGORY_NAME,
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
    CONDITION_PENALTY_PERCENT_CATEGORY_NAME,
)
from world.mechanics.derived_amounts import DerivedInputs, derived_amount
from world.mechanics.levers import scale_by_percent
from world.mechanics.meters import keys as meter_keys, start_over
from world.mechanics.models import ModifierTarget
from world.scenes.level_services import level_for_character_scene, level_of

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.errors import InputRefused
    from actions.round_context import RoundContext
    from world.character_sheets.models import CharacterSheet
    from world.checks.types import ExtraTraitTerm
    from world.conditions.handlers import ConditionHandler
    from world.covenants.models import CovenantRole
    from world.covenants.perks.context import SituationContext
    from world.items.models import ItemInstance
    from world.magic.models import PendingAlteration, Technique, Thread
    from world.magic.services.healing import CastRoll
    from world.magic.types.place_conditions import PlaceTest
    from world.magic.types.pull import PullActionContext
    from world.scenes.models import Persona, Scene
    from world.traits.models import CheckOutcome
    from world.vitals.models import Wound

logger = logging.getLogger(__name__)

# Timing constants
SECONDS_PER_ROUND = 6
# Out-of-combat cooldown for shake-off attempts (break-free + wake).
# 60s paces freeform RP; combat rounds gate at one-per-round via in_combat_tick.
FREEFORM_RESIST_COOLDOWN_SECONDS = 60


def _invalidate_condition_handler(target: "ObjectDB") -> None:  # noqa: OBJECTDB_PARAM
    """Invalidate the target's cached conditions handler.

    ``conditions`` is installed as a ``cached_property`` on ``ObjectParent``
    so every typeclassed object (Character, Room, Exit, Object) exposes the
    handler.  However, a ``ConditionInstance.target`` FK accessor resolved on
    an identity-map MISS returns a bare ``ObjectDB`` instance — Django skips
    the typeclass lookup and returns the base model, which does not go through
    ``ObjectParent``'s MRO and therefore does NOT have ``.conditions``.
    In that case there is no cached handler to invalidate, so silently skipping
    is correct (not a swallowed bug).  ``hasattr`` is the right guard here —
    it is NOT a getattr-literal and carries no linter suppression.
    """
    if hasattr(target, "conditions"):
        target.conditions.invalidate()


# =============================================================================
# Core Service Functions
# =============================================================================


def resolved_damage_type(damage_type: "DamageType | None") -> "DamageType | None":
    """The damage type a hit really is: untyped damage is Physical (#4742).

    Code finds the Physical row through ``VitalsConsequenceConfig.physical_damage_type``,
    never by name. Every damage seam calls this at entry so resistance, cover, property
    bonuses, damage interactions and consequence pools all see Physical. Returns None
    only when the hit is untyped and no Physical row is configured (an empty database).
    """
    if damage_type is not None:
        return damage_type
    from world.vitals.services import get_vitals_consequence_config  # noqa: PLC0415

    return get_vitals_consequence_config().physical_damage_type


def get_settle_config() -> SettleConfig:
    """Return the SettleConfig singleton (pk=1), creating it lazily on first call.

    Holds how out-of-combat time settles round-based effects (#4120). Configure via
    the Django admin.
    """
    cfg = SettleConfig.objects.cached_singleton()
    if cfg is None:
        cfg, _ = SettleConfig.objects.get_or_create(pk=1)
    return cfg


def get_breath_hold_config() -> BreathHoldConfig:
    """Return the BreathHoldConfig singleton (pk=1), creating it lazily (#4741)."""
    cfg = BreathHoldConfig.objects.cached_singleton()
    if cfg is None:
        cfg, _ = BreathHoldConfig.objects.get_or_create(pk=1)
    return cfg


def breath_hold_rounds(target: "ObjectDB") -> int | None:  # noqa: OBJECTDB_PARAM
    """Roll *target*'s breath check and return how many rounds she can hold it (#4741).

    The outcome tier picks ``BreathHoldDurationAward.rounds``. Returns None when no
    breath check is configured, the roll has no outcome tier, or the tier has no
    row; the caller then uses the condition's own default rounds.
    """
    config = get_breath_hold_config()
    if config.check_type_id is None:
        return None
    result = perform_check_with_modifiers(
        character=target,
        check_type=config.check_type,
        target_difficulty=difficulty_points(config.target_difficulty_level),
    )
    if result.outcome is None:
        return None
    award = BreathHoldDurationAward.objects.filter(outcome_tier=result.outcome).first()
    return award.rounds if award is not None else None


def held_breath_instances(target: "ObjectDB") -> list[ConditionInstance]:  # noqa: OBJECTDB_PARAM
    """The bearer's active conditions that last only while she holds her breath."""
    # Suppressed holds count too: breathing (or a cough) ends a suppressed smoke form,
    # rather than letting it return when the suppression lapses.
    return [
        i
        for i in get_active_conditions(target, include_suppressed=True)
        if i.condition.holds_breath
    ]


def take_breath(target: "ObjectDB") -> list[ConditionTemplate]:  # noqa: OBJECTDB_PARAM
    """She breathes: every held-breath condition on her ends (#4741).

    The one way a held breath ends early, whether she chose it (``TakeBreathAction``)
    or was made to (a ``breaks_held_breath`` condition landing). Never applies the
    condition's ``breath_runs_out_condition``: she breathed, so it did not run out.
    Returns the templates that ended.
    """
    ended: list[ConditionTemplate] = []
    for instance in held_breath_instances(target):
        template = instance.condition
        if remove_condition(target, template, remove_all_stacks=True, include_suppressed=True):
            ended.append(template)
    return ended


def breathes_it(target: "ObjectDB", template: ConditionTemplate) -> bool:  # noqa: OBJECTDB_PARAM
    """Whether *target* breathes what a held-breath condition holds out (#5350).

    The template names the capability that breathes it (``breathed_with``, water breathing for
    being underwater), and the target's level in it is above 0. A template naming none is
    breathed by nobody, so a smoke form still costs every bearer her breath. A water breather
    gets no countdown: no breath roll when the condition lands, and nothing runs out.
    """
    if template.breathed_with_id is None:
        return False
    sheet = _sheet_or_none(target)
    if sheet is None:
        return False
    return get_effective_capability_level(sheet, template.breathed_with) > 0


def _breath_ran_out(target: "ObjectDB", expired: ConditionInstance) -> None:  # noqa: OBJECTDB_PARAM
    """A held breath expired on its own: apply what running out means (#4741).

    Nothing runs out for a bearer who breathes what the condition holds out (#5350). What
    follows keeps who laid the held breath when it can end in death (#5664).
    """
    template = expired.condition
    if breathes_it(target, template):
        return
    if template.holds_breath and template.breath_runs_out_condition_id is not None:
        follows = template.breath_runs_out_condition
        apply_condition(target, follows, **_inherited_cause(expired, follows))


def _inherited_cause(parent: ConditionInstance, follows: ConditionTemplate) -> dict[str, Any]:
    """The source and strength a condition that ``parent`` leads to is applied with (#5664).

    One that can end in death is the parent's harm, so it keeps the parent's source. The
    strength is the parent's in every case (#6100).
    """
    strength = {
        "modifier_level": parent.modifier_level,
        "modifier_size": parent.modifier_size,
    }
    if parent.source_character is None or not can_end_in_death(follows):
        return strength
    return {
        **strength,
        "source_character": parent.source_character,
        "source_technique": parent.source_technique,
        # The face worn when the parent was laid, not the one worn now (#5403).
        "source_persona": parent.source_persona,
    }


def _rounds_for_application(template: ConditionTemplate, params: "_ApplyConditionParams") -> int:
    """Rounds for a new or refreshed instance: the breath roll for a held breath.

    A bearer who breathes it rolls no breath check (#5350): the condition keeps its own rounds.
    """
    if template.holds_breath and not breathes_it(params.target, template):
        rounds = breath_hold_rounds(params.target)
        if rounds is not None:
            return rounds
    return params.duration_rounds or template.default_duration_value


def _not_suppressed_q() -> Q:
    """Filter for condition instances that are not (or are no longer) suppressed."""
    return Q(is_suppressed=False) | Q(
        suppressed_until__isnull=False, suppressed_until__lt=timezone.now()
    )


def in_force_q() -> Q:
    """Filter for condition instances that act on their bearer: not suppressed, not faded.

    A condition that faded to nothing (``resolved_at``) is over everywhere (#5888). Its row
    stays for the next application to reuse. The Python form is
    ``world.conditions.handlers.is_active_at``.
    """
    return Q(resolved_at__isnull=True) & _not_suppressed_q()


def _lazily_expired(instances: "Sequence[ConditionInstance]") -> list[ConditionInstance]:
    """The in-game-time instances among ``instances`` whose expiry has passed (#2537)."""
    now = timezone.now()
    return [
        inst
        for inst in instances
        if inst.expires_at is not None
        and now >= inst.expires_at
        and inst.condition.default_duration_type == DurationType.INGAME_TIME
    ]


def get_active_conditions(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    *,
    category: "ConditionCategory | None" = None,
    condition: ConditionTemplate | None = None,
    include_suppressed: bool = False,
    include_faded: bool = False,
) -> QuerySet[ConditionInstance]:
    """
    Get active condition instances on a target.

    Args:
        target: The ObjectDB instance to query
        category: Filter to specific category instance
        condition: Filter to specific condition template instance
        include_suppressed: Include suppressed conditions
        include_faded: Include rows that faded to nothing, for a caller that reuses or
            clears one. A faded condition is otherwise over.

    Returns:
        QuerySet of active ConditionInstance objects
    """
    qs = ConditionInstance.objects.filter(target=target).select_related(
        "condition",
        "condition__category",
        "current_stage",
        "source_item__template",
    )

    # Keep in sync with world.conditions.handlers.is_active_at in handlers.py
    if not include_faded:
        qs = qs.filter(resolved_at__isnull=True)

    if not include_suppressed:
        qs = qs.filter(_not_suppressed_q())

    if category:
        qs = qs.filter(condition__category=category)

    if condition:
        qs = qs.filter(condition=condition)

    # #2537: lazy IC-time expiry. Remove any instances whose expires_at has
    # passed before returning them as "active", through ``end_conditions`` (not
    # remove_condition, which calls back into this function).
    #
    # Only sweep conditions whose template duration_type is INGAME_TIME.
    # The ``expires_at`` field is also used by the wake-arc system
    # (``_stamp_unconscious_wake_deadline``) as a force-wake backstop on
    # conditions with OTHER duration types (e.g. Unconscious, which is
    # UNTIL_CURED). Sweeping those would remove them before the wake system
    # can process the guaranteed-wake deadline (#2287).
    instances = list(qs)
    if instances:
        expired = _lazily_expired(instances)
        if expired:
            end_conditions(expired)
            # Re-query to exclude removed instances. pk__in is already filtered
            # (derived from the post-filter instances list above), so the
            # category/condition/suppressed filters don't need re-applying.
            surviving_pks = [inst.pk for inst in instances if inst not in expired]
            qs = ConditionInstance.objects.filter(pk__in=surviving_pks).select_related(
                "condition", "condition__category", "current_stage", "source_item__template"
            )

    return qs


def condition_template_named(name: str) -> ConditionTemplate | None:
    """The condition template called ``name``, or None when no such template exists.

    Read off the whole template catalog, which is loaded once, so a repeat call costs no
    query (#5557).
    """
    for template in ConditionTemplate.objects.cached_all():
        if template.name == name:
            return template
    return None


def has_condition(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    condition: ConditionTemplate,
    *,
    include_suppressed: bool = False,
) -> bool:
    """
    Check if target has a specific condition.

    Args:
        target: The ObjectDB instance
        condition: ConditionTemplate instance
        include_suppressed: Count suppressed conditions

    Returns:
        True if condition is present
    """
    return get_active_conditions(
        target, condition=condition, include_suppressed=include_suppressed
    ).exists()


def get_condition_instance(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    condition: ConditionTemplate,
    *,
    include_suppressed: bool = False,
    include_faded: bool = False,
) -> ConditionInstance | None:
    """
    Get a specific condition instance on a target.

    Args:
        target: The ObjectDB instance
        condition: ConditionTemplate instance
        include_suppressed: Include suppressed conditions in search
        include_faded: Include a row that faded to nothing (see ``get_active_conditions``)

    Returns:
        ConditionInstance or None
    """
    return get_active_conditions(
        target,
        condition=condition,
        include_suppressed=include_suppressed,
        include_faded=include_faded,
    ).first()


def is_intangible(target: "ObjectDB") -> bool:  # noqa: OBJECTDB_PARAM
    """True if *target* holds any active intangibility condition.

    Mirrors the derive-on-read pattern: aggregate over the bearer's active,
    non-suppressed, unresolved ConditionInstances whose category grants
    intangibility. Read by held ground: an intangible PC blocks nobody. It no
    longer gates targeting (#4742); incorporeal protection is resistance.
    """
    return target.condition_instances.filter(
        in_force_q(), condition__category__grants_intangibility=True
    ).exists()


def is_concealed(target: "ObjectDB") -> bool:  # noqa: OBJECTDB_PARAM
    """True if *target* holds any active perception-concealing condition.

    Mirrors is_intangible's derive-on-read pattern (#1225). It reads the handler's cached
    rows, so the several checks one move makes cost one query at most (#5534).
    """
    handler = _conditions_handler(target)
    if handler is not None:
        return bool(_concealing_rows(handler))
    return active_concealments(target).exists()


def can_perceive(actor: "ObjectDB", target: "ObjectDB") -> bool:  # noqa: OBJECTDB_PARAM
    """Whether *actor* can perceive *target*.

    Co-located (the pre-#1225 MVP baseline, unchanged), and either target carries no
    active concealing condition or actor's sheet has detected every concealing
    instance currently active on target (per-observer, not blanket — #1225).
    """
    if target.location not in (actor.location, actor):
        return False
    return passes_concealment_check(actor, target)


def passes_concealment_check(
    actor: "ObjectDB",  # noqa: OBJECTDB_PARAM
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
) -> bool:
    """Check concealment after the caller has established readable spatial scope.

    This does not check location, enclosing objects or equipment layers, and does
    not grant permission to act. It never records detection.

    Args:
        actor: The observer whose detection membership is checked.
        target: The object within the caller's independently validated scope.

    Returns:
        True if no active concealment exists or the observer has detected every
        active concealment instance on the target. False for a secret exit the
        observer has not found (#6300).
    """
    from evennia_extensions.services.exits import is_unfound_secret  # noqa: PLC0415

    if target.destination is not None and is_unfound_secret(target, actor):
        return False
    handler = _conditions_handler(target)
    if handler is None:
        concealments = active_concealments(target)
        if not concealments.exists():
            return True
        actor_sheet = actor.character_sheet
        if actor_sheet is None:
            return False
        return not concealments.exclude(detected_by=actor_sheet).exists()
    # The target's own rows, filtered in Python, so a repeat read costs nothing (#5403).
    concealing = _concealing_rows(handler)
    if not concealing:
        return True
    actor_sheet = actor.character_sheet
    if actor_sheet is None:
        return False
    return len(_detected_by(actor_sheet, concealing)) == len(concealing)


def _detected_by(actor_sheet: "CharacterSheet", rows: list[ConditionInstance]) -> set[int]:
    """The pks among ``rows`` that ``actor_sheet`` has pierced.

    Each row's ``cached_detections`` holds who pierced it, popped by every write to
    ``detected_by`` (#5403). Rows not read since their last change are filled together in
    one query, so a repeat look reads nothing.
    """
    fill_cold_lists(
        rows,
        "cached_detections",
        lambda pks: (
            (detection.conditioninstance_id, detection)
            for detection in ConditionInstanceDetection.objects.filter(conditioninstance_id__in=pks)
        ),
    )
    return {
        row.pk
        for row in rows
        if any(d.charactersheet_id == actor_sheet.pk for d in row.cached_detections)
    }


def _conditions_handler(target: "ObjectDB") -> "ConditionHandler | None":  # noqa: OBJECTDB_PARAM
    """The target's condition handler, or None for a bare ObjectDB with no typeclass."""
    from typeclasses.mixins import ObjectParent  # noqa: PLC0415

    return target.conditions if isinstance(target, ObjectParent) else None


def _concealing_rows(handler: "ConditionHandler") -> list[ConditionInstance]:
    """The handler's active perception-concealing rows: the ``_concealing`` filter in Python."""
    from world.conditions.handlers import is_active_at  # noqa: PLC0415

    now = timezone.now()
    return [
        row
        for row in handler._rows  # noqa: SLF001 - the rows, unfiltered by suppression
        if row.pk and row.condition.category.conceals_from_perception and is_active_at(row, now)
    ]


def register_detection(
    observer_sheet: "CharacterSheet",
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
) -> None:
    """Record that observer_sheet has pierced target's active concealment(s) (#1225)."""
    reveal_concealment_to(target, [observer_sheet])


def reveal_concealment_to(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    observer_sheets: Iterable["CharacterSheet"],
) -> None:
    """Let each of ``observer_sheets`` perceive ``target`` through its active concealment.

    The one writer of ``detected_by``: a Search that pierces a hider (``register_detection``)
    and a hider who lets allies see them (#5534) both write here. Every reader of concealment
    (``passes_concealment_check``, ``can_perceive``, the batched ``concealed_from``) then
    agrees with no reader changed. The rows are the target's active concealments now, so a
    concealment that ends takes its list with it and a new one starts empty.
    """
    sheets = list(observer_sheets)
    if not sheets:
        return
    for instance in active_concealments(target):
        instance.detected_by.add(*sheets)


def has_unseen_presence(
    room: "ObjectDB",  # noqa: OBJECTDB_PARAM - a room has no narrower model here
    viewer: "ObjectDB | None",  # noqa: OBJECTDB_PARAM - whoever is looking, if anyone
    *,
    leaving: "ObjectDB | None" = None,  # noqa: OBJECTDB_PARAM - a person, an item or a companion
) -> bool:
    """Whether ``room`` holds someone ``viewer`` cannot perceive (#3288, #5534).

    The one source of the nameless presence marker: the web room panel's
    ``has_unseen_presence``, the scene badge, the scene page and the telnet room text all
    read it. It means "someone here is hidden from you", never who, by the same
    ``concealed_from`` rule that decides who is listed: the hider is never hidden from
    himself, and a person he has let see him (``reveal_concealment_to``) is not told of him.
    A viewer of ``None`` (an account with no character here) has detected nobody. ``leaving``
    is somebody on the way out, still among the contents while the move runs (#5774).
    """
    sheet = viewer.character_sheet if viewer is not None else None
    others = [
        occupant.pk
        for occupant in room.contents
        if occupant.pk and occupant != viewer and occupant is not leaving
    ]
    return bool(others) and bool(concealed_from(sheet, others))


def _refresh_room_if_concealing(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    condition: ConditionTemplate,
) -> None:
    """Push fresh room state when a concealing condition starts or ends (#1225, #5534).

    Every path that applies, removes, suppresses, expires or restores a condition calls
    this, so the occupant list and the nameless presence marker change for everyone in
    the room the moment the concealment does, whatever caused it. The target's cached
    rows are dropped first so the push reads the change.
    """
    if not condition.category.conceals_from_perception:
        return
    location = target.location
    if location is None or not hasattr(location, "_broadcast_room_state"):
        return
    _invalidate_condition_handler(target)
    location._broadcast_room_state()  # noqa: SLF001


def _concealing(instances: QuerySet[ConditionInstance]) -> QuerySet[ConditionInstance]:
    """The active perception-concealing instances among ``instances``: the one filter that
    ``active_concealments`` and ``concealed_from`` share."""
    return instances.filter(in_force_q(), condition__category__conceals_from_perception=True)


def active_concealments(target: "ObjectDB") -> QuerySet[ConditionInstance]:  # noqa: OBJECTDB_PARAM
    return _concealing(target.condition_instances.all())


def concealed_from(
    actor_sheet: "CharacterSheet | None", target_ids: Iterable[int]
) -> frozenset[int]:
    """The ids among ``target_ids`` that ``actor_sheet`` cannot perceive, free on a repeat.

    The batched form of ``passes_concealment_check``: a target is unseen while it carries an
    active concealing condition (the ``active_concealments`` filter) that the observer has
    not detected (#1225). An observer with no sheet has detected nothing.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    from world.conditions.handlers import fill_condition_rows  # noqa: PLC0415

    ids = list(target_ids)
    # A target in memory answers from its own rows, read for all of them in one query the
    # first time, so a repeat read is free (#5403).
    handlers = {}
    unread: list[int] = []
    for target_id in ids:
        target = ObjectDB.get_cached_instance(target_id)
        handler = _conditions_handler(target) if target is not None else None
        if handler is None:
            unread.append(target_id)
        else:
            handlers[target_id] = handler
    fill_condition_rows(list(handlers.values()))
    concealing_by_target = {
        target_id: rows
        for target_id, handler in handlers.items()
        if (rows := _concealing_rows(handler))
    }
    every_row = [row for rows in concealing_by_target.values() for row in rows]
    pierced = _detected_by(actor_sheet, every_row) if actor_sheet and every_row else set()
    unseen = {
        target_id
        for target_id, rows in concealing_by_target.items()
        if any(row.pk not in pierced for row in rows)
    }
    if unread:
        concealing = _concealing(ConditionInstance.objects.filter(target_id__in=unread))
        if actor_sheet is not None:
            concealing = concealing.exclude(detected_by=actor_sheet)
        unseen.update(concealing.values_list("target_id", flat=True))
    return frozenset(unseen)


def _resolve_source_vow_anchor(
    source_character: "ObjectDB | None",  # noqa: OBJECTDB_PARAM
) -> "CovenantRole | None":
    """Resolve the applier's engaged-vow anchor for ``ConditionInstance.source_vow`` (#2643).

    The FIRST of ``character.covenant_roles.currently_engaged_roles()`` determines the
    vow key (list order today; a deliberately-chosen "primary vow" concept is a
    #2536-family follow-up, not built here). Its ANCHOR — ``parent_role`` when the
    engaged role resolved to a sub-role, else the role itself — is stamped, never the
    resolved sub-role, matching Thread's ``target_covenant_role_id`` anchor convention
    (a resonance-specialized sub-role is a read-time view, not a distinct vow key).

    Returns ``None`` when there is no source character, the character has no
    ``covenant_roles`` handler (not a real Character typeclass instance — e.g. some
    test doubles), the character has no ``CharacterSheet`` at all (NPCs, unfinalized
    characters — the handler's row-fetch requires one), or the character has no
    currently-engaged role.
    """
    if source_character is None:
        return None
    try:
        roles = source_character.covenant_roles.currently_engaged_roles()
    except AttributeError:
        # Not a real Character typeclass instance (no covenant_roles handler) —
        # some test doubles.
        return None
    except ObjectDoesNotExist:
        # No CharacterSheet (e.g. an NPC-backed or not-yet-finalized caster) — no
        # engaged role is derivable, mirroring every other "no sheet -> no vow" path.
        return None
    if not roles:
        return None
    first = roles[0]
    return first.parent_role or first


@dataclass
class _ApplyConditionParams:
    """Parameters for applying a condition (reduces argument count)."""

    target: "ObjectDB"  # noqa: OBJECTDB_PARAM
    severity: int = 1
    duration_rounds: int | None = None
    stack_count: int = 1
    source_character: "ObjectDB | None" = None
    source_technique: "Technique | None" = None
    # The face the source wore, for a row inherited from an earlier one; None reads the face
    # worn when the row is saved.
    source_persona: "Persona | None" = None
    source_description: str = ""
    source_vow: "CovenantRole | None" = None
    soulfray_consented: bool = False
    source_item: "ItemInstance | None" = None
    cast_success_level: int | None = None
    # #5403: this cast already applied this condition to this target, so this is a later row
    # of the same cast.
    rides_cast: bool = False
    # Interaction rows already fired for this application and what it led to (#5854).
    fired_rows: set[int] = field(default_factory=set)
    laid_by_place: bool = False
    # The strength this application passes along (#4594, #6100): see ``apply_condition``.
    modifier_level: int | None = None
    modifier_size: int | None = None
    modifier_vow_level: int | None = None
    modifier_vow_tenths: int | None = None

    @property
    def giver_ends_it(self) -> bool:
        """See ``_giver_ends_it``."""
        return self.laid_by_place or self.source_item is not None


@dataclass
class _BulkConditionContext:
    """Pre-fetched data for bulk condition application.

    Holds all DB-fetched state needed by _apply_single, avoiding per-call queries.
    """

    # target_id -> list of active ConditionInstance
    active_instances_by_target: dict[int, list[ConditionInstance]] = field(default_factory=dict)
    # (target_id, condition_id) -> ConditionInstance or None
    existing_pairs: dict[tuple[int, int], ConditionInstance] = field(default_factory=dict)
    # All prevention interactions for the template set
    prevention_interactions: list[ConditionConditionInteraction] = field(default_factory=list)
    # All application interactions for the template set
    application_interactions: list[ConditionConditionInteraction] = field(default_factory=list)
    # What the context was built from, so it can be built again
    targets: list["ObjectDB"] = field(default_factory=list)  # noqa: OBJECTDB_PARAM
    templates: list[ConditionTemplate] = field(default_factory=list)

    def reload(self) -> None:
        """Read everything again, after a result condition was applied outside this context."""
        vars(self).update(vars(_build_bulk_context(self.targets, self.templates)))

    def get_existing_instance(
        self,
        target_id: int,
        condition_id: int,
    ) -> ConditionInstance | None:
        return self.existing_pairs.get((target_id, condition_id))

    def present_instances(self, target_id: int) -> list[ConditionInstance]:
        """What is on the target now: nothing timed past its end or faded to nothing (#5854)."""
        active = [
            i for i in self.active_instances_by_target.get(target_id, []) if i.resolved_at is None
        ]
        expired = _lazily_expired(active)
        return [i for i in active if i not in expired]

    def forget_spent_instances(self, target_id: int) -> None:
        """Drop instances deleted since the batch was fetched (#4584).

        A resist roll inside the batch can spend a once-only ward
        (``spend_contributing_conditions``). The identity map hands the same object to
        the spend, whose delete sets ``pk`` to None, so the stale entry is found by that.
        Without this a later item in the batch would still see the spent ward as active:
        as a prevention match, an interaction partner, or a row to stack onto.
        """
        instances = self.active_instances_by_target.get(target_id)
        if not instances:
            return
        spent = [i for i in instances if i.pk is None]
        if not spent:
            return
        self.active_instances_by_target[target_id] = [i for i in instances if i.pk is not None]
        for inst in spent:
            key = (target_id, inst.condition_id)
            if self.existing_pairs.get(key) is inst:
                self.existing_pairs.pop(key)


def _build_bulk_context(
    targets: list["ObjectDB"],  # noqa: OBJECTDB_PARAM
    templates: list[ConditionTemplate],
) -> _BulkConditionContext:
    """Batch-fetch all data needed for applying conditions to multiple targets.

    One query per data type instead of per (target, condition) pair.
    """
    target_ids = [t.pk for t in targets]
    template_ids = [t.pk for t in templates]

    # 1. Every condition row on every target (1 query). A suppressed one takes no part
    # in any rule, but it is still the bearer's one row for its condition, so another
    # application lands on it and it stays suppressed.
    rows = list(
        ConditionInstance.objects.filter(target_id__in=target_ids).select_related(
            "condition", "condition__category", "current_stage"
        )
    )
    now = timezone.now()
    all_instances = [
        row
        for row in rows
        if not row.is_suppressed
        or (row.suppressed_until is not None and row.suppressed_until < now)
    ]

    active_by_target: dict[int, list[ConditionInstance]] = {}
    for inst in all_instances:
        active_by_target.setdefault(inst.target_id, []).append(inst)

    # 2. Build existing pairs from every row (no extra query — m3 fix)
    existing_pairs: dict[tuple[int, int], ConditionInstance] = {
        (inst.target_id, inst.condition_id): inst
        for inst in rows
        if inst.condition_id in template_ids
    }

    # 3. All prevention interactions involving these templates (1 query with Q OR)
    # Include template_ids so intra-batch template interactions are detected
    all_condition_ids = {i.condition_id for i in all_instances} | set(template_ids)
    prevention_interactions = list(
        ConditionConditionInteraction.objects.filter(
            Q(
                condition_id__in=all_condition_ids,
                other_condition_id__in=template_ids,
                trigger=ConditionInteractionTrigger.ON_OTHER_APPLIED,
                outcome=ConditionInteractionOutcome.PREVENT_OTHER,
            )
            | Q(
                condition_id__in=template_ids,
                other_condition_id__in=all_condition_ids,
                trigger=ConditionInteractionTrigger.ON_SELF_APPLIED,
                outcome=ConditionInteractionOutcome.PREVENT_SELF,
            )
            | Q(
                condition_id__in=all_condition_ids,
                other_condition_id__in=template_ids,
                trigger=ConditionInteractionTrigger.WHILE_BOTH_PRESENT,
                outcome=ConditionInteractionOutcome.PREVENT_OTHER,
            )
            | Q(
                condition_id__in=template_ids,
                other_condition_id__in=all_condition_ids,
                trigger=ConditionInteractionTrigger.WHILE_BOTH_PRESENT,
                outcome=ConditionInteractionOutcome.PREVENT_SELF,
            )
        )
        .select_related("condition", "other_condition")
        .order_by("-priority", "pk")
    )

    # 4. All application interactions involving these templates (1 query)
    application_interactions = list(
        ConditionConditionInteraction.objects.filter(
            Q(
                condition_id__in=template_ids,
                other_condition_id__in=all_condition_ids,
                trigger=ConditionInteractionTrigger.ON_SELF_APPLIED,
            )
            | Q(
                condition_id__in=all_condition_ids,
                other_condition_id__in=template_ids,
                trigger=ConditionInteractionTrigger.ON_OTHER_APPLIED,
            )
            | Q(
                Q(condition_id__in=template_ids, other_condition_id__in=all_condition_ids)
                | Q(condition_id__in=all_condition_ids, other_condition_id__in=template_ids),
                trigger=ConditionInteractionTrigger.WHILE_BOTH_PRESENT,
            )
        )
        .select_related("condition", "other_condition", "result_condition__category")
        .order_by("-priority", "pk")
    )

    return _BulkConditionContext(
        active_instances_by_target=active_by_target,
        existing_pairs=existing_pairs,
        prevention_interactions=prevention_interactions,
        application_interactions=application_interactions,
        targets=targets,
        templates=templates,
    )


def _interaction_fires(
    interaction: ConditionConditionInteraction, incoming_id: int, present_ids: set[int]
) -> bool:
    """Whether ``interaction`` fires as ``incoming_id`` arrives on a bearer of ``present_ids``.

    The row belongs to ``condition`` and names ``other_condition``. "When this condition is
    applied" is the first arriving on a bearer of the second, "When other condition is
    applied" is the reverse, and "While both are present" is either (#5854).
    """
    owner_arrives = (
        interaction.condition_id == incoming_id and interaction.other_condition_id in present_ids
    )
    other_arrives = (
        interaction.other_condition_id == incoming_id and interaction.condition_id in present_ids
    )
    if interaction.trigger == ConditionInteractionTrigger.ON_SELF_APPLIED:
        return owner_arrives
    if interaction.trigger == ConditionInteractionTrigger.ON_OTHER_APPLIED:
        return other_arrives
    return owner_arrives or other_arrives


def _check_prevention_from_context(
    target_id: int,
    incoming_condition: ConditionTemplate,
    ctx: _BulkConditionContext,
) -> ConditionTemplate | None:
    """Check prevention using pre-fetched interactions."""
    active_condition_ids = {i.condition_id for i in ctx.present_instances(target_id)}
    for interaction in ctx.prevention_interactions:
        if not _interaction_fires(interaction, incoming_condition.pk, active_condition_ids):
            continue
        # "Existing prevents incoming"
        if (
            interaction.outcome == ConditionInteractionOutcome.PREVENT_OTHER
            and interaction.other_condition_id == incoming_condition.pk
        ):
            return interaction.condition
        # "Incoming self-prevents"
        if (
            interaction.outcome == ConditionInteractionOutcome.PREVENT_SELF
            and interaction.condition_id == incoming_condition.pk
        ):
            return interaction.other_condition
    return None


def loss_of_self_terms(template: ConditionTemplate) -> "tuple[ExtraTraitTerm, ...]":
    """The skills a resist or break-free roll adds for ``template``, usually none.

    Only a template whose category is marked ``adds_loss_of_self_skills`` (corruption,
    atavism, possession) adds the skills staff mapped to Resisting loss of self (#4450).
    Every other condition rolls exactly as before. ``magic_skills`` is imported here
    because the magic services import this module.
    """
    if not template.category.adds_loss_of_self_skills:
        return ()
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415

    return activity_skill_terms(MagicActivity.RESISTING_LOSS_OF_SELF)


def struggle_situation(
    character: "ObjectDB",  # noqa: OBJECTDB_PARAM - any body that rolls; resolved to a sheet
    *,
    target: "ObjectDB | None" = None,  # noqa: OBJECTDB_PARAM - the person the roll is for
) -> "SituationContext | None":
    """The situation a struggle roll is made in, so covenant perks reach it (#5353, #5354).

    The struggle rolls are Break Free, Rally, the resist as a condition is applied, a pact's
    resist and feeding restraint. Each passes this to ``perform_check_with_modifiers`` the way
    an attack passes its own, so a vow perk that answers the roller's checks answers these
    too. ``resolution`` is her live round when she is in one (combat or a danger round), so
    a perk about the fight holds in a fight and never outside it. ``target`` is the person a
    Rally is for. None for a body with no sheet, which takes no perks.
    """
    from actions.round_context import get_active_round_context  # noqa: PLC0415
    from world.covenants.perks.context import SituationContext  # noqa: PLC0415

    sheet = _resolve_character_sheet_for_target(character)
    if sheet is None:
        return None
    target_sheet = _resolve_character_sheet_for_target(target) if target is not None else None
    return SituationContext(
        holder=sheet,
        subject=sheet,
        target=target_sheet,
        resolution=get_active_round_context(sheet),
    )


def _application_lands_percent(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    template: ConditionTemplate,
) -> int:
    """How much of *template* lands on *target*, as a percent of its severity (#5353).

    Rolls the target's own resist_check_type against resist_difficulty_level and reads the
    ``ApplicationResistAward`` row for the outcome: 0 blocks it, 100 lands it in full, and
    a share between lands it at lower severity. resist_check_type=None (the default) means
    unconditional application: 100, with no roll. A combat opponent makes no resist roll
    either: only players roll, and an NPC is a target (#5424).
    """
    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.conditions.struggle_outcomes import application_resist_for  # noqa: PLC0415

    if template.resist_check_type is None:
        return 100
    if CombatOpponent.objects.filter(objectdb=target).exists():
        return 100
    result = perform_check_with_modifiers(
        character=target,
        check_type=template.resist_check_type,
        target_difficulty=difficulty_points(template.resist_difficulty_level),
        extra_traits=loss_of_self_terms(template),
        situation_ctx=struggle_situation(target),
    )
    return application_resist_for(result.outcome, int(result.success_level)).lands_percent


def _landed_severity(severity: int, percent: int) -> int:
    """The severity that lands at ``percent`` of ``severity``; a share at all lands at 1+."""
    return math.ceil(severity * percent / 100)


#: The outcomes that put ``result_condition`` on the bearer.
_RESULT_OUTCOMES = (
    ConditionInteractionOutcome.MERGE,
    ConditionInteractionOutcome.TRANSFORM_SELF,
)


def _interaction_takes(interaction: ConditionConditionInteraction) -> set[int]:
    """The conditions ``interaction`` takes off the bearer when it fires."""
    owner, other = interaction.condition_id, interaction.other_condition_id
    outcome = interaction.outcome
    if outcome == ConditionInteractionOutcome.REMOVE_SELF:
        return {owner}
    if outcome == ConditionInteractionOutcome.REMOVE_OTHER:
        return {other}
    if outcome == ConditionInteractionOutcome.REMOVE_BOTH:
        return {owner, other}
    if interaction.result_condition_id is None:
        # A transform or merge row with nothing to become does nothing.
        return set()
    if outcome == ConditionInteractionOutcome.MERGE:
        return {owner, other}
    if outcome == ConditionInteractionOutcome.TRANSFORM_SELF:
        return {owner}
    return set()


def _remove_interaction_instance(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    instance: ConditionInstance,
    ctx: _BulkConditionContext,
    result: InteractionResult,
) -> None:
    """Remove an existing condition and update the bulk context consistently.

    What a removal sets off waits in ``taken_off`` until the arrival is finished.
    """
    removed_condition = instance.condition
    removed_target_id = instance.target_id
    result.removed.append(removed_condition)
    result.taken_off.append((instance.pk, instance))
    had_triggers = bool(removed_condition.reactive_handler.reactive_trigger_definitions)
    instance.delete()
    # Its Trigger rows went with it; the cached handler must not fire them again.
    if had_triggers and target.trigger_handler is not None:
        target.trigger_handler.refresh()
    ctx.active_instances_by_target[removed_target_id].remove(instance)
    # Clean existing_pairs so later batch entries don't resurrect it.
    ctx.existing_pairs.pop((removed_target_id, removed_condition.pk), None)


def _giver_ends_it(instance: ConditionInstance) -> bool:
    """Whether worn gear or a place gave this condition and takes it off again.

    No row turns such a condition into another one (#5854): the giver would never find the
    result to end it.
    """
    return instance.source_item_id is not None or instance.place_room_id is not None


def _pending_result(
    interaction: ConditionConditionInteraction,
    replaced: list[ConditionInstance],
    arriving: _ApplyConditionParams | None,
) -> PendingInteractionResult:
    """The result condition of a merge or transform, at what it replaces (#5854).

    It takes the highest severity of what it replaces and the source of the row that had
    it; on a tie the arriving application's, when the arriving one is replaced.
    """
    rows: list[_ApplyConditionParams | ConditionInstance] = [*replaced]
    if arriving is not None:
        rows.insert(0, arriving)
    strongest = max(rows, key=attrgetter("severity"))
    return PendingInteractionResult(
        template=interaction.result_condition,
        severity=strongest.severity,
        source_character=strongest.source_character,
        source_technique=strongest.source_technique,
        source_persona=strongest.source_persona,
        source_description=strongest.source_description,
        modifier_level=strongest.modifier_level,
        modifier_size=strongest.modifier_size,
    )


def _consumed_because(
    interaction: ConditionConditionInteraction, incoming_condition: ConditionTemplate
) -> str:
    """Why the arriving condition is not on the bearer, in words for whoever applied it."""
    partner = (
        interaction.other_condition
        if interaction.condition_id == incoming_condition.pk
        else interaction.condition
    )
    if interaction.outcome == ConditionInteractionOutcome.REMOVE_BOTH:
        return (
            f"{interaction.condition.name} and {interaction.other_condition.name} "
            "cancelled each other out"
        )
    if interaction.outcome == ConditionInteractionOutcome.MERGE:
        return f"it became part of {interaction.result_condition.name}"
    if interaction.outcome == ConditionInteractionOutcome.TRANSFORM_SELF:
        return f"it became {interaction.result_condition.name}"
    return f"it cannot last beside {partner.name}"


def _conditions_taken_on_arrival(
    interaction: ConditionConditionInteraction, incoming_id: int, present: list[ConditionInstance]
) -> tuple[list[ConditionInstance], bool]:
    """Identify the existing conditions and whether the arriving one will be consumed."""
    takes = _interaction_takes(interaction)
    only_the_one_there = (
        interaction.outcome
        in (
            ConditionInteractionOutcome.REMOVE_SELF,
            ConditionInteractionOutcome.REMOVE_OTHER,
        )
        and interaction.trigger != ConditionInteractionTrigger.WHILE_BOTH_PRESENT
    )
    consumed = incoming_id in takes and not only_the_one_there
    if only_the_one_there:
        takes = takes - {incoming_id}
    return [i for i in present if i.condition_id in takes], consumed


def _record_arrival_interaction(
    interaction: ConditionConditionInteraction,
    instances: list[ConditionInstance],
    consumed: bool,
    params: _ApplyConditionParams,
    result: InteractionResult,
) -> bool:
    """Record a row that takes a condition and queue its result when applicable."""
    if not instances and not consumed:
        return False
    produces_result = interaction.outcome in _RESULT_OUTCOMES
    if produces_result and (
        any(map(_giver_ends_it, instances)) or (consumed and params.giver_ends_it)
    ):
        return False
    params.fired_rows.add(interaction.pk)
    if produces_result:
        result.pending.append(_pending_result(interaction, instances, params if consumed else None))
    return True


def _process_interactions_from_context(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    incoming_condition: ConditionTemplate,
    params: _ApplyConditionParams,
    ctx: _BulkConditionContext,
) -> InteractionResult:
    """Fire the rows this arrival meets, highest priority first.

    One place for a single application and a batch. A row removes conditions already on
    the bearer, and may take the arriving one too (``consumed_because``), which ends the
    pass. "Remove this" and "Remove other" under the two "applied" triggers only ever take
    the one already there. A result condition is not applied here: it is returned in
    ``pending`` for ``_apply_pending_results``.

    Mutates ctx.active_instances_by_target in-place so subsequent
    iterations in bulk_apply_conditions see removals from earlier iterations.
    """
    result = InteractionResult()
    for interaction in ctx.application_interactions:
        if interaction.pk in params.fired_rows:
            continue
        present = ctx.present_instances(target.pk)
        if not _interaction_fires(
            interaction, incoming_condition.pk, {i.condition_id for i in present}
        ):
            continue
        instances, consumed = _conditions_taken_on_arrival(
            interaction, incoming_condition.pk, present
        )
        if not _record_arrival_interaction(interaction, instances, consumed, params, result):
            continue
        for instance in instances:
            _remove_interaction_instance(target, instance, ctx, result)
        if consumed:
            result.consumed_because = _consumed_because(interaction, incoming_condition)
            break
    return result


def _finish_interactions(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    result: ApplyConditionResult,
    interaction_results: InteractionResult,
    fired_rows: set[int],
) -> bool:
    """Land the results the rows gave, then run what each removal sets off.

    In that order, so that a result which also holds a death back still does. Returns
    whether there was anything to do.
    """
    if interaction_results.pending:
        _apply_pending_results(target, result, interaction_results, fired_rows)
    for instance_pk, instance in interaction_results.taken_off:
        _after_removal(target, instance, instance_pk)
    return bool(interaction_results.pending or interaction_results.taken_off)


def _apply_pending_results(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    result: ApplyConditionResult,
    interaction_results: InteractionResult,
    fired_rows: set[int],
) -> None:
    """Apply each merge or transform result like any other condition, and report it.

    Runs after the arrival is finished. ``fired_rows`` goes down the chain, so each row
    fires at most once for one application and no chain runs forever. The severity is the
    replaced one's, so the build rate is not applied to it again; a rate that takes the
    result to nothing still keeps it off.
    """
    for pending in interaction_results.pending:
        landed = None
        if _built_severity(target, pending.template, pending.severity) > 0 or not pending.severity:
            landed = apply_condition(
                target,
                pending.template,
                severity=pending.severity,
                source_character=pending.source_character,
                source_technique=pending.source_technique,
                source_persona=pending.source_persona,
                source_description=pending.source_description,
                modifier_level=pending.modifier_level,
                modifier_size=pending.modifier_size,
                apply_build_rate=False,
                fired_rows=fired_rows,
            )
            result.removed_conditions.extend(landed.removed_conditions)
            result.applied_conditions.extend(landed.applied_conditions)
            if landed.instance is not None:
                result.applied_conditions.append(landed.instance)
        # Nothing in the game may claim a result that did not take hold.
        # A result that merged on again did take hold, as what it then became.
        if interaction_results.consumed_because and (
            landed is None or not (landed.success or landed.applied_conditions)
        ):
            result.message = f"{pending.template.name} did not take hold in its place"
    result.applied_conditions = [i for i in result.applied_conditions if i.pk is not None]
    if result.instance is not None and result.instance.pk is None:
        # What it set off removed it again.
        result.success, result.instance = False, None
        result.message = "removed again by what it set off"


def _compute_ingame_time_expires(template: ConditionTemplate) -> datetime | None:
    """Compute the real-time ``expires_at`` for an INGAME_TIME condition.

    For ``DurationType.INGAME_TIME``, ``default_duration_value`` is interpreted
    as IC hours. The real-time expiration is ``ic_duration / time_ratio`` from
    now, where ``time_ratio`` is IC seconds per real second (default 3.0).

    Returns ``None`` if no game clock exists or the duration value is falsy —
    the condition simply won't expire by IC time (degrades to PERMANENT-like).

    Args:
        template: The condition template (must have ``default_duration_type ==
            INGAME_TIME``).

    Returns:
        A real-time datetime for expiration, or ``None``.
    """
    ic_hours = template.default_duration_value or 0
    if ic_hours <= 0:
        return None

    from world.game_clock.models import GameClock  # noqa: PLC0415

    clock = GameClock.get_active()
    if clock is None:
        return None

    # time_ratio = IC seconds per real second (default 3.0).
    # real_duration = ic_duration / time_ratio.
    real_seconds = (ic_hours * 3600) / clock.time_ratio
    return timezone.now() + timedelta(seconds=real_seconds)


def _send_condition_line(instance: ConditionInstance, line: str) -> None:
    """Send ``line`` to ``instance``'s bearer, unless the instance as it now stands says not to.

    Runs at commit, so a mark a caller puts on the instance after applying it is read.
    Nothing is sent for an instance that is gone or resolved, one its bearer is not aware
    of, one held for the bearer's answer (an accept tells it then,
    ``world.conditions.consent``), or one a place laid: the place tells its own lines in
    its own tone (``world.magic.services.place_conditions``).
    """
    from world.magic.constants import PLACE_LINE_BAD_TONE, PLACE_LINE_GOOD_TONE  # noqa: PLC0415
    from world.magic.services.place_conditions import condition_change_message  # noqa: PLC0415

    if (
        instance.pk is None
        or instance.resolved_at is not None
        or not instance.is_aware
        or instance.awaiting_consent
        or instance.place_room_id is not None
        or instance.place_scene_id is not None
    ):
        return
    negative = instance.condition.is_negative
    tone = PLACE_LINE_BAD_TONE if negative else PLACE_LINE_GOOD_TONE
    instance.target.msg(condition_change_message(line, tone=tone))


def _tell_bearer(instance: ConditionInstance, line: str) -> None:
    """Tell ``instance``'s bearer ``line`` once the surrounding transaction commits (#5560).

    The web draws it as a condition change and reads the conditions again; telnet prints
    the text. A blank line tells nothing, and a rolled-back change tells nothing.
    """
    if line:
        transaction.on_commit(partial(_send_condition_line, instance, line))


def _stands_in_its_stage(instance: ConditionInstance) -> bool:
    """Whether a new instance's stage is the one its severity has reached.

    A new instance of a staged condition starts at the first stage whatever its severity,
    and a caller that counts in points moves it afterwards (``set_stage_from_severity``).
    A stage with no severity threshold is entered by time, so the instance stands in it.
    """
    stage = instance.current_stage
    if stage is None:
        return False
    if stage.severity_threshold is None:
        return True
    reached = [
        candidate
        for candidate in instance.condition.cached_stages
        if candidate.severity_threshold is not None
        and candidate.severity_threshold <= instance.severity
    ]
    return bool(reached) and max(reached, key=lambda row: row.severity_threshold) == stage


def tell_condition_landed(instance: ConditionInstance) -> None:
    """Tell the bearer that a condition has landed on them (#5560, ruled 2026-12-15).

    The line is the condition's ``player_description``. The description of the stage the
    instance stands in follows it, when its severity has reached that stage. Called for a
    new instance only: applying a condition again, by stack or refresh, tells nothing.
    """
    _tell_bearer(instance, instance.condition.player_description)
    if _stands_in_its_stage(instance):
        tell_stage_reached(instance)


def tell_stage_reached(
    instance: ConditionInstance,
    previous_stage: ConditionStage | None = None,
) -> None:
    """Tell the bearer the description of the stage ``instance`` has risen into (#5560).

    Fading into a lower stage tells nothing, and neither does a clash lock, whose stages
    are the positions of a meter that moves every round.
    """
    stage = instance.current_stage
    if stage is None or instance.condition.is_clash_lock:
        return
    if previous_stage is not None and stage.stage_order <= previous_stage.stage_order:
        return
    _tell_bearer(instance, stage.description)


def _fresh_fields(template: ConditionTemplate, params: _ApplyConditionParams) -> dict[str, Any]:
    """What an application writes on a condition that starts with it."""
    rounds = _rounds_for_application(template, params)
    rounds_remaining = rounds if template.default_duration_type == DurationType.ROUNDS else None

    expires_at = (
        _compute_ingame_time_expires(template)
        if template.default_duration_type == DurationType.INGAME_TIME
        else None
    )

    # A condition with stage rows starts at its first one; the template's cached stage list
    # (ADR-0298) is read, so a condition with no stages costs no query after the first.
    first_stage = min(template.cached_stages, key=attrgetter("stage_order"), default=None)
    stage_rounds = (
        first_stage.rounds_to_next
        if first_stage and first_stage.rounds_to_next is not None
        else None
    )

    return {
        "severity": params.severity,
        "stacks": min(params.stack_count, template.max_stacks),
        "rounds_remaining": rounds_remaining,
        "expires_at": expires_at,
        "current_stage": first_stage,
        "stage_rounds_remaining": stage_rounds,
        "source_character": params.source_character,
        "source_technique": params.source_technique,
        "source_persona": params.source_persona,
        "source_description": params.source_description,
        "source_vow": params.source_vow,
        "source_item": params.source_item,
        "soulfray_consented": params.soulfray_consented,
        "cast_success_level": params.cast_success_level,
    }


def _start_again(
    existing: ConditionInstance,
    template: ConditionTemplate,
    params: _ApplyConditionParams,
    interaction_results: InteractionResult,
) -> ApplyConditionResult:
    """A condition that had faded to nothing and is applied again starts like a new one.

    Its row is reused, since a bearer has one row for each condition. Every column goes back to
    what a new row holds and its meter opens again, so nothing from the last time stays on it.
    """
    start_over(existing)
    for column in ConditionInstance._meta.concrete_fields:  # noqa: SLF001
        if not column.primary_key and column.name not in ("target", "condition"):
            setattr(existing, column.attname, column.get_default())
    existing.applied_at = timezone.now()
    for name, value in _fresh_fields(template, params).items():
        setattr(existing, name, value)
    existing.source_persona = params.source_persona or existing.face_of_source()
    if template.is_clash_lock:
        existing.severity, existing.current_stage = severity_meters.move(existing, "apply")
    existing.save()
    existing.detected_by.clear()  # a concealment that starts again is pierced by nobody yet
    tell_condition_landed(existing)
    return ApplyConditionResult(
        success=True,
        instance=existing,
        stacks_added=existing.stacks,
        message=f"{template.name} applied",
        removed_conditions=interaction_results.removed,
        applied_conditions=interaction_results.applied,
    )


def _create_instance(
    template: ConditionTemplate,
    params: _ApplyConditionParams,
    interaction_results: InteractionResult,
) -> ApplyConditionResult:
    """Create a new condition instance, at the template's first stage when it has stages.

    It starts with the stacks the application gives, up to the template's maximum (#5647).
    """
    instance = ConditionInstance.objects.create(
        target=params.target, condition=template, **_fresh_fields(template, params)
    )

    if template.is_clash_lock:
        instance.severity, instance.current_stage = severity_meters.move(instance, "apply")
        instance.save(update_fields=["severity", "current_stage"])
    tell_condition_landed(instance)
    return ApplyConditionResult(
        success=True,
        instance=instance,
        stacks_added=instance.stacks,
        message=f"{template.name} applied",
        removed_conditions=interaction_results.removed,
        applied_conditions=interaction_results.applied,
    )


def _apply_single(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    template: ConditionTemplate,
    params: _ApplyConditionParams,
    ctx: _BulkConditionContext,
) -> tuple[ApplyConditionResult, InteractionResult]:
    """Apply a single condition using pre-fetched context data.

    Core logic extracted from apply_condition. All DB reads come from ctx;
    only writes (create/save/delete) hit the database. The second value holds any result
    condition the caller still has to apply (``_apply_pending_results``).
    """
    prevention = _check_prevention_from_context(target.pk, template, ctx)
    if prevention:
        return (
            ApplyConditionResult(
                success=False,
                was_prevented=True,
                prevented_by=prevention,
                message=f"{template.name} was prevented by {prevention.name}",
            ),
            InteractionResult(),
        )

    interaction_results = _process_interactions_from_context(target, template, params, ctx)
    if interaction_results.consumed_because:
        return (
            ApplyConditionResult(
                success=False,
                message=interaction_results.consumed_because,
                removed_conditions=interaction_results.removed,
            ),
            interaction_results,
        )

    existing = ctx.get_existing_instance(target.pk, template.pk)
    if template.is_clash_lock:
        # A target has one row for each grip, whoever holds it and also once it has faded.
        existing = (
            ConditionInstance.objects.select_for_update()
            .filter(target=target, condition=template)
            .first()
        )
        if existing and existing.resolved_at is None:
            # Reapplication preserves the ongoing struggle and its attempt clocks.
            params = replace(params, severity=existing.severity)

    if existing and existing.severity == 0 and existing.resolved_at is not None:
        return _start_again(existing, template, params, interaction_results), interaction_results

    if existing:
        if existing.stacks < template.max_stacks and not _is_sight_recast(template, params):
            stacked = _handle_stacking(existing, template, params, interaction_results)
            return stacked, interaction_results
        refreshed = _handle_refresh(existing, template, params, interaction_results)
        return refreshed, interaction_results

    apply_result = _create_instance(template, params, interaction_results)

    # Update context so subsequent bulk iterations see this new instance
    if apply_result.instance:
        new_inst = apply_result.instance
        ctx.existing_pairs[(target.pk, template.pk)] = new_inst
        ctx.active_instances_by_target.setdefault(target.pk, []).append(
            new_inst,
        )

    return apply_result, interaction_results


def _is_converted(instance: ConditionInstance, template: ConditionTemplate) -> bool:
    """Whether a round-counted row now runs out in real time (#4120)."""
    return (
        template.default_duration_type == DurationType.ROUNDS
        and instance.expires_at is not None
        and instance.last_settled_tick_at is not None
    )


def _return_to_round_accounting(instance: ConditionInstance, template: ConditionTemplate) -> bool:
    """Undo a real-time conversion when a condition is applied again (#4120).

    A converted row (ROUNDS template with ``expires_at`` and ``last_settled_tick_at``
    set) has no live round count. A fight ending converts it (``settle_round_effects``),
    and so does casting a condition outside a fight (``_start_cast_clock``, #5403). A
    re-application treats it like a fresh ROUNDS application: the wall-clock fields are
    cleared and the caller sets ``rounds_remaining``. ``lapse_warned_at`` is cleared so a
    reinforced hold can warn again. A sight keeps its clock unless a later cast replaces
    it: callers ask ``_keeps_sight_clock`` first. Returns True when the row was converted.
    """
    if not _is_converted(instance, template):
        return False
    instance.expires_at = None
    instance.last_settled_tick_at = None
    instance.lapse_warned_at = None
    return True


def _is_sight_recast(template: ConditionTemplate, params: _ApplyConditionParams) -> bool:
    """A later cast of a sight that is already up, which replaces it (#5403).

    A perk or vow row riding the cast that applied the sight is not a later cast.
    """
    return params.cast_success_level is not None and not params.rides_cast and is_sight(template)


def _keeps_sight_clock(
    instance: ConditionInstance, template: ConditionTemplate, params: _ApplyConditionParams
) -> bool:
    """A sight running on a real-time clock keeps it unless a later cast replaces it (#5403).

    Clearing the clock for any other re-application would leave the sight with a round
    count that nothing outside a fight counts down.
    """
    return (
        _is_converted(instance, template)
        and is_sight(template)
        and not _is_sight_recast(template, params)
    )


def _handle_stacking(
    existing: ConditionInstance,
    template: ConditionTemplate,
    params: _ApplyConditionParams,
    interaction_results: InteractionResult,
) -> ApplyConditionResult:
    """Add an application's stacks to an existing instance, up to the template's maximum."""
    stacks_added = min(params.stack_count, template.max_stacks - existing.stacks)
    existing.stacks += stacks_added
    if params.cast_success_level is not None:
        existing.cast_success_level = params.cast_success_level

    if template.stack_behavior in (
        StackBehavior.INTENSITY,
        StackBehavior.BOTH,
    ):
        existing.severity = max(existing.severity, params.severity)

    if template.stack_behavior in (
        StackBehavior.DURATION,
        StackBehavior.BOTH,
    ) and not _keeps_sight_clock(existing, template, params):
        rounds = _rounds_for_application(template, params)
        if (
            params.cast_success_level is not None
            and _is_converted(existing, template)
            and not is_sight(template)
            and not _in_a_fight(existing)
        ):
            seconds = rounds * get_settle_config().settled_seconds_per_round
            existing.expires_at += timedelta(seconds=seconds)
        elif _return_to_round_accounting(existing, template):
            existing.rounds_remaining = rounds
        elif existing.rounds_remaining is not None:
            existing.rounds_remaining += rounds

    claim_as_source(
        existing,
        params.source_character,
        source_technique=params.source_technique,
        source_persona=params.source_persona,
    )
    existing.save()

    return ApplyConditionResult(
        success=True,
        instance=existing,
        stacks_added=stacks_added,
        message=f"{template.name} stacked to {existing.stacks}",
        removed_conditions=interaction_results.removed,
        applied_conditions=interaction_results.applied,
    )


def _handle_refresh(
    existing: ConditionInstance,
    template: ConditionTemplate,
    params: _ApplyConditionParams,
    interaction_results: InteractionResult,
) -> ApplyConditionResult:
    """Handle refresh for a non-stackable existing condition.

    A weaker application changes nothing, except a later cast of a sight (#5403), which
    replaces the sight that is up however weak it is.
    """
    replaces_sight = _is_sight_recast(template, params)
    if params.severity < existing.severity and not replaces_sight:
        return ApplyConditionResult(
            success=True,
            instance=existing,
            message=f"{template.name} already active at higher severity",
            removed_conditions=interaction_results.removed,
            applied_conditions=interaction_results.applied,
        )

    keeps_clock = _keeps_sight_clock(existing, template, params)
    existing.severity = params.severity
    if params.cast_success_level is not None:
        existing.cast_success_level = params.cast_success_level
    if replaces_sight:
        # Nothing stacked or sized carries over: the stacks are the new cast's, and
        # _stamp_strength writes its size.
        existing.stacks = min(params.stack_count, template.max_stacks)
        existing.modifier_level = None
        existing.modifier_size = None
        existing.modifier_vow_level = None
        existing.modifier_vow_tenths = None
    rounds = _rounds_for_application(template, params)
    if template.default_duration_type == DurationType.ROUNDS and not keeps_clock:
        _return_to_round_accounting(existing, template)
        existing.rounds_remaining = rounds
    elif template.default_duration_type == DurationType.INGAME_TIME:
        existing.expires_at = _compute_ingame_time_expires(template)
    claim_as_source(
        existing,
        params.source_character,
        source_technique=params.source_technique,
        source_persona=params.source_persona,
    )
    existing.save()

    return ApplyConditionResult(
        success=True,
        instance=existing,
        message=f"{template.name} refreshed",
        removed_conditions=interaction_results.removed,
        applied_conditions=interaction_results.applied,
    )


def _never_built_result() -> ApplyConditionResult:
    """The result of an application the bearer's build rate took to nothing (#5381)."""
    return ApplyConditionResult(
        success=False,
        instance=None,
        message="does not build",
        removed_conditions=[],
        applied_conditions=[],
    )


def apply_condition_once(target: "ObjectDB", condition: ConditionTemplate) -> None:  # noqa: OBJECTDB_PARAM
    """Apply ``condition`` to ``target`` unless an unresolved instance of it is already there.

    For a condition something gives a character for good: a species gift's drawback or
    benefit (``world.species.services.provision_species_gifts``) and the condition a card
    gives (#5381, ``world.distinctions.services.apply_granted_condition``). Calling it
    again is a no-op, so a finalize run twice or a card granted twice leaves one instance.
    How long the condition lasts is the template's own setting; staff author a lasting one
    as permanent with no decay.
    """
    already_applied = ConditionInstance.objects.filter(
        target=target,
        condition=condition,
        resolved_at__isnull=True,
    ).exists()
    if not already_applied:
        # It is part of the character, so it counts at the character's own level.
        apply_condition(target, condition, modifier_level=level_of(target))


def _condition_application_cancelled(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    condition: ConditionTemplate,
    source: "ObjectDB | Technique | None",  # noqa: OBJECTDB_PARAM
    target_location: "ObjectDB | None",  # noqa: OBJECTDB_PARAM
) -> bool:
    """Emit the pre-apply event when the bearer is in a room."""
    if target_location is None:
        return False
    stack = emit_event(
        EventName.CONDITION_PRE_APPLY,
        ConditionPreApplyPayload(target=target, template=condition, source=source, stage=None),
        location=target_location,
    )
    return stack.was_cancelled()


@transaction.atomic
def apply_condition(  # noqa: PLR0913
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    condition: ConditionTemplate,
    *,
    severity: int = 1,
    duration_rounds: int | None = None,
    source_character: "ObjectDB | None" = None,  # noqa: OBJECTDB_PARAM
    source_technique: "Technique | None" = None,
    source_description: str = "",
    source_item: "ItemInstance | None" = None,
    discovery_fallback: "ObjectDB | None" = None,  # noqa: OBJECTDB_PARAM
    apply_build_rate: bool = True,
    source_persona: "Persona | None" = None,
    laid_by_place: bool = False,
    fired_rows: set[int] | None = None,
    modifier_level: int | None = None,
    modifier_size: int | None = None,
) -> ApplyConditionResult:
    """Apply a condition to a target, handling stacking and interactions.

    ``modifier_level`` and ``modifier_size`` are the strength the caller passes along
    (#6100): the condition's check modifiers are worth that share of a rank at that level.
    With no size, the severity says how strong it is (``size_for_severity``). With no level,
    it counts at the level of the scene the target is in. Nothing here asks what the caller is.

    ``severity`` is scaled by the bearer's build rate for this condition (#5381,
    ``_built_severity``). A rate that takes it to 0 means nothing is applied: no event
    fires, no resist is rolled and no instance is made. ``apply_build_rate=False`` is for
    a caller that sets the severity to an exact value worked out elsewhere (a condition
    that mirrors another counter, such as hunger or a place's stage), where scaling would
    break the mirror.

    ``source_persona`` is the face recorded on the row; None records the face the source
    wears now. A condition that inherits its cause passes the earlier row's (#5664).

    ``source_item`` is the worn item that gives the condition (#5074); only
    ``reconcile_worn_conditions`` passes it. ``laid_by_place`` says that a place lays it and
    takes it off again (``world.magic.services.place_conditions``).

    ``discovery_fallback`` is the character who receives a discoverable condition's
    discovery when the target cannot earn achievements; it defaults to
    ``source_character``.

    A row may take this condition away as it arrives; the result then has no instance and
    ``message`` says why. A result condition from a merge or transform row is applied
    before this returns and listed in ``applied_conditions``. ``fired_rows`` is that
    chain's own record; no other caller passes it.

    Thin wrapper around _apply_single — builds a single-item context
    and delegates. For applying multiple conditions, use bulk_apply_conditions.

    Emits reactive events:
    - CONDITION_PRE_APPLY (cancellable)
    - CONDITION_APPLIED (post-save, frozen)
    """
    if apply_build_rate:
        built = _built_severity(target, condition, severity)
        if built <= 0 < severity:
            return _never_built_result()
        severity = built
    source = source_character or source_technique
    target_location = target.location
    if _condition_application_cancelled(target, condition, source, target_location):
        return ApplyConditionResult(
            success=False,
            instance=None,
            message="cancelled by trigger",
            removed_conditions=[],
            applied_conditions=[],
        )

    lands_percent = _application_lands_percent(target, condition)
    if lands_percent <= 0:
        return ApplyConditionResult(
            success=False,
            instance=None,
            message="resisted",
            removed_conditions=[],
            applied_conditions=[],
        )
    severity = _landed_severity(severity, lands_percent)

    ctx = _build_bulk_context([target], [condition])
    params = _ApplyConditionParams(
        target=target,
        severity=severity,
        duration_rounds=duration_rounds,
        source_character=source_character,
        source_technique=source_technique,
        source_persona=source_persona,
        source_description=source_description,
        source_vow=_resolve_source_vow_anchor(source_character),
        source_item=source_item,
        fired_rows=fired_rows if fired_rows is not None else set(),
        laid_by_place=laid_by_place,
        modifier_level=modifier_level,
        modifier_size=modifier_size,
    )
    result, interaction_results = _apply_single(target, condition, params, ctx)

    _invalidate_condition_handler(target)

    if result.success and result.instance is not None:
        _notify_stories_condition_applied(target, result.instance)
        _fire_condition_discovery(target, condition, discovery_fallback or source_character)
        _install_reactive_side_effects(target, condition, result.instance)
        _make_just_installed_triggers_live(target)
        _refresh_room_if_concealing(target, condition)
        if condition.breaks_held_breath:
            take_breath(target)
        _stamp_strength(result.instance, params)

    if result.instance is not None and target_location is not None:
        emit_event(
            EventName.CONDITION_APPLIED,
            ConditionAppliedPayload(
                target=target,
                instance=result.instance,
                stage=result.instance.current_stage,
            ),
            location=target_location,
        )

    _finish_interactions(target, result, interaction_results, params.fired_rows)

    return result


def apply_condition_by_name(*, payload: object, condition_name: str) -> None:
    """Apply a named condition to the character carried by the event payload.

    General-purpose ``CALL_SERVICE_FUNCTION`` target for flow steps that need to
    apply a condition by name. ``payload`` must have a ``character`` attribute
    (e.g. ``MovedPayload``). Silently no-ops if the condition name does not
    exist — allows authored content to reference conditions not yet seeded
    in a given environment without raising.

    Usage in a FlowStepDefinition::

        action=FlowActionChoices.CALL_SERVICE_FUNCTION,
        variable_name="world.conditions.services.apply_condition_by_name",
        parameters={"payload": "@payload", "condition_name": "<name>"},
    """
    try:
        template = ConditionTemplate.get_by_name(condition_name)
    except ConditionTemplate.DoesNotExist:
        return
    target = payload.character  # type: ignore[union-attr]
    apply_condition(target=target, condition=template)


def _settle_bulk_cast_side_effects(
    app: BulkConditionApplication,
    instance: ConditionInstance,
    cast_applied: set[tuple[int, int]],
    ctx: _BulkConditionContext,
) -> None:
    if app.cast_success_level is not None:
        _start_cast_clock(instance)
        _end_earlier_cast_sights(app.target, app.template, cast_applied)
        ctx.forget_spent_instances(app.target.pk)
    if app.template.breaks_held_breath and take_breath(app.target):
        ctx.forget_spent_instances(app.target.pk)


def _bulk_apply_one(  # noqa: PLR0913
    app: BulkConditionApplication,
    ctx: "_BulkConditionContext",
    source_character: "ObjectDB | None",  # noqa: OBJECTDB_PARAM
    source_technique: "Technique | None",
    source_description: str,
    source_vow: "CovenantRole | None",
    soulfray_consented: bool,
    cast_applied: CastApplied,
) -> ApplyConditionResult:
    """Apply one BulkConditionApplication within a bulk_apply_conditions batch.

    Runs the pre-apply trigger, resist check, single-target apply, and its
    side-effect fan-out (story notify, reactive install, unseen-observer,
    cast-position stamp, CONDITION_APPLIED emit) for exactly one
    (target, template) pair. The severity is scaled by the bearer's build rate first,
    exactly as ``apply_condition`` scales it (#5381).
    """
    built_severity = _built_severity(app.target, app.template, app.severity)
    if built_severity <= 0 < app.severity:
        return _never_built_result()
    source = source_character or source_technique
    target_location = app.target.location
    pre_payload = ConditionPreApplyPayload(
        target=app.target,
        template=app.template,
        source=source,
        stage=None,
    )
    if target_location is not None:
        stack = emit_event(
            EventName.CONDITION_PRE_APPLY,
            pre_payload,
            location=target_location,
        )
        if stack.was_cancelled():
            return ApplyConditionResult(
                success=False,
                instance=None,
                message="cancelled by trigger",
                removed_conditions=[],
                applied_conditions=[],
            )

    lands_percent = _application_lands_percent(app.target, app.template)
    # The resist roll may have spent a once-only ward the batch context still holds.
    ctx.forget_spent_instances(app.target.pk)
    if lands_percent <= 0:
        return ApplyConditionResult(
            success=False,
            instance=None,
            message="resisted",
            removed_conditions=[],
            applied_conditions=[],
        )

    params = _ApplyConditionParams(
        target=app.target,
        severity=_landed_severity(built_severity, lands_percent),
        duration_rounds=app.duration_rounds,
        stack_count=app.stack_count,
        source_character=source_character,
        source_technique=source_technique,
        source_description=source_description,
        source_vow=source_vow,
        soulfray_consented=soulfray_consented,
        cast_success_level=app.cast_success_level,
        rides_cast=(app.target.pk, app.template.pk) in cast_applied,
        modifier_level=app.modifier_level,
        modifier_size=app.modifier_size,
        modifier_vow_level=app.modifier_vow_level,
        modifier_vow_tenths=app.modifier_vow_tenths,
    )
    result, interaction_results = _apply_single(app.target, app.template, params, ctx)

    # Invalidate immediately after the mutation and BEFORE emitting
    # CONDITION_APPLIED, mirroring the single-target apply_condition ordering.
    # A reactive handler that fires during CONDITION_APPLIED must see a fresh
    # cache - if we deferred invalidation to a second pass after all emits,
    # any reactive subscriber would read the stale pre-bulk cache instead.
    _invalidate_condition_handler(app.target)

    if result.success and result.instance is not None:
        cast_applied.add((app.target.pk, app.template.pk))
        _notify_stories_condition_applied(app.target, result.instance)
        _fire_condition_discovery(app.target, app.template, source_character)
        _install_reactive_side_effects(app.target, app.template, result.instance)
        _make_just_installed_triggers_live(app.target)
        _refresh_room_if_concealing(app.target, app.template)
        _stamp_cast_positions(result.instance, app)
        _stamp_strength(result.instance, params)
        _settle_bulk_cast_side_effects(app, result.instance, cast_applied, ctx)

    if result.instance is not None and target_location is not None:
        emit_event(
            EventName.CONDITION_APPLIED,
            ConditionAppliedPayload(
                target=app.target,
                instance=result.instance,
                stage=result.instance.current_stage,
            ),
            location=target_location,
        )
        # A marker's own CONDITION_APPLIED flow may spend it at once. The next item's
        # post-resist forget would also drop it; forgetting here keeps the context
        # true at the end of every item, so nothing read between items stacks onto,
        # or re-inserts, a spent marker.
        ctx.forget_spent_instances(app.target.pk)

    if _finish_interactions(app.target, result, interaction_results, params.fired_rows):
        ctx.reload()

    return result


def advance_condition_stage(*, payload: object, condition_name: str) -> int | None:
    """Advance the bearer's condition by one stage *now*, on this event (#3416).

    General-purpose ``CALL_SERVICE_FUNCTION`` target. Stage progression is
    otherwise driven only by the round tick
    (``_process_duration_and_progression``); this is the event-driven
    counterpart, for anything that should progress when something *happens*
    rather than when time passes.

    The condition is applied first if the bearer doesn't have it, so authored
    content needs no separate "apply on first entry" step - the same flow
    handles entry and every subsequent advance.

    ``payload`` must carry a ``character`` attribute (e.g.
    ``MovePreDepartPayload``). Silently no-ops on an unknown condition name,
    matching ``apply_condition_by_name``.

    Returns the resulting ``stage_order``, or ``None`` if nothing happened -
    the caller captures it into a flow variable via ``result_variable`` and
    later steps read it with ``@<name>``.

    Usage in a FlowStepDefinition::

        action=FlowActionChoices.CALL_SERVICE_FUNCTION,
        variable_name="world.conditions.services.advance_condition_stage",
        parameters={
            "payload": "@payload",
            "condition_name": "<name>",
            "result_variable": "depth",
        },
    """
    try:
        template = ConditionTemplate.get_by_name(condition_name)
    except ConditionTemplate.DoesNotExist:
        return None

    target = payload.character  # type: ignore[union-attr]
    instance = get_condition_instance(target, template)
    if instance is None:
        apply_condition(target=target, condition=template)
        instance = get_condition_instance(target, template)
        if instance is None:
            return None  # application was cancelled or resisted
        # A freshly applied progressive condition already sits on its first
        # stage; entering the space IS the first step, so don't advance again.
        return instance.current_stage.stage_order if instance.current_stage else None

    next_stage = _get_next_stage(instance)
    if next_stage is None:
        # Already at the final stage - the bearer has arrived. Leave the
        # instance alone; the authored flow decides what arrival means.
        return instance.current_stage.stage_order if instance.current_stage else None

    previous_stage = instance.current_stage
    instance.current_stage = next_stage
    instance.stage_rounds_remaining = next_stage.rounds_to_next
    instance.save(update_fields=["current_stage", "stage_rounds_remaining"])
    _invalidate_condition_handler(target)

    stage_change_payload = ConditionStageChangedPayload(
        target=target,
        instance=instance,
        old_stage=previous_stage,
        new_stage=next_stage,
    )
    target_location = target.location
    if target_location is not None:
        emit_event(
            EventName.CONDITION_STAGE_CHANGED,
            stage_change_payload,
            location=target_location,
        )
    # Same inline-dispatch pattern the severity path uses (see
    # advance_condition_severity): the reactive layer only dispatches to DB
    # Trigger rows, so on-entry effects are invoked directly.
    apply_stage_entry_aftermath(stage_change_payload)
    _fire_stage_entry_triggers(instance)
    tell_stage_reached(instance, previous_stage)

    return next_stage.stage_order


def remove_condition_by_name(*, payload: object, condition_name: str) -> bool:
    """Remove a named condition from the character carried by the payload.

    The counterpart to ``apply_condition_by_name`` - a general-purpose
    ``CALL_SERVICE_FUNCTION`` target so authored flows can end a state they
    started. Silently no-ops on an unknown condition name.
    """
    try:
        template = ConditionTemplate.get_by_name(condition_name)
    except ConditionTemplate.DoesNotExist:
        return False
    return remove_condition(payload.character, template)  # type: ignore[union-attr]


def deal_condition_harm(*, payload: object, damage_type: str) -> None:
    """Deal the applied condition's severity as damage that never kills (#3771).

    ``CALL_SERVICE_FUNCTION`` target for the flow of a harm condition: an Until Used
    condition whose ``CONDITION_APPLIED`` trigger calls this. The condition is spent
    before the damage lands, so a knockout or wound condition the damage brings cannot
    fire it again and a later application starts clean. An unknown ``damage_type`` name
    deals nothing and is logged.

    Usage in a FlowStepDefinition::

        action=FlowActionChoices.CALL_SERVICE_FUNCTION,
        variable_name="deal_condition_harm",
        parameters={"payload": "@payload", "damage_type": "<damage type name>"},
    """
    from world.mechanics.effect_handlers import apply_resolved_damage  # noqa: PLC0415

    instance = payload.instance  # type: ignore[union-attr]
    target = payload.target  # type: ignore[union-attr]
    severity = instance.severity
    spend_condition_use(instance, narration=SpendNarration.NONE)
    try:
        resolved = DamageType.objects.get(name=damage_type)
    except DamageType.DoesNotExist:
        logger.warning("deal_condition_harm: no damage type named %r", damage_type)
        return
    try:
        _ = target.sheet_data.vitals
    except ObjectDoesNotExist:
        return
    apply_resolved_damage(target, severity, resolved, lethal=False)


def _end_earlier_cast_sights(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    template: ConditionTemplate,
    cast_applied: CastApplied,
) -> None:
    """A sight a cast puts up ends the sights earlier casts put up on ``target`` (#5403).

    A sight this same cast applied stays, and so does one no cast applied (a worn or
    lasting one). A cast that applies no sight ends none, and costs no query here.
    """
    if not is_sight(template):
        return
    cast_instances = ConditionInstance.objects.filter(
        target_id=target.pk, cast_success_level__isnull=False, resolved_at__isnull=True
    ).select_related("condition")
    end_conditions(
        [
            instance
            for instance in cast_instances
            if (target.pk, instance.condition_id) not in cast_applied
            and is_sight(instance.condition)
        ]
    )


@transaction.atomic
def bulk_apply_conditions(  # noqa: PLR0913 - one batch's shared source and cast
    applications: list[BulkConditionApplication],
    *,
    source_character: "ObjectDB | None" = None,  # noqa: OBJECTDB_PARAM
    source_technique: "Technique | None" = None,
    source_description: str = "",
    soulfray_consented: bool = False,
    cast_applied: CastApplied | None = None,
) -> list[ApplyConditionResult]:
    """Apply multiple conditions in a single transaction with batched queries.

    Each BulkConditionApplication carries its own severity, duration_rounds,
    and stack_count. Source attribution (caster, technique, description) is
    shared across the batch - a single cast is the source of all entries.

    Fetches all needed data (active instances, interactions, stages) in ~5
    queries regardless of how many (target, condition) pairs are passed, PLUS
    one perform_check call (and its own query cost) per item whose template
    sets resist_check_type (#1738) - mirrors the same caveat already accepted
    for _attempt_removal's bulk removal loop.
    Each application still respects prevention, interaction, and stacking rules.

    ``cast_applied`` is one cast's record of what it has applied (#5403). A cast that
    calls this more than once passes the same set each time; None is a batch on its own.
    """
    if not applications:
        return []

    targets = list({app.target for app in applications})
    templates = list({app.template for app in applications})

    ctx = _build_bulk_context(targets, templates)
    # Resolved once per batch (#2643) - a single cast is the source of every entry
    # (see the docstring above), so the vow anchor is shared across the whole batch
    # exactly like source_character/source_technique/source_description already are.
    source_vow = _resolve_source_vow_anchor(source_character)
    if cast_applied is None:
        cast_applied = set()

    results = [
        _bulk_apply_one(
            app,
            ctx,
            source_character,
            source_technique,
            source_description,
            source_vow,
            soulfray_consented,
            cast_applied,
        )
        for app in applications
    ]
    _disown_taken_later(applications, results)
    return results


def _disown_taken_later(
    applications: list[BulkConditionApplication], results: list[ApplyConditionResult]
) -> None:
    """Hand back no instance for one a later item of the same batch removed (#5854).

    It did land, so ``success`` stays; a caller must not read or save the deleted row.
    """
    removed = {
        (app.target.pk, template.pk)
        for app, result in zip(applications, results, strict=True)
        for template in result.removed_conditions
    }
    for app, result in zip(applications, results, strict=True):
        result.applied_conditions = [i for i in result.applied_conditions if i.pk is not None]
        if (
            result.instance is not None
            and result.instance.pk is None
            and (app.target.pk, app.template.pk) in removed
        ):
            result.instance = None
            result.message = "removed again by a later one"


def _stamp_cast_positions(instance: "ConditionInstance", app: BulkConditionApplication) -> None:
    """Set ``app``'s optional cast-time position FKs on ``instance`` (#2206).

    Must run BEFORE ``CONDITION_APPLIED`` is emitted (caller-enforced ordering,
    see ``BulkConditionApplication`` docstring) — same-event reactive handlers
    (``create_obstacle_on_condition`` and siblings, #2019) read these fields off
    ``payload.instance`` synchronously.
    """
    update_fields: list[str] = []
    if app.cast_destination_id:
        instance.cast_destination_id = app.cast_destination_id
        update_fields.append("cast_destination_id")
    if app.cast_position_a_id:
        instance.cast_position_a_id = app.cast_position_a_id
        update_fields.append("cast_position_a_id")
    if app.cast_position_b_id:
        instance.cast_position_b_id = app.cast_position_b_id
        update_fields.append("cast_position_b_id")
    if update_fields:
        instance.save(update_fields=update_fields)


def _stamp_strength(instance: "ConditionInstance", params: _ApplyConditionParams) -> None:
    """Set the level and size this application passes along on ``instance`` (#4594, #6100).

    With no level, a condition that has none yet and changes a check takes the level of the
    scene its bearer is in. With no size, the instance keeps the one it has, or none.

    A later cast of a sight starts from nothing (``_handle_refresh`` clears the sizing
    first, #5403). Otherwise a re-application keeps the higher level, the way intensity
    stacking keeps the higher severity; the size is the applying technique's own, so the
    latest wins. The vow step (#4747) keeps the stronger of the old and the new, compared by level
    and then share, so a re-cast by a caster with no step never strips one already
    there.
    """
    level = params.modifier_level
    if level is None:
        if instance.modifier_level is not None or not instance.condition.changes_checks:
            return
        level = level_for_character_scene(params.target)
    size = params.modifier_size if params.modifier_size is not None else instance.modifier_size
    if instance.modifier_level is not None:
        level = max(level, instance.modifier_level)
    steps = [
        (vow_level, tenths)
        for vow_level, tenths in (
            (params.modifier_vow_level, params.modifier_vow_tenths),
            (instance.modifier_vow_level, instance.modifier_vow_tenths),
        )
        if vow_level and tenths
    ]
    vow_level, vow_tenths = max(steps) if steps else (None, None)
    if (
        instance.modifier_level == level
        and instance.modifier_size == size
        and instance.modifier_vow_level == vow_level
        and instance.modifier_vow_tenths == vow_tenths
    ):
        return
    instance.modifier_level = level
    instance.modifier_size = size
    instance.modifier_vow_level = vow_level
    instance.modifier_vow_tenths = vow_tenths
    instance.save(
        update_fields=[
            "modifier_level",
            "modifier_size",
            "modifier_vow_level",
            "modifier_vow_tenths",
        ]
    )


def _make_just_installed_triggers_live(target: "ObjectDB") -> None:  # noqa: OBJECTDB_PARAM
    """Synchronously refresh ``target``'s trigger handler after install (#1584).

    ``_install_reactive_side_effects`` installs Trigger rows via ``on_trigger_added``,
    whose cache reset is ``transaction.on_commit``-deferred for cross-transaction
    rollback safety — so the new triggers are NOT visible within the current
    transaction. An active cast-time effect (e.g. summon) wired as a
    ``CONDITION_APPLIED`` trigger on its OWN condition must catch its own application,
    and ``apply_condition``/``bulk_apply_conditions`` emit ``CONDITION_APPLIED``
    immediately after installing. Refresh synchronously here so that emit sees the
    just-installed trigger (mirrors combat ``resolve_round``'s pre-attack refresh).
    """
    handler = target.trigger_handler
    if handler is not None:
        handler.refresh()


def _install_reactive_side_effects(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    condition: ConditionTemplate,
    instance: ConditionInstance,
) -> None:
    """Auto-install reactive triggers and increment bridged stats after apply.

    Both lookups go through the cached handler — never touches
    template.reactive_triggers.all() or ConditionStatRule.objects.filter() directly.

    Trigger.obj FK accepts ObjectDB directly; source_condition ensures
    CASCADE cleanup when the ConditionInstance is removed.

    Stat increments are guarded: non-character targets (rooms, items)
    lack sheet_data and raise DoesNotExist — the increment loop is skipped.
    """
    handler = condition.reactive_handler

    # Auto-install reactive triggers via the cached handler. A row that was applied before,
    # and one that starts again after it had faded, keeps the triggers it has.
    trigger_defs = handler.reactive_trigger_definitions
    if trigger_defs:
        kept = instance.triggers.filter(source_stage__isnull=True)
        has = set(kept.values_list("trigger_definition_id", flat=True))
        trigger_defs = [td for td in trigger_defs if td.pk not in has]
        created_triggers = Trigger.objects.bulk_create(
            [
                Trigger(
                    trigger_definition=td,
                    obj=target,
                    source_condition=instance,
                )
                for td in trigger_defs
            ]
        )
        # Notify the target's in-memory TriggerHandler so the new rows are
        # visible to the NEXT emit_event dispatch (bulk_create bypasses
        # save(), so on_trigger_added is not called automatically).
        trigger_handler = target.trigger_handler
        if trigger_handler is not None:
            for new_trigger in created_triggers:
                trigger_handler.on_trigger_added(new_trigger)

    # Auto-increment bridged stats via the cached handler.
    try:
        sheet_data = target.sheet_data
    except ObjectDoesNotExist:
        sheet_data = None
    if sheet_data is not None:
        for rule in handler.stat_rules_for_event(ConditionEventType.GAINED):
            sheet_data.stats.increment(rule.stat, amount=rule.increment_amount)


def _notify_stories_condition_applied(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    instance: ConditionInstance,
) -> None:
    """Route condition-applied events to the stories reactivity module.

    Only fires when the target is a playable character with a sheet; if
    the target has no CharacterSheet (e.g., an NPC ObjectDB that isn't on
    the roster), silently skip — nothing to re-evaluate.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.stories.services.reactivity import on_condition_applied  # noqa: PLC0415

    try:
        sheet = target.sheet_data
    except CharacterSheet.DoesNotExist:
        return
    on_condition_applied(sheet, instance)


def _fire_condition_discovery(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    template: ConditionTemplate,
    fallback: "ObjectDB | None",  # noqa: OBJECTDB_PARAM
) -> None:
    """Fire the discovery ceremony for a discoverable condition that was just gained.

    The target's sheet receives it when that sheet can earn achievements, else the
    fallback character's sheet does, else no discovery is made.
    """
    if template.discovery_achievement_id is None:
        return
    from world.achievements.discovery import fire_first_discoveries  # noqa: PLC0415
    from world.achievements.services import can_earn_achievements  # noqa: PLC0415

    for character in (target, fallback):
        sheet = _sheet_or_none(character)
        if sheet is not None and can_earn_achievements(sheet):
            fire_first_discoveries(
                sheet,
                [template],
                first_body="{name} has been discovered for the first time.",
                personal_body="You have discovered {name}.",
            )
            return


def _sheet_or_none(character: "ObjectDB | None") -> "CharacterSheet | None":  # noqa: OBJECTDB_PARAM
    """Return ``character``'s sheet, or None when it has none."""
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    if character is None:
        return None
    try:
        return character.sheet_data
    except CharacterSheet.DoesNotExist:
        return None


def _notify_stories_condition_expired(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    condition: ConditionTemplate,
) -> None:
    """Route condition-removed events to the stories reactivity module.

    Covers Task 3.4 — the hook exists so future inverse/blocker-lifted
    predicates can flip on condition removal. Current CONDITION_HELD
    predicates don't un-flip on removal (SUCCESS is sticky).
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.stories.services.reactivity import on_condition_expired  # noqa: PLC0415

    try:
        sheet = target.sheet_data
    except CharacterSheet.DoesNotExist:
        return
    on_condition_expired(sheet, condition)


@transaction.atomic
def end_conditions(instances: "Iterable[ConditionInstance]") -> None:
    """End these conditions for good. Every way a whole condition ends goes through here.

    Removal by name or in bulk, a spent ward, rounds or time running out, unpaid upkeep, a
    used-up barrier and a dissolved bond all call this. Every row is deleted first and only
    then does anything follow from the removals, so a death that one of them held back is
    never resolved while another is still being taken off. A caller that finds them one at a
    time in a loop collects them and calls this once, after the loop. A row already deleted
    (``pk`` None) is skipped, so nothing follows twice.

    A row that takes a condition off as another arrives (``_finish_interactions``,
    ``process_damage_interactions``) is the one caller of ``_after_removal`` besides this:
    what follows there waits for the result of the row to land.

    When nothing follows, the queries do not grow with the number of conditions.
    """
    from world.scenes.action_services import (  # noqa: PLC0415
        settle_treatment_requests_for_condition,
    )
    from world.scenes.models import SceneActionRequest  # noqa: PLC0415
    from world.stories.services.reactivity import on_conditions_expired  # noqa: PLC0415

    ending = {instance.pk: instance for instance in instances if instance.pk is not None}
    if not ending:
        return
    # A queryset delete calls no row's ``delete()``, so what that does is done here: one
    # query finds which of these a treatment request points at.
    pointed_at = SceneActionRequest.objects.filter(
        target_condition_instance_id__in=list(ending)
    ).values_list("target_condition_instance_id", flat=True)
    for pk in set(pointed_at):
        settle_treatment_requests_for_condition(ending[pk])
    ConditionInstance.objects.filter(pk__in=ending).delete()

    holding_death_back = set(
        ConditionTemplate.objects.filter(
            pk__in={instance.condition_id for instance in ending.values()},
            properties__name="death_deferred",
        ).values_list("pk", flat=True)
    )
    bearers = {instance.target_id: instance.target for instance in ending.values()}
    if len(ending) > 1:
        _load_listeners(bearers.values())
    sheets = [_sheet_or_none(target) for target in bearers.values()]
    on_conditions_expired([sheet for sheet in sheets if sheet is not None])
    for instance_pk, instance in ending.items():
        instance.pk = None
        _after_removal(
            instance.target,
            instance,
            instance_pk,
            notify_stories=False,
            # One that had already faded settled its death then, so it settles none now.
            may_hold_death_back=instance.condition_id in holding_death_back
            and instance.resolved_at is None,
        )


def _load_listeners(bearers: "Iterable[ObjectDB]") -> None:
    """Load in one query the triggers of everything that will hear these removals."""
    owners = {}
    for target in bearers:
        location = target.location
        if location is not None:
            owners.update({obj.pk: obj for obj in (location, *location.contents)})
    fill_trigger_rows(
        [obj.trigger_handler for obj in owners.values() if obj.trigger_handler is not None]
    )


def _after_removal(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    instance: ConditionInstance,
    instance_pk: int,
    *,
    notify_stories: bool = True,
    may_hold_death_back: bool = True,
) -> None:
    """What every removal sets off once ``instance``, which had ``instance_pk``, is deleted.

    ``end_conditions`` tells stories once for all it ends, and reads in one query which of
    them can hold a death back.
    """
    condition = instance.condition
    source = instance.source_character or instance.source_technique
    target_location = target.location

    _invalidate_condition_handler(target)
    if target_location is not None:
        emit_event(
            EventName.CONDITION_REMOVED,
            ConditionRemovedPayload(
                target=target,
                instance_id=instance_pk,
                template=condition,
                source=source,
            ),
            location=target_location,
        )
    if notify_stories:
        _notify_stories_condition_expired(target, condition)
    _refresh_room_if_concealing(target, condition)
    if may_hold_death_back:
        _resolve_deferred_death_on_expiry(target, condition)


def spend_condition_use(
    instance: ConditionInstance,
    *,
    narration: SpendNarration = SpendNarration.FULL,
) -> bool:
    """End a once-only (``UNTIL_USED``) condition because it was just used (#4584).

    The one primitive every "once then spent" effect calls: a blessing whose term helped
    a real roll (``spend_contributing_conditions``), and the reactive wards and markers
    that fire once. Spending is a full removal through
    ``end_conditions``, so CONDITION_REMOVED, the stories hook and every other removal side
    effect run exactly as for any other removal.

    The bearer's trigger cache is then refreshed synchronously. The instance's reactive
    Trigger rows cascade away with it, but ``TriggerHandler.invalidate`` defers its reset
    to commit, and ``resolve_round`` is one transaction: without the refresh a ward spent
    on the first hit of a round would still fire on the second. ``hasattr`` guards a bare
    ObjectDB target with no handler, as ``_invalidate_condition_handler`` does.

    Returns True when this call ended the instance. Returns False, touching nothing, when
    the instance is already gone (``pk is None``, so spending twice is harmless) or its
    template is not ``UNTIL_USED`` (a lasting condition is never spent by use).

    The spend is then told (#4587): the template's authored ``spent_narration``, else a
    plain line, to the fight's room or privately (``narrate_reactive_moment``). ``narration``
    trims that for a caller that already told the event (``AUTHORED_ONLY``) or whose
    spending is not an event a player sees (``NONE``, the one-shot marker adapters).
    """
    if instance.pk is None:
        return False
    if instance.condition.default_duration_type != DurationType.UNTIL_USED:
        return False
    target = instance.target
    told = narration != SpendNarration.NONE
    if told:
        from world.conditions.reactive_narration import (  # noqa: PLC0415
            narrate_reactive_moment,
            reactive_moment_hidden,
        )

        # Decided before the teardown: a once-only concealing condition no longer conceals
        # once it is deleted, and its spent line must not then go to the room.
        hidden = reactive_moment_hidden(instance)
    end_conditions([instance])
    if hasattr(target, "trigger_handler"):
        target.trigger_handler.refresh()
    if told:
        narrate_reactive_moment(
            instance,
            ReactiveMoment.SPENT,
            plain_fallback=narration == SpendNarration.FULL,
            hidden=hidden,
        )
    return True


@transaction.atomic
def remove_condition(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    condition: ConditionTemplate,
    *,
    remove_all_stacks: bool = True,
    include_suppressed: bool = False,
) -> bool:
    """
    Remove a condition from a target.

    Args:
        target: The ObjectDB instance
        condition: ConditionTemplate instance
        remove_all_stacks: If False, only remove one stack
        include_suppressed: Also remove the condition if it is currently
            suppressed (default skips suppressed instances)

    Returns:
        True if condition was removed

    Emits reactive events:
    - CONDITION_REMOVED (post-delete, frozen)
    """
    instance = get_condition_instance(
        target, condition, include_suppressed=include_suppressed, include_faded=True
    )
    if not instance:
        return False

    instance_pk = instance.pk
    source = instance.source_character or instance.source_technique
    target_location = target.location

    if not remove_all_stacks and instance.stacks > 1:
        instance.stacks -= 1
        instance.save()
        _invalidate_condition_handler(target)
        if target_location is not None:
            emit_event(
                EventName.CONDITION_REMOVED,
                ConditionRemovedPayload(
                    target=target,
                    instance_id=instance_pk,
                    template=condition,
                    source=source,
                ),
                location=target_location,
            )
        # Single-stack reduction does not fully lift the condition; no
        # stories re-evaluation needed until the condition is gone.
        return True

    end_conditions([instance])
    return True


def _resolve_deferred_death_on_expiry(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    condition: "ConditionTemplate",
) -> None:
    """Resolve a pending death this expiring condition was deferring.

    Checks the removed condition carried the 'death_deferred' property, then two
    independent pending flags: ``CharacterVitals.death_deferred_pending`` (set when
    CHARACTER_KILLED was suppressed during damage resolution — emits the event) and
    ``death_certain_pending`` (#4098 — Soulfray made the death certain while this
    condition held; applies through ``apply_pending_certain_death``, which waits for
    the LAST deferring condition when more than one is active, e.g. Audere Majora
    crossed while plain Audere also holds). Neither is gated on the other.
    """
    if not condition.properties.filter(name="death_deferred").exists():
        return

    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    try:
        sheet = target.sheet_data
        vitals = CharacterVitals.objects.get(character_sheet=sheet)
    except (CharacterVitals.DoesNotExist, CharacterSheet.DoesNotExist):
        return

    if vitals.death_deferred_pending:
        vitals.death_deferred_pending = False
        vitals.save(update_fields=["death_deferred_pending"])

        target_location = target.location
        if target_location is not None:
            from flows.constants import EventName  # noqa: PLC0415
            from flows.events.payloads import CharacterKilledPayload  # noqa: PLC0415

            emit_event(
                EventName.CHARACTER_KILLED,
                CharacterKilledPayload(character=target, source_event=None),
                location=target_location,
            )

    if vitals.death_certain_pending:
        from world.vitals.services import apply_pending_certain_death  # noqa: PLC0415

        apply_pending_certain_death(sheet)


@transaction.atomic
def remove_conditions_by_category(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    category: "ConditionCategory",
) -> list[ConditionTemplate]:
    """
    Remove all conditions in a category from a target.

    Args:
        target: The ObjectDB instance
        category: ConditionCategory instance to remove

    Returns:
        List of removed ConditionTemplates
    """
    instances = list(get_active_conditions(target, category=category, include_faded=True))
    end_conditions(instances)
    return [instance.condition for instance in instances]


@transaction.atomic
def expire_end_of_combat_conditions(
    targets: Iterable["ObjectDB"],  # noqa: OBJECTDB_PARAM
) -> list[ConditionTemplate]:
    """Remove all UNTIL_END_OF_COMBAT conditions from the given targets.

    Called when a combat encounter completes (see
    ``world.combat.services.cleanup_completed_encounter``). The duration
    countdown in ``_process_duration_and_progression`` only decrements ROUNDS
    instances, so nothing else expires end-of-combat conditions — without this
    sweep they would persist indefinitely after combat ends.

    Reuses ``remove_condition`` per instance so the full teardown fires
    (CONDITION_REMOVED reactive event, stories notification, deferred-death
    resolution). Suppressed instances are included. Idempotent: targets with
    no such conditions are no-ops, so it composes safely with system-specific
    sweeps that already removed their own buffs (e.g. covenant rites).

    Args:
        targets: ObjectDB instances to sweep (encounter participants and
            opponents). ``None`` entries are ignored.

    Returns:
        The list of removed ConditionTemplates.
    """
    target_list = [t for t in targets if t is not None]
    if not target_list:
        return []

    instances = ConditionInstance.objects.filter(
        target_id__in=[t.pk for t in target_list],
        condition__default_duration_type=DurationType.UNTIL_END_OF_COMBAT,
    ).select_related("condition", "target")

    removed: list[ConditionTemplate] = []
    for instance in instances:
        was_removed = remove_condition(instance.target, instance.condition, include_suppressed=True)
        if was_removed:
            removed.append(instance.condition)
    return removed


def acute_peril_hand_off_condition_ids() -> list[int]:
    """Primary keys of the acute-peril conditions combat hands to a scene round at its end.

    Bleeding Out and Plummeting, as ``VitalsConsequenceConfig`` designates them (#4739);
    an unset designation drops out. The single source of truth for that set: shared by
    ``world.combat.aftermath.has_acute_peril`` (which decides the hand-off) and
    ``settle_round_effects`` (which leaves these rows to the scene round).
    """
    from world.vitals.peril_designations import (  # noqa: PLC0415
        bleed_out_condition_id,
        plummeting_condition_id,
    )

    return [pk for pk in (bleed_out_condition_id(), plummeting_condition_id()) if pk is not None]


def _settle_into_wall_clock(
    instance: ConditionInstance, *, config: SettleConfig, now: datetime
) -> None:
    """Turn one round-counted instance into a real-time expiry (#4120).

    A sight lasts ``config.sight_seconds`` however many rounds it had left (#5403): its
    count only covers the turn it lasts in a fight.
    """
    if is_sight(instance.condition):
        seconds = config.sight_seconds
    else:
        seconds = instance.rounds_remaining * config.settled_seconds_per_round
    instance.expires_at = now + timedelta(seconds=seconds)
    instance.last_settled_tick_at = now
    instance.rounds_remaining = None
    instance.save(update_fields=["expires_at", "last_settled_tick_at", "rounds_remaining"])


def last_for_rounds(instance: ConditionInstance, rounds: int, *, until: datetime | None) -> None:
    """Let ``instance`` last this many more rounds, counted by whoever ticks them, and no
    longer than ``until``."""
    instance.rounds_remaining = max(0, rounds)
    instance.expires_at = until
    instance.save(update_fields=["rounds_remaining", "expires_at"])


def last_for_seconds(instance: ConditionInstance, seconds: int) -> None:
    """Let ``instance`` last this many more seconds of real time."""
    instance.rounds_remaining = None
    instance.expires_at = timezone.now() + timedelta(seconds=seconds)
    instance.save(update_fields=["rounds_remaining", "expires_at"])


def _in_a_fight(instance: ConditionInstance) -> bool:
    """Whether the bearer stands on either side of an open combat encounter."""
    from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415

    sheet = _sheet_or_none(instance.target)
    if sheet is not None and resolve_combat_round_context(sheet) is not None:
        return True
    return any(row.encounter.completed_at is None for row in instance.target.cached_opponent_rows)


def _start_cast_clock(instance: ConditionInstance) -> None:
    """Start the real-time clock on a condition cast outside a fight (#5403, ADR-4120).

    ``settled_effects_tick`` removes it when the time is up. Only a combat encounter
    keeps the round count, on either side of it: a battle's rounds count no condition
    down, and a scene round can end with rounds left, which would leave the condition on
    for good. Acute perils stay counted in scene rounds. A hold on someone's allegiance
    keeps its count until a fight ends.
    """
    if (
        instance.rounds_remaining is None
        or instance.condition.sets_allegiance
        or instance.condition_id in acute_peril_hand_off_condition_ids()
    ):
        return
    if _sheet_or_none(instance.target) is None or _in_a_fight(instance):
        return
    _settle_into_wall_clock(instance, config=get_settle_config(), now=timezone.now())


def restart_cast_clock(instance: ConditionInstance) -> None:
    """Give a condition its full real time again, for one that waited for an answer."""
    if not _is_converted(instance, instance.condition):
        return
    now = timezone.now()
    instance.expires_at = now + (instance.expires_at - instance.last_settled_tick_at)
    instance.last_settled_tick_at = now
    instance.save(update_fields=["expires_at", "last_settled_tick_at"])


@transaction.atomic
def settle_round_effects(
    targets: Iterable["ObjectDB"],  # noqa: OBJECTDB_PARAM - mirrors expire_end_of_combat_conditions
) -> list[ConditionInstance]:
    """Convert round-counted conditions on the targets into wall-clock expiries (#4120).

    Rounds only tick inside combat, so a ROUNDS condition that outlives its fight
    would otherwise sit frozen forever. On settle, each unresolved ROUNDS instance
    with a round count becomes ``expires_at = now + rounds * settled_seconds_per_round``
    and its round counter is cleared. Idempotent: a converted row has no round
    count, so a second run skips it. Acute-peril conditions (Bleeding Out, Plummeting)
    are skipped: combat hands them to a scene round that keeps counting them in rounds.
    A sight lasts ``SettleConfig.sight_seconds`` however many rounds it had left (#5403).

    Args:
        targets: ObjectDB instances to settle. ``None`` entries are ignored.

    Returns:
        The converted ConditionInstances.
    """
    target_list = [t for t in targets if t is not None]
    if not target_list:
        return []

    instances = list(
        ConditionInstance.objects.filter(
            target_id__in=[t.pk for t in target_list],
            condition__default_duration_type=DurationType.ROUNDS,
            rounds_remaining__isnull=False,
            resolved_at__isnull=True,
        )
        .exclude(condition_id__in=acute_peril_hand_off_condition_ids())
        .select_related("condition")
    )
    if not instances:
        return []

    config = get_settle_config()
    now = timezone.now()
    for instance in instances:
        _settle_into_wall_clock(instance, config=config, now=now)
    return instances


@transaction.atomic
def expire_scene_scoped_conditions(
    targets: Iterable["ObjectDB"],  # noqa: OBJECTDB_PARAM
) -> list[ConditionTemplate]:
    """Remove all SCENE-duration conditions from the given targets.

    Called when a scene finishes (see ``finish_scene_full`` in
    ``world.scenes.scene_admin_services``). Mirrors
    ``expire_end_of_combat_conditions``: queries by
    ``condition__default_duration_type=DurationType.SCENE`` and calls
    ``remove_condition`` per instance so the full teardown fires
    (CONDITION_REMOVED reactive event, stories notification, deferred-death
    resolution). Suppressed instances are included.

    Idempotent: targets with no SCENE-duration conditions are no-ops, so it
    composes safely with system-specific sweeps that already removed their own
    scene-scoped state.

    Args:
        targets: ObjectDB instances to sweep (scene participants). ``None``
            entries are ignored.

    Returns:
        The list of removed ConditionTemplates.
    """
    target_list = [t for t in targets if t is not None]
    if not target_list:
        return []

    instances = ConditionInstance.objects.filter(
        target_id__in=[t.pk for t in target_list],
        condition__default_duration_type=DurationType.SCENE,
    ).select_related("condition", "target")

    removed: list[ConditionTemplate] = []
    for instance in instances:
        was_removed = remove_condition(instance.target, instance.condition, include_suppressed=True)
        if was_removed:
            removed.append(instance.condition)
    return removed


# =============================================================================
# Interaction Processing
# =============================================================================


def _tally_damage_interaction(
    result: DamageInteractionResult, interaction: ConditionDamageInteraction
) -> None:
    """Add the interaction's damage modifier, listing it for narration if it does anything."""
    # Track interactions with a non-trivial effect for narration (#2018).
    is_non_trivial = (
        interaction.damage_modifier_percent != 0
        or interaction.removes_condition
        or interaction.applies_condition is not None
    )
    if is_non_trivial:
        result.fired_interactions.append(interaction)

    # Accumulate damage modifier
    result.damage_modifier_percent += interaction.damage_modifier_percent


def _collect_damage_conditions(
    result: DamageInteractionResult, application: ApplyConditionResult
) -> None:
    if application.success and application.instance:
        result.applied_conditions.append(application.instance)
    result.applied_conditions.extend(application.applied_conditions)


@transaction.atomic
def process_damage_interactions(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    damage_type: DamageType,
    *,
    source_character: "ObjectDB | None" = None,  # noqa: OBJECTDB_PARAM
) -> DamageInteractionResult:
    """
    Process condition interactions when target takes damage.

    Args:
        target: The ObjectDB taking damage
        damage_type: DamageType instance
        source_character: Who dealt the damage; named on a condition it sets off that
            can end in death (#5664).

    Returns:
        DamageInteractionResult with modifier percent and condition changes.
        Caller applies the modifier to their damage calculation.
    """
    dtype = damage_type

    result = DamageInteractionResult(
        damage_modifier_percent=0,
        removed_conditions=[],
        applied_conditions=[],
    )

    # Get all damage interactions for active conditions
    active_instances = list(get_active_conditions(target))
    condition_ids = [i.condition_id for i in active_instances]

    interactions = ConditionDamageInteraction.objects.filter(
        condition_id__in=condition_ids,
        damage_type=dtype,
    ).select_related("condition", "applies_condition")

    instance_map = {i.condition_id: i for i in active_instances}
    taken_off: list[tuple[int, ConditionInstance]] = []

    for interaction in interactions:
        instance = instance_map.get(interaction.condition_id)
        # A condition an earlier row applied may have taken this one off (#5854).
        if instance is None or instance.pk is None:
            continue

        _tally_damage_interaction(result, interaction)

        # Handle condition removal
        if interaction.removes_condition:
            result.removed_conditions.append(instance)
            taken_off.append((instance.pk, instance))
            instance.delete()
            del instance_map[interaction.condition_id]

        # Handle applying new condition
        if not interaction.applies_condition:
            continue
        harms = source_character is not None and can_end_in_death(interaction.applies_condition)
        apply_result = apply_condition(
            target,
            interaction.applies_condition,
            severity=interaction.applied_condition_severity,
            source_character=source_character if harms else None,
            source_description=f"Triggered by {dtype.name} damage",
            modifier_level=level_of(source_character),
        )
        _collect_damage_conditions(result, apply_result)

    # apply_condition and _after_removal each clear the bearer's cached conditions. The
    # removals wait for every row, so one that lands and also holds a death back counts.
    for instance_pk, instance in taken_off:
        _after_removal(target, instance, instance_pk)

    return result


# =============================================================================
# Modifier Queries
# =============================================================================


def _passive_capability_grants(character_sheet: "CharacterSheet") -> dict[int, int]:
    """Thread-passive CapabilityType PK -> value granted to ``character_sheet`` (#751 B2).

    Single source of thread-passive grants — delegates to the B1 handler
    (``CharacterThreadHandler.passive_capability_grants``), the canonical,
    engagement-gated authority. Prefers the character's memoized ``.threads``
    handler (a typeclass ``cached_property`` returning the same instance across
    calls in a request), so a sweep over many techniques reuses one cached grant
    dict instead of re-querying per requirement (no N+1). Falls back to a fresh
    ``CharacterThreadHandler`` only when ``.threads`` is unavailable — e.g. when
    ``character_sheet.character`` is a bare ObjectDB (the test setup in
    test_services.py), where that lazy property is absent. The handler only needs
    ``character.sheet_data``, which a sheet-bearing ObjectDB always exposes.
    Magic is imported locally to avoid a circular import at module load.

    #2708: the value is no longer always 1 — ``ThreadPullEffect``-sourced grants are
    curved by thread level and power (see the handler's cache docstring); the #2022
    ``CovenantRole.granted_capabilities`` M2M source stays flat at 1.

    #2708 Task 8: this function does NOT take an ``action_ctx`` parameter.
    ``CharacterThreadHandler.passive_capability_grants()``
    gates its tier-0 CAPABILITY_GRANT rows on permanent-capacity checks only
    (``min_thread_level`` + COVENANT_ROLE engagement) — never on demonstrable ambient
    activation (``_anchor_ambiently_active``, the predicate ``contextual_thread_power``
    reads). A TRAIT-kind thread's tier-0 CAPABILITY_GRANT is possessed capacity ("you
    know how to pick locks") rather than an in-the-moment demonstration ("you are
    picking a lock right now"), so it stays lit regardless of what action is being
    attempted. Threading a currently-inert ``action_ctx`` through here would be a
    fabricated no-op parameter, not a real wire-up — if a future design decision gates
    passive grants on ambient activation too, this docstring is where that wiring
    belongs.
    """
    character = character_sheet.character
    try:
        handler = character.threads
    except AttributeError:
        from world.magic.handlers import CharacterThreadHandler  # noqa: PLC0415

        handler = CharacterThreadHandler(character)
    return handler.passive_capability_grants()


def _active_pull_capability_grants(character_sheet: "CharacterSheet") -> dict[int, int]:
    """Paid-pull CAPABILITY_GRANT values from active CombatPull rows (#2730).

    Thin wrapper over ``CharacterCombatPullHandler.active_pull_capability_grants``,
    mirroring ``_passive_capability_grants``'s pattern (try the character's
    memoized handler, fall back to a fresh instance on AttributeError). Returns
    an empty dict when the character has no active combat pulls — the common
    case outside combat.
    """
    character = character_sheet.character
    try:
        handler = character.combat_pulls
    except AttributeError:
        from world.combat.handlers import CharacterCombatPullHandler  # noqa: PLC0415

        handler = CharacterCombatPullHandler(character)
    return handler.active_pull_capability_grants()


def scaled_capability_effect_tenths(
    effect: ConditionCapabilityEffect, instance: ConditionInstance
) -> int:
    """One capability effect's tenths of a level on one active instance (#5350).

    The one scaling rule every capability read shares. An effect with ``scales_with_severity``
    set has its ``level_tenths`` multiplied by the condition instance's ``effective_severity``
    (#2708); otherwise a staged condition's is multiplied by the current stage's
    ``severity_multiplier``. This precedence (severity branch wins; stage multiplier is the
    elif, never both) mirrors ``get_condition_modifier_total`` exactly: ``effective_severity``
    already folds the stage multiplier in, so applying both would double-count. Do not "fix"
    the elif into an if. The result counts once for each of the instance's ``effect_stacks``
    (#5647).
    """
    modifier = effect.level_tenths
    if effect.scales_with_severity:
        modifier = int(modifier * instance.effective_severity)
    elif instance.current_stage:
        modifier = int(modifier * instance.current_stage.severity_multiplier)
    return modifier * instance.effect_stacks


def get_capability_status(
    character_sheet: "CharacterSheet",
    capability: CapabilityType,
) -> CapabilityStatus:
    """
    Get the status of a capability for a target based on active conditions.

    Collects additive tenths of a level from all active ConditionCapabilityEffect rows
    that target this capability (``scaled_capability_effect_tenths`` scales each). Floor
    at 0.

    Args:
        character_sheet: The character's CharacterSheet
        capability: CapabilityType instance

    Returns:
        CapabilityStatus with total ``level_tenths`` and per-condition breakdown
    """
    return _capability_status_of(character_sheet.character, capability)


def _capability_status_of(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - a character or a sheetless opponent
    capability: CapabilityType,
) -> CapabilityStatus:
    """``get_capability_status`` for any object that can carry conditions (#5350).

    Reads only the object's active conditions, so an opponent with no sheet is read the same
    way a character is. The rows come from the object's condition handler and the catalog's
    cached effect rows, so a repeat read costs no query (#5350). A lapsed in-game-time condition
    is left out of the sum, as ``active_condition_instances_by_sheet`` leaves it out; nothing
    is torn down here.
    """
    result = CapabilityStatus()

    for instance in target.conditions.current():
        effects = list(instance.condition.cached_capability_effects)
        if instance.current_stage:
            effects.extend(instance.current_stage.cached_capability_effects)

        for effect in effects:
            if effect.capability_id != capability.pk:
                continue
            modifier = scaled_capability_effect_tenths(effect, instance)
            result.level_tenths += modifier
            result.condition_contributions.append((instance, modifier))

    # Floor at 0
    result.level_tenths = max(0, result.level_tenths)

    return result


def capability_level_from_conditions(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - an opponent has no sheet; any carrier of conditions
    capability: CapabilityType,
) -> Decimal:
    """An object's capability level from its innate level and its active conditions (#5350).

    For a target with no sheet, such as a combat opponent. The innate level plus every active
    condition effect's ``level_tenths / 10`` and the room's lighting row, floored at 0. A
    character with a sheet is read
    by ``get_effective_capability_level``, which adds the sources a sheet carries.
    """
    from world.locations.capability_effects import lighting_level_tenths  # noqa: PLC0415

    status = _capability_status_of(target, capability)
    condition_tenths = sum(modifier for _instance, modifier in status.condition_contributions)
    lighting_tenths = lighting_level_tenths(target.location, capability)
    return capability_level_from_points(
        capability,
        capability_points_for_tenths(condition_tenths)
        + capability_points_for_tenths(lighting_tenths),
    )


def scaled_condition_effect_value(
    effect: ConditionModifierEffect,
    instance: ConditionInstance,
    inputs: DerivedInputs | None = None,
) -> int:
    """One ConditionModifierEffect's contribution on one active instance (#4090).

    The single scaling rule every condition-modifier read shares: ``scales_with_severity``
    multiplies by the instance's effective severity; otherwise a staged instance scales
    by its current stage's ``severity_multiplier``. An effect with a derived-amount input
    (#4878) is ``value`` per step of that input on the condition's bearer instead, and
    neither severity nor stage scales it. ``inputs`` carries what only the caller knows, the
    soak of the opponent a technique damage hit lands on (#4892). Every kind counts once for
    each of the instance's ``effect_stacks`` (#5647).
    """
    value = effect.value
    if effect.has_amount_input:
        value = derived_amount(_bearer_sheet(instance), effect, effect.value, inputs)
    elif effect.scales_with_severity:
        value = int(effect.value * instance.effective_severity)
    elif instance.current_stage:
        value = int(effect.value * instance.current_stage.severity_multiplier)
    return value * instance.effect_stacks


def _bearer_sheet(instance: ConditionInstance) -> "CharacterSheet | None":
    """The character sheet of the object a condition is on, or None for one with no sheet."""
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    try:
        return instance.target.sheet_data
    except (AttributeError, CharacterSheet.DoesNotExist):
        return None


def scaled_resistance_value(
    modifier: ConditionResistanceModifier, instance: ConditionInstance
) -> int:
    """One ConditionResistanceModifier's contribution on one active instance (#4728).

    ``scales_with_severity`` multiplies by the instance's effective severity (which
    already folds in the stage multiplier). Without it the row is flat. Unlike
    ``scaled_condition_effect_value`` there is no stage-multiplier fallback: stage
    resistance rows are authored per stage as flat numbers (Abyssal Taint's Radiant
    -30 at Marked, -50 at Consumed), so multiplying them again would double-count.
    Every row counts once for each of the instance's ``effect_stacks`` (#5647).
    """
    value = modifier.modifier_value
    if modifier.scales_with_severity:
        value = int(value * instance.effective_severity)
    return value * instance.effect_stacks


def scaled_outgoing_damage(
    attacker: "ObjectDB | None",  # noqa: OBJECTDB_PARAM - PC body or NPC opponent body
    amount: int,
    damage_type: "DamageType | None",
) -> int:
    """*amount* after the attacker's own ConditionDamageDealtModifier rows (#4742).

    The one outgoing-damage seam: PC technique profiles, PC combo riders and joust
    strikes, and NPC attacks all call it with the hit's type (untyped is Physical).
    No attacker, or one with no condition handler, leaves the amount unchanged.
    Floored at 0.
    """
    if attacker is None or not hasattr(attacker, "conditions"):
        return amount
    percent = attacker.conditions.damage_dealt_percent(resolved_damage_type(damage_type))
    if percent == 0:
        return amount
    return max(0, int(amount * (100 + percent) / 100))


def scaled_damage_dealt_percent(
    modifier: "ConditionDamageDealtModifier", instance: ConditionInstance
) -> int:
    """One ConditionDamageDealtModifier's percent on one active instance (#4742).

    Same rule as ``scaled_resistance_value``: the severity flag multiplies by effective
    severity; otherwise the row is flat (stage rows are authored per stage). Every row
    counts once for each of the instance's ``effect_stacks`` (#5647).
    """
    percent = modifier.modifier_percent
    if modifier.scales_with_severity:
        percent = int(percent * instance.effective_severity)
    return percent * instance.effect_stacks


def get_condition_modifier_total(
    character_sheet: "CharacterSheet",
    modifier_target: "ModifierTarget",
    *,
    unscaled: bool = False,
    active_conditions: "Sequence[ConditionInstance] | None" = None,
) -> int:
    """Sum active-condition contributions to a mechanics ModifierTarget (#636).

    Walks every active condition on the character and sums the ``value`` of each
    ConditionModifierEffect that points at ``modifier_target``. Staged conditions
    scale by their current stage's severity_multiplier, mirroring
    get_capability_status. No floor here — the consumer (e.g. _derive_power) owns
    any clamping, since deltas may legitimately be negative.

    ``unscaled=True`` sums each effect's own ``value`` with no stage or severity scaling: a
    botch immunity is yes or no, so a stage multiplier below 1 never lowers it (#5424).

    Args:
        character_sheet: The character whose conditions are read.
        modifier_target: The mechanics.ModifierTarget to total contributions for.
        unscaled: Skip the stage and severity scaling.
        active_conditions: The character's active condition instances when the caller has
            already loaded them; read here otherwise.

    Returns:
        Integer sum of matching condition-effect contributions (0 when none).
    """
    target = character_sheet.character
    total = 0
    # A caller that already loaded the active conditions passes them, so they are not read
    # again in the same request.
    instances = (
        active_conditions if active_conditions is not None else get_active_conditions(target)
    )

    for instance in instances:
        query = Q(condition=instance.condition)
        if instance.current_stage:
            query |= Q(stage=instance.current_stage)
        effects = ConditionModifierEffect.objects.filter(query, modifier_target=modifier_target)

        for effect in effects:
            total += effect.value if unscaled else scaled_condition_effect_value(effect, instance)

    return total


def get_condition_modifier_breakdown(
    character_sheet: "CharacterSheet",
    modifier_target: "ModifierTarget",
    *,
    unscaled: bool = False,
    active_conditions: "Sequence[ConditionInstance] | None" = None,
) -> list[tuple[str, int]]:
    """Per-source sibling of get_condition_modifier_total (#639 power ledger).

    Returns one (source_label, value) row per active-condition ConditionModifierEffect
    that targets ``modifier_target`` — same walk/scaling as get_condition_modifier_total,
    but attributed per condition instead of summed. ``source_label`` is the condition's
    name. Staged conditions scale by current_stage.severity_multiplier (mirrors the total).
    The sum of returned values MUST equal get_condition_modifier_total for the same inputs
    (``unscaled`` included). Empty list when no contributions.
    """
    target = character_sheet.character
    rows: list[tuple[str, int]] = []
    instances = (
        active_conditions if active_conditions is not None else get_active_conditions(target)
    )

    for instance in instances:
        query = Q(condition=instance.condition)
        if instance.current_stage:
            query |= Q(stage=instance.current_stage)
        effects = ConditionModifierEffect.objects.filter(query, modifier_target=modifier_target)

        rows.extend(
            (
                instance.condition.name,
                effect.value if unscaled else scaled_condition_effect_value(effect, instance),
            )
            for effect in effects
        )

    return rows


def condition_target_contributions(
    character_sheet: "CharacterSheet",
    modifier_target: "ModifierTarget",
    *,
    lane: str,
    inputs: DerivedInputs | None = None,
) -> list[ModifierContribution]:
    """One CONDITION contribution per active ConditionModifierEffect on a target (#4726).

    The same walk as ``get_condition_modifier_total``, kept per effect so a pile tapers.
    An effect on a sized instance (a technique buff with a level and a size) reads
    ``lane``'s value table (``ValueTable.signed_value``), signed like its authored value,
    and is never scaled again by severity or stage, as on the check lane
    (``_check_modifier_for_target``). An unsized instance, or a pair no table row covers,
    keeps ``scaled_condition_effect_value``. The table loads only when a sized instance
    has a matching effect, so an ordinary read adds no query. A vow-stepped instance
    (#4747) adds the caster's size step as the contribution's untapered ``vow_part``.
    ``inputs`` (#4892) reaches a derived amount, as on ``modifier_target_contributions``.
    """
    instances = list(get_active_conditions(character_sheet.character))
    # One query for every active instance's condition and stage (#4730): a sheet reads this
    # once per buffed stat, so a query per instance would grow with the conditions carried.
    effects = (
        list(
            ConditionModifierEffect.objects.filter(
                Q(condition__in=[instance.condition_id for instance in instances])
                | Q(stage__in=[i.current_stage_id for i in instances if i.current_stage_id]),
                modifier_target=modifier_target,
            )
        )
        if instances
        else []
    )
    matched: list[tuple[ConditionInstance, ConditionModifierEffect]] = [
        (instance, effect)
        for instance in instances
        for effect in effects
        if effect.condition_id == instance.condition_id
        or (instance.current_stage_id and effect.stage_id == instance.current_stage_id)
    ]

    value_table = None
    if any(_is_sized(instance) for instance, _effect in matched):
        value_table = load_value_table(lane)

    return [
        _condition_contribution(instance, effect, value_table, inputs)
        for instance, effect in matched
    ]


def _condition_contribution(
    instance: ConditionInstance,
    effect: ConditionModifierEffect,
    value_table: ValueTable | None,
    inputs: DerivedInputs | None = None,
) -> ModifierContribution:
    """One effect on one instance as a CONDITION contribution (``condition_target_contributions``).

    A sized instance's effect is priced from the table (level and size kept for provenance);
    a derived amount (#4878) and an unsized instance read ``scaled_condition_effect_value``.
    """
    priced = (
        None
        if effect.has_amount_input
        else _priced_sized_modifier(instance, effect.value, value_table, instance.modifier_size)
    )
    label = instance.condition.name
    if instance.current_stage is not None:
        label = f"{label} ({instance.current_stage.name})"
    if priced is None:
        value, vow_part = scaled_condition_effect_value(effect, instance, inputs), 0
    else:
        value, vow_part = priced
    return ModifierContribution(
        source_kind=ModifierSourceKind.CONDITION,
        source_label=label,
        value=value,
        level=instance.modifier_level if priced is not None else None,
        size=instance.modifier_size if priced is not None else None,
        vow_part=vow_part,
    )


def active_condition_instances_by_sheet(sheet_ids: Iterable[int]) -> list[ConditionInstance]:
    """Active condition instances on many sheets, in one query and with no teardown (#4090).

    The pure-read sibling of ``get_active_conditions``: the canonical active predicate
    (``world.conditions.handlers.is_active_at``) plus skipping an in-game-time instance whose
    ``expires_at`` has passed. It never tears an expired instance down, because readers
    (a serializer, a listener's comprehension) must not write. CharacterSheet shares
    ObjectDB's pk, so each instance's ``target_id`` is its sheet pk. ``condition`` and
    ``current_stage`` are joined in.
    """
    ids = set(sheet_ids)
    if not ids:
        return []
    now = timezone.now()
    # Keep in sync with world.conditions.handlers.is_active_at in handlers.py
    return list(
        ConditionInstance.objects.filter(
            in_force_q(),
            target_id__in=ids,
        )
        .filter(
            Q(expires_at__isnull=True)
            | Q(expires_at__gt=now)
            | ~Q(condition__default_duration_type=DurationType.INGAME_TIME)
        )
        .select_related("condition", "current_stage")
    )


def condition_modifier_totals_by_sheet(
    sheet_ids: Iterable[int],
    modifier_target: "ModifierTarget",
) -> dict[int, int]:
    """Batched ``get_condition_modifier_total`` across many sheets (#4090).

    Two queries regardless of how many sheets: the active instances, then the matching
    template- and stage-level effects. CharacterSheet shares ObjectDB's pk, so a
    ConditionInstance's ``target_id`` is the sheet pk. Uses the canonical active predicate
    (``world.conditions.handlers.is_active_at``) and also skips an in-game-time instance
    whose ``expires_at`` has passed; unlike ``get_active_conditions`` it never tears an
    instance down, because readers (a serializer) must not write.
    """
    instances = active_condition_instances_by_sheet(sheet_ids)
    if not instances:
        return {}
    condition_ids = {instance.condition_id for instance in instances}
    stage_ids = {instance.current_stage_id for instance in instances if instance.current_stage_id}
    by_condition: dict[int, list[ConditionModifierEffect]] = {}
    by_stage: dict[int, list[ConditionModifierEffect]] = {}
    for effect in ConditionModifierEffect.objects.filter(
        Q(condition_id__in=condition_ids) | Q(stage_id__in=stage_ids),
        modifier_target=modifier_target,
    ):
        if effect.condition_id is not None:
            by_condition.setdefault(effect.condition_id, []).append(effect)
        else:
            by_stage.setdefault(effect.stage_id, []).append(effect)

    totals: dict[int, int] = {}
    for instance in instances:
        effects = list(by_condition.get(instance.condition_id, []))
        if instance.current_stage_id:
            effects.extend(by_stage.get(instance.current_stage_id, []))
        for effect in effects:
            totals[instance.target_id] = totals.get(
                instance.target_id, 0
            ) + scaled_condition_effect_value(effect, instance)
    return totals


@dataclass(frozen=True)
class ConditionModifierVowContribution:
    """One per-instance contribution to a ModifierTarget, carrying its source_vow (#2643).

    Vow-keyed sibling of the ``(source_label, value)`` tuples
    ``get_condition_modifier_breakdown`` returns — used where the caller needs to
    GROUP contributions by the applying condition instance's ``source_vow_id`` (the
    bounded team-damage-percent lane's diminishing-returns read) rather than just sum
    or label them.
    """

    source_vow_id: int | None
    source_name: str
    value: int


def get_condition_modifier_vow_contributions(
    character_sheet: "CharacterSheet",
    modifier_target: "ModifierTarget",
) -> list["ConditionModifierVowContribution"]:
    """Vow-keyed sibling of get_condition_modifier_breakdown (#2643).

    Identical walk/scaling to ``get_condition_modifier_breakdown``, but each row also
    carries the applying ``ConditionInstance.source_vow_id`` — the bounded
    team-damage-percent lane's read groups contributions by this before running vow-keyed
    diminishing returns (``world.magic.services.techniques.vow_keyed_diminished_total``)
    and clamping. A row with ``source_vow_id=None`` (no engaged role at apply time) is
    its own DR group, same as any named vow. The sum of returned values MUST equal
    ``get_condition_modifier_total`` for the same inputs. Empty list when no
    contributions.
    """
    target = character_sheet.character
    rows: list[ConditionModifierVowContribution] = []

    for instance in get_active_conditions(target):
        query = Q(condition=instance.condition)
        if instance.current_stage:
            query |= Q(stage=instance.current_stage)
        effects = ConditionModifierEffect.objects.filter(query, modifier_target=modifier_target)

        rows.extend(
            ConditionModifierVowContribution(
                source_vow_id=instance.source_vow_id,
                source_name=instance.condition.name,
                value=scaled_condition_effect_value(effect, instance),
            )
            for effect in effects
        )

    return rows


def priced_percent_severity(*, effective_power: int, target: "ObjectDB") -> int:  # noqa: OBJECTDB_PARAM
    """Apply-time percent severity for the bounded team-damage-percent lane (#2643).

    Power buys the percentage; the price scales inversely with the buffed target's
    level — the same cast power buys a smaller percentage on a higher-level target::

        severity = clamp(round(effective_power * PCT_PER_POWER_TENTHS / 10
                                / max(1, target_level)),
                          1, TEAM_BUFF_LANE_CAP_PERCENT)

    ``target_level`` resolves generically for whoever the condition landed on (a
    team_damage_percent-carrying condition can target an ally OR an enemy — see
    ``world.magic.services.condition_application.apply_technique_conditions``):
    a PC target reads ``CharacterSheet.current_level``; a ``CombatOpponent`` target
    reads its pseudo-level from ``OPPONENT_TIER_LEVEL`` (tier -> level,
    ``world.combat.constants``); an unresolvable target defaults to level 1 (no
    dampening). Floor 1 (a landed buff always grants something); ceiling is the
    bounded lane's own cap — the read side clamps again after vow-keyed DR, but a
    single write should never itself exceed what the lane could legally display.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.combat.constants import OPPONENT_TIER_LEVEL  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.magic.constants import (  # noqa: PLC0415
        PCT_PER_POWER_TENTHS,
        TEAM_BUFF_LANE_CAP_PERCENT,
    )

    target_level = 1
    sheet = CharacterSheet.objects.filter(character=target).first()
    if sheet is not None:
        target_level = sheet.current_level
    else:
        opponent = CombatOpponent.objects.filter(objectdb=target).first()
        if opponent is not None:
            target_level = OPPONENT_TIER_LEVEL.get(opponent.tier, 1)

    raw = effective_power * PCT_PER_POWER_TENTHS / 10 / max(1, target_level)
    return max(1, min(TEAM_BUFF_LANE_CAP_PERCENT, round(raw)))


def capability_value_at_level(level: Decimal) -> int:
    """A capability level read as check points on the CHECK curve (#5350).

    ``round_half_up(value_at_level(level, CHECK))``, so "above 0" still means "can attempt".
    A level of 0 or less is 0 without reading the table. Raises ``ModifierConfigError`` when
    the level needs a row the CHECK lane does not have.
    """
    if level <= 0:
        return 0
    return round_half_up(value_at_level(level, ModifierLane.CHECK))


def _top_check_row() -> tuple[int, int] | None:
    """The CHECK lane's top (level, baseline), the deepest a penalty counts, or None with no rows.

    Two conditions' penalties may add past the table (#5664). A capability floors at 0, so
    a penalty past the top row would change nothing and counts as the top row. A bonus past
    it raises ``ModifierConfigError``.
    """
    table = load_baselines(ModifierLane.CHECK)
    if not table.levels:
        return None
    return table.levels[-1], table.baselines[-1]


def capability_points_for_tenths(tenths: int) -> int:
    """Tenths of a level read as signed check points: the mirror of ``capability_value_at_level``.

    A condition's effect of -10 tenths is one level down, so it reads as the negative of one
    level's value. 0 reads 0 without touching the table. Where an effect has to meet a
    quantity already in check points (the availability oracle's item and modifier sources),
    this is the one conversion.

    A penalty bigger than the CHECK lane's top row counts as the top row
    (``_top_check_row``). A bonus past the top row raises ``ModifierConfigError``, as does a
    table with no rows.
    """
    if tenths == 0:
        return 0
    level = Decimal(abs(tenths)) / TENTHS_PER_LEVEL
    if tenths < 0 and (top := _top_check_row()) is not None:
        level = min(level, Decimal(top[0]))
    magnitude = capability_value_at_level(level)
    return magnitude if tenths > 0 else -magnitude


def capability_level_from_points(capability: CapabilityType, points: int) -> Decimal:
    """A capability's level: its innate level plus the level ``points`` reach, floored at 0.

    The one place a capability's summed check points become a level (#5350, owner ruling
    2026-12-16: "Every source of a capability adds points, and the total is turned into a level
    once"). Every source (a condition effect, a lighting row, a distinction, a thread, a pull, a
    carried item) adds points first; ``points_to_level`` reads the sum, and a negative sum is a
    negative level that mirrors the positive one. A negative sum past the table counts as its
    top row (``_top_check_row``).
    """
    level = Decimal(capability.innate_level_tenths) / TENTHS_PER_LEVEL
    if points < 0 and (top := _top_check_row()) is not None:
        points = max(points, -top[1])
    if points:
        level += points_to_level(points)
    return max(Decimal(0), level)


def get_capability_value(
    character_sheet: "CharacterSheet",
    capability: CapabilityType,
) -> int:
    """
    Get the value of a capability from a character's conditions alone, as check points.

    Convenience wrapper around get_capability_status: the conditions' total level
    (``level_tenths / 10``) read on the CHECK curve. Floor at 0.

    Args:
        character_sheet: The character's CharacterSheet
        capability: CapabilityType instance

    Returns:
        Integer value (0 = effectively blocked / not possessed)
    """
    status = get_capability_status(character_sheet, capability)
    return capability_value_at_level(Decimal(status.level_tenths) / TENTHS_PER_LEVEL)


def get_effective_capability_level(
    character_sheet: "CharacterSheet",
    capability: CapabilityType,
    *,
    action_ctx: "PullActionContext | None" = None,  # noqa: ARG001 - see docstring
) -> Decimal:
    """Effective capability level = the innate level, plus the level the summed points of every
    source reach, floored at 0 (#5350).

    One path, ruled 2026-12-16: "Every source of a capability adds points, and the total is
    turned into a level once." The sources keep their own columns and each adds check points:
    a CharacterModifier (distinctions, species gifts and alternate forms via
    ModifierTarget.target_capability), a thread grant, a combat pull, the best carried-item
    grant, the active condition effects (their ``level_tenths`` turned into points by
    ``capability_points_for_tenths``) and the room's lighting row for it
    (``lighting_level_tenths``, turned the same way). They are summed, then read once as the
    level those points reach on the CHECK curve (``capability_level_from_points``: below level 1
    a fraction of the first step, and a negative sum a negative level). So a one-level penalty
    from a condition is one step down the curve, and a capability with no innate level and 12
    points of grant reads as the level 12 points are, and its value is those 12 points again.

    **Items (#4445):** the item term is the best value among the ``ITEM`` sources the
    availability oracle reads (``world.mechanics.services.item_capability_values``), so both
    oracles agree. The best, never the sum: two torches, or a torch and a lantern, count
    once at the stronger.

    **No technique term (#5503, ADR-5503):** knowing a technique gives none of its
    capabilities. A technique's ``TechniqueCapabilityGrant`` is what one cast of it can
    do; it counts here only through a condition its cast left on her
    (``TechniqueAppliedCondition`` carrying ``ConditionCapabilityEffect`` rows), while
    that condition lasts. ``TraitCapabilityDerivation`` deliberately does NOT fold in here
    either (ruled availability-only).

    A species-wide level is the species grant's benefit condition (applied at finalize), so
    it reaches this value through the condition term.

    **``action_ctx`` (#2708 Task 8):** the caller's real action context. Since #5503 no term
    reads it. It stays on the signature for the thread grant terms, the place
    ``_passive_capability_grants``'s docstring names for gating a grant on what the
    character is doing, so those callers keep describing their action.

    Args:
        character_sheet: The character's CharacterSheet.
        capability: CapabilityType instance
        action_ctx: Optional real action context (keyword-only); currently unread.

    Returns:
        The level on the check curve (0 = effectively blocked / not possessed).
    """
    now = timezone.now()
    modifier_total = sum(
        m.value
        for m in character_sheet.cached_modifiers
        if m.target.target_capability_id == capability.pk
        and (m.expires_at is None or m.expires_at > now)
    )
    status = get_capability_status(character_sheet, capability)
    condition_tenths = sum(modifier for _instance, modifier in status.condition_contributions)
    # Thread-passive grants (#751 B2): an engaged tier-0 role CAPABILITY_GRANT
    # means the capability is POSSESSED. Folded here rather than in
    # get_capability_status because that chokepoint is shared with
    # get_capability_value, whose condition-only semantics must stay intact.
    # #2708: thread-sourced grants are curved by thread level and power; see
    # CharacterThreadHandler._passive_capability_grants_cache.
    granted = _passive_capability_grants(character_sheet)
    grant_floor = granted.get(capability.pk, 0)
    pull_value = _active_pull_capability_grants(character_sheet).get(capability.pk, 0)
    # world.mechanics.services imports this module.
    from world.mechanics.services import item_capability_values  # noqa: PLC0415

    item_value = item_capability_values(character_sheet.character).get(capability.pk, 0)
    # The room she stands in lights or darkens it (#5350): a lighting row moves the capability
    # by tenths of a level, and the floor in ``capability_level_from_points`` keeps it from
    # going under 0.
    from world.locations.capability_effects import lighting_level_tenths  # noqa: PLC0415

    lighting_tenths = lighting_level_tenths(character_sheet.character.location, capability)
    points = (
        modifier_total
        + grant_floor
        + pull_value
        + item_value
        + capability_points_for_tenths(condition_tenths)
        + capability_points_for_tenths(lighting_tenths)
    )
    return capability_level_from_points(capability, points)


def get_effective_capability_value(
    character_sheet: "CharacterSheet",
    capability: CapabilityType,
    *,
    action_ctx: "PullActionContext | None" = None,
) -> int:
    """Effective capability value: the effective level read as check points (#5350).

    ``capability_value_at_level(get_effective_capability_level(...))``, so "above 0" still
    means "can attempt" and ``HasCapability(name, minimum=1)`` needs no change. See
    ``get_effective_capability_level`` for what the level adds up.

    Returns:
        Integer effective capability value (0 = effectively blocked / not possessed)
    """
    return capability_value_at_level(
        get_effective_capability_level(character_sheet, capability, action_ctx=action_ctx)
    )


def capability_points_from_innate(
    character_sheet: "CharacterSheet",
    capability: CapabilityType,
    *,
    action_ctx: "PullActionContext | None" = None,
) -> int:
    """How many check points the capability stands above (or below) its innate level (#5350).

    ``levels_to_points(level - innate_level, holder_level=<the character's level>)``: an
    unimpaired character contributes exactly 0 (#2704, D3), impairment is negative and
    superhuman capacity positive, each walking the authored CHECK rows from the character's
    own level. Raises ``ModifierConfigError`` when the walk needs a row the lane lacks.
    """
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )

    level = get_effective_capability_level(character_sheet, capability, action_ctx=action_ctx)
    gap = level - Decimal(capability.innate_level_tenths) / TENTHS_PER_LEVEL
    if gap == 0:
        return 0
    return levels_to_points(gap, holder_level=get_character_path_level(character_sheet.character))


def condition_capability_contributions(
    character_sheet: "CharacterSheet",
) -> list[ConditionCapabilityContribution]:
    """What each active condition adds to each capability, with its marks (#5066).

    One entry per (condition instance, capability), its effects summed in tenths of a level
    and scaled by severity or stage as ``get_capability_status`` does, carrying the template's and
    current stage's properties. The availability oracle turns each into its own
    ``CapabilitySource`` so a condition reaches an application by what it carries.
    Batched: one query for the effects, one for each properties table.
    """
    target = character_sheet.character
    active_instances = list(get_active_conditions(target))
    if not active_instances:
        return []
    condition_ids = [i.condition_id for i in active_instances]
    query = Q(condition_id__in=condition_ids)
    stage_ids = [i.current_stage_id for i in active_instances if i.current_stage_id]
    if stage_ids:
        query |= Q(stage_id__in=stage_ids)
    effects = ConditionCapabilityEffect.objects.filter(query)
    instance_by_condition: dict[int, ConditionInstance] = {
        i.condition_id: i for i in active_instances
    }
    instance_by_stage: dict[int, ConditionInstance] = {
        i.current_stage_id: i for i in active_instances if i.current_stage_id
    }
    values: dict[tuple[int, int], int] = {}
    for effect in effects:
        instance = instance_by_condition.get(effect.condition_id) or instance_by_stage.get(
            effect.stage_id
        )
        if not instance:
            continue
        key = (instance.pk, effect.capability_id)
        values[key] = values.get(key, 0) + scaled_capability_effect_tenths(effect, instance)
    if not values:
        return []
    marks = _condition_marks(active_instances)
    by_pk = {i.pk: i for i in active_instances}
    return [
        ConditionCapabilityContribution(
            instance_id=instance_pk,
            condition_name=by_pk[instance_pk].condition.name,
            capability_id=capability_id,
            level_tenths=level_tenths,
            property_ids=marks.get(instance_pk, frozenset()),
        )
        for (instance_pk, capability_id), level_tenths in values.items()
    ]


def _condition_marks(instances: list[ConditionInstance]) -> dict[int, frozenset[int]]:
    """Each instance's template and current-stage properties, in two queries."""
    template_marks: dict[int, set[int]] = {}
    for template_id, property_id in ConditionTemplate.properties.through.objects.filter(
        conditiontemplate_id__in={i.condition_id for i in instances}
    ).values_list("conditiontemplate_id", "property_id"):
        template_marks.setdefault(template_id, set()).add(property_id)
    stage_marks: dict[int, set[int]] = {}
    stage_ids = {i.current_stage_id for i in instances if i.current_stage_id}
    if stage_ids:
        for stage_id, property_id in ConditionStage.properties.through.objects.filter(
            conditionstage_id__in=stage_ids
        ).values_list("conditionstage_id", "property_id"):
            stage_marks.setdefault(stage_id, set()).add(property_id)
    return {
        i.pk: frozenset(
            template_marks.get(i.condition_id, set()) | stage_marks.get(i.current_stage_id, set())
        )
        for i in instances
    }


def get_all_capability_values(character_sheet: "CharacterSheet") -> dict[int, int]:
    """
    Get all capability values for a character from conditions and thread grants, in check points.

    The per-capability total of ``condition_capability_contributions`` plus the
    thread-passive grants. The availability oracle now reads conditions per instance
    (``world.mechanics.services._get_condition_sources``, #5066) and the grants through
    ``thread_passive_capability_grants``; this total remains for callers that want one
    number per capability.

    Technique grants are not folded in here or in the agency oracle (#5503): a grant is
    what one cast can do, offered through the availability oracle's own channel
    (``world.mechanics.services._get_technique_sources``) and paid when cast.

    Returns:
        Dict mapping capability PK to total values (floor 0)
    """
    tenths: dict[int, int] = {}
    for contribution in condition_capability_contributions(character_sheet):
        tenths[contribution.capability_id] = (
            tenths.get(contribution.capability_id, 0) + contribution.level_tenths
        )
    totals = {cap_id: capability_points_for_tenths(total) for cap_id, total in tenths.items()}
    for cap_id, value in thread_passive_capability_grants(character_sheet).items():
        totals[cap_id] = totals.get(cap_id, 0) + value
    return {cap_id: max(0, val) for cap_id, val in totals.items()}


def thread_passive_capability_grants(character_sheet: "CharacterSheet") -> dict[int, int]:
    """Thread-passive capability grants (#751 B2), by capability pk.

    Engaged tier-0 role CAPABILITY_GRANT values, curved by thread level and power
    (#2708, see ``CharacterThreadHandler._passive_capability_grants_cache``); the agency
    oracle folds the same grants in via ``get_effective_capability_value``'s grant floor.
    """
    return _passive_capability_grants(character_sheet)


def _is_sized(instance: ConditionInstance) -> bool:
    """Whether ``instance`` carries both a modifier level and a size (#4594)."""
    return instance.modifier_level is not None and instance.modifier_size is not None


def _check_strength_size(instance: ConditionInstance, mod: "ConditionCheckModifier") -> int | None:
    """The size ``mod`` counts at on ``instance``: the one its source picked, else its severity's.

    The one place a severity is read as a size (#6100). None keeps the typed points: an
    instance laid before strengths were passed along has no level, and a value of
    ``STOPS_CHECK_POINTS`` or more is there to stop the check, whatever the strength.
    """
    if instance.modifier_level is None or abs(mod.modifier_value) >= STOPS_CHECK_POINTS:
        return None
    if instance.modifier_size is not None:
        return instance.modifier_size
    return size_for_severity(instance.effective_severity)


def _sized_modifier_value(
    instance: ConditionInstance,
    authored_value: int,
    value_table: ValueTable | None,
    size: int | None,
) -> int | None:
    """The value-table number for one of ``instance``'s modifiers, or None (#4594).

    ``value_table`` is the lane's: check modifiers read the check lane's, stat
    modifiers the stat lane's (#4726).

    The magnitude comes from the table at the instance's level and size; the authored
    row's sign says bonus or penalty, so a debuff stays a penalty. None (keep the flat
    authored value) when the instance is unsized, the authored value is 0, or no table
    row covers its size and level. Nothing about the bearer is read.
    """
    if value_table is None or size is None:
        return None
    return value_table.signed_value(authored_value, instance.modifier_level, size)


def _vow_step_value(
    instance: ConditionInstance,
    authored_value: int,
    value_table: ValueTable,
    size: int,
) -> int:
    """The caster's vow size step on one of ``instance``'s sized modifiers, or 0 (#4747).

    (fraction(the next size up) - fraction(size)) x width(L) x tenths / 10 at the stored
    ``modifier_vow_level`` L and ``modifier_vow_tenths`` (``ValueTable.vow_step``), rounded
    half up and signed like the authored value, so a debuff's step is a further penalty.
    0 when the instance has no step or the lane lacks either size's fraction. Read from
    stored columns and the loaded table only: no query.
    """
    vow_level = instance.modifier_vow_level
    tenths = instance.modifier_vow_tenths
    if not vow_level or not tenths:
        return 0
    return value_table.vow_step(authored_value, vow_level, size, tenths)


def _priced_sized_modifier(
    instance: ConditionInstance,
    authored_value: int,
    value_table: ValueTable | None,
    size: int | None,
) -> tuple[int, int] | None:
    """(value, vow_part) for one of ``instance``'s sized modifiers, or None (#4747).

    The one pricing rule every condition read shares (the check lane, the opponent
    path and the stat lane): the value table's number at the buff's level and size
    (``_sized_modifier_value``) plus the caster's vow size step
    (``_vow_step_value``), which is also returned as the ``vow_part`` a
    ``ModifierBreakdown`` never tapers. Both count once for each of the instance's
    ``effect_stacks`` (#5647). None (keep the flat authored value) when the modifier is
    unsized or no table row covers it.
    """
    sized = _sized_modifier_value(instance, authored_value, value_table, size)
    if sized is None or value_table is None or size is None:
        return None
    step = _vow_step_value(instance, authored_value, value_table, size)
    return (sized + step) * instance.effect_stacks, step * instance.effect_stacks


#: The cast being rolled right now (#3771); None outside a cast's own roll.
_PLACE_CAST_SCOPE: ContextVar[PlaceCastScope | None] = ContextVar("place_cast_scope", default=None)


@contextmanager
def place_cast_scope(
    caster_id: int,
    affinity_id: int | None,
    exempt_condition_ids: frozenset[int],
) -> Iterator[None]:
    """Let the caster's place condition modifiers reach the checks rolled inside (#3771).

    A casting penalty applies only to casts of its own affinity: inside this block, a check
    ``caster_id`` rolls reads the modifiers of the place condition whose pairing's source
    affinity is ``affinity_id``, unless that condition is in ``exempt_condition_ids``. A None
    ``affinity_id`` withholds every place condition, also inside an outer scope.
    """
    token = _PLACE_CAST_SCOPE.set(
        PlaceCastScope(
            caster_id=caster_id,
            affinity_id=affinity_id,
            exempt_condition_ids=exempt_condition_ids,
        )
    )
    try:
        yield
    finally:
        _PLACE_CAST_SCOPE.reset(token)


def _withheld_place_conditions(target_id: int) -> frozenset[int]:
    """Place condition template ids that add nothing to a check ``target_id`` rolls now."""
    # Conditions sit below magic, so the pairing table is imported where it is read.
    from world.magic.models import AffinityInteraction  # noqa: PLC0415

    affinities = AffinityInteraction.objects.place_condition_affinities()
    scope = _PLACE_CAST_SCOPE.get()
    if scope is None or scope.caster_id != target_id:
        return frozenset(affinities)
    return frozenset(
        condition_id
        for condition_id, affinity_id in affinities.items()
        if affinity_id != scope.affinity_id or condition_id in scope.exempt_condition_ids
    )


def place_condition_penalty(sheet: "CharacterSheet | None", check_type: CheckType) -> int:
    """What the caster's place condition adds to this cast's roll of ``check_type`` (#3771).

    For a cast roll that reads no other condition modifier (a chosen movement cast, an
    enchanted Strike's technique roll). Summed as every check sums conditions
    (``tapered_condition_total``). 0 outside ``place_cast_scope``, under a scope that
    passes no affinity, with no sheet, and when no pairing names a place condition.
    """
    from world.magic.models import AffinityInteraction  # noqa: PLC0415

    scope = _PLACE_CAST_SCOPE.get()
    if sheet is None or scope is None or scope.affinity_id is None:
        return 0
    place_conditions = AffinityInteraction.objects.place_condition_affinities()
    if not place_conditions:
        return 0
    place_instance_ids = {
        instance.pk
        for instance in sheet.character.conditions.active()
        if instance.condition_id in place_conditions
    }
    if not place_instance_ids:
        return 0
    return tapered_condition_total(
        [
            line
            for line in condition_contributions(sheet, check_type)
            if line.condition_instance_id in place_instance_ids
        ]
    )


def tapered_condition_total(contributions: Sequence[ModifierContribution]) -> int:
    """Condition lines summed as ``collect_check_modifiers(...).extra_modifiers_total`` sums
    them: through the check lane's staff taper rows (#4594).

    For a roll that reads condition modifiers without the whole aggregator
    (``condition_contributions`` supplies the lines).
    """
    if not contributions:
        return 0
    return ModifierBreakdown(
        contributions=list(contributions),
        tapers=load_taper_rules(ModifierLane.CHECK),
    ).extra_modifiers_total


def _check_modifier_for_target(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    check_type: CheckType,
    active_instances: "Sequence[ConditionInstance] | None" = None,
) -> CheckModifierResult:
    """
    Get the total modifier for a check type from active conditions on *target*.

    ObjectDB-keyed: it needs no CharacterSheet. This is the extracted
    core of ``get_check_modifier`` (#3384), the reusable seam both
    ``get_check_modifier`` (sheet-owning bearer, own roll) and
    ``opponent_condition_opposition`` (ephemeral opponent, no sheet) delegate to.
    The one thing read off a sheet is the bearer's penalty percent for a condition
    (#5381), and only when a lever exists for that condition; a bearer with no sheet
    takes every penalty as authored.

    A place condition (#3771) counts only inside ``place_cast_scope`` for ``target``'s own
    cast of the matching affinity; every other condition counts on every roll.

    Args:
        target: The ObjectDB instance
        check_type: CheckType instance
        active_instances: The target's active instances (``get_active_conditions``'
            rows with ``condition`` and ``current_stage`` loaded) when the caller
            already holds them. They are read again here when any has lapsed, so the
            expiry removal still happens.

    Returns:
        CheckModifierResult with total and breakdown
    """
    result = CheckModifierResult(total_modifier=0, breakdown=[])

    if active_instances is None or _lazily_expired(active_instances):
        active_instances = get_active_conditions(target)

    value_table = check_value_table(active_instances)
    withheld = _withheld_place_conditions(target.pk) if active_instances else frozenset()

    for instance in active_instances:
        if instance.condition_id in withheld:
            continue
        mods = _instance_check_modifiers(instance, check_type)
        # Read once per instance, and only for an instance that reaches this check.
        penalty_percent = condition_penalty_percent(target, instance.condition) if mods else 0
        for mod in mods:
            modifier_value, vow_part = scaled_check_modifier(
                instance, mod, value_table, penalty_percent
            )
            result.total_modifier += modifier_value
            size = _check_strength_size(instance, mod)
            result.breakdown.append((instance, modifier_value, vow_part, size))

    return result


def check_value_table(instances: "Iterable[ConditionInstance]") -> ValueTable | None:
    """The check lane's value table when one of ``instances`` has a strength, else None (#4594).

    An instance with a level reads the table instead of its typed values, so the table is
    loaded once and only when one is there.
    """
    if any(instance.modifier_level is not None for instance in instances):
        return load_value_table(ModifierLane.CHECK)
    return None


def condition_penalty_percent(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - an opponent's body has no sheet
    condition: ConditionTemplate,
) -> int:
    """How much the bearer's cards scale each check penalty ``condition`` gives (#5381).

    A card can halve, double or lift them. 0 for a bearer with no sheet.
    """
    return _bearer_condition_percent(target, CONDITION_PENALTY_PERCENT_CATEGORY_NAME, condition)


def scaled_check_modifier(
    instance: ConditionInstance,
    mod: "ConditionCheckModifier",
    value_table: ValueTable | None,
    penalty_percent: int,
) -> tuple[int, int]:
    """One check-modifier row's value for ``instance`` and its untapered vow part.

    The one rule a roll and the conditions summary share. The value counts once for each of
    the instance's ``effect_stacks`` (#5647).
    """
    modifier_value = mod.modifier_value
    vow_part = 0
    priced = _priced_sized_modifier(
        instance, mod.modifier_value, value_table, _check_strength_size(instance, mod)
    )

    # effective_severity already folds in the stage multiplier, so scaling
    # by severity and by the stage are mutually exclusive — if/elif, not two
    # ifs, mirroring get_condition_modifier_total. (Two ifs double-applied
    # the stage multiplier for a staged, severity-scaled modifier.)
    if priced is not None:
        # The level already carries the cast's power and outcome, so a sized
        # value is never scaled again by severity or stage. #4747: it carries
        # the caster's vow size step, kept apart as the untapered vow part.
        modifier_value, vow_part = priced
    else:
        if mod.scales_with_severity:
            modifier_value = int(modifier_value * instance.effective_severity)
        elif instance.current_stage:
            modifier_value = int(modifier_value * instance.current_stage.severity_multiplier)
        modifier_value *= instance.effect_stacks

    # A card's penalty percent lessens or deepens a penalty and never touches a
    # bonus; a total of -100 or lower leaves no penalty and never a bonus.
    modifier_value, vow_part = (
        -scale_by_percent(-part, penalty_percent) if part < 0 else part
        for part in (modifier_value, vow_part)
    )
    return modifier_value, vow_part


def _instance_check_modifiers(
    instance: ConditionInstance, check_type: CheckType
) -> "list[ConditionCheckModifier]":
    """The rows of ``instance``'s condition and current stage that reach ``check_type``.

    A row names the check type itself, or (with no check type) the check type's category.
    Both lists are cached on their owners (``cached_check_modifiers``).
    """
    rows = list(instance.condition.cached_check_modifiers)
    if instance.current_stage:
        rows.extend(instance.current_stage.cached_check_modifiers)
    return sorted(
        (
            row
            for row in rows
            if (
                row.check_type_id == check_type.pk
                if row.check_type_id is not None
                else row.check_category_id == check_type.category_id
            )
        ),
        key=lambda row: row.pk,
    )


def get_check_modifier(
    character_sheet: "CharacterSheet",
    check_type: CheckType,
    active_instances: "Sequence[ConditionInstance] | None" = None,
) -> CheckModifierResult:
    """
    Get the total modifier for a check type from active conditions.

    Args:
        character_sheet: The CharacterSheet whose bearer's active conditions are read
        check_type: CheckType instance
        active_instances: The bearer's active instances when the caller holds them
            (see ``_check_modifier_for_target``).

    Returns:
        CheckModifierResult with total and breakdown
    """
    return _check_modifier_for_target(character_sheet.character, check_type, active_instances)


def held_step_points(instance: ConditionInstance, tenths: int) -> int:
    """A condition's authored difficulty in tenths of a level, as points, on top of the caster.

    ``break_free_difficulty_tenths`` and ``subtlety_tenths`` ride on top of ``caster_opposition``
    (#5093), so they are shares of one level's width: the width is read at the caster's level,
    or the bearer's when nobody cast it.
    """
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )

    holder = instance.source_character or instance.target
    return difficulty_step_points(tenths, get_character_path_level(holder))


def caster_opposition(instance: ConditionInstance, check_type: CheckType) -> int:
    """What the caster adds to the difficulty of reading, rallying against or breaking a hold.

    The caster is the obstacle, so a caster with a sheet counts as her full check total on
    ``check_type`` (#5093, ``compute_obstacle_rating``) and a sheet-less NPC caster as its
    level's baseline. 0 when the hold has no ``source_character`` (the caster is gone). A hold
    a character put on herself (moon sensitivity, intoxication, loss of control) has nobody
    else to oppose it, and her own rating would cancel against the roll she makes to break it,
    so it counts her level's baseline only (``level_opposition``).
    """
    caster = instance.source_character
    if caster is None:
        return 0
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )

    if caster.pk == instance.target_id:
        return level_opposition(
            check_type, level=get_character_path_level(caster), character=caster
        )
    return compute_obstacle_rating(caster, check_type)


def break_free_check_type(template: ConditionTemplate) -> CheckType | None:
    """The check a break-free attempt rolls: the template's own, else its resist check."""
    return template.break_free_check_type or template.resist_check_type


def break_free_difficulty(instance: ConditionInstance, check_type: CheckType) -> int:
    """The difficulty, in points, of breaking free of (or rallying against) a condition.

    The condition's authored share of a level, plus its share per point of severity (#5353,
    so a stronger hold is harder to break), on top of what its caster opposes with. The
    break-free attempt, the Rally action and the Break Free line a player reads all use it.
    """
    template = instance.condition
    tenths = (
        template.break_free_difficulty_tenths
        + template.break_free_tenths_per_severity * instance.severity
    )
    return held_step_points(instance, tenths) + caster_opposition(instance, check_type)


def opponent_condition_opposition(
    objectdb: "ObjectDB",  # noqa: OBJECTDB_PARAM
    check_type: CheckType,
) -> int:
    """Difficulty delta an opposing entity's active conditions contribute (#3384).

    Reads the SAME ConditionCheckModifier rows condition_contributions reads for a
    CharacterSheet-owning bearer's own roll -- summed the identical way (severity/stage
    scaling included) -- but keyed directly on the opposing ObjectDB, so it works for an
    ephemeral CombatOpponent with no CharacterSheet (ADR-0038). No sign flip: a penalty
    row (negative modifier_value) LOWERS the total, which is exactly right when this
    feeds level_opposition's additive difficulty -- a debuffed opponent presents lower
    difficulty to whoever is acting against it.
    """
    result = _check_modifier_for_target(objectdb, check_type)
    rule = load_taper_rules(ModifierLane.CHECK).get(ModifierSourceKind.CONDITION)
    if rule is None:
        return result.total_modifier
    # #4594: the opponent's own conditions are a CONDITION pile like a roller's, so the
    # same light taper applies to them.
    return ModifierBreakdown(
        contributions=[
            ModifierContribution(
                source_kind=ModifierSourceKind.CONDITION,
                source_label=instance.condition.name,
                value=value,
                vow_part=vow_part,
            )
            for instance, value, vow_part, _size in result.breakdown
        ],
        tapers={ModifierSourceKind.CONDITION: rule},
    ).total


def condition_contributions(
    character_sheet: "CharacterSheet",
    check_type: CheckType,
    active_instances: "Sequence[ConditionInstance] | None" = None,
) -> list[ModifierContribution]:
    """
    Adapt get_check_modifier's breakdown into a list of ModifierContribution.

    Each active condition that modifies the given check_type produces one
    ModifierContribution with source_kind=CONDITION.  The label is the
    condition's template name, plus the current stage name in parentheses
    when the instance is at a stage (e.g. "Paralytic Poison (Numbness)").

    This function does NOT reimplement get_check_modifier's logic — it
    delegates entirely to that function and maps the result. ``active_instances`` is
    passed through to it.
    """
    result = get_check_modifier(character_sheet, check_type, active_instances)
    contributions: list[ModifierContribution] = []
    for instance, modifier_value, vow_part, size in result.breakdown:
        label = instance.condition.name
        if instance.current_stage is not None:
            label = f"{label} ({instance.current_stage.name})"
        contributions.append(
            ModifierContribution(
                source_kind=ModifierSourceKind.CONDITION,
                source_label=label,
                value=modifier_value,
                condition_instance_id=instance.pk,
                level=instance.modifier_level if size is not None else None,
                size=size,
                vow_part=vow_part,
            )
        )
    return contributions


def contributing_condition_ids(breakdown: ModifierBreakdown) -> tuple[int, ...]:
    """The condition instances whose nonzero term is in ``breakdown``, in pk order (#4584).

    A zero term moved nothing, so it is not a use. Lasting and once-only instances both
    appear here; ``spend_conditions_by_id`` decides which of them a use ends.
    """
    return tuple(
        sorted(
            {
                c.condition_instance_id
                for c in breakdown.contributions
                if c.condition_instance_id is not None and c.value != 0
            }
        )
    )


def spend_contributing_conditions(breakdown: ModifierBreakdown) -> None:
    """Spend every once-only condition whose nonzero term helped a real roll (#4584).

    Called by a roll site AFTER the roll its ``breakdown`` fed, never by
    ``collect_check_modifiers`` itself (previews read that breakdown too). Each distinct
    ``condition_instance_id`` on a contribution with a nonzero value is a use; a zero term
    moved nothing, so it is not one. The instances load in one query restricted to
    ``UNTIL_USED`` templates, so a lasting condition is never touched.

    An NPC's own ``UNTIL_USED`` check modifier counted through
    ``opponent_condition_opposition`` is not spent by a PC's roll: opposition is read by
    previews too and returns only a number, with no instance provenance. The once-only
    rule covers the bearer's own rolls.
    """
    spend_conditions_by_id(contributing_condition_ids(breakdown))


def spend_conditions_by_id(instance_ids: Iterable[int]) -> None:
    """Spend the once-only conditions among ``instance_ids`` with one query (#4584).

    The id-based entry point for a roll that happens later than the breakdown that fed it:
    a paused resolution carries ``contributing_condition_ids`` and spends them when its
    resume rolls. An id whose instance is already gone, or whose template is lasting,
    is skipped; no ids means no query.
    """
    ids = set(instance_ids)
    if not ids:
        return
    instances = ConditionInstance.objects.filter(
        pk__in=ids,
        condition__default_duration_type=DurationType.UNTIL_USED,
    ).select_related("condition", "target")
    for instance in instances:
        spend_condition_use(instance)


def get_resistance_modifier(
    character_sheet: "CharacterSheet",
    damage_type: DamageType | None = None,
) -> ResistanceModifierResult:
    """
    Get the total resistance modifier for a damage type from active conditions.

    Args:
        target: The ObjectDB instance
        damage_type: DamageType instance, or None for "all damage" modifiers only

    Returns:
        ResistanceModifierResult with total and breakdown
    """
    target = character_sheet.character
    dtype = damage_type

    result = ResistanceModifierResult(total_modifier=0, breakdown=[])

    active_instances = get_active_conditions(target)

    for instance in active_instances:
        # Get modifiers: condition-level OR stage-specific (if at a stage)
        query = Q(condition=instance.condition)
        if instance.current_stage:
            query |= Q(stage=instance.current_stage)
        modifiers = ConditionResistanceModifier.objects.filter(query)

        if dtype:
            modifiers = modifiers.filter(Q(damage_type=dtype) | Q(damage_type__isnull=True))
        else:
            modifiers = modifiers.filter(damage_type__isnull=True)

        for mod in modifiers:
            # The same rule the damage seam reads through CharacterConditionHandler.
            modifier_value = scaled_resistance_value(mod, instance)

            result.total_modifier += modifier_value
            result.breakdown.append((instance, modifier_value))

    return result


# =============================================================================
# Round Processing
# =============================================================================


@transaction.atomic
def process_round_start(target: "ObjectDB") -> RoundTickResult:  # noqa: OBJECTDB_PARAM
    """
    Process start-of-round effects for all conditions on a target.

    Args:
        target: The ObjectDB instance

    Returns:
        RoundTickResult with damage, progressions, and expirations
    """
    result = _process_round_tick(target, DamageTickTiming.START_OF_ROUND)
    _invalidate_condition_handler(target)
    return result


@transaction.atomic
def process_round_end(target: "ObjectDB") -> RoundTickResult:  # noqa: OBJECTDB_PARAM
    """
    Process end-of-round effects for all conditions on a target.

    This also handles duration countdown and progression.

    Args:
        target: The ObjectDB instance

    Returns:
        RoundTickResult with damage, progressions, and expirations
    """
    result = _process_round_tick(target, DamageTickTiming.END_OF_ROUND)
    _apply_resonance_effects(list(get_active_conditions(target)))

    # Process duration countdown and progression
    _process_duration_and_progression(target, result)

    _invalidate_condition_handler(target)

    return result


@transaction.atomic
def process_action_tick(target: "ObjectDB") -> RoundTickResult:  # noqa: OBJECTDB_PARAM
    """
    Process on-action damage for conditions (when target takes an action).

    Args:
        target: The ObjectDB instance

    Returns:
        RoundTickResult with damage dealt
    """
    result = _process_round_tick(target, DamageTickTiming.ON_ACTION)
    _invalidate_condition_handler(target)
    return result


def _dot_base_damage(dot: ConditionDamageOverTime, instance: ConditionInstance) -> int:
    """The row's damage at the level ``instance`` counts at, before severity and stacks."""
    from world.combat.services.damage_level import damage_grown_to_level  # noqa: PLC0415

    if dot.scales_with_level and instance.modifier_level:
        return damage_grown_to_level(dot.base_damage, instance.modifier_level)
    return dot.base_damage


def _round_dot_damage(dot: ConditionDamageOverTime, instance: ConditionInstance) -> int:
    """Damage one acute DoT row deals to one instance in one tick.

    Shared by the combat round tick and the settled-effects tick (#4120).
    """
    damage = _dot_base_damage(dot, instance)

    # effective_severity already folds in the stage multiplier, so scaling
    # by severity and by the stage are mutually exclusive - if/elif, not two
    # ifs, mirroring get_check_modifier / get_condition_modifier_total. (Two
    # ifs double-applied the stage multiplier for a staged severity-scaled DoT.)
    if dot.scales_with_severity:
        damage = damage * instance.effective_severity
    elif instance.current_stage:
        damage = damage * instance.current_stage.severity_multiplier

    # Scale by stacks
    if dot.scales_with_stacks:
        damage = damage * instance.stacks

    return int(damage)


def _pay_resonance_row(
    sheet: "CharacterSheet", row: ConditionResonanceEffect, condition_name: str
) -> str:
    """Pay one resonance row once and return the line its bearer is told.

    The line is empty for an action this does not know.

    A push goes through ``grant_resonance`` (the earn rate and bonus roll apply) and corruption
    through ``accrue_corruption``, each for the row's ``amount`` as authored.
    """
    from world.magic.constants import GainSource  # noqa: PLC0415
    from world.magic.models import ResonanceGrant  # noqa: PLC0415
    from world.magic.services.corruption import accrue_corruption  # noqa: PLC0415
    from world.magic.services.resonance import grant_resonance  # noqa: PLC0415
    from world.magic.types.corruption import CorruptionSource  # noqa: PLC0415

    if row.action == ResonanceEffectAction.PUSH_AURA:
        grants: list[ResonanceGrant] = []
        grant_resonance(
            sheet,
            row.resonance,
            row.amount,
            source=GainSource.CONDITION_EFFECT,
            ledger_out=grants,
        )
        return (
            f"{condition_name} takes hold. "
            f"{grants[0].amount} {row.resonance.name} enters your aura."
        )
    if row.action == ResonanceEffectAction.ACCRUE_CORRUPTION:
        accrue_corruption(
            character_sheet=sheet,
            resonance=row.resonance,
            amount=row.amount,
            source=CorruptionSource.CONDITION_EFFECT,
        )
        return f"{condition_name} takes hold. It adds to your corruption."
    return ""


def _apply_resonance_effects(instances: Sequence[ConditionInstance]) -> None:
    """Count a round for each condition with a resonance row, and pay the ones that held.

    Called once at each round end with the bearer's active, unsuppressed instances (so a
    suppressed condition counts nothing). Each instance with a ``ConditionResonanceEffect`` row,
    on its condition or its current stage, gains one in ``rounds_held``. A row pays once, through
    ``_pay_resonance_row``, when that count reaches its ``rounds_to_take_hold``. The condition
    then ends through ``remove_condition`` when the count has reached the largest
    ``rounds_to_take_hold`` among its rows, so a condition with two rows pays each at its own
    round and ends after the last. A bearer with no sheet is skipped. The bearer is told once per
    row, on commit: "<Condition> takes hold. <N> <Resonance> enters your aura." (the amount the
    grant wrote, after the earn rate), or "<Condition> takes hold. It adds to your corruption."
    """
    if not instances:
        return
    rows = list(
        ConditionResonanceEffect.objects.filter(
            Q(condition_id__in={i.condition_id for i in instances})
            | Q(stage_id__in={i.current_stage_id for i in instances if i.current_stage_id})
        ).select_related("resonance")
    )
    if not rows:
        return
    finished = [instance for instance in instances if _hold_resonance_round(instance, rows)]
    for instance in finished:
        remove_condition(instance.target, instance.condition)


def _hold_resonance_round(
    instance: ConditionInstance, rows: Sequence[ConditionResonanceEffect]
) -> bool:
    """Count one round for *instance* against its own rows among *rows* and pay the rows that
    held this round. Returns whether the condition has held long enough to end."""
    from world.conditions.serializers import condition_display_name  # noqa: PLC0415

    mine = [
        row
        for row in rows
        if row.condition_id == instance.condition_id
        or (instance.current_stage_id and row.stage_id == instance.current_stage_id)
    ]
    sheet = _chronic_tick_sheet(instance) if mine else None
    if sheet is None:
        return False
    instance.rounds_held += 1
    instance.save(update_fields=["rounds_held"])
    name = condition_display_name(instance)
    for row in (r for r in mine if r.rounds_to_take_hold == instance.rounds_held):
        line = _pay_resonance_row(sheet, row, name)
        if line:
            bearer = instance.target
            transaction.on_commit(lambda bearer=bearer, line=line: bearer.msg(line))
    return instance.rounds_held >= max(row.rounds_to_take_hold for row in mine)


def can_end_in_death(template: ConditionTemplate) -> bool:
    """Whether the condition can kill its bearer, so its source matters (#5664).

    It, or a condition it leads to, damages in the round tick (itself or at one of its
    stages) or is an acute peril (Bleeding Out). It leads to what its held breath runs out
    into and to what entering one of its stages lays.
    """
    from world.vitals.peril_resolution import acute_peril_condition_ids  # noqa: PLC0415

    perils = set(acute_peril_condition_ids())
    seen: set[int] = set()
    waiting = [template]
    while waiting:
        current = waiting.pop()
        if current.pk in seen:
            continue
        seen.add(current.pk)
        if (
            current.pk in perils
            or ConditionDamageOverTime.objects.filter(
                Q(condition=current) | Q(stage__condition=current), is_long_term=False
            ).exists()
        ):
            return True
        if current.holds_breath and current.breath_runs_out_condition_id is not None:
            waiting.append(current.breath_runs_out_condition)
        if current.cached_stages:
            waiting.extend(
                assoc.condition
                for assoc in ConditionStageOnEntry.objects.filter(
                    stage__condition=current
                ).select_related("condition")
            )
    return False


def claim_as_source(
    instance: ConditionInstance,
    source_character: "ObjectDB | None",  # noqa: OBJECTDB_PARAM
    *,
    source_technique: "Technique | None" = None,
    source_persona: "Persona | None" = None,
) -> bool:
    """Name a player's character who tops up a condition that can kill (#5664).

    Only on a bearer protected from other players, and only when the row does not
    already name a player's character other than the bearer: without this, a dose added
    to somebody else's poison would keep the first source and could kill. The bearer
    claims nothing. The fields are set, not saved.
    Returns True when they were.
    """
    from world.roster.services.activity import is_pvp_protected_victim  # noqa: PLC0415
    from world.vitals.peril_resolution import is_pc_source  # noqa: PLC0415

    bearer_id = instance.target_id
    if source_character is None or source_character.pk == bearer_id:
        return False
    named = instance.source_character
    if named is not None and named.pk != bearer_id and is_pc_source(named):
        return False
    if not is_pc_source(source_character):
        return False
    bearer = instance.target.character_sheet
    if bearer is None or not is_pvp_protected_victim(bearer):
        return False
    if not can_end_in_death(instance.condition):
        return False
    instance.source_character = source_character
    instance.source_persona = source_persona or instance.face_of_source()
    instance.source_technique = source_technique
    return True


def _process_round_tick(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    timing: DamageTickTiming,
) -> RoundTickResult:
    """
    Process damage-over-time for a specific tick timing.
    """
    result = RoundTickResult(
        damage_dealt=[],
        progressed_conditions=[],
        expired_conditions=[],
        removed_conditions=[],
    )

    active_instances = get_active_conditions(target)

    for instance in active_instances:
        # Get DoT effects: condition-level OR stage-specific (if at a stage)
        query = Q(condition=instance.condition)
        if instance.current_stage:
            query |= Q(stage=instance.current_stage)
        dot_effects = ConditionDamageOverTime.objects.filter(
            query, tick_timing=timing, is_long_term=False
        )

        for dot in dot_effects:
            damage = _round_dot_damage(dot, instance)

            if damage > 0:
                result.damage_dealt.append((dot.damage_type, damage))
                source = instance.source_character
                if source is not None and source not in result.damage_sources:
                    result.damage_sources.append(source)

    return result


def _advance_stage(instance: ConditionInstance, result: RoundTickResult) -> bool:
    """Count the instance's current stage down a round, advancing it when it runs out.

    A progressive condition with no stage left to reach simply stops counting and
    stays at its final stage. So does one whose next stage has a severity threshold
    (#5566): that stage is entered when severity reaches it
    (``_new_stage_for_severity``), never by the timer on the row before it. Returns
    whether the instance entered a new stage.
    """
    if instance.stage_rounds_remaining is None:
        return False
    instance.stage_rounds_remaining -= 1
    if instance.stage_rounds_remaining > 0:
        return False
    next_stage = _get_next_stage(instance)
    if next_stage is None or next_stage.severity_threshold is not None:
        instance.stage_rounds_remaining = None
        return False
    instance.current_stage = next_stage
    instance.stage_rounds_remaining = next_stage.rounds_to_next
    result.progressed_conditions.append(instance)
    return True


def _process_duration_and_progression(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    result: RoundTickResult,
) -> None:
    """
    Process duration countdown and stage progression at end of round.
    """
    active_instances = list(get_active_conditions(target))
    entered: list[ConditionInstance] = []

    for instance in active_instances:
        # Duration countdown. The rounds of a knockout are counted by the wake rule
        # (``world.vitals.services.attempt_wake``, #5770), which skips the round of the blow.
        if _duration_ran_out(instance):
            if not _lock_stays_after_expiry(instance):
                result.expired_conditions.append(instance)
            continue

        if not instance.condition.is_clash_lock and _advance_stage(instance, result):
            entered.append(instance)
        instance.save()

    # Ended after the loop, and before the stage triggers so they never count one that ran out.
    end_conditions(result.expired_conditions)
    for instance in result.expired_conditions:
        _breath_ran_out(target, instance)
    # Triggers fire once every instance is saved, so a rage they apply joins a settled list.
    for instance in entered:
        _fire_stage_entry_triggers(instance)
        tell_stage_reached(instance)


def _duration_ran_out(instance: ConditionInstance) -> bool:
    if instance.rounds_remaining is None or _wake_rule_counts(instance):
        return False
    instance.rounds_remaining -= 1
    return instance.rounds_remaining <= 0


def _wake_rule_counts(instance: ConditionInstance) -> bool:
    return (
        instance.condition.name == UNCONSCIOUS_CONDITION_NAME
        and instance.condition.default_duration_type != DurationType.ROUNDS
    )


def _lock_stays_after_expiry(instance: ConditionInstance) -> bool:
    if not instance.condition.is_clash_lock:
        return False
    effects = []
    severity_meters.move(instance, "expire", effects=effects)
    if meter_keys.RELEASE in effects:
        return False
    instance.rounds_remaining = None
    instance.save(update_fields=["rounds_remaining"])
    return True


def _get_next_stage(instance: ConditionInstance) -> ConditionStage | None:
    """Get the next stage for a progressive condition."""
    if not instance.current_stage:
        return None

    return (
        ConditionStage.objects.filter(
            condition=instance.condition,
            stage_order__gt=instance.current_stage.stage_order,
        )
        .order_by("stage_order")
        .first()
    )


# =============================================================================
# Utility Functions
# =============================================================================


def suppress_condition(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    condition: ConditionTemplate,
    *,
    duration_rounds: int | None = None,
) -> bool:
    """
    Temporarily suppress a condition's effects.

    Args:
        target: The ObjectDB instance
        condition: ConditionTemplate instance
        duration_rounds: Rounds to suppress (None = indefinite)

    Returns:
        True if condition was suppressed
    """
    instance = get_condition_instance(target, condition, include_suppressed=True)
    if not instance:
        return False

    instance.is_suppressed = True
    instance.suppressed_until = (
        timezone.now() + timedelta(seconds=duration_rounds * SECONDS_PER_ROUND)
        if duration_rounds
        else None
    )
    instance.save()
    _invalidate_condition_handler(target)
    _refresh_room_if_concealing(target, condition)
    return True


def unsuppress_condition(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    condition: ConditionTemplate,
) -> bool:
    """
    Remove suppression from a condition.

    Args:
        target: The ObjectDB instance
        condition: ConditionTemplate instance

    Returns:
        True if condition was unsuppressed
    """
    instance = get_condition_instance(target, condition, include_suppressed=True)
    if not instance:
        return False

    instance.is_suppressed = False
    instance.suppressed_until = None
    instance.save()
    _invalidate_condition_handler(target)
    _refresh_room_if_concealing(target, condition)
    return True


@transaction.atomic
def clear_all_conditions(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    *,
    only_negative: bool = False,
    only_category: "ConditionCategory | None" = None,
) -> int:
    """
    Remove all conditions from a target.

    Args:
        target: The ObjectDB instance
        only_negative: Only clear negative conditions
        only_category: Only clear conditions in this category instance

    Returns:
        Number of conditions removed

    Includes suppressed instances.
    """
    qs = ConditionInstance.objects.filter(target=target)

    if only_negative:
        qs = qs.filter(condition__is_negative=True)

    if only_category:
        qs = qs.filter(condition__category=only_category)

    instances = list(qs)
    end_conditions(instances)
    return len(instances)


def _active_matching_instances(
    targets: Iterable["ObjectDB"],  # noqa: OBJECTDB_PARAM - mirrors get_active_conditions
    template_q: Q,
) -> QuerySet[ConditionInstance]:
    """Active instances on ``targets`` matching ``template_q``, unordered.

    Uses ``get_active_conditions``'s notion of active (not suppressed, not past an
    INGAME_TIME ``expires_at``) but, unlike it, does not sweep expired rows: this is
    a read for many targets at once.
    """
    target_ids = {t.pk for t in targets if t is not None}
    now = timezone.now()
    return (
        ConditionInstance.objects.filter(
            in_force_q(),
            template_q,
            target_id__in=target_ids,
        )
        .exclude(
            expires_at__isnull=False,
            expires_at__lte=now,
            condition__default_duration_type=DurationType.INGAME_TIME,
        )
        .order_by()
    )


def _active_flagged_instances(
    targets: Iterable["ObjectDB"],  # noqa: OBJECTDB_PARAM - mirrors get_active_conditions
    *,
    flag_field: str,
) -> QuerySet[ConditionInstance]:
    """Active instances on ``targets`` whose template has ``flag_field`` set, unordered."""
    return _active_matching_instances(targets, Q(**{f"condition__{flag_field}": True}))


def retaliating_instances(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - mirrors get_active_conditions
) -> list[ConditionInstance]:
    """The bearer's active strike-back instances, oldest first, in one query (#4584).

    A strike-back instance is one whose template deals ``retaliation_damage`` or lays a
    ``retaliation_condition`` on an NPC that hits the bearer. The damage seam
    (``Blow``) hands each one to ``strike_back``; the template and
    the two retaliation FKs ``strike_back`` reads are fetched in the same query.
    """
    return list(
        _active_matching_instances(
            [target],
            Q(condition__retaliation_damage__gt=0)
            | Q(condition__retaliation_condition__isnull=False),
        )
        .select_related(
            "condition",
            "condition__retaliation_damage_type",
            "condition__retaliation_condition",
            "target",
            "source_character",
        )
        .order_by("pk")
    )


def knockout_preventing_instance(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - mirrors get_active_conditions
) -> ConditionInstance | None:
    """The bearer's oldest active, unsuppressed ``prevents_knockout`` instance, or None (#4584).

    Read by the vitals knockout tier (``_process_knockout_tier``), which skips the
    knockout roll when one is found and spends it through ``spend_condition_use`` (an
    ``UNTIL_USED`` grace ends; a lasting one keeps holding). Designated by the
    template's ``prevents_knockout`` field, never by its name.
    """
    return (
        _active_flagged_instances([target], flag_field="prevents_knockout")
        .select_related("condition", "target", "source_character")
        .order_by("pk")
        .first()
    )


def _active_template_sum_by_target(
    targets: Iterable["ObjectDB"],  # noqa: OBJECTDB_PARAM - mirrors get_active_conditions
    *,
    value_field: str,
    flag_field: str = "",
) -> dict[int, int]:
    """Sum a ConditionTemplate field over each target's active conditions, in one query.

    With ``flag_field``, only conditions whose template has that flag set are summed;
    without one, every active condition that holds a value. Keyed by ObjectDB pk; targets
    whose total is zero are absent.
    """
    instances = (
        _active_flagged_instances(targets, flag_field=flag_field)
        if flag_field
        else _active_matching_instances(targets, ~Q(**{f"condition__{value_field}": 0}))
    )
    rows = instances.values("target_id").annotate(total=Sum(f"condition__{value_field}"))
    return {row["target_id"]: row["total"] for row in rows if row["total"]}


def turn_order_modifier_by_target(
    targets: Iterable["ObjectDB"],  # noqa: OBJECTDB_PARAM - mirrors get_active_conditions
) -> dict[int, int]:
    """Total turn order modifier per target from active conditions (positive = acts earlier).

    Batched form of ``get_turn_order_modifier``: one query for all ``targets``, keyed by
    ObjectDB pk, only targets with a non-zero total appear.
    """
    return _active_template_sum_by_target(targets, value_field="turn_order_modifier")


def aggro_priority_by_target(
    targets: Iterable["ObjectDB"],  # noqa: OBJECTDB_PARAM - mirrors get_active_conditions
) -> dict[int, int]:
    """Total aggro priority per target from active draws_aggro conditions (#4572).

    Batched form of ``get_aggro_priority``: one query for all ``targets``, keyed by
    ObjectDB pk, only targets with a non-zero total appear. Enemy target selection
    adds this to a character's threat with every opponent.
    """
    return _active_template_sum_by_target(
        targets, flag_field="draws_aggro", value_field="aggro_priority"
    )


def draws_aggro_target_ids(
    targets: Iterable["ObjectDB"],  # noqa: OBJECTDB_PARAM - mirrors get_active_conditions
) -> set[int]:
    """ObjectDB pks among ``targets`` carrying an active draws_aggro condition (#4572).

    Membership, not magnitude: a draws_aggro condition with ``aggro_priority`` 0 still
    marks its bearer as drawing aggro, though it adds nothing to the summed priority
    from ``aggro_priority_by_target``. One query for all ``targets``.
    """
    return set(
        _active_flagged_instances(targets, flag_field="draws_aggro")
        .values_list("target_id", flat=True)
        .distinct()
    )


def provoking_instances_by_target(
    targets: Iterable["ObjectDB"],  # noqa: OBJECTDB_PARAM - mirrors get_active_conditions
) -> dict[int, ConditionInstance]:
    """Each target's provoking instance from active forces_attack_on_source conditions.

    Keyed by the bearer's ObjectDB pk; the value is the bearer's newest (highest pk) active,
    unsuppressed flagged instance that has a source, with its template, bearer and source
    fetched in the same query (the provoke narration reads them, #4587). An instance with no
    source has nobody to attack and is skipped. One query for all ``targets`` (#4584).
    """
    rows = (
        _active_flagged_instances(targets, flag_field="forces_attack_on_source")
        .filter(source_character__isnull=False)
        .select_related("condition", "target", "source_character")
        .order_by("pk")
    )
    return {row.target_id: row for row in rows}


def standing_guard_instance(
    ward: "ObjectDB",  # noqa: OBJECTDB_PARAM - mirrors get_active_conditions
    guardian: "ObjectDB",  # noqa: OBJECTDB_PARAM - the condition's source character
) -> ConditionInstance | None:
    """The ward's oldest active source_guards_bearer instance whose source is ``guardian``.

    The instance whose guard just stepped in (``guardians_by_target`` orders guardians by
    oldest instance first, so this is the one that put her first in line); its template
    carries the guard narration (#4587). None when the guardian holds no such instance.
    """
    return (
        _active_flagged_instances([ward], flag_field="source_guards_bearer")
        .filter(source_character=guardian)
        .select_related("condition", "target", "source_character")
        .order_by("pk")
        .first()
    )


def guardians_by_target(
    targets: Iterable["ObjectDB"],  # noqa: OBJECTDB_PARAM - mirrors get_active_conditions
) -> dict[int, list[int]]:
    """Guardian ObjectDB pks for each target from active source_guards_bearer conditions.

    Keyed by the ward's ObjectDB pk; the value lists the distinct ``source_character_id``s
    of the ward's active, unsuppressed flagged instances, oldest instance first. An
    instance with no source has nobody to step in, and one whose source is its own
    bearer is a self-cast guard that never interposes for her, so both are skipped.
    Wards with no guardian are absent. One query for all ``targets`` (#4584). The
    interpose seam (``_try_interpose``) tries each guardian between named and
    guard-anyone declarations.
    """
    rows = (
        _active_flagged_instances(targets, flag_field="source_guards_bearer")
        .filter(source_character__isnull=False)
        .exclude(source_character_id=F("target_id"))
        .order_by("pk")
        .values_list("target_id", "source_character_id")
    )
    guardians: dict[int, list[int]] = {}
    for target_id, guardian_id in rows:
        ward_guardians = guardians.setdefault(target_id, [])
        if guardian_id not in ward_guardians:
            ward_guardians.append(guardian_id)
    return guardians


def get_turn_order_modifier(character_sheet: "CharacterSheet") -> int:
    """
    Get the total turn order modifier from all conditions.

    Args:
        character_sheet: The character's sheet

    Returns:
        Integer modifier to turn order (positive = act earlier)
    """
    target = character_sheet.character
    return turn_order_modifier_by_target([target]).get(target.pk, 0)


def get_aggro_priority(character_sheet: "CharacterSheet") -> int:
    """
    Get the total aggro priority from all conditions.

    Args:
        character_sheet: The character's sheet

    Returns:
        Integer priority (higher = more likely to be targeted)
    """
    target = character_sheet.character
    return aggro_priority_by_target([target]).get(target.pk, 0)


def has_death_deferred(character: "ObjectDB") -> bool:  # noqa: OBJECTDB_PARAM
    """Return True if the character has any active condition granting death_deferred.

    Single source of truth for the death-deferred query, shared by combat
    services and the vitals peril-resolution gate (world.vitals.peril_resolution).
    Supersedes the private ``_character_has_death_deferred`` in
    ``world.combat.services``, which now delegates here.
    """
    return ConditionInstance.objects.filter(
        in_force_q(), target=character, condition__properties__name="death_deferred"
    ).exists()


def has_condition_property(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - any bearer of conditions
    property_name: str,
) -> bool:
    """Whether an active condition on ``target`` carries the named ``Property`` (#5381).

    A condition carries a property on its template or on the stage the instance is at
    now, the two places staff put one (``death_deferred`` sits on templates,
    ``blocks_anima_regen`` on stages). Active means what ``get_active_conditions`` means
    (not suppressed, not lapsed) and not resolved by decay. A property nobody authored is
    on no condition, so the answer is False.
    """
    return (
        get_active_conditions(target)
        .filter(resolved_at__isnull=True)
        .filter(
            Q(condition__properties__name=property_name)
            | Q(current_stage__properties__name=property_name)
        )
        .exists()
    )


# =============================================================================
# Percentage Modifier Queries (from Distinctions)
# =============================================================================


def _get_condition_percent_modifier(
    character_sheet: "CharacterSheet",
    category_name: str,
    condition: ConditionTemplate,
) -> int:
    """A character's total percent on one condition, in one condition percent category.

    The lever is the ``ModifierTarget`` in ``category_name`` whose ``target_condition`` is
    ``condition`` (#5381): a link, never the target's name, so renaming a condition keeps
    its lever. The total is ``get_modifier_total`` on that target, the one walk every lever
    reads, so every source of a modifier on it counts and percentages add.
    0 when no target in the category names the condition.

    Args:
        character_sheet: The character whose modifiers are read
        category_name: One of ``CONDITION_PERCENT_CATEGORY_NAMES``
        condition: The condition the percent is for

    Returns:
        Total percentage modifier (e.g., 100 means +100%)
    """
    lever = ModifierTarget.get_for_condition(category_name, condition.pk)
    if lever is None:
        return 0
    # world.mechanics.services imports this module.
    from world.mechanics.services import get_modifier_total  # noqa: PLC0415

    return get_modifier_total(character_sheet, lever)


def _bearer_condition_percent(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - any bearer; only one with a sheet has levers
    category_name: str,
    condition: ConditionTemplate,
) -> int:
    """``_get_condition_percent_modifier`` for whoever bears the condition.

    The condition seams hold an ObjectDB, and most bearers and most conditions have no
    lever. The lever is looked up first (a cached map, no query), so a condition nobody
    authored a lever for costs nothing here, and only then is the bearer's sheet read.
    A bearer with no sheet (an opponent, a room) has no cards, so its percent is 0.
    """
    if ModifierTarget.get_for_condition(category_name, condition.pk) is None:
        return 0
    sheet = _resolve_character_sheet_for_target(target)
    if sheet is None:
        return 0
    return _get_condition_percent_modifier(sheet, category_name, condition)


def get_condition_control_percent_modifier(
    character_sheet: "CharacterSheet",
    condition: ConditionTemplate,
) -> int:
    """
    Get percentage modifier to control loss rate for a condition.

    Meant for emotional conditions like anger: how quickly a character loses control.
    A +100% modifier doubles the control loss rate. No rule reads it yet (#5381 wired
    the build rate and the penalty only); it finds its lever by the same link.

    Args:
        character_sheet: The character whose modifiers are read
        condition: The condition the percent is for

    Returns:
        Total percentage modifier (e.g., 100 for Wrathful)
    """
    return _get_condition_percent_modifier(
        character_sheet, CONDITION_CONTROL_PERCENT_CATEGORY_NAME, condition
    )


def get_condition_build_rate_percent_modifier(
    character_sheet: "CharacterSheet",
    condition: ConditionTemplate,
) -> int:
    """
    Get percentage modifier to how fast a condition builds on a character (#5381).

    The ``condition_intensity_percent`` category. Every amount of severity the condition
    gains on the character is scaled by it (``_built_severity``): +100 doubles the gain,
    and a total of -100 or lower means the condition gains nothing and never lands.

    Args:
        character_sheet: The character whose modifiers are read
        condition: The condition the percent is for

    Returns:
        Total percentage modifier (e.g., -100 for a character the condition never lands on)
    """
    return _get_condition_percent_modifier(
        character_sheet, CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, condition
    )


def get_condition_penalty_percent_modifier(
    character_sheet: "CharacterSheet",
    condition: ConditionTemplate,
) -> int:
    """
    Get percentage modifier to check penalties for a condition.

    Every check penalty the condition gives the character is scaled by it
    (``_check_modifier_for_target``). A +100% modifier doubles the penalties, -50 halves
    them and a total of -100 or lower leaves none. A bonus the condition gives is not a
    penalty and is never scaled.

    Args:
        character_sheet: The character whose modifiers are read
        condition: The condition the percent is for

    Returns:
        Total percentage modifier (e.g., 100 for Hubris)
    """
    return _get_condition_percent_modifier(
        character_sheet, CONDITION_PENALTY_PERCENT_CATEGORY_NAME, condition
    )


def get_condition_fade_percent_modifier(
    character_sheet: "CharacterSheet",
    condition: ConditionTemplate,
) -> int:
    """
    Get percentage modifier to how fast a condition fades on a character (#5579).

    The ``condition_fade_percent`` category. What the daily fade job takes off the
    condition's severity is scaled by it (``_passive_fade``): +100 doubles the daily
    amount, and a total of -100 or lower means the job takes nothing, so the condition
    never fades on the character. Nothing else that reduces a condition reads it.

    Args:
        character_sheet: The character whose modifiers are read
        condition: The condition the percent is for

    Returns:
        Total percentage modifier (e.g., -100 for a character the condition never fades on)
    """
    return _get_condition_percent_modifier(
        character_sheet, CONDITION_FADE_PERCENT_CATEGORY_NAME, condition
    )


def _built_severity(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - any bearer; only one with a sheet has levers
    condition: ConditionTemplate,
    amount: int,
) -> int:
    """``amount`` of severity as it lands on ``target`` at the bearer's build rate (#5381).

    The one place the build rate is applied. Three callers reach it, each once for one
    gain: ``apply_condition`` and ``bulk_apply_conditions`` for an application, and
    ``advance_condition_severity`` for a later gain. Decay never does.

    Percentages add, and ``severity_at_build_rate`` does the arithmetic. An ``amount`` of
    0 or less is returned untouched (the caller asked for nothing), and the lever is not
    read for it.
    """
    if amount <= 0:
        return amount
    percent = _bearer_condition_percent(
        target, CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, condition
    )
    return severity_at_build_rate(amount, percent)


def severity_at_build_rate(amount: int, percent: int) -> int:
    """A positive ``amount`` of severity at a build rate of ``percent`` more or less (#5381).

    The result rounds up, the rule ``_landed_severity`` already uses for a resisted share:
    a gain at any rate above -100 lands at 1 or more, so only a total of -100 or lower
    takes a gain to 0. This is still math, not a switch: -100 is the point where the sum
    reaches nothing, and a +50 card on the same character brings the gain back. A rate of
    0 returns ``amount`` untouched.
    """
    if percent == 0:
        return amount
    return max(0, _landed_severity(amount, 100 + percent))


def _passive_fade(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - any bearer; only one with a sheet has levers
    condition: ConditionTemplate,
    amount: int,
) -> int:
    """``amount`` of daily fade as the bearer's fade rate leaves it (#5579).

    The one place the fade rate is applied, and ``decay_all_conditions_tick`` is its one
    caller. ``decay_condition_severity`` never reads it: a rally, a struggle, a treatment
    or a cure reduces a condition on purpose, and a card that slows the fade does not
    slow those. An ``amount`` of 0 or less is returned untouched.
    """
    if amount <= 0:
        return amount
    percent = _bearer_condition_percent(target, CONDITION_FADE_PERCENT_CATEGORY_NAME, condition)
    return decay_at_fade_rate(amount, percent)


def decay_at_fade_rate(amount: int, percent: int) -> int:
    """A positive daily fade of ``amount`` at a fade rate of ``percent`` more or less (#5579).

    The arithmetic of ``severity_at_build_rate``, so the two rates read the same way:
    percentages add, the result rounds up, and only a total of -100 or lower takes the
    fade to 0. A condition that fades by 1 a day therefore still fades by 1 at -50; a
    slower fade shows only on a condition whose daily amount is large enough to share.
    """
    return severity_at_build_rate(amount, percent)


# =============================================================================
# Severity-Driven Advancement
# =============================================================================


def _new_stage_for_severity(instance: ConditionInstance) -> ConditionStage | None:
    """Return the highest severity-threshold stage reached by instance's current severity."""
    return (
        instance.condition.stages.filter(
            severity_threshold__isnull=False,
            severity_threshold__lte=instance.severity,
        )
        .order_by("-severity_threshold")
        .first()
    )


def _persist_advanced_severity(instance: ConditionInstance, was_resolved: bool) -> None:
    """Save severity/current_stage (un-resolving if needed) and fire the unseen-observer hook.

    Shared by both the HOLD_OVERFLOW early-return path and the normal
    advance/no-change path in advance_condition_severity.
    """
    update_fields = ["severity", "current_stage"]
    if instance.severity > 0 and instance.resolved_at is not None:
        instance.resolved_at = None
        update_fields.append("resolved_at")
    instance.save(update_fields=update_fields)
    _invalidate_condition_handler(instance.target)
    if was_resolved and instance.resolved_at is None:
        instance.detected_by.clear()  # a concealment that starts again is pierced by nobody yet
        _refresh_room_if_concealing(instance.target, instance.condition)
        # A condition that had faded to nothing and is gained again has landed again (#5560).
        _tell_bearer(instance, instance.condition.player_description)
        _notify_stories_condition_applied(instance.target, instance)


def _try_hold_stage_overflow(
    instance: ConditionInstance,
    previous_stage: "ConditionStage | None",
    new_stage: ConditionStage,
    was_resolved: bool,
) -> "SeverityAdvanceResult | None":
    """Run the HOLD_OVERFLOW resist check; persist and return a held result if it passes.

    Returns None (advance normally - caller's job) when the stage doesn't opt
    into HOLD_OVERFLOW resist gating, or when the resist check fails.
    """
    is_hold_overflow = (
        new_stage.advancement_resist_failure_kind == AdvancementResistFailureKind.HOLD_OVERFLOW
        and new_stage.resist_check_type is not None
    )
    if not is_hold_overflow or not _perform_advancement_resist_check(instance, new_stage):
        return None
    # Severity persists over threshold; stage does not advance.
    _persist_advanced_severity(instance, was_resolved)
    return SeverityAdvanceResult(
        previous_stage=previous_stage,
        new_stage=previous_stage,
        stage_changed=False,
        total_severity=instance.severity,
        outcome=AdvancementOutcome.HELD,
    )


def _emit_stage_advanced(
    instance: ConditionInstance,
    previous_stage: "ConditionStage | None",
) -> None:
    """Emit CONDITION_STAGE_CHANGED and dispatch the stage-entry aftermath hook."""
    stage_change_payload = ConditionStageChangedPayload(
        target=instance.target,
        instance=instance,
        old_stage=previous_stage,
        new_stage=instance.current_stage,
    )
    target_location = instance.target.location
    if target_location is not None:
        emit_event(
            EventName.CONDITION_STAGE_CHANGED,
            stage_change_payload,
            location=target_location,
        )

    # Inline dispatch of the stage-entry aftermath hook. The reactive layer
    # dispatches only to DB Trigger rows; Python subscribers use the inline
    # pattern (see apply_damage_reduction_from_threads in magic/services.py).
    # Only ascending transitions apply aftermath - apply_stage_entry_aftermath
    # gates internally on stage_order comparison.
    apply_stage_entry_aftermath(stage_change_payload)
    _fire_stage_entry_triggers(instance)
    tell_stage_reached(instance, previous_stage)


def _fire_stage_entry_triggers(instance: ConditionInstance) -> None:
    """Fire the control-loss triggers hung on the stage *instance* just entered (#4802).

    The one call every stage-entry path makes: the severity advance
    (``_emit_stage_advanced``), the round tick (``_process_duration_and_progression``)
    and the flow-driven ``advance_condition_stage``. Call it after the instance is saved.
    """
    from world.conditions.control_loss import fire_stage_triggers  # noqa: PLC0415

    fire_stage_triggers(instance)


@transaction.atomic
def advance_condition_severity(
    instance: ConditionInstance,
    amount: int,
    *,
    apply_build_rate: bool = True,
    event: str = "build",
) -> SeverityAdvanceResult:
    """Increment a condition's severity and advance stage if threshold crossed.

    Used for conditions like Soulfray where severity accumulates from
    external events rather than being set once at creation.

    ``amount`` is scaled by the bearer's build rate for this condition (#5381,
    ``_built_severity``); at a rate of -100 or lower nothing is added and the stage stays
    where it is. ``apply_build_rate=False`` is for a caller that moves the severity to an
    exact value worked out elsewhere (a mirror of another counter), where scaling would
    overshoot the value it mirrors.

    Stages with severity_threshold=None are ignored (time-based only).
    Can skip multiple stages if the severity jump is large enough.

    If the next stage opts into HOLD_OVERFLOW with a resist_check_type,
    a resist check fires before advancement. Pass = stage holds (severity
    persists over threshold). Fail = stage advances normally.
    """
    previous_stage = instance.current_stage
    # Captured before any mutation below - used to detect the resolved-to-active
    # transition (severity re-advancing from zero) so the OOC unseen-observer
    # hook fires exactly once, on the edge, not on every call (#1225 - ADR-0083
    # promises this for any future duration/decay-based concealment producer).
    was_resolved = instance.resolved_at is not None
    if apply_build_rate:
        amount = _built_severity(instance.target, instance.condition, amount)
    if instance.condition.is_clash_lock:
        severity_meters.move_grip(instance, event, amount)
        changed = instance.current_stage != previous_stage
        return SeverityAdvanceResult(
            previous_stage=previous_stage,
            new_stage=instance.current_stage,
            stage_changed=changed,
            total_severity=instance.severity,
            outcome=AdvancementOutcome.ADVANCED if changed else AdvancementOutcome.NO_CHANGE,
        )
    instance.severity, _ = severity_meters.move(instance, event, amount)
    new_stage = _new_stage_for_severity(instance)

    stage_changed = False
    outcome = AdvancementOutcome.NO_CHANGE

    if new_stage and new_stage != previous_stage:
        held_result = _try_hold_stage_overflow(instance, previous_stage, new_stage, was_resolved)
        if held_result is not None:
            return held_result
        # ADVANCE_AT_THRESHOLD or HOLD_OVERFLOW resist failed - advance.
        instance.current_stage = new_stage
        stage_changed = True
        outcome = AdvancementOutcome.ADVANCED

    _persist_advanced_severity(instance, was_resolved)

    if stage_changed:
        _emit_stage_advanced(instance, previous_stage)

    return SeverityAdvanceResult(
        previous_stage=previous_stage,
        new_stage=instance.current_stage,
        stage_changed=stage_changed,
        total_severity=instance.severity,
        outcome=outcome,
    )


def set_stage_from_severity(instance: ConditionInstance) -> ConditionStage | None:
    """Put ``instance`` at the stage its severity has reached, and return that stage (#5381).

    For a condition counted in points, right after a first application.
    ``apply_condition`` starts a new instance of a staged condition at its first stage
    whatever the severity; every later gain (``advance_condition_severity``) and every
    fade (``decay_condition_severity``) reads the stage from the stages' severity
    thresholds. This applies that same rule (``_new_stage_for_severity``) to an instance
    as it stands, so the first application agrees with the rest:

    - severity below the lowest threshold: no stage (``current_stage`` is None, which
      is also what a fade leaves an instance at below the lowest threshold);
    - otherwise the stage with the highest threshold at or below the severity.

    A condition none of whose stages has a severity threshold moves by time and is left
    as it is. When the stage moves up, the stage-entry event, aftermath and triggers
    fire as they do on a gain; when it moves to no stage, the stage-change event fires
    as it does on a fade. No advancement resist is rolled: the points already landed.
    """
    previous_stage = instance.current_stage
    new_stage = _new_stage_for_severity(instance)
    if new_stage == previous_stage:
        return previous_stage
    if (
        new_stage is None
        and not instance.condition.stages.filter(severity_threshold__isnull=False).exists()
    ):
        return previous_stage

    instance.current_stage = new_stage
    instance.stage_rounds_remaining = None if new_stage is None else new_stage.rounds_to_next
    instance.save(update_fields=["current_stage", "stage_rounds_remaining"])
    _invalidate_condition_handler(instance.target)

    if new_stage is not None:
        _emit_stage_advanced(instance, previous_stage)
        return new_stage

    target_location = instance.target.location
    if target_location is not None:
        emit_event(
            EventName.CONDITION_STAGE_CHANGED,
            ConditionStageChangedPayload(
                target=instance.target,
                instance=instance,
                old_stage=previous_stage,
                new_stage=None,
            ),
            location=target_location,
        )
    return None


def _perform_advancement_resist_check(
    instance: ConditionInstance,
    next_stage: ConditionStage,
) -> bool:
    """Fire the reactive event, run the resist check, return True if the resist succeeded.

    Emits CONDITION_STAGE_ADVANCE_CHECK_ABOUT_TO_FIRE so triggers can modify the
    difficulty before resolution (MODIFY_PAYLOAD pattern). The payload is mutable,
    so triggers adjust base_difficulty in-place.

    Returns True if the resist check passed (success_level >= 0), False otherwise.
    """
    payload = ConditionStageAdvanceCheckPayload(
        instance=instance,
        target_stage=next_stage,
        base_difficulty=difficulty_points(next_stage.resist_difficulty_level),
    )
    location = instance.target.location
    if location is not None:
        emit_event(
            EventName.CONDITION_STAGE_ADVANCE_CHECK_ABOUT_TO_FIRE,
            payload,
            location=location,
        )

    result = perform_check_with_modifiers(
        character=instance.target,
        check_type=next_stage.resist_check_type,
        target_difficulty=payload.base_difficulty,
        extra_traits=loss_of_self_terms(instance.condition),
    )
    # success_level >= 0 means partial success or better — resist holds.
    return int(result.success_level) >= 0


def apply_stage_entry_aftermath(payload: ConditionStageChangedPayload) -> None:
    """On ascending stage changes, apply the stage's on_entry_conditions.

    Per spec §5.6. Callers pass a ConditionStageChangedPayload frozen
    dataclass (the same payload emitted by advance_condition_severity).
    Gates:
    - new_stage is None → no-op (fully decayed).
    - old_stage.stage_order >= new_stage.stage_order → descending or
      sideways; no-op.
    Idempotency: existing aftermath instance with severity >= assoc.severity
    is left alone; lower severity is advanced to assoc.severity.
    """
    # Aftermath conditions must not themselves have on_entry_conditions; unbounded
    # recursion otherwise. Authoring/validation enforces this invariant.
    old = payload.old_stage
    new = payload.new_stage
    if new is None:
        return
    if old is not None and new.stage_order <= old.stage_order:
        return
    target = payload.target
    parent = payload.instance

    for assoc in new.on_entry_assocs.select_related("condition").all():
        existing = ConditionInstance.objects.filter(
            target=target,
            condition=assoc.condition,
            resolved_at__isnull=True,
        ).first()
        if existing is None:
            apply_condition(
                target,
                assoc.condition,
                severity=assoc.severity,
                source_description=f"on_entry of {new.name}",
                apply_build_rate=False,
                **_inherited_cause(parent, assoc.condition),
            )
        elif existing.severity < assoc.severity:
            advance_condition_severity(
                existing, assoc.severity - existing.severity, apply_build_rate=False
            )
            if claim_as_source(
                existing,
                parent.source_character,
                source_technique=parent.source_technique,
                source_persona=parent.source_persona,
            ):
                existing.save(
                    update_fields=["source_character", "source_persona", "source_technique"]
                )
        # else: existing severity >= assoc.severity — leave alone.


def _resolve_character_sheet_for_target(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
) -> "CharacterSheet | None":
    """Walk an ObjectDB target back to its CharacterSheet, or None.

    CharacterSheet uses OneToOneField(ObjectDB, primary_key=True), so
    CharacterSheet.pk == ObjectDB.pk for all character objects. Non-character
    ObjectDB rows (rooms, items, exits) have no CharacterSheet row; the
    DoesNotExist exception is caught and returns None.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    try:
        return CharacterSheet.objects.get(pk=target.pk)
    except CharacterSheet.DoesNotExist:
        return None


@transaction.atomic
def decay_condition_severity(
    instance: ConditionInstance,
    amount: int,
    *,
    _skip_corruption_sync: bool = False,
    event: str = "decay",
) -> SeverityDecayResult:
    """Inverse of advance_condition_severity. Walks stage down if threshold crossed.

    Per spec Scope 6 §5.3. Emits CONDITION_STAGE_CHANGED only when the stage
    actually changes; consumers derive descending-vs-ascending from
    stage_order comparison. Sets resolved_at when severity reaches 0.

    Per spec §3.4 (passive decay integration): if the condition's template is
    Corruption-kind (corruption_resonance is not None), calls reduce_corruption
    with _from_decay=True to keep CharacterResonance.corruption_current in sync.
    The _from_decay flag prevents re-entrant calls back into this function.

    ``_skip_corruption_sync``: internal flag set by reduce_corruption when it
    calls this function directly (having already decremented corruption_current),
    preventing double-decrement.
    """
    previous_stage = instance.current_stage
    # Captured before any mutation below — used to detect the active→resolved
    # transition (severity decaying to zero) so the OOC unseen-observer hook
    # fires exactly once, on the edge, not on every call (#1225 — ADR-0083
    # promises this for any future duration/decay-based concealment producer).
    previously_resolved = instance.resolved_at is not None
    signed = -amount if event == meter_keys.STRUGGLE else amount
    if instance.condition.is_clash_lock:
        severity_meters.move_grip(instance, event, signed)
        return SeverityDecayResult(
            previous_stage=previous_stage,
            new_stage=instance.current_stage,
            new_severity=instance.severity,
            resolved=instance.resolved_at is not None,
        )
    new_severity, _ = severity_meters.move(instance, event, signed)

    new_stage = (
        instance.condition.stages.filter(
            severity_threshold__isnull=False,
            severity_threshold__lte=new_severity,
        )
        .order_by("-severity_threshold")
        .first()
    )

    instance.severity = new_severity
    instance.current_stage = new_stage
    update_fields = ["severity", "current_stage"]

    resolved = new_severity == 0
    if resolved:
        instance.resolved_at = get_ic_now() or timezone.now()
        update_fields.append("resolved_at")

    instance.save(update_fields=update_fields)
    _invalidate_condition_handler(instance.target)

    if resolved and not previously_resolved:
        _refresh_room_if_concealing(instance.target, instance.condition)

    if new_stage != previous_stage:
        target_location = instance.target.location
        if target_location is not None:
            emit_event(
                EventName.CONDITION_STAGE_CHANGED,
                ConditionStageChangedPayload(
                    target=instance.target,
                    instance=instance,
                    old_stage=previous_stage,
                    new_stage=new_stage,
                ),
                location=target_location,
            )

    # Field sync for Corruption-kind conditions (spec §3.4).
    # _skip_corruption_sync is set by reduce_corruption when it calls this function
    # directly (having already decremented corruption_current), preventing double-decrement.
    # _from_decay=True on the reduce_corruption call prevents recursion back into
    # decay_condition_severity from the reduce_corruption side.
    if not _skip_corruption_sync and instance.condition.corruption_resonance is not None:
        from world.magic.services.corruption import reduce_corruption  # noqa: PLC0415
        from world.magic.types.corruption import CorruptionRecoverySource  # noqa: PLC0415

        sheet = _resolve_character_sheet_for_target(instance.target)
        if sheet is not None:
            reduce_corruption(
                character_sheet=sheet,
                resonance=instance.condition.corruption_resonance,
                amount=amount,
                source=CorruptionRecoverySource.PASSIVE_DECAY,
                _from_decay=True,
            )

    if resolved and not previously_resolved:
        # A condition that faded to nothing holds no death back any more (ADR-4098).
        _resolve_deferred_death_on_expiry(instance.target, instance.condition)

    return SeverityDecayResult(
        previous_stage=previous_stage,
        new_stage=new_stage,
        new_severity=new_severity,
        resolved=resolved,
    )


def decay_all_conditions_tick() -> DecayTickSummary:
    """Scheduler entry point. Decays all opt-in conditions by one tick.

    Per spec Scope 6 §5.4. Skips:
    - instances whose template sets passive_decay_blocked_in_engagement=True
      and whose target is an engaged character
    - instances where severity exceeds passive_decay_max_severity
    - instances whose bearer's fade rate for the condition takes the daily amount to 0
      (#5579, ``_passive_fade``): a card at -100 on that condition's fade rate

    The daily amount is scaled by the bearer's fade rate before it is taken. A condition
    with no fade target authored is not looked up for any bearer.
    """
    from world.mechanics.engagement import CharacterEngagement  # noqa: PLC0415

    examined = 0
    ticked = 0
    engagement_blocked = 0
    severity_gated = 0
    fade_held = 0

    instances = list(
        ConditionInstance.objects.filter(
            resolved_at__isnull=True,
            condition__passive_decay_per_day__gt=0,
        ).select_related("condition", "current_stage", "target")
    )

    # Resolve the engagement check in ONE query instead of one per instance —
    # the same hoist `_apply_ap_regen` does for its locked_character_ids set.
    # Only conditions that opt into the block need it, so the lookup is scoped
    # to those targets rather than every engaged character.
    blocked_target_ids = {
        instance.target_id
        for instance in instances
        if instance.condition.passive_decay_blocked_in_engagement
    }
    engaged_character_ids: set[int] = (
        set(
            CharacterEngagement.objects.filter(
                character_id__in=blocked_target_ids,
            ).values_list("character_id", flat=True)
        )
        if blocked_target_ids
        else set()
    )

    for instance in instances:
        examined += 1
        cond = instance.condition
        if cond.passive_decay_blocked_in_engagement and instance.target_id in engaged_character_ids:
            engagement_blocked += 1
            continue
        if (
            cond.passive_decay_max_severity is not None
            and instance.severity > cond.passive_decay_max_severity
        ):
            severity_gated += 1
            continue
        amount = _passive_fade(instance.target, cond, cond.passive_decay_per_day)
        if amount <= 0:
            fade_held += 1
            continue
        decay_condition_severity(instance, amount)
        ticked += 1

    # Process NPC break-free attempts alongside decay (#2706).
    process_break_free_tick()

    return DecayTickSummary(
        examined=examined,
        ticked=ticked,
        engagement_blocked=engagement_blocked,
        severity_gated=severity_gated,
        fade_held=fade_held,
    )


def break_free_effect(
    instance: ConditionInstance, outcome: "CheckOutcome | None", success_level: int
) -> tuple[str, int]:
    """What a Break Free roll's outcome does to *instance*: ``(BreakFreeOutcome, amount)``.

    A condition reads its own struggle band for the outcome first, when the band names a
    Break Free result (``ConditionStruggleBand``, #5353, #5347). A place condition with none
    follows its own rule (#3771 rule 8: one level toward relief only on a Critical Success);
    every other condition reads the general Break Free outcome rows staff author.
    """
    from world.conditions.struggle_outcomes import (  # noqa: PLC0415
        break_free_outcome_for,
        condition_band_for,
        place_break_free_effect,
    )

    if is_place_condition(instance.condition_id):
        return place_break_free_effect(instance.condition_id, outcome, success_level)
    band = condition_band_for(instance.condition_id, outcome)
    if band is not None and band.break_free_result:
        return band.break_free_result, band.break_free_severity
    row = break_free_outcome_for(outcome, success_level)
    return row.result, row.severity_amount


def _severity_line(instance: ConditionInstance) -> str:
    """The struggle meter in words, for telnet and the action's message (#5353)."""
    meter = severity_meters.projection(instance)
    return (
        f"{instance.condition.name} holds you at severity {instance.severity}. "
        f"{meter['lower_label']} ({meter['low']}) to {meter['upper_label']} ({meter['high']})."
    )


def _resolve_break_free_outcome(
    instance: ConditionInstance,
    outcome: "CheckOutcome | None",
    success_level: int,
) -> BreakFreeResult:
    """Apply what a Break Free roll's outcome does to the condition's severity (#5353).

    The outcome row (or the Compulsion's band) says: Free ends the condition; Eases takes
    its amount off severity, and at zero she is free; Holds changes nothing; Worsens adds
    its amount. The defaults reproduce the old fixed table.
    """
    from world.magic.services.place_conditions import remember_shaken_off  # noqa: PLC0415

    before = instance.severity
    result, amount = break_free_effect(instance, outcome, success_level)
    if instance.condition.is_clash_lock and result == BreakFreeOutcome.SHATTERED:
        from world.conditions.struggle_outcomes import condition_band_for  # noqa: PLC0415

        band = condition_band_for(instance.condition_id, outcome)
        if not band or band.break_free_result != BreakFreeOutcome.SHATTERED:
            result, amount = BreakFreeOutcome.WEAKENED, instance.severity
    if result == BreakFreeOutcome.SHATTERED:
        severity = instance.severity
        if severity_meters.move(instance, "shatter")[0]:
            return BreakFreeResult(
                attempted=True,
                broke_free=False,
                outcome=BreakFreeOutcome.HELD,
                message=_severity_line(instance),
            )
        remember_shaken_off(instance)
        end_conditions([instance])
        return BreakFreeResult(
            attempted=True,
            broke_free=True,
            outcome=BreakFreeOutcome.SHATTERED,
            message="You shatter the effect gripping your mind!",
            severity_delta=-severity,
        )
    if result == BreakFreeOutcome.WEAKENED and amount > 0:
        decay_condition_severity(instance, amount, event="struggle")
        if instance.resolved_at is not None:
            remember_shaken_off(instance)
            return BreakFreeResult(
                attempted=True,
                broke_free=True,
                outcome=BreakFreeOutcome.WEAKENED,
                message="You push back until the effect lets go of you.",
                severity_delta=instance.severity - before,
            )
        return BreakFreeResult(
            attempted=True,
            broke_free=False,
            outcome=BreakFreeOutcome.WEAKENED,
            message=(
                f"You push back against the effect, weakening its hold. {_severity_line(instance)}"
            ),
            severity_delta=instance.severity - before,
        )
    if result == BreakFreeOutcome.STRENGTHENED and amount > 0:
        advance_condition_severity(instance, amount, event="struggle")
        return BreakFreeResult(
            attempted=True,
            broke_free=False,
            outcome=BreakFreeOutcome.STRENGTHENED,
            message=(
                f"Your attempt to {BREAK_FREE_WORDS} only tightens the effect's grip! "
                f"{_severity_line(instance)}"
            ),
            severity_delta=instance.severity - before,
        )
    return BreakFreeResult(
        attempted=True,
        broke_free=False,
        outcome=BreakFreeOutcome.HELD,
        message=f"The effect's grip holds firm. {_severity_line(instance)}",
    )


def ease_by_band(
    instance: ConditionInstance, outcome: "CheckOutcome | None", success_level: int
) -> BreakFreeResult | None:
    """What another character's roll does to a condition that owns a band for the outcome.

    Calm reads it (#5614): when staff wrote a ``ConditionStruggleBand`` for this condition and
    this outcome and the band names a result, the condition ends, eases by the band's levels,
    holds or worsens, exactly as the bearer's own Break Free at that outcome would
    (``_resolve_break_free_outcome`` is the one function that moves the severity). None when
    the condition owns no such band, and the caller keeps its own rule.
    """
    from world.conditions.struggle_outcomes import condition_band_for  # noqa: PLC0415

    band = condition_band_for(instance.condition_id, outcome)
    if band is None or not band.break_free_result:
        return None
    return _resolve_break_free_outcome(instance, outcome, success_level)


def _break_free_blocked(
    template: ConditionTemplate, instance: ConditionInstance, *, in_combat_tick: bool
) -> BreakFreeResult | None:
    """Guard checks that end an attempt before any roll (#2706, #4091 Decision 15)."""
    if template.sets_allegiance:
        # NPCs are targets; an allegiance hold is never rolled off by its bearer.
        # Only a PC's settle or a PC's blow ends it.
        return BreakFreeResult(
            attempted=False,
            broke_free=False,
            message="This hold is not one you can shake off.",
        )
    if template.break_free_mode == BreakFreeMode.NONE:
        return BreakFreeResult(
            attempted=False,
            broke_free=False,
            message="This effect cannot be shaken off.",
        )
    if not instance.is_aware and not in_combat_tick:
        return BreakFreeResult(
            attempted=False,
            broke_free=False,
            message="You don't notice anything wrong.",
        )
    return None


_BREAK_FREE_HEADING = "Break Free"


def is_place_condition(condition_id: int) -> bool:
    """Whether a pairing names this condition template as its place condition (#3771)."""
    from world.magic.models import AffinityInteraction  # noqa: PLC0415 - magic sits above

    return condition_id in AffinityInteraction.objects.place_condition_affinities()


def place_test_for(
    character: "ObjectDB",  # noqa: OBJECTDB_PARAM - a character
    condition_id: int,
) -> "PlaceTest | None":
    """The test the place ``character`` stands in puts to them for one place condition."""
    from world.magic.services.place_conditions import place_tests  # noqa: PLC0415

    return next(
        (
            test
            for test in place_tests(character)
            if test.pairing.place_condition_id == condition_id
        ),
        None,
    )


def turn_started_at(context: "RoundContext | None") -> datetime | None:
    """When the running turn of a fight or scene round began, or None outside turns."""
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.scenes.round_context import SceneRoundContext  # noqa: PLC0415

    if isinstance(context, CombatRoundContext):
        return context.participant.encounter.round_started_at
    if isinstance(context, SceneRoundContext):
        # A scene round's first turn has no start stamp; it began when the round was opened.
        return context.scene_round.round_started_at or context.scene_round.created_at
    return None


def _counts_by_clock(context: "RoundContext | None", started: datetime | None) -> bool:
    """Whether a try's wait is measured in seconds: outside turns, and in a fight's first
    round, whose turn has no earlier try to hold it back."""
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415

    if started is None:
        return True
    return (
        isinstance(context, CombatRoundContext) and context.participant.encounter.round_number == 1
    )


def _attempt_clock_left(
    last: datetime, context: "RoundContext | None", seconds: int
) -> float | None:
    """Seconds still to wait before a try made at ``last`` may be repeated, or None when no
    clock holds it back: it is free, or the turn holds it (a turn has no seconds to count)."""
    started = turn_started_at(context)
    if not _counts_by_clock(context, started):
        return None
    if started is not None and last >= started:
        # A try made in this turn is held by the turn, which has no seconds to count.
        return None
    since = timezone.now() if started is None else started
    left = seconds - (since - last).total_seconds()
    return left if left > 0 else None


def _attempt_spent(
    last: datetime | None,
    context: "RoundContext | None",
    seconds: int = FREEFORM_RESIST_COOLDOWN_SECONDS,
) -> bool:
    """Whether a try made at ``last`` still holds back the next one (#3771).

    In a turn, one try since the turn began. Outside turns (no round, or between combat
    rounds), one try each ``FREEFORM_RESIST_COOLDOWN_SECONDS``.
    """
    if last is None:
        return False
    started = turn_started_at(context)
    if started is not None and last >= started:
        return True
    if _counts_by_clock(context, started):
        return _attempt_clock_left(last, context, seconds) is not None
    return False


def attempt_refusal(name: str, waits: "Sequence[float | None]") -> "InputRefused":
    """The shared refusal for a try that is held back, naming the act.

    ``waits`` are the seconds each limit has left (``_attempt_clock_left``); the soonest
    decides what is told. When none has a clock, the turn holds the try back.
    """
    from actions.errors import cooldown_refusal, spent_this_turn_refusal  # noqa: PLC0415

    clocks = [left for left in waits if left is not None]
    if clocks:
        return cooldown_refusal(name, min(clocks))
    return spent_this_turn_refusal(name)


def resist_attempt_wait(
    instance: ConditionInstance, context: "RoundContext | None"
) -> float | None:
    """Seconds left on ``instance``'s Break Free try, None when a turn holds it or it is free."""
    if instance.last_resist_attempt_at is None:
        return None
    return _attempt_clock_left(
        instance.last_resist_attempt_at,
        context,
        severity_meters.cooldown(instance, "resist_attempt"),
    )


def rally_attempt_wait(instance: ConditionInstance, context: "RoundContext | None") -> float | None:
    """Seconds left on ``instance``'s Rally try, None when a turn holds it or it is free."""
    if instance.last_rally_attempt_at is None:
        return None
    return _attempt_clock_left(
        instance.last_rally_attempt_at,
        context,
        severity_meters.cooldown(instance, "rally_attempt"),
    )


def resist_attempt_spent(instance: ConditionInstance, context: "RoundContext | None") -> bool:
    """Whether ``instance`` has had its Break Free try for now."""
    if instance.last_resist_attempt_at is None:
        return False
    return _attempt_spent(
        instance.last_resist_attempt_at,
        context,
        severity_meters.cooldown(instance, "resist_attempt"),
    )


def stamp_resist_attempt(instance: ConditionInstance) -> None:
    """Record that ``instance`` has just had a Break Free try."""
    severity_meters.move(instance, "resist_attempt")
    instance.last_resist_attempt_at = timezone.now()
    instance.save(update_fields=["last_resist_attempt_at"])


def rally_attempt_spent(instance: ConditionInstance, context: "RoundContext | None") -> bool:
    """Whether ``instance`` has had its Rally try for now. Break Free is counted apart."""
    if instance.last_rally_attempt_at is None:
        return False
    return _attempt_spent(
        instance.last_rally_attempt_at, context, severity_meters.cooldown(instance, "rally_attempt")
    )


def available_rally_holds(holds, context):
    """Lock in a stable order and recheck before rolling or spending an attempt.

    A scene round limits each helper to one Rally and records it apart from the holds, so the
    holds' own clocks do not apply there. The holds come back in the order they were given,
    which is the order their lines are told in.
    """
    from world.scenes.round_context import SceneRoundContext  # noqa: PLC0415

    selected = (
        ConditionInstance.objects.select_for_update()
        .filter(
            in_force_q(),
            pk__in=[hold.pk for hold in holds],
            awaiting_consent=False,
            is_aware=True,
        )
        .order_by("pk")
    )
    live = {hold.pk: hold for hold in selected}
    in_scene_round = isinstance(context, SceneRoundContext)
    return tuple(
        live[hold.pk]
        for hold in holds
        if hold.pk in live and (in_scene_round or not rally_attempt_spent(live[hold.pk], context))
    )


def stamp_rally_attempt(instance: ConditionInstance) -> None:
    """Record that ``instance`` has just had a Rally try."""
    severity_meters.move(instance, "rally_attempt")
    instance.last_rally_attempt_at = timezone.now()
    instance.save(update_fields=["last_rally_attempt_at"])


def _bearer_round_context(instance: ConditionInstance) -> "RoundContext | None":
    """The round the bearer of ``instance`` is taking turns in, or None."""
    from actions.round_context import get_active_round_context  # noqa: PLC0415

    sheet = _resolve_character_sheet_for_target(instance.target)
    if sheet is None:
        return None
    return get_active_round_context(sheet)


def _place_break_free_result(instance: ConditionInstance) -> BreakFreeResult:
    """Break Free against a place condition: the place's resist roll, read through the same
    struggle rows as every condition (#3771, #5347).

    The place sets the roll (its resist check at the room's difficulty), and the outcome
    reads the place condition's ``ConditionStruggleBand`` row, else its own rule, through
    ``resist``, which moves the stage one level. This only reports what it did.
    """
    from world.magic.constants import (  # noqa: PLC0415
        PlaceRollScope,
        PlaceStage,
        ResistResult,
    )
    from world.magic.services.place_conditions import resist  # noqa: PLC0415

    test = place_test_for(instance.target, instance.condition_id)
    rolled = (
        None if test is None else resist(instance.target, test, scope=PlaceRollScope.BREAK_FREE)
    )
    if rolled is None:
        return BreakFreeResult(
            attempted=False,
            broke_free=False,
            message="This effect cannot be shaken off here.",
        )
    # A stage's depth: how many levels she is from Fortified.
    depth = {PlaceStage.FORTIFIED: 0, PlaceStage.FIRST: 1, PlaceStage.SECOND: 2}
    delta = depth[rolled.stage_after] - depth[rolled.stage_before]
    broke_free = delta < 0 and rolled.stage_after == PlaceStage.FORTIFIED
    if broke_free:
        outcome = BreakFreeOutcome.SHATTERED
    elif delta < 0:
        outcome = BreakFreeOutcome.WEAKENED
    elif delta > 0:
        outcome = BreakFreeOutcome.STRENGTHENED
    else:
        outcome = BreakFreeOutcome.HELD
    heading = f"{_BREAK_FREE_HEADING}: {ResistResult(rolled.result).label}."
    return BreakFreeResult(
        attempted=True,
        broke_free=broke_free,
        outcome=outcome,
        message=" ".join((heading, *rolled.lines)),
        severity_delta=delta,
        place_result=rolled.result,
        lines=rolled.lines,
    )


def rally_bonus_contributions(bonus: int) -> list[ModifierContribution]:
    """The rows a pending rally bonus adds to a Break Free roll and to its card."""
    from world.checks.constants import ModifierSourceKind  # noqa: PLC0415

    if bonus <= 0:
        return []
    return [
        ModifierContribution(
            source_kind=ModifierSourceKind.EFFORT,
            source_label="Rally bonus",
            value=bonus,
        )
    ]


@transaction.atomic
def attempt_break_free(  # noqa: PLR0913 - one keyword per thing a caller may bring to the roll
    instance: ConditionInstance,
    *,
    extra_modifiers: int = 0,
    helper_bonus: int = 0,
    in_combat_tick: bool = False,
    level_override: int | None = None,
    action_name: str = _BREAK_FREE_HEADING,
) -> BreakFreeResult:
    """Resolve a single break-free attempt against an applied condition.

    Mirrors attempt_wake's shape: rate-limit via last_resist_attempt_at, roll
    perform_check, apply tiered outcome. Called by both BreakFreeAction (PC) and
    the periodic tick (NPC). The limit is one try a turn in a fight or scene round,
    else one a minute (``resist_attempt_spent``). A place condition rolls the
    place's resist check and reads the same struggle rows (#3771, #5347).

    Args:
        extra_modifiers: Caller-provided modifiers (goals, magic, etc.).
        helper_bonus: Bonus from a RallyAction (added to extra_modifiers).
        in_combat_tick: When True (combat round tick), no rate limit and no stamp.
            When False (player command or periodic tick), checks and stamps.
        level_override: When set, substitutes for the target's resolved level
            in perform_check (for ephemeral CombatOpponent NPCs).
        action_name: The name the once-a-turn refusal gives the attempt. Calming herself is
            this same roll under the name Calm (#5614).

    Returns:
        BreakFreeResult with outcome label and severity delta.
    """
    from world.checks.constants import ModifierSourceKind  # noqa: PLC0415
    from world.checks.types import ModifierContribution  # noqa: PLC0415

    active = (
        ConditionInstance.objects.select_for_update()
        .filter(in_force_q(), pk=instance.pk, awaiting_consent=False)
        .first()
    )
    if active is None:
        return BreakFreeResult(
            attempted=False, broke_free=False, message="That effect is no longer active."
        )
    instance = active
    template = instance.condition

    blocked = _break_free_blocked(template, instance, in_combat_tick=in_combat_tick)
    if blocked is not None:
        return blocked

    place = is_place_condition(template.pk)
    check_type = break_free_check_type(template)
    if not place and check_type is None:
        return BreakFreeResult(
            attempted=False,
            broke_free=False,
            message="This effect has no break-free check defined.",
        )
    if not in_combat_tick:
        if resist_attempt_spent(instance, _bearer_round_context(instance)):
            return BreakFreeResult(
                attempted=False,
                broke_free=False,
                message=attempt_refusal(
                    action_name, [resist_attempt_wait(instance, _bearer_round_context(instance))]
                ).user_message,
            )
        stamp_resist_attempt(instance)

    if place:
        return _place_break_free_result(instance)

    difficulty = break_free_difficulty(instance, check_type)

    rally_bonus = instance.pending_rally_bonus
    if rally_bonus > 0:
        instance.pending_rally_bonus = 0
        instance.save(update_fields=["pending_rally_bonus"])

    # Route through the aggregator so condition/rollmod/equipment/character/
    # capability modifiers reach this check (#2758). The caller-supplied
    # modifiers and rally bonus pass as labeled contributions — separate so
    # rally (a RallyAction-crit concept) has its own provenance line.
    contributions = []
    caller_total = extra_modifiers + helper_bonus
    if caller_total != 0:
        contributions.append(
            ModifierContribution(
                source_kind=ModifierSourceKind.EFFORT,
                source_label="Caller modifiers",
                value=caller_total,
            )
        )
    contributions.extend(rally_bonus_contributions(rally_bonus))
    result = perform_check_with_modifiers(
        instance.target,
        check_type,
        target_difficulty=difficulty,
        level_override=level_override,
        extra_contributions=contributions or None,
        extra_traits=loss_of_self_terms(template),
        situation_ctx=struggle_situation(instance.target),
    )
    return _resolve_break_free_outcome(instance, result.outcome, result.success_level)


def breakable_condition_filter() -> Q:
    """Filter for condition instances a character may fight off or be rallied against.

    Behaviour-altering categories plus self-shakeable ones (Resonance Conflict).
    ``in_control`` stays driven by ``alters_behavior`` alone. Callers still exclude
    ``break_free_mode`` NONE.
    """
    return (
        Q(condition__is_clash_lock=True)
        | Q(condition__category__alters_behavior=True)
        | Q(condition__category__self_shakeable=True)
    )


def can_break_free(instance: ConditionInstance) -> bool:
    """Whether its bearer's Break Free would roll against ``instance`` (#3771).

    The per-instance reading of ``breakable_condition_filter`` and the guards of
    ``attempt_break_free``, for a list that offers a button on each condition. The
    once-a-turn limit is not counted: the button stays and the attempt answers.
    """
    template = instance.condition
    category = template.category
    if not (template.is_clash_lock or category.alters_behavior or category.self_shakeable):
        return False
    if template.break_free_mode == BreakFreeMode.NONE or template.sets_allegiance:
        return False
    if instance.resolved_at is not None or not instance.is_aware:
        return False
    return bool(
        template.break_free_check_type_id
        or template.resist_check_type_id
        or is_place_condition(template.pk)
    )


def rally_target_instance(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - a rally may reach any afflicted body
    *,
    condition_id: int | None = None,
) -> ConditionInstance | None:
    """The condition instance a rally on *target* reaches, or None when nothing holds them.

    The worst breakable condition the target knows they carry: highest severity, then the
    hardest to break. The conditions ``rally`` action and the combat Rally maneuver both
    aim here, so a rally from either lands on the same instance. ``condition_id`` aims
    at that one condition template instead, under the same rules (#3771).
    """
    instances = (
        ConditionInstance.objects.select_related("condition", "condition__category")
        .filter(
            breakable_condition_filter(),
            target=target,
            resolved_at__isnull=True,
            is_aware=True,
        )
        .exclude(condition__break_free_mode=BreakFreeMode.NONE)
    )
    if condition_id is not None:
        instances = instances.filter(condition_id=condition_id)
    return max(
        instances,
        key=lambda inst: (inst.severity, inst.condition.break_free_difficulty_tenths),
        default=None,
    )


def rally_target_instances(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - a rally may reach any afflicted body
) -> list[ConditionInstance]:
    """Every condition instance one Rally on *target* eases, the worst first (#5347).

    The breakable conditions the target knows they carry, by the same rules as
    ``rally_target_instance``: highest severity, then the hardest to break, first. The owner
    ruled on 2026-11-30 that one Rally reaches all of them.
    """
    instances = (
        ConditionInstance.objects.select_related("condition", "condition__category")
        .filter(
            breakable_condition_filter(),
            target=target,
            resolved_at__isnull=True,
            is_aware=True,
        )
        .exclude(condition__break_free_mode=BreakFreeMode.NONE)
    )
    return sorted(
        instances,
        key=lambda inst: (-inst.severity, -inst.condition.break_free_difficulty_tenths),
    )


def record_rally_landed(instance: ConditionInstance) -> None:
    """An ally's rally landed on *instance* (#4887): the one writer of ``rallied``.

    Kept for the instance's life. An Audere talked-down self held by this condition may
    change back from now on (``world.forms.services.attempt_revert_form``). Every rally
    that lands calls this, out of combat and in it.
    """
    if instance.rallied:
        return
    instance.rallied = True
    instance.save(update_fields=["rallied"])


def process_break_free_tick() -> list[BreakFreeResult]:
    """Process periodic break-free attempts for NPC targets (#2706).

    Called from the decay tick (non-combat). Finds all active behavior-altering
    conditions that are break-free-able and calls attempt_break_free for NPCs.
    PCs with SELF_INITIATED mode are skipped (they self-initiate via command).
    NPCs (no CharacterSheet) always get periodic auto-rolls.
    """
    results: list[BreakFreeResult] = []

    instances = (
        ConditionInstance.objects.select_related("condition", "condition__category", "target")
        .filter(breakable_condition_filter(), resolved_at__isnull=True)
        .exclude(condition__break_free_mode=BreakFreeMode.NONE)
    )

    for instance in instances:
        # PCs with SELF_INITIATED are handled by the player command, not the tick.
        if instance.condition.break_free_mode == BreakFreeMode.SELF_INITIATED:
            sheet = _resolve_character_sheet_for_target(instance.target)
            if sheet is not None:
                continue

        result = attempt_break_free(instance, in_combat_tick=False)
        if result.attempted:
            results.append(result)

    return results


def _compute_chronic_damage(
    instance: "ConditionInstance",
    long_term_rows: "list[ConditionDamageOverTime] | None" = None,
) -> int:
    """Sum long-term DoT damage for one condition instance.

    Applies per-row severity and stacks scaling; rows that resolve to ≤0 are ignored.

    ``long_term_rows`` lets a batch caller pass rows it already fetched. They are
    keyed on the condition *template*, which many instances share, so re-querying
    per instance re-reads the same handful of rows once per afflicted character.
    Omitted, the rows are fetched for this instance alone (the single-instance path).
    """
    total = 0
    if long_term_rows is None:
        long_term_rows = list(
            ConditionDamageOverTime.objects.filter(
                condition=instance.condition,
                is_long_term=True,
            )
        )
    for dot in long_term_rows:
        damage = _dot_base_damage(dot, instance)
        if dot.scales_with_severity:
            damage = int(damage * instance.effective_severity)
        if dot.scales_with_stacks:
            damage = damage * instance.stacks
        if damage > 0:
            total += damage
    return total


def _chronic_tick_sheet(instance: "ConditionInstance") -> "object | None":
    """Return the character sheet for the instance's target, or None if absent."""
    try:
        return instance.target.sheet_data
    except ObjectDoesNotExist:
        return None


def batch_chronic_effect_tick() -> ChronicTickSummary:
    """Scheduler entry point. Advance long-term (chronic) DoT by one tick.

    The capped long-term tier (#520 §5.3 + §6): for each active condition
    instance whose template carries at least one ``is_long_term=True`` DoT row,
    reduce the target's health DIRECTLY via apply_clamped_chronic_damage — a
    non-lethal clamp that keeps health strictly above the knockout floor and
    NEVER routes through deal_harm (so it can never wound,
    knock out, or kill).

    Targets currently owned by an active (non-completed) combat or scene round
    are skipped: the acute round tick advances their poison in that window (§6).

    Long-term DoT has no stages, so the per-stage multiplier is intentionally
    NOT applied here (mirroring the spec; avoids the known double-severity
    scaling). base_damage is scaled only by effective_severity / stacks when the
    row opts in.
    """
    from actions.round_context import get_active_round_context  # noqa: PLC0415
    from world.vitals.harm.services import apply_clamped_chronic_damage  # noqa: PLC0415

    summary = ChronicTickSummary()

    instances = (
        ConditionInstance.objects.filter(
            resolved_at__isnull=True,
            condition__conditiondamageovertime_set__is_long_term=True,
        )
        .filter(
            Q(is_suppressed=False)
            | Q(suppressed_until__isnull=False, suppressed_until__lt=timezone.now())
        )
        .select_related("condition", "current_stage", "target")
        .distinct()
    )
    instances = list(instances)

    # DoT rows hang off the condition *template*, which afflicted characters
    # share — fetching them per instance re-reads the same handful of rows once
    # per sufferer. Group them once and hand each instance its template's rows.
    rows_by_condition: dict[int, list[ConditionDamageOverTime]] = {}
    for dot in ConditionDamageOverTime.objects.filter(
        condition_id__in={instance.condition_id for instance in instances},
        is_long_term=True,
    ):
        rows_by_condition.setdefault(dot.condition_id, []).append(dot)

    for instance in instances:
        summary.examined += 1

        sheet = _chronic_tick_sheet(instance)
        if sheet is not None and get_active_round_context(sheet) is not None:
            summary.active_round_skipped += 1
            continue

        total = _compute_chronic_damage(instance, rows_by_condition.get(instance.condition_id, []))
        if total > 0 and sheet is not None:
            removed = apply_clamped_chronic_damage(sheet, total)
            if removed > 0:
                summary.ticked += 1

    return summary


def _remove_expired_settled_effects(
    instances: list[ConditionInstance], now: datetime, summary: SettledTickSummary
) -> list[ConditionInstance]:
    """Remove expired non-allegiance effects and return the surviving rows."""
    live: list[ConditionInstance] = []
    for instance in instances:
        if instance.expires_at > now:
            live.append(instance)
        elif not instance.condition.sets_allegiance and remove_condition(
            instance.target, instance.condition, include_suppressed=True
        ):
            summary.removed += 1
            _breath_ran_out(instance.target, instance)
    return live


def settled_effects_tick() -> SettledTickSummary:
    """Scheduler entry point. Run out and tick effects settled into real time (#4120).

    Works on converted rows only, a ROUNDS-template instance with ``expires_at`` and
    ``last_settled_tick_at`` set: those ``settle_round_effects`` converted when a fight
    ended, and those ``_start_cast_clock`` converted when they were cast outside a
    fight (#5403). Nothing else removes an expired converted row, so this does:

    1. Rows past ``expires_at`` are removed through ``remove_condition`` so the full
       teardown fires. Allegiance rows are left to ``lapsed_allegiance_sweep``.
    2. Surviving rows with a full ``settled_seconds_per_round`` elapsed deal one
       tick of their template's acute DoT, through ``apply_clamped_chronic_damage``
       only (never ``deal_harm``): health stays strictly above
       the knockout floor, so a settled poison can never wound, down or kill.
       One tick per run; later runs catch up.

    A target in an active round takes no damage tick here: the round tick does that.
    Expired rows are removed whether or not the bearer is in a round.
    """
    from actions.round_context import get_active_round_context  # noqa: PLC0415
    from world.vitals.harm.services import apply_clamped_chronic_damage  # noqa: PLC0415

    summary = SettledTickSummary()
    now = timezone.now()
    period = timedelta(seconds=get_settle_config().settled_seconds_per_round)

    instances = list(
        ConditionInstance.objects.filter(
            resolved_at__isnull=True,
            condition__default_duration_type=DurationType.ROUNDS,
            expires_at__isnull=False,
            last_settled_tick_at__isnull=False,
        )
        .filter(
            Q(is_suppressed=False) | Q(suppressed_until__isnull=False, suppressed_until__lt=now)
        )
        .select_related("condition", "current_stage", "target")
    )

    live = _remove_expired_settled_effects(instances, now, summary)

    # DoT rows hang off the template or its stage; load them once for every survivor.
    rows: list[ConditionDamageOverTime] = list(
        ConditionDamageOverTime.objects.filter(
            Q(condition_id__in={i.condition_id for i in live})
            | Q(stage_id__in={i.current_stage_id for i in live if i.current_stage_id}),
            is_long_term=False,
        )
    )

    for instance in live:
        if now - instance.last_settled_tick_at < period:
            continue
        sheet = _chronic_tick_sheet(instance)
        if sheet is None:
            continue
        if get_active_round_context(sheet) is not None:
            summary.active_round_skipped += 1
            continue
        total = sum(
            _round_dot_damage(dot, instance)
            for dot in rows
            if dot.condition_id == instance.condition_id
            or (instance.current_stage_id and dot.stage_id == instance.current_stage_id)
        )
        if total > 0 and apply_clamped_chronic_damage(sheet, total) > 0:
            summary.ticked += 1
        instance.last_settled_tick_at += period
        instance.save(update_fields=["last_settled_tick_at"])

    return summary


# =============================================================================
# Treatment service (Scope 6 §5.2)
# =============================================================================


_CRIT_SUCCESS_LEVEL = 2
_SUCCESS_LEVEL = 1
_PARTIAL_LEVEL = 0


def _map_outcome_to_reduction(outcome: "object", treatment: TreatmentTemplate) -> int:
    """Map a CheckOutcome instance to a severity-reduction integer via success_level.

    Correction #2 from Phase 6 plan: outcome.name is human-readable, not a slug.
    The canonical discriminator is the integer success_level field on CheckOutcome.
      >= 2  → critical success
      == 1  → success
      == 0  → partial
      <  0  → failure
    """
    level = int(outcome.success_level)  # type: ignore[union-attr]
    if level >= _CRIT_SUCCESS_LEVEL:
        return treatment.reduction_on_crit
    if level >= _SUCCESS_LEVEL:
        return treatment.reduction_on_success
    if level == _PARTIAL_LEVEL:
        return treatment.reduction_on_partial
    return treatment.reduction_on_failure


def _is_failure_outcome(outcome: "object") -> bool:
    """Return True when the outcome represents a failure (success_level < 0)."""
    return int(outcome.success_level) < _PARTIAL_LEVEL  # type: ignore[union-attr]


def _map_outcome_to_mend(outcome: "object", treatment: TreatmentTemplate) -> int:
    """Map a CheckOutcome to a raw HP-mend amount via success_level (#2644).

    Mirrors _map_outcome_to_reduction exactly, but reads the mend_on_* columns.
    No mend_on_failure column exists — a failed treatment never mends (heals
    always cost, never reward incompetence); this always returns 0 for a
    failure outcome (also reachable via _is_failure_outcome for callers that
    need the boolean).
    """
    level = int(outcome.success_level)  # type: ignore[union-attr]
    if level >= _CRIT_SUCCESS_LEVEL:
        return treatment.mend_on_crit
    if level >= _SUCCESS_LEVEL:
        return treatment.mend_on_success
    if level == _PARTIAL_LEVEL:
        return treatment.mend_on_partial
    return 0


def _thread_anchors_to_character(thread: "Thread", target_sheet: "CharacterSheet") -> bool:
    """Return True if a Thread's anchor resolves to target_sheet.

    Anchor access path (Correction #3 from Phase 6 plan; #3957):
    - RELATIONSHIP_TRACK anchor: thread.target_relationship IS the weaver's own
      CharacterRelationship side. The thread owner (helper) holds a relationship *toward*
      the target.
    - RELATIONSHIP_CAPSTONE anchor: thread.target_capstone is a RelationshipCapstone,
      whose .relationship FK is such a side.
    The side must reach the face the target shows (``side_holds_for``, #5403).
    Returns False if neither anchor kind is set.
    """
    from world.relationships.faces import side_holds_for  # noqa: PLC0415

    side = thread.target_relationship
    if side is None:
        capstone = thread.target_capstone
        side = capstone.relationship if capstone is not None else None
    return side is not None and side_holds_for(side, target_sheet)


def _scene_participant(scene: "Scene", character_sheet: "CharacterSheet") -> bool:
    """Return True when *character* has a SceneParticipation row in *scene*.

    SceneParticipation links accounts, not characters directly. The character's
    account is reached via the roster tenure path (same as
    interaction_services._get_account_for_character). This helper must be cheap
    enough to call twice per perform_treatment invocation.
    """
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.scenes.models import SceneParticipation  # noqa: PLC0415

    try:
        entry = RosterEntry.objects.get(character_sheet_id=character_sheet.pk)
        tenure = entry.tenures.filter(end_date__isnull=True).first()
        if tenure is None:
            return False
        account_id = tenure.player_data.account_id
    except RosterEntry.DoesNotExist:
        return False

    return SceneParticipation.objects.filter(scene=scene, account_id=account_id).exists()


def _find_bond_thread(
    candidate_threads: list["Thread"],
    target_sheet: "CharacterSheet",
) -> "Thread | None":
    """Return the first helper thread anchored to *target_sheet*, or None."""
    for thread in candidate_threads:
        if _thread_anchors_to_character(thread, target_sheet):
            return thread
    return None


def _condition_matches_treatment(treatment: TreatmentTemplate, instance: ConditionInstance) -> bool:
    """Return True when a condition instance is a valid target for *treatment*.

    The parent gate's own answer, so the cast's target search and the gates agree.
    """
    from world.conditions.exceptions import TreatmentParentMismatch  # noqa: PLC0415

    try:
        _treatment_gate_parent_match(treatment, instance)
    except TreatmentParentMismatch:
        return False
    return True


def treatment_mends_wounds(treatment: TreatmentTemplate) -> bool:
    """Whether ``treatment`` mends a wound the healer names: it mends and targets a condition.

    A pending-alteration treatment has no wound seam, so it keeps targeting its alteration.
    """
    return (
        treatment_mends(treatment)
        and treatment.target_kind != TreatmentTargetKind.PENDING_ALTERATION
    )


def treatment_effect_for_wound(
    treatment: TreatmentTemplate, wound: "Wound"
) -> ConditionInstance | None:
    """The condition a treatment eases while it mends ``wound``, or None (#5436).

    The wound's own live condition, when it matches the treatment. A minor wound, a major wound
    whose check was passed or whose condition was cured, and a wound whose condition is not
    the treatment's have none: the mend still lands and the condition gates and the severity
    easing are skipped.
    """
    instance = wound.condition_instance
    if instance is None or instance.resolved_at is not None:
        return None
    return instance if _condition_matches_treatment(treatment, instance) else None


def conditions_without_a_wound(target_sheet: "CharacterSheet") -> list[ConditionInstance]:
    """The live conditions on a patient that no ``Wound`` carries, oldest first (#6238).

    A blow that took no health can leave a wound condition and no wound, so no offer made per
    wound reaches it.
    """
    return list(
        ConditionInstance.objects.filter(
            target=target_sheet.character, resolved_at__isnull=True, wounds__isnull=True
        )
        .select_related("condition")
        .order_by("pk")
    )


def get_treatment_candidates(
    helper_sheet: "CharacterSheet",
    target_sheet: "CharacterSheet",
    scene: "Scene",
    *,
    patient_here: bool = True,
) -> list[dict[str, Any]]:
    """Return valid treatment offers for helper to attempt on target.

    Discovery query for the treat-condition consent flow, kept when the offer passes the gates
    ``perform_treatment`` runs, so no offer is made that the accept step would refuse
    (#5363). The helper-and-patient facts are loaded once (``_build_treatment_context``);
    each offer is then checked without a query. Each returned dict carries: treatment,
    target_effect, target_effect_type (TARGET_EFFECT_CONDITION | TARGET_EFFECT_ALTERATION |
    TARGET_EFFECT_WOUND), wound and bond_thread (the helper's thread anchored to the target,
    or None when the treatment does not require a bond).

    A treatment that mends (``treatment_mends_wounds``) is offered once per open wound of the
    patient (#5436): ``wound`` is that ``Wound`` and ``target_effect`` its matching
    condition, or None. It is also offered against each matching condition that no wound
    carries, with ``wound`` None. A patient with no open wound is offered it against each
    matching condition. Any other treatment is offered against the target's open conditions
    and pending alterations, with ``wound`` None.

    ``patient_here=False`` asks about the patient as somebody elsewhere: nothing the figure
    in the room is doing counts (#5403).
    """
    from world.magic.constants import PendingAlterationStatus  # noqa: PLC0415
    from world.magic.models import PendingAlteration  # noqa: PLC0415
    from world.vitals.wounds import open_wounds  # noqa: PLC0415

    context = _build_treatment_context(
        helper_sheet,
        target_sheet,
        scene,
        find_bond_thread(helper_sheet, target_sheet),
        patient_here=patient_here,
    )
    effects: list[ConditionInstance | PendingAlteration] = [
        *ConditionInstance.objects.filter(
            target=target_sheet.character, resolved_at__isnull=True
        ).select_related("condition"),
        *PendingAlteration.objects.filter(
            character=target_sheet, status=PendingAlterationStatus.OPEN
        ),
    ]
    wounds = open_wounds(target_sheet)
    woundless = conditions_without_a_wound(target_sheet) if wounds else []

    candidates: list[dict[str, Any]] = []
    for treatment in TreatmentTemplate.objects.all():
        if treatment_mends_wounds(treatment) and wounds:
            candidates.extend(_wound_treatment_offers(context, treatment, wounds))
            candidates.extend(_effect_treatment_offers(context, treatment, woundless))
        else:
            candidates.extend(_effect_treatment_offers(context, treatment, effects))
    return candidates


def _wound_treatment_offers(
    context: TreatmentContext,
    treatment: TreatmentTemplate,
    wounds: "list[Wound]",
) -> list[dict[str, Any]]:
    """One offer of a mending treatment per open wound the gates allow (#5436)."""
    bond_thread = context.bond_thread if treatment.requires_bond else None
    offers: list[dict[str, Any]] = []
    for wound in wounds:
        effect = treatment_effect_for_wound(treatment, wound)
        if _treatment_pair_refusal(context, treatment, effect, wound):
            continue
        offers.append(
            {
                "treatment": treatment,
                "target_effect": effect,
                "target_effect_type": TARGET_EFFECT_WOUND,
                "wound": wound,
                "bond_thread": bond_thread,
            }
        )
    return offers


def _effect_treatment_offers(
    context: TreatmentContext,
    treatment: TreatmentTemplate,
    effects: "list[ConditionInstance | PendingAlteration]",
) -> list[dict[str, Any]]:
    """One offer of a treatment per open condition or pending alteration the gates allow."""
    bond_thread = context.bond_thread if treatment.requires_bond else None
    offers: list[dict[str, Any]] = []
    for effect in effects:
        if _treatment_pair_refusal(context, treatment, effect):
            continue
        offers.append(
            {
                "treatment": treatment,
                "target_effect": effect,
                "target_effect_type": (
                    TARGET_EFFECT_CONDITION
                    if isinstance(effect, ConditionInstance)
                    else TARGET_EFFECT_ALTERATION
                ),
                "wound": None,
                "bond_thread": bond_thread,
            }
        )
    return offers


def _treatment_gate_type_match(
    treatment: TreatmentTemplate,
    target_effect: "ConditionInstance | PendingAlteration",
) -> None:
    """Raise TreatmentTargetMismatch when target_effect's type doesn't match target_kind."""
    from world.conditions.exceptions import TreatmentTargetMismatch  # noqa: PLC0415
    from world.magic.models import PendingAlteration  # noqa: PLC0415

    if treatment.target_kind == TreatmentTargetKind.PENDING_ALTERATION:
        if not isinstance(target_effect, PendingAlteration):
            raise TreatmentTargetMismatch
    elif not isinstance(target_effect, ConditionInstance):
        raise TreatmentTargetMismatch


def _treatment_gate_parent_match(
    treatment: TreatmentTemplate,
    target_effect: "ConditionInstance | PendingAlteration",
) -> None:
    """Raise TreatmentParentMismatch when target_effect fails the ancestry check."""
    from world.conditions.exceptions import TreatmentParentMismatch  # noqa: PLC0415

    if treatment.target_kind == TreatmentTargetKind.PRIMARY:
        if target_effect.condition_id != treatment.target_condition_id:
            raise TreatmentParentMismatch
    elif (
        treatment.target_kind == TreatmentTargetKind.AFTERMATH
        and target_effect.condition.parent_condition_id != treatment.target_condition_id
    ):
        raise TreatmentParentMismatch
    # PENDING_ALTERATION: no parent-match check per spec §5.2 step 2.


def find_bond_thread(
    helper_sheet: "CharacterSheet", target_sheet: "CharacterSheet"
) -> "Thread | None":
    """The helper's own live thread anchored to the patient, or None."""
    from world.magic.models import Thread  # noqa: PLC0415

    threads = list(Thread.objects.filter(owner=helper_sheet, retired_at__isnull=True))
    return _find_bond_thread(threads, target_sheet)


def _build_treatment_context(  # noqa: PLR0913 - four rows and two keyword switches
    helper_sheet: "CharacterSheet",
    target_sheet: "CharacterSheet",
    scene: "Scene",
    bond_thread: "Thread | None",
    *,
    skip_engagement_gate: bool = False,
    patient_here: bool = True,
) -> TreatmentContext:
    """Load, once, everything the treatment gates need that does not depend on the pair.

    ``perform_treatment`` and ``get_treatment_candidates`` both build this and then run the
    same ``_treatment_pair_gates``, so the accept step and the offer list cannot disagree.

    #2668: ``skip_engagement_gate`` lifts the out-of-combat restriction for magical
    treatment (technique-cast path). Mundane treatment (the treat_condition scene action)
    leaves it False.
    """
    from world.mechanics.engagement import CharacterEngagement  # noqa: PLC0415

    helper = helper_sheet.character
    target = target_sheet.character
    bond_valid = (
        bond_thread is not None
        and int(bond_thread.owner_id) == int(helper_sheet.pk)
        and bond_thread.retired_at is None
        and _thread_anchors_to_character(bond_thread, target_sheet)
    )
    both_in_active_scene = (
        patient_here
        and scene.is_active
        and _scene_participant(scene, helper_sheet)
        and _scene_participant(scene, target_sheet)
    )
    engaged = [helper.pk, target.pk] if patient_here else [helper.pk]
    engagement_blocks = not skip_engagement_gate and (
        CharacterEngagement.objects.filter(character_id__in=engaged).exists()
    )
    return TreatmentContext(
        helper_sheet=helper_sheet,
        target_sheet=target_sheet,
        bond_thread=bond_thread,
        bond_valid=bond_valid,
        both_in_active_scene=both_in_active_scene,
        engagement_blocks=engagement_blocks,
        wound_attempt_ids=frozenset(
            TreatmentAttempt.objects.filter(
                helper=helper_sheet,
                target_wound__character_sheet=target_sheet,
                once_per_wound_guard=True,
            ).values_list("target_wound_id", flat=True)
        ),
        wound_attempt_condition_ids=frozenset(
            TreatmentAttempt.objects.filter(
                helper=helper_sheet,
                target_condition_instance__target=target,
                target_wound__isnull=True,
                once_per_wound_guard=True,
            ).values_list("target_condition_instance_id", flat=True)
        ),
        scene_attempt_treatment_ids=frozenset(
            TreatmentAttempt.objects.filter(
                helper=helper_sheet, target=target_sheet, scene=scene
            ).values_list("treatment_id", flat=True)
            if patient_here
            else ()
        ),
    )


def _treatment_pair_gates(
    context: TreatmentContext,
    treatment: TreatmentTemplate,
    target_effect: "ConditionInstance | PendingAlteration | None",
    wound: "Wound | None" = None,
    *,
    wound_named: bool = False,
) -> None:
    """Run every gate a treatment passes before it rolls, in order; the first to refuse raises.

    Pure in ``context`` and the pair, so a list of pairs asks the database nothing more.
    ``perform_treatment`` runs this, ``get_treatment_candidates`` and ``treatment_refusal``
    read the refusal from it, so all three name the same reason.

    ``wound`` is the wound a mending treatment mends (#5436). ``target_effect`` is the condition
    it eases, which is None for a wound with no matching condition: the type and parent gates
    then do not apply, and a treatment with neither a wound nor an effect has nothing to
    aim at. A wound the healer named (``wound_named``) must be the patient's and open.
    """
    from world.conditions.exceptions import (  # noqa: PLC0415
        HelperEngagedForTreatment,
        NoSupportingBondThread,
        TreatmentScenePrerequisiteFailed,
        TreatmentTargetMismatch,
        WoundNotOpen,
        WoundNotThePatients,
    )
    from world.vitals.wounds import is_open  # noqa: PLC0415

    if target_effect is not None:
        _treatment_gate_type_match(treatment, target_effect)
        _treatment_gate_parent_match(treatment, target_effect)
    elif wound is None:
        raise TreatmentTargetMismatch
    if wound_named and wound is not None:
        if wound.character_sheet_id != context.target_sheet.pk:
            raise WoundNotThePatients
        if not is_open(wound):
            raise WoundNotOpen
    if treatment.requires_bond and not context.bond_valid:
        raise NoSupportingBondThread
    if treatment.scene_required and not context.both_in_active_scene:
        raise TreatmentScenePrerequisiteFailed
    if context.engagement_blocks:
        raise HelperEngagedForTreatment
    _treatment_attempt_gate(context, treatment, target_effect, wound)


def _treatment_attempt_gate(
    context: TreatmentContext,
    treatment: TreatmentTemplate,
    target_effect: "ConditionInstance | PendingAlteration | None",
    wound: "Wound | None",
) -> None:
    """Refuse a treatment the helper has already tried where its one-try rule says once.

    #2644: a once_per_wound_per_helper treatment gates on (helper, wound), not on the scene;
    each healer tends a wound once, ever. A condition-only attempt (no wound) keeps its
    condition-keyed guard. Mutually exclusive with the once_per_scene_per_helper gate (a
    wound treatment authors that False).
    """
    from world.conditions.exceptions import (  # noqa: PLC0415
        TreatmentAlreadyAttempted,
        WoundAlreadyTended,
    )

    if treatment.once_per_wound_per_helper:
        if wound is not None:
            tried = wound.pk in context.wound_attempt_ids
        else:
            tried = (
                isinstance(target_effect, ConditionInstance)
                and target_effect.pk in context.wound_attempt_condition_ids
            )
        if tried:
            raise WoundAlreadyTended
    elif (
        treatment.once_per_scene_per_helper and treatment.pk in context.scene_attempt_treatment_ids
    ):
        raise TreatmentAlreadyAttempted


def _treatment_pair_refusal(
    context: TreatmentContext,
    treatment: TreatmentTemplate,
    target_effect: "ConditionInstance | PendingAlteration | None",
    wound: "Wound | None" = None,
    *,
    wound_named: bool = False,
) -> TreatmentError | None:
    """The refusal the gates give this pair, or None when every gate passes it."""
    try:
        _treatment_pair_gates(context, treatment, target_effect, wound, wound_named=wound_named)
    except TreatmentError as exc:
        return exc
    return None


def treatment_refusal(  # noqa: PLR0913
    treatment: TreatmentTemplate,
    target_effect: "ConditionInstance | PendingAlteration | None",
    helper_sheet: "CharacterSheet",
    target_sheet: "CharacterSheet",
    scene: "Scene",
    wound: "Wound | None" = None,
) -> TreatmentError | None:
    """The refusal a treatment would meet for this pair, or None when no gate refuses it.

    For a caller that holds a pair a client submitted and must say why it is not offered
    (#5363). The bond is the helper's own thread anchored to the patient, found as
    ``get_treatment_candidates`` finds it. A ``wound`` is one the client named (#5436).
    """
    context = _build_treatment_context(
        helper_sheet, target_sheet, scene, find_bond_thread(helper_sheet, target_sheet)
    )
    return _treatment_pair_refusal(context, treatment, target_effect, wound, wound_named=True)


def _treatment_debit_resonance(
    treatment: TreatmentTemplate,
    helper_sheet: "CharacterSheet",
    bond_thread: "Thread | None",
) -> int:
    """Debit resonance cost and return the amount spent (0 when treatment is free).

    Raises TreatmentResonanceInsufficient when the helper's balance is short.
    bond_thread is guaranteed non-None here: clean() enforces requires_bond
    when resonance_cost > 0, and the bond gate validated bond_thread earlier.
    """
    from world.conditions.exceptions import TreatmentResonanceInsufficient  # noqa: PLC0415
    from world.magic.models import CharacterResonance  # noqa: PLC0415

    if treatment.resonance_cost <= 0:
        return 0
    res_row = CharacterResonance.objects.select_for_update().get(
        character_sheet=helper_sheet,
        resonance=bond_thread.resonance,  # type: ignore[union-attr]
    )
    if res_row.balance < treatment.resonance_cost:
        raise TreatmentResonanceInsufficient
    res_row.balance -= treatment.resonance_cost
    res_row.save(update_fields=["balance"])
    return treatment.resonance_cost


def _treatment_charge_anima(
    treatment: TreatmentTemplate,
    helper: "ObjectDB",  # noqa: OBJECTDB_PARAM - a character
) -> None:
    """Charge the treatment's anima cost, if it has one.

    A helper short of anima is never refused (#5023): the charge takes the cast's own
    deduct-then-Soulfray path. As for any cast, it can kill only in a lethal fight.
    """
    if treatment.anima_cost <= 0:
        return
    from world.combat.services import active_combat_engagement_for  # noqa: PLC0415
    from world.magic.services.soulfray import charge_anima_with_soulfray  # noqa: PLC0415

    engagement = active_combat_engagement_for(helper)
    charge_anima_with_soulfray(
        helper,
        treatment.anima_cost,
        lethal=engagement is not None and engagement.source.is_lethal,
    )


def _treat_place_condition(instance: ConditionInstance) -> tuple[int, int, bool]:
    """Move the bearer one level against a place condition, as a treatment result (#3771)."""
    from world.magic.constants import PlaceStage  # noqa: PLC0415
    from world.magic.services.place_conditions import move_one_level  # noqa: PLC0415

    sheet = _resolve_character_sheet_for_target(instance.target)
    reached = None if sheet is None else move_one_level(sheet, instance.condition)
    if reached is None:
        return 0, 0, False
    return 1, 0, reached == PlaceStage.FORTIFIED


def _tell_place_treatment(
    helper_sheet: "CharacterSheet",
    target_sheet: "CharacterSheet",
    target_effect: "ConditionInstance | PendingAlteration",
    *,
    resolved: bool,
    treated_with: str,
) -> None:
    """Say what a treatment that moved a place condition one level eased (#3771). Any other
    treatment target says nothing here."""
    if not isinstance(target_effect, ConditionInstance):
        return
    if not is_place_condition(target_effect.condition_id):
        return
    from world.magic.constants import PlaceStage  # noqa: PLC0415
    from world.magic.services.place_conditions import tell_treatment_eased  # noqa: PLC0415

    # Resolved means the place condition is gone: they reached Fortified.
    reached = PlaceStage.FORTIFIED if resolved else PlaceStage.FIRST
    tell_treatment_eased(helper_sheet, target_sheet, target_effect.condition, reached, treated_with)


def _treatment_difficulty(
    treatment: TreatmentTemplate,
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - a character
    target_effect: "ConditionInstance | PendingAlteration | None",
) -> int:
    """The points a treatment rolls against: at least the place's for a place condition.

    A treatment aimed at a wound with no matching condition (``target_effect`` None) rolls its
    own difficulty (#5436).
    """
    difficulty = difficulty_points(treatment.target_difficulty_level)
    if not isinstance(target_effect, ConditionInstance):
        return difficulty
    if not is_place_condition(target_effect.condition_id):
        return difficulty
    test = place_test_for(target, target_effect.condition_id)
    if test is None:
        return difficulty
    return max(difficulty, difficulty_points(test.step.resist_difficulty_level))


def _apply_treatment_reduction(
    treatment: TreatmentTemplate,
    target_effect: "ConditionInstance | PendingAlteration",
    reduction: int,
) -> tuple[int, int, bool]:
    """Apply the outcome-tier reduction to target_effect.

    Returns (severity_reduced, tiers_reduced, target_resolved). Condition
    targets (PRIMARY/AFTERMATH) reduce severity directly, except a place condition,
    which any positive reduction moves one level toward Fortified (#3771); a
    PENDING_ALTERATION target reduces tier via reduce_pending_alteration_tier
    (Phase 7 stub).
    """
    if treatment.target_kind in (
        TreatmentTargetKind.PRIMARY,
        TreatmentTargetKind.AFTERMATH,
    ):
        if is_place_condition(target_effect.condition_id):  # type: ignore[union-attr]
            return _treat_place_condition(target_effect)  # type: ignore[arg-type]
        decay_result = decay_condition_severity(target_effect, amount=reduction)  # type: ignore[arg-type]
        return reduction, 0, decay_result.resolved

    # PENDING_ALTERATION - deferred to Phase 7.  Import is lazy so an
    # ImportError only surfaces if this branch is actually reached.
    from world.magic.services.alterations import (  # noqa: PLC0415
        reduce_pending_alteration_tier,
    )

    tier_result = reduce_pending_alteration_tier(
        pending=target_effect,
        amount=reduction,
        reason="treatment",
    )
    tiers_reduced = tier_result.previous_tier - tier_result.new_tier
    return 0, tiers_reduced, tier_result.resolved


def treatment_mends(treatment: TreatmentTemplate) -> bool:
    """Whether ``treatment`` authors a mend at all: any of its ``mend_on_*`` columns is above 0."""
    return bool(treatment.mend_on_crit or treatment.mend_on_success or treatment.mend_on_partial)


def _wound_to_mend(
    treatment: TreatmentTemplate,
    target_sheet: "CharacterSheet",
    target_effect: "ConditionInstance | PendingAlteration | None",
    named: "Wound | None",
) -> "Wound | None":
    """The wound a treatment mends, or None when it mends no wound (#5436).

    The wound the healer named. Without one, the newest wound of the condition being treated:
    a condition no wound carries is eased alone, and the patient's other wounds are left for
    their own treatment (#6238). With no condition either, the patient's most healable wound.
    """
    if not treatment_mends_wounds(treatment):
        return None
    if named is not None:
        return named
    from world.vitals.wounds import choose_mend_wound  # noqa: PLC0415

    if isinstance(target_effect, ConditionInstance) and target_effect.pk is not None:
        return target_effect.wounds.order_by("-created_at").first()
    return choose_mend_wound(target_sheet, None)


def _mend_treatment_target(  # noqa: PLR0913
    treatment: TreatmentTemplate,
    helper_sheet: "CharacterSheet",
    target_sheet: "CharacterSheet",
    wound: "Wound | None",
    check_outcome: "object",
    power_intensity: int,
    mend_cap_fraction: Decimal | None = None,
    cast_roll: "CastRoll | None" = None,
) -> int:
    """Return HP mended on ``wound`` for a successful treatment (0 otherwise).

    Routes through vitals.mend_wound() so the mend fraction cap and max_health
    clamp both apply (the attrition invariant, ADR-0156). ``mend_cap_fraction``
    (#4600) is this mend's own share of the wound's damage, passed through as
    ``mend_wound``'s ``cap_fraction``; ``None`` means the never-to-full ceiling. No
    mend_on_failure column exists (heals never reward incompetence); a treatment with
    no wound (a pending-alteration treatment, or a patient with nothing to mend) mends 0.
    power_intensity (#3391) is applied strictly after the outcome-tier gate (a failed or
    unmended-tier treatment still mends 0 regardless of power) and strictly
    before mend_wound(), whose caps remain the final, untouched word on what
    actually lands.

    A cast heal (``cast_roll``, #5424) reads its amount from the healing range at the heal's
    level instead (``heal_amount``): the cast roll's grade and roll set it, and the treatment's
    own ``mend_on_*`` columns and intensity multiplier are not read.
    """
    if wound is None:
        return 0
    if cast_roll is not None:
        from world.magic.services.healing import heal_amount  # noqa: PLC0415

        mend_amount = heal_amount(helper_sheet, cast_roll).amount
    else:
        mend_amount = _map_outcome_to_mend(check_outcome, treatment)
        if mend_amount > 0:
            mend_amount += int(treatment.mend_intensity_multiplier * power_intensity)
    if mend_amount <= 0:
        return 0
    from world.vitals.services import mend_wound  # noqa: PLC0415

    return mend_wound(
        healer_sheet=helper_sheet,
        target_sheet=target_sheet,
        wound=wound,
        amount=mend_amount,
        cap_fraction=mend_cap_fraction,
    )


def _apply_treatment_backlash(
    treatment: TreatmentTemplate,
    helper: "ObjectDB",  # noqa: OBJECTDB_PARAM
) -> int:
    """Apply failure backlash to the helper and return the severity applied (0 if none)."""
    if treatment.backlash_severity_on_failure <= 0:
        return 0
    backlash_target = treatment.backlash_target_condition or treatment.target_condition
    helper_backlash = treatment.backlash_severity_on_failure
    existing = ConditionInstance.objects.filter(
        target=helper,
        condition=backlash_target,
        resolved_at__isnull=True,
    ).first()
    if existing is None:
        apply_condition(
            helper,
            backlash_target,
            severity=helper_backlash,
            source_description="stabilization backlash",
        )
    else:
        advance_condition_severity(existing, helper_backlash)
    return helper_backlash


def _persist_treatment_attempt(  # noqa: PLR0913
    treatment: TreatmentTemplate,
    helper_sheet: "CharacterSheet",
    target_sheet: "CharacterSheet",
    scene: "Scene",
    bond_thread: "Thread | None",
    target_effect: "ConditionInstance | PendingAlteration | None",
    check_outcome: "object",
    severity_reduced: int,
    tiers_reduced: int,
    helper_backlash: int,
    resonance_spent: int,
    anima_spent: int,
    health_mended: int,
    wound: "Wound | None" = None,
) -> TreatmentAttempt:
    """Create the TreatmentAttempt row; the UniqueConstraint is the authoritative dup guard."""
    from django.db import IntegrityError  # noqa: PLC0415
    from django.utils import timezone as tz  # noqa: PLC0415
    from psycopg.errors import UniqueViolation  # noqa: PLC0415

    from world.conditions.exceptions import (  # noqa: PLC0415
        TreatmentAlreadyAttempted,
        WoundAlreadyTended,
    )

    attempt_kwargs: dict[str, Any] = {
        "helper": helper_sheet,
        "target": target_sheet,
        "scene": scene,
        "treatment": treatment,
        "thread_used": bond_thread,
        "outcome": check_outcome,
        "severity_reduced": severity_reduced,
        "tiers_reduced": tiers_reduced,
        "helper_backlash_applied": helper_backlash,
        "resonance_spent": resonance_spent,
        "anima_spent": anima_spent,
        "health_mended": health_mended,
        "created_at": get_ic_now() or tz.now(),
        "once_per_scene_guard": treatment.once_per_scene_per_helper,
        "once_per_wound_guard": treatment.once_per_wound_per_helper,
        "target_wound": wound,
    }
    if target_effect is None:
        pass
    elif treatment.target_kind == TreatmentTargetKind.PENDING_ALTERATION:
        attempt_kwargs["target_pending_alteration"] = target_effect
    elif target_effect.pk is not None:
        # A deleted place condition (the helper made her Fortified) leaves the link empty,
        # as SET_NULL does for every attempt recorded against it earlier.
        attempt_kwargs["target_condition_instance"] = target_effect

    try:
        return TreatmentAttempt.objects.create(**attempt_kwargs)
    except IntegrityError as exc:
        if isinstance(exc.__cause__, UniqueViolation):
            if treatment.once_per_wound_per_helper:
                raise WoundAlreadyTended from exc
            raise TreatmentAlreadyAttempted from exc
        raise


def is_magical_treatment(treatment: TreatmentTemplate, *, technique_driven: bool = False) -> bool:
    """Whether ``treatment`` is magical; otherwise it is mundane first aid (#4450, #4600).

    Magical means a technique drives the treatment, or the template debits resonance or
    anima, or requires a bond: the same costs ``perform_treatment`` charges. The one
    definition both the Magical treatment skills (``_treatment_skill_terms``) and the scene
    ``treat`` path's mend fraction (first aid's own share applies only to a mundane
    treatment) read.
    """
    return (
        technique_driven
        or treatment.resonance_cost > 0
        or treatment.anima_cost > 0
        or treatment.requires_bond
    )


def _treatment_skill_terms(
    treatment: TreatmentTemplate, *, technique_driven: bool
) -> "tuple[ExtraTraitTerm, ...]":
    """The Magical treatment skills for ``treatment``'s roll; empty for mundane first aid.

    Magical is ``is_magical_treatment``.
    """
    if not is_magical_treatment(treatment, technique_driven=technique_driven):
        return ()
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415

    return activity_skill_terms(MagicActivity.MAGICAL_TREATMENT)


@transaction.atomic
def _treatment_bond_bonus(
    treatment: TreatmentTemplate,
    helper_sheet: "CharacterSheet",
    target_sheet: "CharacterSheet",
) -> int:
    """The treatment roll's bonus from the helper's bond with her patient (#5354).

    The one bond measure (``world.relationships.services.bond_depth``) times the treatment's
    ``bonus_per_bond_depth``; 0, with no query, when the treatment sets none.
    """
    if treatment.bonus_per_bond_depth <= 0:
        return 0
    from world.relationships.services import bond_depth  # noqa: PLC0415

    return treatment.bonus_per_bond_depth * bond_depth(helper_sheet, target_sheet)


def perform_treatment(  # noqa: PLR0913
    helper_sheet: "CharacterSheet",
    target_sheet: "CharacterSheet",
    scene: "Scene",
    treatment: TreatmentTemplate,
    target_effect: "ConditionInstance | PendingAlteration | None",
    bond_thread: "Thread | None" = None,
    skip_engagement_gate: bool = False,
    power_intensity: int = 0,
    technique_driven: bool = False,
    mend_cap_fraction: Decimal | None = None,
    treated_with: str = "",
    cast_roll: "CastRoll | None" = None,
    mend_wound_target: "Wound | None" = None,
) -> TreatmentOutcome:
    """Resolve a TreatmentTemplate against an effect instance.

    Full preflight gate suite per spec Scope 6 §5.2:
      1. Type match (TreatmentTargetKind vs instance type)
      2. Parent/primary match (condition ancestry)
      3. Bond gate (thread anchored to target when requires_bond)
      4. Scene gate (active scene + both participants present)
      5. Engagement gate (neither helper nor target engaged) - skipped when
         ``skip_engagement_gate=True`` (magical treatment works in combat; #2668)
      6. Duplicate pre-check (racy; INSERT-time UniqueConstraint is authoritative)
      7. Resonance cost debit

    The anima cost is not a gate. It is charged after the roll
    (``_treatment_charge_anima``), and an overspend goes through Soulfray.

    The PENDING_ALTERATION branch calls reduce_pending_alteration_tier (lazy
    import) to reduce the alteration's tier. The import is lazy so an ImportError
    only fires at runtime if this code path is actually invoked.

    ``power_intensity`` (#3391) is the caster's effective intensity; multiplied by
    ``treatment.mend_intensity_multiplier`` and added to the outcome-tier mend amount
    before ``mend_wound()``'s never-to-full cap is applied. Default 0, combined with
    the field's default 0, is a no-op - the mundane (non-technique) caller
    (``world/scenes/action_services.py``) never passes this, so it always no-ops.

    A treatment is magical (#4450) when a technique drives it (``technique_driven``) or
    the template itself spends resonance or anima or needs a bond; the check then adds the
    skills staff mapped to Magical treatment. A zero-cost, bondless treatment is mundane
    first aid and rolls its own check alone.

    ``mend_cap_fraction`` (#4600) is how far this treatment may heal a wound, as a
    share of the damage the wound did, handed to ``mend_wound()``. A technique cast
    passes its treatment row's authored fraction; the scene ``treat`` path passes
    ``FIRST_AID_MEND_FRACTION`` for a mundane treatment (``is_magical_treatment`` False)
    and nothing for a magical one. ``None`` means the never-to-full ceiling.

    A treatment that moves a place condition (#3771) tells the helper and the patient what
    eased, on every path. ``treated_with`` is the technique name the patient reads; blank
    names the treatment.

    ``cast_roll`` (#5424) is the cast a technique's heal rides. A treatment that authors a
    mend (``treatment_mends``) then makes no roll of its own: the cast roll is the impact
    roll, its outcome decides the severity reduction and a failure, and its grade and roll
    set the amount healed (``healing.heal_amount``). The wound's difficulty, the bond bonus
    and the treatment skills were folded into that roll before it was made
    (``condition_application.heal_roll_inputs``). The scene ``treat`` command passes none and
    keeps its own roll.

    A treatment that mends (``treatment_mends_wounds``) mends one wound (#5436):
    ``mend_wound_target``, which must be the patient's and open, else the newest wound of
    ``target_effect`` when that is a condition (none when no wound carries it), else the
    patient's most healable wound.
    ``target_effect`` is the condition the treatment eases; it is None for a wound with no
    matching condition, and the type and parent gates and the severity easing are then
    skipped. The attempt records the wound, and a healer tends a wound once.
    """
    helper = helper_sheet.character
    target = target_sheet.character
    cast_roll = cast_roll if treatment_mends(treatment) else None
    wound = _wound_to_mend(treatment, target_sheet, target_effect, mend_wound_target)

    _treatment_pair_gates(
        _build_treatment_context(
            helper_sheet,
            target_sheet,
            scene,
            bond_thread,
            skip_engagement_gate=skip_engagement_gate,
        ),
        treatment,
        target_effect,
        wound,
        wound_named=mend_wound_target is not None,
    )

    resonance_spent = _treatment_debit_resonance(treatment, helper_sheet, bond_thread)

    # ------------------------------------------------------------------
    # Execute: perform check
    # ------------------------------------------------------------------
    check_result = (
        cast_roll.result
        if cast_roll is not None
        else perform_check_with_modifiers(
            helper,
            check_type=treatment.check_type,
            target_difficulty=_treatment_difficulty(treatment, target, target_effect),
            extra_modifiers=_treatment_bond_bonus(treatment, helper_sheet, target_sheet),
            extra_traits=_treatment_skill_terms(treatment, technique_driven=technique_driven),
        )
    )

    # ------------------------------------------------------------------
    # Map outcome → reduction (Correction #2: use success_level, not .name)
    # ------------------------------------------------------------------
    reduction = _map_outcome_to_reduction(check_result.outcome, treatment)
    is_failure = _is_failure_outcome(check_result.outcome)

    # ------------------------------------------------------------------
    # Apply reduction
    # ------------------------------------------------------------------
    severity_reduced = 0
    tiers_reduced = 0
    target_resolved = False
    if not is_failure and reduction > 0 and target_effect is not None:
        severity_reduced, tiers_reduced, target_resolved = _apply_treatment_reduction(
            treatment, target_effect, reduction
        )

    # ------------------------------------------------------------------
    # Bounded HP mend (#2644) - independent of severity reduction above
    # ------------------------------------------------------------------
    health_mended = 0
    if not is_failure:
        health_mended = _mend_treatment_target(
            treatment,
            helper_sheet,
            target_sheet,
            wound,
            check_result.outcome,
            power_intensity,
            mend_cap_fraction,
            cast_roll,
        )

    # ------------------------------------------------------------------
    # Failure backlash
    # ------------------------------------------------------------------
    helper_backlash = 0
    if is_failure:
        helper_backlash = _apply_treatment_backlash(treatment, helper)

    # ------------------------------------------------------------------
    # Persist attempt; authoritative duplicate check via UniqueConstraint
    # ------------------------------------------------------------------
    attempt = _persist_treatment_attempt(
        treatment,
        helper_sheet,
        target_sheet,
        scene,
        bond_thread,
        target_effect,
        check_result.outcome,
        severity_reduced,
        tiers_reduced,
        helper_backlash,
        resonance_spent,
        treatment.anima_cost,
        health_mended,
        wound,
    )
    # Charged once the attempt stands, so the Soulfray it brings never weighs on its own roll.
    _treatment_charge_anima(treatment, helper)
    if severity_reduced and target_effect is not None:
        _tell_place_treatment(
            helper_sheet,
            target_sheet,
            target_effect,
            resolved=target_resolved,
            treated_with=treated_with or treatment.name,
        )

    return TreatmentOutcome(
        attempt=attempt,
        outcome=check_result.outcome,
        effect_applied=(severity_reduced + tiers_reduced + health_mended) > 0,
        severity_reduced=severity_reduced,
        tiers_reduced=tiers_reduced,
        helper_backlash_applied=helper_backlash,
        target_resolved=target_resolved,
        health_mended=health_mended,
        failed=is_failure,
    )


# =============================================================================
# Poison content seed (#1050)
# =============================================================================


def _ensure_poison_category() -> ConditionCategory:
    """Idempotently seed the Poison ConditionCategory.

    ConditionTemplate.category is a non-null PROTECT FK, so the poison templates
    need a stable category row to point at.
    """
    obj, _ = ConditionCategory.objects.get_or_create(
        name=POISON_CATEGORY_NAME,
        defaults={
            "description": "Toxins and venoms that linger and harm over time.",
        },
    )
    return obj


def _ensure_poison_damage_type() -> DamageType:
    """Idempotently seed the engine-required Poison DamageType.

    Leaves the consequence pools null so the config-default fallback applies.
    """
    obj, _ = DamageType.objects.get_or_create(
        name=POISON_DAMAGE_TYPE_NAME,
        defaults={"description": "Toxin damage that lingers as a poisoning condition."},
    )
    return obj


def ensure_poison_content() -> None:
    """Idempotently seed poison content (#1050).

    Seeds the Poison DamageType, the staged acute Poisoned ConditionTemplate
    (an acute DoT row plus two severity-ramping progression stages), and the
    Slow Poison long-term variant (a single long-term DoT row advanced by the
    daily chronic tick rather than the acute round tick). Safe to call
    repeatedly — every write goes through get_or_create.
    """
    category = _ensure_poison_category()
    dtype = _ensure_poison_damage_type()

    poisoned, _ = ConditionTemplate.objects.get_or_create(
        name=POISONED_CONDITION_NAME,
        defaults={
            "category": category,
            "description": (
                "A virulent toxin courses through the body, worsening with each round."
            ),
            "max_stacks": 5,
            "stack_behavior": StackBehavior.INTENSITY,
            "default_duration_type": DurationType.ROUNDS,
            "default_duration_value": 5,
        },
    )
    ConditionDamageOverTime.objects.get_or_create(
        condition=poisoned,
        damage_type=dtype,
        defaults={
            "base_damage": 4,
            "scales_with_severity": True,
            "scales_with_stacks": True,
            "tick_timing": DamageTickTiming.END_OF_ROUND,
            "is_long_term": False,
        },
    )
    ConditionStage.objects.get_or_create(
        condition=poisoned,
        stage_order=1,
        defaults={
            "name": "Queasy",
            "description": "The first churning of the toxin; mild but mounting.",
            "rounds_to_next": 2,
            "severity_multiplier": Decimal("1.00"),
        },
    )
    ConditionStage.objects.get_or_create(
        condition=poisoned,
        stage_order=2,
        defaults={
            "name": "Wracked",
            "description": "The poison takes full hold, racking the body with pain.",
            "rounds_to_next": None,
            "severity_multiplier": Decimal("2.00"),
        },
    )

    slow, _ = ConditionTemplate.objects.get_or_create(
        name=SLOW_POISON_CONDITION_NAME,
        defaults={
            "category": category,
            "description": ("A slow-acting toxin that gnaws at the body over days until cured."),
            "default_duration_type": DurationType.UNTIL_CURED,
        },
    )
    ConditionDamageOverTime.objects.get_or_create(
        condition=slow,
        damage_type=dtype,
        defaults={
            "base_damage": 2,
            "scales_with_severity": False,
            "scales_with_stacks": False,
            "tick_timing": DamageTickTiming.END_OF_ROUND,
            "is_long_term": True,
        },
    )


def ensure_conditions_content() -> None:
    """Idempotently seed all core conditions content.

    Aggregates the existing poison seed with the charm/calm seed so callers have
    a single entry point for the condition content required by multiple systems.
    """
    from world.conditions.berserk_content import ensure_berserk_content  # noqa: PLC0415
    from world.conditions.capability_content import (  # noqa: PLC0415
        ensure_at_will_shifting_capability,
    )
    from world.conditions.charm_content import ensure_charm_content  # noqa: PLC0415
    from world.conditions.gm_edge_content import ensure_gm_edge_content  # noqa: PLC0415
    from world.conditions.intoxication_content import (  # noqa: PLC0415
        ensure_intoxication_content,
    )

    ensure_poison_content()
    ensure_charm_content()
    ensure_berserk_content()
    ensure_intoxication_content()
    ensure_at_will_shifting_capability()
    ensure_gm_edge_content()
