"""Chain 14: rule-based mixing compatibility."""
import pytest

from shared.library.harmonic import (
    Transition, bpm_delta, bpm_ranges, key_neighbours, key_relation, parse_camelot, score, transition,
)


def test_parse():
    assert parse_camelot("8a") == (8, "A")
    assert parse_camelot(" 12B ") == (12, "B")
    assert parse_camelot("13A") is None and parse_camelot(None) is None and parse_camelot("") is None


def test_neighbours_wrap_around_the_wheel():
    assert key_neighbours("12A") == {"12A": "same", "11A": "adjacent", "1A": "adjacent", "12B": "relative", "2A": "energy"}
    assert key_neighbours("1B") == {"1B": "same", "12B": "adjacent", "2B": "adjacent", "1A": "relative", "3B": "energy"}
    assert key_neighbours("x") == {}


@pytest.mark.parametrize("a,b,rel", [("8A", "8A", "same"), ("8A", "9a", "adjacent"), ("8A", "8B", "relative"),
                                     ("8A", "10A", "energy"), ("8A", "3B", None), ("8A", None, None), (None, "8A", None)])
def test_key_relation(a, b, rel):
    assert key_relation(a, b) == rel


def test_bpm_delta_with_half_and_double_time():
    assert bpm_delta(128, 130) == (1.6, False)
    assert bpm_delta(140, 70) == (0.0, True)
    assert bpm_delta(87, 174) == (0.0, True)
    assert bpm_delta(None, 128) == (None, False)


def test_bpm_ranges():
    (lo, hi), (hlo, hhi), (dlo, dhi) = bpm_ranges(100, 0.05)
    assert (round(lo), round(hi), round(hlo, 1), round(hhi, 1), round(dlo), round(dhi)) == (95, 105, 47.5, 52.5, 190, 210)


def test_score_orders_relations_and_tempo():
    same = score(transition("8A", 128, "8A", 128))
    adj = score(transition("8A", 128, "9A", 128))
    rel = score(transition("8A", 128, "8B", 128))
    assert same > adj > rel > 0
    assert score(transition("8A", 128, "8A", 131)) < same          # further away in tempo
    assert score(transition("8A", 128, "8A", 140)) == 0             # > 6 %
    assert score(transition("8A", 128, "3B", 128)) == 0             # key clash
    assert score(transition("8A", 128, "8A", 128), same_genre=True) == pytest.approx(same + 0.1)
    assert 0 < score(transition("8A", None, "8A", 128)) < adj        # unknown tempo ranks lower
    assert score(Transition("same", 0.0, True)) < same              # half-time ranks a bit lower


def test_deterministic():
    assert [score(transition("5B", 124, "6B", 125)) for _ in range(3)] == [score(transition("5B", 124, "6B", 125))] * 3


def test_unknown_key_is_possible_but_ranked_below_any_match():
    unknown = score(transition("8A", 128, None, 128))
    assert 0 < unknown < score(transition("8A", 128, "10A", 128))
    assert transition("8A", 128, None, 128).key_unknown is True
    assert transition("8A", 128, "3B", 128).key_unknown is False
