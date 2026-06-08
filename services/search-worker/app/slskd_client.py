"""slskd HTTP adapter.

The search-worker talks to slskd through the `SlskdClient` Protocol so tests
can substitute a hand-rolled stub without any HTTP plumbing. `SlskdHttpClient`
is the production implementation against slskd's REST API.

slskd's search flow is asynchronous on the daemon side:

  1. POST /api/v0/searches with `{searchText, ...}` → returns an `id` (UUID).
  2. The daemon fans the query to the Soulseek network and accumulates
     responses internally.
  3. Poll GET /api/v0/searches/{id} for `state` == "Completed*" (or until the
     local timeout fires; partial results are still usable).
  4. GET /api/v0/searches/{id}/responses → array of `SearchResponse`, each
     holding a `username` plus a `files` array.
  5. DELETE /api/v0/searches/{id} to release server-side state.

Per the chain contract: 30s timeout per query. If the poll loop times out
before the daemon finishes, we collect whatever responses are available and
move on. The DELETE is best-effort — a failure there does not propagate.

Tests for this module use `httpx.MockTransport` so the wire-level dance is
exercised offline. The worker-level tests inject a `StubSlskdClient` that
implements the Protocol without any HTTP at all.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional, Protocol

import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger("search-worker.slskd")


# Poll cadence while waiting for a search to complete. Each tick is short so
# the 30s timeout has tight resolution; the daemon is local so latency is low.
_POLL_INTERVAL_S = 0.5


class SlskdFile(BaseModel):
    """One file in a slskd search response. Field names mirror the wire format
    where possible; optional fields are absent on lossless uploads or older
    Soulseek clients that don't report them.

    Peer-health fields (`upload_speed`, `queue_length`, `has_free_upload_slot`)
    come from the surrounding `SearchResponse`, not the file itself — we copy
    them down to each file so dedup + sorting can use them downstream without
    losing the connection to the responding peer.
    """

    uploader: str
    filename: str
    size: int
    bitrate: Optional[int] = None
    sample_rate: Optional[int] = None
    bit_depth: Optional[int] = None
    length: Optional[int] = Field(default=None, description="duration in seconds")

    # Peer-health snapshot at search time. Used by the search-worker for
    # filtering + sorting, and by the download-worker (downstream) for
    # picking the candidate most likely to actually transfer bytes.
    upload_speed: Optional[int] = Field(
        default=None, description="bytes/sec reported by peer"
    )
    queue_length: Optional[int] = Field(
        default=None, description="number of waiting uploads"
    )
    has_free_upload_slot: Optional[bool] = Field(
        default=None, description="peer accepts new transfers immediately"
    )


class SlskdNotConnected(RuntimeError):
    """Raised when the search-worker would fire a query against slskd while
    slskd itself is disconnected from the Soulseek central server. Letting
    those queries through wastes time and pollutes the pipeline: slskd
    returns 409 with "currently: Disconnected", the search-worker records 0
    candidates, scoring sees nothing to score, and the track ends up in
    `failed_review` — even though nothing was actually wrong with it.

    The worker raises this from `handle()` BEFORE any DB writes so the track
    stays in `NORMALIZED` and BaseWorker schedules a retry (1h/6h/24h) per
    the standard policy. By the next retry, slskd will typically have
    reconnected and the track gets a real search.
    """


class SlskdClient(Protocol):
    """Adapter contract used by the search-worker. Implementations may hit the
    real slskd HTTP API, return canned data (tests), or wrap a different
    backend. The worker depends only on this Protocol."""

    async def is_server_logged_in(self) -> bool:
        """Return True iff slskd is connected to the Soulseek central server
        and logged in (i.e. ready to accept searches)."""
        ...

    async def search(self, query: str, *, timeout_s: float = 30.0) -> list[SlskdFile]:
        ...


class SlskdHttpClient:
    """Production slskd HTTP client. Honors the per-query timeout from the
    chain contract.

    The instance owns its `httpx.AsyncClient` (or accepts an injected one for
    tests). `aclose()` closes the underlying client; in production the entry
    point keeps a single instance alive for the worker's lifetime.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
        file_limit: int = 100,
        response_limit: int = 50,
        max_concurrent_searches: int = 6,
        rate_limit_max_retries: int = 4,
        rate_limit_initial_backoff_s: float = 2.0,
    ) -> None:
        if not base_url:
            raise ValueError("slskd base_url is required")
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._file_limit = file_limit
        self._response_limit = response_limit
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self._base_url,
            headers={"X-API-Key": self._api_key},
        )
        # Cap concurrent slskd search POSTs. Refactor A's parallel-queries +
        # refactor B's parallel-events meant the worker could fire ~90
        # concurrent /searches POSTs, which slskd's rate limiter 429s.
        # 3 is conservative; tune higher if slskd handles it.
        self._search_sem = asyncio.Semaphore(max_concurrent_searches)
        self._rate_limit_max_retries = rate_limit_max_retries
        self._rate_limit_initial_backoff_s = rate_limit_initial_backoff_s

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def is_server_logged_in(self) -> bool:
        """GET /api/v0/server. Returns True iff `isLoggedIn` is truthy.

        Failures (network, 5xx, malformed JSON) return False — we're
        conservative: if we can't tell, treat as not-ready and let the
        worker retry. The caller's retry policy absorbs transient errors.
        """
        try:
            resp = await self._client.get("/api/v0/server")
        except Exception as exc:
            logger.warning("slskd_server_state_check_failed", extra={"error": str(exc)})
            return False
        if resp.status_code != 200:
            return False
        try:
            body = resp.json()
        except Exception:
            return False
        return bool(body.get("isLoggedIn"))

    async def search(self, query: str, *, timeout_s: float = 30.0) -> list[SlskdFile]:
        # Cap concurrent slskd POSTs so we don't trip its rate limiter.
        async with self._search_sem:
            search_id = await self._initiate_search(query)
            try:
                await self._wait_for_completion(search_id, timeout_s=timeout_s)
                responses = await self._fetch_responses(search_id)
                return list(_flatten_responses(responses))
            finally:
                await self._best_effort_delete(search_id)

    # ------------------------------------------------------------------ HTTP

    async def _initiate_search(self, query: str) -> str:
        """POST a new search. On HTTP 429 (rate-limited) retry with
        exponential backoff. Any other non-2xx raises via raise_for_status."""
        payload = {
            "searchText": query,
            "fileLimit": self._file_limit,
            "responseLimit": self._response_limit,
        }
        backoff = self._rate_limit_initial_backoff_s
        for attempt in range(self._rate_limit_max_retries):
            resp = await self._client.post("/api/v0/searches", json=payload)
            if resp.status_code == 429:
                logger.warning(
                    "slskd_search_rate_limited",
                    extra={
                        "query": query,
                        "attempt": attempt + 1,
                        "backoff_s": backoff,
                    },
                )
                await asyncio.sleep(backoff)
                backoff *= 2
                continue
            resp.raise_for_status()
            body = resp.json()
            return str(body["id"])
        # Out of retries — surface the last 429 so the caller logs and skips.
        raise httpx.HTTPStatusError(
            f"slskd rate-limited /searches after {self._rate_limit_max_retries} attempts",
            request=resp.request,
            response=resp,
        )

    async def _wait_for_completion(self, search_id: str, *, timeout_s: float) -> None:
        """Poll until the search reports a terminal state, or the timeout fires.
        Times out silently — partial results are still consumed by the caller."""
        async def _poll() -> None:
            while True:
                state = await self._fetch_state(search_id)
                if _is_terminal_state(state):
                    return
                await asyncio.sleep(_POLL_INTERVAL_S)

        try:
            await asyncio.wait_for(_poll(), timeout=timeout_s)
        except asyncio.TimeoutError:
            logger.warning(
                "slskd_search_timeout",
                extra={"search_id": search_id, "timeout_s": timeout_s},
            )

    async def _fetch_state(self, search_id: str) -> str:
        resp = await self._client.get(f"/api/v0/searches/{search_id}")
        resp.raise_for_status()
        body = resp.json()
        return str(body.get("state", ""))

    async def _fetch_responses(self, search_id: str) -> list[dict[str, Any]]:
        resp = await self._client.get(f"/api/v0/searches/{search_id}/responses")
        resp.raise_for_status()
        body = resp.json()
        if not isinstance(body, list):
            return []
        return body

    async def _best_effort_delete(self, search_id: str) -> None:
        try:
            await self._client.delete(f"/api/v0/searches/{search_id}")
        except Exception:
            logger.warning("slskd_search_cleanup_failed", extra={"search_id": search_id})


