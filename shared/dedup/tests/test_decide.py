"""Top-level decide_duplicate orchestrator.

Each combinatorial case here is "what gate flips the decision". The
similarity / metadata / duration / filename functions are already tested in
isolation — this file is about the AND-gate composition.
"""
from __future__ import annotations

from shared.dedup.decide import decide_duplicate
from shared.dedup.tests.conftest import StubFingerprintMatcher, make_candidate


# ---------------------------------------------------------------- happy path

class TestDecideDuplicateMerge:

    def test_three_signals_agree_returns_duplicate(
        self, stub_matcher: StubFingerprintMatcher
    ) -> None:
        a = make_candidate(track_id="aaaaaaaa-1001-0000-0000-000000000000", chromaprint_hash="FP_A", duration_ms=360_000, codec="flac")
        b = make_candidate(track_id="bbbbbbbb-1001-0000-0000-000000000000", chromaprint_hash="FP_B", duration_ms=360_500, codec="mp3", bitrate_kbps=320)
        stub_matcher.register("FP_A", "FP_B", 0.95)

        decision = decide_duplicate(a, existing=b, matcher=stub_matcher)

        assert decision.is_duplicate is True
        assert decision.chromaprint_similarity == 0.95
        assert decision.duration_close is True
        assert decision.metadata_score >= 0.6
        # FLAC > MP3 → a wins.
        assert decision.keeper is a
        assert decision.loser is b


# ---------------------------------------------------------------- gate-fail cases

class TestDecideDuplicateNoMerge:

    def test_low_chromaprint_blocks_merge(
        self, stub_matcher: StubFingerprintMatcher
    ) -> None:
        """Same artist + title + duration, but fingerprints disagree → not a dup."""
        a = make_candidate(track_id="aaaaaaaa-1002-0000-0000-000000000000", chromaprint_hash="FP_A")
        b = make_candidate(track_id="bbbbbbbb-1002-0000-0000-000000000000", chromaprint_hash="FP_B")
        stub_matcher.register("FP_A", "FP_B", 0.70)

        decision = decide_duplicate(a, existing=b, matcher=stub_matcher)

        assert decision.is_duplicate is False
        assert decision.keeper is None
        assert decision.loser is None

    def test_distant_durations_block_merge(
        self, stub_matcher: StubFingerprintMatcher
    ) -> None:
        a = make_candidate(track_id="aaaaaaaa-1003-0000-0000-000000000000", chromaprint_hash="FP_A", duration_ms=360_000)
        b = make_candidate(track_id="bbbbbbbb-1003-0000-0000-000000000000", chromaprint_hash="FP_B", duration_ms=410_000)
        stub_matcher.register("FP_A", "FP_B", 0.95)

        decision = decide_duplicate(a, existing=b, matcher=stub_matcher)

        assert decision.is_duplicate is False
        assert decision.duration_close is False

    def test_metadata_mismatch_blocks_merge(
        self, stub_matcher: StubFingerprintMatcher
    ) -> None:
        """High fingerprint similarity is overruled if artist+title disagree —
        protects against the sample-recycling false-positive."""
        a = make_candidate(
            track_id="aaaaaaaa-1004-0000-0000-000000000000",
            chromaprint_hash="FP_A",
            artist="Artist One",
            title="Song A",
        )
        b = make_candidate(
            track_id="bbbbbbbb-1004-0000-0000-000000000000",
            chromaprint_hash="FP_B",
            artist="Different Artist",
            title="Different Song",
        )
        stub_matcher.register("FP_A", "FP_B", 0.95)

        decision = decide_duplicate(a, existing=b, matcher=stub_matcher)

        assert decision.is_duplicate is False
        assert decision.metadata_score < 0.6


# ---------------------------------------------------------------- keeper picking

