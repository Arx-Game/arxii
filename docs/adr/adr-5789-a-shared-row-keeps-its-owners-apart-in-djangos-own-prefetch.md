# ADR-5789: Django's own many-to-many prefetch keeps the owners of a shared row apart

Django loads a many-to-many list for several owners with one query, and notes on each row which owner it was read for. Under the identity map (ADR-0008) two owners that share a tag get one Python object, so the second note replaced the first. One owner showed the tag twice and the other did not show it. Now the server calls `keep_owners_apart` (`src/core/prefetched_lists.py`) once when it starts. Every many-to-many of our models gets a manager that takes the owner of each row while that row is read. The note is kept for one thread and never on the shared row. Each automatic join table gets our own queryset. So an `add`, `remove`, `set` or `clear` drops the lists of both rows it links (ADR-5771), and so does the delete of one of them. No model and no view declares anything. Such an edit also drops every `PrunedCachedProperty` of the two rows, because none of them says which relation it was read from. That costs one more read after an edit, and these edits are rare.

Not covered: the many-to-many relations of Evennia's own models, a link row saved by itself (`through(...).save()`), and the delete of a room, a character object or an account while another request reads a list that names it.

A plain prefetch must not narrow its queryset, because the list stays on the shared owner and every later reader gets it. A list that depends on the request reads the join table instead, as `get_gift_options` does.

Rejected: a kept list and a prefetch helper of its own for each relation, as the first repair did. It worked on 38 lists and changed 87 files, and the next plain `prefetch_related("tags")` would have had the fault again. Also rejected: reading the join table by hand on each page.

> Status: accepted · Builds on: ADR-5771 · Source: issue #5789 · Verify against `src/core/prefetched_lists.py` and `src/integration_tests/test_owners_apart_journeys.py`
