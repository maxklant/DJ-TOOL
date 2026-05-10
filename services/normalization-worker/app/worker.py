"""normalization-worker — first real BaseWorker subclass.

Consumes `track.discovered`, applies the deterministic normalization rules
from `shared.normalization`, persists `tracks.normalized_name`, advances the
track's status to `normalized`, and emits `track.normalized` with the
canonical query, mix type, and search aliases for the search-worker.

Idempotency strategy:

The output `track.normalized` event_id is derived from the input event_id via
`uuid5` over a stable namespace, so re-handling the same `track.discovered`
(BaseWorker retries, manual replay, etc.) emits the *same* event_id every
time. Downstream consumers can dedup on `event_id`. The DB updates are
naturally idempotent — the same deterministic query string is written every
time and the status transition `discovered -> normalized` is a no-op when
already past `normalized`.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Callable, ClassVar, Optional

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.enums import TrackStatus
from db.models import Track
from shared.normalization import detect_mix_type, generate_aliases, normalize_query
from shared.queue.events import BaseEvent, TrackDiscovered, TrackNormalized
from shared.worker.base import BaseWorker

logger = logging.getLogger("normalization-worker")


# Stable namespace for `uuid5(NS, "track.normalized:<input_event_id>")`.
# Generated once and frozen. Changing it would break downstream event_id
# dedup, so treat it like a wire identifier.
NORMALIZATION_NAMESPACE = uuid.UUID("a3f0b7c1-d8e2-4f5a-9c6b-1e2d3a4b5c6d")


def derive_normalized_event_id(input_event_id: uuid.UUID) -> uuid.UUID:
    """Deterministically derive the `track.normalized.event_id` from the
    `track.discovered.event_id`. Same input → same output, every time."""
    return uuid.uuid5(NORMALIZATION_NAMESPACE, f"track.normalized:{input_event_id}")


class NormalizationWorker(BaseWorker[TrackDiscovered]):
    WORKER_NAME: ClassVar[str] = "normalization-worker"
    INPUT_EVENT: ClassVar[type[BaseEvent]] = TrackDiscovered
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
        # Tests inject a sessionmaker bound to a SAVEPOINT-scoped connection.
        # In production the entry point passes db.session.get_sessionmaker().
        self._sessionmaker = sessionmaker

    async def handle(self, event: TrackDiscovered) -> None:
        normalized_query = normalize_query(event.artist, event.title)
        mix_type = detect_mix_type(event.title)
        aliases = generate_aliases(event.artist, event.title, mix_type)

        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()
        session = sessionmaker()
        try:
            track = await session.get(Track, event.track_id)
            if track is None:
                # Surfacing as LookupError lets BaseWorker route to retry/DLQ
                # rather than swallowing a real data-integrity issue.
                raise LookupError(
                    f"track {event.track_id} not found in DB for normalization"
                )
            track.normalized_name = normalized_query
            if track.status == TrackStatus.DISCOVERED:
                track.status = TrackStatus.NORMALIZED
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

        out = TrackNormalized(
            event_id=derive_normalized_event_id(event.event_id),
            emitted_at=self._now(),
            emitter=self.WORKER_NAME,
            lane="hot",
            track_id=event.track_id,
            normalized_query=normalized_query,
            mix_type=mix_type,
            aliases=aliases,
        )
        await self.publisher.publish(out)
        logger.info(
            "track_normalized",
            extra={
                "track_id": str(event.track_id),
                "input_event_id": str(event.event_id),
                "output_event_id": str(out.event_id),
                "mix_type": mix_type.value,
                "alias_count": len(aliases),
            },
        )


def _resolve_default_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Lazy import so unit tests that inject a sessionmaker don't pay the
    settings/engine bootstrap cost (and don't fail when DATABASE_URL is unset)."""
    from db.session import get_sessionmaker

    return get_sessionmaker()
