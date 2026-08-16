"""Per-component scorers.

Each function maps one piece of candidate metadata to its point contribution.
All are pure and deterministic — golden tests in
`shared/scoring/tests/test_components.py` lock them down case by case.

Mix-type detection on the candidate filename reuses
`shared.normalization.detect_mix_type` (Chain 5) so the same patterns identify
both Spotify titles and slskd filenames — single source of truth.
"""
from __future__ import annotations

import re
from typing import Optional

from shared.normalization.mix_types import detect_mix_type
from shared.queue.events import MixType
from shared.scoring.identity import identity_match
from shared.scoring.constants import (
    MIX_PRIORITY_POINTS,
    PENALTY_LIVE,
    PENALTY_RADIO,
    PENALTY_WRONG_REMIX,
    QUALITY_POINTS,
    REJECTED_BITRATES,
    TRUST_CAP,
)

# Live-version detection. The candidate filename (or, less commonly, the
# Spotify title) carries the marker. We intentionally don't match `\blive\b`
# alone — too many tracks have "Live" in their *name* (e.g. "Live Tonight").
# Anchors: " Live ", "(Live", "[Live", "- Live", "Live Version", "Live Edit",
# "Live at <venue>", "Live in <city>", "Live from <stage>".
_LIVE_PATTERN: re.Pattern[str] = re.compile(
    r"(?:\(|\[|\s-\s|\s)live(?:\s+(?:version|edit|at|in|from)|[\)\]\s])",
    re.IGNORECASE,
)

# Remix-artist extraction. Matches "<Artist> Remix" inside parens/brackets
# (the conventional Spotify/Beatport format). Captures the artist text only.
# Multi-artist remixers ("Eric Prydz & Carl Cox Remix") capture the full block.
# Synonyms accepted: Remix, Rmx, Bootleg, Edit-suffixed remixes
# ("Eric Prydz Remix Edit"). We intentionally do NOT match bare "Mix" — that
# would catch "(Extended Mix)" as a remix-artist tag.
_REMIX_ARTIST_PATTERN: re.Pattern[str] = re.compile(
    r"[\(\[]\s*([^\(\)\[\]]+?)\s+(?:Remix|Rmx|Bootleg)\s*[\)\]]",
    re.IGNORECASE,
)


# --- mix priority -------------------------------------------------------------

def mix_priority_points(mix_type: MixType) -> int:
    """Look up the mix-priority point contribution. Unknown enum values fall
    through to `MixType.UNKNOWN` (30 pts) — the table is the single source of
    truth and unrecognized values get the conservative middle slot."""
    return MIX_PRIORITY_POINTS.get(mix_type, MIX_PRIORITY_POINTS[MixType.UNKNOWN])


# --- quality ------------------------------------------------------------------

def quality_points(codec: Optional[str], bitrate: Optional[int]) -> int:
    """Look up the quality contribution. FLAC is bitrate-insensitive; MP3
    lookups require >= 320 kbps (anything below is rejected pre-score).

    Returns 0 for unknown/unrecognized codec+bitrate combos so they don't
    inflate scores, but DOES NOT veto the candidate — `is_rejected_quality()`
    is the explicit pre-score filter for outright rejects (128/160/192 kbps).
    """
    if codec is None:
        return 0
    normalized = codec.lower()
    if normalized == "flac":
        return QUALITY_POINTS[("flac", None)]
    if normalized == "mp3":
        if bitrate is None:
            return 0
        if bitrate >= 320:
            return QUALITY_POINTS[("mp3", 320)]
        return 0  # below 320 = should have been rejected pre-score
    # AAC, WAV, OGG and friends aren't in the spec's quality table — score 0.
    return 0


def is_rejected_quality(codec: Optional[str], bitrate: Optional[int]) -> bool:
    """True if this candidate must be rejected before scoring per
    DOMAIN_RULES.md ("Rejected outright: 128 kbps, 192 kbps"). FLAC is never
    rejected on bitrate (FLAC has no bitrate in this lookup). Unknown codecs
    pass through (the worker will score them as 0 and downstream gap/min
    thresholds will sort them out).
    """
    if bitrate is None:
        return False
    if codec is not None and codec.lower() == "flac":
        return False
    return bitrate in REJECTED_BITRATES


