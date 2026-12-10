"""The dates that matter for every page, side by side, and the problems they show.

Per page: published (structured data), updated (structured data), the date printed on the page, the sitemap's
"last changed" date, and Google's side from Search Console: index status and the date Google last crawled it.

    python3 -m seo_audit gsc-load-index --file data/gsc/index-status-<date>.json
    python3 -m seo_audit dates            # writes data/page-dates.csv and data/date-issues.csv

The index-status JSON is saved by hand from Search Console's Page indexing report (it has no API; the URL Inspection
done by gsc-pull is the live alternative and wins over this file):
  {"pulled": "2026-04-08", "groups": {"Indexed": [[url, unix_seconds], ...],
                                      "Crawled - currently not indexed": [[url, unix_seconds], ...], ...}}
"""
import csv
import re
from collections import Counter
from datetime import date, datetime, timezone

from .clusters import cluster_for, path_of
from .site import ARTICLE_PREFIXES, SITE

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}
STALE_DAYS = 365          # not updated for a year: facts, prices and screenshots likely out of date
AGING_DAYS = 180
NOT_CRAWLED_DAYS = 60     # Google has not looked at the page for two months
BULK_SAME_DAY = 10        # this many pages "updated" on one day looks like a bulk save, not real edits

SCHEMA = """
CREATE TABLE IF NOT EXISTS gsc_index_status (
    url          TEXT PRIMARY KEY,
    status       TEXT NOT NULL,     -- 'Indexed' or the Page indexing reason, e.g. 'Crawled - currently not indexed'
    last_crawled TEXT,              -- date Google last crawled the URL (YYYY-MM-DD)
    pulled_at    TEXT,              -- the day we exported the report
    report_date  TEXT               -- the day Google last refreshed the report (it can lag by a week)
);
"""


def _report_date(path, d):
    """Google's 'last updated' date of the Page indexing report: from the export itself, else from the manual checks
    saved the same day (data/gsc/manual-checks-<date>.json, page_indexing.last_update)."""
    import json
    from pathlib import Path
    if d.get("report_updated"):
        return d["report_updated"]
    for f in sorted(Path(path).parent.glob("manual-checks-*.json"), reverse=True):
        m = json.loads(f.read_text(encoding="utf-8")).get("page_indexing", {}).get("last_update")
        if m:
            return m
    return None


def load_index_json(conn, path, log=print):
    import json
    d = json.load(open(path, encoding="utf-8"))
    conn.executescript(SCHEMA)
    if "report_date" not in [c[1] for c in conn.execute("PRAGMA table_info(gsc_index_status)")]:
        conn.execute("ALTER TABLE gsc_index_status ADD COLUMN report_date TEXT")
    rep = _report_date(path, d)
    n = Counter()
    for status, rows in d["groups"].items():
        for url, ts in rows:
            day = datetime.fromtimestamp(int(ts), timezone.utc).date().isoformat() if ts else None
            conn.execute("INSERT OR REPLACE INTO gsc_index_status (url, status, last_crawled, pulled_at, report_date) "
                         "VALUES (?,?,?,?,?)", (url, status, day, d.get("pulled"), rep))
            n[status] += 1
    conn.commit()
    for s, c in n.most_common():
        log(f"  {c:5d}  {s}")
    return sum(n.values())


def to_date(s):
    """ISO timestamps and 'January 28, 2025' both -> date; anything else -> None."""
    if not s:
        return None
    s = str(s).strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return date(*map(int, m.groups()))
    m = re.match(r"([A-Za-z]+)\.? (\d{1,2}),? (\d{4})", s)
    if m and m.group(1).lower() in MONTHS:
        return date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))
    return None


def _days(a, b):
    return (a - b).days if a and b else None


