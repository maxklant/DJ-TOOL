"""XADD-based publisher for typed events and the parallel DLQ stream.

Stream cap rationale:
    DEFAULT_MAXLEN=10_000 chosen for the 500 tracks/day starting throughput
    resolved 2026-05-10 in open-questions.md. Hot-lane events emit ~1-3 per
    track per stage = ~1500/day per stream worst case; 10k MAXLEN gives ~1
    week of replayable history per stream for incident recovery.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Mapping

from redis.asyncio import Redis

from shared.queue.events import BaseEvent

logger = logging.getLogger("shared.queue.publisher")

DEFAULT_MAXLEN = 10_000


class EventPublisher:
    """Publish typed events to Redis streams (`queue:<event_type>`).

    The wire layout is:
        XADD queue:<event_type> *
            event_type=<str>  lane=<hot|cold>  event_id=<uuid>  payload=<json>

    `event_type` and `lane` are duplicated as top-level stream fields so a DLQ
    or admin reader can filter without parsing the JSON payload.
    """

    def __init__(self, redis: Redis, *, maxlen: int = DEFAULT_MAXLEN) -> None:
        self.redis = redis
        self.maxlen = maxlen

    async def publish(self, event: BaseEvent) -> str:
        stream = event.stream_name()
        fields = {
            "event_type": event.EVENT_TYPE,
            "lane": event.lane,
            "event_id": str(event.event_id),
            "payload": event.model_dump_json(),
        }
        message_id = await self.redis.xadd(
            stream,
            fields,
            maxlen=self.maxlen,
            approximate=True,
        )
        message_id_str = _to_str(message_id)
        logger.info(
            "event_published",
            extra={
                "event_type": event.EVENT_TYPE,
                "event_id": str(event.event_id),
                "lane": event.lane,
                "stream": stream,
                "message_id": message_id_str,
            },
        )
        return message_id_str

    async def publish_to_dlq(
        self,
        event_type: str,
        payload: Mapping[str, Any] | str,
        reason: str,
    ) -> str:
        """Push a poisoned message onto the parallel DLQ stream.

        DLQ is separate from the live stream so admin tooling can drain or
        replay it independently of normal worker consumption.
        """
        stream = f"queue:{event_type}:dlq"
        if isinstance(payload, (bytes, bytearray)):
            payload_json = bytes(payload).decode("utf-8")
        elif isinstance(payload, str):
            payload_json = payload
        else:
            payload_json = json.dumps(dict(payload), default=str)
        message_id = await self.redis.xadd(
            stream,
            {
                "event_type": event_type,
                "reason": reason,
                "payload": payload_json,
            },
            maxlen=self.maxlen,
            approximate=True,
        )
        message_id_str = _to_str(message_id)
        logger.warning(
            "event_dead_lettered",
            extra={
                "event_type": event_type,
                "stream": stream,
                "reason": reason,
                "message_id": message_id_str,
            },
        )
        return message_id_str


def _to_str(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)
