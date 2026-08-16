"""Unit tests for shared.scoring.identity."""
from __future__ import annotations

import pytest
from shared.scoring.identity import artist_tokens, identity_match

# --- artist_tokens -----------------------------------------------------------

@pytest.mark.parametrize("artist, expected", [
    ("Mau P",                          {"mau"}),
    ("Blasterjaxx, Prezioso, GRY",     {"blasterjaxx", "prezioso"}),
    ("Fred again.., Skrillex, Four Tet", {"fred", "again", "skrillex", "four", "tet"}),
    ("ANOTR, Erik Bandt, Leven Kali",  {"anotr", "erik", "bandt", "leven", "kali"}),
    ("Dom Dolla, Tove Lo",             {"dom", "dolla", "tove"}),
    ("",                               set()),
])
def test_artist_tokens(artist, expected):
    assert artist_tokens(artist) == expected


# --- identity_match ----------------------------------------------------------

def test_correct_artist_in_filename_matches():
    assert identity_match(
        track_artist="Mau P",
        candidate_filename="Mau P - Gimme That Bounce (Extended Mix).mp3",
    ) is True


def test_wrong_artist_rejects():
    assert identity_match(
        track_artist="Blasterjaxx, Prezioso, GRY",
        candidate_filename="Tony Ocean, Hawka - Coconut Beach (Extended) 120.mp3",
    ) is False


def test_compilation_false_positive_rejects():
    # "Stranger To Love" in a compilation should not match "Mitch De Klein"
    assert identity_match(
        track_artist="Mitch De Klein",
        candidate_filename=(
            "@@puclh\\complete\\(2020) all that she wants - the classic collection\\"
            "cd10 hidden gems volume 2\\21. Stranger To Love (Original Version).flac"
        ),
    ) is False


def test_multi_artist_one_token_match_is_enough():
    # "ANOTR" is a token; only one needs to be present
    assert identity_match(
        track_artist="ANOTR, Erik Bandt, Leven Kali",
        candidate_filename="ANOTR - How You Feel (Extended).mp3",
    ) is True


def test_remix_artist_in_full_path_matches():
    # Remixes often include original artist in filename — should still match
    assert identity_match(
        track_artist="Dom Dolla, Tove Lo",
        candidate_filename=(
            "Dom Dolla, Tove Lo, Partiboi69,, Club. - Cave "
            "(Partiboi69 & X Club. Extended Remix).mp3"
        ),
    ) is True


def test_public_domain_different_artist_rejects():
    assert identity_match(
        track_artist="Arrested Youth",
        candidate_filename="13 Public Domain - Let Me Clear My Throat (Original Mix).flac",
    ) is False


def test_directory_name_containing_artist_counts():
    # slskd returns full paths; artist may appear in folder name
    assert identity_match(
        track_artist="Sander van Doorn, Carol Lee",
        candidate_filename=(
            "Sander van Doorn feat. Carol Lee - 2011 - Love Is Darkness\\"
            "01 - Love Is Darkness (original mix).flac"
        ),
    ) is True


def test_empty_artist_always_passes():
    # No tokens to check → can't reject (defensive)
    assert identity_match(
        track_artist="",
        candidate_filename="some random file.mp3",
    ) is True


# --- Bug fixes -----------------------------------------------------------

def test_underscore_separator_is_treated_as_word_boundary():
    """Files using underscores as word separators should not block token matching."""
    assert identity_match(
        track_artist="TNT, Technoboy, Tuneboy",
        candidate_filename="01-tnt_aka_technoboy_n_tuneboy_-_hear_thiz_mf_(extended_mix).mp3",
    ) is True


def test_diacritic_artist_matches_ascii_filename():
    """Spotify diacritics (ë, ü) should match ASCII-stripped filenames."""
    assert identity_match(
        track_artist="Tiësto",
        candidate_filename="Tiesto - Lay Low (Argy Remix) (Extended Mix).flac",
    ) is True


def test_diacritic_artist_u_umlaut():
    """ü → u normalization."""
    assert identity_match(
        track_artist="Obskür",
        candidate_filename="Obskur - Something (Extended Mix).mp3",
    ) is True
