"""Per-signal similarity computations for duplicate detection.

Each function is pure: deterministic, no I/O, takes minimum input and
returns a numeric or boolean. The combine-into-decision logic lives in
`shared.dedup.decide`.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from shared.dedup.constants import DUPLICATE_DURATION_TOLERANCE_S
from shared.dedup.models import CandidateMeta, FingerprintMatcher


def similarity_score(fp_a: str, fp_b: str, *, matcher: FingerprintMatcher) -> float:
    """Chromaprint similarity in [0, 1]. Returns 0.0 if either fingerprint is
    empty — empty inputs are never duplicates."""
    if not fp_a or not fp_b:
        return 0.0
    score = matcher.similarity(fp_a, fp_b)
    # Defensive clamp in case the matcher implementation returns out-of-range.
    return max(0.0, min(1.0, float(score)))


def is_duration_close(
    duration_ms_a: int,
    duration_ms_b: int,
    *,
    tolerance_s: float = DUPLICATE_DURATION_TOLERANCE_S,
) -> bool:
    """True iff the two durations are within `tolerance_s` seconds.

    Per DOMAIN_RULES.md: ±2 seconds. Two tracks beyond this delta are
    treated as distinct recordings even with a high Chromaprint match.
    """
    delta_s = abs(duration_ms_a - duration_ms_b) / 1000.0
    return delta_s <= tolerance_s


def metadata_similarity(a: CandidateMeta, b: CandidateMeta) -> float:
    """Combined artist + title + mix-type score in [0, 1].

    Components:
      - artist similarity (0.4 weight)
      - title similarity  (0.4 weight)
      - mix-type equality (0.2 weight: 1 if same, 0 otherwise)

    Artist / title are compared after Unicode-normalization, lowercase, and
    whitespace collapse — same convention as the normalization library so
    the dedup signal stays aligned with the normalizer.
    """
    artist_sim = _string_similarity(a.artist, b.artist)
    title_sim = _string_similarity(a.title, b.title)
    mix_sim = 1.0 if a.mix_type.lower() == b.mix_type.lower() else 0.0
    return 0.4 * artist_sim + 0.4 * title_sim + 0.2 * mix_sim


def filename_match(a: CandidateMeta, b: CandidateMeta) -> bool:
    """True iff the two candidates have the same normalized filename.

    Strips path components, lowercases, removes the extension, collapses
    runs of non-alphanumeric chars to a single space. Two files named
    `Artist - Title (Extended Mix).flac` and `artist-title.extended.mix.mp3`
    collapse to the same canonical form.
    """
    return _normalize_filename(a.filename) == _normalize_filename(b.filename)


# ------------------------------------------------------------------ helpers

_WHITESPACE_RE = re.compile(r"\s+")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _string_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, _canonicalize(a), _canonicalize(b)).ratio()


def _canonicalize(s: str) -> str:
    # NFKD normalization folds compatibility chars; encode/decode strips
    # combining marks. Common normalization across the dedup signals.
    decomposed = unicodedata.normalize("NFKD", s)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return _WHITESPACE_RE.sub(" ", ascii_only.lower()).strip()


def _normalize_filename(fname: str) -> str:
    # Drop path + extension.
    base = fname.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if "." in base:
        base = base.rsplit(".", 1)[0]
    canon = _canonicalize(base)
    return _NON_ALNUM_RE.sub(" ", canon).strip()


__all__ = [
    "filename_match",
    "is_duration_close",
    "metadata_similarity",
    "similarity_score",
]
