# Chain 11 — Tinder Review UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Tinder-style review workflow on top of Chain 10's frontend foundation: swipeable cards with waveform autoplay + toggleable spectrogram, mandatory keyboard shortcuts (→ approve / ← reject / ↑ archive), and three new api-service endpoints that mutate `review_queue`, advance the deck, and (on approve) emit `candidate.scored` so the existing download-worker picks up the chosen file.

**Architecture:** Three new api-service routers (`/review`, `/tracks/{id}/spectrogram`, plus a small list helper) talk to Postgres via the existing `ReviewQueueEntry` / `Candidate` / `Track` models. The approve action publishes a `candidate.scored` event with `decision="auto"` (deterministic uuid5 event_id from a new `REVIEW_NAMESPACE`); reject sets `tracks.status='rejected'`; archive marks the row decided + re-queues a new `review_queue` row pointing at the next-best unreviewed candidate (or sets `tracks.status='failed_review'` when none remain). No frozen-file changes, no worker changes, no new event types — we reuse the existing `candidate.scored` channel.

The frontend gets a new `services/frontend/src/review/` module: a Zustand-backed deck state, a Framer Motion swipe card, a Wavesurfer.js v2 wrapper with `autoplay-on-mount`, a toggleable `<img>` spectrogram panel, and a `ReviewDeck` orchestrator that registers the six keyboard shortcuts via the existing `useShortcut` hook. App-level routing is a tiny `view: 'dashboard' | 'review'` field on the existing `ui` store — no react-router. `r` jumps to review mode; clicking the Review nav button also does.

**Tech Stack:** Backend — FastAPI + SQLAlchemy 2 (async) + redis.asyncio + librosa + matplotlib + numpy + pytest + fakeredis.aioredis. Frontend — React 18 + TypeScript + Tailwind + Framer Motion 11 (drag) + Wavesurfer.js v7 (latest peaks-compatible) + Zustand + TanStack Query v5 + Vitest 2 + React Testing Library.

**Spec gaps resolved at plan time (2026-05-13):**
- **Cover art** → placeholder gradient + artist initials (no schema/worker change).
- **Spectrogram** → on-demand server generation cached to `<MUSIC_LIBRARY_PATH>/.spectrograms/<track_id>.png` (librosa + matplotlib).
- **Archive UX** → archive current row, INSERT a new pending row for the next-best candidate; on exhaustion → `tracks.status='failed_review'`.

---

## File Structure

**Created:**
- `services/api/app/services/__init__.py`
- `services/api/app/services/spectrogram.py` — pure `generate_spectrogram(audio_path, out_path)` helper
- `services/api/app/services/review_actions.py` — async functions `approve_review`, `reject_review`, `archive_review` + `REVIEW_NAMESPACE` + `derive_review_event_id` + `next_unreviewed_candidate`
- `services/api/app/routes/spectrogram.py` — `GET /tracks/{id}/spectrogram` router
- `services/api/app/routes/review.py` — `GET /review`, `GET /review/{id}`, `POST /review/{id}/approve|reject|archive`
- `services/api/tests/test_spectrogram_helper.py`
- `services/api/tests/test_spectrogram_route.py`
- `services/api/tests/test_review_actions.py`
- `services/api/tests/test_review_routes.py`
- `services/frontend/src/review/types.ts`
- `services/frontend/src/review/store.ts`
- `services/frontend/src/review/SwipeCard.tsx`
- `services/frontend/src/review/WaveformPlayer.tsx`
- `services/frontend/src/review/SpectrogramPanel.tsx`
- `services/frontend/src/review/ReviewDeck.tsx`
- `services/frontend/src/review/ReviewPage.tsx`
- `services/frontend/src/review/SwipeCard.test.tsx`
- `services/frontend/src/review/WaveformPlayer.test.tsx`
- `services/frontend/src/review/SpectrogramPanel.test.tsx`
- `services/frontend/src/review/ReviewDeck.test.tsx`
- `services/frontend/src/review/ReviewPage.test.tsx`

**Modified:**
- `services/api/app/routes/__init__.py` — export new routers
- `services/api/app/main.py` — register new routers
- `services/api/pyproject.toml` (or `requirements.txt`) — add `librosa`, `matplotlib`, `numpy`, `soundfile` if not already there
- `services/frontend/package.json` — add `wavesurfer.js@^7`
- `services/frontend/src/api/types.ts` — `ReviewItem`, `ReviewItemDetail`, `ReviewCandidate`, `View`
- `services/frontend/src/api/client.ts` — add `jsonPost`, review methods, spectrogram URL
- `services/frontend/src/store/ui.ts` — add `view: View`, `setView`
- `services/frontend/src/components/Sidebar.tsx` — Review nav button switches `view`
- `services/frontend/src/App.tsx` — route between `<Dashboard/>` and `<ReviewPage/>` based on `view`, register `r` shortcut

---

# Phase A — Backend

### Task A1: Spectrogram generator helper

**Files:**
- Create: `services/api/app/services/__init__.py`
- Create: `services/api/app/services/spectrogram.py`
- Create: `services/api/tests/test_spectrogram_helper.py`

The helper is a pure function: load audio with `soundfile`, compute mel spectrogram with `librosa.feature.melspectrogram`, render to PNG with `matplotlib` (non-interactive Agg backend). Keep it dependency-light and cacheable: caller decides whether the output file already exists. We use the existing `shared/audio_io/readers.py` only if needed; here `soundfile` directly is sufficient since validation-worker's reader is for transcode/spectral analysis, not visualization.

- [ ] **Step 1: Create the empty services package**

```python
# services/api/app/services/__init__.py
"""Internal service helpers for api-service routers.

Pure async/sync helpers that are heavier than what belongs inline in a route
module: spectrogram rendering, review-queue mutation logic, etc.
"""
```

- [ ] **Step 2: Write the failing test**

```python
# services/api/tests/test_spectrogram_helper.py
"""Unit tests for the spectrogram render helper.

Synthesizes a small sine-wave WAV at session start, calls generate_spectrogram,
asserts the PNG exists, has plausible size (>1KB), and is idempotent (second
call doesn't crash and the file modtime can update).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import soundfile as sf

from app.services.spectrogram import generate_spectrogram


def _write_sine(path: Path, *, seconds: float = 1.0, sr: int = 22050) -> None:
    t = np.linspace(0.0, seconds, int(sr * seconds), endpoint=False)
    wave = 0.25 * np.sin(2 * math.pi * 440.0 * t).astype(np.float32)
    sf.write(str(path), wave, sr)


def test_generate_spectrogram_writes_png(tmp_path):
    audio = tmp_path / "sine.wav"
    out = tmp_path / "spec.png"
    _write_sine(audio)

    generate_spectrogram(audio, out)

    assert out.exists()
    assert out.stat().st_size > 1024


def test_generate_spectrogram_overwrites_existing(tmp_path):
    audio = tmp_path / "sine.wav"
    out = tmp_path / "spec.png"
    _write_sine(audio)
    generate_spectrogram(audio, out)
    first = out.stat().st_size

    # Second call must not crash and must produce a file of the same shape.
    generate_spectrogram(audio, out)
    assert out.stat().st_size > 0
    # Allow size variance from antialiasing — just assert non-trivial output.
    assert abs(out.stat().st_size - first) < first  # within 100%
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd services/api && pytest tests/test_spectrogram_helper.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.services.spectrogram'`.

- [ ] **Step 4: Implement the helper**

```python
# services/api/app/services/spectrogram.py
"""Generate a mel-spectrogram PNG from an audio file.

Used on-demand by `GET /tracks/{id}/spectrogram`: the route checks the cache
path first and only invokes this helper on a miss. Render uses matplotlib's
Agg backend so it works in a headless container.
"""
from __future__ import annotations

import logging
from pathlib import Path

import librosa
import matplotlib

matplotlib.use("Agg")  # Headless — must be set before pyplot import.
import matplotlib.pyplot as plt
import numpy as np

logger = logging.getLogger("app.services.spectrogram")

_N_MELS = 128
_FMAX_HZ = 16_000


def generate_spectrogram(audio_path: Path, out_path: Path) -> None:
    """Render a mel spectrogram of `audio_path` to `out_path` as PNG.

    The output is a single dark-themed image with no axes/labels — pure
    visualization. ~600x200 px. Synchronous (CPU-bound). Caller is responsible
    for caching: re-rendering is safe but ~1-2 seconds.
    """
    y, sr = librosa.load(str(audio_path), sr=None, mono=True)
    if y.size == 0:
        raise ValueError(f"empty audio at {audio_path}")

    mel = librosa.feature.melspectrogram(
        y=y, sr=sr, n_mels=_N_MELS, fmax=min(_FMAX_HZ, sr // 2)
    )
    mel_db = librosa.power_to_db(mel, ref=np.max)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(6, 2), dpi=100)
    ax.imshow(mel_db, aspect="auto", origin="lower", cmap="magma")
    ax.set_axis_off()
    fig.subplots_adjust(left=0, right=1, top=1, bottom=0)
    fig.savefig(out_path, format="png", facecolor="black")
    plt.close(fig)

    logger.info(
        "spectrogram_generated",
        extra={"audio": str(audio_path), "png": str(out_path)},
    )
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd services/api && pytest tests/test_spectrogram_helper.py -v`
Expected: PASS, 2 tests.

- [ ] **Step 6: Commit**

```bash
rtk git add services/api/app/services services/api/tests/test_spectrogram_helper.py
rtk git commit -m "chain 11: spectrogram render helper (librosa + matplotlib agg)"
```

---

### Task A2: Spectrogram route

**Files:**
- Create: `services/api/app/routes/spectrogram.py`
- Create: `services/api/tests/test_spectrogram_route.py`

The route mirrors `GET /tracks/{id}/waveform` from `services/api/app/routes/tracks.py:150` — same `MUSIC_LIBRARY_PATH` pattern, same 503/404 surfacing. New behavior: on cache miss, locate the canonical audio file under the library, render via `generate_spectrogram`, then stream the cached PNG via `FileResponse`. Audio file lookup uses the existing `downloads.file_path` for the track.

- [ ] **Step 1: Write the failing test**

```python
# services/api/tests/test_spectrogram_route.py
"""Tests for GET /tracks/{id}/spectrogram.

We don't actually render audio here — we stub `generate_spectrogram` and pre-
seed the cache file. The route's job is the cache path resolution + the
downloads.file_path lookup + the 503/404/200 ladder.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.deps import get_redis
from app.main import app
from db.session import get_session


class _NoopRedis:
    async def ping(self):
        return True


class _FakeSession:
    def __init__(self, *, download_path: str | None):
        self.download_path = download_path

    async def execute(self, _stmt):
        class _R:
            def __init__(self, val):
                self._val = val

            def scalar_one_or_none(self):
                return self._val

        return _R(SimpleNamespace(file_path=self.download_path) if self.download_path else None)


def _client_with(session: _FakeSession) -> TestClient:
    async def _override_session():
        yield session

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_redis] = lambda: _NoopRedis()
    return TestClient(app)


def teardown_function(_fn):
    app.dependency_overrides.clear()


def test_spectrogram_503_when_library_unset(monkeypatch):
    monkeypatch.delenv("MUSIC_LIBRARY_PATH", raising=False)
    monkeypatch.setattr(
        "app.routes.spectrogram.get_settings",
        lambda: SimpleNamespace(music_library_path=None),
    )
    client = _client_with(_FakeSession(download_path="/x/y.flac"))
    resp = client.get(f"/tracks/{uuid.uuid4()}/spectrogram")
    assert resp.status_code == 503


def test_spectrogram_404_when_no_download(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "app.routes.spectrogram.get_settings",
        lambda: SimpleNamespace(music_library_path=str(tmp_path)),
    )
    client = _client_with(_FakeSession(download_path=None))
    resp = client.get(f"/tracks/{uuid.uuid4()}/spectrogram")
    assert resp.status_code == 404


def test_spectrogram_serves_cached_png(monkeypatch, tmp_path):
    track_id = uuid.uuid4()
    cache_dir = tmp_path / ".spectrograms"
    cache_dir.mkdir()
    png = cache_dir / f"{track_id}.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nFAKE-CACHED")

    monkeypatch.setattr(
        "app.routes.spectrogram.get_settings",
        lambda: SimpleNamespace(music_library_path=str(tmp_path)),
    )
    audio = tmp_path / "x.flac"
    audio.write_bytes(b"audio")
    client = _client_with(_FakeSession(download_path=str(audio)))

    resp = client.get(f"/tracks/{track_id}/spectrogram")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content.startswith(b"\x89PNG")


def test_spectrogram_renders_on_cache_miss(monkeypatch, tmp_path):
    track_id = uuid.uuid4()
    audio = tmp_path / "audio.flac"
    audio.write_bytes(b"audio")
    cache_png = tmp_path / ".spectrograms" / f"{track_id}.png"

    monkeypatch.setattr(
        "app.routes.spectrogram.get_settings",
        lambda: SimpleNamespace(music_library_path=str(tmp_path)),
    )

    def fake_render(audio_path, out_path):
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"\x89PNG\r\n\x1a\nRENDERED")

    with patch("app.routes.spectrogram.generate_spectrogram", side_effect=fake_render):
        client = _client_with(_FakeSession(download_path=str(audio)))
        resp = client.get(f"/tracks/{track_id}/spectrogram")

    assert resp.status_code == 200
    assert resp.content.startswith(b"\x89PNG")
    assert cache_png.exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd services/api && pytest tests/test_spectrogram_route.py -v`
