# ADR-3152: Backup retention keeps every month and expires only two named prefixes

> **Amended by #2236 (2026-12-26):** the database is now dumped four times a day. The first dump of a UTC day goes to `db/` as before, so the daily, weekly and monthly copies are the same dumps as with one a day. A later dump of the day goes to a third expiring prefix, `recent/`, kept for 3 days (an old version on Linode for 1 day). The rules therefore name exactly `db/`, `recent/` and `weekly/`; `recent/` also shares no leading characters with `monthly/`. It is behind the same two switches, and nothing expires while they are off. Putting every dump in `db/` was rejected: `db/` keeps 14 days and an old version for 30 more, so it would hold four times as many dumps for hours that nobody restores after a few days.

The nightly database dump is kept for 14 days under `db/`. The first dump of each ISO week is copied to `weekly/<GGGG-Www>/` and kept for 56 days. The first dump of each month is copied to `monthly/<YYYY-MM>/` and kept forever. Both backup buckets (Linode primary and R2 offsite) follow these rules. The copies are server-side, made by a planner (`infra/ansible/roles/backups/files/arxii_backup_retention.py`) that the nightly jobs run. The planner only ever adds objects and never writes to a key that exists. The bucket lifecycle rules are the only thing that deletes a dump, and they name exactly `db/` and `weekly/`. Both prefixes share no leading characters with `monthly/`, so a truncated or mistyped prefix cannot reach the archive or the `arx1/` and `media/` prefixes beside it.

On Linode the rules are Terraform (`modules/object_storage`) and live only beside versioning, which keeps an expired dump recoverable for 30 days. R2 has no versioning, so an R2 expiry is final. The pinned Cloudflare provider (4.x) has no R2 lifecycle resource, so the R2 rules live in `infra/r2/backup-lifecycle.json` and the deploy button applies them through Cloudflare's API with its existing provisioning token. It reads them back and fails on any difference.

Both switches started off. Each is turned on by a one-line PR only after a read-only check shows every month since the first dump has its monthly copy, and R2 is turned on at least 30 days after Linode.

Rejected alternatives:

- Setting the R2 rules in the Cloudflare dashboard was rejected: one mistyped prefix there could delete the archive with no undo, and no review would see it.
- A separate Cloudflare token for the R2 rules was rejected on 2026-12-10: the provisioning token already manages the bucket.
- A delete-capable pruning script was rejected: a bug in it deletes, while a bug in a copy-only planner only fails to copy.
- Thinning old monthlies to yearly was deferred. Monthly dumps grow without bound, and at large dump sizes the right tool is WAL archiving (pgBackRest or WAL-G), not more dumps; `infra/README.md` "Backup retention" names the size at which to revisit.

> Status: accepted · Source: issue #3152 (spec approved by the maintainer 2026-12-10; 30-day old-version window and no new token ruled the same day); verify against `infra/scripts/acceptance.sh` ("#3152 backup retention" checks)
