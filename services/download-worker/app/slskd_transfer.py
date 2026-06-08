"""slskd file-transfer adapter.

The download-worker talks to slskd through the `SlskdTransferClient` Protocol
so tests can substitute a hand-rolled stub without HTTP plumbing.
`SlskdHttpTransferClient` is the production implementation against slskd's
REST API.

slskd's transfer flow:

  1. POST /api/v0/transfers/downloads/{username} with `[{filename, size, ...}]`
     → daemon queues the transfer.
  2. Poll GET /api/v0/transfers/downloads/{username} for an entry whose
     `filename` matches; check `state` for `Completed, Succeeded` or any
     terminal state.
  3. The file lands in slskd's downloads directory. The path is provided in
     the response's `localFilename` field once the transfer succeeds.

Per WORKER_CONTRACTS.md the download-worker hashes the file after receiving.
The hashing happens at the worker layer (see `worker.py`), not here — this
client is responsible only for getting the bytes to disk and reporting the
local path.

Tests for this module use `httpx.MockTransport` so the wire-level dance is
exercised offline. The worker-level tests inject `StubSlskdTransferClient`.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path, PurePosixPath
from typing import Any, Optional, Protocol

import httpx
from pydantic import BaseModel

logger = logging.getLogger("download-worker.slskd")


# Cadence for polling the transfers endpoint. 0.5 s is well under slskd's
# state-update granularity but gives faster detection of state transitions
# than the prior 1 s. Roughly 2× more GETs to slskd per in-flight transfer.
_POLL_INTERVAL_S = 0.5

# Poll-loop progress is logged on every state change, plus once every this
# many polls while the state is unchanged — so a transfer stuck "Queued,
# Remotely" behind a slow Soulseek peer stays visible without spamming.
# Bumped to 60 to match the doubled poll cadence (still ~30 s between logs).
_PROGRESS_LOG_EVERY_POLLS = 60

# How long a transfer is allowed to sit "Queued, Remotely" (the Soulseek peer
# has us in its upload queue but isn't sending bytes) before we give up on
# this peer and let the worker move on. Without this, the worker holds its
# slot for the full timeout_s (600 s) while the peer never sends a byte —
# starving every other track in the batch. 300 s = 5 min is enough for a
# real peer to start uploading once we're at the head of its queue.
_QUEUED_REMOTELY_TIMEOUT_S = 300.0

# How long a transfer is allowed to make ZERO byte progress in any non-
# terminal state before we give up. This catches the "InProgress but
# stalled" pathology where slskd reports the transfer is moving but
# bytesTransferred isn't actually growing (seen in production when the
# peer's connection drops mid-transfer but slskd doesn't reclassify).
# 180 s is generous — a real peer on any reasonable connection sends at
# least a few KB every 3 minutes.
_NO_PROGRESS_TIMEOUT_S = 180.0

# State string fragment that identifies "Queued in remote peer's upload queue".
_QUEUED_REMOTELY_TOKEN = "Queued, Remotely"

# slskd's per-transfer state strings. Anything matching one of these means the
# daemon is done with this filename — but only `Succeeded` indicates the file
# is actually on disk.
_TERMINAL_TOKENS = ("Succeeded", "Errored", "Cancelled", "TimedOut", "Rejected")
_SUCCESS_TOKEN = "Succeeded"


class SlskdTransferRequest(BaseModel):
    """One file in the transfer-initiation payload. Field names mirror slskd's
    wire format. `size` is what slskd reported on the search response — slskd
    requires it to disambiguate when multiple files share a name."""

    filename: str
    size: int


class SlskdTransferClient(Protocol):
    """Adapter contract used by the download-worker. Implementations may hit
    the real slskd HTTP API, return canned data (tests), or wrap a different
    backend. The worker depends only on this Protocol."""

    async def is_server_logged_in(self) -> bool:
        """Return True iff slskd is connected to the Soulseek central server
        and logged in (i.e. ready to initiate transfers)."""

    async def download(
        self,
        *,
        uploader: str,
        filename: str,
        size: int,
        timeout_s: float = 600.0,
    ) -> Path:
        """Initiate the transfer, wait for completion, return the local path
        of the downloaded file. Raises `SlskdTransferError` on failure."""

    async def cleanup_terminal_transfers(self) -> int:
        """DELETE every transfer in a non-success terminal state (Errored,
        Cancelled, TimedOut, Rejected). Returns the count removed."""


class SlskdTransferError(RuntimeError):
    """Raised when a transfer ends in a non-success terminal state, or when
    the daemon doesn't reach a terminal state within `timeout_s`."""


