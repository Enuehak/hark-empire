"""T7: scripts/ops.py 순수 로직 테스트 — TLS 만료 D-14 경고, pip-audit/npm audit 파싱(오탐·미탐 고정), main 종료 코드."""
import datetime
import json
import os
import tempfile
from types import SimpleNamespace

import pytest

os.environ.setdefault("OUT_DIR", tempfile.mkdtemp())

import ops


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


def test_tls_days_left_accepts_timezone_aware_values():
    aware = datetime.datetime(2026, 12, 30, 12, tzinfo=ops.UTC)
    assert ops.tls_days_left(aware, now=NOW) == 15
    aware_now = NOW.replace(tzinfo=ops.UTC)
    assert ops.tls_days_left(aware, now=aware_now) == 15
    assert ops.tls_days_left(aware) == ops.tls_days_left(aware.replace(tzinfo=None))


def test_tls_days_left_without_now_uses_the_clock():
    soon = datetime.datetime.now(ops.UTC).replace(tzinfo=None) + datetime.timedelta(days=10, hours=1)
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


def test_same_repo_names_get_distinct_paths_logs_and_tags(tmp_path, monkeypatch):
    paths, logs, tags = [], [], []
    monkeypatch.delenv("EMPIRE_PAT", raising=False)
    monkeypatch.setattr(ops, "LOGS", tmp_path)
    original_path = ops.pathlib.Path
    roots = {}

    def fake_shell(command, *, log, **kwargs):
        logs.append(log)
        if command.startswith("git clone"):
            path = command.split()[-1]
            paths.append(path)
            root = tmp_path / str(len(paths))
            root.mkdir()
            roots[path] = root
            for filename in ("requirements.txt", "requirements_dev.txt", "Dockerfile"):
                (root / filename).touch()
        if command.startswith("docker build"):
            tags.append(command.split(" -t ")[1].split()[0])
        return 0, 0, "{}"

    monkeypatch.setattr(ops, "sh", fake_shell)
    monkeypatch.setattr(ops, "pathlib", SimpleNamespace(Path=lambda p: roots.get(p, original_path(p))))
    for owner in ("one", "two"):
        ops.repo_scan(f"https://github.com/{owner}/demo")
    assert len(set(paths)) == len(set(tags)) == 2
    assert len(set(logs)) == len(logs)
    assert len([log for log in logs if "pip_audit" in log]) == 4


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



# ───────────────── 순수 함수 경계 (w13) ─────────────────
def test_tls_status_fractional_infinite_and_container_inputs():
    assert ops.tls_status(14.5) == "ok"  # 기준 14 를 소수점만큼 넘으면 ok
    assert ops.tls_status(-0.1) == "expired"  # 0 미만이면 소수점이어도 만료
    assert ops.tls_status(float("inf")) == "ok"
    assert ops.tls_status(float("-inf")) == "expired"
    assert ops.tls_status([]) == "unknown"
    assert ops.tls_status({}) == "unknown"


def test_tls_status_zero_warn_threshold():
    assert ops.tls_status(0, warn_days=0) == "warn"  # 기준과 같으면 warn (<=)
    assert ops.tls_status(1, warn_days=0) == "ok"


def test_tls_line_zero_day_threshold_edge_and_falsy_status_fallback():
    assert ops.tls_line({"tls_days_left": 0}) == "- TLS: ⚠️ 만료 임박 D-0 (기준 14일 이내)"
    assert ops.tls_line({"tls_days_left": 15}) == "- TLS: 15 days left"  # 기준+1 은 평문
    # tls_status 가 빈 문자열이면 falsy 라 다시 계산한다
    assert ops.tls_line({"tls_days_left": 3, "tls_status": ""}) == "- TLS: ⚠️ 만료 임박 D-3 (기준 14일 이내)"
    assert ops.tls_line({"tls_days_left": -1}) == "- TLS: 🚨 만료됨 (-1 days left)"


def test_parse_pip_audit_malformed_dependency_shapes_are_unparsed():
    # vulns 가 null 이거나 dependencies 가 dict 면 세지 않고 parsed=False 로 드러낸다
    assert ops.parse_pip_audit('{"dependencies": [{"vulns": null}]}') == {
        "vulns": 0, "packages": 0, "parsed": False}
    assert ops.parse_pip_audit('{"dependencies": {"a": {}}}') == {
        "vulns": 0, "packages": 0, "parsed": False}


