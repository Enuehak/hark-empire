import ops


def test_sh_returns_rc_elapsed_and_output(monkeypatch):
    monkeypatch.setattr(ops, "run_command", lambda cmd, cwd=None, timeout=900: (0, "hello"))
    rc, elapsed, out = ops.sh("echo hello")
    assert rc == 0 and out == "hello" and isinstance(elapsed, int) and elapsed >= 0


def test_sh_passes_cwd_and_timeout_through(monkeypatch):
    seen = {}
    def fake(cmd, cwd=None, timeout=900):
        seen.update(cmd=cmd, cwd=cwd, timeout=timeout)
        return 3, "boom"
    monkeypatch.setattr(ops, "run_command", fake)
    rc, _elapsed, out = ops.sh("false", cwd="/tmp", timeout=5)
    assert (rc, out) == (3, "boom")
    assert seen == {"cmd": "false", "cwd": "/tmp", "timeout": 5}


def test_sh_writes_truncated_log(monkeypatch, tmp_path):
    monkeypatch.setattr(ops, "LOGS", tmp_path)
    monkeypatch.setattr(ops, "run_command", lambda cmd, cwd=None, timeout=900: (0, "x" * 300000))
    ops.sh("big", log="big.log")
    assert len((tmp_path / "big.log").read_text()) == 200000


def test_sh_without_log_writes_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(ops, "LOGS", tmp_path)
    monkeypatch.setattr(ops, "run_command", lambda cmd, cwd=None, timeout=900: (1, ""))
    assert ops.sh("x")[0] == 1
    assert list(tmp_path.iterdir()) == []
