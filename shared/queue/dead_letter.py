"""Dead-letter queue helpers: idle-message reclaim + permanent DLQ stream.

Two responsibilities, both wired up by BaseWorker:

1. `reclaim_idle()` finds messages still in the consumer-group PEL whose
   delivery to another consumer has gone stale (a crashed worker, or a
   process that lost its slot). Uses XPENDING + XCLAIM to take ownership
   into the calling consumer for re-processing.

2. `route_to_dlq()` permanently parks a poisoned event onto a parallel
   `queue:<event_type>:dlq` stream. Caller is responsible for ACKing the
   original message after this returns.
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

from redis.asyncio import Redis

from shared.queue.publisher import EventPublisher

logger = logging.getLogger("shared.queue.dead_letter")


class DeadLetterQueue:
    def __init__(self, redis: Redis, publisher: EventPublisher) -> None:
        self.redis = redis
        self.publisher = publisher

    async def reclaim_idle(
        self,
        *,
        stream: str,
        group: str,
        consumer_name: str,
        min_idle_ms: int = 60_000,
        count: int = 10,
    ) -> list[tuple[str, dict[str, str]]]:
        """Claim PEL messages idle for at least `min_idle_ms`.

        Returns the claimed (message_id, fields-dict) pairs. The caller
        re-processes them as if read from the stream.
        """
        # Don't pre-filter by idle here: xclaim's own min_idle_time check is
        # authoritative (a message that becomes "young" between the two calls
        # is correctly skipped by xclaim) and fakeredis's xpending_range
        # treats idle=0 as strict ">0", which would miss just-delivered
        # messages in tests.
        pending = await self.redis.xpending_range(
            name=stream,
            groupname=group,
            min="-",
            max="+",
            count=count,
        )
        if not pending:
            return []

        ids = [_to_str(p["message_id"]) for p in pending]
        claimed = await self.redis.xclaim(
            name=stream,
            groupname=group,
            consumername=consumer_name,
            min_idle_time=min_idle_ms,
            message_ids=ids,
        )
        result: list[tuple[str, dict[str, str]]] = []
        for entry in claimed:
            mid, fields = entry
            decoded = {_to_str(k): _to_str(v) for k, v in fields.items()}
            result.append((_to_str(mid), decoded))
        if result:
            logger.info(
                "messages_reclaimed",
                extra={
                    "stream": stream,
                    "group": group,
                    "consumer": consumer_name,
                    "count": len(result),
                },
            )
        return result

    async def route_to_dlq(
        self,
        event_type: str,
        payload: Mapping[str, Any] | str,
        reason: str,
    ) -> str:
        return await self.publisher.publish_to_dlq(event_type, payload, reason)


def _to_str(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)
