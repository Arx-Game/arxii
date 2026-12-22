# CI splits every test module into shards by recorded seconds

**Decision:** `tools/split_test_labels.py` puts every `test*.py` module under `src/` into one
of N shards, weighted by the seconds the newest successful merge-queue run recorded. A
`plan-shards` job reads that run's `class-times-*` artifacts, writes the split once, and every
shard reads its own list from it. No timing file is kept in git. It supersedes ADR-0137's
per-app matrix.

**Why:** the app matrix was balanced by hand against `def test_` counts, so a property test that
ran 50 examples weighed the same as a one-line test, and two shards reached 17-27 minutes while
the other eight took 4-8. With the whole tree generated, coverage holds by construction, so the
`shard-coverage` hook went too. Each queue run's timings feed the next, so nothing needs
re-recording by hand. A missing or old timing only unbalances shards; with none, modules weigh
their test count and the slowest shard runs about 45 s longer.

**Two settings decided with it:** Postgres JIT is off for every connection (`server.conf.settings`),
because a query estimated over 100,000 cost spent 30-45 s compiling; and in tests Evennia's
`flush_cache` skips its closing `gc.collect()`, which was 78% of the time of one property module.

**Rejected:**
- More hand-kept shards. The same drift, and more of it.
- Timing from Django's `--durations`. It leaves out `setUpTestData`.
- A timing file committed to git. It goes stale unless someone re-records it.
- A GitHub cache. A queue run's cache is invisible to pull requests, so a second job would
  have to copy it onto `main`.
- Each shard computing its own split. One failed download would make it disagree with the
  others, and some tests would not run.

> Status: accepted · Source: PR #5636
