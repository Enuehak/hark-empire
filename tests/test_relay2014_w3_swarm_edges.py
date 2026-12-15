"""T2 · swarm 경계 테스트 (2014 w3).

네트워크·브라우저 없이 intel_items/classify_failure/failure_text/
severity_of/record_name/record_metrics/count_shards_by_kind 의
기존 테스트와 겹치지 않는 경계값만 고정한다.
"""
from __future__ import annotations

import swarm


def test_intel_items_bool_float_counts_zero_but_negative_int_kept():
    rows = swarm.intel_items({"items": [
        {"full_name": "a/b", "html_url": "", "stargazers_count": True,
         "forks_count": 3.0, "topics": ("ai",), "extra": {"k": 1}},
        {"full_name": " ", "html_url": "u", "stargazers_count": -2,
         "forks_count": False, "topics": ["ai", 7, None, ""],
         "license": [], "description": "설명", "pushed_at": 20261215},
    ]})
    # html_url 빈 문자열·full_name 공백은 형식상 통과하고, bool·float 개수는 0.
    assert rows[0]["stargazers_count"] == 0
    assert rows[0]["forks_count"] == 0
    assert rows[0]["topics"] == []  # tuple 은 list 가 아니다
    assert rows[0]["extra"] == {"k": 1}  # 모르는 키는 그대로 보존
    # 음수 int 는 검증 없이 그대로, topics 는 문자열(빈 문자열 포함)만 남는다.
    assert rows[1]["stargazers_count"] == -2
    assert rows[1]["forks_count"] == 0
    assert rows[1]["topics"] == ["ai", ""]
    assert rows[1]["license"] is None
    assert rows[1]["pushed_at"] == ""


def test_classify_failure_non_dict_record_is_other():
    for bad in (None, [], "timeout", 504, True):
        assert swarm.classify_failure(bad) == "other"
    # findings 가 dict·문자열이면 원소가 dict 가 아니라 힌트로 읽히지 않는다.
    assert swarm.classify_failure(
        {"findings": {"item": "selector"}}) == "other"
    assert swarm.classify_failure({"findings": "selector"}) == "other"


def test_failure_text_numeric_note_and_false_metric():
    # note=0 은 or 로 빈 값이 되고, note=123 은 문자열로 남는다.
    assert swarm.failure_text({"note": 0}) == ""
    assert swarm.failure_text({"note": 123}) == "123"
    # metrics 값 False 는 None 이 아니므로 "false" 로 남고, 순서는 error→reason→status.
    rec = {"note": "X", "metrics": {"status": False, "error": "E1",
                                    "reason": None, "ignored": "timeout"}}
    assert swarm.failure_text(rec) == "x e1 false"


def test_severity_of_custom_default_and_whitespace_kept_verbatim():
    assert swarm.severity_of({}, default="info") == "info"
    assert swarm.severity_of({"severity": ""}, default="info") == "info"
    assert swarm.severity_of(None, default="info") == "info"
    # 공백 낀 심각도는 다듬지 않으므로 "error" 와 같지 않다.
    assert swarm.severity_of({"severity": " error "}) == " error "
    assert swarm.severity_of({"severity": " "}) == " "
    # record_name 은 탭·줄바꿈만 있어도 '?', 내부 공백은 유지한다.
    assert swarm.record_name({"shard": "\t\n"}) == "?"
    assert swarm.record_name({"shard": " a b "}) == "a b"
    # record_metrics 는 dict 면 같은 객체를 돌려준다(복사 아님).
    metrics = {"up": 1}
    assert swarm.record_metrics({"metrics": metrics}) is metrics


def test_count_shards_by_kind_case_sensitive_and_insertion_order():
    shards = [{"kind": "UI"}, {"kind": "ui"}, {"kind": "UI"},
              {"kind": " ui "}, {"kind": "unknown"}, {}]
    counts = swarm.count_shards_by_kind(shards)
    # 대소문자는 구분하고, 실제 kind="unknown" 과 폴백 unknown 이 합쳐진다.
    assert counts == {"UI": 2, "ui": 2, "unknown": 2}
    assert list(counts) == ["UI", "ui", "unknown"]
