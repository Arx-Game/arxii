#!/usr/bin/env bash
# shot_post.sh [--dry-run] <pr-or-issue-number> <png>...   (just shot-post, #5310)
#
# Posts screenshots of the running app to a PR (or an issue, before the PR exists)
# without touching any branch. On a PR it also writes the images into the PR body
# under "## Screenshots" (the section is added, or replaced when it exists); on an
# issue it only comments:
#   1. stores the PNGs as blobs on an orphan commit made with git plumbing (the
#      worktree and the index are never touched);
#   2. pushes that commit to refs/evidence/<number>/<stamp>. No workflow runs on
#      that ref, a clone does not fetch it, and nothing rebases or force-pushes it,
#      so the links stay valid for as long as the ref exists;
#   3. checks every image URL answers 200 with image/png;
#   4. adds the images to one comment on the PR (it updates its own earlier comment
#      rather than posting a second one);
#   5. when the number is a PR, writes the same images into the PR body, which the
#      frontend-screenshot check in spec-evidence.yml reads, and which the evidence
#      challenge reads as its proof of a visual claim. The body is rewritten
#      through the REST API, because `gh pr edit` fails on this repo.
#
# Never delete an evidence ref: a merged PR's screenshots are linked through it.
#
# Exits: 0 posted (or dry run), 1 usage or a failed step.
set -euo pipefail

DRY_RUN=0
if [[ "${1:-}" == "--dry-run" ]]; then
  DRY_RUN=1
  shift
fi
if [[ $# -lt 2 ]]; then
  echo "Usage: just shot-post [--dry-run] <pr-or-issue-number> <png>..." >&2
  echo "On a PR the images also go into the PR body under ## Screenshots; on an issue only a comment." >&2
  exit 1
fi
NUMBER="$1"
shift
[[ "$NUMBER" =~ ^[0-9]+$ ]] || { echo "ERROR: the PR or issue number must be numeric" >&2; exit 1; }

readonly MAX_FILES=20
readonly MAX_BYTES=$((5 * 1024 * 1024))
readonly PNG_MAGIC="89504e470d0a1a0a"
[[ $# -le $MAX_FILES ]] || { echo "ERROR: at most $MAX_FILES images per post" >&2; exit 1; }

entries=""
names=()
index=0
for png in "$@"; do
  [[ -f "$png" ]] || { echo "ERROR: not a file: $png" >&2; exit 1; }
  magic="$(head -c 8 "$png" | od -An -tx1 | tr -d ' \n')"
  [[ "$magic" == "$PNG_MAGIC" ]] || { echo "ERROR: not a PNG: $png" >&2; exit 1; }
  size="$(stat -c %s "$png")"
  (( size <= MAX_BYTES )) || { echo "ERROR: over 5 MB: $png" >&2; exit 1; }
  index=$((index + 1))
  # `just shot` already numbers its files; renumber across this post instead.
  base="$(basename "$png" .png | sed -E 's/^[0-9]+-//' | tr -c 'A-Za-z0-9._-' '-' | sed 's/-*$//')"
  name="$(printf '%02d-%s.png' "$index" "$base")"
  blob="$(git hash-object -w -- "$png")"
  entries+="$(printf '100644 blob %s\t%s' "$blob" "$name")"$'\n'
  names+=("$name")
done

tree="$(printf '%s' "$entries" | git mktree)"
commit="$(git commit-tree "$tree" -m "Screenshots for #$NUMBER (just shot-post)")"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
ref="refs/evidence/$NUMBER/$stamp"
repo="$(gh repo view --json nameWithOwner --jq .nameWithOwner)"
head_sha="$(git rev-parse --short HEAD)"

markdown=""
for name in "${names[@]}"; do
  markdown+="![${name%.png}](https://raw.githubusercontent.com/$repo/$commit/$name)"$'\n'
done

if [[ "$DRY_RUN" == 1 ]]; then
  echo "dry run: would push $commit to $ref, comment, and (on a PR) write ## Screenshots in the body:" >&2
  printf '%s' "$markdown"
  exit 0
fi

git push origin "${commit}:${ref}" >&2

# raw.githubusercontent.com can lag a push by a few seconds.
for name in "${names[@]}"; do
  url="https://raw.githubusercontent.com/$repo/$commit/$name"
  ok=0
  for _ in 1 2 3 4 5 6; do
    if curl -fsSI "$url" | grep -qi '^content-type: image/png'; then
      ok=1
      break
    fi
    sleep 5
  done
  (( ok )) || { echo "ERROR: $url does not load; the push went to $ref" >&2; exit 1; }
done

marker="<!-- shot-post -->"
section="**Screenshots of the running app** at \`$head_sha\` ($stamp, ref \`$ref\`)"$'\n\n'"$markdown"
me="$(gh api user --jq .login)"
existing="$(gh api "repos/$repo/issues/$NUMBER/comments" --paginate \
  --jq ".[] | select(.user.login == \"$me\") | select(.body | startswith(\"$marker\")) | .id" \
  | tail -n 1)"
if [[ -n "$existing" ]]; then
  body="$(gh api "repos/$repo/issues/comments/$existing" --jq .body)"$'\n\n'"$section"
  url="$(gh api -X PATCH "repos/$repo/issues/comments/$existing" -f body="$body" --jq .html_url)"
else
  url="$(gh api "repos/$repo/issues/$NUMBER/comments" -f body="$marker"$'\n'"$section" \
    --jq .html_url)"
fi
echo "posted: $url" >&2

# On a PR, put the images in the body too, so the screenshot check and the
# evidence challenge find them without reading comments. REST PATCH, never
# `gh pr edit`.
is_pr="$(gh api "repos/$repo/issues/$NUMBER" --jq '.pull_request != null')"
if [[ "$is_pr" == "true" ]]; then
  body_in="$(mktemp)"
  body_out="$(mktemp)"
  trap 'rm -f "$body_in" "$body_out"' EXIT
  gh api "repos/$repo/pulls/$NUMBER" --jq '.body // ""' > "$body_in"
  SHOTS_MARKDOWN="$markdown" python3 - "$body_in" "$body_out" <<'PY'
import os
import re
import sys

body = open(sys.argv[1], encoding="utf-8").read()
section = "## Screenshots\n\n" + os.environ["SHOTS_MARKDOWN"].strip() + "\n\n"
existing = re.search(r"^## Screenshots[ \t]*\n.*?(?=^## |^<!-- last-addressed-comment|\Z)", body, re.S | re.M)
if existing:
    body = body[: existing.start()] + section + body[existing.end() :]
else:
    tail = re.search(r"^<!-- last-addressed-comment", body, re.M)
    at = tail.start() if tail else len(body)
    head = body[:at].rstrip("\n")
    body = head + ("\n\n" if head else "") + section + body[at:]
open(sys.argv[2], "w", encoding="utf-8").write(body)
PY
  gh api -X PATCH "repos/$repo/pulls/$NUMBER" -F body=@"$body_out" --jq .html_url >&2
  echo "PR #$NUMBER body now carries the images under ## Screenshots." >&2
else
  echo "#$NUMBER is an issue: images are in the comment only. Run just shot-post again with the PR number once it exists." >&2
fi
printf '%s' "$markdown"
