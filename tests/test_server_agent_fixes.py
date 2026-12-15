"""Regression tests for the server-agent fixes: pytest summary parsing, TLS expiry
reporting, token-free clones, probe lanes and the model-eval report table."""
import os
import ssl
import tempfile
import threading
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("OUT_DIR", tempfile.mkdtemp())

import agent_probe as probe
import models
import ops
import swarm

# ---------------------------------------------------------------- swarm.pytest_counts

def test_pytest_counts_reads_only_the_final_summary_line():
    # A failing assertion that prints "3 passed" used to be read as the run's own count.
    lines = [
        "F.",
        "E       AssertionError: assert '3 passed' == '7 failed'",
        "FAILED tests/test_x.py::test_y - AssertionError",
        "1 failed, 1 passed in 0.12s",
    ]
    out = "\n".join(lines)
    assert swarm.pytest_counts(out) == {"passed": 1, "failed": 1, "errors": 0}


@pytest.mark.parametrize("out, expected", [
    ("==== 2 errors in 0.30s ====", {"passed": 0, "failed": 0, "errors": 2}),
    ("5 passed, 1 error in 1.0s", {"passed": 5, "failed": 0, "errors": 1}),
    ("1131 passed, 19 subtests passed in 12.02s", {"passed": 1131, "failed": 0, "errors": 0}),
    ("boom", {"passed": 0, "failed": 0, "errors": 0}),
    ("", {"passed": 0, "failed": 0, "errors": 0}),
    (None, {"passed": 0, "failed": 0, "errors": 0}),
])
def test_pytest_counts_summary_shapes(out, expected):
    assert swarm.pytest_counts(out) == expected


# ---------------------------------------------------------------- ops TLS

class _FakeTLS:
    def __init__(self, cert=None, error=None):
        self.cert, self.error = cert, error

    def wrap_socket(self, raw, server_hostname=None):
        if self.error:
            raise self.error
        return self

    def getpeercert(self):
        return self.cert

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _connect(*_args, **_kwargs):
    return _FakeTLS()


def test_cert_expiry_parses_the_openssl_format_as_naive_utc():
    assert ops.cert_expiry("Jan  5 00:00:00 2099 GMT").isoformat() == "2099-01-05T00:00:00"


def test_tls_probe_reports_days_left_for_a_valid_certificate(monkeypatch):
    monkeypatch.setattr(ops.ssl, "create_default_context",
                        lambda: _FakeTLS(cert={"notAfter": "Jan  5 00:00:00 2099 GMT"}))
    res = ops.tls_probe("example.test", 443, connect=_connect)
    assert res["tls_expires"] == "2099-01-05T00:00:00"
    assert res["tls_status"] == "ok" and res["tls_days_left"] > 14


def test_tls_probe_reports_an_expired_certificate_as_expired(monkeypatch):
    # The default context rejects expired certificates in the handshake, so the 🚨 line
    # used to be unreachable: every expired site showed only a generic TLS error.
    error = ssl.SSLCertVerificationError(1, "certificate verify failed: certificate has expired")
    error.verify_code = ops.X509_V_ERR_CERT_HAS_EXPIRED
    monkeypatch.setattr(ops.ssl, "create_default_context", lambda: _FakeTLS(error=error))
    res = ops.tls_probe("expired.test", 443, connect=_connect)
    assert res["tls_status"] == "expired" and "certificate has expired" in res["tls_error"]
    assert ops.tls_line(res).startswith("- TLS: 🚨 만료됨")


def test_tls_probe_keeps_other_verification_failures_as_errors(monkeypatch):
    error = ssl.SSLCertVerificationError(1, "certificate verify failed: self-signed certificate")
    error.verify_code = 18
    monkeypatch.setattr(ops.ssl, "create_default_context", lambda: _FakeTLS(error=error))
    res = ops.tls_probe("self-signed.test", 443, connect=_connect)
    assert "tls_status" not in res
    assert ops.tls_line(res).startswith("- TLS: error:")


def test_tls_probe_reports_connection_errors():
    def offline(*_a, **_k):
        raise OSError("offline")

    assert ops.tls_probe("down.test", 443, connect=offline) == {"tls_error": "offline"}


# ---------------------------------------------------------------- ops.http_check

def test_http_check_does_not_sleep_after_the_last_sample(monkeypatch):
    sleeps = []
    monkeypatch.setattr(ops, "sh", lambda *_a, **_k: (0, 0, "200 0.01 0.02 0 0.03 0.04"))
    monkeypatch.setattr(ops.time, "sleep", sleeps.append)
    result = ops.http_check("http://example.test", n=3)
    assert result["codes"] == ["200"] * 3
    assert sleeps == [0.5, 0.5]


