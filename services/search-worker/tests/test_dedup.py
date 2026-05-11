"""Unit tests for `collapse_duplicates`.

Covers:
  - Same (uploader, filename) collapses to one entry.
  - Higher bitrate wins on collapse (mp3 320 vs 192).
  - Richer metadata wins as a tie-breaker when bitrates match.
  - Different filenames from same uploader do NOT collapse.
  - Different uploaders with same filename do NOT collapse.
  - First-seen order is preserved (output index = first occurrence's index).
  - Empty input → empty output.
"""
from __future__ import annotations

from app.dedup import collapse_duplicates
from tests.conftest import make_slskd_file


def test_empty_input_returns_empty():
    assert collapse_duplicates([]) == []


def test_unique_entries_pass_through_unchanged():
    files = [
        make_slskd_file(uploader="alice", filename="a.flac"),
        make_slskd_file(uploader="bob", filename="b.mp3", bitrate=320),
    ]
    out = collapse_duplicates(files)
    assert len(out) == 2
    assert out[0].uploader == "alice"
    assert out[1].uploader == "bob"


def test_same_uploader_same_filename_collapses_to_one():
    f1 = make_slskd_file(uploader="alice", filename="t.flac")
    f2 = make_slskd_file(uploader="alice", filename="t.flac")  # exact dup
    out = collapse_duplicates([f1, f2])
    assert len(out) == 1


def test_higher_bitrate_wins_on_collapse():
    """Two upload reports for the same file, differing only in bitrate.
    Keep the higher-bitrate report."""
    lo = make_slskd_file(uploader="alice", filename="t.mp3", bitrate=192)
    hi = make_slskd_file(uploader="alice", filename="t.mp3", bitrate=320)
    out = collapse_duplicates([lo, hi])
    assert len(out) == 1
    assert out[0].bitrate == 320


def test_higher_bitrate_wins_regardless_of_order():
    hi = make_slskd_file(uploader="alice", filename="t.mp3", bitrate=320)
    lo = make_slskd_file(uploader="alice", filename="t.mp3", bitrate=192)
    out = collapse_duplicates([hi, lo])
    assert len(out) == 1
    assert out[0].bitrate == 320


def test_richer_metadata_wins_on_bitrate_tie():
    """When bitrates match (or both are None), prefer the entry that reports
    more of the optional metadata fields."""
    sparse = make_slskd_file(
        uploader="alice",
        filename="t.flac",
        bitrate=None,
        sample_rate=None,
        bit_depth=None,
        length=None,
    )
    rich = make_slskd_file(
        uploader="alice",
        filename="t.flac",
        bitrate=None,
        sample_rate=44100,
        bit_depth=16,
        length=634,
    )
    out = collapse_duplicates([sparse, rich])
    assert len(out) == 1
    assert out[0].sample_rate == 44100
    assert out[0].bit_depth == 16


def test_different_filenames_same_uploader_do_not_collapse():
    f1 = make_slskd_file(uploader="alice", filename="track1.flac")
    f2 = make_slskd_file(uploader="alice", filename="track2.flac")
    out = collapse_duplicates([f1, f2])
    assert len(out) == 2


def test_same_filename_different_uploaders_do_not_collapse():
    f1 = make_slskd_file(uploader="alice", filename="t.flac")
    f2 = make_slskd_file(uploader="bob", filename="t.flac")
    out = collapse_duplicates([f1, f2])
    assert len(out) == 2


def test_preserves_first_seen_order():
    """Even when later entries upgrade an existing slot's metadata, the
    output list keeps the slot at its first-seen index."""
    a = make_slskd_file(uploader="alice", filename="a.flac")
    b_lo = make_slskd_file(uploader="bob", filename="b.mp3", bitrate=192)
    c = make_slskd_file(uploader="carol", filename="c.flac")
    b_hi = make_slskd_file(uploader="bob", filename="b.mp3", bitrate=320)
    out = collapse_duplicates([a, b_lo, c, b_hi])
    assert len(out) == 3
    # Order is a, b (upgraded), c — not a, c, b.
    assert out[0].uploader == "alice"
    assert out[1].uploader == "bob"
    assert out[1].bitrate == 320  # upgrade applied to the existing slot
    assert out[2].uploader == "carol"


def test_cross_query_overlap_realistic_case():
    """Simulates the common case: query #1 (Extended Mix FLAC) and query #4
    (FLAC) both surface the same FLAC upload from the same peer. The two
    SlskdFile records are identical — we should end up with one row."""
    from_q1 = make_slskd_file(
        uploader="good_uploader",
        filename="Deadmau5 - Strobe (Extended Mix).flac",
        bitrate=None,
        sample_rate=44100,
        bit_depth=16,
    )
    from_q4 = make_slskd_file(
        uploader="good_uploader",
        filename="Deadmau5 - Strobe (Extended Mix).flac",
        bitrate=None,
        sample_rate=44100,
        bit_depth=16,
    )
    out = collapse_duplicates([from_q1, from_q4])
    assert len(out) == 1
