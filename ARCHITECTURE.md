---
status: frozen
frozen_at: 2026-12-17
revision: 7
budget_tokens: 10000
---

<!-- rev 7 (2026-12-17): Chain 17 added the Rekordbox playlist import (`POST /sets/import/rekordbox`). -->

<!-- rev 6 (2026-12-17): Chain 16 added the wanted list (`/wanted`, manual download queue); library-scanner ticks entries off. -->

<!-- rev 5 (2026-12-17): Chain 15 added Rekordbox XML export of sets (api, `REKORDBOX_LIBRARY_ROOT`). -->

<!-- rev 4 (2026-12-17): Chain 14 added DJ sets (`/sets`, rule-based suggestions in shared/library/harmonic.py); api only, no worker. -->

<!-- rev 3 (2026-12-17): Chain 13 added library-analyzer; key estimation promoted to shared/audio_io/key.py. -->

<!-- rev 2 (2026-12-17): Chain 12 added library-scanner and the read-only NAS library mount. -->

# ARCHITECTURE — Service Topology, Lanes, Queues, State

Pasted in any cross-cutting build chain (1, 3, 7, 10) and any chain that introduces or modifies a worker contract.

## Topology overview

```
┌──────────────────────────────────────────────────────────────────┐
│                     Frontend (React/TS)                           │
│          dashboard · queue panels · Tinder review                 │
└────────────────────────┬─────────────────────────────────────────┘
                         │ websocket / REST
┌────────────────────────▼─────────────────────────────────────────┐
│                   api-service (FastAPI)                           │
│        REST endpoints · websocket gateway · auth · health         │
└─────┬──────────────────────────────────────────────────────┬─────┘
      │ pub/sub                                              │ SQL
      ▼                                                      ▼
┌─────────────┐                                       ┌─────────────┐
│   Redis     │   ◄── system:gear (quiet|normal|turbo)│ PostgreSQL  │
│ queue+cache │                                       │  durable    │
└──────┬──────┘                                       └─────────────┘
       │ events
       ▼
┌─────────────────────────────────────────────────────────────────┐
│                       Workers (Python/asyncio)                   │
│                                                                  │
│  HOT LANE (target ≤15 min)                                       │
│   spotify-worker → normalization-worker → search-worker          │
│   → scoring-worker → download-worker → validation-worker (S1)    │
│                                                                  │
│  COLD LANE (overnight / idle, gear-controlled)                   │
│   validation-worker (S2) · metadata-worker · fingerprint-worker  │
│   · export-worker                                                │
└─────────────────────────────────────────────────────────────────┘
```

All workers consume from and emit to Redis. State changes are persisted to Postgres. Workers are stateless — restart-safe.

## Services

| Service | Role | Lane |
|---|---|---|
| `api-service` | FastAPI orchestration, websocket gateway, REST | n/a |
| `redis-service` | Queue + cache + `system:gear` key | n/a |
| `postgres-service` | Persistent state | n/a |
| `spotify-worker` | Playlist ingestion, delta detection | hot |
| `normalization-worker` | Metadata cleanup, mix detection, query prep | hot |
| `search-worker` | slskd queries, search expansion, caching | hot |
| `scoring-worker` | Candidate ranking, confidence scoring | hot |
| `download-worker` | Download orchestration, retries | hot |
| `validation-worker` (S1) | Stage 1 validation | hot |
| `validation-worker` (S2) | Stage 2 validation (suspicious only) | cold |
| `metadata-worker` | BPM, Camelot, waveform | cold |
| `fingerprint-worker` | Chromaprint, dedup decisions | cold |
| `export-worker` | Rekordbox export, metadata embedding | cold |
| `library-scanner` | Indexes the read-only NAS library into `library_tracks` (Chain 12) | periodic |
| `library-analyzer` | Camelot key for NAS tracks without a key tag; results in the DB only (Chain 13) | cold |
| `frontend-service` | React dev/prod build | n/a |

The NAS library (`NAS_LIBRARY_HOST`, mounted read-only at `/nas` in `api` and `library-scanner`) is a second, independent library: the homelab sorter files tracks there, the DJ tool only reads it. The api serves it at `/library` (Chain 12).

DJ sets (Chain 14) are ordered lists of NAS library tracks in `dj_sets` / `dj_set_tracks`. The api serves them at `/sets` and computes next-track suggestions on request with the fixed rules in `shared/library/harmonic.py` (Camelot neighbours, tempo tolerance, genre folder). No worker and no event is involved; the same input always gives the same suggestions.

Sets leave the tool as Rekordbox XML (Chain 15): `GET /sets/{id}/rekordbox.xml` and `GET /sets/export/rekordbox.xml` build a `DJ_PLAYLISTS` document on request (`shared/library/rekordbox_xml.py`). Track locations point at the NAS library as the laptop sees it (`REKORDBOX_LIBRARY_ROOT`, default `M:/bibliotheek`, the mapped `muziek` share), so Rekordbox plays the files straight from the NAS. The tool never writes Rekordbox's own database. Files missing from the NAS are left out of the export.

