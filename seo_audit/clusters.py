"""Topic group (cluster) for every page, from the [[clusters]] rules in the settings.

    seo-audit clusters

Each page goes into the FIRST group whose pattern matches its path (a regular expression searched in the path, for
example "/blog/best-crm-tools/"), so the order of the rules matters. Pages that match no rule are grouped by their
first folder ("Blog pages", "Docs pages"); one-level pages such as /pricing/ and the home page go into "Site pages".

The groups feed the 'Topic groups' sheet (which topics lost most) and the link suggestions in the Fix checklist (links
from strong pages of the same group). Write the rules after reading the site's own addresses; audit.example.toml has
a starting set.
"""
import re

from .site import ARTICLE_PREFIXES, CLUSTERS, SITE

SITE_PAGES = ("Site pages (home, pricing, legal, contact)", "Navigational")
LIST_PAGES = ("Category, tag and author pages", "Navigational")
_RULES = [(name, intent, [re.compile(p) for p in pats]) for name, intent, pats in CLUSTERS]


def path_of(url):
    p = url.replace(SITE, "", 1) if url.startswith(SITE) else re.sub(r"^https?://[^/]+", "", url)
    return p or "/"


def slug_of(url):
    p = path_of(url).strip("/")
    return p.split("/")[-1] if p else ""


def cluster_for(url, sitemap_name=None):
    """(group, search intent) for one page."""
    path = path_of(url)
    parts = [x for x in path.strip("/").split("/") if x]
    if any(x in ("category", "tag", "author") for x in parts[:2]) or \
            (sitemap_name or "").replace("_", "-").split("-")[-1].split(".")[0] in ("category", "tag", "author"):
        return LIST_PAGES
    for name, intent, pats in _RULES:
        if any(p.search(path) for p in pats):
            return name, intent
    if not parts:
        return SITE_PAGES
    if path.startswith(ARTICLE_PREFIXES) and len(parts) >= 2:
        return f"Other {parts[0]} articles", "Informational"
    if len(parts) == 1:
        return SITE_PAGES
    return f"{parts[0].replace('-', ' ').capitalize()} pages", "Mixed"


def tag_clusters(conn, log=print):
    rows = conn.execute("SELECT url, sitemap_name FROM pages").fetchall()
    conn.execute("DELETE FROM page_clusters")
    for url, sm in rows:
        c, i = cluster_for(url, sm)
        conn.execute("INSERT INTO page_clusters (url, cluster, intent) VALUES (?,?,?)", (url, c, i))
    conn.commit()
    counts = conn.execute("SELECT cluster, COUNT(*) FROM page_clusters GROUP BY 1 ORDER BY 2 DESC").fetchall()
    for c, n in counts:
        log(f"  {n:4d}  {c}")
    return counts
