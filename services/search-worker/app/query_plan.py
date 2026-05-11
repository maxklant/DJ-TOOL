"""Deterministic query plan for the search-worker.

DOMAIN_RULES.md "Search expansion" prescribes five queries per track in fixed
order:

    1. <Artist> <Track> Extended Mix FLAC
    2. <Artist> <Track> Club Mix
    3. <Artist> <Track> Original Mix
    4. <Artist> <Track> FLAC
    5. <Artist> <Track> 320

Where `<Artist> <Track>` is the song's base form — the artist and title
*without* the mix annotation, since the suffix supplies it. The
normalization-worker (Chain 5) already exposes this as the second entry in
`event.aliases` for tracks with a detected mix; for UNKNOWN-mix tracks the
canonical and without-mix forms collapse and it's the first entry.

The plan is computed from the `TrackNormalized` event alone — no DB or
network. Same input → same five queries, every time.
"""

from __future__ import annotations

from typing import Sequence

from shared.queue.events import MixType, TrackNormalized


# Fixed suffix order per DOMAIN_RULES.md. The base form ("<Artist> <Track>")
# is appended before each suffix to produce a full query string.
_SUFFIXES: tuple[str, ...] = (
    "Extended Mix FLAC",
    "Club Mix",
    "Original Mix",
    "FLAC",
    "320",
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


def build_queries(event: TrackNormalized) -> list[str]:
    """Return the five DOMAIN_RULES.md search queries for this track, in order."""
    base = base_query_from_event(event).strip()
    if not base:
        return []
    return [f"{base} {suffix}" for suffix in _SUFFIXES]


def query_count() -> int:
    """Expose the canonical count for tests/metrics."""
    return len(_SUFFIXES)


__all__ = [
    "base_query_from_event",
    "build_queries",
    "query_count",
]
