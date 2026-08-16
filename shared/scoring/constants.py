"""Scoring constants — the literal numeric realization of DOMAIN_RULES.md.

Every value here was resolved 2026-05-11 in `open-questions.md` (Balanced
preset). Changing any of these is a behavioral revision; surface it.

Score model:

    total = mix_priority + quality + clamp(trust, 0, TRUST_CAP) + penalties

Penalties are negative integers and stack additively (a Radio Edit that's
ALSO a Live version eats both penalties).
"""
from __future__ import annotations

from typing import Final

from shared.queue.events import MixType

# --- Mix priority table (DOMAIN_RULES.md > Mix priority) ----------------------
#
# Order from the spec: Extended > Original > Club > Edit > DJ Tool > Radio.
# UNKNOWN sits between Edit and DJ Tool — better than DJ-tool (which usually
# only contains stems) but worse than a labelled Edit. Radio is BOTH the
# lowest priority *and* takes the -50 penalty below; the two stack.
MIX_PRIORITY_POINTS: Final[dict[MixType, int]] = {
    MixType.EXTENDED: 100,
    MixType.ORIGINAL: 80,
    MixType.CLUB:     70,
    MixType.EDIT:     50,
    MixType.DJ_TOOL:  40,
    MixType.UNKNOWN:  30,
    MixType.RADIO:    20,
}


# --- Quality table (DOMAIN_RULES.md > Quality priority) -----------------------
#
# Keyed by lowercase codec + bitrate (kbps) pair. FLAC has no bitrate concept
# in the lookup; MP3 lookups require >= 320 kbps (anything below is rejected
# outright via `REJECTED_BITRATES`). Floor raised 2026-06-07 from 256 → 320:
# the user (DJ context) wants strict quality, and 256 has audible compression
# artefacts on a full PA. In practice the search-/scoring-worker had always
# preferred 320 over 256 anyway, so the change rules out an edge case that
# never won — but locks it down for future obscure tracks.
QUALITY_POINTS: Final[dict[tuple[str, int | None], int]] = {
    ("flac", None): 50,
    ("mp3",  320):  30,
}


# Bitrates that are auto-rejected at the scoring stage. DOMAIN_RULES.md:
# "128 kbps, 192 kbps" rejected outright. We also reject anything below 320
# kbps that isn't FLAC. The 256 tier was dropped 2026-06-07 (DJ-grade only).
REJECTED_BITRATES: Final[frozenset[int]] = frozenset({128, 160, 192, 224, 256})


# --- Uploader trust cap -------------------------------------------------------
#
# `uploader_reputation.trust_score` is a REAL with no fixed range. We clamp
# additively into [0, TRUST_CAP]. A brand-new uploader contributes 0 (no
# bonus, no penalty); a maximally-trusted uploader adds TRUST_CAP points.
TRUST_CAP: Final[int] = 30


# --- Penalty deltas (DOMAIN_RULES.md > Mix priority > Penalty rules) ----------
PENALTY_RADIO: Final[int] = -50
PENALTY_LIVE: Final[int] = -40
PENALTY_WRONG_REMIX: Final[int] = -30


# --- Identity rejection -------------------------------------------------------
#
# `identity_match()` returns False when no artist token from the Spotify
# metadata appears in the candidate filename. Such candidates are almost
# certainly false-positive keyword matches from the Soulseek search.
# Pre-rejecting them keeps the wrong track out of the library regardless of
# how good their format/bitrate is.
IDENTITY_REJECT_REASON: Final[str] = "rejected_identity"


# --- Confidence-gap thresholds (DOMAIN_RULES.md > Confidence-gap thresholds) --
#
# Resolved 2026-05-11 (Balanced preset). Decision logic (see scorer.decide):
#
#   top_score < S_REJECT                       → reject (score_below_reject)
#   top_score < S_MIN                          → reject (score_below_min)
#   gap_to_runner_up >= G_AUTO                 → auto
#   else                                       → review (confidence_gap)
G_AUTO: Final[int] = 25
S_MIN: Final[int] = 60
S_REJECT: Final[int] = 30


__all__ = [
    "G_AUTO",
    "IDENTITY_REJECT_REASON",
    "MIX_PRIORITY_POINTS",
    "PENALTY_LIVE",
    "PENALTY_RADIO",
    "PENALTY_WRONG_REMIX",
    "QUALITY_POINTS",
    "REJECTED_BITRATES",
    "S_MIN",
    "S_REJECT",
    "TRUST_CAP",
]
