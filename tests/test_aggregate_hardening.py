"""agent_aggregate 재검증 게이트·리포트 탐색 견고화 테스트.

고정하는 계약:
  - 경로 이탈(`scripts/../../x`)·워크플로·빈 내용·크기 초과·비밀값은 실행 전에 거부된다.
  - 재검증은 전체 테스트 모음(단위 테스트 안에서는 자기 자신을 다시 돌리지 않도록 좁힘)을 돌린다.
  - 반려 이유는 `reason`/`failed_checks` 에 남는다 — 조용한 "검증 실패"는 재현할 수 없다.
  - 아티팩트 리포트가 깨져 있어도 aggregate 잡은 죽지 않는다.
"""
import json

import agent_aggregate as agg
import pytest


# ---------------------------------------------------------------- helpers
def no_ruff():
    """lint 명령 없이 게이트만 관찰한다."""
    return []


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """tmp 저장소 뿌리 — 실제 체크아웃을 건드리지 않는다."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "tests").mkdir()
    monkeypatch.setattr(agg, "ROOT", tmp_path)
    monkeypatch.setattr(agg, "OUT", tmp_path / "out")
    return tmp_path


@pytest.fixture
def quiet_checks(monkeypatch):
    """실제 ruff/명령 실행 없이 게이트의 명령 구성을 관찰한다."""
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        return {"cmd": " ".join(cmd), "rc": 0, "out": "", "ms": 1}

    monkeypatch.setattr(agg, "run", fake_run)
    monkeypatch.setattr(agg, "ruff_cmd", no_ruff)
    return calls


# ---------------------------------------------------------------- 리포트 탐색
def test_load_report_returns_empty_dict_for_a_non_object_report(tmp_path, monkeypatch):
    art = tmp_path / "artifacts" / "code-agent"
    art.mkdir(parents=True)
    (art / "patch.json").write_text(json.dumps(["not", "an", "object"]))
    monkeypatch.setattr(agg, "ART", tmp_path / "artifacts")

    assert agg.load_report("code-agent", "patch.json") == {}


def test_load_report_returns_empty_dict_when_the_artifact_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(agg, "ART", tmp_path / "artifacts")

    assert agg.load_report("없는아티팩트", "patch.json") == {}


def test_find_and_find_in_tolerate_a_missing_artifacts_root(tmp_path, monkeypatch):
    monkeypatch.setattr(agg, "ART", tmp_path / "missing")

    assert agg.find("patch.json") is None
    assert agg.find_in("code-agent", "patch.json") is None


def test_as_dict_rejects_every_non_mapping_value():
    assert agg.as_dict({"a": 1}) == {"a": 1}
    assert agg.as_dict([1, 2]) == {}
    assert agg.as_dict("text") == {}
    assert agg.as_dict(None) == {}


# ---------------------------------------------------------------- validate_patch: 거부
@pytest.mark.parametrize("path", [
    "scripts/../escape.py",
    "scripts/../../escape.py",
    "scripts/../../.github/workflows/deploy.yml",
    "tests/../scripts/x.py",
    "/etc/passwd",
    "C:\\Windows\\x.py",
    "scripts\\x.py",
])
def test_validate_patch_rejects_paths_that_try_to_leave_the_repo(repo, path):
    result = agg.validate_patch({"files": [{"path": path, "content": "x = 1\n"}]})

    assert result["ok"] is False
    assert "unusable path" in result["reason"]
    assert list(repo.rglob("escape.py")) == []


def test_validate_patch_rejects_a_workflow_file_before_anything_runs(repo, quiet_checks):
    result = agg.validate_patch({"files": [{"path": ".github/workflows/x.yml",
                                            "content": "on: push\n"}]})

    assert result["ok"] is False and "off limits" in result["reason"]
    assert quiet_checks == []            # 실행 전에 끝났다
    assert not (repo / ".github").exists()


def test_validate_patch_rejects_an_empty_or_oversized_or_secret_file(repo, quiet_checks):
    empty = agg.validate_patch({"files": [{"path": "scripts/a.py", "content": "  \n"}]})
    oversized = agg.validate_patch({"files": [{"path": "scripts/b.py", "content": "x" * 80_001}]})
    secret = agg.validate_patch({"files": [{"path": "scripts/c.py",
                                            "content": 'password = "supersecretvalue123"\n'}]})

    assert empty["ok"] is False and "empty content" in empty["reason"]
    assert oversized["ok"] is False and "80KB" in oversized["reason"]
    assert secret["ok"] is False and "secret" in secret["reason"]
    assert quiet_checks == []


def test_validate_patch_rejects_a_non_list_file_payload(repo, quiet_checks):
    assert agg.validate_patch({"files": {"path": "scripts/a.py"}})["ok"] is False
    assert agg.validate_patch({})["ok"] is False
    assert quiet_checks == []


# ---------------------------------------------------------------- validate_patch: 통과/검사
def test_validate_patch_writes_verifies_and_restores_the_worktree(repo, quiet_checks,
                                                                  monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    result = agg.validate_patch({"files": [{"path": "./scripts/new_mod.py",
                                            "content": "VALUE = 1\n"}]})

    assert result["ok"] is True
    assert result["files"] == ["scripts/new_mod.py"]
    assert result["cleanup"]["restored"] == ["scripts/new_mod.py"]
    assert (repo / "scripts" / "new_mod.py").exists() is False   # 되돌렸다
    assert {r["name"] for r in result["results"]} >= {"syntax", "pytest"}


def test_validate_patch_runs_the_whole_suite_outside_a_unit_test(repo, quiet_checks,
                                                                 monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    agg.validate_patch({"files": [{"path": "scripts/a.py", "content": "x = 1\n"}]})

    suite = [cmd for cmd in quiet_checks if "pytest" in cmd]
    assert suite, "pytest 를 한 번도 돌리지 않았다"
    assert "tests" in suite[0] and "--ignore=tests/test_e2e.py" in suite[0]


def test_suite_command_does_not_recurse_inside_a_unit_test(monkeypatch):
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/test_x.py::test_y (call)")

    assert "tests/test_model_rate_limit.py" in agg.suite_command()
    assert "--ignore=tests/test_e2e.py" not in agg.suite_command()


def test_validate_patch_names_the_check_that_failed(repo, monkeypatch):
    def failing_run(cmd, **_kwargs):
        return {"cmd": " ".join(cmd), "rc": 1 if "pytest" in cmd else 0,
                "out": "1 failed, 175 passed", "ms": 5}

    monkeypatch.setattr(agg, "run", failing_run)
    monkeypatch.setattr(agg, "ruff_cmd", no_ruff)

    result = agg.validate_patch({"files": [{"path": "scripts/a.py", "content": "x = 1\n"}]})

    assert result["ok"] is False
    assert result["failed_checks"] == ["pytest"]
    assert "pytest" in result["reason"] and "rc=1" in result["reason"]


def test_validate_patch_leaves_no_empty_directories_behind(repo, quiet_checks):
    result = agg.validate_patch({"files": [{"path": "scripts/newpkg/deep/mod.py",
                                            "content": "V = 1\n"}]})

    assert result["ok"] is True
    assert (repo / "scripts" / "newpkg").exists() is False


def test_validate_patch_runs_changed_test_files_separately(repo, quiet_checks):
    result = agg.validate_patch({"files": [{"path": "tests/test_added.py",
                                            "content": "def test_ok():\n    assert True\n"}]})

    assert "patch_tests" in {r["name"] for r in result["results"]}
    assert any("tests/test_added.py" in cmd for cmd in quiet_checks if "pytest" in cmd)


# ---------------------------------------------------------------- 발행 직전 한 번 더
def test_safe_files_drops_entries_outside_the_allowed_area():
    safe = agg.safe_files({"files": [
        {"path": "scripts/keep.py", "content": "x = 1\n"},
        {"path": "scripts/../escape.py", "content": "x = 1\n"},
        {"path": ".github/workflows/x.yml", "content": "on: push\n"},
        {"path": "README.md", "content": "ok\n"},
        {"path": "scripts/empty.py", "content": ""},
        {"path": 7, "content": "x"},
    ]})

    assert [f["path"] for f in safe] == ["scripts/keep.py", "README.md"]


def test_safe_files_handles_a_non_dict_patch():
    assert agg.safe_files(["scripts/a.py"]) == []
    assert agg.safe_files({}) == []


def test_open_pr_refuses_a_patch_without_a_publishable_file(repo, monkeypatch):
    monkeypatch.setattr(agg, "run", lambda *_a, **_k: pytest.fail("git 을 부르면 안 된다"))

    assert agg.open_pr({"files": [{"path": "scripts/../../x.py", "content": "x = 1\n"}]},
                       [])["ok"] is False


# ---------------------------------------------------------------- main 이 죽지 않는가
def test_main_survives_broken_artifacts(tmp_path, monkeypatch, capsys):
    artifacts = tmp_path / "artifacts"
    code = artifacts / "code-agent"
    code.mkdir(parents=True)
    (code / "patch.json").write_text(json.dumps([]))                 # 객체가 아니다
    (code / "code-report.json").write_text(json.dumps({"static": "broken"}))
    monkeypatch.setattr(agg, "ART", artifacts)
    monkeypatch.setattr(agg, "OUT", tmp_path / "out")
    monkeypatch.setenv("PUBLISH", "true")
    monkeypatch.setenv("AUDIT_PANEL", "0")
    monkeypatch.setenv("EXT_MCP_TOKEN", "")

    agg.main()

    report = json.loads((tmp_path / "out" / "final-report.json").read_text())
    assert report["publish"]["ok"] is False
    assert "no validated patch" in report["publish"]["skipped"]
    assert report["code"]["static_findings"] == []


def test_main_reports_the_revalidation_reason(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    code = artifacts / "code-agent"
    code.mkdir(parents=True)
    (code / "patch.json").write_text(json.dumps(
        {"files": [{"path": "scripts/../../escape.py", "content": "x = 1\n"}]}))
    monkeypatch.setattr(agg, "ART", artifacts)
    monkeypatch.setattr(agg, "OUT", tmp_path / "out")
    monkeypatch.setenv("PUBLISH", "true")
    monkeypatch.setenv("AUDIT_PANEL", "0")
    monkeypatch.setenv("EXT_MCP_TOKEN", "")
    monkeypatch.setattr(agg, "run", lambda *_a, **_k: pytest.fail("검증 전에 git 을 부르면 안 된다"))

    agg.main()

    report = json.loads((tmp_path / "out" / "final-report.json").read_text())
    assert report["publish"]["ok"] is False
    assert "unusable path" in report["publish"]["error"]
