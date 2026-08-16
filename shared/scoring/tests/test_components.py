"""Per-component unit tests. Each function in `shared.scoring.components` has
at least one happy-path and one edge case here, so a single broken rule lights
up the smallest, most-specific test."""
from __future__ import annotations

import pytest

from shared.queue.events import MixType
from shared.scoring.components import (
    clamp_uploader_trust,
    detect_filename_mix_type,
    extract_remix_artist,
    is_rejected_identity,
    is_rejected_quality,
    mix_priority_points,
    penalty_live,
    penalty_radio,
    penalty_wrong_remix,
    quality_points,
)
from shared.scoring.constants import (
    PENALTY_LIVE,
    PENALTY_RADIO,
    PENALTY_WRONG_REMIX,
    TRUST_CAP,
)


# ------------------------------------------------------------ mix_priority_points

@pytest.mark.parametrize(
    "mix_type, expected",
    [
        (MixType.EXTENDED, 100),
        (MixType.ORIGINAL, 80),
        (MixType.CLUB, 70),
        (MixType.EDIT, 50),
        (MixType.DJ_TOOL, 40),
        (MixType.UNKNOWN, 30),
        (MixType.RADIO, 20),
    ],
)
def test_mix_priority_points_matches_domain_rules(mix_type: MixType, expected: int) -> None:
    assert mix_priority_points(mix_type) == expected


# ------------------------------------------------------------ quality_points

@pytest.mark.parametrize(
    "codec, bitrate, expected",
    [
        ("flac", None, 50),
        ("FLAC", None, 50),  # case-insensitive
        ("mp3", 320, 30),
        ("mp3", 400, 30),  # MP3 at or above 320 = 30
        ("mp3", 256, 0),   # 2026-06-07: 256 no longer scored (DJ-grade floor)
        ("mp3", 192, 0),   # below 320 = 0 (also pre-score rejected)
        ("mp3", None, 0),  # bitrate-less mp3 = 0
        ("aac", 256, 0),   # not in table
        ("wav", None, 0),
        (None, None, 0),
        (None, 320, 0),  # codec missing → 0
    ],
)
def test_quality_points_table(codec, bitrate, expected) -> None:
    assert quality_points(codec, bitrate) == expected


# ------------------------------------------------------------ is_rejected_quality

@pytest.mark.parametrize(
    "codec, bitrate, expected",
    [
        ("mp3", 128, True),
        ("mp3", 160, True),
        ("mp3", 192, True),
        ("mp3", 224, True),
        ("mp3", 256, True),   # 2026-06-07: DJ-grade floor is 320
        ("mp3", 320, False),
        ("flac", 128, False),  # FLAC never rejected on bitrate
        ("flac", None, False),
        ("mp3", None, False),  # unknown bitrate not auto-reject
        (None, 128, True),  # unknown codec + bad bitrate still rejects
        ("aac", 128, True),
    ],
)
def test_is_rejected_quality(codec, bitrate, expected) -> None:
    assert is_rejected_quality(codec, bitrate) is expected


# ------------------------------------------------------------ clamp_uploader_trust

@pytest.mark.parametrize(
    "trust_score, expected",
    [
        (None, 0),
        (-100.0, 0),
        (0.0, 0),
        (1.0, 1),
        (15.5, 15),  # int truncation, no rounding
        (29.9, 29),
        (TRUST_CAP, TRUST_CAP),
        (TRUST_CAP + 0.1, TRUST_CAP),
        (10_000.0, TRUST_CAP),
    ],
)
def test_clamp_uploader_trust(trust_score, expected) -> None:
    assert clamp_uploader_trust(trust_score) == expected


# ------------------------------------------------------------ detect_filename_mix_type

@pytest.mark.parametrize(
    "filename, expected",
    [
        ("Artist - Title (Extended Mix).flac", MixType.EXTENDED),
        ("Artist - Title (Original Mix).mp3", MixType.ORIGINAL),
        ("Artist - Title (Club Mix).mp3", MixType.CLUB),
        ("Artist - Title (Intro Edit).flac", MixType.EDIT),
        ("Artist - Title (DJ Tool).flac", MixType.DJ_TOOL),
        ("Artist - Title (Radio Edit).mp3", MixType.RADIO),
        ("Artist - Title.flac", MixType.UNKNOWN),
        ("Artist - Title (Extended Edit).flac", MixType.EXTENDED),  # "Extended" wins
    ],
)
def test_detect_filename_mix_type(filename, expected) -> None:
    assert detect_filename_mix_type(filename) == expected


# ------------------------------------------------------------ penalty_radio

def test_penalty_radio_fires_for_radio_candidate_against_non_radio_request() -> None:
    assert penalty_radio(MixType.RADIO, requested_mix_type=MixType.EXTENDED) == PENALTY_RADIO


