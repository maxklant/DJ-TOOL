"""search-worker — fans out 6-12 slskd queries per `track.normalized`, persists
candidate rows, emits `search.completed`.

Flow per event:

  1. Verify the track row exists; surface `LookupError` if not (BaseWorker
     routes to retry/DLQ).
  2. Advance `tracks.status` from NORMALIZED → SEARCHING (no-op if already
     past SEARCHING — keeps replay idempotent).
  3. Build the 5 queries from `DOMAIN_RULES.md` Search Expansion (deterministic
     from the event's `aliases` + `mix_type`).
  4. For each query in order:
       - Hash and look up `cache:search:<hash>`. On hit, use the cached files
         and skip the network call.
       - On miss, call slskd through the injected adapter with a 30s timeout.
         Cache the result (even if empty) so repeated runs don't re-query.
       - Accumulate files.
       - Early-stop if the accumulated pool (post-dedup) already exceeds
         `EARLY_STOP_RESULT_COUNT`. This is the V1 reading of "stop early if
         confident" — without scoring (Chain 7) the only signal available is
         result volume.
  5. Collapse `(uploader, filename)` duplicates across queries.
  6. Persist one `candidates` row per surviving file. Score/confidence are
     placeholders (`0`/`0.0`); the scoring-worker (Chain 7) fills the real
     values in.
  7. Emit `search.completed` with `candidate_count` + wall-clock
     `search_time_ms`. Event_id is `uuid5(NAMESPACE, "search.completed:<input>")`
     so replays produce identical event_ids (the wire-level dedup hook used
     by every BaseWorker subclass in this repo).

Idempotency: replays write the same `candidates` rows (NOT updated, freshly
inserted — see "known issues" below) and emit the same event_id. Downstream
consumers dedup on event_id. The candidate-row duplication on replay is
acceptable for V1; a follow-up can add a unique constraint on
`(track_id, uploader, filename)` if it becomes a problem.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime
from typing import Callable, ClassVar, Optional

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cache import SearchCache
from app.dedup import collapse_duplicates
from app.query_plan import build_queries
from app.slskd_client import SlskdClient, SlskdFile, SlskdNotConnected
from db.enums import TrackStatus
from db.models import Candidate, Track
from shared.queue.events import BaseEvent, SearchCompleted, TrackNormalized
from shared.worker.base import BaseWorker
from shared.worker.phase import set_track_phase

logger = logging.getLogger("search-worker")


# Wire-stable namespace for `uuid5(NS, "search.completed:<input_event_id>")`.
# Generated once and frozen. Treat as a wire identifier — changing it breaks
# downstream `event_id` dedup.
SEARCH_NAMESPACE = uuid.UUID("c4e1a8d2-9f3b-4d5c-8a7e-2b6f5c4d3a1f")


# Stop-early threshold: once the accumulated deduplicated pool reaches this
# many files, remaining queries are cancelled. Set high enough that the
# Extended-suffix query and lead-artist alias always complete before the
# stop fires — those are typically queries 3 and 7 in the list, and the
# first few bare queries can easily return 10+ files for popular tracks.
# At 50 the early-stop almost never triggers (typical per-track candidate
# count is 5-30), so all queries always run and the Extended-Mix candidates
# are always considered by the scorer.
EARLY_STOP_RESULT_COUNT = 50


# Per-query timeout from WORKER_CONTRACTS.md.
PER_QUERY_TIMEOUT_S = 30.0


def derive_search_event_id(input_event_id: uuid.UUID) -> uuid.UUID:
    """Deterministically derive `search.completed.event_id` from the input
    `track.normalized.event_id`. Same input → same output, every time."""
    return uuid.uuid5(SEARCH_NAMESPACE, f"search.completed:{input_event_id}")


def infer_codec(filename: str) -> Optional[str]:
    """Best-effort codec detection from filename extension. Used at candidate
    insert time so the scoring-worker has codec info to weigh."""
    if not filename:
        return None
    lower = filename.lower()
    if lower.endswith(".flac"):
        return "flac"
    if lower.endswith(".mp3"):
        return "mp3"
    if lower.endswith(".wav"):
        return "wav"
    if lower.endswith(".m4a") or lower.endswith(".aac"):
        return "aac"
    if lower.endswith(".ogg") or lower.endswith(".opus"):
        return "ogg"
    return None


class SearchWorker(BaseWorker[TrackNormalized]):
    WORKER_NAME: ClassVar[str] = "search-worker"
    INPUT_EVENT: ClassVar[type[BaseEvent]] = TrackNormalized
    LANE: ClassVar[str] = "hot"

    def __init__(
        self,
        redis: Redis,
        *,
        slskd: SlskdClient,
        sessionmaker: Optional[async_sessionmaker[AsyncSession]] = None,
        cache: Optional[SearchCache] = None,
        now: Callable[[], datetime] | None = None,
        per_query_timeout_s: float = PER_QUERY_TIMEOUT_S,
        early_stop_count: int = EARLY_STOP_RESULT_COUNT,
        clock_ms: Callable[[], int] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(redis, now=now, **kwargs)
        self._slskd = slskd
        self._sessionmaker = sessionmaker
        self._cache = cache or SearchCache(redis, now=self._now)
        self._per_query_timeout_s = per_query_timeout_s
        self._early_stop_count = early_stop_count
        # Wall-clock for measuring `search_time_ms`. Tests inject a counter for
        # deterministic timing assertions; production uses `time.monotonic`.
        self._clock_ms = clock_ms or (lambda: int(time.monotonic() * 1000))

    async def _phase(self, track_id: uuid.UUID, phase: str) -> None:
        await set_track_phase(self.redis, track_id, phase, worker=self.WORKER_NAME)

    async def handle(self, event: TrackNormalized) -> None:
        start_ms = self._clock_ms()
        await self._phase(event.track_id, "search.received")

        # --- guard: refuse to process if slskd is disconnected from Soulseek
        #
        # Without this, a slskd↔Soulseek disconnect window (which happens
        # multiple times per day on slsknet.org under load) silently turns
        # every track in flight into a `failed_review` because every query
        # returns 409. Raising SlskdNotConnected here keeps the track in
        # NORMALIZED, lets BaseWorker schedule a retry (1h/6h/24h), and lets
        # slskd recover on its own without us bricking the playlist.
        if not await self._slskd.is_server_logged_in():
            await self._phase(event.track_id, "search.slskd_offline")
            raise SlskdNotConnected(
                "slskd is not logged in to Soulseek; deferring search"
            )

        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()
        async with sessionmaker() as session:
            track = await session.get(Track, event.track_id)
            if track is None:
                raise LookupError(
                    f"track {event.track_id} not found in DB for search"
                )
            if track.status == TrackStatus.NORMALIZED:
                track.status = TrackStatus.SEARCHING
                await session.commit()
            else:
                # Status already past NORMALIZED (e.g. replay). No-op, but
                # close out the no-write transaction cleanly.
                await session.rollback()

        # --- query fanout (no DB session held while we wait on the network)
        #
        # Queries are fired in parallel via asyncio.as_completed so the
        # wall-clock cost per track drops from sum(per-query) to
        # max(per-query). Early-stop is preserved: once enough unique
        # candidates accumulate, in-flight queries are cancelled instead of
        # waited on. With the 9-query expansion, this drops ~140 s/track to
        # ~16 s/track in the no-early-stop case.
        await self._phase(event.track_id, "search.querying")
        queries = build_queries(event)
        pool: list[SlskdFile] = []
        queries_run = 0
        tasks = [asyncio.create_task(self._run_query(q)) for q in queries]
        try:
            for completed in asyncio.as_completed(tasks):
                files = await completed
                queries_run += 1
                pool.extend(files)
                if len(collapse_duplicates(pool)) >= self._early_stop_count:
                    logger.info(
                        "search_early_stop",
                        extra={
                            "track_id": str(event.track_id),
                            "pool_size": len(pool),
                            "queries_completed": queries_run,
                            "queries_total": len(queries),
                        },
                    )
                    break
        finally:
            # Cancel any in-flight queries we didn't wait for (early-stop) and
            # drain their CancelledError so the coroutines clean up cleanly.
            for t in tasks:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        candidates = collapse_duplicates(pool)

        # --- persist in a single transaction
        await self._phase(event.track_id, "search.persisting")
        async with sessionmaker() as session:
            for f in candidates:
                session.add(
                    Candidate(
                        track_id=event.track_id,
                        uploader=f.uploader,
                        filename=f.filename,
                        size=f.size,
                        bitrate=f.bitrate,
                        codec=infer_codec(f.filename),
                        # Score/confidence are placeholders — scoring-worker
                        # owns these fields per WORKER_CONTRACTS.md.
                        score=0,
                        confidence=0.0,
                        source="slskd",
                    )
                )
            await session.commit()

        elapsed_ms = max(0, self._clock_ms() - start_ms)

        out = SearchCompleted(
            event_id=derive_search_event_id(event.event_id),
            emitted_at=self._now(),
            emitter=self.WORKER_NAME,
            lane="hot",
            track_id=event.track_id,
            candidate_count=len(candidates),
            search_time_ms=elapsed_ms,
        )
        await self.publisher.publish(out)
        await self._phase(event.track_id, "search.completed")
        logger.info(
            "search_completed",
            extra={
                "track_id": str(event.track_id),
                "input_event_id": str(event.event_id),
                "output_event_id": str(out.event_id),
                "candidate_count": len(candidates),
                "search_time_ms": elapsed_ms,
                "queries_run": queries_run,
            },
        )

    # ------------------------------------------------------------------ helpers

    async def _run_query(self, query: str) -> list[SlskdFile]:
        """One query: cache lookup first, then slskd with timeout enforcement.

        Timing: the inner slskd client has its own `timeout_s` for the poll
        phase (passed through below). The OUTER wait_for adds a per-query
        ceiling that absorbs slskd-client semaphore queueing on top of the
        actual work. Set to 10× the inner timeout because under parallel-
        events × parallel-queries the queue depth can reach ~90 with the
        worker-wide concurrency cap; without enough headroom every queued
        query times out before reaching slskd, leaving the track with no
        candidates and FAILED_REVIEW. Cache is NOT written on timeout.
        """
        cached = await self._cache.get(query)
        if cached is not None:
            logger.info("search_cache_hit", extra={"query": query, "count": len(cached)})
            return cached

        try:
            files = await asyncio.wait_for(
                self._slskd.search(query, timeout_s=self._per_query_timeout_s),
                timeout=self._per_query_timeout_s * 10,
            )
        except asyncio.TimeoutError:
            logger.warning("search_query_timeout", extra={"query": query})
            return []
        except Exception as exc:
            logger.warning(
                "search_query_failed",
                extra={"query": query, "error": str(exc)},
            )
            return []

        await self._cache.set(query, files)
        logger.info("search_cache_miss", extra={"query": query, "count": len(files)})
        return files


def _resolve_default_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Lazy import so unit tests that inject a sessionmaker don't pay the
    settings/engine bootstrap cost (and don't fail when DATABASE_URL is unset)."""
    from db.session import get_sessionmaker

    return get_sessionmaker()


__all__ = [
    "EARLY_STOP_RESULT_COUNT",
    "PER_QUERY_TIMEOUT_S",
    "SEARCH_NAMESPACE",
    "SearchWorker",
    "derive_search_event_id",
    "infer_codec",
]
