---
chain: 16
name: manual-download-queue
status: done
budget_tokens: 1800
---

# Build Chain 16 — Manual Download Queue

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md  (section: V2 scope — automating third-party download gates stays excluded)
- DATABASE_SCHEMA.md  (tables: tracks, library_tracks, wanted_tracks)
- WORKER_CONTRACTS.md  (section: library-scanner)
- current-state.md

## Goal
One list of tracks Max still has to get himself, with store search links, that ticks itself off when the file reaches the NAS library.

## In scope
- `shared/library/wanted.py`: folding, title/version split (`(Extended Mix)` and ` - Extended Mix`), primary artist, `match_key`, library index + `find_match`, store search links (Beatport, Traxsource, Bandcamp, SoundCloud, Hypeddit via a site search).
- Migration 0008 `wanted_tracks`; `WantedRepository.match_library`.
- api `/wanted`: list (status filter), add (409 on duplicate, http/https links only), patch, delete, `POST /wanted/import-failed`, `POST /wanted/match`.
- library-scanner: `after_scan` hook runs the match after scans with changes.
- Frontend `pages/Wanted.tsx` (sidebar "Wanted", shortcut `w`).
- Homelab: `VERPLAATS DOWNLOADS NAAR NAS.cmd` moves audio files from the laptop's Downloads folder to `M:\inkomend`.

## Out of scope (DO NOT TOUCH)
- Downloading from stores or free-download pages, following/liking/reposting, or any automation of download gates (MASTER_SPEC V2 exclusion).
- Changes to the Soulseek search/download path.

## Success criteria
- A wanted Extended Mix is not ticked off by a Radio Edit.
- Importing failed pipeline tracks twice adds nothing the second time.
- A failing match never fails a library scan.
