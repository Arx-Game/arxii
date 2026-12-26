"""Cached handlers for conditions.

ConditionHandler — generic per-object handler for active ConditionInstance rows.
  Installed as a ``cached_property`` on ``ObjectParent`` so every typeclassed
  object (Character, Room, Exit, Object) exposes ``obj.conditions``.
  Uses the same "active" filter semantics as ``get_active_conditions``:
  suppression-aware (suppressed_until expiry is respected), and a faded row is left out.
  Caches the active list on first access; subsequent reads and all filter
  methods are query-free.  Mutation services call ``invalidate()`` after writes.

CharacterConditionHandler — Character-specific subclass of ConditionHandler.
  Adds ``resistance_modifier(damage_type)`` with a prefetch of
  ConditionResistanceModifier rows.  Installed on ``Character`` via its own
  ``cached_property``, shadowing the base handler on ObjectParent.

ConditionTemplateReactiveHandler — per-template handler for reactive infrastructure.
  Wraps the template's reactive_triggers M2M and ConditionStatRule rows (from
  achievements), both cached as @cached_property. Services in apply_condition (T10)
  go through template.reactive_handler instead of touching related managers directly,
  preserving the SharedMemoryModel identity-map cache.
"""

from __future__ import annotations

from collections import defaultdict
from itertools import count
from typing import TYPE_CHECKING, Any

from django.db.models import Prefetch
from django.utils import timezone
from django.utils.functional import cached_property

from world.conditions.constants import DurationType
from world.conditions.models import (
    ConditionDamageDealtModifier,
    ConditionInstance,
    ConditionResistanceModifier,
)

if TYPE_CHECKING:
    from datetime import datetime

    from flows.models.triggers import TriggerDefinition
    from typeclasses.characters import Character
    from world.achievements.models import ConditionStatRule
    from world.conditions.models import ConditionTemplate, DamageType


#: Numbers every set of rows any handler has held (``ConditionHandler.version``).
_VERSIONS = count(1)


def is_active_at(row: ConditionInstance, now: datetime) -> bool:
    """Whether *row* is active at *now*: not faded to nothing and not suppressed.

    The Python form of ``world.conditions.services.in_force_q``.
    """
    if row.resolved_at is not None:
        return False
    if not row.is_suppressed:
        return True
    return row.suppressed_until is not None and row.suppressed_until < now


def is_lapsed_at(row: ConditionInstance, now: datetime) -> bool:
    """Whether *row* is an in-game-time condition whose ``expires_at`` has passed (#2537)."""
    return (
        row.expires_at is not None
        and now >= row.expires_at
        and row.condition.default_duration_type == DurationType.INGAME_TIME
    )


