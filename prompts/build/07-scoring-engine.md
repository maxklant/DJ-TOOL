---
chain: 7
name: scoring-engine
status: ready
budget_tokens: 2000
---

# Build Chain 7 — Scoring Engine

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- DOMAIN_RULES.md  (full file — most of it relevant)
- EVENT_SCHEMAS.md  (sections: search.completed, candidate.scored, review.requested)
- WORKER_CONTRACTS.md  (section: scoring-worker)
- DATABASE_SCHEMA.md  (tables: candidates, uploader_reputation)
- current-state.md
- open-questions.md  (resolve G_auto, S_min, S_reject before starting)

## Goal
Build the scoring worker. Consumes `search.completed`, ranks candidates per `DOMAIN_RULES.md` (mix priority, quality, uploader trust, penalties), computes confidence-gap, emits `candidate.scored` with decision auto/review/reject.

## In scope
- `services/scoring-worker/` (BaseWorker subclass).
- `shared/scoring/` pure scoring library (deterministic).
- Score components: mix priority (table), quality (table), uploader trust lookup, penalties.
- Confidence-gap calculator using G_auto/S_min/S_reject from `open-questions.md`.
- Routing: auto → emit `candidate.scored` with winner; review → emit `review.requested`; reject → emit `candidate.scored` with `decision=reject`.
- Tests: golden cases for every scoring rule; gap edge cases.

## Out of scope (DO NOT TOUCH)
- Download (Chain 8 prep / 8).
- Validation (Chain 8).
- Frontend.

## Success criteria
- `pytest shared/scoring/tests` passes (≥20 golden cases).
- `pytest services/scoring-worker/tests` passes round-trip.
- Determinism: rerun on the same input set, identical output every time.
- Routing decisions match the rules (auto when gap ≥ G_auto, etc.).

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