def test_penalty_radio_skipped_when_user_requested_radio() -> None:
    # Edge case: user actually wants the Radio Edit. Don't double-penalize.
    assert penalty_radio(MixType.RADIO, requested_mix_type=MixType.RADIO) == 0


def test_penalty_radio_zero_for_non_radio_candidate() -> None:
    assert penalty_radio(MixType.EXTENDED, requested_mix_type=MixType.EXTENDED) == 0
    assert penalty_radio(MixType.UNKNOWN, requested_mix_type=MixType.EXTENDED) == 0


# ------------------------------------------------------------ penalty_live

@pytest.mark.parametrize(
    "filename, expected",
    [
        ("Artist - Title (Live at Tomorrowland).flac",          PENALTY_LIVE),
        ("Artist - Title (Live Version).mp3",                   PENALTY_LIVE),
        ("Artist - Title - Live Edit.mp3",                      PENALTY_LIVE),
        ("Artist - Title [Live in Ibiza].flac",                 PENALTY_LIVE),
        ("Artist - Title (Live from EDC 2025).flac",            PENALTY_LIVE),
        # Negative: the word "Live" appearing as part of the track name with
        # no live-indicator delimiter does NOT fire.
        ("Liverpool Anthem.flac",                               0),
        ("Olivia.flac",                                          0),
        ("Artist - Title (Extended Mix).flac",                  0),
    ],
)
def test_penalty_live_detection(filename, expected) -> None:
    assert penalty_live(filename) == expected


# ------------------------------------------------------------ extract_remix_artist

@pytest.mark.parametrize(
    "text, expected",
    [
        ("Strobe (Eric Prydz Remix)",                       "Eric Prydz"),
        ("Strobe [Carl Cox Remix]",                         "Carl Cox"),
        ("Strobe (eric prydz REMIX)",                       "eric prydz"),
        ("Strobe (Eric Prydz & Carl Cox Remix)",            "Eric Prydz & Carl Cox"),
        ("Strobe (Eric Prydz Rmx)",                         "Eric Prydz"),
        ("Strobe (Extended Mix)",                           None),  # not a remix tag
        ("Strobe",                                          None),
        ("Strobe (Remix)",                                  None),  # no artist captured
    ],
)
def test_extract_remix_artist(text, expected) -> None:
    assert extract_remix_artist(text) == expected


# ------------------------------------------------------------ penalty_wrong_remix

def test_penalty_wrong_remix_zero_when_track_is_not_a_remix() -> None:
    # Track has no remix tag → no penalty possible, regardless of candidate.
    assert penalty_wrong_remix(
        track_title="Strobe (Extended Mix)",
        candidate_filename="Artist - Strobe (Carl Cox Remix).flac",
    ) == 0


def test_penalty_wrong_remix_fires_when_candidate_has_different_remixer() -> None:
    assert penalty_wrong_remix(
        track_title="Strobe (Eric Prydz Remix)",
        candidate_filename="Artist - Strobe (Carl Cox Remix).flac",
    ) == PENALTY_WRONG_REMIX


def test_penalty_wrong_remix_fires_when_candidate_has_no_remix_tag() -> None:
    # Track is a remix but candidate file claims original — wrong version.
    assert penalty_wrong_remix(
        track_title="Strobe (Eric Prydz Remix)",
        candidate_filename="Artist - Strobe.flac",
    ) == PENALTY_WRONG_REMIX


def test_penalty_wrong_remix_zero_when_remixer_matches() -> None:
    assert penalty_wrong_remix(
        track_title="Strobe (Eric Prydz Remix)",
        candidate_filename="Artist - Strobe (Eric Prydz Remix).flac",
    ) == 0


def test_penalty_wrong_remix_case_and_whitespace_insensitive() -> None:
    assert penalty_wrong_remix(
        track_title="Strobe (Eric Prydz Remix)",
        candidate_filename="Artist - Strobe (eric  prydz  remix).flac",
    ) == 0


# ------------------------------------------------------------ is_rejected_identity

@pytest.mark.parametrize(
    "track_artist, filename, expected",
    [
        # Correct artist → not rejected
        ("Mau P",
         "Mau P - Gimme That Bounce (Extended Mix).mp3",
         False),
        # Wrong artist entirely → rejected
        ("Blasterjaxx, Prezioso, GRY",
         "Tony Ocean, Hawka - Coconut Beach (Extended) 120.mp3",
         True),
        # Compilation false positive → rejected
        ("Mitch De Klein",
         "21. Stranger To Love (Original Version).flac",
         True),
        # Multi-artist: lead artist present → not rejected
        ("ANOTR, Erik Bandt, Leven Kali",
         "ANOTR - How You Feel (Extended).mp3",
         False),
        # Empty artist → never rejected (defensive pass)
        ("",
         "some-random-file.mp3",
         False),
    ],
)
def test_is_rejected_identity(track_artist, filename, expected) -> None:
    assert is_rejected_identity(track_artist, filename) is expected
