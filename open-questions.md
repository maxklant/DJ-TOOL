# Open Questions (tuning, not architecture)

These do not block the workspace. Each must be resolved before its named build chain begins. Resolution updates this file (mark resolved with the chosen value + date) and may require an `arch-revision:` commit if it touches a frozen file.

## Concurrent scale

- ~~**Tracks/day expected throughput:** TBD. Affects: queue depth, batch sizes. Resolve before Chain 3 (queue layer).~~ **Resolved 2026-05-10: 500/day starting throughput.**
- **Concurrent downloads cap:** TBD. Affects: slskd connection pool, bandwidth limit per gear. Resolve before Chain 6 (search) or earliest Chain 8 (download work).
- **Concurrent audio analyses cap:** TBD. Affects: gear-lever turbo defaults, validation throughput. Resolve before Chain 8 (validation).

## Storage budget

- **Total expected library size in TB:** TBD. Affects: pruning policy aggressiveness, archive compression, free-space monitoring. Resolve before Chain 8.

## Playlist scale

- ~~**Maximum realistic playlist size in tracks:** TBD (docx mentions "thousands"). Affects: ingestion chunking strategy, batch event emission. Resolve before Chain 4 (Spotify ingestion).~~ **Resolved 2026-05-10: 2,500 tracks.**

## Tuning thresholds

- **Confidence-gap threshold for auto-approve (G_auto):** TBD. Affects: review queue volume. Resolve before Chain 7 (scoring).
- **Minimum top score (S_min) and rejection threshold (S_reject):** TBD. Affects: review vs reject routing. Resolve before Chain 7.
- **Spectral cutoff exact values:** docx says <17 kHz suspicious for FLAC, <16 kHz for MP3 320 — confirm or revise based on a test corpus before Chain 8.

## Mobile

- **Responsive breakpoint targets (px):** TBD. Affects: dashboard layout. Resolve before Chain 10 (frontend foundation).

## Resolution log

(Append entries here as questions are resolved. Format: `- 2026-MM-DD: <question> → <chosen value>. Affected files: <list>.`)

- 2026-05-10: Tracks/day expected throughput → 500/day starting (sets stream MAXLEN ≈ 10k messages per event type; batch read size ≈ 10; cold lane fan-out modest). Affected files: `shared/queue/publisher.py`, `shared/queue/consumer.py`.
- 2026-05-10: Maximum realistic playlist size in tracks → 2,500 (Spotify pages 100/request, ≤25 paginated calls, ~2.5MB peak memory; no streaming required). Affected files: `services/spotify-worker/app/ingestion.py` (size cap enforcement).
