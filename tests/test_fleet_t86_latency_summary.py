import pytest
import agent_aggregate


def test_latency_summary_boundary_numeric_edge_cases():
    """경계값(0, 음수, inf, NaN) 및 비정상 타입 입력에 대한 면밀한 테스트를 수행한다."""
    records = [
        {"latency_ms": 0},
        {"latency_ms": -1},
        {"latency_ms": float("inf")},
        {"latency_ms": float("nan")},
        {"latency_ms": "100"},
        {"latency_ms": True},
        {"ms": 50},
        "not-a-dict",
    ]
    result = agent_aggregate.latency_summary(records)
    assert result == {"count": 2, "min": 0, "median": 25.0, "max": 50}


def test_latency_summary_even_and_odd_counts():
    """짝수 개와 홀수 개의 유효 레코드에 대한 중앙값 계산을 정확히 검증한다."""
    odd_records = [{"latency_ms": 10}, {"latency_ms": 30}, {"latency_ms": 20}]
    assert agent_aggregate.latency_summary(odd_records) == {
        "count": 3,
        "min": 10,
        "median": 20,
        "max": 30,
    }

    even_records = [{"latency_ms": 10}, {"latency_ms": 40}]
    assert agent_aggregate.latency_summary(even_records) == {
        "count": 2,
        "min": 10,
        "median": 25.0,
        "max": 40,
    }


def test_latency_summary_empty_and_malformed_inputs():
    """빈 입력, None 입력, 키 부재 등 비정상 입력에 대해 기본 딕셔너리를 반환한다."""
    assert agent_aggregate.latency_summary(None) == {
        "count": 0,
        "min": None,
        "median": None,
        "max": None,
    }
    assert agent_aggregate.latency_summary([]) == {
        "count": 0,
        "min": None,
        "median": None,
        "max": None,
    }
    assert agent_aggregate.latency_summary([{"other_key": 123}]) == {
        "count": 0,
        "min": None,
        "median": None,
        "max": None,
    }
