"""정찰부: search the web (DuckDuckGo HTML) or crawl given URLs and make extractive summaries."""
import ipaddress
import re
import time
import urllib.parse

import requests
from bs4 import BeautifulSoup
from common import TARGETS, TASK, finish

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
MAX_PAGE_BYTES = 2_000_000
ERRORS = (requests.RequestException, ValueError, TypeError, AttributeError, KeyError)
def public_url(url):
    """True for http(s) URLs whose host is not localhost or a private/loopback/link-local address.
    Search results are untrusted: a result must not make the runner fetch its own metadata or LAN."""
    try: u = urllib.parse.urlparse(url); host = (u.hostname or "").lower()
    except (ValueError, AttributeError, TypeError): return False
    if u.scheme not in ("http", "https") or not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")): return False
    try: ip = ipaddress.ip_address(host)
    except ValueError: return True
    return ip.is_global
def read_capped(r, limit=MAX_PAGE_BYTES):
    """Body text, at most limit bytes: an endless or huge response cannot exhaust the worker."""
    chunks, size = [], 0
    for chunk in r.iter_content(65536):
        chunks.append(chunk); size += len(chunk)
        if size >= limit: break
    return b"".join(chunks)[:limit].decode(r.encoding or "utf-8", "replace")
def checked(r):
    """Refuse error pages and non-text bodies instead of summarising them as if they were the article."""
    if r.status_code >= 400: raise ValueError(f"HTTP {r.status_code}")
    ctype = (r.headers.get("content-type") or "").lower()
    if ctype and not any(k in ctype for k in ("html", "text", "xml")): raise ValueError(f"unsupported content type {ctype[:60]}")
    return r
def page_text(url):
    t0 = time.time(); r = checked(requests.get(url, headers=UA, timeout=20, stream=True))
    soup = BeautifulSoup(read_capped(r), "html.parser")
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
    return [s for _, _, s in top] or [s for s in sents[:n] if s.strip()]
def ddg(query, k=8):
    r = requests.post("https://html.duckduckgo.com/html/", data={"q": query}, headers=UA, timeout=20)
    if r.status_code != 200: raise ValueError(f"search HTTP {r.status_code}")  # 202 = bot challenge, not "0 results"
    soup = BeautifulSoup(checked(r).text, "html.parser"); out = []
    if k <= 0:
        return out
    for a in soup.select("a.result__a"):
        href = a.get("href", "").strip()
        if not href:
            continue
        try:
            parsed = urllib.parse.urlparse(href)
            if parsed.path.rstrip("/") == "/l" and parsed.hostname in (None, "duckduckgo.com", "html.duckduckgo.com"):
                # parse_qs has already decoded the wrapper; preserve escapes in the destination.
                href = urllib.parse.parse_qs(parsed.query).get("uddg", [""])[0]
                if not href or not urllib.parse.urlparse(href).hostname:
                    continue
        except ValueError:
            continue  # One malformed URL must not discard the rest of the search.
        snip = a.find_parent(class_="result")
        snip = snip.select_one(".result__snippet") if snip else None
        out.append({"title": a.get_text(" ", strip=True), "url": href,
                    "snippet": snip.get_text(" ", strip=True) if snip else ""})
        if len(out) >= k:
            break
    return out
def main():
    md, data = [], []
    for t in (TARGETS or [TASK or "GitHub Actions"]):
        if re.match(r"https?://", t):
            try:
                p = page_text(t); p["summary"] = summarize(p.pop("text"), TASK or p["title"])
                md += [f"## {p['title'] or t}", f"<{t}> — HTTP {p['status']}, {p['ms']} ms", ""] + [f"- {s}" for s in p["summary"]] + [""]
                data.append(p)
            except ERRORS as e:
                md += [f"## {t}", f"ERROR: {e}", ""]; data.append({"url": t, "error": str(e)})
        else:
            q = t; item = {"query": q, "results": []}
            try:
                res = ddg(q); md += [f"## Search: {q}", ""]
                for i, r in enumerate(res):
                    md.append(f"{i+1}. [{r['title']}]({r['url']}) — {r['snippet'][:200]}")
                    if i < 3 and not public_url(r["url"]): r["error"] = "skipped: not a public http(s) URL"
                    elif i < 3:
                        try:
                            p = page_text(r["url"]); r["summary"] = summarize(p["text"], TASK + " " + q, 4)
                            md += [f"   - {s[:300]}" for s in r["summary"]]
                        except ERRORS as e: r["error"] = str(e)
                if not res: md.append("(no results)")
                item["results"] = res; md.append("")
            except ERRORS as e:
                md += [f"## Search: {q}", f"ERROR: {e}", ""]; item["error"] = str(e)
            data.append(item)
    finish("research", "정찰부 Research", md, data)


if __name__ == "__main__":
    main()