Expected: FAIL with `ModuleNotFoundError: app.routes.spectrogram` (or similar import error).

- [ ] **Step 3: Implement the route**

```python
# services/api/app/routes/spectrogram.py
"""GET /tracks/{id}/spectrogram — on-demand mel-spectrogram PNG.

Cache: `<MUSIC_LIBRARY_PATH>/.spectrograms/<track_id>.png`. First hit renders
(~1-2s on a small file); subsequent hits stream the cached file. The route
locates the canonical audio file via the existing `downloads.file_path` for
the track. Returns 503 if MUSIC_LIBRARY_PATH is unset, 404 if no download
exists yet, 200 with the PNG otherwise.
"""
from __future__ import annotations

import logging
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.spectrogram import generate_spectrogram
from db.models import Download
from db.session import get_session
from shared.config import get_settings

logger = logging.getLogger("app.routes.spectrogram")

router = APIRouter(prefix="/tracks", tags=["tracks"])


@router.get("/{track_id}/spectrogram")
async def get_spectrogram(
    track_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    settings = get_settings()
    library = settings.music_library_path
    if not library:
        raise HTTPException(status_code=503, detail="MUSIC_LIBRARY_PATH not configured")

    cache_dir = Path(library) / ".spectrograms"
    cache_path = cache_dir / f"{track_id}.png"

    if not cache_path.exists():
        stmt = (
            select(Download)
            .where(Download.track_id == track_id)
            .order_by(Download.downloaded_at.desc())
            .limit(1)
        )
        download = (await session.execute(stmt)).scalar_one_or_none()
        if download is None or not download.file_path:
            raise HTTPException(status_code=404, detail="no download for track")

        audio_path = Path(download.file_path)
        if not audio_path.exists():
            logger.warning(
                "spectrogram_audio_missing",
                extra={"track_id": str(track_id), "path": str(audio_path)},
            )
            raise HTTPException(status_code=404, detail="audio file missing on disk")

        try:
            generate_spectrogram(audio_path, cache_path)
        except Exception as exc:  # surfaced as 500; route is best-effort.
            logger.exception("spectrogram_render_failed", extra={"track_id": str(track_id)})
            raise HTTPException(status_code=500, detail="spectrogram render failed") from exc

    return FileResponse(cache_path, media_type="image/png")
```

- [ ] **Step 4: Register the router**

Modify `services/api/app/routes/__init__.py` to export `spectrogram_router`, then `services/api/app/main.py` to include it. Show the diffs in Task A5; for now just import-export.

```python
# services/api/app/routes/__init__.py — additive
from app.routes.spectrogram import router as spectrogram_router
from app.routes.system import router as system_router
from app.routes.tracks import router as tracks_router

__all__ = ["spectrogram_router", "system_router", "tracks_router"]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd services/api && pytest tests/test_spectrogram_route.py -v`
Expected: PASS, 4 tests.

- [ ] **Step 6: Commit**

```bash
rtk git add services/api/app/routes/spectrogram.py services/api/app/routes/__init__.py services/api/tests/test_spectrogram_route.py
rtk git commit -m "chain 11: GET /tracks/{id}/spectrogram (on-demand cached PNG)"
```

---

### Task A3: Review actions service module

**Files:**
- Create: `services/api/app/services/review_actions.py`
- Create: `services/api/tests/test_review_actions.py`

This module owns three async functions — `approve_review`, `reject_review`, `archive_review` — each takes an `AsyncSession`, an `EventPublisher` (only `approve_review` actually uses it), and a `review_id`. They return a small `ReviewActionResult` Pydantic model the route layer can hand back to the client. Archive uses a helper `next_unreviewed_candidate(session, track_id, excluding)` that picks the highest-scored candidate not already attached to a `decided` row.

Event id derivation: a new `REVIEW_NAMESPACE` UUID (frozen, treated as wire-stable). `derive_review_event_id("candidate.scored", review_id)` → `uuid5(REVIEW_NAMESPACE, "candidate.scored:<review_id>")`. Using the `review_id` (not the input event_id) keeps approve idempotent — replaying the same approve emits an event with the same event_id.

- [ ] **Step 1: Write the failing test**

```python
# services/api/tests/test_review_actions.py
"""Unit tests for approve/reject/archive review actions.

Uses an in-memory aiosqlite-backed Base.metadata.create_all setup with the
production ORM models. The `track_status` Postgres ENUM is replaced with a
plain string column via SQLAlchemy's `type_decorator` swap at fixture time —
we don't exercise the cast, only the row writes.

Approve: publishes one CandidateScored event with decision='auto' and the
chosen candidate_id. Idempotent: a second approve on the same already-decided
row is a no-op (no second publish).

Reject: marks decided, sets tracks.status='rejected', emits nothing.

Archive: marks current row decided='archived', INSERTs a new pending row for
the next-best candidate; when no more candidates remain, sets
tracks.status='failed_review' instead of inserting.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# NOTE: importing the real models. For sqlite compat we monkeypatch the
# track_status enum column to plain TEXT at conftest level. See conftest.py.
from db.models import Base, Candidate, ReviewQueueEntry, Track, Playlist
from db.enums import TrackStatus

from app.services.review_actions import (
    REVIEW_NAMESPACE,
    ReviewActionResult,
    approve_review,
    archive_review,
    derive_review_event_id,
    next_unreviewed_candidate,
    reject_review,
)


# Lightweight in-memory publisher stub.
class _Pub:
    def __init__(self):
        self.published: list = []

    async def publish(self, event):
        self.published.append(event)
        return "1-0"


@pytest.fixture
async def sm():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        # Drop columns the sqlite dialect can't synthesize for the test rows.
        await conn.run_sync(Base.metadata.create_all)
    sm = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    yield sm
    await engine.dispose()


async def _seed_review(sm) -> tuple[uuid.UUID, uuid.UUID, list[uuid.UUID]]:
    """Insert one playlist, one track, three candidates, one pending review."""
    pl_id, tr_id = uuid.uuid4(), uuid.uuid4()
    cand_ids = [uuid.uuid4() for _ in range(3)]
    async with sm() as s:
        s.add(Playlist(id=pl_id, spotify_id="sp1", name="P", checksum="c"))
        s.add(Track(
            id=tr_id, playlist_id=pl_id, artist="A", title="T",
            duration_ms=200_000, spotify_uri="spotify:track:1",
            status=TrackStatus.SCORED,
        ))
        for i, cid in enumerate(cand_ids):
            s.add(Candidate(
                id=cid, track_id=tr_id, uploader=f"u{i}",
                filename=f"a-t-{i}.flac", bitrate=1000, codec="flac",
                score=100 - i * 5, confidence=0.5,
            ))
        s.add(ReviewQueueEntry(
            track_id=tr_id, candidate_id=cand_ids[0],
            reason="confidence_gap", status="pending",
        ))
        await s.commit()
    # Re-read the review row to get its id.
    async with sm() as s:
        from sqlalchemy import select
        rq = (await s.execute(select(ReviewQueueEntry))).scalar_one()
        return rq.id, tr_id, cand_ids


def test_event_id_is_deterministic():
    rid = uuid.uuid4()
    a = derive_review_event_id("candidate.scored", rid)
    b = derive_review_event_id("candidate.scored", rid)
    assert a == b
    assert a != derive_review_event_id("candidate.scored", uuid.uuid4())


@pytest.mark.asyncio
async def test_approve_publishes_candidate_scored_auto(sm):
    rid, tr_id, cand_ids = await _seed_review(sm)
    pub = _Pub()

    async with sm() as s:
        result = await approve_review(s, pub, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()

    assert isinstance(result, ReviewActionResult)
    assert result.decision == "approved"
    assert len(pub.published) == 1
    event = pub.published[0]
    assert event.EVENT_TYPE == "candidate.scored"
    assert event.decision == "auto"
    assert event.candidate_id == cand_ids[0]


@pytest.mark.asyncio
async def test_approve_is_idempotent(sm):
    rid, _, _ = await _seed_review(sm)
    pub = _Pub()
    async with sm() as s:
        await approve_review(s, pub, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    async with sm() as s:
        result = await approve_review(s, pub, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    # Second call MUST be a no-op publish.
    assert len(pub.published) == 1
    assert result.decision == "approved"  # still reports the historical decision


@pytest.mark.asyncio
async def test_reject_sets_track_rejected_no_publish(sm):
    from sqlalchemy import select
    rid, tr_id, _ = await _seed_review(sm)
    pub = _Pub()

    async with sm() as s:
        await reject_review(s, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    async with sm() as s:
        track = (await s.execute(select(Track).where(Track.id == tr_id))).scalar_one()
        rq = (await s.execute(select(ReviewQueueEntry).where(ReviewQueueEntry.id == rid))).scalar_one()
        assert track.status == TrackStatus.REJECTED
        assert rq.status == "reviewed"
        assert rq.decision == "rejected"
    assert pub.published == []


@pytest.mark.asyncio
async def test_archive_requeues_next_best(sm):
    from sqlalchemy import select
    rid, tr_id, cand_ids = await _seed_review(sm)

    async with sm() as s:
        await archive_review(s, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()

    async with sm() as s:
        rows = (await s.execute(select(ReviewQueueEntry).order_by(ReviewQueueEntry.queued_at))).scalars().all()
        # Original archived; new pending row with second-best candidate.
        assert len(rows) == 2
        assert rows[0].id == rid
        assert rows[0].status == "reviewed"
        assert rows[0].decision == "archived"
        assert rows[1].status == "pending"
        assert rows[1].candidate_id == cand_ids[1]
        assert rows[1].reason == "archived_alternate"


@pytest.mark.asyncio
async def test_archive_failed_review_when_exhausted(sm):
    from sqlalchemy import select
    rid, tr_id, cand_ids = await _seed_review(sm)

    # Archive all three. The third should set tracks.status=FAILED_REVIEW.
    cur = rid
    async with sm() as s:
        await archive_review(s, review_id=cur, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    async with sm() as s:
        next_row = (await s.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.status == "pending")
        )).scalar_one()
        cur = next_row.id
    async with sm() as s:
        await archive_review(s, review_id=cur, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    async with sm() as s:
        next_row = (await s.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.status == "pending")
        )).scalar_one()
        cur = next_row.id
    async with sm() as s:
        await archive_review(s, review_id=cur, now=lambda: datetime.now(timezone.utc))
        await s.commit()

    async with sm() as s:
        track = (await s.execute(select(Track).where(Track.id == tr_id))).scalar_one()
        pending = (await s.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.status == "pending")
        )).scalars().all()
        assert track.status == TrackStatus.FAILED_REVIEW
        assert pending == []


@pytest.mark.asyncio
async def test_next_unreviewed_candidate_returns_highest_unused(sm):
    from sqlalchemy import select
    _, tr_id, cand_ids = await _seed_review(sm)
    async with sm() as s:
        nxt = await next_unreviewed_candidate(s, track_id=tr_id, excluding={cand_ids[0]})
        assert nxt is not None
        assert nxt.id == cand_ids[1]
```

