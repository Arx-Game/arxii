# CI takes the pictures of a changed screen; git stores none

A reviewer has to see a changed screen, and no picture of it goes into git: not on the
branch, and not on another ref. Since #5745 (ADR-5745) there is one way to show it.

1. Add or change a spec in `frontend/e2e/evidence/`. It answers the API with its own
   fixtures, so it needs no server and no seed, and it saves each picture with
   `page.screenshot({ path: testInfo.outputPath('name.png') })`.
2. Look at the result here: build the front end, then run
   `pnpm exec playwright test --config e2e.evidence.config.ts <name>` in `frontend/` and
   open `frontend/test-results/evidence-pictures.html`.
3. Push. The `frontend-e2e` job runs only the specs the PR adds or changes, uploads that
   page as one file for 30 days, and links it in the job summary. It opens in the browser
   for anyone signed in to GitHub. It is uploaded when a spec fails too.
4. Mark the PR ready when CI has finished. `evidence-challenge.yml` then downloads the
   pictures of the newest finished run for the head commit, and the reviewer opens them.
   If the run has not finished, it marks the claim `WAITING`; answer it afterwards.

The `frontend-screenshot` job in `spec-evidence.yml` fails a PR that changes non-test
`frontend/src/**/*.tsx` unless the diff adds or changes such a spec, a person dropped an
image into the PR body, or the body has a line `No visual change: <reason>`.

A picture that is gone after 30 days comes back with a new run, because the spec stays in
the repository. A spec that needs a live server goes in `frontend/e2e/live-specs.txt` and
runs in the Real test job.

The `review-evidence-not-committed` job stays: a file under `docs/reviews/` or
`.github/issue-evidence/` on the branch still fails it.

The repo is public. An evidence spec holds only made-up data: no secrets, no player data,
and nothing copied from the dev database.

## The old route

From #5310 to #5745, agents pushed pictures to a hidden ref, `refs/evidence/<number>/`.
**Never delete one of those refs:** merged PRs link to the pictures through them.
