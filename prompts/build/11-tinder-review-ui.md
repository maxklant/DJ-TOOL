---
chain: 11
name: tinder-review-ui
status: ready
budget_tokens: 2000
---

# Build Chain 11 — Tinder Review UI

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md  (sections: Review policy)
- DOMAIN_RULES.md  (sections: Confidence-gap thresholds)
- ARCHITECTURE.md
- EVENT_SCHEMAS.md  (sections: review.requested, candidate.scored)
- WORKER_CONTRACTS.md  (section: scoring-worker)
- DATABASE_SCHEMA.md  (tables: review_queue, candidates)
- current-state.md

## Goal
Build the Tinder-style review workflow on top of the Chain 10 foundation. Swipe cards with waveform, autoplay queue, mandatory keyboard shortcuts (right=approve, left=reject, up=archive), spectrogram panel, near-zero-click flow.

## In scope
- `services/frontend/src/review/` — review page + components.
- Swipe cards (Framer Motion gestures) with cover art, artist+title, mix type, score, candidate file info.
- Wavesurfer.js waveform with playback (autoplay next).
- Spectrogram preview panel (toggleable).
- Keyboard shortcuts: `→` approve, `←` reject, `↑` archive alternate, `space` play/pause, `n` next, `p` previous.
- Backend endpoints: `POST /review/<id>/approve | reject | archive`, which update `review_queue.status` and emit corresponding events.
- Tests: review actions update DB and emit events.

## Out of scope (DO NOT TOUCH)
- Mobile-native gestures (V2+).
- Rich moderation workflow (V2+).
- Worker logic (already done).

## Success criteria
- `vitest run` passes.
- A track in `review_queue.status='pending'` renders in the Tinder UI.
- Pressing `→` calls the approve endpoint, updates DB, emits the right event, advances the deck.
- Autoplay: when a card mounts, audio starts within 200ms.
- Keyboard-only flow works without touching the mouse for 50 consecutive cards.

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
