---
chain: 1
name: infrastructure
status: ready
budget_tokens: 2000
---

# Build Chain 1 — Infrastructure

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- ARCHITECTURE.md  (sections: Topology overview, Services, Configuration, Deployment)
- current-state.md
- open-questions.md

## Goal
Stand up the Docker Compose foundation: Redis, Postgres, FastAPI scaffold, shared config module, structured-JSON logging, health-check endpoints, env loading. The output is a runnable `docker-compose up` that brings all three services to a healthy state. No domain logic yet.

## In scope
- `docker-compose.yml` at repo root with services `redis`, `postgres`, `api`.
- `services/api/` with a minimal FastAPI app, `/health` endpoint, structured logging.
- `shared/config/` Python module that loads env vars (validates with pydantic-settings).
- `.env.example` (committed) with every key from `ARCHITECTURE.md` § Configuration.
- Volumes: persistent Postgres data, persistent Redis data.
- A `scripts/dev.sh` that wraps `docker-compose up` for the day-to-day flow.
- Tests: `pytest` against the api service that hits `/health`.

## Out of scope (DO NOT TOUCH)
- All workers (Chains 4–9).
- Database schema and migrations (Chain 2).
- Redis stream abstraction and queue logic (Chain 3).
- Frontend (Chains 10–11).
- Spotify, slskd, ffmpeg, librosa — none of those touch this chain.

## Success criteria
- `docker-compose up` brings all three services to healthy.
- `curl http://localhost:8000/health` returns `200` with a JSON body containing `{"status": "ok", "redis": "ok", "postgres": "ok"}`.
- `pytest services/api/tests` passes.
- `.env.example` has every env var that `ARCHITECTURE.md` § Configuration mentions.
- Restarting `docker-compose` preserves Postgres and Redis state (volume mounts work).

## Output format
- Files: full contents for new files; diffs for any pre-existing file.
- Commands: list at top of response (e.g., `docker-compose up --build`).
- No speculative code, no premature abstractions.

## End-of-session compression prompt
Run the prompt from `CONTEXT_COMPRESSION.md`. Output the delta. Then update `current-state.md` and `build-roadmap.md` per the ritual. Commit.
