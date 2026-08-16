"""Determinism contract for the scoring library.

Same input → same output, every time. The chain's success criteria require
this for replay safety: the worker reprocesses an event and must persist the
same scores and emit the same decision.
"""
from __future__ import annotations

from uuid import UUID, uuid5

from shared.queue.events import MixType
from shared.scoring import CandidateInput, rank_candidates, score_candidate
from shared.scoring.tests.golden_cases import GOLDEN_CASES


def test_score_candidate_is_deterministic_across_reruns():
    """Run every golden case three times; assert all three runs produce
    byte-identical results."""
    for case_id, candidate, track_title, track_artist, requested_mix_type, trust_score, _expected, _decision in GOLDEN_CASES:
        a = score_candidate(
            candidate,
            track_title=track_title,
            track_artist=track_artist,
            requested_mix_type=requested_mix_type,
            trust_score=trust_score,
        )
        b = score_candidate(
            candidate,
            track_title=track_title,
            track_artist=track_artist,
            requested_mix_type=requested_mix_type,
            trust_score=trust_score,
        )
        c = score_candidate(
            candidate,
            track_title=track_title,
            track_artist=track_artist,
            requested_mix_type=requested_mix_type,
            trust_score=trust_score,
        )
        # frozen dataclass → identity-of-value equality.
        assert a == b == c, f"non-deterministic score for case {case_id}"


def test_rank_candidates_is_deterministic_across_input_reorderings():
    """The same candidate set in different orders must produce the same
    winner, ranked list, gap, decision."""
    ns = UUID("00000000-0000-0000-0000-000000000007")
    candidates = [
        CandidateInput(
            candidate_id=uuid5(ns, "alpha"),
            uploader="x",
            filename="Artist - Title (Extended Mix).flac",
            codec="flac",
            bitrate=None,
        ),
        CandidateInput(
            candidate_id=uuid5(ns, "beta"),
            uploader="x",
            filename="Artist - Title (Original Mix).mp3",
            codec="mp3",
            bitrate=320,
        ),
        CandidateInput(
            candidate_id=uuid5(ns, "gamma"),
            uploader="x",
            filename="Artist - Title (Club Mix).flac",
            codec="flac",
            bitrate=None,
        ),
    ]

    a = rank_candidates(
        candidates,
        track_title="Title (Extended Mix)",
        requested_mix_type=MixType.EXTENDED,
    )
    b = rank_candidates(
        list(reversed(candidates)),
        track_title="Title (Extended Mix)",
        requested_mix_type=MixType.EXTENDED,
    )
    c = rank_candidates(
        [candidates[1], candidates[2], candidates[0]],
        track_title="Title (Extended Mix)",
        requested_mix_type=MixType.EXTENDED,
    )

    assert a.winner == b.winner == c.winner
    assert a.gap_to_runner_up == b.gap_to_runner_up == c.gap_to_runner_up
    assert a.decision_outcome == b.decision_outcome == c.decision_outcome
    assert a.confidence == b.confidence == c.confidence
    # `ranked` order is also deterministic.
    assert [r.candidate_id for r in a.ranked] == [r.candidate_id for r in b.ranked]
    assert [r.candidate_id for r in a.ranked] == [r.candidate_id for r in c.ranked]


def test_no_global_state_between_calls():
    """Calling the scorer for two unrelated tracks back-to-back must not let
    state from one leak into the other. This is the determinism contract in
    its strongest form."""
    ns = UUID("00000000-0000-0000-0000-000000000007")
    track_a = CandidateInput(
        candidate_id=uuid5(ns, "a"),
        uploader="x",
        filename="Artist - Title (Radio Edit).mp3",
        codec="mp3",
        bitrate=320,
    )
    track_b = CandidateInput(
        candidate_id=uuid5(ns, "b"),
        uploader="x",
        filename="Artist - Title (Extended Mix).flac",
        codec="flac",
        bitrate=None,
    )

    a_first = score_candidate(
        track_a, track_title="Title", requested_mix_type=MixType.EXTENDED, trust_score=0.0
    )
    b_after = score_candidate(
        track_b, track_title="Title", requested_mix_type=MixType.EXTENDED, trust_score=0.0
    )
    a_second = score_candidate(
        track_a, track_title="Title", requested_mix_type=MixType.EXTENDED, trust_score=0.0
    )

    assert a_first == a_second
    # And b's score is unaffected by a's prior call.
    assert b_after.score == 150