# ------------------------------------------------------------------ helpers


# slskd reports state as a comma-separated set, e.g. "Completed, ResponseLimitReached".
# Any membership of these tokens means the search is done.
_TERMINAL_TOKENS = ("Completed", "Cancelled", "Errored", "TimedOut")


def _is_terminal_state(state: str) -> bool:
    if not state:
        return False
    return any(tok in state for tok in _TERMINAL_TOKENS)


# Extensions kept after search-time filtering. Anything else (`.wma`, `.m4a`,
# `.aiff`, `.mp4`, etc.) is dropped before persisting — the download-worker
# can't sensibly handle them, the scoring-worker would reject them, and they
# inflate the candidates table for no benefit.
_KEEP_EXTENSIONS: tuple[str, ...] = (".flac", ".mp3", ".wav")


# Peer-health filter. A peer with no free slot AND a queue this deep is
# almost certainly going to timeout when the download-worker tries to fetch.
# We keep peers that fail EITHER condition (no free slot but short queue;
# free slot regardless of queue depth — the queue might drain). The constant
# is tuned for typical Soulseek upload-queue distributions.
_MAX_QUEUE_WHEN_NO_FREE_SLOT = 50


def _keep_filename(filename: str) -> bool:
    """Return True if the file extension is one we can actually use."""
    lower = filename.lower()
    return any(lower.endswith(ext) for ext in _KEEP_EXTENSIONS)


