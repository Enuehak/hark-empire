import json
import os
import pathlib
import re

import pytest

OUT = pathlib.Path(os.environ.get("OUT_DIR", "out")); (OUT / "shots").mkdir(parents=True, exist_ok=True)
URLS = [t.strip() for t in re.split(r"[\n,]+", os.environ.get("SHARD_TARGETS", "")) if t.strip()]
EXPECT = [l.split(":", 1)[1].strip() for l in os.environ.get("TASK", "").splitlines() if l.lower().startswith("expect:")]
RESULTS = {}
def pytest_generate_tests(metafunc):
    if "url" in metafunc.fixturenames: metafunc.parametrize("url", URLS or ["https://example.com"])
@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(); yield b; b.close()
@pytest.fixture
def record():
    def _r(url, key, val): RESULTS.setdefault(url, {})[key] = val
    return _r
def pytest_runtest_logreport(report):
    if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
        RESULTS.setdefault("_tests", []).append({"test": report.nodeid, "outcome": report.outcome, "error": str(report.longrepr)[-1500:] if report.failed else ""})
def pytest_sessionfinish(session, exitstatus):
    (OUT / "qa_raw.json").write_text(json.dumps(RESULTS, indent=2, default=str))
