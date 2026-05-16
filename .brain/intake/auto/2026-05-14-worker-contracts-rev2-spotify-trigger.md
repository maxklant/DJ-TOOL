---
type: decision
project: dj-tool
created: 2026-05-14
updated: 2026-05-14
confidence: medium
---

# WORKER_CONTRACTS.md rev 2 — spotify-worker trigger model

## Context

Surfaced by `/brain-scan` from git history (commit `c827d80`). During Chain 4, the spotify-worker's trigger model needed clarifying, which required editing a frozen spec file — done via the `arch-revision:` process.

## Decision

`WORKER_CONTRACTS.md` was revised from rev 1 → rev 2 to clarify the spotify-worker trigger model: it is REST-triggered, not a `BaseWorker` consumer-group subclass like the other workers.

## Why

- (Inferred from the commit + codebase) the spotify-worker has no upstream event to consume — ingestion is kicked off by a user action, so the universal `BaseWorker` consumer contract did not fit it.
- Recorded here as medium-confidence because the rationale is reconstructed from the commit message + code, not from a captured discussion.

## Reference

- git commit `c827d80`
- `WORKER_CONTRACTS.md` (frozen, revision: 2)
- Source (verbatim, git log):
  > c827d80 arch-revision: WORKER_CONTRACTS.md rev 2 — spotify-worker trigger model

## Promote candidate?

NO — project-specific contract detail.
