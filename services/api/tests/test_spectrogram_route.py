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


def test_spectrogram_500_on_render_failure(monkeypatch, tmp_path):
    track_id = uuid.uuid4()
    audio = tmp_path / "audio.flac"
    audio.write_bytes(b"audio")

    monkeypatch.setattr(
        "app.routes.spectrogram.get_settings",
        lambda: SimpleNamespace(music_library_path=str(tmp_path)),
    )
    with patch(
        "app.routes.spectrogram.generate_spectrogram",
        side_effect=RuntimeError("librosa exploded"),
    ):
        client = _client_with(_FakeSession(download_path=str(audio)))
        resp = client.get(f"/tracks/{track_id}/spectrogram")
    assert resp.status_code == 500


def test_spectrogram_404_when_audio_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "app.routes.spectrogram.get_settings",
        lambda: SimpleNamespace(music_library_path=str(tmp_path)),
    )
    # file_path points to a non-existent location on disk
    client = _client_with(_FakeSession(download_path=str(tmp_path / "missing.flac")))
    resp = client.get(f"/tracks/{uuid.uuid4()}/spectrogram")
    assert resp.status_code == 404
    assert "audio file missing" in resp.json()["detail"]
