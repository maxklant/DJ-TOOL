# Overnight autonomous run — 2026-06-08

User went to sleep at ~03:00 with "work through the night" + two follow-up
requests later (filter, sort). All changes are **uncommitted** — review
`git status` for the diff. No remote pushes, no commits, no frozen-contract
edits beyond DATABASE_SCHEMA.md rev 3 (which you authorized earlier).

## Shipped

### Spotify cover art (no schema change)
- New `GET /tracks/{id}/cover-art?size=sm|md|lg` route (`services/api/app/routes/cover_art.py`)
- Redis-cached resolved URL (7-day TTL, ~30x speedup on cache hit: 192ms → 8ms)
- `SpotifyClient.get_track(id)` added — verified `/v1/tracks` still works (Spotify killed Audio Features but not Tracks)
- Frontend `CoverArt` component now accepts `trackId` prop, renders `<img>` over gradient fallback. Old call sites updated in Home, Library, Playlist, ReviewDetail, TrackTable, SwipeCard.

### Track inspector page
- `GET /tracks/{id}/detail` — track + playlist + candidates (ranked) + downloads (with disk-exists check) + retry log + live phase
- `pages/TrackDetail.tsx` — full inspector with audio preview when a download exists, retry button when status is retryable, "open playlist" link in header
- Click any row in Library/Playlist/Home opens it. Routed in App.tsx behind new `track-detail` view.

### Library search filter
- `?q=` on `/tracks` — case-insensitive substring on artist + title
- Frontend: debounced (200ms) `<input type="search">` on Library page with clear-X button

### BPM/Key/Length filtering + sorting
- `?bpm_min`, `?bpm_max`, `?camelot_key`, `?duration_min_ms`, `?duration_max_ms` on `/tracks`
- `?sort_by` (added/bpm/key/duration/artist/title) + `?sort_dir` (asc/desc)
- NULLS LAST handling on nullable columns so un-analysed tracks don't dominate ascending sorts
- Reusable `<TrackFilterBar />` in shared/. Embedded on Library + Playlist deep-dive. State persists in zustand store with separate scopes (libraryFilters vs playlistFilters).

### Pipeline stats + disk audit
- `GET /system/stats` — worker heartbeats (alive flag + age), track status histogram, exports per hour for last 24h
- `GET /system/audit-disk` — exported tracks vs file_path-exists + free disk space + scan of /downloads (mounted)
- New `Stats` page polls every 5s with bar-chart sparkline (24 hourly buckets) and inline audit panel
- Stats added to sidebar nav

### Self-healing wins (already shipped, verified working)
- MISSING.txt periodic refresher already alive on a 60s loop (export-worker)
- Stuck-download watchdog still alive (verified: 10× `stuck_track_republished` in logs from yesterday)

### Bug fixes
- WaveformPlayer pre-existing TS errors → fixed (peaks needed `[data.peaks]` outer array, `vi.hoisted` for mock)
- `refresh-features` endpoint logger.info() shadowed LogRecord.name → renamed to `playlist_name`
- Pydantic v2 deprecation `Query(regex=)` → `pattern=` on cover_art route
- `/tracks` total used `len(items)` (so limit=1 always returned total=1) → real `SELECT count(*)`

### Tests (~68 new, ~150 total now)
- `shared/spotify_ingest/tests/test_audio_features.py` — 36 tests for spotify_to_camelot / normalize_bpm / extract_track_id / enrich_tracks_with_audio_features
- `services/api/tests/test_tag_reader.py` — 8 tests covering FLAC/MP3 tag reads + edge cases
- `services/api/tests/test_retry_route.py` — 5 tests for `/tracks/{id}/retry`
- `services/api/tests/test_refresh_features_route.py` — 5 tests covering tag-backfill counts + dedup
- `services/api/tests/test_system_audit.py` — 6 tests for `/system/audit-disk` + `/system/stats`
- `services/download-worker/tests/test_stuck_sweeper.py` — 8 tests for `_is_stuck` + `sweep_stuck_downloads`
- Existing `test_tracks_list.py` updated to support the new `scalar_one()` count path + the new TrackSummary fields

### Final test scoreboard
- API: 78 / 78 ✓
- Download-worker (stuck_sweeper only): 8 / 8 ✓
- Shared (audio_features): 36 / 36 ✓
- Frontend (vitest): 25 / 25 ✓

## Discovered along the way
- **Spotify Audio Features is dead** for our app credentials (403). All audio-features paths kept in the code but no-op silently. Real BPM/Key now comes from disk-tag-read (already populated by metadata-worker's librosa pass) via the backfill endpoint.
- **Spotify /v1/tracks IS alive** → unlocked cover art without needing a schema change.
- Old `library_root` = `/library` was empty; `slskd_downloads` = `/downloads` is the canonical disk scan source. Audit endpoint walks /downloads, sees 171 audio files.

## Did NOT touch
- Any other frozen contract (DATABASE_SCHEMA is at rev 3 from earlier; nothing else moved)
- Docker compose (no mount/env changes)
- CI / hooks / git config
- Commits (all changes left as uncommitted diffs per the repo rule)

## What I'd do next (in your hands)
1. Sanity-check the new frontend pages by clicking through them — track inspector is the biggest new surface area.
2. If happy, commit in logical chunks: cover-art + inspector together, filters + sort together, stats + audit together, tests separately.
3. The download-worker BaseWorker tests still exercise the real Postgres path; my new stuck_sweeper tests are isolated unit tests using fakeredis + a stubbed session. Worth adding an integration test when you next stand up a test Postgres.
4. Track inspector page has no tests yet (vitest). Worth adding if you'd like coverage for click-to-open + retry button surface.