class ConditionHandler:
    """Generic cached handler for ConditionInstance rows on any ObjectDB target.

    Installed as ``cached_property`` on ``ObjectParent`` so every typeclassed
    object (Character, Room, Exit, Object) exposes ``obj.conditions``.

    The handler keeps every row on the target, loaded once (#5403). What is active is
    worked out from those rows in Python on every read, never cached, because whether a
    row is active changes with the clock alone: a suppression lapses and an in-game-time
    condition expires with no write. The "active" definition matches
    ``get_active_conditions`` exactly:

    - Not suppressed (``is_suppressed=False``), OR suppression has expired
      (``suppressed_until`` is non-null and in the past).
    - Not faded to nothing (``resolved_at`` is null).

    ``current()`` also leaves out an in-game-time condition whose ``expires_at`` has
    passed, as ``active_condition_instances_by_sheet`` does, and never tears it down.

    Writers: every ``ConditionInstance`` write drops the target's handler
    (``parent_cached_rows``, #5403): its ``save()`` and ``delete()``, a queryset or cascade
    delete (``core.deletion``), a raw update or bulk write (``core.managers``) and an admin
    data import (``core.row_caches``). A row with no pk is also skipped on read.

    Usage::

        instances = obj.conditions.active()          # list[ConditionInstance], 0 queries warm
        obj.conditions.current()                     # active and not expired
        obj.conditions.instances_for_templates({t1}) # Python filter, 0 queries
        obj.conditions.has_template(t)               # Python check, 0 queries
        obj.conditions.invalidate()                  # drop the rows; the next read reloads
    """

    def __init__(self, owner: Any) -> None:
        self._owner = owner
        #: A number no other handler and no earlier set of rows has had. A reader that caches
        #: something worked out from the rows (a character's feelings, #5614) keeps the number
        #: it saw and works it out again when the number is another. A write replaces the whole
        #: handler (``parent_cached_rows``), so a count of its own would start again (#5642).
        self.version = next(_VERSIONS)

    @staticmethod
    def _canonical_rows_qs(owner: Any) -> Any:
        """Every condition row on *owner* (an object, or a list of object ids), with what
        each read walks joined in."""
        rows = ConditionInstance.objects
        found = (
            rows.filter(target_id__in=owner)
            if isinstance(owner, list)
            else rows.filter(target=owner)
        )
        return found.select_related(
            "condition",
            "condition__category",
            "current_stage",
            "source_item__template",
        )

    @cached_property
    def _rows(self) -> list[ConditionInstance]:
        return list(self._canonical_rows_qs(self._owner))

    @property
    def _active(self) -> list[ConditionInstance]:
        now = timezone.now()
        return [row for row in self._rows if row.pk and is_active_at(row, now)]

    def active(self) -> list[ConditionInstance]:
        """Return all currently-active condition instances on this object.

        The first read of the rows costs one query; every later read filters them in
        Python.
        """
        return self._active

    def current(self) -> list[ConditionInstance]:
        """The active instances minus any in-game-time one whose expiry has passed.

        The pure read ``active_condition_instances_by_sheet`` makes: nothing is torn down.
        """
        now = timezone.now()
        return [row for row in self._active if not is_lapsed_at(row, now)]

    def instances_for_templates(
        self,
        templates: Any,
    ) -> list[ConditionInstance]:
        """Return active instances whose template is in *templates*.

        Filters the cached list in Python — zero DB queries after warmup.

        Args:
            templates: Iterable of ConditionTemplate instances to filter by.
        """
        template_pks = {t.pk for t in templates}
        return [inst for inst in self._active if inst.condition_id in template_pks]

    def has_template(self, template: ConditionTemplate) -> bool:
        """Return True if *template* is among the active conditions.

        Zero DB queries after warmup.
        """
        return any(inst.condition_id == template.pk for inst in self._active)

    def damage_dealt_percent(self, damage_type: DamageType | None) -> int:
        """Summed percent change to this character's outgoing damage of *damage_type*.

        Sums ConditionDamageDealtModifier rows (template + current stage) across active
        instances whose type matches (#4742). Rows are always type-specific, so a type
        with no row returns 0. On the base handler so an NPC opponent's body reads it
        too; the Character handler prefetches the rows, elsewhere each template's
        ``cached_damage_dealt_modifiers`` loads once.
        """
        if damage_type is None:
            return 0
        from world.conditions.services import scaled_damage_dealt_percent  # noqa: PLC0415

        total = 0
        for instance in self._active:
            rows = list(instance.condition.cached_damage_dealt_modifiers)
            if instance.current_stage_id:
                rows += instance.current_stage.cached_damage_dealt_modifiers
            total += sum(
                scaled_damage_dealt_percent(row, instance)
                for row in rows
                if row.damage_type_id == damage_type.pk
            )
        return total

    def invalidate(self) -> None:
        """Drop the rows so the next read reloads them.

        ``ConditionInstance.save()`` and ``delete()`` call this for the target, so every
        writer that goes through the model reaches it.
        """
        self.__dict__.pop("_rows", None)
        self.version = next(_VERSIONS)


def fill_condition_rows(handlers: list[ConditionHandler]) -> None:
    """Load the rows of every handler in *handlers* that has none yet, in one query.

    For a reader that asks about many objects at once (a worn list): each handler then
    answers later reads from its own rows, and a handler with rows keeps them. A
    character's handler loads its own rows, with the modifiers it joins in.
    """
    cold = {
        handler._owner.pk: handler  # noqa: SLF001 - the handler's own owner
        for handler in handlers
        if type(handler) is ConditionHandler and "_rows" not in handler.__dict__
    }
    if not cold:
        return
    rows: dict[int, list[ConditionInstance]] = {pk: [] for pk in cold}
    for row in ConditionHandler._canonical_rows_qs(list(cold)):  # noqa: SLF001
        rows[row.target_id].append(row)
    for pk, handler in cold.items():
        handler.__dict__["_rows"] = rows[pk]


