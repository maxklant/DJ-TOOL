"""Deterministic query plan for the search-worker.

DOMAIN_RULES.md "Search expansion" prescribes five queries per track in fixed
order, against the "<Artist> <Track>" base form (without mix annotation):

    1. <base> Extended Mix FLAC
    2. <base> Club Mix
    3. <base> Original Mix
    4. <base> FLAC
    5. <base> 320

Bonus expansion (added 2026-06): the normalization-worker also emits
`reverse` ("Title Artist", filename-style) and `title_only` ("Title") aliases
that were unused. Real Soulseek filenames often omit the artist or list it
last; querying the reverse and title-only forms recovers tracks that the
strict <Artist> <Track> queries miss. Each bonus base runs only the two
most-valuable suffixes (Extended Mix and FLAC) to keep total per-track
latency proportional.

The plan is computed from the `TrackNormalized` event alone — no DB or
network. Same input → same query list, every time.
"""

from __future__ import annotations

from typing import Sequence

from shared.queue.events import MixType, TrackNormalized


# DOMAIN_RULES.md primary suffix set — appended to the without-mix base form.
_PRIMARY_SUFFIXES: tuple[str, ...] = (
    "Extended Mix FLAC",
    "Club Mix",
    "Original Mix",
    "FLAC",
    "320",
)

# Bonus suffix set — applied to the reverse + title-only bases. Trimmed to
# the two most-valuable queries to cap added latency. Extended Mix first
# because that's the DJ-tool target; FLAC second to catch lossless without
# an explicit Extended tag in the filename.
_BONUS_SUFFIXES: tuple[str, ...] = (
    "Extended Mix",
    "FLAC",
)


def base_query_from_event(event: TrackNormalized) -> str:
    """Pick the without-mix base form from the normalization-worker's aliases.

    The alias list (Chain 5) emits in fixed order: `[canonical, without_mix,
    reverse, title_only]`, then deduplicates preserving order. So:

        - If `mix_type == UNKNOWN`: canonical == without_mix, dedup collapses
          them, and `aliases[0]` is the without-mix form.
        - Otherwise: `aliases[0]` is canonical-with-mix and `aliases[1]` is
          without-mix.

    Falls back to whichever alias is available if the list is shorter than
    expected (defensive — the chain-5 contract guarantees ≥3 entries).
    """
    aliases = event.aliases
    if not aliases:
        return event.normalized_query
    if event.mix_type is MixType.UNKNOWN:
        return aliases[0]
    if len(aliases) >= 2:
        return aliases[1]
    return aliases[0]


def _bonus_bases_from_event(event: TrackNormalized) -> list[str]:
    """Return the `reverse` and `title_only` bases for bonus queries, if any.

    Index mapping into `event.aliases` (Chain 5 contract):
        UNKNOWN-mix: [without_mix, reverse, title_only]                (3 entries)
        known mix:   [canonical, without_mix, reverse, title_only]     (4 entries)
    Anything shorter falls back to an empty list — no bonus expansion.
    """
    aliases = event.aliases
    if event.mix_type is MixType.UNKNOWN:
        return [a.strip() for a in aliases[1:3] if a and a.strip()]
    return [a.strip() for a in aliases[2:4] if a and a.strip()]


def build_queries(event: TrackNormalized) -> list[str]:
    """Return search queries for this track.

    First 5 entries are the DOMAIN_RULES.md primary set against the
    without-mix base (the frozen contract). Additional entries are bonus
    expansion across the `reverse` and `title_only` aliases — at most 4
    extra queries, deduped against the primary list. Total: 5-9 queries.
    """
    primary = base_query_from_event(event).strip()
    if not primary:
        return []

    queries: list[str] = [f"{primary} {suffix}" for suffix in _PRIMARY_SUFFIXES]
    seen: set[str] = set(queries)

    for bonus in _bonus_bases_from_event(event):
        for suffix in _BONUS_SUFFIXES:
            q = f"{bonus} {suffix}".strip()
            if q and q not in seen:
                seen.add(q)
                queries.append(q)
    return queries


def query_count() -> int:
    """Expose the canonical primary count for tests/metrics. Bonus queries
    are variable per-track (0-4 extra), so this remains the contract floor."""
    return len(_PRIMARY_SUFFIXES)


__all__ = [
    "base_query_from_event",
    "build_queries",
    "query_count",
]
