"""swarm.finding_severity_counts: severity buckets (error / warn / other) over shard findings. Offline."""
import pytest

import swarm
from swarm import finding_severity_counts

ZERO = {"error": 0, "warn": 0, "other": 0}


def rec(*severities):
    return {"findings": [{"severity": s} for s in severities]}


def test_counts_each_known_severity_into_its_own_bucket():
    out = finding_severity_counts([rec("error", "warn", "error"), rec("warn")])
    assert out == {"error": 2, "warn": 2, "other": 0}


def test_every_other_value_counts_as_other():
    out = finding_severity_counts([rec("info", "critical", "ERROR", "Warn", "", None, 3, True)])
    assert out == {"error": 0, "warn": 0, "other": 8}


def test_a_finding_without_a_severity_key_is_other():
    assert finding_severity_counts([{"findings": [{}, {"message": "x"}]}]) == {"error": 0, "warn": 0, "other": 2}


@pytest.mark.parametrize("shards", [None, [], (), "", 0])
def test_nothing_to_count_gives_all_zero(shards):
    assert finding_severity_counts(shards) == ZERO


@pytest.mark.parametrize("record", [None, "x", 7, [], ["error"], (1, 2), 3.5, True])
def test_records_that_are_not_dicts_are_skipped(record):
    assert finding_severity_counts([record, rec("error")]) == {"error": 1, "warn": 0, "other": 0}


@pytest.mark.parametrize("findings", [None, [], (), "", 0, False])
def test_missing_or_empty_findings_add_nothing(findings):
    assert finding_severity_counts([{"findings": findings}, {}]) == ZERO


@pytest.mark.parametrize("item", [None, "error", 5, ["error"], ("warn",), 1.5, True])
def test_findings_that_are_not_dicts_are_skipped(item):
    assert finding_severity_counts([{"findings": [item, {"severity": "warn"}]}]) == {"error": 0, "warn": 1, "other": 0}


@pytest.mark.parametrize("findings", [5, 3.5, True, object()])
def test_findings_that_are_not_a_sequence_do_not_crash_the_count(findings):
    assert finding_severity_counts([{"findings": findings}, rec("error")]) == {"error": 1, "warn": 0, "other": 0}


@pytest.mark.parametrize("shards", [5, 3.5, True, object()])
def test_shards_that_are_not_a_sequence_give_all_zero(shards):
    assert finding_severity_counts(shards) == ZERO


def test_unhashable_severity_values_are_other_not_errors():
    out = finding_severity_counts([{"findings": [{"severity": ["error"]}, {"severity": {"a": 1}}]}])
    assert out == {"error": 0, "warn": 0, "other": 2}


def test_tuples_are_accepted_for_shards_and_findings():
    shards = ({"findings": ({"severity": "error"}, {"severity": "warn"})},)
    assert finding_severity_counts(shards) == {"error": 1, "warn": 1, "other": 0}


def test_result_always_has_exactly_the_three_keys_and_total_matches_valid_findings():
    shards = [rec("error", "x"), {"findings": [None, {"severity": "warn"}]}, "bad"]
    out = finding_severity_counts(shards)
    assert set(out) == {"error", "warn", "other"} and sum(out.values()) == 3


def test_input_is_not_modified_and_each_call_returns_a_fresh_dict():
    shards = [rec("error", "warn")]
    before = repr(shards)
    first = finding_severity_counts(shards)
    first["error"] = 99
    assert repr(shards) == before
    assert finding_severity_counts(shards) == {"error": 1, "warn": 1, "other": 0}


def test_large_input_is_counted_exactly():
    shards = [rec("error", "warn", "info") for _ in range(2000)]
    assert finding_severity_counts(shards) == {"error": 2000, "warn": 2000, "other": 2000}


def test_the_function_is_reachable_from_the_module():
    assert swarm.finding_severity_counts is finding_severity_counts
