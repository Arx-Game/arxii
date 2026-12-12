"""Clash-owned contests and adapters to their native condition and wall owners."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError

from world.combat.constants import ClashFlavor, ClashResolution, ClashStatus, LockPcRole
from world.conditions import severity_meters
from world.mechanics.meters import advance, keys as meter_keys, project

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.combat.models import Clash, ClashConfig
    from world.conditions.models import ConditionInstance, ConditionTemplate
    from world.mechanics.meters import Transition


def _key(clash: Clash) -> str:
    return clash.meter_preset or (
        "barrier_break" if clash.flavor == ClashFlavor.BREAK else clash.flavor.lower()
    )


def _facts(clash: Clash) -> dict[str, int]:
    return {"threshold": clash.pc_win_threshold, "opposition": abs(clash.npc_win_threshold or 0)}


def projection(clash: Clash) -> dict | None:
    if clash.grip_id:
        if not clash.grip.condition.is_visible_to_others:
            return None
        return severity_meters.projection(clash.grip)
    if clash.rampart_id:
        wall = clash.rampart
        return project(wall, "rampart", wall.integrity, facts={"maximum": wall.max_integrity})
    return project(clash, _key(clash), clash.progress, facts=_facts(clash))


def lock_round(clash: Clash, number: int) -> None:
    """Serialize on native owner first, then context. Reject stale inputs before spending."""
    from world.areas.positioning.models import Rampart  # noqa: PLC0415
    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    if clash.grip_id:
        grip = (
            ConditionInstance.objects.select_for_update()
            .filter(
                pk=clash.grip_id,
                resolved_at__isnull=True,
                is_suppressed=False,
                awaiting_consent=False,
            )
            .first()
        )
        if grip is None:
            msg = "This grip has ended."
            raise ValidationError(msg)
        clash.grip = grip
    if clash.rampart_id:
        clash.rampart = Rampart.objects.select_for_update().get(pk=clash.rampart_id)
    active = (
        type(clash)
        .objects.select_for_update()
        .filter(
            pk=clash.pk,
            status=ClashStatus.ACTIVE,
            grip_id=clash.grip_id,
            rampart_id=clash.rampart_id,
        )
        .values_list("progress", flat=True)
        .first()
    )
    if active is None or clash.rounds.filter(round_number__gte=number).exists():
        msg = "This clash round is no longer open."
        raise ValidationError(msg)
    clash.progress = active


def _wall(clash: Clash, amount: int) -> tuple[int, ClashResolution | None]:
    from world.areas.positioning.services import damage_rampart, restore_rampart  # noqa: PLC0415

    wall = clash.rampart
    if amount > 0:
        restore_rampart(wall, amount)
    if amount < 0 and damage_rampart(wall, -amount):
        clash.rampart = None
        return 0, ClashResolution.NPC_DECISIVE
    return wall.integrity, None


def _contest(clash: Clash, amount: int) -> tuple[int, ClashResolution | None]:
    grip = clash.grip
    effects = severity_meters.move_grip(grip, "contest", amount, role=clash.lock_pc_role)
    if meter_keys.SECURED in effects:
        won = clash.lock_pc_role == LockPcRole.SUSTAINING
        return grip.severity, ClashResolution.PC_MARGINAL if won else ClashResolution.NPC_MARGINAL
    if grip.resolved_at:
        won = clash.lock_pc_role == LockPcRole.ESCAPING
        return 0, ClashResolution.PC_MARGINAL if won else ClashResolution.NPC_MARGINAL
    return grip.severity, None


def _tier(result: Transition) -> ClashResolution | None:
    return next(
        (ClashResolution(effect) for effect in result.effects if effect in ClashResolution.values),
        None,
    )


def contribute(
    clash: Clash, amount: int, number: int, config: ClashConfig
) -> tuple[int, ClashResolution | None]:
    if clash.grip_id:
        return _contest(clash, amount)
    if clash.rampart_id:
        return _wall(clash, amount)
    result = advance(
        clash,
        _key(clash),
        "contribute",
        clash.progress,
        facts={**_facts(clash), "amount": amount, "decisive": config.decisive_overshoot},
        round_number=number,
        token=f"round-{number}",
        field="progress",
    )
    if not result.allowed:
        msg = "This contribution is no longer available."
        raise ValidationError(msg)
    return int(result.value), _tier(result)


def expire(clash: Clash, number: int) -> ClashResolution | None:
    value = clash.rampart.integrity if clash.rampart_id else clash.progress
    return _tier(
        advance(clash, _key(clash), "expire", value, facts=_facts(clash), round_number=number)
    )


def landed_grip(
    target: ObjectDB, source: ObjectDB, template: ConditionTemplate
) -> ConditionInstance | None:
    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    if not target or not source:
        return None
    return (
        ConditionInstance.objects.select_for_update()
        .filter(
            target=target,
            source_character=source,
            condition=template,
            resolved_at__isnull=True,
            awaiting_consent=False,
            is_suppressed=False,
        )
        .exclude(lock_contexts__status=ClashStatus.ACTIVE)
        .first()
    )
