"""Websocket fan-out for the dashboard.

The dashboard opens `WS /ws`. The api-service tails the small set of Redis
streams that drive UI panels and broadcasts each new event to every connected
client. The frontend uses these notifications as a cache-invalidation signal
for the TanStack Query keys, not as the source of truth (the REST endpoints
remain authoritative).

Design choices:

- Pull-based, not push: the hub tails streams with `XREAD BLOCK ...`. This
  avoids redis-py pub/sub complexity and reuses the consumer-group-free stream
  reader already present in the codebase, but at the api-service we use the
  simpler approach of "consume from `$` (latest) without persisting a position"
  because the dashboard treats events as ephemeral signals — a missed event is
  recovered by the periodic refetch behavior of TanStack Query.

- One tailer goroutine per process, fan-out via in-memory subscriber set. The
  api-service is a single process (V1, single-machine); no cross-process
  coordination is needed.

- Frame shape: `{"event_type": str, "lane": str, "event_id": str, "data": {...}}`.
  `data` is the parsed JSON payload field as already written by EventPublisher.

The hub is asyncio-only and not test-coverage-critical to wire-protocol depth.
Unit tests cover routing/parsing on a fake stream tailer; integration with
real Redis stays out-of-scope for chain-10 unit tests.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Final, Iterable, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

logger = logging.getLogger("app.ws.gateway")

# The exact streams the dashboard cares about. New event types added later
# (e.g. Chain 11 Tinder review events) extend this tuple.
DASHBOARD_STREAMS: Final[tuple[str, ...]] = (
    "queue:track.discovered",
    "queue:track.normalized",
    "queue:search.completed",
    "queue:candidate.scored",
    "queue:download.completed",
    "queue:validation.completed",
    "queue:metadata.enriched",
    "queue:fingerprint.completed",
    "queue:library.exported",
    "queue:review.requested",
    "queue:retry.scheduled",
)


def _frame(stream: str, fields: dict[str, Any]) -> dict[str, Any]:
    """Translate a raw stream message into the wire frame the frontend sees."""
    payload_raw = fields.get("payload")
    try:
        data = json.loads(payload_raw) if payload_raw else {}
    except json.JSONDecodeError:
        data = {"_raw": payload_raw}
    return {
        "event_type": fields.get("event_type") or stream.removeprefix("queue:"),
        "lane": fields.get("lane"),
        "event_id": fields.get("event_id"),
        "data": data,
    }


class StreamTailer:
    """Async iterator over new entries across a set of Redis streams.

    Yields `(stream, fields_dict)` tuples in arrival order. Each iteration is
    a single XREAD BLOCK call against all streams starting at `$` (latest).

    The tailer is restart-safe: it does not persist offsets — on reconnect it
    resumes from "now". Missed events during downtime are not replayed; the
    dashboard's REST refetch reconciles state.
    """

    def __init__(self, redis, streams: Iterable[str], *, block_ms: int = 5000) -> None:
        self.redis = redis
        self.streams = tuple(streams)
        self.block_ms = block_ms
        # last-id per stream, kept in memory across XREAD calls
        self._cursors: dict[str, str] = {s: "$" for s in self.streams}

    async def __aiter__(self):
        while True:
            try:
                resp = await self.redis.xread(
                    streams=self._cursors,
                    block=self.block_ms,
                    count=64,
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("xread_failed; backing off")
                await asyncio.sleep(1.0)
                continue
            if not resp:
                continue
            for stream, entries in resp:
                stream_name = stream.decode() if isinstance(stream, bytes) else stream
                for entry_id, fields in entries:
                    eid = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
                    self._cursors[stream_name] = eid
                    decoded = {
                        (k.decode() if isinstance(k, bytes) else k):
                        (v.decode() if isinstance(v, bytes) else v)
                        for k, v in fields.items()
                    }
                    yield stream_name, decoded


class WebSocketHub:
    """In-memory subscriber set + tailer pump.

    `start()` launches the background tailer task. `stop()` cancels it.
    `connect(ws)` / `disconnect(ws)` register/unregister a live client. The
    pump broadcasts every framed event to every live client; dead sends are
    swallowed and the client is dropped.
    """

    def __init__(self, redis, streams: Iterable[str] = DASHBOARD_STREAMS) -> None:
        self.redis = redis
        self.streams = tuple(streams)
        self._clients: set[WebSocket] = set()
        self._task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._pump(), name="ws_hub_pump")
            logger.info("ws_hub_started", extra={"streams": self.streams})

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        async with self._lock:
            for ws in list(self._clients):
                try:
                    await ws.close()
                except Exception:
                    pass
            self._clients.clear()
        logger.info("ws_hub_stopped")

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._clients.add(ws)
        logger.info("ws_client_connected", extra={"clients": len(self._clients)})

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(ws)
        logger.info("ws_client_disconnected", extra={"clients": len(self._clients)})

    async def broadcast(self, frame: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        async with self._lock:
            clients = list(self._clients)
        for ws in clients:
            try:
                await ws.send_json(frame)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._clients.discard(ws)

    async def _pump(self) -> None:
        tailer = StreamTailer(self.redis, self.streams)
        async for stream, fields in tailer:
            frame = _frame(stream, fields)
            await self.broadcast(frame)


def register_ws_routes(app: FastAPI) -> None:
    """Wire `WS /ws` against the hub created during app startup."""

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        hub: WebSocketHub = app.state.ws_hub
        await hub.connect(ws)
        try:
            while True:
                # Frontend may or may not send messages (ping/pong is enough);
                # if it does, ignore the content.
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            await hub.disconnect(ws)
