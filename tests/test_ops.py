"""T7: scripts/ops.py 순수 로직 테스트 — TLS 만료 D-14 경고, pip-audit/npm audit 파싱(오탐·미탐 고정), main 종료 코드."""
import datetime
import json
import os
import tempfile

import pytest

os.environ.setdefault("OUT_DIR", tempfile.mkdtemp())

import ops  # noqa: E402


# ───────────────── tls_status ─────────────────
@pytest.mark.parametrize("days, expected", [
    (365, "ok"), (15, "ok"), (14, "warn"), (14.0, "warn"), (13, "warn"), (1, "warn"), (0, "warn"),
    (-1, "expired"), (-400, "expired"),
    (None, "unknown"), ("14", "unknown"), (True, "unknown"), (float("nan"), "ok"),
])
def test_tls_status_boundaries(days, expected):
    # NaN 은 비교가 모두 False 라 'ok' 로 떨어진다 — 현재 동작을 고정한다(실제 입력은 정수 일수).
    assert ops.tls_status(days) == expected


def test_tls_status_custom_threshold():
    assert ops.tls_status(30, warn_days=30) == "warn"
    assert ops.tls_status(31, warn_days=30) == "ok"


def test_tls_warn_days_default_is_14():
    assert ops.TLS_WARN_DAYS == 14


# ───────────────── tls_days_left ─────────────────
NOW = datetime.datetime(2026, 12, 15, 12, 0, 0)


def test_tls_days_left_floors_partial_days():
    assert ops.tls_days_left(NOW + datetime.timedelta(days=14, hours=23), now=NOW) == 14
    assert ops.tls_days_left(NOW + datetime.timedelta(days=15), now=NOW) == 15
    assert ops.tls_days_left(NOW + datetime.timedelta(hours=5), now=NOW) == 0


def test_tls_days_left_expired_is_negative():
    assert ops.tls_days_left(NOW - datetime.timedelta(hours=1), now=NOW) == -1
    assert ops.tls_status(ops.tls_days_left(NOW - datetime.timedelta(hours=1), now=NOW)) == "expired"


def test_tls_days_left_without_now_uses_the_clock():
    soon = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(days=10, hours=1)
    assert ops.tls_days_left(soon) == 10


# ───────────────── tls_line ─────────────────
def test_tls_line_variants():
    assert ops.tls_line({"tls_days_left": 90, "tls_status": "ok"}) == "- TLS: 90 days left"
    assert ops.tls_line({"tls_days_left": 90}) == "- TLS: 90 days left"  # tls_status 가 없어도 스스로 계산
    assert "⚠️" in ops.tls_line({"tls_days_left": 14, "tls_status": "warn"})
    assert "D-14" in ops.tls_line({"tls_days_left": 14})
    assert "🚨" in ops.tls_line({"tls_days_left": -3, "tls_status": "expired"})
    assert ops.tls_line({"tls_error": "timed out"}) == "- TLS: error: timed out"
    assert ops.tls_line({}) == "- TLS: error: unknown"


# ───────────────── parse_pip_audit ─────────────────
PIP = json.dumps({"dependencies": [
    {"name": "a", "version": "1", "vulns": [{"id": "X"}, {"id": "Y"}]},
    {"name": "b", "version": "2", "vulns": []},
    {"name": "c", "version": "3"},
], "fixes": []})


def test_parse_pip_audit_counts_vulns_and_packages():
    assert ops.parse_pip_audit(PIP) == {"vulns": 2, "packages": 3, "parsed": True}


def test_parse_pip_audit_ignores_text_before_json():
    assert ops.parse_pip_audit("Found 2 known vulnerabilities\n" + PIP)["vulns"] == 2


@pytest.mark.parametrize("out", ["", "garbage", "{broken", "[]", "no braces at all", '{"dependencies": null}'])
def test_parse_pip_audit_unparseable_is_flagged_not_zero_clean(out):
    got = ops.parse_pip_audit(out)
    assert got == {"vulns": 0, "packages": 0, "parsed": False}


def test_parse_pip_audit_clean_run_is_parsed_with_zero():
    assert ops.parse_pip_audit('{"dependencies": []}') == {"vulns": 0, "packages": 0, "parsed": True}
    assert ops.parse_pip_audit("{}") == {"vulns": 0, "packages": 0, "parsed": True}


# ───────────────── parse_npm_audit ─────────────────
def npm(meta):
    return json.dumps({"metadata": {"vulnerabilities": meta}})


def test_parse_npm_audit_counts():
    got = ops.parse_npm_audit(npm({"info": 0, "low": 1, "moderate": 2, "high": 3, "critical": 4, "total": 10}))
    assert got["parsed"] is True
    assert got["counts"] == {"info": 0, "low": 1, "moderate": 2, "high": 3, "critical": 4, "total": 10}


