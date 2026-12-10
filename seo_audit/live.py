"""Live Search Console checks made on the day the workbook is built, so the fix list never rests on an old snapshot.

    seo-audit gsc-pull                                  # writes data/gsc/checks-<date>.json through the API and loads it
    seo-audit gsc-load-live --file data/gsc/checks-<date>.json

The file holds two things (docs/data-files.md):
  insp: {page: {"fields": {...}, "at": <ISO time>}}   live URL Inspection per page (from the API)
  perf: {"<page>|before": {"totals": [clicks, impressions, position], "rows": [[query, clicks, impressions, position], ...],
        "at": ...}, "<page>|after": ...}   every search Google showed the page for, before and after the drop
  <page> is a full address or a path on the site.

Why: Google's Page indexing report is a snapshot that can lag by days, so a page it lists as "not indexed" may
already be back in Google. A page is only called "not in Google" when a live URL Inspection says so.

Tables:
  gsc_inspection(url, verdict, coverage, last_crawl, last_crawl_date, crawled_as, crawl_allowed, page_fetch,
                 indexing_allowed, user_canonical, google_canonical, referring_pages, sitemaps, inspected_at)
  gsc_queries rows with period 'before' / 'after' (same table as the other per-page searches)
  gsc_page_window(url, period, clicks, impressions, position, exact, pulled_at)   page totals as Google reports them
"""
import json
from datetime import datetime

from .site import PERIODS, SITE

WINDOWS = {pid: (pid, PERIODS[pid][0].isoformat(), PERIODS[pid][1].isoformat()) for pid in ("before", "after")}
FIELDS = ["verdict", "coverage", "last_crawl", "crawled_as", "crawl_allowed", "page_fetch", "indexing_allowed",
          "user_canonical", "google_canonical", "referring_pages", "sitemaps"]


def _url(p):
    return p if p.startswith("http") else SITE + p

SCHEMA = """
CREATE TABLE IF NOT EXISTS gsc_inspection (url TEXT PRIMARY KEY, verdict TEXT, coverage TEXT, last_crawl TEXT,
    last_crawl_date TEXT, crawled_as TEXT, crawl_allowed TEXT, page_fetch TEXT, indexing_allowed TEXT,
    user_canonical TEXT, google_canonical TEXT, referring_pages TEXT, sitemaps TEXT, inspected_at TEXT);
CREATE TABLE IF NOT EXISTS gsc_page_window (url TEXT, period TEXT, clicks INTEGER, impressions INTEGER, position REAL,
    exact INTEGER, pulled_at TEXT, PRIMARY KEY (url, period));
"""

def is_indexed(verdict):
    return verdict.startswith("URL is on Google")


def _num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def load_live(conn, path, log=print):
    from pathlib import Path
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    conn.executescript(SCHEMA)
    n_i = n_q = n_w = 0
    for p, r in d.get("insp", {}).items():
        if r.get("err") or not r.get("fields"):
            continue
        api = r["fields"]
        f = {k: api.get(k) or "" for k in FIELDS}
        crawl_day = api.get("last_crawl_date")
        cols = ["url", *f, "last_crawl_date", "inspected_at"]
        vals = [_url(p), *f.values(), crawl_day, r.get("at")]
        conn.execute(f"INSERT OR REPLACE INTO gsc_inspection ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
        n_i += 1
    for key, r in d.get("perf", {}).items():
        if r.get("err"):
            continue
        p, w = key.rsplit("|", 1)
        if w not in WINDOWS:
            continue
        period, s, e = WINDOWS[w]
        url = _url(p)
        conn.execute("DELETE FROM gsc_queries WHERE url=? AND period=?", (url, period))
        for q, c, i, pos in r.get("rows", []):
            conn.execute("INSERT OR REPLACE INTO gsc_queries (url, period, country, query, clicks, impressions, ctr, position, "
                         "start_date, end_date, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (url, period, "all", q, int(_num(c) or 0), int(_num(i) or 0), None, _num(pos), s, e, r.get("at")))
            n_q += 1
        if not r.get("totals"):
            continue
        c, i, pos = r["totals"]
        exact = 1
        conn.execute("INSERT OR REPLACE INTO gsc_page_window VALUES (?,?,?,?,?,?,?)", (url, period, c, i, pos, exact, r.get("at")))
        n_w += 1
    conn.commit()
    log(f"  {n_i:5d}  pages inspected live\n  {n_w:5d}  page windows\n  {n_q:5d}  page searches (before / after the drop)")
    return n_i, n_w, n_q


def inspected(conn):
    """{url: row dict} of the live inspections, or {} when none were loaded."""
    try:
        cur = conn.execute("SELECT * FROM gsc_inspection")
    except Exception:
        return {}
    cols = [c[0] for c in cur.description]
    return {r[0]: dict(zip(cols, r)) for r in cur.fetchall()}


def when(row):
    """'9 Apr 2026' for an inspection row (the day it was checked)."""
    try:
        d = datetime.fromisoformat(row["inspected_at"].replace("Z", "+00:00"))
        return f"{d.day} {d:%b %Y}"                      # not %-d: that fails on Windows
    except Exception:
        return ""
