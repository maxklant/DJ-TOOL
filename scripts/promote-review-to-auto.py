"""One-shot back-fill: promote every pending review_queue row into the
download pipeline by emitting a synthetic `candidate.scored` event with
decision="auto".

Use when SCORING_AUTO_ACCEPT_ALL is enabled and you want the *existing*
review backlog drained without re-importing the playlist. New tracks emit
auto from scoring-worker directly; this script catches the ones already in
review_queue.

Idempotency: each emission gets a fresh event_id, but download-worker
dedups by `downloads.candidate_id` existing — so a re-run that bumps the
same candidates is a no-op once the first attempt commits a download row.

Run inside the api container so the network + DB URL resolve:
    docker compose exec api python /app/promote-review-to-auto.py
or, locally with .env loaded:
    .venv\\Scripts\\python.exe scripts\\promote-review-to-auto.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

# Make `from shared.X ...` importable when run from repo root.
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "services" / "api"))

import redis.asyncio as redis_asyncio  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

# Default to local-side connection URLs unless overridden — when running
# inside `docker compose exec`, the in-container compose service names work;
# from the host, we need 127.0.0.1.
DEFAULT_PG = os.environ.get(
    "POSTGRES_URL",
    "postgresql+asyncpg://dj:dj_dev_password@127.0.0.1:5432/dj_tool",
)
DEFAULT_REDIS = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")


def _async_url(url: str) -> str:
    if url.startswith("postgresql+asyncpg://"):
        return url
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://"):]
    return url


async def main() -> None:
    from db.models import Candidate, ReviewQueueEntry, Track  # noqa: E402
    from shared.queue.events import CandidateScored  # noqa: E402
    from shared.queue.publisher import EventPublisher  # noqa: E402

    pg_url = _async_url(DEFAULT_PG)
    engine = create_async_engine(pg_url)
    sessionmaker = async_sessionmaker(bind=engine, expire_on_commit=False)
    redis = redis_asyncio.from_url(DEFAULT_REDIS, decode_responses=True)
    publisher = EventPublisher(redis)

    promoted = 0
    skipped = 0
    async with sessionmaker() as session:
        rows = (
            await session.execute(
                select(ReviewQueueEntry, Track, Candidate)
                .join(Track, Track.id == ReviewQueueEntry.track_id)
                .join(Candidate, Candidate.id == ReviewQueueEntry.candidate_id)
                .where(ReviewQueueEntry.status == "pending")
            )
        ).all()

    print(f"found {len(rows)} pending review_queue rows with a candidate")

    for entry, track, cand in rows:
        if cand is None or entry.candidate_id is None:
            skipped += 1
            continue
        event = CandidateScored(
            event_id=uuid.uuid4(),
            emitted_at=datetime.now(timezone.utc),
            emitter="promote-review-to-auto",
            lane="hot",
            track_id=track.id,
            candidate_id=cand.id,
            score=float(cand.score or 0),
            confidence=float(cand.confidence or 1.0),
            decision="auto",
            gap_to_runner_up=0.0,
        )
        await publisher.publish(event)
        promoted += 1

    print(f"promoted {promoted}, skipped {skipped}")
    await redis.aclose()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
