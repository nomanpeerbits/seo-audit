"""Pull SEO fields out of one page's HTML. Pure functions: no network, no database."""
import json
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .site import CONTENT_SECTIONS as _SECTIONS, HOST as SITE_HOST
MONTH_DATE = re.compile(
    r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|"
    r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.? \d{1,2},? \d{4}\b"
)
# Generic places where article templates print the author and the date (microdata, rel=author, common class names).
# Add selectors for your own theme here.
AUTHOR_SELECTORS = ["[rel=author]", "[itemprop=author]", "[class*=author-name]", "[class*=author_name]",
                    ".author", "[class*=byline]"]
NOT_AUTHOR = re.compile(r"\bmin(ute)?s? read\b", re.I)  # the read-time box shares the author's CSS class
# Article templates often print: "Written by X  Reviewed by Y  Last updated: March 23, 2026"
REVIEWED_BY = re.compile(r"Reviewed by\s+(.{1,60}?)\s+(?:Last updated|Written by|\d+\s*min|$)", re.I)
LAST_UPDATED = re.compile(r"Last updated:?\s*(" + MONTH_DATE.pattern + r")", re.I)
CONTENT_SECTIONS = _SECTIONS or {"blog", "news", "articles", "guides", "resources", "docs", "help", "customers"}
DATE_SELECTORS = ["time[datetime]", "[itemprop=dateModified]", "[itemprop=datePublished]", "[class*=publish]",
                  "[class*=date]", "time"]
WEBFLOW_ATTRS = {"wf_site_id": "data-wf-site", "wf_page_id": "data-wf-page",
                 "wf_collection_id": "data-wf-collection", "wf_item_slug": "data-wf-item-slug"}


def _clean(s):
    if s is None:
        return None
    s = re.sub(r"\s+", " ", str(s)).strip()
    return s or None


def _meta_key(m):
    return m.get("name") or m.get("property") or m.get("http-equiv") or m.get("itemprop")


def _jsonld_objects(raw):
    """Flatten a JSON-LD block (object, list, or @graph) into a list of dicts."""
    data = json.loads(raw)
    items = data if isinstance(data, list) else [data]
    out = []
    for it in items:
        if isinstance(it, dict) and "@graph" in it and isinstance(it["@graph"], list):
            out.extend(o for o in it["@graph"] if isinstance(o, dict))
        elif isinstance(it, dict):
            out.append(it)
    return out


def _type_str(t):
    if isinstance(t, list):
        return ",".join(str(x) for x in t)
    return str(t) if t else None


def _first_author(obj):
    a = obj.get("author")
    if isinstance(a, list):
        a = a[0] if a else None
    if isinstance(a, str):
        return {"name": a}
    return a if isinstance(a, dict) else None


