#!/usr/bin/env bash
set -euo pipefail

# pg_dump of the running postgres container into ./backups/.
# Wire this to host cron (or Windows Task Scheduler) for the daily backup
# called out in ARCHITECTURE.md § Failure recovery.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
  echo "[backup.sh] .env not found — run scripts/dev.sh first." >&2
  exit 1
fi

# shellcheck disable=SC1091
set -a
source .env
set +a

mkdir -p backups
TS="$(date +%Y%m%d-%H%M%S)"
OUT="backups/dj_tool-${TS}.sql.gz"

docker compose exec -T postgres \
  pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" \
  | gzip > "${OUT}"

echo "[backup.sh] wrote ${OUT}"
