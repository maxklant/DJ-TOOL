# Current State

This file always contains exactly:
1. The most recent compressed delta from the latest completed build chain.
2. A `## Milestone history` list with one line per prior milestone.

Update via the ritual in `CONTEXT_COMPRESSION.md`.

---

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

## Milestone history

- Chain 11 (2026-05-13): Tinder Review UI. `services/api/app/services/` (new package): `spectrogram.py` (librosa+matplotlib pure renderer) and `review_actions.py` (approve/reject/archive with deterministic uuid5 event_id, internal commit-then-publish, cross-decision conflict guard, archive→next-best re-queue, exhaustion→FAILED_REVIEW). `services/api/app/routes/`: `spectrogram.py` (GET /tracks/{id}/spectrogram cached PNG), `review.py` (list/detail/3 actions), plus `GET /tracks/{id}/audio` appended to `tracks.py`. `services/frontend/src/review/`: SwipeCard (Framer Motion drag + initials placeholder), WaveformPlayer (Wavesurfer.js v7 + autoplay), SpectrogramPanel (lazy toggle), ReviewDeck (TanStack mutations + 5 shortcuts), ReviewPage. `App.tsx` routes between Dashboard/ReviewPage via `ui.view` with `r`/`Escape` shortcuts. 33 new tests green (28 api + 13 frontend). No frozen-file changes. No event schema changes (approve reuses `candidate.scored(decision="auto")`). Archived: docs/history/2026-05-12-chain-10.md
- Chain 10 (2026-05-12): Frontend Foundation. `services/api/` gained `/system/gear` (R/W via `GearLever`), `/tracks?bucket=...` (5-panel queue queries — 4 status-filter buckets + 1 review-queue join), `/tracks/{id}/waveform` (streams `.waveforms/<id>.json` from MUSIC_LIBRARY_PATH), and `WS /ws` (`WebSocketHub` + `StreamTailer` fan-out of 11 dashboard streams from `$`). `services/frontend/` Vite + React 18 + TS + Tailwind (Tailwind-default breakpoints resolved) + Framer Motion + Zustand (theme/shortcuts/ui stores) + TanStack Query + Vitest scaffold; responsive layout (drawer below md, 2-col below lg, 5-col above); 5 queue panels (pending/in_progress/review/failed/done) bound to TanStack queries with per-event WS invalidation; theme toggle + `t`/`?` shortcuts + auto-populating help overlay. 29 new tests green (21 api + 8 frontend), 715 total tests green. Resolved breakpoint open-question. Archived: docs/history/2026-05-12-chain-9.md
- Chain 9 (2026-05-12): Metadata Intelligence. Promoted `shared/audio_io/` (production AudioReader/Fingerprinter + click-track fixtures for BPM tests) and `shared/library/archive.py`. New deterministic `shared/dedup/` library (Chromaprint similarity Protocol + keep-priority ladder + 3-gate decide_duplicate). Three new cold-lane services: `services/metadata-worker/` (librosa.feature.tempo BPM + Krumhansl-Schmuckler key→Camelot + Wavesurfer.js peaks JSON + mutagen tag embed), `services/fingerprint-worker/` (acoustid+fpcalc, dedup-loser archiving via shared/library, fingerprints-table writes), `services/export-worker/` (poll-fingerprint join, safe_name path layout, final tag embed, file copy to EXPORT_PATH, status→EXPORTED). 139 new tests green (43 dedup + 52 metadata + 17 fingerprint + 27 export). Three new event_id namespaces (METADATA/FINGERPRINT/EXPORT). No frozen-file changes. No open-questions blockers. Archived: docs/history/2026-05-12-chain-9.md
- Chain 8 (2026-05-11): Validation Pipeline + Download. `shared/validation/` deterministic library (constants + spectral cutoff + fake-flac heuristic + clipping + Stage 1/2 orchestrators with injected `AudioReader`/`Fingerprinter` Protocols). `services/download-worker/` BaseWorker subclass with `SlskdHttpTransferClient` (POST→poll, MockTransport-tested), streaming SHA-256, per-gear `_ReplaceableSemaphore` for transfer cap, replay-short-circuits via existing `Download` rows, `app/archive.py` helpers (promoted to `shared/library/` in Chain 9). `services/validation-worker/` two BaseWorker subclasses (Stage1Worker hot, Stage2Worker cold) sharing one codebase + `VALIDATION_STAGE` env selector, `MutagenSoundfileReader` + `FpcalcFingerprinter` production adapters (promoted to `shared/audio_io/` in Chain 9), audio fixtures synthesized at session start via numpy+soundfile. 152 new tests green. Resolved 4 open-questions blockers (download cap, Stage 2 cap, library budget, spectral cutoffs) at proposed defaults. Archived: docs/history/2026-05-12-chain-8.md
- Chain 7 (2026-05-11): Scoring engine. Pure deterministic `shared/scoring/` library (constants + frozen-slot models + per-rule components + scorer with stable UUID tiebreak + `clamp(gap/G_AUTO, 0, 1)` confidence) and `services/scoring-worker/` BaseWorker subclass that loads candidates+trust, runs `rank_candidates`, persists score+confidence, advances `SEARCHING → SCORED | FAILED_REVIEW`, and emits `candidate.scored` (auto/reject) or `review.requested` (review/failed) with `uuid5("<event_type>:<input_event_id>")` derived event_ids. 139 new tests green (116 library + 23 worker). Resolved open questions: G_AUTO=25, S_MIN=60, S_REJECT=30 + full implied score scale. Archived: docs/history/2026-05-11-chain-6.md
- Chain 6 (2026-05-11): Search system. `services/search-worker/` consumes `track.normalized`, fans out 5 DOMAIN_RULES queries through `SlskdHttpClient` (Protocol-injected for tests), caches per-query results in Redis hash `cache:search:<sha256>` with 24h TTL, collapses `(uploader, filename)` duplicates, persists `candidates` rows with placeholder score/confidence, emits `search.completed` with uuid5-derived event_id for downstream dedup. 52 new tests green (7 query-plan + 11 cache + 10 dedup + 6 HTTP-client via httpx MockTransport + 18 worker integration). Archived: docs/history/2026-05-10-chain-5.md
- Chain 5 (2026-05-10): Normalization engine + first real BaseWorker subclass. Deterministic `shared/normalization/` library (rules / mix_types / aliases) with 56 golden cases + 3 determinism tests; `services/normalization-worker/` consumes `track.discovered` and emits `track.normalized` with `uuid5`-derived event_id for downstream dedup. 104 new tests green (93 library + 11 worker). Archived: docs/history/2026-05-10-chain-4.md
- Chain 4 (2026-05-10): Spotify ingestion service (REST-triggered, not a BaseWorker subclass). OAuth helpers + atomic token store, paginated Spotify client with 401-refresh/transient retries, ingestion orchestrator with snapshot-based delta + per-track upsert, CLI. 52 tests green. Arch-revision to WORKER_CONTRACTS.md (rev 1 → 2) clarifying the trigger model. Archived: docs/history/2026-05-10-chain-3.md
- Chain 3 (2026-05-10): Redis-streams queue layer (publisher, consumer, retry, DLQ, gear lever) + `BaseWorker` universal contract; 46 tests green via fakeredis. Archived: docs/history/2026-05-10-chain-2.md
- Chain 2 (2026-05-10): SQLAlchemy 2.x models + Alembic 0001 baseline + repository layer + auto-migration on api boot. Archived: docs/history/2026-05-10-chain-1.md
- Chain 1 (2026-05-10): Docker Compose foundation (redis + postgres + FastAPI api), shared config, JSON logging, /health, pytest. Archived: docs/history/2026-05-09-workspace.md
- Workspace established (2026-05-09): all planning docs and prompts created. Archived: docs/history/2026-05-09-workspace.md
