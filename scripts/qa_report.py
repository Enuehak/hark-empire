import json

from common import OUT, finish

raw = json.loads((OUT / "qa_raw.json").read_text()) if (OUT / "qa_raw.json").exists() else {}
tests = raw.pop("_tests", []); md = []
p = sum(t["outcome"] == "passed" for t in tests); f = sum(t["outcome"] == "failed" for t in tests)
md.append(f"**pytest:** {p} passed, {f} failed\n")
for url, r in raw.items():
    md += [f"## {url}", f"- HTTP {r.get('status')} · load {r.get('load_ms')} ms · title: {r.get('title')!r}",
           f"- console errors: {len(r.get('console_errors', []))} · failed requests: {len(r.get('failed_requests', []))} · broken links: {len(r.get('broken_links', []))}"]
    for k in ("console_errors", "failed_requests", "broken_links", "expect_missing"):
        for v in r.get(k, [])[:10]: md.append(f"  - {k}: `{v}`")
    md.append("")
for t in tests:
    if t["outcome"] != "passed": md += [f"### FAIL {t['test']}", "```", t["error"][-800:], "```"]
md.append("Screenshots: artifact `shots/` (desktop + mobile, full page).")
finish("qa", "QA부 E2E", md, {"tests": tests, "pages": raw})
