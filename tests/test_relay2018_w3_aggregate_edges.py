"""agent_aggregate 경계 테스트 (릴레이 2018 w3, T2).

failure_cause 계열을 제외한 다른 순수·파일 함수의 경계만 검증한다:
capped_lines 의 문자열/딕트/빈 값 입력, finding_severity_tally 의
튜플 findings·비정규 심각도, surface_status_counts 의 비목록 입력,
load 의 falsy JSON 값, syntax_check 의 없는 폴더·비파이썬 파일.
네트워크 접근 없음.
"""

import agent_aggregate as agg


def test_capped_lines_string_dict_and_falsy_inputs():
    # 문자열은 한 항목이 아니라 글자 단위로 순회된다.
    assert agg.capped_lines("ab", cap=1) == ["- a", "- … 외 1건 생략"]
    # 딕트는 값 없이 키 순서대로 불릿이 된다.
    assert agg.capped_lines({"x": 1, "y": 2}) == ["- x", "- y"]
    # falsy 입력은 빈 목록으로 접힌다 (0/"" 도 예외 없이).
    assert agg.capped_lines(0) == []
    assert agg.capped_lines("") == []
    # cap 이 항목 수보다 커도 생략 안내는 붙지 않는다.
    assert agg.capped_lines(["only"], cap=100) == ["- only"]


def test_finding_severity_tally_tuple_findings_and_odd_severities():
    # findings 가 튜플이면 list 가 아니므로 통째로 건너뛴다.
    assert agg.finding_severity_tally(
        [{"findings": ({"severity": "error"},)}]
    ) == {"error": 0, "warn": 0, "info": 0, "total": 0}
    # 대문자·공백·리스트·bool 심각도는 정규화 없이 전부 warn 으로 접힌다.
    records = [{"findings": [
        {"severity": "ERROR"},
        {"severity": " error "},
        {"severity": ["error"]},
        {"severity": True},
        {"severity": "info"},
    ]}]
    assert agg.finding_severity_tally(records) == {
        "error": 0, "warn": 4, "info": 1, "total": 5,
    }
    # 제너레이터 records 도 한 번 순회해 집계한다.
    rows = ({"findings": [{"severity": s}]} for s in ("error", "error", "info"))
    assert agg.finding_severity_tally(rows)["total"] == 3


def test_surface_status_counts_non_list_record_containers():
    zero = {"ok": 0, "down": 0, "unknown": 0, "total": 0}
    # 문자열 records 는 글자(비딕트) 순회라 전부 버려진다.
    assert agg.surface_status_counts("ok") == zero
    # 딕트 records 는 키(문자열) 순회라 행으로 세지 않는다.
    assert agg.surface_status_counts({"ok": True}) == zero
    # 튜플 records 는 목록과 같이 집계된다.
    assert agg.surface_status_counts(({"ok": True}, {"ok": False})) == {
        "ok": 1, "down": 1, "unknown": 0, "total": 2,
    }


def test_load_falsy_json_values_are_not_replaced_by_default(tmp_path):
    path = tmp_path / "value.json"
    # 유효한 falsy JSON 은 기본값으로 바뀌지 않고 그대로 돌아온다.
    for text, expected in (("null", None), ("false", False), ("0", 0), ('""', "")):
        path.write_text(text, encoding="utf-8")
        assert agg.load(path, default="fallback") == expected
        assert type(agg.load(path, default="fallback")) is type(expected)
    # 빈 파일은 파싱 실패라 기본값으로 떨어진다.
    path.write_text("", encoding="utf-8")
    assert agg.load(path, default="fallback") == "fallback"
    # falsy path 도 기본값을 돌려준다.
    assert agg.load("", default="fallback") == "fallback"
    assert agg.load(None, default="fallback") == "fallback"


def test_syntax_check_missing_dir_and_non_python_files(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "notes.txt").write_text("def broken(:\n", encoding="utf-8")
    (pkg / "ok.py").write_text("VALUE = 1\n", encoding="utf-8")
    # 없는 폴더와 비파이썬 파일은 오류로 세지 않는다.
    result = agg.syntax_check("pkg", "missing-dir", root=tmp_path)
    assert result == {"cmd": "syntax", "rc": 0, "out": "all modules parse", "ms": 0}
    # 인자가 하나도 없으면 검사 대상이 없어 통과로 본다.
    assert agg.syntax_check(root=tmp_path)["rc"] == 0
