"""Track-identity matching for candidate filename validation.

The Soulseek search is keyword-based and returns broad results. A bare query
for "Coconut" returns files for "Coconut Beach", "Coconut Grove Riddim", etc.
These score identically to the real track and can win the ranking purely by
having "Extended" in the filename and a 320-kbps bitrate.

This module provides `identity_match()`: given the Spotify artist string and
a candidate filename (full path as returned by slskd), return True if at least
one significant artist token appears as a whole word in the path. If no artist
tokens match, the candidate is a false positive from a loose keyword search.

Why artist-only (not title): titles are shorter and more ambiguous ("CAVE",
"Move", "Happiness"). Artist names are more unique and less likely to appear
in unrelated filenames. A single artist-token hit is sufficient because
multi-artist tracks like "ANOTR, Erik Bandt, Leven Kali" may only credit the
lead in a filename.
"""
from __future__ import annotations

import re
import unicodedata

# Words too short or too common to use as discriminating tokens.
# "gry" is listed explicitly: it is a 3-char artist abbreviation that only
# appears alongside more specific tokens (Blasterjaxx, Prezioso). As a
# solo-credited artist it would produce an empty token set, which causes
# identity_match() to return True for all candidates — the safer failure mode
# (miss no tracks) vs. the alternative of falsely rejecting valid files.
_STOP_WORDS: frozenset[str] = frozenset({
    "the", "and", "feat", "ft", "vs", "van", "de", "von", "der",
    "with", "mix", "edit", "dj", "pro", "lab", "all",
    "gry",
})

# Delimiters that separate artist names or words inside a name.
_SPLIT_RE: re.Pattern[str] = re.compile(r"[\s,\-\.\&\(\)\[\]\/\\+_]+")


def _normalize(s: str) -> str:
    """NFD-decompose and drop non-ASCII to match diacritic variants.

    Converts 'Tiësto' → 'Tiesto', 'Obskür' → 'Obskur'. Handles most
    European diacritics. Characters like 'ø' that don't decompose to ASCII
    are dropped, which may occasionally miss a token — the safe failure mode.
    """
    return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode("ascii")


def artist_tokens(track_artist: str) -> set[str]:
    """Return the set of significant lowercase tokens from a Spotify artist string.

    Splits on common delimiters, lowercases, applies ASCII normalization to
    handle diacritics (Tiësto → tiesto), drops tokens shorter than 3 chars
    or in the stop-word list. Returns an empty set for empty input.

    >>> artist_tokens("Blasterjaxx, Prezioso, GRY")
    {'blasterjaxx', 'prezioso'}
    >>> artist_tokens("Fred again.., Skrillex, Four Tet")
    {'fred', 'again', 'skrillex', 'four', 'tet'}
    """
    if not track_artist:
        return set()
    raw = _SPLIT_RE.split(_normalize(track_artist).lower())
    return {
        w for w in raw
        if len(w) >= 3 and w not in _STOP_WORDS
    }


def identity_match(track_artist: str, candidate_filename: str) -> bool:
    """Return True if the candidate filename is plausibly the right track.

    Returns True (passes) when:
    - No artist tokens can be extracted (empty artist — can't discriminate).
    - At least one artist token appears as a word (case-insensitive, treating
      underscores as separators) in the full candidate file path.

    Returns False (reject) when artist tokens exist but none appear in the path.

    Notes:
    - Uses (?<![a-z0-9])...(?![a-z0-9]) instead of \\b to treat underscores
      as word separators (common in Soulseek filenames).
    - Normalizes both sides to ASCII to match diacritic variants (Tiësto →
      tiesto).
    """
    tokens = artist_tokens(track_artist)
    if not tokens:
        return True  # can't discriminate — pass through

    filename_norm = _normalize(candidate_filename).lower()
    for token in tokens:
        if re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", filename_norm):
            return True
    return False
