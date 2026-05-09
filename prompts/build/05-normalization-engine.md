---
chain: 5
name: normalization-engine
status: ready
budget_tokens: 2000
---

# Build Chain 5 — Normalization Engine

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- DOMAIN_RULES.md  (sections: Search expansion / Normalization)
- EVENT_SCHEMAS.md  (sections: track.discovered, track.normalized)
- WORKER_CONTRACTS.md  (section: normalization-worker)
- DATABASE_SCHEMA.md  (table: tracks — normalized_name column)
- current-state.md

## Goal
Build the deterministic normalization worker. Consumes `track.discovered`, applies the rules from `DOMAIN_RULES.md` (strip punctuation, reorder multi-artist, drop feat/ft, normalize remix tags, normalize deluxe/remaster, lowercase, trim), detects mix type, generates aliases, emits `track.normalized`.

## In scope
- `services/normalization-worker/` (BaseWorker subclass).
- `shared/normalization/` library — pure functions, deterministic.
- Mix-type detector (regex + keyword patterns over normalized title).
- Alias generator (3–5 variants per track for query expansion).
- Golden-file tests: a fixture file of `(input, expected_normalized)` pairs covering every rule edge case.
- Same input → same output, every time.

## Out of scope (DO NOT TOUCH)
- search-worker (Chain 6).
- Spotify (Chain 4 — already done).
- Anything beyond emitting `track.normalized`.

## Success criteria
- `pytest shared/normalization/tests` passes the full golden file (target: ≥40 cases).
- `pytest services/normalization-worker/tests` passes (consume → emit round-trip).
- Determinism test: run normalization on the golden corpus 3 times in random order, every output identical.
- Mix-type detector covers all 6 categories from `MASTER_SPEC.md` plus `unknown`.

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
