"""agent_aggregate 추가 경계 테스트 (relay1841 T2) — 네트워크 없음."""
import json
import sys

import agent_aggregate as agg


def test_run_success_captures_stdout():
    res = agg.run([sys.executable, "-c", "print('hello-1841')"])
    assert res["rc"] == 0
    assert "hello-1841" in res["out"]
    assert res["ms"] >= 0


def test_run_failure_keeps_rc_and_stderr():
    res = agg.run([sys.executable, "-c",
                   "import sys; sys.stderr.write('boom-1841'); sys.exit(3)"])
    assert res["rc"] == 3
    assert "boom-1841" in res["out"]


def test_run_missing_binary_returns_127():
    res = agg.run(["definitely-not-a-real-binary-1841"])
    assert res["rc"] == 127
    assert res["out"]


def test_run_output_is_tail_capped():
    res = agg.run([sys.executable, "-c", "print('x' * 9000)"])
    assert res["rc"] == 0
    assert len(res["out"]) <= 4000


def test_ruff_cmd_shape():
    cmd = agg.ruff_cmd()
    assert isinstance(cmd, list)
    assert all(isinstance(part, str) and part for part in cmd)


def test_module_constants_are_sane():
    assert agg.BRANCH_PREFIX == "agent/auto-"
    assert agg.LABEL
    assert "home" in agg.GOVERNED_SURFACES
    assert len(agg.GOVERNED_SURFACES) == len(set(agg.GOVERNED_SURFACES))


def test_load_scalar_and_null_json(tmp_path):
    for raw, expected in (("42", 42), ('"text"', "text"), ("null", None),
                          ("[1, 2]", [1, 2]), ("true", True)):
        p = tmp_path / "v.json"
        p.write_text(raw, encoding="utf-8")
        assert agg.load(p, "fallback") == expected


def test_load_directory_returns_default(tmp_path):
    assert agg.load(tmp_path, {"d": 1}) == {"d": 1}


def test_find_returns_sorted_first_and_find_in_isolates(tmp_path, monkeypatch):
    monkeypatch.setattr(agg, "ART", tmp_path)
    for job in ("b-job", "a-job"):
        d = tmp_path / job
        d.mkdir()
        (d / "r.json").write_text(json.dumps({"job": job}), encoding="utf-8")
    assert agg.find("r.json") == tmp_path / "a-job" / "r.json"
    assert agg.find_in("b-job", "r.json") == tmp_path / "b-job" / "r.json"
    assert agg.find_in("a-job", "other.json") is None


def test_capped_lines_exact_cap_and_zero_cap():
    assert agg.capped_lines(["a", "b"], cap=2) == ["- a", "- b"]
    assert agg.capped_lines(["a"], cap=0) == ["- … 외 1건 생략"]


def test_classify_failure_case_and_whitespace():
    assert agg.classify_failure("  TIMEOUT after 30s ") == "timeout"
    assert agg.classify_failure("   ") == "other"
    assert agg.classify_failure(123) == "other"
