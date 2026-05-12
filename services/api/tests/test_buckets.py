"""Tests for the status→bucket mapping.

The mapping is the single source of truth that the REST list endpoint and the
websocket fan-out filter both depend on. Drift here breaks the dashboard.
"""
from app.buckets import BUCKETS, STATUS_BUCKET, statuses_for_bucket
from db.enums import TrackStatus


def test_every_track_status_has_a_bucket():
    for status in TrackStatus:
        assert status in STATUS_BUCKET, f"missing bucket for {status}"


def test_buckets_tuple_covers_all_target_panels():
    assert BUCKETS == ("pending", "in_progress", "review", "failed", "done")


def test_pending_bucket_contains_pre_pipeline_statuses():
    statuses = set(statuses_for_bucket("pending"))
    assert TrackStatus.DISCOVERED in statuses
    assert TrackStatus.NORMALIZED in statuses
    assert TrackStatus.SEARCHING in statuses


def test_in_progress_bucket_contains_hot_and_cold_lane_states():
    statuses = set(statuses_for_bucket("in_progress"))
    assert TrackStatus.PENDING_ENRICHMENT in statuses
    assert TrackStatus.ENRICHING in statuses
    assert TrackStatus.FINGERPRINTED in statuses


def test_done_bucket_is_only_exported():
    assert statuses_for_bucket("done") == [TrackStatus.EXPORTED]


def test_failed_bucket_contains_both_terminal_failures():
    statuses = set(statuses_for_bucket("failed"))
    assert statuses == {TrackStatus.REJECTED, TrackStatus.FAILED_REVIEW}


def test_review_bucket_has_no_status_mapping():
    # Review is driven by review_queue, not by tracks.status alone.
    assert statuses_for_bucket("review") == []
