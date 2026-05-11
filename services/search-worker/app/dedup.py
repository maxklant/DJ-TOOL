"""Duplicate-collapse for slskd search results.

Per WORKER_CONTRACTS.md (search-worker) and the chain-6 prompt: candidates
with identical `(uploader, filename)` across the 5-query fan-out collapse to
one row.

The cross-query overlap is the common case: query #1 ("…Extended Mix FLAC")
and query #4 ("…FLAC") will both surface the same FLAC upload from the same
peer, so we end up with two `SlskdFile` records that differ only in which
query they came from. The collapse keeps the entry with the most useful
metadata (preferring the higher bitrate; on a tie, preferring the one with
a known sample_rate / bit_depth / length). That heuristic loses nothing —
when both copies are identical, the picked instance is identical too.

The order of the input list is preserved among kept entries: the first time
we see a given `(uploader, filename)` is its position in the output. Later
duplicates may upgrade the *metadata* of that slot but never reorder it.
This keeps the downstream candidate-insert order stable.
"""

from __future__ import annotations

from typing import Iterable

from app.slskd_client import SlskdFile


def _metadata_richness(f: SlskdFile) -> int:
    """Rank how much metadata a file carries. Higher = richer. Used as a
    tie-breaker when two duplicates declare the same bitrate."""
    score = 0
    if f.bitrate is not None:
        score += 4
    if f.sample_rate is not None:
        score += 2
    if f.bit_depth is not None:
        score += 2
    if f.length is not None:
        score += 1
    return score


def _is_better(new: SlskdFile, existing: SlskdFile) -> bool:
    """True iff `new` should replace `existing` for the same (uploader, filename).

    Priority:
      1. Higher bitrate wins (None treated as 0).
      2. Richer metadata wins (more non-None optional fields).
      3. Larger size wins (filesystem reports vary; bigger usually = lossless
         or higher-quality variant of the same file).

    Anything else: keep the existing one (preserves first-seen ordering).
    """
    new_br = new.bitrate or 0
    existing_br = existing.bitrate or 0
    if new_br != existing_br:
        return new_br > existing_br
    new_meta = _metadata_richness(new)
    existing_meta = _metadata_richness(existing)
    if new_meta != existing_meta:
        return new_meta > existing_meta
    return new.size > existing.size


def collapse_duplicates(files: Iterable[SlskdFile]) -> list[SlskdFile]:
    """Collapse `(uploader, filename)` duplicates. Preserves first-seen order."""
    seen: dict[tuple[str, str], int] = {}
    out: list[SlskdFile] = []
    for f in files:
        key = (f.uploader, f.filename)
        if key not in seen:
            seen[key] = len(out)
            out.append(f)
            continue
        idx = seen[key]
        if _is_better(f, out[idx]):
            out[idx] = f
    return out


__all__ = ["collapse_duplicates"]
