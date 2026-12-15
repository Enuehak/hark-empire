"""정찰부: search the web (DuckDuckGo HTML) or crawl given URLs and make extractive summaries."""
import re
import time
import urllib.parse

import requests
from bs4 import BeautifulSoup
from common import TARGETS, TASK, finish

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
def page_text(url):
    t0 = time.time(); r = requests.get(url, headers=UA, timeout=20)
    soup = BeautifulSoup(r.text, "html.parser")
    for s in soup(["script", "style", "noscript", "nav", "footer", "header", "svg"]): s.decompose()
    title = (soup.title.string or "").strip() if soup.title else ""
    heads = [h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2", "h3"])][:12]
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    return {"url": url, "status": r.status_code, "ms": int((time.time() - t0) * 1000), "title": title, "headings": heads, "text": text}
def summarize(text, query, n=6):
    sents = re.split(r"(?<=[.!?。다])\s+", text)
    words = {w.lower() for w in re.findall(r"\w{3,}", query)}
    scored = sorted(((sum(w in s.lower() for w in words), i, s) for i, s in enumerate(sents) if 40 < len(s) < 400), key=lambda x: (-x[0], x[1]))
    top = sorted(scored[:n], key=lambda x: x[1])
    return [s for _, _, s in top] or sents[:n]
def ddg(query, k=8):
    r = requests.post("https://html.duckduckgo.com/html/", data={"q": query}, headers=UA, timeout=20)
    soup = BeautifulSoup(r.text, "html.parser"); out = []
    for a in soup.select("a.result__a")[:k]:
        href = a.get("href", "")
        if "uddg=" in href: href = urllib.parse.unquote(urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg", [href])[0])
        snip = a.find_parent(class_="result")
        snip = snip.select_one(".result__snippet").get_text(" ", strip=True) if snip and snip.select_one(".result__snippet") else ""
        out.append({"title": a.get_text(" ", strip=True), "url": href, "snippet": snip})
    return out
md, data = [], []
for t in (TARGETS or [TASK or "GitHub Actions"]):
    if re.match(r"https?://", t):
        try:
            p = page_text(t); p["summary"] = summarize(p.pop("text"), TASK or p["title"])
            md += [f"## {p['title'] or t}", f"<{t}> — HTTP {p['status']}, {p['ms']} ms", ""] + [f"- {s}" for s in p["summary"]] + [""]
            data.append(p)
        except (requests.RequestException, ValueError, TypeError, AttributeError, KeyError) as e:
            md += [f"## {t}", f"ERROR: {e}", ""]; data.append({"url": t, "error": str(e)})
    else:
        q = t; item = {"query": q, "results": []}
        try:
            res = ddg(q); md += [f"## Search: {q}", ""]
            for i, r in enumerate(res):
                md.append(f"{i+1}. [{r['title']}]({r['url']}) — {r['snippet'][:200]}")
                if i < 3:
                    try:
                        p = page_text(r["url"]); r["summary"] = summarize(p["text"], TASK + " " + q, 4)
                        md += [f"   - {s[:300]}" for s in r["summary"]]
                    except (requests.RequestException, ValueError, TypeError, AttributeError, KeyError) as e: r["error"] = str(e)
            item["results"] = res; md.append("")
        except (requests.RequestException, ValueError, TypeError, AttributeError, KeyError) as e:
            md += [f"## Search: {q}", f"ERROR: {e}", ""]; item["error"] = str(e)
        data.append(item)
finish("research", "정찰부 Research", md, data)