def extract(url, html, headers=None, status=None, final_url=None):
    """Return (page_fields, meta_rows, hreflang_rows, jsonld_rows, heading_rows)."""
    headers = headers or {}
    soup = BeautifulSoup(html, "lxml")
    f = {}
    path = urlparse(url).path
    parts = [p for p in path.split("/") if p]
    f["section"] = parts[0] if parts else "(home)"
    f["slug"] = parts[-1] if len(parts) > 1 else None
    f["path_depth"] = len(parts)

    html_el = soup.html or {}
    f["html_lang"] = _clean(html_el.get("lang")) if html_el else None
    for field, attr in WEBFLOW_ATTRS.items():
        f[field] = html_el.get(attr) if html_el else None

    # --- meta and link tags
    meta_rows, meta = [], {}
    for m in soup.find_all("meta"):
        key = _meta_key(m)
        if not key:
            continue
        val = _clean(m.get("content"))
        meta_rows.append(("meta", key, val, None))
        meta.setdefault(key.lower(), val)
    hreflang_rows, canonical = [], None
    for link in soup.find_all("link"):
        rel = " ".join(link.get("rel", [])).lower()
        if not rel or rel in ("stylesheet", "preconnect", "dns-prefetch", "preload", "icon", "shortcut icon",
                               "apple-touch-icon", "modulepreload", "prefetch"):
            continue
        href = link.get("href")
        extra = link.get("hreflang") or link.get("type") or link.get("media")
        meta_rows.append(("link", rel, href, extra))
        if rel == "canonical" and canonical is None:
            canonical = urljoin(url, href) if href else None
        if link.get("hreflang"):
            hreflang_rows.append((link.get("hreflang"), urljoin(url, href) if href else None))

    f["title"] = _clean(soup.title.get_text()) if soup.title else None
    f["title_length"] = len(f["title"]) if f["title"] else 0
    f["meta_description"] = meta.get("description")
    f["meta_description_length"] = len(f["meta_description"] or "")
    f["meta_robots"] = meta.get("robots")
    f["x_robots_tag"] = headers.get("x-robots-tag")
    robots = f"{f['meta_robots'] or ''} {f['x_robots_tag'] or ''}".lower()
    f["indexable"] = int(status == 200 and "noindex" not in robots)
    f["canonical"] = canonical
    f["canonical_is_self"] = int(bool(canonical) and canonical.rstrip("/") == url.rstrip("/"))
    for k in ("og:title", "og:description", "og:image", "og:type", "og:url", "og:locale",
              "twitter:card", "twitter:title", "twitter:description", "twitter:image"):
        f[k.replace(":", "_")] = meta.get(k)
    f["content_language"] = headers.get("content-language") or meta.get("content-language")
    f["hreflang_count"] = len(hreflang_rows)
    f["hreflang_langs"] = ",".join(sorted({h for h, _ in hreflang_rows})) or None
    f["has_x_default"] = int(any(h.lower() == "x-default" for h, _ in hreflang_rows))

    # --- structured data (JSON-LD)
    jsonld_rows, objects = [], []
    for i, sc in enumerate(soup.find_all("script", type="application/ld+json")):
        raw = sc.string or sc.get_text() or ""
        try:
            objs = _jsonld_objects(raw)
            objects.extend(objs)
            for o in objs:
                jsonld_rows.append((i, _type_str(o.get("@type")), 1, json.dumps(o, ensure_ascii=False)))
        except (ValueError, TypeError):
            jsonld_rows.append((i, None, 0, raw[:20000]))
    types = [_type_str(o.get("@type")) for o in objects if o.get("@type")]
    f["schema_types"] = ",".join(dict.fromkeys(types)) or None
    skip = ("BreadcrumbList", "Organization", "WebSite", "ImageObject", "ListItem", "Person", "SiteNavigationElement",
            None)
    main = (next((o for o in objects if _type_str(o.get("@type")) in ("Article", "BlogPosting", "NewsArticle")), None)
            or next((o for o in objects if o.get("datePublished") and _type_str(o.get("@type")) not in skip), None)
            or next((o for o in objects if _type_str(o.get("@type")) not in skip), None))
    f["main_schema_type"] = _type_str(main.get("@type")) if main else None
    f["date_published"] = _clean(main.get("datePublished")) if main else None
    f["date_modified"] = _clean(main.get("dateModified")) if main else None
    f["article_section"] = _clean(main.get("articleSection")) if main else None
    f["jsonld_in_language"] = _clean(main.get("inLanguage")) if main else None
    author = _first_author(main) if main else None
    f["author_name"] = _clean(author.get("name")) if author else None
    f["author_url"] = _clean(author.get("url")) if author else None
    f["author_job_title"] = _clean(author.get("jobTitle")) if author else None

    # --- what the page shows to a reader
    f["author_visible"] = _visible_author(soup)
    f["date_visible"] = _visible_date(soup)
    byline = _byline_text(soup)
    m = REVIEWED_BY.search(byline)
    f["reviewed_by_visible"] = _clean(m.group(1)) if m else None
    m = LAST_UPDATED.search(byline)
    f["date_updated_visible"] = _clean(m.group(1)) if m else None
    if not f["date_visible"] and f["date_updated_visible"]:
        f["date_visible"] = f["date_updated_visible"]

    # --- headings and content
    heading_rows = []
    for i, h in enumerate(soup.find_all(re.compile(r"^h[1-6]$"))):
        heading_rows.append((i, int(h.name[1]), _clean(h.get_text(" "))))
    h1s = [t for _, lvl, t in heading_rows if lvl == 1]
    f["h1"] = h1s[0] if h1s else None
    f["h1_count"] = len(h1s)
    f["h2_count"] = sum(1 for _, lvl, _ in heading_rows if lvl == 2)
    f["word_count"] = _word_count(soup)

    imgs = soup.find_all("img")
    f["image_count"] = len(imgs)
    f["images_missing_alt"] = sum(1 for im in imgs if not im.has_attr("alt"))
    f["images_empty_alt"] = sum(1 for im in imgs if im.has_attr("alt") and not im["alt"].strip())
    internal = external = 0
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        host = (urlparse(urljoin(url, href)).hostname or "").lower()
        if host == SITE_HOST or host.endswith("." + SITE_HOST):   # not notexample.com
            internal += 1
        else:
            external += 1
    f["internal_links"], f["external_links"] = internal, external

    f["issues"] = ",".join(find_issues(url, f, status, final_url)) or None
    return f, meta_rows, hreflang_rows, jsonld_rows, heading_rows


