---
type: learning
project: dj-tool
created: 2026-06-07
confidence: high
---

# Cross-candidate retry must happen inline, not via the BaseWorker exponential backoff

## What happened

V1 download-worker handled one candidate per `candidate.scored` event.
On `SlskdTransferError` (peer offline / 180s no-byte-progress / Soulseek
queue timeout), it raised. BaseWorker scheduled retry on the standard
`[1h, 6h, 24h]` exponential backoff — **but the retry tried the SAME
candidate** because the event still pointed at the same `candidate_id`.

Result: 32 tracks in "downloading" status for hours, waiting on
backoffs to expire, all retrying the same dead peers. Each track took
up to 31 hours to fully fail through 3 cycles before becoming
failed_review.

The scoring-worker has typically picked 1 winner from 50-200 candidates
per track. Wasting hours on the winner's dead peer when 49+ alternatives
sit in the same DB row is a categorical pipeline-throughput problem.

## Lesson

When the unit-of-failure (a slskd peer) is **finer-grained than the
event** (a track with N candidates), the retry strategy must operate at
the unit-of-failure level. Three principles:

1. **Inline cross-alternative retry FIRST**. Try the top-K alternatives
   in the same handle() call before letting the event fail. K=3 is a
   good default — covers ~80% of single-peer-dead cases without burning
   the worker's slot on a track whose top-3 are all bad.
2. **The persisted result reflects the actual outcome**. The download
   row stores the candidate that ACTUALLY downloaded, not the scoring
   winner. The emitted event carries the actual candidate_id too —
   downstream consumers (validation, metadata) work on the real file.
3. **Event-level retry is the safety net for ALL-failed**, not the
   first-line response to ANY-failed. If all 3 alternatives fail, raise
   → BaseWorker schedules retry → next pass gets fresh search results
   (caches may have rotated, peers may have come back).

## Why it matters

- 32 stuck tracks unblocked in minutes instead of hours after deploy.
- Soulseek peer availability is highly volatile minute-to-minute; the
  inline retry catches transient peer-state changes the event-level
  retry never sees.
- The pattern reflects a real engineering distinction:
  - **Event-level retry** (1h/6h/24h) addresses *transient system
    failures* (slskd down, DB unreachable, network blip).
  - **Inline alternative retry** addresses *per-resource failures* (one
    peer dead among many).
  Conflating them wastes both budgets.

## Reference

- `services/download-worker/app/worker.py` — `_try_candidates()` method
  iterates the top `MAX_CANDIDATES_PER_EVENT=3` candidates inline.
  `handle()` queries top-K fallbacks in the pre-flight session, then
  releases the DB before the loop.
- Test: `test_fallback_to_next_candidate_when_primary_fails`.
- Cumulative `download_candidate_failed` log lines = count of times the
  primary failed and a fallback succeeded. In this session: 98+
  fallback-rescues over a few hours of operation.

## Promote candidate?

Yes — the pattern `inline alternative retry distinct from event-level
backoff` applies to any pipeline where one logical event resolves to
multiple physical attempts (DNS round-robin, multi-source download,
multi-endpoint API client, etc.). Worth promoting to
`Second Brain/20-patterns/retry/`.
