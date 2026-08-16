"""scoring-worker — consumes `search.completed`, scores every candidate row
for the track, persists score+confidence, and emits one of:

  - `candidate.scored` with `decision="auto"`   (winner is the auto download)
  - `candidate.scored` with `decision="reject"` (winner exists but score too low)
  - `review.requested`                          (gap < G_auto OR no candidates)

Flow per event:

  1. Verify the track exists; raise LookupError if not (BaseWorker → retry/DLQ).
  2. Detect the track's requested mix type from its title.
  3. Load all candidates + their uploader trust scores in one transaction.
  4. Hand off to `shared.scoring.rank_candidates` (pure, deterministic).
  5. Persist every candidate's score + confidence in a single UPDATE batch.
     - All scored candidates share the winning candidate's confidence value
       (it's the *track-level* confidence, not per-candidate — the spec's
       candidate.scored payload is about the winner's confidence in the
       decision, not how confident we are in that *specific* candidate).
  6. Advance track.status: SEARCHING → SCORED on success; → FAILED_REVIEW on
     no-candidates.
  7. Emit the appropriate event with a deterministic event_id derived from
     the input event_id (uuid5 of "<event_type>:<input_event_id>") — replays
     produce identical event_ids so downstream dedup works.

Idempotency:
  - Re-scoring is safe: same inputs → same scores (pure scorer).
  - Track status transitions only fire on SEARCHING; replays no-op the status
    update.
  - Emitted event_id is uuid5-derived; downstream consumers dedup on it.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Callable, ClassVar, Optional

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.enums import TrackStatus
from db.models import Candidate, Track, UploaderReputation
from shared.normalization.mix_types import detect_mix_type
from shared.queue.events import (
    BaseEvent,
    CandidateScored,
    MixType,
    ReviewRequested,
    SearchCompleted,
)
from shared.scoring import (
    CandidateInput,
    RankedResult,
    rank_candidates,
)
from shared.config import get_settings
from shared.config import runtime as runtime_config
from shared.worker.base import BaseWorker

logger = logging.getLogger("scoring-worker")


# Wire-stable namespace for `uuid5(NS, "<event_type>:<input_event_id>")`.
# Generated once and frozen. Treat as a wire identifier — changing it breaks
# downstream `event_id` dedup.
SCORING_NAMESPACE = uuid.UUID("d8f3c9e1-7a2b-4c6d-9e5f-3a8b1c7d2e4f")


def derive_event_id(event_type: str, input_event_id: uuid.UUID) -> uuid.UUID:
    """Deterministically derive an output event_id from the input
    `search.completed.event_id`. Same input → same output, every time."""
    return uuid.uuid5(SCORING_NAMESPACE, f"{event_type}:{input_event_id}")


class ScoringWorker(BaseWorker[SearchCompleted]):
    WORKER_NAME: ClassVar[str] = "scoring-worker"
    INPUT_EVENT: ClassVar[type[BaseEvent]] = SearchCompleted
    LANE: ClassVar[str] = "hot"

    def __init__(
        self,
        redis: Redis,
        *,
        sessionmaker: Optional[async_sessionmaker[AsyncSession]] = None,
        now: Callable[[], datetime] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(redis, now=now, **kwargs)
        self._sessionmaker = sessionmaker

    async def handle(self, event: SearchCompleted) -> None:
        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()

        async with sessionmaker() as session:
            track = await session.get(Track, event.track_id)
            if track is None:
                raise LookupError(
                    f"track {event.track_id} not found in DB for scoring"
                )

            requested_mix_type = detect_mix_type(track.title)

            candidate_rows = await self._load_candidates(session, track.id)

            # Build trust lookup for every uploader in the candidate set.
            # One query rather than per-uploader to keep candidate counts
            # in the 1-10 range cheap; even 100 candidates is one round-trip.
            trust_map = await self._load_trust_map(
                session,
                uploaders={c.uploader for c in candidate_rows},
            )

            inputs = [
                CandidateInput(
                    candidate_id=c.id,
                    uploader=c.uploader,
                    filename=c.filename,
                    codec=c.codec,
                    bitrate=c.bitrate,
                )
                for c in candidate_rows
            ]

            # Read live thresholds from runtime config (Redis hash) so that
            # operator edits via the Settings UI take effect on the next
            # event without restarting the worker.
            g_auto = await runtime_config.get(self.redis, "G_AUTO")
            s_min = await runtime_config.get(self.redis, "S_MIN")
            s_reject = await runtime_config.get(self.redis, "S_REJECT")

            result = rank_candidates(
                inputs,
                track_title=track.title,
                track_artist=track.artist,
                requested_mix_type=requested_mix_type,
                trust_lookup=trust_map.get,
                g_auto=int(g_auto),
                s_min=int(s_min),
                s_reject=int(s_reject),
            )

            await self._persist_scores(
                session=session,
                candidate_rows=candidate_rows,
                result=result,
            )

            # Status transition. Only advance from SEARCHING to keep replays
            # idempotent — a replay after another worker has moved the track
            # forward must not overwrite.
            if track.status == TrackStatus.SEARCHING:
                if result.winner is None:
                    track.status = TrackStatus.FAILED_REVIEW
                else:
                    track.status = TrackStatus.SCORED

            await session.commit()

        await self._emit(event=event, result=result)

    # ------------------------------------------------------------------ helpers

    async def _load_candidates(
        self, session: AsyncSession, track_id: uuid.UUID
    ) -> list[Candidate]:
        rows = (
            await session.execute(
                select(Candidate).where(Candidate.track_id == track_id)
            )
        ).scalars().all()
        return list(rows)

    async def _load_trust_map(
        self, session: AsyncSession, *, uploaders: set[str]
    ) -> dict[str, float]:
        if not uploaders:
            return {}
        rows = (
            await session.execute(
                select(UploaderReputation).where(
                    UploaderReputation.uploader_name.in_(uploaders)
                )
            )
        ).scalars().all()
        # Default 0.0 for uploaders with no row (= brand-new uploader).
        return {row.uploader_name: float(row.trust_score) for row in rows}

    async def _persist_scores(
        self,
        *,
        session: AsyncSession,
        candidate_rows: list[Candidate],
        result: RankedResult,
    ) -> None:
        """Write `score` + `confidence` back to every candidate row.

        The track-level confidence (gap/G_auto, clamped) is the same number
        for every candidate — it describes the *decision*, not the candidate.
        That mirrors the event schema, where `candidate.scored.confidence`
        is the track decision's confidence, not a per-candidate measure.
        """
        by_id = {c.candidate_id: c for c in result.ranked}
        for row in candidate_rows:
            scored = by_id.get(row.id)
            if scored is None:
                # Shouldn't happen — we built `ranked` from `candidate_rows`.
                # Defensive: leave the row's score/confidence untouched.
                continue
            row.score = scored.score
            row.confidence = result.confidence
        await session.flush()

    async def _emit(self, *, event: SearchCompleted, result: RankedResult) -> None:
        """Emit the appropriate output event.

        Decision matrix:
          - winner is None (no scoreable candidates) → review.requested with
            reason="failed_review" and empty candidate_ids list.
          - decision="auto" → candidate.scored with winner's id, decision="auto".
          - decision="reject" → candidate.scored with winner's id, decision="reject".
          - decision="review" → review.requested with reason="confidence_gap",
            candidate_ids = every rankable candidate's id in ranked order.
        """
        if result.winner is None:
            out: BaseEvent = ReviewRequested(
                event_id=derive_event_id("review.requested", event.event_id),
                emitted_at=self._now(),
                emitter=self.WORKER_NAME,
                lane="hot",
                track_id=event.track_id,
                candidate_ids=[],
                reason="failed_review",
                queued_at=self._now(),
            )
            await self.publisher.publish(out)
            logger.info(
                "scoring_no_candidates",
                extra={
                    "track_id": str(event.track_id),
                    "input_event_id": str(event.event_id),
                    "output_event_id": str(out.event_id),
                },
            )
            return

        # Test/dev override: SCORING_AUTO_ACCEPT_ALL=true forces every track
        # with a winner to emit candidate.scored with decision="auto",
        # bypassing the review queue + the reject path. Used to drain large
        # playlists end-to-end without manual swiping. The winner here is the
        # highest-scoring candidate regardless of gap or absolute-score
        # thresholds — caller is responsible for understanding that lower-
        # quality picks will land in the library.
        force_auto = bool(get_settings().scoring_auto_accept_all)
        if force_auto:
            logger.info(
                "scoring_force_auto_override",
                extra={
                    "track_id": str(event.track_id),
                    "original_decision": result.decision_outcome.decision,
                    "winner_score": result.winner.score,
                },
            )

        if not force_auto and result.decision_outcome.decision == "review":
            ranked_ids = [
                c.candidate_id for c in result.ranked if not c.rejected_pre_score
            ]
            out = ReviewRequested(
                event_id=derive_event_id("review.requested", event.event_id),
                emitted_at=self._now(),
                emitter=self.WORKER_NAME,
                lane="hot",
                track_id=event.track_id,
                candidate_ids=ranked_ids,
                reason=result.decision_outcome.reason or "confidence_gap",
                queued_at=self._now(),
            )
            await self.publisher.publish(out)
            logger.info(
                "scoring_review_requested",
                extra={
                    "track_id": str(event.track_id),
                    "input_event_id": str(event.event_id),
                    "output_event_id": str(out.event_id),
                    "winner_score": result.winner.score,
                    "gap": result.gap_to_runner_up,
                    "confidence": result.confidence,
                    "candidate_count": len(ranked_ids),
                },
            )
            return

        # auto OR reject — both emit candidate.scored with the winner's id.
        # Under the auto-accept-all override, even tracks the rules called
        # "reject" or "review" get emitted as decision="auto" so the
        # download-worker picks them up.
        emitted_decision = (
            "auto" if force_auto else result.decision_outcome.decision
        )
        out = CandidateScored(
            event_id=derive_event_id("candidate.scored", event.event_id),
            emitted_at=self._now(),
            emitter=self.WORKER_NAME,
            lane="hot",
            track_id=event.track_id,
            candidate_id=result.winner.candidate_id,
            score=float(result.winner.score),
            confidence=result.confidence,
            decision=emitted_decision,
            gap_to_runner_up=float(result.gap_to_runner_up),
        )
        await self.publisher.publish(out)
        logger.info(
            "scoring_completed",
            extra={
                "track_id": str(event.track_id),
                "input_event_id": str(event.event_id),
                "output_event_id": str(out.event_id),
                "decision": result.decision_outcome.decision,
                "reason": result.decision_outcome.reason,
                "winner_score": result.winner.score,
                "gap": result.gap_to_runner_up,
                "confidence": result.confidence,
            },
        )


def _resolve_default_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Lazy import so unit tests that inject a sessionmaker don't pay the
    settings/engine bootstrap cost (and don't fail when DATABASE_URL is unset)."""
    from db.session import get_sessionmaker

    return get_sessionmaker()


__all__ = [
    "SCORING_NAMESPACE",
    "ScoringWorker",
    "derive_event_id",
]