def test_parse_npm_audit_drops_non_integer_values():
    got = ops.parse_npm_audit(npm({"high": 2, "low": "3", "info": True, "x": None, "y": 1.5}))
    assert got == {"counts": {"high": 2}, "parsed": True}


@pytest.mark.parametrize("out", ["", "garbage", "{}", '{"metadata": {}}', '{"metadata": null}',
                                 '{"metadata": {"vulnerabilities": []}}', "[]"])
def test_parse_npm_audit_missing_metadata_is_flagged(out):
    assert ops.parse_npm_audit(out) == {"counts": {}, "parsed": False}


# ───────────────── main ─────────────────
@pytest.fixture
def captured(monkeypatch):
    box = {}
    monkeypatch.setattr(ops, "finish", lambda dept, title, md, data: box.update(dept=dept, md=md, data=data))
    return box


def run_main(monkeypatch, targets, check):
    monkeypatch.setattr(ops, "TARGETS", targets)
    monkeypatch.setattr(ops, "http_check", check)
    with pytest.raises(SystemExit) as exc:
        ops.main()
    return exc.value.code


def result(**kw):
    base = {"url": "https://x.test", "codes": ["200"] * 5, "up": 5, "n": 5, "tls_days_left": 90, "tls_status": "ok"}
    base.update(kw)
    return base


def test_main_exit_0_when_up_and_prints_tls_line(monkeypatch, captured):
    assert run_main(monkeypatch, ["https://x.test"], lambda url: result()) == 0
    assert "- TLS: 90 days left" in captured["md"]
    assert captured["dept"] == "ops"


def test_main_warns_on_expiring_certificate_but_stays_green(monkeypatch, captured):
    code = run_main(monkeypatch, ["https://x.test"], lambda url: result(tls_days_left=7, tls_status="warn"))
    assert code == 0
    assert any("⚠️" in line and "D-7" in line for line in captured["md"])


def test_main_exit_1_when_a_target_is_fully_down(monkeypatch, captured):
    code = run_main(monkeypatch, ["https://x.test", "https://y.test"],
                    lambda url: result(up=0, codes=["ERR"] * 5) if "y." in url else result())
    assert code == 1


def test_main_http_target_without_tls_prints_na(monkeypatch, captured):
    assert run_main(monkeypatch, ["http://plain.test"], lambda url: result(up=3)) == 0
    assert "- TLS: n/a" in captured["md"]


def test_main_uses_self_scan_for_repo_targets(monkeypatch, captured):
    monkeypatch.setattr(ops, "repo_scan", lambda t: {"target": t, "pip_audit_vulns": 0})
    assert run_main(monkeypatch, [], lambda url: pytest.fail("not an http target")) == 0
    assert "## Repo scan: self" in captured["md"]


# ───────────────── repo_scan 경로·로그·태그 충돌 (T11) ─────────────────
class FakeSh:
    """ops.sh 대역 — 실행된 명령과 로그 이름을 기록만 한다."""

    def __init__(self, fail_clone=False, pip_out=None, npm_out=None):
        self.calls = []
        self.fail_clone = fail_clone
        self.pip_out = pip_out or '{"dependencies": []}'
        self.npm_out = npm_out or '{"metadata": {"vulnerabilities": {"high": 1}}}'

    def __call__(self, cmd, cwd=None, log=None, timeout=900):
        self.calls.append({"cmd": cmd, "cwd": cwd, "log": log})
        if cmd.startswith("git clone"):
            return (1, 0, "fatal: could not read") if self.fail_clone else (0, 0, "")
        if cmd.startswith("pip-audit"):
            out = self.pip_out(cmd) if callable(self.pip_out) else self.pip_out
            return (0, 0, out)
        if cmd.startswith("npm audit"):
            return (0, 0, self.npm_out)
        if cmd.startswith("docker build"):
            return (0, 1, "")
        return (0, 0, "")


