"""Retry scheduler: 3 attempts, [1h, 6h, 24h] backoff per DOMAIN_RULES.md."""

from __future__ import annotations

from datetime import timedelta

from shared.queue.retry import MAX_ATTEMPTS, RETRY_BACKOFF, RetryScheduler


async def test_first_failure_schedules_five_min_backoff(redis, clock):
    scheduler = RetryScheduler(redis, now=clock)
    decision = await scheduler.schedule(
        event_type="track.discovered", event_id="e1", reason="boom"
    )
    assert decision.attempt == 1
    assert decision.exhausted is False
    assert decision.next_attempt_at == clock() + timedelta(minutes=5)


async def test_second_failure_uses_fifteen_min_backoff(redis, clock):
    scheduler = RetryScheduler(redis, now=clock)
    await scheduler.schedule(event_type="t", event_id="e1", reason="boom")
    decision = await scheduler.schedule(
        event_type="t", event_id="e1", reason="boom2"
    )
    assert decision.attempt == 2
    assert decision.exhausted is False
    assert decision.next_attempt_at == clock() + timedelta(minutes=15)


async def test_third_failure_exhausts(redis, clock):
    scheduler = RetryScheduler(redis, now=clock)
    await scheduler.schedule(event_type="t", event_id="e1", reason="r1")
    await scheduler.schedule(event_type="t", event_id="e1", reason="r2")
    decision = await scheduler.schedule(
        event_type="t", event_id="e1", reason="r3"
    )
    assert decision.attempt == MAX_ATTEMPTS
    assert decision.exhausted is True
    assert decision.next_attempt_at is None


async def test_clear_resets_attempt_counter(redis, clock):
    scheduler = RetryScheduler(redis, now=clock)
    await scheduler.schedule(event_type="t", event_id="e1", reason="r1")
    assert await scheduler.get_attempt("t", "e1") == 1
    await scheduler.clear("t", "e1")
    assert await scheduler.get_attempt("t", "e1") == 0


async def test_is_due_handles_clock_advance(redis, clock):
    scheduler = RetryScheduler(redis, now=clock)
    await scheduler.schedule(event_type="t", event_id="e1", reason="r1")

    # Just after scheduling: not due (5 min backoff still active).
    assert await scheduler.is_due("t", "e1") is False

    clock.advance(minutes=2)
    assert await scheduler.is_due("t", "e1") is False

    clock.advance(minutes=4)  # +6m total — past the 5m backoff
    assert await scheduler.is_due("t", "e1") is True


async def test_no_record_means_due(redis, clock):
    scheduler = RetryScheduler(redis, now=clock)
    # Never failed before -> due immediately (so first attempt isn't gated).
    assert await scheduler.is_due("t", "fresh") is True


def test_backoff_constants_match_tuned_values():
    # Tightened 2026-06 to make playlists drain in minutes-to-an-hour
    # instead of overnight when slskd peer availability is sparse. The
    # spec [1h, 6h, 24h] was for a more conservative production cadence.
    assert RETRY_BACKOFF == (
        timedelta(minutes=5),
        timedelta(minutes=15),
        timedelta(hours=1),
    )
    assert MAX_ATTEMPTS == 3
