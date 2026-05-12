"""Deterministic duplicate-detection library for the EDM pipeline.

Public API consumed by `services/fingerprint-worker/`:

    decide_duplicate(candidate, *, existing, matcher) -> DuplicateDecision
        Combines all four signals (Chromaprint similarity, duration proximity,
        metadata similarity, filename normalization match) into a single
        DuplicateDecision. If decision is `duplicate`, also picks the keeper
        per DOMAIN_RULES.md keep-priority.

    similarity_score(fp_a, fp_b, *, matcher) -> float
        Chromaprint similarity in [0, 1]. Delegates to the injected
        FingerprintMatcher Protocol (production = `AcoustidMatcher`).

    is_duration_close(ms_a, ms_b) -> bool
        Per DOMAIN_RULES.md: duration proximity is ±2 seconds.

    metadata_similarity(track_a, track_b) -> float
        Combined artist + title + mix-type score in [0, 1].

    pick_keeper(a, b) -> CandidateMeta
        Apply keep-priority: Extended Mix > FLAC > Trusted uploader >
        Higher bitrate > Cleaner metadata.

All functions are pure / deterministic. The library has no I/O — the
production wiring lives in `services/fingerprint-worker/`. Constants
(similarity threshold, duration tolerance) live in `shared.dedup.constants`.

Rules trace to `DOMAIN_RULES.md` > Duplicate detection. If the spec changes,
this module changes.
"""
from shared.dedup.constants import (
    CHROMAPRINT_SIMILARITY_THRESHOLD,
    DUPLICATE_DURATION_TOLERANCE_S,
    METADATA_SIMILARITY_FLOOR,
)
from shared.dedup.decide import (
    DuplicateDecision,
    decide_duplicate,
)
from shared.dedup.keep_priority import pick_keeper
from shared.dedup.models import (
    CandidateMeta,
    FingerprintMatcher,
)
from shared.dedup.similarity import (
    filename_match,
    is_duration_close,
    metadata_similarity,
    similarity_score,
)

__all__ = [
    "CHROMAPRINT_SIMILARITY_THRESHOLD",
    "CandidateMeta",
    "DUPLICATE_DURATION_TOLERANCE_S",
    "DuplicateDecision",
    "FingerprintMatcher",
    "METADATA_SIMILARITY_FLOOR",
    "decide_duplicate",
    "filename_match",
    "is_duration_close",
    "metadata_similarity",
    "pick_keeper",
    "similarity_score",
]
