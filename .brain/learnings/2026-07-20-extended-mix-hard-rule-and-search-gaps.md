---
type: learning
project: dj-tool
created: 2026-07-20
confidence: high
source: "extended mixes are a hard hard rule the tracks needs to be extended and correct track lets figure out where its going wrong"
---

# Extended Mix hard rule + search early-stop were causing wrong-version auto-accepts

## What happened

User reported: (1) many tracks "not found" despite being on Soulseek; (2) wrong versions being accepted.

Root cause investigation found four bugs:

### Bug 1: No Extended Mix enforcement in scoring

`rank_candidates` gave EXTENDED the highest mix-priority points (100) but
had NO hard requirement. A plain `.flac` with UNKNOWN mix type scored
30 (mix) + 50 (FLAC) = 80 pts, gap = 80 vs no runner-up → auto-accepted.
Radio Edits without a "(Radio Edit)" label also auto-accepted.

Fix: added `_AUTO_ACCEPT_MIX_TYPES = {EXTENDED, CLUB}` check after `decide()`.
If decision is "auto" and winner is not Extended/Club → downgrade to
"review" with reason "not_extended_mix". User confirms in Tinder UI.

### Bug 2: Early-stop (10 candidates) cancelled Extended-suffix queries

`EARLY_STOP_RESULT_COUNT = 10`. All queries start in parallel but with a
semaphore(6), the last 2 queries (lead-artist form = position 7) wait for
a slot. The first 6 bare queries often return 10+ non-Extended candidates,
triggering early-stop before the Extended-suffix queries or lead-artist
queries complete.

Fix: raised to 50. For typical tracks (5-30 candidates), early-stop never
fires and all queries complete.

### Bug 3: Lead-artist alias only fired bare (no FLAC/Extended suffix)

For multi-artist tracks like "Dom Dolla, Nelly Furtado - Eat Your Man":
- Canonical (sorted): "dom dolla nelly furtado eat your man" → gets FLAC+Extended suffixes
- Lead-artist alias: "dom dolla eat your man" → only fired bare

The lead-artist form is the most effective Soulseek query for multi-artist
tracks (brain learning: this form gets 88 hits vs 0 for the canonical).
Without FLAC/Extended suffixes it only finds non-format-hinted results.

Fix: added secondary suffix expansion in `build_queries` — the LAST multi-word
alias (≥2 words) that differs from the primary also gets FLAC + Extended.

### Bug 4: `ReviewReason` Literal didn't include "not_extended_mix"

Pydantic would have raised a validation error when the scoring worker tried
to emit `ReviewRequested(reason="not_extended_mix")` because the type was
`Literal["confidence_gap", "stage_2_inconclusive", "failed_review"]`.

Fix: added "not_extended_mix" to `ReviewReason`.

Also fixed: scoring worker was hardcoding `reason="confidence_gap"` for all
review events. Changed to `result.decision_outcome.reason or "confidence_gap"`.

## Separate outstanding issue: 256 kbps pre-rejection

Many "not found" tracks may be on Soulseek ONLY in 256 kbps MP3. These get
`is_rejected_quality=True` → `rankable=[]` → `winner=None` → FAILED_REVIEW.

The 2026-06-07 decision added 256 to `REJECTED_BITRATES` for DJ-grade only.
If tracks continue appearing as "not found" after the search fixes above,
256 kbps pre-rejection is the likely cause. Mitigation: add a UI indicator
showing "X candidates found but all rejected for bitrate" vs "0 candidates
found" so the user can distinguish.

## Files changed

- `shared/queue/events.py` — added "not_extended_mix" to ReviewReason
- `shared/scoring/scorer.py` — _AUTO_ACCEPT_MIX_TYPES + hard rule check
- `services/scoring-worker/app/worker.py` — dynamic reason in ReviewRequested
- `services/search-worker/app/worker.py` — EARLY_STOP_RESULT_COUNT 10 → 50
- `services/search-worker/app/query_plan.py` — secondary FLAC+Extended suffixes
