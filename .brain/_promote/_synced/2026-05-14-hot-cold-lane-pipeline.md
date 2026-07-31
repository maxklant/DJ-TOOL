---
type: architecture
project: dj-tool
created: 2026-05-14
updated: 2026-05-14
confidence: high
---

# Hot/cold lane event-driven pipeline with a Redis gear lever

## Context

The pipeline has two latency profiles: get a playlist visible on the dashboard fast (≤15 min), but do the expensive audio enrichment whenever the machine is idle. The whole thing runs on one personal machine (i7-1165G7 / 16 GB), so concurrency must be throttleable.

## Choice

11 stateless Python workers consume from / emit to Redis streams; state is persisted to Postgres. Workers are split into a **hot lane** (spotify → normalization → search → scoring → download → validation-S1, target ≤15 min) and a **cold lane** (validation-S2, metadata, fingerprint, export — overnight/idle). A single Redis key `system:gear` (`quiet|normal|turbo`) caps per-lane concurrency; each worker acquires/releases a slot per tick via the `GearLever`.

## Why

- Decouples "track is usable" from "track is fully enriched" — the dashboard lights up fast, enrichment catches up later.
- One gear key gives the user a single global throttle without restarting anything; workers re-read it every tick.
- Stateless + restart-safe workers mean a crash just re-processes from the PEL.

## Alternatives considered

- Synchronous request/response pipeline — rejected: a slow slskd search would block everything; no natural idle-time batching.

## Consequences

- Wins: fast hot-lane SLO, idle-time cold-lane work, single-knob concurrency control.
- Costs: the gear lever's slot accounting is fragile — counters (`system:lane:{hot,cold}:active`) leak on a mid-tick kill, and the acquire-before-read ordering caused a starvation deadlock (fixed 2026-05-14 — see `.brain/learnings/2026-05-14-baseworker-read-then-acquire.md`).

## Reference

- `ARCHITECTURE.md` (frozen) — "Topology overview", "Pipeline lanes"
- `shared/queue/gear.py`, `shared/worker/base.py`
- Source (verbatim, from `ARCHITECTURE.md`):
  > All workers consume from and emit to Redis. State changes are persisted to Postgres. Workers are stateless — restart-safe.
  > HOT LANE (target ≤15 min): spotify-worker → normalization-worker → search-worker → scoring-worker → download-worker → validation-worker (S1)
  > COLD LANE (overnight / idle, gear-controlled): validation-worker (S2) · metadata-worker · fingerprint-worker · export-worker

## Promote candidate?

YES — "hot/cold lane split + single Redis gear key for global throttle" is a reusable pipeline pattern. Duplicate written to `.brain/_promote/`; vault target `20-patterns/automation/`.
