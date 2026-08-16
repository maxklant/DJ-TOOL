"""Top-level scoring + decision logic.

Three public functions:

    score_candidate(candidate, *, track_title, requested_mix_type, trust_score)
        Pure score for a single candidate. Returns a ScoredCandidate with the
        full component breakdown — the worker uses `.score`/`.breakdown.total`
        for DB writes and the breakdown for structured logs.

    rank_candidates(candidates, *, track_title, requested_mix_type,
                    trust_lookup)
        Score every candidate, sort by score DESC, compute gap-to-runner-up,
        and derive the auto/review/reject decision. Stable tiebreak: when two
        candidates have the same score, the one with the lower `candidate_id`
        (UUID string compare) wins. This keeps `winner` and `gap_to_runner_up`
        deterministic across re-runs.

    decide(top_score, gap, *, g_auto, s_min, s_reject)
        Pure decision function. Lives separately so the worker can call it
        with the test-injected thresholds.
"""
from __future__ import annotations

from typing import Callable, Iterable, Optional

from shared.queue.events import Decision, MixType
from shared.scoring.components import (
    clamp_uploader_trust,
    detect_filename_mix_type,
    is_rejected_identity,
    is_rejected_quality,
    mix_priority_points,
    penalty_live,
    penalty_radio,
    penalty_wrong_remix,
    quality_points,
)
from shared.scoring.constants import (
    G_AUTO,
    S_MIN,
    S_REJECT,
)
from shared.scoring.models import (
    CandidateInput,
    ComponentBreakdown,
    DecisionOutcome,
    RankedResult,
    ScoredCandidate,
)

# Mix types that satisfy the Extended-Mix hard rule and may auto-accept.
# CLUB is intentionally excluded — the user's DJ library requires Extended Mix
# specifically. Everything else (UNKNOWN, ORIGINAL, CLUB, EDIT, DJ_TOOL) goes
# to the Tinder review UI. RADIO never reaches this check because the -50
# penalty already puts it below S_REJECT.
_AUTO_ACCEPT_MIX_TYPES: frozenset[MixType] = frozenset({
    MixType.EXTENDED,
})


# Default trust lookup used when the caller doesn't provide one. Keeps
# `rank_candidates` callable from a pure-Python test without a DB session.
def _zero_trust(_uploader: str) -> float:
    return 0.0


def score_candidate(
    candidate: CandidateInput,
    *,
    track_title: str,
    requested_mix_type: MixType,
    trust_score: float = 0.0,
    track_artist: str = "",
) -> ScoredCandidate:
    """Score a single candidate. Returns the breakdown + total + the mix-type
    detected from the filename.

    Pre-score reject: if the candidate's bitrate is in `REJECTED_BITRATES`
    (and it's not FLAC), the candidate is returned with `score=0`,
    `rejected_pre_score=True`, `reject_reason="rejected_bitrate"` and an
    all-zero breakdown. The worker still persists the row so the dashboard
    can show "X candidates were rejected at scoring time", but it is excluded
    from ranking.
    """
    if is_rejected_quality(candidate.codec, candidate.bitrate):
        return ScoredCandidate(
            candidate_id=candidate.candidate_id,
            score=0,
            breakdown=ComponentBreakdown(
                mix_priority=0,
                quality=0,
                uploader_trust=0,
                penalty_radio=0,
                penalty_live=0,
                penalty_wrong_remix=0,
            ),
            detected_mix_type=detect_filename_mix_type(candidate.filename),
            rejected_pre_score=True,
            reject_reason="rejected_bitrate",
        )

    if track_artist and is_rejected_identity(track_artist, candidate.filename):
        return ScoredCandidate(
            candidate_id=candidate.candidate_id,
            score=0,
            breakdown=ComponentBreakdown(
                mix_priority=0, quality=0, uploader_trust=0,
                penalty_radio=0, penalty_live=0, penalty_wrong_remix=0,
            ),
            detected_mix_type=detect_filename_mix_type(candidate.filename),
            rejected_pre_score=True,
            reject_reason="rejected_identity",
        )

    detected = detect_filename_mix_type(candidate.filename)
    breakdown = ComponentBreakdown(
        mix_priority=mix_priority_points(detected),
        quality=quality_points(candidate.codec, candidate.bitrate),
        uploader_trust=clamp_uploader_trust(trust_score),
        penalty_radio=penalty_radio(detected, requested_mix_type=requested_mix_type),
        penalty_live=penalty_live(candidate.filename),
        penalty_wrong_remix=penalty_wrong_remix(track_title, candidate.filename),
    )
    return ScoredCandidate(
        candidate_id=candidate.candidate_id,
        score=breakdown.total,
        breakdown=breakdown,
        detected_mix_type=detected,
        rejected_pre_score=False,
        reject_reason=None,
    )


