import pytest

from shared.library.camelot import to_camelot


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("8A", "8A"), ("08a", "8A"), (" 12B ", "12B"), ("1A", "1A"),
        ("1m", "8A"), ("1d", "8B"), ("6m", "1A"), ("12d", "7B"),
        ("Am", "8A"), ("A minor", "8A"), ("Amin", "8A"), ("A", "11B"),
        ("C", "8B"), ("Cmaj", "8B"), ("C major", "8B"),
        ("C#m", "12A"), ("Dbm", "12A"), ("F#", "2B"), ("Gb major", "2B"),
        ("Bbm", "3A"), ("Bb", "6B"), ("Bm", "10A"), ("B", "1B"),
        ("Abm", "1A"), ("G#m", "1A"), ("Ebm", "2A"), ("Eb", "5B"), ("Em", "9A"),
    ],
)
def test_known_spellings(raw, expected):
    assert to_camelot(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "  ", "13A", "0B", "H", "unknown", "X#m", "8C"])
def test_unknown_returns_none(raw):
    assert to_camelot(raw) is None


def test_deterministic():
    assert [to_camelot("F#m") for _ in range(3)] == ["11A"] * 3
