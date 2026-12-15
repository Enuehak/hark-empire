"""retryable_failure_count() 경계 테스트 (T98).

timeout·network 원인만 재시도 대상으로 세고 selector·other는 빼는지,
error/detail 우선순위와 원인 판정 순서, 비정상 입력의 total성을 고정한다.
기존 test_fleet_t50(failure_cause_counts 집계 자체)과 겹치지 않게
retryable 합산 규칙만 검증한다.
"""

import agent_aggregate

retryable = agent_aggregate.retryable_failure_count


def test_timeout과_network만_재시도_대상으로_센다():
    records = [
        {"ok": False, "error": "Request TIMEOUT after 30s"},
        {"ok": False, "error": "시간 초과로 중단"},
        {"ok": False, "error": "connection refused"},
        {"ok": False, "error": "네트워크 연결 실패"},
        {"ok": False, "error": "selector not found"},
        {"ok": False, "error": "요소 없음"},
        {"ok": False, "error": "boom"},
        {"ok": False},
    ]
    assert retryable(records) == 4


def test_ok_레코드는_일시적_오류가_있어도_세지_않는다():
    records = [
        {"ok": True, "error": "timeout"},
        {"ok": 1, "error": "dns failure"},
        {"ok": "yes", "detail": "connection reset"},
        # ok가 falsy(누락/0/None)인 레코드만 실패로 본다.
        {"error": "timeout"},
        {"ok": 0, "error": "network unreachable"},
        {"ok": None, "error": "selector missing"},
    ]
    assert retryable(records) == 2


def test_error가_detail보다_우선하고_빈_error는_detail로_폴백한다():
    records = [
        # error가 selector면 detail의 timeout은 무시돼 재시도 대상이 아니다.
        {"ok": False, "error": "selector missing", "detail": "timeout"},
        # error가 비어 있으면 detail로 판정한다.
        {"ok": False, "error": "", "detail": "dns lookup failed"},
        {"ok": False, "error": None, "detail": "타임아웃"},
        {"ok": False, "detail": "econnreset"},
    ]
    assert retryable(records) == 3


def test_원인_판정_순서가_timeout_network_selector_순이다():
    # 여러 키워드가 섞이면 앞선 원인이 이긴다. selector 키워드가 있어도
    # timeout/network가 함께 있으면 재시도 대상으로 센다.
    records = [
        {"ok": False, "error": "selector wait timeout"},
        {"ok": False, "error": "network error: element not found"},
        {"ok": False, "error": "no such element"},
    ]
    assert retryable(records) == 2


def test_비정상_입력은_예외_없이_0을_반환한다():
    assert retryable(None) == 0
    assert retryable([]) == 0
    assert retryable(42) == 0  # 순회 불가 입력
    assert retryable("timeout") == 0  # 문자열은 문자 단위 비딕트로 걸러진다
    assert retryable({"error": "timeout"}) == 0  # dict는 키만 순회된다
    assert retryable([None, "x", 7, ["timeout"], ("network",)]) == 0


def test_비문자열_error는_other로_빠지고_중복은_각각_센다():
    records = [
        {"ok": False, "error": 123},
        {"ok": False, "error": ["timeout"]},
        {"ok": False, "error": "   "},
        {"ok": False, "error": "timeout"},
        {"ok": False, "error": "timeout"},
        {"ok": False, "error": "timeout"},
    ]
    result = retryable(records)
    assert result == 3
    assert isinstance(result, int)


def test_제너레이터_입력도_한_번_순회해_센다():
    records = ({"ok": False, "error": e} for e in ("timeout", "selector", "dns"))
    assert retryable(records) == 2
