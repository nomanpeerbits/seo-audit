"""Internal links: every link from our pages to our own site, and what each target answers today.

    python3 -m seo_audit links      # -> tables page_links, link_targets; data/internal-link-issues.csv

Links are read from the saved HTML (page_html, kept by the crawl), so no page is fetched twice. Each unique target
is then asked once, without following redirects (verify.trace records every hop). A link to a URL that redirects
or is broken wastes crawl and passes less value: the link should point straight at the final live URL.
"""
import csv
import gzip
import time
import urllib.parse

from bs4 import BeautifulSoup

from .site import ALT_HOST, MAIN_HOST, SITE
from .verify import trace

HOSTS = {MAIN_HOST, ALT_HOST}
SCHEMA = """
CREATE TABLE IF NOT EXISTS page_links (source TEXT, target TEXT, anchor TEXT, in_main INTEGER, nofollow INTEGER);
CREATE INDEX IF NOT EXISTS idx_page_links_target ON page_links(target);
CREATE TABLE IF NOT EXISTS link_targets (target TEXT PRIMARY KEY, first_status INTEGER, hops INTEGER,
    final_status INTEGER, final_url TEXT, checked_at TEXT);
"""


def norm(href, base):
    u = urllib.parse.urljoin(base, href.strip())
    p = urllib.parse.urlsplit(u)
    if p.scheme not in ("http", "https") or p.hostname not in HOSTS:
        return None
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path or "/", p.query, ""))   # drop #fragment


def extract_links(conn, log=print):
    conn.executescript(SCHEMA)
    conn.execute("DELETE FROM page_links")
    n = 0
    for url, blob in conn.execute("SELECT url, html_gz FROM page_html WHERE html_gz IS NOT NULL").fetchall():
        s = BeautifulSoup(gzip.decompress(blob).decode("utf-8", "replace"), "lxml")
        main = s.find("main") or s.find("article")
        main_links = set(id(a) for a in main.find_all("a", href=True)) if main else set()
        rows = []
        for a in s.find_all("a", href=True):
            t = norm(a["href"], url)
            if t:
                rows.append((url, t, " ".join(a.get_text(" ").split())[:120], int(id(a) in main_links),
                             int("nofollow" in (a.get("rel") or []))))
        conn.executemany("INSERT INTO page_links VALUES (?,?,?,?,?)", rows)
        n += len(rows)
    conn.commit()
    log(f"internal links: {n}, unique targets: "
        f"{conn.execute('SELECT COUNT(DISTINCT target) FROM page_links').fetchone()[0]}")


def check_targets(conn, gap=0.3, log=print):
    from datetime import datetime, timezone
    todo = [t for (t,) in conn.execute(
        "SELECT DISTINCT target FROM page_links WHERE target NOT IN (SELECT target FROM link_targets)")]
    log(f"targets to check: {len(todo)}")
    for i, t in enumerate(todo, 1):
        hops, _, _ = trace(t, "browser")
        conn.execute("INSERT OR REPLACE INTO link_targets VALUES (?,?,?,?,?,?)",
                     (t, hops[0][0], len(hops) - 1, hops[-1][0], hops[-1][1],
                      datetime.now(timezone.utc).isoformat(timespec="seconds")))
        if i % 100 == 0:
            conn.commit()
            log(f"  {i}/{len(todo)}")
        time.sleep(gap)
    conn.commit()


def write_issues(conn, out_dir):
    q = """SELECT t.first_status, t.final_status, t.hops, l.target, t.final_url, COUNT(*) AS links,
                  COUNT(DISTINCT l.source) AS pages, SUM(l.in_main) AS in_main,
                  GROUP_CONCAT(DISTINCT l.source) AS sources
           FROM page_links l JOIN link_targets t USING (target)
           WHERE t.first_status IS NULL OR t.first_status <> 200
           GROUP BY l.target ORDER BY pages DESC"""
    rows = conn.execute(q).fetchall()
    with open(out_dir / "internal-link-issues.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["problem", "target", "first_status", "final_status", "hops", "final_url", "links", "pages",
                    "links_in_main_content", "example_source_pages"])
        for fs, final, hops, target, furl, links, pages, in_main, sources in rows:
            if fs in (301, 308) and final == 200:
                prob = "links to a redirect: point the link at the final URL"
            elif fs in (302, 307):
                prob = "links to a temporary redirect"
            elif final == 404 or fs == 404:
                prob = "BROKEN: links to a 404"
            else:
                prob = f"other ({fs} -> {final})"
            ex = ", ".join(s.replace(SITE, "") for s in (sources or "").split(",")[:5])
            w.writerow([prob, target, fs, final, hops, furl, links, pages, in_main, ex])
    return len(rows)
