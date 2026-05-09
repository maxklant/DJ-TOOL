#!/usr/bin/env bash
set -euo pipefail

# dj-tool day-to-day dev wrapper. Run from anywhere; resolves repo root itself.
# Usage:
#   scripts/dev.sh            # docker compose up (foreground)
#   scripts/dev.sh -d         # detached
#   scripts/dev.sh --build    # forces image rebuild
#   scripts/dev.sh down       # passes through to `docker compose down`

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
  echo "[dev.sh] .env not found, copying from .env.example"
  cp .env.example .env
fi

# If the first arg is a docker-compose subcommand (down, ps, logs, ...), pass through.
# Otherwise default to `up`.
case "${1:-}" in
  ""|-d|--build|--force-recreate|-V|--abort-on-container-exit)
    exec docker compose up "$@"
    ;;
  *)
    exec docker compose "$@"
    ;;
esac
