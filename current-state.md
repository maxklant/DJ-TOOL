# Current State

This file always contains exactly:
1. The most recent compressed delta from the latest completed build chain.
2. A `## Milestone history` list with one line per prior milestone.

Update via the ritual in `CONTEXT_COMPRESSION.md`.

---

## Chain 7 — Scoring Engine — 2026-05-11

Completed:
- `shared/scoring/` — deterministic pure library. `constants.py` bakes MIX_PRIORITY_POINTS (Extended 100 / Original 80 / Club 70 / Edit 50 / DJ Tool 40 / Unknown 30 / Radio 20), QUALITY_POINTS (FLAC 50 / MP3 320 30 / MP3 256 10), REJECTED_BITRATES = {128, 160, 192, 224}, TRUST_CAP = 30, PENALTY_RADIO / LIVE / WRONG_REMIX = −50 / −40 / −30, G_AUTO = 25, S_MIN = 60, S_REJECT = 30. `models.py` frozen-slot dataclasses (`CandidateInput`, `ComponentBreakdown`, `ScoredCandidate`, `DecisionOutcome`, `RankedResult`). `components.py` per-rule functions; mix-type detection on candidate filename reuses Chain 5's `detect_mix_type` (single regex set, single source of truth). `scorer.py` exposes `score_candidate`, `decide`, `rank_candidates` with stable UUID tiebreak + `confidence = clamp(gap / G_AUTO, 0, 1)` rounded to 4 dp.
- Decision precedence (explicit interpretation of DOMAIN_RULES.md, which is ambiguous when the three rules collide): `top < S_REJECT → reject(score_below_reject)`, `top < S_MIN → reject(score_below_min)`, `gap ≥ G_AUTO → auto`, else `review(confidence_gap)`. S_REJECT vs S_MIN distinction is in the reject *reason*, not the decision.
- Wrong-remix penalty regex matches `<Artist> (Remix|Rmx|Bootleg)` inside parens/brackets — does **NOT** match bare `Mix` (would clash with `(Extended Mix)`). Fires when track title has a remix tag AND the candidate filename either has no remix tag or names a different remixer (case-insensitive whitespace-normalized equality).
- Live detection requires a delimiter + qualifier (`(Live …`, `[Live …`, `- Live …`, `Live Version / Edit / at / in / from`) so it doesn't false-positive on tracks named "Live*".
- `services/scoring-worker/` — third `BaseWorker` subclass (LANE=hot, WORKER_NAME=scoring-worker, INPUT_EVENT=SearchCompleted). Mirrors search-worker layout: conftest sys.path shim, pytest.ini, Dockerfile (`COPY shared` + `COPY services/api/db /app/db` + `COPY services/scoring-worker/app /app/app`), `app/__main__.py` long-running entry with SIGINT/SIGTERM handling, requirements.txt = search-worker baseline minus httpx.
- `app/worker.py:ScoringWorker.handle()` flow:
  1. `session.get(Track, event.track_id)` → raise `LookupError` if missing (BaseWorker routes to retry/DLQ).
  2. Detect requested mix type from `track.title` via Chain 5's `detect_mix_type`.
  3. Load all `candidates` rows for the track + matching `uploader_reputation` rows in one IN query; missing rows default to 0.0 trust.
  4. Build `CandidateInput` list → call `rank_candidates(...)`.
  5. Persist `candidates.score` (int from scorer) + `candidates.confidence` (track-level: same value on every row, since `candidate.scored.confidence` describes the *decision*, not the candidate). Single transactional flush.
  6. Status transition: `SEARCHING → SCORED` on winner, `→ FAILED_REVIEW` on no candidates. Only transitions FROM SEARCHING, so replays don't regress a track another worker has moved forward.
  7. Emit: `candidate.scored` for `auto` / `reject` decisions (winner's id) OR `review.requested` for `review` (`reason=confidence_gap`, `candidate_ids` = ranked order, pre-rejects excluded) / no-candidates (`reason=failed_review`, `candidate_ids=[]`). Event_id = `uuid5(SCORING_NAMESPACE, "<event_type>:<input_event_id>")` where `SCORING_NAMESPACE = d8f3c9e1-7a2b-4c6d-9e5f-3a8b1c7d2e4f`. Distinct output event_types under the same input event_id produce distinct event_ids — `candidate.scored` and `review.requested` derived from the same `search.completed` never collide.
- 139 new tests green via per-service `python -m pytest`:
  - `shared/scoring/tests` (116): 25 parametrized golden cases covering the mix/quality/trust/penalty matrix + boundary cases at S_REJECT and S_MIN, per-component unit tests (mix priority lookup, quality lookup, `is_rejected_quality`, trust clamp, filename mix-type detection, radio/live/wrong-remix penalties, remix-artist extraction), `decide()` boundary tests (above/below S_MIN, at G_AUTO, at S_REJECT), `rank_candidates()` multi-candidate behavior (empty, single, gap-routes-to-review, tiebreak by UUID, trust lookup, pre-rejected tail, winner-below-S_MIN-routes-to-reject-even-with-huge-gap), 3 determinism tests (rerun, input reordering, no global state).
  - `services/scoring-worker/tests` (23): event_id determinism (3) + cross-event_type distinction, persistence of score + confidence, status SEARCHING→SCORED, all 4 emit branches (auto, reject, review confidence_gap, no-candidates failed_review), uploader trust lookup affects winner, replay event_id stability, replay does NOT regress track status (manually advanced to DOWNLOADING and re-handle()), payload `parse_event` round-trip for both output event types, gap/confidence persistence on every candidate, pre-rejected bitrate excluded from winner selection but row still persisted with score=0, full `run_once()` round-trip from `queue:search.completed` → both output streams with PEL drained, envelope fields (emitter/lane/emitted_at).

API changes: first emissions of `candidate.scored` and `review.requested` on their streams. Event models already existed in `shared/queue/events.py` (Chain 3); this is the first chain that publishes them.

Schema changes: none. Writes existing `candidates.score` + `candidates.confidence` and `tracks.status` (`searching → scored | failed_review`). Reads `uploader_reputation` (no writes).

Frozen-file changes: none. Chain 7 stayed within the contract.

Resolved questions: **G_AUTO=25, S_MIN=60, S_REJECT=30** (Balanced preset). Co-resolved the implied score scale (Extended 100 / Original 80 / Club 70 / Edit 50 / DJ Tool 40 / Unknown 30 / Radio 20; FLAC 50 / 320 30 / 256 10; trust additive [0, 30] clamp; Radio −50 / Live −40 / Wrong Remix −30) — DOMAIN_RULES.md only specified order + penalty deltas, not absolute point values. Both `open-questions.md` entries struck through with a new resolution-log line.

Known issues:
- AAC / WAV / OGG candidates score 0 on the quality component (table only covers FLAC + MP3 320/256) but can still win on mix-priority alone (Extended AAC = 100, above S_MIN). If we never want non-FLAC/MP3 to auto-download, add a hard codec gate before scoring; current behaviour treats them as "lower-quality unknowns".
- Pre-rejected bitrates (128/160/192/224 non-FLAC) are persisted with score=0, confidence=track-level, excluded from winner selection. The current `candidate.scored` payload doesn't surface a separate "rejected count" — Chain 10 dashboard will need a `score=0` query if it wants to display it.
- `services/scoring-worker/` not yet in `docker-compose.yml` (same deferral as normalization-worker, search-worker, spotify-worker). When adding, mirror normalization-worker entry: `restart: unless-stopped`, `depends_on: [redis healthy, postgres healthy, api healthy]`, `env_file: .env`, no volumes.
- Wrong-remix detection uses whole-string equality after case/whitespace normalization. "(Eric Prydz Edit Remix)" vs "(Eric Prydz Remix)" fires the penalty even though it's the same remixer. Acceptable for V1 — prefer a false-positive 30-point penalty over silently accepting the wrong remix.
- Remix-artist regex matches `Remix | Rmx | Bootleg`. Extend the alternation if slskd filenames commonly use other tags (`VIP`, `Flip`, `Rework`). Bare `Mix` is intentionally excluded.
- Track-level confidence (same value on every candidate row) is what `EVENT_SCHEMAS.md` describes — `candidate.scored.confidence` is the *decision's* confidence, not the candidate's. The dashboard / review UI should treat it as a track attribute.
- Score field is INTEGER in `DATABASE_SCHEMA.md` but `CandidateScored.score` is `float` in `shared/queue/events.py`. Pydantic coerces int → float on emission; no data loss in either direction.

Next tasks: Chain 8 (Validation Pipeline + Download) per `prompts/build/08-*.md`. Consumes `candidate.scored` (decision=auto) via `download-worker` (Chain 8 work too), then `download.completed` → Stage 1 validation → `validation.completed` (lane=hot) → fan-out to Stage 2 if `suspicious=true`. Open-questions.md blockers to resolve before starting: spectral cutoff exact values (FLAC <17kHz / MP3 320 <16kHz — confirm against a test corpus), concurrent downloads cap, concurrent audio analyses cap, total expected library size in TB.

## Milestone history

- Chain 7 (2026-05-11): Scoring engine. Pure deterministic `shared/scoring/` library (constants + frozen-slot models + per-rule components + scorer with stable UUID tiebreak + `clamp(gap/G_AUTO, 0, 1)` confidence) and `services/scoring-worker/` BaseWorker subclass that loads candidates+trust, runs `rank_candidates`, persists score+confidence, advances `SEARCHING → SCORED | FAILED_REVIEW`, and emits `candidate.scored` (auto/reject) or `review.requested` (review/failed) with `uuid5("<event_type>:<input_event_id>")` derived event_ids. 139 new tests green (116 library + 23 worker). Resolved open questions: G_AUTO=25, S_MIN=60, S_REJECT=30 + full implied score scale. Archived: docs/history/2026-05-11-chain-6.md
- Chain 6 (2026-05-11): Search system. `services/search-worker/` consumes `track.normalized`, fans out 5 DOMAIN_RULES queries through `SlskdHttpClient` (Protocol-injected for tests), caches per-query results in Redis hash `cache:search:<sha256>` with 24h TTL, collapses `(uploader, filename)` duplicates, persists `candidates` rows with placeholder score/confidence, emits `search.completed` with uuid5-derived event_id for downstream dedup. 52 new tests green (7 query-plan + 11 cache + 10 dedup + 6 HTTP-client via httpx MockTransport + 18 worker integration). Archived: docs/history/2026-05-10-chain-5.md
- Chain 5 (2026-05-10): Normalization engine + first real BaseWorker subclass. Deterministic `shared/normalization/` library (rules / mix_types / aliases) with 56 golden cases + 3 determinism tests; `services/normalization-worker/` consumes `track.discovered` and emits `track.normalized` with `uuid5`-derived event_id for downstream dedup. 104 new tests green (93 library + 11 worker). Archived: docs/history/2026-05-10-chain-4.md
- Chain 4 (2026-05-10): Spotify ingestion service (REST-triggered, not a BaseWorker subclass). OAuth helpers + atomic token store, paginated Spotify client with 401-refresh/transient retries, ingestion orchestrator with snapshot-based delta + per-track upsert, CLI. 52 tests green. Arch-revision to WORKER_CONTRACTS.md (rev 1 → 2) clarifying the trigger model. Archived: docs/history/2026-05-10-chain-3.md
- Chain 3 (2026-05-10): Redis-streams queue layer (publisher, consumer, retry, DLQ, gear lever) + `BaseWorker` universal contract; 46 tests green via fakeredis. Archived: docs/history/2026-05-10-chain-2.md
- Chain 2 (2026-05-10): SQLAlchemy 2.x models + Alembic 0001 baseline + repository layer + auto-migration on api boot. Archived: docs/history/2026-05-10-chain-1.md
- Chain 1 (2026-05-10): Docker Compose foundation (redis + postgres + FastAPI api), shared config, JSON logging, /health, pytest. Archived: docs/history/2026-05-09-workspace.md
- Workspace established (2026-05-09): all planning docs and prompts created. Archived: docs/history/2026-05-09-workspace.md
