---
type: intake
project: DJ TOOL
created: 2026-06-12
updated: 2026-06-12
source: MASTER_SPEC.md + build-roadmap.md + open-questions.md + CLAUDE.md
---

# DJ TOOL — bootstrap intake analysis

Generated 2026-06-12 as part of brain-system bootstrap. Analyses existing project documentation rather than a fresh prompt.

## Purpose

Personal DJ music-intelligence and acquisition pipeline for EDM workflows. Ingests Spotify playlists, finds and downloads the best version of each track via slskd, validates audio quality, enriches with BPM/key, exports a Rekordbox-ready library. Tinder-style review UI for ambiguous candidates.

**Single-user, single-machine. Not a SaaS.** Target automation rate: 70–90% of tracks ingested without human intervention.

## Stack (stated)

- **Backend**: FastAPI, Python 3.12+, asyncio
- **Queue / cache**: Redis (chose over RabbitMQ for V1 workload fit)
- **Database**: PostgreSQL
- **Frontend**: React, TypeScript, Tailwind, Framer Motion, Zustand, TanStack Query, Wavesurfer.js
- **DSP / audio**: ffmpeg, librosa, Chromaprint, SoX (Essentia optional, staged)
- **Orchestration**: Docker Compose
- **Host**: Windows + WSL2 (backend in WSL)
- **Hardware target**: i7-1165G7 / 16GB RAM

Confidence: `stated` — every item is in MASTER_SPEC.md.

## Architectural choices

| Choice | Confidence | Source |
|---|---|---|
| Event-driven, stateless workers, state in Postgres+Redis | stated | MASTER_SPEC §"Architecture principles" |
| Replayable jobs + idempotent processing | stated | MASTER_SPEC §"Architecture principles" |
| Two-lane queue (hot ≤15min, cold overnight/idle) | stated | MASTER_SPEC §"Pipeline lanes" |
| Gear-based concurrency cap (`system:gear` Redis key, quiet/normal/turbo) | stated | MASTER_SPEC §"Concurrency control" |
| Confidence-gap auto/review/reject routing | stated | MASTER_SPEC §"Review policy" |
| Staged validation (Stage 1 cheap, Stage 2 expensive on suspicious only) | stated | MASTER_SPEC §"Validation policy" |
| Single canonical version per track + archive with 30-day TTL | stated | MASTER_SPEC §"Storage policy" |
| Modular worker topology (one event-in, one event-out per worker) | stated | MASTER_SPEC §"Architecture principles" |
| Frozen contracts with explicit `arch-revision:` workflow | stated | CLAUDE.md §"Architecture revision" |
| 11 sequential build chains, no two in-progress | stated | build-roadmap.md §"Cross-chain rules" |

## Constraints

- Solo developer (single-user system, not a team product)
- Hard hardware ceiling: i7-1165G7 / 16GB RAM
- Library budget: 2TB (soft-warn 1.6, hard-stop 1.9)
- Starting throughput: 500 tracks/day
- Max realistic playlist size: 2,500 tracks
- V1 exclusions are HARD: no ML ranking, no distributed execution, no Beatport, no recommendations, no vector DBs, no auto crate generation, no transition intelligence, no GPU. Refuse implementation requests for these.

## Resolved tuning values (as of 2026-05-12)

- Tracks/day: 500
- MAX_CONCURRENT_DOWNLOADS_PER_GEAR: quiet=1, normal=3, turbo=6
- STAGE2_PARALLEL_ANALYSES_PER_GEAR: quiet=0, normal=1, turbo=2
- LIBRARY_BUDGET_GB: 2000
- Max playlist size: 2,500 tracks
- G_auto (confidence gap): 25
- S_min: 60
- S_reject: 30
- Mix priority: Extended 100 / Original 80 / Club 70 / Edit 50 / DJ Tool 40 / Unknown 30 / Radio 20
- Quality: FLAC 50 / MP3 320 30 / MP3 256 10
- Uploader trust: `clamp(trust_score, 0, 30)` (additive)
- Penalties: Radio -50 / Live -40 / Wrong Remix -30
- FLAC_SUSPICIOUS_CUTOFF_HZ: 17000
- MP3_320_SUSPICIOUS_CUTOFF_HZ: 16000
- Tailwind responsive: sm=640, md=768, lg=1024, xl=1280, 2xl=1536

Each value has a source resolution log entry in `open-questions.md` §"Resolution log".

## Open questions (none currently parked)

All previously parked tuning items are resolved as of 2026-05-12. New parked items go in `open-questions.md` with a "Resolve before Chain X" note.

## Build chain status (as of last update)

ALL 11 CHAINS DONE. Infrastructure → Database → Queue → Spotify → Normalization → Search → Scoring → Validation → Metadata Intelligence → Frontend → Tinder Review UI.

Implication for the brain system: this project is past the "build the pipeline" phase. Captures from here on are likely to be:
- Operations gotchas (slskd flakiness, Spotify API changes, audio library quirks)
- Iteration learnings (false-positive rate on spectral analysis, scoring tunings)
- V2 candidate decisions (when to add ML, GPU, Beatport, etc.)

## Likely failure modes (per MASTER_SPEC)

- Metadata ambiguity (wrong remix tagged as right one)
- False-positive quality detection (clean FLAC flagged as fake)
- Duplicate drift (same track ingested under different normalized names)
- Queue / search explosion (one playlist generating millions of slskd queries)
- State inconsistency across worker restarts

The architecture mitigations are: deterministic normalization, caching, confidence scoring, idempotent workers, replayable events, immutable processing history. As real failures occur, expect them to land in `.brain/learnings/` (project-specific) or `.brain/_promote/` (if pattern applies elsewhere).

## Cross-cutting candidates (for .brain/_promote/)

Patterns DJ TOOL invented or refined that likely apply to other projects:

1. **Hot/cold lane queue model with gear-based concurrency** — generic to any workload that has interactive vs background processing tiers
2. **Confidence-gap routing for auto vs human review** — generic to any system with human-in-the-loop verification
3. **Stage 1/Stage 2 staged validation** — generic to cost-asymmetric pipelines (cheap first, expensive on suspicious only)
4. **Single-canonical + archive-with-TTL storage** — generic to any system with versioned artifacts
5. **Frozen contracts with explicit `arch-revision:` workflow** — generic to any AI-collaborative project with stable architectural decisions

These should be drafted in `.brain/_promote/` over time as second-use confirms they generalise.

## Captures generated this session

See `.brain/.captured-this-session.txt` for the slug log.

## See also

- [[../../CLAUDE.md]] — DJ TOOL session entry point
- [[../../MASTER_SPEC.md]] — compressed project truth (frozen)
- [[../../DOMAIN_RULES.md]] — scoring, validation, dedup, retry, gear caps (frozen)
- [[../../ARCHITECTURE.md]] — service topology, hot/cold lanes, queue model (frozen)
- [[../../build-roadmap.md]] — build chain status
- [[../../open-questions.md]] — resolution log
- [[../links]] — vault references for this project
- `[[programming-brain:project-brain-workflow]]` — the full lifecycle this bootstrap implements
