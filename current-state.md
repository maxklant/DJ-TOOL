# Current State

This file always contains exactly:
1. The most recent compressed delta from the latest completed build chain.
2. A `## Milestone history` list with one line per prior milestone.

Update via the ritual in `CONTEXT_COMPRESSION.md`.

---

## Chain 3 — Queue Layer — 2026-05-10

Completed:
- `shared/queue/events.py` — Pydantic `BaseEvent` envelope + one model per EVENT_SCHEMAS.md event (12 total: playlist.imported, track.discovered, track.normalized, search.completed, candidate.scored, download.completed, validation.completed, metadata.enriched, fingerprint.completed, library.exported, retry.scheduled, review.requested). `EVENT_REGISTRY` keyed by wire event_type; `parse_event(event_type, json|dict)` round-trips with `extra="forbid"`. Stream name = `queue:<EVENT_TYPE>`.
- `shared/queue/publisher.py` — `EventPublisher.publish(event)` does XADD with MAXLEN ~ 10_000 (sized for 500 tracks/day from open-questions.md resolution). Stream wire layout: top-level `event_type`, `lane`, `event_id` fields plus a `payload` JSON field, so DLQ/admin readers can filter without parsing JSON. Also `publish_to_dlq(event_type, payload, reason)` → parallel `queue:<event_type>:dlq` stream.
- `shared/queue/consumer.py` — `EventConsumer(redis, event_type, group, consumer_name)` with `ensure_group()` (idempotent BUSYGROUP), `read(count, block_ms)` for new (`>`), `read_pending(count)` for this consumer's PEL, `ack(message_id)`. `read_pending` uses XPENDING_RANGE + XCLAIM `min_idle_time=0` to round-trip entries; XREADGROUP id=0 is unimplemented in fakeredis 2.x and the XCLAIM path also works on real Redis.
- `shared/queue/retry.py` — `RetryScheduler` keyed by `retry:<event_type>:<event_id>` hash (fields: `attempt`, `next_attempt_at`, `last_reason`). `schedule()` HINCRBYs and computes next_attempt_at = now + RETRY_BACKOFF[attempt-1]; on `attempt >= MAX_ATTEMPTS=3` returns `RetryDecision(exhausted=True, next_attempt_at=None)`. `is_due()` checks the timestamp against an injectable `now` callable. `clear()` DELs on success or exhaustion. RETRY_BACKOFF = `(1h, 6h, 24h)`.
- `shared/queue/dead_letter.py` — `DeadLetterQueue.reclaim_idle(stream, group, consumer_name, min_idle_ms, count)` uses XPENDING_RANGE (no idle filter — fakeredis treats `idle=0` as strict `>0`; XCLAIM's own `min_idle_time` is the authoritative filter and behaves identically on real Redis). `route_to_dlq(event_type, payload, reason)` delegates to `EventPublisher.publish_to_dlq`.
- `shared/queue/gear.py` — `GearLever.try_acquire(lane)` / `release(lane)` via Lua scripts (atomic INCR-and-check / clamped DECR). `GEAR_CAPS` matches DOMAIN_RULES.md (quiet=1/0, normal=2/1, turbo=4/4). `get_gear()` reads `system:gear` with default fallback to `normal` and an explicit warning on unknown values. `set_gear()` validates membership.
- `shared/worker/base.py` — `BaseWorker(ABC, Generic[EventT])`. Subclasses set `WORKER_NAME`, `INPUT_EVENT`, `LANE` and implement `async handle(event)`. Per-tick loop: try_acquire(LANE) → backoff 30s if cap exceeded → process pending-and-due → read new (XREADGROUP `>`) → for each msg: parse_event, on parse failure DLQ + ack + log; on handle exception RetryScheduler.schedule; on exhaustion DLQ + ack + clear retry; on success ack + clear retry → release(LANE). Failed messages remain in PEL (not acked) and are gated by `RetryScheduler.is_due` on subsequent ticks. `run()` is the production loop with stop-event; `run_once()` is the test entry point with block_ms=0 and a no-op gear backoff. Constructor accepts injectable `publisher`, `gear`, `retry_scheduler`, `dead_letter`, `now`, `consumer_name`.
- `shared/queue/tests/` — 46 tests, all green via `python -m pytest shared/queue/tests`. Coverage: every event type round-trips JSON; registry exhaustively matches EVENT_SCHEMAS.md; ensure_group is idempotent; publish→consume→ack happy path; events route to per-type streams; unacked messages return via read_pending; retry backoff math `[1h, 6h, 24h]` and exhaustion at attempt 3; clock-driven `is_due` window; DLQ reclaim across consumers; gear caps for every gear/lane; quiet hot=1 acquire/release/re-acquire; over-release clamped at zero; BaseWorker happy path; 3-failure → DLQ end-to-end; pending skipped while backoff in flight; quiet+held-slot blocks a second hot worker; malformed payload acks + DLQs without invoking handler. fakeredis (2.35) + lupa-backed Lua eval; per-test fresh `FakeRedis(decode_responses=True)` instance.
- `pytest.ini` (repo root) — `asyncio_mode=auto`, `pythonpath=.`, `testpaths=shared`. The existing `services/api/pytest.ini` is unchanged and still drives the api-side suite when invoked from `services/api/`.
- `services/api/requirements.txt` — added `fakeredis[lua]>=2.23,<3.0` so the queue-layer suite runs in the api container too.
- `open-questions.md` — resolved "tracks/day expected throughput" → 500/day starting; logged in the resolution log with affected files.
- `build-roadmap.md` — Chain 3 → done.

API changes: none (no endpoints, models, or DB-layer signatures changed). Workers in chains 4+ that subclass `BaseWorker` get the universal contract for free.

Schema changes: none (Postgres untouched). New Redis keys — codified in code, not yet added to ARCHITECTURE.md's Redis-keys table:
- `queue:<event_type>` (existing slot, now actually written by `EventPublisher`).
- `queue:<event_type>:dlq` (new: parallel poisoned-message stream).
- `retry:<event_type>:<event_id>` (existing slot, now actually written by `RetryScheduler` with the documented hash schema).
- `system:lane:hot:active` and `system:lane:cold:active` (new: per-lane in-flight counters used by the gear lever).

Known issues:
- ARCHITECTURE.md's Redis-keys table doesn't yet list `queue:*:dlq` or `system:lane:<lane>:active`. Updating the table is an `arch-revision:` to ARCHITECTURE.md — defer until a chain (probably 10) needs to surface them in the dashboard.
- Spec ambiguity: DOMAIN_RULES.md says "3 attempts, [1h, 6h, 24h] backoff" — I implemented MAX_ATTEMPTS=3 (handler runs 3 times, 2 backoffs of 1h+6h actually used; 24h is reserved in `RETRY_BACKOFF` for a future bump to 4 attempts). If the intent was "3 retries / 4 total tries", flip MAX_ATTEMPTS to 4 — no other code change needed.
- Failed messages stay in the original consumer's PEL and rely on the same instance to re-process them. If the worker process dies between failure and retry, recovery requires another consumer in the same group calling `DeadLetterQueue.reclaim_idle()` with `min_idle_ms` ≥ the longest backoff (24h). No standalone reaper exists yet — workers in Chains 4–9 should call `reclaim_idle()` on startup; document this in their per-chain implementations.
- `BaseWorker.LANE` is typed `ClassVar[Lane]` (Literal) — subclasses can technically pass any string at runtime; it'll only fail when `gear.try_acquire` looks up the cap dict. Not worth a runtime guard; mypy/pyright catch it.
- Gear acquire bracket spans the whole tick (read + handle) per WORKER_CONTRACTS.md's "claim a task" wording — meaning one process holds one slot for the duration of a batch. With batch=10 in `normal` (hot cap=2), two processes can each be processing 10 messages. If a finer per-message gate is wanted later, move `try_acquire`/`release` into `_process`.

Next tasks: Chain 4 (Spotify Ingestion) per `prompts/build/04-spotify-ingestion.md`. First subclass of `BaseWorker`; will exercise the contract end-to-end. Resolve `open-questions.md`'s "Maximum realistic playlist size in tracks" before starting.

## Milestone history

- Chain 3 (2026-05-10): Redis-streams queue layer (publisher, consumer, retry, DLQ, gear lever) + `BaseWorker` universal contract; 46 tests green via fakeredis. Archived: docs/history/2026-05-10-chain-2.md
- Chain 2 (2026-05-10): SQLAlchemy 2.x models + Alembic 0001 baseline + repository layer + auto-migration on api boot. Archived: docs/history/2026-05-10-chain-1.md
- Chain 1 (2026-05-10): Docker Compose foundation (redis + postgres + FastAPI api), shared config, JSON logging, /health, pytest. Archived: docs/history/2026-05-09-workspace.md
- Workspace established (2026-05-09): all planning docs and prompts created. Archived: docs/history/2026-05-09-workspace.md
