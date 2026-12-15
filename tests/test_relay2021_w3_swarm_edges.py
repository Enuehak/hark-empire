"""Relay 2021 w3: swarm.shard_ruff 경계 테스트 (실제 ruff 실행 없음)."""

from types import SimpleNamespace

import swarm


def _setup(tmp_path, monkeypatch, results):
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    (root / "tests").mkdir()
    monkeypatch.setattr(swarm, "ROOT", root)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    calls = []
    pending = iter(results)

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        value = next(pending)
        if isinstance(value, BaseException):
            raise value
        return value

    monkeypatch.setattr(swarm.subprocess, "run", fake_run)
    return root, calls


def _result(returncode, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def test_shard_ruff_clean_run_uses_three_exact_commands(tmp_path, monkeypatch):
    root, calls = _setup(tmp_path, monkeypatch, [
        _result(0, "All checks passed!\n"),
        _result(0, "All checks passed!\n"),
        _result(0, ""),
    ])

    rec = swarm.shard_ruff("ruff-clean")

    base = [swarm.sys.executable, "-m", "ruff", "check", "--isolated"]
    assert [cmd for cmd, _kwargs in calls] == [
        base + ["--select", "E9,F63,F7,F82", "--output-format", "concise", "scripts", "tests"],
        base + ["--output-format", "concise", "scripts", "tests"],
        base + ["--statistics", "scripts", "tests"],
    ]
    assert all(kwargs == {"cwd": str(root), "check": False, "capture_output": True,
                          "text": True, "timeout": 300} for _cmd, kwargs in calls)
    assert rec["ok"] is True and rec["findings"] == []
    assert rec["metrics"] == {"hard_errors": 0, "syntax_errors": 0,
                              "style_advisories": 0, "top_rules": ""}


def test_shard_ruff_filters_summary_lines_and_caps_hard_detail_at_six(tmp_path, monkeypatch):
    hard_lines = [f"scripts/f{i}.py:{i}: F821 name{i}" for i in range(8)]
    hard_out = "\n".join(["", "Found 8 errors.", "help: fix it", "All checks passed"] + hard_lines)
    _setup(tmp_path, monkeypatch, [
        _result(1, hard_out, "\nscripts/stderr.py:1: E999 broken\n"),
        _result(1, "Found 1 error.\n"),
        _result(0, "8 F821\n1 E999\n"),  # --statistics 는 rc=0 일 때만 top_rules 채움
    ])

    rec = swarm.shard_ruff("ruff-hard")

    assert rec["ok"] is True  # rc=1 은 측정 완료
    assert rec["metrics"]["hard_errors"] == 9  # stdout 8 + stderr 1
    assert rec["metrics"]["style_advisories"] == 1
    assert rec["metrics"]["top_rules"] == "8 F821 1 E999"
    assert len(rec["findings"]) == 1
    assert rec["findings"][0]["item"] == "ruff 하드오류 9건"
    assert hard_lines[5] in rec["findings"][0]["detail"]
    assert hard_lines[6] not in rec["findings"][0]["detail"]


def test_shard_ruff_abnormal_hard_and_stat_rc_means_unmeasured(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, [
        _result(2, "ruff crashed\n"),
        _result(2, "Found 12 errors.\n"),
        _result(2, "12 F401\n"),
    ])

    rec = swarm.shard_ruff("ruff-crash")

    assert rec["ok"] is False
    assert rec["metrics"] == {"hard_errors": 1, "syntax_errors": 0,
                              "style_advisories": 12, "top_rules": "-"}
    assert rec["findings"][0]["severity"] == "error"
    assert "ruff crashed" in rec["findings"][0]["detail"]


def test_shard_ruff_run_exception_is_a_hard_line_but_stat_can_measure(tmp_path, monkeypatch):
    tokens = " ".join(f"{i} R{i}" for i in range(10))  # 20 tokens
    _setup(tmp_path, monkeypatch, [
        TimeoutError("too slow"),
        _result(0, "All checks passed!\n"),
        _result(0, tokens),
    ])

    rec = swarm.shard_ruff("ruff-timeout")

    assert rec["ok"] is True
    assert rec["metrics"]["hard_errors"] == 1
    assert rec["findings"][0]["detail"] == "TimeoutError: too slow"
    assert rec["metrics"]["top_rules"] == " ".join(tokens.split()[:12])


def test_shard_ruff_syntax_scan_is_recursive_capped_and_ignores_non_python(tmp_path, monkeypatch):
    root, _calls = _setup(tmp_path, monkeypatch, [
        _result(0, "All checks passed!\n"),
        _result(0, "All checks passed!\n"),
        _result(0, ""),
    ])
    for i in range(4):
        (root / "scripts" / f"bad{i}.py").write_text("def broken(:\n")
    nested = root / "tests" / "nested"
    nested.mkdir()
    for i in range(3):
        (nested / f"bad{i}.py").write_text("class Broken(:\n")
    (root / "scripts" / "note.txt").write_text("def broken(:\n")
    (root / "tests" / "good.py").write_text("value = 1\n")

    rec = swarm.shard_ruff("ruff-syntax")

    assert rec["ok"] is True
    assert rec["metrics"]["syntax_errors"] == 7
    assert len(rec["findings"]) == 1
    detail = rec["findings"][0]["detail"]
    assert "scripts/bad0.py:1:" in detail
    assert "tests/nested/bad1.py:1:" in detail
    assert "tests/nested/bad2.py" not in detail  # 상세는 처음 6건만