def workspace(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("GITHUB_WORKSPACE", str(ws))
    return ws


def logs_matching(shim, text):
    return [c["log"] for c in shim.calls if c["log"] and text in c["log"]]


def test_target_tag_is_stable_and_separates_same_named_repos():
    one = ops.target_tag("https://github.com/one/app")
    two = ops.target_tag("https://github.com/two/app")
    assert one == ops.target_tag("https://github.com/one/app")
    assert one != two
    assert len(one) == 8 and all(ch in "0123456789abcdef" for ch in one)


def test_two_targets_with_the_same_repo_name_get_different_paths_and_logs(monkeypatch):
    shim = FakeSh()
    monkeypatch.setattr(ops, "sh", shim)
    first = ops.repo_scan("https://github.com/one/app")
    second = ops.repo_scan("https://github.com/two/app")
    assert "error" not in first and "error" not in second
    dests = [c["cmd"].split()[-1] for c in shim.calls if c["cmd"].startswith("git clone")]
    assert len(dests) == 2 and dests[0] != dests[1]
    assert all(d.startswith("/tmp/app-") for d in dests)
    clone_logs = logs_matching(shim, "_clone.log")
    assert len(set(clone_logs)) == 2
    reports = [c["cmd"] for c in shim.calls if c["cmd"].startswith("gitleaks")]
    assert len(reports) == 2 and reports[0] != reports[1]


def test_clone_failure_returns_error_and_skips_the_rest(monkeypatch):
    shim = FakeSh(fail_clone=True)
    monkeypatch.setattr(ops, "sh", shim)
    r = ops.repo_scan("https://github.com/one/private-app")
    assert r == {"target": "https://github.com/one/private-app",
                 "error": "clone failed (private repo needs EMPIRE_PAT secret)"}
    assert not any(c["cmd"].startswith("gitleaks") for c in shim.calls)


def test_self_scan_keeps_plain_names(tmp_path, monkeypatch):
    ws = workspace(tmp_path, monkeypatch)
    shim = FakeSh()
    monkeypatch.setattr(ops, "sh", shim)
    ops.repo_scan("self")
    gitleaks = next(c for c in shim.calls if c["cmd"].startswith("gitleaks"))
    assert gitleaks["log"] == "self_gitleaks.log"
    assert f"--source {ws}" in gitleaks["cmd"]
    assert f"{ops.LOGS}/self_gitleaks.json" in gitleaks["cmd"]


def test_pip_audit_gets_one_log_per_requirements_file(tmp_path, monkeypatch):
    ws = workspace(tmp_path, monkeypatch)
    (ws / "requirements-a.txt").write_text("a==1")
    sub = ws / "sub"
    sub.mkdir()
    (sub / "requirements-b.txt").write_text("b==1")
    shim = FakeSh()
    monkeypatch.setattr(ops, "sh", shim)
    r = ops.repo_scan("self")
    assert sorted(logs_matching(shim, "_pip_audit_")) == ["self_pip_audit_0.log", "self_pip_audit_1.log"]
    assert r["pip_audit_vulns"] == 0
    assert "pip_audit_unparsed" not in r


def test_pip_audit_unparseable_output_is_counted_once_per_file(tmp_path, monkeypatch):
    ws = workspace(tmp_path, monkeypatch)
    (ws / "requirements-a.txt").write_text("a==1")
    sub = ws / "sub"
    sub.mkdir()
    (sub / "requirements-b.txt").write_text("b==1")

    def pip_out(cmd):
        return PIP if "requirements-a" in cmd else "pip-audit crashed: not json"

    shim = FakeSh(pip_out=pip_out)
    monkeypatch.setattr(ops, "sh", shim)
    r = ops.repo_scan("self")
    assert r["pip_audit_vulns"] == 2
    assert r["pip_audit_unparsed"] == 1
    assert len(set(logs_matching(shim, "_pip_audit_"))) == 2


def test_npm_audit_logs_are_separate_and_totals_sum(tmp_path, monkeypatch):
    ws = workspace(tmp_path, monkeypatch)
    for folder in ("web", "admin"):
        (ws / folder).mkdir()
        (ws / folder / "package-lock.json").write_text("{}")
    shim = FakeSh()
    monkeypatch.setattr(ops, "sh", shim)
    r = ops.repo_scan("self")
    assert sorted(logs_matching(shim, "_npm_audit_")) == ["self_npm_audit_0.log", "self_npm_audit_1.log"]
    assert r["npm_audit"] == {"high": 2}


def test_docker_tags_do_not_collide_between_dockerfiles(tmp_path, monkeypatch):
    ws = workspace(tmp_path, monkeypatch)
    (ws / "Dockerfile").write_text("FROM scratch")
    sub = ws / "api"
    sub.mkdir()
    (sub / "Dockerfile").write_text("FROM scratch")
    shim = FakeSh()
    monkeypatch.setattr(ops, "sh", shim)
    r = ops.repo_scan("self")
    tags = [c["cmd"].split("-t ")[1].split()[0] for c in shim.calls
            if c["cmd"].startswith("docker build")]
    assert len(tags) == 2 and len(set(tags)) == 2
    assert all(t.startswith(f"empire-test-{ops.target_tag('self')}-") for t in tags)
    assert [d["ok"] for d in r["docker_build"]] == [True, True]

