"""Populate-once trigger provider for typeclass owners.

Installed as a ``cached_property`` on Character, Room, Object. Populates
from ``Trigger`` rows on first access, stays synced via explicit sync
hooks. Dispatch itself lives in ``flows.emit.emit_event`` — this handler
is a pure provider that exposes ``triggers_for(event_name)``.
"""

from collections import defaultdict
import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import QuerySet

    from flows.models.triggers import Trigger

logger = logging.getLogger(__name__)


class DispatchResult:
    """Result container for a single dispatch walk.

    Preserved across the unified-dispatch rewrite so flow steps that
    consult ``execution.dispatch_result`` still have a type to reference.
    A later task may relocate this to ``flows.emit``.
    """

    def __init__(self) -> None:
        self.cancelled = False
        self.fired: list[int] = []  # Trigger pks that fired


def _trigger_rows() -> "QuerySet[Trigger]":
    # Deferred import: this module is imported by typeclasses during
    # Evennia startup, before the flows app registry is ready.
    from flows.models.triggers import Trigger  # noqa: PLC0415

    return Trigger.objects.select_related(
        "trigger_definition",
        "trigger_definition__flow_definition",
        "source_condition__condition",
        "source_stage",
    )


def fill_trigger_rows(handlers: list["TriggerHandler"]) -> None:
    """Load the triggers of every handler in *handlers* that has none yet, in one query."""
    cold = {
        handler.owner.pk: handler
        for handler in handlers
        if not handler._populated and handler.owner is not None  # noqa: SLF001
    }
    if not cold:
        return
    rows: dict[int, list[Trigger]] = {pk: [] for pk in cold}
    for trigger in _trigger_rows().filter(obj_id__in=list(cold)):
        rows[trigger.obj_id].append(trigger)
    for pk, handler in cold.items():
        handler._keep(rows[pk])  # noqa: SLF001 - this module's own class


class TriggerHandler:
    """Active trigger rows for a typeclass owner, indexed by event name."""

    def __init__(self, owner: Any) -> None:
        self.owner = owner
        self._by_event: dict[str, list[Trigger]] = defaultdict(list)
        self._populated = False
        self._fire_counts: dict[int, int] = {}

    def fire_count(self, trigger_pk: int) -> int:
        """Return how many times *trigger_pk* has fired in the current scene."""
        return self._fire_counts.get(trigger_pk, 0)

    def note_fired(self, trigger_pk: int) -> None:
        """Increment the fire counter for *trigger_pk*."""
        self._fire_counts[trigger_pk] = self._fire_counts.get(trigger_pk, 0) + 1

    def reset_scene_counts(self) -> None:
        """Clear all per-scene fire counters (call at scene boundary)."""
        self._fire_counts.clear()

    def _populate(self) -> None:
        # Ownerless handlers (e.g., a bare provider with no associated typeclass)
        # have no DB rows to fetch — short-circuit so unit tests can construct
        # a TriggerHandler without hitting the ORM.
        if self.owner is None:
            self._populated = True
            return

        self._keep(_trigger_rows().filter(obj=self.owner))

    def _keep(self, rows: "Iterable[Trigger]") -> None:
        self._by_event.clear()
        for trigger in rows:
            self._by_event[trigger.trigger_definition.event_name].append(trigger)
        self._populated = True

    def triggers_for(self, event_name: str) -> list["Trigger"]:
        if not self._populated:
            self._populate()
        return [t for t in self._by_event.get(event_name, []) if self._is_active(t)]

    def _is_active(self, trigger: "Trigger") -> bool:
        """Whether a cached trigger still acts.

        One whose row is gone does not, nor one whose condition faded to nothing. A
        stage-scoped trigger acts only while the condition is at that stage.
        """
        if trigger.pk is None:  # deleted with its condition, and not yet dropped from the cache
            return False
        source = trigger.source_condition
        if source is not None and source.resolved_at is not None:
            return False
        if trigger.source_stage is None or trigger.source_condition is None:
            return True
        current = trigger.source_condition.current_stage
        return current is not None and current.pk == trigger.source_stage.pk

    # ---- sync hooks (called by service functions) ----

    def invalidate(self) -> None:
        """Drop the cache on commit so the next access re-reads from the DB.

        Defers to ``transaction.on_commit`` rather than mutating ``_by_event``
        in place. This makes the cache rollback-safe (#964): if the enclosing
        transaction rolls back, the callback is discarded and a never-committed
        trigger never enters the cache; in autocommit the callback runs at once.

        Sibling cached handlers (``ConditionHandler.invalidate`` et al.) drop
        their cache synchronously, but trigger dispatch must be rollback-safe —
        a phantom trigger *double-fires* (actively wrong), whereas a stale
        read-cache merely re-queries and self-heals on the next mutation.
        """
        from django.db import transaction  # noqa: PLC0415

        transaction.on_commit(self._reset)

    def _reset(self) -> None:
        """Clear the populated index so the next ``triggers_for`` re-reads."""
        self._by_event.clear()
        self._populated = False

    def refresh(self) -> None:
        """Synchronously re-read triggers from the DB within the current transaction.

        Unlike ``invalidate`` (which defers ``_reset`` to ``transaction.on_commit``
        for cross-transaction rollback safety), this drops the cache *now* so that
        ``triggers_for`` re-populates against rows already visible in the current
        transaction — including rows just ``bulk_create``d in the same atomic block.

        Use this only when a caller installs a trigger and must dispatch against it
        *within the same transaction* (e.g. combat's ``resolve_round`` applies a
        defensive passive, then resolves the NPC attack against it in one atomic
        block). It is still rollback-safe: it merely clears an in-memory cache, so a
        rolled-back transaction leaves nothing persisted, and the next access simply
        re-reads whatever rows did commit. The deferred ``on_commit(_reset)`` from
        ``invalidate`` remains the cross-transaction safety net.
        """
        self._reset()

    def on_trigger_added(self, trigger: "Trigger") -> None:
        self.invalidate()

    def on_trigger_removed(self, trigger_pk: int) -> None:
        self.invalidate()

    def on_stage_changed(self, condition_pk: int, new_stage: Any) -> None:
        """No structural change — ``_is_active`` re-checks on each dispatch."""
        # Intentional no-op: stage activation is computed at dispatch time.
        # This hook exists so future subclasses (line-of-sight rooms) can
        # maintain additional indexes.
        return
