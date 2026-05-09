---
chain: 6
name: search-system
status: ready
budget_tokens: 2000
---

# Build Chain 6 — Search System

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- DOMAIN_RULES.md  (sections: Search expansion, Quality priority)
- ARCHITECTURE.md  (sections: Redis keys — cache:search, Topology)
- EVENT_SCHEMAS.md  (sections: track.normalized, search.completed)
- WORKER_CONTRACTS.md  (section: search-worker)
- DATABASE_SCHEMA.md  (table: candidates)
- current-state.md
- open-questions.md  (resolve "concurrent downloads cap" if it affects search behavior)

## Goal
Build the search worker. Consumes `track.normalized`, runs slskd queries in the order defined by `DOMAIN_RULES.md`, caches results, collapses duplicates, persists candidates, emits `search.completed`.

## In scope
- `services/search-worker/` (BaseWorker subclass).
- slskd adapter (HTTP API client).
- Query fanout: 5 queries per track, run sequentially, stop early if confident.
- Result cache in Redis (`cache:search:<query_hash>`, TTL 24h).
- Duplicate collapse: same uploader + same filename → one candidate row.
- Per-query 30s timeout.
- Tests with a mocked slskd client (no live network).

## Out of scope (DO NOT TOUCH)
- Scoring (Chain 7).
- Downloads (the actual file transfer happens in download-worker, Chain 8 prep).
- Frontend.

## Success criteria
- `pytest services/search-worker/tests` passes.
- A test track produces ≥1 candidate per query that returns results (mocked).
- Cache hit on identical query within TTL.
- Duplicate-collapse correctly merges candidates with same uploader+filename.
- Timeout enforced (no test takes >30s for a hung mock).

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
