"""Small tests: saved pages only, no network, no database file."""
import sqlite3
import unittest
from pathlib import Path

from seo_audit.db import SCHEMA
from seo_audit.extract import extract
from seo_audit.sitemap import parse_sitemap

FIX = Path(__file__).parent / "fixtures"
SITE = "https://www.example.com"
# test name -> (fixture file, the page's made-up address)
PAGES = {
    "docs_term": ("docs-term.html", f"{SITE}/docs/sync-conflict"),
    "learn": ("guide.html", f"{SITE}/guides/best-note-apps-compared"),
    "blog": ("blog-post.html", f"{SITE}/blog/keeping-notes-in-sync"),
    "case-studies": ("customer-story.html", f"{SITE}/customers/study-group-exam-season"),
    "tutorials": ("help-article.html", f"{SITE}/help/share-a-notebook"),
}


def run(name):
    fixture, url = PAGES[name]
    html = (FIX / fixture).read_text(encoding="utf-8", errors="ignore")
    return extract(url, html, {}, 200, url)


class ExtractTests(unittest.TestCase):
    def test_docs_term_basics(self):
        f, meta, hreflang, jsonld, heads = run("docs_term")
        self.assertEqual(f["section"], "docs")
        self.assertEqual(f["title"], "Sync Conflict: What It Means in Example Notes")
        self.assertEqual(f["html_lang"], "en")
        self.assertEqual(f["canonical_is_self"], 1)
        self.assertEqual(f["main_schema_type"], "DefinedTerm")
        self.assertEqual(f["h1"], "Sync Conflict")
        self.assertEqual(f["hreflang_count"], 0)
        self.assertTrue(f["wf_collection_id"])
        self.assertEqual(f["wf_item_slug"], "sync-conflict")
        self.assertEqual(f["wf_site_id"], "bbbb0000000000000000b001")
        self.assertIn("BreadcrumbList", f["schema_types"])
        self.assertTrue(any(k == "description" for _, k, _, _ in meta))

    def test_learn_dates_and_author(self):
        f, *_ = run("learn")
        self.assertEqual(f["main_schema_type"], "Article")
        self.assertEqual(f["date_published"], "2026-03-23")
        self.assertEqual(f["author_name"], "Jane Doe")
        self.assertEqual(f["author_visible"], "Jane Doe")
        self.assertEqual(f["reviewed_by_visible"], "Sam Lee")
        self.assertEqual(f["date_updated_visible"], "March 23, 2026")
        self.assertNotIn("author_mismatch", f["issues"] or "")
        self.assertEqual(f["images_missing_alt"], 0)
        self.assertEqual(f["images_empty_alt"], 4)

    def test_article_without_schema_is_flagged(self):
        html = '<html lang="en"><body><h1>X</h1><div class="author-name">Written by A</div></body></html>'
        f, *_ = extract("https://www.example.com/guides/x", html, {}, 200, None)
        self.assertIn("no_article_schema", f["issues"])

    def test_blog_empty_schema_author_is_flagged(self):
        f, *_ = run("blog")
        self.assertEqual(f["main_schema_type"], "BlogPosting")
        self.assertIsNone(f["author_name"])
        self.assertEqual(f["author_visible"], "Sam Lee")
        self.assertEqual(f["date_published"], "2026-03-12")
        self.assertEqual(f["date_visible"], "March 12, 2026")
        self.assertIn("schema_author_empty", f["issues"])

    def test_case_study_full_author(self):
        f, *_ = run("case-studies")
        self.assertEqual(f["author_name"], "Jane Marie Doe")
        self.assertEqual(f["author_visible"], "Jane")
        self.assertNotIn("author_mismatch", f["issues"] or "")
        self.assertEqual(f["jsonld_in_language"], "en")
        self.assertEqual(f["date_published"], "2026-04-02T07:03:00.000Z")
        self.assertEqual(f["reviewed_by_visible"], "Alex Roe")
        self.assertEqual(f["date_updated_visible"], "April 2, 2026")
        self.assertEqual(f["date_visible"], "2026-04-02")   # the <time datetime> value wins
        self.assertEqual(f["images_empty_alt"], 4)

    def test_tutorial_graph_schema_list_authors_and_plain_byline(self):
        f, _, hreflang, jsonld, _ = run("tutorials")
        self.assertEqual(f["main_schema_type"], "Article")
        self.assertEqual(f["schema_types"], "Organization,Article")
        self.assertEqual(f["author_name"], "Pat Kim")
        self.assertEqual(f["author_url"], "/team/pat-kim")
        self.assertEqual(f["author_job_title"], "Technical Writer")
        self.assertEqual(f["article_section"], "Help")
        self.assertEqual(f["jsonld_in_language"], "en-US")
        self.assertEqual(f["author_visible"], "Pat Kim")
        self.assertEqual(f["reviewed_by_visible"], "Lee Wu")
        self.assertEqual(f["date_updated_visible"], "April 1, 2026")
        self.assertEqual(f["date_visible"], "April 1, 2026")
        self.assertEqual(f["hreflang_langs"], "en,es,x-default")
        self.assertEqual(f["has_x_default"], 1)
        self.assertIn(("es", f"{SITE}/es/help/share-a-notebook"), hreflang)
        self.assertEqual(len(jsonld), 2)
        self.assertNotIn("schema_author_empty", f["issues"] or "")

    def test_generic_microdata_author_and_date(self):
        html = ('<html lang="en"><body><h1>X</h1><span itemprop="author">Kim Ng</span>'
                '<span itemprop="datePublished">April 3, 2026</span></body></html>')
        f, *_ = extract("https://www.example.com/blog/x", html, {}, 200, None)
        self.assertEqual(f["author_visible"], "Kim Ng")
        self.assertEqual(f["date_visible"], "April 3, 2026")

    def test_read_time_box_is_not_an_author(self):
        html = '<html lang="en"><body><h1>X</h1><span class="author-name">5 min read</span></body></html>'
        f, *_ = extract("https://www.example.com/blog/x", html, {}, 200, None)
        self.assertIsNone(f["author_visible"])
        self.assertEqual(run("blog")[0]["author_visible"], "Sam Lee")

    def test_not_found_page(self):
        f, *_ = extract("https://www.example.com/videos/x", "<html><title>404</title></html>", {}, 404, None)
        self.assertEqual(f["issues"], "status_404")
        self.assertEqual(f["indexable"], 0)

    def test_hreflang_detected(self):
        html = ('<html lang="en"><head><link rel="alternate" hreflang="fr" href="/fr/a">'
                '<link rel="alternate" hreflang="x-default" href="/a"></head></html>')
        f, _, hreflang, *_ = extract("https://www.example.com/a", html, {}, 200, None)
        self.assertEqual(f["hreflang_count"], 2)
        self.assertEqual(f["has_x_default"], 1)
        self.assertIn(("fr", "https://www.example.com/fr/a"), hreflang)


