"""Alias generation: 3-5 deterministic query variants per track.

Aliases feed Chain 6's search-worker as alternate `<artist> <title>` spellings
the search-worker can iterate when the canonical form yields no candidates.
"""

from __future__ import annotations

from shared.normalization import generate_aliases, normalize_query
from shared.queue.events import MixType


def test_aliases_count_in_range_three_to_five() -> None:
    aliases = generate_aliases("Deadmau5", "Strobe (Extended Mix)", MixType.EXTENDED)
    assert 3 <= len(aliases) <= 5


def test_aliases_are_unique() -> None:
    aliases = generate_aliases("Deadmau5", "Strobe (Extended Mix)", MixType.EXTENDED)
    assert len(aliases) == len(set(aliases))


def test_first_alias_is_canonical_query() -> None:
    """Search-worker tries the canonical first; aliases extend it."""
    artist, title = "Deadmau5", "Strobe (Extended Mix)"
    aliases = generate_aliases(artist, title, MixType.EXTENDED)
    assert aliases[0] == normalize_query(artist, title)


def test_aliases_include_form_without_mix_words() -> None:
    """A no-mix-words variant lets search find 'Strobe' when uploaders omit
    the (Extended Mix) suffix."""
    aliases = generate_aliases("Deadmau5", "Strobe (Extended Mix)", MixType.EXTENDED)
    assert "deadmau5 strobe" in aliases


def test_aliases_include_title_only_form() -> None:
    """A title-only variant lets search match filenames that only have the title."""
    aliases = generate_aliases("Deadmau5", "Strobe (Extended Mix)", MixType.EXTENDED)
    assert "strobe" in aliases


def test_aliases_include_reverse_form_title_first() -> None:
    """Filename convention is often '<title> - <artist>' or '<title> <artist>'."""
    aliases = generate_aliases("Deadmau5", "Strobe (Extended Mix)", MixType.EXTENDED)
    # Title-no-mix + artist
    assert "strobe deadmau5" in aliases


def test_aliases_deterministic() -> None:
    """Same input → same output, every time. Same as normalize_query."""
    artist, title = "A & B feat. C", "Hello (Extended Mix)"
    a1 = generate_aliases(artist, title, MixType.EXTENDED)
    a2 = generate_aliases(artist, title, MixType.EXTENDED)
    a3 = generate_aliases(artist, title, MixType.EXTENDED)
    assert a1 == a2 == a3


def test_aliases_simple_track_no_mix_collapse() -> None:
    """When mix_type=UNKNOWN, the no-mix variant collapses into the canonical
    so the dedup keeps the result lean."""
    aliases = generate_aliases("Deadmau5", "Strobe", MixType.UNKNOWN)
    # canonical, reverse, title-only — three deterministic variants.
    assert aliases == ["deadmau5 strobe", "strobe deadmau5", "strobe"]