def _sum_matching_modifiers(
    modifiers: Any, damage_type: DamageType, instance: ConditionInstance
) -> int:
    """Sum ConditionResistanceModifier values matching *damage_type* or type-agnostic.

    Each row is scaled by ``scaled_resistance_value`` (#4728), so a self-buff
    rolled stronger resists more when its row says so.
    """
    from world.conditions.services import scaled_resistance_value  # noqa: PLC0415

    total = 0
    for mod in modifiers:
        if mod.damage_type_id in (damage_type.pk, None):
            total += scaled_resistance_value(mod, instance)
    return total


def _instance_resistance_modifier(instance: ConditionInstance, damage_type: DamageType) -> int:
    """Sum template + stage resistance modifiers for one active condition instance."""
    total = _sum_matching_modifiers(
        instance.condition.template_resistance_modifiers_cached, damage_type, instance
    )
    if instance.current_stage_id:
        total += _sum_matching_modifiers(
            instance.current_stage.stage_resistance_modifiers_cached, damage_type, instance
        )
    return total


class CharacterConditionHandler(ConditionHandler):
    """Character-specific extension of ConditionHandler.

    Adds ``resistance_modifier(damage_type)`` which requires prefetching
    ConditionResistanceModifier rows.  Installed on ``Character`` via its own
    ``cached_property``, shadowing the base ConditionHandler from ObjectParent.

    The rows query and the active filter are inherited from ``ConditionHandler``
    so the predicate is defined in exactly one place (parity with
    ``get_active_conditions`` is structural, not coincidental).
    """

    def __init__(self, character: Character) -> None:
        super().__init__(character)
        self.character = character

    @cached_property
    def _rows(self) -> list[ConditionInstance]:
        return list(
            self._canonical_rows_qs(self.character).prefetch_related(
                Prefetch(
                    "condition__conditionresistancemodifier_set",
                    queryset=ConditionResistanceModifier.objects.select_related("damage_type"),
                    to_attr="template_resistance_modifiers_cached",
                ),
                Prefetch(
                    "current_stage__conditionresistancemodifier_set",
                    queryset=ConditionResistanceModifier.objects.select_related("damage_type"),
                    to_attr="stage_resistance_modifiers_cached",
                ),
                Prefetch(
                    "condition__conditiondamagedealtmodifier_set",
                    queryset=ConditionDamageDealtModifier.objects.all(),
                    to_attr="cached_damage_dealt_modifiers",
                ),
                Prefetch(
                    "current_stage__conditiondamagedealtmodifier_set",
                    queryset=ConditionDamageDealtModifier.objects.all(),
                    to_attr="cached_damage_dealt_modifiers",
                ),
            )
        )

    def resistance_modifier(self, damage_type: DamageType | None) -> int:
        """Sum ConditionResistanceModifier values across active instances
        whose damage_type matches (specific) or is null (all-types).

        Walks the cached active list — no DB query past the first access.
        Negative return = vulnerability; positive = resistance.
        """
        if damage_type is None:
            return 0
        return sum(
            _instance_resistance_modifier(instance, damage_type) for instance in self._active
        )


class ConditionTemplateReactiveHandler:
    """Cached accessor for reactive infrastructure on a ConditionTemplate.

    Wraps:
    - The template's reactive_triggers M2M, evaluated once and stored.
    - The achievements.ConditionStatRule rows that reference this template,
      bucketed by event_type, evaluated once and stored.

    Both attributes are @cached_property; the handler instance itself is
    cached on ConditionTemplate via @cached_property. ConditionTemplate is
    a SharedMemoryModel so the same handler instance is reused across
    apply_condition calls for the lifetime of the model instance.

    Cache invalidation: not required for the initial slice — content is
    seeded at startup and not mutated at runtime. When authored content
    evolves at runtime (admin add/edit), server restart or explicit handler
    eviction is required. Follow-up work.
    """

    def __init__(self, template: ConditionTemplate) -> None:
        self._template = template

    @cached_property
    def reactive_trigger_definitions(self) -> list[TriggerDefinition]:
        return list(self._template.reactive_triggers.all())

    @cached_property
    def _stat_rules_by_event(self) -> dict[str, list[ConditionStatRule]]:
        from world.achievements.models import ConditionStatRule  # noqa: PLC0415

        rules_by_event: dict[str, list[ConditionStatRule]] = defaultdict(list)
        rules = ConditionStatRule.objects.filter(
            condition=self._template,
        ).select_related("stat")
        for rule in rules:
            rules_by_event[rule.event_type].append(rule)
        return dict(rules_by_event)

    def stat_rules_for_event(self, event_type: str) -> list[ConditionStatRule]:
        return self._stat_rules_by_event.get(event_type, [])
