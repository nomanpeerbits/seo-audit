"""Fetch pages listed in the sitemaps (keeping a gzipped copy) and extract their fields into the database."""
import gzip
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from .extract import extract
from .fetcher import fetch

PAGE_COLUMNS = None  # filled on first write from the pages table


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def urls_for(conn, sitemap_name=None):
    sql = """SELECT su.loc, s.name AS sitemap_name, su.lastmod FROM sitemap_urls su
             JOIN sitemaps s ON s.id = su.sitemap_id"""
    args = ()
    if sitemap_name == "not-in-sitemap":
        return [{"loc": r[0], "sitemap_name": "not-in-sitemap", "lastmod": None} for r in conn.execute(
            "SELECT url FROM discovered_urls WHERE url NOT IN (SELECT loc FROM sitemap_urls) ORDER BY url")]
    if sitemap_name:
        sql += " WHERE s.name = ?"
        args = (sitemap_name,)
    rows = [dict(r) for r in conn.execute(sql + " ORDER BY su.id", args)]
    if not sitemap_name:  # 'all' also covers pages found outside the sitemaps
        rows += urls_for(conn, "not-in-sitemap")
    return rows


def fetch_pages(conn, urls, workers=6, refresh=False, delay=0.1, log=print):
    """Download each URL once. Already-saved pages are reused unless refresh=True (or the last try failed)."""
    if not refresh:
        have = {r[0] for r in conn.execute(
            "SELECT url FROM page_html WHERE error IS NULL AND http_status IS NOT NULL AND http_status < 500")}
        todo = [u for u in urls if u not in have]
    else:
        todo = list(urls)
    log(f"pages to fetch: {len(todo)} (reusing {len(urls) - len(todo)} saved copies)")
    lock = threading.Lock()
    done = 0
    started = time.monotonic()

    def work(u):
        time.sleep(delay)
        return fetch(u)

    with ThreadPoolExecutor(workers) as ex:
        futures = {ex.submit(work, u): u for u in todo}
        for fut in as_completed(futures):
            r = fut.result()
            with lock:
                conn.execute(
                    """INSERT OR REPLACE INTO page_html (url, fetched_at, http_status, final_url, response_ms,
                           headers_json, html_gz, error) VALUES (?,?,?,?,?,?,?,?)""",
                    (r.url, now(), r.status, r.final_url, r.ms,
                     json.dumps({k: v for k, v in r.headers.items() if k != "set-cookie"}),
                     gzip.compress(r.body) if r.body else None, r.error),
                )
                done += 1
                if done % 50 == 0 or done == len(todo):
                    conn.commit()
                    rate = done / max(time.monotonic() - started, 0.1)
                    log(f"  fetched {done}/{len(todo)}  ({rate:.1f}/s)")
    conn.commit()


def extract_pages(conn, urls_meta, log=print):
    """(Re)build pages and child tables from the saved HTML. No network."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(pages)")]
    n = 0
    for item in urls_meta:
        url = item["loc"]
        row = conn.execute("SELECT * FROM page_html WHERE url = ?", (url,)).fetchone()
        if row is None or (row["html_gz"] is None and row["error"] is None
                           and conn.execute("SELECT 1 FROM pages WHERE url = ?", (url,)).fetchone()):
            continue  # copy already extracted and thrown away; keep the existing fields
        headers = json.loads(row["headers_json"] or "{}")
        html = gzip.decompress(row["html_gz"]).decode("utf-8", "ignore") if row["html_gz"] else ""
        fields, meta_rows, hreflang_rows, jsonld_rows, heading_rows = extract(
            url, html, headers, row["http_status"], row["final_url"])
        fields.update({
            "url": url, "sitemap_name": item["sitemap_name"], "sitemap_lastmod": item["lastmod"],
            "fetched_at": row["fetched_at"], "http_status": row["http_status"], "final_url": row["final_url"],
            "redirected": int(bool(row["final_url"]) and row["final_url"].rstrip("/") != url.rstrip("/")),
            "response_ms": row["response_ms"], "html_bytes": len(html.encode()),
            "content_type": headers.get("content-type"), "last_modified_header": headers.get("last-modified"),
            "extracted_at": now(),
        })
        if row["error"]:
            fields["issues"] = f"fetch_error: {row['error']}"
        values = {c: fields.get(c) for c in cols}
        conn.execute(f"INSERT OR REPLACE INTO pages ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                     [values[c] for c in cols])
        for table in ("page_meta", "page_hreflang", "page_jsonld", "page_headings"):
            conn.execute(f"DELETE FROM {table} WHERE url = ?", (url,))
        conn.executemany("INSERT INTO page_meta (url, tag, key, value, extra) VALUES (?,?,?,?,?)",
                         [(url, *r) for r in meta_rows])
        conn.executemany("INSERT INTO page_hreflang (url, hreflang, href) VALUES (?,?,?)",
                         [(url, *r) for r in hreflang_rows])
        conn.executemany("INSERT INTO page_jsonld (url, position, type, valid_json, json) VALUES (?,?,?,?,?)",
                         [(url, *r) for r in jsonld_rows])
        conn.executemany("INSERT INTO page_headings (url, position, level, text) VALUES (?,?,?,?)",
                         [(url, *r) for r in heading_rows])
        n += 1
        if n % 200 == 0:
            conn.commit()
            log(f"  extracted {n}")
    conn.commit()
    log(f"extracted {n} pages")


def drop_html_copies(conn, log=print):
    """Throw away saved page copies once their fields are extracted (keeps status, headers, timings)."""
    cur = conn.execute("""UPDATE page_html SET html_gz = NULL
                          WHERE html_gz IS NOT NULL AND url IN (SELECT url FROM pages)""")
    conn.commit()
    conn.execute("VACUUM")
    log(f"dropped {cur.rowcount} saved page copies")