def is_rejected_identity(track_artist: str, candidate_filename: str) -> bool:
    """True if the candidate filename doesn't plausibly belong to this track.

    Delegates to `identity_match()`. Returning True triggers a pre-score
    reject with reason="rejected_identity", same pathway as rejected_bitrate.
    """
    return not identity_match(track_artist, candidate_filename)


# --- uploader trust -----------------------------------------------------------

def clamp_uploader_trust(trust_score: Optional[float]) -> int:
    """Clamp the (possibly negative or huge) `uploader_reputation.trust_score`
    into the additive [0, TRUST_CAP] integer bonus."""
    if trust_score is None:
        return 0
    if trust_score <= 0:
        return 0
    if trust_score >= TRUST_CAP:
        return TRUST_CAP
    return int(trust_score)


# --- penalties ----------------------------------------------------------------

def detect_filename_mix_type(filename: str) -> MixType:
    """Detect the candidate filename's declared mix-type. Reuses Chain 5's
    `detect_mix_type` so Spotify titles and slskd filenames classify the same
    way — single regex set, single source of truth."""
    return detect_mix_type(filename)


def penalty_radio(detected_mix_type: MixType, *, requested_mix_type: MixType) -> int:
    """Apply the Radio Edit penalty when the candidate is Radio AND the
    requested track is NOT Radio. (If the user is intentionally hunting a
    Radio Edit — rare for EDM but possible — don't double-penalize.)

    Note: the Radio penalty *also* stacks on top of the 20-point mix-priority
    floor for Radio, so a Radio candidate for a non-Radio track nets
    20 + (-50) = -30 from mix+penalty alone. That's the intended behaviour
    per DOMAIN_RULES.md (Radio is the absolute worst fallback).
    """
    if detected_mix_type != MixType.RADIO:
        return 0
    if requested_mix_type == MixType.RADIO:
        return 0  # explicitly asked for it; no double penalty
    return PENALTY_RADIO


def penalty_live(filename: str) -> int:
    """Apply the Live-version penalty when the filename signals a live cut.
    The regex is conservative — it requires a delimiter before `live` and a
    qualifier (Version/Edit/at/in/from/closing-paren) after, so it doesn't
    fire on tracks merely *named* "Live"."""
    if _LIVE_PATTERN.search(filename):
        return PENALTY_LIVE
    return 0


def extract_remix_artist(text: str) -> Optional[str]:
    """Return the remix artist name from a title/filename if it has a
    "(<Artist> Remix)" annotation, else None. The match is case-insensitive
    and tolerates `Rmx`/`Mix` as remix synonyms (slskd filenames are sloppy)."""
    match = _REMIX_ARTIST_PATTERN.search(text)
    if not match:
        return None
    artist = match.group(1).strip()
    return artist or None


def penalty_wrong_remix(track_title: str, candidate_filename: str) -> int:
    """Apply the Wrong-Remix penalty when the track is a remix and the
    candidate either points at a different remixer OR doesn't claim to be a
    remix at all.

    Logic:
      - If the track title has no remix tag → no penalty (not a remix track).
      - If the track has a remix tag and the candidate has no remix tag → -30
        (candidate is the wrong version entirely).
      - If both have remix tags but the artist strings differ (case-insensitive,
        whitespace-collapsed) → -30.
      - Otherwise → 0.

    Multi-artist remixers ("Eric Prydz & Carl Cox Remix") compare as the full
    captured string; a partial-match heuristic could be more forgiving but
    risks false negatives (silently accepting the wrong remix is worse than
    a false-positive penalty that costs a tiny gap).
    """
    track_remixer = extract_remix_artist(track_title)
    if track_remixer is None:
        return 0
    candidate_remixer = extract_remix_artist(candidate_filename)
    if candidate_remixer is None:
        return PENALTY_WRONG_REMIX
    if _normalize_remixer(track_remixer) != _normalize_remixer(candidate_remixer):
        return PENALTY_WRONG_REMIX
    return 0


def _normalize_remixer(name: str) -> str:
    """Lowercase + collapse whitespace for remixer-string equality."""
    return " ".join(name.lower().split())


__all__ = [
    "clamp_uploader_trust",
    "detect_filename_mix_type",
    "extract_remix_artist",
    "is_rejected_identity",
    "is_rejected_quality",
    "mix_priority_points",
    "penalty_live",
    "penalty_radio",
    "penalty_wrong_remix",
    "quality_points",
]