class SlskdNotConnected(RuntimeError):
    """Raised when the download-worker would issue a transfer while slskd is
    disconnected from the Soulseek central server. Lets the worker defer
    instead of consuming retries on a no-op."""


class SlskdHttpTransferClient:
    """Production slskd HTTP transfer client.

    Owns its `httpx.AsyncClient` (or accepts an injected one for tests).
    `aclose()` releases the underlying client; in production the entry point
    keeps a single instance alive for the worker's lifetime.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
        poll_interval_s: float = _POLL_INTERVAL_S,
        http_timeout_s: float = 60.0,
        downloads_dir: str = "/downloads",
        queued_remotely_timeout_s: float = _QUEUED_REMOTELY_TIMEOUT_S,
        no_progress_timeout_s: float = _NO_PROGRESS_TIMEOUT_S,
    ) -> None:
        if not base_url:
            raise ValueError("slskd base_url is required")
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._owns_client = http_client is None
        # httpx defaults to 5s read timeout — too short when slskd is busy
        # enumerating many in-flight transfers. 60s catches a slow daemon
        # without letting a truly dead connection hang forever.
        self._client = http_client or httpx.AsyncClient(
            base_url=self._base_url,
            headers={"X-API-Key": self._api_key},
            timeout=httpx.Timeout(http_timeout_s, connect=10.0),
        )
        self._poll_interval_s = poll_interval_s
        self._queued_remotely_timeout_s = queued_remotely_timeout_s
        self._no_progress_timeout_s = no_progress_timeout_s
        # Where slskd writes completed files inside its container — also the
        # download-worker's bind mount target so paths resolve in both. We need
        # this because slskd's transfer API doesn't include a localFilename
        # field; we infer the path from the uploader's filename (slskd uses
        # `<downloads_dir>/<innermost-uploader-dir>/<basename>`).
        self._downloads_dir = downloads_dir.rstrip("/")

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def is_server_logged_in(self) -> bool:
        """GET /api/v0/server. Returns True iff `isLoggedIn` is truthy.

        Failures (network, 5xx, malformed JSON) return False — conservative:
        if we can't tell, treat as not-ready and let the worker retry."""
        try:
            resp = await self._client.get("/api/v0/server")
        except Exception as exc:
            logger.warning(
                "slskd_server_state_check_failed", extra={"error": str(exc)}
            )
            return False
        if resp.status_code != 200:
            return False
        try:
            body = resp.json()
        except Exception:
            return False
        return bool(body.get("isLoggedIn"))

    async def cleanup_terminal_transfers(self) -> int:
        """Delete every transfer in a non-success terminal state.

        slskd's transfer API leaves finished transfers in memory; without a
        periodic sweep the `/transfers/downloads` payload grows hundreds of
        entries deep over a few days, slowing every state poll. We delete
        anything terminal-but-not-Succeeded; Succeeded entries stay for audit.
        Best-effort: per-DELETE failures are logged but don't fail the loop."""
        try:
            resp = await self._client.get("/api/v0/transfers/downloads")
        except Exception as exc:
            logger.warning(
                "slskd_transfer_cleanup_list_failed", extra={"error": str(exc)}
            )
            return 0
        if resp.status_code != 200:
            return 0
        try:
            users = resp.json()
        except Exception:
            return 0

        removed = 0
        for user in users or []:
            username = user.get("username", "")
            if not username:
                continue
            for directory in user.get("directories", []) or []:
                for f in directory.get("files", []) or []:
                    state = f.get("state", "")
                    file_id = f.get("id", "")
                    if not file_id or not state:
                        continue
                    if "Succeeded" in state:
                        continue
                    if not any(
                        tok in state
                        for tok in ("Errored", "Cancelled", "TimedOut", "Rejected")
                    ):
                        continue
                    try:
                        del_resp = await self._client.delete(
                            f"/api/v0/transfers/downloads/{username}/{file_id}"
                        )
                        if del_resp.status_code < 400:
                            removed += 1
                    except Exception as exc:
                        logger.warning(
                            "slskd_transfer_cleanup_delete_failed",
                            extra={"file_id": file_id, "error": str(exc)},
                        )
        if removed:
            logger.info("slskd_transfer_cleanup", extra={"removed": removed})
        return removed

    async def download(
        self,
        *,
        uploader: str,
        filename: str,
        size: int,
        timeout_s: float = 600.0,
    ) -> Path:
        # The whole call (pre-flight check + POST + poll) is bounded by
        # `timeout_s`. Previously only the poll was — a hang in the initial
        # GET or POST could outlive httpx's defaults and stall the worker.
        logger.info(
            "transfer_started",
            extra={
                "uploader": uploader,
                "file_name": _basename(filename),
                "size": size,
                "timeout_s": timeout_s,
                "phase": "transfer.start",
            },
        )
        try:
            return await asyncio.wait_for(
                self._run_transfer(
                    uploader=uploader, filename=filename, size=size
                ),
                timeout=timeout_s,
            )
        except asyncio.TimeoutError as exc:
            raise SlskdTransferError(
                f"slskd transfer for {filename!r} from {uploader!r} did not "
                f"reach a terminal state within {timeout_s}s"
            ) from exc

    async def _run_transfer(
        self, *, uploader: str, filename: str, size: int
    ) -> Path:
        # Re-attempt-friendly: a prior attempt may have polled-and-timed-out
        # while slskd kept downloading in the background. If slskd already has
        # the file, return its path immediately so the worker can hash + write
        # the downloads row. If a non-success transfer is already in flight,
        # skip the POST (re-POSTing in-flight races and slskd 500s).
        existing = await self._find_transfer_entry(uploader, filename)
        if existing is not None:
            state = str(existing.get("state", ""))
            if _is_success(state):
                local = self._resolve_local_path(entry=existing, filename=filename)
                if local:
                    logger.info(
                        "transfer_already_succeeded",
                        extra={
                            "uploader": uploader,
                            "file_name": _basename(filename),
                            "state": state,
                            "local_path": str(local),
                            "phase": "transfer.already_succeeded",
                        },
                    )
                    return local
            if not _is_terminal(state):
                logger.info(
                    "transfer_already_in_flight",
                    extra={
                        "uploader": uploader,
                        "file_name": _basename(filename),
                        "state": state,
                        "phase": "transfer.already_in_flight",
                    },
                )
                return await self._poll_until_done(
                    uploader=uploader, filename=filename
                )
            # Non-success terminal (Errored / Cancelled / Rejected): fall
            # through to initiate a fresh attempt.

        await self._initiate(uploader=uploader, filename=filename, size=size)
        return await self._poll_until_done(uploader=uploader, filename=filename)

    # ------------------------------------------------------------------ HTTP

    async def _initiate(self, *, uploader: str, filename: str, size: int) -> None:
        logger.info(
            "transfer_initiating",
            extra={
                "uploader": uploader,
                "file_name": _basename(filename),
                "size": size,
                "phase": "transfer.initiating",
            },
        )
        payload = [SlskdTransferRequest(filename=filename, size=size).model_dump()]
        resp = await self._client.post(
            f"/api/v0/transfers/downloads/{uploader}", json=payload
        )
        if resp.status_code >= 400:
            # slskd commonly 500s on a re-POST of the same (uploader, filename)
            # — a previous attempt's transfer is still tracked. Log and proceed
            # to poll: if slskd really has nothing, _wait_for_completion will
            # time out and the BaseWorker retry path takes over normally.
            logger.warning(
                "slskd_initiate_non_2xx",
                extra={
                    "uploader": uploader,
                    "file_name": _basename(filename),
                    "status_code": resp.status_code,
                },
            )

    async def _poll_until_done(
        self, *, uploader: str, filename: str
    ) -> Path:
        # Boundless inner loop — the outer `asyncio.wait_for` in `download()`
        # is the timeout authority. Splitting them lets the pre-flight GET
        # and POST share the same budget instead of running unbounded.
        last_state: Optional[str] = None
        polls = 0
        queued_remotely_since: Optional[float] = None
        last_bytes_transferred: int = 0
        last_byte_progress_at: Optional[float] = None
        while True:
            entry = await self._find_transfer_entry(uploader, filename)
            state = str(entry.get("state", "")) if entry else ""
            bytes_transferred = (
                int(entry.get("bytesTransferred", 0)) if entry else 0
            )
            now_mono = asyncio.get_event_loop().time()

            # Fast-fail #1: parked "Queued, Remotely" too long. Peer has us in
            # its upload queue but isn't moving us toward the front.
            if _QUEUED_REMOTELY_TOKEN in state:
                if queued_remotely_since is None:
                    queued_remotely_since = now_mono
                elif now_mono - queued_remotely_since > self._queued_remotely_timeout_s:
                    raise SlskdTransferError(
                        f"slskd transfer for {filename!r} from {uploader!r} "
                        f"was {_QUEUED_REMOTELY_TOKEN!r} for "
                        f"{self._queued_remotely_timeout_s}s — peer's queue "
                        f"isn't moving; giving up"
                    )
            else:
                # State moved off Queued, Remotely (or never matched it) —
                # reset the stopwatch.
                queued_remotely_since = None

            # Fast-fail #2: no byte progress for too long. Catches "InProgress
            # but stalled" — slskd reports the transfer is still active but
            # bytesTransferred isn't growing (peer's connection dropped
            # mid-stream, etc.). This is more general than #1 but slightly
            # tighter (3 min vs 5 min) because once a real transfer is
            # in-flight any decent peer makes some progress every few minutes.
            if bytes_transferred > last_bytes_transferred:
                last_bytes_transferred = bytes_transferred
                last_byte_progress_at = now_mono
            elif last_byte_progress_at is None:
                # First poll — start the stopwatch from now.
                last_byte_progress_at = now_mono
            elif now_mono - last_byte_progress_at > self._no_progress_timeout_s:
                raise SlskdTransferError(
                    f"slskd transfer for {filename!r} from {uploader!r} made "
                    f"no byte progress for {self._no_progress_timeout_s}s "
                    f"(state={state!r}, bytes={bytes_transferred}); giving up"
                )

            # Log on every state transition, and periodically otherwise,
            # so a transfer parked in a peer's upload queue is observable.
            if state != last_state or polls % _PROGRESS_LOG_EVERY_POLLS == 0:
                transferred = int(entry.get("bytesTransferred", 0)) if entry else 0
                total = int(entry.get("size", 0)) if entry else 0
                pct = (transferred / total * 100.0) if total > 0 else 0.0
                logger.info(
                    "transfer_progress",
                    extra={
                        "uploader": uploader,
                        "file_name": _basename(filename),
                        "state": state or "(not yet listed)",
                        "bytes_transferred": transferred,
                        "size": total,
                        "percent": round(pct, 1),
                        "polls": polls,
                        "phase": "transfer.polling",
                    },
                )
                last_state = state

            if _is_terminal(state):
                if _is_success(state):
                    local = self._resolve_local_path(
                        entry=entry, filename=filename
                    )
                    if local is None:
                        raise SlskdTransferError(
                            f"slskd reported {state} but no resolvable local "
                            f"path for {filename!r} from {uploader!r}"
                        )
                    logger.info(
                        "transfer_succeeded",
                        extra={
                            "uploader": uploader,
                            "file_name": _basename(filename),
                            "local_filename": str(local),
                            "polls": polls,
                            "phase": "transfer.succeeded",
                        },
                    )
                    return local
                raise SlskdTransferError(
                    f"slskd transfer ended in non-success state {state!r} "
                    f"for {filename!r} from {uploader!r}"
                )
            await asyncio.sleep(self._poll_interval_s)
            polls += 1

    def _resolve_local_path(
        self, *, entry: dict[str, Any], filename: str
    ) -> Optional[Path]:
        """Where slskd actually wrote the file. Prefers a `localFilename` field
        from the daemon's response (newer slskd versions include it); falls
        back to inferring `<downloads_dir>/<innermost-uploader-dir>/<basename>`
        from the uploader's filename (older versions, including the one in
        production as of 2026-06, omit the field entirely).

        Only returns a path that actually exists on disk — slskd's transfers
        endpoint occasionally lies about completion under heavy load.
        """
        # Prefer the explicit field if present — when slskd sets it, the
        # daemon is reporting the path authoritatively.
        explicit = entry.get("localFilename") or entry.get("localFileName")
        if explicit:
            return Path(str(explicit))

        # Fall back to inference. slskd writes to:
        #   <downloads_dir>/<innermost-uploader-dir>/<basename>
        # If the uploader's filename has no directory, we just use the
        # downloads_dir + basename.
        normalized = filename.replace("\\", "/")
        parts = [p for p in normalized.split("/") if p]
        if not parts:
            return None
        if len(parts) == 1:
            candidate = Path(self._downloads_dir) / parts[-1]
        else:
            candidate = Path(self._downloads_dir) / parts[-2] / parts[-1]
        if candidate.exists():
            return candidate
        return None

    async def _find_transfer_entry(
        self, uploader: str, filename: str
    ) -> Optional[dict[str, Any]]:
        """Walk slskd's transfers response and find the entry matching `filename`.

        slskd's response shape is `[{username, directories: [{files: [...]}, ...]}]`
        in newer versions but older versions return a flat file list. We
        accept both: any dict carrying `filename` + `state` is treated as a
        transfer entry.
        """
        resp = await self._client.get(f"/api/v0/transfers/downloads/{uploader}")
        if resp.status_code == 404:
            return None
        if resp.status_code >= 500:
            # Transient slskd-side error (the daemon 500s intermittently while
            # a transfer is mid-flight). Treat it as "not listed yet" so the
            # poll loop retries — a single hiccup must not crash the whole
            # transfer and abandon a download that is actually succeeding.
            logger.warning(
                "slskd_poll_transient_error",
                extra={"uploader": uploader, "status_code": resp.status_code},
            )
            return None
        resp.raise_for_status()
        body = resp.json()

        target = _basename(filename)
        for entry in _walk_transfers(body):
            entry_name = _basename(str(entry.get("filename", "")))
            if entry_name == target:
                return entry
        return None


