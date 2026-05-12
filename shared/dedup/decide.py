"""Top-level duplicate-decision orchestrator.

Combines the four per-signal functions in `shared.dedup.similarity` and the
keep-priority rules in `shared.dedup.keep_priority` into a single
`decide_duplicate(...)` entrypoint.

A candidate is considered a duplicate of an existing track when ALL of:
  - Chromaprint similarity ≥ CHROMAPRINT_SIMILARITY_THRESHOLD
  - duration delta ≤ DUPLICATE_DURATION_TOLERANCE_S
  - metadata similarity ≥ METADATA_SIMILARITY_FLOOR

This is intentionally conservative: a single high signal alone (e.g., very
close fingerprints with very different durations) is not enough. The three
must agree. Filename match is informational — exposed on the decision but
not gating.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from shared.dedup.constants import (
    CHROMAPRINT_SIMILARITY_THRESHOLD,
    METADATA_SIMILARITY_FLOOR,
)
from shared.dedup.keep_priority import pick_keeper
from shared.dedup.models import CandidateMeta, FingerprintMatcher
from shared.dedup.similarity import (
    filename_match,
    is_duration_close,
    metadata_similarity,
    similarity_score,
)


@dataclass(slots=True, frozen=True)
class DuplicateDecision:
    """Result of comparing a new candidate against one existing track.

    `is_duplicate=False` → independent track; archive nothing, keep both.
    `is_duplicate=True`  → one of the two is the keeper, the other is the
                            loser. Caller archives the loser per Storage
                            policy.

    `keeper` and `loser` are populated only when `is_duplicate=True`.
    """

    is_duplicate: bool
    chromaprint_similarity: float
    duration_close: bool
    metadata_score: float
    filename_matches: bool
    keeper: Optional[CandidateMeta] = None
    loser: Optional[CandidateMeta] = None


def decide_duplicate(
    candidate: CandidateMeta,
    *,
    existing: CandidateMeta,
    matcher: FingerprintMatcher,
    similarity_threshold: float = CHROMAPRINT_SIMILARITY_THRESHOLD,
    metadata_floor: float = METADATA_SIMILARITY_FLOOR,
) -> DuplicateDecision:
    """Compare a new candidate against one existing track row.

    Caller is responsible for narrowing the comparison set to plausible
    duplicates (e.g., same artist hash, similar duration range) before
    calling this — `decide_duplicate` does the final O(1) signal computation,
    not an O(N) library scan.
    """
    fp_score = similarity_score(
        candidate.chromaprint_hash,
        existing.chromaprint_hash,
        matcher=matcher,
    )
    duration_ok = is_duration_close(candidate.duration_ms, existing.duration_ms)
    meta_score = metadata_similarity(candidate, existing)
    fname_match = filename_match(candidate, existing)

    is_dup = (
        fp_score >= similarity_threshold
        and duration_ok
        and meta_score >= metadata_floor
    )

    keeper: Optional[CandidateMeta] = None
    loser: Optional[CandidateMeta] = None
    if is_dup:
        keeper = pick_keeper(candidate, existing)
        loser = existing if keeper is candidate else candidate

    return DuplicateDecision(
        is_duplicate=is_dup,
        chromaprint_similarity=fp_score,
        duration_close=duration_ok,
        metadata_score=meta_score,
        filename_matches=fname_match,
        keeper=keeper,
        loser=loser,
    )


__all__ = [
    "DuplicateDecision",
    "decide_duplicate",
]
