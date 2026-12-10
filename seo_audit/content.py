"""Save the readable text of pages (no HTML) so their content can be checked without fetching again.

Text comes from Jina Reader (https://r.jina.ai, free, no key: 20 pages a minute), which returns the main
content as clean Markdown with menus removed. If Jina fails for a page, our own reader is used instead.
Text is kept for 30 days: pages change, so an older copy is read again on the next run.
"""
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup

from .fetcher import fetch

KEEP_DAYS = 30            # page content changes; re-read after a month
JINA = "https://r.jina.ai/"
JINA_GAP = 3.2            # seconds between calls: stays under the free limit of 20 a minute
DROP_TAGS = ["script", "style", "noscript", "svg", "nav", "header", "footer", "form", "iframe", "template"]


def _sq(s):
    return re.sub(r"\s+", " ", s or "").strip()


def outline_from_markdown(md):
    """'## Heading' lines -> 'H2: Heading' lines (H2-H4 only)."""
    out = []
    for line in md.splitlines():
        m = re.match(r"^(#{2,4})\s+(.*\S)", line)
        if m:
            out.append(f"H{len(m.group(1))}: {m.group(2).strip('*_ ')}")
    return "\n".join(out)


def page_text(html):
    """Fallback reader: title, H1, meta description, H2/H3 outline and main body text from HTML."""
    s = BeautifulSoup(html, "lxml")
    m = s.find("meta", attrs={"name": "description"})
    out = {
        "title": _sq(s.title.get_text(" ") if s.title else ""),
        "meta_description": _sq(m.get("content") if m else ""),
        "h1": " | ".join(t for t in (_sq(h.get_text(" ")) for h in s.find_all("h1")) if t),
        "outline": "\n".join(f"{h.name.upper()}: {t}" for h in s.find_all(["h2", "h3"])
                             if (t := _sq(h.get_text(" ")))),
    }
    for t in s(DROP_TAGS):
        t.decompose()
    body = s.find("main") or s.body
    out["text"] = _sq(body.get_text(" ")) if body else ""
    out["words"] = len(out["text"].split())
    return out


def read_with_jina(url, timeout=90):
    req = urllib.request.Request(JINA + url, headers={
        "Accept": "application/json", "X-Retain-Images": "none",
        "X-Remove-Selector": "nav, header, footer", "User-Agent": "seo-audit/1.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.load(r)["data"]
            md = d.get("content") or ""
            return {"http_status": d.get("httpStatus") or 200, "final_url": d.get("finalUrl") or url,
                    "title": d.get("title"), "meta_description": d.get("description"),
                    "outline": outline_from_markdown(md), "text": md, "words": len(md.split()), "source": "jina"}
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(30)
                continue
            return None
        except (OSError, ValueError, KeyError):
            if attempt < 2:
                time.sleep(5)
                continue
            return None


def read_one(url):
    row = read_with_jina(url)
    if not row or row["http_status"] != 200 or row["words"] < 30:
        r = fetch(url)
        row = {"http_status": r.status, "final_url": r.final_url, "source": "own"}
        if r.status == 200 and r.body:
            row.update(page_text(r.body))
    row["url"] = url
    row["read_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return row


def read_texts(conn, urls, refresh=False, workers=4, log=print):
    """Read pages not saved in the last KEEP_DAYS. Calls start at most one per JINA_GAP seconds (free limit),
    with up to `workers` in flight, because Jina takes 10-30 s to answer each one."""
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed
    cutoff = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    fresh = {u for (u,) in conn.execute("SELECT url FROM page_text WHERE read_at >= ? AND http_status = 200",
                                        (cutoff,))}
    todo = [u for u in dict.fromkeys(urls) if refresh or u not in fresh]
    log(f"pages to read: {len(todo)} (already saved and fresh, reused: {len(set(urls)) - len(todo)})")
    lock, last = threading.Lock(), [0.0]

    def paced(u):
        with lock:
            wait = last[0] + JINA_GAP - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            last[0] = time.monotonic()
        return read_one(u)

    with ThreadPoolExecutor(workers) as ex:
        for i, fut in enumerate(as_completed([ex.submit(paced, u) for u in todo]), 1):
            row = fut.result()
            cols = list(row)
            conn.execute(f"INSERT OR REPLACE INTO page_text ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                         [row[c] for c in cols])
            conn.commit()
            if i % 10 == 0 or i == len(todo):
                log(f"  {i}/{len(todo)}")
    return len(todo)


def focus_urls(conn, extra_file=None):
    """URLs to read: those in a CSV with a 'url' column, else every page whose text is not stored yet."""
    if extra_file:
        import csv
        with open(extra_file, newline="", encoding="utf-8-sig") as fh:
            urls = [r["url"] for r in csv.DictReader(fh) if r.get("url")]
    else:
        urls = [u for (u,) in conn.execute("SELECT url FROM pages WHERE url NOT IN (SELECT url FROM page_text) ORDER BY url")]
    return list(dict.fromkeys(urls))
