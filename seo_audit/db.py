"""SQLite schema and connection for the SEO audit (site set in audit.toml)."""
import sqlite3
from pathlib import Path

from .site import DB_PATH as DEFAULT_DB  # noqa: E402

SCHEMA = """
PRAGMA foreign_keys = ON;

-- Every sitemap file found, with its place in the tree (index = master, urlset = child).
CREATE TABLE IF NOT EXISTS sitemaps (
    id              INTEGER PRIMARY KEY,
    url             TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,            -- e.g. post-sitemap.xml
    parent_id       INTEGER REFERENCES sitemaps(id),
    level           INTEGER NOT NULL,         -- 0 = the file robots.txt points to
    kind            TEXT,                     -- 'index' or 'urlset'
    child_count     INTEGER,                  -- sitemaps listed (index) or URLs listed (urlset)
    http_status     INTEGER,
    content_type    TEXT,
    bytes           INTEGER,
    last_modified   TEXT,                     -- Last-Modified header
    cache_control   TEXT,
    etag            TEXT,
    served_by       TEXT,                     -- 'webflow' when Webflow headers are present, else 'other'
    namespaces      TEXT,                     -- xml namespaces declared (news, image, xhtml...)
    headers_json    TEXT,
    fetched_at      TEXT NOT NULL
);

-- Every <url> entry in a child sitemap, exactly as the sitemap states it.
CREATE TABLE IF NOT EXISTS sitemap_urls (
    id                  INTEGER PRIMARY KEY,
    sitemap_id          INTEGER NOT NULL REFERENCES sitemaps(id),
    loc                 TEXT NOT NULL,
    lastmod             TEXT,
    changefreq          TEXT,
    priority            TEXT,
    news_title          TEXT,
    news_pub_date       TEXT,
    news_language       TEXT,
    news_publication    TEXT,
    image_count         INTEGER DEFAULT 0,
    hreflang_count      INTEGER DEFAULT 0,
    UNIQUE (sitemap_id, loc)
);
CREATE INDEX IF NOT EXISTS ix_sitemap_urls_loc ON sitemap_urls(loc);

-- Raw copy of each fetched page, gzipped, so fields can be re-extracted without fetching again.
CREATE TABLE IF NOT EXISTS page_html (
    url             TEXT PRIMARY KEY,
    fetched_at      TEXT NOT NULL,
    http_status     INTEGER,
    final_url       TEXT,
    response_ms     INTEGER,
    headers_json    TEXT,
    html_gz         BLOB,
    error           TEXT
);

-- One row per page: the extracted fields.
CREATE TABLE IF NOT EXISTS pages (
    url                     TEXT PRIMARY KEY,
    section                 TEXT,             -- first folder, e.g. blog
    slug                    TEXT,
    path_depth              INTEGER,
    sitemap_name            TEXT,
    sitemap_lastmod         TEXT,
    fetched_at              TEXT,
    http_status             INTEGER,
    final_url               TEXT,
    redirected              INTEGER,
    response_ms             INTEGER,
    html_bytes              INTEGER,
    content_type            TEXT,
    x_robots_tag            TEXT,
    last_modified_header    TEXT,
    -- core SEO
    title                   TEXT,
    title_length            INTEGER,
    meta_description        TEXT,
    meta_description_length INTEGER,
    meta_robots             TEXT,
    indexable               INTEGER,
    canonical               TEXT,
    canonical_is_self       INTEGER,
    h1                      TEXT,
    h1_count                INTEGER,
    h2_count                INTEGER,
    word_count              INTEGER,
    -- dates and author
    date_published          TEXT,             -- from structured data (JSON-LD)
    date_modified           TEXT,             -- from structured data (JSON-LD)
    date_visible            TEXT,             -- first date printed on the page (blog: publish date)
    date_updated_visible    TEXT,             -- "Last updated: ..." printed on the page
    author_name             TEXT,             -- from structured data
    author_url              TEXT,
    author_job_title        TEXT,
    author_visible          TEXT,             -- "Written by ..." printed on the page
    reviewed_by_visible     TEXT,             -- "Reviewed by ..." printed on the page
    article_section         TEXT,
    schema_types            TEXT,             -- comma list of JSON-LD @type values
    main_schema_type        TEXT,
    -- international SEO
    html_lang               TEXT,
    content_language        TEXT,             -- Content-Language header
    og_locale               TEXT,
    jsonld_in_language      TEXT,
    hreflang_count          INTEGER,
    hreflang_langs          TEXT,
    has_x_default           INTEGER,
    -- social
    og_title                TEXT,
    og_description          TEXT,
    og_image                TEXT,
    og_type                 TEXT,
    og_url                  TEXT,
    twitter_card            TEXT,
    twitter_title           TEXT,
    twitter_description     TEXT,
    twitter_image           TEXT,
    -- content and links
    image_count             INTEGER,
    images_missing_alt      INTEGER,          -- no alt attribute at all
    images_empty_alt        INTEGER,          -- alt="" (fine for icons, a gap for content images)
    internal_links          INTEGER,
    external_links          INTEGER,
    -- Webflow ids (show which CMS collection made the page)
    wf_site_id              TEXT,
    wf_page_id              TEXT,
    wf_collection_id        TEXT,
    wf_item_slug            TEXT,
    issues                  TEXT,             -- comma list of problems found
    extracted_at            TEXT
);

-- Every <meta> and SEO-relevant <link> tag, as key/value.
CREATE TABLE IF NOT EXISTS page_meta (
    url     TEXT NOT NULL,
    tag     TEXT NOT NULL,                     -- 'meta' or 'link'
    key     TEXT NOT NULL,                     -- name/property/http-equiv, or rel for links
    value   TEXT,
    extra   TEXT                               -- hreflang/type/media for links
);
CREATE INDEX IF NOT EXISTS ix_page_meta_url ON page_meta(url);
CREATE INDEX IF NOT EXISTS ix_page_meta_key ON page_meta(key);

CREATE TABLE IF NOT EXISTS page_hreflang (
    url         TEXT NOT NULL,
    hreflang    TEXT NOT NULL,
    href        TEXT
);

CREATE TABLE IF NOT EXISTS page_jsonld (
    url         TEXT NOT NULL,
    position    INTEGER NOT NULL,
    type        TEXT,
    valid_json  INTEGER,
    json        TEXT
);
CREATE INDEX IF NOT EXISTS ix_page_jsonld_url ON page_jsonld(url);

CREATE TABLE IF NOT EXISTS page_headings (
    url         TEXT NOT NULL,
    position    INTEGER NOT NULL,
    level       INTEGER NOT NULL,
    text        TEXT
);
CREATE INDEX IF NOT EXISTS ix_page_headings_url ON page_headings(url);

-- Google Search Console numbers per page and period (filled in a later step).
CREATE TABLE IF NOT EXISTS gsc_page_metrics (
    url         TEXT NOT NULL,
    period      TEXT NOT NULL,       -- a period id from site.PERIODS: before, after, last_year, peak, queries
    start_date  TEXT,
    end_date    TEXT,
    clicks      INTEGER,
    impressions INTEGER,
    ctr         REAL,
    position    REAL,
    top_query   TEXT,
    fetched_at  TEXT,
    PRIMARY KEY (url, period)
);

-- Pages found outside the sitemaps (for example in Search Console), so they can be checked too.
CREATE TABLE IF NOT EXISTS discovered_urls (
    url         TEXT PRIMARY KEY,
    found_on    TEXT,
    found_at    TEXT
);

CREATE TABLE IF NOT EXISTS gsc_queries (  -- Search Console: one row per page + search query
    url         TEXT NOT NULL,
    period      TEXT NOT NULL,       -- a period id, e.g. 'queries' or 'before'
    country     TEXT NOT NULL,       -- 'all', or a 3-letter country code
    query       TEXT NOT NULL,
    clicks      INTEGER,
    impressions INTEGER,
    ctr         REAL,
    position    REAL,
    start_date  TEXT,
    end_date    TEXT,
    fetched_at  TEXT,
    PRIMARY KEY (url, period, country, query)
);
CREATE INDEX IF NOT EXISTS idx_gsc_queries_query ON gsc_queries(query);
CREATE TABLE IF NOT EXISTS page_text (  -- readable text of a page (no HTML), for content checks
    url         TEXT PRIMARY KEY,
    read_at     TEXT,
    http_status INTEGER,
    final_url   TEXT,
    title       TEXT,
    h1          TEXT,
    meta_description TEXT,
    outline     TEXT,                -- H2/H3 headings, one per line ("H2: ...")
    words       INTEGER,
    text        TEXT,                -- main body text (Markdown from Jina), menus/header/footer removed
    source      TEXT                 -- 'jina' | 'own' (our fallback reader)
);

-- Handy views
CREATE VIEW IF NOT EXISTS v_sitemap_tree AS
    SELECT s.level, s.name, s.kind, s.child_count, p.name AS parent, s.served_by, s.url
    FROM sitemaps s LEFT JOIN sitemaps p ON p.id = s.parent_id
    ORDER BY s.level, s.id;

CREATE VIEW IF NOT EXISTS v_section_summary AS
    SELECT sitemap_name, section, COUNT(*) AS pages,
           SUM(http_status = 200) AS ok_200,
           SUM(http_status <> 200) AS not_200,
           SUM(indexable) AS indexable,
           SUM(canonical_is_self) AS self_canonical,
           SUM(author_name IS NOT NULL AND author_name <> '') AS with_author,
           SUM(date_published IS NOT NULL) AS with_date_published,
           SUM(hreflang_count > 0) AS with_hreflang,
           ROUND(AVG(word_count)) AS avg_words
    FROM pages GROUP BY sitemap_name, section ORDER BY pages DESC;
"""


def connect(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    # the tables other steps fill, created up front so any command works on a fresh database
    from . import dates, gsc_files, links, live
    for s in (links.SCHEMA, dates.SCHEMA, live.SCHEMA, gsc_files.SCHEMA):
        conn.executescript(s)
    conn.execute("CREATE TABLE IF NOT EXISTS page_clusters (url TEXT PRIMARY KEY, cluster TEXT NOT NULL, intent TEXT, "
                 "tagged_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    _add_missing_columns(conn)
    return conn


def _add_missing_columns(conn):
    """Bring an older database up to the current schema by adding new columns (never drops data)."""
    ref = sqlite3.connect(":memory:")
    ref.executescript(SCHEMA)
    tables = [r[0] for r in ref.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    for table in tables:
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for _, col, ctype, *_ in ref.execute(f"PRAGMA table_info({table})"):
            if col not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ctype}")
    conn.commit()
    ref.close()
