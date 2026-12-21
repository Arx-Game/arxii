# CI splits every test module into shards by recorded seconds

**Decision:** `tools/split_test_labels.py` puts every `test*.py` module under `src/` into one
of N shards, weighted by the seconds recorded in `tools/test_module_seconds.tsv`. The workflow
names only shard numbers. It supersedes ADR-0137's per-app matrix.

**Why:** the app matrix was balanced by hand against `def test_` counts, so a property test that
ran 50 examples weighed the same as a one-line test, and two shards reached 17-27 minutes while
the other eight took 4-8. With the whole tree generated, coverage holds by construction, so the
`shard-coverage` hook went too. A stale timing file only unbalances shards.

**Two settings decided with it:** Postgres JIT is off for every connection (`server.conf.settings`),
because a query estimated over 100,000 cost spent 30-45 s compiling; and in tests Evennia's
`flush_cache` skips its closing `gc.collect()`, which was 78% of the time of one property module.

**Rejected:** more hand-kept shards (the same drift, more of it) and timing from Django's
`--durations` (it leaves out `setUpTestData`).

> Status: accepted · Source: PR #5636
