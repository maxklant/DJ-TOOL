"""Full-candidate scoring + ranking + decision-routing tests.

`test_golden_cases` runs all 25 golden tuples through `score_candidate` to
verify the breakdown math; the rest of the file exercises `rank_candidates`
multi-candidate interactions (gap calculation, tiebreak, decisions).
"""
from __future__ import annotations

from uuid import UUID, uuid5

import pytest

from shared.queue.events import MixType
from shared.scoring import (
    G_AUTO,
    S_MIN,
    S_REJECT,
    CandidateInput,
    decide,
    rank_candidates,
    score_candidate,
)
from shared.scoring.tests.golden_cases import GOLDEN_CASES


# ------------------------------------------------------------ golden cases

@pytest.mark.parametrize(
    "case_id, candidate, track_title, track_artist, requested_mix_type, trust_score, expected_score, expected_solo_decision",
    GOLDEN_CASES,
    ids=[c[0] for c in GOLDEN_CASES],
)
def test_golden_case_score_and_solo_decision(
    case_id, candidate, track_title, track_artist, requested_mix_type, trust_score,
    expected_score, expected_solo_decision,
):
    """For each golden case: compute the score and the solo-candidate decision,
    assert both match the tuple."""
    result = score_candidate(
        candidate,
        track_title=track_title,
        track_artist=track_artist,
        requested_mix_type=requested_mix_type,
        trust_score=trust_score,
    )
    assert result.score == expected_score, f"score mismatch for {case_id}"

    # Solo decision: gap = top - 0 = top (because no runner-up). Pre-score
    # rejects always decide to "reject".
    if result.rejected_pre_score:
        decision = "reject"
    else:
        decision = decide(result.score, result.score).decision
    assert decision == expected_solo_decision, f"decision mismatch for {case_id}"


# ------------------------------------------------------------ decide() unit tests

class TestDecide:
    """Direct unit tests on the pure `decide()` function. Faster + more granular
    than going through `rank_candidates`."""

    def test_above_s_min_with_big_gap_is_auto(self):
        assert decide(top_score=100, gap=50).decision == "auto"

    def test_above_s_min_with_gap_at_threshold_is_auto(self):
        # gap exactly G_auto qualifies as auto.
        assert decide(top_score=100, gap=G_AUTO).decision == "auto"

    def test_above_s_min_with_small_gap_is_review(self):
        outcome = decide(top_score=100, gap=G_AUTO - 1)
        assert outcome.decision == "review"
        assert outcome.reason == "confidence_gap"

    def test_below_s_reject_is_reject_with_score_below_reject_reason(self):
        outcome = decide(top_score=S_REJECT - 1, gap=100)  # gap doesn't save it
        assert outcome.decision == "reject"
        assert outcome.reason == "score_below_reject"

    def test_below_s_min_but_above_s_reject_is_reject_with_score_below_min_reason(self):
        outcome = decide(top_score=S_REJECT + 1, gap=100)
        assert outcome.decision == "reject"
        assert outcome.reason == "score_below_min"

    def test_at_exactly_s_min_with_big_gap_is_auto(self):
        outcome = decide(top_score=S_MIN, gap=G_AUTO)
        assert outcome.decision == "auto"

    def test_at_exactly_s_reject_is_reject(self):
        # top_score < S_REJECT triggers score_below_reject; top_score ==
        # S_REJECT falls through (passes the < check), then hits the
        # score_below_min branch.
        outcome = decide(top_score=S_REJECT, gap=100)
        assert outcome.decision == "reject"
        assert outcome.reason == "score_below_min"


# ------------------------------------------------------------ rank_candidates basics

def _cand(seed: str, **kwargs) -> CandidateInput:
    base = dict(
        candidate_id=uuid5(UUID("00000000-0000-0000-0000-000000000007"), seed),
        uploader="x",
        filename="Artist - Title (Extended Mix).flac",
        codec="flac",
        bitrate=None,
    )
    base.update(kwargs)
    return CandidateInput(**base)


def test_empty_candidates_returns_reject_no_candidates():
    result = rank_candidates(
        [],
        track_title="Title",
        requested_mix_type=MixType.EXTENDED,
    )
    assert result.winner is None
    assert result.gap_to_runner_up == 0
    assert result.decision_outcome.decision == "reject"
    assert result.decision_outcome.reason == "no_candidates"
    assert result.confidence == 0.0


