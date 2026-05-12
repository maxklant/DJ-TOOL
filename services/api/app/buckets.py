"""Dashboard queue bucket mapping.

The five frontend queue panels (Pending / In-progress / Review / Failed / Done)
are derived from `tracks.status` plus, for the Review panel, the `review_queue`
table. This module is the single source of truth for that mapping so the REST
list endpoint and the websocket fan-out filter never disagree.

Mapping rationale:
- Pending: track has been ingested but no work has started yet.
- In-progress: track is moving through hot or cold lane (including the
  hot-lane terminal `pending_enrichment`, which is "waiting on Tinder review or
  cold-lane work").
- Review: rows in `review_queue` with status `'pending'`. Track status alone
  does not signal review — scoring can land an auto-routed track at status
  `scored` while its candidate is fine, vs. needing review.
- Failed: hard-rejected or retry-exhausted.
- Done: exported (cold-lane terminal).
"""
from __future__ import annotations

from typing import Final, Literal

from db.enums import TrackStatus

Bucket = Literal["pending", "in_progress", "review", "failed", "done"]

BUCKETS: Final[tuple[Bucket, ...]] = (
    "pending",
    "in_progress",
    "review",
    "failed",
    "done",
)

STATUS_BUCKET: Final[dict[TrackStatus, Bucket]] = {
    TrackStatus.DISCOVERED: "pending",
    TrackStatus.NORMALIZED: "pending",
    TrackStatus.SEARCHING: "pending",
    TrackStatus.SCORED: "in_progress",
    TrackStatus.DOWNLOADING: "in_progress",
    TrackStatus.DOWNLOADED: "in_progress",
    TrackStatus.VALIDATING: "in_progress",
    TrackStatus.PENDING_ENRICHMENT: "in_progress",
    TrackStatus.ENRICHING: "in_progress",
    TrackStatus.FINGERPRINTED: "in_progress",
    TrackStatus.REJECTED: "failed",
    TrackStatus.FAILED_REVIEW: "failed",
    TrackStatus.EXPORTED: "done",
}


def statuses_for_bucket(bucket: Bucket) -> list[TrackStatus]:
    return [s for s, b in STATUS_BUCKET.items() if b == bucket]


__all__ = ["Bucket", "BUCKETS", "STATUS_BUCKET", "statuses_for_bucket"]
