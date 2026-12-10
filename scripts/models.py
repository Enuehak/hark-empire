"""모델평가부: run prompts against an OpenAI-compatible /chat/completions endpoint; record latency, tokens, answers."""
import os, time, requests
from common import TASK, TARGETS, finish
BASE = os.environ.get("BASE_URL", "").rstrip("/"); MODELS = [m.strip() for m in os.environ.get("MODEL", "").split(",") if m.strip()]
KEY = os.environ.get("LLM_API_KEY", "")
DEFAULT = ["What is 17*23? Answer with the number only.", "Translate to Korean: 'The build finished successfully.'",
           "Write a Python one-liner that reverses a string s.", "Name the capital of Australia in one word."]
prompts = TARGETS or DEFAULT
md, data = [], []
if not BASE or not MODELS:
    md.append("ERROR: base_url and model inputs are required.")
for model in MODELS if BASE else []:
    md += [f"## {model}", "", "| # | latency ms | prompt tok | completion tok | answer |", "|---|---|---|---|---|"]
    for i, p in enumerate(prompts):
        msgs = ([{"role": "system", "content": TASK}] if TASK else []) + [{"role": "user", "content": p}]
        t0 = time.time(); row = {"model": model, "prompt": p}
        try:
            r = requests.post(f"{BASE}/chat/completions", json={"model": model, "messages": msgs, "max_tokens": 512},
                              headers={"Authorization": f"Bearer {KEY}"} if KEY else {}, timeout=120)
            row["latency_ms"] = int((time.time() - t0) * 1000); row["http"] = r.status_code; j = r.json()
            row["answer"] = j["choices"][0]["message"]["content"] if r.ok else str(j)[:500]
            u = j.get("usage") or {}; row["prompt_tokens"] = u.get("prompt_tokens"); row["completion_tokens"] = u.get("completion_tokens")
        except Exception as e:
            row["latency_ms"] = int((time.time() - t0) * 1000); row["error"] = str(e)[:300]; row["answer"] = "ERROR " + row["error"]
        data.append(row)
        a = (row.get("answer") or "").replace("\n", " ").replace("|", "\\|")[:160]
        md.append(f"| {i+1} | {row['latency_ms']} | {row.get('prompt_tokens')} | {row.get('completion_tokens')} | {a} |")
    ok = [r for r in data if r["model"] == model and "error" not in r and r.get("http") == 200]
    if ok: md += ["", f"avg latency {sum(r['latency_ms'] for r in ok)//len(ok)} ms over {len(ok)}/{len(prompts)} OK"]
    md.append("")
finish("models", "모델평가부 Model eval", md, data)
