---
chain: 9
name: metadata-intelligence
status: ready
budget_tokens: 2000
---

# Build Chain 9 — Metadata Intelligence

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- DOMAIN_RULES.md  (section: Duplicate detection)
- ARCHITECTURE.md  (sections: Pipeline lanes — cold)
- EVENT_SCHEMAS.md  (sections: validation.completed, metadata.enriched, fingerprint.completed, library.exported)
- WORKER_CONTRACTS.md  (sections: metadata-worker, fingerprint-worker, export-worker)
- DATABASE_SCHEMA.md  (tables: fingerprints, downloads)
- current-state.md

## Goal
Build the cold-lane enrichment trio: metadata-worker (BPM, Camelot, waveform), fingerprint-worker (Chromaprint, dedup decisions), export-worker (Rekordbox-ready library output).

## In scope
- `services/metadata-worker/` — librosa BPM + key, Wavesurfer.js peaks-file generator.
- `services/fingerprint-worker/` — Chromaprint generation, dedup logic per `DOMAIN_RULES.md`, archive losers.
- `services/export-worker/` — folder hierarchy, embed final tags (artist, title, BPM, key) into the audio file via mutagen, copy/move to export path.
- Rekordbox XML generation deferred to V2 (out of scope).
- Tests with the fixture audio corpus from Chain 8.

## Out of scope (DO NOT TOUCH)
- Frontend (Chains 10–11).
- ML / advanced cue AI (V2+).
- Rekordbox XML (V2).

## Success criteria
- `pytest services/metadata-worker/tests` passes (BPM accurate within ±2 on test corpus, Camelot key matches known values).
- `pytest services/fingerprint-worker/tests` passes (duplicate detection correct on a curated dup set).
- `pytest services/export-worker/tests` passes (a track ends up at the correct export path with correct embedded tags).
- End-to-end smoke test (run a single track through chains 4–9, verify it lands in the export path with all metadata).

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
