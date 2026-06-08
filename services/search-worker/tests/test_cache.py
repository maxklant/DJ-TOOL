"""Unit tests for the Redis search cache.

Covers:
  - Cache key derivation is deterministic and short.
  - Set followed by get returns the same SlskdFile list.
  - Cache miss returns None.
  - TTL is set on write (PEXPIRE) so the 24h policy is enforced by Redis.
  - Stored Redis type is `hash` per ARCHITECTURE.md.
  - Empty results still cache (so we don't re-query a no-result query
    within the TTL window).
"""
from __future__ import annotations

import json

import pytest

from app.cache import (
    SEARCH_CACHE_EMPTY_TTL_S,
    SEARCH_CACHE_TTL_S,
    SearchCache,
    cache_key,
    query_hash,
)
from app.slskd_client import SlskdFile
from tests.conftest import make_slskd_file


def test_query_hash_is_deterministic_and_short():
    h1 = query_hash("Deadmau5 Strobe Extended Mix FLAC")
    h2 = query_hash("Deadmau5 Strobe Extended Mix FLAC")
    assert h1 == h2
    assert len(h1) == 32  # 32 hex chars = 128 bits of entropy
    assert all(c in "0123456789abcdef" for c in h1)


def test_query_hash_differs_for_different_queries():
    a = query_hash("Deadmau5 Strobe FLAC")
    b = query_hash("Deadmau5 Strobe 320")
    assert a != b


def test_cache_key_uses_search_prefix():
    key = cache_key("anything")
    assert key.startswith("cache:search:")


async def test_get_returns_none_on_miss(redis):
    cache = SearchCache(redis)
    assert await cache.get("never written") is None


async def test_set_then_get_round_trips(redis):
    cache = SearchCache(redis)
    files = [
        make_slskd_file(uploader="alice", filename="t1.flac"),
        make_slskd_file(uploader="bob", filename="t2.mp3", bitrate=320, sample_rate=44100),
    ]
    await cache.set("Deadmau5 Strobe FLAC", files)

    got = await cache.get("Deadmau5 Strobe FLAC")
    assert got is not None
    assert len(got) == 2
    assert got[0].uploader == "alice"
    assert got[0].filename == "t1.flac"
    assert got[1].uploader == "bob"
    assert got[1].bitrate == 320


async def test_set_writes_a_hash_per_architecture_contract(redis):
    cache = SearchCache(redis)
    await cache.set("Q", [make_slskd_file()])
    key = cache_key("Q")
    # Redis data type at that key must be `hash`.
    assert (await redis.type(key)) == "hash"
    fields = await redis.hkeys(key)
    assert "results" in fields
    assert "query" in fields
    assert "cached_at" in fields


async def test_set_records_raw_query_text(redis):
    cache = SearchCache(redis)
    raw = "Daft Punk - One More Time 320"
    await cache.set(raw, [])
    stored_query = await redis.hget(cache_key(raw), "query")
    assert stored_query == raw


async def test_set_applies_ttl(redis):
    cache = SearchCache(redis)
    await cache.set("Q", [make_slskd_file()])
    # Both PTTL (millis) and TTL (seconds) should be ≤ the configured value
    # and > 0 — i.e., a TTL was set, not "no expiry".
    ttl_s = await redis.ttl(cache_key("Q"))
    assert 0 < ttl_s <= SEARCH_CACHE_TTL_S


async def test_empty_result_uses_short_ttl(redis):
    """Cache TTL is adaptive: an empty-results write gets the short
    `empty_ttl_seconds` so a failed search can retry on the next run
    without a manual cache flush."""
    cache = SearchCache(redis)
    await cache.set("empty Q", [])
    ttl_s = await redis.ttl(cache_key("empty Q"))
    assert 0 < ttl_s <= SEARCH_CACHE_EMPTY_TTL_S
    # And it must be clearly shorter than the full TTL.
    assert ttl_s < SEARCH_CACHE_TTL_S


async def test_non_empty_result_uses_long_ttl(redis):
    """Non-empty results keep the full 24h TTL — they're worth caching long."""
    cache = SearchCache(redis)
    await cache.set("good Q", [make_slskd_file()])
    ttl_s = await redis.ttl(cache_key("good Q"))
    # Within a few seconds of the full TTL.
    assert SEARCH_CACHE_TTL_S - 5 < ttl_s <= SEARCH_CACHE_TTL_S


async def test_empty_results_cache_returns_empty_list_not_none(redis):
    """A query that returned zero files still cached: subsequent fetches in
    the TTL window must short-circuit to [] rather than re-running slskd.
    The distinction (None vs []) is load-bearing — the worker treats None as
    'cache miss, go to network'."""
    cache = SearchCache(redis)
    await cache.set("empty query", [])
    got = await cache.get("empty query")
    assert got == []
    assert got is not None


async def test_set_overwrites_existing_entry(redis):
    cache = SearchCache(redis)
    await cache.set("Q", [make_slskd_file(uploader="alice")])
    await cache.set("Q", [make_slskd_file(uploader="bob")])
    got = await cache.get("Q")
    assert got is not None
    assert len(got) == 1
    assert got[0].uploader == "bob"


async def test_get_treats_corrupt_payload_as_miss(redis):
    """A garbage `results` field shouldn't crash the worker — return None so
    the caller falls back to a fresh slskd call."""
    cache = SearchCache(redis)
    await redis.hset(cache_key("Q"), mapping={"results": "not json"})
    assert await cache.get("Q") is None
