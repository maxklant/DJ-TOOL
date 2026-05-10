"""Deterministic title/artist normalization for the EDM pipeline.

Public API consumed by `normalization-worker` (Chain 5) and used downstream by
`search-worker` (Chain 6) and `scoring-worker` (Chain 7):

    normalize_query(artist, title) -> str
        The canonical "<artist> <title>" string used as `track.normalized.normalized_query`.
        Same input always yields the same output (golden-tested in
        shared/normalization/tests/test_normalize.py).

    detect_mix_type(title) -> MixType
        One of the MixType enum values from shared.queue.events. Pattern-based
        detection over the *original* title (mix-type words are stripped from
        the canonical query but preserved here for the search-/scoring-worker).

    generate_aliases(artist, title, mix_type) -> list[str]
        3-5 deterministic alternate query strings the search-worker can iterate
        if the canonical query yields nothing.

Rules live in `DOMAIN_RULES.md` (Search expansion / Normalization). This module
is the literal mapping of those rules — if the spec changes, this changes.
"""

from shared.normalization.aliases import generate_aliases
from shared.normalization.mix_types import detect_mix_type
from shared.normalization.rules import normalize_query

__all__ = [
    "normalize_query",
    "detect_mix_type",
    "generate_aliases",
]
