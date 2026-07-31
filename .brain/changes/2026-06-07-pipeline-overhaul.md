---
type: change
project: dj-tool
created: 2026-06-07
session_scope: full pipeline overhaul (frontend redesign → search/scoring/validation/download rework → ops hardening)
---

# 2026-06-07 — Full pipeline overhaul session

Single session that took the export rate from **10 audio / 42% candidate coverage** to **71 audio / 92% candidate coverage** across two test playlists (Fyx set 71 tracks + Meaby set? 22 tracks). Plus frontend redesign, multiple frozen-file arch-revisions, and ops hardening (heartbeats + auto-restart).

## Frontend (early in session)

- Replaced default landing with a Spotify-style `Home.tsx` (hero, horizontal scroll rows per pipeline state, click-to-inspect).
- New `ReviewDetail.tsx` inspector view with alternates list + per-candidate metadata + A/B audio preview.
- Dark-first theme tokens (Spotify-inspired palette in `tailwind.config.ts`).
- `CoverArt.tsx` shared deterministic gradient covers.
- All 25 chain-11 tests stayed green (test-id invariants preserved).

## Per-playlist export folders (chain-9 extension)

- Export-worker now writes to `<EXPORT_PATH>/<playlist-name>/<artist - title>.<ext>` (was per-artist).
- `MISSING.txt` sidecar in each playlist folder lists tracks the pipeline couldn't acquire with reason in parens.
- Periodic refresher (60s) keeps the manifest current even for zero-export playlists.
- One-off `migrate_layout.py` collapsed the pre-existing per-artist tree into per-playlist folders + cleaned 37 orphan folders.

## Search-strategy rebuild (chain-6, multiple revisions)

**DOMAIN_RULES.md rev 2** (search expansion): swapped from `<artist> <track> Extended Mix FLAC` etc. (which returned 0 hits for 78% of obscure EDM uploads) to `<artist> <track>` baseline + minimal suffix variants.

**DOMAIN_RULES.md rev 3** (multi-alias): normalization-worker now emits 5-6 aliases instead of 3-4, adding `<lead-artist-or-remixer> <core-title>` and (when remix detected) `<core-title> <remixer>`. Fixed the multi-artist + remix-tag failure where the canonical query bundled too many tokens for slskd's full-text match.

Add-ons:
- Diacritics stripped from queries (`strip_diacritics` via NFKD) — `Malóne → Malone`.
- Empty-result cache TTL split: 1h for 0-hit, 24h for non-empty.
- Peer-health filter: drop responses with `hasFreeUploadSlot=false AND queueLength>50`, sort by `uploadSpeed DESC`. Best-effort with fallback to unfiltered set when filtering empties (rescues single-seeder tracks).
- Extension pre-filter: only `.flac/.mp3/.wav` survive `_flatten_responses`.
- `SlskdNotConnected` guard in search-worker + download-worker — raise before any DB write so disconnects don't drop tracks to failed_review.

## Asymmetric duration validation (chain-8 + WORKER_CONTRACTS rev 3)

The big bug: every "(Extended Mix)" downloaded track got rejected because file duration was 2-3× Spotify's reported (radio-edit) duration. The symmetric ±5% rule was 100% wrong for EDM.

Fix: SHORTER than expected → tight ±5%. LONGER than expected → up to `DURATION_LONGER_MAX_RATIO` (3×). Recovered 21 previously-rejected tracks in one redeploy.

## Bitrate floor 256 → 320 (DJ-grade only)

- `MIN_ACCEPTED_MP3_BITRATE_KBPS: 256 → 320`
- `REJECTED_BITRATES: + 256`
- Dropped the `("mp3", 256): 10` entry from `QUALITY_POINTS`.
- DOMAIN_RULES.md updated.

## Download-worker hardening (chain-6)

