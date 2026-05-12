"""Per-signal similarity functions: Chromaprint, duration, metadata, filename."""
from __future__ import annotations

import pytest

from shared.dedup.similarity import (
    filename_match,
    is_duration_close,
    metadata_similarity,
    similarity_score,
)
from shared.dedup.tests.conftest import StubFingerprintMatcher, make_candidate


# ---------------------------------------------------------------- similarity_score

class TestSimilarityScore:

    def test_delegates_to_matcher(self, stub_matcher: StubFingerprintMatcher) -> None:
        stub_matcher.register("FP_A", "FP_B", 0.92)
        assert similarity_score("FP_A", "FP_B", matcher=stub_matcher) == pytest.approx(0.92)

    def test_returns_zero_for_empty_left(self, stub_matcher: StubFingerprintMatcher) -> None:
        stub_matcher.register("", "FP_B", 1.0)
        assert similarity_score("", "FP_B", matcher=stub_matcher) == 0.0

    def test_returns_zero_for_empty_right(self, stub_matcher: StubFingerprintMatcher) -> None:
        assert similarity_score("FP_A", "", matcher=stub_matcher) == 0.0

    def test_clamps_above_one(self, stub_matcher: StubFingerprintMatcher) -> None:
        stub_matcher.register("FP_A", "FP_B", 1.5)
        assert similarity_score("FP_A", "FP_B", matcher=stub_matcher) == 1.0

    def test_clamps_below_zero(self, stub_matcher: StubFingerprintMatcher) -> None:
        stub_matcher.register("FP_A", "FP_B", -0.1)
        assert similarity_score("FP_A", "FP_B", matcher=stub_matcher) == 0.0


# ---------------------------------------------------------------- is_duration_close

class TestIsDurationClose:

    def test_identical_durations_close(self) -> None:
        assert is_duration_close(360_000, 360_000) is True

    def test_within_two_seconds_close(self) -> None:
        # ±2 s per DOMAIN_RULES.md
        assert is_duration_close(360_000, 361_999) is True
        assert is_duration_close(360_000, 358_001) is True

    def test_exactly_two_seconds_close(self) -> None:
        assert is_duration_close(360_000, 362_000) is True

    def test_beyond_two_seconds_not_close(self) -> None:
        assert is_duration_close(360_000, 362_500) is False
        assert is_duration_close(360_000, 357_500) is False

    def test_custom_tolerance(self) -> None:
        assert is_duration_close(360_000, 365_000, tolerance_s=10) is True
        assert is_duration_close(360_000, 365_000, tolerance_s=4) is False


# ---------------------------------------------------------------- metadata_similarity

class TestMetadataSimilarity:

    def test_identical_returns_one(self) -> None:
        a = make_candidate(artist="Foo", title="Bar", mix_type="Extended")
        b = make_candidate(artist="Foo", title="Bar", mix_type="Extended")
        assert metadata_similarity(a, b) == pytest.approx(1.0)

    def test_completely_different_returns_near_zero(self) -> None:
        a = make_candidate(artist="ABCDEFGHIJK", title="LMNOPQRSTUV", mix_type="Extended")
        b = make_candidate(artist="ZZZZZZZZZZZ", title="YYYYYYYYYYY", mix_type="Original")
        # SequenceMatcher won't return 0.0 exactly on random strings but well
        # below the floor.
        assert metadata_similarity(a, b) < 0.3

    def test_case_and_whitespace_normalized(self) -> None:
        a = make_candidate(artist="ARTIST NAME", title="Track Title")
        b = make_candidate(artist="artist  name", title="track title")
        assert metadata_similarity(a, b) == pytest.approx(1.0)

    def test_mix_type_weighted(self) -> None:
        a = make_candidate(artist="X", title="Y", mix_type="Extended")
        b_same_mix = make_candidate(artist="X", title="Y", mix_type="Extended")
        b_diff_mix = make_candidate(artist="X", title="Y", mix_type="Radio")
        # Mix-type weight is 0.2; identical artist/title carry 0.8 of the total.
        assert metadata_similarity(a, b_same_mix) == pytest.approx(1.0)
        assert metadata_similarity(a, b_diff_mix) == pytest.approx(0.8)

    def test_handles_unicode_normalization(self) -> None:
        a = make_candidate(artist="Beyoncé", title="Halo")
        b = make_candidate(artist="Beyonce", title="Halo")
        assert metadata_similarity(a, b) == pytest.approx(1.0)


# ---------------------------------------------------------------- filename_match

class TestFilenameMatch:

    def test_identical_returns_true(self) -> None:
        a = make_candidate(filename="Artist - Title.flac")
        b = make_candidate(filename="Artist - Title.flac")
        assert filename_match(a, b) is True

    def test_extension_difference_irrelevant(self) -> None:
        a = make_candidate(filename="Artist - Title.flac")
        b = make_candidate(filename="Artist - Title.mp3")
        assert filename_match(a, b) is True

    def test_punctuation_difference_irrelevant(self) -> None:
        a = make_candidate(filename="Artist - Title (Extended Mix).flac")
        b = make_candidate(filename="Artist_Title.Extended.Mix.mp3")
        assert filename_match(a, b) is True

    def test_path_components_stripped(self) -> None:
        a = make_candidate(filename="/lib/Artist - Title.flac")
        b = make_candidate(filename="C:\\downloads\\Artist - Title.mp3")
        assert filename_match(a, b) is True

    def test_different_titles_no_match(self) -> None:
        a = make_candidate(filename="Artist - Track A.flac")
        b = make_candidate(filename="Artist - Track B.flac")
        assert filename_match(a, b) is False
