"""Deterministic alias generation: alternate `<artist> <title>` spellings.

The search-worker (Chain 6) iterates these when the canonical query yields
nothing — every alias is meant to be a complete query string, ready to combine
with the search-expansion suffixes defined in DOMAIN_RULES.md.

Variants generated (in order, then deduplicated preserving order):

    1. canonical                 -- normalize_query(artist, title)
    2. canonical without mix     -- normalize_query(artist, title with mix words stripped)
    3. reverse / filename style  -- "<title-no-mix> <artist>"
    4. title-only                -- "<title>" with no artist
    5. lead/remixer + title      -- "<lead-or-remixer> <core-title>"
       (2026-06-07 addition; targets the multi-artist + remix-tag failures
       where the canonical query bundles too many tokens for Soulseek's
       full-text match to find anything. For "Grooveyard, Firebeatz - Mary
       Go Wild (Firebeatz Remix)" this emits "firebeatz mary go wild" —
       remix-targeted, won't collide with the original Grooveyard track.)
    6. title + remixer           -- "<core-title> <remixer>" (only when a
       remixer is detected) -- matches Soulseek filenames that put the
       title first and the remixer in parens at the end.

The 6-item upper bound is reached on remix tracks; non-remix tracks
typically produce 4-5 unique entries after dedup.
"""

from __future__ import annotations

import re
from typing import Optional

from shared.normalization.rules import (
    _normalize_artist,
    _normalize_title,
    normalize_query,
)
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


# Mix-type words inside parens that are NOT remixers — these stay as
# annotations but don't carry artist info. If a parenthesized group contains
# only these words, we treat it as a mix annotation; otherwise it likely
# carries a remixer credit ("(Firebeatz Remix)", "(HNTR Rework)").
_NON_REMIXER_PAREN_TOKENS: tuple[str, ...] = (
    "original", "extended", "radio", "club", "vocal", "instrumental",
    "dub", "mix", "edit", "version", "intro", "outro",
)

# Match parens containing remixer credit and capture the remixer name.
# Pattern: `(<words> Remix|Rework|Rerub|Edit|VIP|Bootleg|Refix|Flip)`
# Captures the WORDS BEFORE the type-keyword as the remixer.
_REMIXER_PAREN_RE = re.compile(
    r"[\(\[]([^()\[\]]+?)\s+(?:Remix|Rework|Rerub|Bootleg|Refix|Flip|VIP|Edit)\b[^()\[\]]*[\)\]]",
    re.IGNORECASE,
)


def _looks_like_pure_mix_annotation(content: str) -> bool:
    """True if every word in `content` is one of the non-remixer tokens — no
    artist names lurking. e.g. "Original Mix", "Extended Vocal Mix"."""
    words = re.findall(r"\w+", content.lower())
    return bool(words) and all(w in _NON_REMIXER_PAREN_TOKENS for w in words)


def _extract_remixer(title: str) -> Optional[str]:
    """Return the remixer name from a title like "X (Y Remix)" or None.

    Skips parens that are pure mix annotations ("Original Mix", "Extended").
    Returns the normalized form of the remixer (lowercased, punctuation
    stripped) so it can plug straight into a query.
    """
    for match in _REMIXER_PAREN_RE.finditer(title):
        content_inside = match.group(0).strip("()[]")
        if _looks_like_pure_mix_annotation(content_inside):
            continue
        remixer_raw = match.group(1).strip()
        normalized = _normalize_artist(remixer_raw)
        if normalized:
            return normalized
    return None


def _strip_remixer_parens(title: str) -> str:
    """Remove all `(X Remix)` style annotations so the core title remains.

    Used to build the remixer-keyed alias `<remixer> <core-title>` without
    duplicating the remixer token (which would happen if we left the paren
    in and combined with the captured remixer name).
    """
    return _REMIXER_PAREN_RE.sub(" ", title)


def _first_artist(artist: str) -> str:
    """Return only the first artist (preserving Spotify's order) — not the
    alphabetical sort that `_normalize_artist` applies.

    Spotify's artist array is ordered: the lead/credited artist comes first.
    Soulseek uploaders almost always name files after the lead, not after a
    featured / co-credited artist. Using only the first artist drops false
    tokens that prevent the slskd full-text match from firing at all.
    """
    parts = re.split(r"\s*(?:&|,)\s*|\s+(?:vs\.?|x|and)\s+", artist, flags=re.IGNORECASE)
    if not parts:
        return ""
    return _normalize_artist(parts[0])


def _dedupe_preserve_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for v in values:
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def generate_aliases(artist: str, title: str, mix_type: MixType) -> list[str]:
    """Return 4-6 deterministic, deduplicated query variants for the track.

    Slot 5 is the lead-artist (or remixer) + core-title variant — the
    high-precision Soulseek-friendly form added 2026-06-07. Slot 6 is
    title-then-remixer, only emitted when a remixer is detected.
    """
    canonical = normalize_query(artist, title)

    title_no_mix = _strip_mix_words(title)
    without_mix = normalize_query(artist, title_no_mix)

    norm_artist = _normalize_artist(artist)
    norm_title_no_mix = _normalize_title(title_no_mix)
    reverse = f"{norm_title_no_mix} {norm_artist}".strip()
    reverse = " ".join(reverse.split())

    title_only = norm_title_no_mix

    # New slot 5: lead-or-remixer + core-title. For a remix track this is
    # the REMIXER (the artist whose mix it actually is on Soulseek) plus the
    # title WITH the "(X Remix)" annotation stripped — otherwise the remixer
    # token appears twice ("firebeatz mary go wild firebeatz remix"). For
    # non-remix tracks it's the first artist from Spotify's array plus the
    # normal without-mix title.
    remixer = _extract_remixer(title)
    if remixer:
        core_title = _normalize_title(_strip_remixer_parens(title_no_mix))
        lead_or_remixer_title = f"{remixer} {core_title}".strip()
    else:
        lead = _first_artist(artist)
        lead_or_remixer_title = f"{lead} {norm_title_no_mix}".strip() if lead else ""
    lead_or_remixer_title = " ".join(lead_or_remixer_title.split())

    # Slot 6 (remix-only): title-then-remixer, mirroring Soulseek's common
    # "Track Name (Remixer Remix).flac" filename convention. Uses the same
    # remixer-stripped core title so the remixer name isn't duplicated.
    title_then_remixer = ""
    if remixer:
        core_title = _normalize_title(_strip_remixer_parens(title_no_mix))
        title_then_remixer = f"{core_title} {remixer}".strip()
        title_then_remixer = " ".join(title_then_remixer.split())

    # mix_type is currently informational — held in signature so a future
    # revision can branch on it (e.g., synonym substitution per category)
    # without changing call sites.
    _ = mix_type

    return _dedupe_preserve_order([
        canonical,
        without_mix,
        reverse,
        title_only,
        lead_or_remixer_title,
        title_then_remixer,
    ])
