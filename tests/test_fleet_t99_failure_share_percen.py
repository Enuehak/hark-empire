"""Offline boundary tests for aggregate shard failure percentage."""

import pytest

from agent_aggregate import failure_share_percent


@pytest.mark.parametrize("records", [None, [], 42, object(), ["bad", None]])
def test_failure_share_returns_zero_without_usable_records(records):
    assert failure_share_percent(records) == 0.0


def test_failure_share_ignores_junk_and_rounds_percentage():
    records = iter([{"ok": True}, None, {"ok": False}, "bad", {"ok": True}])
    assert failure_share_percent(records) == 33.3


@pytest.mark.parametrize("records, share", [
    ([{"ok": True}, {"ok": 1}], 0.0),
    ([{"ok": False}, {}, {"ok": None}], 100.0),
])
def test_failure_share_matches_existing_truthiness_semantics(records, share):
    assert failure_share_percent(records) == share