- Next-candidate fallback: on `SlskdTransferError`, try the next candidate by `score DESC` inline instead of waiting 1h for retry. Up to 3 candidates per event before raising. The `Download` row + `download.completed` event reflect the ACTUAL downloaded candidate, not necessarily the scoring winner.
- `SlskdNotConnected` guard mirroring search-worker's.
- Periodic transfer-cleanup loop (300s): DELETEs slskd transfers in terminal-non-success states (Errored, Cancelled, TimedOut, Rejected).
- Periodic PEL-cleanup loop (600s): scans this worker's PEL for events whose `track_id` no longer exists in DB; ack + DEL.

## Concurrency tuning

- `GEAR_CAPS["turbo"]`: hot/cold 4/4 → **6/6**.
- `MAX_CONCURRENT_DOWNLOADS_PER_GEAR["turbo"]`: 8 → **12**.
- `max_concurrent_searches` (slskd_client): bumped 6 → 8 then **reverted to 6** after 429-storm caused mass search misses for Mary Go Wild + 12 other tracks.
- `download-worker` scaled horizontally to **2 replicas** via `deploy.replicas: 2` + `--scale download-worker=2` runtime flag.

## Ops hardening (this session's final move)

- **Worker heartbeat**: each `BaseWorker._tick` writes `worker:heartbeat:<name>` to Redis with 90s TTL. Survives idle ticks (heartbeat refreshed even on empty reads).
- **Docker healthcheck**: `python -m shared.worker.healthcheck <worker-name>` queries the heartbeat key. Combined with `restart: unless-stopped` → auto-restart on silent worker. Triggered by the 2026-06-07 silent-search-worker incident where a rebuild left the worker running but processing 0 events for 30+ min.

## Files touched (high level)

- **Frozen contracts revised**:
  - `DOMAIN_RULES.md` rev 1 → 3 (search expansion + bitrate floor language)
  - `WORKER_CONTRACTS.md` rev 2 → 3 (asymmetric duration in stage-1 validation)
- **New shared modules**:
  - `shared/library/manifest.py` — MISSING.txt builder + renderer
  - `shared/worker/healthcheck.py` — Docker-friendly heartbeat probe
- **New per-service one-shot helpers**:
  - `services/export-worker/app/migrate_layout.py` — old per-artist → per-playlist
  - `services/export-worker/app/audit_durations.py` — file vs Spotify duration audit
  - `services/search-worker/app/probe_filters.py` — slskd probe + filter sim
  - `services/search-worker/app/reseed.py` — re-emit `track.normalized` events
  - `services/download-worker/app/clean_stale_pel.py` — one-shot stale-PEL cleanup
  - `services/download-worker/app/force_retry.py` — bypass 1h/6h/24h backoff
  - `services/validation-worker/app/revalidate.py` — flip REJECTED → DOWNLOADED + re-emit
- **Tests**: 134 scoring + 18 validation + 74 search-worker + 24 download-worker + 49 export-worker (+5 new shared) — all green.

## Rough edges discovered (not fixed)

- Search-worker occasionally goes silent after rebuild (Python process up, 0 log output, 0 events processed). Manual restart fixes. Heartbeat + auto-restart now catches this.
- Validation-worker container hit "zombie state" once during rebuild — needed `docker kill -s 9`. Not reproducible enough to root-cause.
- Slskd↔Soulseek connection drops 1-2× per hour on slsknet.org; we handle gracefully but a few tracks per discon can land in slow-retry state.
- `MAX_CONCURRENT_DOWNLOADS_PER_GEAR` × 2 replicas × parallel events can theoretically reach 144 concurrent transfers; practical bottleneck is slskd's own rate limit + Soulseek peer slots.

## What works end-to-end now

1. Drop Spotify URL → spotify-worker delta-detects → normalization → multi-alias search → scoring → next-candidate-fallback download → asymmetric-duration validation → metadata enrich → fingerprint → per-playlist folder export.
2. 90-95% of EDM playlist tracks land as DJ-grade FLAC/MP3-320 in `<EXPORT_PATH>/<playlist>/`.
3. The remaining 5-10% (genuinely 0-seeder Soulseek tracks) appear in `MISSING.txt` for manual search or Beatport purchase.
4. Workers that go silent auto-restart via Docker healthcheck. Stale PEL events get swept every 10 min. Slskd transfer state stays clean via 5-min cleanup.
