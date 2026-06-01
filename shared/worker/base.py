"""BaseWorker — universal contract from WORKER_CONTRACTS.md.

Subclasses declare:
    WORKER_NAME   ClassVar[str]              consumer-group name (= service name)
    INPUT_EVENT   ClassVar[type[BaseEvent]]  event class consumed
    LANE          ClassVar[Lane]             "hot" | "cold"; gear-cap key
    handle(event) async                      domain logic; raise to retry

Per-tick loop:
    1. Read this consumer's PEL, then read up to DEFAULT_BATCH new messages
       (block up to DEFAULT_BLOCK_MS) — WITHOUT holding a gear slot, so an
       idle worker blocked on an empty stream cannot starve a worker that
       has real work.
    2. If both reads came back empty, return without touching the gear lever.
    3. Acquire a gear-lever slot for LANE; if cap exceeded, sleep
       GEAR_BACKOFF_SECONDS (interruptible by stop()) and return — the
       already-read messages stay in the PEL and are picked up next tick.
    4. Process the due PEL entries, then the new messages: parse -> handle.
       Success: ack + clear retry hash. Handler exception: schedule retry;
       on exhaustion (3 attempts) push to DLQ + ack + clear. Parse failure:
       DLQ + ack (don't block stream).
    5. Release the gear slot.

Idempotency: workers MUST be safe to re-process the same event_id; replay
produces no observable side effects beyond what the first run produced.
That guarantee lives in subclass `handle()` — the base only enforces the
queue-side discipline (retry, DLQ, ack ordering).
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Callable, ClassVar, Generic, Optional, TypeVar

from redis.asyncio import Redis

from shared.queue.consumer import EventConsumer, ParsedMessage
from shared.queue.dead_letter import DeadLetterQueue
from shared.queue.events import BaseEvent, parse_event
from shared.queue.gear import GearLever, Lane
from shared.queue.publisher import EventPublisher
from shared.queue.retry import RetryScheduler

logger = logging.getLogger("shared.worker.base")

EventT = TypeVar("EventT", bound=BaseEvent)


# Backoff when a lane's gear cap is exceeded. Per DOMAIN_RULES.md:
# "A worker that finds the cap exceeded for its lane backs off and retries
# after 30 seconds."
GEAR_BACKOFF_SECONDS = 30

# Default consumer-group read sizes, sized for 500 tracks/day starting
# throughput per open-questions.md (2026-05-10 resolution).
DEFAULT_BATCH = 10
DEFAULT_BLOCK_MS = 5_000


class BaseWorker(ABC, Generic[EventT]):
    """Universal worker base. Subclasses implement `handle()` only."""

    WORKER_NAME: ClassVar[str]
    INPUT_EVENT: ClassVar[type[BaseEvent]]
    LANE: ClassVar[Lane]

    def __init__(
        self,
        redis: Redis,
        *,
        consumer_name: Optional[str] = None,
        publisher: Optional[EventPublisher] = None,
        gear: Optional[GearLever] = None,
        retry_scheduler: Optional[RetryScheduler] = None,
        dead_letter: Optional[DeadLetterQueue] = None,
        now: Callable[[], datetime] | None = None,
        batch: int = DEFAULT_BATCH,
        block_ms: int = DEFAULT_BLOCK_MS,
        gear_backoff_seconds: int = GEAR_BACKOFF_SECONDS,
    ) -> None:
        self.redis = redis
        self.consumer_name = consumer_name or _default_consumer_name()
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.publisher = publisher or EventPublisher(redis)
        self.gear = gear or GearLever(redis)
        self.retry_scheduler = retry_scheduler or RetryScheduler(redis, now=self._now)
        self.dead_letter = dead_letter or DeadLetterQueue(redis, self.publisher)
        self.consumer = EventConsumer(
            redis,
            event_type=self.INPUT_EVENT.EVENT_TYPE,
            group=self.WORKER_NAME,
            consumer_name=self.consumer_name,
        )
        self.batch = batch
        self.block_ms = block_ms
        self.gear_backoff_seconds = gear_backoff_seconds
        self._stopping = asyncio.Event()
        self._group_initialized = False

    # ------------------------------------------------------------------ public

    @abstractmethod
    async def handle(self, event: EventT) -> None:
        """Domain logic. Raise any exception to trigger the retry path."""

    async def start(self) -> None:
        await self.consumer.ensure_group()
        self._group_initialized = True

    async def stop(self) -> None:
        self._stopping.set()

    async def run(self) -> None:
        await self.start()
        while not self._stopping.is_set():
            await self._tick(block_ms=self.block_ms)

    async def run_once(self) -> int:
        """Single-pass tick used by tests; never blocks on XREADGROUP."""
        if not self._group_initialized:
            await self.start()
        return await self._tick(block_ms=0)

    # ------------------------------------------------------------------ loop

    async def _tick(self, *, block_ms: int) -> int:
        # Read BEFORE contending for a gear slot. A worker blocking on an empty
        # stream must not occupy a slot — otherwise idle workers starve the
        # workers that actually have messages to process. The gear cap then
        # genuinely limits *concurrent processing*, which is its intent.
        #
        # Messages read here are in this consumer's PEL. If the slot acquire
        # fails, they are simply left there: the next tick's read_pending picks
        # them up, and RetryScheduler.is_due() returns True for never-scheduled
        # events, so they are processed normally — no message is orphaned.
        #
        # Read pending FIRST: consumer.read() (XREADGROUP '>') adds the new
        # messages to the PEL, so reading pending afterwards would return them
        # again and double-process. Pending-first keeps the two sets disjoint.
        pending = await self.consumer.read_pending(count=self.batch)
        new_messages = await self.consumer.read(count=self.batch, block_ms=block_ms)

        if not new_messages and not pending:
            return 0

        if not await self.gear.try_acquire(self.LANE):
            logger.info(
                "gear_cap_exceeded",
                extra={"worker": self.WORKER_NAME, "lane": self.LANE},
            )
            await self._sleep_or_stop(self.gear_backoff_seconds)
            return 0

        try:
            n_pending = await self._process_pending(pending)
            for msg in new_messages:
                await self._process(msg)
                # Refresh the slot TTL between messages — a long batch
                # (e.g. 10× a 600s slskd transfer) could otherwise outlive
                # the leak-recovery TTL set by try_acquire and have the
                # slot freed out from under it.
                await self.gear.refresh(self.LANE)
            return n_pending + len(new_messages)
        finally:
            await self.gear.release(self.LANE)

    async def _process_pending_due(self) -> int:
        """Read this consumer's PEL and process entries whose backoff elapsed."""
        pending = await self.consumer.read_pending(count=self.batch)
        return await self._process_pending(pending)

    async def _process_pending(self, pending: list[ParsedMessage]) -> int:
        """Process the due entries from an already-read PEL batch."""
        if not pending:
            return 0
        processed = 0
        for msg in pending:
            if not await self.retry_scheduler.is_due(msg.event_type, msg.event_id):
                # Backoff still in flight; leave the message in PEL for a later tick.
                continue
            await self._process(msg)
            await self.gear.refresh(self.LANE)
            processed += 1
        return processed

    async def _process(self, msg: ParsedMessage) -> None:
        # Parse-stage: malformed payload → ack + DLQ. Don't block the stream.
        try:
            event = parse_event(msg.event_type, msg.payload)
        except Exception as exc:
            logger.exception(
                "event_parse_failed",
                extra={
                    "worker": self.WORKER_NAME,
                    "event_type": msg.event_type,
                    "message_id": msg.message_id,
                    "reason": str(exc),
                },
            )
            await self.dead_letter.route_to_dlq(
                msg.event_type, {"raw": msg.raw}, reason=f"parse_failed: {exc}"
            )
            await self.consumer.ack(msg.message_id)
            return

        # Handle-stage: invoke domain code.
        try:
            await self.handle(event)  # type: ignore[arg-type]
        except Exception as exc:
            await self._handle_failure(msg, event, exc)
            return

        await self.retry_scheduler.clear(msg.event_type, msg.event_id)
        await self.consumer.ack(msg.message_id)
        logger.info(
            "event_handled",
            extra={
                "worker": self.WORKER_NAME,
                "event_type": msg.event_type,
                "event_id": msg.event_id,
                "message_id": msg.message_id,
            },
        )

    async def _handle_failure(
        self,
        msg: ParsedMessage,
        event: BaseEvent,
        exc: Exception,
    ) -> None:
        decision = await self.retry_scheduler.schedule(
            event_type=msg.event_type,
            event_id=msg.event_id,
            reason=str(exc),
        )
        log_extra = {
            "worker": self.WORKER_NAME,
            "event_type": msg.event_type,
            "event_id": msg.event_id,
            "message_id": msg.message_id,
            "attempt": decision.attempt,
            "exhausted": decision.exhausted,
            "exception_type": type(exc).__name__,
        }
        if decision.exhausted:
            logger.error("event_dead_lettered", extra=log_extra, exc_info=exc)
            await self.dead_letter.route_to_dlq(
                msg.event_type,
                event.model_dump(mode="json"),
                reason=f"max_attempts: {exc}",
            )
            await self.consumer.ack(msg.message_id)
            await self.retry_scheduler.clear(msg.event_type, msg.event_id)
        else:
            # Do NOT ack — the message stays in this consumer's PEL. The next
            # tick that finds the backoff elapsed will re-process via
            # `read_pending()`.
            logger.warning("event_retry_scheduled", extra=log_extra, exc_info=exc)

    async def _sleep_or_stop(self, seconds: float) -> None:
        if seconds <= 0:
            return
        try:
            await asyncio.wait_for(self._stopping.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass


def _default_consumer_name() -> str:
    pid = os.getpid()
    host = socket.gethostname()
    return f"{host}-{pid}-{uuid.uuid4().hex[:8]}"
