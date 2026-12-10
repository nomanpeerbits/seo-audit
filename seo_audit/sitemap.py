"""Walk the sitemap tree (index -> child sitemaps) and store every file and every <url> entry."""
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from .fetcher import fetch

NS = {
    "s": "http://www.sitemaps.org/schemas/sitemap/0.9",
    "news": "http://www.google.com/schemas/sitemap-news/0.9",
    "image": "http://www.google.com/schemas/sitemap-image/1.1",
    "xhtml": "http://www.w3.org/1999/xhtml",
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text(el, path):
    found = el.find(path, NS)
    return found.text.strip() if found is not None and found.text else None


def parse_sitemap(body):
    """Return (kind, entries, namespaces). entries are child sitemap URLs (index) or url dicts (urlset)."""
    root = ET.fromstring(body)
    namespaces = sorted(set(re.findall(rb'xmlns(?::\w+)?="([^"]+)"', body[:2000])))
    namespaces = [n.decode() for n in namespaces]
    tag = root.tag.split("}")[-1]
    if tag == "sitemapindex":
        return "index", [_text(sm, "s:loc") for sm in root.findall("s:sitemap", NS)], namespaces
    entries = []
    for u in root.findall("s:url", NS):
        entries.append({
            "loc": _text(u, "s:loc"),
            "lastmod": _text(u, "s:lastmod"),
            "changefreq": _text(u, "s:changefreq"),
            "priority": _text(u, "s:priority"),
            "news_title": _text(u, "news:news/news:title"),
            "news_pub_date": _text(u, "news:news/news:publication_date"),
            "news_language": _text(u, "news:news/news:publication/news:language"),
            "news_publication": _text(u, "news:news/news:publication/news:name"),
            "image_count": len(u.findall("image:image", NS)),
            "hreflang_count": len(u.findall("xhtml:link", NS)),
        })
    return "urlset", entries, namespaces


def crawl_sitemaps(conn, root_url, log=print):
    """Breadth-first walk from root_url. Re-running replaces the stored copy."""
    conn.execute("DELETE FROM sitemap_urls")
    conn.execute("DELETE FROM sitemaps")
    queue = [(root_url, None, 0)]
    seen = set()
    while queue:
        url, parent_id, level = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        r = fetch(url)
        h = r.headers
        served_by = "webflow" if ("x-wf-region" in h or "sitemap:" in h.get("surrogate-key", "")) else "other"
        kind, entries, namespaces = (None, [], [])
        if r.status == 200 and r.body:
            try:
                kind, entries, namespaces = parse_sitemap(r.body)
            except ET.ParseError as e:
                log(f"  could not parse {url}: {e}")
        cur = conn.execute(
            """INSERT INTO sitemaps (url, name, parent_id, level, kind, child_count, http_status, content_type,
                   bytes, last_modified, cache_control, etag, served_by, namespaces, headers_json, fetched_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (url, url.rstrip("/").rsplit("/", 1)[-1], parent_id, level, kind, len(entries), r.status,
             h.get("content-type"), len(r.body), h.get("last-modified"), h.get("cache-control"), h.get("etag"),
             served_by, ",".join(namespaces), json.dumps(_safe_headers(h)), now()),
        )
        sid = cur.lastrowid
        log(f"  {'  ' * level}{kind or 'ERROR'} {url} -> {len(entries)} entries ({served_by})")
        if kind == "index":
            queue.extend((child, sid, level + 1) for child in entries if child)
        elif kind == "urlset":
            conn.executemany(
                """INSERT OR IGNORE INTO sitemap_urls (sitemap_id, loc, lastmod, changefreq, priority, news_title,
                       news_pub_date, news_language, news_publication, image_count, hreflang_count)
                   VALUES (:sid,:loc,:lastmod,:changefreq,:priority,:news_title,:news_pub_date,:news_language,
                       :news_publication,:image_count,:hreflang_count)""",
                [dict(e, sid=sid) for e in entries if e["loc"]],
            )
        conn.commit()


def _safe_headers(h):
    """Keep headers useful for the audit; drop cookies."""
    return {k: v for k, v in h.items() if k not in ("set-cookie", "cookie")}
