"""DLQ: reclaim idle PEL messages, route poisoned events to dlq stream."""

from __future__ import annotations

from shared.queue.consumer import EventConsumer
from shared.queue.dead_letter import DeadLetterQueue
from shared.queue.publisher import EventPublisher
from shared.queue.tests.conftest import make_track_discovered


async def test_route_to_dlq_writes_separate_stream(redis):
    publisher = EventPublisher(redis)
    dlq = DeadLetterQueue(redis, publisher)

    await dlq.route_to_dlq(
        "track.discovered",
        {"track_id": "abc", "garbage": True},
        reason="parse_failed",
    )

    entries = await redis.xrange("queue:track.discovered:dlq", min="-", max="+")
    assert len(entries) == 1
    _mid, fields = entries[0]
    assert fields["event_type"] == "track.discovered"
    assert fields["reason"] == "parse_failed"
    assert "garbage" in fields["payload"]


async def test_reclaim_idle_pulls_pending_from_other_consumer(redis):
    publisher = EventPublisher(redis)
    dlq = DeadLetterQueue(redis, publisher)

    # Publish + consumer A reads but never acks.
    a = EventConsumer(
        redis,
        event_type="track.discovered",
        group="normalization-worker",
        consumer_name="a",
    )
    b = EventConsumer(
        redis,
        event_type="track.discovered",
        group="normalization-worker",
        consumer_name="b",
    )
    await a.ensure_group()

    event = make_track_discovered()
    await publisher.publish(event)
    msgs = await a.read(count=10, block_ms=0)
    assert len(msgs) == 1

    # Consumer B reclaims with min_idle_time=0 (anything pending qualifies).
    claimed = await dlq.reclaim_idle(
        stream="queue:track.discovered",
        group="normalization-worker",
        consumer_name="b",
        min_idle_ms=0,
        count=10,
    )
    assert len(claimed) == 1
    mid, fields = claimed[0]
    assert mid == msgs[0].message_id
    assert fields["event_type"] == "track.discovered"


async def test_reclaim_idle_returns_empty_when_no_pending(redis):
    publisher = EventPublisher(redis)
    dlq = DeadLetterQueue(redis, publisher)
    consumer = EventConsumer(
        redis,
        event_type="track.discovered",
        group="normalization-worker",
        consumer_name="c1",
    )
    await consumer.ensure_group()

    claimed = await dlq.reclaim_idle(
        stream="queue:track.discovered",
        group="normalization-worker",
        consumer_name="c1",
        min_idle_ms=0,
    )
    assert claimed == []
