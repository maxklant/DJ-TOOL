"""Deterministic title + artist normalization (DOMAIN_RULES.md > Normalization).

Algorithm (in this order):

Title:
    1. Walk parens/brackets. Drop entire group when content starts with a
       marker (feat/ft/featuring/with/deluxe/remaster*/anniversary/expanded
       edition). Otherwise unwrap — keep the inner words.
    2. Drop inline `feat./ft./featuring X` runs that are not in brackets.
       Stops at the next bracket or " - " separator so it does not eat a
       trailing mix-type tag.
    3. Replace structural punctuation (dash, em/en-dash, slash, colon, pipe,
       ampersand) with a single space.
    4. Drop other punctuation (commas, parens, brackets, quotes, apostrophes,
       exclamation, question, period).
    5. Lowercase + collapse whitespace.

Artist:
    1. Drop trailing `feat./ft./featuring/with X` (with — only here, since the
       artist field never legitimately contains the English word "with").
    2. Split on artist separators: `&`, `,`, ` x `, ` vs `, ` vs. `, ` and `.
    3. Strip punctuation per part, lowercase, drop empties.
    4. Sort alphabetically — collapses "A & B" with "B & A".
    5. Join on single space.

Combine: `<artist> <title>`, then collapse whitespace one more time so that
an empty artist or title still yields a clean string.

Same input → same output, every time. See `tests/test_determinism.py`.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------- title

# Parens/brackets whose content matches one of these patterns are dropped
# entirely (instead of being unwrapped).
_BRACKET_DROP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^feat\.?\b", re.IGNORECASE),
    re.compile(r"^ft\.?\b", re.IGNORECASE),
    re.compile(r"^featuring\b", re.IGNORECASE),
    re.compile(r"^with\b", re.IGNORECASE),
    re.compile(r"^deluxe\b", re.IGNORECASE),
    re.compile(r"^\d{0,4}\s*remaster", re.IGNORECASE),  # Remaster, Remastered, 2020 Remaster
    re.compile(r"^anniversary\b", re.IGNORECASE),
    re.compile(r"^expanded\s+edition\b", re.IGNORECASE),
)

# `feat./ft./featuring X` outside brackets. Stops at the next bracket, the
# next " - " (which usually introduces a mix-type tag), or end of string.
# `with` is intentionally NOT included here — it is a common English word in
# titles ("Dancing with Myself").
_INLINE_FEAT_RE = re.compile(
    r"\s+(?:feat|ft|featuring)\.?\s+.*?(?=\s*[\(\[]|\s+[-–—]\s+|$)",
    re.IGNORECASE,
)

# Replaced with a single space.
_SEPARATOR_CHARS = r"\-–—:/\\|&"
_SEPARATOR_RE = re.compile(f"[{_SEPARATOR_CHARS}]")

# Dropped without replacement.
_DROP_PUNCT_RE = re.compile(r"[\,\(\)\[\]\{\}\"'!?\.]")

_WHITESPACE_RE = re.compile(r"\s+")


def _drop_marker_brackets(s: str) -> str:
    """Walk parens/brackets; drop drop-listed groups, unwrap others.

    Single linear pass — no recursion needed because EDM titles never nest.
    Unmatched openers are left in place and cleaned up later by the
    punctuation step.
    """
    result: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == "(" or c == "[":
            close = ")" if c == "(" else "]"
            j = s.find(close, i + 1)
            if j == -1:
                result.append(c)
                i += 1
                continue
            content = s[i + 1 : j].strip()
            if any(p.search(content) for p in _BRACKET_DROP_PATTERNS):
                # drop the whole "(...)" or "[...]"
                result.append(" ")
            else:
                # unwrap: keep the inner words, surrounded by spaces so they
                # don't fuse with adjacent text after punctuation removal.
                result.append(" ")
                result.append(content)
                result.append(" ")
            i = j + 1
        else:
            result.append(c)
            i += 1
    return "".join(result)


def _normalize_title(title: str) -> str:
    # Inline `feat. X` runs first while brackets are still present — the
    # lookahead in _INLINE_FEAT_RE relies on the trailing `(` or `[` to know
    # where the feature credit ends. Once the brackets are unwrapped the
    # lookahead would skip past everything and eat the mix-type tag too.
    s = _INLINE_FEAT_RE.sub(" ", title)
    s = _drop_marker_brackets(s)
    s = _SEPARATOR_RE.sub(" ", s)
    s = _DROP_PUNCT_RE.sub("", s)
    return _WHITESPACE_RE.sub(" ", s).strip().lower()


# --------------------------------------------------------------------- artist

# Trailing `feat./ft./featuring/with X` in the artist field (eats to end).
_ARTIST_FEAT_RE = re.compile(
    r"\s+(?:feat|ft|featuring|with)\.?\s+.*$",
    re.IGNORECASE,
)

# Artist separators. Two alternates:
#   - `&` or `,` with arbitrary surrounding whitespace.
#   - `vs`, `vs.`, `x`, `and` between whitespace-bounded words.
_ARTIST_SEP_RE = re.compile(
    r"\s*(?:&|,)\s*|\s+(?:vs\.?|x|and)\s+",
    re.IGNORECASE,
)


def _normalize_artist(artist: str) -> str:
    without_feat = _ARTIST_FEAT_RE.sub("", artist).strip()
    parts = _ARTIST_SEP_RE.split(without_feat)
    cleaned: list[str] = []
    for p in parts:
        # Punctuation cleanup matches the title rules so "A.B." -> "ab",
        # "Guns N' Roses" -> "guns n roses", etc.
        p = _SEPARATOR_RE.sub(" ", p)
        p = _DROP_PUNCT_RE.sub("", p)
        p = _WHITESPACE_RE.sub(" ", p).strip().lower()
        if p:
            cleaned.append(p)
    cleaned.sort()
    return " ".join(cleaned)


# --------------------------------------------------------------------- public

def normalize_query(artist: str, title: str) -> str:
    """Canonical `<artist> <title>` query string. Deterministic, idempotent."""
    norm_artist = _normalize_artist(artist)
    norm_title = _normalize_title(title)
    combined = f"{norm_artist} {norm_title}".strip()
    return _WHITESPACE_RE.sub(" ", combined)
