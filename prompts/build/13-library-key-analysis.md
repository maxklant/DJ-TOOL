---
chain: 13
name: library-key-analysis
status: done
budget_tokens: 1500
---

# Build Chain 13 — Library Key Analysis

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- WORKER_CONTRACTS.md  (sections: metadata-worker, library-analyzer)
- DATABASE_SCHEMA.md  (table: library_tracks)
- current-state.md

## Goal
Every track in the NAS library gets a Camelot key in the DJ tool, also when the file has no key tag, so filtering on key (Collection page) and harmonic set building (Chain 14) cover the whole library.

## In scope
- Promote the Krumhansl-Schmuckler key estimation from the metadata-worker to `shared/audio_io/key.py` (metadata-worker keeps its public names and behaviour).
- Migration 0006: `key_source`, `key_analyzed_at`, `key_error` on `library_tracks`; scanner upsert keeps measured keys when a file is re-tagged without one.
- `services/library-analyzer/`: cold-lane, gear-controlled, max 2 parallel, 120 s excerpt per track.
- `/library/status` key progress; `key_source` in `/library` items; Collection page shows progress and marks measured keys with `~`.

## Out of scope (DO NOT TOUCH)
- Writing keys into the audio files (NAS library is read-only).
- BPM analysis (the homelab sorter already writes BPM tags).

## Success criteria
- metadata-worker tests unchanged and green after the promotion.
- `quiet` gear pauses the analyzer; a busy cold lane makes it wait.
- A key tag in the file always beats a measured key.
