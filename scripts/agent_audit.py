"""Auto agent · 블라인드 이종(異種) AI 감사 패널.

무엇을 하나
  - 앞선 두 UI 감사(데스크톱/모바일)와 27+ 엔드포인트 프로브가 **측정한 사실만** 모아
    익명 표면(A~E)으로 정리한다.
  - 서로 다른 계열의 무료 모델 여러 개에게 **각자 따로**(블라인드: 서로의 답을 못 봄)
    실사용 품질 0~100점과 감점 사유를 묻는다.
  - 중앙값·모델별 점수·감점 사유를 `out/audit-report.json`에 남기고, 감점을
    `ui_polish` / `fleet_deep_check` / `stability_perf_audit` / `gate_report` 중
    하나의 개선 큐 항목으로 바꿔 돌려준다 (govern/ops-requests/*.json → PR → governor_sync).

시크릿이 없어도 돈다: GitHub Models 는 워크플로의 GITHUB_TOKEN(models: read)만,
Pollinations 는 키가 필요 없다. OpenRouter/Kilo/NVIDIA 키가 리포 시크릿에 있으면
그 모델도 패널에 자동으로 들어오고, 없으면 조용히 빠진다.
"""
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from agent_code import json_of, text_of

ROOT = Path(os.environ.get("REPO_ROOT") or Path(__file__).resolve().parents[1]).resolve()
sys.path.insert(0, str(ROOT / "scripts"))
OUT = Path(os.environ.get("OUT_DIR", "out"))
OUT.mkdir(parents=True, exist_ok=True)

GH_MODELS = "https://models.github.ai/inference/chat/completions"
POLLINATIONS = "https://text.pollinations.ai/openai"
OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
KILO = "https://api.kilo.ai/api/openrouter/v1/chat/completions"
NVIDIA = "https://integrate.api.nvidia.com/v1/chat/completions"
UA = "hark-auto-agent-audit/1.0 (+github actions)"

SURFACE_ALIAS = {
    "home": "A · 첫 화면(채팅 홈)",
    "chat-new": "B · 새 대화 화면",
    "workers-ui": "C · 워커 현황판(사람용)",
    "workers-api": "D · 워커 현황판(데이터)",
    "pulse-api": "E · API 풀 상태",
    "mc-status": "F · 라이브 스튜디오 상태",
}

SYSTEM = (
    "당신은 사용자 관점의 블라인드 QA 심사위원입니다. 다른 심사위원의 의견은 보이지 않습니다. "
    "주어진 측정값만 근거로 삼고, 없는 것은 추측하지 않습니다. "
    "출력은 JSON 하나뿐입니다."
)

SCHEMA = """\
{"score": <0~100 정수>, "deductions": [{"item": "<짧은 항목>", "why": "<측정값 근거>", "fix": "<한 줄 개선안>"}],
 "strengths": ["<한 줄>"], "summary": "<두 문장 이내>"}"""


RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


def _is_timeout(exc) -> bool:
    """타임아웃은 재시도하지 않는다 — 90초를 세 번 기다리면 패널 한 자리가 4분을 먹는다."""
    reason = getattr(exc, "reason", None)
    return isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError) or "timed out" in str(exc)