def page_issues(p, today, bulk_days, is_article):
    """List of (code, priority, plain-English finding) for one page row (dict)."""
    out = []
    pub, mod = p["published"], p["updated"]
    last = mod or pub
    if is_article and not pub:
        out.append(("no_published_date", "Medium", "No published date in the page's structured data."))
    if is_article and not mod:
        out.append(("no_updated_date", "Low", "No updated date in the page's structured data."))
    if pub and mod and mod < pub:
        out.append(("updated_before_published", "Medium", f"Updated date {mod} is before the published date {pub}."))
    age = _days(today, last)
    if is_article and age is not None and age > STALE_DAYS:
        out.append(("not_updated_12m", "High", f"Not updated for {age} days (last change {last})."))
    elif is_article and age is not None and age > AGING_DAYS:
        out.append(("not_updated_6m", "Medium", f"Not updated for {age} days (last change {last})."))
    if p["sitemap_lastmod"] and mod and p["sitemap_lastmod"] != mod:
        out.append(("sitemap_date_mismatch", "Low",
                    f"Sitemap says last changed {p['sitemap_lastmod']}, the page says {mod}."))
    if p["shown_on_page"] and mod and p["shown_on_page"] != mod:
        out.append(("shown_date_mismatch", "Medium",
                    f"The page shows {p['shown_on_page']} but its structured data says updated {mod}."))
    if mod and mod in bulk_days:
        out.append(("bulk_update_day", "Medium",
                    f"Updated on {mod}, the same day as {bulk_days[mod] - 1} other pages (a bulk save, not a real edit?)."))
    m = re.search(r"\b(20\d\d)\b", p["title"] or "")
    if m and int(m.group(1)) < today.year:
        out.append(("old_year_in_title", "High", f"The title still says {m.group(1)}: \"{p['title']}\"."))
    status, crawled = p["google_status"], p["google_last_crawled"]
    if status and status != "Indexed":
        out.append(("not_indexed", "High", f"In the sitemap but not in Google's index: {status}."))
    if not status:
        out.append(("google_status_unknown", "Low", "Not found in the Page indexing export (Google may not know it)."))
    cage = _days(today, crawled)
    if cage is not None and cage > NOT_CRAWLED_DAYS:
        out.append(("not_crawled_60d", "Medium", f"Google last crawled it {cage} days ago ({crawled})."))
    if crawled and mod and mod > crawled:
        out.append(("update_not_seen_by_google", "Medium",
                    f"Updated {mod}, after Google's last crawl on {crawled}: Google has not seen the change yet."))
    return out


def page_rows(conn, today=None):
    today = today or date.today()
    conn.executescript(SCHEMA)
    from .live import SCHEMA as LIVE_SCHEMA, is_indexed
    conn.executescript(LIVE_SCHEMA)
    # A live URL Inspection (same day as the build) wins over the Page indexing report, which is a snapshot.
    q = """SELECT p.url, p.sitemap_name, p.title, p.date_published, p.date_modified, p.date_visible,
                  p.date_updated_visible, p.sitemap_lastmod, p.author_name, p.word_count,
                  g.status, g.last_crawled, i.verdict, i.coverage, i.last_crawl_date
           FROM pages p LEFT JOIN gsc_index_status g ON g.url = p.url
                        LEFT JOIN gsc_inspection i ON i.url = p.url ORDER BY p.url"""
    rows = []
    for r in conn.execute(q):
        status, crawled, source = r[10], r[11], "report" if r[10] else ""
        if r[12]:
            status = "Indexed" if is_indexed(r[12]) else (r[13] or "").replace("Page is not indexed: ", "") or r[12]
            crawled, source = r[14] or crawled, "live"
        rows.append({"url": r[0], "sitemap": r[1], "title": r[2], "published": to_date(r[3]), "updated": to_date(r[4]),
                     "shown_on_page": to_date(r[6]) or to_date(r[5]), "sitemap_lastmod": to_date(r[7]),
                     "author": r[8], "words": r[9], "google_status": status, "google_last_crawled": to_date(crawled),
                     "google_source": source})
    per_day = Counter(r["updated"] for r in rows if r["updated"])
    bulk = {d: n for d, n in per_day.items() if n >= BULK_SAME_DAY}
    for r in rows:
        article = path_of(r["url"]).startswith(ARTICLE_PREFIXES)
        r["cluster"] = cluster_for(r["url"], r["sitemap"])[0]
        r["days_since_published"] = _days(today, r["published"])
        r["days_since_updated"] = _days(today, r["updated"] or r["published"])
        r["days_since_google_crawl"] = _days(today, r["google_last_crawled"])
        r["issues"] = page_issues(r, today, bulk, article)
    return rows, bulk


DATE_COLS = ["url", "cluster", "title", "author", "words", "published", "updated", "shown_on_page", "sitemap_lastmod",
             "google_status", "google_last_crawled", "google_source", "days_since_published", "days_since_updated",
             "days_since_google_crawl", "issue_codes"]


def write_csvs(conn, out_dir, today=None):
    rows, bulk = page_rows(conn, today)
    with open(out_dir / "page-dates.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=DATE_COLS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "url": r["url"], "issue_codes": "; ".join(c for c, _, _ in r["issues"])})
    n = 0
    with open(out_dir / "date-issues.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["priority", "issue", "url", "cluster", "what_we_found"])
        order = {"High": 0, "Medium": 1, "Low": 2}
        flat = sorted(((p, c, r["url"], r["cluster"], t) for r in rows for c, p, t in r["issues"]),
                      key=lambda x: (order[x[0]], x[1], x[2]))
        for row in flat:
            w.writerow([row[0], row[1], row[2].replace(SITE, ""), row[3], row[4]])
            n += 1
    return len(rows), n, bulk
