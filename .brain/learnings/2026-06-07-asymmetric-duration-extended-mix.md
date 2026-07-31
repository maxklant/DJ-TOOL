---
type: learning
project: dj-tool
created: 2026-06-07
confidence: high
---

# Symmetric duration tolerance was the wrong shape for EDM Extended Mixes

## What happened

Stage-1 validation rejected every "(Extended Mix)" download with a
`duration_mismatch` reason. 21 tracks landed in REJECTED status across
the test playlists — all with the same pattern: file duration **2-3×
longer** than Spotify's reported duration.

The rule was `abs(file_ms - expected_ms) > expected_ms * 0.05`. 5% on
both directions, symmetric. For a track Spotify lists as 2:30 (the radio
edit) where we downloaded the 5:00 Extended Mix, the file is +100%
relative to expected — way outside the tolerance band.

Examples from production:
- CASSIMM - Valerie: Spotify 2:21, file 5:23 → 2.28×
- Endor - Pump It Up: Spotify 2:30, file 6:12 → 2.47×
- Mau P - Less I Know: Spotify 2:56, file 5:55 → 2.01×

These are CORRECT downloads — the user explicitly wants the DJ-friendly
Extended Mix. The validator was rejecting our successes as failures.

## Lesson

Validation tolerances that compare to an external reference must
**reflect the asymmetry of the underlying domain**. For EDM:
- SHORTER than the reference is almost always a wrong/clipped upload.
- LONGER than the reference is the intentional DJ scenario (Extended,
  Club, Dub variants are routinely 2-3× the radio edit duration).

The fix: tight ±5% on the shorter side, allow up to `N×` on the longer
side. The exact ceiling (`DURATION_LONGER_MAX_RATIO = 3.0`) is informed
by EDM convention — Extended Mixes rarely exceed 3× the album duration;
anything beyond is almost certainly a DJ set, mix tape, or wrong
release.

## Why it matters

- 21 tracks were silently being thrown away despite successful downloads
  + correct format + DJ-grade quality. That's a 100% rejection rate on
  the target deliverable.
- Symmetric "common sense" tolerances can be catastrophic in domains
  where the reference data systematically differs from the artifact.
- The Spotify-side duration field is a known shape: it reports
  whatever's on the canonical Spotify release, which for EDM is almost
  always the radio version. We can't change Spotify; we adapt
  validation.
- Same principle likely applies to other DJ-tool checks (e.g. spectral
  cutoff for FLAC vs MP3 — already asymmetric per-codec in
  `DOMAIN_RULES.md > Spectral validation`).

## Reference

- `shared/validation/constants.py` — `DURATION_TOLERANCE_RATIO`,
  `DURATION_LONGER_MAX_RATIO`.
- `shared/validation/stage1.py` — `run_stage1`'s duration block.
- WORKER_CONTRACTS.md rev 3 has the formal contract update.
- Recovery script `services/validation-worker/app/revalidate.py` flipped
  the 21 REJECTED tracks back to DOWNLOADED + re-emitted
  `download.completed` so they got re-validated with the new tolerance.

## Promote candidate?

Yes — `asymmetric tolerance for content-type validation against
external metadata` is a reusable pattern across any pipeline that
validates downloaded artifacts against external references. Worth
promoting to `Second Brain/20-patterns/validation/`.