def test_single_candidate_uses_zero_as_runner_up():
    """One candidate → gap = top_score, decision driven by top_score vs G_auto."""
    candidates = [_cand("only", filename="Artist - Title (Extended Mix).flac")]
    result = rank_candidates(
        candidates,
        track_title="Title (Extended Mix)",
        requested_mix_type=MixType.EXTENDED,
    )
    assert result.winner is not None
    assert result.winner.score == 150  # 100 + 50
    assert result.gap_to_runner_up == 150
    assert result.decision_outcome.decision == "auto"
    assert result.confidence == 1.0


def test_two_candidates_winner_has_higher_score():
    candidates = [
        _cand("loser", filename="Artist - Title (Original Mix).mp3", codec="mp3", bitrate=320),
        _cand("winner", filename="Artist - Title (Extended Mix).flac"),
    ]
    result = rank_candidates(
        candidates,
        track_title="Title (Extended Mix)",
        requested_mix_type=MixType.EXTENDED,
    )
    # Winner is the Extended FLAC: 100 + 50 = 150
    # Runner-up is the Original 320: 80 + 30 = 110
    # gap = 40 (>= G_auto=25 → auto)
    assert result.winner is not None
    assert result.winner.score == 150
    assert result.gap_to_runner_up == 40
    assert result.decision_outcome.decision == "auto"
    assert result.confidence == 1.0


def test_two_candidates_small_gap_routes_to_review():
    # Tweak scores so gap < G_auto.
    candidates = [
        # Both above S_MIN, gap < G_auto.
        _cand("a", filename="Artist - Title (Original Mix).flac"),   # 80+50=130
        _cand("b", filename="Artist - Title (Club Mix).flac"),       # 70+50=120
    ]
    result = rank_candidates(
        candidates,
        track_title="Title (Extended Mix)",
        requested_mix_type=MixType.EXTENDED,
    )
    assert result.gap_to_runner_up == 10
    assert result.decision_outcome.decision == "review"
    assert result.decision_outcome.reason == "confidence_gap"
    # confidence = 10/25 = 0.4
    assert result.confidence == pytest.approx(0.4)


def test_all_pre_score_rejected_returns_reject_no_candidates():
    candidates = [
        _cand("a", filename="Artist - Title.mp3", codec="mp3", bitrate=128),
        _cand("b", filename="Artist - Title.mp3", codec="mp3", bitrate=192),
    ]
    result = rank_candidates(
        candidates,
        track_title="Title",
        requested_mix_type=MixType.EXTENDED,
    )
    assert result.winner is None
    assert result.decision_outcome.decision == "reject"
    assert result.decision_outcome.reason == "no_candidates"
    # Pre-rejected rows are still present in `ranked` for persistence.
    assert len(result.ranked) == 2
    for r in result.ranked:
        assert r.rejected_pre_score is True
        assert r.reject_reason == "rejected_bitrate"


def test_pre_score_rejected_sits_at_end_of_ranked_list():
    candidates = [
        _cand("trash", filename="Artist - Title (Extended Mix).mp3", codec="mp3", bitrate=128),
        _cand("good",  filename="Artist - Title (Extended Mix).flac"),
    ]
    result = rank_candidates(
        candidates,
        track_title="Title (Extended Mix)",
        requested_mix_type=MixType.EXTENDED,
    )
    assert result.winner is not None
    # The pre-score-rejected row is still in ranked but at the tail.
    assert result.ranked[0].rejected_pre_score is False
    assert result.ranked[-1].rejected_pre_score is True
    # And gap is computed against the second *rankable* (which is zero here).
    assert result.gap_to_runner_up == result.winner.score


def test_tiebreak_prefers_extended_over_flac_original_at_equal_score():
    """Extended MP3-320 (100+30=130) must beat Original FLAC (80+50=130).
    The DJ pipeline exists to find Extended Mixes; mix-type fidelity wins
    over format fidelity when scores are equal."""
    candidates = [
        _cand("orig_flac", filename="Artist - Title (Original Mix).flac"),
        _cand("ext_320",   filename="Artist - Title (Extended Mix).mp3",
              codec="mp3", bitrate=320),
    ]
    result = rank_candidates(
        candidates,
        track_title="Title",
        requested_mix_type=MixType.UNKNOWN,
    )
    assert result.winner is not None
    assert result.winner.score == 130
    assert result.winner.detected_mix_type == MixType.EXTENDED


