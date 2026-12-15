import json
import os
import pathlib
import re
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


def finish(dept, title, md_lines, data):
    md = f"# {title} — worker {WORKER}\n\n**Task:** {TASK or '(none)'}\n\n**Targets:** {', '.join(TARGETS) or '(none)'}\n\n" + "\n".join(md_lines) + "\n"
    (OUT / "result.md").write_text(md)
    (OUT / "result.json").write_text(json.dumps({"department": dept, "worker": WORKER, "task": TASK, "targets": TARGETS, "results": data}, indent=2, ensure_ascii=False, default=str))
    s = os.environ.get("GITHUB_STEP_SUMMARY")
    if s:
        with open(s, "a") as f: f.write(md[:60000])
    print(md[:4000])
