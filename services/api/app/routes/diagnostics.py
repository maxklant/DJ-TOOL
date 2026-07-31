"""Pipeline diagnostics endpoints.

GET  /system/diagnostics?track_limit=200
    Reads the DB and returns a structured breakdown of where tracks are in the
    pipeline, why they ended up there, and — critically — whether extended mixes
    are being found, rejected, or beaten by lower-quality non-extended files.

POST /system/rescore-extended
    Finds exported tracks where a better Extended Mix candidate exists (e.g. the
    old UUID tiebreak picked FLAC Original over MP3-320 Extended at the same
    score), resets their status to `scored`, and re-emits `candidate.scored`
    events so the download-worker fetches the Extended version. The pipeline
    re-runs from download onward; existing exported files get overwritten.

All GET computation is read-only and safe to call at any time.
"""
from __future__ import annotations

import logging
import uuid as _uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_redis
from db.enums import TrackStatus
from db.models import Candidate, ReviewQueueEntry, Track
from db.session import get_session
from shared.queue.events import CandidateScored, MixType
from shared.queue.publisher import EventPublisher
from shared.scoring.components import detect_filename_mix_type, is_rejected_quality

logger = logging.getLogger("app.routes.diagnostics")

router = APIRouter(prefix="/system", tags=["system"])

_PRE_SEARCH_STATUSES = frozenset({
    TrackStatus.DISCOVERED,
    TrackStatus.NORMALIZED,
    TrackStatus.SEARCHING,
})


# ------------------------------------------------------------------ models

class StatusCount(BaseModel):
    status: str
    count: int


class ReviewReasonCount(BaseModel):
    reason: str
    count: int


class MixTypeStats(BaseModel):
    mix_type: str
    total: int
    pre_rejected: int
    scored: int
    avg_score: float
    max_score: int


class ExtendedAvailability(BaseModel):
    tracks_analyzed: int
    tracks_with_zero_candidates: int
    tracks_no_extended_candidate: int
    tracks_extended_all_bitrate_rejected: int
    tracks_extended_won: int
    tracks_extended_lost_to_non_extended: int
    tracks_in_review_not_extended_mix: int


class DiagnosticsReport(BaseModel):
    generated_at: datetime
    track_status_counts: list[StatusCount]
    review_reasons: list[ReviewReasonCount]
    mix_type_stats: list[MixTypeStats]
    winner_mix_types: dict[str, int]
    extended_availability: ExtendedAvailability
    # Sample tracks (up to 20 per category) for root-cause inspection
    samples_no_extended: list[dict]
    samples_extended_bitrate_rejected: list[dict]
    samples_extended_lost: list[dict]


# ------------------------------------------------------------------ endpoint

