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

# How long a PEL entry must be idle before startup reclaim picks it up.
# 60 s comfortably outlives a graceful restart (~5 s) while not racing
# with a live worker mid-tick on a slow batch.
STARTUP_PEL_RECLAIM_MIN_IDLE_MS = 60_000


# Heartbeat key/TTL. Each worker tick refreshes a Redis key with this TTL;
# Docker healthcheck queries the key and reports unhealthy if absent (key
# expired = worker silent for HEARTBEAT_TTL_S). Auto-restart then triggers
# via Docker's `restart: unless-stopped` policy. The 90s TTL covers the
# worst-case-non-stuck tick (slskd download timeout 60s + processing
# overhead) without lingering long on a genuinely-dead worker.
HEARTBEAT_KEY_FMT = "worker:heartbeat:{worker}"
HEARTBEAT_TTL_S = 90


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
        # Reclaim any PEL entries left by a previously-killed worker process
        # in this group. Without this, every restart strands in-flight events
        # in the old consumer's PEL forever — we hit this 4× in the
        # 2026-06 live test before adding the reclaim.
        await self.consumer.claim_stale(
            min_idle_ms=STARTUP_PEL_RECLAIM_MIN_IDLE_MS
        )
        # Mark alive immediately so Docker healthcheck sees us as up on the
        # first health probe (before the first tick fires).
        await self._heartbeat()
        self._group_initialized = True

    async def _heartbeat(self) -> None:
        """Refresh the heartbeat key so Docker healthchecks see us alive.
        Called from `start()` and on every `_tick()`; absence = silent worker
        = container restart. Best-effort: Redis errors are logged at debug
        level so a transient blip doesn't spam logs."""
        try:
            await self.redis.set(
                HEARTBEAT_KEY_FMT.format(worker=self.WORKER_NAME),
                self._now().isoformat(),
                ex=HEARTBEAT_TTL_S,
            )
        except Exception as exc:
            logger.debug(
                "heartbeat_write_failed",
                extra={"worker": self.WORKER_NAME, "error": str(exc)},
            )

    async def stop(self) -> None:
        self._stopping.set()

    async def run(self) -> None:
        await self.start()
        _reclaim_ticks = 0
        while not self._stopping.is_set():
            await self._tick(block_ms=self.block_ms)
            # Periodically re-run claim_stale to reclaim messages that were
            # orphaned by container restarts between runs. claim_stale at
            # startup only covers the initial boot; a long-running pipeline
            # with frequent restarts leaves messages stranded in dead consumer
            # PELs indefinitely. Every 60 ticks (~5 min at block_ms=5s) we
            # sweep again. min_idle_ms=120_000 (2 min) avoids stealing from
            # a live peer that's mid-tick on a slow event.
            _reclaim_ticks += 1
            if _reclaim_ticks >= 60:
                _reclaim_ticks = 0
                await self.consumer.claim_stale(
                    min_idle_ms=120_000
                )

    async def run_once(self) -> int:
        """Single-pass tick used by tests; never blocks on XREADGROUP."""
        if not self._group_initialized:
            await self.start()
        return await self._tick(block_ms=0)

    # ------------------------------------------------------------------ loop

    async def _tick(self, *, block_ms: int) -> int:
        # Refresh heartbeat at the top of every tick — even idle ticks
        # (returning early because no messages) count as "alive" so an idle
        # worker doesn't get nuked by the healthcheck.
        await self._heartbeat()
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
            # Process pending + new in parallel via asyncio.gather. Each
            # worker's handle() is responsible for its own intra-worker
            # concurrency control (download has _transfer_semaphore,
            # validation-stage2 / metadata / fingerprint have
            # _analysis_semaphore). Per-event DB sessions are opened inside
            # handle() so they don't share state across the batch.
            #
            # Without parallelism the per-event semaphores were dead code:
            # the for-loop never had more than one handle() in flight, so
            # cap=6 transfers behaved like cap=1.
            n_pending = await self._process_pending(pending)
            if new_messages:
                # Refresh the slot TTL once before the parallel fan-out so a
                # long-running batch (e.g. multiple 600s slskd transfers in
                # flight) can't outlive the leak-recovery TTL set on acquire.
                # Refreshing per-message is no longer meaningful since they
                # all run concurrently.
                await self.gear.refresh(self.LANE)
                await asyncio.gather(
                    *(self._process(msg) for msg in new_messages),
                    return_exceptions=False,
                )
            return n_pending + len(new_messages)
        finally:
            await self.gear.release(self.LANE)

    async def _process_pending_due(self) -> int:
        """Read this consumer's PEL and process entries whose backoff elapsed."""
        pending = await self.consumer.read_pending(count=self.batch)
        return await self._process_pending(pending)

    async def _process_pending(self, pending: list[ParsedMessage]) -> int:
        """Process the due entries from an already-read PEL batch in parallel.

        Each entry's backoff is checked first; only due entries fire handle().
        Same gather pattern as new_messages in _tick — per-event semaphores
        in subclass handle()s are the intra-worker concurrency control.
        """
        if not pending:
            return 0

        async def _gated(msg: ParsedMessage) -> int:
            if not await self.retry_scheduler.is_due(msg.event_type, msg.event_id):
                return 0
            await self._process(msg)
            return 1

        # Refresh once before fan-out for the same reason as _tick.
        await self.gear.refresh(self.LANE)
        results = await asyncio.gather(
            *(_gated(msg) for msg in pending),
            return_exceptions=False,
        )
        return sum(results)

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