class SitemapParseTests(unittest.TestCase):
    def test_index(self):
        body = (b'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                b'<sitemap><loc>https://www.example.com/a.xml</loc></sitemap></sitemapindex>')
        kind, entries, _ = parse_sitemap(body)
        self.assertEqual((kind, entries), ("index", ["https://www.example.com/a.xml"]))

    def test_news_urlset(self):
        body = (b'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
                b'xmlns:news="http://www.google.com/schemas/sitemap-news/0.9"><url><loc>https://www.example.com/news/x'
                b'</loc><news:news><news:publication><news:name>Example</news:name><news:language>en'
                b'</news:language></news:publication><news:publication_date>2026-04-02</news:publication_date>'
                b'<news:title>X</news:title></news:news></url></urlset>')
        kind, entries, ns = parse_sitemap(body)
        self.assertEqual(kind, "urlset")
        self.assertEqual(entries[0]["news_pub_date"], "2026-04-02")
        self.assertEqual(entries[0]["news_language"], "en")
        self.assertTrue(any("sitemap-news" in n for n in ns))


class SchemaTests(unittest.TestCase):
    def test_schema_builds(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript(SCHEMA)
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
        for t in ("sitemaps", "sitemap_urls", "pages", "page_meta", "page_hreflang", "page_jsonld",
                  "page_headings", "page_html", "v_section_summary"):
            self.assertIn(t, names)



class PageTextTests(unittest.TestCase):
    def test_fallback_reader_keeps_main_text_and_outline_drops_menus(self):
        from seo_audit.content import page_text
        html = b"""<html><head><title>Best Store Builders</title><meta name="description" content="Five tested.">
        <script>var x=1</script></head><body><nav>Pricing Login</nav><main><h1>Best Store Builders</h1>
        <h2>Shopify</h2><p>Good for  big stores.</p><h3>Pricing</h3></main><footer>Terms</footer></body></html>"""
        t = page_text(html)
        self.assertEqual((t["title"], t["meta_description"]), ("Best Store Builders", "Five tested."))
        self.assertEqual(t["outline"], "H2: Shopify\nH3: Pricing")
        self.assertIn("Good for big stores.", t["text"])
        self.assertNotIn("Login", t["text"])
        self.assertNotIn("Terms", t["text"])

    def test_outline_from_markdown(self):
        from seo_audit.content import outline_from_markdown
        md = "Intro\n#### TL;DR\n## Why **Switching** Costs\ntext\n### Pricing\n# Not this"
        self.assertEqual(outline_from_markdown(md), "H4: TL;DR\nH2: Why **Switching** Costs\nH3: Pricing")


if __name__ == "__main__":
    unittest.main()