@router.get("/diagnostics", response_model=DiagnosticsReport)
async def pipeline_diagnostics(
    track_limit: int = Query(default=200, ge=1, le=2000, description="Max scored tracks to analyse"),
    session: AsyncSession = Depends(get_session),
) -> DiagnosticsReport:
    """Full pipeline diagnostic report.

    Aggregates:
    - Track status funnel counts (all tracks)
    - Review queue pending-entry reason distribution
    - Candidate mix-type and quality breakdown (for most-recent `track_limit` scored tracks)
    - Per-track extended-mix availability diagnosis

    Use this endpoint to identify whether extended mixes are missing from
    Soulseek entirely, being rejected by the 320-kbps bitrate floor, or losing
    to non-extended candidates in the scoring step.
    """
    # --- 1. Track status histogram (all tracks) ----------------------------
    status_rows = (
        await session.execute(
            select(Track.status, func.count(Track.id)).group_by(Track.status)
        )
    ).all()
    track_status_counts = [
        StatusCount(status=s.value, count=int(n)) for s, n in status_rows
    ]

    # --- 2. Review queue pending breakdown --------------------------------
    reason_rows = (
        await session.execute(
            select(ReviewQueueEntry.reason, func.count(ReviewQueueEntry.id))
            .where(ReviewQueueEntry.status == "pending")
            .group_by(ReviewQueueEntry.reason)
        )
    ).all()
    review_reasons = [ReviewReasonCount(reason=r, count=int(n)) for r, n in reason_rows]

    # --- 3. Recent scored tracks ------------------------------------------
    track_rows = (
        await session.execute(
            select(Track.id, Track.artist, Track.title, Track.status)
            .where(Track.status.not_in(_PRE_SEARCH_STATUSES))
            .order_by(Track.created_at.desc())
            .limit(track_limit)
        )
    ).all()

    if not track_rows:
        return DiagnosticsReport(
            generated_at=datetime.now(timezone.utc),
            track_status_counts=track_status_counts,
            review_reasons=review_reasons,
            mix_type_stats=[],
            winner_mix_types={},
            extended_availability=ExtendedAvailability(
                tracks_analyzed=0,
                tracks_with_zero_candidates=0,
                tracks_no_extended_candidate=0,
                tracks_extended_all_bitrate_rejected=0,
                tracks_extended_won=0,
                tracks_extended_lost_to_non_extended=0,
                tracks_in_review_not_extended_mix=0,
            ),
            samples_no_extended=[],
            samples_extended_bitrate_rejected=[],
            samples_extended_lost=[],
        )

    track_ids = [r[0] for r in track_rows]

    # --- 4. Candidates for those tracks -----------------------------------
    cand_rows = (
        await session.execute(
            select(
                Candidate.track_id,
                Candidate.filename,
                Candidate.bitrate,
                Candidate.codec,
                Candidate.score,
            ).where(Candidate.track_id.in_(track_ids))
        )
    ).all()

    # --- 5. Review queue entries for those tracks -------------------------
    rq_rows = (
        await session.execute(
            select(ReviewQueueEntry.track_id, ReviewQueueEntry.reason)
            .where(
                ReviewQueueEntry.track_id.in_(track_ids),
                ReviewQueueEntry.status == "pending",
            )
        )
    ).all()
    review_by_track: dict[UUID, str] = {r[0]: r[1] for r in rq_rows}

    # --- 6. Python aggregation -------------------------------------------
    # Group candidates by track, annotating each with mix_type + pre_reject.
    candidates_by_track: dict[UUID, list[dict]] = defaultdict(list)
    for track_id, filename, bitrate, codec, score in cand_rows:
        mix_type = detect_filename_mix_type(filename)
        pre_rejected = is_rejected_quality(codec, bitrate)
        candidates_by_track[track_id].append({
            "filename": filename,
            "bitrate": bitrate,
            "codec": codec,
            "score": score,
            "mix_type": mix_type.value,
            "pre_rejected": pre_rejected,
        })

    # Global mix-type stats across all candidate rows.
    mix_accum: dict[str, dict] = defaultdict(lambda: {"total": 0, "pre_rejected": 0, "scores": []})
    for cands in candidates_by_track.values():
        for c in cands:
            mt = c["mix_type"]
            mix_accum[mt]["total"] += 1
            if c["pre_rejected"]:
                mix_accum[mt]["pre_rejected"] += 1
            else:
                mix_accum[mt]["scores"].append(c["score"])

    mix_type_stats: list[MixTypeStats] = []
    for mt, data in sorted(mix_accum.items(), key=lambda x: -x[1]["total"]):
        scores = data["scores"]
        mix_type_stats.append(MixTypeStats(
            mix_type=mt,
            total=data["total"],
            pre_rejected=data["pre_rejected"],
            scored=data["total"] - data["pre_rejected"],
            avg_score=round(sum(scores) / len(scores), 1) if scores else 0.0,
            max_score=max(scores) if scores else 0,
        ))

    # Per-track extended-availability analysis.
    tracks_with_zero_candidates = 0
    tracks_no_extended_candidate = 0
    tracks_extended_all_bitrate_rejected = 0
    tracks_extended_won = 0
    tracks_extended_lost = 0
    tracks_in_review_not_extended_mix = 0
    winner_mix_types: dict[str, int] = defaultdict(int)

    samples_no_extended: list[dict] = []
    samples_extended_bitrate_rejected: list[dict] = []
    samples_extended_lost: list[dict] = []

    for track_id_uuid, artist, title, status in track_rows:
        cands = candidates_by_track.get(track_id_uuid, [])
        review_reason = review_by_track.get(track_id_uuid)

        if not cands:
            tracks_with_zero_candidates += 1
            continue

        # Winner: highest-scoring non-pre-rejected candidate.
        rankable = [c for c in cands if not c["pre_rejected"]]
        winner = max(rankable, key=lambda c: c["score"]) if rankable else None
        if winner:
            winner_mix_types[winner["mix_type"]] += 1

        # Extended-candidate analysis.
        extended_cands = [c for c in cands if c["mix_type"] == MixType.EXTENDED.value]

        if not extended_cands:
            tracks_no_extended_candidate += 1
            if len(samples_no_extended) < 20:
                mt_dist = {}
                for c in cands:
                    mt_dist[c["mix_type"]] = mt_dist.get(c["mix_type"], 0) + 1
                samples_no_extended.append({
                    "track_id": str(track_id_uuid),
                    "artist": artist,
                    "title": title,
                    "status": status.value,
                    "total_candidates": len(cands),
                    "candidate_mix_types": mt_dist,
                    "bitrate_samples": sorted({c["bitrate"] for c in cands if c["bitrate"] is not None})[:8],
                    "winner_mix_type": winner["mix_type"] if winner else None,
                    "winner_score": winner["score"] if winner else None,
                    "review_reason": review_reason,
                })
        else:
            non_rejected_extended = [c for c in extended_cands if not c["pre_rejected"]]

            if not non_rejected_extended:
                # Extended files found but ALL were bitrate-rejected.
                tracks_extended_all_bitrate_rejected += 1
                if len(samples_extended_bitrate_rejected) < 20:
                    samples_extended_bitrate_rejected.append({
                        "track_id": str(track_id_uuid),
                        "artist": artist,
                        "title": title,
                        "status": status.value,
                        "extended_count": len(extended_cands),
                        "extended_bitrates": sorted({c["bitrate"] for c in extended_cands if c["bitrate"] is not None}),
                        "extended_codecs": sorted({c["codec"] or "unknown" for c in extended_cands}),
                        "extended_filenames": [c["filename"] for c in extended_cands[:3]],
                        "winner_mix_type": winner["mix_type"] if winner else None,
                        "winner_score": winner["score"] if winner else None,
                        "winner_bitrate": winner["bitrate"] if winner else None,
                        "winner_codec": winner["codec"] if winner else None,
                        "review_reason": review_reason,
                    })
            elif winner and winner["mix_type"] == MixType.EXTENDED.value:
                # Extended won — the ideal outcome.
                tracks_extended_won += 1
                if review_reason == "not_extended_mix":
                    # Shouldn't happen (Extended won + not_extended_mix in review)
                    # but track it just in case.
                    tracks_in_review_not_extended_mix += 1
            else:
                # Extended existed and passed bitrate, but a non-extended file won.
                tracks_extended_lost += 1
                if review_reason == "not_extended_mix":
                    tracks_in_review_not_extended_mix += 1
                if len(samples_extended_lost) < 20:
                    best_ext = max(non_rejected_extended, key=lambda c: c["score"])
                    samples_extended_lost.append({
                        "track_id": str(track_id_uuid),
                        "artist": artist,
                        "title": title,
                        "status": status.value,
                        "best_extended_score": best_ext["score"],
                        "best_extended_filename": best_ext["filename"],
                        "best_extended_bitrate": best_ext["bitrate"],
                        "best_extended_codec": best_ext["codec"],
                        "winner_mix_type": winner["mix_type"] if winner else None,
                        "winner_score": winner["score"] if winner else None,
                        "winner_filename": winner["filename"] if winner else None,
                        "winner_bitrate": winner["bitrate"] if winner else None,
                        "winner_codec": winner["codec"] if winner else None,
                        "review_reason": review_reason,
                        "score_gap": (winner["score"] if winner else 0) - best_ext["score"],
                    })

    return DiagnosticsReport(
        generated_at=datetime.now(timezone.utc),
        track_status_counts=track_status_counts,
        review_reasons=review_reasons,
        mix_type_stats=mix_type_stats,
        winner_mix_types=dict(winner_mix_types),
        extended_availability=ExtendedAvailability(
            tracks_analyzed=len(track_rows),
            tracks_with_zero_candidates=tracks_with_zero_candidates,
            tracks_no_extended_candidate=tracks_no_extended_candidate,
            tracks_extended_all_bitrate_rejected=tracks_extended_all_bitrate_rejected,
            tracks_extended_won=tracks_extended_won,
            tracks_extended_lost_to_non_extended=tracks_extended_lost,
            tracks_in_review_not_extended_mix=tracks_in_review_not_extended_mix,
        ),
        samples_no_extended=samples_no_extended,
        samples_extended_bitrate_rejected=samples_extended_bitrate_rejected,
        samples_extended_lost=samples_extended_lost,
    )


