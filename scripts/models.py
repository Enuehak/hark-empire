"""모델평가부: run OpenAI-compatible chat prompts, record latency, tokens and answers."""
import os
import time

import requests
from common import TASK, finish
from model_rate_limit import (
    MAX_COMPLETION_TOKENS,
    TokenBudget,
    post_with_budget,
    request_cost,
)

DEFAULT = ["What is 17*23? Answer with the number only.", "Translate to Korean: 'The build finished successfully.'",
           "Write a Python one-liner that reverses a string s.", "Name the capital of Australia in one word."]


def parse_models(value):
    """Comma-separated model list; blanks and duplicates dropped, order kept."""
    seen, out = set(), []
    for item in (value or "").split(","):
        item = item.strip()
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def parse_prompts(value):
    """One prompt per line; blank lines dropped, falls back to DEFAULT."""
    prompts = [line.strip() for line in (value or "").splitlines() if line.strip()]
    return prompts or list(DEFAULT)


def main():
    base = os.environ.get("BASE_URL", "").rstrip("/")
    models = parse_models(os.environ.get("MODEL", ""))
    key = os.environ.get("LLM_API_KEY", "")
    prompts = parse_prompts(os.environ.get("SHARD_TARGETS", ""))
    budget = TokenBudget(int(os.environ.get("MODEL_TPM") or 8000))
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    md, data = [], []
    stopped = False
    if not base or not models:
        md.append("ERROR: base_url and model inputs are required.")
    with requests.Session() as session:
        for model in models if base else []:
            md += [f"## {model}", "", "| # | latency ms | prompt tok | completion tok | answer |", "|---|---|---|---|---|"]
            for i, prompt in enumerate(prompts, 1):
                messages = ([{"role": "system", "content": TASK}] if TASK else []) + [{"role": "user", "content": prompt}]
                payload = {"model": model, "messages": messages, "max_tokens": MAX_COMPLETION_TOKENS}
                t0 = time.monotonic()
                row = {"model": model, "prompt": prompt}
                try:
                    r = post_with_budget(
                        lambda payload=payload: session.post(f"{base}/chat/completions", json=payload, headers=headers, timeout=120, allow_redirects=False),
                        budget, request_cost(messages),
                    )
                    row["http"] = r.status_code
                    stopped = r.status_code == 429
                    if 200 <= r.status_code < 300:
                        j = r.json()
                        choice = j["choices"][0]
                        answer = choice["message"]["content"]
                        if not isinstance(answer, str) or not answer.strip():
                            raise ValueError("missing text in completion")
                        if choice.get("finish_reason") in ("length", "content_filter"):
                            raise ValueError("incomplete completion")
                        row["answer"] = answer
                        u = j.get("usage") or {}
                        if not isinstance(u, dict):
                            u = {}
                        row["prompt_tokens"], row["completion_tokens"] = u.get("prompt_tokens"), u.get("completion_tokens")
                    else:
                        row["answer"] = r.text[:500]
                except (ValueError, requests.RequestException, KeyError, IndexError, TypeError) as e:
                    row["error"] = str(e)[:300]
                    row["answer"] = "ERROR " + row["error"]
                row["latency_ms"] = int((time.monotonic() - t0) * 1000)
                data.append(row)
                a = str(row.get("answer") or "").replace("\n", " ").replace("|", "\\|")[:160]
                md.append(f"| {i} | {row['latency_ms']} | {row.get('prompt_tokens')} | {row.get('completion_tokens')} | {a} |")
                if stopped:
                    md += ["", "Stopped after HTTP 429: retry limit reached or Retry-After exceeds the retry cap."]
                    break
            ok = [r for r in data if r["model"] == model and "error" not in r
                  and isinstance(r.get("http"), int) and 200 <= r["http"] < 300]
            if ok:
                md += ["", f"avg latency (including waits) {sum(r['latency_ms'] for r in ok)//len(ok)} ms over {len(ok)}/{len(prompts)} OK"]
            md.append("")
            if stopped:
                break
    finish("models", "모델평가부 Model eval", md, data)
    return int(stopped)


if __name__ == "__main__":
    raise SystemExit(main())


def ok_model_names_1838(rows):
    """Sorted unique model names with at least one HTTP 200 row and no error."""
    return sorted({str(r["model"]) for r in (rows or []) if isinstance(r, dict) and r.get("http") == 200 and "error" not in r and r.get("model")})


def pick_fallback_model_2005(models, failed=None, preferred=None):
    """Pick the next usable model: preferred first, else first non-failed.

    Pure helper: blanks and non-strings are ignored, names are stripped,
    duplicates keep only their first position, and ``failed`` names are
    skipped (compared after stripping). Returns ``None`` when no model
    remains, so callers can stop instead of retrying a dead model.
    """
    failed_set = {str(name).strip() for name in (failed or []) if isinstance(name, str) and name.strip()}
    seen, candidates = set(), []
    for name in models or []:
        if not isinstance(name, str):
            continue
        name = name.strip()
        if name and name not in seen:
            seen.add(name)
            candidates.append(name)
    if isinstance(preferred, str):
        preferred = preferred.strip()
        if preferred and preferred in seen and preferred not in failed_set:
            return preferred
    for name in candidates:
        if name not in failed_set:
            return name
    return None