class TestDecideDuplicateKeeperSelection:

    def test_existing_is_keeper_loses_to_better_candidate(
        self, stub_matcher: StubFingerprintMatcher
    ) -> None:
        # Existing is MP3 320, candidate is FLAC → candidate wins on codec.
        candidate = make_candidate(track_id="aaaaaaaa-1005-0000-0000-000000000000", chromaprint_hash="FP_A", codec="flac", bitrate_kbps=None)
        existing = make_candidate(track_id="bbbbbbbb-1005-0000-0000-000000000000", chromaprint_hash="FP_B", codec="mp3", bitrate_kbps=320)
        stub_matcher.register("FP_A", "FP_B", 0.95)

        decision = decide_duplicate(candidate, existing=existing, matcher=stub_matcher)

        assert decision.is_duplicate is True
        assert decision.keeper is candidate
        assert decision.loser is existing

    def test_existing_wins_when_candidate_is_worse_mix(
        self, stub_matcher: StubFingerprintMatcher
    ) -> None:
        # Existing is Extended, candidate is Radio → existing wins.
        candidate = make_candidate(track_id="aaaaaaaa-1006-0000-0000-000000000000", chromaprint_hash="FP_A", mix_type="Radio")
        existing = make_candidate(track_id="bbbbbbbb-1006-0000-0000-000000000000", chromaprint_hash="FP_B", mix_type="Extended")
        stub_matcher.register("FP_A", "FP_B", 0.95)

        decision = decide_duplicate(candidate, existing=existing, matcher=stub_matcher)

        assert decision.is_duplicate is True
        assert decision.keeper is existing
        assert decision.loser is candidate


# ---------------------------------------------------------------- determinism

class TestDecideDuplicateDeterminism:

    def test_same_inputs_same_decision(
        self, stub_matcher: StubFingerprintMatcher
    ) -> None:
        a = make_candidate(track_id="aaaaaaaa-1007-0000-0000-000000000000", chromaprint_hash="FP_A")
        b = make_candidate(track_id="bbbbbbbb-1007-0000-0000-000000000000", chromaprint_hash="FP_B")
        stub_matcher.register("FP_A", "FP_B", 0.92)

        d1 = decide_duplicate(a, existing=b, matcher=stub_matcher)
        d2 = decide_duplicate(a, existing=b, matcher=stub_matcher)

        assert d1.is_duplicate == d2.is_duplicate
        assert d1.keeper is d2.keeper
        assert d1.loser is d2.loser
        assert d1.chromaprint_similarity == d2.chromaprint_similarity

    def test_threshold_boundary_just_below(
        self, stub_matcher: StubFingerprintMatcher
    ) -> None:
        """Default threshold 0.85; 0.849 should NOT trigger."""
        a = make_candidate(track_id="aaaaaaaa-1008-0000-0000-000000000000", chromaprint_hash="FP_A")
        b = make_candidate(track_id="bbbbbbbb-1008-0000-0000-000000000000", chromaprint_hash="FP_B")
        stub_matcher.register("FP_A", "FP_B", 0.849)

        decision = decide_duplicate(a, existing=b, matcher=stub_matcher)
        assert decision.is_duplicate is False

    def test_threshold_boundary_at_exact(
        self, stub_matcher: StubFingerprintMatcher
    ) -> None:
        a = make_candidate(track_id="aaaaaaaa-1009-0000-0000-000000000000", chromaprint_hash="FP_A")
        b = make_candidate(track_id="bbbbbbbb-1009-0000-0000-000000000000", chromaprint_hash="FP_B")
        stub_matcher.register("FP_A", "FP_B", 0.85)

        decision = decide_duplicate(a, existing=b, matcher=stub_matcher)
        assert decision.is_duplicate is True


# ---------------------------------------------------------------- constants

class TestDecideDuplicateOverrides:

    def test_custom_similarity_threshold(
        self, stub_matcher: StubFingerprintMatcher
    ) -> None:
        a = make_candidate(track_id="aaaaaaaa-1010-0000-0000-000000000000", chromaprint_hash="FP_A")
        b = make_candidate(track_id="bbbbbbbb-1010-0000-0000-000000000000", chromaprint_hash="FP_B")
        stub_matcher.register("FP_A", "FP_B", 0.70)

        decision = decide_duplicate(
            a, existing=b, matcher=stub_matcher, similarity_threshold=0.65
        )
        assert decision.is_duplicate is True