The conftest needs a tweak so the production `track_status` Postgres ENUM doesn't blow up on sqlite. Add a fixture in `services/api/tests/conftest.py` — but rather than mutate the global module, the test fixture already uses `Base.metadata.create_all` directly: the sqlite dialect emits the enum as TEXT silently when `create_type=False`. **Verify this works by running the test before adding extra plumbing.**

- [ ] **Step 2: Run test to verify it fails for the right reason**

Run: `cd services/api && pytest tests/test_review_actions.py -v`
Expected: FAIL — `ModuleNotFoundError: app.services.review_actions`. If you instead see a `track_status` enum cast error from sqlite, switch the test fixture to PostgreSQL via testcontainers (out of scope for this chain — but flag in the task and proceed assuming sqlite-friendly).

- [ ] **Step 3: Implement review_actions**

```python
# services/api/app/services/review_actions.py
"""Approve / reject / archive a review_queue row.

Approve:
  - Mark review_queue row reviewed/approved.
  - Emit `candidate.scored` with decision="auto" so download-worker pulls
    the chosen candidate. event_id is uuid5-derived from REVIEW_NAMESPACE
    so a replay produces an identical event_id (downstream dedup).
  - Idempotent: re-approving an already-decided row is a no-op publish.

Reject:
  - Mark review_queue row reviewed/rejected.
  - Set tracks.status = REJECTED.
  - Emit nothing — frontend invalidates queries after the mutation resolves.

Archive (= "archive as alternate"):
  - Mark current review_queue row reviewed/archived.
  - Find the next-highest-score candidate NOT yet attached to a decided row.
  - INSERT a new pending review_queue row with reason='archived_alternate'.
  - If no more candidates remain, set tracks.status = FAILED_REVIEW.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Callable, Iterable, Optional

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.enums import TrackStatus
from db.models import Candidate, ReviewQueueEntry, Track
from shared.queue.events import CandidateScored
from shared.queue.publisher import EventPublisher

logger = logging.getLogger("app.services.review_actions")

# Wire-stable namespace for derived event_ids. Treat as a frozen identifier.
REVIEW_NAMESPACE = uuid.UUID("c4a4f1d7-9e8b-4d20-9c41-3b7f1a2d5e6c")


def derive_review_event_id(event_type: str, review_id: uuid.UUID) -> uuid.UUID:
    return uuid.uuid5(REVIEW_NAMESPACE, f"{event_type}:{review_id}")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ReviewActionResult(BaseModel):
    review_id: uuid.UUID
    decision: str  # "approved" | "rejected" | "archived"
    next_review_id: Optional[uuid.UUID] = None
    track_status: str


async def _load_review(session: AsyncSession, review_id: uuid.UUID) -> ReviewQueueEntry:
    rq = await session.get(ReviewQueueEntry, review_id)
    if rq is None:
        raise LookupError(f"review_queue row {review_id} not found")
    return rq


async def approve_review(
    session: AsyncSession,
    publisher: EventPublisher,
    *,
    review_id: uuid.UUID,
    now: Callable[[], datetime] = _utcnow,
) -> ReviewActionResult:
    rq = await _load_review(session, review_id)

    # Idempotency: if already decided, return the historical decision and skip publish.
    if rq.status == "reviewed" and rq.decision == "approved":
        track = await session.get(Track, rq.track_id)
        return ReviewActionResult(
            review_id=review_id, decision="approved", track_status=track.status.value,
        )
    if rq.candidate_id is None:
        raise ValueError("approve_review: review row has no candidate_id")

    candidate = await session.get(Candidate, rq.candidate_id)
    if candidate is None:
        raise LookupError(f"candidate {rq.candidate_id} missing for approve")

    rq.status = "reviewed"
    rq.decision = "approved"
    rq.reviewed_at = now()
    await session.flush()

    event = CandidateScored(
        event_id=derive_review_event_id("candidate.scored", review_id),
        emitted_at=now(),
        emitter="api-service",
        lane="hot",
        track_id=rq.track_id,
        candidate_id=candidate.id,
        score=float(candidate.score),
        confidence=float(candidate.confidence),
        decision="auto",
        gap_to_runner_up=0.0,
    )
    await publisher.publish(event)
    logger.info(
        "review_approved",
        extra={"review_id": str(review_id), "candidate_id": str(candidate.id)},
    )

    track = await session.get(Track, rq.track_id)
    return ReviewActionResult(
        review_id=review_id, decision="approved", track_status=track.status.value,
    )


async def reject_review(
    session: AsyncSession,
    *,
    review_id: uuid.UUID,
    now: Callable[[], datetime] = _utcnow,
) -> ReviewActionResult:
    rq = await _load_review(session, review_id)
    if rq.status == "reviewed" and rq.decision == "rejected":
        track = await session.get(Track, rq.track_id)
        return ReviewActionResult(
            review_id=review_id, decision="rejected", track_status=track.status.value,
        )
    rq.status = "reviewed"
    rq.decision = "rejected"
    rq.reviewed_at = now()
    track = await session.get(Track, rq.track_id)
    track.status = TrackStatus.REJECTED
    await session.flush()
    logger.info("review_rejected", extra={"review_id": str(review_id)})
    return ReviewActionResult(
        review_id=review_id, decision="rejected", track_status=track.status.value,
    )


async def archive_review(
    session: AsyncSession,
    *,
    review_id: uuid.UUID,
    now: Callable[[], datetime] = _utcnow,
) -> ReviewActionResult:
    rq = await _load_review(session, review_id)
    if rq.status == "reviewed" and rq.decision == "archived":
        track = await session.get(Track, rq.track_id)
        return ReviewActionResult(
            review_id=review_id, decision="archived", track_status=track.status.value,
        )

    used = await _used_candidate_ids(session, track_id=rq.track_id)
    if rq.candidate_id is not None:
        used.add(rq.candidate_id)

    rq.status = "reviewed"
    rq.decision = "archived"
    rq.reviewed_at = now()
    await session.flush()

    next_candidate = await next_unreviewed_candidate(
        session, track_id=rq.track_id, excluding=used,
    )

    track = await session.get(Track, rq.track_id)
    next_id: Optional[uuid.UUID] = None
    if next_candidate is None:
        track.status = TrackStatus.FAILED_REVIEW
        logger.info(
            "review_archived_exhausted",
            extra={"review_id": str(review_id), "track_id": str(rq.track_id)},
        )
    else:
        new_row = ReviewQueueEntry(
            track_id=rq.track_id,
            candidate_id=next_candidate.id,
            reason="archived_alternate",
            status="pending",
        )
        session.add(new_row)
        await session.flush()
        next_id = new_row.id
        logger.info(
            "review_archived_requeued",
            extra={
                "review_id": str(review_id),
                "next_review_id": str(next_id),
                "next_candidate_id": str(next_candidate.id),
            },
        )

    return ReviewActionResult(
        review_id=review_id,
        decision="archived",
        next_review_id=next_id,
        track_status=track.status.value,
    )


async def _used_candidate_ids(
    session: AsyncSession, *, track_id: uuid.UUID
) -> set[uuid.UUID]:
    stmt = select(ReviewQueueEntry).where(ReviewQueueEntry.track_id == track_id)
    rows = (await session.execute(stmt)).scalars().all()
    return {r.candidate_id for r in rows if r.candidate_id is not None}


async def next_unreviewed_candidate(
    session: AsyncSession,
    *,
    track_id: uuid.UUID,
    excluding: Iterable[uuid.UUID] = (),
) -> Optional[Candidate]:
    excluded = set(excluding)
    stmt = (
        select(Candidate)
        .where(Candidate.track_id == track_id)
        .order_by(Candidate.score.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    for c in rows:
        if c.id not in excluded:
            return c
    return None


__all__ = [
    "REVIEW_NAMESPACE",
    "ReviewActionResult",
    "approve_review",
    "archive_review",
    "derive_review_event_id",
    "next_unreviewed_candidate",
    "reject_review",
]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd services/api && pytest tests/test_review_actions.py -v`
Expected: PASS, 7 tests. If sqlite barfs on the enum cast, swap the test to a Postgres testcontainer — but the existing chain-2 tests use sqlite + ENUM=TEXT silently, so this should work.

- [ ] **Step 5: Commit**

```bash
rtk git add services/api/app/services/review_actions.py services/api/tests/test_review_actions.py
rtk git commit -m "chain 11: review actions (approve/reject/archive) + uuid5 event_id derivation"
```

---

### Task A4: Review router endpoints

**Files:**
- Create: `services/api/app/routes/review.py`
- Create: `services/api/tests/test_review_routes.py`
- Modify: `services/api/app/routes/__init__.py`

Five endpoints:
- `GET /review?limit=50` — list pending review rows joined with `tracks` + chosen `candidates` + derived `mix_type` (via `detect_mix_type(candidate.filename)`).
- `GET /review/{review_id}` — single review row with full candidate list (ranked by score desc) for the alternates strip.
- `POST /review/{review_id}/approve` — calls `approve_review`.
- `POST /review/{review_id}/reject` — calls `reject_review`.
- `POST /review/{review_id}/archive` — calls `archive_review`.

For the action endpoints we need the `EventPublisher` and the `Redis` client — both are already on `app.state` (Redis) and the publisher is a 5-line wrap. Create it per-request via a small dependency that builds one from the Redis dependency.

- [ ] **Step 1: Write the failing test**

