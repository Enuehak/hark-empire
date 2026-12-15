import pytest
import agent_aggregate


def test_status_counts_classifies_valid_http_status_ranges():
    """정상적인 HTTP 상태 코드를 상태 클래스별로 집계한다."""
    results = [
        {"status": 200},
        {"status": 299},
        {"status": 300},
        {"status": 399},
        {"status": 400},
        {"status": 499},
        {"status": 500},
        {"status": 599},
    ]

    assert agent_aggregate.status_counts(results) == {
        "2xx": 2,
        "3xx": 2,
        "4xx": 2,
        "5xx": 2,
        "unknown": 0,
    }


def test_status_counts_treats_out_of_range_statuses_as_unknown():
    """HTTP 상태 범위를 벗어난 정수는 unknown으로 집계한다."""
    results = [
        {"status": 199},
        {"status": 0},
        {"status": -100},
        {"status": 600},
        {"status": 1000},
    ]

    assert agent_aggregate.status_counts(results) == {
        "2xx": 0,
        "3xx": 0,
        "4xx": 0,
        "5xx": 0,
        "unknown": 5,
    }


def test_status_counts_handles_missing_and_malformed_records():
    """누락되거나 잘못된 상태 값은 unknown으로 집계하고 비딕 레코드는 건너뛴다."""
    results = [
        {},
        {"status": None},
        {"status": True},
        {"status": False},
        {"status": "200"},
        {"status": 200.0},
        "not-a-dict",
        None,
        ["status", 200],
    ]

    assert agent_aggregate.status_counts(results) == {
        "2xx": 0,
        "3xx": 0,
        "4xx": 0,
        "5xx": 0,
        "unknown": 6,
    }


def test_status_counts_returns_all_keys_for_empty_input():
    """빈 입력에서도 모든 상태 클래스의 집계 결과가 반환된다."""
    expected = {
        "2xx": 0,
        "3xx": 0,
        "4xx": 0,
        "5xx": 0,
        "unknown": 0,
    }

    assert agent_aggregate.status_counts([]) == expected
    assert agent_aggregate.status_counts(None) == expected
