---
chain: 4
name: spotify-ingestion
status: ready
budget_tokens: 2000
---

# Build Chain 4 — Spotify Ingestion

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- ARCHITECTURE.md
- EVENT_SCHEMAS.md  (sections: playlist.imported, track.discovered)
- WORKER_CONTRACTS.md  (section: spotify-worker)
- DATABASE_SCHEMA.md  (tables: playlists, tracks)
- current-state.md
- open-questions.md  (resolve "max realistic playlist size" before starting)

## Goal
Build the Spotify playlist ingestion service. Authenticates against the Spotify Web API, imports a playlist on demand, detects deltas against prior imports, emits `playlist.imported` and `track.discovered` events to Redis.

## In scope
- `services/spotify-worker/` with the `BaseWorker` framework from Chain 3.
- Spotify OAuth (Authorization Code flow with token refresh).
- Playlist fetch (full + incremental via `snapshot_id`).
- Track extraction (artist, title, duration_ms, ISRC, spotify_uri).
- Delta detection against `playlists.checksum`.
- Event publishing.
- Logging, structured errors.
- Unit tests for normalization-relevant edge cases (multi-artist, collaborations, remix in title, missing ISRC).

## Out of scope (DO NOT TOUCH)
- normalization-worker (Chain 5).
- search-worker / slskd (Chain 6).
- frontend (Chains 10–11).
- audio analysis (Chains 8–9).
- Beatport, Deezer, Bandcamp adapters (V2+, see `MASTER_SPEC.md` exclusions).

## Success criteria
- `pytest services/spotify-worker/tests` passes.
- Importing a known test playlist emits exactly N `track.discovered` events for N tracks (verified via Redis monitor).
- Re-importing the same playlist (unchanged) emits zero events (delta works).
- Token refresh works after a forced expiry.
- Multi-artist tracks include all artists in the `artist` field of `track.discovered` (joined with `, `).

## Out of scope reminder
Do not preempt Chain 5 by implementing normalization here. Emit `track.discovered` with raw fields; let Chain 5 normalize them.

## Output format
- Files: full contents for new; diffs for changes.
- Setup steps (Spotify app registration, env vars to set) listed separately at top.
- No speculative refactoring.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
