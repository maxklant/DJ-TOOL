---
chain: 12
name: nas-library
status: done
budget_tokens: 2000
---

# Build Chain 12 — NAS Library (Collection)

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- ARCHITECTURE.md  (sections: Services, NAS library note)
- WORKER_CONTRACTS.md  (section: library-scanner)
- DATABASE_SCHEMA.md  (table: library_tracks)
- current-state.md

## Goal
Make the homelab's sorted NAS music library (`bibliotheek`, ~2.5k tracks) browsable in the DJ tool: search and filter on genre folder, BPM, Camelot key and length, and preview tracks in the browser. The library is read-only for the DJ tool.

## In scope
- `shared/library/camelot.py` — key tag (Camelot, Open Key, musical notation) → Camelot.
- `shared/library/nas_scan.py` — walk the library, read tags with mutagen, plan the DB sync (new / changed / missing).
- `library_tracks` table (migration 0005), `db/repositories/library.py`.
- `services/library-scanner/` — periodic scan loop, manual trigger via Redis, status hash, heartbeat.
- api `routes/library.py`: `GET /library`, `GET /library/genres`, `GET /library/status`, `POST /library/scan`, `GET /library/{id}/audio`.
- Frontend `pages/Collection.tsx` (sidebar "Collection", shortcut `c`).
- `docker-compose.yml`: `library-scanner` service, read-only `/nas` mount (`NAS_LIBRARY_HOST`).

## Out of scope (DO NOT TOUCH)
- Writing tags or moving files in the NAS library (the homelab sorter owns it).
- Key analysis for files without a key tag (Chain 13).
- Set building and Rekordbox export (Chains 14–15).
- The Spotify / slskd acquisition pipeline.

## Success criteria
- `pytest` green for `shared/library/tests`, `services/library-scanner`, `services/api/db/tests`, `services/api/tests`.
- `vitest run` and `tsc --noEmit` green.
- An unmounted or empty NAS folder never flags known tracks as missing.