def test_parse_npm_audit_empty_and_negative_counts_stay_parsed():
    # vulnerabilities 가 빈 dict 면 '메타데이터 없음'(parsed=False)과 구분된다
    assert ops.parse_npm_audit('{"metadata": {"vulnerabilities": {}}}') == {"counts": {}, "parsed": True}
    # 음수·0 건수도 정수라 그대로 남는다 (필터는 타입만 본다)
    assert ops.parse_npm_audit('{"metadata": {"vulnerabilities": {"high": -2, "total": 0}}}') == {
        "counts": {"high": -2, "total": 0}, "parsed": True}


def test_target_tag_coerces_non_strings_and_distinguishes_suffixes():
    assert ops.target_tag(None) == ops.target_tag("None")  # str(t) 로 강제 변환
    assert ops.target_tag(123) == ops.target_tag("123")
    assert len(ops.target_tag("")) == 8  # 빈 문자열도 8자 해시
    base = ops.target_tag("https://github.com/one/app")
    assert base != ops.target_tag("https://github.com/one/app#dev")  # 브랜치 접미사 구분
    assert base != ops.target_tag("https://github.com/one/app/")  # 끝 슬래시도 구분

def test_security_audit_summary_clean_when_all_checked_and_zero():
    scans = [{"gitleaks_findings": 0, "pip_audit_vulns": 0, "npm_audit": {"high": 0},
              "docker_build": [{"ok": True}]}]
    summary = ops.security_audit_summary(scans)
    assert summary["status"] == "clean"
    assert summary["findings_total"] == 0 and summary["unknown"] == 0
    assert summary["scans"] == 1 and summary["errors"] == 0


def test_security_audit_summary_sums_findings_and_flags_attention():
    scans = [
        {"gitleaks_findings": 2, "pip_audit_vulns": 3, "npm_audit": {"high": 1, "low": 4}},
        {"gitleaks_findings": 0, "npm_audit": {"high": 2}, "docker_build": [{"ok": False}]},
        {"error": "clone failed"},
    ]
    summary = ops.security_audit_summary(scans)
    assert summary["status"] == "attention"
    assert summary["findings_total"] == 12
    assert summary["npm_audit"] == {"high": 3, "low": 4}
    assert summary["docker_failures"] == 1 and summary["errors"] == 1


def test_security_audit_summary_unknown_not_hidden_as_zero():
    scans = [{"gitleaks_findings": None, "pip_audit_vulns": 0, "pip_audit_unparsed": 1,
              "npm_audit": {"unparsed": 2}}]
    summary = ops.security_audit_summary(scans)
    assert summary["status"] == "unknown"
    assert summary["findings_total"] == 0 and summary["unknown"] == 4


def test_security_audit_summary_tolerates_malformed_input():
    assert ops.security_audit_summary(None)["status"] == "unknown"
    assert ops.security_audit_summary([])["scans"] == 0
    summary = ops.security_audit_summary(
        ["junk", {"gitleaks_findings": True, "pip_audit_vulns": -5, "npm_audit": "x"}])
    assert summary["scans"] == 1 and summary["findings_total"] == 0
    assert summary["status"] == "unknown"


# ───────────────── 경계 추가 (w13 사이클3) ─────────────────
def test_security_audit_summary_tuple_input_and_non_string_npm_severity():
    # tuple 입력도 list 와 같이 받고, npm 심각도 키가 문자열이 아니면 str 로 바꿔 합산한다
    scans = ({"gitleaks_findings": 0, "npm_audit": {1: 2, "high": True}},)
    summary = ops.security_audit_summary(scans)
    assert summary["scans"] == 1
    assert summary["npm_audit"] == {"1": 2}  # bool 건수는 세지 않는다
    assert summary["findings_total"] == 2 and summary["status"] == "attention"


def test_security_audit_summary_docker_failure_only_on_exact_false():
    # ok 가 0/None/누락이면 실패로 세지 않고, 정확히 False 일 때만 센다
    scans = [{"gitleaks_findings": 0,
              "docker_build": [{"ok": 0}, {"ok": None}, {}, "junk", {"ok": False}]}]
    summary = ops.security_audit_summary(scans)
    assert summary["docker_failures"] == 1
    assert summary["status"] == "attention"  # 발견 0건이어도 docker 실패면 attention


