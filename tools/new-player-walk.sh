#!/usr/bin/env bash
# Walk a new player's whole road and list what the game cannot do yet.
#
#   tools/new-player-walk.sh <source-database> [starting area]
#
# <source-database> is a restored copy of production on the dev Postgres. It is copied, never
# written to: the walk runs on the copy, npwalk_<time>, which is left for you to look at and
# drop. Presses every default row, adds the walk's stub rooms, starts the server on ports
# 4200-4206 (WALK_PORT_BASE) and runs frontend/e2e/new-player-walk.spec.ts. Build the frontend
# first, with the base port plus two: VITE_WS_PORT=4202 pnpm --dir frontend build. Red until the road is whole: each failure
# printed is one thing missing.
set -euo pipefail

SOURCE=${1:?usage: tools/new-player-walk.sh <source-database> [starting area]}
AREA=${2:-The City of Arx}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PORT=${WALK_PORT_BASE:-4200}
DB="npwalk_$(date +%Y%m%d%H%M%S)"
cd "$ROOT"

PGPASSWORD=arxii createdb -h db -U arxii -T "$SOURCE" "$DB"
# The copy holds real accounts, so nothing here may reach mail or shared storage.
unset VIRTUAL_ENV CLOUDINARY_CLOUD_NAME CLOUDINARY_API_KEY CLOUDINARY_API_SECRET \
  STAFF_NOTIFICATION_EMAILS
export RESEND_API_KEY=
export DATABASE_URL="postgres://arxii:arxii@db:5432/$DB"
export ARX_PORT_BASE=$PORT DJANGO_PORT=$((PORT + 1))
export FRONTEND_URL="http://localhost:$((PORT + 1))" SITE_URL="http://localhost:$((PORT + 1))"
export WALK_STAFF=walkstaff WALK_STAFF_PASSWORD="walk-$(openssl rand -hex 8)-A1!"
export WALK_AREA=$AREA

uv run arx manage migrate --noinput
(cd src && ../.venv/bin/python - <<'PY'
import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "server.conf.settings")
import django

django.setup()
import evennia

evennia._init()
from django.db import connection

name = connection.settings_dict["NAME"]
assert name.startswith("npwalk_"), f"connected to {name}, not the walk's copy"
from world.seeds.default_rows import create_missing_default_rows, missing_default_rows
from world.seeds.first_steps_walk import seed_first_steps_walk, seed_walk_staff

create_missing_default_rows({row.spec.group for row in missing_default_rows()})
seed_first_steps_walk(os.environ["WALK_AREA"])
seed_walk_staff(os.environ["WALK_STAFF"], os.environ["WALK_STAFF_PASSWORD"])
PY
)

trap 'uv run arx stop' EXIT
uv run arx start
for _ in $(seq 1 60); do
  curl -fsS -o /dev/null "$SITE_URL/api/registration/status/" 2>/dev/null && break
  sleep 1
done
echo "Database: $DB"
# As `just shot` does: the newest cached Chromium when the one Playwright wants is not here.
E2E_BASE_URL=$SITE_URL E2E_CHROMIUM_EXECUTABLE=$(node frontend/scripts/cached-chromium.mjs) pnpm --dir frontend exec playwright test \
  --config e2e.backend.config.ts e2e/new-player-walk.spec.ts --workers=1
