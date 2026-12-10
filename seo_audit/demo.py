"""A sample workbook from a made-up website, to see what the tool produces before pointing it at a real site.

    seo-audit demo --out demo-workbook.xlsx

Nothing here is real: the site (www.example.com, "Example Notes", a note-taking app), its pages, traffic, searches and
Google's answers are generated with a fixed random seed. No network, no Google account. The demo then runs the real
steps (clusters, dates, cannibal, workbook, verify-workbook) in a temporary project folder, so it also proves the
whole pipeline works end to end.
"""
import csv
import json
import os
import random
import shutil
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SITE = "https://www.example.com"
DROP = date(2026, 3, 20)
END = date(2026, 4, 7)

CONFIG = f"""
data_dir = "data"
db_name = "demo.db"

[site]
name = "Example Notes"
url = "{SITE}"
brand_words = ["example notes", "examplenotes"]

[gsc]
property = "sc-domain:example.com"

[periods]
drop_date = "{DROP}"
before = ["2026-03-02", "2026-03-19"]
after = ["2026-03-21", "{END}"]
peak = ["2025-11-05", "2025-11-22"]
queries = ["2026-01-05", "2026-04-06"]
update_name = "the March 2026 core update"
update_start = "2026-03-17"

[pages]
article_prefixes = ["/blog/"]
hub_paths = ["/", "/blog/", "/pricing/", "/features/"]
page_types = [["/blog/", "Blog article"], ["/docs/", "Help article"], ["/compare/", "Comparison page"]]

[team]
dev = "Developer"
content = "Content team"
decider = "The founder"

[report]
prepared_by = "Sample output of seo-audit-workbook (made-up data)"
search_country = "US"

[[clusters]]
name = "Comparisons and alternatives"
intent = "Commercial (comparison)"
patterns = ["-vs-", "alternatives?/?$", "^/compare/"]

[[clusters]]
name = "Note-taking methods"
intent = "Informational (how-to)"
patterns = ["method", "zettelkasten", "cornell", "outline"]

[[clusters]]
name = "Productivity guides"
intent = "Informational (how-to)"
patterns = ["^/blog/how-to-", "productivity", "habit"]
"""

# (path, title, main search, words, published) — a small note-taking app's site
ARTICLES = [
    ("/blog/zettelkasten-method/", "The Zettelkasten Method, Explained Simply", "zettelkasten method", 2400, "2024-07-09"),
    ("/blog/zettelkasten-for-beginners/", "Zettelkasten for Beginners", "zettelkasten method", 1100, "2025-01-17"),
    ("/blog/cornell-note-taking-method/", "Cornell Note-Taking Method: A Complete Guide", "cornell notes", 2100, "2024-06-17"),
    ("/blog/cornell-notes-template/", "Free Cornell Notes Template", "cornell notes template", 650, "2024-09-25"),
    ("/blog/outline-method-of-note-taking/", "The Outline Method of Note-Taking", "outline method", 1700, "2024-08-07"),
    ("/blog/how-to-take-meeting-notes/", "How to Take Meeting Notes People Actually Read", "meeting notes", 1900, "2024-05-22"),
    ("/blog/how-to-organize-notes/", "How to Organize Your Notes in 2026", "organize notes", 2200, "2024-11-04"),
    ("/blog/how-to-build-a-second-brain/", "How to Build a Second Brain", "second brain", 2600, "2024-11-12"),
    ("/blog/second-brain-apps/", "Second Brain Apps Compared", "second brain", 1300, "2025-02-05"),
    ("/blog/productivity-habits/", "12 Productivity Habits That Stick", "productivity habits", 1500, "2024-12-24"),
    ("/blog/daily-journal-prompts/", "Daily Journal Prompts", "journal prompts", 900, "2024-08-01"),
    ("/blog/digital-vs-paper-notes/", "Digital vs Paper Notes: What the Research Says", "digital vs paper notes", 1800, "2024-09-09"),
    ("/blog/best-note-taking-apps/", "The Best Note-Taking Apps of 2026", "best note taking app", 3100, "2024-05-12"),
    ("/blog/note-taking-app-alternatives/", "Note-Taking App Alternatives", "note taking app alternatives", 1200, "2025-03-27"),
    ("/blog/notes-app-vs-docs-app/", "Notes App vs Docs App", "notes app vs docs", 1400, "2025-01-08"),
    ("/blog/markdown-notes/", "Writing Notes in Markdown", "markdown notes", 1600, "2024-08-22"),
    ("/blog/tagging-notes/", "Tags vs Folders for Notes", "tags vs folders", 1250, "2024-10-16"),
    ("/blog/lecture-notes/", "Lecture Notes That Help You Remember", "lecture notes", 1350, "2024-07-01"),
    ("/blog/book-notes/", "How to Take Book Notes", "book notes", 1150, "2024-12-03"),
    ("/blog/research-notes/", "Research Notes Without the Chaos", "research notes", 240, "2024-12-12"),
    ("/blog/voice-notes/", "Voice Notes to Text", "voice notes to text", 1050, "2025-02-18"),
    ("/blog/shared-notes-for-teams/", "Shared Notes for Teams", "shared notes", 1450, "2026-02-24"),
]
OTHER = [
    ("/", "Example Notes: notes that find themselves", "example notes", 900, "2024-03-08"),
    ("/pricing/", "Pricing | Example Notes", "example notes pricing", 600, "2024-03-08"),
    ("/features/", "Features | Example Notes", "note taking features", 800, "2024-03-08"),
    ("/blog/", "Blog | Example Notes", "notes blog", 400, "2024-03-08"),
    ("/compare/example-notes-vs-tool-a/", "Example Notes vs Tool A", "tool a alternative", 1300, "2024-09-05"),
    ("/compare/example-notes-vs-tool-b/", "Example Notes vs Tool B", "tool b alternative", 1250, "2024-09-05"),
    ("/docs/import-notes/", "Import your notes", "import notes", 500, "2024-05-27"),
    ("/docs/keyboard-shortcuts/", "Keyboard shortcuts", "notes keyboard shortcuts", 450, "2024-05-27"),
]
NOT_INDEXED = {"/blog/zettelkasten-for-beginners/": "Crawled - currently not indexed",
               "/blog/research-notes/": "Crawled - currently not indexed",
               "/blog/voice-notes/": "Discovered - currently not indexed"}
