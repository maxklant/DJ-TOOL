"""Deterministic alias generation: 3-5 alternate `<artist> <title>` spellings.

The search-worker (Chain 6) iterates these when the canonical query yields
nothing — every alias is meant to be a complete query string, ready to combine
with the search-expansion suffixes ("FLAC", "320", etc.) defined in
DOMAIN_RULES.md.

Variants generated (in order, then deduplicated preserving order):

    1. canonical                 -- normalize_query(artist, title)
    2. canonical without mix     -- normalize_query(artist, title with mix words stripped)
    3. reverse / filename style  -- "<title-no-mix> <artist>"
    4. title-only                -- "<title>" with no artist

`UNKNOWN` mix tracks (no annotation) collapse #1 and #2, so the final list is
typically 3 unique entries; tracks with a recognized mix produce 4. The 5-item
upper bound is kept by the spec wording — there's no current variant that
reaches it, but a future revision can add one without breaking callers.
"""

from __future__ import annotations

import re

from shared.normalization.rules import normalize_query, _normalize_artist, _normalize_title
from shared.queue.events import MixType


# Mix-type words / phrases removed from the title for the "without mix" alias.
# Order is broad-first so "extended mix" is consumed by `\bextended\b`'s
# overlap with the longer phrase rather than leaving "mix" dangling. The post-
# substitution title runs through normalize_query, which collapses whitespace,
# so a few stray spaces here are harmless.
_MIX_WORDS_RE = re.compile(
    r"\b(?:"
    r"extended\s+(?:mix|edit|version)|extended|"
    r"original\s+(?:mix|version)|"
    r"club\s+mix|"
    r"radio\s+(?:edit|mix|version)|"
    r"dj[\s\-]+tool|"
    r"intro[\s/\-]+outro\s+edit|"
    r"intro\s+edit|outro\s+edit|"
    r"edit"
    r")\b",
    re.IGNORECASE,
)


def _strip_mix_words(title: str) -> str:
    return _MIX_WORDS_RE.sub(" ", title)


def _dedupe_preserve_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for v in values:
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def generate_aliases(artist: str, title: str, mix_type: MixType) -> list[str]:
    """Return 3-5 deterministic, deduplicated query variants for the track."""
    canonical = normalize_query(artist, title)

    title_no_mix = _strip_mix_words(title)
    without_mix = normalize_query(artist, title_no_mix)

    norm_artist = _normalize_artist(artist)
    norm_title_no_mix = _normalize_title(title_no_mix)
    reverse = f"{norm_title_no_mix} {norm_artist}".strip()
    reverse = " ".join(reverse.split())  # collapse whitespace

    title_only = norm_title_no_mix

    # mix_type is currently informational — held in signature so a future
    # revision can branch on it (e.g., synonym substitution per category)
    # without changing call sites.
    _ = mix_type

    return _dedupe_preserve_order([canonical, without_mix, reverse, title_only])
