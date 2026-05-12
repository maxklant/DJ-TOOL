"""Tests for the websocket fan-out hub.

Three things to verify without spinning up real Redis:
1. `_frame` parses a raw stream message into the wire frame the frontend
   consumes (event_type, lane, event_id, data).
2. `WebSocketHub.broadcast` sends to every registered client and drops dead
   ones.
3. `WebSocketHub.start/stop` is idempotent and cancels the pump task cleanly.

The XREAD-driven pump itself is exercised via a fake `redis.xread` that yields
canned entries; we assert the hub broadcasts them.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from app.ws.gateway import DASHBOARD_STREAMS, WebSocketHub, _frame


class _FakeWS:
    def __init__(self, fail: bool = False):
        self.sent: list[dict] = []
        self.fail = fail

    async def send_json(self, frame):
        if self.fail:
            raise RuntimeError("dead client")
        self.sent.append(frame)

    async def close(self):
        pass


class _FakeRedis:
    """Yields one canned XREAD response, then blocks forever."""

    def __init__(self, response):
        self.response = response
        self.calls = 0

    async def xread(self, streams, block, count):
        self.calls += 1
        if self.calls == 1:
            return self.response
        # subsequent calls: pretend no events arrived this tick
        await asyncio.sleep(0.05)
        return []


def test_frame_parses_payload_and_carries_envelope():
    fields = {
        "event_type": "track.discovered",
        "lane": "hot",
        "event_id": "deadbeef",
        "payload": json.dumps({"track_id": "abc", "artist": "deadmau5"}),
    }
    frame = _frame("queue:track.discovered", fields)
    assert frame["event_type"] == "track.discovered"
    assert frame["lane"] == "hot"
    assert frame["event_id"] == "deadbeef"
    assert frame["data"]["track_id"] == "abc"
    assert frame["data"]["artist"] == "deadmau5"


def test_frame_handles_missing_payload_gracefully():
    frame = _frame("queue:track.discovered", {"event_type": "track.discovered"})
    assert frame["data"] == {}


def test_frame_falls_back_to_stream_suffix_when_event_type_missing():
    frame = _frame("queue:track.discovered", {"payload": "{}"})
    assert frame["event_type"] == "track.discovered"


def test_dashboard_streams_includes_terminal_events():
    # Sanity: the dashboard cares about both lane terminals.
    assert "queue:validation.completed" in DASHBOARD_STREAMS  # hot
    assert "queue:library.exported" in DASHBOARD_STREAMS  # cold


@pytest.mark.asyncio
async def test_broadcast_sends_to_live_clients_and_drops_dead():
    hub = WebSocketHub(redis=None)
    live = _FakeWS()
    dead = _FakeWS(fail=True)
    hub._clients = {live, dead}  # type: ignore[attr-defined]

    await hub.broadcast({"event_type": "track.discovered"})

    assert live.sent == [{"event_type": "track.discovered"}]
    assert dead not in hub._clients


@pytest.mark.asyncio
async def test_hub_start_and_stop_is_idempotent():
    fake = _FakeRedis(response=[])
    hub = WebSocketHub(redis=fake, streams=("queue:test",))

    await hub.start()
    first_task = hub._task
    assert first_task is not None and not first_task.done()

    # Calling start again while the pump is alive must not double-schedule.
    await hub.start()
    assert hub._task is first_task

    await hub.stop()
    assert hub._task is None


@pytest.mark.asyncio
async def test_pump_forwards_xread_entries_to_clients():
    response = [
        (
            "queue:track.discovered",
            [
                (
                    "1700000000000-0",
                    {
                        "event_type": "track.discovered",
                        "lane": "hot",
                        "event_id": "abc",
                        "payload": json.dumps({"track_id": "t-1"}),
                    },
                )
            ],
        )
    ]
    fake = _FakeRedis(response=response)
    hub = WebSocketHub(redis=fake, streams=("queue:track.discovered",))

    ws = _FakeWS()
    hub._clients = {ws}  # type: ignore[attr-defined]

    await hub.start()
    # Give the pump one tick to drain the canned response.
    for _ in range(20):
        if ws.sent:
            break
        await asyncio.sleep(0.05)
    await hub.stop()

    assert ws.sent, "pump did not forward any frames"
    frame = ws.sent[0]
    assert frame["event_type"] == "track.discovered"
    assert frame["data"] == {"track_id": "t-1"}