# ------------------------------------------------------------------ rescore

class RescoreResult(BaseModel):
    retriggered: int
    tracks: list[dict]


@router.post("/rescore-extended", response_model=RescoreResult)
async def rescore_extended_tracks(
    session: AsyncSession = Depends(get_session),
    redis=Depends(get_redis),
) -> RescoreResult:
    """Find every exported/downloaded track where the new Extended-first
    tiebreak would pick a different (Extended) winner than the old UUID
    tiebreak did, then re-trigger the download pipeline for those tracks.

    Safe to call more than once — tracks already re-triggered (status no
    longer exported) are skipped.
    """
    # Load all post-search tracks.
    track_rows = (
        await session.execute(
            select(Track.id, Track.artist, Track.title, Track.status)
            .where(Track.status.not_in(_PRE_SEARCH_STATUSES))
        )
    ).all()
    track_ids = [r[0] for r in track_rows]
    if not track_ids:
        return RescoreResult(retriggered=0, tracks=[])

    # Load all candidates (id included so we can emit against the right row).
    cand_rows = (
        await session.execute(
            select(
                Candidate.id,
                Candidate.track_id,
                Candidate.filename,
                Candidate.bitrate,
                Candidate.codec,
                Candidate.score,
            ).where(Candidate.track_id.in_(track_ids))
        )
    ).all()

    # Group and annotate.
    candidates_by_track: dict[UUID, list[dict]] = defaultdict(list)
    for cand_id, track_id, filename, bitrate, codec, score in cand_rows:
        mix_type = detect_filename_mix_type(filename)
        pre_rejected = is_rejected_quality(codec, bitrate)
        candidates_by_track[track_id].append({
            "id": cand_id,
            "filename": filename,
            "bitrate": bitrate,
            "codec": codec,
            "score": score,
            "mix_type": mix_type.value,
            "pre_rejected": pre_rejected,
        })

    publisher = EventPublisher(redis)
    retriggered: list[dict] = []

    for track_id_uuid, artist, title, status in track_rows:
        # Only act on tracks that are already exported (finished pipeline).
        if status != TrackStatus.EXPORTED:
            continue

        rankable = [
            c for c in candidates_by_track.get(track_id_uuid, [])
            if not c["pre_rejected"]
        ]
        if not rankable:
            continue

        # Mirror rank_candidates sort key: sort ascending, winner = [0].
        # Old tiebreak (score DESC, UUID ASC) → min of (-score, UUID).
        old_winner = min(rankable, key=lambda c: (-c["score"], str(c["id"])))
        # New tiebreak (score DESC, Extended first, UUID ASC).
        new_winner = min(
            rankable,
            key=lambda c: (
                -c["score"],
                0 if c["mix_type"] == MixType.EXTENDED.value else 1,
                str(c["id"]),
            ),
        )

        # Skip if winner unchanged or new winner isn't Extended.
        if new_winner["id"] == old_winner["id"]:
            continue
        if new_winner["mix_type"] != MixType.EXTENDED.value:
            continue

        # Reset status so the download-worker can advance SCORED → DOWNLOADING.
        track = await session.get(Track, track_id_uuid)
        if track is None:
            continue
        track.status = TrackStatus.SCORED

        # Emit candidate.scored with the Extended candidate as the new winner.
        event = CandidateScored(
            event_id=_uuid.uuid4(),
            emitted_at=datetime.now(timezone.utc),
            emitter="system.rescore-extended",
            lane="hot",
            track_id=track_id_uuid,
            candidate_id=new_winner["id"],
            score=float(new_winner["score"]),
            confidence=1.0,
            decision="auto",
            gap_to_runner_up=0.0,
        )
        await publisher.publish(event)

        retriggered.append({
            "track_id": str(track_id_uuid),
            "artist": artist,
            "title": title,
            "old_winner": old_winner["filename"].split("\\")[-1].split("/")[-1],
            "new_winner": new_winner["filename"].split("\\")[-1].split("/")[-1],
            "score": new_winner["score"],
        })

    await session.commit()
    return RescoreResult(retriggered=len(retriggered), tracks=retriggered)
