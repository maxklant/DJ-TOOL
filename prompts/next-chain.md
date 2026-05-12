# Next-Chain Session Opener — Chain 11 (Tinder Review UI)

Paste or reference this file at the start of the Chain 11 session. It bundles:
1. The standard session-bootstrap reminder.
2. Open-question status (Chain 11 has none).
3. Handoff context from Chain 10 — what frontend + backend artifacts Chain 11 builds on.

> **This file is a rolling artifact.** It is rewritten at the end of each chain to brief the next chain. Chain 11 is the final V1 build chain — when it completes, this file documents that and stops being rewritten.

---

## 1. Session bootstrap

1. Read `CLAUDE_RULES.md` first.
2. Run `/start-build-chain 11` — that prints the canonical required-context list and the chain-11 prompt body.
3. **No open-question blockers** — every Chain-11 tuning item was resolved earlier (mix priorities, score scale, retry policy, archive retention, breakpoints). Start coding immediately.
4. Stay inside the chain-11 `## Out of scope` boundary (no V2+ features like ML re-ranking, recommendation systems, transition intelligence — all explicitly excluded in MASTER_SPEC.md).
5. End the session with the compression ritual from `CONTEXT_COMPRESSION.md`.

---

## 2. Chain-10 → Chain-11 handoff context

Things to know that aren't trivially derivable from reading the frozen specs.

### 2a. The frontend skeleton Chain 11 builds on

Chain 10 landed `services/frontend/` with this shape:

- **Layout shell** — `TopBar`, `Sidebar` (drawer below md), `Dashboard` (5-panel grid above lg, 2-col grid above md, active-panel-only below md). Already responsive — extend, don't replace.
- **State** — Zustand stores at `src/store/{theme,shortcuts,ui}.ts`. Theme persists in localStorage. `useShortcutStore` is a global registry; every `useShortcut({key, label, handler})` populates the help overlay automatically — that's the natural place to register `←` / `→` / `↑`.
- **Queries** — TanStack Query keys come from `src/api/client.ts`: `trackQueryKey(bucket)` per bucket, `gearQueryKey` for system gear. Backend WS invalidates these on every status-mutating event.
- **API** — `src/api/types.ts` defines `Bucket`, `TrackSummary`, `WsFrame`. `src/api/client.ts` exposes `api.{listTracks,getTrack,getGear,setGear,waveformUrl}`.

### 2b. Existing api-service endpoints Chain 11 will extend

`services/api/app/routes/` has `system.py` (`/system/gear`) + `tracks.py` (`/tracks`, `/tracks/{id}`, `/tracks/{id}/waveform`). Chain 11 needs to add:

- `GET /tracks/{id}/candidates` — return the candidate list for the review card (the slskd hits that scoring-worker persisted). Read from `candidates` table joined on `tracks.id`, ordered by `score DESC`.
- `POST /reviews/{review_queue_id}/decide` — body `{decision: "approve" | "reject" | "archive", candidate_id?: UUID}`. Mutates `review_queue.status='reviewed'` + `review_queue.decision` + `review_queue.reviewed_at`, and for `approve` flips the chosen candidate's `is_chosen` flag (new column — see 2c).
- Optional: `GET /reviews/queue?limit=20` — server-driven pagination of the swipe deck so the dashboard doesn't load 200 candidates at once.

Both endpoints will need TanStack Query invalidation on the WS `review.requested` and (new) `review.decided` events.

### 2c. Schema gap that may need an arch-revision

`candidates` doesn't have an `is_chosen` boolean today. To record "this is the candidate the user picked in Tinder review," V1 needs either:

1. **`candidates.is_chosen BOOLEAN DEFAULT FALSE`** — clean, denormalized, requires an arch-revision to `DATABASE_SCHEMA.md`.
2. **Existing `review_queue.candidate_id` + new `review.decided` event** — no schema change, but the dashboard needs to JOIN review_queue → candidates → tracks on every read.
3. **Backfill `downloads.candidate_id`** — already exists; the chosen candidate is "the one with a Download row." But this conflates approval-on-Tinder with the existing scoring-auto-approval path.

Recommend (1) for explicitness; the migration is one column + one default. File the arch-revision early in the session.

