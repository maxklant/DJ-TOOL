---
type: decision
project: dj-tool
created: 2026-06-07
status: active
---

# Bitrate floor raised from MP3 256 → 320 (DJ-grade only)

## Context

V1 pipeline accepted MP3 256 kbps (scored 10 quality points vs 320's 30,
above the validation floor of 256). The user's actual use case is EDM
DJ-ing, where 256 has audible compression artefacts on a full PA system
and is widely considered sub-grade.

In practice, the search/scoring-worker had **never** picked a 256
candidate as the winner — 320 was always available and scored higher.
Audit of the 71 exported tracks: 24 FLAC + 48 MP3 320 + **0 MP3 256**.

## Decision

Raise floor from 256 → 320:
- `MIN_ACCEPTED_MP3_BITRATE_KBPS: 256 → 320`
- `REJECTED_BITRATES: { 128, 160, 192, 224 } → { 128, 160, 192, 224, 256 }`
- Drop `("mp3", 256): 10` from `QUALITY_POINTS`
- `DOMAIN_RULES.md` updated to call out 256 as rejected.

## Trade-off

**Lose**: occasional obscure track only available at 256 (we'd now miss
it). For the test playlists this was zero tracks, so the loss is
hypothetical.

**Gain**: hard guarantee that nothing sub-DJ-grade ever ends up in the
library. The empty edge case (a future obscure 256-only release) is
worth more in cognitive load to a single-user DJ ("can I trust my
library?") than the marginal track recovery.

## Alternatives considered

- **Keep 256 as a fallback** when 320 unavailable. Rejected because
  scoring already preferred 320 — the change was effectively a no-op
  for the current corpus, so locking it down is consistent with intent.
- **Add a "lossy_only" flag per-playlist** for cases where the user
  explicitly wants 256 as a last resort. Over-engineering — if the user
  needs a track that's only on 256, they can buy it on Beatport.

## Reference

- `shared/scoring/constants.py` — `REJECTED_BITRATES`, `QUALITY_POINTS`.
- `shared/validation/constants.py` — `MIN_ACCEPTED_MP3_BITRATE_KBPS`.
- `DOMAIN_RULES.md` — "Rejected outright" section.
- All 134 scoring + validation tests updated to match (bitrate=256
  golden cases bumped to 320 or expect-reject).
