---
type: intake
project: dj-tool
created: 2026-05-14
source: Claude Code conversation (--from-conversation); project truth in DJ TOOL/CLAUDE.md + MASTER_SPEC.md
---

# Initial prompt analysis — dj-tool

## Purpose

A personal, single-user EDM DJ music-intelligence pipeline: ingest Spotify playlists, find and download the best available version of each track via slskd (Soulseek), validate audio quality, enrich with BPM/key/waveform, and export a Rekordbox-ready library — with a Tinder-style review UI for ambiguous candidates.

## Stack (detected)

- **Backend:** FastAPI, SQLAlchemy 2 (async) + asyncpg, Alembic, `redis.asyncio` (Redis 7 streams), Pydantic 2, httpx, librosa + matplotlib + numpy + soundfile (audio analysis / spectrograms), mutagen (tag embed), pytest + pytest-asyncio + fakeredis
- **Frontend:** Vite, React 18, TypeScript, Tailwind 3, Framer Motion 11, Wavesurfer.js v7, Zustand 4, TanStack Query v5, Vitest 2
- **Infra:** Docker Compose, Redis 7, Postgres 16, slskd (Soulseek bridge, run as a compose service)
- **External:** Spotify Web API (OAuth Authorization Code flow), Soulseek network via slskd

## Architectural choices (from prompt)

- Event-driven pipeline: Redis streams + consumer groups, one `BaseWorker` contract for all workers — confidence: stated
- 9 pipeline workers + api + slskd, all wired into `docker-compose.yml`; `spotify-worker` is CLI-only (`profile=cli`) — confidence: stated
- Hot/cold lane model with a Redis-backed "gear lever" (`quiet|normal|turbo`) capping per-lane concurrency — confidence: stated
- Frozen-contract workflow: 8 `status: frozen` spec `.md` files, code produced in 11 sequential build chains, changes to frozen files require an `arch-revision:` commit — confidence: stated
- `shared/` pure-library pattern: scoring, normalization, dedup, validation, audio_io, queue, worker, config, spotify_ingest — imported by the services — confidence: stated
- `shared/spotify_ingest/` extraction so both the spotify-worker CLI and the api's `POST /ingest/spotify` import one copy of the ingestion code — confidence: high (V1-integration session)
- slskd as a compose service with `SLSKD_NO_AUTH=true`, port bound to `127.0.0.1` only — confidence: high (V1-integration session)
- `BaseWorker._tick` read-then-acquire: workers read pending+new messages *before* contending for a gear slot, so idle workers blocked on empty streams don't starve workers with real work — confidence: high (V1-integration session)
- `.env` split into container-internal paths (`/library`, `/archive`, `/export`, `http://slskd:5030`) + host bind-mount source vars (`*_HOST` = `C:/dj-tool/*`) — confidence: high (V1-integration session)

## Constraints

- Solo developer — confidence: stated
- Single-user, single-machine; personal use only — confidence: stated
- Windows host + Docker Desktop; target hardware i7-1165G7 / 16 GB RAM — confidence: stated
- Docker Desktop falls over building 11 images in parallel — must build sequentially (`COMPOSE_PARALLEL_LIMIT=1`) — confidence: high (observed this session)

## Open questions

- Back half of the pipeline (download → validation → metadata → fingerprint → export) is unverified end-to-end; only discover → normalize → search → score is proven
- `WORKER_CONTRACTS.md` (frozen) still describes the old acquire-then-read tick order — needs an `arch-revision:` to match the new `base.py`
- No `/auth/spotify/callback` route on the api — Spotify OAuth is CLI-only
- Gear-lane counters (`system:lane:{hot,cold}:active`) can leak a slot if a worker is killed mid-tick — needs a startup reset or key TTL
- All V1-integration work (compose wiring, ingest UI, `base.py` fix, `.env` restructure) is uncommitted at time of writing

## Pinned vault references

See `.brain/links.md`.

## Source

Distilled from the Claude Code conversation of 2026-05-14 plus the project's own
`CLAUDE.md`, `MASTER_SPEC.md`, `README.md`, and `current-state.md`. Those files
are the authoritative project truth — treat this analysis as a snapshot, not a
replacement.
