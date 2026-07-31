# DJ Tool

> Drop a Spotify playlist in, get a Rekordbox-ready folder out.

An end-to-end music pipeline for DJs. Takes a Spotify playlist, finds the best available version of each track on the Soulseek network via [slskd](https://github.com/slskd/slskd), validates the audio, fills in BPM + Camelot key + waveform, and exports a tagged library you can drag straight into Rekordbox / Serato / Traktor.

Built single-user / single-machine. All you need is Docker and a Spotify developer app.

---

## ⚠️ Read this first

This project is for **personal, non-commercial use**. It downloads files from a peer-to-peer network. You are responsible for understanding and complying with the copyright, licensing, and platform-of-use rules in your jurisdiction. Don't use this to redistribute music. Don't use this to monetise music you don't own. If you DJ professionally, buy the tracks — this tool is for curation, learning, and the long tail of music that isn't sold anywhere else.

The authors take no responsibility for misuse.

---

## What it does

```
Spotify playlist URL
       │
       ▼
┌──────────────────────────────────────────────────────────────────┐
│  ingest (Spotify OAuth) → normalize → search (slskd / Soulseek)  │
│        → score (gap-confidence routing) → review (Tinder UI)     │
│             → download → validate → enrich (librosa BPM + Key)   │
│                  → embed tags → dedup → export                   │
└──────────────────────────────────────────────────────────────────┘
       │
       ▼
   Per-playlist folder with:
   • tagged audio files (FLAC / MP3 320)
   • MISSING.txt for what couldn't be found
```

**Highlights:**

- 🎵 **DJ-grade only** — FLAC or 320 kbps MP3, nothing lower
- 🥁 **BPM + Camelot key** embedded in every file (librosa-derived, Rekordbox reads it)
- 🤖 **Tinder-style review** when the scoring engine isn't sure which candidate is the right one
- 🎚️ **Real-time UI** — bucket counts, worker heartbeats, live event log, throughput sparkline
- 🔁 **Self-healing** — stuck downloads auto-recover, failed tracks get a one-click retry
- 🔍 **Filter + sort by BPM / key / length / playlist** so you can build sets from your library
- 🎛️ **Editable thresholds** — confidence gap, bitrate floor, retry timeouts (no restart needed)
- 📊 **Folder-per-playlist** export ready for Rekordbox import

---

## Prerequisites

| Requirement                                                                                   | Why                                                  |
| --------------------------------------------------------------------------------------------- | ---------------------------------------------------- |
| **Docker Desktop** (≥6 GB RAM allocated)                                               | Runs Postgres, Redis, slskd, and 10+ worker services |
| **Node 20+**                                                                            | Frontend dev server (Vite)                           |
| **A Spotify developer app** ([create one here](https://developer.spotify.com/dashboard)) | Reads playlists via the official API                 |
| **A Soulseek account** ([slsknet.org](https://www.slsknet.org))                          | Where the audio actually comes from                  |
| **~10 GB disk** for a meaningful library                                                | Audio files                                          |
| Python 3.12+ (optional)                                                                       | Only needed to run the test suite locally            |

Spotify's audio-features endpoint is **dead** for new apps (Spotify deprecated it in late 2024). BPM/Key comes from local librosa analysis after download — works for any track regardless of Spotify metadata.

---

## Setup

### 1. Clone + env

```bash
git clone <this-repo>
cd dj-tool
cp .env.example .env
```

Edit `.env` and fill in:

| Key                                                                              | What to put                                                                          |
| -------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET`                                | From your Spotify dev app                                                            |
| `SPOTIFY_REDIRECT_URI`                                                         | Add`http://127.0.0.1:8000/auth/spotify/callback` in the Spotify dev console too    |
| `SLSKD_SLSK_USERNAME` / `SLSKD_SLSK_PASSWORD`                                | Your Soulseek login (slskd creates the account on first connect if it doesn't exist) |
| `SLSKD_API_KEY`                                                                | Any random 64-character string                                                       |
| `MUSIC_LIBRARY_HOST` / `ARCHIVE_HOST` / `EXPORT_HOST` / `DOWNLOADS_HOST` | Absolute paths on your host where files live (Windows:`C:/dj-tool/library` etc.)   |

Leave the `*_PATH` keys (container-internal mount points) and the `POSTGRES_*` / `REDIS_*` defaults alone unless you know what you're doing.

### 2. Create the host folders

The workers bind-mount these — they have to pre-exist.

**Windows (PowerShell):**

```powershell
mkdir C:/dj-tool/library, C:/dj-tool/archive, C:/dj-tool/export, C:/dj-tool/downloads, C:/dj-tool/downloads/incomplete
```

**macOS / Linux:**

```bash
mkdir -p ~/dj-tool/{library,archive,export,downloads/incomplete}
# then update the *_HOST paths in .env accordingly
```

`downloads/incomplete` must exist — slskd won't create it.

### 3. Build + run the stack

```bash
docker compose up -d --build
```

This brings up Postgres, Redis, slskd, the FastAPI gateway, and 10 worker services (~14 containers total). First build is slow (~10 minutes); subsequent rebuilds are seconds.

If Docker Desktop falls over building everything in parallel:

```bash
COMPOSE_PARALLEL_LIMIT=1 docker compose build
```

### 4. Frontend

```bash
cd services/frontend
npm install
npm run dev
```

Open **http://localhost:5173**.

### 5. One-time Spotify OAuth

The Spotify API needs a one-time browser handshake to mint your refresh token. Two PowerShell helpers wrap the docker calls:

```powershell
# Print the authorize URL
./scripts/spotify-auth-url.ps1
# → open the URL in a browser, click Agree.
# → the browser lands on a 404 — that's expected.
# → copy the entire URL from the address bar.

# Exchange the code (reads from your clipboard)
./scripts/spotify-auth-paste.ps1
# → "tokens written to /app/data/spotify_tokens.json"
```

The refresh token is long-lived — you only do this once.

(macOS/Linux equivalents: see `scripts/spotify-auth-url.ps1` for the underlying docker commands; same flow without the clipboard helper.)

### 6. Verify

```bash
curl http://localhost:8000/health
# → {"status":"ok","redis":"ok","postgres":"ok"}

docker compose ps
# → 14 containers, all "running (healthy)"
```

---

## Usage

### Import a playlist

In the topbar, paste a Spotify playlist URL or ID and click **Import**. The pipeline takes it from there.

Or via API:

```bash
curl -X POST http://localhost:8000/ingest/spotify \
  -H "Content-Type: application/json" \
  -d '{"playlist":"https://open.spotify.com/playlist/<id>"}'
```

### Watch it work

| Page                      | What it shows                                                                                  |
| ------------------------- | ---------------------------------------------------------------------------------------------- |
| **Home**            | Pipeline state per bucket, top of the review queue, recent exports, failed tracks              |
| **Library**         | All tracks across all playlists, filter by BPM / key / length / playlist, search artist+title  |
| **Playlist**        | Per-playlist deep-dive: bucket counts, all tracks, per-track retry                             |
| **Review**          | Tinder-style swipe deck for ambiguous candidates (← reject, → approve, ↑ archive alternate) |
| **Track inspector** | Click any row → candidates list, downloads, retry log, audio preview                          |
| **Stats**           | Worker heartbeats, status histogram, 24h export sparkline, disk reconciliation                 |
| **Settings**        | Live-editable thresholds, no restart needed                                                    |
| **Logs**            | Real-time event stream (WebSocket)                                                             |

### Throughput

The **gear lever** in the topbar controls concurrency:

- `quiet` — 1 hot + 1 cold (won't saturate your machine)
- `normal` — 3 hot + 1 cold (good baseline)
- `turbo` — 6 hot + 2 cold (use this for big imports)

Workers re-read the gear on every tick — change takes effect in seconds.

### Where the files end up

`<EXPORT_HOST>/<playlist name>/` contains:

- The audio files (FLAC or MP3 320), tagged with BPM + Camelot key
- `MISSING.txt` — tracks that couldn't be downloaded (with reason)

Drag the folder into Rekordbox. It reads the embedded tags directly.

---

## Tunable thresholds (live, via UI)

The Settings page exposes these without needing a container restart:

| Setting                     | What it does                                                          | Default |
| --------------------------- | --------------------------------------------------------------------- | ------- |
| `G_AUTO`                  | Confidence gap to auto-approve a candidate                            | 25      |
| `S_MIN`                   | Minimum top score to be eligible for auto/review                      | 60      |
| `S_REJECT`                | Top score below this → hard reject                                   | 30      |
| `MIN_MP3_BITRATE_KBPS`    | MP3 floor; FLAC always allowed                                        | 320     |
| `STUCK_THRESHOLD_MINUTES` | How long a`DOWNLOADING` track can sit before the watchdog resets it | 30      |

---

## Architecture (brief)

- **FastAPI** gateway (`services/api`) — REST + WebSocket fan-out
- **Postgres** for the canonical state (`tracks`, `candidates`, `downloads`, `validations`, `fingerprints`, `review_queue`, `playlists`)
- **Redis Streams** for the inter-worker event bus + consumer groups
- **10 worker services**, each consuming an event type and emitting the next:
  - `normalization` → `search` → `scoring` → (`review` or `download`) → `validation-stage1` → `validation-stage2` → `metadata` → `fingerprint` → `export`
- **React + Vite + Tailwind** frontend with TanStack Query, Zustand, Wavesurfer.js
- **slskd** as a containerised Soulseek bridge
- **librosa** for BPM + key detection (post-download)
- **mutagen** for ID3/Vorbis tag embedding

See `ARCHITECTURE.md`, `WORKER_CONTRACTS.md`, `DATABASE_SCHEMA.md`, `EVENT_SCHEMAS.md`, and `DOMAIN_RULES.md` for the full design contracts.

---

## Repo layout

```
services/
  api/                  FastAPI gateway + REST + WebSocket
  frontend/             React + Vite + Tailwind UI
  spotify-worker/       OAuth CLI (profile=cli, not auto-started)
  normalization-worker/ Title/artist normalisation + mix detection
  search-worker/        slskd query fanout + result cache + dedup
  scoring-worker/       Score + confidence-gap routing
  download-worker/      slskd transfer + SHA-256 + stuck-download watchdog
  validation-worker/    Stage 1 (cheap) + Stage 2 (full spectrogram)
  metadata-worker/      librosa BPM/Key + waveform + mutagen tagging
  fingerprint-worker/   Chromaprint dedup + archive losers
  export-worker/        Per-playlist folder copy + MISSING.txt

shared/                 Pure libraries reused across services:
                        scoring, normalization, dedup, audio_io, validation,
                        library, queue, worker, config, spotify_ingest

scripts/                spotify-auth-*.ps1 — OAuth bootstrap helpers
prompts/build/          The 11 chain prompts that produced this codebase
docs/                   Source brainstorms + history
```

---

## Tests

```bash
# All Python tests
pytest

# One service
pytest services/scoring-worker

# Frontend
cd services/frontend && npm test
```

~150 tests covering scoring, normalization, validation, ingest, retry, runtime config, audio features, stuck-download sweeper, route handlers, and frontend components.

Some integration tests need a local Postgres at `localhost:5432` (e.g. for the worker round-trip suites); they skip if not reachable.

---

## Troubleshooting

| Symptom                              | Likely fix                                                                                                                                                                           |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `curl health` returns nothing      | `docker compose ps` — check the api container is healthy. First boot takes ~30 s for the migration to run.                                                                        |
| `slskd` won't log in               | Check`SLSKD_SLSK_USERNAME` / `SLSKD_SLSK_PASSWORD` in `.env`. Soulseek bans for repeated failed logins — use the actual Soulseek client once to confirm the credentials work. |
| Many tracks land in`failed_review` | Spotify-only releases or niche tracks often don't exist on Soulseek in DJ-grade quality. Check the track inspector — if zero candidates, it's a real miss.                          |
| Stuck on "downloading" forever       | The watchdog should reset it within 30 min. Or click**Retry** in the UI to force it.                                                                                           |
| Cover art doesn't show               | Spotify rate-limit. Resolved URLs cache 7 days in Redis — should clear up quickly.                                                                                                  |
| BPM/Key showing`—` in the table   | Track hasn't been through metadata-worker yet (only`exported` tracks have them). Or run **Backfill features** on the playlist page.                                          |

---

## License

MIT for the code. Music ownership and use is your responsibility.

---

## Acknowledgements

- [slskd](https://github.com/slskd/slskd) — the Soulseek headless daemon
- [librosa](https://librosa.org/) — audio analysis
- [Wavesurfer.js](https://wavesurfer-js.org/) — in-browser waveform rendering
- [mutagen](https://mutagen.readthedocs.io/) — tag I/O
- [FastAPI](https://fastapi.tiangolo.com/), [React](https://react.dev/), [TanStack Query](https://tanstack.com/query)
- The Camelot wheel — invented by Mark Davis (Mixed In Key) for harmonic mixing