def test_security_audit_summary_falsy_error_is_not_an_error_but_stays_unknown():
    # error 가 빈 문자열/0 이면 오류로 세지 않지만, gitleaks 불명은 unknown 으로 남는다
    summary = ops.security_audit_summary([{"error": ""}, {"error": 0, "gitleaks_findings": 0}])
    assert summary["errors"] == 0 and summary["scans"] == 2
    assert summary["unknown"] == 1 and summary["status"] == "unknown"
    # bool unparsed 건수는 세지 않는다
    bool_unparsed = ops.security_audit_summary(
        [{"gitleaks_findings": 0, "pip_audit_unparsed": True}])
    assert bool_unparsed["unknown"] == 0 and bool_unparsed["status"] == "clean"


def test_security_audit_summary_findings_override_unknown_and_input_unchanged():
    scans = [{"gitleaks_findings": None, "pip_audit_vulns": 1, "npm_audit": {"unparsed": 1}}]
    snapshot = json.loads(json.dumps(scans))
    summary = ops.security_audit_summary(scans)
    assert summary["status"] == "attention"  # 불명이 있어도 발견이 있으면 attention 우선
    assert summary["findings_total"] == 1 and summary["unknown"] == 2
    assert scans == snapshot  # 입력 변경 없음


def test_tls_days_left_converts_non_utc_offset_before_flooring():
    # KST(+09) 12-30 12:00 = UTC 03:00 → 12-15 12:00 UTC 기준 14일 15시간 → 내림 14
    kst = datetime.timezone(datetime.timedelta(hours=9))
    not_after = datetime.datetime(2026, 12, 30, 12, 0, tzinfo=kst)
    assert ops.tls_days_left(not_after, now=NOW) == 14
    assert ops.tls_status(ops.tls_days_left(not_after, now=NOW)) == "warn"

def test_http_health_summary_ok_when_all_up():
    summary = ops.http_health_summary([
        {"url": "https://a.example", "up": 5, "n": 5, "total_ms_median": 120, "tls_days_left": 90},
        {"url": "https://b.example", "up": 3, "n": 3, "total_ms_median": 450, "tls_days_left": 30},
    ])
    assert summary["status"] == "ok" and summary["availability_pct"] == 100.0
    assert summary["targets"] == 2 and summary["samples"] == 8 and summary["up"] == 8
    assert summary["down_targets"] == [] and summary["tls_warn"] == 0
    assert summary["slowest"] == {"url": "https://b.example", "total_ms_median": 450}


def test_http_health_summary_attention_for_partial_down_and_tls_warn():
    summary = ops.http_health_summary([
        {"url": "https://a.example", "up": 0, "n": 5, "tls_days_left": 3},
        {"url": "https://b.example", "up": 4, "n": 5, "total_ms_median": 200},
    ])
    assert summary["status"] == "attention"
    assert summary["availability_pct"] == 40.0
    assert summary["down_targets"] == ["https://a.example"]
    assert summary["tls_warn"] == 1 and summary["tls_expired"] == 0


def test_http_health_summary_down_and_expired_tls():
    summary = ops.http_health_summary([
        {"url": "https://a.example", "up": 0, "n": 2, "tls_status": "expired"}])
    assert summary["status"] == "down" and summary["availability_pct"] == 0.0
    assert summary["tls_expired"] == 1 and summary["slowest"] is None


def test_http_health_summary_unknown_and_malformed_input_not_hidden():
    assert ops.http_health_summary(None)["status"] == "unknown"
    assert ops.http_health_summary([])["availability_pct"] is None
    summary = ops.http_health_summary(
        ["junk", {"url": "x", "up": True, "n": -1, "total_ms_median": float("inf")}])
    assert summary["targets"] == 1 and summary["samples"] == 0
    assert summary["status"] == "unknown" and summary["slowest"] is None
    # up 이 n 을 넘으면 n 으로 잘라 100% 초과를 막는다
    assert ops.http_health_summary([{"up": 9, "n": 5}])["availability_pct"] == 100.0


