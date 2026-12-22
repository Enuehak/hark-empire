#!/usr/bin/env python3
"""Ephemeral batch launcher for the astra-fleet GitHub Actions worker.

Runs the standard ``worker_agent.WorkerAgent`` (same file as the OpenShift / Hoody
workers) for one short, bounded batch and exits on its own:

* ``idle_timeout``   — no job was claimed within ``--idle-exit-seconds``;
* ``batch_complete`` — every claimed job finished and nothing new was claimed
                       within ``--batch-grace-seconds``;
* ``max_runtime``    — ``--max-runtime-seconds`` elapsed (the workflow job also
                       carries ``timeout-minutes: 5`` as the hard outer limit).

The worker token is read from the environment (or ``--token-file``) and is never
printed. No inbound port is opened; everything is HTTPS pull to the fleet URL.
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time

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
    ap.add_argument("--log-level", default=env.get("LOG_LEVEL", "INFO"))
    return ap


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    import logging
    logging.basicConfig(level=getattr(logging, str(a.log_level).upper(), logging.INFO),
                        stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")

    token = os.environ.get("FLEET_WORKER_TOKEN", "")
    if not token and a.token_file:
        try:
            with open(os.path.expanduser(a.token_file), "r", encoding="utf-8") as f:
                token = f.read().strip()
        except OSError as e:
            print("worker token file unreadable: %s" % e.__class__.__name__, file=sys.stderr)
    if not token:
        print("FLEET_WORKER_TOKEN / --token-file is empty", file=sys.stderr)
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
