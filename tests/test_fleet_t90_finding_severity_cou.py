import pytest
import swarm


def test_empty_shards_returns_zero_counts():
    """빈 샤드 목록이면 모든 severity 카운트가 0이다."""
    assert swarm.finding_severity_counts([]) == {"error": 0, "warn": 0, "other": 0}


def test_none_shards_returns_zero_counts():
    """None 입력도 빈 목록처럼 처리되어 0을 반환한다."""
    assert swarm.finding_severity_counts(None) == {"error": 0, "warn": 0, "other": 0}


def test_counts_error_warn_and_other():
    """error, warn, 그 외 severity 값을 각각 세고 깨진 레코드는 건너뛴다."""
    shards = [
        {"findings": [{"severity": "error"}, {"severity": "warn"}, {"severity": "info"}]},
        {"findings": [{"severity": "error"}, {"severity": "critical"}]},
        "not a dict",
        {"findings": "not a list"},
        {"findings": [{"severity": "warn"}, "not a dict", None]},
    ]
    assert swarm.finding_severity_counts(shards) == {"error": 2, "warn": 2, "other": 2}
