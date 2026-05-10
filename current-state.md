# Current State

This file always contains exactly:
1. The most recent compressed delta from the latest completed build chain.
2. A `## Milestone history` list with one line per prior milestone.

Update via the ritual in `CONTEXT_COMPRESSION.md`.

---

## Chain 2 — Database Layer — 2026-05-10

Completed:
- `services/api/db/models.py` — SQLAlchemy 2.x typed declarative for all 9 tables in DATABASE_SCHEMA.md (playlists, tracks, candidates, downloads, validations, fingerprints, uploader_reputation, review_queue, retry_log) with FKs, all indexes (incl. partial on `delete_after IS NOT NULL` and `duplicate_of_track_id IS NOT NULL`), and the validations.stage CheckConstraint.
- `services/api/db/enums.py` — `TrackStatus(str, Enum)` (13 members) + Postgres-bound `track_status_pg_enum` (`create_type=False`; `values_callable` so SQLAlchemy stores the lowercase value).
- `services/api/db/session.py` — async engine + sessionmaker singletons (asyncpg driver), `session_scope()` context manager, `get_session()` FastAPI dep, `dispose_engine()` for shutdown.
- `services/api/db/migrations.py` — `upgrade_to_head()` async wrapper around `alembic.command.upgrade` (psycopg2 sync driver inside, run via `asyncio.to_thread` so the event loop stays free).
- `services/api/db/repositories/` — one file per table; CRUD plus the worker queries hinted by the schema indexes (`tracks.find_by_status`, `candidates.top_score_for_track` + `top_n_for_track`, `downloads.find_due_for_deletion`, `validations.latest_for_track`, `fingerprints.find_by_hash` + `find_duplicates_of`, `uploader_reputation.upsert` + `record_*`, `review_queue.find_by_status` + `record_decision`, `retry_log.record_attempt` + `latest_for_track_stage`).
- `services/api/alembic.ini` (`prepend_sys_path = .`, `path_separator = os`) + `migrations/env.py` (sync psycopg2; reads URL set programmatically by `db.migrations` or test fixture, falls back to `shared.config.get_settings`) + `migrations/script.py.mako` + `migrations/versions/0001_initial_schema.py` (full schema in one revision: `CREATE TYPE track_status` + 9 tables + 14 indexes incl. 2 partial; downgrade reverses cleanly).
- `services/api/app/main.py` — lifespan now runs `await upgrade_to_head()` BEFORE opening connections; the asyncpg pool is gone, replaced with the SQLAlchemy AsyncEngine on `app.state.db_engine`; `/health` postgres check now `SELECT 1`s via `engine.connect()`.
- `services/api/conftest.py` (sys.path centralization) + `services/api/pytest.ini` (`asyncio_mode = auto`, `asyncio_default_fixture_loop_scope = function`, `testpaths = tests db/tests`).
- `services/api/db/tests/conftest.py` — autouse session-scoped sync fixture drops+creates `dj_tool_test` and runs `upgrade_to_head_sync(test_url)`; per-test fixture creates a function-scoped engine (NullPool) + AsyncSession with `join_transaction_mode="create_savepoint"`, transaction rolled back on teardown for full isolation.
- `services/api/db/tests/test_roundtrip.py` — 11 tests: one round-trip per table (defaults verified by refetch, indexes exercised by ordered queries), validations stage CHECK rejection, playlist→tracks cascade delete.
- requirements.txt: + `sqlalchemy[asyncio]>=2.0,<2.1`, `alembic>=1.13,<2.0`, `psycopg2-binary>=2.9,<3.0`, `pytest-asyncio>=0.23,<0.25`.
- Dockerfile: copy `db/`, `migrations/`, `alembic.ini` into `/app`.
- `build-roadmap.md`: Chain 2 → done.

API changes: `/health` postgres check now uses the SQLAlchemy AsyncEngine — same response shape and status codes; the asyncpg pool is removed (one pool per service is enough). `app.state.db_engine` is the new dependency target (`get_db_engine`).

Schema changes: full DATABASE_SCHEMA.md materialised by Alembic revision `0001` and auto-applied on api-service boot. Verified `docker exec dj-api alembic current` → `0001 (head)`; the previously empty `dj_tool` DB became the full 9-table schema after a single api startup.

Known issues:
- Repositories don't auto-commit. Workers in chains 4+ must wrap event handlers in `async with session_scope():` (or commit explicitly) — the unit-of-work boundary is the caller's responsibility, by design.
- DB tests assume a host-reachable Postgres with a `dj` superuser (the dev `docker compose up -d postgres` container does this). Override via `POSTGRES_TEST_ADMIN_URL` if running elsewhere.
- Mutating helpers that touch `updated_at` / `reviewed_at` use Python `datetime.now(tz=utc)` (not `func.now()`) so the in-memory value matches the DB and doesn't trigger sync attribute refresh outside the asyncio greenlet. Workers reusing this pattern should follow suit.

Next tasks: Chain 3 (Queue Layer) per `prompts/build/03-queue-layer.md` — Redis stream abstraction, consumer groups, retries, dead-letter, gear-lever-aware claim.

## Milestone history

- Chain 2 (2026-05-10): SQLAlchemy 2.x models + Alembic 0001 baseline + repository layer + auto-migration on api boot. Archived: docs/history/2026-05-10-chain-1.md
- Chain 1 (2026-05-10): Docker Compose foundation (redis + postgres + FastAPI api), shared config, JSON logging, /health, pytest. Archived: docs/history/2026-05-09-workspace.md
- Workspace established (2026-05-09): all planning docs and prompts created. Archived: docs/history/2026-05-09-workspace.md
