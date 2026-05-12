"""Frozen-slot dataclasses + the FingerprintMatcher Protocol for the dedup
library.

`CandidateMeta` collects all the fields that drive a keep-priority decision.
It's a separate type from `db.models.Track` / `db.models.Candidate` so the
library stays pure (no ORM imports).

`FingerprintMatcher` is a Protocol; production injects `AcoustidMatcher`
(wraps the `acoustid.compare_fingerprints` C function via the acoustid
Python binding); tests inject a stub.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol


@dataclass(slots=True, frozen=True)
class CandidateMeta:
    """The minimum-viable bundle that drives keep-priority + similarity.

    `chromaprint_hash` is the raw fpcalc `FINGERPRINT=` string — base64
    encoding of the compressed Chromaprint integer array. `mix_type` matches
    Chain 5's normalizer output (`Extended`, `Original`, `Club`, etc.) so
    keep-priority can compare against MIX_PRIORITY ordering.
    """

    track_id: str  # UUID-as-string; pure library, no UUID dep
    chromaprint_hash: str
    duration_ms: int
    artist: str
    title: str
    mix_type: str
    codec: str
    bitrate_kbps: Optional[int]
    filename: str
    uploader: str
    uploader_trust: float


class FingerprintMatcher(Protocol):
    """Adapter contract for comparing two Chromaprint fingerprints.

    Returns a similarity score in [0, 1]. 1.0 means identical (or as close to
    identical as Chromaprint can measure); ≤0.0 (clamped to 0) means no
    relation. Production implementation wraps `acoustid.compare_fingerprints`.
    """

    def similarity(self, fp_a: str, fp_b: str) -> float: ...


__all__ = [
    "CandidateMeta",
    "FingerprintMatcher",
]