def http_post(url, payload, headers, timeout=90, attempts=3, pause=1.0):
    """POST 한 번. 429·5xx·연결 오류 같은 일시 장애만 최대 attempts 회까지 짧게 쉬며 다시 시도한다.
    4xx(요청 자체의 문제)와 타임아웃은 바로 돌려준다. 어떤 경우에도 예외로 끝나지 않는다."""
    try:
        data = json.dumps(payload).encode()
    except (TypeError, ValueError) as e:
        return {"ok": False, "status": 0, "body": "", "ms": 0,
                "error": f"{type(e).__name__}: {str(e)[:120]}"}
    # 호출자가 준 값이 모양이 틀려도(None 헤더, float attempts, 음수 pause, 깨진 URL)
    # docstring 약속대로 예외 없이 오류 dict 로 끝나게 입구에서 정규화한다.
    try:
        headers = dict(headers) if headers else {}
    except (TypeError, ValueError):
        headers = {}
    # 문자열이 아닌 키(int·None)는 Request 가 capitalize() 에서 AttributeError 로
    # 죽고, CR/LF 가 든 키·값은 헤더 인젝션이 된다. 그런 항목만 버리고 나머지는
    # 살리며, 값은 문자열로 맞춰 실제 전송 단계에서 터지지 않게 한다.
    headers = {k: str(v) for k, v in headers.items()
               if isinstance(k, str) and k.strip() and ":" not in k
               and "\r" not in k and "\n" not in k
               and isinstance(v, (str, int, float))
               and "\r" not in str(v) and "\n" not in str(v)}
    try:
        attempts = int(attempts)
    except (TypeError, ValueError, OverflowError):
        attempts = 3
    try:
        pause = float(pause)
    except (TypeError, ValueError, OverflowError):
        pause = 1.0
    if not pause >= 0 or pause == float("inf"):  # 음수·nan·inf 는 time.sleep 이 거부한다
        pause = 0.0
    try:
        req = urllib.request.Request(url, data=data, method="POST",
                                     headers={"Content-Type": "application/json",
                                              "User-Agent": UA, **headers})
    except (TypeError, ValueError) as e:
        return {"ok": False, "status": 0, "body": "", "ms": 0,
                "error": f"{type(e).__name__}: {str(e)[:120]}"}
    result = None
    for attempt in range(max(1, attempts)):
        if attempt:
            time.sleep(pause * attempt)
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return {"ok": True, "status": r.status,
                        "body": r.read(200000).decode("utf-8", "replace"),
                        "ms": int((time.monotonic() - t0) * 1000)}
        except urllib.error.HTTPError as e:
            result = {"ok": False, "status": e.code, "body": "", "ms": 0, "error": f"HTTP {e.code}"}
            if e.code not in RETRY_STATUS:
                return result
        except Exception as e:  # noqa: BLE001
            result = {"ok": False, "status": 0, "body": "", "ms": 0,
                      "error": f"{type(e).__name__}: {str(e)[:120]}"}
            if _is_timeout(e):
                return result
    return result


def ask(vendor, model, messages, max_tokens=900, temperature=0.1):
    payload = {"model": model, "messages": messages, "max_tokens": max_tokens,
               "temperature": temperature}
    if vendor == "github":
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
        if not token:
            return {"ok": False, "error": "no GITHUB_TOKEN"}
        return http_post(GH_MODELS, payload, {"Authorization": "Bearer " + token})
    if vendor == "pollinations":
        payload["referrer"] = "hark-empire-auto-agent"
        return http_post(POLLINATIONS, payload, {})
    if vendor == "openrouter":
        key = os.environ.get("OPENROUTER_API_KEY") or ""
        if not key:
            return {"ok": False, "error": "no OPENROUTER_API_KEY"}
        return http_post(OPENROUTER, payload, {"Authorization": "Bearer " + key})
    if vendor == "kilo":
        key = os.environ.get("KILO_API_KEY") or ""
        if not key:
            return {"ok": False, "error": "no KILO_API_KEY"}
        return http_post(KILO, payload, {"Authorization": "Bearer " + key})
    if vendor == "nvidia":
        key = os.environ.get("NVIDIA_API_KEY") or ""
        if not key:
            return {"ok": False, "error": "no NVIDIA_API_KEY"}
        return http_post(NVIDIA, payload, {"Authorization": "Bearer " + key})
    return {"ok": False, "error": f"unknown vendor {vendor}"}


