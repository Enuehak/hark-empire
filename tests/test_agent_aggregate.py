"""agent_aggregate 순수 로직 테스트 (네트워크 없음)."""
import json
import sys

import agent_aggregate as agg


def test_load_missing_returns_default(tmp_path):
    assert agg.load(tmp_path / "없음.json", default={"x": 1}) == {"x": 1}
    assert agg.load(tmp_path / "없음.json") is None


def test_load_bad_json_returns_default(tmp_path):
    p = tmp_path / "bad.json"; p.write_text("{깨짐")
    assert agg.load(p, default=[]) == []


def test_load_ok(tmp_path):
    p = tmp_path / "ok.json"; p.write_text(json.dumps({"a": [1, 2]}))
    assert agg.load(p) == {"a": [1, 2]}


def test_find_and_find_in(tmp_path, monkeypatch):
    monkeypatch.setattr(agg, "ART", tmp_path)
    deep = tmp_path / "art1" / "sub"; deep.mkdir(parents=True)
    (deep / "report.json").write_text("{}")
    assert agg.find("report.json") == deep / "report.json"
    assert agg.find_in("art1", "report.json") == deep / "report.json"
    assert agg.find_in("없는아티팩트", "report.json") is None
    assert agg.find("없는파일.json") is None


def test_validate_patch_rejects_workflows():
    r = agg.validate_patch({"files": [{"path": ".github/workflows/x.yml", "content": "x"}]})
    assert r["ok"] is False and "off limits" in r["reason"]


def test_validate_patch_rejects_outside_area():
    r = agg.validate_patch({"files": [{"path": "secrets.txt", "content": "x"}]})
    assert r["ok"] is False and "outside" in r["reason"]


def test_validate_patch_empty_files_runs_gates():
    r = agg.validate_patch({"files": []})
    assert r["files"] == []
    assert {x["name"] for x in r["results"]} >= {"syntax", "pytest"}


def test_run_captures_rc_and_output():
    r = agg.run([sys.executable, "-c", "print('hi')"])
    assert r["rc"] == 0 and "hi" in r["out"] and r["ms"] >= 0


def test_run_missing_command_rc127():
    r = agg.run(["/없는/명령-xyz"])
    assert r["rc"] == 127


def test_syntax_check_scripts_ok():
    r = agg.syntax_check("scripts", "tests")
    assert r["rc"] == 0
