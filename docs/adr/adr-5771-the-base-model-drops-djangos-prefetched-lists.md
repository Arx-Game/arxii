# ADR-5771: The base model drops Django's own prefetched lists when a row in them is written

A plain `prefetch_related("stalls")` keeps the list it read on the parent row. The identity map keeps that row for the life of the process (ADR-0008), so the list stayed as it was first read until the server restarted. The parent's side of a one-to-one went stale the same way. Now the base model drops both itself. Every `ArxSharedMemoryModel` is a `KeepsPrefetchedLists` (`src/core/prefetched_lists.py`). Each save and each delete of a row drops what its parents keep of it, and so do a cascade and a `bulk_create`. A row that moves also leaves the lists of the parent it was with. The drop reaches every copy of the parent. It is repeated when the transaction commits or rolls back, and it wins over a read that began before it. So a view that wants a parent's rows uses a plain prefetch and names no list anywhere. The price is about 25 microseconds on each save, about 60 on a save that drops a list, one commit hook for each transaction that writes such a row, and one more read of a list after a write to it.

Rejected: one declared list for each relation, as ADR-0298 told new code to do (`PrunedCachedProperty` on the parent, `parent_cached_rows` on the child). It repaired the same fault once for each list and changed 94 files. The next plain prefetch would have had the fault again. Also rejected: dropping nothing and leaving the lists to the next restart, because players and staff read the old rows as the truth.

Not covered:

- Raw SQL, and a queryset `update_with_reason` that moves a foreign key. The rows in memory keep the old key too.
- `parent.children.add(child)`. Django moves the row with a raw update.
- A child that is a plain `models.Model` and does not name `KeepsPrefetchedLists`.
- A list narrowed by a column of another table, when that other table changes.
- An automatic many-to-many table with no `keep_owners_apart`; ADR-5789 covers our own models.
- A list that `to_attr` puts in a bare attribute. A list that code works out itself still belongs in a `PrunedCachedProperty`.
- A rollback by hand to a `transaction.savepoint()` is noticed only when the transaction ends.
- A room, a character object or an account is Evennia's own model. Its lists follow too, with two exceptions: a read that overlaps the first write to one of its rows, and a rolled-back write that was made before the object was in memory.
- A `select_related` of a one-to-one that overlaps a write to it can keep the old answer, because Django does not say when it asked.

> Status: accepted · Amends: ADR-0298 ("How to apply") · Source: issue #5771 · Verify against `src/core/prefetched_lists.py` and `src/integration_tests/test_lists_in_one_place_journeys.py`