# ───────────────── 기존 함수 경계 (w14) ─────────────────
def test_guarded_passes_through_result_including_falsy_values():
    seen = []
    sentinel = {"up": 1}
    assert ops.guarded(lambda t: seen.append(t) or sentinel, "https://x.test") is sentinel
    assert seen == ["https://x.test"]
    # falsy 결과(0/빈 dict)도 실패로 바꾸지 않고 그대로 돌려준다
    assert ops.guarded(lambda t: 0, "x") == 0
    assert ops.guarded(lambda t: {}, "x") == {}


def test_guarded_exception_becomes_crashed_row_with_truncated_error():
    def boom(_t):
        raise ValueError("x" * 1000)

    got = ops.guarded(boom, "https://down.test")
    assert got["target"] == got["url"] == "https://down.test"
    assert got["crashed"] is True
    assert got["up"] == 0 and got["n"] == 0 and got["codes"] == []
    assert got["error"].startswith("ValueError: ")
    assert len(got["error"]) == 300  # 긴 예외 메시지는 300자에서 잘린다


def test_sh_forwards_args_and_keeps_only_log_tail(tmp_path, monkeypatch):
    calls = []
    out = "a" * 10 + "b" * 200_000

    def fake_run_command(cmd, cwd=None, timeout=None):
        calls.append((cmd, cwd, timeout))
        return 7, out

    ticks = iter([100.0, 102.9])
    monkeypatch.setattr(ops, "run_command", fake_run_command)
    monkeypatch.setattr(ops, "LOGS", tmp_path)
    monkeypatch.setattr(ops, "time", SimpleNamespace(time=lambda: next(ticks)))
    rc, secs, got = ops.sh("some cmd", cwd="/work", log="run.log", timeout=42)
    assert (rc, secs, got) == (7, 2, out)  # 경과 초는 내림한 정수
    assert calls == [("some cmd", "/work", 42)]
    log_text = (tmp_path / "run.log").read_text()
    assert len(log_text) == 200_000 and set(log_text) == {"b"}  # 앞부분이 아닌 끝 200k만 남는다


def test_http_check_zero_samples_never_calls_curl(monkeypatch):
    monkeypatch.setattr(ops, "sh", lambda *a, **k: pytest.fail("n=0 이면 curl 을 부르지 않는다"))
    monkeypatch.setattr(ops.time, "sleep", lambda _s: None)
    assert ops.http_check("http://plain.test", n=0) == {
        "url": "http://plain.test", "codes": [], "up": 0, "n": 0}


def test_http_check_counts_only_2xx_3xx_and_marks_malformed_as_err(monkeypatch):
    replies = iter([
        (0, 0, "200 0.001 0.002 0.003 0.004 0.100"),
        (0, 0, "301 0.001 0.002 0.003 0.010 0.300"),
        (0, 0, "404 0.001 0.002 0.003 0.007 0.200"),  # 샘플에는 들어가지만 up 은 아니다
        (1, 0, "200 0.001 0.002 0.003 0.004 0.050"),  # rc != 0 이면 코드가 있어도 ERR
        (0, 0, "200 0.001 0.002"),  # 필드가 6개가 아니면 ERR
    ])
    monkeypatch.setattr(ops, "sh", lambda *a, **k: next(replies))
    monkeypatch.setattr(ops.time, "sleep", lambda _s: None)
    got = ops.http_check("http://plain.test", n=5)
    assert got["codes"] == ["200", "301", "404", "ERR", "ERR"]
    assert got["up"] == 2 and got["n"] == 5
    assert got["total_ms_median"] == 200 and got["total_ms_max"] == 300
    assert got["ttfb_ms_median"] == 7
    assert "tls_days_left" not in got and "tls_error" not in got  # http 는 TLS 를 보지 않는다


def test_parse_audits_ignore_text_after_json():
    # raw_decode 라 JSON 뒤에 붙은 요약 문구가 있어도 앞 JSON 만 읽는다
    assert ops.parse_pip_audit(PIP + "\nNo known vulnerabilities found") == {
        "vulns": 2, "packages": 3, "parsed": True}
    assert ops.parse_npm_audit(npm({"high": 1}) + "\nnpm notice done") == {
        "counts": {"high": 1}, "parsed": True}