# ------------------------------------------------------------------ helpers

def _is_terminal(state: str) -> bool:
    return any(tok in state for tok in _TERMINAL_TOKENS)


def _is_success(state: str) -> bool:
    # slskd reports states like "Completed, Succeeded" — comma-separated.
    return _SUCCESS_TOKEN in state


def _basename(name: str) -> str:
    """Last path component, normalized for slskd's mixed Windows/Posix paths."""
    if not name:
        return ""
    # slskd's filenames often use backslashes for the share path on Windows
    # clients. Normalize to forward slashes so basename works regardless.
    normalized = name.replace("\\", "/")
    return PurePosixPath(normalized).name


def _walk_transfers(body: Any) -> list[dict[str, Any]]:
    """Yield every plausible transfer-entry dict from slskd's response.

    slskd returns one of three shapes depending on version + endpoint:
      A. flat list of file dicts:      `[{filename, state, ...}, ...]`
      B. list of user objects:         `[{username, directories: [{files: [...]}]}, ...]`
      C. single user object:           `{username, directories: [{files: [...]}]}`
         (this is what the per-uploader endpoint returns in slskd 0.21+)

    Any dict carrying `filename` is treated as a transfer entry.
    """
    out: list[dict[str, Any]] = []

    def _add_dict(item: Any) -> None:
        if not isinstance(item, dict):
            return
        if "filename" in item:
            out.append(item)
        if "files" in item:
            _add(item["files"])
        if "directories" in item:
            _add(item["directories"])

    def _add(items: Any) -> None:
        if isinstance(items, list):
            for item in items:
                _add_dict(item)
        elif isinstance(items, dict):
            _add_dict(items)

    _add(body)
    return out


__all__ = [
    "SlskdHttpTransferClient",
    "SlskdTransferClient",
    "SlskdTransferError",
    "SlskdTransferRequest",
]
