---
chain: 10
name: frontend-foundation
status: ready
budget_tokens: 2000
---

# Build Chain 10 — Frontend Foundation

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md  (section: Core stack — Frontend)
- ARCHITECTURE.md  (sections: Topology overview, Configuration)
- EVENT_SCHEMAS.md  (review which events drive UI updates)
- DATABASE_SCHEMA.md  (review which queries drive UI panels)
- current-state.md
- open-questions.md  (resolve mobile breakpoint targets before starting)

## Goal
Build the dashboard shell: React + TypeScript + Tailwind + Framer Motion + Zustand + TanStack Query. Layout, theme, queue panels, websocket-driven live updates from api-service. Prepare for the Tinder review UI in Chain 11.

## In scope
- `services/frontend/` — Vite-based React + TypeScript scaffold.
- Tailwind + Framer Motion installed and wired.
- Zustand stores for app state, TanStack Query for server state.
- Layout: sidebar, top bar, main content area.
- Theme system (light/dark), keyboard shortcuts framework.
- Queue panels: Pending / In-progress / Review / Failed / Done — driven by `tracks.status` queries.
- Websocket subscription to api-service for live event updates (api-service exposes a websocket that fans out relevant Redis events).
- Responsive foundations (desktop-first, breakpoints from `open-questions.md` resolution).
- Basic tests with Vitest + Testing Library for the queue panels.

## Out of scope (DO NOT TOUCH)
- Tinder review UI (Chain 11).
- Native mobile (V2+).
- Auth (single-user; not needed in V1).
- Workers.

## Success criteria
- `npm run dev` brings up the dashboard.
- All 5 queue panels render with mocked data.
- Real data path: a `track.discovered` emitted manually shows up in Pending within 1s.
- Keyboard framework handles `?` to open a help overlay.
- `vitest run` passes.

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
