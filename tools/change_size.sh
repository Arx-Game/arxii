#!/usr/bin/env bash
# change_size.sh [base] [head]: prints "<files> <lines>" changed since head left base (#5804).
#
# base defaults to origin/main. Without a head it measures the branch plus what is staged.
set -euo pipefail

base=${1:-origin/main}
start=$(git merge-base "$base" "${2:-HEAD}")
git diff --numstat "${2:---cached}" "$start" | awk '{ files++; lines += $1 + $2 } END { print files + 0, lines + 0 }'
