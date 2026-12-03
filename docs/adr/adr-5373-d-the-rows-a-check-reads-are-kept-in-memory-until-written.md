# ADR-5373-D: The rows a check reads are kept in memory until written

A check card repeats the reads of the roll, and one screen builds several cards, so the rows behind a check were queried again and again. Rows an owner holds (a check type, a chart, a condition, a sheet) are cached on that owner and cleared by the row's `related_cache_fields` (ADR-0298), and the small whole tables behind the rank ladder and modifier values are cached as value tuples in `core.table_cache`, dropped by every write the game makes to them. We accept that a write from another process, raw SQL, `loaddata` into a populated table, or a rollback after a read inside the transaction is not seen until a restart, as for the identity map itself.

**Rejected:** loading the tables once per call and passing them down, which removes repeats inside one computation but none between cards, rolls and requests; and `cached_all()`, which reads back the identity map and so returns nothing after an idmapper flush while still marked loaded.

> Status: accepted · Source: issue #5373 · verify against `src/core/table_cache.py`, `src/world/checks/modifier_values.py` and `src/integration_tests/fuzz/test_check_cache_properties.py`
