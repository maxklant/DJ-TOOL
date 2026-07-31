"""Deterministic query plan for the search-worker.

DOMAIN_RULES.md rev 2 (2026-06-07) "Search expansion": the worker emits a
small set of queries derived from the `TrackNormalized` event's `aliases`
field. The first alias (canonical without mix) gets the full suffix
expansion (bare + FLAC + Extended); every other alias is fired bare-only
because the alias itself already encodes a precision strategy (reverse,
title-only, lead-artist-or-remixer + title, title + remixer).

Rationale for the rev-2 redesign and the 2026-06-07 multi-alias expansion:
    The original suffix set ("Extended Mix FLAC", "Club Mix", ...) returned
    ZERO candidates for ~78% of obscure EDM uploads because Soulseek
    filenames almost never contain those phrases verbatim. The bare
    `<artist> <track>` query recovers 30-200× more files, and the new
    lead-artist (or remixer) alias fixes the multi-artist + remix-tag
    failures where the canonical query bundles too many tokens for
    slskd's full-text match to fire at all.

The plan is computed from the `TrackNormalized` event alone — no DB or
network. Same input → same query list, every time.
"""

from __future__ import annotations

import unicodedata

from shared.queue.events import MixType, TrackNormalized


# Suffixes applied to the FIRST alias (the canonical without-mix base).
# Order matters only for cache-hit warmth; queries fire in parallel.
_PRIMARY_SUFFIXES: tuple[str, ...] = (
    "",             # bare baseline — catches obscure uploads
    "FLAC",         # lossless preference
    "Extended",     # DJ-format preference
    "Extended Mix", # catches uploads that spell it out in full
)

# Suffixes applied to the LAST qualifying secondary alias (the lead-artist
# or title+remixer form). For multi-artist tracks the lead-artist alias
# ("dom dolla eat your man") is often the only query that hits Soulseek
# because the canonical form bundles too many tokens. Without format-hint
# suffixes that alias only fires bare — missing FLAC/Extended Mix files
# that are found when "FLAC" or "Extended" is present in the query.
_SECONDARY_SUFFIXES: tuple[str, ...] = ("FLAC", "Extended", "Extended Mix")


def base_query_from_event(event: TrackNormalized) -> str:
    """Pick the without-mix `<artist> <track>` base form — alias[0] for
    UNKNOWN mix (canonical and without_mix collapse) or alias[1] for known
    mix tracks. Kept for tests/callers that want the primary alias only."""
    aliases = event.aliases
    if not aliases:
        return event.normalized_query
    if event.mix_type is MixType.UNKNOWN:
        return aliases[0]
    if len(aliases) >= 2:
        return aliases[1]
    return aliases[0]


def title_only_base_from_event(event: TrackNormalized) -> str:
    """Pick the title-only alias by content (the shortest entry that is a
    pure title — i.e. doesn't contain any artist tokens). Kept for callers
    that need it specifically; the main `build_queries` iterates all
    aliases and doesn't need this helper."""
    aliases = event.aliases
    idx = 2 if event.mix_type is MixType.UNKNOWN else 3
    if len(aliases) <= idx:
        return ""
    return aliases[idx].strip()


def strip_diacritics(text: str) -> str:
    """Strip combining marks (NFKD decompose → drop combining bytes).

    Soulseek's search index is largely ASCII; queries containing combining
    diacritics (`Malóne`, `Tiësto`, `Beyoncé`) frequently return zero hits
    even when the underlying filename uses the unaccented form.

    Idempotent on already-ASCII strings.
    """
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def build_queries(event: TrackNormalized) -> list[str]:
    """Return the deterministic query list for a track event.

    Layout:
        - First alias (canonical without-mix): full suffix expansion
            <alias>, <alias> FLAC, <alias> Extended, <alias> Extended Mix
        - All subsequent aliases (reverse, title-only, lead-artist-or-remixer
            + title, title + remixer): bare-only, one query each.
        - Last multi-word alias that differs from the primary: also gets
            FLAC + Extended suffixes (secondary expansion).

    Diacritics are stripped from every emitted query (slskd's index is
    ASCII-friendly). Duplicates are collapsed preserving order. Empty
    aliases are skipped. Typical output: 6-12 unique queries.
    """
    aliases = list(event.aliases) if event.aliases else []
    bases: list[str] = []
    for a in aliases:
        cleaned = strip_diacritics(a.strip())
        if cleaned:
            bases.append(cleaned)

    queries: list[str] = []
    seen: set[str] = set()

    def add(q: str) -> None:
        q = q.strip()
        if q and q not in seen:
            seen.add(q)
            queries.append(q)

    if not bases:
        # Defensive fallback: synthesize from raw normalized_query.
        nq = strip_diacritics(event.normalized_query.strip())
        if nq:
            for suffix in _PRIMARY_SUFFIXES:
                add(f"{nq} {suffix}" if suffix else nq)
        return queries

    # Primary base is the WITHOUT-MIX form (via base_query_from_event), NOT
    # bases[0]. For known-mix tracks bases[0] is the canonical form that
    # already includes "Extended Mix"; appending "FLAC" to that yields
    # "<artist> <track> Extended Mix FLAC" — the rev-2 dead-zero query.
    primary = strip_diacritics(base_query_from_event(event).strip())
    if primary:
        for suffix in _PRIMARY_SUFFIXES:
            add(f"{primary} {suffix}" if suffix else primary)

    # Every alias also fires bare. Includes the canonical (with mix words),
    # reverse, title-only, lead-artist-or-remixer + title, title + remixer.
    # add() dedups the primary-bare entry that was already added above.
    for base in bases:
        add(base)

    # Secondary suffix expansion: apply FLAC + Extended to the LAST multi-word
    # alias that differs from the primary. For multi-artist tracks this is the
    # lead-artist form ("dom dolla eat your man"), which is the most precise
    # Soulseek query but previously only fired bare — missing FLAC and Extended
    # Mix files. Title-only aliases (single word) are skipped: "track FLAC"
    # is too broad and generates false positives.
    for base in reversed(bases):
        if base != primary and len(base.split()) >= 2:
            for suffix in _SECONDARY_SUFFIXES:
                add(f"{base} {suffix}")
            break

    return queries


def query_count() -> int:
    """Maximum queries per track. Variable in practice (6-12) because dedup
    may collapse aliases with each other when the artist string is empty
    or matches the title. Tests/metrics use this as the contract ceiling."""
    # 4 suffixes on primary + up to 5 additional bare aliases
    # + 3 secondary suffixes on the last qualifying alias = 12 max.
    return len(_PRIMARY_SUFFIXES) + 5 + len(_SECONDARY_SUFFIXES)


__all__ = [
    "base_query_from_event",
    "build_queries",
    "query_count",
    "strip_diacritics",
    "title_only_base_from_event",
]
