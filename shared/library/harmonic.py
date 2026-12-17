"""Rule-based mixing compatibility for the set builder (Chain 14).

Pure functions, no I/O. Two tracks mix well when their Camelot keys are
neighbours on the wheel and their tempos are close (a half/double-time match
counts too). The set builder ranks next-track suggestions with `score()`.

This is a fixed rule set, not a learned recommender: same input, same output.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

_CAMELOT_RE = re.compile(r"^(1[0-2]|[1-9])([AB])$")

# Relation → weight in the score. Order is also the display priority.
KEY_RELATIONS: dict[str, float] = {
    "same": 1.0,        # 8A → 8A
    "adjacent": 0.9,    # 8A → 7A / 9A (one step on the wheel)
    "relative": 0.8,    # 8A → 8B (relative major/minor)
    "energy": 0.6,      # 8A → 10A (+2, "energy boost")
}

DEFAULT_BPM_TOLERANCE = 0.06   # ±6 %


UNKNOWN_KEY_WEIGHT = 0.5      # one of the two keys is unknown: possible, ranked lower


@dataclass(frozen=True)
class Transition:
    key_relation: Optional[str]     # one of KEY_RELATIONS, or None (clash / unknown)
    bpm_delta_pct: Optional[float]  # signed % change after half/double-time folding
    halftime: bool                  # True when the match needs ×2 or ÷2
    key_unknown: bool = False       # True when either key is missing (not a clash)


def parse_camelot(code: Optional[str]) -> Optional[tuple[int, str]]:
    if not code:
        return None
    m = _CAMELOT_RE.match(code.strip().upper())
    return (int(m.group(1)), m.group(2)) if m else None


def _wrap(n: int) -> int:
    return (n - 1) % 12 + 1


def key_neighbours(code: Optional[str]) -> dict[str, str]:
    """All Camelot codes that mix with `code`, mapped to their relation."""
    p = parse_camelot(code)
    if p is None:
        return {}
    n, letter = p
    other = "B" if letter == "A" else "A"
    out = {
        f"{n}{letter}": "same",
        f"{_wrap(n - 1)}{letter}": "adjacent",
        f"{_wrap(n + 1)}{letter}": "adjacent",
        f"{n}{other}": "relative",
        f"{_wrap(n + 2)}{letter}": "energy",
    }
    return out


def key_relation(a: Optional[str], b: Optional[str]) -> Optional[str]:
    """Relation from key `a` (current track) to key `b` (next track)."""
    return key_neighbours(a).get((b or "").strip().upper())


def bpm_delta(a: Optional[float], b: Optional[float]) -> tuple[Optional[float], bool]:
    """Signed % change from `a` to `b`, folding half/double time.
    Returns (delta_pct, halftime) or (None, False) when a BPM is unknown."""
    if not a or not b or a <= 0 or b <= 0:
        return None, False
    best = None
    for factor, half in ((1.0, False), (2.0, True), (0.5, True)):
        d = (b * factor - a) / a * 100.0
        if best is None or abs(d) < abs(best[0]):
            best = (d, half)
    assert best is not None
    return round(best[0], 1), best[1]


def bpm_ranges(bpm: float, tolerance: float = DEFAULT_BPM_TOLERANCE) -> list[tuple[float, float]]:
    """BPM windows that count as compatible with `bpm` (normal, half, double)."""
    lo, hi = bpm * (1 - tolerance), bpm * (1 + tolerance)
    return [(lo, hi), (lo / 2, hi / 2), (lo * 2, hi * 2)]


def transition(a_key: Optional[str], a_bpm: Optional[float],
               b_key: Optional[str], b_bpm: Optional[float]) -> Transition:
    d, half = bpm_delta(a_bpm, b_bpm)
    unknown = parse_camelot(a_key) is None or parse_camelot(b_key) is None
    return Transition(key_relation=key_relation(a_key, b_key), bpm_delta_pct=d,
                      halftime=half, key_unknown=unknown)


def score(t: Transition, *, same_genre: bool = False,
          tolerance: float = DEFAULT_BPM_TOLERANCE) -> float:
    """0..~1.1. Key relation weight × tempo closeness, small genre bonus.
    Returns 0 when the key clashes or the tempo is out of tolerance."""
    if t.key_relation is None and not t.key_unknown:
        return 0.0                      # both keys known and they clash
    weight = KEY_RELATIONS[t.key_relation] if t.key_relation else UNKNOWN_KEY_WEIGHT
    if t.bpm_delta_pct is None:
        tempo = 0.5                     # unknown tempo: possible, but rank lower
    else:
        frac = abs(t.bpm_delta_pct) / 100.0
        if frac > tolerance:
            return 0.0
        tempo = 1.0 - frac / tolerance * 0.5
        if t.halftime:
            tempo *= 0.8
    s = weight * tempo
    if same_genre:
        s += 0.1
    return round(s, 4)


__all__ = [
    "DEFAULT_BPM_TOLERANCE",
    "KEY_RELATIONS",
    "Transition",
    "UNKNOWN_KEY_WEIGHT",
    "bpm_delta",
    "bpm_ranges",
    "key_neighbours",
    "key_relation",
    "parse_camelot",
    "score",
    "transition",
]