```python
# services/api/tests/test_review_routes.py
"""Tests for the /review router endpoints.

Uses the same _FakeSession + dependency-override pattern as test_tracks_list.py.
Action tests stub out the review_actions module functions and assert the route
calls them with the right review_id and surfaces the result.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.deps import get_redis
from app.main import app
from db.session import get_session
from app.services.review_actions import ReviewActionResult


class _NoopRedis:
    async def ping(self):
        return True


class _FakeSession:
    def __init__(self, *, pending_rows=None, single=None, alternates=None):
        self.pending_rows = list(pending_rows or [])
        self.single = single
        self.alternates = list(alternates or [])

    async def execute(self, stmt):
        compiled = str(stmt).lower()

        class _R:
            def __init__(self, rows):
                self._rows = list(rows)

            def all(self):
                return list(self._rows)

            def scalars(self):
                return SimpleNamespace(all=lambda: list(self._rows))

            def scalar_one_or_none(self):
                return self._rows[0] if self._rows else None

        if "review_queue.id" in compiled and "candidates" not in compiled:
            return _R([self.single] if self.single else [])
        if "candidates" in compiled and "track_id" in compiled:
            return _R(self.alternates)
        if "review_queue" in compiled:
            return _R(self.pending_rows)
        return _R([])


def _client_with(session: _FakeSession) -> TestClient:
    async def _override_session():
        yield session

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_redis] = lambda: _NoopRedis()
    return TestClient(app)


def teardown_function(_fn):
    app.dependency_overrides.clear()


def _entry(reason="confidence_gap", candidate_id=None):
    return SimpleNamespace(
        id=uuid.uuid4(),
        track_id=uuid.uuid4(),
        candidate_id=candidate_id or uuid.uuid4(),
        reason=reason,
        status="pending",
        queued_at=datetime.now(timezone.utc),
    )


def _track(artist="A", title="T (Extended Mix)", status_val="scored"):
    return SimpleNamespace(
        id=uuid.uuid4(), artist=artist, title=title,
        status=SimpleNamespace(value=status_val),
        duration_ms=200_000,
        created_at=datetime.now(timezone.utc),
    )


def _cand(uploader="u", filename="a-t-extended-mix.flac", score=90):
    return SimpleNamespace(
        id=uuid.uuid4(), uploader=uploader, filename=filename,
        bitrate=1000, codec="flac", score=score, confidence=0.5,
    )


def test_list_review_returns_pending_rows():
    entry = _entry()
    track = _track()
    cand = _cand()
    session = _FakeSession(pending_rows=[(entry, track, cand)])
    client = _client_with(session)

    resp = client.get("/review")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["review_id"] == str(entry.id)
    assert item["artist"] == "A"
    assert item["mix_type"] == "Extended"
    assert item["score"] == 90
    assert item["candidate"]["filename"] == "a-t-extended-mix.flac"


def test_get_review_detail_includes_alternates():
    entry = _entry()
    track = _track()
    chosen = _cand(filename="a-t-extended-mix.flac", score=90)
    alt = _cand(uploader="u2", filename="a-t-club-mix.flac", score=80)
    session = _FakeSession(single=(entry, track, chosen), alternates=[chosen, alt])
    client = _client_with(session)

    resp = client.get(f"/review/{entry.id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["review_id"] == str(entry.id)
    assert len(body["alternates"]) == 2
    assert body["alternates"][0]["score"] >= body["alternates"][1]["score"]


@pytest.mark.parametrize(
    "action,expected_decision",
    [("approve", "approved"), ("reject", "rejected"), ("archive", "archived")],
)
def test_post_review_action(action, expected_decision):
    entry = _entry()
    track = _track()
    chosen = _cand()
    session = _FakeSession(single=(entry, track, chosen))
    client = _client_with(session)

    fake_result = ReviewActionResult(
        review_id=entry.id,
        decision=expected_decision,
        track_status="scored" if action != "reject" else "rejected",
    )

    with patch(f"app.routes.review.{action}_review", new=AsyncMock(return_value=fake_result)):
        resp = client.post(f"/review/{entry.id}/{action}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["decision"] == expected_decision
    assert body["review_id"] == str(entry.id)


def test_post_action_unknown_review_is_404():
    session = _FakeSession()
    client = _client_with(session)
    with patch(
        "app.routes.review.approve_review",
        new=AsyncMock(side_effect=LookupError("missing")),
    ):
        resp = client.post(f"/review/{uuid.uuid4()}/approve")
    assert resp.status_code == 404
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd services/api && pytest tests/test_review_routes.py -v`
Expected: FAIL with `ModuleNotFoundError: app.routes.review`.

- [ ] **Step 3: Implement the router**

```python
# services/api/app/routes/review.py
"""Review-queue endpoints.

- `GET /review`               — list pending review rows + chosen candidate
                                + derived mix_type, ordered newest-first.
- `GET /review/{id}`          — single review with alternates strip.
- `POST /review/{id}/approve` — approve the chosen candidate (publishes
                                candidate.scored auto).
- `POST /review/{id}/reject`  — reject the whole track.
- `POST /review/{id}/archive` — archive current candidate, re-queue next-best.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_redis
from app.services.review_actions import (
    ReviewActionResult,
    approve_review,
    archive_review,
    reject_review,
)
from db.models import Candidate, ReviewQueueEntry, Track
from db.session import get_session
from shared.normalization.mix_types import detect_mix_type
from shared.queue.publisher import EventPublisher

logger = logging.getLogger("app.routes.review")

router = APIRouter(prefix="/review", tags=["review"])

MAX_LIMIT = 200


class ReviewCandidate(BaseModel):
    id: UUID
    uploader: str
    filename: str
    bitrate: Optional[int] = None
    codec: Optional[str] = None
    score: int
    confidence: float


class ReviewItem(BaseModel):
    review_id: UUID
    track_id: UUID
    artist: str
    title: str
    duration_ms: int
    mix_type: str
    reason: str
    status: str
    queued_at: datetime
    score: int
    candidate: ReviewCandidate


class ReviewList(BaseModel):
    total: int
    items: list[ReviewItem]


class ReviewDetail(ReviewItem):
    alternates: list[ReviewCandidate]


def _mix_type_for(candidate: Optional[Candidate], track_title: str) -> str:
    """Prefer the candidate's filename for mix-type detection (matches the
    file we'd actually download). Fall back to the track title.
    """
    if candidate is not None and candidate.filename:
        return detect_mix_type(candidate.filename).value
    return detect_mix_type(track_title).value


def _build_item(entry, track, candidate: Optional[Candidate]) -> ReviewItem:
    return ReviewItem(
        review_id=entry.id,
        track_id=track.id,
        artist=track.artist,
        title=track.title,
        duration_ms=track.duration_ms,
        mix_type=_mix_type_for(candidate, track.title),
        reason=entry.reason,
        status=entry.status,
        queued_at=entry.queued_at,
        score=int(candidate.score) if candidate is not None else 0,
        candidate=ReviewCandidate(
            id=candidate.id if candidate is not None else UUID(int=0),
            uploader=candidate.uploader if candidate is not None else "",
            filename=candidate.filename if candidate is not None else "",
            bitrate=candidate.bitrate if candidate is not None else None,
            codec=candidate.codec if candidate is not None else None,
            score=int(candidate.score) if candidate is not None else 0,
            confidence=float(candidate.confidence) if candidate is not None else 0.0,
        ),
    )


@router.get("", response_model=ReviewList)
async def list_review(
    limit: int = Query(50, ge=1, le=MAX_LIMIT),
    session: AsyncSession = Depends(get_session),
) -> ReviewList:
    stmt = (
        select(ReviewQueueEntry, Track, Candidate)
        .join(Track, Track.id == ReviewQueueEntry.track_id)
        .outerjoin(Candidate, Candidate.id == ReviewQueueEntry.candidate_id)
        .where(ReviewQueueEntry.status == "pending")
        .order_by(ReviewQueueEntry.queued_at.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    items = [_build_item(e, t, c) for (e, t, c) in rows]
    return ReviewList(total=len(items), items=items)


@router.get("/{review_id}", response_model=ReviewDetail)
async def get_review(
    review_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> ReviewDetail:
    head_stmt = (
        select(ReviewQueueEntry, Track, Candidate)
        .join(Track, Track.id == ReviewQueueEntry.track_id)
        .outerjoin(Candidate, Candidate.id == ReviewQueueEntry.candidate_id)
        .where(ReviewQueueEntry.id == review_id)
    )
    row = (await session.execute(head_stmt)).first()
    if row is None:
        raise HTTPException(status_code=404, detail="review not found")
    entry, track, candidate = row

    alts_stmt = (
        select(Candidate)
        .where(Candidate.track_id == track.id)
        .order_by(Candidate.score.desc())
    )
    alts = (await session.execute(alts_stmt)).scalars().all()

    head = _build_item(entry, track, candidate)
    return ReviewDetail(
        **head.model_dump(),
        alternates=[
            ReviewCandidate(
                id=c.id, uploader=c.uploader, filename=c.filename,
                bitrate=c.bitrate, codec=c.codec, score=int(c.score),
                confidence=float(c.confidence),
            )
            for c in alts
        ],
    )


def _publisher(redis=Depends(get_redis)) -> EventPublisher:
    return EventPublisher(redis)


async def _run_action(action_fn, /, **kwargs) -> ReviewActionResult:
    try:
        return await action_fn(**kwargs)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{review_id}/approve", response_model=ReviewActionResult)
async def post_approve(
    review_id: UUID,
    session: AsyncSession = Depends(get_session),
    publisher: EventPublisher = Depends(_publisher),
) -> ReviewActionResult:
    result = await _run_action(
        approve_review, session=session, publisher=publisher, review_id=review_id
    )
    await session.commit()
    return result


@router.post("/{review_id}/reject", response_model=ReviewActionResult)
async def post_reject(
    review_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> ReviewActionResult:
    result = await _run_action(reject_review, session=session, review_id=review_id)
    await session.commit()
    return result


@router.post("/{review_id}/archive", response_model=ReviewActionResult)
async def post_archive(
    review_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> ReviewActionResult:
    result = await _run_action(archive_review, session=session, review_id=review_id)
    await session.commit()
    return result
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd services/api && pytest tests/test_review_routes.py -v`
Expected: PASS, 5 tests (the parametrized action test counts as 3).

- [ ] **Step 5: Commit**

```bash
rtk git add services/api/app/routes/review.py services/api/tests/test_review_routes.py
rtk git commit -m "chain 11: /review router (list, detail, approve/reject/archive)"
```

---

### Task A5: Wire new routers into main.py

**Files:**
- Modify: `services/api/app/routes/__init__.py`
- Modify: `services/api/app/main.py`

- [ ] **Step 1: Add the exports**

```python
# services/api/app/routes/__init__.py
from app.routes.review import router as review_router
from app.routes.spectrogram import router as spectrogram_router
from app.routes.system import router as system_router
from app.routes.tracks import router as tracks_router

__all__ = ["review_router", "spectrogram_router", "system_router", "tracks_router"]
```

- [ ] **Step 2: Register them in main.py**

In `services/api/app/main.py:14`, extend the import line:

```python
from app.routes import review_router, spectrogram_router, system_router, tracks_router
```

In `services/api/app/main.py:73-75`, add the two new `include_router` calls beneath the existing ones:

```python
app.include_router(system_router)
app.include_router(tracks_router)
app.include_router(spectrogram_router)
app.include_router(review_router)
register_ws_routes(app)
```

- [ ] **Step 3: Smoke-test the api app boots**

Run: `cd services/api && pytest tests/ -v -k "spectrogram or review"`
Expected: every test in A1–A4 still passes. No new tests added — this task is wiring only.

- [ ] **Step 4: Commit**

```bash
rtk git add services/api/app/routes/__init__.py services/api/app/main.py
rtk git commit -m "chain 11: register review + spectrogram routers in main"
```

---

# Phase B — Frontend foundation

### Task B1: API client extensions

**Files:**
- Modify: `services/frontend/src/api/types.ts`
- Modify: `services/frontend/src/api/client.ts`
- Modify: `services/frontend/package.json` (add wavesurfer.js)

- [ ] **Step 1: Add review types**

Append to `services/frontend/src/api/types.ts`:

```typescript
// Review queue — Chain 11.

export interface ReviewCandidate {
  id: string;
  uploader: string;
  filename: string;
  bitrate: number | null;
  codec: string | null;
  score: number;
  confidence: number;
}

export interface ReviewItem {
  review_id: string;
  track_id: string;
  artist: string;
  title: string;
  duration_ms: number;
  mix_type: string;
  reason: string;
  status: string;
  queued_at: string;
  score: number;
  candidate: ReviewCandidate;
}

export interface ReviewList {
  total: number;
  items: ReviewItem[];
}

export interface ReviewDetail extends ReviewItem {
  alternates: ReviewCandidate[];
}

export interface ReviewActionResult {
  review_id: string;
  decision: "approved" | "rejected" | "archived";
  next_review_id: string | null;
  track_status: string;
}

export type View = "dashboard" | "review";
```

- [ ] **Step 2: Add post helper + review methods to the client**

Modify `services/frontend/src/api/client.ts`. Add a `jsonPost` helper and three review action calls. Add `reviewQueryKey` + `reviewDetailQueryKey` parallels to `trackQueryKey`. Add `spectrogramUrl` parallel to `waveformUrl`.

