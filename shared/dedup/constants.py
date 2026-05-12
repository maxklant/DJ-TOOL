"""Tunable constants for duplicate detection.

All values are deliberate defaults — change them ONLY in concert with new
golden cases under `shared/dedup/tests/`. The spec source is
DOMAIN_RULES.md > Duplicate detection.
"""
from __future__ import annotations


# Chromaprint similarity above this threshold counts as the same recording.
# 0.85 is the conventional value for the Chromaprint library — well above
# the noise floor for different recordings of the same song, well below the
# typical 0.95+ that two transcodes of the same source produce.
#
# The threshold is intentionally permissive: a personal-use library would
# rather over-merge true duplicates (and review the merge) than under-merge
# and accumulate redundant copies. The metadata + duration signals act as
# guard-rails against false-positive merges of similar-but-distinct mixes.
CHROMAPRINT_SIMILARITY_THRESHOLD: float = 0.85


# DOMAIN_RULES.md: "Duration proximity (±2 seconds)".
# Two tracks must be within this many seconds to be considered a duplicate
# candidate. Tracks beyond this delta are different recordings even if their
# Chromaprint scores happen to overlap.
DUPLICATE_DURATION_TOLERANCE_S: float = 2.0


# Floor on metadata similarity for considering two tracks as the same. Below
# this, we treat them as different recordings even with a high Chromaprint
# match (likely a sample / remix that shares a hook).
METADATA_SIMILARITY_FLOOR: float = 0.6


__all__ = [
    "CHROMAPRINT_SIMILARITY_THRESHOLD",
    "DUPLICATE_DURATION_TOLERANCE_S",
    "METADATA_SIMILARITY_FLOOR",
]
