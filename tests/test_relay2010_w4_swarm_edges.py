"""릴레이 2010 w4 · T2 swarm 경계 테스트.

네트워크·브라우저 실행 없이 intel_items 의 숫자/컨테이너 정규화,
new_context 의 뷰포트 옵션, page_visit_findings 의 임계값 경계만 고정한다.
"""
from __future__ import annotations

import pytest

import swarm


def test_intel_items_bool_and_float_counts_become_zero_but_negative_int_kept():
    rows = swarm.intel_items({"items": [
        {"full_name": "a/b", "html_url": "u", "stargazers_count": True,
         "forks_count": 3.0},
        {"full_name": "c/d", "html_url": "u", "stargazers_count": -7,
         "forks_count": False},
    ]})
    # bool 은 int 의 서브클래스지만 개수로 세지 않고, float 도 0으로 떨어진다.
    assert (rows[0]["stargazers_count"], rows[0]["forks_count"]) == (0, 0)
    # 음수 int 는 검증 대상이 아니라 그대로 보존된다.
    assert (rows[1]["stargazers_count"], rows[1]["forks_count"]) == (-7, 0)


def test_intel_items_topics_tuple_rejected_and_mixed_list_filtered():
    rows = swarm.intel_items({"items": [
        {"full_name": "a/b", "html_url": "", "topics": ("ai", "ui")},
        {"full_name": " ", "html_url": "u",
         "topics": ["ai", 3, None, "", "ui"], "license": ["MIT"],
         "description": 42, "pushed_at": 20261215, "extra": {"keep": 1}},
    ]})
    # html_url 빈 문자열·full_name 공백은 truthy/문자열 검사만 통과해 남는다.
    assert [r["full_name"] for r in rows] == ["a/b", " "]
    assert rows[0]["topics"] == []  # tuple 은 list 가 아니라 버려진다
    assert rows[1]["topics"] == ["ai", "", "ui"]  # 빈 문자열 주제도 유지
    assert rows[1]["license"] is None
    assert rows[1]["description"] == ""
    assert rows[1]["pushed_at"] == ""
    assert rows[1]["extra"] == {"keep": 1}  # 모르는 키는 그대로 보존


def test_intel_items_does_not_mutate_source_rows():
    source = {"full_name": "a/b", "html_url": "u", "stargazers_count": "9",
              "topics": ["ai", 3]}
    rows = swarm.intel_items({"items": [source]})
    assert rows[0] is not source
    assert rows[0]["stargazers_count"] == 0
    assert rows[0]["topics"] == ["ai"]
    assert source == {"full_name": "a/b", "html_url": "u",
                      "stargazers_count": "9", "topics": ["ai", 3]}


class _FakeBrowser:
    def __init__(self):
        self.kwargs = None

    def new_context(self, **kwargs):
        self.kwargs = kwargs
        return "context"


def test_new_context_desktop_and_mobile_option_sets_are_exact():
    browser = _FakeBrowser()
    assert swarm.new_context(browser, "desktop") == "context"
    assert browser.kwargs == {
        "viewport": {"width": 1440, "height": 900},
        "locale": "ko-KR", "ignore_https_errors": True,
    }
    assert swarm.new_context(browser, "mobile") == "context"
    assert browser.kwargs == {
        "viewport": {"width": 390, "height": 844},
        "locale": "ko-KR", "ignore_https_errors": True,
        "is_mobile": True, "has_touch": True, "device_scale_factor": 2,
        "user_agent": swarm.MOBILE_UA,
    }
    with pytest.raises(KeyError):
        swarm.new_context(browser, "tablet")


def test_page_visit_findings_at_budget_and_399_only_console_warns():
    info = {"status": 399, "path": "/", "marker": "Jake",
            "marker_found": None, "load_ms": swarm.TOTAL_BUDGET_MS,
            "console_errors": ["e1", "e2", "e3", "e4", "e5"]}
    out = swarm.page_visit_findings("home", info, "desktop")
    # 399·예산과 같은 로드·marker_found=None 은 finding 을 만들지 않는다.
    assert len(out) == 1
    assert out[0]["severity"] == "warn"
    assert out[0]["item"] == "home 콘솔 오류 5건"
    # 상세에는 앞 3건만 들어가고 나머지는 잘린다.
    assert out[0]["detail"] == "e1; e2; e3"


def test_page_visit_findings_400_over_budget_missing_marker_order():
    info = {"status": 400, "path": "/x", "marker": "Jake",
            "marker_found": False, "load_ms": swarm.TOTAL_BUDGET_MS + 1,
            "console_errors": []}
    out = swarm.page_visit_findings("home", info, "mobile")
    assert [(f["area"], f["severity"]) for f in out] == [
        ("ui", "error"), ("ui", "warn"), ("perf", "warn"),
    ]
    assert out[0]["detail"] == "/x -> 400"
    assert out[2]["item"] == f"home 로드 {swarm.TOTAL_BUDGET_MS + 1}ms"
