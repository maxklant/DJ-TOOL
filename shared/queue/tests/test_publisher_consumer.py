"""Publisher + consumer + ack happy path."""

from __future__ import annotations

import pytest

from shared.queue.consumer import EventConsumer
from shared.queue.events import parse_event
from shared.queue.publisher import EventPublisher
from shared.queue.tests.conftest import (
    make_playlist_imported,
    make_track_discovered,
    make_track_normalized,
)


async def test_publish_then_consume_and_ack(redis):
    publisher = EventPublisher(redis)
    consumer = EventConsumer(
        redis,
        event_type="track.discovered",
        group="normalization-worker",
        consumer_name="c1",
    )
    await consumer.ensure_group()

    event = make_track_discovered()
    message_id = await publisher.publish(event)
    assert message_id  # non-empty stream id

    msgs = await consumer.read(count=10, block_ms=0)
    assert len(msgs) == 1
    parsed = msgs[0]
    assert parsed.event_type == "track.discovered"
    assert parsed.lane == "hot"
    assert parsed.event_id == str(event.event_id)

    decoded = parse_event(parsed.event_type, parsed.payload)
    assert decoded == event

    await consumer.ack(parsed.message_id)

    # PEL should now be empty for this consumer.
    pending = await consumer.read_pending(count=10)
    assert pending == []


async def test_ensure_group_is_idempotent(redis):
    consumer = EventConsumer(
        redis,
        event_type="track.discovered",
        group="normalization-worker",
        consumer_name="c1",
    )
    await consumer.ensure_group()
    await consumer.ensure_group()  # BUSYGROUP must be swallowed


async def test_each_event_type_routes_to_its_own_stream(redis):
    publisher = EventPublisher(redis)
    pl = make_playlist_imported()
    td = make_track_discovered()
    tn = make_track_normalized()
    await publisher.publish(pl)
    await publisher.publish(td)
    await publisher.publish(tn)

    assert await redis.xlen("queue:playlist.imported") == 1
    assert await redis.xlen("queue:track.discovered") == 1
    assert await redis.xlen("queue:track.normalized") == 1


async def test_unacked_message_returns_via_read_pending(redis):
    publisher = EventPublisher(redis)
    consumer = EventConsumer(
        redis,
        event_type="track.discovered",
        group="normalization-worker",
        consumer_name="c1",
    )
    await consumer.ensure_group()

    event = make_track_discovered()
    await publisher.publish(event)
    first = await consumer.read(count=10, block_ms=0)
    assert len(first) == 1

    # No ack -> still in this consumer's PEL.
    pending = await consumer.read_pending(count=10)
    assert len(pending) == 1
    assert pending[0].message_id == first[0].message_id


async def test_publish_to_dlq_uses_dlq_stream(redis):
    publisher = EventPublisher(redis)
    await publisher.publish_to_dlq(
        "track.discovered",
        {"raw": "garbage"},
        reason="parse_failed: bad json",
    )
    assert await redis.xlen("queue:track.discovered:dlq") == 1
    assert await redis.exists("queue:track.discovered") == 0
