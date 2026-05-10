"""Determinism: same input → same output, regardless of call order.

Per CLAUDE_RULES.md ALWAYS rule: "use deterministic outputs for normalization,
scoring, and validation. Same input → same output."

The chain prompt requires running normalization on the golden corpus 3 times
in random order with every output identical.
"""

from __future__ import annotations

import random

from shared.normalization import detect_mix_type, generate_aliases, normalize_query
from shared.normalization.tests.golden_cases import GOLDEN_CASES


def test_determinism_normalize_query_three_passes_random_order() -> None:
    """Run the full corpus 3 times in shuffled order, every output identical."""
    rng = random.Random(0xC0FFEE)
    indices = list(range(len(GOLDEN_CASES)))

    runs: list[dict[str, str]] = []
    for _ in range(3):
        order = list(indices)
        rng.shuffle(order)
        run: dict[str, str] = {}
        for i in order:
            case_id, artist, title, _expected = GOLDEN_CASES[i]
            run[case_id] = normalize_query(artist, title)
        runs.append(run)

    assert runs[0] == runs[1] == runs[2], (
        "normalize_query must be deterministic across input orderings"
    )


def test_determinism_detect_mix_type_three_passes() -> None:
    rng = random.Random(0xBADC0DE)
    titles = [c[2] for c in GOLDEN_CASES]
    runs: list[dict[str, str]] = []
    for _ in range(3):
        order = list(range(len(titles)))
        rng.shuffle(order)
        run: dict[str, str] = {}
        for i in order:
            run[titles[i]] = detect_mix_type(titles[i]).value
        runs.append(run)
    assert runs[0] == runs[1] == runs[2]


def test_determinism_generate_aliases_three_passes() -> None:
    rng = random.Random(0xDEADBEEF)
    indices = list(range(len(GOLDEN_CASES)))
    runs: list[dict[str, list[str]]] = []
    for _ in range(3):
        order = list(indices)
        rng.shuffle(order)
        run: dict[str, list[str]] = {}
        for i in order:
            case_id, artist, title, _expected = GOLDEN_CASES[i]
            run[case_id] = generate_aliases(artist, title, detect_mix_type(title))
        runs.append(run)
    assert runs[0] == runs[1] == runs[2]