def _peer_is_reachable(
    *,
    has_free_upload_slot: Optional[bool],
    queue_length: Optional[int],
) -> bool:
    """Heuristic: drop responses from peers that are clearly going to make
    the download-worker wait for nothing. Conservative — when slskd doesn't
    report either field (older clients), we keep the response."""
    if has_free_upload_slot is True:
        return True  # peer ready now
    if has_free_upload_slot is False and (queue_length or 0) > _MAX_QUEUE_WHEN_NO_FREE_SLOT:
        return False
    return True  # unknown / partial signal → keep, let download-worker try


def _flatten_responses(responses: list[dict[str, Any]]) -> list[SlskdFile]:
    """Flatten slskd's per-uploader response list into a sorted SlskdFile
    list. Two-pass design:

      1. Build the FULL list of files (extension-filtered only) so we always
         have a fallback set.
      2. Build the HEALTHY subset by applying the peer-health filter.
      3. If healthy is non-empty, return it; otherwise return full.

    Why the fallback: for obscure tracks Soulseek often returns a single
    seeder who reports `hasFreeUploadSlot=False` + a long queue. The strict
    health filter would drop that seeder → 0 candidates → failed_review even
    though there's a working file behind it. A dead-peer candidate is still
    better than no candidate; the download-worker's next-candidate fallback
    + 1h/6h/24h retry policy will eventually catch it when the queue drains.
    """
    full: list[SlskdFile] = []
    healthy: list[SlskdFile] = []
    for resp in responses:
        uploader = str(resp.get("username", ""))
        if not uploader:
            continue
        upload_speed = _optional_int(resp.get("uploadSpeed"))
        queue_length = _optional_int(resp.get("queueLength"))
        raw_has_slot = resp.get("hasFreeUploadSlot")
        has_free_upload_slot = (
            bool(raw_has_slot) if isinstance(raw_has_slot, bool) else None
        )
        is_healthy = _peer_is_reachable(
            has_free_upload_slot=has_free_upload_slot,
            queue_length=queue_length,
        )
        for f in resp.get("files", []) or []:
            try:
                filename = str(f.get("filename", ""))
                if not _keep_filename(filename):
                    continue
                file_obj = SlskdFile(
                    uploader=uploader,
                    filename=filename,
                    size=int(f.get("size", 0)),
                    bitrate=_optional_int(f.get("bitRate")),
                    sample_rate=_optional_int(f.get("sampleRate")),
                    bit_depth=_optional_int(f.get("bitDepth")),
                    length=_optional_int(f.get("length")),
                    upload_speed=upload_speed,
                    queue_length=queue_length,
                    has_free_upload_slot=has_free_upload_slot,
                )
                full.append(file_obj)
                if is_healthy:
                    healthy.append(file_obj)
            except Exception:
                # Skip malformed file entries; one bad row doesn't poison the batch.
                continue
    out = healthy if healthy else full
    # Sort by upload_speed DESC so the download-worker (which picks
    # candidates by score, but uses arrival order as a tie-breaker) is biased
    # toward fast peers. Unknown speed sorts last.
    out.sort(key=lambda f: f.upload_speed or 0, reverse=True)
    return out


def _optional_int(v: Any) -> Optional[int]:
    if v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


__all__ = [
    "SlskdClient",
    "SlskdFile",
    "SlskdHttpClient",
    "SlskdNotConnected",
]
