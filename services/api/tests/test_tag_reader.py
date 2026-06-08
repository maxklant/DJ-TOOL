"""Tests for the shared tag reader.

We avoid spinning up real audio files by stubbing mutagen's File() result
with a small dict-like object that mimics the FLAC and ID3 tag shapes.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import pytest

import shared.library.tag_reader as tag_reader
from shared.library.tag_reader import ExistingTags, read_existing_tags


class _FakeMutagenInfo:
    """Acts like the dict-like object returned by mutagen.File for FLAC."""

    def __init__(self, payload: dict):
        self.payload = payload

    def get(self, key, default=None):
        if key in self.payload:
            return self.payload[key]
        return default


class _FakeID3Frame:
    """Mimics an ID3 frame, which has a `.text` list attribute."""

    def __init__(self, text):
        self.text = text


@pytest.fixture
def patched_mutagen(monkeypatch):
    """Replace `mutagen.File` with a settable factory we control per test."""

    state: dict[str, Optional[object]] = {"return_value": None, "raises": None}

    class _FakeMutagenModule:
        @staticmethod
        def File(_path):  # noqa: N802 - matches mutagen's name
            if state["raises"] is not None:
                raise state["raises"]
            return state["return_value"]

    # tag_reader does `from mutagen import File as MutagenFile` inside the
    # function. Patch sys.modules so the import resolves to our fake.
    monkeypatch.setitem(__import__("sys").modules, "mutagen", _FakeMutagenModule)
    return state


def test_read_existing_tags_flac_vorbis(patched_mutagen):
    patched_mutagen["return_value"] = _FakeMutagenInfo(
        {"BPM": ["128.0"], "INITIALKEY": ["8A"]}
    )
    tags = read_existing_tags(Path("anything.flac"))
    assert tags == ExistingTags(bpm=128.0, camelot_key="8A")


def test_read_existing_tags_mp3_id3(patched_mutagen):
    patched_mutagen["return_value"] = _FakeMutagenInfo(
        {"TBPM": _FakeID3Frame(["120.5"]), "TKEY": _FakeID3Frame(["3B"])}
    )
    tags = read_existing_tags(Path("anything.mp3"))
    assert tags == ExistingTags(bpm=120.5, camelot_key="3B")


def test_read_existing_tags_missing_keys(patched_mutagen):
    patched_mutagen["return_value"] = _FakeMutagenInfo({})
    tags = read_existing_tags(Path("anything.flac"))
    assert tags == ExistingTags(bpm=None, camelot_key=None)


def test_read_existing_tags_none_info(patched_mutagen):
    """Mutagen returns None when it doesn't recognize the file format."""
    patched_mutagen["return_value"] = None
    tags = read_existing_tags(Path("anything.weird"))
    assert tags == ExistingTags(bpm=None, camelot_key=None)


def test_read_existing_tags_exception(patched_mutagen):
    """Read errors must not propagate — backfill is best-effort."""
    patched_mutagen["raises"] = OSError("corrupt file")
    tags = read_existing_tags(Path("anything.flac"))
    assert tags == ExistingTags(bpm=None, camelot_key=None)


def test_read_existing_tags_unparseable_bpm(patched_mutagen):
    patched_mutagen["return_value"] = _FakeMutagenInfo(
        {"BPM": ["unknown"], "INITIALKEY": ["6A"]}
    )
    tags = read_existing_tags(Path("anything.flac"))
    assert tags.bpm is None
    assert tags.camelot_key == "6A"


def test_read_existing_tags_blank_camelot_collapses_to_none(patched_mutagen):
    patched_mutagen["return_value"] = _FakeMutagenInfo(
        {"BPM": ["128"], "INITIALKEY": ["   "]}
    )
    tags = read_existing_tags(Path("anything.flac"))
    assert tags.bpm == 128.0
    assert tags.camelot_key is None


def test_read_existing_tags_no_mutagen_installed(monkeypatch):
    """If mutagen isn't on the path we return empty tags without crashing."""

    real_import = __import__

    def _fake_import(name, *args, **kwargs):
        if name == "mutagen":
            raise ImportError("no mutagen")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", _fake_import)
    tags = read_existing_tags(Path("any.flac"))
    assert tags == ExistingTags(bpm=None, camelot_key=None)
