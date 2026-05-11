"""Deterministic candidate scoring for the EDM pipeline.

Public API consumed by `services/scoring-worker/` (Chain 7):

    score_candidate(candidate, *, track_title, trust_score) -> ScoredCandidate
        Compute a single candidate's score + component breakdown. Pure function.

    rank_candidates(candidates, *, track_title, trust_lookup) -> RankedResult
        Score every candidate for a track, sort by score, compute gap to
        runner-up, derive the auto/review/reject decision. Returns the full
        ranked list plus the winning candidate + decision metadata.

    decide(top_score, gap, *, g_auto, s_min, s_reject) -> DecisionOutcome
        Pure decision function. Same inputs → same decision, every time.

Constants (thresholds, score tables) live in `shared.scoring.constants`. The
exact values were resolved 2026-05-11 in `open-questions.md` (Balanced preset).

Rules trace to `DOMAIN_RULES.md` (Mix priority, Quality priority, Uploader
trust, Confidence-gap thresholds). This module is the literal mapping — if the
spec changes, this changes.
"""
from shared.scoring.constants import (
    G_AUTO,
    MIX_PRIORITY_POINTS,
    PENALTY_LIVE,
    PENALTY_RADIO,
    PENALTY_WRONG_REMIX,
    QUALITY_POINTS,
    REJECTED_BITRATES,
    S_MIN,
    S_REJECT,
    TRUST_CAP,
)
from shared.scoring.models import (
    CandidateInput,
    ComponentBreakdown,
    DecisionOutcome,
    RankedResult,
    RejectReason,
    ScoredCandidate,
)
from shared.scoring.scorer import decide, rank_candidates, score_candidate

__all__ = [
    "G_AUTO",
    "MIX_PRIORITY_POINTS",
    "PENALTY_LIVE",
    "PENALTY_RADIO",
    "PENALTY_WRONG_REMIX",
    "QUALITY_POINTS",
    "REJECTED_BITRATES",
    "S_MIN",
    "S_REJECT",
    "TRUST_CAP",
    "CandidateInput",
    "ComponentBreakdown",
    "DecisionOutcome",
    "RankedResult",
    "RejectReason",
    "ScoredCandidate",
    "decide",
    "rank_candidates",
    "score_candidate",
]
