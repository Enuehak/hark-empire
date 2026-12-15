"""Round 5: clones go into a fresh temp directory that is always removed, clone errors say what
git said, and the TTFB sampler no longer sleeps after its last sample."""
import json
import os
import pathlib
import shutil
import subprocess
import sys

import ops
import pytest
import swarm

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"


# ---------------------------------------------------------------- ops.repo_scan

def _cloning_sh(dests):
    def sh(cmd, cwd=None, log=None, timeout=900, untrusted=False):
        if cmd.startswith("git clone"):
            dest = cmd.split()[-1].strip("'")
            if os.listdir(dest):  # what real git does with a non-empty destination
                return 128, 0, f"fatal: destination path '{dest}' already exists and is not an empty directory."
            pathlib.Path(dest, "README").write_text("x")
            dests.append(dest)
            return 0, 0, ""
        return 0, 0, ""
    return sh


def test_scanning_the_same_repo_twice_works_and_leaves_no_clone_behind(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(ops.tempfile, "tempdir", None)  # re-read TMPDIR
    monkeypatch.setattr(ops, "LOGS", tmp_path)
    monkeypatch.delenv("EMPIRE_PAT", raising=False)
    dests = []
    monkeypatch.setattr(ops, "sh", _cloning_sh(dests))
    first = ops.repo_scan("https://github.com/one/app")
    second = ops.repo_scan("https://github.com/one/app")
    assert "error" not in first and "error" not in second
    assert len(dests) == 2 and dests[0] != dests[1]
    assert not any(os.path.exists(d) for d in dests)
    assert os.listdir(tmp_path / "tmp") == []


def test_the_clone_is_removed_when_the_scan_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(ops.tempfile, "tempdir", None)
    monkeypatch.delenv("EMPIRE_PAT", raising=False)
    dests = []
    clone = _cloning_sh(dests)

    def sh(cmd, **kw):
        if cmd.startswith("gitleaks"):
            raise RuntimeError("scanner crashed")
        return clone(cmd, **kw)

    monkeypatch.setattr(ops, "sh", sh)
    with pytest.raises(RuntimeError):
        ops.repo_scan("https://github.com/one/app")
    assert dests and not os.path.exists(dests[0])


def test_clone_failure_names_gits_own_reason():
    out = "Cloning into 'x'...\nfatal: Remote branch nope not found in upstream origin\n"
    os.environ.pop("EMPIRE_PAT", None)
    msg = ops.clone_failure(out)
    assert msg.startswith("clone failed: fatal: Remote branch nope not found")
    assert "EMPIRE_PAT" in msg


def test_clone_failure_does_not_blame_a_missing_token_when_there_is_one(monkeypatch):
    monkeypatch.setenv("EMPIRE_PAT", "ghp_x")
    msg = ops.clone_failure("remote: Repository not found.\nfatal: repository not found")
    assert msg == "clone failed: fatal: repository not found"


def test_clone_failure_with_no_output():
    os.environ.pop("EMPIRE_PAT", None)
    assert ops.clone_failure("").startswith("clone failed: no output")


# ---------------------------------------------------------------- ui.py

@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_ui_builds_the_same_repo_twice_and_removes_its_clones(tmp_path):
    pytest.importorskip("playwright")  # ui.py imports it at the top
    src = tmp_path / "app.git"; src.mkdir()
    (src / "package.json").write_text('{"scripts": {"build": "x"}}')
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", str(src)]
    subprocess.run(["git", "init", "-q", str(src)], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
    bin_dir = tmp_path / "bin"; bin_dir.mkdir()
    (bin_dir / "npm").write_text("#!/bin/sh\nexit 0\n"); (bin_dir / "npm").chmod(0o755)
    scratch = tmp_path / "scratch"; scratch.mkdir()
    out = tmp_path / "out"
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path), "OUT_DIR": str(out),
           "TMPDIR": str(scratch), "SHARD_TARGETS": f"{src},{src}",
           "PYTHONPATH": os.pathsep.join([str(SCRIPTS), os.environ.get("PYTHONPATH", "")])}
    subprocess.run([sys.executable, str(SCRIPTS / "ui.py")], env=env, cwd=tmp_path, check=True,
                   capture_output=True, timeout=120)
    results = json.loads((out / "result.json").read_text())["results"]
    assert [r["steps"]["clone"][0] for r in results] == [0, 0]
    assert os.listdir(scratch) == []


# ---------------------------------------------------------------- swarm.curl_phases

def test_curl_phases_does_not_sleep_after_the_last_sample(monkeypatch):
    sleeps = []
    monkeypatch.setattr(swarm.time, "sleep", sleeps.append)
    monkeypatch.setattr(swarm.subprocess, "run", lambda *_a, **_k: subprocess.CompletedProcess(
        [], 0, stdout="200 0.001 0.002 0.003 0.004 0.005", stderr=""))
    samples = swarm.curl_phases("http://example.test", n=5)
    assert [s["code"] for s in samples] == ["200"] * 5
    assert sleeps == [0.4] * 4


def test_curl_phases_single_sample_never_sleeps(monkeypatch):
    sleeps = []
    monkeypatch.setattr(swarm.time, "sleep", sleeps.append)
    monkeypatch.setattr(swarm.subprocess, "run", lambda *_a, **_k: subprocess.CompletedProcess(
        [], 0, stdout="200 0.001 0.002 0.003 0.004 0.005", stderr=""))
    assert len(swarm.curl_phases("http://example.test", n=1)) == 1
    assert sleeps == []
