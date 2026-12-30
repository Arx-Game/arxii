# Cached Property Usage Standard

## Rule

**Always use `from django.utils.functional import cached_property`** in `src/`. Never use `from functools import cached_property`.

A custom pre-commit linter (`tools/lint_cached_property_import.py`, token `CACHED_PROPERTY_IMPORT`) enforces this.

## Why

`functools.cached_property` and `django.utils.functional.cached_property`
expose the same Python-level descriptor protocol (`__get__`, `__set_name__`,
set-on-instance-dict semantics). Behavior differs in threaded first-access
— stdlib `functools.cached_property` uses a global lock, Django's does not
— but in single-threaded request handling (Django's normal mode) they're
observationally equivalent.

But Django's `prefetch_related(Prefetch(..., to_attr="cached_X"))` machinery only recognizes its own class via `isinstance`. With `functools.cached_property`, Django's `is_to_attr_fetched()` decides "this isn't my cached_property, assume the attr is already populated" and **silently skips the batched prefetch**. Subsequent attribute access fires the cached_property's fallback query — once per row. Classic N+1, no warning, no exception, correct data, slow performance.

That interaction is a footgun wherever a prefetch and a cached_property meet, so the choice is made once, project-wide: Django's version everywhere.

**Note (#3673, narrowed by ADR-0298/#3816): a bare `to_attr` prefetch is still rejected, but a `to_attr` onto a genuine `PrunedCachedProperty` is sanctioned.** ADR-0263 records the original failure — Django decides whether to run a `to_attr` prefetch by asking whether the attribute is already there, and under the identity map (ADR-0008) the same instance answers the next request, so the second request re-serves the first one's rows. A row deleted in between comes back with a null id, because `Collector.delete()` nulls the pk on the shared instance. A bare-string `prefetch_related("x")` went stale the same way through `_prefetched_objects_cache` until ADR-5771; now `ArxSharedMemoryModel` drops that list, and the parent's side of a one-to-one, on every save and delete of a row in it (`core/prefetched_lists.py`). So a list that is simply a parent's rows needs no property here: prefetch it plainly and read `parent.x.all()`. The same holds for a many-to-many (ADR-5789): two owners that share a row both show it, and an edit from either side drops the lists on both, a `PrunedCachedProperty` over the relation included. The rest of this note is about lists the code keeps itself.

Tracing the exact mechanism during #3816 (`django/db/models/query.py::get_prefetcher`/`is_to_attr_fetched`) found the defect is narrower than "never `to_attr`": Django's `__dict__`-based freshness check is correct on a cold instance for a genuine `cached_property` target — the staleness ADR-0263 documents is about nobody invalidating that cache afterward, not the check itself being wrong. ADR-0298 records the fuller reasoning. So the rule splits in two:

- **`to_attr=` onto `PrunedCachedProperty`** (`evennia_extensions/cached_property.py`) **is sanctioned**, provided write-side invalidation is wired explicitly at every place that mutates the underlying rows — either direct mutation of the cached list (append/filter) where only one player can write its rows (two who write at once each put back a list without the other's row, #6106), `related_cache_fields`/`RelatedCacheClearingMixin` where they're scattered or admin-only, or a targeted `pop_cached_rows(ParentModel, parent_id, name)` from the child row's own `save()`/`delete()` when the parent also caches live state a blanket clear would throw away (`CombatEncounter`'s `combat` handler; #4784). `pop_cached_rows` asks the identity map, so a parent no request has loaded costs no query. A child model that names its parent lists in `parent_cached_rows` on `PopsParentRowsMixin` gets this from its own `save()`/`delete()`, and from `bulk_create`, `update_with_reason` and `bulk_update_with_reason` on its queryset (`core.managers`) and every queryset or cascade delete (`core.deletion.IdentityMapCollector`), so no writer can skip it (#5403). A write that skips `save()` elsewhere calls `core.row_caches`: `pop_parent_lists_of` after an admin data import saves a row, `forget_row_lists` after a many-to-many `set()` on a row, and `forget_rows_after_rollback` after a block rolls back (a failed import, the combat simulator). A raw update that moves a row pops the list of the parent it left and the parent it joined. A many-to-many gets this by naming an explicit through model with the mixin: Django's `add`/`set` write through `bulk_create` and `remove`/`clear` through a queryset delete (`ConditionInstanceDetection` for `ConditionInstance.detected_by`). A third item in an entry names a model other than the key's own target whose pk the key shares (`EquippedItem` pops the character object's `equipped_items` handler). `PrunedCachedProperty` only solves cold-start batching and self-healing against pk-nulled zombie rows; it does not solve cross-write freshness by itself. A list popped inside a transaction that rolls back is read again by itself (#5642); `forget_rows_after_rollback` is still what evicts the rolled-back rows from the identity map. `PoppedCachedProperty`, its parent class, is the same without the null-id check, for a kept handler. Rows that were asked for before the list was last dropped are not kept, so a read on another thread cannot put the old rows back (#5370). That holds only for a drop the property knows about: drop a list with `del obj.name`, or with `pop_cached_rows(Model, pk, name)` where only the pk is at hand, never with `obj.__dict__.pop(name)`.
- **`to_attr=` onto anything else remains rejected, for three distinct failure modes:**
  - A **plain `@property`** (not `cached_property`) never satisfies Django's `isinstance` check at all — its getter never raises, so `hasattr()` reads `True` unconditionally even on a cold instance, and the batched query silently never runs, ever.
  - A **bare/unset attribute** (no property declared at all) is not the same failure — `hasattr()` correctly reads `False` on a cold instance, so the *first* prefetch does batch correctly. Its failure is the other one: under the identity map, once set, the instance answers "already fetched" forever across later requests, so a write made after the first load never shows up again (ADR-0263's original finding).
  - A **`CachedRowsHandler`-style wrapper** fed via `Prefetch(to_attr=...)` is worse than either: `Prefetch`'s `setattr(obj, to_attr, vals)` assigns a raw list, which *replaces* the handler object outright. Every `.rows`/`__iter__`/`__len__` consumer then breaks immediately on the next access, not eventually.

  `CachedRowsHandler` is retired; all current consumers use `PrunedCachedProperty`, and a new `to_attr` outside that pattern still fails the repo-wide `pattern:PREFETCH_TO_ATTR` ratchet. **The `prefetch-to-attr` hook does not cover the converted surfaces yet** — its `files:` scope (`evennia_extensions/`, `web/admin/upbringing_builder/`) contains zero `to_attr` call sites today, only prose mentions, so a clean run of that hook is not evidence the converted properties elsewhere are enforced. Widening it to the apps this plan actually converted (`world/scenes` and others) is blocked on #3835: most of those `to_attr` sites split the `Prefetch` call from the `PrunedCachedProperty` definition across files (the dominant, correct layout), and the hook's same-file heuristic cannot see across that split, so widening naively would false-positive on already-correct code before it ever reached the genuinely unconverted sites.

The cached_property rule above still stands for ordinary non-prefetch caches. A request-specific or parameterized view should first use a prefetched raw `PrunedCachedProperty` list plus a cheap derived property over that list. Do not introduce a handler merely to filter a parent-owned list; `CachedRowsHandler` was removed once its final consumer was converted (#3835).

## Suppression

If a non-Django context genuinely needs `functools.cached_property` (e.g., a defensive `isinstance` target, a script outside `src/`, or a pure utility class that will never be a Prefetch target and where stdlib alignment matters), suppress with:

```python
from functools import cached_property  # noqa: CACHED_PROPERTY_IMPORT — <reason>
```

The canonical example is `src/evennia_extensions/mixins.py`, which `isinstance`-checks against both classes to clear caches defensively. Suppressions in `src/` should be rare and accompanied by a clear reason. The default answer is "use Django's."

## History

The original standard recommended `functools.cached_property` for stdlib
alignment. That advice predated discovery of the silent Prefetch+to_attr
breakage; the senior-dev review pass for Stories Phase 6a documented
the bug, and the project-wide sweep that followed inverted the
recommendation.