def github_catalog():
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not token:
        return []
    req = urllib.request.Request("https://models.github.ai/catalog/models",
                                 headers={"Authorization": "Bearer " + token,
                                          "Accept": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            data = json.loads(r.read(400000).decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return []
    if isinstance(data, dict):
        data = data.get("models") or data.get("data")
    rows = data if isinstance(data, list) else []
    ids = []
    for row in rows:
        mid = row.get("id") or row.get("name") if isinstance(row, dict) else row
        if isinstance(mid, str) and "/" in mid:
            ids.append(mid)
    return ids


def panel():
    """서로 다른 계열만, 무료 경로만. 키가 없는 벤더는 자동으로 빠진다."""
    cat = github_catalog()
    picked, families = [], set()
    for want in ("openai", "meta", "mistral", "mistralai", "cohere", "deepseek", "microsoft"):
        hit = next((m for m in cat if m.split("/")[0].lower().startswith(want)
                    and "embed" not in m.lower()), None)
        fam = want[:5]
        if hit and fam not in families:
            picked.append(("github", hit, hit.split("/")[0]))
            families.add(fam)
        if len(picked) >= 4:
            break
    if "pollinations" not in families:
        picked.append(("pollinations", "openai", "pollinations"))
        families.add("pollinations")
    if os.environ.get("OPENROUTER_API_KEY"):
        picked.append(("openrouter", os.environ.get("OPENROUTER_MODEL") or
                       "meta-llama/llama-3.3-70b-instruct:free", "openrouter"))
    if os.environ.get("KILO_API_KEY"):
        picked.append(("kilo", os.environ.get("KILO_MODEL") or "z-ai/glm-4.6:free", "kilo"))
    if os.environ.get("NVIDIA_API_KEY"):
        picked.append(("nvidia", os.environ.get("NVIDIA_MODEL") or
                       "nvidia/llama-3.3-nemotron-super-49b-v1", "nvidia"))
    return picked


def facts_from(ui, probe):
    rows = []
    probe = probe if isinstance(probe, dict) else {}
    ui = ui if isinstance(ui, dict) else {}
    probe_rows = [r for r in (probe.get("results") or [])
                  if isinstance(r, dict) and r.get("kind") == "http"]
    by_name = {r.get("name"): r for r in probe_rows}
    for name, alias in SURFACE_ALIAS.items():
        r = by_name.get(name)
        if not r:
            continue
        rows.append({
            "surface": alias,
            "http": r.get("status"),
            "answered_ok": r.get("ok"),
            "ttfb_ms": r.get("ms"),
            "budget_ms": r.get("budget_ms"),
            "within_budget": r.get("within_budget"),
            "expected_marker_found": r.get("expect_found"),
        })
    ui_facts = {}
    for view in ("desktop", "mobile"):
        v = (ui or {}).get(view) or {}
        if not v:
            continue
        ui_facts[view] = {
            "score": v.get("score"),
            "passed": v.get("passed"),
            "issues": (v.get("issues") or [])[:8],
            # agent_ui 는 검사 항목을 {"code": ...} 로 쓴다. 예전에 "name" 으로 읽어서
            # 콘솔 오류가 항상 0으로 집계됐으므로 두 키를 모두 받는다.
            "console_errors": sum(1 for c in (v.get("checks") or [])
                                  if isinstance(c, dict) and not c.get("ok")
                                  and "console" in str(c.get("code") or c.get("name") or "")),
        }
    # 회귀 평가셋: 단순 200이 아니라 "도구가 실제로 돌았나 · 기억을 회수하나 · 지연이 예산 안인가"
    tool = by_name.get("autoheal-tool") or {}
    mem = by_name.get("memory-hub") or {}
    slow = [r.get("name") for r in probe_rows
            if r.get("within_budget") is False
            and not str(r.get("name", "")).startswith("gh:")]
    reg = {
        "tool_execution": {"ok": bool(tool.get("ok")),
                           "note": "자동복구(autoheal) 응답이 healthy" if tool.get("ok") else "도구 실행 증거 없음"},
        "memory_recall": {"ok": bool(mem.get("expect_found")),
                          "note": "프롬프트 허브가 PROJECT-CONTEXT를 회수" if mem.get("expect_found")
                                  else "기억(PROJECT-CONTEXT) 회수 실패"},
        "latency": {"median_ms": (probe.get("latency_ms") or {}).get("median"),
                    "max_ms": (probe.get("latency_ms") or {}).get("max"),
                    "over_budget": slow[:10],
                    "ok": not slow},
    }
    reg["ok"] = reg["tool_execution"]["ok"] and reg["memory_recall"]["ok"] and reg["latency"]["ok"]
    return {"surfaces": rows, "ui_audit": ui_facts, "regression": reg,
            "probe_summary": {"up": probe.get("up"), "total": probe.get("total"),
                              "median_ms": (probe.get("latency_ms") or {}).get("median"),
                              "down": [r.get("name") for r in probe_rows
                                       if not r.get("ok")
                                       and not str(r.get("name", "")).startswith("gh:")]},
            "measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def prompt_for(facts):
    body = json.dumps(facts, ensure_ascii=False, indent=1)
    return (
        "다음은 한 웹 서비스에서 방금 측정한 값입니다. 브랜드·모델 이름은 가렸습니다(A~F).\n"
        "사용자 관점에서 '지금 이 서비스를 쓸 수 있는가'를 0~100점으로 냉정하게 평가하세요.\n"
        "- 100 = 즉시 쓰기 좋음(응답 빠름·오류 없음·화면 문제 없음)\n"
        "- 감점은 반드시 아래 측정값에 근거해야 합니다. 측정에 없는 추측은 감점 사유가 아닙니다.\n"
        "- `regression`은 회귀 평가셋입니다: tool_execution(도구 실행), memory_recall(기억 회수), "
        "latency(지연 예산). 이 중 실패한 항목은 반드시 감점에 넣으세요.\n"
        "- 감점 항목은 실행 가능한 한 줄 수정안과 함께 주세요. 최대 5개.\n\n"
        f"측정값:\n{body}\n\nJSON만 출력:\n{SCHEMA}"
    )


def normalize_deduction(d):
    item = str((d or {}).get("item") or "").strip()[:80]
    why = str((d or {}).get("why") or "").strip()[:160]
    fix = str((d or {}).get("fix") or "").strip()[:160]
    return {"item": item, "why": why, "fix": fix}


UI_WORDS = ("layout", "contrast", "overflow", "font", "spacing", "ui", "ux", "화면", "여백",
            "가독", "글자", "버튼", "컬러", "디자인", "margin", "padding", "viewport", "mobile")
FLEET_WORDS = ("latency", "slow", "timeout", "5xx", "503", "502", "down", "느리", "지연",
               "응답", "가용", "fail", "down")
STAB_WORDS = ("error", "traceback", "crash", "restart", "log", "안정", "오류", "재시작")


def route(deductions):
    """감점 → task_runner가 실제로 실행할 수 있는 종류 하나로."""
    text = " ".join(f"{d.get('item', '')} {d.get('why', '')}"
                     for d in (deductions or []) if isinstance(d, dict)).lower()
    if any(w in text for w in STAB_WORDS):
        return "stability_perf_audit"
    if any(w in text for w in FLEET_WORDS):
        return "fleet_deep_check"
    if any(w in text for w in UI_WORDS):
        return "ui_polish"
    return "ui_polish"


def score_of(obj):
    """한 모델의 답(dict)에서 0~100 정수 점수를 꺼낸다. 모양이 틀리면(bool·범위 밖·목록 아님) None."""
    if not isinstance(obj, dict) or not obj or isinstance(obj.get("score"), bool):
        return None
    deductions = obj.get("deductions", [])
    if not (isinstance(deductions, list) and all(isinstance(item, dict) for item in deductions)
            and isinstance(obj.get("strengths", []), list)):
        return None
    try:
        value = float(obj.get("score"))
    except (ValueError, TypeError, OverflowError):
        return None
    return int(value) if 0 <= value <= 100 else None


def merge_deductions(verdicts, limit=8):
    """감점 통합: 같은 항목은 계열별 1표로 세어서 표 많은 순(같으면 이름순)으로 최대 limit건."""
    merged = {}
    for v in verdicts:
        for d in v["deductions"]:
            key = re.sub(r"[\W_]+", " ", d["item"].lower()).strip()[:60]
            if not key:
                continue
            cur = merged.setdefault(key, {"item": d["item"], "why": d["why"], "fix": d["fix"],
                                          "votes": 0, "families": []})
            if v["family"] not in cur["families"]:
                cur["families"].append(v["family"])
                cur["votes"] += 1
            if not cur["fix"] and d["fix"]:
                cur["fix"] = d["fix"]
    return sorted(merged.values(), key=lambda x: (-x["votes"], x["item"]))[:limit]


def _write(path, text, append=False):
    """감사 결과 파일 쓰기. 패널 호출(느리고 되돌릴 수 없는 일)이 끝난 뒤의 디스크 오류가
    이미 모은 판정을 잃게 하지 않는다 — 경고만 남기고 계속한다."""
    try:
        with open(path, "a" if append else "w", encoding="utf-8") as fh:
            fh.write(text)
        return True
    except (OSError, ValueError) as exc:
        print(f"[warn] {path} not written: {type(exc).__name__}: {exc}")
        return False


def _panel_limit(value, default=6):
    """max_models 정규화. float·None·문자열은 슬라이스에서 TypeError 로 죽고,
    음수는 panel()[:-1] 처럼 의도와 달리 거의 전 모델을 호출하므로 입구에서 막는다."""
    if isinstance(value, bool):
        return default
    try:
        return max(0, int(value))
    except (TypeError, ValueError, OverflowError):
        return default


def _md_cell(text, limit):
    """모델이 쓴 감점 문구를 마크다운 표 셀에 안전하게 넣는다 — 파이프·줄바꿈이
    그대로 들어가면 표 열이 늘고 행이 쪼개진다."""
    return str(text)[:limit].replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def run_audit(ui, probe, max_models=6):
    facts = facts_from(ui or {}, probe or {})
    question = prompt_for(facts)
    calls, verdicts = [], []
    voted = set()
    for entry in panel()[:_panel_limit(max_models)]:
        if isinstance(entry, (str, bytes)):
            continue  # 길이 3 문자열이 (vendor, model, family)로 언팩되는 것을 막는다
        try:
            vendor, model, family = entry
        except (TypeError, ValueError):
            continue  # 모양이 틀린 패널 항목 하나가 감사 전체를 죽이지 않게
        if not all(isinstance(part, str) and part.strip()
                   for part in (vendor, model, family)):
            continue
        if family.casefold() in voted:
            continue
        try:
            res = ask(vendor, model, [{"role": "system", "content": SYSTEM},
                                      {"role": "user", "content": question}])
        except Exception as exc:  # noqa: BLE001 - 벤더 한 곳의 예외가 모은 판정을 잃게 하지 않는다
            res = {"ok": False, "error": type(exc).__name__}
        if not isinstance(res, dict):
            res = {"ok": False, "error": "invalid response"}
        obj = json_of(text_of(res))
        score = score_of(obj)
        calls.append({"vendor": vendor, "model": model, "family": family,
                      "ok": bool(obj) and score is not None, "status": res.get("status"),
                      "ms": res.get("ms"), "error": str(res.get("error") or "")[:80]})
        if score is not None:
            voted.add(family.casefold())
            verdicts.append({"family": family, "model": model, "score": score,
                             "deductions": [normalize_deduction(d)
                                            for d in (obj.get("deductions") or [])[:5]],
                             "strengths": [str(s)[:120] for s in (obj.get("strengths") or [])[:3]],
                             "summary": str(obj.get("summary") or "")[:240]})
    scores = [v["score"] for v in verdicts]
    median = round(statistics.median(scores)) if scores else None
    deductions = merge_deductions(verdicts)
    kind = route(deductions) if deductions else None
    actions = []
    if deductions:
        prompt = (f"블라인드 이종 AI 감사 패널(중앙값 {median}/100)이 실측으로 지적한 항목입니다. "
                  "기존 디자인·동작 토대는 유지하고, 고친 뒤 jake-agent의 마틸다 100점 게이트를 "
                  "통과시켜 주세요. 변경은 /ext-mcp patch 브리지 규칙을 따릅니다.\n\n"
                  + "\n".join(f"- {d['item']}: {d['why']} → {d['fix']}" for d in deductions[:6])
                  + f"\n\n측정 원본: {json.dumps(facts['ui_audit'], ensure_ascii=False)[:1200]}")
        actions.append({"kind": kind,
                        "title": f"[감사] 이종 AI {len(verdicts)}종 중앙값 {median}점 — 감점 {len(deductions)}건 정리",
                        "prompt": prompt,
                        "median": median, "votes": len(verdicts)})
    report = {
        "kind": "blind-audit",
        "generated": facts["measured_at"],
        "blind": True,
        "panel": calls,
        "panel_ok": len(verdicts),
        "verdicts": [{"family": v["family"], "score": v["score"],
                      "summary": v["summary"]} for v in verdicts],
        "median": median,
        "min": min(scores) if scores else None,
        "max": max(scores) if scores else None,
        "deductions": deductions,
        "actions": actions,
        "facts": facts,
    }
    _write(OUT / "audit-report.json", json.dumps(report, ensure_ascii=False, indent=1))
    lines = ["### 블라인드 이종 AI 감사", "",
             (f"- 패널 {len(verdicts)}/{len(calls)} 응답 · 중앙값 **{median}/100** "
             f"(최저 {report['min']} / 최고 {report['max']})"),
             "- 모델: " + ", ".join(f"{v['family']} {v['score']}" for v in verdicts)]
    if deductions:
        lines += ["", "| 감점 | 근거 | 수정안 | 표 |", "|---|---|---|---|"]
        for d in deductions[:8]:
            lines.append(f"| {_md_cell(d['item'], 40)} | {_md_cell(d['why'], 60)} "
                         f"| {_md_cell(d['fix'], 40)} | {d['votes']}/{len(verdicts)} |")
    _write(OUT / "audit-result.md", "\n".join(lines) + "\n")
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        _write(step, "\n".join(lines) + "\n", append=True)
    print("\n".join(lines))
    return report


def main():
    ui = {}
    for view, art in (("desktop", "ui-desktop"), ("mobile", "ui-mobile")):
        hits = sorted(Path("artifacts").glob(f"**/{art}/**/ui-report.json"))
        if hits:
            try:
                ui[view] = json.loads(hits[0].read_text())
            except (ValueError, OSError) as exc:
                print(f"[warn] {art} report unavailable: {exc}")
    probe = {}
    hits = sorted(Path("artifacts").glob("**/api-probe/**/probe-report.json"))
    if hits:
        try:
            probe = json.loads(hits[0].read_text())
        except (ValueError, OSError) as exc:
            print(f"[warn] probe report unavailable: {exc}")
    run_audit(ui, probe)


if __name__ == "__main__":
    main()
