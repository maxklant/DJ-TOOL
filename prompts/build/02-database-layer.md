---
chain: 2
name: database-layer
status: ready
budget_tokens: 2000
---

# Build Chain 2 — Database Layer

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- ARCHITECTURE.md  (section: Persistence boundary)
- DATABASE_SCHEMA.md
- current-state.md

## Goal
Implement the Postgres schema in code. SQLAlchemy 2.x models for every table in `DATABASE_SCHEMA.md`, the `track_status` enum, all indexes. Alembic for migrations. Repository layer with CRUD for each table. Auto-migration on api-service boot.

## In scope
- `services/api/db/models.py` — SQLAlchemy declarative models.
- `services/api/db/enums.py` — track_status enum.
- `services/api/db/repositories/` — one file per table, CRUD + the queries the workers will need (e.g., `tracks.find_by_status`, `candidates.top_score_for_track`).
- `services/api/migrations/` — Alembic init + first migration that creates everything.
- `services/api/db/session.py` — async session factory.
- Tests: pytest with a real Postgres (docker-compose-up'd by the test fixture), at minimum one round-trip per table.
- api-service startup runs `alembic upgrade head` automatically.

## Out of scope (DO NOT TOUCH)
- Redis / queues (Chain 3).
- Any worker (Chains 4–9).
- API routes that aren't `/health`.
- Frontend.

## Success criteria
- `pytest services/api/db/tests` passes (full round-trip for every table).
- `docker-compose up`, then `docker exec api alembic current` shows head.
- A fresh Postgres volume bootstraps to the full schema on first boot of api-service.
- Every column from `DATABASE_SCHEMA.md` exists with the right type and default.
- Every index from `DATABASE_SCHEMA.md` exists.

## Output format
- Files: full contents for new files; diffs for changes.
- Commands listed separately at top.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
