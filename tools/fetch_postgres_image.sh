#!/usr/bin/env bash
# fetch_postgres_image.sh: have postgres:15 on this machine before CI starts a container from it.
#
# Docker Hub sometimes refuses a download for a while. Then a CI job stops before it runs one
# test, and its pull request reads as failed. So this asks two public copies of the same
# official image when Docker Hub refuses, and goes round all three twice more, a little later.
# FETCH_PAUSE is the pause after the first round, in seconds; the second pause is twice as long.
set -euo pipefail

image=postgres:15
sources=(
  "docker.io/library/$image"
  "mirror.gcr.io/library/$image"
  "public.ecr.aws/docker/library/$image"
)
pause=${FETCH_PAUSE:-15}

for attempt in 1 2 3; do
  for source in "${sources[@]}"; do
    # A download that hangs counts as refused.
    if timeout 120 docker pull --quiet "$source"; then
      docker tag "$source" "$image"
      exit 0
    fi
    echo "::warning::$source could not be downloaded (round $attempt of 3)"
  done
  if [ "$attempt" -lt 3 ]; then
    sleep $((attempt * pause))
  fi
done
echo "::error::$image could not be downloaded from any source, so no test ran"
exit 1
