"""Rekordbox XML export (Chain 15).

Builds a `DJ_PLAYLISTS` document that Rekordbox imports through its
"rekordbox xml" view: every set becomes a playlist, every track points at
its file in the NAS library as Rekordbox sees it on the laptop (default
`M:/bibliotheek`, the mapped share).

Pure: input in, bytes out. Same input, same output.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Optional, Sequence
from urllib.parse import quote

from shared.library.harmonic import parse_camelot

DEFAULT_ROOT = "M:/bibliotheek"

# Camelot → the key names Rekordbox writes in its own XML (`Tonality`).
_MINOR = {1: "Abm", 2: "Ebm", 3: "Bbm", 4: "Fm", 5: "Cm", 6: "Gm", 7: "Dm",
          8: "Am", 9: "Em", 10: "Bm", 11: "F#m", 12: "Dbm"}
_MAJOR = {1: "B", 2: "F#", 3: "Db", 4: "Ab", 5: "Eb", 6: "Bb", 7: "F",
          8: "C", 9: "G", 10: "D", 11: "A", 12: "E"}

_KIND = {"mp3": "MP3 File", "flac": "FLAC File", "wav": "WAV File",
         "aiff": "AIFF File", "aif": "AIFF File", "m4a": "M4A File"}


@dataclass(frozen=True)
class XmlTrack:
    rel_path: str
    artist: str
    title: str
    genre: Optional[str]
    bpm: Optional[float]
    camelot_key: Optional[str]
    duration_ms: Optional[int]
    size_bytes: int
    codec: str
    bitrate_kbps: Optional[int] = None
    sample_rate: Optional[int] = None


def camelot_to_tonality(code: Optional[str]) -> Optional[str]:
    p = parse_camelot(code)
    if p is None:
        return None
    n, letter = p
    return (_MINOR if letter == "A" else _MAJOR)[n]


def location(root: str, rel_path: str) -> str:
    """`file://localhost/M:/bibliotheek/Techno/A%20-%20B.flac` style URL."""
    base = root.replace("\\", "/").rstrip("/")
    full = f"{base}/{rel_path.lstrip('/')}"
    return "file://localhost/" + quote(full.lstrip("/"), safe="/:")


def build_xml(playlists: Sequence[tuple[str, Sequence[XmlTrack]]], root: str = DEFAULT_ROOT,
              folder: str = "DJ-tool sets") -> bytes:
    """One collection with every distinct track, and one playlist per set
    inside `folder`. Tracks keep their order within a playlist."""
    doc = ET.Element("DJ_PLAYLISTS", Version="1.0.0")
    ET.SubElement(doc, "PRODUCT", Name="DJ-tool", Version="1.0", Company="maxklant")

    ids: dict[str, int] = {}
    ordered: list[XmlTrack] = []
    for _name, tracks in playlists:
        for t in tracks:
            if t.rel_path not in ids:
                ids[t.rel_path] = len(ids) + 1
                ordered.append(t)

    coll = ET.SubElement(doc, "COLLECTION", Entries=str(len(ordered)))
    for t in ordered:
        attrs = {
            "TrackID": str(ids[t.rel_path]),
            "Name": t.title or "",
            "Artist": t.artist or "",
            "Genre": t.genre or "",
            "Kind": _KIND.get(t.codec.lower(), "Audio File"),
            "Size": str(int(t.size_bytes)),
            "TotalTime": str(int(round((t.duration_ms or 0) / 1000))),
            "Location": location(root, t.rel_path),
        }
        if t.bpm:
            attrs["AverageBpm"] = f"{t.bpm:.2f}"
        tonality = camelot_to_tonality(t.camelot_key)
        if tonality:
            attrs["Tonality"] = tonality
        if t.bitrate_kbps:
            attrs["BitRate"] = str(int(t.bitrate_kbps))
        if t.sample_rate:
            attrs["SampleRate"] = str(int(t.sample_rate))
        ET.SubElement(coll, "TRACK", attrs)

    pls = ET.SubElement(doc, "PLAYLISTS")
    root_node = ET.SubElement(pls, "NODE", Type="0", Name="ROOT", Count="1")
    folder_node = ET.SubElement(root_node, "NODE", Type="0", Name=folder, Count=str(len(playlists)))
    for name, tracks in playlists:
        node = ET.SubElement(folder_node, "NODE", Name=name, Type="1", KeyType="0",
                             Entries=str(len(tracks)))
        for t in tracks:
            ET.SubElement(node, "TRACK", Key=str(ids[t.rel_path]))

    ET.indent(doc, space="  ")
    return ET.tostring(doc, encoding="UTF-8", xml_declaration=True)


__all__ = ["DEFAULT_ROOT", "XmlTrack", "build_xml", "camelot_to_tonality", "location"]
