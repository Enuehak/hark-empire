"""Split targets across up to 4 workers and clamp the timeout. Writes matrix + timeout to GITHUB_OUTPUT."""
import json
import os
import re

raw = os.environ.get("TARGETS", "") or ""
items = [t.strip() for t in re.split(r"[\n,]+", raw) if t.strip()]
if not items and os.environ.get("DEFAULT_TARGETS"):
    items = [t.strip() for t in re.split(r"[\n,]+", os.environ["DEFAULT_TARGETS"]) if t.strip()]
try:
    to = int(float(os.environ.get("TIMEOUT") or 20))
except (ValueError, OverflowError):
    to = 20
to = max(1, min(60, to))
n = max(1, min(4, len(items)))
shards = [{"worker": i + 1, "targets": "\n".join(items[i::n])} for i in range(n)]
with open(os.environ["GITHUB_OUTPUT"], "a") as f:
    f.write(f"matrix={json.dumps({'include': shards})}\n")
    f.write(f"timeout={to}\n")
    f.write(f"count={n}\n")
print(f"{len(items)} targets -> {n} worker(s), timeout {to}m")
