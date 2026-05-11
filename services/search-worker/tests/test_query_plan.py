"""Unit tests for the deterministic query plan.

The plan is purely a function of the `TrackNormalized` event. No DB, no
network. We verify:
  - Exactly 5 queries per call (matches DOMAIN_RULES.md Search Expansion).
  - Suffix order: Extended Mix FLAC, Club Mix, Original Mix, FLAC, 320.
  - The base form is "without mix" — derived from `aliases[1]` for known mix
    types and `aliases[0]` for UNKNOWN (where canonical and without-mix
    collapse via dedup in the normalization-worker).
  - Determinism: same event → same query list, every call.
"""
from __future__ import annotations

from app.query_plan import base_query_from_event, build_queries, query_count
from shared.queue.events import MixType
from tests.conftest import make_track_normalized


def test_query_count_is_five():
    assert query_count() == 5


def test_build_queries_returns_five_in_fixed_order():
    event = make_track_normalized()
    queries = build_queries(event)
    assert len(queries) == 5
    # Each query ends with the expected suffix, in order.
    assert queries[0].endswith(" Extended Mix FLAC")
    assert queries[1].endswith(" Club Mix")
    assert queries[2].endswith(" Original Mix")
    assert queries[3].endswith(" FLAC")
    assert queries[4].endswith(" 320")


def test_base_query_uses_without_mix_alias_for_known_mix_type():
    """For a track with a detected mix type, the base form is the second
    alias (canonical-without-mix-words)."""
    event = make_track_normalized(
        mix_type=MixType.EXTENDED,
        aliases=[
            "deadmau5 strobe extended mix",  # canonical (with mix)
            "deadmau5 strobe",                # without mix
            "strobe deadmau5",                # reverse
            "strobe",                         # title-only
        ],
    )
    assert base_query_from_event(event) == "deadmau5 strobe"
    queries = build_queries(event)
    assert queries[0] == "deadmau5 strobe Extended Mix FLAC"
    assert queries[3] == "deadmau5 strobe FLAC"


def test_base_query_uses_first_alias_for_unknown_mix_type():
    """For UNKNOWN-mix tracks, chain 5 collapses canonical == without_mix into
    one entry. The first alias IS the without-mix form."""
    event = make_track_normalized(
        normalized_query="daft punk one more time",
        mix_type=MixType.UNKNOWN,
        aliases=[
            "daft punk one more time",  # canonical == without_mix (collapsed)
            "one more time daft punk",  # reverse
            "one more time",            # title-only
        ],
    )
    assert base_query_from_event(event) == "daft punk one more time"
    queries = build_queries(event)
    assert queries[0] == "daft punk one more time Extended Mix FLAC"


def test_build_queries_is_deterministic():
    """Same event in → same query list. No nondeterminism between calls."""
    event = make_track_normalized()
    a = build_queries(event)
    b = build_queries(event)
    c = build_queries(event)
    assert a == b == c


def test_build_queries_with_empty_aliases_falls_back_to_normalized_query():
    """Defensive: if upstream emits an event with no aliases, the plan still
    yields five queries built from `normalized_query`."""
    event = make_track_normalized(
        normalized_query="solo artist track",
        mix_type=MixType.UNKNOWN,
        aliases=[],
    )
    queries = build_queries(event)
    assert len(queries) == 5
    assert queries[0] == "solo artist track Extended Mix FLAC"


def test_build_queries_strips_base_whitespace():
    """A pathological base with leading/trailing whitespace should still
    produce clean queries (no double spaces, no leading space)."""
    event = make_track_normalized(
        normalized_query="  spaced query  ",
        mix_type=MixType.UNKNOWN,
        aliases=["  spaced query  "],
    )
    queries = build_queries(event)
    assert queries[0] == "spaced query Extended Mix FLAC"
    assert not any(q.startswith(" ") or q.endswith(" ") for q in queries)
