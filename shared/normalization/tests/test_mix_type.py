"""Mix-type detection covers all 6 categories from MASTER_SPEC.md plus `unknown`.

Categories (priority order, per MASTER_SPEC §"Audio mix priorities"):
    1. Extended Mix
    2. Original Mix
    3. Club Mix
    4. Intro/Outro Edit (the EDIT bucket)
    5. DJ Tool
    6. Radio Edit
    7. unknown (no annotation found)
"""

from __future__ import annotations

import pytest

from shared.normalization import detect_mix_type
from shared.queue.events import MixType


@pytest.mark.parametrize(
    "title,expected",
    [
        # ------ EXTENDED ------
        ("Strobe (Extended Mix)",       MixType.EXTENDED),
        ("Strobe [Extended Mix]",       MixType.EXTENDED),
        ("Strobe - Extended Mix",       MixType.EXTENDED),
        ("Strobe (Extended)",           MixType.EXTENDED),
        ("Strobe (Extended Edit)",      MixType.EXTENDED),  # 'extended' wins over 'edit'
        # ------ ORIGINAL ------
        ("Strobe (Original Mix)",       MixType.ORIGINAL),
        ("Strobe (Original Version)",   MixType.ORIGINAL),
        ("Strobe - Original Mix",       MixType.ORIGINAL),
        # ------ CLUB ------
        ("Strobe (Club Mix)",           MixType.CLUB),
        ("Strobe [Club Mix]",           MixType.CLUB),
        # ------ EDIT (intro/outro/dj-edit/etc.) ------
        ("Strobe (Intro Edit)",         MixType.EDIT),
        ("Strobe (Outro Edit)",         MixType.EDIT),
        ("Strobe (Intro/Outro Edit)",   MixType.EDIT),
        ("Strobe (DJ Edit)",            MixType.EDIT),
        ("Strobe (Edit)",               MixType.EDIT),
        # ------ DJ TOOL ------
        ("Some Loop (DJ Tool)",         MixType.DJ_TOOL),
        ("Some Loop (DJ-Tool)",         MixType.DJ_TOOL),
        # ------ RADIO ------
        ("Strobe (Radio Edit)",         MixType.RADIO),
        ("Strobe (Radio Mix)",          MixType.RADIO),
        ("Strobe (Radio Version)",      MixType.RADIO),
        # ------ UNKNOWN ------
        ("Strobe",                          MixType.UNKNOWN),
        ("Strobe (Eric Prydz Remix)",       MixType.UNKNOWN),
        ("Strobe (Deluxe)",                 MixType.UNKNOWN),
        ("Don't Stop Believing",            MixType.UNKNOWN),
    ],
)
def test_detect_mix_type(title: str, expected: MixType) -> None:
    assert detect_mix_type(title) is expected


def test_all_six_categories_plus_unknown_are_reachable() -> None:
    """Per Chain 5 success criterion: detector must cover all 6 + unknown."""
    samples = {
        MixType.EXTENDED: "X (Extended Mix)",
        MixType.ORIGINAL: "X (Original Mix)",
        MixType.CLUB:     "X (Club Mix)",
        MixType.EDIT:     "X (Intro Edit)",
        MixType.DJ_TOOL:  "X (DJ Tool)",
        MixType.RADIO:    "X (Radio Edit)",
        MixType.UNKNOWN:  "X",
    }
    for expected, title in samples.items():
        assert detect_mix_type(title) is expected, (
            f"missing detection for {expected.value}: {title!r}"
        )
