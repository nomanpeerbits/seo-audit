"""Load every Search Console file in data/gsc/ into the database, so all checks and the report read one place.
Safe to run again: rows are replaced, never doubled. The newest file of each kind wins. File formats: docs/data-files.md.

    seo-audit gsc-load-all              # every known file in data/gsc/ (gsc-pull runs this for you)
    seo-audit text-from-html            # page_text from the HTML the crawl already saved (no new fetch)

Files written by gsc-pull (the official API):  daily-, pages-, queries-, page-queries-, checks- (see live.py)
Files you can save by hand (no API exists):     genai-report-, crawl-stats-

Tables (on top of db.py's gsc_page_metrics / gsc_queries / gsc_index_status):
  gsc_daily(country, day, clicks, impressions, ctr, position)          16 months, all countries (+ the focus country)
  gsc_site_queries(period, start_date, end_date, query, ...)           top searches of the whole site per window
  gsc_genai_daily(day, clicks, impressions, ctr)                       Google AI answers numbers, if saved
  gsc_genai_pages(period, start_date, end_date, url, ...)              pages shown in AI answers per window, if saved
  gsc_crawl_daily(host, day, requests, avg_ms)                         Crawl stats per host, if saved
  gsc_crawl_examples(url, day, response)                               Crawl stats example URLs on the other host, if saved
"""
import gzip
import json
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS gsc_daily (country TEXT, day TEXT, clicks INTEGER, impressions INTEGER, ctr REAL,
    position REAL, pulled_at TEXT, PRIMARY KEY (country, day));
CREATE TABLE IF NOT EXISTS gsc_site_queries (period TEXT, start_date TEXT, end_date TEXT, query TEXT, clicks INTEGER,
    impressions INTEGER, ctr REAL, position REAL, pulled_at TEXT, PRIMARY KEY (period, query));
CREATE TABLE IF NOT EXISTS gsc_genai_daily (day TEXT PRIMARY KEY, clicks INTEGER, impressions INTEGER, ctr REAL,
    pulled_at TEXT);
CREATE TABLE IF NOT EXISTS gsc_genai_pages (period TEXT, start_date TEXT, end_date TEXT, url TEXT, clicks INTEGER,
    impressions INTEGER, ctr REAL, pulled_at TEXT, PRIMARY KEY (period, url));
CREATE TABLE IF NOT EXISTS gsc_crawl_daily (host TEXT, day TEXT, requests INTEGER, avg_ms INTEGER, pulled_at TEXT,
    PRIMARY KEY (host, day));
CREATE TABLE IF NOT EXISTS gsc_crawl_examples (url TEXT, day TEXT, response TEXT, pulled_at TEXT,
    PRIMARY KEY (url, response));
