"""Convert key tags from audio files into Camelot notation.

Files in the NAS library come from many sources, so the key tag can be written
in several ways. This module maps all common spellings onto the Camelot wheel
(1A..12A minor, 1B..12B major):

  * Camelot already:            "8A", "08a", " 8A "
  * Open Key (Traktor):          "1m" (A minor = 8A), "1d" (C major = 8B)
  * Musical notation:            "Am", "A minor", "Amin", "C#m", "Dbm", "F#",
                                 "Gb major", "Bbmaj", "E"

Pure and deterministic: same input, same output. Unknown input returns None.
"""
from __future__ import annotations

import re
from typing import Optional

# Pitch class (0 = C) -> Camelot number, per mode.
_MINOR_BY_PC = {9: 8, 4: 9, 11: 10, 6: 11, 1: 12, 8: 1, 3: 2, 10: 3, 5: 4, 0: 5, 7: 6, 2: 7}
_MAJOR_BY_PC = {0: 8, 7: 9, 2: 10, 9: 11, 4: 12, 11: 1, 6: 2, 1: 3, 8: 4, 3: 5, 10: 6, 5: 7}

_NOTE_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

_CAMELOT_RE = re.compile(r"^0?([1-9]|1[0-2])\s*([AB])$", re.IGNORECASE)
_OPENKEY_RE = re.compile(r"^0?([1-9]|1[0-2])\s*([MD])$", re.IGNORECASE)
_MUSICAL_RE = re.compile(
    r"^([A-G])\s*([#♯B♭]?)\s*(M|MIN|MINOR|MOLL|MAJ|MAJOR|DUR)?$", re.IGNORECASE
)


def to_camelot(raw: Optional[str]) -> Optional[str]:
    """Return the Camelot code ("8A") for a key tag, or None if unrecognised."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None

    m = _CAMELOT_RE.match(s)
    if m:
        return f"{int(m.group(1))}{m.group(2).upper()}"

    m = _OPENKEY_RE.match(s)
    if m:
        n = int(m.group(1))
        return f"{(n + 6) % 12 + 1}{'A' if m.group(2).lower() == 'm' else 'B'}"

    m = _MUSICAL_RE.match(s.replace(" ", ""))
    if m:
        note, accidental, mode = m.group(1), m.group(2), (m.group(3) or "")
        # "Bb" is ambiguous with the regex (B as accidental): only treat the
        # accidental "b" as flat when it follows the note letter directly.
        pc = _NOTE_PC[note.upper()]
        if accidental in ("#", "♯"):
            pc = (pc + 1) % 12
        elif accidental.lower() in ("b", "♭"):
            pc = (pc - 1) % 12
        mode_l = mode.lower()
        # A lowercase "m" alone means minor; uppercase "M" alone means major.
        if mode_l in ("min", "minor", "moll") or mode == "m":
            num = _MINOR_BY_PC[pc]
            return f"{num}A"
        if mode_l in ("maj", "major", "dur") or mode == "M" or mode == "":
            num = _MAJOR_BY_PC[pc]
            return f"{num}B"
    return None


__all__ = ["to_camelot"]
