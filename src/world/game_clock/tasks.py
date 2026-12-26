"""Periodic task definitions for the game clock scheduler."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from functools import partial
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from django.db import models, transaction

from world.game_clock.task_registry import (
    CronDefinition,
    CronPhase,
    FrequencyType,
    register_task,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from world.conditions.models import ConditionInstance

logger = logging.getLogger("world.game_clock.tasks")


def aging_birthday_tick_task() -> None:
    """IC-daily: advance matured_years for birthdays in the elapsed IC window (#2756).

    The window starts at this task's own last IC run (AFK-safe range query —
    a downtime gap or a staff time skip simply processes the whole elapsed
    range), falling back to one IC day on the very first run.
    """
    from world.game_clock.models import ScheduledTaskRecord
    from world.game_clock.services import get_ic_now
    from world.vitals.aging import run_birthday_tick

    ic_now = get_ic_now()
    if ic_now is None:
        return
    record = ScheduledTaskRecord.objects.filter(task_key="aging.birthday_tick").first()
    ic_start = (
        record.last_ic_run_at
        if record is not None and record.last_ic_run_at is not None
        # The first day of year 1 has no day before it.
        else ic_now - min(timedelta(days=1), ic_now - datetime.min.replace(tzinfo=ic_now.tzinfo))
    )
    aged = run_birthday_tick(ic_start=ic_start, ic_end=ic_now)
    if aged:
        # Static message only: CodeQL's clear-text-logging heuristic treats any
        # value flowing out of a *birthday*-named function as private data.
        logger.info("Birthday tick: characters aged this window.")


def aging_decline_check_task() -> None:
    """IC-monthly: old-age stamina checks deepen Frailty past decline age (#2756)."""
    from world.game_clock.services import get_ic_now
    from world.vitals.aging import run_decline_checks

    ic_now = get_ic_now()
    if ic_now is None:
        return
    checked = run_decline_checks(ic_now=ic_now)
    if checked:
        logger.info("Aging decline: %d characters checked.", checked)


def aging_death_sweep_task() -> None:
    """IC-daily: resolve dying windows whose IC deadline has passed (#2756)."""
    from world.game_clock.services import get_ic_now
    from world.vitals.aging import run_death_sweep

    ic_now = get_ic_now()
    if ic_now is None:
        return
    deaths = run_death_sweep(ic_now=ic_now)
    if deaths:
        logger.info("Old-age death sweep: %d deaths resolved.", deaths)


def weekly_rollover_task() -> None:
    """Unified weekly rollover: advance GameWeek then run all weekly processors.

    This is the single orchestrator for all weekly systems. It:
    1. Advances the GameWeek (closes current, creates next)
    2. Processes votes → XP for the closed week
    3. Pays the development a card gives for the closed week's tagged checks (#5381)
    4. Generates new random scene targets
    5. Processes skill development audit + rust
    6. Resets journal weekly XP trackers
    7. Turns ties' weekly AP allocations into depth (#3957)
    8. Applies weekly AP regeneration

    Some weekly tasks are also registered on their own and are safe to repeat. The AP
    regeneration is not: it is paid here only (#5828).
    """
    from world.game_clock.week_services import advance_game_week

    try:
        new_week = advance_game_week()
    except Exception:
        logger.exception("Failed to advance game week")
        return

    logger.info("Weekly rollover: advanced to %s", new_week)

    # Process each weekly system, catching errors individually so one
    # failure doesn't block the others.
    processors = [
        ("nomination XP", _run_nomination_processing),
        # After the nominations: a card's development counts the week's nominations.
        ("tagged check development", _run_tagged_development),
        ("random scene generation", _run_random_scene_generation),
        ("skill development", _run_skill_development),
        ("journal weekly reset", batch_journal_weekly_reset),
        ("relationship depth", _run_relationship_depth),
        ("AP weekly regen", batch_ap_weekly_regen),
        ("weekly economy", _run_weekly_economy),
        ("domain food consumption", _run_domain_food_consumption),
        ("house stature recompute", _run_stature_tick),
        ("predator menace", _run_predator_menace),
        ("affliction outbreaks", _run_affliction_tick),
        ("domain crisis wait rolls", _run_crisis_wait_tick),
        ("crisis generation", _run_crisis_generation_tick),
        ("domain edict upkeep", _run_edict_weekly_tick),
        ("social engagement kudos grant", _run_social_engagement_grant),
        ("idle table summary", _run_idle_table_summary),
        ("fashion showcase settlement", _run_fashion_settlement),
    ]

    _run_each("Weekly rollover", processors)


def _run_each(label: str, jobs: list[tuple[str, Callable[[], object]]]) -> set[str]:
    """Run every job, so one failure does not block the others. Returns the names that failed."""
    failed: set[str] = set()
    for name, job in jobs:
        try:
            job()
            logger.info("%s: %s complete", label, name)
        except Exception:
            logger.exception("%s: %s failed", label, name)
            failed.add(name)
    return failed


def _run_fashion_settlement() -> None:
    """Settle the week's cachet-staked showings + decay vogue momentum (#2907)."""
    from world.items.services.fashion_showcase import settle_fashion_showings

    settle_fashion_showings()


def _run_weekly_economy() -> None:
    from world.currency.services import run_weekly_economy

    run_weekly_economy()


def _run_domain_food_consumption() -> None:
    from world.agriculture.services import domain_consumption_tick

    domain_consumption_tick()


def _run_crisis_wait_tick() -> None:
    """Weekly self-resolve/worsen rolls for consciously-ignored crises (#2238)."""
    from world.societies.houses.crisis_services import crisis_wait_tick

    crisis_wait_tick()


def _run_stature_tick() -> None:
    """Weekly House Stature pass (#3091): recompute, rank, drift, converge, band.

    Runs after the economy (fresh treasuries/streams) and before crisis
    generation, so predation reads this week's bands.
    """
    from world.societies.houses.stature_services import weekly_stature_tick

    weekly_stature_tick()


def _run_predator_menace() -> None:
    """Weekly predator ladder tick (#3093): spawn, stalk, pressure, escalate.

    After stature (prey selection reads fresh perceived totals), before the
    crisis wait/generation ticks (raid crises join the same weekly cadence).
    """
    from world.predators.services import weekly_menace_tick

    weekly_menace_tick()


def _run_affliction_tick() -> None:
    """Weekly Affliction pass (#3093): convert signs, mint new dread, spread."""
    from world.predators.services import weekly_affliction_tick

    weekly_affliction_tick()


def _run_crisis_generation_tick() -> None:
    """Weekly ambient threat/opportunity spawner (#2837) — the content pump."""
    from world.societies.houses.crisis_services import crisis_generation_tick

    crisis_generation_tick()


def _run_edict_weekly_tick() -> None:
    """Weekly unrest/upkeep from each domain's standing edict (#2842)."""
    from world.societies.proclamations import edict_weekly_tick

    edict_weekly_tick()


def _run_idle_table_summary() -> None:
    """Log a summary of idle GM tables for staff awareness (#2004)."""
    from world.gm.services import idle_tables

    tables = list(idle_tables())
    if not tables:
        return
    names = ", ".join(f"{t.name} (GM: {t.gm.account.username})" for t in tables)
    logger.info("Idle table summary: %d idle table(s): %s", len(tables), names)


def _run_social_engagement_grant() -> None:
    from world.progression.services.engagement import grant_social_engagement_kudos

    grant_social_engagement_kudos()


def _run_nomination_processing() -> None:
    from world.progression.services.nomination_processing import (
        weekly_nomination_processing_task,
    )

    weekly_nomination_processing_task()


def _run_tagged_development() -> None:
    """Pay the development a card gives for the week's successful rolls about a like or a
    struggle (#5381 ruling 53)."""
    from world.quirks.rewards import weekly_tagged_development_task

    weekly_tagged_development_task()


def _run_random_scene_generation() -> None:
    from world.progression.services.random_scene import weekly_random_scene_generation_task

    weekly_random_scene_generation_task()


def _run_skill_development() -> None:
    from world.progression.services.skill_development import weekly_skill_development_task

    weekly_skill_development_task()


def _fetch_ap_modifier_map(
    target_names: list[str],
) -> tuple[dict[int, dict[int, int]], dict[str, int]]:
    """Fetch AP ModifierTarget instances by name and batch-aggregate their values.

    Uses ModifierTarget.objects.get() for SharedMemoryModel cache hits.
    Returns (modifier_lookup, target_pk_map) where:
      - modifier_lookup: {object_db_id: {target_pk: total_value}}
      - target_pk_map: {target_name: target_pk}
    Returns empty dicts if any target doesn't exist (no modifiers configured yet).
    """
    from world.mechanics.models import CharacterModifier, ModifierTarget

    targets: list[ModifierTarget] = []
    target_pk_map: dict[str, int] = {}
    for name in target_names:
        try:
            target = ModifierTarget.objects.get(name=name)
        except ModifierTarget.DoesNotExist:
            return {}, {}
        targets.append(target)
        target_pk_map[name] = target.pk

    mod_lookup = CharacterModifier.objects.totals_by_character_for_targets(targets)
    return mod_lookup, target_pk_map


def _select_pools_to_regen(  # noqa: PLR0913 - regen computation needs full pool context
    pools: list,
    *,
    base_regen: int,
    locked_character_ids: set[int],
    mod_lookup: dict,
    regen_pk: int | None,
    max_pk: int | None,
) -> list:
    """Apply effective regen to each eligible pool and collect those that changed.

    Skips protagonism-locked characters and pools already at/over their
    effective maximum or with zero effective regen. Mutates ``pool.current``
    in place on the pools that regenerate and returns that list.
    """
    to_update = []
    for pool in pools:
        if pool.character_id in locked_character_ids:
            continue

        mods = mod_lookup.get(pool.character_id, {})
        effective_regen = max(0, base_regen + (mods.get(regen_pk, 0) if regen_pk else 0))
        effective_max = max(1, pool.maximum + (mods.get(max_pk, 0) if max_pk else 0))

        if pool.current >= effective_max or effective_regen == 0:
            continue

        pool.current = min(effective_max, pool.current + effective_regen)
        to_update.append(pool)
    return to_update


def _apply_ap_regen(regen_target_name: str, base_regen: int, *, stamp_daily: bool = False) -> int:
    """Shared batch regen logic for daily and weekly AP regeneration.

    Fetches all pools, computes per-character effective regen/max with modifiers,
    and bulk-updates in 3 queries total. Returns the number of pools updated.

    Protagonism-locked characters (terminal corruption stage 5) are skipped
    silently — their AP does not regenerate while subsumed.

    With ``stamp_daily``, regenerated pools also get ``last_daily_regen``
    set to now (admin-display field; the scheduler's ScheduledTaskRecord
    remains the authoritative timing record).
    """
    from django.utils import timezone

    from world.action_points.models import ActionPointPool
    from world.conditions.models import ConditionInstance

    pools = list(ActionPointPool.objects.all())
    if not pools:
        return 0

    # Resolve the set of character ObjectDB PKs whose sheet is protagonism-locked.
    # One query: ConditionInstance rows where the target is at stage 5 of a Corruption condition.
    locked_character_ids: set[int] = set(
        ConditionInstance.objects.filter(
            condition__corruption_resonance__isnull=False,
            current_stage__stage_order=5,
        ).values_list("target_id", flat=True)
    )

    mod_lookup, pks = _fetch_ap_modifier_map([regen_target_name, "ap_maximum"])
    regen_pk = pks.get(regen_target_name)
    max_pk = pks.get("ap_maximum")

    to_update: list[ActionPointPool] = _select_pools_to_regen(
        pools,
        base_regen=base_regen,
        locked_character_ids=locked_character_ids,
        mod_lookup=mod_lookup,
        regen_pk=regen_pk,
        max_pk=max_pk,
    )

    if to_update:
        fields = ["current"]
        if stamp_daily:
            now = timezone.now()
            for pool in to_update:
                pool.last_daily_regen = now
            fields.append("last_daily_regen")
        ActionPointPool.objects.bulk_update_with_reason(
            to_update,
            fields,
            batch_size=500,
            reason="issue #3817: intentional bulk write",
        )
    return len(to_update)


def batch_ap_daily_regen() -> None:
    """Apply daily AP regen to all character pools.

    The scheduler's ``ScheduledTaskRecord.last_run_at`` is the authoritative
    timing record; the pool-level ``last_daily_regen`` stamped here is for
    admin display only.
    """
    from world.action_points.models import ActionPointConfig

    base_regen = ActionPointConfig.get_daily_regen()
    count = _apply_ap_regen("ap_daily_regen", base_regen, stamp_daily=True)
    logger.info("AP daily regen: %d pools regenerated", count)


def batch_ap_weekly_regen() -> None:
    """Apply weekly AP regen to all character pools.

    Paid by ``weekly_rollover_task`` alone: a second job of its own paid it twice
    (#5828). There is no per-pool weekly timestamp (unlike ``last_daily_regen`` which
    exists for admin display of daily regen history).
    """
    from world.action_points.models import ActionPointConfig

    base_regen = ActionPointConfig.get_weekly_regen()
    count = _apply_ap_regen("ap_weekly_regen", base_regen)
    logger.info("AP weekly regen: %d pools regenerated", count)


def batch_journal_weekly_reset() -> None:
    """Reset stale weekly journal XP trackers for non-current game weeks."""
    from world.game_clock.week_services import get_current_game_week
    from world.journals.models import WeeklyJournalXP

    current_week = get_current_game_week()
    count = (
        WeeklyJournalXP.objects.exclude(game_week=current_week)
        .filter(
            models.Q(posts_this_week__gt=0)
            | models.Q(praised_this_week=True)
            | models.Q(was_praised_this_week=True)
            | models.Q(retorted_this_week=True)
            | models.Q(was_retorted_this_week=True),
        )
        .update_with_reason(
            reason="issue #3817: intentional atomic write",
            posts_this_week=0,
            praised_this_week=False,
            was_praised_this_week=False,
            retorted_this_week=False,
            was_retorted_this_week=False,
            game_week=current_week,
        )
    )
    logger.info("Journal weekly reset: %d trackers reset", count)


def _run_relationship_depth() -> None:
    """Turn every tie's weekly AP allocation into depth (#3957)."""
    from world.relationships.services import process_weekly_relationship_allocations

    count = process_weekly_relationship_allocations()
    logger.info("Relationship depth: %d allocations processed", count)


def batch_form_expiration_cleanup() -> None:
    """Delete expired real-time temporary form changes."""
    from django.utils import timezone

    from world.forms.models import DurationType, TemporaryFormChange

    count, _ = TemporaryFormChange.objects.filter(
        duration_type=DurationType.REAL_TIME,
        expires_at__lt=timezone.now(),
    ).delete()
    logger.info("Form expiration cleanup: %d expired changes deleted", count)


def _end_still_expired(held: list[ConditionInstance], ended: list[int]) -> None:
    """End those of one bearer's ``held`` rows that are expired now, and count them.

    Flows and other requests run between the cleanup's first read and this bearer's turn,
    and may have applied a condition again. The rows are read again and locked, so one that
    has time left is kept.
    """
    from django.utils import timezone

    from world.conditions.models import ConditionInstance
    from world.conditions.services import end_conditions

    with transaction.atomic():
        still = set(
            ConditionInstance.objects.select_for_update()
            .filter(pk__in=[instance.pk for instance in held], expires_at__lt=timezone.now())
            .values_list("pk", flat=True)
        )
        rows = [instance for instance in held if instance.pk in still]
        end_conditions(rows)
    ended.append(len(rows))


def batch_condition_expiration_cleanup() -> None:
    """Delete expired time-based conditions."""
    from django.utils import timezone

    from world.conditions.constants import DurationType
    from world.conditions.models import ConditionInstance

    expired = list(
        ConditionInstance.objects.filter(
            expires_at__lt=timezone.now(),
        )
        # Allegiance holds are owned by combat.lapsed_allegiance_sweep (#4091),
        # which fires the removal event the bulk delete would drop.
        .filter(condition__sets_allegiance="")
        # Converted ROUNDS rows (#4120) are owned by conditions.settled_effects_tick,
        # the same way allegiance rows are owned by the lapse sweep: it removes them
        # through remove_condition so the teardown fires.
        .exclude(condition__default_duration_type=DurationType.ROUNDS)
        # Everything the after-effects read off a row, so that none of them queries per row.
        .select_related(
            "condition",
            "condition__category",
            "target__db_location",
            "target__sheet_data",
            "source_character",
            "source_technique",
        )
    )
    by_bearer: dict[str, list[ConditionInstance]] = defaultdict(list)
    for instance in expired:
        by_bearer[f"bearer {instance.target_id}"].append(instance)
    # One bearer at a time, each in its own transaction: an authored flow that fails on one
    # removal keeps that bearer's conditions for the next run and nobody else's.
    ended: list[int] = []
    _run_each(
        "Condition expiration cleanup",
        [(name, partial(_end_still_expired, held, ended)) for name, held in by_bearer.items()],
    )
    logger.info("Condition expiration cleanup: %d expired conditions deleted", sum(ended))


def batch_relationship_temp_condition_cleanup() -> None:
    """Delete expired temporary relationship-conditions (Very Attracted drop-off) (#1697)."""
    from django.utils import timezone

    from world.relationships.models import TemporaryRelationshipCondition

    count, _ = TemporaryRelationshipCondition.objects.filter(
        expires_at__lt=timezone.now(),
    ).delete()
    logger.info("Relationship temp-condition cleanup: %d expired rows deleted", count)


def abandon_stale_ceremonies() -> None:
    """Auto-abandon OPEN ceremonies whose container has closed (#2289, Decision 12).

    Bounded per ADR-0131's no-open-ended-timers: an OPEN ceremony is abandoned
    when its linked scene has finished, its linked event has completed or been
    cancelled, or a real day has passed since it opened (the IC-day-rollover
    proxy) — whichever comes first. Abandonment awards nothing and closes the
    funeral ghost container.
    """
    from django.db.models import Q
    from django.utils import timezone

    from world.ceremonies.constants import CeremonyStatus
    from world.ceremonies.models import Ceremony
    from world.ceremonies.services import abandon_ceremony
    from world.events.constants import EventStatus

    cutoff = timezone.now() - timedelta(days=1)
    stale = Ceremony.objects.filter(status=CeremonyStatus.OPEN).filter(
        Q(scene__isnull=False, scene__date_finished__isnull=False)
        | Q(event__isnull=False, event__status__in=[EventStatus.COMPLETED, EventStatus.CANCELLED])
        | Q(opened_at__lt=cutoff)
    )
    count = 0
    for ceremony in stale:
        abandon_ceremony(ceremony=ceremony)
        count += 1
    if count:
        logger.info("Ceremony auto-abandon: %d stale rites closed", count)


def auto_settle_estates() -> None:
    """Settle estates past the window deadline (#1985) — the sweeper door.

    Player-first, timer-backed (spec Decision 2): the funeral and will-reading
    doors get the full window; if nobody acts, the estate resolves on its own
    so one idler never blocks everyone else's RP.
    """
    from django.utils import timezone

    from world.estates.constants import SettlementDoor, SettlementStatus
    from world.estates.models import EstateSettlement
    from world.estates.services import execute_settlement

    due = EstateSettlement.objects.filter(
        status=SettlementStatus.PENDING,
        deadline__lt=timezone.now(),
    ).select_related("character_sheet")
    count = 0
    for settlement in due:
        execute_settlement(settlement.character_sheet, via=SettlementDoor.AUTO)
        count += 1
    if count:
        logger.info("Estate sweeper: %d settlements executed", count)


def auto_retire_dead_characters() -> None:
    """Auto-retire dead characters past the grace window (#2287).

    The no-staff-needed backstop of the death off-ramp: a dead character whose
    player never fires ``retire`` is released ``auto_retire_days`` after death.
    """
    from django.utils import timezone

    from world.vitals.constants import CharacterLifeState
    from world.vitals.models import CharacterVitals
    from world.vitals.services import get_vitals_consequence_config, retire_character

    config = get_vitals_consequence_config()
    cutoff = timezone.now() - timedelta(days=config.auto_retire_days)
    stale = CharacterVitals.objects.filter(
        life_state=CharacterLifeState.DEAD,
        retired_at__isnull=True,
        died_at__lt=cutoff,
    ).select_related("character_sheet")
    count = 0
    for vitals in stale:
        retire_character(vitals.character_sheet)
        count += 1
    if count:
        logger.info("Auto-retire: %d dead characters released", count)


def _register_tasking_tasks() -> None:
    """Register the #2820 org-task resolution + listener sweeps."""
    from world.tasking.listener_services import listener_sweep
    from world.tasking.services import resolve_due_tasks

    register_task(
        CronDefinition(
            task_key="tasking.resolve_due_tasks",
            callable=resolve_due_tasks,
            interval=timedelta(hours=1),
            description=(
                "#2820: resolve ASSIGNED org tasks whose deadline passed — the "
                "agent's offscreen check, outcome-route payouts, and the "
                "template's ADR-0092 risk pool."
            ),
        )
    )
    register_task(
        CronDefinition(
            task_key="tasking.listener_sweep",
            callable=listener_sweep,
            interval=timedelta(days=7),
            description=(
                "#2820 phase 3: weekly listener accrual — buzz from the posted "
                "room's mechanical residue (scenes, minted secrets; never "
                "prose), harvests banked at threshold."
            ),
        )
    )
    from world.npc_services.staffing import refill_staffing_sweep

    register_task(
        CronDefinition(
            task_key="staffing.weekly_refill",
            callable=refill_staffing_sweep,
            interval=timedelta(days=7),
            description=(
                "#2827 phase 1: re-ensure venue baseline crews — vacated slots "
                "(extracted workers) refill with fresh faceless hires."
            ),
        )
    )


def _register_external_app_tasks() -> None:
    """Per-app task aggregators — each app owns its own registrations.

    #676 Phase A: renown decay (societies). #514 Outfits Phase C: trendsetter
    ceremony + vogue-momentum decay (items). #2846: sunlight reconcile
    (species — stationary dawn pickup + escalation). #3760: PoseSubmission
    idempotency-ledger cleanup (scenes). #4333: held pledge answers (worship).
    #3289: missive arrival sweep (messengers).
    #3299: channel history pruning (channels).
    """
    from world.channels.tasks import register_all_tasks as register_channels_tasks
    from world.items.tasks import register_all_tasks as register_fashion_tasks
    from world.messengers.tasks import register_all_tasks as register_missive_tasks
    from world.scenes.tasks import register_all_tasks as register_scenes_tasks
    from world.societies.tasks import register_all_tasks as register_renown_tasks
    from world.species.tasks import register_all_tasks as register_species_tasks
    from world.worship.tasks import register_all_tasks as register_worship_tasks

    register_renown_tasks()
    register_fashion_tasks()
    register_species_tasks()
    register_scenes_tasks()
    register_worship_tasks()
    register_missive_tasks()
    register_channels_tasks()


def register_all_tasks() -> None:
    """Register all periodic tasks with the scheduler."""
    register_task(
        CronDefinition(
            task_key="ap.daily_regen",
            callable=batch_ap_daily_regen,
            interval=timedelta(hours=24),
            description="Apply daily AP regeneration.",
        )
    )
    register_task(
        CronDefinition(
            task_key="journals.weekly_reset",
            callable=batch_journal_weekly_reset,
            interval=timedelta(hours=24),
            description="Batch-reset stale weekly journal XP trackers.",
        )
    )
    register_task(
        CronDefinition(
            task_key="relationships.depth",
            callable=_run_relationship_depth,
            interval=timedelta(hours=24),
            description="Turn weekly AP allocations into relationship depth.",
        )
    )
    register_task(
        CronDefinition(
            task_key="forms.expiration_cleanup",
            callable=batch_form_expiration_cleanup,
            interval=timedelta(hours=1),
            description="Delete expired real-time temporary form changes.",
        )
    )
    register_task(
        CronDefinition(
            task_key="conditions.expiration_cleanup",
            callable=batch_condition_expiration_cleanup,
            interval=timedelta(hours=1),
            description="Delete expired time-based conditions.",
        )
    )
    register_task(
        CronDefinition(
            task_key="relationships.temp_condition_cleanup",
            callable=batch_relationship_temp_condition_cleanup,
            interval=timedelta(hours=1),
            description="Delete expired temporary relationship-conditions (Very Attracted).",
        )
    )

    from world.secrets.gossip import gossip_decay_tick

    register_task(
        CronDefinition(
            # Decay regional gossip heat toward the floor (#1572). Cadence is a PLACEHOLDER —
            # the spec's intent is ~1 per IC day; 24h-real matches the other daily sweeps and
            # is tunable in Apostate's later magnitude pass.
            task_key="secrets.gossip_decay",
            callable=gossip_decay_tick,
            interval=timedelta(hours=24),
            description="Decay regional gossip heat by 1 toward the floor (#1572).",
        )
    )

    from world.justice.services import heat_decay_tick

    register_task(
        CronDefinition(
            # Decay persona pursuit heat toward zero and drop cold rows (#1765).
            # Cadence + magnitude are PLACEHOLDER for the tuning pass.
            task_key="justice.heat_decay",
            callable=heat_decay_tick,
            interval=timedelta(hours=24),
            description="Decay persona pursuit heat toward zero (#1765).",
        )
    )

    from world.scenes.tasks import block_finalize_task

    register_task(
        CronDefinition(
            task_key="scenes.block_finalize",
            callable=block_finalize_task,
            interval=timedelta(hours=1),
            description="Finalize player blocks whose lift grace period has elapsed (#1278).",
        )
    )

    from world.projects.services import scan_active_projects

    register_task(
        CronDefinition(
            task_key="projects.lifecycle_tick",
            callable=scan_active_projects,
            interval=timedelta(minutes=15),
            description=(
                "Scan ACTIVE Projects; transition completion-ready ones to RESOLVING. "
                "Interval is tunable; final cadence likely per-IC-day post-balance pass."
            ),
        )
    )

    from world.missions.services.cron import (
        apply_mission_reward_batch,
        resolve_expired_group_votes,
    )

    register_task(
        CronDefinition(
            task_key="missions.reward_batch",
            callable=apply_mission_reward_batch,
            interval=timedelta(hours=1),
            description=(
                "Apply queued POST_CRON mission rewards (LP/Resonance). Phase "
                "5b.2 stub-seals both grant entry points pending payload "
                "enrichment — see DESIGN §13.3."
            ),
        )
    )

    register_task(
        CronDefinition(
            task_key="missions.group_vote_sweep",
            callable=resolve_expired_group_votes,
            interval=timedelta(minutes=2),
            description=(
                "#1036 backstop: resolve group-decision nodes whose vote window "
                "elapsed with the party gone (the play surface resolves the common "
                "case lazily on access). Cheap when nothing is expired."
            ),
        )
    )

    _register_tasking_tasks()

    _register_external_app_tasks()

    _register_weekly_money_tasks()

    # #1930: Weekly mothball sweep — long owner inactivity hides a
    # building from the grid and freezes its upkeep/condition accrual;
    # the owner's return restores it.
    from world.buildings.mothball_services import sweep_building_mothballs

    register_task(
        CronDefinition(
            task_key="buildings.mothball_sweep",
            callable=sweep_building_mothballs,
            interval=timedelta(days=7),
            description=(
                "Weekly mothball sweep: hide buildings whose owners have "
                "been inactive 90+ days (freeze accrual); restore them on "
                "the owner's return."
            ),
        )
    )

    _register_fatigue_tasks()

    _register_combat_tasks()
    _register_settled_effects_task()

    from world.conditions.services import batch_chronic_effect_tick, decay_all_conditions_tick
    from world.locations.tasks import decayed_modifier_cleanup_task
    from world.magic.services.anima import anima_regen_tick
    from world.magic.services.gain import resonance_daily_tick, resonance_weekly_settlement_tick

    register_task(
        CronDefinition(
            task_key="locations.decayed_modifier_cleanup",
            callable=decayed_modifier_cleanup_task,
            interval=timedelta(hours=24),
            description="Delete LocationStatModifier rows that have decayed to zero.",
        )
    )
    register_task(
        CronDefinition(
            task_key="magic.anima_regen_daily",
            callable=anima_regen_tick,
            interval=timedelta(hours=24),
            description=(
                "Daily anima pool regeneration (skips engaged characters, "
                "blocks_anima_regen stages, and appetite holders #2853)."
            ),
        )
    )
    from world.magic.services.appetites import appetite_daily_tick, appetite_weekly_tick

    register_task(
        CronDefinition(
            task_key="magic.appetite_daily",
            callable=appetite_daily_tick,
            interval=timedelta(hours=24),
            phase=CronPhase.DRAIN,
            description="Daily appetite upkeep drains (vampires, shades) + glut decay (#3001).",
        )
    )
    register_task(
        CronDefinition(
            task_key="magic.appetite_weekly",
            callable=appetite_weekly_tick,
            interval=timedelta(days=7),
            anchor_weekday=0,
            anchor_hour_utc=5,
            phase=CronPhase.DRAIN,
            description="Weekly appetite upkeep drains (no authored rows since #3001 went daily).",
        )
    )
    register_task(
        CronDefinition(
            task_key="conditions.decay_daily",
            callable=decay_all_conditions_tick,
            interval=timedelta(hours=24),
            description="Passive decay for conditions with passive_decay_per_day > 0.",
        )
    )
    register_task(
        CronDefinition(
            task_key="conditions.chronic_daily",
            callable=batch_chronic_effect_tick,
            interval=timedelta(hours=24),
            description="Long-term capped chronic-effect damage (slow poison, etc.).",
        )
    )
    register_task(
        CronDefinition(
            task_key="magic.resonance_daily",
            callable=resonance_daily_tick,
            interval=timedelta(hours=24),
            description="Daily resonance trickle (residence + outfit stub).",
        )
    )
    register_task(
        CronDefinition(
            task_key="magic.resonance_weekly_settlement",
            callable=resonance_weekly_settlement_tick,
            interval=timedelta(days=7),
            description=(
                "Weekly pose-endorsement settlement. Idempotent — only sheets with "
                "unsettled endorsements are processed."
            ),
        )
    )

    from world.skills.services import run_weekly_skill_cron

    register_task(
        CronDefinition(
            task_key="skills.weekly_training",
            callable=run_weekly_skill_cron,
            interval=timedelta(days=7),
            anchor_weekday=0,
            anchor_hour_utc=5,
            description=(
                "Process deliberate skill-training allocations. Rust is applied once a week "
                "by the rollover's skill development pass."
            ),
        )
    )

    from world.magic.services.sanctum_cron import sanctum_resonance_generation_tick

    register_task(
        CronDefinition(
            task_key="sanctum.resonance_generation_tick",
            callable=sanctum_resonance_generation_tick,
            interval=timedelta(hours=24),
            description=(
                "Pay per-day Sanctum resonance income to woven weavers. Reads "
                "effective_value(room, resonance) for the cascade-summed pool "
                "× LEVEL_MULTIPLIERS[level-1] × K. Plan 4 §F."
            ),
        )
    )

    _register_room_ward_upkeep_task()

    _register_daily_world_tasks()

    # Unified weekly rollover — orchestrates all weekly systems in sequence.
    # Advances the GameWeek, then processes votes, random scenes, skills,
    # journals, relationships, and AP regen.
    register_task(
        CronDefinition(
            task_key="weekly_rollover",
            callable=weekly_rollover_task,
            interval=timedelta(days=7),
            # Sunday midnight EST (= Monday 05:00 UTC) — the Arx 1 rollover
            # moment, per Apostate's #932 ruling. EST fixed (no DST shift).
            anchor_weekday=0,
            anchor_hour_utc=5,
            # #2609: income lands before upkeep drains (ADR-0150).
            phase=CronPhase.ECONOMY,
            description="Weekly rollover: advance GameWeek and process all weekly systems.",
        )
    )
    # Lazy import: weather depends on game_clock.services, so import the callable here rather
    # than at module top to avoid an import cycle at registration time.
    from world.weather.tasks import roll_and_echo_weather

    _register_late_tasks(roll_and_echo_weather)


def _register_weekly_money_tasks() -> None:
    """Register the anchored weekly-money tasks that must run in band order.

    All three share the Sunday-rollover anchor and are ordered by ``CronPhase``
    (ADR-0150): building upkeep (UPKEEP) drains after income lands, and the
    Somehow Always Broke drain (#2613) runs in two bands around it — SNAPSHOT
    records each holder's opening balance BEFORE income, then DRAIN empties the
    purse down to just this week's income AFTER upkeep has paid. Extracted from
    ``register_all_tasks`` to keep it under the ruff PLR0915 statement limit.
    """
    # #1930: Weekly building-upkeep sweep — deducts upkeep from owner wallets;
    # misses accrue bounded arrears then slide the condition tier.
    from world.buildings.upkeep_services import apply_weekly_upkeep_all_buildings
    from world.currency.services import run_purse_drains, snapshot_purse_drains

    register_task(
        CronDefinition(
            task_key="buildings.weekly_upkeep",
            callable=apply_weekly_upkeep_all_buildings,
            interval=timedelta(days=7),
            # #2609: shares the rollover's anchor so upkeep and the economy
            # pass fall due in the same tick, and sits in UPKEEP so it drains
            # AFTER income lands (see ADR-0150). Both halves are required —
            # a phase only orders tasks that are already due together.
            anchor_weekday=0,
            anchor_hour_utc=5,
            phase=CronPhase.UPKEEP,
            description=(
                "Weekly upkeep sweep: all-or-nothing deduction from the "
                "owner wallet; misses accrue capped arrears then slide the "
                "building's condition tier; above-normal tiers dwell-decay."
            ),
        )
    )

    register_task(
        CronDefinition(
            task_key="currency.purse_drain_snapshot",
            callable=snapshot_purse_drains,
            interval=timedelta(days=7),
            anchor_weekday=0,
            anchor_hour_utc=5,
            phase=CronPhase.SNAPSHOT,
            description=(
                "Records each Somehow Always Broke holder's opening purse "
                "balance before weekly income lands."
            ),
        )
    )
    register_task(
        CronDefinition(
            task_key="currency.purse_drains",
            callable=run_purse_drains,
            interval=timedelta(days=7),
            anchor_weekday=0,
            anchor_hour_utc=5,
            phase=CronPhase.DRAIN,
            description=(
                "Drains each Somehow Always Broke holder's purse down to this "
                "week's income, after obligations have paid."
            ),
        )
    )


def _register_justice_sentence_sweep_task() -> None:
    """Register the daily justice sentence sweep (#2378).

    Extracted from ``register_all_tasks`` to keep that function under the
    ruff PLR0915 statement limit.
    """
    from world.justice.sentences import sentence_sweep_tick

    register_task(
        CronDefinition(
            task_key="justice.sentence_sweep",
            callable=sentence_sweep_tick,
            interval=timedelta(hours=24),
            description="Serve brig terms and carry out scheduled terminal sentences (#2378).",
        )
    )


def _register_late_tasks(roll_and_echo_weather: object) -> None:
    """Register summons expiry, weather, area quality, and the justice sweep.

    Extracted from ``register_all_tasks`` to keep that function under the
    ruff PLR0915 statement limit; the justice sentence sweep (#2378) rides
    along here for the same reason rather than growing its own call site.
    """
    _register_justice_sentence_sweep_task()

    from world.npc_services.summons import expire_summonses

    register_task(
        CronDefinition(
            task_key="npc_services.summons_expiry",
            callable=expire_summonses,
            interval=timedelta(minutes=5),
            description=(
                "#2050: expire past-due PENDING summonses. Each expiry counts "
                "as a refusal (affection drop + streak bump). Cheap when nothing "
                "is past due."
            ),
        )
    )
    register_task(
        CronDefinition(
            task_key="weather.roll",
            callable=roll_and_echo_weather,
            # #2845: checked every tick; the task itself no-ops unless the IC
            # time-of-day phase transitioned, so rolls + phase-gated echoes land
            # AT dawn/day/dusk/night boundaries (4/IC day ≈ the old 2h cadence).
            interval=timedelta(minutes=5),
            description="Roll regional weather at IC phase boundaries and echo to rooms.",
        )
    )
    # #2988: same phase-transition trigger as weather (Decision 6 — no second scheduler
    # dimension); frequency variance between a sleepy alley and a bustling market is authored
    # via each AmbientEmit row's weight + cooldown_minutes, not a second cron interval.
    from world.narrative.ambient_texture import (
        AMBIENT_TASK_KEY,
        roll_and_echo_ambient_texture,
    )

    register_task(
        CronDefinition(
            task_key=AMBIENT_TASK_KEY,
            callable=roll_and_echo_ambient_texture,
            interval=timedelta(minutes=5),
            description=(
                "Echo one ambient room-texture line (roaming flavor or a gated risk "
                "telegraph) to each online-occupied room at IC phase boundaries (#2988)."
            ),
        )
    )
    register_task(
        CronDefinition(
            task_key="vitals.auto_retire",
            callable=auto_retire_dead_characters,
            interval=timedelta(hours=6),
            description="Auto-retire dead characters past the grace window (#2287).",
        )
    )
    register_task(
        CronDefinition(
            task_key="aging.birthday_tick",
            callable=aging_birthday_tick_task,
            interval=timedelta(days=1),
            frequency_type=FrequencyType.IC,
            description="Advance matured_years for IC birthdays in the elapsed window (#2756).",
        )
    )
    register_task(
        CronDefinition(
            task_key="aging.decline_check",
            callable=aging_decline_check_task,
            interval=timedelta(days=30),
            frequency_type=FrequencyType.IC,
            description="IC-monthly old-age stamina checks deepen Frailty (#2756).",
        )
    )
    register_task(
        CronDefinition(
            task_key="aging.death_sweep",
            callable=aging_death_sweep_task,
            interval=timedelta(days=1),
            frequency_type=FrequencyType.IC,
            description="Resolve old-age dying windows past their IC deadline (#2756).",
        )
    )
    register_task(
        CronDefinition(
            task_key="ceremonies.auto_abandon",
            callable=abandon_stale_ceremonies,
            interval=timedelta(hours=1),
            description="Auto-abandon OPEN ceremonies whose container closed (#2289).",
        )
    )
    register_task(
        CronDefinition(
            task_key="estates.auto_settle",
            callable=auto_settle_estates,
            interval=timedelta(hours=1),
            description="Settle estates past the window deadline (#1985).",
        )
    )
    _register_area_quality_decay_task()
    _register_memory_snapshot_task()


def _register_fatigue_tasks() -> None:
    """Register the fatigue regain on the in-character clock (#5381 ruling 56).

    The wipe of all fatigue it replaces ran every 8 real hours (``fatigue.dawn_reset``).
    An in-character task is due when 8 in-character hours have passed since its last run,
    so it does not run while the clock is paused or while a game has no clock, and a
    clock jumped forward runs it once.
    """
    from world.fatigue.constants import REGAIN_INTERVAL_IC_HOURS
    from world.fatigue.tasks import fatigue_regain_task

    register_task(
        CronDefinition(
            task_key="fatigue.regain",
            callable=fatigue_regain_task,
            interval=timedelta(hours=REGAIN_INTERVAL_IC_HOURS),
            frequency_type=FrequencyType.IC,
            description=(
                "Every 8 in-character hours each character regains a share of fatigue "
                "capacity (#5381)."
            ),
        )
    )


def _register_combat_tasks() -> None:
    """Register the combat round timer and the allegiance-lapse sweep (#4091).

    Extracted from ``register_all_tasks`` to keep that function under the
    ruff PLR0915 statement limit.
    """
    from world.combat.tasks import check_and_resolve_timed_encounters
    from world.npc_services.allegiance_outcomes import lapsed_allegiance_sweep

    register_task(
        CronDefinition(
            task_key="combat.timer_check",
            callable=check_and_resolve_timed_encounters,
            interval=timedelta(seconds=30),
            description="Auto-resolve expired timed combat rounds.",
        )
    )
    register_task(
        CronDefinition(
            task_key="combat.lapsed_allegiance_sweep",
            callable=lapsed_allegiance_sweep,
            interval=timedelta(minutes=1),
            phase=CronPhase.CLEANUP,
            description="End charms that ran out with nobody acting; close bind windows (#4091).",
        )
    )


def _register_settled_effects_task() -> None:
    """Register the settled round-effects tick (#4120).

    Extracted from ``register_all_tasks`` to keep that function under the
    ruff PLR0915 statement limit.
    """
    from world.conditions.services import settled_effects_tick

    register_task(
        CronDefinition(
            task_key="conditions.settled_effects",
            callable=settled_effects_tick,
            interval=timedelta(minutes=1),
            phase=CronPhase.CLEANUP,
            description="Tick and expire round-based effects settled after combat (#4120).",
        )
    )


def _register_room_ward_upkeep_task() -> None:
    """Register the daily ward resonance-upkeep tick (#2177).

    Extracted from ``register_all_tasks`` to keep that function under the
    ruff PLR0915 statement limit.
    """
    from world.room_features.services import room_ward_upkeep_tick

    register_task(
        CronDefinition(
            task_key="room_features.ward_upkeep_tick",
            callable=room_ward_upkeep_tick,
            interval=timedelta(hours=24),
            description=(
                "Drain each active RoomWardDetails.resonance_reserve by "
                "level * 5; lapse the ward (stops reacting, not dissolved) "
                "when depleted. #2177."
            ),
        )
    )


def _register_daily_world_tasks() -> None:
    """The daily world tasks: agriculture and roster (#1864, #671), the crown vote (#4061).

    One call from ``register_all_tasks`` keeps that function under the ruff
    PLR0915 statement limit.
    """
    _register_agriculture_tasks()
    _register_crown_tasks()


def _register_crown_tasks() -> None:
    """The underworld crown vote closes on its own clock, daily (#4061)."""
    from world.societies.crown import close_crown_bids

    register_task(
        CronDefinition(
            task_key="societies.crown_bids_close",
            callable=close_crown_bids,
            interval=timedelta(hours=24),
            description="Daily: tally crown bids past their close; a passed one crowns the family.",
        )
    )


def _register_agriculture_tasks() -> None:
    """Register agriculture + roster cron tasks (#1864, #671).

    Extracted from ``register_all_tasks`` to keep that function under the
    ruff PLR0915 statement limit.
    """
    from world.agriculture.services import field_production_tick
    from world.roster.services.activity import sweep_activity_states

    register_task(
        CronDefinition(
            task_key="agriculture.field_production",
            callable=field_production_tick,
            interval=timedelta(hours=24),
            description="Daily Field production: accrue food into uncollected pools.",
        )
    )
    register_task(
        CronDefinition(
            task_key="roster.activity_sweep",
            callable=sweep_activity_states,
            interval=timedelta(days=7),
            description=(
                "Weekly inactivity-detection sweep (#671). Flips activity_state"
                " ACTIVE↔INACTIVE based on decay_tier and expires HIATUS when"
                " activity_state_until has passed."
            ),
        )
    )


def _process_rss_mb() -> int | None:
    """Resident set size of this process in MB, or None where unavailable.

    Reads ``/proc/self/status`` directly rather than shelling out to ``ps``
    (Evennia's own ``conditional_flush`` uses ``os.popen("ps ...")``, which
    spawns a process on every check) or using ``resource.getrusage``, whose
    ``ru_maxrss`` is the PEAK — useless for watching a value climb. Returns
    None off Linux so a Windows dev box logs the cache figures anyway instead
    of raising.
    """
    try:
        with Path("/proc/self/status").open(encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def memory_snapshot_task() -> None:
    """Log idmapper cache size and process RSS so growth is visible (#3200).

    The failure this exists to expose is self-erasing: the cache climbs, the
    game drags, the OOM killer takes the Server, the watchdog restarts it, and
    the restart clears the cache. Afterwards nothing anywhere says memory was
    the cause. A periodic line in the log survives the restart and turns that
    into a readable trend.

    The per-class breakdown is the point of logging cache contents rather than
    RSS alone: RSS says memory grew, the top classes say WHICH model is
    accumulating, which is the first question anyone asks during an incident.
    """
    from evennia.utils.idmapper.models import cache_size

    total, per_class = cache_size()
    rss_mb = _process_rss_mb()
    top = ", ".join(
        f"{name}={count}"
        for name, count in sorted(per_class.items(), key=lambda item: item[1], reverse=True)[:5]
        if count
    )
    logger.info(
        "Memory snapshot: rss=%s idmapper_objects=%d top=[%s]",
        f"{rss_mb}MB" if rss_mb is not None else "unavailable",
        total,
        top or "empty",
    )


def _register_memory_snapshot_task() -> None:
    """Register the periodic memory snapshot (#3200).

    Ten minutes: frequent enough that a leak's slope is visible within an
    evening, infrequent enough that the log stays readable. CLEANUP phase
    because it observes and never mutates, so it should read state after the
    tasks that change it.
    """
    register_task(
        CronDefinition(
            task_key="ops.memory_snapshot",
            callable=memory_snapshot_task,
            interval=timedelta(minutes=10),
            phase=CronPhase.CLEANUP,
            description=(
                "Log process RSS and idmapper cache size (total plus the five "
                "largest classes) so memory growth is visible before the OOM "
                "killer and the watchdog restart erase the evidence. #3200."
            ),
        )
    )


def _register_area_quality_decay_task() -> None:
    """Register the weekly area quality decay/regain tick (#1889)."""
    from world.areas.cleanup_services import cleanup_quality_decay_tick

    register_task(
        CronDefinition(
            task_key="areas.quality_decay",
            callable=cleanup_quality_decay_tick,
            interval=timedelta(days=7),
            description=(
                "Weekly area quality sweep: decay above-normal quality "
                "after CLEANUP_DWELL_DAYS; regain below-normal quality "
                "after CLEANUP_REGAIN_WEEKS. #1889."
            ),
        )
    )
