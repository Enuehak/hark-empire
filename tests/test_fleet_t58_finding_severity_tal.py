import pytest
import agent_aggregate


def test_finding_severity_tally_counts_known_severities():
    """알려진 심각도는 각각 올바른 개수로 집계된다."""
    records = [
        {"findings": [{"severity": "error"}, {"severity": "warn"}]},
        {"findings": [{"severity": "info"}, {"severity": "info"}]},
    ]

    assert agent_aggregate.finding_severity_tally(records) == {
        "error": 1,
        "warn": 1,
        "info": 2,
        "total": 4,
    }


def test_finding_severity_tally_coerces_unknown_or_missing_severity_to_warn():
    """심각도가 없거나 알 수 없는 항목은 warn으로 집계된다."""
    records = [
        {"findings": [{"severity": "critical"}, {}]},
    ]

    assert agent_aggregate.finding_severity_tally(records) == {
        "error": 0,
        "warn": 2,
        "info": 0,
        "total": 2,
    }


def test_finding_severity_tally_skips_malformed_records_and_findings():
    """형식이 잘못된 레코드와 finding 항목은 건너뛴다."""
    records = [
        None,
        "invalid",
        {"findings": "not-a-list"},
        {"findings": [None, "invalid", 123]},
        {"findings": [{"severity": "error"}]},
    ]

    assert agent_aggregate.finding_severity_tally(records) == {
        "error": 1,
        "warn": 0,
        "info": 0,
        "total": 1,
    }


def test_finding_severity_tally_returns_zeroes_for_empty_input():
    """빈 입력과 빈 findings 목록은 모두 0으로 집계된다."""
    assert agent_aggregate.finding_severity_tally([]) == {
        "error": 0,
        "warn": 0,
        "info": 0,
        "total": 0,
    }
    assert agent_aggregate.finding_severity_tally([{"findings": []}]) == {
        "error": 0,
        "warn": 0,
        "info": 0,
        "total": 0,
    }
