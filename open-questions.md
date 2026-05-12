# Open Questions (tuning, not architecture)

These do not block the workspace. Each must be resolved before its named build chain begins. Resolution updates this file (mark resolved with the chosen value + date) and may require an `arch-revision:` commit if it touches a frozen file.

## Concurrent scale

- ~~**Tracks/day expected throughput:** TBD. Affects: queue depth, batch sizes. Resolve before Chain 3 (queue layer).~~ **Resolved 2026-05-10: 500/day starting throughput.**
- ~~**Concurrent downloads cap:** TBD. Affects: slskd connection pool, bandwidth limit per gear. Resolve before Chain 6 (search) or earliest Chain 8 (download work).~~ **Resolved 2026-05-11: quiet=1, normal=3, turbo=6 (client-side concurrent transfers initiated by download-worker).**
- ~~**Concurrent audio analyses cap:** TBD. Affects: gear-lever turbo defaults, validation throughput. Resolve before Chain 8 (validation).~~ **Resolved 2026-05-11: quiet=0, normal=1, turbo=2 (Stage 2 inner cap on parallel CPU-bound analyses; Stage 1 stays bounded by BaseWorker batch).**

## Storage budget

- ~~**Total expected library size in TB:** TBD. Affects: pruning policy aggressiveness, archive compression, free-space monitoring. Resolve before Chain 8.~~ **Resolved 2026-05-11: LIBRARY_BUDGET_GB=2000 (soft-warn 1.6 TB, hard-stop 1.9 TB).**

## Playlist scale

- ~~**Maximum realistic playlist size in tracks:** TBD (docx mentions "thousands"). Affects: ingestion chunking strategy, batch event emission. Resolve before Chain 4 (Spotify ingestion).~~ **Resolved 2026-05-10: 2,500 tracks.**

## Tuning thresholds

- ~~**Confidence-gap threshold for auto-approve (G_auto):** TBD. Affects: review queue volume. Resolve before Chain 7 (scoring).~~ **Resolved 2026-05-11: G_auto=25.**
- ~~**Minimum top score (S_min) and rejection threshold (S_reject):** TBD. Affects: review vs reject routing. Resolve before Chain 7.~~ **Resolved 2026-05-11: S_min=60, S_reject=30.**
- ~~**Spectral cutoff exact values:** docx says <17 kHz suspicious for FLAC, <16 kHz for MP3 320 — confirm or revise based on a test corpus before Chain 8.~~ **Resolved 2026-05-11: FLAC_SUSPICIOUS_CUTOFF_HZ=17000, MP3_320_SUSPICIOUS_CUTOFF_HZ=16000 (accept docx defaults; revisit after collecting a real-world corpus of false positives/negatives).**

## Mobile

- ~~**Responsive breakpoint targets (px):** TBD. Affects: dashboard layout. Resolve before Chain 10 (frontend foundation).~~ **Resolved 2026-05-12: Tailwind defaults `sm=640, md=768, lg=1024, xl=1280, 2xl=1536`. Dashboard must render cleanly at every tier — desktop-first design with mobile/tablet adaptations (sidebar collapses to drawer below `md`, queue panels stack vertically below `lg`).**

## Resolution log

(Append entries here as questions are resolved. Format: `- 2026-MM-DD: <question> → <chosen value>. Affected files: <list>.`)

- 2026-05-10: Tracks/day expected throughput → 500/day starting (sets stream MAXLEN ≈ 10k messages per event type; batch read size ≈ 10; cold lane fan-out modest). Affected files: `shared/queue/publisher.py`, `shared/queue/consumer.py`.
- 2026-05-10: Maximum realistic playlist size in tracks → 2,500 (Spotify pages 100/request, ≤25 paginated calls, ~2.5MB peak memory; no streaming required). Affected files: `services/spotify-worker/app/ingestion.py` (size cap enforcement).
- 2026-05-11: G_auto / S_min / S_reject → **G_auto=25, S_min=60, S_reject=30** (Balanced preset). Auto-approves when top candidate beats runner-up by ~one mix-priority tier (e.g. Original→Extended = 20pts, FLAC→320 = 20pts); requires ≥60 total (Edit+320 baseline) to even be reviewed; <30 = hard reject (Radio Edit, garbage uploads). Co-resolved: implied score scale baked as module constants — mix priority Extended 100 / Original 80 / Club 70 / Edit 50 / DJ Tool 40 / Unknown 30 / Radio 20; quality FLAC 50 / MP3 320 30 / MP3 256 10; uploader trust additive `clamp(trust_score, 0, 30)`; penalties Radio -50 / Live -40 / Wrong Remix -30. Affected files: `shared/scoring/constants.py`.
- 2026-05-11: Concurrent downloads cap → `MAX_CONCURRENT_DOWNLOADS_PER_GEAR = {quiet: 1, normal: 3, turbo: 6}` (client-side semaphore on slskd transfers initiated by download-worker; calibrated for typical 100/40 Mbps fiber on single-user box). Affected files: `services/download-worker/app/config.py`.
- 2026-05-11: Concurrent audio analyses cap → `STAGE2_PARALLEL_ANALYSES_PER_GEAR = {quiet: 0, normal: 1, turbo: 2}` (Stage 2 inner asyncio.Semaphore on CPU-bound librosa/Chromaprint work; Stage 1 stays bounded by BaseWorker batch; calibrated for 4c/8t i7-1165G7). Affected files: `services/validation-worker/app/config.py`.
- 2026-05-11: Total expected library size → `LIBRARY_BUDGET_GB = 2000` (2 TB target; soft-warn at 80% / 1.6 TB; hard-stop at 95% / 1.9 TB). ~12-18 months of headroom at 500 tracks/day with one-canonical-version + 30-day archive policy. Affected files: `shared/validation/constants.py`.
- 2026-05-11: Spectral cutoff thresholds → **`FLAC_SUSPICIOUS_CUTOFF_HZ = 17000`, `MP3_320_SUSPICIOUS_CUTOFF_HZ = 16000`**. Accept docx defaults (widely used in spek/audiochecker). Conservative enough that legitimately bandlimited tracks may be flagged for Stage 2, but Stage 2's full-spectrogram analysis distinguishes them from actual fake-FLACs. Affected files: `shared/validation/constants.py`.
- 2026-05-12: Responsive breakpoints → Tailwind defaults `sm=640, md=768, lg=1024, xl=1280, 2xl=1536`. Dashboard renders cleanly at every tier; below `md` the sidebar becomes a slide-in drawer, below `lg` queue panels stack vertically. Affected files: `services/frontend/tailwind.config.ts` (Chain 10), all component layouts.
