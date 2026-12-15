"""Target-repository code (install hooks, lint/build/start scripts, pip-audit's setup.py
runs, docker builds) must not see the workflow's credentials, and a clone made with a
token URL must not keep the token in .git/config."""
import ast
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

import pytest

os.environ.setdefault("OUT_DIR", tempfile.mkdtemp())

import common
import ops

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"

SECRETS = {
    "EMPIRE_PAT": "ghp_empire", "GITHUB_TOKEN": "ghs_token", "ACTIONS_RUNTIME_TOKEN": "rt",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "oidc", "OPENAI_API_KEY": "sk-1", "ANTHROPIC_APIKEY": "k",
    "AWS_SECRET_ACCESS_KEY": "aws", "NPM_CONFIG__AUTH": "npm", "DB_PASSWORD": "pw",
    "SSH_PRIVATE_KEY": "pk", "GCP_CREDENTIALS": "gcp", "SITE_COOKIE": "c", "PAT": "bare",
}
HARMLESS = {"PATH": "/usr/bin", "HOME": "/root", "CI": "true", "GIT_AUTHOR_NAME": "bot",
            "PATCH_LEVEL": "2", "PATHEXT": ".exe", "NODE_ENV": "production"}


@pytest.fixture
def env(monkeypatch):
    for k in list(os.environ):
        monkeypatch.delenv(k, raising=False)
    for k, v in {**SECRETS, **HARMLESS}.items():
        monkeypatch.setenv(k, v)
    return monkeypatch


def test_untrusted_env_drops_every_credential(env):
    out = common.untrusted_env()
    assert not set(SECRETS) & set(out)
    assert {k: out[k] for k in HARMLESS} == HARMLESS


def test_untrusted_env_allow_list_and_extra(env):
    env.setenv("UNTRUSTED_ENV_ALLOW", "NPM_CONFIG__AUTH, ")
    out = common.untrusted_env(extra={"PORT": "4173"}, allow=["DB_PASSWORD"])
    assert out["NPM_CONFIG__AUTH"] == "npm" and out["DB_PASSWORD"] == "pw" and out["PORT"] == "4173"
    assert "EMPIRE_PAT" not in out and "GITHUB_TOKEN" not in out


def test_run_command_untrusted_hides_secrets_from_the_child(env):
    probe = [sys.executable, "-c", "import os; print(sorted(os.environ))"]
    rc, trusted = common.run_command(probe)
    assert rc == 0 and "EMPIRE_PAT" in trusted
    rc, out = common.run_command(probe, untrusted=True, env={"PORT": "1"})
    assert rc == 0
    names = ast.literal_eval(out)
    assert not set(SECRETS) & set(names) and "PORT" in names and "PATH" in names


def test_forget_clone_token_rewrites_origin(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run([*git, "init", "-q", str(src)], check=True)
    subprocess.run([*git, "-C", str(src), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(src), str(clone)], check=True)
    subprocess.run(["git", "-C", str(clone), "remote", "set-url", "origin",
                    "https://x-access-token:ghp_secret@github.com/o/r"], check=True)
    assert common.forget_clone_token(ops.sh, clone, "https://github.com/o/r", log="remote.log")
    config = (clone / ".git" / "config").read_text()
    assert "ghp_secret" not in config and "https://github.com/o/r" in config
    assert not common.forget_clone_token(ops.sh, tmp_path / "missing", "https://github.com/o/r", log="r2.log")


def test_ops_runs_target_code_without_credentials(monkeypatch, tmp_path):
    (tmp_path / "requirements.txt").write_text("requests\n")
    (tmp_path / "package-lock.json").write_text("{}")
    (tmp_path / "Dockerfile").write_text("FROM scratch\n")
    calls = []

    def fake(cmd, cwd=None, timeout=900, env=None, untrusted=False):
        calls.append((cmd.split()[0], untrusted)); return 0, "{}"
    monkeypatch.setattr(ops, "run_command", fake)
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path))
    ops.repo_scan("self")
    assert dict(calls) == {"gitleaks": True, "pip-audit": True, "npm": True, "docker": True}


def test_ops_stops_when_the_token_cannot_be_removed(monkeypatch):
    calls = []

    def fake(cmd, cwd=None, timeout=900, env=None, untrusted=False):
        calls.append(cmd); return (1 if "remote set-url" in cmd else 0), ""
    monkeypatch.setattr(ops, "run_command", fake)
    monkeypatch.setenv("EMPIRE_PAT", "ghp_x")
    r = ops.repo_scan("https://github.com/o/private-repo")
    assert "token" in r["error"] and not any("gitleaks" in c for c in calls)


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_ui_install_and_build_scripts_never_see_the_token(tmp_path):
    """Run ui.py end to end on a local repository whose npm scripts dump their environment."""
    pytest.importorskip("playwright")  # ui.py imports it at the top
    src = tmp_path / "app.git"; src.mkdir()
    (src / "package.json").write_text('{"scripts": {"lint": "x", "build": "x"}}')
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", str(src)]
    subprocess.run(["git", "init", "-q", str(src)], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
    bin_dir = tmp_path / "bin"; bin_dir.mkdir()
    dump = tmp_path / "seen"
    fake_npm = bin_dir / "npm"
    fake_npm.write_text(f'#!/bin/sh\nenv >> "{dump}"\necho "--- $*" >> "{dump}"\n')
    fake_npm.chmod(0o755)
    out = tmp_path / "out"
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path), "OUT_DIR": str(out),
           "SHARD_TARGETS": str(src), "EMPIRE_PAT": "ghp_must_not_leak", "GITHUB_TOKEN": "ghs_nope",
           "PYTHONPATH": os.pathsep.join([str(SCRIPTS), os.environ.get("PYTHONPATH", "")])}
    subprocess.run([sys.executable, str(SCRIPTS / "ui.py")], env=env, cwd=tmp_path, check=True,
                   capture_output=True, timeout=120)
    seen = dump.read_text()
    assert "--- ci" in seen and "--- run lint" in seen and "--- run build" in seen
    assert "ghp_must_not_leak" not in seen and "ghs_nope" not in seen