BULK_DAY = "2026-02-20"            # many articles 'updated' the same day: the tool should flag it


def _gen(project):
    """Write the made-up database and hand-written inputs into the project folder."""
    from .db import connect
    from .site import DB_PATH
    rnd = random.Random(7)
    conn = connect(DB_PATH)
    now = datetime(2026, 4, 9, 12, tzinfo=timezone.utc).isoformat(timespec="seconds")
    template = " ".join(f"Example Notes keeps every note searchable and synced word{i}." for i in range(40))
    pages = ARTICLES + OTHER
    for n, (path, title, main, words, pub) in enumerate(pages):
        url = SITE + path
        art = path.startswith("/blog/") and path != "/blog/"
        mod = BULK_DAY if art and n % 2 == 0 else (date.fromisoformat(pub) + timedelta(days=200)).isoformat()
        if path == "/blog/how-to-organize-notes/":
            mod = "2026-04-01"                                   # changed after Google's last crawl
        meta = f"{title}: a practical guide from the Example Notes team." if path != "/docs/keyboard-shortcuts/" else None
        conn.execute("""INSERT INTO pages (url, section, slug, path_depth, sitemap_name, sitemap_lastmod, fetched_at,
            http_status, final_url, title, title_length, meta_description, meta_description_length, h1, h1_count,
            canonical, canonical_is_self, indexable, word_count, date_published, date_modified, author_name, html_lang,
            images_missing_alt, issues) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (url, path.strip("/").split("/")[0] or "home", path.strip("/").split("/")[-1], path.count("/") - 1,
                      "sitemap.xml", mod, now, 200, url, title, len(title), meta, len(meta) if meta else None, title,
                      1, url, 1, 1, words, pub, mod, "Jane Doe" if art else None, "en", 2 if n % 7 == 0 else 0, None))
        for i, h in enumerate([f"What {main} means", f"How to start with {main}", f"Common mistakes with {main}",
                               "Frequently asked questions"]):
            conn.execute("INSERT INTO page_headings VALUES (?,?,?,?)", (url, i, 2, h))
        body = " ".join(f"{main} point{i} explained with an example about {path.strip('/').replace('/', ' ')}"
                        for i in range(max(words // 12, 5)))
        conn.execute("INSERT INTO page_text (url, read_at, http_status, final_url, title, words, text, source) "
                     "VALUES (?,?,?,?,?,?,?,?)", (url, now, 200, url, title, words, template + " " + body, "own"))
        # links: every article links to the blog hub and its neighbour
        for tgt in ("/blog/", pages[(n + 1) % len(pages)][0]):
            conn.execute("INSERT INTO page_links VALUES (?,?,?,?,?)", (url, SITE + tgt, "read more", 1, 0))
    # a near-copy page (same body as the beginners guide) and two bad links
    copy = conn.execute("SELECT text FROM page_text WHERE url=?", (SITE + "/blog/zettelkasten-for-beginners/",)).fetchone()[0]
    conn.execute("UPDATE page_text SET text=? WHERE url=?", (copy, SITE + "/blog/zettelkasten-method/"))
    conn.execute("INSERT INTO page_links VALUES (?,?,?,?,?)", (SITE + "/blog/book-notes/", SITE + "/blog/old-reading-list/",
                                                                "reading list", 1, 0))
    conn.execute("INSERT INTO page_links VALUES (?,?,?,?,?)", (SITE + "/features/", SITE + "/signup", "Start free", 0, 0))
    for (t,) in conn.execute("SELECT DISTINCT target FROM page_links").fetchall():
        st = (404, 0, 404, t) if t.endswith("old-reading-list/") else (301, 1, 200, t + "/") if t.endswith("/signup") \
            else (200, 0, 200, t)
        conn.execute("INSERT OR REPLACE INTO link_targets VALUES (?,?,?,?,?,?)", (t, *st, now))

    # Search Console: 16 months of daily totals with a fall on the drop day
    day = date(2024, 12, 6)
    while day <= END:
        growth = 1 + (day - date(2024, 12, 6)).days / 300
        after = day >= DROP
        clicks = int(rnd.uniform(110, 140) * growth * (0.58 if after else 1))
        impr = int(clicks * rnd.uniform(28, 34) * (1.1 if after else 1))
        pos = round(rnd.uniform(8.6, 9.6) + (7.5 if after else 0), 1)
        conn.execute("INSERT INTO gsc_daily VALUES (?,?,?,?,?,?,?)",
                     ("all", day.isoformat(), clicks, impr, clicks / impr, pos, now))
        day += timedelta(days=1)
    windows = {"last_year": ("2025-03-21", "2025-04-07"), "peak": ("2025-11-05", "2025-11-22"),
               "before": ("2026-03-02", "2026-03-19"), "after": ("2026-03-21", str(END)),
               "queries": ("2026-01-05", "2026-04-06")}
    shared = {"/blog/zettelkasten-method/": "/blog/zettelkasten-for-beginners/",
              "/blog/how-to-build-a-second-brain/": "/blog/second-brain-apps/"}
    for n, (path, title, main, words, pub) in enumerate(pages):
        url, base = SITE + path, rnd.randint(300, 2500) * (3 if path == "/" else 1)
        if path in ("/blog/research-notes/", "/blog/voice-notes/"):
            base = rnd.randint(20, 60)
        for pid, (s, e) in windows.items():
            fall = pid == "after"
            blog = path.startswith("/blog/") and path != "/blog/"
            impr = int(base * ((0.55 if blog else 1.05) if fall else 1) * (0.7 if pid == "last_year" else 1))
            if fall and path in NOT_INDEXED:
                impr = int(base * 0.2)
            pos = round(rnd.uniform(6, 11) + (rnd.uniform(9, 14) if fall and blog else 0), 1)
            clicks = int(impr * (0.04 if pos < 10 else 0.008))
            if pid != "queries":
                conn.execute("INSERT INTO gsc_page_metrics (url, period, start_date, end_date, clicks, impressions, ctr, "
                             "position, fetched_at) VALUES (?,?,?,?,?,?,?,?,?)",
                             (url, pid, s, e, clicks, impr, clicks / max(impr, 1), pos, now))
            if pid in ("before", "after", "queries"):
                qs = [(main, 0.5), (main + " examples", 0.2), (main + " guide", 0.12), ("what is " + main, 0.08)]
                partner = shared.get(path) or next((k for k, v in shared.items() if v == path), None)
                if partner:
                    qs.append((dict(ARTICLES_MAIN)[partner] + " tips", 0.1))
                for q, share in qs:
                    qi = max(int(impr * share), 1)
                    qp = round(pos + rnd.uniform(-1.5, 1.5), 1)
                    conn.execute("INSERT OR REPLACE INTO gsc_queries (url, period, country, query, clicks, impressions, "
                                 "ctr, position, start_date, end_date, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                 (url, pid, "all", q, int(qi * 0.03), qi, None, qp, s, e, now))
            if pid in ("before", "after"):
                conn.execute("INSERT OR REPLACE INTO gsc_page_window VALUES (?,?,?,?,?,?,?)",
                             (url, pid, clicks, impr, pos, 1, now))
        # live URL Inspection, as gsc-pull stores it
        cov = NOT_INDEXED.get(path)
        crawl = None if cov and cov.startswith("Discovered") else "2026-04-04" if cov else "2026-04-06"
        conn.execute("INSERT INTO gsc_inspection (url, verdict, coverage, last_crawl, last_crawl_date, crawled_as, "
                     "crawl_allowed, page_fetch, indexing_allowed, user_canonical, google_canonical, inspected_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (url, "URL is not on Google" if cov else "URL is on Google",
                      f"Page is not indexed: {cov}" if cov else "Page is indexed",
                      f"{int(crawl[8:])} Apr 2026, 06:00:00 UTC" if crawl else "", crawl, "Googlebot smartphone", "Yes",
                      "Successful" if crawl else "", "Yes", url, "" if cov else url, now))
    conn.commit()

    d = project / "data"
    with open(d / "cannibalisation-reviewed.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["keep_page", "other_page", "reviewed_action", "why (read: titles, H1, H2 outline, shared searches)",
                    "shared_searches", "keep_pos_on_shared", "other_pos_on_shared", "shared_search_impressions",
                    "other_page_impressions"])
        w.writerow(["/blog/zettelkasten-method/", "/blog/zettelkasten-for-beginners/", "MERGE (301 other -> keep)",
                    "Same topic and outline; the beginners page is a shorter copy of the main guide", 4, 7.9, 9.8, 900, 1100])
        w.writerow(["/blog/how-to-build-a-second-brain/", "/blog/second-brain-apps/", "DIFFERENTIATE",
                    "The guide owns 'second brain'; the apps page should target 'second brain apps' only", 3, 8.1, 9.4, 600, 1500])
    with open(d / "dead-redirects.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["from", "to", "why"])
        w.writerow(["/blog/old-reading-list/", "/blog/book-notes/", "Old article, removed in 2025; still linked and shown in Google."])
    (d / "readme-text.json").write_text(json.dumps({
        "in_short": "Made-up example. Clicks fell by about 40% from 20 Mar, during a Google core update. Brand searches held up; "
                    "articles lost ranking across every topic group. Three articles are not in Google's index.",
        "data_note": "All numbers on every sheet are generated for this demo; nothing describes a real website."}), encoding="utf-8")
    (d / "core-web-vitals.json").write_text(json.dumps({
        "updated": "2026-04-07", "issue": "LCP longer than 2.5 s", "mobile": {"good": 8, "needs_improvement": 22, "poor": 0},
        "desktop": {"good": 30, "needs_improvement": 0, "poor": 0}}), encoding="utf-8")
    conn.close()


ARTICLES_MAIN = [(p, m) for p, _, m, _, _ in ARTICLES]


def run(out):
    """Build the demo workbook at `out` and check it. Returns the verify-workbook failures (empty = all PASS)."""
    project = Path(tempfile.mkdtemp(prefix="seo-audit-demo-"))
    previous = os.environ.get("SEO_AUDIT_CONFIG")
    try:
        return _run(project, out)
    finally:                                   # the temporary working folder never outlives the run
        os.environ.pop("SEO_AUDIT_CONFIG", None)
        if previous is not None:
            os.environ["SEO_AUDIT_CONFIG"] = previous
        shutil.rmtree(project, ignore_errors=True)


def _run(project, out):
    (project / "data").mkdir()
    (project / "audit.toml").write_text(CONFIG, encoding="utf-8")
    os.environ["SEO_AUDIT_CONFIG"] = str(project / "audit.toml")
    _gen(project)
    from .cannibal import run as cannibal_run, wrong_titles
    from .clusters import tag_clusters
    from .dates import write_csvs
    from .db import connect
    from .site import DATA_DIR, DB_PATH
    from .verify_workbook import run as verify_run
    from .workbook import build
    conn = connect(DB_PATH)
    quiet = lambda *a, **k: None  # noqa: E731
    tag_clusters(conn, log=quiet)
    write_csvs(conn, DATA_DIR, today=date(2026, 4, 9))
    cannibal_run(conn, DATA_DIR, log=quiet)
    wrong_titles(conn, DATA_DIR, log=quiet)
    build(conn, DATA_DIR, str(out))
    try:
        fails = verify_run(conn, str(out))
    finally:
        conn.close()
    print(f"\nDemo workbook (made-up data): {out}")
    return fails
