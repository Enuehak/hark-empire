#!/usr/bin/env python3
"""Ephemeral batch launcher for the astra-fleet GitHub Actions worker.

Runs the standard ``worker_agent.WorkerAgent`` (same file as the OpenShift / Hoody
workers) for one short, bounded batch and exits on its own:

* ``idle_timeout``   — no job was claimed within ``--idle-exit-seconds``;
* ``batch_complete`` — every claimed job finished and nothing new was claimed
                       within ``--batch-grace-seconds``;
* ``max_runtime``    — ``--max-runtime-seconds`` elapsed (the workflow job also
                       carries ``timeout-minutes: 5`` as the hard outer limit).

Worker authentication, in order:
1. ``FLEET_WORKER_TOKEN`` environment variable (optional repository secret);
2. an existing ``--token-file``;
3. GitHub Actions OIDC federation: request a short-lived OIDC token for the
   ``astra-fleet`` audience from ``$ACTIONS_ID_TOKEN_REQUEST_URL`` and exchange it at
   ``POST {fleet}/fleet/v1/oidc-enroll`` for a worker token. Each run rotates the
   token of the pre-enrolled node (default ``github-runner-1``); no long-lived
   secret is stored in the repository.

The worker token is never printed. No inbound port is opened; everything is
HTTPS pull to the fleet URL.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import worker_agent  # noqa: E402


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def build_parser() -> argparse.ArgumentParser:
    env = os.environ
    ap = argparse.ArgumentParser(prog="run_ephemeral_worker.py",
                                 description="Bounded astra-fleet worker for GitHub Actions")
    ap.add_argument("--fleet-url", default=env.get("FLEET_URL", "https://jakebot.v6.army"))
    ap.add_argument("--node-name", default=env.get("FLEET_NODE", "github-runner-1"))
    ap.add_argument("--token-file", default=env.get("FLEET_TOKEN_FILE", ""))
    ap.add_argument("--slots", type=int, default=int(env.get("FLEET_SLOTS", "4") or 4))
    ap.add_argument("--caps", default=env.get("FLEET_CAPS", "light,crawl,github"))
    ap.add_argument("--poll-interval", type=float, default=2.0)
    ap.add_argument("--heartbeat-interval", type=float, default=30.0)
    ap.add_argument("--idle-exit-seconds", type=float, default=25.0,
                    help="exit if no job is claimed within this many seconds")
    ap.add_argument("--batch-grace-seconds", type=float, default=3.0,
                    help="after the last claimed job finishes, wait this long for new work")
    ap.add_argument("--max-runtime-seconds", type=float, default=150.0,
                    help="hard cap for the whole worker run (clamped to 30..240)")
    ap.add_argument("--shutdown-grace", type=float, default=15.0)
    ap.add_argument("--oidc-audience", default=env.get("FLEET_OIDC_AUDIENCE", "astra-fleet"),
                    help="audience for the GitHub Actions OIDC token")
    ap.add_argument("--no-oidc", action="store_true",
                    help="never request/exchange a GitHub OIDC token")
    ap.add_argument("--log-level", default=env.get("LOG_LEVEL", "INFO"))
    return ap


def request_github_oidc_token(audience: str, timeout: float = 15.0):
    """Request a short-lived GitHub Actions OIDC JWT for ``audience``."""
    url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL", "").strip()
    bearer = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "").strip()
    if not url or not bearer:
        return None, "oidc_env_missing"
    sep = "&" if "?" in url else "?"
    full = url + sep + "audience=" + urllib.parse.quote(audience)
    req = urllib.request.Request(full, headers={
        "Authorization": "Bearer " + bearer,
        "Accept": "application/json; api-version=2.0",
        "User-Agent": "astra-fleet-github-worker",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        return None, "oidc_request_failed:%s" % type(e).__name__
    value = body.get("value") if isinstance(body, dict) else None
    if not value:
        return None, "oidc_value_missing"
    return value, None


def exchange_oidc_for_worker_token(fleet_url: str, oidc_token: str, node: str, timeout: float = 20.0):
    """POST {fleet}/fleet/v1/oidc-enroll → {'token': ..., 'worker_id': ...}."""
    data = json.dumps({"oidc_token": oidc_token, "node": node}).encode("utf-8")
    req = urllib.request.Request(
        fleet_url.rstrip("/") + "/fleet/v1/oidc-enroll", data=data, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "astra-fleet-github-worker"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read(300).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            pass
        raise RuntimeError("oidc_enroll_http_%s %s" % (e.code, detail.strip()))
    if not isinstance(body, dict) or not body.get("token"):
        raise RuntimeError("oidc_enroll_bad_response")
    return body


def _write_token_file(path: str, token: str) -> None:
    if not path:
        return
    p = os.path.expanduser(path)
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, mode=0o700, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, token.encode("utf-8"))
    finally:
        os.close(fd)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


def resolve_worker_token(a, log) -> str:
    token = os.environ.get("FLEET_WORKER_TOKEN", "").strip()
    if token:
        log("token source: env FLEET_WORKER_TOKEN")
        return token
    if a.token_file:
        try:
            with open(os.path.expanduser(a.token_file), "r", encoding="utf-8") as f:
                token = f.read().strip()
            if token:
                log("token source: token file")
                return token
        except OSError:
            pass
    if a.no_oidc:
        return ""
    oidc, err = request_github_oidc_token(a.oidc_audience)
    if not oidc:
        log("oidc token request unavailable (%s)" % err)
        return ""
    try:
        res = exchange_oidc_for_worker_token(a.fleet_url, oidc, a.node_name)
    except Exception as e:  # noqa: BLE001
        log("oidc enrollment failed: %s: %s" % (type(e).__name__, e))
        return ""
    log("oidc enrollment ok: worker_id=%s node=%s caps=%s slots=%s" % (
        res.get("worker_id"), res.get("node"), ",".join(res.get("caps") or []), res.get("slots")))
    token = str(res["token"])
    if a.token_file:
        _write_token_file(a.token_file, token)
    return token


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    import logging
    logging.basicConfig(level=getattr(logging, str(a.log_level).upper(), logging.INFO),
                        stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    log = logging.getLogger("ephemeral-launcher").info

    token = resolve_worker_token(a, log)
    if not token:
        print("no worker token: set the FLEET_WORKER_TOKEN secret, provide --token-file, "
              "or run under GitHub Actions with id-token: write for OIDC enrollment", file=sys.stderr)
        return 2

    max_runtime = _clamp(a.max_runtime_seconds, 30.0, 240.0)
    idle_exit = _clamp(a.idle_exit_seconds, 3.0, max_runtime)
    batch_grace = _clamp(a.batch_grace_seconds, 0.0, 30.0)

    agent = worker_agent.WorkerAgent(
        fleet_url=a.fleet_url,
        token=token,
        worker_id="",
        node=a.node_name,
        slots=a.slots,
        caps=a.caps,
        heartbeat_interval=a.heartbeat_interval,
        poll_interval=a.poll_interval,
        shutdown_grace=a.shutdown_grace,
    )

    t0 = time.monotonic()
    stop_reason = {"value": "unknown"}

    def _request_stop(reason: str) -> None:
        if not agent._stop.is_set():
            stop_reason["value"] = reason
            agent.request_stop(reason)

    def watchdog() -> None:
        finished_since = None
        while not agent._stop.wait(1.0):
            elapsed = time.monotonic() - t0
            if elapsed >= max_runtime:
                _request_stop("max_runtime")
                return
            with agent._lock:
                inflight = len(agent._inflight)
            claimed = agent.stats["claimed"]
            if claimed == 0:
                if elapsed >= idle_exit:
                    _request_stop("idle_timeout")
                    return
                continue
            finished = (agent.stats["done"] + agent.stats["failed"]
                        + agent.stats["cancelled"])
            if inflight == 0 and finished >= claimed:
                if finished_since is None:
                    finished_since = time.monotonic()
                elif time.monotonic() - finished_since >= batch_grace:
                    _request_stop("batch_complete")
                    return
            else:
                finished_since = None

    w = threading.Thread(target=watchdog, name="ephemeral-watchdog", daemon=True)
    w.start()
    try:
        agent.run()
    finally:
        w.join(timeout=2.0)

    elapsed = time.monotonic() - t0
    s = agent.stats
    summary = ("astra-fleet github worker summary: node=%s stop=%s elapsed=%.1fs "
               "claimed=%d done=%d failed=%d cancelled=%d errors=%d heartbeats=%d"
               % (a.node_name, stop_reason["value"], elapsed, s["claimed"], s["done"],
                  s["failed"], s["cancelled"], s["errors"], s["heartbeats"]))
    print(summary)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        try:
            with open(step_summary, "a", encoding="utf-8") as f:
                f.write("### astra-fleet worker\n\n`%s`\n" % summary.replace("`", "'"))
        except OSError:
            pass
    return 0 if s["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