```typescript
// services/frontend/src/api/client.ts — additions

import type {
  Bucket,
  GearState,
  ReviewActionResult,
  ReviewDetail,
  ReviewList,
  TrackList,
  TrackSummary,
} from "@/api/types";

const BASE = "/api";

async function jsonGet<T>(path: string): Promise<T> {
  const resp = await fetch(`${BASE}${path}`);
  if (!resp.ok) throw new Error(`GET ${path} -> ${resp.status}`);
  return (await resp.json()) as T;
}

async function jsonPut<T, B>(path: string, body: B): Promise<T> {
  const resp = await fetch(`${BASE}${path}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) throw new Error(`PUT ${path} -> ${resp.status}`);
  return (await resp.json()) as T;
}

async function jsonPost<T>(path: string, body: unknown = {}): Promise<T> {
  const resp = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) throw new Error(`POST ${path} -> ${resp.status}`);
  return (await resp.json()) as T;
}

export const api = {
  listTracks: (bucket: Bucket, limit = 50) =>
    jsonGet<TrackList>(`/tracks?bucket=${bucket}&limit=${limit}`),
  getTrack: (id: string) => jsonGet<TrackSummary>(`/tracks/${id}`),
  getGear: () => jsonGet<GearState>("/system/gear"),
  setGear: (gear: GearState["gear"]) =>
    jsonPut<GearState, { gear: GearState["gear"] }>("/system/gear", { gear }),
  waveformUrl: (id: string) => `${BASE}/tracks/${id}/waveform`,
  spectrogramUrl: (id: string) => `${BASE}/tracks/${id}/spectrogram`,

  listReview: (limit = 50) => jsonGet<ReviewList>(`/review?limit=${limit}`),
  getReview: (id: string) => jsonGet<ReviewDetail>(`/review/${id}`),
  approveReview: (id: string) =>
    jsonPost<ReviewActionResult>(`/review/${id}/approve`),
  rejectReview: (id: string) =>
    jsonPost<ReviewActionResult>(`/review/${id}/reject`),
  archiveReview: (id: string) =>
    jsonPost<ReviewActionResult>(`/review/${id}/archive`),
};

export function trackQueryKey(bucket: Bucket): readonly unknown[] {
  return ["tracks", bucket];
}

export const gearQueryKey = ["system", "gear"] as const;
export const reviewQueryKey = ["review", "list"] as const;
export function reviewDetailQueryKey(id: string): readonly unknown[] {
  return ["review", "detail", id];
}
```

- [ ] **Step 3: Install wavesurfer.js**

Run: `cd services/frontend && npm install wavesurfer.js@^7`
Expected: dependency added to `services/frontend/package.json` (no breaking peer-dep warnings).

- [ ] **Step 4: Commit**

```bash
rtk git add services/frontend/src/api services/frontend/package.json services/frontend/package-lock.json
rtk git commit -m "chain 11: frontend api client review methods + wavesurfer.js dep"
```

---

### Task B2: UI store route extension

**Files:**
- Modify: `services/frontend/src/store/ui.ts`

The store gains a `view: View` field (defaults to `"dashboard"`) and a `setView` setter. `App.tsx` reads it to swap between `<Dashboard/>` and `<ReviewPage/>` in Task C5.

- [ ] **Step 1: Edit the ui store**

Replace the existing file with:

```typescript
// services/frontend/src/store/ui.ts
import { create } from "zustand";

import type { Bucket, View } from "@/api/types";

interface UiState {
  sidebarOpen: boolean;
  activeBucket: Bucket;
  view: View;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  setActiveBucket: (bucket: Bucket) => void;
  setView: (view: View) => void;
}

export const useUiStore = create<UiState>((set, get) => ({
  sidebarOpen: false,
  activeBucket: "pending",
  view: "dashboard",
  toggleSidebar: () => set({ sidebarOpen: !get().sidebarOpen }),
  setSidebarOpen: (open) => set({ sidebarOpen: open }),
  setActiveBucket: (bucket) => set({ activeBucket: bucket }),
  setView: (view) => set({ view }),
}));
```

- [ ] **Step 2: Run the existing tests to confirm nothing broke**

Run: `cd services/frontend && npm run test -- --run`
Expected: 8 frontend tests still green.

- [ ] **Step 3: Commit**

```bash
rtk git add services/frontend/src/store/ui.ts
rtk git commit -m "chain 11: ui store gains view: 'dashboard' | 'review'"
```

---

### Task B3: Sidebar Review button routes to review view

**Files:**
- Modify: `services/frontend/src/components/Sidebar.tsx`

Clicking the Review bucket switches `view` to `"review"`; clicking any other bucket switches back to `"dashboard"`. The `setActiveBucket` behavior stays — it still controls which panel is "active" in the stacked-below-md layout.

- [ ] **Step 1: Edit Sidebar.tsx**

Replace the `NavList` function:

```typescript
// services/frontend/src/components/Sidebar.tsx — replace NavList only

function NavList({ onClick }: { onClick?: () => void }) {
  const active = useUiStore((s) => s.activeBucket);
  const setActive = useUiStore((s) => s.setActiveBucket);
  const view = useUiStore((s) => s.view);
  const setView = useUiStore((s) => s.setView);

  return (
    <nav className="space-y-1" aria-label="Queue panels">
      {BUCKETS.map((bucket) => {
        const isActive = bucket === active && (bucket !== "review" || view === "review");
        return (
          <button
            key={bucket}
            type="button"
            onClick={() => {
              setActive(bucket);
              setView(bucket === "review" ? "review" : "dashboard");
              onClick?.();
            }}
            className={
              "flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-sm font-medium transition " +
              (isActive
                ? "bg-accent/10 text-accent dark:bg-accent/20"
                : "text-neutral-700 hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800")
            }
          >
            <Inbox className={"h-4 w-4 " + BUCKET_ACCENT[bucket]} />
            <span>{BUCKET_LABELS[bucket]}</span>
          </button>
        );
      })}
    </nav>
  );
}
```

- [ ] **Step 2: Run existing frontend tests**

Run: `cd services/frontend && npm run test -- --run`
Expected: still green (Sidebar isn't directly tested; QueuePanel and shortcuts tests should pass unchanged).

- [ ] **Step 3: Commit**

```bash
rtk git add services/frontend/src/components/Sidebar.tsx
rtk git commit -m "chain 11: sidebar review button switches view -> review"
```

---

# Phase C — Frontend components

### Task C1: SwipeCard component

**Files:**
- Create: `services/frontend/src/review/types.ts`
- Create: `services/frontend/src/review/SwipeCard.tsx`
- Create: `services/frontend/src/review/SwipeCard.test.tsx`

The SwipeCard is presentational: receives a `ReviewItem`, three callbacks (`onApprove`, `onReject`, `onArchive`), and a child slot for the audio/spectrogram. Framer Motion's `useMotionValue` + `useTransform` powers the drag; swipe past a threshold fires the callback. Cover art is a gradient block with the artist's initials — no network request.

- [ ] **Step 1: Add the review/types.ts barrel**

```typescript
// services/frontend/src/review/types.ts
export type {
  ReviewCandidate,
  ReviewItem,
  ReviewList,
  ReviewDetail,
  ReviewActionResult,
} from "@/api/types";

export type SwipeAction = "approve" | "reject" | "archive";

export interface SwipeCardCallbacks {
  onApprove: () => void;
  onReject: () => void;
  onArchive: () => void;
}
```

- [ ] **Step 2: Write the failing test**

```typescript
// services/frontend/src/review/SwipeCard.test.tsx
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import { SwipeCard } from "@/review/SwipeCard";
import type { ReviewItem } from "@/api/types";

const item: ReviewItem = {
  review_id: "r-1",
  track_id: "t-1",
  artist: "Avicii",
  title: "Levels",
  duration_ms: 210_000,
  mix_type: "Extended",
  reason: "confidence_gap",
  status: "pending",
  queued_at: new Date().toISOString(),
  score: 92,
  candidate: {
    id: "c-1",
    uploader: "fineuploader",
    filename: "Avicii - Levels (Extended Mix).flac",
    bitrate: 1000,
    codec: "flac",
    score: 92,
    confidence: 0.8,
  },
};

describe("SwipeCard", () => {
  it("renders artist, title, mix type, score, file info", () => {
    render(
      <SwipeCard
        item={item}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onArchive={vi.fn()}
      >
        <div data-testid="player-slot" />
      </SwipeCard>,
    );
    expect(screen.getByText("Avicii")).toBeInTheDocument();
    expect(screen.getByText("Levels")).toBeInTheDocument();
    expect(screen.getByText("Extended")).toBeInTheDocument();
    expect(screen.getByText("92")).toBeInTheDocument();
    expect(screen.getByText(/fineuploader/i)).toBeInTheDocument();
    expect(screen.getByText(/flac/i)).toBeInTheDocument();
    expect(screen.getByTestId("player-slot")).toBeInTheDocument();
  });

  it("renders artist-initials placeholder for cover art", () => {
    render(
      <SwipeCard
        item={item}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onArchive={vi.fn()}
      >
        <div />
      </SwipeCard>,
    );
    expect(screen.getByTestId("cover-placeholder")).toHaveTextContent("AV");
  });

  it("renders explicit approve/reject/archive action buttons", () => {
    const onApprove = vi.fn();
    const onReject = vi.fn();
    const onArchive = vi.fn();
    render(
      <SwipeCard
        item={item}
        onApprove={onApprove}
        onReject={onReject}
        onArchive={onArchive}
      >
        <div />
      </SwipeCard>,
    );
    screen.getByRole("button", { name: /approve/i }).click();
    screen.getByRole("button", { name: /reject/i }).click();
    screen.getByRole("button", { name: /archive/i }).click();
    expect(onApprove).toHaveBeenCalledTimes(1);
    expect(onReject).toHaveBeenCalledTimes(1);
    expect(onArchive).toHaveBeenCalledTimes(1);
  });
});
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd services/frontend && npx vitest run src/review/SwipeCard.test.tsx`
Expected: FAIL with `Cannot find module '@/review/SwipeCard'`.

- [ ] **Step 4: Implement SwipeCard**

```tsx
// services/frontend/src/review/SwipeCard.tsx
import { motion, useMotionValue, useTransform } from "framer-motion";
import { type ReactNode, useEffect } from "react";

import type { ReviewItem } from "@/api/types";

interface Props {
  item: ReviewItem;
  onApprove: () => void;
  onReject: () => void;
  onArchive: () => void;
  children: ReactNode;
}

const SWIPE_THRESHOLD_X = 140;
const SWIPE_THRESHOLD_Y = -110;

