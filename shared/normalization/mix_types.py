"""Mix-type detection over the raw (un-normalized) title.

Categories from MASTER_SPEC §"Audio mix priorities":
    1. Extended Mix          (also: "Extended", "Extended Edit", "Extended Version")
    2. Original Mix          (also: "Original Version")
    3. Club Mix
    4. Intro/Outro Edit etc. (the "Edit" bucket)
    5. DJ Tool
    6. Radio Edit/Mix/Version
    7. (fallback) unknown

Patterns are applied in priority order — the first match wins. Order matters:
"Extended Edit" must classify as EXTENDED, "Radio Edit" as RADIO, before the
generic `\\bedit\\b` fallback claims them.
"""

from __future__ import annotations

import re

from shared.queue.events import MixType


_MIX_TYPE_PATTERNS: tuple[tuple[re.Pattern[str], MixType], ...] = (
    (re.compile(r"\bextended\b", re.IGNORECASE),                           MixType.EXTENDED),
    (re.compile(r"\bradio\s+(?:edit|mix|version)\b", re.IGNORECASE),       MixType.RADIO),
    (re.compile(r"\boriginal\s+(?:mix|version)\b", re.IGNORECASE),         MixType.ORIGINAL),
    (re.compile(r"\bclub\s+mix\b", re.IGNORECASE),                         MixType.CLUB),
    (re.compile(r"\bdj[\s\-]+tool\b", re.IGNORECASE),                      MixType.DJ_TOOL),
    (re.compile(r"\bedit\b", re.IGNORECASE),                               MixType.EDIT),
)


def detect_mix_type(title: str) -> MixType:
    """Return the first MixType whose pattern matches `title`, else UNKNOWN.

    Operates on the raw title (mix-type words are stripped by the canonical
    normalize_query, but the original is preserved here so detection sees the
    annotation as written).
    """
    for pattern, mix_type in _MIX_TYPE_PATTERNS:
        if pattern.search(title):
            return mix_type
    return MixType.UNKNOWN
