---
chain: 15
name: rekordbox-xml-export
status: done
budget_tokens: 1200
---

# Build Chain 15 — Rekordbox XML Export

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- ARCHITECTURE.md  (section: DJ sets / Rekordbox XML)
- DATABASE_SCHEMA.md  (tables: library_tracks, dj_sets, dj_set_tracks)
- current-state.md

## Goal
Get sets into Rekordbox: export one set or all sets as a Rekordbox XML file whose tracks point at the NAS library on the laptop's mapped drive.

## In scope
- `shared/library/rekordbox_xml.py`: pure builder (collection + one playlist per set under the folder "DJ-tool sets"), Camelot → Rekordbox `Tonality`, `file://localhost/` locations with percent-encoding.
- api `GET /sets/{id}/rekordbox.xml`, `GET /sets/export/rekordbox.xml` (`?root=` override, env `REKORDBOX_LIBRARY_ROOT`, default `M:/bibliotheek`); missing files left out, counted in `X-Skipped-Missing`.
- Sets page: download links + short "How to load in Rekordbox" help.

## Out of scope (DO NOT TOUCH)
- Writing Rekordbox's own database (master.db) or cue points.
- Writing tags into NAS files (the NAS library stays read-only).

## Success criteria
- Same sets → byte-identical XML.
- Rekordbox shows every set under rekordbox xml → DJ-tool sets with the right BPM and key.
