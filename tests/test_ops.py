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
    (None, "unknown"), ("14", "unknown"), (True, "unknown"),
    (float("nan"), "unknown"), (float("inf"), "unknown"), (float("-inf"), "unknown"),
])
def test_tls_status_boundaries(days, expected):
    # nan/inf 는 만료를 판단할 수 없다. NaN 은 비교가 모두 False 라 'ok' 로 새어 나가므로 unknown 으로 고정한다.
    assert ops.tls_status(days) == expected


def test_tls_line_reports_unjudgeable_days_as_unknown():
    assert ops.tls_line({"tls_days_left": float("nan")}) == "- TLS: unknown (nan)"
    assert ops.tls_line({"tls_days_left": "14"}) == "- TLS: unknown (14)"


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
    aware = datetime.datetime(2026, 12, 30, 12, tzinfo=datetime.timezone.utc)
    assert ops.tls_days_left(aware, now=NOW) == 15
    aware_now = NOW.replace(tzinfo=datetime.timezone.utc)
    assert ops.tls_days_left(aware, now=aware_now) == 15
    assert ops.tls_days_left(aware) == ops.tls_days_left(aware.replace(tzinfo=None))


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