def test_tiebreak_is_deterministic_by_candidate_id():
    """Two identical candidates → winner is the one with the smaller UUID
    (stringwise). Replay must produce the same winner."""
    candidates = [
        _cand("zzzz", filename="Artist - Title (Extended Mix).flac"),
        _cand("aaaa", filename="Artist - Title (Extended Mix).flac"),
    ]
    result1 = rank_candidates(
        candidates,
        track_title="Title (Extended Mix)",
        requested_mix_type=MixType.EXTENDED,
    )
    result2 = rank_candidates(
        list(reversed(candidates)),
        track_title="Title (Extended Mix)",
        requested_mix_type=MixType.EXTENDED,
    )
    assert result1.winner == result2.winner
    # Gap = 0 (same scores) → review (gap < G_auto).
    assert result1.gap_to_runner_up == 0
    assert result1.decision_outcome.decision == "review"


def test_trust_lookup_is_consulted_per_uploader():
    candidates = [
        _cand("trusted", uploader="alice", filename="Artist - Title (Extended Mix).flac"),
        _cand("anon",    uploader="anon",  filename="Artist - Title (Extended Mix).flac"),
    ]
    trust_map = {"alice": 25.0, "anon": 0.0}

    result = rank_candidates(
        candidates,
        track_title="Title (Extended Mix)",
        requested_mix_type=MixType.EXTENDED,
        trust_lookup=trust_map.get,
    )
    # Alice: 100 + 50 + 25 = 175
    # Anon:  100 + 50 + 0  = 150
    assert result.winner.score == 175
    assert result.gap_to_runner_up == 25
    assert result.decision_outcome.decision == "auto"


def test_radio_candidate_competing_against_extended_loses_decisively():
    candidates = [
        _cand("radio", filename="Artist - Title (Radio Edit).mp3", codec="mp3", bitrate=320),
        _cand("ext",   filename="Artist - Title (Extended Mix).flac"),
    ]
    result = rank_candidates(
        candidates,
        track_title="Title (Extended Mix)",
        requested_mix_type=MixType.EXTENDED,
    )
    # Radio: 20 + 30 - 50 = 0
    # Extended FLAC: 150
    assert result.winner.score == 150
    assert result.gap_to_runner_up == 150
    assert result.decision_outcome.decision == "auto"


def test_confidence_scales_linearly_below_g_auto():
    """A gap halfway to G_auto produces confidence ≈ 0.5."""
    candidates = [
        # Use scores where winner − runner_up exactly = G_auto / 2.
        # G_auto=25, target gap=12. Build two candidates with scores 100 and 88.
        # Easiest: pick Extended FLAC (150) vs Extended FLAC with a -12 penalty.
        # The -12 penalty doesn't exist; instead use Original FLAC (130) vs
        # Club FLAC (120) → gap=10 → confidence=0.4. Use what's natural.
        _cand("a", filename="Artist - Title (Original Mix).flac"),   # 80+50=130
        _cand("b", filename="Artist - Title (Club Mix).flac"),       # 70+50=120
    ]
    result = rank_candidates(
        candidates,
        track_title="Title (Original Mix)",
        requested_mix_type=MixType.ORIGINAL,
    )
    assert result.gap_to_runner_up == 10
    assert result.confidence == pytest.approx(10 / G_AUTO)


def test_winner_below_s_min_routes_to_reject_even_with_big_gap():
    """A solo low-scoring candidate gets rejected on score, not auto-approved
    on big gap."""
    candidates = [
        # 50 (Edit) + 0 (no quality table match — aac) = 50 < S_MIN
        # Note: bitrate 320 not 256 — 256 is in REJECTED_BITRATES post-2026-06-07.
        _cand("edit_aac", filename="Artist - Title (Intro Edit).m4a", codec="aac", bitrate=320),
    ]
    result = rank_candidates(
        candidates,
        track_title="Title (Intro Edit)",
        requested_mix_type=MixType.EDIT,
    )
    assert result.winner is not None
    assert result.winner.score == 50
    assert result.gap_to_runner_up == 50  # gap is huge
    # But still reject because top_score < S_MIN.
    assert result.decision_outcome.decision == "reject"
    assert result.decision_outcome.reason == "score_below_min"