"""


def _iso(yyyymmdd):
    s = str(yyyymmdd)
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else s


def _latest(gsc_dir, prefix):
    files = sorted(gsc_dir.glob(f"{prefix}-*.json"))
    return files[-1] if files else None


def load_all(conn, gsc_dir, log=print):
    conn.executescript(SCHEMA)
    counts = {}
    rep = lambda table, cols, rows: conn.executemany(  # noqa: E731
        f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", rows)

    f = _latest(gsc_dir, "daily")
    if f:
        d = json.loads(f.read_text())
        rows = [(c, r["d"], r.get("c", 0), r.get("i", 0), r.get("ctr"), r.get("p"), d["pulled"])
                for c, series in d.items() if isinstance(series, list) for r in series]
        rep("gsc_daily", ["country", "day", "clicks", "impressions", "ctr", "position", "pulled_at"], rows)
        counts["gsc_daily"] = len(rows)

    f = _latest(gsc_dir, "pages")
    if f:
        d = json.loads(f.read_text())
        rows = [(r["u"], name, _iso(w["start"]), _iso(w["end"]), r.get("c", 0), r.get("i", 0), r.get("ctr"),
                 r.get("p"), None, d["pulled"]) for name, w in d["windows"].items() for r in w["rows"]]
        rep("gsc_page_metrics", ["url", "period", "start_date", "end_date", "clicks", "impressions", "ctr",
                                 "position", "top_query", "fetched_at"], rows)
        counts["gsc_page_metrics"] = len(rows)

    f = _latest(gsc_dir, "queries")
    if f:
        d = json.loads(f.read_text())
        rows = [(name, _iso(w["start"]), _iso(w["end"]), r["q"], r.get("c", 0), r.get("i", 0), r.get("ctr"),
                 r.get("p"), d["pulled"]) for name, w in d["windows"].items() for r in w["rows"]]
        rep("gsc_site_queries", ["period", "start_date", "end_date", "query", "clicks", "impressions", "ctr",
                                 "position", "pulled_at"], rows)
        counts["gsc_site_queries"] = len(rows)

    f = _latest(gsc_dir, "genai-report")
    if f:
        d = json.loads(f.read_text())
        rows = [(r["d"], r.get("c", 0), r.get("i", 0), r.get("ctr"), d["pulled"]) for r in d["daily"]]
        rep("gsc_genai_daily", ["day", "clicks", "impressions", "ctr", "pulled_at"], rows)
        counts["gsc_genai_daily"] = len(rows)
        rows = [(name, _iso(w["start"]), _iso(w["end"]), r["u"], r.get("c", 0), r.get("i", 0), r.get("ctr"),
                 d["pulled"]) for name, w in d["pages"].items() for r in w["rows"]]
        rep("gsc_genai_pages", ["period", "start_date", "end_date", "url", "clicks", "impressions", "ctr",
                                "pulled_at"], rows)
        counts["gsc_genai_pages"] = len(rows)

    f = _latest(gsc_dir, "crawl-stats")
    if f:
        d = json.loads(f.read_text())
        rows = [("(all hosts)", r["d"], r["req"], r.get("ms"), d["pulled"]) for r in d["all_hosts_daily"]]
        rows += [(h, r["d"], r["req"], r.get("ms"), d["pulled"]) for h, rs in d.get("host_daily", {}).items() for r in rs]
        rep("gsc_crawl_daily", ["host", "day", "requests", "avg_ms", "pulled_at"], rows)
        counts["gsc_crawl_daily"] = len(rows)
        rows = [(u, day, "OK (200)", d["pulled"]) for u, day in d.get("other_host_200_examples", []) if u]
        rep("gsc_crawl_examples", ["url", "day", "response", "pulled_at"], rows)
        counts["gsc_crawl_examples"] = len(rows)

    f = _latest(gsc_dir, "page-queries")
    if f:
        d = json.loads(f.read_text())
        s, e = _iso(d["start"]), _iso(d["end"])
        rows = [(path if path.startswith("http") else d["site"].rstrip("/") + path, d["period"], "all", q["q"],
                 q.get("c", 0), q.get("i", 0), None,
                 q.get("p"), s, e, d["pulled"]) for path, qs in d["pages"].items() for q in qs if q.get("q")]
        rep("gsc_queries", ["url", "period", "country", "query", "clicks", "impressions", "ctr", "position",
                            "start_date", "end_date", "fetched_at"], rows)
        counts["gsc_queries"] = len(rows)

    conn.commit()
    for t, n in counts.items():
        log(f"  {n:7d}  {t}")
    return counts


def text_from_html(conn, log=print):
    """Fill page_text from page_html (already fetched by the crawl): no network, nothing paid for twice."""
    from .content import page_text
    n = 0
    for url, status, final, blob in conn.execute(
            "SELECT url, http_status, final_url, html_gz FROM page_html WHERE html_gz IS NOT NULL").fetchall():
        row = page_text(gzip.decompress(blob).decode("utf-8", "replace"))
        row.update(url=url, http_status=status, final_url=final, source="own-from-crawl",
                   read_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        cols = list(row)
        conn.execute(f"INSERT OR REPLACE INTO page_text ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                     [row[c] for c in cols])
        n += 1
    conn.commit()
    log(f"page_text filled for {n} pages from the saved HTML")
    return n