def decide(
    top_score: int,
    gap: int,
    *,
    g_auto: int = G_AUTO,
    s_min: int = S_MIN,
    s_reject: int = S_REJECT,
) -> DecisionOutcome:
    """Apply the DOMAIN_RULES.md confidence-gap routing.

    Precedence (the spec lists three rules; this is the explicit interpretation
    used throughout the worker):

        top_score < s_reject   → reject (score_below_reject)
        top_score < s_min      → reject (score_below_min)
        gap >= g_auto          → auto
        else                   → review (confidence_gap)

    The two reject branches collapse to one decision but use distinct reasons
    so observability can tell "obvious trash" from "merely not good enough".
    """
    if top_score < s_reject:
        return DecisionOutcome(decision="reject", reason="score_below_reject")
    if top_score < s_min:
        return DecisionOutcome(decision="reject", reason="score_below_min")
    if gap >= g_auto:
        return DecisionOutcome(decision="auto", reason=None)
    return DecisionOutcome(decision="review", reason="confidence_gap")


def rank_candidates(
    candidates: Iterable[CandidateInput],
    *,
    track_title: str,
    requested_mix_type: MixType,
    track_artist: str = "",
    trust_lookup: Optional[Callable[[str], float]] = None,
    g_auto: int = G_AUTO,
    s_min: int = S_MIN,
    s_reject: int = S_REJECT,
) -> RankedResult:
    """Score and rank every candidate for a single track. Returns a
    `RankedResult` containing the sorted list, the winner (top scorer, after
    excluding pre-score rejects), the gap-to-runner-up, the decision, and the
    derived confidence float.

    Determinism: stable tiebreak by ascending `candidate_id` ensures replays
    produce identical winners.

    Empty candidate list → reject with reason="no_candidates", winner=None,
    gap=0, confidence=0.0. The worker treats this as a `failed_review` review
    request (since `candidate.scored` requires a non-null candidate_id).

    All-rejected-pre-score → same as empty: no winner, decision=reject,
    reason="no_candidates" (no candidate was scoreable). Pre-score-rejected
    rows are still returned in `ranked` so the worker can persist them.
    """
    trust = trust_lookup or _zero_trust
    scored: list[ScoredCandidate] = []
    for c in candidates:
        scored.append(
            score_candidate(
                c,
                track_title=track_title,
                requested_mix_type=requested_mix_type,
                trust_score=trust(c.uploader),
                track_artist=track_artist,
            )
        )

    # Split into rankable / pre-rejected. Pre-rejected stay in `ranked` but
    # don't participate in winner selection.
    rankable = [s for s in scored if not s.rejected_pre_score]
    pre_rejected = [s for s in scored if s.rejected_pre_score]

    # Sort rankable: score DESC, then EXTENDED first (0) vs everything else (1),
    # then candidate_id ASC (final deterministic tiebreak). The mix-type tier
    # ensures that when an Extended MP3-320 (100+30=130) ties with an Original
    # FLAC (80+50=130), the Extended wins — the DJ pipeline exists specifically
    # to find Extended Mixes, so format fidelity loses to mix-type fidelity.
    rankable.sort(
        key=lambda s: (
            -s.score,
            0 if s.detected_mix_type == MixType.EXTENDED else 1,
            str(s.candidate_id),
        )
    )
    # Pre-rejected tail, also stable-sorted for replay determinism.
    pre_rejected.sort(key=lambda s: str(s.candidate_id))
    ranked = tuple(rankable + pre_rejected)

    if not rankable:
        return RankedResult(
            ranked=ranked,
            winner=None,
            gap_to_runner_up=0,
            decision_outcome=DecisionOutcome(decision="reject", reason="no_candidates"),
            confidence=0.0,
        )

    winner = rankable[0]
    runner_up_score = rankable[1].score if len(rankable) > 1 else 0
    gap = winner.score - runner_up_score
    decision = decide(
        top_score=winner.score,
        gap=gap,
        g_auto=g_auto,
        s_min=s_min,
        s_reject=s_reject,
    )
    confidence = _confidence_from_gap(gap, g_auto=g_auto)

    # Extended-Mix hard rule: only EXTENDED or CLUB candidates may auto-accept.
    # An unlabeled file (UNKNOWN), Original Mix, or Edit goes to the Tinder
    # review UI so the user confirms the correct DJ version was found. This
    # prevents Radio Edits without the -50 label and plain .flac rips from
    # silently landing in the library as the wrong version.
    if decision.decision == "auto" and winner.detected_mix_type not in _AUTO_ACCEPT_MIX_TYPES:
        decision = DecisionOutcome(decision="review", reason="not_extended_mix")
        confidence = _confidence_from_gap(0, g_auto=g_auto)

    return RankedResult(
        ranked=ranked,
        winner=winner,
        gap_to_runner_up=gap,
        decision_outcome=decision,
        confidence=confidence,
    )


def _confidence_from_gap(gap: int, *, g_auto: int) -> float:
    """Map gap → [0.0, 1.0] confidence float. A gap at or above `g_auto`
    saturates at 1.0; below, it scales linearly. Negative gaps (shouldn't
    occur — gap is computed against the runner-up which by definition has a
    lower score) clamp to 0.0.

    Rounded to 4 decimal places so JSON-encoded events compare byte-identical
    on replay.
    """
    if g_auto <= 0:
        return 1.0 if gap >= 0 else 0.0
    if gap <= 0:
        return 0.0
    if gap >= g_auto:
        return 1.0
    return round(gap / g_auto, 4)


__all__ = [
    "decide",
    "rank_candidates",
    "score_candidate",
]
