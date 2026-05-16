# DJ Tool

Personal EDM DJ music-intelligence pipeline. Spotify playlist → slskd download of the best version → validation + BPM/key/waveform enrichment → Rekordbox-ready export. Tinder-style review for ambiguous candidates.

Single-user, single-machine. Built in 11 sequential build chains under `prompts/build/`.

## Current state

| Chain | Module | Status |
|---|---|---|
| 1 | Infrastructure (Docker, Redis, Postgres, FastAPI scaffold) | done |
| 2 | Database layer (SQLAlchemy 2 + Alembic + repos) | done |
| 3 | Queue layer (Redis streams + `BaseWorker` + DLQ + gear lever) | done |
| 4 | Spotify ingestion (OAuth + playlist delta) | done |
| 5 | Normalization engine (title/artist + mix detection) | done |
| 6 | Search system (slskd fanout + cache + dedup) | done |
| 7 | Scoring engine (score + confidence-gap routing) | done |
| 8 | Validation pipeline (Stage 1 + Stage 2 + download) | done |
| 9 | Metadata intelligence (BPM, Camelot, waveform, fingerprint, export) | done |
| 10 | Frontend foundation (React shell + WS + 5 queue panels) | done |
| 11 | Tinder review UI (swipe deck + waveform + spectrogram + shortcuts) | done |

All 11 chains complete, **plus a V1-integration pass**: the 9 workers + slskd are now wired into `docker-compose.yml`, Spotify import is UI-triggered, and the pipeline has been run end-to-end. The **front half is proven** — an 800-track playlist flowed discover → normalize → search (live slskd) → score. The **back half (download → validation → metadata → fingerprint → export) is not yet verified** — see "What's left" below.

See `current-state.md` for the full delta and milestone history.

## Prereqs

- Windows host (paths below assume Windows) or Linux/macOS
- Docker Desktop — give it ≥6 GB RAM (Settings → Resources), the build is heavy
- Node 20+ (for the frontend dev server)
- Python 3.12+ (only if you want to run the test suites locally)
- A Soulseek account (username + password) — slskd registers it on first connect if it doesn't exist yet
- A Spotify developer app (`SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`)

slskd runs as a compose service now — you do **not** install it on the host.

## First-time setup

```bash
cp .env.example .env
```

Fill in `.env`:
- `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`
- `SPOTIFY_REDIRECT_URI=http://127.0.0.1:8000/auth/spotify/callback` (Spotify deprecated `localhost`)
- `SLSKD_SLSK_USERNAME`, `SLSKD_SLSK_PASSWORD` — your Soulseek login
- `SLSKD_API_KEY` — any 64-char string (slskd auth is disabled on the internal network anyway)
- Host bind-mount paths `MUSIC_LIBRARY_HOST` / `ARCHIVE_HOST` / `EXPORT_HOST` / `DOWNLOADS_HOST` (default `C:/dj-tool/*`)
- Leave `MUSIC_LIBRARY_PATH` / `ARCHIVE_PATH` / `EXPORT_PATH` / `SLSKD_HOST` at their container-internal defaults (`/library`, `/archive`, `/export`, `http://slskd:5030`)

Create the host folders the workers bind-mount:

```powershell
mkdir C:/dj-tool/library C:/dj-tool/archive C:/dj-tool/export C:/dj-tool/downloads C:/dj-tool/downloads/incomplete
```

(slskd does not auto-create `downloads/incomplete` — it must pre-exist.)

Frontend deps:

```bash
cd services/frontend && npm install && cd ../..
```

## Run the stack

```bash
# Builds + starts redis, postgres, api, slskd, and all 9 workers.
# (spotify-worker stays profile=cli and does not auto-start.)
# If Docker Desktop falls over building 11 images in parallel:
#   COMPOSE_PARALLEL_LIMIT=1 docker compose build
docker compose up -d --build

# Frontend dev server
cd services/frontend && npm run dev
# Dashboard: http://localhost:5173
```

`/api` and `/ws` are proxied by Vite to `localhost:8000`.

### Verify it's alive

```bash
curl http://localhost:8000/health
# → {"status":"ok","redis":"ok","postgres":"ok"}

docker compose ps          # 13 containers, all "running"
docker compose logs slskd  # should show "Logged in to the Soulseek server as <you>"
```

## One-time Spotify OAuth bootstrap

There is no `/auth/spotify/callback` route yet, so the token is minted via the CLI. PowerShell helper scripts wrap the docker commands:

```powershell
# 1. Print the authorize URL
.\scripts\spotify-auth-url.ps1
#    → open the URL, click Agree. The browser lands on a 404 page — that's fine.
#      Copy the whole URL from the address bar (Ctrl+L, Ctrl+C).

# 2. Exchange the code (reads it from your clipboard, strips paste artifacts)
.\scripts\spotify-auth-paste.ps1
#    → "tokens written to /app/data/spotify_tokens.json"
```

The token is written to `data/spotify_tokens.json`, bind-mounted into both the api and the spotify-worker, and the refresh token is long-lived — you do this once.

## Importing a playlist

In the dashboard TopBar, paste a Spotify playlist URL or ID into the **Import** field and click the button. The api runs the ingestion in-process (`POST /ingest/spotify`), writes `tracks` rows, and emits `track.discovered` events. Tracks appear in the **Pending** panel within ~1s and the workers take them from there.

You can also hit the endpoint directly:

```bash
curl -X POST http://localhost:8000/ingest/spotify \
  -H "Content-Type: application/json" \
  -d '{"playlist":"https://open.spotify.com/playlist/<id>"}'
```

