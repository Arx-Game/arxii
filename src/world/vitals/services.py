"""Vitals service layer: life state, survival checks, dying, waking and recovery.

A character is hurt through ``world.vitals.harm.services.deal_harm`` (#5691), which rolls the
wound, the death check and the knockout with the difficulties and pools here.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import logging
import math
from typing import TYPE_CHECKING, Literal, cast

from django.core.exceptions import ObjectDoesNotExist
from django.db import DatabaseError, transaction
from django.utils import timezone

from core.table_cache import cached_table_rows
from world.checks.models import CheckCategory, CheckType
from world.checks.services import (
    collect_check_modifiers,
    difficulty_points,
    difficulty_step_points,
    perform_check,
    perform_check_with_modifiers,
)
from world.conditions.services import (
    last_for_rounds,
    last_for_seconds,
    spend_contributing_conditions,
)
from world.scenes.level_services import level_for_character_scene
from world.vitals.constants import (
    CHARACTER_HEALTH_COLUMN,
    DEATH_CHECK_NAME,
    DEATH_HEALTH_THRESHOLD,
    DERIVED_STATUS_ALIVE,
    DERIVED_STATUS_DEAD,
    DERIVED_STATUS_DYING,
    DERIVED_STATUS_INCAPACITATED,
    DERIVED_STATUS_UNKNOWN,
    ENDURANCE_CHECK_NAME,
    KNOCKOUT_HEALTH_THRESHOLD,
    MEDICINE_CHECK_NAME,
    NEVER_TO_FULL_FRACTION,
    PERMANENT_WOUND_THRESHOLD,
    SURVIVABILITY_CHECK_CATEGORY,
    CharacterLifeState,
)
from world.vitals.exceptions import DeathCheckNotAuthored
from world.vitals.health import move_health
from world.vitals.types import WakeResult

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from datetime import datetime

    from evennia.objects.models import ObjectDB

    from actions.models.consequence_pools import ConsequencePool
    from actions.round_context import RoundContext
    from world.battles.models import Battle
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType as CheckTypeHint
    from world.checks.types import CheckResult, PendingResolution
    from world.combat.models import CombatEncounter, CombatOpponent
    from world.conditions.models import (
        ConditionInstance,
        ConditionStage,
        DamageType,
    )
    from world.conditions.types import RoundTickResult
    from world.scenes.models import Interaction, Scene
    from world.vitals.models import VitalsConsequenceConfig, Wound

logger = logging.getLogger(__name__)

ROUND_TICK_START = "start"
ROUND_TICK_END = "end"


def is_dead(character_sheet: CharacterSheet | None) -> bool:
    """Return True if the character's mortality marker is DEAD.

    Accepts the Optional sheet so callers can pass `character.sheet_data`
    directly without a None guard — a missing sheet (e.g., NPCs not yet set up
    with health tracking) is treated as not-dead.
    """
    if character_sheet is None:
        return False
    try:
        return character_sheet.vitals.life_state == CharacterLifeState.DEAD
    except (AttributeError, ObjectDoesNotExist):
        return False


def is_alive(character_sheet: CharacterSheet | None) -> bool:
    """Return True if the character is not dead.

    Convenience inverse of is_dead. A character with no vitals row is
    considered alive (same defensive assumption as is_dead returning False).
    """
    return not is_dead(character_sheet)


def can_act(character_sheet: CharacterSheet | None) -> bool:
    """Coarse 'can engage at all' gate: not dead AND has awareness.

    Per-technique requirements are checked separately by technique_performable;
    this is the cheap round-participation precondition. Degrades gracefully if
    the awareness capability is not seeded (returns True rather than blocking).

    A dying-but-conscious character keeps awareness → can_act True. An
    Unconscious character has awareness 0 → can_act False.
    """
    from world.conditions.constants import (  # noqa: PLC0415
        FoundationalCapability,
    )
    from world.conditions.models import (  # noqa: PLC0415
        CapabilityType,
    )
    from world.conditions.services import (  # noqa: PLC0415
        get_effective_capability_value,
    )

    if is_dead(character_sheet):
        return False
    if character_sheet is None:
        return True
    # The natural-key index serves a repeat lookup from memory; a save of the row evicts it.
    try:
        awareness = cast(
            "CapabilityType",
            CapabilityType.objects.get_by_natural_key(FoundationalCapability.AWARENESS),
        )
    except CapabilityType.DoesNotExist:
        return True
    return get_effective_capability_value(character_sheet, awareness) > 0


def conscious_bystander_present(
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM
    *,
    subject_id: int,
    exclude_ids: frozenset[int] = frozenset(),
) -> bool:
    """True if anyone but ``subject_id`` present in ``room`` is conscious (can_act).

    The shared core of the three "is a conscious bystander present" checks (#1813):
    ``world.areas.positioning.plummet._potential_catcher_present``,
    ``world.vitals.peril_resolution.potential_rescuer_present``, and
    ``world.scenes.sudden_harm._potential_interposer_present``. Each of those stays a
    thin wrapper with its own docstring/signature/parameter name — only their internal
    loop delegates here.

    ``exclude_ids`` additionally omits any character ids the caller wants excluded
    (e.g. a departing mover, or a peril's hostile source) beyond ``subject_id`` —
    resolving which ids to exclude stays with the caller; this function only walks
    the room and checks ``can_act``.
    """
    if room is None:
        return False
    for obj in room.contents:
        if obj.id == subject_id or obj.id in exclude_ids:
            continue
        try:
            sheet = obj.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            continue
        if can_act(sheet):
            return True
    return False


def derive_character_status(character_sheet: CharacterSheet | None) -> str:
    """Derive a coarse, read-only life-status string for the wire/API.

    This replaces the removed persisted CharacterVitals.status field. It is
    computed at read time from the mortality marker, active conditions, and
    agency — there is no stored status. The richer frontend status surface is
    tracked by #521/#522.

    Precedence: dead > dying (active Bleeding-Out condition) > incapacitated
    (cannot act) > alive.
    """
    from world.conditions.models import (  # noqa: PLC0415
        ConditionInstance,
    )
    from world.vitals.peril_designations import bleed_out_condition_id  # noqa: PLC0415

    if is_dead(character_sheet):
        return DERIVED_STATUS_DEAD
    if character_sheet is None:
        return DERIVED_STATUS_ALIVE
    bleed_out_id = bleed_out_condition_id()
    dying = (
        bleed_out_id is not None
        and ConditionInstance.objects.filter(
            target=character_sheet.character,
            condition_id=bleed_out_id,
            resolved_at__isnull=True,
        ).exists()
    )
    if dying:
        return DERIVED_STATUS_DYING
    if not can_act(character_sheet):
        return DERIVED_STATUS_INCAPACITATED
    return DERIVED_STATUS_ALIVE


#: The key a page read sets in its serializer context once it has logged a missing row.
MISSING_ROW_LOGGED_KEY = "missing_row_logged"


def derive_status_for_a_page(
    character_sheet: CharacterSheet | None,
    *,
    source: str,
    context: dict | None = None,
) -> str:
    """``derive_character_status`` for a page read, which never fails on a missing level row.

    Awareness is a level read on the check ladder, so a ladder with no row for it raises
    ``ModifierConfigError``. A page is not an action: the missing row is logged (once per
    ``context``, when one is given) and the status is ``DERIVED_STATUS_UNKNOWN``, never a
    guess at alive or incapacitated (#5350). The rest of the page is answered as usual.
    """
    from world.checks.exceptions import ModifierConfigError, log_missing_row  # noqa: PLC0415

    try:
        return derive_character_status(character_sheet)
    except ModifierConfigError:
        if context is None or not context.get(MISSING_ROW_LOGGED_KEY):
            log_missing_row(source, character_sheet)
            if context is not None:
                context[MISSING_ROW_LOGGED_KEY] = True
        return DERIVED_STATUS_UNKNOWN


def _reaches_knockout(health_pct: float) -> bool:
    return health_pct <= KNOCKOUT_HEALTH_THRESHOLD


def _reaches_death(health_pct: float) -> bool:
    return health_pct <= DEATH_HEALTH_THRESHOLD


def _reaches_wound(damage: int, max_health: int) -> bool:
    return max_health > 0 and damage / max_health >= PERMANENT_WOUND_THRESHOLD


def _percentage_points(share: float) -> int:
    """The whole percentage points in ``share``, 0.57 being 57.

    A share is a float, so 0.57 less 0.5 comes out a hair under 0.07. Dropping the fraction of
    that alone would lose the last point (#5676); the rounding first puts it back.
    """
    return int(round(share * 100, 6))


def calculate_knockout_difficulty(*, selected: bool = False, health_pct: float, level: int) -> int:
    """Scale knockout check difficulty by how far below 20% health.

    ``level`` is the scene's level (#5405). The check starts the config's number of
    levels above it and scales from there; both numbers are read from the
    VitalsConsequenceConfig singleton so they can be tuned without a code deploy.

    Returns 0 if above threshold (no check needed).
    """
    if not selected and not _reaches_knockout(health_pct):
        return 0
    cfg = get_vitals_consequence_config()
    anchor = level + cfg.knockout_base_difficulty_level
    pct_below = _percentage_points(KNOCKOUT_HEALTH_THRESHOLD - health_pct)
    return difficulty_points(anchor) + difficulty_step_points(
        pct_below * cfg.knockout_scaling_per_percent_tenths, anchor
    )


def death_check_level(character_sheet: CharacterSheet, difficulty_level: int | None) -> int:
    """The level a death check meets: ``difficulty_level``, else the vitals base (#5424, #5405).

    The vitals base is ``death_base_difficulty_level`` levels above the level of the scene the
    character is in (``level_for_character_scene``).
    """
    if difficulty_level is not None:
        return difficulty_level
    cfg = get_vitals_consequence_config()
    return level_for_character_scene(character_sheet.character) + cfg.death_base_difficulty_level


def death_difficulty_points(level: int, *, health_pct: float | None = None) -> int:
    """The points a death check at ``level`` rolls against (#5424).

    A ``health_pct`` below zero adds the depth scaling from ``VitalsConsequenceConfig``, stepped
    at the level the check sits on; ``None`` adds none, which is how a death check with no
    health loss behind it (a Soulfray outcome) reads.
    """
    cfg = get_vitals_consequence_config()
    points = difficulty_points(level)
    if health_pct is not None and health_pct <= DEATH_HEALTH_THRESHOLD:
        pct_below = _percentage_points(abs(health_pct))
        points += difficulty_step_points(pct_below * cfg.death_scaling_per_percent_tenths, level)
    return points


def calculate_death_difficulty(*, selected: bool = False, health_pct: float, level: int) -> int:
    """Scale death check difficulty by depth of negative health.

    ``level`` is the scene's level (#5405). The check starts the config's number of
    levels above it and scales from there; both numbers are read from the
    VitalsConsequenceConfig singleton so they can be tuned without a code deploy.

    Returns 0 if above zero (no check needed).
    """
    if not selected and not _reaches_death(health_pct):
        return 0
    cfg = get_vitals_consequence_config()
    return death_difficulty_points(level + cfg.death_base_difficulty_level, health_pct=health_pct)


def roll_death_check(
    character_sheet: CharacterSheet,
    *,
    difficulty_level: int | None,
    health_pct: float | None = None,
    extra_modifiers: int = 0,
) -> CheckResult:
    """Roll the one death check every outcome that can lose a character goes through (#5424).

    Combat's death tier and a Soulfray outcome that can lose the character both call this and
    nothing else rolls the death check. ``difficulty_level`` is the level the check meets, and
    ``None`` means the vitals base above the scene's level (``death_check_level``);
    ``health_pct`` adds the depth scaling a lethal hit carries (see
    ``death_difficulty_points``). The roller's modifiers are gathered here, the
    conditions that counted are spent, and the gathered breakdown rides on the result.
    ``extra_modifiers`` carries what the caller adds on top (thread saves, fatigue).

    Raises ``DeathCheckNotAuthored`` when the Mortal Resolve check type is not authored.
    """
    check_type = _ensure_death_check_type()
    if check_type is None:
        raise DeathCheckNotAuthored
    breakdown = collect_check_modifiers(character_sheet, check_type)
    result = perform_check(
        character_sheet.character,
        check_type,
        death_difficulty_points(
            death_check_level(character_sheet, difficulty_level), health_pct=health_pct
        ),
        extra_modifiers + breakdown.extra_modifiers_total,
    )
    spend_contributing_conditions(breakdown)
    return result.with_breakdown(breakdown)


def resolve_loss_check(
    character_sheet: CharacterSheet,
    *,
    difficulty_level: int | None,
    failure_pool: ConsequencePool | None,
) -> bool:
    """Resolve an outcome that can lose the character through the death check (#5424).

    Rolls ``roll_death_check`` at ``difficulty_level`` with the character's thread death
    saves, then draws from ``failure_pool`` with that roll: a coma she can be roused from at
    one level, death at a worse one, and nothing at a passing one. A drawn row that can lose
    the character is a certain death, applied or deferred by ``defer_or_apply_certain_death``.
    With no pool, a roll below zero is the loss. Returns True when the character was lost.
    A death check that is not authored skips the outcome, as combat's death tier does.
    """
    from world.magic.services import survivability_save_baselines  # noqa: PLC0415

    try:
        check_result = roll_death_check(
            character_sheet,
            difficulty_level=difficulty_level,
            extra_modifiers=survivability_save_baselines(character_sheet.character).death,
        )
    except DeathCheckNotAuthored:
        return False
    if failure_pool is None:
        lost = check_result.success_level < 0
    else:
        pending = resolve_vitals_consequence(
            character_sheet,
            check_result.check_type,
            0,
            failure_pool,
            rolled=check_result,
        )
        lost = bool(pending.selected_consequence.character_loss)
    if lost:
        defer_or_apply_certain_death(character_sheet)
    return lost


def calculate_wound_difficulty(
    *, selected: bool = False, damage: int, max_health: int, level: int
) -> int:
    """Scale wound check difficulty by how far damage exceeds 50% threshold.

    ``level`` is the scene's level (#5405). The check starts the config's number of
    levels above it and scales from there; both numbers are read from the
    VitalsConsequenceConfig singleton so they can be tuned without a code deploy.

    Returns 0 if below threshold (no check needed).
    """
    if not selected and not _reaches_wound(damage, max_health):
        return 0
    damage_pct = damage / max_health
    cfg = get_vitals_consequence_config()
    anchor = level + cfg.wound_base_difficulty_level
    pct_over = _percentage_points(damage_pct - PERMANENT_WOUND_THRESHOLD)
    return difficulty_points(anchor) + difficulty_step_points(
        pct_over * cfg.wound_scaling_per_percent_tenths, anchor
    )


def _ensure_survival_category() -> CheckCategory | None:
    """Look up (or sample) the Survival CheckCategory — content-repo-owned (#2698)."""
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    return authored_or_sample(
        CheckCategory,
        {"description": "Survivability resistance checks", "display_order": 98},
        name=SURVIVABILITY_CHECK_CATEGORY,
    )


def _ensure_endurance_check_type() -> CheckType | None:
    """Look up (or sample) the Endurance CheckType, its stamina trait (#1706).

    Used for both knockout and permanent wound resistance checks. The single
    stamina stat leg is the tenet-permitted resist composition; staff may add
    further trait rows via admin. ``checks.CheckCategory``/``CheckType``/
    ``CheckTypeTrait`` and ``traits.Trait`` are content-repo-owned (#2698) —
    looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is on.
    Returns ``None`` when the category or the check type itself isn't authored
    — callers must degrade gracefully (a missing check skips that tier, like a
    missing pool already does).
    """
    from decimal import Decimal  # noqa: PLC0415

    from world.checks.models import CheckTypeTrait  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415
    from world.traits.models import Trait, TraitCategory, TraitType  # noqa: PLC0415

    category = _ensure_survival_category()
    if category is None:
        return None
    check = authored_or_sample(
        CheckType,
        {"category": category, "description": "Resist knockout and permanent wounds."},
        name=ENDURANCE_CHECK_NAME,
    )
    if check is None:
        return None
    stamina = authored_or_sample(
        Trait,
        {"trait_type": TraitType.STAT, "category": TraitCategory.PHYSICAL, "is_public": True},
        name="stamina",
    )
    if stamina is not None:
        authored_or_sample(
            CheckTypeTrait, {"weight": Decimal("1.00")}, check_type=check, trait=stamina
        )
    return check


def _ensure_medicine_check_type() -> CheckType | None:
    """Look up (or sample) the Medicine CheckType + composition (#2748).

    Composed as ``intellect`` stat + ``Medicine`` skill (stat + skill tenet).

    Used for wound treatment checks (``TreatmentTemplate.check_type``).
    ``checks.CheckCategory``/``CheckType``/``CheckTypeTrait``, ``traits.Trait``,
    and ``skills.Skill`` are content-repo-owned (#2698) — looked up rather than
    invented unless ``SEED_SAMPLE_CONTENT`` is on. Returns ``None`` when the
    category or the check type itself isn't authored.
    """
    from decimal import Decimal  # noqa: PLC0415

    from world.checks.models import CheckTypeTrait  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415
    from world.traits.models import Trait, TraitCategory, TraitType  # noqa: PLC0415

    category = _ensure_survival_category()
    if category is None:
        return None
    check = authored_or_sample(
        CheckType,
        {
            "category": category,
            "description": "Diagnosing and treating wounds, ailments, and poisons.",
        },
        name=MEDICINE_CHECK_NAME,
    )
    if check is None:
        return None
    intellect = authored_or_sample(
        Trait,
        {"trait_type": TraitType.STAT, "category": TraitCategory.MENTAL, "is_public": True},
        name="intellect",
    )
    if intellect is not None:
        authored_or_sample(
            CheckTypeTrait, {"weight": Decimal("1.00")}, check_type=check, trait=intellect
        )
    medicine = authored_or_sample(
        Trait,
        {"trait_type": TraitType.SKILL, "category": TraitCategory.GENERAL, "is_public": True},
        name="Medicine",
    )
    if medicine is not None:
        authored_or_sample(
            CheckTypeTrait, {"weight": Decimal("1.00")}, check_type=check, trait=medicine
        )
    return check


def _ensure_death_check_type() -> CheckType | None:
    """Look up (or sample) the Mortal Resolve CheckType, its willpower trait (#1706).

    Used for death resistance when a character is brought below zero health.
    The single willpower stat leg is the tenet-permitted resist composition.
    ``checks.CheckCategory``/``CheckType``/``CheckTypeTrait`` and
    ``traits.Trait`` are content-repo-owned (#2698) — looked up rather than
    invented unless ``SEED_SAMPLE_CONTENT`` is on. Returns ``None`` when the
    category or the check type itself isn't authored.
    """
    from decimal import Decimal  # noqa: PLC0415

    from world.checks.models import CheckTypeTrait  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415
    from world.traits.models import Trait, TraitCategory, TraitType  # noqa: PLC0415

    category = _ensure_survival_category()
    if category is None:
        return None
    check = authored_or_sample(
        CheckType,
        {"category": category, "description": "Resist death when brought below zero health."},
        name=DEATH_CHECK_NAME,
    )
    if check is None:
        return None
    willpower = authored_or_sample(
        Trait,
        {"trait_type": TraitType.STAT, "category": TraitCategory.META, "is_public": True},
        name="willpower",
    )
    if willpower is not None:
        authored_or_sample(
            CheckTypeTrait, {"weight": Decimal("1.00")}, check_type=check, trait=willpower
        )
    return check


@transaction.atomic
def mend_wound(
    healer_sheet: CharacterSheet,  # noqa: ARG001 - signature parity, see docstring
    target_sheet: CharacterSheet,
    wound: Wound,
    amount: int,
    cap_fraction: Decimal | None = None,
) -> int:
    """Raise a wounded target's health by mending one wound, double-bounded (#2644).

    ``healer_sheet`` is accepted but unused inside this function: kept for
    call-site parity with ``perform_treatment`` (helper, target, effect,
    amount) and reserved for future healer-side provenance/logging on this
    seam; it plays no role in either bound described below.

    Two independent bounds compose to guarantee the party is always net-weaker
    for having fought (ADR-0156):

    - **Bound 1 (one layer up, in ``perform_treatment``):** each healer gets
      exactly one tending per wound, ever (an incompetent healer cannot burn
      the wound's only chance for everyone else). It is enforced by
      ``TreatmentAttempt``'s partial UniqueConstraint on
      ``(helper, target_wound)`` (or ``(helper, target_condition_instance)`` when no wound is
      named) where the template sets
      ``once_per_wound_per_helper``, not by this function.
    - **Bound 2 (here): the mend fraction.** This mend may raise the total ever
      mended on *this* wound, across every healer who has ever tended it, to at
      most ``cap_fraction x wound.damage_taken`` (#4600). The fraction
      is the mend's own: a healing technique authors it on its treatment row,
      and a mundane treatment (first aid) through the scene ``treat`` path
      passes ``FIRST_AID_MEND_FRACTION``. ``None`` means the ceiling, and a
      fraction above ``NEVER_TO_FULL_FRACTION`` is held to it, so no wound ever
      heals to full. Because each mend reads the running total, the total never
      passes the highest fraction any mend on the wound used: a low mend after
      a high one finds no room. Nothing new is stored. The remainder is
      permanent attrition, by design.
    - **The healing clock (#4810, #5436):** the fraction also loses
      ``MovementConfig.wound_cap_shrink_per_round`` percent for each round since the end
      of the round after the wound landed, read from the wound's own fight and held at
      that fight's last round once it is over (``world.vitals.wounds.wound_share``). A
      wound that did not land in a fight never shrinks.

    Also clamps to ``target_sheet.vitals.max_health``. Mends
    ``min(amount, remaining_fraction_cap, room_to_max_health)``: 0 is a legal,
    non-error result (a wound already at its cap, or a target already at full
    health), never an exception.

    Raises:
        NotAWoundError: ``wound`` belongs to a different character than ``target_sheet``.
    """
    from world.vitals.exceptions import NotAWoundError  # noqa: PLC0415
    from world.vitals.wounds import wound_share  # noqa: PLC0415

    if wound.character_sheet_id != target_sheet.pk:
        raise NotAWoundError

    fraction = NEVER_TO_FULL_FRACTION if cap_fraction is None else cap_fraction
    fraction = min(fraction, wound_share(wound))
    cap_total = int(fraction * wound.damage_taken)
    remaining_cap = max(0, cap_total - wound.health_mended_total)
    if remaining_cap <= 0 or amount <= 0:
        return 0

    vitals = target_sheet.vitals
    room_to_max = max(0, vitals.max_health - vitals.health)
    mended = min(amount, remaining_cap, room_to_max)
    if mended <= 0:
        return 0

    mended = move_health(vitals, "heal", mended)
    wound.health_mended_total += mended
    wound.save(update_fields=["health_mended_total"])
    return mended


def _is_terminal_stage(instance: ConditionInstance) -> bool:
    """Return True when instance.current_stage is the last stage for its condition.

    A stage is terminal when no stage with a higher stage_order exists for the
    same ConditionTemplate.
    """
    from world.conditions.models import ConditionStage  # noqa: PLC0415

    if instance.current_stage is None:
        return False
    return not ConditionStage.objects.filter(
        condition=instance.condition,
        stage_order__gt=instance.current_stage.stage_order,
    ).exists()


def defer_or_apply_certain_death(character_sheet: CharacterSheet) -> bool:
    """Soulfray made this death certain (#4098 decision 9). True when deferred.

    Story protection (``is_death_prevented_by_story``) is checked FIRST (#4098 fix
    round 3): a protected character gets neither ``death_certain_pending`` set nor
    the deferred-death line sent — protection means this death never happens at all,
    not merely "wait and ask again later." Only once that's clear does an active
    ``death_deferred`` condition (Audere, Audere Majora) defer the death to the
    encounter's end: the character keeps acting, ``death_certain_pending`` is set
    and the authored ``AudereThreshold.deferred_death_text`` is sent to them.
    Otherwise the death applies now through ``_mark_dead``, the single death writer.

    Story protection is checked directly via ``is_death_prevented_by_story``, not
    ``death_is_permitted`` (``world.vitals.peril_resolution``): that function refuses a
    deferred death, which here is set as pending instead, and a death with no attacker
    while the player is away, and a Soulfray death comes of the player's own casting.
    ``is_death_prevented_by_story`` already defines ``attacker=None`` semantics for
    exactly this shape (a story-critical character is protected from a sourceless
    death too). The check is repeated at resolution (``apply_pending_certain_death``)
    rather than trusted from this call, because protection can be granted or lifted
    mid-encounter.
    """
    from world.conditions.services import has_death_deferred  # noqa: PLC0415
    from world.magic.audere import AudereThreshold  # noqa: PLC0415
    from world.stories.npc_protection import is_death_prevented_by_story  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    vitals, _created = CharacterVitals.objects.get_or_create(character_sheet=character_sheet)
    if vitals.life_state == CharacterLifeState.DEAD:
        return False
    if is_death_prevented_by_story(character_sheet, None):
        if vitals.death_certain_pending:
            vitals.death_certain_pending = False
            vitals.save(update_fields=["death_certain_pending"])
        return False
    character = character_sheet.character
    if has_death_deferred(character):
        if not vitals.death_certain_pending:
            vitals.death_certain_pending = True
            vitals.save(update_fields=["death_certain_pending"])
            threshold = AudereThreshold.objects.cached_singleton()
            if threshold is not None and threshold.deferred_death_text.strip():
                character.msg(threshold.deferred_death_text)
        return True
    move_health(vitals, "terminal")
    _mark_dead(character_sheet)
    return False


def apply_pending_certain_death(character_sheet: CharacterSheet) -> bool:
    """Apply a deferred certain death once nothing defers it any more (#4098). True = died.

    Called from the condition-expiry seam (``_resolve_deferred_death_on_expiry``) when
    the LAST ``death_deferred`` condition on the character ends, so a death made certain
    during Audere Majora while plain Audere also holds waits for whichever expires last.
    Also the encounter-cleanup backstop (``cleanup_completed_encounter``) for the case
    where the deferring condition left the character without that seam ever running.

    Honors story protection the same way the immediate-death branch of
    ``defer_or_apply_certain_death`` does — see that docstring for why
    ``is_death_prevented_by_story`` is called directly rather than
    ``death_is_permitted``. Clears ``death_certain_pending`` either way (the pending
    flag answers "is a death still owed," not "was one actually applied"), so a
    protected character doesn't stay permanently armed to die on the next unrelated
    condition expiry.

    Returns False whenever nothing new happened: no pending death, already dead, or
    story protection held — never True unless this call is what actually killed the
    character.
    """
    from world.conditions.services import has_death_deferred  # noqa: PLC0415
    from world.stories.npc_protection import is_death_prevented_by_story  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    vitals = CharacterVitals.objects.filter(character_sheet=character_sheet).first()
    if vitals is None or not vitals.death_certain_pending:
        return False
    if has_death_deferred(character_sheet.character):
        return False
    vitals.death_certain_pending = False
    if vitals.life_state == CharacterLifeState.DEAD or is_death_prevented_by_story(
        character_sheet, None
    ):
        vitals.save(update_fields=["death_certain_pending"])
        return False
    move_health(vitals, "terminal")
    vitals.save(update_fields=["death_certain_pending"])
    _mark_dead(character_sheet)
    return True


def clear_pending_certain_death(character_sheet: CharacterSheet) -> bool:
    """Cancel a pending certain death without applying it (#4098 owner ruling).

    Called when an encounter ends ABANDONED (a GM closing a broken fight) — the
    encounter that made the death certain never reached a real conclusion, so
    nobody dies from it. Unlike ``apply_pending_certain_death``, this never kills;
    it only clears the flag. ``cleanup_completed_encounter`` must call this BEFORE
    removing the Audere/Audere Majora condition for an abandoned encounter's
    participants — ending Audere removes the condition through
    ``world.conditions.services.remove_condition``, which reaches
    ``_resolve_deferred_death_on_expiry`` and applies the death the instant the
    last deferring condition is gone, before this function's own caller ever runs.

    Returns True iff a pending death was actually cleared.
    """
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    vitals = CharacterVitals.objects.filter(character_sheet=character_sheet).first()
    if vitals is None or not vitals.death_certain_pending:
        return False
    vitals.death_certain_pending = False
    vitals.save(update_fields=["death_certain_pending"])
    return True


def mark_fed_to_death(victim_sheet: CharacterSheet) -> bool:
    """Kill an NPC drained past empty by feeding (#2853). Returns True on death.

    The narrow public seam for the appetite arc's gorge-kill: guards that the
    victim is genuinely an NPC (a story NPC on the NPC shelf even while a GM or
    Guide plays it, #4418 ADR-4418; otherwise no active RosterTenure -- not just "no live
    account": Evennia clears ``db_account`` the instant an OFFLINE PC
    disconnects, #4091 task 12 fix round 3) and not already dead, ensures
    a vitals row exists (instantiated NPCs are provisioned lazily), zeroes
    health, then routes through the same ``_mark_dead`` finalization aging
    deaths use — estate settlement, kinship flags, lifecycle propagation. Story
    protection is the caller's gate (``is_death_prevented_by_story``); PC
    victims (online or offline) are refused here as a second line of defense.
    """
    character = victim_sheet.character
    if character is None:
        return False
    from world.roster.services.activity import is_player_character  # noqa: PLC0415

    if is_player_character(victim_sheet):
        return False
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    vitals, _created = CharacterVitals.objects.get_or_create(character_sheet=victim_sheet)
    if vitals.life_state == CharacterLifeState.DEAD:
        return False
    move_health(vitals, "terminal")
    _mark_dead(victim_sheet)
    return True


def mark_executed(character_sheet: CharacterSheet) -> bool:
    """Kill a character a justice sentence executed. Returns True on death.

    The public seam for judicial execution (``world.justice.sentences``): the
    lethal wall is the caller's gate (``terminal_kind_for``), so unlike
    ``mark_fed_to_death`` this does not refuse a player character. Ensures a
    vitals row exists (instantiated NPCs are provisioned lazily), zeroes
    health, then routes through ``_mark_dead`` so the sheet's lifecycle state,
    the condolence, estate settlement and kinship flags all run once. Returns
    False when the character is already dead.
    """
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    vitals, _created = CharacterVitals.objects.get_or_create(character_sheet=character_sheet)
    if vitals.life_state == CharacterLifeState.DEAD:
        return False
    move_health(vitals, "terminal")
    _mark_dead(character_sheet)
    return True


def _mark_dead(character_sheet: CharacterSheet) -> None:
    """Stamp life_state=DEAD and died_at on the character's vitals row.

    No-op when the character has no vitals row (defensive; callers should
    gate on vitals existing before calling advance_bleed_out).

    Also propagates DEAD to the sheet's roster lifecycle_state (#1770 PR2):
    _mark_dead is the single death writer and only fires on the real terminal
    path — death_deferred is gated upstream via death_is_permitted for an
    externally-attacked victim, and via has_death_deferred directly for the
    self-inflicted Soulfray certain-death path (#4098, defer_or_apply_certain_death
    / apply_pending_certain_death, which do not ask death_is_permitted) —
    so this is the one seam where combat death reaches CharacterSheet.lifecycle_state.
    """
    try:
        vitals = character_sheet.vitals
    except (AttributeError, ObjectDoesNotExist):
        return
    vitals.life_state = CharacterLifeState.DEAD
    vitals.died_at = timezone.now()
    vitals.died_in_scene = _active_scene_at_body(character_sheet)
    vitals.save(update_fields=["life_state", "died_at", "died_in_scene"])

    # Lazy import per repo convention: vitals must not import roster at module level.
    from world.character_sheets.types import LifecycleState  # noqa: PLC0415
    from world.roster.services.activity import set_lifecycle_state  # noqa: PLC0415

    set_lifecycle_state(character_sheet, LifecycleState.DEAD)
    _deliver_death_condolence(character_sheet)

    # Estate settlement window opens at death (#1985); marriage pacts dissolve
    # (houses' death seam, previously unwired). Lazy imports per the same
    # convention as the roster propagation above.
    from world.estates.services import open_settlement  # noqa: PLC0415

    open_settlement(character_sheet)

    from world.roster.models.families import Kinsperson  # noqa: PLC0415
    from world.societies.houses.services import handle_death_for_pacts  # noqa: PLC0415

    kinsperson = Kinsperson.objects.filter(sheet=character_sheet).first()
    if kinsperson is not None:
        # Succession law and intestacy both read this flag; the death writer is
        # the one place it gets stamped.
        if not kinsperson.is_deceased:
            kinsperson.is_deceased = True
            kinsperson.save(update_fields=["is_deceased"])
        handle_death_for_pacts(kinsperson)

        # #3091 — a contributor's death is news: the houses that leaned on
        # their renown look weaker NOW; the weekly recompute settles the rest.
        from world.societies.houses.stature_services import apply_death_shock  # noqa: PLC0415

        apply_death_shock(kinsperson)

    _route_death(character_sheet, vitals.died_in_scene)


def _route_death(character_sheet: CharacterSheet, scene: Scene | None) -> None:
    """A death in a GM's scene prompts that GM (#4101). Offscreen deaths prompt no one.

    Deaths carry no authored room line, so with no GM nothing new is delivered
    (``_deliver`` is a no-op, kept as an explicit function purely for shape
    consistency with its siblings -- ``_route_miracle``/``_route_ultimate_chosen``/
    ``_route_crossing`` -- should a default line ever be authored here). The
    martyr's deferred death reaches here only when it finally lands
    (``apply_pending_certain_death``), never when it is merely made certain
    (``defer_or_apply_certain_death``'s defer branch never calls ``_mark_dead``).

    ``_mark_dead``'s callers run inside their own transactions, so the scene
    lookup and ``route_narratable_event`` call run inside their own
    ``transaction.atomic()`` here too (matching ``_route_miracle`` et al.) --
    that is the savepoint that actually contains a ``DatabaseError``.
    """
    from world.gm.constants import GMPromptKind  # noqa: PLC0415
    from world.gm.prompt_services import route_narratable_event  # noqa: PLC0415
    from world.gm.types import NarratableEvent  # noqa: PLC0415

    def _deliver() -> None:
        return

    try:
        with transaction.atomic():
            prompts = route_narratable_event(
                NarratableEvent(
                    kind=GMPromptKind.DEATH, scene=scene, character_sheet=character_sheet
                )
            )
    except DatabaseError:
        logger.exception(
            "Death routing failed to create GM prompts for sheet %s (#4101).",
            character_sheet.pk,
        )
        prompts = []
    if not prompts:
        _deliver()


def _active_scene_at_body(character_sheet: CharacterSheet) -> Scene | None:
    """The active scene at the body's location, if any (#2287).

    Bounds the ghost emit window and death-kudos eligibility. None for
    offscreen deaths (no location, no active scene there).
    """
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    character = character_sheet.character
    location = character.location
    if location is None:
        return None
    return get_active_scene(location)


def _deliver_death_condolence(character_sheet: CharacterSheet) -> None:
    """Deliver the OOC condolence moment to the dead character's player (#2287).

    Best-effort on every leg: the character text message (telnet + web log)
    and a ``character_died`` frame to the bound account (web toast). A death
    with nobody online loses nothing — the config text is also shown at next
    login while the ghost interlude lasts (frontend concern).
    """
    config = get_vitals_consequence_config()
    body = config.death_condolence_body
    if not body:
        return
    character = character_sheet.character
    try:
        character.msg(body)
    except Exception:
        logger.exception("death condolence character.msg failed for sheet %s", character_sheet.pk)
    account = character.db_account
    if account is None:
        return
    payload = {"character": character.key, "body": body}
    try:
        account.msg(character_died=((), payload))
    except Exception:
        logger.exception("character_died push failed for account %s", account.pk)


def is_retired(character_sheet: CharacterSheet | None) -> bool:
    """True when the dead character has been released (retire fired, #2287)."""
    if character_sheet is None:
        return False
    try:
        return character_sheet.vitals.retired_at is not None
    except (AttributeError, ObjectDoesNotExist):
        return False


def retire_character(character_sheet: CharacterSheet, *, forced_by: object | None = None) -> None:
    """Release a dead character: the final lock of the ghost interlude (#2287).

    Player-fired when ready, staff-forceable (``forced_by``), and auto-fired by
    the ``vitals.auto_retire`` scheduler task after the grace window. Sets
    ``retired_at`` (idempotent no-op when already set), which closes the
    death-kudos window and blocks any further puppet/login of the character.
    Raises ``ValueError`` for a living character — retire is a death off-ramp,
    not a lifecycle verb (LifecycleState.RETIRED for living retirement is a
    separate, undesigned flow).
    """
    if not is_dead(character_sheet):
        msg = "Only dead characters can be retired."
        raise ValueError(msg)
    vitals = character_sheet.vitals
    if vitals.retired_at is not None:
        return
    vitals.retired_at = timezone.now()
    vitals.save(update_fields=["retired_at"])
    if forced_by is not None:
        logger.info(
            "Character sheet %s retired by staff account %s",
            character_sheet.pk,
            forced_by,
        )
    character = character_sheet.character
    account = character.db_account
    if account is None:
        return
    for session in list(character.sessions.all()):
        try:
            account.unpuppet_object(session)
        except Exception:
            logger.exception("unpuppet on retire failed for sheet %s", character_sheet.pk)


def _resolve_peril_via_pool(  # noqa: PLR0913 - the extras are keyword-only facts of one roll
    character_sheet: CharacterSheet,
    instance: ConditionInstance,
    pool: ConsequencePool,
    *,
    death_permitted: bool,
    deals_lethal_hit: bool = False,
    harm_caused_by: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM
) -> bool:
    """Resolve an acute-peril ConditionInstance through a guarded consequence pool.

    The shared death-gated core of the acute-peril dying state (#1479, generalized for
    #1733): used by the terminal bleed-out path (``_resolve_terminal_bleed_out``), the
    abandonment path (``resolve_abandonment``), and the battle Surrounded terminal path
    (``advance_surrounded``). Extracting it keeps a single implementation of "roll the
    peril's authored resist check against a death-gated candidate set, then dispatch the
    selected outcome" (no parallel implementations).

    ``death_permitted`` is supplied by the caller. Bleed-out and abandonment callers take it
    from ``death_is_permitted``, which refuses an attacker who is a player's character
    against a protected victim, a deferred death, a story-protected victim, and, when there
    is no attacker, a victim whose player is away. Battle Surrounded passes False only for a
    deferred death: its die row deals a hit, and ``death_is_permitted`` is asked when the
    bleeding out that hit starts comes to an end.

    ``deals_lethal_hit`` is True for Surrounded only (#5664). A drawn ``die`` row then deals a
    lethal hit at the stage's difficulty level instead of killing, naming ``harm_caused_by``
    (a player's character across the field), and the victim stays in the peril unless the hit
    killed. Bleeding out and abandonment leave it False: their ``die`` row is the death.

    The roll uses the instance's current-stage authored ``resist_check_type`` +
    ``resist_difficulty_level`` (ADR-0019 — no hardcoded difficulty). The gate is applied by
    EXCLUDING every character-loss (``die``) candidate before selection when
    ``death_permitted`` is False, so a refused death can never be selected (ADR-0023). The
    selected outcome is dispatched on its ``character_loss`` flag — the single ``die`` row
    is the only character-loss candidate, so this also covers the fallback outcome produced
    when the Failure tier is emptied by the gate (it is non-loss → survive). Authored
    survival effects (e.g. ``captured_alive``'s CAPTURE effect) are applied by
    ``apply_resolution``.

    Returns True iff the character died this call. On death and on survival (other than a
    Surrounded hit the victim lived through) the instance's acute-peril condition is removed
    so that ``_danger_persists`` returns
    False and the DANGER round auto-ends (#1479). Any wounds remain on the survivor.
    ``_mark_dead`` stays the single death writer.
    """
    from world.checks.announce import announce_pool_roll  # noqa: PLC0415
    from world.checks.consequence_resolution import (  # noqa: PLC0415
        apply_resolution,
        resolve_pool_consequences,
        select_consequence_from_result,
    )
    from world.checks.services import perform_check  # noqa: PLC0415
    from world.checks.types import ResolutionContext  # noqa: PLC0415
    from world.conditions.services import loss_of_self_terms, remove_condition  # noqa: PLC0415

    stage = instance.current_stage
    source_character = instance.source_character
    candidates = resolve_pool_consequences(pool)
    if not death_permitted:
        candidates = [c for c in candidates if not c.character_loss]

    # perform_check, select_consequence_from_result and apply_resolution still operate on
    # ObjectDB; walk back at the boundary (mirrors resolve_vitals_consequence).
    character = character_sheet.character
    check_result = perform_check(
        character,
        stage.resist_check_type,
        difficulty_points(stage.resist_difficulty_level),
        extra_traits=loss_of_self_terms(instance.condition),
    )
    pending = select_consequence_from_result(character, check_result, candidates, harms_body=True)
    announce_pool_roll(character_sheet, stage.resist_check_type, pool, pending)
    apply_resolution(
        pending,
        ResolutionContext(
            character=character,
            source_character=source_character,
            harm_caused_by=harm_caused_by,
            hit_level=stage.resist_difficulty_level,
        ),
        deals_lethal_hit=deals_lethal_hit,
    )

    selected = pending.selected_consequence
    if selected.character_loss:
        if not deals_lethal_hit:
            _mark_dead(character_sheet)
        elif not is_dead(character_sheet):
            return False
        # Clear the acute-peril condition on death too, mirroring the survival branch.
        # This makes _danger_persists return False so the DANGER round auto-ends and
        # the dead victim is never re-classified or re-resolved (#1479).
        remove_condition(character, instance.condition)
        return True

    # Survived (recover / stay_incapacitated / captured / gated-out failure):
    # stop the peril by clearing this instance's condition.
    remove_condition(character, instance.condition)
    return False


def _resolve_terminal_bleed_out(
    character_sheet: CharacterSheet,
    instance: ConditionInstance,
) -> bool:
    """Resolve a terminal-stage Bleeding-Out instance through the guarded pool.

    Replaces the old unconditional ``_mark_dead`` at the terminal stage with a
    death-gated consequence-pool roll (#1479) against the ``bleed_out_terminal``
    pool (recover / stay_incapacitated / die). The gated roll + outcome dispatch
    is the shared ``_resolve_peril_via_pool`` core.

    A missing pool (seeding gap) holds the victim in the dying state — it never
    falls back to unconditional death. So does an Audere: the last roll waits until it ends.
    """
    from actions.models import ConsequencePool  # noqa: PLC0415
    from world.conditions.services import has_death_deferred  # noqa: PLC0415
    from world.vitals.constants import POOL_BLEED_OUT_TERMINAL  # noqa: PLC0415
    from world.vitals.peril_resolution import death_is_permitted  # noqa: PLC0415

    if has_death_deferred(character_sheet.character):
        return False
    pool = ConsequencePool.objects.filter(name=POOL_BLEED_OUT_TERMINAL).first()
    if pool is None:
        # Seeding gap — cannot run the gated resolution. Holding the victim in
        # the dying state is the safe degradation (never kill ungated; #1479).
        return False

    death_permitted = death_is_permitted(
        victim_sheet=character_sheet, source_character=instance.source_character
    )
    return _resolve_peril_via_pool(character_sheet, instance, pool, death_permitted=death_permitted)


def resolve_abandonment(character_sheet: CharacterSheet | None) -> bool:
    """Resolve an abandoned downed victim's fate through the abandonment pool (#1479 T8).

    Selects the source-appropriate abandonment pool
    (``select_abandonment_pool`` — enemy / pvp / environmental by the peril's
    ``source_character`` kind) and runs the SAME death-gated core as the terminal
    bleed-out path (``_resolve_peril_via_pool``). The roll uses the acute-peril
    instance's current-stage authored ``resist_check_type`` + ``resist_difficulty_level``
    (ADR-0019).

    No-op (returns False) when the victim no longer carries an acute-peril
    instance with a resolvable stage — i.e. a rescue (the bleed-out cleared via
    ``remove_condition`` / ``perform_treatment``) beats the check. A seeding gap
    (the abandonment pool is absent) likewise holds the victim rather than killing
    them ungated.

    Returns True iff the victim died this call.
    """
    from actions.models import ConsequencePool  # noqa: PLC0415
    from world.conditions.services import has_death_deferred  # noqa: PLC0415
    from world.vitals.peril_resolution import (  # noqa: PLC0415
        acute_peril_instances,
        death_is_permitted,
        select_abandonment_pool,
    )

    if character_sheet is None or has_death_deferred(character_sheet.character):
        return False

    instance = (
        acute_peril_instances(character_sheet)
        .select_related("current_stage__resist_check_type")
        .first()
    )
    if (
        instance is None
        or instance.current_stage is None
        or instance.current_stage.resist_check_type is None
    ):
        return False

    try:
        pool = select_abandonment_pool(instance.source_character, victim_sheet=character_sheet)
    except ConsequencePool.DoesNotExist:
        # Seeding gap — hold the victim rather than resolving ungated (#1479).
        return False

    death_permitted = death_is_permitted(
        victim_sheet=character_sheet, source_character=instance.source_character
    )
    return _resolve_peril_via_pool(character_sheet, instance, pool, death_permitted=death_permitted)


def _advance_to_next_stage(instance: ConditionInstance, stage: ConditionStage) -> None:
    """Advance ``instance`` to the next higher bleed-out stage, if one exists.

    No-op when ``stage`` is already the highest authored ``stage_order`` for the
    condition (the caller resolves the terminal stage separately).
    """
    from world.conditions.models import ConditionStage  # noqa: PLC0415

    next_stage = (
        ConditionStage.objects.filter(
            condition=instance.condition,
            stage_order__gt=stage.stage_order,
        )
        .order_by("stage_order")
        .first()
    )
    if next_stage is not None:
        instance.current_stage = next_stage
        instance.save(update_fields=["current_stage"])


def _advance_staged_peril_condition(
    character_sheet: CharacterSheet | None,
    condition_id: int | None,
    terminal_resolver: Callable[[CharacterSheet, ConditionInstance], bool],
) -> bool:
    """Advance every active instance of a staged acute-peril condition by one round.

    Shared body for ``advance_bleed_out`` and ``advance_surrounded`` (#1733) — the
    staged-resist-check loop (non-terminal: resist check, advance stage on failure;
    terminal: hand off to ``terminal_resolver``) is identical for any staged acute-peril
    condition; only the condition and the terminal-stage resolution strategy differ.

    Args:
        character_sheet: The character to advance, or None (no-op).
        condition_id: Primary key of the designated ConditionTemplate to advance (#4739);
            ``None`` (an unset designation) is a no-op.
        terminal_resolver: Called with (character_sheet, instance) when an instance is at
            its terminal stage; returns True if the character died.

    Returns:
        True if the character died during this call, else False.
    """
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        get_active_conditions,
        loss_of_self_terms,
    )

    if character_sheet is None or condition_id is None:
        return False
    # The designation is a PROTECT FK, so the row exists; idmapper serves it by pk.
    template = ConditionTemplate.objects.get(pk=condition_id)

    # perform_check still operates on ObjectDB; walk back at the boundary.
    # Refactoring that layer is queued for Phase 3 of the OBJECTDB_PARAM rollout.
    character = character_sheet.character

    # Route through get_active_conditions (honors suppression by default) rather
    # than filtering ConditionInstance directly — keeps staged-peril advancement
    # consistent with the rest of the conditions layer when suppression becomes
    # an authored mechanic. Issue #601.
    instances = list(
        get_active_conditions(character, condition=template).select_related(
            "current_stage__resist_check_type"
        )
    )

    for instance in instances:
        stage = instance.current_stage
        if stage is None or stage.resist_check_type is None:
            continue

        # Terminal stage: resolve through the guarded consequence pool (death is
        # gated by the caller-supplied terminal_resolver) instead of an
        # unconditional kill (#1479).
        if _is_terminal_stage(instance):
            if terminal_resolver(character_sheet, instance):
                return True
            continue

        result = perform_check_with_modifiers(
            character,
            stage.resist_check_type,
            target_difficulty=difficulty_points(stage.resist_difficulty_level),
            extra_traits=loss_of_self_terms(template),
        )

        if int(result.success_level) < 0:
            # Failed resist on a non-terminal stage: advance to the next stage.
            _advance_to_next_stage(instance, stage)

    return False


def advance_bleed_out(character_sheet: CharacterSheet | None) -> bool:
    """Advance staged bleed-out conditions toward death.

    Thin wrapper around ``_advance_staged_peril_condition`` for the designated
    Bleeding Out condition (``bleed_out_condition_id``), terminal-resolved by
    ``_resolve_terminal_bleed_out``: at the terminal stage (no higher stage_order
    exists), resolves through the guarded
    ``bleed_out_terminal`` consequence pool — death is reachable only when
    death_is_permitted; otherwise the victim stabilises and the Bleeding-Out condition
    is cleared. See ``_advance_staged_peril_condition`` for the shared staged-resist-
    check mechanics (non-terminal: resist check, advance stage on failure).

    Returns True if the character died during this call, else False.
    """
    from world.vitals.peril_designations import bleed_out_condition_id  # noqa: PLC0415

    return _advance_staged_peril_condition(
        character_sheet, bleed_out_condition_id(), _resolve_terminal_bleed_out
    )


# ---------------------------------------------------------------------------
# Wake arc — unconscious recovery (#2287)
# ---------------------------------------------------------------------------


def unconscious_instance(character_sheet: CharacterSheet | None) -> ConditionInstance | None:
    """Return the character's active Unconscious ConditionInstance, if any."""
    from world.conditions.constants import UNCONSCIOUS_CONDITION_NAME  # noqa: PLC0415
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415

    if character_sheet is None:
        return None
    try:
        template = ConditionTemplate.get_by_name(UNCONSCIOUS_CONDITION_NAME)
    except ConditionTemplate.DoesNotExist:
        return None
    # The character's condition handler holds the rows, so a repeat read costs no query
    # (#5350). ``current()`` leaves out a lapsed in-game-time row, as the capability read does.
    return next(
        (
            row
            for row in character_sheet.character.conditions.current()
            if row.condition_id == template.pk
        ),
        None,
    )


def get_dream_room() -> ObjectDB | None:  # noqa: OBJECTDB_PARAM - genuinely a room object
    """Return the liminal dream room (seeded by the survivability cluster).

    None on an unseeded database — callers fall back to normal perception.
    """
    from evennia.utils.search import search_tag  # noqa: PLC0415

    from world.vitals.constants import (  # noqa: PLC0415
        DREAM_ROOM_TAG,
        DREAM_ROOM_TAG_CATEGORY,
    )

    rooms = search_tag(key=DREAM_ROOM_TAG, category=DREAM_ROOM_TAG_CATEGORY)
    return rooms[0] if rooms else None


def perceives_dreamside(character_sheet: CharacterSheet | None) -> bool:
    """True when the character's perception is relocated to the dream side (#2287).

    Unconscious characters dream; the dead do NOT — a ghost watches the waking
    room (the ghost interlude), so death always wins over any lingering
    Unconscious instance.

    A Sleeping character (#2290, voluntary sleep) dreams only while holding a condition
    marked as opening the dream side (#5381): an active condition whose template, or the
    stage it is at, carries the ``opens_dreamside`` Property. A gift or a magical effect
    gives such a condition. Plain sleep is rest: the sleeper's perception stays with the
    waking room. An Unconscious character needs no such condition.
    """
    if character_sheet is None or is_dead(character_sheet):
        return False
    if unconscious_instance(character_sheet) is not None:
        return True
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415
    from world.conditions.services import has_condition_property  # noqa: PLC0415
    from world.vitals.constants import (  # noqa: PLC0415
        OPENS_DREAMSIDE_PROPERTY_NAME,
        SLEEPING_CONDITION_NAME,
    )

    try:
        sleeping_template = ConditionTemplate.get_by_name(SLEEPING_CONDITION_NAME)
    except ConditionTemplate.DoesNotExist:
        return False
    # The template comes from the catalog kept in memory and the sleeper's rows from her
    # condition handler, so a character who is awake costs no query (#5350).
    if not any(
        row.condition_id == sleeping_template.pk
        for row in character_sheet.character.conditions.current()
    ):
        return False
    return has_condition_property(character_sheet.character, OPENS_DREAMSIDE_PROPERTY_NAME)


def calculate_wake_difficulty(*, health_pct: float, rounds_elapsed: int, level: int) -> int:
    """Difficulty of the per-round wake check.

    Scales up with missing health and eases per round spent unconscious (and
    therefore eases as healing raises ``health_pct``), floored at 0 — an
    untended character trends toward waking, never away from it. It starts the
    config's number of levels above ``level``, the scene's level (#5405).
    """
    config = get_vitals_consequence_config()
    missing_pct = _percentage_points(1.0 - max(0.0, min(1.0, health_pct)))
    anchor = level + config.wake_base_difficulty_level
    difficulty = (
        difficulty_points(anchor)
        + difficulty_step_points(missing_pct * config.wake_scaling_per_percent_tenths, anchor)
        - difficulty_step_points(rounds_elapsed * config.wake_ease_per_round_tenths, anchor)
    )
    return max(0, difficulty)


def _wake_rounds_left(instance: ConditionInstance, now: datetime) -> int:
    """How many rounds until a knocked-out character surely wakes.

    ``rounds_remaining`` while a fight counts them, else what is left of ``expires_at`` in
    rounds of ``SECONDS_PER_ROUND``.
    """
    from world.conditions.services import SECONDS_PER_ROUND  # noqa: PLC0415

    guaranteed = get_vitals_consequence_config().wake_guaranteed_rounds
    if instance.rounds_remaining is not None:
        return instance.rounds_remaining
    if instance.expires_at is None:
        return guaranteed
    left = math.ceil((instance.expires_at - now).total_seconds() / SECONDS_PER_ROUND)
    return max(0, min(guaranteed, left))


def count_wake_in_rounds(character_sheet: CharacterSheet, fight: CombatEncounter) -> None:
    """Count a knockout that ``fight`` dealt in its rounds, not in seconds (#5770).

    ``rounds_remaining`` holds the rounds left until the character surely wakes. Rounds may
    never come: the fight waits for somebody, or everybody in it is down. So ``expires_at``
    stands behind them, at the time that the rounds and one more would take on the fight's own
    timer. A count that is already running is kept. Does nothing for a character who is awake.
    """
    instance = unconscious_instance(character_sheet)
    if instance is None or instance.rounds_remaining is not None:
        return
    now = timezone.now()
    rounds = _wake_rounds_left(instance, now)
    last_for_rounds(
        instance, rounds, until=now + timedelta(minutes=(rounds + 1) * fight.pace_timer_minutes)
    )


def count_wakes_of_the_opening(
    fight: CombatEncounter,
    bodies: Iterable[ObjectDB],  # noqa: OBJECTDB_PARAM - a fight's opponents have no sheet
) -> None:
    """Count whom the opening of the round knocked out, a poison for example (#5770)."""
    for body in bodies:
        sheet = body.character_sheet
        instance = unconscious_instance(sheet)
        if instance is not None and instance.applied_at >= fight.round_started_at:
            count_wake_in_rounds(sheet, fight)


def _settle_into_clock(instance: ConditionInstance) -> None:
    """The rounds still left of a knockout pass by the clock from here on."""
    from world.conditions.services import SECONDS_PER_ROUND  # noqa: PLC0415

    seconds = (instance.rounds_remaining or 0) * SECONDS_PER_ROUND
    if instance.expires_at is not None:
        left = math.ceil((instance.expires_at - timezone.now()).total_seconds())
        seconds = max(0, min(seconds, left))
    last_for_seconds(instance, seconds)


def settle_wake_into_clock(character_sheet: CharacterSheet) -> None:
    """Out of the fight, the rounds still left of a knockout pass by the clock (#5770)."""
    from world.combat.services.encounter.participant import running_fight_of  # noqa: PLC0415

    instance = unconscious_instance(character_sheet)
    if instance is None or instance.rounds_remaining is None:
        return
    if running_fight_of(character_sheet) is None:
        _settle_into_clock(instance)


def settle_wakes_into_clock(
    bodies: Iterable[ObjectDB | None],  # noqa: OBJECTDB_PARAM - a fight's opponents have no sheet
) -> None:
    """The same for everybody a fight that is over leaves knocked out.

    Another fight that was left open with them in it does not hold the count.
    """
    from world.conditions.constants import UNCONSCIOUS_CONDITION_NAME  # noqa: PLC0415
    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    for instance in ConditionInstance.objects.filter(
        target_id__in=[body.pk for body in bodies if body is not None],
        condition__name=UNCONSCIOUS_CONDITION_NAME,
        rounds_remaining__isnull=False,
    ):
        _settle_into_clock(instance)


def _stamp_unconscious_wake_deadline(character_sheet: CharacterSheet | None) -> None:
    """Set the guaranteed wake on a freshly applied Unconscious instance.

    A blow that a fight deals counts in the fight's rounds (``count_wake_in_rounds``). Any
    other blow counts by the clock, though the character has a seat in a fight somewhere.
    ``expires_at`` doubles as the force-wake backstop: the hourly
    ``conditions.expiration_cleanup`` scheduler task deletes instances past
    their deadline, so an untended character can never be stuck dreamside.
    Only stamps when null (re-knockouts while already unconscious keep the
    earliest deadline).
    """
    from world.conditions.services import SECONDS_PER_ROUND  # noqa: PLC0415

    instance = unconscious_instance(character_sheet)
    if character_sheet is None or instance is None or instance.expires_at is not None:
        return
    fight = _resolving_fight_of(character_sheet)
    if fight is not None:
        count_wake_in_rounds(character_sheet, fight)
        return
    config = get_vitals_consequence_config()
    last_for_seconds(instance, config.wake_guaranteed_rounds * SECONDS_PER_ROUND)


def _resolving_fight_of(character_sheet: CharacterSheet) -> CombatEncounter | None:
    """The character's fight while its round resolves, which is when a fight deals blows."""
    from world.combat.services.encounter.participant import running_fight_of  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    fight = running_fight_of(character_sheet)
    return fight if fight is not None and fight.status == RoundStatus.RESOLVING else None


def _count_round_of_fight(instance: ConditionInstance, fight: CombatEncounter) -> bool:
    """Take the round that ends now off a knockout; whether it was one.

    The round of the blow itself does not count: the first wake roll comes at the end of the
    next one.
    """
    if fight.round_started_at is not None and instance.applied_at >= fight.round_started_at:
        return False
    last_for_rounds(instance, (instance.rounds_remaining or 0) - 1, until=instance.expires_at)
    return True


def _wake_roll_blocked(
    instance: ConditionInstance,
    now: datetime,
    *,
    in_combat_tick: bool,
) -> str | None:
    """The pre-roll gates of attempt_wake: None = roll; a message = blocked.

    Combat ticks: no same-tick roll for an Unconscious applied THIS round —
    "one check per round" means per *elapsed* round. Out of combat: at most
    one roll per wall-clock round-equivalent (stamps the attempt time).
    """
    from world.conditions.services import (  # noqa: PLC0415
        FREEFORM_RESIST_COOLDOWN_SECONDS,
        SECONDS_PER_ROUND,
    )

    if in_combat_tick:
        if (now - instance.applied_at).total_seconds() < SECONDS_PER_ROUND:
            return ""
        return None
    last = instance.last_resist_attempt_at
    if last is not None and (now - last).total_seconds() < FREEFORM_RESIST_COOLDOWN_SECONDS:
        return "It is too soon to try to wake again."
    instance.last_resist_attempt_at = now
    instance.save(update_fields=["last_resist_attempt_at"])
    return None


def _maybe_move_to_destination(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    destination_room: ObjectDB | None,  # noqa: OBJECTDB_PARAM
) -> None:
    """Move a waking character to their dreamwalk destination (#2290 escape lever).

    Called after a successful wake, with a ``destination_room`` when the dream had one.
    """
    if destination_room is not None:
        character.place_directly_in(destination_room)


def _fight_wake_blocked(
    instance: ConditionInstance, fight: CombatEncounter | None, *, in_combat_tick: bool
) -> str | None:
    """The gate of a wake roll a fight counts: None = roll; a message = blocked (#5770).

    The roll comes with the end of each round of the fight, which is counted here, and there
    is no other.
    """
    if not in_combat_tick:
        return "You cannot wake yet. Your next chance comes with the end of the round."
    if fight is not None and _count_round_of_fight(instance, fight):
        return None
    return ""


def _wake_up(
    instance: ConditionInstance,
    character_sheet: CharacterSheet,
    destination_room: ObjectDB | None,  # noqa: OBJECTDB_PARAM
) -> WakeResult:
    from world.conditions.services import remove_condition  # noqa: PLC0415

    character = character_sheet.character
    remove_condition(character, instance.condition)
    _maybe_move_to_destination(character, destination_room)
    return WakeResult(attempted=True, woke=True, message="You claw your way back to consciousness.")


def _surely_wakes(instance: ConditionInstance, now: datetime) -> bool:
    if instance.rounds_remaining == 0:
        return True
    return instance.expires_at is not None and now >= instance.expires_at


def _rounds_out(instance: ConditionInstance, now: datetime) -> int:
    """How many rounds the character has been out, which is what eases the wake roll."""
    from world.conditions.services import SECONDS_PER_ROUND  # noqa: PLC0415

    if instance.rounds_remaining is None and instance.expires_at is None:
        return int((now - instance.applied_at).total_seconds() // SECONDS_PER_ROUND)
    guaranteed = get_vitals_consequence_config().wake_guaranteed_rounds
    return max(0, guaranteed - _wake_rounds_left(instance, now))


def attempt_wake(
    character_sheet: CharacterSheet | None,
    *,
    in_combat_tick: bool = False,
    destination_room: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM
) -> WakeResult:
    """Attempt to wake from Unconscious: one Endurance check per round.

    Difficulty scales with current injury and eases per round unconscious
    (``calculate_wake_difficulty``); past the guaranteed-wake deadline the
    character wakes without a roll. Out of combat the attempt is rate-limited
    to one per ``SECONDS_PER_ROUND`` wall-clock round-equivalent; round ticks
    (``in_combat_tick=True``) get one free roll per round instead. For a knockout that a fight
    dealt that is the only roll, and the rounds are the fight's own (#5770). A character
    who is actively Bleeding Out cannot wake — stabilising the dying comes
    first.

    #2290: ``destination_room`` — when provided (the dreamwalk target's physical
    room), the character's body is moved there after waking. This is the escape
    lever: a dreamwalker who reached a bonded dreamer's dreamspace can wake up
    at the target's location instead of their own body's location.
    """
    from world.vitals.peril_resolution import acute_peril_instances  # noqa: PLC0415

    instance = unconscious_instance(character_sheet)
    if character_sheet is None or instance is None:
        return WakeResult(attempted=False, woke=False, message="You are already awake.")
    fight = _resolving_fight_of(character_sheet) if in_combat_tick else None
    if fight is not None and instance.expires_at is None:
        # Knocked out in this round some other way than by a blow, a spell for example.
        count_wake_in_rounds(character_sheet, fight)
    elif fight is None:
        settle_wake_into_clock(character_sheet)
    counted = instance.rounds_remaining is not None
    fight_blocks = (
        _fight_wake_blocked(instance, fight, in_combat_tick=in_combat_tick) if counted else None
    )
    if acute_peril_instances(character_sheet).exists():
        return WakeResult(
            attempted=False,
            woke=False,
            message="You are dying. You cannot wake yet.",
        )
    now = timezone.now()
    character = character_sheet.character
    if _surely_wakes(instance, now):
        return _wake_up(instance, character_sheet, destination_room)
    blocked = (
        fight_blocks
        if counted
        else _wake_roll_blocked(instance, now, in_combat_tick=in_combat_tick)
    )
    if blocked is not None:
        return WakeResult(attempted=False, woke=False, message=blocked)
    try:
        health_pct = character_sheet.vitals.health_percentage
    except (AttributeError, ObjectDoesNotExist):
        health_pct = 0.0
    difficulty = calculate_wake_difficulty(
        health_pct=health_pct,
        rounds_elapsed=_rounds_out(instance, now),
        level=level_for_character_scene(character),
    )
    # checks.CheckType is content-repo-owned (#2698) — degrades gracefully
    # (like the guaranteed-wake/blocked branches above) rather than crashing
    # perform_check when the Endurance CheckType isn't authored.
    check_type = _ensure_endurance_check_type()
    if check_type is None:
        return WakeResult(attempted=False, woke=False, message="You try to wake. Nothing happens.")
    result = perform_check_with_modifiers(character, check_type, target_difficulty=difficulty)
    if int(result.success_level) >= 0:
        return _wake_up(instance, character_sheet, destination_room)
    return WakeResult(attempted=True, woke=False, message="You try to wake and fail.")


def advance_surrounded(character_sheet: CharacterSheet | None, *, battle: Battle) -> bool:
    """Advance staged Surrounded (battle acute-peril) conditions toward death (#1733).

    Thin wrapper around ``_advance_staged_peril_condition`` for the designated
    Surrounded condition (``surrounded_condition_id``). Unlike ``advance_bleed_out``,
    the terminal resolver needs ``battle``: Surrounded's death-permission gate is
    determined by battle-scoped
    pool routing (``select_surrounded_terminal_pool``, ``world/battles/resolution.py``),
    not ``death_is_permitted``'s ObjectDB-source gate (see Task 2's docstring for why:
    the isolating pressure is an abstract ``BattleUnit``, which has no ``ObjectDB``).

    Returns True if the character died during this call, else False.
    """
    from world.battles.resolution import resolve_surrounded_terminal  # noqa: PLC0415
    from world.vitals.peril_designations import surrounded_condition_id  # noqa: PLC0415

    def _terminal(sheet: CharacterSheet, instance: ConditionInstance) -> bool:
        return resolve_surrounded_terminal(character_sheet=sheet, instance=instance, battle=battle)

    return _advance_staged_peril_condition(character_sheet, surrounded_condition_id(), _terminal)


def recompute_max_health(
    character_sheet: CharacterSheet,
    *,
    thread_addend: int = 0,
) -> int:
    """Derive max_health from base_max_health plus a thread-derived addend.

    Spec A §5.8 lines 1644–1657 names this the "canonical recomputation
    entry point". Phase 13 lands the minimal implementation: max_health =
    base_max_health + thread_addend, clamped to >= 0.

    Clamp-not-injure semantics (§3.8): if the new max drops below current
    health, current health is clamped down to the new max — the character
    never gets *injured* by a recomputation, only un-bolstered. If new max
    is >= current health, current is untouched (no free heal).

    No-op when the sheet has no CharacterVitals row: characters that haven't
    been set up with vitals (fresh test fixtures, non-combat NPCs) should
    not crash callers that are simply folding thread addends through.

    Args:
        character_sheet: CharacterSheet whose vitals to recompute.
        thread_addend: Sum of thread-derived MAX_HEALTH VITAL_BONUS
            contributions (passive tier-0 + active-pull tier-1+).

    Returns:
        The new max_health value, or 0 if the sheet has no vitals row.
    """
    try:
        vitals = character_sheet.vitals
    except ObjectDoesNotExist:
        return 0
    base = vitals.base_max_health
    if base is None:
        base = derive_base_max_health(character_sheet)
    new_max = max(base + thread_addend + _condition_max_health_delta(character_sheet), 0)
    update_fields: list[str] = []
    if vitals.max_health != new_max:
        vitals.max_health = new_max
        update_fields.append("max_health")
    if vitals.health > new_max:
        move_health(vitals, "cap")
    if update_fields:
        vitals.save(update_fields=update_fields)
    return new_max


def _condition_max_health_delta(character_sheet: CharacterSheet) -> int:
    """Active-condition contributions to the MAX_HEALTH target (#2756).

    Today the only writer is the Frailty old-age condition (-1 x severity),
    making this the first consumer of MAX_HEALTH ConditionModifierEffect rows.
    Returns 0 when the target row doesn't exist (unseeded test worlds).
    """
    from world.conditions.services import get_condition_modifier_total  # noqa: PLC0415
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415
    from world.vitals.constants import MAX_HEALTH_MODIFIER_TARGET  # noqa: PLC0415

    target = ModifierTarget.objects.filter(name=MAX_HEALTH_MODIFIER_TARGET).first()
    if target is None:
        return 0
    return get_condition_modifier_total(character_sheet, target)


def frailty_floor_reached(character_sheet: CharacterSheet) -> bool:
    """True when age-bled max health has crossed the dying floor (#2756).

    The floor is ``aging_floor_fraction`` of the character's *base* max health
    (authored or derived, before condition deltas), so the trigger point is
    stable as Frailty deepens. False without a vitals row.
    """
    try:
        vitals = character_sheet.vitals
    except ObjectDoesNotExist:
        return False
    base = vitals.base_max_health
    if base is None:
        base = derive_base_max_health(character_sheet)
    if base <= 0:
        return False
    config = get_vitals_consequence_config()
    floor = int(base * config.aging_floor_fraction)
    return vitals.max_health <= floor


def covenant_role_health(character: object, level: int) -> int:  # noqa: OBJECTDB_PARAM
    """Level-scaled covenant-role 'armor': sum of level * bonus_per_level over engaged
    PRIMARY roles' MAX_HEALTH CovenantRoleBonus rows.

    For each covenant role the character is currently engaged in as a PRIMARY vow
    (engaged=True, is_secondary=False, left_at IS NULL), sums
    ``level * CovenantRoleBonus.bonus_per_level`` where the bonus targets the MAX_HEALTH
    ModifierTarget. One DB query for the bonuses; no query-in-loop. PRIMARY-only (#2641,
    Layer 3 — chassis): a secondary vow never contributes covenant-role health armor.

    Args:
        character: The Character typeclass instance (has .covenant_roles handler).
        level: Character level to scale the bonus against.

    Returns:
        Total covenant-role health armor for this character at the given level.
    """
    from world.covenants.models import CovenantRoleBonus  # noqa: PLC0415
    from world.vitals.constants import MAX_HEALTH_MODIFIER_TARGET  # noqa: PLC0415

    engaged = character.covenant_roles.currently_engaged_primary_roles()
    role_ids = [role.pk for role in engaged]
    if not role_ids:
        return 0
    bonuses = CovenantRoleBonus.objects.filter(
        covenant_role_id__in=role_ids,
        modifier_target__name=MAX_HEALTH_MODIFIER_TARGET,
    )
    return sum(level * bonus.bonus_per_level for bonus in bonuses)


def health_at_level(level: int, column: str) -> int | None:
    """The hand-set ``LevelHealth`` cell at exactly ``level``, or None when it is blank.

    ``column`` is ``CHARACTER_HEALTH_COLUMN`` or an ``OpponentTier`` value. A tier with no column
    (a swarm, a hero killer) has no hand-set health, so it reads None.
    """
    from world.vitals.models import LevelHealth  # noqa: PLC0415

    columns = (CHARACTER_HEALTH_COLUMN, "mook", "elite", "boss")
    if column not in columns:
        return None
    rows = cached_table_rows(
        LevelHealth, "cells", lambda: LevelHealth.objects.values_list("level", *columns)
    )
    index = columns.index(column) + 1
    return next((row[index] for row in rows if row[0] == level), None)


def derive_base_max_health(character_sheet: CharacterSheet) -> int:
    """Derive base_max_health = class stage-rate sum + stamina term + covenant-role armor.

    Reads effective_combat_level so a bonded sidekick's elevation / mentor's cap flow in.

    class_term:    The hand-set LevelHealth ``character`` cell at the effective level. While it is
                   blank, the sum of ClassStageHealthRate.health_per_level for each level
                   1..effective_level, resolved via stage_for_level(lvl). Zero when no primary
                   class is found.
    stamina_term:  stamina trait value * VitalsConsequenceConfig.stamina_to_health_weight.
    covenant_term: covenant_role_health(character, level) — MAX_HEALTH armor from engaged roles.
    """
    from world.classes.models import CharacterClassLevel, ClassStageHealthRate  # noqa: PLC0415
    from world.classes.services import stage_for_level  # noqa: PLC0415
    from world.covenants.mentorship import effective_combat_level  # noqa: PLC0415
    from world.traits.constants import PrimaryStat  # noqa: PLC0415

    character = character_sheet.character
    level = effective_combat_level(character_sheet)

    primary = (
        CharacterClassLevel.objects.filter(character=character_sheet, is_primary=True)
        .select_related("character_class")
        .first()
    )
    class_term = 0
    set_by_hand = health_at_level(level, CHARACTER_HEALTH_COLUMN)
    if primary is not None and set_by_hand is not None:
        class_term = set_by_hand
    elif primary is not None:
        rates = {
            r.stage: r.health_per_level
            for r in ClassStageHealthRate.objects.filter(character_class=primary.character_class)
        }
        for lvl in range(1, level + 1):
            class_term += rates.get(stage_for_level(lvl), 0)

    cfg = get_vitals_consequence_config()
    stamina = character.traits.get_trait_value(PrimaryStat.STAMINA)
    stamina_term = stamina * cfg.stamina_to_health_weight

    return class_term + stamina_term + covenant_role_health(character, level)


def get_vitals_consequence_config() -> VitalsConsequenceConfig:
    """Return the VitalsConsequenceConfig singleton (pk=1), creating it lazily on first call.

    Holds the global knockout pool and the default wound/death pools used when a
    DamageType doesn't specify its own. Configure via the Django admin.
    """
    from world.vitals.models import VitalsConsequenceConfig  # noqa: PLC0415

    cfg = VitalsConsequenceConfig.objects.cached_singleton()
    if cfg is None:
        cfg, _ = VitalsConsequenceConfig.objects.get_or_create(pk=1)
    return cfg


def resolve_vitals_consequence(  # noqa: PLR0913 - each param is a distinct consequence-pipeline input
    character_sheet: CharacterSheet,
    check_type: CheckTypeHint,
    target_difficulty: int,
    pool: ConsequencePool,
    *,
    extra_modifiers: int = 0,
    source_character: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM
    interaction: Interaction | None = None,
    rolled: CheckResult | None = None,
) -> PendingResolution:
    """Resolve one survivability consequence through the consequence-pool pipeline.

    Performs the check, selects a tier-matched + character-loss-filtered Consequence
    from the pool, and applies its effects. Returns the PendingResolution. ``interaction``
    is the row that reports the save: the wheel reaches everyone it reaches, and the
    roller alone when it is None. ``rolled`` is a roll the caller already made (the death
    check, rolled by ``roll_death_check``); nothing is rolled again.

    This is the seam Task 5 uses to route knockout/wound/death through pools.
    """
    from world.checks.consequence_resolution import (  # noqa: PLC0415
        apply_resolution,
        resolve_pool_consequences,
        select_consequence,
    )
    from world.checks.types import ResolutionContext  # noqa: PLC0415

    # select_consequence + apply_resolution still operate on ObjectDB; walk
    # back at the boundary. Refactoring the checks layer is Phase 2 follow-up.
    character = character_sheet.character

    consequences = resolve_pool_consequences(pool)
    pending = select_consequence(
        character,
        check_type,
        target_difficulty,
        consequences,
        extra_modifiers=extra_modifiers,
        interaction=interaction,
        rolled=rolled,
        harms_body=True,
    )
    apply_resolution(
        pending,
        ResolutionContext(character=character, source_character=source_character),
        deals_lethal_hit=False,
    )
    return pending


def _apply_round_tick_damage(
    target: ObjectDB,  # noqa: OBJECTDB_PARAM
    result: RoundTickResult,
) -> None:
    """Apply acute DoT damage from a RoundTickResult to the target's health.

    ``deal_harm`` runs once on the tick's total (the acute tier: it may wound, knock out or
    kill, which is correct for in-round poison). The body of an active CombatOpponent is
    checked first and takes the damage through the opponent path even when it also has a sheet
    with vitals, because an opponent's hits and defeat read ``CombatOpponent.health`` (#4572).
    Any other target with no vitals is a no-op. Consults the target's active Succor cover
    (#1744) before any further damage reduction is applied.
    """
    if not result.damage_dealt:
        return
    from world.combat.constants import OpponentStatus  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415

    opponent = CombatOpponent.objects.filter(
        objectdb_id=target.pk, status=OpponentStatus.ACTIVE
    ).first()
    if opponent is not None:
        _apply_round_tick_damage_to_opponent(opponent, result)
        return
    try:
        sheet = target.sheet_data
        _ = sheet.vitals
    except (AttributeError, ObjectDoesNotExist):
        return
    from actions.round_context import get_active_round_context  # noqa: PLC0415
    from world.vitals.harm.services import deal_harm  # noqa: PLC0415
    from world.vitals.harm.types import Harm  # noqa: PLC0415

    round_ctx = get_active_round_context(sheet)

    # A tick is one hit however many damage types it carries (#5436): each entry is reduced
    # on its own, then the total lowers health in one blow (one anima roll, #5664) and is
    # judged once against the major-wound threshold. The largest entry's type routes the
    # wound and death pools.
    landed: list[tuple[DamageType, int]] = []
    for damage_type, amount in result.damage_dealt:
        if amount <= 0:
            continue
        effective = _apply_tick_entry_to_sheet(target, sheet, round_ctx, damage_type, amount)
        if effective > 0:
            landed.append((damage_type, effective))
    if not landed:
        return
    deal_harm(
        sheet,
        Harm(
            amount=sum(effective for _type, effective in landed),
            damage_type=max(landed, key=lambda entry: entry[1])[0],
            cause=_tick_cause(result, target),
        ),
    )


def _tick_cause(
    result: RoundTickResult,
    bearer: ObjectDB,  # noqa: OBJECTDB_PARAM
) -> ObjectDB | None:  # noqa: OBJECTDB_PARAM - a condition's source is any object
    """Who a tick's damage is named to (#5664).

    Another player's character first, then anybody else, then the bearer. A tick lands as
    one blow, so one that mixes a player's poison with an NPC's or the bearer's own is the
    player's and cannot kill (ADR-0023).
    """
    from world.vitals.peril_resolution import is_pc_source  # noqa: PLC0415

    sources = result.damage_sources
    others = [s for s in sources if s is not None and s.pk != bearer.pk]
    if others:
        return next((s for s in others if is_pc_source(s)), others[0])
    return bearer if sources else None


def _apply_tick_entry_to_sheet(
    target: ObjectDB,  # noqa: OBJECTDB_PARAM
    sheet: CharacterSheet,
    round_ctx: RoundContext | None,
    damage_type: DamageType,
    amount: int,
) -> int:
    """What one (damage type, amount) entry of a round tick comes to against a character.

    The entry is cut by the target's Succor cover (#1744), then by thread damage reduction
    and toughness. Returns the damage left (0 for an entry reduced to nothing by cover or
    reduction). It moves no health: the caller does that once on the tick's total.
    """
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.combat.services.damage_level import mitigate_flat_damage  # noqa: PLC0415
    from world.conditions.services import resolved_damage_type  # noqa: PLC0415
    from world.magic.services import (  # noqa: PLC0415
        apply_damage_reduction_from_threads,
        coherence_cache_scope,
    )

    # Succor cover (#1744) — an ally's active shelter this round. Applied first,
    # mirroring how INTERPOSE mitigates pre_payload.amount before any further
    # reduction in the combat-attack path.
    covered_amount = amount
    if round_ctx is not None:
        multiplier = round_ctx.get_cover_for(sheet, damage_type, amount)
        covered_amount = int(amount * multiplier)
        if covered_amount <= 0:
            return 0
    # coherence_cache_scope memoizes motif_coherence_bonus per (sheet, resonance)
    # so DR + the three save baselines share one wardrobe walk (#1267).
    with coherence_cache_scope():
        effective = (
            apply_damage_reduction_from_threads(target, covered_amount)
            if hasattr(target, "threads")
            else covered_amount
        )
        if effective <= 0:
            return 0
        # The tick is a flat amount (#5424): its level is read back from the damage ranges
        # and the target's toughness mitigates it, as it does any hit. The target's
        # damage-type resistance (condition and gift-thread) counts in that toughness.
        fight = round_ctx.participant if isinstance(round_ctx, CombatRoundContext) else None
        return mitigate_flat_damage(
            effective,
            sheet,
            damage_type=resolved_damage_type(damage_type),
            encounter=fight.encounter if fight is not None else None,
        )


def _apply_round_tick_damage_to_opponent(
    opponent: CombatOpponent,
    result: RoundTickResult,
) -> None:
    """Apply a tick's DoT damage to an active CombatOpponent (#4572).

    An NPC opponent's health lives on the CombatOpponent row (it may have a sheet, but
    hits and defeat read the row). Each (damage_type, amount) goes through
    ``apply_damage_to_opponent``, which handles defeat. The amount is flat, with no damage
    level for the opponent's toughness to mitigate (#5424), so its level is read back from the
    damage ranges and the tick meets the opponent's toughness (``flat=True``). Like PC DoT,
    the tick skips the probing counter (``probes=False``), the
    DAMAGE_PRE_APPLY band (``bypass_pre_apply``) and condition-damage interactions
    (``skip_condition_interactions``): it is not a blow to intercept, and the PC tick
    runs none either.
    """
    from world.combat.constants import OpponentStatus  # noqa: PLC0415
    from world.combat.services.damage.interception import (  # noqa: PLC0415
        apply_damage_to_opponent,
    )

    for damage_type, amount in result.damage_dealt:
        if amount <= 0:
            continue
        apply_damage_to_opponent(
            opponent,
            amount,
            probes=False,
            bypass_pre_apply=True,
            skip_condition_interactions=True,
            damage_type=damage_type,
            flat=True,
        )
        if opponent.status != OpponentStatus.ACTIVE:
            break


def tick_round_for_targets(
    targets: Iterable[ObjectDB],  # noqa: OBJECTDB_PARAM
    *,
    timing: Literal["start", "end"] = ROUND_TICK_END,
    spared: frozenset[int] = frozenset(),
    peril_held: frozenset[int] = frozenset(),
) -> None:
    """Apply one round's worth of per-target effects for a set of targets.

    Shared by combat resolve_round/begin_declaration_phase and non-combat scene-round
    resolution so DoT, rounds_remaining/stage countdown, and bleed-out advance through
    one code path. Empty ``targets`` is a no-op — the primitive behind AFK-safety
    (no participants -> no tick). ``timing`` is "start" or "end".

    Nobody dies because their player is away (#5664): ``spared`` holds the ids of targets
    who took no action, so a fall that lands on them stops at 1 health, and ``peril_held``
    the ids whose bleed-out does not advance on this tick.
    """
    from world.conditions.services import process_round_end, process_round_start  # noqa: PLC0415

    # Once each: a player who fights another is there as a fighter and as a body to hit (#5770).
    target_list = list({t.pk: t for t in targets if t is not None}.values())
    for target in target_list:
        if timing == ROUND_TICK_START:
            result = process_round_start(target)
        else:
            result = process_round_end(target)
        _apply_round_tick_damage(target, result)
    if timing == ROUND_TICK_END:
        _tick_round_end_for_targets(target_list, spared=spared, peril_held=peril_held)


# OBJECTDB_PARAM kept: mirrors tick_round_for_targets' own signature — a round tick
# spans every kind of object that can occupy a room, not just characters.
def _tick_round_end_for_targets(
    target_list: list[ObjectDB],  # noqa: OBJECTDB_PARAM
    *,
    spared: frozenset[int],
    peril_held: frozenset[int],
) -> None:
    """The end-of-round half of the tick: bleed-out, collapse, plummet, room expiry."""
    from world.fatigue.services import tick_fatigue_collapse_for_targets  # noqa: PLC0415

    for target in target_list:
        try:
            sheet = target.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            continue
        if target.pk not in peril_held:
            advance_bleed_out(sheet)
        # #2287: unconscious characters get one free wake roll per round.
        attempt_wake(sheet, in_combat_tick=True)
    # Non-cast over-capacity exhaustion collapse (acute tier, #520 Phase 5).
    tick_fatigue_collapse_for_targets(target_list)
    # Action-driven plummet descent + impact (#1228). Function-local import
    # avoids a circular import (positioning -> vitals).
    from world.areas.positioning.plummet import advance_plummet  # noqa: PLC0415

    advance_plummet(target_list, spared=spared)
    _expire_room_round_effects(target_list)


# OBJECTDB_PARAM kept: the same round-tick target list as above — any object type
# may be present in a ticking room.
def _expire_room_round_effects(target_list: list[ObjectDB]) -> None:  # noqa: OBJECTDB_PARAM
    """Per-round expiry in each distinct room the targets occupy.

    #2019: conjured obstacles + zone hazards. #2209: ramparts ride the same tick.
    """
    from world.areas.positioning.services import (  # noqa: PLC0415
        expire_obstacle_rounds,
        expire_rampart_rounds,
    )
    from world.room_features.trap_services import tick_zone_hazards  # noqa: PLC0415

    rooms_seen: set[int] = set()
    for target in target_list:
        room = target.db_location
        if room is not None and room.id not in rooms_seen:
            rooms_seen.add(room.id)
            expire_obstacle_rounds(room)
            expire_rampart_rounds(room)
            tick_zone_hazards(room)