### 2d. Waveform rendering — the data is there, just wire Wavesurfer

`metadata-worker` writes Wavesurfer.js v2 peaks JSON to `<MUSIC_LIBRARY_PATH>/.waveforms/<track_id>.json` (Chain 9). The api-service streams it at `GET /tracks/{id}/waveform` (Chain 10). Chain 11 mounts a `<Wavesurfer>` component on each review card:

```tsx
const url = api.waveformUrl(track.id);
// Wavesurfer.js v7+ — load peaks JSON via fetch, pass as `peaks` prop.
```

Don't decode the audio in-browser unless live playback is also needed. For autoplay-on-focus, fetch the file via `GET /tracks/{id}/audio` — that endpoint doesn't exist yet; either add it (streams from `downloads.file_path`) or render peaks only and play in a future iteration.

### 2e. Keyboard shortcuts

MASTER_SPEC requires:
- `→` / `ArrowRight`: approve
- `←` / `ArrowLeft`: reject
- `↑` / `ArrowUp`: archive as alternate

All three register via `useShortcut(...)` in the review-card component. The help overlay (`?`) auto-populates from the registry, so the bindings appear there without any extra glue.

Watch out: the existing `useGlobalShortcuts` filters keystrokes when the target is an `<input>`. The review card doesn't have inputs, so arrow keys propagate fine. If you add a comment field later, register it under a `scope` and gate dispatch on `useUiStore.activeBucket === 'review'`.

### 2f. WebSocket events Chain 11 adds

The hub already fans out `review.requested` (Chain 7). Chain 11 should:
- Emit `review.decided` (new event type) when the user swipes — payload `{review_queue_id, track_id, decision, candidate_id?}`. Register it in `EVENT_SCHEMAS.md` (arch-revision needed).
- Add `"queue:review.decided"` to `DASHBOARD_STREAMS` in `services/api/app/ws/gateway.py`.
- Add `"review.decided"` to `STATUS_MUTATING_EVENTS` in `services/frontend/src/hooks/useWebSocket.ts`.

This closes the loop: a swipe in one browser tab updates the queue panels in every other tab.

### 2g. Deferred ops work — still deferred

`docker-compose.yml` has eight workers without compose entries. Chain 11 can finish that wiring as a coda or leave it for a follow-up ops pass. The frontend doesn't depend on compose entries; workers can still run via `python -m app` from each `services/*-worker/`.

### 2h. End-to-end live data path is unverified

Chain 10 ran unit + component tests but no live `XADD` + dashboard smoke test. Before adding the Tinder layer, do this once:

```powershell
docker compose up -d redis postgres
cd services/api && ../../.venv/Scripts/uvicorn.exe app.main:app --reload --port 8000
# new terminal
cd services/frontend && npm run dev
# new terminal — fire a track.discovered event
redis-cli XADD queue:track.discovered '*' event_type track.discovered lane hot event_id $(uuidgen) payload '{...}'
```

The Pending panel should refetch within ~1s. If not, debug WS invalidation before continuing.

### 2i. Tinder review UX details from MASTER_SPEC + DOMAIN_RULES

- **Card stack:** show 1 review card at a time; deck of upcoming cards faintly visible behind.
- **Per card:** track artist + title (top), candidate list sorted by score (middle, scrollable), waveform of the top candidate (bottom).
- **Swipe gestures:** Framer Motion `dragConstraints` + a swipe-threshold; tapping the keyboard shortcut also animates the card off-screen in the gesture direction.
- **Autoplay queue (V2-shaped, V1-optional):** preload the next card's waveform while the current one is being decided. Don't auto-advance — leave that for the user.

---

## 3. Hard reminders (from CLAUDE_RULES.md)

- Do not modify any file with `status: frozen` in its YAML frontmatter without an explicit `arch-revision:` commit. (The `candidates.is_chosen` column and the new `review.decided` event are both arch-revision candidates.)
- Stay inside the chain's `## Out of scope (DO NOT TOUCH)` block. Chain 11's out-of-scope is: ML re-ranking, recommendation systems, transition intelligence, advanced cue-point AI, native mobile, auth.
- Output diffs for existing files; full content only for new files.
- End the session with the compression prompt and update `current-state.md` per the ritual.
