"""T96: median_shard_latency_ms() 오프라인 경계 테스트.

호출자가 없는 순수 집계 함수라 계약은 docstring이 정한다: 쓸 수 있는
지연값이 없으면 None, 비정상 입력에도 예외를 던지지 않는다. 특히
latency_summary()와 마찬가지로 inf/NaN은 중앙값을 오염시키면 안 되고,
쓸 수 없는 1순위 키가 유효한 별칭 키를 막아서도 안 된다.
"""
import copy

import agent_aggregate


def test_median_odd_even_and_zero():
    assert agent_aggregate.median_shard_latency_ms(
        [{"ms": 30}, {"ms": 10}, {"ms": 20}]) == 20.0
    assert agent_aggregate.median_shard_latency_ms(
        [{"ms": 40}, {"ms": 10}]) == 25.0
    # 0은 유효한 지연값이다(누락과 구분).
    assert agent_aggregate.median_shard_latency_ms([{"ms": 0}]) == 0.0
    assert isinstance(
        agent_aggregate.median_shard_latency_ms([{"ms": 7}]), float)


def test_key_priority_and_alias_fallback():
    # ms가 유효하면 latency_ms/duration_ms는 보지 않는다.
    assert agent_aggregate.median_shard_latency_ms(
        [{"ms": 10, "latency_ms": 999, "duration_ms": 888}]) == 10.0
    # 비숫자·bool·None인 ms는 다음 별칭으로 넘어간다(bool은 숫자가 아니다).
    assert agent_aggregate.median_shard_latency_ms(
        [{"ms": "10", "latency_ms": 20, "duration_ms": 30}]) == 20.0
    assert agent_aggregate.median_shard_latency_ms(
        [{"ms": True, "latency_ms": None, "duration_ms": 30}]) == 30.0


def test_unusable_primary_value_does_not_block_alias():
    # 음수·NaN·inf는 쓸 수 없는 값이므로 유효한 별칭이 살아야 한다.
    for bad in (-5, float("nan"), float("inf"), float("-inf")):
        assert agent_aggregate.median_shard_latency_ms(
            [{"ms": bad, "latency_ms": 40}]) == 40.0
    # float로 바꿀 수 없는 거대 int도 예외 없이 별칭으로 넘어간다.
    assert agent_aggregate.median_shard_latency_ms(
        [{"ms": 10 ** 400, "duration_ms": 12}]) == 12.0


def test_non_finite_and_negative_values_are_ignored():
    records = [
        {"ms": float("inf")},
        {"ms": float("nan")},
        {"ms": -1},
        {"ms": 10},
        {"ms": 30},
    ]
    assert agent_aggregate.median_shard_latency_ms(records) == 20.0
    assert agent_aggregate.median_shard_latency_ms(
        [{"ms": float("inf")}]) is None


def test_malformed_containers_return_none():
    assert agent_aggregate.median_shard_latency_ms(None) is None
    assert agent_aggregate.median_shard_latency_ms([]) is None
    # 반복할 수 없는 입력도 docstring대로 예외 없이 None.
    assert agent_aggregate.median_shard_latency_ms(123) is None
    assert agent_aggregate.median_shard_latency_ms(object()) is None
    # 문자열·dict는 레코드 목록이 아니다(문자/키가 dict가 아님).
    assert agent_aggregate.median_shard_latency_ms("abc") is None
    assert agent_aggregate.median_shard_latency_ms({"ms": 10}) is None
    assert agent_aggregate.median_shard_latency_ms(
        [None, "x", 42, {}, {"other": 1}]) is None


def test_generator_input_and_no_mutation():
    records = [{"ms": 30}, {"ms": 10}, {"ms": 20}]
    snapshot = copy.deepcopy(records)
    assert agent_aggregate.median_shard_latency_ms(
        iter(records)) == 20.0
    assert agent_aggregate.median_shard_latency_ms(records) == 20.0
    assert records == snapshot


def test_even_median_stays_finite_when_middle_values_would_overflow_on_addition():
    assert agent_aggregate.median_shard_latency_ms(
        [{"ms": 1.4e308}, {"ms": 1.6e308}]) == 1.5e308
