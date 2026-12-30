# ADR-0298: `to_attr` onto a genuine `cached_property` is safe; narrows ADR-0263/ADR-0278

**Status:** Accepted (2026-09, #3816)

**Context.** ADR-0263 documented `Prefetch(..., to_attr=X)` silently skipping
re-fetch under the identity map and concluded, blanket, "never `to_attr` on
an identity-mapped model, always `CachedRowsHandler`." Tracing the precise
mechanism (`django/db/models/query.py::get_prefetcher`/`is_to_attr_fetched`)
during #3816 found the actual defect is narrower: Django's `__dict__`-based
freshness check for a genuine `cached_property` target is correct on first
access; the staleness ADR-0263 documents is about nobody invalidating it
afterward, not `cached_property` itself being unsafe. Checked all 5 of
`CachedRowsHandler`'s existing consumers for a case `Prefetch` genuinely
can't express (per-parent parameterized filtering) — found none, though one
needs a companion property rather than a single drop-in swap:
`CompanionOrderHandler.rows_for()`'s batch path already does
`filter(encounter_id__in=ids)` (no round filter at the DB level) and then
filters to the current round in a Python loop
(`row.round_number == row.encounter.round_number`). Migrating it off
`CachedRowsHandler` means a `PrunedCachedProperty`-backed raw list holding
*all* rounds' orders (fed via `Prefetch(to_attr=...)`, unfiltered), plus a
separate plain `@property` — not itself cached, cheap to recompute — that
filters that already-fetched list down to the current round in Python at
read time.

**Decision.** `PrunedCachedProperty` (`evennia_extensions/cached_property.py`)
is the sanctioned primitive for a parent-owned list of rows fed via
`Prefetch(to_attr=...)`. It solves two narrow things only: satisfying
Django's own freshness-detection `isinstance` check (so a cold page load
batches correctly), and re-filtering pk-nulled rows on every read. It does
NOT by itself solve cross-write staleness — that remains owned explicitly
per relation, by direct handler mutation (append/filter) where only one player
can write the rows (#6106), or `related_cache_fields`/`RelatedCacheClearingMixin` as
the primary mechanism where they're scattered or admin-only.
`CachedRowsHandler` is retired once its consumers migrate to this pattern.

**Rejected alternative: keep `CachedRowsHandler`, add a `prime()` warm-skip.**
Its `rows_for()`/`prime()` batching duplicates what Django's own
`prefetch_related_objects` already does for free (`obj_to_fetch = [obj for
obj in obj_list if not is_fetched(obj)]`) once the target is a genuine
`cached_property` — a wrapper object cannot be a `Prefetch` `to_attr` target
at all (Prefetch always assigns a raw list), so keeping the wrapper forecloses
using Django's own machinery regardless.

**How to apply (amended by ADR-5771).** A list that is simply a parent's rows needs
nothing declared: use a plain `prefetch_related("rows")` and read `parent.rows.all()`.
The base model drops that list on every write to a row in it. `PrunedCachedProperty` is
for what a plain prefetch cannot hold: a list the code works out or filters itself, and
one that is read without a prefetch and must still ask the database once. Such a list uses
`PrunedCachedProperty` directly + `Prefetch(to_attr=...)`, paired with explicit write-side
invalidation — never `CachedRowsHandler` (retired) and never a plain
`@property`/bare `to_attr` attribute (both unsafe per the two distinct
failure modes #3816 traced: the former never batches at all since a getter
that never raises defeats Django's `hasattr` fallback check; the latter
batches once then never refreshes, ADR-0263's original finding). See
`evennia_extensions/CACHED_PROPERTY_STANDARD.md` for the mechanism. The
targeted write-side helper is `evennia_extensions.cached_property.pop_cached_rows`
(#4784, which converted the combat encounter's payload lists, the bestiary's
phase list and the sheet's payload personas to this shape).

**A rolled-back write (#5642).** A write inside a transaction drops the list, and a read
before the transaction ends fills it again with rows that may never be stored. The pop
therefore leaves its commit hook in the transaction. When the block or savepoint rolls back,
Django throws the hook away unrun, and the next read sees that it is gone and reads the
database again. No caller clears anything by hand after a rollback for these lists. The same
holds for a handler kept with `PoppedCachedProperty`, the parent class, which drops the check
for nulled ids that only a list of rows needs.

**A read that overlaps a write (#5370).** The web server answers requests on up to 20 threads
(Evennia's `WEBSERVER_THREADPOOL_LIMITS`), commands run on the main thread, and all of them share
one instance of a parent row. A read that asked the database before a write could store its rows
after the write had dropped the list, and the old rows stayed. So every read of a kept list takes
a number from one counter before its query, and every drop of a list takes one too.
`PoppedCachedProperty.keep` does not store rows whose number is lower than the list's last drop, or
lower than that of a value kept since. The next look reads the database again, and a look after
that still asks it nothing. This holds for a list that loads itself, one filled by a prefetch, one
filled by `fill_cold_lists`, and one cleared through `related_cache_fields`.

Django assigns prefetched rows with a plain `setattr`, the same way a writer assigns a list it has
just built, and the two need different answers: a writer's own list is always kept. `__set__` tells
them apart by its caller (`prefetch_one_level`), and it takes the prefetch's start from the class
lookup Django makes right before the query. Rejected: opening a scope in our own queryset's
`_prefetch_related_objects`, because a prefetch that starts from an Evennia typeclass queryset, or
from a direct `prefetch_related_objects` call, would skip it without any error. Also rejected: a
lock held across the read, because every reader of a sheet would then wait for the slowest query.

A list is dropped with `del parent.name`, or with `pop_cached_rows(Model, pk, name)` where only the
pk is at hand; the two do the same. It is never dropped with `parent.__dict__.pop(name)`: that
takes no number, so a read in progress puts the old rows back, and it is not repeated on commit.
A value worked out from a kept list is a plain property, as `CharacterSheet.current_level` is:
kept, it would outlive the rows it came from. What this does not cover: a list kept in a plain
`cached_property` or a bare `to_attr` attribute, which have no drop to compare with, and two
writers that each assign their own copy of one list at the same moment.
