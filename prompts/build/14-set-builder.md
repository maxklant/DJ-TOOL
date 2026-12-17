---
chain: 14
name: set-builder
status: done
budget_tokens: 1800
---

# Build Chain 14 — Set Builder

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md  (section: V2 scope — rule-based set building is allowed)
- DATABASE_SCHEMA.md  (tables: library_tracks, dj_sets, dj_set_tracks)
- current-state.md

## Goal
Build DJ sets from the NAS library: an ordered track list with the key/tempo transition between every two tracks, and next-track suggestions from fixed mixing rules.

## In scope
- `shared/library/harmonic.py` — Camelot neighbours (same, ±1, relative, +2), tempo delta with half/double time, deterministic score.
- Migration 0007: `dj_sets`, `dj_set_tracks`.
- api `routes/sets.py`: list/create/get/patch/delete, `PUT /sets/{id}/tracks` (replace order), `GET /sets/{id}/suggestions` (genre filter, BPM tolerance).
- Frontend `pages/Sets.tsx` (sidebar "Sets", shortcut `b`): set list, track list with transitions, move/remove, suggestions, add from collection, preview.

## Out of scope (DO NOT TOUCH)
- Automatic set generation, learned recommendations, transition AI (still excluded in MASTER_SPEC V2).
- Rekordbox export (Chain 15).

## Success criteria
- Same input → same suggestions (no randomness).
- Tracks already in the set, missing files and key clashes are never suggested.
