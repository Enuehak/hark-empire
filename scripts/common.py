import json, os, pathlib, re
OUT = pathlib.Path(os.environ.get("OUT_DIR", "out")); OUT.mkdir(parents=True, exist_ok=True)
TASK = os.environ.get("TASK", "").strip()
WORKER = os.environ.get("WORKER", "1")
TARGETS = [t.strip() for t in re.split(r"[\n,]+", os.environ.get("SHARD_TARGETS", "")) if t.strip()]
def finish(dept, title, md_lines, data):
    md = f"# {title} — worker {WORKER}\n\n**Task:** {TASK or '(none)'}\n\n**Targets:** {', '.join(TARGETS) or '(none)'}\n\n" + "\n".join(md_lines) + "\n"
    (OUT / "result.md").write_text(md)
    (OUT / "result.json").write_text(json.dumps({"department": dept, "worker": WORKER, "task": TASK, "targets": TARGETS, "results": data}, indent=2, ensure_ascii=False, default=str))
    s = os.environ.get("GITHUB_STEP_SUMMARY")
    if s:
        with open(s, "a") as f: f.write(md[:60000])
    print(md[:4000])
