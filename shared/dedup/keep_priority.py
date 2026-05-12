"""Keep-priority decision per DOMAIN_RULES.md > Duplicate detection.

Priority order (highest first):

  1. Extended Mix variant
  2. FLAC over MP3
  3. Trusted uploader
  4. Higher bitrate
  5. Cleaner metadata (fewer "weird" characters in the filename)

`pick_keeper(a, b) -> CandidateMeta` returns whichever of the two should be
KEPT. The other is the LOSER and should be archived per Storage policy.
Ties at every level resolve by track_id ascending so the function is
deterministic on the same inputs.
"""
from __future__ import annotations

import re

from shared.dedup.models import CandidateMeta


# Mirror Chain 5/7's mix priority. Lower number = higher priority (keeper).
_MIX_PRIORITY_RANK = {
    "Extended": 1,
    "Original": 2,
    "Club":     3,
    "Edit":     4,
    "DJ Tool":  5,
    "Radio":    6,
    "unknown":  7,
}

_LOSSLESS_CODECS = {"flac", "wav"}


def pick_keeper(a: CandidateMeta, b: CandidateMeta) -> CandidateMeta:
    """Return whichever of `a`/`b` wins per the keep-priority rules.

    The check order matches the spec literally; only on a tie at every level
    does the function fall back to track_id ordering for determinism.
    """
    cmp = _by_mix_priority(a, b)
    if cmp != 0:
        return a if cmp < 0 else b

    cmp = _by_codec(a, b)
    if cmp != 0:
        return a if cmp < 0 else b

    cmp = _by_uploader_trust(a, b)
    if cmp != 0:
        return a if cmp < 0 else b

    cmp = _by_bitrate(a, b)
    if cmp != 0:
        return a if cmp < 0 else b

    cmp = _by_metadata_cleanliness(a, b)
    if cmp != 0:
        return a if cmp < 0 else b

    # Deterministic final tiebreak.
    return a if a.track_id <= b.track_id else b


def _by_mix_priority(a: CandidateMeta, b: CandidateMeta) -> int:
    ra = _MIX_PRIORITY_RANK.get(a.mix_type, 99)
    rb = _MIX_PRIORITY_RANK.get(b.mix_type, 99)
    return (ra > rb) - (ra < rb)


def _by_codec(a: CandidateMeta, b: CandidateMeta) -> int:
    """FLAC over MP3. Both lossless → tied; both lossy → tied."""
    a_lossless = a.codec.lower() in _LOSSLESS_CODECS
    b_lossless = b.codec.lower() in _LOSSLESS_CODECS
    if a_lossless and not b_lossless:
        return -1
    if b_lossless and not a_lossless:
        return 1
    return 0


def _by_uploader_trust(a: CandidateMeta, b: CandidateMeta) -> int:
    if a.uploader_trust > b.uploader_trust:
        return -1
    if a.uploader_trust < b.uploader_trust:
        return 1
    return 0


def _by_bitrate(a: CandidateMeta, b: CandidateMeta) -> int:
    # Treat None as 0 — bitrate-unknown ranks lowest. FLAC files usually have
    # no bitrate; in that case codec already disambiguated above, so reaching
    # bitrate means both files are the same codec class.
    ra = a.bitrate_kbps or 0
    rb = b.bitrate_kbps or 0
    if ra > rb:
        return -1
    if ra < rb:
        return 1
    return 0


# Counts characters outside [a-zA-Z0-9 _.-] in the filename — proxy for
# "cleaner" scene-style names. Lower is better.
_WEIRD_CHAR_RE = re.compile(r"[^a-zA-Z0-9 _.\-]")


def _by_metadata_cleanliness(a: CandidateMeta, b: CandidateMeta) -> int:
    a_weird = len(_WEIRD_CHAR_RE.findall(a.filename))
    b_weird = len(_WEIRD_CHAR_RE.findall(b.filename))
    if a_weird < b_weird:
        return -1
    if a_weird > b_weird:
        return 1
    return 0


__all__ = [
    "pick_keeper",
]
