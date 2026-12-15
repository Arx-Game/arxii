"""The sight capabilities a character holds now (#5423).

A sight is a capability, held as a level on the check curve (``SightCapability``): aura
sight, scar sight, perk sight, true sight, and the aura veil that opposes aura sight. Any
condition can grant one at a level through a ``ConditionCapabilityEffect``: a technique's
cast, a worn item's ``ItemWornCondition``, a species benefit condition or a perk's
condition. A thread grant counts too. A sight lasts as long as the condition that grants it;
a look never uses it up.

``sight_values`` reads one character from her condition handler, the catalog's cached
effect rows and her thread handler, so a repeat read costs nothing (#5403). A distinction's
modifier or a carried item's direct grant on a sight capability is not read here: those
sources are for actions, and a sight reaches a look through a condition.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
import math
from typing import TYPE_CHECKING

from django.db.models import Q
from django.utils import timezone

from world.checks.levels import points_to_level
from world.conditions.constants import SIGHT_CAPABILITY_NAMES, TENTHS_PER_LEVEL, SightCapability
from world.conditions.types import SightValues

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.conditions.models import (
        CapabilityType,
        ConditionCapabilityEffect,
        ConditionInstance,
        ConditionTemplate,
    )


def sight_capabilities() -> dict[str, CapabilityType]:
    """The authored sight capability rows, by name, from the catalog kept whole in memory."""
    from world.conditions.models import CapabilityType  # noqa: PLC0415

    return {
        row.name: row
        for row in CapabilityType.objects.cached_all()
        if row.name in SIGHT_CAPABILITY_NAMES
    }


def is_sight(template: ConditionTemplate) -> bool:
    """Whether ``template`` raises a sight capability: a condition with that is a sight."""
    return any(
        effect.level_tenths > 0 and effect.capability.name in SIGHT_CAPABILITY_NAMES
        for effect in template.cached_capability_effects
    )


def sight_condition_q(prefix: str = "") -> Q:
    """``is_sight`` as a filter on conditions, with ``prefix`` leading to them."""
    return Q(
        **{
            f"{prefix}conditioncapabilityeffect_set__capability__name__in": list(
                SIGHT_CAPABILITY_NAMES
            ),
            f"{prefix}conditioncapabilityeffect_set__level_tenths__gt": 0,
        }
    )


def is_up(instance: ConditionInstance, now: datetime) -> bool:
    """Suppressed, resolved and expired instances are left out. An expired condition stays
    in the table until the scheduler removes it, so the expiry is checked here."""
    if instance.resolved_at is not None:
        return False
    return instance.expires_at is None or instance.expires_at > now


def _effects_of(instance: ConditionInstance) -> list[ConditionCapabilityEffect]:
    effects = list(instance.condition.cached_capability_effects)
    if instance.current_stage is not None:
        effects.extend(instance.current_stage.cached_capability_effects)
    return effects


def _values_from(
    instances: Iterable[ConditionInstance],
    granted: dict[int, int],
    capabilities: dict[str, CapabilityType],
    now: datetime,
) -> SightValues:
    """Each sight's level: its innate tenths, every up condition's effect, then the thread
    grants (check points) as the level those points reach on the CHECK curve."""
    from world.conditions.services import scaled_capability_effect_tenths  # noqa: PLC0415

    tenths = {name: row.innate_level_tenths for name, row in capabilities.items()}
    for instance in instances:
        if not is_up(instance, now):
            continue
        for effect in _effects_of(instance):
            name = effect.capability.name
            if name in tenths:
                tenths[name] += scaled_capability_effect_tenths(effect, instance)
    levels = {name: Decimal(total) / TENTHS_PER_LEVEL for name, total in tenths.items()}
    for name, row in capabilities.items():
        points = granted.get(row.pk, 0)
        if points:
            levels[name] += points_to_level(points)
    return SightValues(
        aura_sight=max(Decimal(0), levels.get(SightCapability.AURA_SIGHT, Decimal(0))),
        scar_sight=max(Decimal(0), levels.get(SightCapability.SCAR_SIGHT, Decimal(0))),
        perk_sight=max(Decimal(0), levels.get(SightCapability.PERK_SIGHT, Decimal(0))),
        true_sight=max(Decimal(0), levels.get(SightCapability.TRUE_SIGHT, Decimal(0))),
        aura_veil=max(Decimal(0), levels.get(SightCapability.AURA_VEIL, Decimal(0))),
    )


def _thread_grants(sheet: CharacterSheet) -> dict[int, int]:
    from world.conditions.services import _passive_capability_grants  # noqa: PLC0415

    return _passive_capability_grants(sheet)


def sight_values(sheet: CharacterSheet) -> SightValues:
    """The sight capabilities up on ``sheet`` now. A pure read: nothing is used up."""
    capabilities = sight_capabilities()
    if not capabilities:
        return SightValues()
    return _values_from(
        sheet.character.conditions.current(),
        _thread_grants(sheet),
        capabilities,
        timezone.now(),
    )


def sight_values_by_sheet(sheets: Iterable[CharacterSheet]) -> dict[int, SightValues]:
    """``sight_values`` for each of ``sheets``, their conditions read in one query."""
    from world.conditions.services import active_condition_instances_by_sheet  # noqa: PLC0415

    sheets = list(sheets)
    capabilities = sight_capabilities()
    if not capabilities or not sheets:
        return {sheet.pk: SightValues() for sheet in sheets}
    by_sheet: dict[int, list[ConditionInstance]] = {}
    for instance in active_condition_instances_by_sheet([sheet.pk for sheet in sheets]):
        by_sheet.setdefault(instance.target_id, []).append(instance)
    now = timezone.now()
    return {
        sheet.pk: _values_from(
            by_sheet.get(sheet.pk, []),
            _thread_grants(sheet),
            capabilities,
            now,
        )
        for sheet in sheets
    }


def sight_levels(level: Decimal) -> int:
    """The success levels a capability level adds to a reading: its whole levels."""
    return max(0, math.floor(level))
