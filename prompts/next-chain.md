# Next-Chain Session Opener — Chain 10 (Frontend Foundation)

Paste or reference this file at the start of the Chain 10 session. It bundles:
1. The standard session-bootstrap reminder.
2. The single open-question blocker that must be resolved BEFORE writing code.
3. Handoff context from Chain 9 — what backend artifacts the frontend will rely on.

> **This file is a rolling artifact.** It is rewritten at the end of each chain to brief the next chain. After Chain 10 completes, replace its contents with the Chain 11 opener.

---

## 1. Session bootstrap

1. Read `CLAUDE_RULES.md` first.
2. Run `/start-build-chain 10` — that prints the canonical required-context list and the chain-10 prompt body.
3. **Resolve the open-question blocker BEFORE writing code:**
   - **Responsive breakpoint targets (px):** Affects the layout grid + Tinder review UI sizing. Default proposal: `sm=640, md=768, lg=1024, xl=1280` (Tailwind defaults). Confirm or revise.
4. Stay inside the chain-10 `## Out of scope` boundary (no review-card carousel logic — that's Chain 11).
5. End the session with the compression ritual from `CONTEXT_COMPRESSION.md`.

---

## 2. Chain-9 → Chain-10 handoff context

Things to know that aren't trivially derivable from reading the frozen specs.

### 2a. What backend state the dashboard can read

After Chain 9, the full pipeline writes Postgres rows that the dashboard joins for its views:

- **`tracks.status`** progresses through `discovered → normalized → searching → scored → downloading → downloaded → validating → pending_enrichment → enriching → fingerprinted → exported` (plus `rejected` and `failed_review` terminal off-paths). The hot-lane terminal is `pending_enrichment` (Tinder review unblocks here per ARCHITECTURE.md).
- **`candidates`** rows have `score`, `confidence`, `bitrate`, `codec`, `filename`, `uploader` — the review queue's candidate list.
- **`validations`** rows are stage=1 (always) + stage=2 (when Stage 1 flagged suspicious).
- **`fingerprints`** rows always have one per processed track. `duplicate_of_track_id IS NOT NULL` marks a loser (archived); `IS NULL` marks a keeper.
- **`downloads.archived_at`** + `delete_after` track the alternates-cleanup policy.
- **`review_queue`** rows are written by scoring-worker (decision=review) and validation-worker Stage 2 (inconclusive).

### 2b. BPM/key are in the audio file, not in Postgres

Chain 9 documented this in `current-state.md` known-issues: WORKER_CONTRACTS.md said metadata-worker "updates `tracks` cache fields" but DATABASE_SCHEMA.md has no `tracks.bpm` / `tracks.camelot_key` columns. V1 stores them in the FLAC/MP3 tags via mutagen. The dashboard has three options:

1. **Read tags on-demand** when a track row is loaded — `from mutagen import File; File(path)["BPM"][0]`. Cheap enough at single-track scale; expensive in bulk-list views.
2. **Read from the `metadata.enriched` event log** — every event carries `bpm` + `camelot_key`. The api-service can subscribe and cache in-memory.
3. **Add `tracks.bpm` + `tracks.camelot_key` + `tracks.waveform_path` columns** — requires an arch-revision to DATABASE_SCHEMA.md. Reasonable if (1)/(2) are too slow.

For Chain 10's scaffolding (dashboard with no Tinder yet), pick whichever is fastest to build. The arch-revision is worth filing if it cuts joins materially.

### 2c. Waveform peaks JSON

metadata-worker writes `<MUSIC_LIBRARY_PATH>/.waveforms/<track_id>.json` in Wavesurfer.js v2 format:

```json
{
  "version": 2,
  "channels": 1,
  "sample_rate": 44100,
  "samples_per_pixel": 256,
  "bits": 32,
  "length": N,
  "data": [min0, max0, min1, max1, …]
}
```

The dashboard either serves these statically (Vite + bind-mount) or via an api-service endpoint. Recommend the api-service path: `GET /tracks/<id>/waveform` reads the JSON and streams it; that way `.waveforms/` doesn't have to be publicly exposed.

### 2d. WebSocket gateway is implied by ARCHITECTURE.md but not yet built

`api-service` (Chain 1) has FastAPI + REST + `/health` but no websocket gateway yet. Chain 10 needs to add it. The chain prompt's success criteria say "real-time stream of `tracks.status` transitions" — the natural source is the Redis streams the workers publish to. Subscribe to all `queue:*` streams in the api-service, fan out via a per-client websocket, gated by an "is this track in the user's view?" filter.

### 2e. Gear lever UI hook

The `system:gear` Redis key already exists (Chain 3) — `GearLever.set_gear("quiet"|"normal"|"turbo")`. The dashboard needs a REST endpoint to read+write it. Standard convention: `GET /system/gear` and `PUT /system/gear`. Workers re-read the key per tick / per acquire (Chain 8's `_ReplaceableSemaphore`), so toggling from the dashboard takes effect within a few seconds without restarting anything.

### 2f. No docker-compose entries for any worker yet

Eight workers without compose entries: normalization-worker, search-worker, scoring-worker, download-worker, validation-worker (×2 stages), metadata-worker, fingerprint-worker, export-worker. Chain 10 could land them all at once OR continue the deferral and let Chain 11 finalize. The user's preference will decide. Until they're wired up, the docker-compose stack is `redis + postgres + api` only — workers run via `python -m app` from their service directory.

`EXPORT_PATH`, `MUSIC_LIBRARY_PATH`, `ARCHIVE_PATH`, `SLSKD_HOST`, `SLSKD_API_KEY` must be set in `.env` before the corresponding worker starts. The frontend doesn't need any of them.

### 2g. Auth scope

V1 is single-user / single-machine — no auth on the dashboard. ARCHITECTURE.md notes "Remote dashboard: api-service is already FastAPI/REST/websocket; add a public reverse proxy" as a V2+ expansion path. Chain 10 should NOT add auth, OAuth, JWT, etc. Document the V2 expansion in CLAUDE_RULES.md if it isn't already.

### 2h. Existing api-service layout to extend

`services/api/` already has FastAPI + alembic + `/health`. Chain 10 extends it (doesn't replace) and adds a frontend project (likely `services/frontend/` per ARCHITECTURE.md). The frontend stack from MASTER_SPEC.md: React + TypeScript + Tailwind + Framer Motion + Zustand + TanStack Query + Wavesurfer.js.

### 2i. Test infrastructure for frontend

`dj_tool_test` Postgres database is shared across all backend suites. For the frontend, recommend `vitest` + `@testing-library/react` (matches the existing `pytest` convention of fast deterministic tests). Playwright for end-to-end is the V2 path; Chain 10 stays with unit/component tests.

---

## 3. Hard reminders (from CLAUDE_RULES.md)

- Do not modify any file with `status: frozen` in its YAML frontmatter without an explicit `arch-revision:` commit. (The tracks-bpm-column question is a candidate.)
- Stay inside the chain's `## Out of scope (DO NOT TOUCH)` block. Chain 10's out-of-scope is: Tinder review UI (Chain 11), backend DSP changes, Rekordbox XML export (V2).
- Output diffs for existing files; full content only for new files.
- End the session with the compression prompt and update `current-state.md` per the ritual.
