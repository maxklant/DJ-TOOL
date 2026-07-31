"""Unit tests for the deterministic query plan.

Per DOMAIN_RULES.md rev 2 + 2026-06-07 multi-alias expansion + 2026-07-21 tweaks:
  - First alias gets full suffix expansion (bare + FLAC + Extended + Extended Mix)
  - Every other alias is fired bare-only, EXCEPT the last multi-word alias that
    differs from the primary — it also gets FLAC + Extended + Extended Mix
    (secondary expansion)
  - Diacritics stripped from all queries
  - Duplicates collapsed preserving order
"""
from __future__ import annotations

from app.query_plan import (
    base_query_from_event,
    build_queries,
    query_count,
    strip_diacritics,
)
from shared.queue.events import MixType
from tests.conftest import make_track_normalized


def test_query_count_ceiling():
    """4 suffixes on primary + up to 5 bare aliases + 3 secondary suffixes = 12 max."""
    assert query_count() == 12


def test_primary_alias_gets_full_suffix_expansion():
    """The first alias is fired bare + FLAC + Extended + Extended Mix."""
    event = make_track_normalized(
        mix_type=MixType.UNKNOWN,
        normalized_query="deadmau5 strobe",
        aliases=["deadmau5 strobe"],
    )
    queries = build_queries(event)
    assert "deadmau5 strobe" in queries
    assert "deadmau5 strobe FLAC" in queries
    assert "deadmau5 strobe Extended" in queries
    assert "deadmau5 strobe Extended Mix" in queries


def test_secondary_aliases_fire_bare_only_except_lead_artist():
    """The reverse/title-only aliases fire bare-only.
    The LAST qualifying multi-word alias (lead-artist form) also gets
    FLAC + Extended secondary expansion."""
    event = make_track_normalized(
        mix_type=MixType.UNKNOWN,
        normalized_query="dom dolla nelly furtado eat your man",
        aliases=[
            "dom dolla nelly furtado eat your man",
            "eat your man dom dolla nelly furtado",
            "eat your man",
            "dom dolla eat your man",
        ],
    )
    queries = build_queries(event)
    assert queries.count("eat your man dom dolla nelly furtado") == 1
    assert queries.count("eat your man") == 1
    assert queries.count("dom dolla eat your man") == 1
    # title-only single-word alias does NOT get secondary expansion
    assert "eat your man FLAC" not in queries
    # lead-artist alias ("dom dolla eat your man") DOES get secondary expansion
    assert "dom dolla eat your man FLAC" in queries
    assert "dom dolla eat your man Extended" in queries
    assert "dom dolla eat your man Extended Mix" in queries


def test_remix_query_for_grooveyard_mary_go_wild():
    """The Mary Go Wild case: aliases include the remixer-keyed variant."""
    event = make_track_normalized(
        mix_type=MixType.UNKNOWN,
        normalized_query="firebeatz grooveyard mary go wild firebeatz remix",
        aliases=[
            "firebeatz grooveyard mary go wild firebeatz remix",
            "mary go wild firebeatz remix firebeatz grooveyard",
            "mary go wild firebeatz remix",
            "firebeatz mary go wild",
            "mary go wild firebeatz",
        ],
    )
    queries = build_queries(event)
    assert "firebeatz grooveyard mary go wild firebeatz remix" in queries
    assert "firebeatz grooveyard mary go wild firebeatz remix FLAC" in queries
    assert "firebeatz mary go wild" in queries
    assert "mary go wild firebeatz" in queries


def test_base_query_helper_returns_primary_alias():
    event = make_track_normalized(
        mix_type=MixType.EXTENDED,
        aliases=[
            "deadmau5 strobe extended mix",
            "deadmau5 strobe",
            "strobe deadmau5",
            "strobe",
        ],
    )
    assert base_query_from_event(event) == "deadmau5 strobe"


def test_unknown_mix_uses_first_alias_as_primary():
    event = make_track_normalized(
        mix_type=MixType.UNKNOWN,
        normalized_query="daft punk one more time",
        aliases=[
            "daft punk one more time",
            "one more time daft punk",
            "one more time",
        ],
    )
    assert base_query_from_event(event) == "daft punk one more time"
    queries = build_queries(event)
    assert queries[0] == "daft punk one more time"
    assert "daft punk one more time FLAC" in queries
    assert "one more time" in queries


def test_build_queries_is_deterministic():
    event = make_track_normalized()
    a = build_queries(event)
    b = build_queries(event)
    c = build_queries(event)
    assert a == b == c


def test_build_queries_falls_back_to_normalized_query_when_aliases_empty():
    event = make_track_normalized(
        normalized_query="solo artist track",
        mix_type=MixType.UNKNOWN,
        aliases=[],
    )
    queries = build_queries(event)
    assert "solo artist track" in queries
    assert "solo artist track FLAC" in queries
    assert "solo artist track Extended" in queries
    assert "solo artist track Extended Mix" in queries
    # No secondary expansion when there are no aliases (primary path only).
    assert queries.count("solo artist track FLAC") == 1


def test_build_queries_strips_whitespace():
    event = make_track_normalized(
        normalized_query="spaced query",
        mix_type=MixType.UNKNOWN,
        aliases=["  spaced query  "],
    )
    queries = build_queries(event)
    assert queries[0] == "spaced query"
    assert not any(q.startswith(" ") or q.endswith(" ") for q in queries)


def test_duplicates_collapsed_preserving_order():
    event = make_track_normalized(
        mix_type=MixType.UNKNOWN,
        normalized_query="alpha",
        aliases=["alpha", "alpha", "alpha"],
    )
    queries = build_queries(event)
    # 4 primary suffixes; all aliases collapse to the same base so no
    # secondary expansion fires (base == primary).
    assert queries == ["alpha", "alpha FLAC", "alpha Extended", "alpha Extended Mix"]
    assert len(queries) == len(set(queries))


def test_bare_baseline_is_first():
    event = make_track_normalized()
    queries = build_queries(event)
    assert " FLAC" not in queries[0]
    assert " Extended" not in queries[0]


# --- diacritics ---------------------------------------------------------------

def test_strip_diacritics_removes_combining_marks():
    assert strip_diacritics("Malóne") == "Malone"
    assert strip_diacritics("Tiësto") == "Tiesto"
    assert strip_diacritics("Beyoncé") == "Beyonce"
    assert strip_diacritics("Sigur Rós") == "Sigur Ros"


def test_strip_diacritics_is_idempotent_on_ascii():
    assert strip_diacritics("ayybo certified") == "ayybo certified"
    assert strip_diacritics("") == ""


def test_strip_diacritics_preserves_other_unicode():
    assert strip_diacritics("初音ミク") == "初音ミク"


def test_build_queries_strips_diacritics_from_all_emitted_queries():
    event = make_track_normalized(
        mix_type=MixType.UNKNOWN,
        normalized_query="funky green dogs malóne morez fired up",
        aliases=[
            "funky green dogs malóne morez fired up",
            "fired up funky green dogs malóne morez",
            "fired up",
        ],
    )
    queries = build_queries(event)
    assert queries[0] == "funky green dogs malone morez fired up"
    assert all("ó" not in q for q in queries)
