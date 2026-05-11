# Current State

This file always contains exactly:
1. The most recent compressed delta from the latest completed build chain.
2. A `## Milestone history` list with one line per prior milestone.

Update via the ritual in `CONTEXT_COMPRESSION.md`.

---

## Chain 6 — Search System — 2026-05-11

Completed:
- `services/search-worker/` — second `BaseWorker` subclass (`LANE=hot`, `WORKER_NAME=search-worker`, `INPUT_EVENT=TrackNormalized`). Mirrors normalization-worker's structure: conftest sys.path shim, pytest.ini, Dockerfile (`COPY shared` + `COPY services/api/db /app/db` + `COPY services/search-worker/app /app/app`), `app/__main__.py` long-running entry with SIGINT/SIGTERM handling, requirements.txt baseline + `httpx>=0.27,<0.28`.
- `app/slskd_client.py` — `SlskdClient` Protocol + `SlskdFile` pydantic model + `SlskdHttpClient` production impl. The HTTP client owns its `httpx.AsyncClient` (or accepts an injected one for tests), drives slskd's POST→poll-state→GET-responses→DELETE flow against `/api/v0/searches`, polls every 0.5s for terminal states (`Completed|Cancelled|Errored|TimedOut`, substring match for slskd's comma-joined state strings), enforces the timeout via `asyncio.wait_for` around the poll loop (timeout returns partial results, doesn't raise), and best-effort-deletes the search-id on cleanup. Malformed file entries are skipped per-row so one bad upload doesn't poison the batch. `X-API-Key` header on every call.
- `app/query_plan.py` — `build_queries(event)` produces the 5 DOMAIN_RULES.md queries deterministically from the `TrackNormalized` event alone (no DB or network). Base form ("<Artist> <Track>" without mix annotation) is `aliases[1]` for known mix types and `aliases[0]` for UNKNOWN — exploits Chain 5's dedup-preserving-order alias list. Falls back to `event.normalized_query` if `aliases` is empty (defensive). Suffix order is fixed: `Extended Mix FLAC, Club Mix, Original Mix, FLAC, 320`.
- `app/cache.py` — `SearchCache` over Redis with key `cache:search:<sha256(query)[:32]>`, stored as a Redis **hash** with fields `results` (JSON list), `query` (raw text), `cached_at` (ISO-8601). TTL is per-key via `PEXPIRE`, 24h per `ARCHITECTURE.md`. Read failures and decode failures return `None` (treated as cache miss); empty-list results cache as `[]` not `None` so the second run of a zero-result query short-circuits without hitting slskd.
- `app/dedup.py` — `collapse_duplicates(files)` merges `(uploader, filename)` duplicates across the 5-query fan-out into one entry per pair. First-seen order is preserved; later duplicates may upgrade the metadata of an existing slot but never reorder. "Better" = higher bitrate > richer optional metadata (sample_rate/bit_depth/length) > larger size.
- `app/worker.py:SearchWorker.handle()` — flow:
  1. Open session, `session.get(Track)`, raise `LookupError` if missing (BaseWorker routes to retry/DLQ).
  2. If `track.status == NORMALIZED`, advance to `SEARCHING` and commit; else rollback (idempotent on replay).
  3. `build_queries(event)`. For each query in order: cache get → on miss, `slskd.search(query, timeout_s=PER_QUERY_TIMEOUT_S)` wrapped in `asyncio.wait_for` at the same 30s budget → cache set (even empty). Accumulate files; if `len(collapse_duplicates(pool)) >= EARLY_STOP_RESULT_COUNT` (10), break.
  4. Open a second session, INSERT one `candidates` row per surviving file (placeholder `score=0, confidence=0.0` — scoring-worker writes the real values per WORKER_CONTRACTS.md), `codec` inferred from filename extension (`.flac → flac`, `.mp3 → mp3`, `.m4a/.aac → aac`, `.wav → wav`, `.opus/.ogg → ogg`, else NULL), commit.
  5. Publish `search.completed` with `event_id = uuid5(SEARCH_NAMESPACE, "search.completed:<input_event_id>")` (deterministic dedup hook), `candidate_count` = post-dedup row count, `search_time_ms` = monotonic wall-clock delta. `SEARCH_NAMESPACE = c4e1a8d2-9f3b-4d5c-8a7e-2b6f5c4d3a1f`.
- `services/search-worker/tests/` — 52 tests green via `python -m pytest services/search-worker/tests`:
  - `test_query_plan.py` (7): fixed count of 5, suffix order, base-form-from-aliases for known + UNKNOWN mix, determinism (3× same input → identical), empty-aliases fallback, whitespace-strip.
  - `test_cache.py` (11): hash determinism + length-32, prefix, miss-returns-None, set/get round-trip, hash-type per architecture, query field stored, TTL applied, empty-list caches as [], overwrite, corrupt payload → miss.
  - `test_dedup.py` (10): empty input, unique pass-through, exact-dup collapse, higher-bitrate-wins (both orders), richer-metadata tiebreak, different filenames don't collapse, different uploaders don't collapse, first-seen order preserved, realistic cross-query overlap.
  - `test_slskd_http_client.py` (6): happy path via `httpx.MockTransport`, partial-results-on-timeout, empty responses array, malformed file rows skipped, `X-API-Key` set on every call, DELETE-failure swallowed.
  - `test_worker.py` (18): event_id determinism (3), codec inference, emit envelope + payload, status `NORMALIZED→SEARCHING`, candidates row shape, all 5 queries run below early-stop, cache write with TTL, second run is all cache hits (0 slskd calls), cross-query dedup → 1 row + `candidate_count=1`, hung mock returns in <5s (timeout enforced), parse_event round-trip, replay shares event_id, missing-track raises LookupError, `search_time_ms` reflects injected clock, full `run_once()` from `queue:track.normalized` → `queue:search.completed` with PEL drained, early-stop fires at threshold + 2.

API changes:
- New `search.completed` emissions on `queue:search.completed`. The event model itself was already in `shared/queue/events.py` (Chain 3); this is the first chain that publishes it.
- No FastAPI route changes.

Schema changes: none. Reads/writes only existing `candidates` (full row insert, with `score=0`/`confidence=0.0` placeholders) and `tracks.status` (`normalized → searching`).

Frozen-file changes: none. Chain 6 stayed within the contract.

Resolved questions: "concurrent downloads cap" in `open-questions.md` was the chain blocker. Resolution: **does NOT affect search behavior**. Reasoning — slskd's *search* endpoint is a short-lived JSON HTTP request, not a file transfer; the cap discusses slskd connection pool / bandwidth limits which are download-time concerns. Gear-lever already caps worker concurrency at the lane level. Therefore the cap stays parked for Chain 8 (download), unchanged. No `open-questions.md` edit was needed since the entry was already scoped "Resolve before Chain 6 (search) or earliest Chain 8 (download work)" — the chain-8 path applies.

Known issues:
- Candidate-row replay duplication. Each `handle()` re-INSERTs the same `(track_id, uploader, filename)` candidates without an upsert/unique-constraint guard; downstream consumers dedup on the `search.completed.event_id` (uuid5-derived) but the DB carries dup rows. Acceptable for V1 — Chain 7's scoring will rank them identically, and Chain 8's download path picks one winner. If duplicate-row volume becomes a problem, add `UNIQUE (track_id, uploader, filename)` on `candidates` (would be an `arch-revision:` to `DATABASE_SCHEMA.md`).
- Early-stop threshold (`EARLY_STOP_RESULT_COUNT = 10`) is a V1 guess. Without scoring (Chain 7) "stop early if confident" can only be approximated by result volume. Once scoring exists, replace this with a score-gap check (e.g., stop when top score after query #1 exceeds `S_min` by `G_auto`). For now: tracks that yield ≤10 unique post-dedup candidates run all 5 queries; popular tracks stop at #1.
- `services/search-worker/` is not added to `docker-compose.yml` yet (same deferral as normalization-worker + spotify-worker). When adding, mirror the normalization-worker entry: `restart: unless-stopped`, `depends_on: [redis healthy, postgres healthy, api healthy]`, `env_file: .env`, no volumes. Add `SLSKD_HOST` and `SLSKD_API_KEY` to `.env.example` if not already there.
- `SlskdHttpClient` is implemented + unit-tested via `httpx.MockTransport`, but has not been exercised against a live slskd daemon. Field issues (state-string variants, response schema drift) will surface on first integration. The Protocol abstraction means tests don't need this.
- Cache hash uses `sha256(query)[:32]` (128 bits of entropy). At 500 tracks/day × 5 queries = 2,500 hashes/day, collision probability is negligible for V1. If query cardinality grows by 100×, revisit.
- Per-query timeout uses double belt-and-braces: `asyncio.wait_for(slskd.search(query, timeout_s=...), timeout=...)` AND the adapter's own internal poll-loop timeout. The outer wait_for is the hard cap; the adapter's internal one is best-effort partial-result return. This was intentional — the adapter timeout doesn't guarantee a return within the budget (the poll could hang on a single HTTP call past the deadline), so the outer wait_for is the actual contract enforcement.

Next tasks: Chain 7 (Scoring Engine) per `prompts/build/07-*.md`. Consumes `search.completed`, reads `candidates` for the track, computes score per `DOMAIN_RULES.md` (mix priority + quality + uploader trust + penalties), writes `candidates.score` + `candidates.confidence`, emits `candidate.scored` with `decision: auto | review | reject` based on confidence-gap thresholds. Per `build-roadmap.md`, the open-questions.md blockers are "confidence-gap threshold for auto-approve (G_auto)" and "Minimum top score (S_min) and rejection threshold (S_reject)" — resolve before starting.

## Milestone history

- Chain 6 (2026-05-11): Search system. `services/search-worker/` consumes `track.normalized`, fans out 5 DOMAIN_RULES queries through `SlskdHttpClient` (Protocol-injected for tests), caches per-query results in Redis hash `cache:search:<sha256>` with 24h TTL, collapses `(uploader, filename)` duplicates, persists `candidates` rows with placeholder score/confidence, emits `search.completed` with uuid5-derived event_id for downstream dedup. 52 new tests green (7 query-plan + 11 cache + 10 dedup + 6 HTTP-client via httpx MockTransport + 18 worker integration). Archived: docs/history/2026-05-10-chain-5.md
- Chain 5 (2026-05-10): Normalization engine + first real BaseWorker subclass. Deterministic `shared/normalization/` library (rules / mix_types / aliases) with 56 golden cases + 3 determinism tests; `services/normalization-worker/` consumes `track.discovered` and emits `track.normalized` with `uuid5`-derived event_id for downstream dedup. 104 new tests green (93 library + 11 worker). Archived: docs/history/2026-05-10-chain-4.md
- Chain 4 (2026-05-10): Spotify ingestion service (REST-triggered, not a BaseWorker subclass). OAuth helpers + atomic token store, paginated Spotify client with 401-refresh/transient retries, ingestion orchestrator with snapshot-based delta + per-track upsert, CLI. 52 tests green. Arch-revision to WORKER_CONTRACTS.md (rev 1 → 2) clarifying the trigger model. Archived: docs/history/2026-05-10-chain-3.md
- Chain 3 (2026-05-10): Redis-streams queue layer (publisher, consumer, retry, DLQ, gear lever) + `BaseWorker` universal contract; 46 tests green via fakeredis. Archived: docs/history/2026-05-10-chain-2.md
- Chain 2 (2026-05-10): SQLAlchemy 2.x models + Alembic 0001 baseline + repository layer + auto-migration on api boot. Archived: docs/history/2026-05-10-chain-1.md
- Chain 1 (2026-05-10): Docker Compose foundation (redis + postgres + FastAPI api), shared config, JSON logging, /health, pytest. Archived: docs/history/2026-05-09-workspace.md
- Workspace established (2026-05-09): all planning docs and prompts created. Archived: docs/history/2026-05-09-workspace.md
