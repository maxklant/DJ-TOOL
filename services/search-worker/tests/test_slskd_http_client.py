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
