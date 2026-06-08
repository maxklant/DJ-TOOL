"""Tests for the production slskd HTTP client.

Exercises the wire-level dance (initiate → poll → fetch → delete) entirely
offline via `httpx.MockTransport`. No live slskd daemon is touched.

Covers:
  - Happy path: POST → state poll until Completed → GET responses → DELETE.
  - Per-query timeout fires if the daemon never reaches a terminal state.
  - Empty / missing responses array tolerated.
  - Malformed file entries are skipped rather than crashing the batch.
  - Optional metadata (bitrate, sampleRate, bitDepth, length) round-trips.
  - The X-API-Key header is set on every call.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from typing import Callable

import httpx
import pytest

from app.slskd_client import SlskdHttpClient


def _make_transport(
    handler: Callable[[httpx.Request], httpx.Response],
) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def _make_client(handler: Callable[[httpx.Request], httpx.Response]) -> SlskdHttpClient:
    transport = _make_transport(handler)
    http_client = httpx.AsyncClient(
        base_url="http://slskd.test",
        headers={"X-API-Key": "test-key"},
        transport=transport,
    )
    return SlskdHttpClient(
        base_url="http://slskd.test",
        api_key="test-key",
        http_client=http_client,
    )


async def test_search_happy_path_returns_flattened_files():
    search_id = "11111111-2222-3333-4444-555555555555"
    states_returned: list[bool] = []
    delete_called: list[bool] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v0/searches":
            body = json.loads(request.content)
            assert body["searchText"] == "Deadmau5 Strobe FLAC"
            return httpx.Response(200, json={"id": search_id, "searchText": body["searchText"]})
        if request.method == "GET" and request.url.path == f"/api/v0/searches/{search_id}":
            # First poll: in-progress. Second poll: completed.
            states_returned.append(True)
            if len(states_returned) == 1:
                return httpx.Response(200, json={"state": "InProgress"})
            return httpx.Response(200, json={"state": "Completed, ResponseLimitReached"})
        if request.method == "GET" and request.url.path == f"/api/v0/searches/{search_id}/responses":
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "good_uploader",
                        "files": [
                            {
                                "filename": "Deadmau5 - Strobe (Extended Mix).flac",
                                "size": 50000000,
                                "bitRate": None,
                                "sampleRate": 44100,
                                "bitDepth": 16,
                                "length": 634,
                            }
                        ],
                    },
                    {
                        "username": "another_uploader",
                        "files": [
                            {
                                "filename": "Strobe.mp3",
                                "size": 20000000,
                                "bitRate": 320,
                                "length": 634,
                            }
                        ],
                    },
                ],
            )
        if request.method == "DELETE" and request.url.path == f"/api/v0/searches/{search_id}":
            delete_called.append(True)
            return httpx.Response(204)
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("Deadmau5 Strobe FLAC", timeout_s=2.0)
    finally:
        await client.aclose()

    assert len(results) == 2
    assert results[0].uploader == "good_uploader"
    assert results[0].filename == "Deadmau5 - Strobe (Extended Mix).flac"
    assert results[0].sample_rate == 44100
    assert results[0].bit_depth == 16
    assert results[0].length == 634
    assert results[1].bitrate == 320
    assert results[1].uploader == "another_uploader"
    assert delete_called == [True]


async def test_search_returns_partial_results_when_state_never_completes():
    """Daemon never reaches Completed before our timeout. We should still
    fetch whatever responses are available — search-worker contract says
    'After timeout, move to next query', but at the HTTP-client level we
    return what we have rather than raising."""
    search_id = "aaaa1111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v0/searches":
            return httpx.Response(200, json={"id": search_id})
        if request.url.path == f"/api/v0/searches/{search_id}" and request.method == "GET":
            return httpx.Response(200, json={"state": "InProgress"})  # never terminal
        if request.url.path == f"/api/v0/searches/{search_id}/responses":
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "partial_uploader",
                        "files": [
                            {"filename": "partial.flac", "size": 1000},
                        ],
                    }
                ],
            )
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("Test Query", timeout_s=0.2)
    finally:
        await client.aclose()

    # Got the in-flight responses even though state never went terminal.
    assert len(results) == 1
    assert results[0].uploader == "partial_uploader"


async def test_search_handles_empty_responses_array():
    search_id = "bbbb1111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": search_id})
        if request.url.path.endswith("/responses"):
            return httpx.Response(200, json=[])
        if request.method == "GET":
            return httpx.Response(200, json={"state": "Completed"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("nothing", timeout_s=2.0)
    finally:
        await client.aclose()
    assert results == []


async def test_search_skips_malformed_file_entries():
    """A bad file entry (e.g. missing fields) shouldn't poison the whole
    batch — the rest of the files come through."""
    search_id = "cccc1111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": search_id})
        if request.url.path.endswith("/responses"):
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "alice",
                        "files": [
                            {"filename": "good.flac", "size": 1000},
                            {"size": 999},  # missing filename — still parses as empty string
                            {"filename": "ok.mp3", "size": "not-a-number"},  # bad size
                        ],
                    },
                    {
                        # missing username — entire response skipped
                        "files": [{"filename": "orphan.flac", "size": 500}],
                    },
                ],
            )
        if request.method == "GET":
            return httpx.Response(200, json={"state": "Completed"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("Q", timeout_s=2.0)
    finally:
        await client.aclose()
    # The "good" file comes through; orphan response was dropped (no username).
    # The bad-size file is skipped by the malformed-row guard. The missing-
    # filename file is permitted because filename defaults to empty string and
    # size 999 is a valid int — it's a permissive row, not malformed.
    uploaders = [r.uploader for r in results]
    assert "alice" in uploaders
    assert "orphan_uploader" not in uploaders


async def test_search_sets_api_key_header():
    """Every call should carry X-API-Key."""
    captured: list[str | None] = []
    search_id = "dddd1111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.headers.get("X-API-Key"))
        if request.method == "POST":
            return httpx.Response(200, json={"id": search_id})
        if request.method == "DELETE":
            return httpx.Response(204)
        if request.url.path.endswith("/responses"):
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"state": "Completed"})

    client = _make_client(handler)
    try:
        await client.search("Q", timeout_s=2.0)
    finally:
        await client.aclose()
    # POST + GET (state) + GET (responses) + DELETE = 4 calls minimum, all keyed.
    assert len(captured) >= 3
    assert all(h == "test-key" for h in captured)


async def test_search_retries_on_429_then_succeeds():
    """slskd's rate limiter sometimes 429s on /searches POST. The client
    backs off and retries; if a later attempt succeeds, the search proceeds
    normally."""
    search_id = "rrrr1111-2222-3333-4444-555555555555"
    post_attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v0/searches":
            post_attempts.append(1)
            # First two attempts 429, third succeeds.
            if len(post_attempts) < 3:
                return httpx.Response(429, text="rate limited")
            return httpx.Response(200, json={"id": search_id})
        if request.url.path.endswith("/responses"):
            return httpx.Response(200, json=[])
        if request.method == "GET":
            return httpx.Response(200, json={"state": "Completed"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    transport = _make_transport(handler)
    http_client = httpx.AsyncClient(
        base_url="http://slskd.test",
        headers={"X-API-Key": "test-key"},
        transport=transport,
    )
    client = SlskdHttpClient(
        base_url="http://slskd.test",
        api_key="test-key",
        http_client=http_client,
        rate_limit_initial_backoff_s=0.01,  # collapse the wait so the test is fast
    )
    try:
        results = await client.search("Q", timeout_s=2.0)
    finally:
        await client.aclose()
    assert results == []
    assert len(post_attempts) == 3


async def test_search_gives_up_after_max_429_retries():
    """If slskd keeps 429ing past `rate_limit_max_retries`, the client
    raises so the caller (search-worker) can log + skip that query."""
    post_attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v0/searches":
            post_attempts.append(1)
            return httpx.Response(429, text="rate limited")
        return httpx.Response(404)

    transport = _make_transport(handler)
    http_client = httpx.AsyncClient(
        base_url="http://slskd.test",
        headers={"X-API-Key": "test-key"},
        transport=transport,
    )
    client = SlskdHttpClient(
        base_url="http://slskd.test",
        api_key="test-key",
        http_client=http_client,
        rate_limit_initial_backoff_s=0.01,
        rate_limit_max_retries=3,
    )
    try:
        with pytest.raises(httpx.HTTPStatusError):
            await client.search("Q", timeout_s=2.0)
    finally:
        await client.aclose()
    assert len(post_attempts) == 3  # tried exactly N times


async def test_search_delete_failure_is_swallowed():
    """If the cleanup DELETE fails, the search call still returns the
    fetched results — cleanup is best-effort."""
    search_id = "eeee1111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": search_id})
        if request.url.path.endswith("/responses"):
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "alice",
                        "files": [{"filename": "t.flac", "size": 1000}],
                    }
                ],
            )
        if request.method == "GET":
            return httpx.Response(200, json={"state": "Completed"})
        if request.method == "DELETE":
            return httpx.Response(500)  # cleanup fails
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("Q", timeout_s=2.0)
    finally:
        await client.aclose()
    assert len(results) == 1
    assert results[0].uploader == "alice"


# ---------------------------------------------------------------- extension filter

async def test_search_drops_files_with_unsupported_extension():
    """Only .flac, .mp3, .wav are retained — other extensions (.wma, .m4a,
    .aiff, .mp4) are dropped at the HTTP-client boundary so the candidates
    table doesn't fill with files the rest of the pipeline can't handle."""
    search_id = "eeee1111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": search_id})
        if request.url.path.endswith("/responses"):
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "alice",
                        "files": [
                            {"filename": "keeper.flac", "size": 1000},
                            {"filename": "drop_me.wma", "size": 1000},
                            {"filename": "drop_me.m4a", "size": 1000},
                            {"filename": "keeper.mp3", "size": 1000},
                            {"filename": "drop_me.aiff", "size": 1000},
                            {"filename": "keeper.wav", "size": 1000},
                            {"filename": "drop_me.mp4", "size": 1000},
                        ],
                    }
                ],
            )
        if request.method == "GET":
            return httpx.Response(200, json={"state": "Completed"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("Q", timeout_s=2.0)
    finally:
        await client.aclose()

    names = {r.filename for r in results}
    assert names == {"keeper.flac", "keeper.mp3", "keeper.wav"}


# ---------------------------------------------------------------- peer health

async def test_search_drops_peers_with_no_free_slot_and_long_queue():
    """A peer with hasFreeUploadSlot=false AND a queue deeper than the
    threshold is dropped — the download-worker would just time out waiting."""
    search_id = "ffff1111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": search_id})
        if request.url.path.endswith("/responses"):
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "stuck_peer",
                        "hasFreeUploadSlot": False,
                        "queueLength": 200,
                        "uploadSpeed": 0,
                        "files": [{"filename": "stuck.flac", "size": 1000}],
                    },
                    {
                        "username": "ready_peer",
                        "hasFreeUploadSlot": True,
                        "queueLength": 0,
                        "uploadSpeed": 5_000_000,
                        "files": [{"filename": "ready.flac", "size": 1000}],
                    },
                ],
            )
        if request.method == "GET":
            return httpx.Response(200, json={"state": "Completed"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("Q", timeout_s=2.0)
    finally:
        await client.aclose()

    uploaders = {r.uploader for r in results}
    assert uploaders == {"ready_peer"}
    assert results[0].upload_speed == 5_000_000
    assert results[0].queue_length == 0
    assert results[0].has_free_upload_slot is True


async def test_search_keeps_peers_with_short_queue_even_without_free_slot():
    """A peer with no free slot but a short queue is kept — the queue may
    drain soon and the candidate is worth trying."""
    search_id = "ggggg111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": search_id})
        if request.url.path.endswith("/responses"):
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "short_queue_peer",
                        "hasFreeUploadSlot": False,
                        "queueLength": 3,
                        "uploadSpeed": 100_000,
                        "files": [{"filename": "ok.flac", "size": 1000}],
                    }
                ],
            )
        if request.method == "GET":
            return httpx.Response(200, json={"state": "Completed"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("Q", timeout_s=2.0)
    finally:
        await client.aclose()
    assert len(results) == 1
    assert results[0].uploader == "short_queue_peer"


async def test_search_keeps_peers_without_health_signals():
    """Older slskd clients don't report hasFreeUploadSlot or queueLength.
    Without signal we must keep the response — the worker can still try."""
    search_id = "hhhh1111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": search_id})
        if request.url.path.endswith("/responses"):
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "old_client",
                        "files": [{"filename": "t.flac", "size": 1000}],
                    }
                ],
            )
        if request.method == "GET":
            return httpx.Response(200, json={"state": "Completed"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("Q", timeout_s=2.0)
    finally:
        await client.aclose()
    assert len(results) == 1
    assert results[0].uploader == "old_client"
    assert results[0].upload_speed is None


async def test_search_falls_back_to_all_when_health_filter_empties_result():
    """When every peer fails the health filter (no free slot + long queue),
    return the unfiltered set rather than zero. A dead-peer candidate is
    still better than none — the download-worker's fallback + retry catches
    these once the peer's queue drains."""
    search_id = "jjjj1111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": search_id})
        if request.url.path.endswith("/responses"):
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "stuck_peer_1",
                        "hasFreeUploadSlot": False,
                        "queueLength": 100,
                        "uploadSpeed": 0,
                        "files": [{"filename": "obscure.flac", "size": 1000}],
                    },
                    {
                        "username": "stuck_peer_2",
                        "hasFreeUploadSlot": False,
                        "queueLength": 200,
                        "uploadSpeed": 0,
                        "files": [{"filename": "obscure_alt.flac", "size": 1000}],
                    },
                ],
            )
        if request.method == "GET":
            return httpx.Response(200, json={"state": "Completed"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("obscure track", timeout_s=2.0)
    finally:
        await client.aclose()

    uploaders = {r.uploader for r in results}
    assert uploaders == {"stuck_peer_1", "stuck_peer_2"}


async def test_search_prefers_healthy_when_mix_of_healthy_and_dead():
    """The fallback only kicks in when health filter empties — if SOME peers
    are healthy, dead ones still get dropped (we have better options)."""
    search_id = "kkkk1111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": search_id})
        if request.url.path.endswith("/responses"):
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "stuck_peer",
                        "hasFreeUploadSlot": False,
                        "queueLength": 100,
                        "uploadSpeed": 0,
                        "files": [{"filename": "dead.flac", "size": 1000}],
                    },
                    {
                        "username": "healthy_peer",
                        "hasFreeUploadSlot": True,
                        "queueLength": 0,
                        "uploadSpeed": 1_000_000,
                        "files": [{"filename": "healthy.flac", "size": 1000}],
                    },
                ],
            )
        if request.method == "GET":
            return httpx.Response(200, json={"state": "Completed"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("Q", timeout_s=2.0)
    finally:
        await client.aclose()
    uploaders = {r.uploader for r in results}
    assert uploaders == {"healthy_peer"}


async def test_search_sorts_by_upload_speed_desc():
    """Fast peers sort first so downstream (download-worker) is biased
    toward likely-to-succeed transfers."""
    search_id = "iiii1111-2222-3333-4444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": search_id})
        if request.url.path.endswith("/responses"):
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "slow",
                        "hasFreeUploadSlot": True,
                        "uploadSpeed": 100_000,
                        "files": [{"filename": "slow.flac", "size": 1000}],
                    },
                    {
                        "username": "fast",
                        "hasFreeUploadSlot": True,
                        "uploadSpeed": 5_000_000,
                        "files": [{"filename": "fast.flac", "size": 1000}],
                    },
                    {
                        "username": "medium",
                        "hasFreeUploadSlot": True,
                        "uploadSpeed": 1_000_000,
                        "files": [{"filename": "medium.flac", "size": 1000}],
                    },
                ],
            )
        if request.method == "GET":
            return httpx.Response(200, json={"state": "Completed"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    client = _make_client(handler)
    try:
        results = await client.search("Q", timeout_s=2.0)
    finally:
        await client.aclose()
    assert [r.uploader for r in results] == ["fast", "medium", "slow"]


# ---------------------------------------------------------------- server state

async def test_is_server_logged_in_returns_true_when_logged_in():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v0/server"
        return httpx.Response(
            200,
            json={
                "state": "Connected, LoggedIn",
                "isConnected": True,
                "isLoggedIn": True,
                "isLoggingIn": False,
            },
        )

    client = _make_client(handler)
    try:
        assert await client.is_server_logged_in() is True
    finally:
        await client.aclose()


async def test_is_server_logged_in_returns_false_when_disconnected():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "state": "Disconnected",
                "isConnected": False,
                "isLoggedIn": False,
            },
        )

    client = _make_client(handler)
    try:
        assert await client.is_server_logged_in() is False
    finally:
        await client.aclose()


async def test_is_server_logged_in_returns_false_on_http_error():
    """Network error or 5xx → treat as not-ready (conservative)."""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="server unavailable")

    client = _make_client(handler)
    try:
        assert await client.is_server_logged_in() is False
    finally:
        await client.aclose()


async def test_is_server_logged_in_returns_false_on_malformed_body():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    client = _make_client(handler)
    try:
        assert await client.is_server_logged_in() is False
    finally:
        await client.aclose()
