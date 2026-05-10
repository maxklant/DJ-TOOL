"""BaseWorker end-to-end: parse, retry, DLQ after 3 attempts, gear gate, parse failure."""

from __future__ import annotations

from typing import ClassVar
from uuid import uuid4

import pytest

from shared.queue.events import BaseEvent, TrackDiscovered
from shared.queue.gear import GEAR_CAPS, GearLever
from shared.queue.publisher import EventPublisher
from shared.queue.retry import MAX_ATTEMPTS, RetryScheduler
from shared.queue.tests.conftest import make_track_discovered
from shared.worker.base import BaseWorker


class CountingWorker(BaseWorker[TrackDiscovered]):
    WORKER_NAME: ClassVar[str] = "normalization-worker"
    INPUT_EVENT: ClassVar[type[BaseEvent]] = TrackDiscovered
    LANE: ClassVar[str] = "hot"

    def __init__(self, *args, fail_times: int = 0, **kwargs):
        super().__init__(*args, **kwargs)
        self.handled: list[TrackDiscovered] = []
        self.fail_times = fail_times
        self.fail_count = 0

    async def handle(self, event: TrackDiscovered) -> None:
        if self.fail_count < self.fail_times:
            self.fail_count += 1
            raise RuntimeError(f"forced failure #{self.fail_count}")
        self.handled.append(event)


async def test_happy_path_handles_event_and_acks(redis, clock):
    publisher = EventPublisher(redis)
    worker = CountingWorker(redis, now=clock, gear_backoff_seconds=0)

    event = make_track_discovered()
    await publisher.publish(event)

    n = await worker.run_once()
    assert n == 1
    assert len(worker.handled) == 1
    assert worker.handled[0].event_id == event.event_id

    # PEL is empty after ack.
    pending = await worker.consumer.read_pending(count=10)
    assert pending == []
    # Retry hash never written.
    assert (
        await redis.exists(
            RetryScheduler.key("track.discovered", str(event.event_id))
        )
        == 0
    )


async def test_handler_failure_schedules_retry_and_keeps_pel(redis, clock):
    publisher = EventPublisher(redis)
    worker = CountingWorker(
        redis, now=clock, gear_backoff_seconds=0, fail_times=99
    )

    event = make_track_discovered()
    await publisher.publish(event)

    await worker.run_once()
    assert worker.fail_count == 1

    # Message remains in PEL (not acked).
    pending = await worker.consumer.read_pending(count=10)
    assert len(pending) == 1
    # Retry hash exists with attempt=1.
    attempt = await worker.retry_scheduler.get_attempt(
        "track.discovered", str(event.event_id)
    )
    assert attempt == 1


async def test_three_failures_dead_letter(redis, clock):
    """Per WORKER_CONTRACTS.md / DOMAIN_RULES.md: dead-letter after 3 attempts."""
    publisher = EventPublisher(redis)
    worker = CountingWorker(
        redis, now=clock, gear_backoff_seconds=0, fail_times=99
    )

    event = make_track_discovered()
    await publisher.publish(event)

    # Failure 1 — schedules 1h retry.
    await worker.run_once()
    assert worker.fail_count == 1
    assert await redis.xlen("queue:track.discovered:dlq") == 0

    # Advance past 1h backoff so the pending message is "due".
    clock.advance(hours=1, minutes=1)
    # Failure 2 — schedules 6h retry.
    await worker.run_once()
    assert worker.fail_count == 2
    assert await redis.xlen("queue:track.discovered:dlq") == 0

    # Advance past 6h backoff.
    clock.advance(hours=6, minutes=1)
    # Failure 3 — exhausts -> DLQ.
    await worker.run_once()
    assert worker.fail_count == MAX_ATTEMPTS

    # DLQ has the event; PEL empty; retry hash cleared.
    assert await redis.xlen("queue:track.discovered:dlq") == 1
    pending = await worker.consumer.read_pending(count=10)
    assert pending == []
    attempt_after = await worker.retry_scheduler.get_attempt(
        "track.discovered", str(event.event_id)
    )
    assert attempt_after == 0


async def test_pending_skipped_when_backoff_not_elapsed(redis, clock):
    publisher = EventPublisher(redis)
    worker = CountingWorker(
        redis, now=clock, gear_backoff_seconds=0, fail_times=99
    )

    event = make_track_discovered()
    await publisher.publish(event)
    await worker.run_once()  # fail #1, backoff=1h
    assert worker.fail_count == 1

    # Backoff not elapsed → pending message should NOT be re-processed.
    clock.advance(minutes=15)
    n = await worker.run_once()
    assert worker.fail_count == 1  # still
    assert n == 0


async def test_gear_quiet_blocks_a_second_concurrent_hot_worker(redis, clock):
    """system:gear=quiet, hot cap=1; one slot held -> worker tick returns 0."""
    publisher = EventPublisher(redis)
    lever = GearLever(redis)
    await lever.set_gear("quiet")
    assert GEAR_CAPS["quiet"]["hot"] == 1

    # Hold the only slot.
    assert await lever.try_acquire("hot") is True

    worker = CountingWorker(redis, gear=lever, now=clock, gear_backoff_seconds=0)
    event = make_track_discovered()
    await publisher.publish(event)

    # Worker tick should NOT process anything because the cap is exhausted.
    n = await worker.run_once()
    assert n == 0
    assert worker.handled == []

    # Release the held slot; the next tick succeeds.
    await lever.release("hot")
    n2 = await worker.run_once()
    assert n2 == 1
    assert len(worker.handled) == 1


async def test_malformed_payload_dead_letters_immediately(redis, clock):
    """Invalid payload -> ack + DLQ; do not block the stream (per universal contract)."""
    worker = CountingWorker(redis, now=clock, gear_backoff_seconds=0)
    await worker.start()

    # Inject a payload whose `payload` JSON does not validate against the model.
    await redis.xadd(
        "queue:track.discovered",
        {
            "event_type": "track.discovered",
            "lane": "hot",
            "event_id": str(uuid4()),
            "payload": "{not valid json",
        },
    )

    n = await worker.run_once()
    assert n == 1
    # The message was acked (PEL empty) and the DLQ stream got the raw fields.
    pending = await worker.consumer.read_pending(count=10)
    assert pending == []
    assert await redis.xlen("queue:track.discovered:dlq") == 1
    # Handler was never called.
    assert worker.handled == []
