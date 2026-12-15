"""Offline boundary tests for agent_aggregate.dominant_failure_cause."""

import pytest

import agent_aggregate as agg


@pytest.mark.parametrize("records", [None, []])
def test_no_failure_records_have_no_dominant_cause(records):
    assert agg.dominant_failure_cause(records) is None


def test_success_only_records_have_no_dominant_cause():
    records = [
        {"ok": True, "error": "timeout"},
        {"ok": 1, "error": "network unreachable"},
    ]
    assert agg.dominant_failure_cause(records) is None


def test_single_failure_has_full_share_even_with_successes():
    records = [
        {"ok": True, "error": "timeout"},
        {"ok": False, "error": "no such element"},
    ]
    assert agg.dominant_failure_cause(records) == ("selector", 1, 1.0)


def test_share_uses_all_failures_and_ignores_successful_or_non_dict_records():
    records = [
        {"ok": False, "error": "connection reset"},
        {"ok": False, "detail": "DNS lookup failed"},
        {"ok": False, "error": "timed out"},
        {"ok": True, "error": "connection refused"},
        "malformed record",
    ]
    assert agg.dominant_failure_cause(records) == ("network", 2, 2 / 3)


def test_ties_keep_failure_cause_counts_declared_order():
    records = [
        {"ok": False, "error": "connection refused"},
        {"ok": False, "error": "selector not found"},
        {"ok": False, "error": "request timed out"},
        {"ok": False, "error": "unclassified failure"},
    ]
    assert agg.dominant_failure_cause(records) == ("timeout", 1, 0.25)