# ---------------------------------------------------------------- ops.repo_scan

TOKEN = "ghp_" + "x" * 36


def _scan_with(monkeypatch, set_url_rc):
    commands, removed = [], []

    def sh(cmd, **_kwargs):
        commands.append(cmd)
        if cmd.startswith("git clone"):
            return 0, 0, ""
        if "remote set-url" in cmd:
            return set_url_rc, 0, ""
        raise RuntimeError("stop after the clone steps")

    monkeypatch.setenv("EMPIRE_PAT", TOKEN)
    monkeypatch.setattr(ops, "sh", sh)
    monkeypatch.setattr(ops.shutil, "rmtree", lambda path, **_k: removed.append(path))
    return commands, removed


def test_repo_scan_strips_the_token_from_the_clone_remote(monkeypatch):
    commands, removed = _scan_with(monkeypatch, set_url_rc=0)
    with pytest.raises(RuntimeError, match="stop after the clone steps"):
        ops.repo_scan("https://github.com/one/app")
    assert TOKEN in commands[0]
    assert "remote set-url origin https://github.com/one/app" in commands[1]
    assert TOKEN not in commands[1]
    assert len(removed) == 1  # the clone is removed even when the scan itself blows up


def test_repo_scan_stops_and_removes_the_clone_if_the_token_cannot_be_stripped(monkeypatch):
    commands, removed = _scan_with(monkeypatch, set_url_rc=1)
    result = ops.repo_scan("https://github.com/one/app")
    assert result["error"] == "could not remove the token from the clone's remote URL"
    assert len(commands) == 2 and len(removed) == 1


def test_repo_scan_without_a_token_needs_no_remote_rewrite(monkeypatch):
    commands, _removed = _scan_with(monkeypatch, set_url_rc=1)
    monkeypatch.delenv("EMPIRE_PAT")
    with pytest.raises(RuntimeError):
        ops.repo_scan("https://github.com/one/app")
    assert not any("remote set-url" in cmd for cmd in commands)


# ---------------------------------------------------------------- agent_probe.run_probes

def test_model_probes_run_vendors_in_parallel_but_each_vendor_in_order(monkeypatch):
    barrier = threading.Barrier(2, timeout=3)  # only passes if both vendors run at once
    active, peak, order = {}, {}, []
    lock = threading.Lock()

    def measure(entry, kind):
        if kind is probe.probe_http:
            return {"name": entry["name"]}
        vendor = entry["vendor"]
        with lock:
            active[vendor] = active.get(vendor, 0) + 1
            peak[vendor] = max(peak.get(vendor, 0), active[vendor])
        if entry["first"]:
            barrier.wait()
        time.sleep(0.01)
        with lock:
            active[vendor] -= 1
            order.append(entry["name"])
        return {"name": entry["name"]}

    monkeypatch.setattr(probe, "measure", measure)
    models_ = [{"name": "a1", "vendor": "a", "first": True}, {"name": "b1", "vendor": "b", "first": True},
               {"name": "a2", "vendor": "a", "first": False}, {"name": "b2", "vendor": "b", "first": False}]
    rows = probe.run_probes([{"name": "site"}], models_)
    assert [row["name"] for row in rows] == ["site", "a1", "b1", "a2", "b2"]
    assert peak == {"a": 1, "b": 1}
    assert order.index("a1") < order.index("a2") and order.index("b1") < order.index("b2")


def test_model_probes_tolerate_entries_without_a_vendor(monkeypatch):
    monkeypatch.setattr(probe, "measure", lambda entry, _kind: {"entry": entry})
    rows = probe.run_probes([], [None, {"vendor": 7}, {}])
    assert [row["entry"] for row in rows] == [None, {"vendor": 7}, {}]


# ---------------------------------------------------------------- models.main

def test_model_report_table_is_well_formed_and_counts_any_2xx(monkeypatch):
    reports = []

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def post(self, *_a, **_k):
            body = {"choices": [{"message": {"content": "391"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 1}}
            return SimpleNamespace(status_code=201, json=lambda: body, text="")

    monkeypatch.setenv("BASE_URL", "https://llm.test/v1")
    monkeypatch.setenv("MODEL", "demo")
    monkeypatch.setenv("SHARD_TARGETS", "What is 17*23?")
    monkeypatch.setattr(models.requests, "Session", Session)
    monkeypatch.setattr(models, "post_with_budget", lambda send, *_a: send())
    monkeypatch.setattr(models, "finish", lambda *args: reports.append(args))
    assert models.main() == 0
    md = reports[0][2]
    header, separator = md[2], md[3]
    assert header.count("|") == separator.count("|")
    assert any("over 1/1 OK" in line for line in md)
