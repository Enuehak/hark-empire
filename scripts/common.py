import json
import os
import pathlib
import re
import shlex
import signal
import subprocess
from urllib.parse import urlsplit

OUT = pathlib.Path(os.environ.get("OUT_DIR", "out")); OUT.mkdir(parents=True, exist_ok=True)
TASK = os.environ.get("TASK", "").strip()
WORKER = os.environ.get("WORKER", "1")
TARGETS = [t.strip() for t in re.split(r"[\n,]+", os.environ.get("SHARD_TARGETS", "")) if t.strip()]


def load_for_capture(page, url):
    """The live player's media requests can keep the network busy indefinitely."""
    target = urlsplit(url)
    if target.hostname == "jakebot.v6.army" and target.path.rstrip("/") == "/mc":
        response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.locator("#liveTagTxt").wait_for(state="visible", timeout=15000)
        page.locator("#liveVideo").wait_for(state="attached", timeout=15000)
        return response
    return page.goto(url, wait_until="networkidle", timeout=45000)


# Environment variables a third-party build must never see: its install/postinstall,
# lint, build and start scripts run arbitrary code, and a dependency's install hook
# is enough to read and exfiltrate them.
_SECRET_ENV = re.compile(r"TOKEN|SECRET|PASSW|API_?KEY|PRIVATE_?KEY|CREDENTIAL|AUTH(?!OR)|(^|_)PAT$|COOKIE|SESSION",
                         re.IGNORECASE)


def untrusted_env(extra=None, allow=None):
    """os.environ without credentials, for commands that run a target repository's code.

    ``allow`` (or UNTRUSTED_ENV_ALLOW, comma separated) passes named variables through
    on purpose, e.g. a read-only registry token a private build genuinely needs.
    """
    keep = set(allow or ()) | {n.strip() for n in os.environ.get("UNTRUSTED_ENV_ALLOW", "").split(",") if n.strip()}
    env = {k: v for k, v in os.environ.items() if k in keep or not _SECRET_ENV.search(k)}
    env.update(extra or {})
    return env


def redact(text, secrets=None):
    """Blank credential values (EMPIRE_PAT unless given) before text reaches a log or report."""
    for value in (os.environ.get("EMPIRE_PAT", ""),) if secrets is None else secrets:
        if value:
            text = text.replace(value, "***")
    return text


def forget_clone_token(sh, clone_dir, plain_url, log):
    """Point a clone made with a token URL back at the token-free URL.

    git writes the clone URL, token included, into .git/config, where every script the
    target repository runs (and anything that copies the tree, like a docker build
    context) can read it. Returns True when the token is gone.
    """
    rc = sh(f"git -C {shlex.quote(str(clone_dir))} remote set-url origin {shlex.quote(plain_url)}",
            log=log, timeout=60)[0]
    return rc == 0


def stop_group(proc, wait=10):
    """Kill a process started with start_new_session=True together with its children."""
    if proc is None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, AttributeError):  # already gone, or no process groups on this platform
        proc.kill()
    try:
        proc.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        pass


def clone_url(repo, token):
    """Put the token only in an https URL whose host really is github.com.

    A substring test also matched https://evil.example/github.com/x and handed it the token.
    """
    try:
        parts = urlsplit(repo)
        host, has_login = parts.hostname, bool(parts.username or parts.password)
    except (TypeError, ValueError, AttributeError):
        return repo
    if not token or parts.scheme != "https" or has_login or host not in ("github.com", "www.github.com"):
        return repo
    return repo.replace("https://", f"https://x-access-token:{token}@", 1)


def run_command(cmd, cwd=None, timeout=900, env=None, untrusted=False):
    """Run cmd and return (rc, stdout + stderr) with credentials redacted.

    rc 124 = timed out, 127 = could not start. A timeout kills the whole process group:
    killing only the shell leaves its children holding the pipes, and the caller hangs.
    ``untrusted=True`` runs it without credentials in its environment (see untrusted_env).
    """
    base = untrusted_env() if untrusted else os.environ
    try:
        proc = subprocess.Popen(cmd, shell=isinstance(cmd, str), cwd=cwd, text=True, errors="replace",
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env={**base, **(env or {})}, start_new_session=True)
    except OSError as exc:
        return 127, redact(str(exc))
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop_group(proc)
        return 124, f"timeout after {timeout}s"
    return proc.returncode, redact(out + err)


def finish(dept, title, md_lines, data):
    md = f"# {title} — worker {WORKER}\n\n**Task:** {TASK or '(none)'}\n\n**Targets:** {', '.join(TARGETS) or '(none)'}\n\n" + "\n".join(md_lines) + "\n"
    (OUT / "result.md").write_text(md)
    (OUT / "result.json").write_text(json.dumps({"department": dept, "worker": WORKER, "task": TASK, "targets": TARGETS, "results": data}, indent=2, ensure_ascii=False, default=str))
    s = os.environ.get("GITHUB_STEP_SUMMARY")
    if s:
        try:
            with open(s, "a") as f: f.write(md[:60000])
        except OSError as exc:  # result.md/result.json are already written; keep the exit code honest
            print(f"[warn] job summary not written: {type(exc).__name__}")
    print(md[:4000])
