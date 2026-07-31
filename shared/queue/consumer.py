"""Consumer-group reader over a single event-type stream.

Each worker has a consumer group named after itself (per ARCHITECTURE.md).
Within the group, individual processes use distinct consumer names so that a
restart can XCLAIM messages left pending by a crashed instance.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import ResponseError

logger = logging.getLogger("shared.queue.consumer")

NEW_MESSAGES = ">"
PENDING_FOR_THIS_CONSUMER = "0"


@dataclass(frozen=True)
class ParsedMessage:
    """A stream message split into its envelope fields plus the raw payload.

    `payload` is the JSON string written by EventPublisher; the caller passes
    it to shared.queue.events.parse_event() to validate against a Pydantic
    model. `raw` retains the full decoded fields dict for DLQ routing of
    malformed payloads.
    """

    message_id: str
    event_type: str
    lane: str
    event_id: str
    payload: str
    raw: dict[str, str]


class EventConsumer:
    """Read messages from `queue:<event_type>` via a per-worker consumer group."""

    def __init__(
        self,
        redis: Redis,
        *,
        event_type: str,
        group: str,
        consumer_name: str,
        stream: str | None = None,
    ) -> None:
        self.redis = redis
        self.event_type = event_type
        self.group = group
        self.consumer_name = consumer_name
        self.stream = stream or f"queue:{event_type}"

    async def ensure_group(self, start_id: str = "0") -> None:
        """Idempotently create the consumer group + the underlying stream.

        Re-running is a no-op: BUSYGROUP is swallowed.
        """
        try:
            await self.redis.xgroup_create(
                name=self.stream,
                groupname=self.group,
                id=start_id,
                mkstream=True,
            )
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def read(
        self, *, count: int = 10, block_ms: int = 5_000
    ) -> list[ParsedMessage]:
        """Read NEW messages (`>`), blocking up to `block_ms`. [] on timeout."""
        result = await self.redis.xreadgroup(
            groupname=self.group,
            consumername=self.consumer_name,
            streams={self.stream: NEW_MESSAGES},
            count=count,
            block=block_ms,
        )
        return _parse(result, self.event_type)

    async def read_pending(self, *, count: int = 10) -> list[ParsedMessage]:
        """Read messages already delivered to THIS consumer that haven't been acked.

        Used by retry: a worker reading its own PEL gets back failed messages
        on subsequent ticks until they are acked or claimed elsewhere.

        Implementation: XPENDING_RANGE filtered on this consumer for the IDs,
        then XCLAIM with min_idle_time=0 to re-fetch the entry data (XCLAIM
        on a message already owned by this consumer is a no-op for ownership
        but is the portable way to round-trip the fields). XREADGROUP id=0
        would be cleaner but fakeredis 2.x doesn't return PEL entries that way.
        """
        pending = await self.redis.xpending_range(
            name=self.stream,
            groupname=self.group,
            min="-",
            max="+",
            count=count,
            consumername=self.consumer_name,
        )
        if not pending:
            return []
        ids = [_to_str(p["message_id"]) for p in pending]
        claimed = await self.redis.xclaim(
            name=self.stream,
            groupname=self.group,
            consumername=self.consumer_name,
            min_idle_time=0,
            message_ids=ids,
        )
        messages: list[ParsedMessage] = []
        for entry in claimed:
            mid, fields = entry
            decoded = {_to_str(k): _to_str(v) for k, v in fields.items()}
            messages.append(
                ParsedMessage(
                    message_id=_to_str(mid),
                    event_type=decoded.get("event_type", self.event_type),
                    lane=decoded.get("lane", ""),
                    event_id=decoded.get("event_id", ""),
                    payload=decoded.get("payload", ""),
                    raw=decoded,
                )
            )
        return messages

    async def ack(self, message_id: str) -> int:
        return await self.redis.xack(self.stream, self.group, message_id)

    async def claim_stale(self, *, min_idle_ms: int, count: int = 2000) -> int:
        """Reclaim PEL entries idle for at least `min_idle_ms` to this consumer.

        Used at worker startup: a process killed mid-tick leaves messages in
        its old consumer's PEL. Without claim, those messages sit forever (the
        new process boots with a fresh consumer name and only `>` reads
        new-to-the-group messages, not PEL of dead consumers).

        Returns the number of messages claimed. Uses Redis 6.2+ `XAUTOCLAIM`,
        which atomically scans the group's PEL and transfers ownership in one
        round trip.
        """
        try:
            result = await self.redis.xautoclaim(
                name=self.stream,
                groupname=self.group,
                consumername=self.consumer_name,
                min_idle_time=min_idle_ms,
                start_id="0-0",
                count=count,
                justid=True,
            )
        except (ResponseError, AttributeError) as exc:
            # fakeredis or pre-6.2 Redis without XAUTOCLAIM. Best-effort:
            # log and continue. The worker still functions; stale PEL just
            # has to be cleared manually.
            logger.warning(
                "claim_stale_unsupported",
                extra={"stream": self.stream, "reason": str(exc)},
            )
            return 0

        # Return shape varies across implementations:
        #   real redis-py:  (next_cursor, [claimed_ids], [deleted_ids?])
        #   fakeredis 2.x:  [claimed_ids...]  (flat list of IDs)
        # Pick the first nested list we see; if none, the whole result IS the
        # claimed list (fakeredis shape).
        if not result:
            return 0
        nested = next((x for x in result if isinstance(x, list)), None)
        claimed_ids = nested if nested is not None else list(result)
        if claimed_ids:
            logger.info(
                "claim_stale_reclaimed",
                extra={
                    "stream": self.stream,
                    "group": self.group,
                    "consumer": self.consumer_name,
                    "count": len(claimed_ids),
                    "min_idle_ms": min_idle_ms,
                },
            )
        return len(claimed_ids)


def _to_str(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)


def _parse(result: Any, default_event_type: str) -> list[ParsedMessage]:
    """Normalise XREADGROUP output into a flat list of ParsedMessage."""
    messages: list[ParsedMessage] = []
    if not result:
        return messages
    for _stream_name, entries in result:
        for message_id, fields in entries:
            decoded = {_to_str(k): _to_str(v) for k, v in fields.items()}
            messages.append(
                ParsedMessage(
                    message_id=_to_str(message_id),
                    event_type=decoded.get("event_type", default_event_type),
                    lane=decoded.get("lane", ""),
                    event_id=decoded.get("event_id", ""),
                    payload=decoded.get("payload", ""),
                    raw=decoded,
                )
            )
    return messages
