---
chain: 17
name: rekordbox-playlist-import
status: done
budget_tokens: 1600
---

# Build Chain 17 — Rekordbox Playlist Import

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md  (section: V2 scope, rev 3)
- DATABASE_SCHEMA.md  (tables: library_tracks, dj_sets, dj_set_tracks, wanted_tracks)
- current-state.md

## Goal
Bring Max's existing Rekordbox playlists into the set builder, pointing at the NAS copies of the tracks.

## In scope
- `shared/library/rekordbox_import.py`: parse `DJ_PLAYLISTS` (folders → "A / B" paths, `KeyType` 0 and 1, skip the tool's own "DJ-tool sets" folder, refuse DOCTYPE/ENTITY), `location_to_path`, `rel_under_root`, `LibraryMatcher` (location first, then artist/title).
- `shared/library/wanted.py`: untagged files with "Artist - Title" in the title match too.
- Migration 0009: `dj_sets.source`, `dj_sets.source_key` (unique for imports), wanted origin `rekordbox`.
- api `POST /sets/import/rekordbox` (raw XML body, `?add_missing_to_wanted=`, `?root=`); set limit raised to 1000 tracks.
- Sets page: "Import from Rekordbox" (file, checkbox, summary, list of tracks not on the NAS), "RB" badge.
- Homelab nginx: `client_max_body_size 100m` on `/api/`.

## Out of scope (DO NOT TOUCH)
- Reading or writing Rekordbox's database (master.db), cue points or hot cues.
- Copying files from the laptop to the NAS.

## Success criteria
- Re-importing the same export changes nothing; a changed playlist replaces only its own set.
- A manual set with the same name as a playlist is never touched.
