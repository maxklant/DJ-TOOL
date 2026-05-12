"""Keep-priority rules from DOMAIN_RULES.md > Duplicate detection.

Each test exercises ONE rung of the priority ladder with the higher-priority
rungs held equal so we can see which signal flipped the decision.
"""
from __future__ import annotations

from shared.dedup.keep_priority import pick_keeper
from shared.dedup.tests.conftest import make_candidate


# ---------------------------------------------------------------- mix priority

class TestPickKeeperByMixPriority:

    def test_extended_beats_original(self) -> None:
        a = make_candidate(track_id="aaaaaaaa-0001-0000-0000-000000000000", mix_type="Extended")
        b = make_candidate(track_id="bbbbbbbb-0001-0000-0000-000000000000", mix_type="Original")
        assert pick_keeper(a, b) is a
        assert pick_keeper(b, a) is a

    def test_extended_beats_radio(self) -> None:
        a = make_candidate(track_id="aaaaaaaa-0002-0000-0000-000000000000", mix_type="Extended")
        b = make_candidate(track_id="bbbbbbbb-0002-0000-0000-000000000000", mix_type="Radio")
        assert pick_keeper(a, b) is a

    def test_club_beats_dj_tool(self) -> None:
        a = make_candidate(track_id="aaaaaaaa-0003-0000-0000-000000000000", mix_type="Club")
        b = make_candidate(track_id="bbbbbbbb-0003-0000-0000-000000000000", mix_type="DJ Tool")
        assert pick_keeper(a, b) is a

    def test_unknown_loses_to_known(self) -> None:
        a = make_candidate(track_id="aaaaaaaa-0004-0000-0000-000000000000", mix_type="Original")
        b = make_candidate(track_id="bbbbbbbb-0004-0000-0000-000000000000", mix_type="unknown")
        assert pick_keeper(a, b) is a


# ---------------------------------------------------------------- codec

class TestPickKeeperByCodec:

    def test_flac_beats_mp3(self) -> None:
        a = make_candidate(track_id="aaaaaaaa-0005-0000-0000-000000000000", codec="flac", bitrate_kbps=None)
        b = make_candidate(track_id="bbbbbbbb-0005-0000-0000-000000000000", codec="mp3", bitrate_kbps=320)
        assert pick_keeper(a, b) is a

    def test_wav_treated_as_lossless(self) -> None:
        a = make_candidate(track_id="aaaaaaaa-0006-0000-0000-000000000000", codec="wav", bitrate_kbps=None)
        b = make_candidate(track_id="bbbbbbbb-0006-0000-0000-000000000000", codec="mp3", bitrate_kbps=320)
        assert pick_keeper(a, b) is a

    def test_two_lossy_falls_through(self) -> None:
        """Both mp3 → codec rung tied; uploader trust takes over."""
        a = make_candidate(track_id="aaaaaaaa-0007-0000-0000-000000000000", codec="mp3", bitrate_kbps=320, uploader_trust=20.0)
        b = make_candidate(track_id="bbbbbbbb-0007-0000-0000-000000000000", codec="mp3", bitrate_kbps=320, uploader_trust=5.0)
        assert pick_keeper(a, b) is a


# ---------------------------------------------------------------- uploader trust

class TestPickKeeperByUploaderTrust:

    def test_higher_trust_wins(self) -> None:
        # Tied: mix=Extended, codec=flac
        a = make_candidate(track_id="aaaaaaaa-0008-0000-0000-000000000000", uploader_trust=25.0)
        b = make_candidate(track_id="bbbbbbbb-0008-0000-0000-000000000000", uploader_trust=10.0)
        assert pick_keeper(a, b) is a


# ---------------------------------------------------------------- bitrate

class TestPickKeeperByBitrate:

    def test_higher_bitrate_wins_when_codec_ties(self) -> None:
        # Tied: mix=Extended, codec=mp3, trust=0
        a = make_candidate(track_id="aaaaaaaa-0009-0000-0000-000000000000", codec="mp3", bitrate_kbps=320, uploader_trust=0.0)
        b = make_candidate(track_id="bbbbbbbb-0009-0000-0000-000000000000", codec="mp3", bitrate_kbps=256, uploader_trust=0.0)
        assert pick_keeper(a, b) is a

    def test_none_bitrate_treated_as_zero(self) -> None:
        a = make_candidate(track_id="aaaaaaaa-0010-0000-0000-000000000000", codec="mp3", bitrate_kbps=320, uploader_trust=0.0)
        b = make_candidate(track_id="bbbbbbbb-0010-0000-0000-000000000000", codec="mp3", bitrate_kbps=None, uploader_trust=0.0)
        assert pick_keeper(a, b) is a


# ---------------------------------------------------------------- metadata cleanliness

class TestPickKeeperByMetadataCleanliness:

    def test_clean_filename_wins(self) -> None:
        # Tied: mix=Extended, codec=flac, trust=10, bitrate=None
        a = make_candidate(track_id="aaaaaaaa-0011-0000-0000-000000000000", filename="Artist - Title.flac")
        b = make_candidate(track_id="bbbbbbbb-0011-0000-0000-000000000000", filename="Art!st@!! ##Title.flac")
        assert pick_keeper(a, b) is a


# ---------------------------------------------------------------- deterministic tiebreak

class TestPickKeeperFinalTiebreak:

    def test_identical_candidates_lower_uuid_wins(self) -> None:
        a = make_candidate(track_id="aaaaaaaa-0012-0000-0000-000000000000")
        b = make_candidate(track_id="bbbbbbbb-0012-0000-0000-000000000000")
        # All rungs tied → smaller UUID string wins.
        assert pick_keeper(a, b) is a
        assert pick_keeper(b, a) is a

    def test_function_is_stable_across_argument_order(self) -> None:
        """Same inputs in different order → same winner."""
        a = make_candidate(track_id="aaaaaaaa-0013-0000-0000-000000000000", mix_type="Extended", codec="flac")
        b = make_candidate(track_id="bbbbbbbb-0013-0000-0000-000000000000", mix_type="Radio", codec="mp3", bitrate_kbps=128)
        assert pick_keeper(a, b) is pick_keeper(b, a)
