# Current State

This file always contains exactly:
1. The most recent compressed delta from the latest completed build chain.
2. A `## Milestone history` list with one line per prior milestone.

Update via the ritual in `CONTEXT_COMPRESSION.md`.

---

## Chain 5 — Normalization Engine — 2026-05-10

Completed:
- `shared/normalization/` — pure deterministic library. `rules.py` runs the DOMAIN_RULES.md normalization in a fixed order: inline-feat drop (with brackets still present so the lookahead `(?=\s*[\(\[]|\s+[-–—]\s+|$)` knows where the credit ends) → marker-bracket walk (drops `(feat …)`, `(with …)`, `(deluxe …)`, `(… remaster*)`, `(anniversary …)`, `(expanded edition)`; unwraps everything else) → separator → punctuation → lowercase + collapse. Artist gets its own `feat/ft/featuring/with` strip + alphabetical multi-artist sort across `&`, `,`, ` x `, ` vs `, ` and `.
- `shared/normalization/mix_types.py` — priority-ordered regex table over the raw title: `extended` → `radio (edit|mix|version)` → `original (mix|version)` → `club mix` → `dj[\s-]+tool` → `edit` → UNKNOWN. Order matters: "Extended Edit" classifies EXTENDED, "Radio Edit" classifies RADIO, before the catch-all `\bedit\b` claims them.
- `shared/normalization/aliases.py` — emits 3-5 deterministic, deduped alternates: `[canonical, canonical-without-mix-words, "<title-no-mix> <artist>" reverse, title-only]`. `mix_type` is in the signature for forward compatibility; current logic doesn't branch on it.
- `shared/normalization/tests/` — 93 tests green via `python -m pytest shared/normalization/tests`. 56 golden cases in `golden_cases.py` (covers: lowercase/trim/collapse, punctuation strip incl. apostrophe and ampersand, dash/slash/colon/em-dash separators, paren/bracket unwrap for mix tags and remix credits, deluxe/remaster/year-remaster/2020 remaster/anniversary edition/expanded edition drop, feat/ft/featuring/with drops in title and artist, multi-artist reorder via `&`/`,`/`vs`/`vs.`/`x`/`and`, idempotence, combined real-world payloads). 25 mix-type cases (all 6 categories + UNKNOWN reachable). 8 alias tests. 3 determinism tests run the corpus 3× in shuffled order via seeded `random.Random` and assert identical outputs.
- `services/normalization-worker/` — first real `BaseWorker[TrackDiscovered]` subclass (LANE=hot, WORKER_NAME=`normalization-worker`). `app/worker.py:NormalizationWorker.handle()` computes `normalize_query` + `detect_mix_type` + `generate_aliases`, opens a session from the injected `async_sessionmaker`, sets `tracks.normalized_name` + advances status `discovered → normalized`, commits, then publishes `track.normalized` with `event_id = uuid5(NORMALIZATION_NAMESPACE, "track.normalized:<input_event_id>")`. The deterministic event-id derivation is the wire-level idempotency hook: replays produce identical event_ids so downstream consumers can dedup.
- `app/__main__.py` — long-running entry. Builds Redis client + `get_sessionmaker()` from `shared.config`, instantiates the worker, runs `worker.run()`, installs SIGINT/SIGTERM handlers (best-effort on Windows where asyncio doesn't support them) that call `worker.stop()`. Container CMD is `python -m app`.
- `services/normalization-worker/Dockerfile` — mirrors spotify-worker's layout (`COPY shared`, `COPY services/api/db /app/db`, `COPY services/normalization-worker/app /app/app`).
- `services/normalization-worker/tests/` — 11 tests green via `python -m pytest services/normalization-worker/tests` (run from repo root). Three pure unit tests for `derive_normalized_event_id` (deterministic, uuid5 with declared namespace, distinct inputs distinct outputs). Eight DB+Redis end-to-end tests using the same `dj_tool_test` Postgres database as the api-service / spotify-worker test suites: emit-shape, DB write (normalized_name + status), event payload round-trips through `parse_event("track.normalized", …)`, idempotent replay (two `handle()` calls produce two stream entries that share the same event_id), mix_type=RADIO for "(Radio Edit)", remix-with-feat resolves to "deadmau5 strobe eric prydz remix" + UNKNOWN, missing-track raises `LookupError` (BaseWorker routes to retry/DLQ), full `run_once()` round-trip from `queue:track.discovered` → `queue:track.normalized` with PEL drained.
- `services/normalization-worker/conftest.py` — sys.path shim copy of spotify-worker's pattern. `tests/conftest.py` adds a `db_connection` fixture (engine + outer transaction wrapping the test) plus `db_sessionmaker` (sessionmaker bound to that connection with `join_transaction_mode="create_savepoint"`); each `handle()` call opens its own session that commits to a savepoint, and the outer rollback at test teardown wipes everything.
- `services/normalization-worker/pytest.ini`, `requirements.txt` — same baseline as spotify-worker.

API changes:
- New `track.normalized` emissions on `queue:track.normalized`. The event model itself was already in `shared/queue/events.py` (Chain 3) — no schema drift — but this is the first chain that actually publishes it.
- No FastAPI route changes.

Schema changes: none. Reads/writes only existing `tracks.normalized_name` (TEXT) and `tracks.status` (`discovered → normalized`).

Frozen-file changes: none. Chain 5 stayed within the contract.

Resolved questions: none added or removed in `open-questions.md`.

Known issues:
- `services/normalization-worker/` is not added to `docker-compose.yml`. The Dockerfile builds; production wiring is deferred to a follow-up alongside spotify-worker's compose entry. When adding, set `restart: unless-stopped`, `depends_on: [redis healthy, postgres healthy, api healthy]` (api owns alembic migrations), and `env_file: .env`. No volumes needed.
- Mix-type detector is regex-based and conservative. Edge cases that resolve to UNKNOWN today: bare "(Original)" without "Mix"/"Version", "(Extended Version)" → EXTENDED via the broad `\bextended\b` (intentional), and ambiguous "(Club Edit)" → EDIT (loses the club hint). Acceptable for V1; revisit if dashboard data shows a measurable false-UNKNOWN rate.
- Alias generator produces 3 entries when `mix_type=UNKNOWN` and 4 when a mix is detected. The 5-entry upper bound from the spec is reserved for a future variant — the function signature already takes `mix_type` so a category-specific synonym variant can slot in without changing call sites.
- Retry semantics for the rare "DB committed but emit crashed" path: the next replay re-runs both because we read+update the track every time (no skip-if-already-normalized short circuit). The DB writes are idempotent (same deterministic value). The downside: a duplicate stream entry with the same event_id but a fresh Redis message_id. Downstream (search-worker, Chain 6) must dedup on `event_id` at the handler level — note for Chain 6's design.
- The `_INLINE_FEAT_RE` lookahead stops at " - " separators or brackets, so titles like "Strobe feat. Sasha - Extended Mix" preserve the trailing tag. A title that uses neither — "Strobe feat. Sasha and Friends Extended Mix" — would be eaten through to end-of-string. Real Spotify titles don't write that way but flag it if observed.
- Determinism tests use seeded `random.Random` instances — reproducibility is on the seed, not on Python's global RNG state. Run order between tests is not relied upon.

Next tasks: Chain 6 (Search System) per `prompts/build/06-*.md`. Consumes `track.normalized` (the events this chain emits) and emits `search.completed`. Will exercise the `aliases` field for query expansion per DOMAIN_RULES.md "Search expansion". Per `build-roadmap.md`, the open-questions.md blocker is "concurrent downloads cap" — resolve before starting.

## Milestone history

- Chain 5 (2026-05-10): Normalization engine + first real BaseWorker subclass. Deterministic `shared/normalization/` library (rules / mix_types / aliases) with 56 golden cases + 3 determinism tests; `services/normalization-worker/` consumes `track.discovered` and emits `track.normalized` with `uuid5`-derived event_id for downstream dedup. 104 new tests green (93 library + 11 worker). Archived: docs/history/2026-05-10-chain-4.md
- Chain 4 (2026-05-10): Spotify ingestion service (REST-triggered, not a BaseWorker subclass). OAuth helpers + atomic token store, paginated Spotify client with 401-refresh/transient retries, ingestion orchestrator with snapshot-based delta + per-track upsert, CLI. 52 tests green. Arch-revision to WORKER_CONTRACTS.md (rev 1 → 2) clarifying the trigger model. Archived: docs/history/2026-05-10-chain-3.md
- Chain 3 (2026-05-10): Redis-streams queue layer (publisher, consumer, retry, DLQ, gear lever) + `BaseWorker` universal contract; 46 tests green via fakeredis. Archived: docs/history/2026-05-10-chain-2.md
- Chain 2 (2026-05-10): SQLAlchemy 2.x models + Alembic 0001 baseline + repository layer + auto-migration on api boot. Archived: docs/history/2026-05-10-chain-1.md
- Chain 1 (2026-05-10): Docker Compose foundation (redis + postgres + FastAPI api), shared config, JSON logging, /health, pytest. Archived: docs/history/2026-05-09-workspace.md
- Workspace established (2026-05-09): all planning docs and prompts created. Archived: docs/history/2026-05-09-workspace.md
