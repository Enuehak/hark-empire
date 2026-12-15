"""failure_cause_top_1840 경계 테스트 (T69).

기존 test_relay2010_w3_aggregate_edges 가 다루지 않는 입력 형태만 검증한다:
비순회 입력, 문자열/딕셔너리 records, 튜플·제너레이터, 비문자열 error,
ok=False 명시, selector/other 동률 순서. 네트워크·파일 접근 없음.
"""

import agent_aggregate as agg

top = agg.failure_cause_top_1840


def test_non_iterable_records_are_none_zero():
    for bad in (42, 3.5, True, object()):
        assert top(bad) == (None, 0)


def test_string_and_dict_records_are_not_record_lists():
    # 문자열은 문자 단위, 딕셔너리는 키 단위로 순회되지만 dict 레코드가
    # 아니므로 전부 무시된다.
    assert top("timeout") == (None, 0)
    assert top({"error": "timeout"}) == (None, 0)


def test_tuple_and_generator_records_are_counted():
    assert top(({"error": "timeout"}, {"error": "dns"})) == ("timeout", 1)
    gen = ({"error": "selector"} for _ in range(2))
    assert top(gen) == ("selector", 2)


def test_non_string_error_counts_as_other():
    for bad_error in (123, None, ["timeout"], {"msg": "timeout"}):
        assert top([{"error": bad_error}]) == ("other", 1)


def test_explicit_ok_false_is_counted_and_majority_wins():
    records = [{"ok": False, "error": "timeout"}] * 3 + [{"error": "dns failure"}] * 2
    assert top(records) == ("timeout", 3)


def test_selector_beats_other_on_tie():
    # counts 순서 timeout > network > selector > other 이므로
    # selector/other 동률에서는 selector 가 이긴다.
    assert top([{"error": "mystery"}, {"error": "selector not found"}]) == ("selector", 1)