**Throughput tip:** on the `normal` gear the hot lane allows only 2 concurrent workers (5 compete). For a real import, set the gear to **turbo** in the TopBar — hot/cold caps go to 4/4 and the pipeline actually drains.

## Using the dashboard

Open `http://localhost:5173`. Two top-level views:

- **Dashboard** — 5 queue panels (Pending / In progress / Review / Failed / Done), each a TanStack query re-fetched on the matching WebSocket event.
- **Review queue** — the Tinder-style deck. Active when there's a row in `review_queue.status = 'pending'`.

### Global shortcuts

| Key | Action |
|---|---|
| `r` | Jump to the review queue |
| `Escape` | Back to the dashboard |
| `t` | Toggle theme |
| `?` | Toggle keyboard-shortcut help overlay |

## Using the review UI

When the scoring engine can't auto-decide between candidates (confidence gap below `G_AUTO`), the track lands in the review queue. The deck shows one card at a time with cover-art placeholder, artist + title, mix type, score, codec, and a Wavesurfer waveform.

### Deck shortcuts

| Key | Action | What happens server-side |
|---|---|---|
| `→` | **Approve** the head candidate | Marks the row reviewed/approved, emits `candidate.scored(decision="auto")` so the download worker picks it up, advances the deck |
| `←` | **Reject** the track | Sets `tracks.status = REJECTED`, advances the deck |
| `↑` | **Archive alternate** | Re-queues the next-best unused candidate as a new pending review row (`reason='archived_alternate'`); if exhausted, sets `tracks.status = FAILED_REVIEW` |
| `n` | Next card (no mutation) | Local-only — does not touch DB |
| `p` | Previous card (no mutation) | Local-only — does not touch DB |

The waveform autoplays when a card mounts. Click **Show spectrogram** to render a mel-spectrogram (cached to `<MUSIC_LIBRARY_PATH>/.spectrograms/<track_id>.png`).

All three actions are idempotent on same-decision replay. Replaying a different decision (e.g. approving a previously-rejected row) returns HTTP 409.

## Tests

```bash
pytest                          # all Python tests
pytest services/scoring-worker  # one service
cd services/frontend && npm test
```

## Repo layout

```
services/
  api/                  FastAPI + WebSocket gateway + REST routes
                        (system, tracks, review, spectrogram, ingest)
  frontend/             React 18 + Vite + Tailwind + TanStack Query
                        (dashboard + playlist importer + Tinder review UI)
  spotify-worker/       OAuth CLI + playlist sync (profile=cli, not auto-started)
  normalization-worker/ Deterministic title/artist normalization + mix detection
  search-worker/        slskd query fanout + result cache + dedup
  scoring-worker/       Score + confidence-gap routing
  download-worker/      slskd transfer + SHA-256 + per-gear semaphore
  validation-worker/    Stage 1 (cheap) + Stage 2 (deep) audio validation
  metadata-worker/      librosa BPM/key, Wavesurfer peaks, mutagen tag embed
  fingerprint-worker/   Chromaprint dedup + archive losers
  export-worker/        Rekordbox-ready copy to EXPORT_PATH

shared/                 Pure libraries: scoring, normalization, dedup, audio_io,
                        validation, library, queue, worker, config, spotify_ingest

scripts/                spotify-auth-*.ps1 — OAuth bootstrap helpers
prompts/build/          The 11 chain prompts that produce this codebase
docs/                   Source brainstorms + history
```

## What's left

1. **Verify the back half of the pipeline.** Front half is proven; nothing has been confirmed past `score` yet. Set the gear to turbo, run an import, and watch download → validation → metadata → fingerprint → export. These workers touch real audio files for the first time and may surface bugs.
2. **`/auth/spotify/callback` route on the api** — would replace the CLI OAuth bootstrap with a browser flow.
3. **Robust gear-counter recovery** — `system:lane:{hot,cold}:active` can leak a slot if a worker is killed mid-tick. A startup reset or key TTL would fix it; currently it's a manual `redis-cli DEL`.

### Known deferred items (post-V1 polish)

- **Space-bar play/pause** in the review UI is not wired. 3-line `useShortcut` follow-up.
- **Multi-browser WS sync on approve/reject** — TanStack invalidation only fires in the browser that submitted the mutation. Single-user V1 doesn't need it.
- **Sentinel `UUID(int=0)`** is surfaced for `ReviewItem.candidate.id` when a `review_queue` row has no `candidate_id`. Frontend should guard before navigating to per-candidate routes.
- **Concurrent cache-miss double-render** on the spectrogram endpoint — a per-track `asyncio.Lock` closes the window.
- **11 Postgres-roundtrip test errors** in `db/tests/test_roundtrip.py` require a live Postgres — pre-existing infrastructure failures, not regressions.

## Frozen docs — do not edit casually

`MASTER_SPEC.md`, `ARCHITECTURE.md`, `DOMAIN_RULES.md`, `EVENT_SCHEMAS.md`, `DATABASE_SCHEMA.md`, `WORKER_CONTRACTS.md`, `CONTEXT_COMPRESSION.md`, `CLAUDE_RULES.md` all have `status: frozen` frontmatter. Changes require an `arch-revision:` commit; see `CLAUDE.md`.

> **Pending revision:** `WORKER_CONTRACTS.md` still describes the old `BaseWorker` tick order (acquire gear slot → read). The V1-integration pass changed `shared/worker/base.py` to read-then-acquire (idle workers no longer hold a slot while blocked on an empty stream). This warrants an `arch-revision:` to `WORKER_CONTRACTS.md`.
