---
chain: 3
name: queue-layer
status: ready
budget_tokens: 2000
---

# Build Chain 3 — Queue Layer

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- ARCHITECTURE.md  (sections: Redis keys, Event delivery)
- EVENT_SCHEMAS.md
- DOMAIN_RULES.md  (sections: Retry policy, Concurrency caps)
- current-state.md
- open-questions.md  (resolve "tracks/day expected throughput" before starting)

## Goal
Build the Redis stream abstraction every worker will use: publish, subscribe, ack, retry with backoff, dead-letter, gear-lever check. A worker subclass framework that handles the universal contract from `WORKER_CONTRACTS.md`. All event schemas validated.

## In scope
- `shared/queue/` — publisher and consumer abstractions over Redis streams.
- `shared/queue/events.py` — Pydantic models for every event schema (one class per event), validating against `EVENT_SCHEMAS.md`.
- `shared/queue/retry.py` — backoff scheduler `[1h, 6h, 24h]` per `DOMAIN_RULES.md`.
- `shared/queue/dead_letter.py` — XPENDING/XCLAIM-based DLQ routing.
- `shared/queue/gear.py` — read `system:gear`, return concurrency cap for the caller's lane.
- `shared/worker/base.py` — `BaseWorker` class implementing the universal contract.
- Tests: in-memory Redis (fakeredis or testcontainers); publish/consume/ack/retry/DLQ all green.

## Out of scope (DO NOT TOUCH)
- Specific worker implementations (Chains 4–9).
- Database (only consume the repository layer from Chain 2).
- Frontend.

## Success criteria
- `pytest shared/queue/tests` passes.
- A `BaseWorker` subclass with one mock event handler can be instantiated, processes events, retries on raised exceptions per the policy, dead-letters after 3 attempts.
- Setting `system:gear=quiet` causes a hot-lane worker to wait when a second concurrent task is attempted.
- Every event schema from `EVENT_SCHEMAS.md` has a Pydantic model and is round-trippable.

## Output format
- Files: full contents for new files; diffs.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