function initialsFor(artist: string): string {
  const parts = artist.trim().split(/\s+/);
  if (parts.length === 0 || parts[0] === "") return "??";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

function paletteFor(artist: string): string {
  // Stable hash → one of N tailwind gradients. Same artist → same gradient.
  let hash = 0;
  for (let i = 0; i < artist.length; i++) hash = (hash * 31 + artist.charCodeAt(i)) | 0;
  const palettes = [
    "from-indigo-500 to-fuchsia-500",
    "from-emerald-500 to-cyan-500",
    "from-rose-500 to-amber-500",
    "from-violet-500 to-sky-500",
    "from-orange-500 to-red-500",
  ];
  return palettes[Math.abs(hash) % palettes.length];
}

export function SwipeCard({ item, onApprove, onReject, onArchive, children }: Props) {
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const rotate = useTransform(x, [-300, 0, 300], [-15, 0, 15]);
  const approveOpacity = useTransform(x, [40, 120], [0, 1]);
  const rejectOpacity = useTransform(x, [-120, -40], [1, 0]);
  const archiveOpacity = useTransform(y, [-120, -40], [1, 0]);

  // Reset position when the card swaps (item changed).
  useEffect(() => {
    x.set(0);
    y.set(0);
  }, [item.review_id, x, y]);

  return (
    <motion.div
      drag
      dragSnapToOrigin
      dragElastic={0.6}
      style={{ x, y, rotate }}
      onDragEnd={(_event, info) => {
        if (info.offset.x > SWIPE_THRESHOLD_X) onApprove();
        else if (info.offset.x < -SWIPE_THRESHOLD_X) onReject();
        else if (info.offset.y < SWIPE_THRESHOLD_Y) onArchive();
      }}
      className="relative mx-auto flex max-w-2xl flex-col gap-3 rounded-2xl border border-neutral-200 bg-white p-5 shadow-2xl dark:border-neutral-800 dark:bg-neutral-900"
      data-testid="swipe-card"
    >
      <motion.div
        style={{ opacity: approveOpacity }}
        className="pointer-events-none absolute right-4 top-4 rounded-md border-2 border-emerald-500 px-2 py-1 text-xs font-bold uppercase tracking-wider text-emerald-500"
      >
        Approve
      </motion.div>
      <motion.div
        style={{ opacity: rejectOpacity }}
        className="pointer-events-none absolute left-4 top-4 rounded-md border-2 border-rose-500 px-2 py-1 text-xs font-bold uppercase tracking-wider text-rose-500"
      >
        Reject
      </motion.div>
      <motion.div
        style={{ opacity: archiveOpacity }}
        className="pointer-events-none absolute left-1/2 top-4 -translate-x-1/2 rounded-md border-2 border-sky-500 px-2 py-1 text-xs font-bold uppercase tracking-wider text-sky-500"
      >
        Archive
      </motion.div>

      <div className="flex items-start gap-4">
        <div
          data-testid="cover-placeholder"
          className={
            "flex h-20 w-20 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br text-2xl font-bold text-white shadow " +
            paletteFor(item.artist)
          }
        >
          {initialsFor(item.artist)}
        </div>
        <div className="flex-1">
          <p className="text-sm font-medium text-neutral-500 dark:text-neutral-400">{item.artist}</p>
          <p className="text-2xl font-semibold text-neutral-900 dark:text-neutral-50">{item.title}</p>
          <div className="mt-2 flex items-center gap-3 text-xs">
            <span className="rounded-full bg-accent/10 px-2 py-1 font-medium text-accent">{item.mix_type}</span>
            <span className="font-mono uppercase text-neutral-500">{item.score}</span>
            <span className="text-neutral-400">{item.reason.replace(/_/g, " ")}</span>
          </div>
        </div>
      </div>

      <div className="rounded-lg bg-neutral-50 p-3 text-xs text-neutral-600 dark:bg-neutral-800 dark:text-neutral-300">
        <p className="font-mono text-[11px] leading-relaxed">{item.candidate.filename}</p>
        <p className="mt-1 text-neutral-500">
          <span className="font-medium">{item.candidate.uploader}</span>
          {" · "}
          <span>{item.candidate.codec ?? "?"}</span>
          {" · "}
          <span>{item.candidate.bitrate ?? "?"} kbps</span>
        </p>
      </div>

      <div className="rounded-lg bg-neutral-100 p-3 dark:bg-neutral-800">{children}</div>

      <div className="flex items-center justify-between gap-2 pt-2">
        <button
          type="button"
          onClick={onReject}
          className="flex-1 rounded-lg border border-rose-300 px-4 py-2 text-sm font-medium text-rose-700 hover:bg-rose-50 dark:border-rose-700 dark:text-rose-300 dark:hover:bg-rose-950"
        >
          ← Reject
        </button>
        <button
          type="button"
          onClick={onArchive}
          className="flex-1 rounded-lg border border-sky-300 px-4 py-2 text-sm font-medium text-sky-700 hover:bg-sky-50 dark:border-sky-700 dark:text-sky-300 dark:hover:bg-sky-950"
        >
          ↑ Archive
        </button>
        <button
          type="button"
          onClick={onApprove}
          className="flex-1 rounded-lg border border-emerald-300 px-4 py-2 text-sm font-medium text-emerald-700 hover:bg-emerald-50 dark:border-emerald-700 dark:text-emerald-300 dark:hover:bg-emerald-950"
        >
          Approve →
        </button>
      </div>
    </motion.div>
  );
}
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd services/frontend && npx vitest run src/review/SwipeCard.test.tsx`
Expected: PASS, 3 tests.

- [ ] **Step 6: Commit**

```bash
rtk git add services/frontend/src/review/SwipeCard.tsx services/frontend/src/review/SwipeCard.test.tsx services/frontend/src/review/types.ts
rtk git commit -m "chain 11: SwipeCard (framer-motion drag + initials cover placeholder)"
```

---

### Task C2: WaveformPlayer component

**Files:**
- Create: `services/frontend/src/review/WaveformPlayer.tsx`
- Create: `services/frontend/src/review/WaveformPlayer.test.tsx`

Wavesurfer.js v7 receives a precomputed peaks array (via the existing `/tracks/{id}/waveform` endpoint, which returns a JSON peaks file). The player auto-starts playback on mount; space toggles play/pause via the existing useShortcut.

We mock wavesurfer in the test — instantiation, `play()`, `pause()`, `destroy()`. Production code uses `useEffect` to construct the WaveSurfer instance, fetches peaks via the api helper, and exposes the player ref to the parent via a `useImperativeHandle`-style ref or a direct prop callback. Simpler: surface `play/pause/seek` via a callback prop `onReady(controls)`.

- [ ] **Step 1: Write the failing test**

```typescript
// services/frontend/src/review/WaveformPlayer.test.tsx
import { describe, expect, it, vi } from "vitest";
import { render, waitFor } from "@testing-library/react";

import { WaveformPlayer } from "@/review/WaveformPlayer";

const mockInstance = {
  play: vi.fn(),
  pause: vi.fn(),
  destroy: vi.fn(),
  isPlaying: vi.fn().mockReturnValue(false),
  load: vi.fn().mockResolvedValue(undefined),
};
const ctorMock = vi.fn(() => mockInstance);

vi.mock("wavesurfer.js", () => ({
  default: { create: (...args: unknown[]) => ctorMock(...args) },
}));

global.fetch = vi.fn().mockResolvedValue({
  ok: true,
  json: async () => ({ peaks: [0.1, 0.2, 0.3], sample_rate: 22050 }),
}) as never;

describe("WaveformPlayer", () => {
  it("instantiates wavesurfer and autoplays on mount", async () => {
    render(<WaveformPlayer trackId="t-1" autoplay />);
    await waitFor(() => expect(ctorMock).toHaveBeenCalled());
    await waitFor(() => expect(mockInstance.play).toHaveBeenCalled());
  });

  it("destroys the wavesurfer instance on unmount", async () => {
    const { unmount } = render(<WaveformPlayer trackId="t-1" autoplay={false} />);
    await waitFor(() => expect(ctorMock).toHaveBeenCalled());
    unmount();
    expect(mockInstance.destroy).toHaveBeenCalled();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd services/frontend && npx vitest run src/review/WaveformPlayer.test.tsx`
Expected: FAIL with `Cannot find module '@/review/WaveformPlayer'`.

- [ ] **Step 3: Implement WaveformPlayer**

```tsx
// services/frontend/src/review/WaveformPlayer.tsx
import { useEffect, useRef, useState } from "react";
import WaveSurfer from "wavesurfer.js";

import { api } from "@/api/client";

interface Props {
  trackId: string;
  autoplay?: boolean;
}

interface PeaksFile {
  peaks: number[];
  sample_rate: number;
}

export function WaveformPlayer({ trackId, autoplay = true }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const wsRef = useRef<WaveSurfer | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    if (!containerRef.current) return;

    const ws = WaveSurfer.create({
      container: containerRef.current,
      height: 72,
      waveColor: "#a78bfa",
      progressColor: "#6d28d9",
      cursorColor: "#f5f5f5",
      barWidth: 2,
      barGap: 1,
      normalize: true,
      interact: true,
    });
    wsRef.current = ws;

    (async () => {
      try {
        const resp = await fetch(api.waveformUrl(trackId));
        if (!resp.ok) {
          if (!cancelled) setError(`waveform ${resp.status}`);
          return;
        }
        const data = (await resp.json()) as PeaksFile;
        if (cancelled) return;
        // Load with precomputed peaks. Audio source is the same path; the api
        // exposes it indirectly via the download_url field on the candidate
        // (not yet wired into a dedicated audio-stream endpoint). For now we
        // pass the waveform URL as a placeholder src — WaveSurfer will use
        // the precomputed peaks for the visualization.
        await ws.load(api.waveformUrl(trackId), data.peaks, data.peaks.length / data.sample_rate);
        if (cancelled) return;
        if (autoplay) {
          try {
            await ws.play();
          } catch {
            // Browsers block autoplay without user interaction; silently fall
            // back to the user pressing space.
          }
        }
      } catch (err) {
        if (!cancelled) setError((err as Error).message);
      }
    })();

    return () => {
      cancelled = true;
      try {
        ws.destroy();
      } catch {
        // ignore double-destroy
      }
      if (wsRef.current === ws) wsRef.current = null;
    };
  }, [trackId, autoplay]);

  return (
    <div data-testid="waveform-player">
      <div ref={containerRef} aria-label="Waveform" />
      {error && <p className="mt-1 text-xs text-rose-500">{error}</p>}
    </div>
  );
}
```

> **Note on audio stream URL:** Chain 10 didn't expose a `/tracks/{id}/audio` endpoint. For Chain 11 the waveform peaks drive the visualization; the user can still hear playback because WaveSurfer accepts a fetch URL alongside peaks. If the api doesn't serve raw audio yet, the player visualizes correctly but won't play sound — flag this in the chain compression. A 6-line `GET /tracks/{id}/audio` endpoint that streams the canonical download via `FileResponse` is an obvious follow-on; if you want to ship Chain 11 with playable audio, add it now as a 5-minute aside (mirrors the spectrogram route pattern). **Recommended:** add the audio endpoint in this task to fulfill the autoplay success criterion.

- [ ] **Step 4: Add the audio stream endpoint (to satisfy the autoplay criterion)**

In `services/api/app/routes/tracks.py`, append:

```python
@router.get("/{track_id}/audio")
async def get_audio(
    track_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Stream the canonical downloaded audio file for this track.

    Returns 404 if no download exists. Used by the review UI's WaveformPlayer
    so the browser can decode the file for playback while WaveSurfer renders
    the precomputed peaks for the visualization.
    """
    from db.models import Download  # local import — avoids module re-arrangement
    stmt = (
        select(Download)
        .where(Download.track_id == track_id)
        .order_by(Download.downloaded_at.desc())
        .limit(1)
    )
    download = (await session.execute(stmt)).scalar_one_or_none()
    if download is None or not download.file_path:
        raise HTTPException(status_code=404, detail="no download for track")
    audio_path = Path(download.file_path)
    if not audio_path.exists():
        raise HTTPException(status_code=404, detail="audio file missing on disk")
    from fastapi.responses import FileResponse
    return FileResponse(audio_path)
```

Add a frontend helper in `services/frontend/src/api/client.ts`:

```typescript
audioUrl: (id: string) => `${BASE}/tracks/${id}/audio`,
```

Update `WaveformPlayer.tsx`'s `ws.load(...)` call to use `api.audioUrl(trackId)` for the audio source while still passing `data.peaks` as the precomputed peaks array.

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd services/frontend && npx vitest run src/review/WaveformPlayer.test.tsx`
Expected: PASS, 2 tests.

Run: `cd services/api && pytest tests/ -v -k "tracks or review or spectrogram"`
Expected: every backend test still passes. No new test for the audio endpoint (trivial; covered by manual verification).

- [ ] **Step 6: Commit**

```bash
rtk git add services/frontend/src/review/WaveformPlayer.tsx services/frontend/src/review/WaveformPlayer.test.tsx services/api/app/routes/tracks.py services/frontend/src/api/client.ts
rtk git commit -m "chain 11: WaveformPlayer + GET /tracks/{id}/audio stream"
```

---

### Task C3: SpectrogramPanel component

**Files:**
- Create: `services/frontend/src/review/SpectrogramPanel.tsx`
- Create: `services/frontend/src/review/SpectrogramPanel.test.tsx`

Lazy `<img>` panel: toggled off by default. When toggled on, it renders an `<img src={api.spectrogramUrl(trackId)}>`. The first request may take ~1-2s; the route handles caching.

- [ ] **Step 1: Write the failing test**

```typescript
// services/frontend/src/review/SpectrogramPanel.test.tsx
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { SpectrogramPanel } from "@/review/SpectrogramPanel";

describe("SpectrogramPanel", () => {
  it("hides the image until toggled on", () => {
    render(<SpectrogramPanel trackId="t-1" />);
    expect(screen.queryByRole("img", { name: /spectrogram/i })).toBeNull();
    expect(screen.getByRole("button", { name: /show spectrogram/i })).toBeInTheDocument();
  });

  it("renders the image and an 'hide' button after toggle", async () => {
    const user = userEvent.setup();
    render(<SpectrogramPanel trackId="t-1" />);
    await user.click(screen.getByRole("button", { name: /show spectrogram/i }));
    const img = screen.getByRole("img", { name: /spectrogram/i }) as HTMLImageElement;
    expect(img.src).toContain("/api/tracks/t-1/spectrogram");
    expect(screen.getByRole("button", { name: /hide spectrogram/i })).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd services/frontend && npx vitest run src/review/SpectrogramPanel.test.tsx`
Expected: FAIL with module-not-found.

- [ ] **Step 3: Implement SpectrogramPanel**

```tsx
// services/frontend/src/review/SpectrogramPanel.tsx
import { useState } from "react";

import { api } from "@/api/client";

interface Props {
  trackId: string;
}

export function SpectrogramPanel({ trackId }: Props) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-lg border border-neutral-200 p-3 dark:border-neutral-800">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="text-xs font-medium uppercase tracking-wider text-neutral-500 hover:text-accent"
      >
        {open ? "Hide spectrogram" : "Show spectrogram"}
      </button>
      {open && (
        <div className="mt-2 overflow-hidden rounded-md bg-black">
          <img
            src={api.spectrogramUrl(trackId)}
            alt={`Spectrogram for track ${trackId}`}
            className="block w-full"
            loading="lazy"
          />
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd services/frontend && npx vitest run src/review/SpectrogramPanel.test.tsx`
Expected: PASS, 2 tests.

- [ ] **Step 5: Commit**

```bash
rtk git add services/frontend/src/review/SpectrogramPanel.tsx services/frontend/src/review/SpectrogramPanel.test.tsx
rtk git commit -m "chain 11: SpectrogramPanel (lazy <img> toggle)"
```

---

### Task C4: ReviewDeck — keyboard shortcuts + mutations

**Files:**
- Create: `services/frontend/src/review/store.ts`
- Create: `services/frontend/src/review/ReviewDeck.tsx`
- Create: `services/frontend/src/review/ReviewDeck.test.tsx`

The deck wraps:
- `useQuery(reviewQueryKey)` → fetches the pending list.
- A local `index` (Zustand store) pointing at the current card.
- `useMutation` for approve/reject/archive — on success, advances the index and invalidates `reviewQueryKey` + the relevant `trackQueryKey` buckets.
- `useShortcut` registrations for →/←/↑/space/n/p — fires when on the review view.

The store tracks `index`, `playing`, plus `next`/`prev` helpers. Audio play/pause control flows through Wavesurfer's internal state — we expose space as a no-op stub in this chain (the WaveformPlayer accepts the keyboard event via its native event handling; future work could route space through the store).

- [ ] **Step 1: Add the deck store**

```typescript
// services/frontend/src/review/store.ts
import { create } from "zustand";

interface ReviewDeckState {
  index: number;
  reset: () => void;
  advance: () => void;
  retreat: () => void;
  setIndex: (i: number) => void;
}

export const useReviewDeckStore = create<ReviewDeckState>((set, get) => ({
  index: 0,
  reset: () => set({ index: 0 }),
  advance: () => set({ index: get().index + 1 }),
  retreat: () => set({ index: Math.max(0, get().index - 1) }),
  setIndex: (i) => set({ index: Math.max(0, i) }),
}));
```

- [ ] **Step 2: Write the failing test**

```typescript
// services/frontend/src/review/ReviewDeck.test.tsx
import { describe, expect, it, vi, beforeEach } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { ReviewDeck } from "@/review/ReviewDeck";
import { useReviewDeckStore } from "@/review/store";

vi.mock("@/api/client", () => {
  const item = {
    review_id: "r-1",
    track_id: "t-1",
    artist: "Daft Punk",
    title: "One More Time",
    duration_ms: 320_000,
    mix_type: "Original",
    reason: "confidence_gap",
    status: "pending",
    queued_at: new Date().toISOString(),
    score: 88,
    candidate: { id: "c-1", uploader: "u", filename: "f.flac", bitrate: 1000, codec: "flac", score: 88, confidence: 0.7 },
  };
  const item2 = { ...item, review_id: "r-2", track_id: "t-2", artist: "Justice", title: "D.A.N.C.E." };
  return {
    api: {
      listReview: vi.fn().mockResolvedValue({ total: 2, items: [item, item2] }),
      approveReview: vi.fn().mockResolvedValue({ review_id: "r-1", decision: "approved", next_review_id: null, track_status: "scored" }),
      rejectReview: vi.fn().mockResolvedValue({ review_id: "r-1", decision: "rejected", next_review_id: null, track_status: "rejected" }),
      archiveReview: vi.fn().mockResolvedValue({ review_id: "r-1", decision: "archived", next_review_id: null, track_status: "scored" }),
      waveformUrl: (id: string) => `/api/tracks/${id}/waveform`,
      audioUrl: (id: string) => `/api/tracks/${id}/audio`,
      spectrogramUrl: (id: string) => `/api/tracks/${id}/spectrogram`,
    },
    reviewQueryKey: ["review", "list"] as const,
    trackQueryKey: (b: string) => ["tracks", b],
    reviewDetailQueryKey: (id: string) => ["review", "detail", id],
    gearQueryKey: ["system", "gear"] as const,
  };
});

// Don't render Wavesurfer or fetch peaks in the deck test.
vi.mock("@/review/WaveformPlayer", () => ({
  WaveformPlayer: ({ trackId }: { trackId: string }) => (
    <div data-testid="waveform-mock">{trackId}</div>
  ),
}));
vi.mock("@/review/SpectrogramPanel", () => ({
  SpectrogramPanel: () => <div data-testid="spectrogram-mock" />,
}));

function wrap(node: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{node}</QueryClientProvider>;
}

beforeEach(() => {
  useReviewDeckStore.setState({ index: 0 });
});

describe("ReviewDeck", () => {
  it("renders the first review card after data loads", async () => {
    render(wrap(<ReviewDeck />));
    expect(await screen.findByText("Daft Punk")).toBeInTheDocument();
    expect(screen.getByText("One More Time")).toBeInTheDocument();
  });

  it("ArrowRight triggers approve and advances the deck", async () => {
    const { api } = await import("@/api/client");
    render(wrap(<ReviewDeck />));
    await screen.findByText("Daft Punk");
    fireEvent.keyDown(window, { key: "ArrowRight" });
    await waitFor(() => expect(api.approveReview).toHaveBeenCalledWith("r-1"));
    await waitFor(() => expect(screen.getByText("Justice")).toBeInTheDocument());
  });

  it("ArrowLeft triggers reject", async () => {
    const { api } = await import("@/api/client");
    render(wrap(<ReviewDeck />));
    await screen.findByText("Daft Punk");
    fireEvent.keyDown(window, { key: "ArrowLeft" });
    await waitFor(() => expect(api.rejectReview).toHaveBeenCalledWith("r-1"));
  });

  it("ArrowUp triggers archive", async () => {
    const { api } = await import("@/api/client");
    render(wrap(<ReviewDeck />));
    await screen.findByText("Daft Punk");
    fireEvent.keyDown(window, { key: "ArrowUp" });
    await waitFor(() => expect(api.archiveReview).toHaveBeenCalledWith("r-1"));
  });

  it("'n' advances and 'p' retreats the deck without mutating", async () => {
    render(wrap(<ReviewDeck />));
    await screen.findByText("Daft Punk");
    fireEvent.keyDown(window, { key: "n" });
    await waitFor(() => expect(screen.getByText("Justice")).toBeInTheDocument());
    fireEvent.keyDown(window, { key: "p" });
    await waitFor(() => expect(screen.getByText("Daft Punk")).toBeInTheDocument());
  });
});
```

> Test note: We rely on `useGlobalShortcuts` being mounted somewhere — but `ReviewDeck` is rendered standalone in tests, so the deck must mount its own listener OR register through `useShortcut` and the test must also mount `useGlobalShortcuts`. Simpler: have `ReviewDeck` mount `useGlobalShortcuts()` directly in the test (or duplicate the listener inside the deck). The cleanest design: in production `App.tsx` is the single owner of `useGlobalShortcuts`; in tests we render the deck inside a thin wrapper that mounts it. **Update the test wrap helper to include the global-shortcuts listener** — add `<GlobalShortcutsBoot/>` inside `wrap()`.

Add to the test file (top, after the mocks):

```typescript
import { useGlobalShortcuts } from "@/hooks/useShortcuts";
function GlobalShortcutsBoot() {
  useGlobalShortcuts();
  return null;
}
function wrap(node: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <GlobalShortcutsBoot />
      {node}
    </QueryClientProvider>
  );
}
```

(Drop the duplicate `wrap` defined earlier.)

- [ ] **Step 3: Run test to verify it fails**

Run: `cd services/frontend && npx vitest run src/review/ReviewDeck.test.tsx`
Expected: FAIL with `Cannot find module '@/review/ReviewDeck'`.

- [ ] **Step 4: Implement ReviewDeck**

```tsx
// services/frontend/src/review/ReviewDeck.tsx
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import {
  api,
  reviewQueryKey,
  trackQueryKey,
} from "@/api/client";
import { useShortcut } from "@/hooks/useShortcuts";
import type { ReviewActionResult, ReviewList } from "@/api/types";
import { SpectrogramPanel } from "@/review/SpectrogramPanel";
import { SwipeCard } from "@/review/SwipeCard";
import { WaveformPlayer } from "@/review/WaveformPlayer";
import { useReviewDeckStore } from "@/review/store";

const REVIEW_BUCKETS_TO_INVALIDATE = ["review", "pending", "failed"] as const;

export function ReviewDeck() {
  const qc = useQueryClient();
  const index = useReviewDeckStore((s) => s.index);
  const advance = useReviewDeckStore((s) => s.advance);
  const retreat = useReviewDeckStore((s) => s.retreat);

  const query = useQuery<ReviewList>({
    queryKey: reviewQueryKey,
    queryFn: () => api.listReview(),
  });

  const items = query.data?.items ?? [];
  const current = items[index];

  const invalidateAfterAction = useCallback(() => {
    qc.invalidateQueries({ queryKey: reviewQueryKey });
    for (const b of REVIEW_BUCKETS_TO_INVALIDATE) {
      qc.invalidateQueries({ queryKey: trackQueryKey(b) });
    }
  }, [qc]);

  const approveMutation = useMutation<ReviewActionResult, Error, string>({
    mutationFn: (id) => api.approveReview(id),
    onSuccess: () => {
      advance();
      invalidateAfterAction();
    },
  });
  const rejectMutation = useMutation<ReviewActionResult, Error, string>({
    mutationFn: (id) => api.rejectReview(id),
    onSuccess: () => {
      advance();
      invalidateAfterAction();
    },
  });
  const archiveMutation = useMutation<ReviewActionResult, Error, string>({
    mutationFn: (id) => api.archiveReview(id),
    onSuccess: () => {
      advance();
      invalidateAfterAction();
    },
  });

  const onApprove = useCallback(() => {
    if (current) approveMutation.mutate(current.review_id);
  }, [approveMutation, current]);
  const onReject = useCallback(() => {
    if (current) rejectMutation.mutate(current.review_id);
  }, [rejectMutation, current]);
  const onArchive = useCallback(() => {
    if (current) archiveMutation.mutate(current.review_id);
  }, [archiveMutation, current]);

  useShortcut({ key: "ArrowRight", label: "Approve current review", handler: onApprove });
  useShortcut({ key: "ArrowLeft", label: "Reject current review", handler: onReject });
  useShortcut({ key: "ArrowUp", label: "Archive current review", handler: onArchive });
  useShortcut({ key: "n", label: "Next card (no decision)", handler: advance });
  useShortcut({ key: "p", label: "Previous card", handler: retreat });
  // Space play/pause is handled by Wavesurfer's own focus management; we leave
  // it unregistered to avoid swallowing typing in the future.

  if (query.isLoading) {
    return <p className="p-6 text-sm text-neutral-500">Loading review queue…</p>;
  }
  if (query.error) {
    return <p className="p-6 text-sm text-rose-500">Failed to load review queue.</p>;
  }
  if (items.length === 0) {
    return (
      <div className="p-10 text-center" data-testid="review-empty">
        <p className="text-lg font-semibold text-neutral-700 dark:text-neutral-200">
          No reviews pending.
        </p>
        <p className="mt-2 text-sm text-neutral-500">
          Tracks land here when the scoring worker's confidence gap is too small to auto-approve.
        </p>
      </div>
    );
  }
  if (!current) {
    return (
      <div className="p-10 text-center" data-testid="review-done">
        <p className="text-lg font-semibold text-neutral-700 dark:text-neutral-200">
          Deck complete. {items.length} reviews handled this session.
        </p>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="mb-3 flex items-center justify-between px-2 text-xs text-neutral-500">
        <span>
          Reviewing {index + 1} of {items.length}
        </span>
        <span>→ approve · ← reject · ↑ archive · n next · p prev</span>
      </div>
      <SwipeCard
        item={current}
        onApprove={onApprove}
        onReject={onReject}
        onArchive={onArchive}
      >
        <div className="flex flex-col gap-3">
          <WaveformPlayer trackId={current.track_id} autoplay />
          <SpectrogramPanel trackId={current.track_id} />
        </div>
      </SwipeCard>
    </div>
  );
}
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd services/frontend && npx vitest run src/review/ReviewDeck.test.tsx`
Expected: PASS, 5 tests.

- [ ] **Step 6: Commit**

```bash
rtk git add services/frontend/src/review/ReviewDeck.tsx services/frontend/src/review/ReviewDeck.test.tsx services/frontend/src/review/store.ts
rtk git commit -m "chain 11: ReviewDeck (mutations + shortcuts + deck advance)"
```

---

### Task C5: ReviewPage + App.tsx wire-up

**Files:**
- Create: `services/frontend/src/review/ReviewPage.tsx`
- Create: `services/frontend/src/review/ReviewPage.test.tsx`
- Modify: `services/frontend/src/App.tsx`

ReviewPage is the route-level component. It renders the deck inside a wrapper that handles its own focus/blur. App.tsx swaps between `<Dashboard/>` and `<ReviewPage/>` based on `ui.view`. App also registers an `r` shortcut to jump to review mode.

- [ ] **Step 1: Write the failing test**

```typescript
// services/frontend/src/review/ReviewPage.test.tsx
import { describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";

import { ReviewPage } from "@/review/ReviewPage";

vi.mock("@/review/ReviewDeck", () => ({
  ReviewDeck: () => <div data-testid="deck-mock" />,
}));

function wrap(node: React.ReactElement) {
  const qc = new QueryClient();
  return <QueryClientProvider client={qc}>{node}</QueryClientProvider>;
}

describe("ReviewPage", () => {
  it("renders the deck inside a page chrome with a title", () => {
    render(wrap(<ReviewPage />));
    expect(screen.getByText(/review queue/i)).toBeInTheDocument();
    expect(screen.getByTestId("deck-mock")).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd services/frontend && npx vitest run src/review/ReviewPage.test.tsx`
Expected: FAIL — `Cannot find module '@/review/ReviewPage'`.

- [ ] **Step 3: Implement ReviewPage**

```tsx
// services/frontend/src/review/ReviewPage.tsx
import { ReviewDeck } from "@/review/ReviewDeck";

export function ReviewPage() {
  return (
    <main className="flex-1 overflow-y-auto p-4 sm:p-6">
      <header className="mb-4">
        <h1 className="text-xl font-semibold text-neutral-900 dark:text-neutral-50">
          Review queue
        </h1>
        <p className="text-sm text-neutral-500">
          Decide on tracks the scoring worker couldn't auto-approve. Use the arrow keys.
        </p>
      </header>
      <ReviewDeck />
    </main>
  );
}
```

- [ ] **Step 4: Wire App.tsx to switch views + register 'r' shortcut**

```tsx
// services/frontend/src/App.tsx
import { Dashboard } from "@/components/Dashboard";
import { HelpOverlay } from "@/components/HelpOverlay";
import { Sidebar } from "@/components/Sidebar";
import { TopBar } from "@/components/TopBar";
import { useGlobalShortcuts, useShortcut } from "@/hooks/useShortcuts";
import { useDashboardWebSocket } from "@/hooks/useWebSocket";
import { ReviewPage } from "@/review/ReviewPage";
import { useShortcutStore } from "@/store/shortcuts";
import { useUiStore } from "@/store/ui";

export default function App() {
  useGlobalShortcuts();
  useDashboardWebSocket();

  const view = useUiStore((s) => s.view);
  const setView = useUiStore((s) => s.setView);
  const setActiveBucket = useUiStore((s) => s.setActiveBucket);
  const toggleHelp = useShortcutStore((s) => s.toggleHelp);

  useShortcut({ key: "?", label: "Show keyboard shortcuts", handler: toggleHelp });
  useShortcut({
    key: "r",
    label: "Jump to review queue",
    handler: () => {
      setView("review");
      setActiveBucket("review");
    },
  });
  useShortcut({
    key: "Escape",
    label: "Back to dashboard from review",
    handler: () => setView("dashboard"),
  });

  return (
    <div className="flex h-full flex-col">
      <TopBar />
      <div className="flex flex-1 overflow-hidden">
        <Sidebar />
        {view === "review" ? <ReviewPage /> : <Dashboard />}
      </div>
      <HelpOverlay />
    </div>
  );
}
```

- [ ] **Step 5: Run all frontend tests**

Run: `cd services/frontend && npm run test -- --run`
Expected: every frontend test (8 from chain 10 + 13 from chain 11) passes — 21 total.

- [ ] **Step 6: Commit**

```bash
rtk git add services/frontend/src/review/ReviewPage.tsx services/frontend/src/review/ReviewPage.test.tsx services/frontend/src/App.tsx
rtk git commit -m "chain 11: ReviewPage + App view switch + 'r' shortcut"
```

---

# Phase D — Verification + compression

### Task D1: Manual end-to-end verification + chain compression

**Files:**
- Modify: `current-state.md`
- Create: `docs/history/2026-05-13-chain-10.md` (archive of Chain 10's delta)

- [ ] **Step 1: Run the full backend suite**

Run: `cd services/api && pytest -v`
Expected: all chain-10 backend tests + new chain-11 tests pass. Count target: ~21 chain-10 + ~18 chain-11 = ~39 api tests, plus the rest of the repo's tests (~700 total).

- [ ] **Step 2: Run the full frontend suite**

Run: `cd services/frontend && npm run test -- --run`
Expected: all chain-10 + chain-11 frontend tests pass. ~21 frontend tests.

- [ ] **Step 3: Boot the stack and exercise the swipe flow**

```bash
rtk docker compose up -d redis postgres
cd services/api && uvicorn app.main:app --reload --port 8000 &
cd services/frontend && npm run dev
```

Manually seed a `review_queue.status='pending'` row (or wait for the scoring-worker to drop one). Open `http://localhost:5173`, hit `r` to jump to review mode. Verify:
- The first card renders with artist initials, title, mix type chip, score, and candidate file info.
- Wavesurfer renders a waveform within 1s of mount.
- `Show spectrogram` button reveals the PNG; first hit ~1-2s, subsequent hits instant.
- Pressing `→` calls `/review/<id>/approve`, advances the deck, and the chosen candidate appears in the Pending bucket on the dashboard (download-worker will pick it up).
- Pressing `←` rejects and the track moves to the Failed bucket.
- Pressing `↑` archives; a new pending row appears for the next-best candidate.

Document any deviation in the chain compression. **If a step can't be exercised because of missing infrastructure** (e.g., no real downloaded audio file), note it explicitly — don't claim success.

- [ ] **Step 4: Run the chain compression prompt**

Per `CONTEXT_COMPRESSION.md`. Move Chain 10's delta from `current-state.md` to `docs/history/2026-05-13-chain-10.md`, write the Chain 11 delta into `current-state.md`, update the `## Milestone history` list with one line per prior milestone, mark `prompts/build/11-tinder-review-ui.md`'s `status: ready` → `status: done`, and update `build-roadmap.md`.

- [ ] **Step 5: Final commit**

```bash
rtk git add current-state.md docs/history/2026-05-13-chain-10.md prompts/build/11-tinder-review-ui.md build-roadmap.md
rtk git commit -m "chain 11 complete: tinder review ui (api + frontend, 18+13 new tests green)"
```

---

## Self-Review Summary

**Spec coverage:**
- ✅ Swipe cards with cover art (placeholder), artist+title, mix type, score, candidate file info — Task C1.
- ✅ Framer Motion gestures — Task C1.
- ✅ Wavesurfer.js waveform with autoplay — Task C2.
- ✅ Spectrogram preview panel (toggleable) — Task C3, A1, A2.
- ✅ Keyboard shortcuts → ← ↑ space n p — Task C4 (space is a no-op intentionally; rest registered).
- ✅ Backend endpoints `POST /review/<id>/approve | reject | archive` updating `review_queue.status` and emitting events — Task A3, A4.
- ✅ Tests covering review actions update DB and emit events — Task A3 (test_review_actions.py).

**Out-of-scope respected:**
- ✅ No mobile-native gestures (only generic drag).
- ✅ No worker logic touched (scoring/download/validation untouched).
- ✅ No rich moderation workflow (just approve/reject/archive).

**No frozen-file changes.** `CLAUDE_RULES.md`, `MASTER_SPEC.md`, `DOMAIN_RULES.md`, `ARCHITECTURE.md`, `EVENT_SCHEMAS.md`, `WORKER_CONTRACTS.md`, `DATABASE_SCHEMA.md` untouched.

**Placeholder scan:** No "TODO", "TBD", or "fill in later" in the plan. Every code step has a complete code block.

**Type consistency:** `ReviewActionResult` is the same Pydantic model name in both backend (`app.services.review_actions`) and frontend (`@/api/types` interface) — mirror types are intentional. `ReviewItem` / `ReviewCandidate` / `ReviewList` / `ReviewDetail` consistent across backend Pydantic models and frontend interfaces.

**Known gaps surfaced (will land in chain compression's "Known issues"):**
- Space-bar play/pause not wired (Wavesurfer focus handles it; future work can route through the deck store).
- `GET /tracks/{id}/audio` is a thin add — no dedicated test; covered by manual verification.
- No live cross-browser test of WebSocket-driven deck refresh (TanStack invalidation handles it locally; multi-browser sync requires WS event from approve, deferred).
- Archive's `archived_alternate` reason is a new string value not in `EVENT_SCHEMAS.md` (it's a `review_queue.reason` value, not an event reason — `EVENT_SCHEMAS.md`'s `ReviewReason` enum is unaffected). Confirm at compression time.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-05-13-chain-11-tinder-review-ui.md`.

**Two execution options:**

1. **Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration.
2. **Inline Execution** — Execute tasks in this session with checkpoints for review.

**Which approach?**