def _visible_author(soup):
    for sel in AUTHOR_SELECTORS:
        for el in soup.select(sel):
            t = _clean(el.get_text(" "))
            if t and not NOT_AUTHOR.search(t):
                return _clean(re.sub(r"^(written|posted)?\s*by\s+", "", t, flags=re.I))
    return None


def _byline_text(soup):
    """Text around the 'Written by' line; falls back to the start of the page body."""
    for el in soup.select(", ".join(AUTHOR_SELECTORS)):
        parent = el.find_parent(lambda t: t.name in ("div", "p", "section", "header", "aside")
                                and "Written by" in t.get_text(" ") and "Last updated" in t.get_text(" "))
        if parent is not None:
            return re.sub(r"\s+", " ", parent.get_text(" "))
    body = soup.body.get_text(" ") if soup.body else ""
    i = body.find("Written by")
    return re.sub(r"\s+", " ", body[i:i + 400]) if i >= 0 else ""


def _visible_date(soup):
    for sel in DATE_SELECTORS:
        for el in soup.select(sel):
            if el.get("datetime"):
                return el["datetime"]
            m = MONTH_DATE.search(el.get_text(" "))
            if m:
                return m.group(0)
    return None


def _word_count(soup):
    body = soup.find("main") or soup.body
    if body is None:
        return 0
    for tag in body.find_all(["script", "style", "noscript", "svg", "nav", "footer", "header"]):
        tag.decompose()
    return len(body.get_text(" ").split())


def find_issues(url, f, status, final_url):
    out = []
    if status != 200:
        out.append(f"status_{status}")
        return out
    if final_url and final_url.rstrip("/") != url.rstrip("/"):
        out.append("redirects")
    if not f["title"]:
        out.append("no_title")
    elif f["title_length"] > 60:
        out.append("title_over_60")
    if not f["meta_description"]:
        out.append("no_meta_description")
    elif f["meta_description_length"] > 160:
        out.append("description_over_160")
    if not f["canonical"]:
        out.append("no_canonical")
    elif not f["canonical_is_self"]:
        out.append("canonical_elsewhere")
    if not f["indexable"]:
        out.append("noindex")
    if f["h1_count"] != 1:
        out.append(f"h1_count_{f['h1_count']}")
    if not f["og_image"]:
        out.append("no_og_image")
    if f["main_schema_type"] and not f["author_name"] and f["main_schema_type"] in ("Article", "BlogPosting",
                                                                                 "NewsArticle"):
        out.append("schema_author_empty")
    if f["author_visible"] and f["author_name"] and not _same_person(f["author_visible"], f["author_name"]):
        out.append("author_mismatch")
    if f["main_schema_type"] in ("Article", "BlogPosting", "NewsArticle") and not f["date_published"]:
        out.append("no_date_published")
    if f["section"] in CONTENT_SECTIONS and f["slug"] and not f["main_schema_type"]:
        out.append("no_article_schema")
    if not f["html_lang"]:
        out.append("no_html_lang")
    if f["images_missing_alt"]:
        out.append("images_missing_alt")
    return out


def _same_person(a, b):
    a, b = a.lower(), b.lower()
    return a in b or b in a
