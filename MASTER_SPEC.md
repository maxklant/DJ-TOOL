---
status: frozen
frozen_at: 2026-12-17
revision: 3
budget_tokens: 4800
---

<!-- rev 3 (2026-12-17, requested by Max): Chain 17 (Rekordbox playlist import) added to the V2 scope. -->

<!-- rev 2 (2026-12-17, approved by Max): V2 scope added for the NAS library work (Chains 12-16). Rule-based set building moves out of the exclusions; ML recommendation, automatic crate generation and transition AI stay excluded. -->

# MASTER_SPEC — DJ Tool

## Project identity

Personal DJ music-intelligence and acquisition pipeline for EDM workflows. Single-user, single-machine V1 with future-compatible service boundaries.

**Not** a SaaS, multi-tenant platform, or commercial service.

## Primary goals

- Automate playlist ingestion from Spotify.
- Acquire the highest-quality version of each track via slskd.
- Prioritize DJ-friendly mixes (Extended > Original > Club > Edits > Radio).
- Minimize manual review — auto-decide when confidence is high.
- Generate a Rekordbox-ready library with embedded metadata.

**Target automation rate:** 70–90% of tracks ingested without human intervention.

## Deployment

- **Host:** Windows.
- **Backend environment:** WSL2 (Linux).
- **Orchestration:** Docker Compose.
- **Hardware target:** i7-1165G7 / 16GB RAM. Optional secondary GTX 1050 Ti machine for V2+.

## Architecture principles

- Event-driven.
- Stateless workers (state lives in Postgres + Redis).
- Replayable jobs (events are durable; reprocessing is safe).
- Idempotent processing.
- Deterministic normalization (same input → same output).
- Confidence-scored decisions with threshold-based auto/review/reject routing.
- Staged validation (cheap checks first, deep analysis only when suspicious).
- Cache-first processing.
- Modular worker topology — each worker owns one event type to consume and one to emit.

## Pipeline lanes

Two queue lanes:

- **Hot lane** (target ≤15 min from playlist import to dashboard visibility): Spotify import → normalize → search → score → download → stage-1 validation. Tracks appear in dashboard with `status: pending_enrichment`.
- **Cold lane** (overnight or idle, gear-lever controlled): stage-2 validation (suspicious files only), BPM/key detection, waveform generation, Chromaprint fingerprinting, duplicate resolution.

The Tinder review UI uses hot-lane artifacts. Reviews can complete before cold-lane finishes.

## Concurrency control

A single Redis key `system:gear` with values `quiet | normal | turbo`. Every worker reads it before claiming a task. Caps:

| Gear | Hot workers | Cold workers |
|---|---|---|
| `quiet` | 1 | 0 |
| `normal` | 2 | 1 |
| `turbo` | 4 | 4 |

V1 sets gear manually via the dashboard. V2 may add auto-idle detection.

## Failure handling

3 attempts per track-step, exponential backoff `[1h, 6h, 24h]`. After exhaustion, the track is set to `status: failed_review` and surfaces in a "Failed" tab of the dashboard for manual decision.

## Core stack

- **Backend:** FastAPI, Python 3.12+, asyncio.
- **Queue / cache:** Redis. (Not RabbitMQ — workload doesn't justify it for V1.)
- **Database:** PostgreSQL.
- **Frontend:** React, TypeScript, Tailwind, Framer Motion, Zustand, TanStack Query, Wavesurfer.js.
- **DSP / audio:** ffmpeg, librosa, Chromaprint, SoX. Essentia optional (staged integration).

## Audio mix priorities

1. Extended Mix
2. Original Mix
3. Club Mix
4. Intro/Outro Edit
5. DJ Tool
6. Radio Edit (fallback only — heavy penalty)

Live versions and wrong remixes are penalized further (see `DOMAIN_RULES.md`).

## Quality priorities

- **Preferred:** FLAC (lossless WEB releases), MP3 320 kbps as fallback.
- **Rejected:** 128 kbps, 192 kbps, YouTube rips, files with low spectral cutoff, fake-FLAC transcodes.

## Validation policy

Staged. Stage 1 is cheap (bitrate, codec, duration, metadata, spectral quick-scan); Stage 2 is expensive and only runs on Stage 1's "suspicious" outputs (full spectrogram, transcode detection, clipping, fingerprint).

Spectral cutoff thresholds (see `DOMAIN_RULES.md` for exact values, parked for review in `open-questions.md`):
- FLAC: cutoff < 17 kHz → suspicious.
- 320 kbps: cutoff < 16 kHz → suspicious.

## Review policy

Threshold confidence-gap. Auto-approve when the top candidate's score exceeds the runner-up by a configured gap; otherwise route to human review. UI is Tinder-style with mandatory keyboard shortcuts:

- Right / →: approve
- Left / ←: reject
- Up / ↑: archive as alternate

## Storage policy

Keep one canonical version per track. Alternates are archived, compressed, and auto-deleted after 30 days. The `downloads` table records `archived_at` and `delete_after` per file.

## V1 inclusions

Spotify ingestion, playlist sync, slskd integration, normalization engine, scoring engine, auto-download routing, review queue, audio validation (staged), BPM/key detection, duplicate detection (Chromaprint), Rekordbox export, dashboard, Tinder review workflow, archive management, uploader trust scoring.

## V1 exclusions

- ML ranking
- Distributed execution
- Beatport enrichment (planned for V2)
- Recommendation systems
- Vector databases
- Automatic crate generation
- Transition intelligence
- Advanced cue-point AI
- GPU acceleration

These are explicitly out of scope until V1 is stable. `CLAUDE_RULES.md` requires sessions to refuse implementation requests for these.

## V2 scope (approved 2026-12-17)

V1 is running on the homelab server. V2 adds the homelab's NAS music library as a second, read-only library next to the acquisition pipeline:

- NAS library browsing (Collection page) — Chain 12
- Camelot key for library tracks without a key tag — Chain 13
- **Manual set builder with rule-based next-track suggestions** (neighbouring Camelot key, tempo within a tolerance, same genre folder). The DJ picks every track; nothing is generated automatically — Chain 14
- Rekordbox XML export of sets — Chain 15
- Manual download queue (wanted tracks + store links; the DJ downloads by hand) — Chain 16
- Rekordbox playlist import: playlists from a Rekordbox XML export become sets of NAS library tracks — Chain 17

Still excluded in V2: ML ranking, learned recommendation systems, automatic crate or set generation, transition AI (beyond the fixed key/tempo rules above), advanced cue-point AI, and automating third-party download gates (follow/like/repost tasks).

## Most likely failure modes

The biggest risk is not download failure. It is:

- Metadata ambiguity (wrong remix tagged as right one).
- False-positive quality detection (clean FLAC flagged as fake).
- Duplicate drift (same track ingested under different normalized names).
- Queue / search explosion (one playlist generating millions of slskd queries).
- State inconsistency across worker restarts.

The architecture must therefore prioritize: deterministic normalization, caching, confidence scoring, idempotent workers, replayable events, immutable processing history.
