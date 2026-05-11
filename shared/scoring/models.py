"""Pure-data models for the scoring library.

All models here are `frozen` so a scoring result is hashable and trivially safe
to log/replay. The scorer is a pure function over `CandidateInput` → produces
`ScoredCandidate`; the worker layer is responsible for translating between
SQLAlchemy `Candidate` rows and these dataclasses.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional
from uuid import UUID

from shared.queue.events import Decision, MixType

# Reason strings emitted into `review_queue.reason` and downstream logs.
# `confidence_gap` matches `ReviewReason` in `shared/queue/events.py` so a
# review.requested emission can use it as-is.
RejectReason = Literal[
    "score_below_reject",  # top_score < S_REJECT (hard floor)
    "score_below_min",     # S_REJECT <= top_score < S_MIN (insufficient quality)
    "rejected_bitrate",    # candidate filtered before scoring (128/160/192 kbps etc.)
    "no_candidates",       # candidate pool empty for the track
]


@dataclass(frozen=True, slots=True)
class CandidateInput:
    """Everything the scorer needs to score one candidate. Built by the worker
    from a `Candidate` row + the parent `Track`'s title.

    `candidate_id` lets the worker join the scored result back to the DB row
    after `rank_candidates()` shuffles them.
    """
    candidate_id: UUID
    uploader: str
    filename: str
    codec: Optional[str]      # "flac" | "mp3" | "aac" | "wav" | "ogg" | None
    bitrate: Optional[int]    # kbps; None for FLAC and unknown


@dataclass(frozen=True, slots=True)
class ComponentBreakdown:
    """Per-component point contributions. Logged for observability /
    debuggability — a scoring regression with this breakdown attached is
    trivially traceable to a rule."""
    mix_priority: int
    quality: int
    uploader_trust: int
    penalty_radio: int       # -50 or 0
    penalty_live: int        # -40 or 0
    penalty_wrong_remix: int # -30 or 0

    @property
    def penalty_total(self) -> int:
        return self.penalty_radio + self.penalty_live + self.penalty_wrong_remix

    @property
    def total(self) -> int:
        return (
            self.mix_priority
            + self.quality
            + self.uploader_trust
            + self.penalty_total
        )


@dataclass(frozen=True, slots=True)
class ScoredCandidate:
    """One candidate after scoring. The worker writes `score` + `confidence`
    back to the DB; the breakdown stays in-process for logs."""
    candidate_id: UUID
    score: int
    breakdown: ComponentBreakdown
    detected_mix_type: MixType
    rejected_pre_score: bool = False  # True for candidates filtered by REJECTED_BITRATES
    reject_reason: Optional[RejectReason] = None


@dataclass(frozen=True, slots=True)
class DecisionOutcome:
    """Result of `decide()`. The `reason` slot is populated for review/reject
    so downstream consumers can surface it in the dashboard without
    re-deriving the cause."""
    decision: Decision  # "auto" | "review" | "reject"
    reason: Optional[str] = None  # ReviewReason or RejectReason


@dataclass(frozen=True, slots=True)
class RankedResult:
    """Full output of `rank_candidates()` — the ranked candidates and the
    decision derived from the top two.

    `ranked` is sorted by score DESC; rejected-pre-score candidates appear at
    the end (with score=0 placeholder) so the worker can still persist a
    score for them. `winner` is `ranked[0]` if non-empty AND not
    rejected-pre-score, else None. `gap_to_runner_up` is `top.score -
    runner_up.score` (or `top.score` if there's only one candidate — runner-up
    is implicitly the zero baseline).
    """
    ranked: tuple[ScoredCandidate, ...] = field(default_factory=tuple)
    winner: Optional[ScoredCandidate] = None
    gap_to_runner_up: int = 0
    decision_outcome: DecisionOutcome = field(
        default_factory=lambda: DecisionOutcome(decision="reject", reason="no_candidates")
    )
    confidence: float = 0.0


__all__ = [
    "CandidateInput",
    "ComponentBreakdown",
    "DecisionOutcome",
    "RankedResult",
    "RejectReason",
    "ScoredCandidate",
]
