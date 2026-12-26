# ADR-5745: CI takes the pictures of a changed screen, and git stores none

A PR that changes a screen adds or changes a spec in `frontend/e2e/evidence/`. The `frontend-e2e` job runs only those specs and puts their pictures on one HTML page. The run keeps that page for 30 days as an unzipped file that opens in the browser. The evidence challenger opens the same pictures before it judges a claim about a screen.

This supersedes ADR-5310, under which agents pushed pictures to `refs/evidence`. Every picture stayed in the repository for ever. A cloud session may push only branches, so it could not attach one (#5732). The challenger never opened them. ADR-5310 had rejected pictures from CI because each screen needed a seed and a workflow edit, and because the zip file they landed in was never opened. An evidence spec answers the API with its own fixtures and needs no seed or edit. GitHub has shown single unzipped files since February 2026.

The challenger's job holds a secret, and the pictures come from the PR's own code. A script from the default branch therefore accepts PNG files only and caps their number and size. It keeps them outside the checkout and runs nothing it downloads. We rejected a write permission for the browser job, and we rejected `pull_request_target`: the PR's own code could then act with rights it should not have.

ADR-5310's other rules stay. The diff decides whether a picture is needed. `No visual change: <reason>` is the waiver, and an image a person drops into the body counts. `just shot` shows a page locally, and a chore PR may say `No issue: <reason>`. Existing `refs/evidence` refs are never deleted, because merged PRs link to them.

> Status: accepted · Source: issue #5745 (the maintainer's request of 2026-12-24); supersedes ADR-5310, amends ADR-5484; verify against `.github/workflows/ci.yml` (`frontend-e2e`), `.github/workflows/evidence-challenge.yml` and `tools/fetch_evidence_pictures.py`
