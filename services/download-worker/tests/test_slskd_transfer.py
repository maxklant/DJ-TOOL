"""SlskdHttpTransferClient tests using httpx.MockTransport.

Exercises the wire-level dance: POST → poll → return path. The mock
transport asserts what slskd sees AND controls what it returns.
"""
from __future__ import annotations

import json
from typing import Callable

import httpx
import pytest

from app.slskd_transfer import (
    SlskdHttpTransferClient,
    SlskdTransferError,
)


# ---------------------------------------------------------------- mock helpers

def _mock_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> httpx.AsyncClient:
    """Build an httpx.AsyncClient with a MockTransport routing every request
    through `handler`."""
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(
        transport=transport,
        base_url="http://slskd.test",
        headers={"X-API-Key": "test-key"},
    )


def _success_handler(
    *,
    succeeded_after_polls: int = 1,
    local_filename: str = "/downloads/uploader/song.flac",
):
    """Build a handler that:
       - accepts the initiate POST
       - returns InProgress for the first `succeeded_after_polls - 1` GETs
       - then returns Succeeded with `localFilename` set
    """
    state = {"poll_count": 0}

    def _handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and "/transfers/downloads/" in req.url.path:
            return httpx.Response(200, json={"ok": True})
        if req.method == "GET" and "/transfers/downloads/" in req.url.path:
            state["poll_count"] += 1
            done = state["poll_count"] >= succeeded_after_polls
            return httpx.Response(
                200,
                json=[
                    {
                        "filename": "uploader/song.flac",
                        "state": (
                            "Completed, Succeeded" if done else "InProgress"
                        ),
                        "localFilename": local_filename if done else None,
                    }
                ],
            )
        return httpx.Response(404)

    return _handler, state


# ---------------------------------------------------------------- tests

class TestSlskdHttpTransferClient:

    async def test_construction_requires_base_url(self) -> None:
        with pytest.raises(ValueError):
            SlskdHttpTransferClient(base_url="", api_key="k")

    async def test_download_returns_local_path_on_success(self) -> None:
        handler, _ = _success_handler(
            local_filename="/downloads/uploader/song.flac"
        )
        client = SlskdHttpTransferClient(
            base_url="http://slskd.test",
            api_key="k",
            http_client=_mock_client(handler),
            poll_interval_s=0.0,
        )
        path = await client.download(
            uploader="uploader",
            filename="song.flac",
            size=12345,
            timeout_s=10.0,
        )
        from pathlib import Path
        assert path == Path("/downloads/uploader/song.flac")
        await client.aclose()

    async def test_download_polls_until_succeeded(self) -> None:
        handler, state = _success_handler(succeeded_after_polls=3)
        client = SlskdHttpTransferClient(
            base_url="http://slskd.test",
            api_key="k",
            http_client=_mock_client(handler),
            poll_interval_s=0.0,
        )
        await client.download(
            uploader="uploader", filename="song.flac", size=0, timeout_s=10.0
        )
        assert state["poll_count"] == 3
        await client.aclose()

    async def test_download_raises_on_errored_state(self) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST":
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(
                200,
                json=[
                    {
                        "filename": "song.flac",
                        "state": "Completed, Errored",
                        "localFilename": None,
                    }
                ],
            )

        client = SlskdHttpTransferClient(
            base_url="http://slskd.test",
            api_key="k",
            http_client=_mock_client(handler),
            poll_interval_s=0.0,
        )
        with pytest.raises(SlskdTransferError):
            await client.download(
                uploader="uploader",
                filename="song.flac",
                size=0,
                timeout_s=10.0,
            )
        await client.aclose()

    async def test_download_raises_on_timeout(self) -> None:
        """Daemon stuck InProgress forever — wait_for fires."""

        def handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST":
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(
                200,
                json=[
                    {
                        "filename": "song.flac",
                        "state": "InProgress",
                        "localFilename": None,
                    }
                ],
            )

        client = SlskdHttpTransferClient(
            base_url="http://slskd.test",
            api_key="k",
            http_client=_mock_client(handler),
            poll_interval_s=0.05,
        )
        with pytest.raises(SlskdTransferError):
            await client.download(
                uploader="uploader",
                filename="song.flac",
                size=0,
                timeout_s=0.2,  # cap quickly so the test is fast
            )
        await client.aclose()

    async def test_initiate_sends_filename_and_size(self) -> None:
        captured: dict = {}

        def handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST":
                captured["url"] = str(req.url)
                captured["body"] = json.loads(req.content)
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(
                200,
                json=[
                    {
                        "filename": "song.flac",
                        "state": "Completed, Succeeded",
                        "localFilename": "/downloads/song.flac",
                    }
                ],
            )

        client = SlskdHttpTransferClient(
            base_url="http://slskd.test",
            api_key="k",
            http_client=_mock_client(handler),
            poll_interval_s=0.0,
        )
        await client.download(
            uploader="rare_user",
            filename="some/path/song.flac",
            size=8675309,
            timeout_s=10.0,
        )
        assert captured["url"].endswith("/api/v0/transfers/downloads/rare_user")
        assert captured["body"] == [
            {"filename": "some/path/song.flac", "size": 8675309}
        ]
        await client.aclose()

    async def test_handles_windows_style_backslash_filenames(self) -> None:
        """slskd reports Windows-uploader filenames with backslashes. The
        client matches by basename."""

        def handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST":
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(
                200,
                json=[
                    {
                        # Backslash path — common from Windows Soulseek clients.
                        "filename": "share\\music\\song.flac",
                        "state": "Completed, Succeeded",
                        "localFilename": "/downloads/song.flac",
                    }
                ],
            )

        client = SlskdHttpTransferClient(
            base_url="http://slskd.test",
            api_key="k",
            http_client=_mock_client(handler),
            poll_interval_s=0.0,
        )
        from pathlib import Path
        path = await client.download(
            uploader="uploader",
            filename="song.flac",  # caller searches by basename
            size=0,
            timeout_s=5.0,
        )
        assert path == Path("/downloads/song.flac")
        await client.aclose()

    async def test_raises_when_succeeded_but_no_local_filename(self) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST":
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(
                200,
                json=[
                    {
                        "filename": "song.flac",
                        "state": "Completed, Succeeded",
                        # No localFilename — daemon bug / race.
                    }
                ],
            )

        client = SlskdHttpTransferClient(
            base_url="http://slskd.test",
            api_key="k",
            http_client=_mock_client(handler),
            poll_interval_s=0.0,
        )
        with pytest.raises(SlskdTransferError):
            await client.download(
                uploader="uploader",
                filename="song.flac",
                size=0,
                timeout_s=5.0,
            )
        await client.aclose()

    async def test_supports_nested_directories_response_shape(self) -> None:
        """slskd's newer API may return a nested {directories: [{files: [...]}]}
        shape. The walker should still find the file."""

        def handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST":
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(
                200,
                json=[
                    {
                        "username": "uploader",
                        "directories": [
                            {
                                "directory": "share/music",
                                "files": [
                                    {
                                        "filename": "share/music/song.flac",
                                        "state": "Completed, Succeeded",
                                        "localFilename": "/downloads/song.flac",
                                    }
                                ],
                            }
                        ],
                    }
                ],
            )

        client = SlskdHttpTransferClient(
            base_url="http://slskd.test",
            api_key="k",
            http_client=_mock_client(handler),
            poll_interval_s=0.0,
        )
        from pathlib import Path
        path = await client.download(
            uploader="uploader",
            filename="song.flac",
            size=0,
            timeout_s=5.0,
        )
        assert path == Path("/downloads/song.flac")
        await client.aclose()
