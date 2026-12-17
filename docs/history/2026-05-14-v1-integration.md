## V1 Integration — full pipeline running — 2026-05-14

Post-Chain-11 operational work: wired the standalone pieces into a running
system and ran the deferred end-to-end smoke test. **Not a build chain — no
new chain prompt.** All changes uncommitted at time of writing.

Completed:
- **Spotify ingest is now UI-triggered.** `shared/spotify_ingest/` (new pkg) —
  the 5 ingestion modules (`auth`, `checksum`, `extractor`, `spotify_client`,
  `ingestion`) moved out of `services/spotify-worker/app/` so both the
  spotify-worker CLI and the api can import them. spotify-worker `cli.py` +
  its 5 test files updated to import from the new location (52 tests green).
  New `services/api/app/routes/ingest.py`: `POST /ingest/spotify` runs
  `PlaylistIngestionService.import_playlist` in-process; maps errors
  400/401/404/413/502/503; 8 new api tests (59 api total green). Wired into
  `routes/__init__.py` + `main.py`.
- **Frontend playlist importer.** `services/frontend/src/components/PlaylistImporter.tsx`
  — compact input + button in the TopBar; success/error toast; invalidates
  all 5 bucket queries on success. `api/client.ts` gained `ApiError` (surfaces
  FastAPI `detail`) + `ingestSpotify`. `api/types.ts` gained
  `SpotifyIngestRequest/Response`. 4 new component tests (25 frontend total).
- **`useShortcut` infinite-loop fix** (`hooks/useShortcuts.ts`) — handler now
  held in a ref; effect deps are `key/label/scope` only. Inline arrow handlers
  in `App.tsx` were re-registering every render → registry update → re-render
  loop ("Maximum update depth exceeded").
- **`shared/worker/base.py` `_tick` starvation fix.** Workers acquired a gear
  slot *before* the blocking stream read, so an idle worker holding a slot on
  an empty 5s read starved the workers that actually had messages — the whole
  pipeline deadlocked at `track.normalized = 0`. `_tick` now reads pending +
  new messages FIRST (no slot held), and only acquires a slot when there is
  real work. Pending read goes before the new read so the two sets stay
  disjoint (XREADGROUP `>` adds to the PEL). `_process_pending_due` kept as a
  thin wrapper over the new `_process_pending(pending)`. 278 worker tests green
  (base+gear 15, normalization 11, scoring 23, search 52, download 44,
  validation 37, metadata 52, fingerprint 17, export 27).
  **Divergence flag:** WORKER_CONTRACTS.md still describes the old
  acquire-then-read tick order. A frozen-file revision should record the new
  read-then-acquire order.
- **`docker-compose.yml` full wiring.** Added `slskd` (slskd/slskd:latest,
  `SLSKD_NO_AUTH=true`, port bound to 127.0.0.1, Soulseek creds from .env) and
  all 9 pipeline workers (normalization, search, scoring, download,
  validation-stage1, validation-stage2, metadata, fingerprint, export) via a
  `x-worker-base` YAML anchor. api now mounts `${DOWNLOADS_HOST}:/downloads`
  and `${MUSIC_LIBRARY_HOST}:/library`. spotify-worker stays profile=`cli`.
- **`.env` restructure.** Container-internal paths (`MUSIC_LIBRARY_PATH=/library`,
  `ARCHIVE_PATH=/archive`, `EXPORT_PATH=/export`, `SLSKD_HOST=http://slskd:5030`)
  + host bind-mount source vars (`MUSIC_LIBRARY_HOST`, `ARCHIVE_HOST`,
  `EXPORT_HOST`, `DOWNLOADS_HOST` = `C:/dj-tool/*`) + `SLSKD_SLSK_USERNAME/PASSWORD`
  + `SPOTIFY_TOKEN_PATH=./data/spotify_tokens.json`. `data/` added to
  `.gitignore`; `./data:/app/data` mounted into api + spotify-worker so OAuth
  tokens persist across rebuilds.
- **OAuth bootstrap done.** Spotify tokens minted via
  `docker compose run --rm spotify-worker python -m app.cli auth-exchange`;
  redirect URI switched to `http://127.0.0.1:8000/auth/spotify/callback`
  (Spotify deprecated `localhost`). Helper scripts added:
  `scripts/spotify-auth-url.ps1`, `spotify-auth-exchange.ps1`,
  `spotify-auth-paste.ps1` (clipboard-based, avoids PowerShell paste-wrap bug).

End-to-end smoke test (the item deferred from Chain 11):
- **Front half PROVEN.** 13 containers up. slskd logged into Soulseek as
  `max_djtool`. An 800-track playlist import flowed discover → normalize (800)
  → search (live slskd queries, ~88+ candidates persisted) → score. No worker
  errors in logs.
- **Back half UNVERIFIED.** Nothing reached download/validation/metadata/
  fingerprint/export yet at observation time (slow on `normal` gear: hot
  cap=2 vs 5 hot workers). `C:/dj-tool/downloads/` still only has `incomplete/`.
  The download→export tail touches real audio files for the first time and
  may surface bugs.

Known issues / next steps:
- **Uncommitted.** Everything above is on disk only; no git commit yet.
- **Back-half verification pending.** Bump gear to `turbo` (hot/cold 4/4) and
  watch download/validation/export drain before declaring V1 fully done.
- **slskd needs its `incomplete/` dir to pre-exist** — `C:/dj-tool/downloads/incomplete`
  was created by hand; slskd does not auto-create it.
- **Leaked gear counters** (`system:lane:{hot,cold}:active`) had to be reset by
  hand twice (`redis-cli DEL`). A worker killed mid-tick before the
  `finally: release` leaks a slot. With the starvation fix this is rarer, but
  a startup-time counter reset (or a TTL on the keys) would be more robust.
- Deferred polish from Chain 11 still open: space-bar play/pause, multi-browser
  WS sync, sentinel-UUID guard, spectrogram concurrent-render lock.
- No `/auth/spotify/callback` route on the api — Spotify re-auth is CLI-only.
