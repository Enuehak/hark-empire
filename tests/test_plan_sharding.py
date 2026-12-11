"""Unit tests for the workflow plan sharding (dept-* fan-out)."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_plan(tmp_path, targets, timeout=""):
    out = tmp_path / "gh_output"
    out.write_text("")
    env = {**os.environ, "TARGETS": targets, "TIMEOUT": timeout, "GITHUB_OUTPUT": str(out)}
    subprocess.run([sys.executable, str(ROOT / "scripts/plan.py")], check=True, env=env,
                   capture_output=True, text=True)
    values = dict(line.split("=", 1) for line in out.read_text().splitlines() if "=" in line)
    return values


def test_single_target_makes_one_worker(tmp_path):
    v = run_plan(tmp_path, "https://example.com")
    assert v["count"] == "1"
    matrix = json.loads(v["matrix"])
    assert len(matrix["include"]) == 1
    assert matrix["include"][0]["targets"] == "https://example.com"


def test_four_targets_make_four_workers(tmp_path):
    v = run_plan(tmp_path, "a\nb\nc\nd")
    assert v["count"] == "4"
    assert len(json.loads(v["matrix"])["include"]) == 4


def test_timeout_is_clamped(tmp_path):
    assert run_plan(tmp_path, "a", "99")["timeout"] == "60"
    assert run_plan(tmp_path, "a", "0")["timeout"] == "1"
    assert run_plan(tmp_path, "a", "junk")["timeout"] == "20"
