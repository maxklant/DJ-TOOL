---
chain: 8
name: validation-pipeline
status: ready
budget_tokens: 2000
---

# Build Chain 8 — Validation Pipeline

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- DOMAIN_RULES.md  (sections: Quality priority, Spectral validation)
- ARCHITECTURE.md  (sections: Pipeline lanes — both lanes touch this)
- EVENT_SCHEMAS.md  (sections: download.completed, validation.completed)
- WORKER_CONTRACTS.md  (sections: validation-worker S1 + S2, download-worker)
- DATABASE_SCHEMA.md  (tables: downloads, validations)
- current-state.md
- open-questions.md  (resolve concurrent audio analyses cap, library size budget, exact spectral cutoffs)

## Goal
Build the staged validation pipeline plus the download-worker that feeds it. Stage 1 cheap checks run on every download; Stage 2 deep analysis runs only on suspicious files. Emits `validation.completed` (stage=1 hot lane, stage=2 cold lane).

## In scope
- `services/download-worker/` (BaseWorker subclass) — slskd file transfer, hash-on-receive, archive routing for losers.
- `services/validation-worker/` — single codebase, two deployed processes (one per stage).
- Stage 1: bitrate, codec, duration sanity, metadata sanity, spectral quick-scan (FFT on 5s slice).
- Stage 2: full spectrogram, clipping detection, transcode detection (fake-FLAC heuristics), Chromaprint generation.
- Test corpus: a small set of known-good and known-bad audio files in `services/validation-worker/tests/fixtures/`.
- All audio dependencies (ffmpeg, librosa, Chromaprint) added to docker-compose worker images.

## Out of scope (DO NOT TOUCH)
- Metadata enrichment (BPM, key — Chain 9).
- Frontend.
- Beatport (V2+).

## Success criteria
- `pytest services/download-worker/tests` passes (mocked slskd).
- `pytest services/validation-worker/tests` passes against the fixture corpus.
- Stage 1 fast-path: a clean FLAC under 100 MB validates in under 3 seconds.
- Stage 2: all known-bad fixtures correctly flagged.
- Suspicious Stage 1 results fan out to Stage 2 queue.
- archived_at/delete_after correctly set for losers in dedup decisions (interplay with fingerprint-worker — but for this chain, just the routing).

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
