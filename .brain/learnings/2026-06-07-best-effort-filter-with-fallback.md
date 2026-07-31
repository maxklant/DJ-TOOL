---
type: learning
project: dj-tool
created: 2026-06-07
confidence: high
---

# Best-effort filter must fall back to the unfiltered set when it empties

## What happened

Search-worker's peer-health filter drops slskd responses where the peer
reports `hasFreeUploadSlot=false AND queueLength > 50`. For tracks with
10+ seeders, this works fine — there are healthy peers to pick from.

For obscure tracks with a **single seeder** (e.g. `2LM - Doon Doom`,
1 response from a peer at queue=100), the filter dropped that one peer →
0 candidates → failed_review.

The download-worker's next-candidate fallback can't help when there's
only 1 candidate. A dead peer is the only option — the strict filter
turned "1 likely-slow candidate" into "0 candidates".

## Lesson

For filters whose intent is **prefer X when available** (not **reject X
absolutely**), implement two-pass:

1. Build the FULL set (extension-filtered or other hard-constraint only).
2. Build the FILTERED subset by applying the preference filter.
3. If filtered is non-empty, return it. Otherwise return full.

The pattern lets the strict heuristic improve quality when the pool is
rich, while gracefully degrading to "take what you can get" when the
pool is sparse. The downstream code (download-worker retry, fallback) is
the safety net for the degraded case.

## Why it matters

- Without the fallback: 2LM-type tracks always go to failed_review even
  when the pipeline COULD have made progress.
- With the fallback: marginal cost (you try a dead peer occasionally,
  timeout in 180s, fall back to next event) vs. categorical win (track
  has at least a chance).
- The pattern generalizes: any "smart" preference filter in a search/
  recommendation/ranking pipeline benefits from this. Don't let a
  preference become an absolute reject when the alternative is zero.

## Reference

- `services/search-worker/app/slskd_client.py` — `_flatten_responses`'s
  two-pass design (`full` list + `healthy` list, return `healthy if
  healthy else full`).
- Tests: `test_search_falls_back_to_all_when_health_filter_empties_result`
  and `test_search_prefers_healthy_when_mix_of_healthy_and_dead`.

## Promote candidate?

Yes — the `best-effort filter with fallback to unfiltered` pattern is
broadly applicable. Worth promoting to `Second Brain/20-patterns/filter/`.