The other direction (Chain 17): `POST /sets/import/rekordbox` takes the XML Rekordbox writes with "Export Collection in xml format" as the request body (up to 100 MB). Every playlist becomes a set (`source = 'rekordbox'`, keyed on the playlist's folder path); a later import replaces the track list of that set and leaves hand-made sets alone. Tracks are matched to the NAS library by location when it already points under `REKORDBOX_LIBRARY_ROOT`, otherwise by artist and title with the rules in `shared/library/wanted.py`. Tracks not on the NAS are reported and, on request, put on the wanted list. The tool reads only the export file, never Rekordbox's own database.

The wanted list (Chain 16) is a manual download queue in `wanted_tracks`, served at `/wanted`. Max adds tracks himself or imports the playlist tracks the pipeline gave up on (rejected / failed review). The api only builds store search links; Max opens them, gets the file himself and puts it in the NAS `inkomend` folder (the homelab sorter files it into the library). After a scan that changed files, the library-scanner marks entries whose track is now in the library as `found`. The tool never downloads from these sites, never follows links and never automates download gates.

`validation-worker` is split by stage but shares code. The two stages are deployed as separate processes consuming different events (see `WORKER_CONTRACTS.md`).

## Pipeline lanes

### Hot lane — target ≤15 min, playlist-import to dashboard-visible

Event flow:

```
playlist.imported → track.discovered → track.normalized → search.completed
  → candidate.scored → download.completed → validation.completed (lane=hot)
```

When `validation.completed.lane=hot` lands, the track's status moves to `pending_enrichment` and it appears in the dashboard. Tinder review is unblocked at this point.

### Cold lane — overnight / idle, gear-controlled

Triggered by `validation.completed.lane=hot` (which fans out to a cold-lane scheduler). Cold lane events:

```
validation.completed (hot)
  → validation.completed (cold, only if Stage 1 flagged suspicious)
  → metadata.enriched
  → fingerprint.completed
  → library.exported
```

Cold-lane workers respect `system:gear` strictly — `quiet` mode pauses them entirely.

## Redis keys

| Key | Type | Owner | Purpose |
|---|---|---|---|
| `system:gear` | string (`quiet|normal|turbo`) | api-service writes; all workers read | concurrency control |
| `queue:<event_type>` | stream | publishers/consumers | event delivery |
| `cache:search:<query_hash>` | hash | search-worker | search result cache (TTL 24h) |
| `cache:fingerprint:<file_hash>` | hash | fingerprint-worker | fingerprint cache |
| `lock:track:<track_id>` | string | any worker | pessimistic lock during multi-step ops |
| `retry:<event>:<id>` | hash | any worker | retry counter + next-attempt timestamp |

All key prefixes are reserved. New keys must be added to this table in an `arch-revision:` commit.

## Event delivery

Events are Redis streams (`XADD` / `XREAD`). Each worker has a consumer group named after itself. Failed message handling uses `XPENDING` + `XCLAIM` for dead-letter routing.

Event payloads are JSON, validated against schemas in `EVENT_SCHEMAS.md`. Every event carries `lane: "hot" | "cold"` (where applicable) and an `event_id` (UUID) for idempotency.

## Persistence boundary

Postgres holds the durable state. Redis holds ephemeral state (queues, caches, locks). On Redis loss, queues are rebuildable from Postgres state — this is the recovery path.

Worker writes to Postgres are wrapped in transactions per event. A worker that crashes mid-event leaves no partial state visible.

## Configuration

A shared config module (Chain 1) reads from env vars. Notable keys:

- `POSTGRES_URL`, `REDIS_URL`
- `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REDIRECT_URI`
- `SLSKD_HOST`, `SLSKD_API_KEY`
- `MUSIC_LIBRARY_PATH` (host-side, bind-mounted into containers)
- `ARCHIVE_PATH`, `EXPORT_PATH`
- `NAS_LIBRARY_HOST`, `REKORDBOX_LIBRARY_ROOT` (Chains 12 and 15)
- `LOG_LEVEL`

`.env.example` is committed; `.env` is gitignored.

## Observability

- Structured JSON logs (one event per worker action).
- Health check endpoint per service (`/health`).
- Optional Prometheus metrics (Chain 10 may add exposition).
- No distributed tracing in V1.

## Failure recovery

- **Worker crash:** event remains in stream; consumer group reassigns on restart.
- **Redis loss:** queues are reconstructed from Postgres state by the api-service on boot.
- **Postgres loss:** restored from backup; backups are local (Chain 1 sets up a daily `pg_dump`).
- **Disk full:** archive auto-deletion (Storage policy, MASTER_SPEC) reclaims space.

## Deployment

Docker Compose. One `docker-compose.yml` at repo root. Each service has its own folder under `services/<name>/` with a Dockerfile and source. Music library path is bind-mounted into all workers that need it.

The host is Windows; backend runs in WSL2; Docker Desktop bridges. The path `C:\Bureaublad\ALL PROJECTS(programming)\DJ TOOL` is mounted into containers as `/workspace`.

## Future-compatibility (V2+)

The architecture preserves these expansion paths without designing for them in V1:

- Distributed workers (multiple machines): swap Redis for a clustered Redis or Sentinel; workers already addressable by service name.
- NAS storage: `MUSIC_LIBRARY_PATH` becomes a network mount.
- Remote dashboard: api-service is already FastAPI/REST/websocket; add a public reverse proxy.
- Beatport enrichment: a new `beatport-worker` consumes `metadata.enriched`, emits a new `metadata.beatport-enriched` event; no existing worker changes.

V1 must not implement any of these, but must not block them either.
