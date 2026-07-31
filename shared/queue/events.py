"""Pydantic event models for every event in EVENT_SCHEMAS.md.

Each event class declares an `EVENT_TYPE` ClassVar matching the wire-level
event type (and the Redis stream suffix: `queue:<event_type>`). The shared
envelope (event_id, emitted_at, emitter, lane) lives on `BaseEvent`.

`EVENT_REGISTRY` lets the consumer side look up the right model from the
event_type field on a stream message and validate the JSON payload.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import ClassVar, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Lane = Literal["hot", "cold"]
Decision = Literal["auto", "review", "reject"]
RetryStage = Literal["search", "download", "validation"]
ReviewReason = Literal["confidence_gap", "stage_2_inconclusive", "failed_review", "not_extended_mix"]


class MixType(str, Enum):
    EXTENDED = "Extended"
    ORIGINAL = "Original"
    CLUB = "Club"
    EDIT = "Edit"
    DJ_TOOL = "DJ Tool"
    RADIO = "Radio"
    UNKNOWN = "unknown"


class BaseEvent(BaseModel):
    """Common envelope shared by every event type.

    The `EVENT_TYPE` ClassVar is a wire-level identifier — never rename without
    an arch-revision to EVENT_SCHEMAS.md.
    """

    model_config = ConfigDict(extra="forbid")

    EVENT_TYPE: ClassVar[str]

    event_id: UUID
    emitted_at: datetime
    emitter: str
    lane: Lane

    @classmethod
    def stream_name(cls) -> str:
        return f"queue:{cls.EVENT_TYPE}"


EVENT_REGISTRY: dict[str, type[BaseEvent]] = {}


def _register(cls: type[BaseEvent]) -> type[BaseEvent]:
    EVENT_REGISTRY[cls.EVENT_TYPE] = cls
    return cls


@_register
class PlaylistImported(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "playlist.imported"

    playlist_id: UUID
    spotify_id: str
    name: str
    track_count: int
    imported_at: datetime


@_register
class TrackDiscovered(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "track.discovered"

    track_id: UUID
    playlist_id: UUID
    artist: str
    title: str
    duration_ms: int
    spotify_uri: str
    isrc: Optional[str] = None


@_register
class TrackNormalized(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "track.normalized"

    track_id: UUID
    normalized_query: str
    mix_type: MixType
    aliases: list[str] = Field(default_factory=list)


@_register
class SearchCompleted(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "search.completed"

    track_id: UUID
    candidate_count: int
    search_time_ms: int


@_register
class CandidateScored(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "candidate.scored"

    track_id: UUID
    candidate_id: UUID
    score: float
    confidence: float
    decision: Decision
    gap_to_runner_up: float


@_register
class DownloadCompleted(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "download.completed"

    track_id: UUID
    candidate_id: UUID
    path: str
    filesize: int
    hash_sha256: str


@_register
class ValidationCompleted(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "validation.completed"

    track_id: UUID
    stage: Literal[1, 2]
    valid: bool
    fake_flac: bool
    spectral_cutoff_hz: int
    bitrate: int
    suspicious: bool
    reason: Optional[str] = None


@_register
class MetadataEnriched(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "metadata.enriched"

    track_id: UUID
    bpm: float
    camelot_key: str
    waveform_path: str
    waveform_generated: bool


@_register
class FingerprintCompleted(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "fingerprint.completed"

    track_id: UUID
    chromaprint_hash: str
    duplicate_of_track_id: Optional[UUID] = None
    kept: bool


@_register
class LibraryExported(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "library.exported"

    track_id: UUID
    export_path: str
    exported_at: datetime


@_register
class RetryScheduled(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "retry.scheduled"

    track_id: UUID
    stage: RetryStage
    attempt: int
    next_attempt_at: datetime
    reason: str


@_register
class ReviewRequested(BaseEvent):
    EVENT_TYPE: ClassVar[str] = "review.requested"

    track_id: UUID
    candidate_ids: list[UUID]
    reason: ReviewReason
    queued_at: datetime


def parse_event(event_type: str, payload: str | dict) -> BaseEvent:
    """Validate `payload` against the event class registered for `event_type`.

    `payload` may be a JSON string (as stored in the stream's `payload` field)
    or an already-decoded dict. Raises ValueError for unknown event types and
    pydantic.ValidationError for malformed data.
    """
    cls = EVENT_REGISTRY.get(event_type)
    if cls is None:
        raise ValueError(f"unknown event type: {event_type}")
    if isinstance(payload, (bytes, bytearray)):
        payload = bytes(payload).decode("utf-8")
    if isinstance(payload, str):
        return cls.model_validate_json(payload)
    return cls.model_validate(payload)


__all__ = [
    "BaseEvent",
    "EVENT_REGISTRY",
    "Lane",
    "Decision",
    "RetryStage",
    "ReviewReason",
    "MixType",
    "PlaylistImported",
    "TrackDiscovered",
    "TrackNormalized",
    "SearchCompleted",
    "CandidateScored",
    "DownloadCompleted",
    "ValidationCompleted",
    "MetadataEnriched",
    "FingerprintCompleted",
    "LibraryExported",
    "RetryScheduled",
    "ReviewRequested",
    "parse_event",
]
