"""Chain 12: read-only scan of the NAS library."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from shared.library.nas_scan import FileStat, plan_sync, read_entry, walk_library

SR = 22050


def _tone(path: Path, seconds: float = 2.0, fmt: str | None = None) -> None:
    t = np.arange(int(SR * seconds)) / SR
    y = (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, y, SR, format=fmt) if fmt else sf.write(path, y, SR)


@pytest.fixture
def library(tmp_path: Path) -> Path:
    from mutagen.flac import FLAC
    from mutagen.id3 import ID3, TBPM, TKEY, TPE1, TIT2
    from mutagen.wave import WAVE

    root = tmp_path / "bibliotheek"
    f = root / "Techno" / "Artiest - Nummer.flac"
    _tone(f)
    tags = FLAC(f)
    tags["artist"] = ["Artiest", "Tweede"]
    tags["title"] = "Nummer"
    tags["genre"] = "Techno"
    tags["bpm"] = "128"
    tags["initialkey"] = "Am"
    tags.save()

    w = root / "House" / "Iemand - Wav.wav"
    _tone(w)
    wav = WAVE(w)
    wav.add_tags()
    wav.tags.add(TPE1(encoding=3, text=["Iemand"]))
    wav.tags.add(TIT2(encoding=3, text=["Wav"]))
    wav.tags.add(TBPM(encoding=3, text=["124"]))
    wav.tags.add(TKEY(encoding=3, text=["8B"]))
    wav.save()

    _tone(root / "Onbekend genre" / "125-129 BPM" / "zonder tags.flac")
    (root / "House" / "kapot.mp3").write_bytes(b"dit is geen mp3")
    (root / "House" / "cover.jpg").write_bytes(b"x")
    _tone(root / ".verborgen" / "x.flac")
    _tone(root / "_intern" / "y.flac")
    return root


def test_walk_skips_hidden_underscore_and_non_audio(library: Path):
    paths = sorted(f.rel_path for f in walk_library(library))
    assert paths == [
        "House/Iemand - Wav.wav",
        "House/kapot.mp3",
        "Onbekend genre/125-129 BPM/zonder tags.flac",
        "Techno/Artiest - Nummer.flac",
    ]


def test_read_entry_flac_tags(library: Path):
    stat = next(f for f in walk_library(library) if f.rel_path.endswith(".flac") and "Techno" in f.rel_path)
    e = read_entry(library, stat)
    assert e.artist == "Artiest, Tweede"
    assert e.title == "Nummer"
    assert e.genre == "Techno"
    assert e.folder_genre == "Techno"
    assert e.bpm == 128.0
    assert e.camelot_key == "8A"
    assert e.codec == "flac"
    assert e.duration_ms == pytest.approx(2000, abs=20)
    assert e.sample_rate == SR


def test_read_entry_wav_id3(library: Path):
    stat = next(f for f in walk_library(library) if f.rel_path.endswith(".wav"))
    e = read_entry(library, stat)
    assert (e.artist, e.title, e.bpm, e.camelot_key, e.codec) == ("Iemand", "Wav", 124.0, "8B", "wav")


def test_read_entry_without_tags_and_broken_file(library: Path):
    by_name = {f.rel_path: f for f in walk_library(library)}
    e = read_entry(library, by_name["Onbekend genre/125-129 BPM/zonder tags.flac"])
    assert e.title == "zonder tags" and e.artist == "" and e.folder_genre == "Onbekend genre"
    broken = read_entry(library, by_name["House/kapot.mp3"])
    assert broken.title == "kapot" and broken.bpm is None and broken.codec == "mp3"


def test_plan_sync_new_changed_unchanged_missing():
    existing = {
        "a.flac": (100, 1, False),      # unchanged
        "b.flac": (100, 1, False),      # size changed
        "c.flac": (100, 1, False),      # gone from disk
        "d.flac": (100, 1, True),       # was missing, now back
        "e.flac": (100, 1, True),       # still missing: not reported again
    }
    current = [
        FileStat("a.flac", 100, 1),
        FileStat("b.flac", 200, 1),
        FileStat("d.flac", 100, 1),
        FileStat("z.flac", 5, 5),       # new
    ]
    plan = plan_sync(existing, current)
    assert [f.rel_path for f in plan.to_read] == ["b.flac", "d.flac", "z.flac"]
    assert plan.to_mark_missing == ["c.flac"]
    assert plan.unchanged == 1


def test_plan_sync_is_deterministic():
    existing = {"x": (1, 1, False)}
    cur = [FileStat("b", 1, 1), FileStat("a", 1, 1)]
    assert plan_sync(existing, cur) == plan_sync(existing, list(reversed(cur)))
