"""Golden-file tests for `normalize_query`.

The `GOLDEN_CASES` table in golden_cases.py is the contract — every rule edge
case from DOMAIN_RULES.md is encoded as one tuple. Failures point at the
specific rule (case id) that regressed.
"""

from __future__ import annotations

import pytest

from shared.normalization import normalize_query
from shared.normalization.tests.golden_cases import GOLDEN_CASES


@pytest.mark.parametrize(
    "artist,title,expected",
    [(c[1], c[2], c[3]) for c in GOLDEN_CASES],
    ids=[c[0] for c in GOLDEN_CASES],
)
def test_normalize_query_golden(artist: str, title: str, expected: str) -> None:
    assert normalize_query(artist, title) == expected


def test_golden_case_count_meets_chain_target() -> None:
    """Chain 5 success criterion: ≥40 golden cases."""
    assert len(GOLDEN_CASES) >= 40, (
        f"DOMAIN_RULES.md normalization coverage requires ≥40 golden cases; "
        f"got {len(GOLDEN_CASES)}"
    )


def test_golden_case_ids_are_unique() -> None:
    ids = [c[0] for c in GOLDEN_CASES]
    assert len(ids) == len(set(ids)), "duplicate case id in GOLDEN_CASES"
