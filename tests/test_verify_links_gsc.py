"""Offline tests for verify.py (verdicts), links.py (link normalising, issue labels) and gsc_files.py (loading)."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from seo_audit import db
from seo_audit.gsc_files import load_all
from seo_audit.links import SCHEMA as LINK_SCHEMA, norm, write_issues
from seo_audit.site import SITE
from seo_audit.verify import variants, verdict

from seo_audit.site import ALT_SITE
BARE = ALT_SITE


def rec(**kw):
    base = {"kind": "page", "browser_first_status": 301, "browser_hops": 1, "browser_final_status": 200,
            "browser_final_url": SITE + "/blog/x/", "browser_canonical": SITE + "/blog/x/"}
    base.update(kw)
    return base


class VerdictTests(unittest.TestCase):
    def test_variants(self):
        v = variants("/blog/x/")
        self.assertEqual(v["https-alt-host"], BARE + "/blog/x/")
        self.assertEqual(v["http-alt-host"], BARE.replace("https://", "http://") + "/blog/x/")
        self.assertEqual(v["http-main-host"], SITE.replace("https://", "http://") + "/blog/x/")

    def test_verdicts(self):
        self.assertTrue(verdict(rec()).startswith("OK: one permanent redirect"))
        self.assertTrue(verdict(rec(browser_hops=2)).startswith("REDIRECT CHAIN: 2 hops"))
        self.assertTrue(verdict(rec(browser_first_status=302)).startswith("TEMPORARY"))
        self.assertEqual(verdict(rec(browser_first_status=None)), "does not resolve / no answer")
        self.assertEqual(verdict(rec(browser_final_status=404, browser_first_status=404)), "ends in 404")

    def test_duplicate_vs_asset(self):
        dup = rec(browser_first_status=200, browser_hops=0, browser_final_url=BARE + "/blog/x/")
        self.assertIn("DUPLICATE", verdict(dup))
        self.assertIn("canonical points to main host", verdict(dup))
        self.assertIn("asset served on a non-main host", verdict(dict(dup, kind="asset")))


class LinkTests(unittest.TestCase):
    def test_norm(self):
        base = SITE + "/blog/a/"
        self.assertEqual(norm("/blog/b/#top", base), SITE + "/blog/b/")
        self.assertEqual(norm("../c/", base), SITE + "/blog/c/")
        self.assertEqual(norm(BARE + "/d/", base), BARE + "/d/")       # non-www kept, so the redirect is caught
        self.assertIsNone(norm("https://example.org/", base))
        self.assertIsNone(norm("mailto:a@b.c", base))

    def test_write_issues_labels(self):
        conn = db.connect(Path(tempfile.mkdtemp()) / "t.db")
        conn.executescript(LINK_SCHEMA)
        conn.executemany("INSERT INTO page_links VALUES (?,?,?,?,?)", [
            (SITE + "/a/", SITE + "/gone/", "gone", 1, 0),
            (SITE + "/a/", SITE + "/moved", "moved", 1, 0),
            (SITE + "/b/", SITE + "/ok/", "ok", 1, 0)])
        conn.executemany("INSERT INTO link_targets VALUES (?,?,?,?,?,?)", [
            (SITE + "/gone/", 404, 0, 404, SITE + "/gone/", ""),
            (SITE + "/moved", 301, 1, 200, SITE + "/moved/", ""),
            (SITE + "/ok/", 200, 0, 200, SITE + "/ok/", "")])
        out = Path(tempfile.mkdtemp())
        self.assertEqual(write_issues(conn, out), 2)
        probs = {r["target"]: r["problem"] for r in csv.DictReader((out / "internal-link-issues.csv").read_text().splitlines())}
        self.assertTrue(probs[SITE + "/gone/"].startswith("BROKEN"))
        self.assertTrue(probs[SITE + "/moved"].startswith("links to a redirect"))


class GscLoadTests(unittest.TestCase):
    def test_page_queries_load_and_reload(self):
        conn = db.connect(Path(tempfile.mkdtemp()) / "t.db")
        gsc = Path(tempfile.mkdtemp())
        (gsc / "page-queries-2026-04-08.json").write_text(json.dumps(
            {"site": SITE + "/", "period": "queries", "start": "20260105", "end": "20260406",
             "country": "all", "complete": True, "pulled": "2026-04-08",
             "pages": {"/blog/x/": [{"q": "note app", "c": 2, "i": 50, "p": 4.1}, {"q": "", "i": 1}]}}))
        self.assertEqual(load_all(conn, gsc, log=lambda *_: None)["gsc_queries"], 1)
        load_all(conn, gsc, log=lambda *_: None)                     # safe to run twice: no doubled rows
        rows = conn.execute("SELECT url, query, impressions, start_date FROM gsc_queries").fetchall()
        self.assertEqual([tuple(r) for r in rows], [(SITE + "/blog/x/", "note app", 50, "2026-01-05")])


class CannibalTests(unittest.TestCase):
    def test_suggest_and_keeper(self):
        from seo_audit.cannibal import pick_keeper, suggest
        a, b, lp = SITE + "/blog/a/", SITE + "/blog/b/", SITE + "/product/"
        self.assertEqual(suggest(a, b, 0.6, 5)[0], "MERGE")
        self.assertEqual(suggest(lp, b, 0.6, 5)[0], "DIFFERENTIATE")      # a product page is never merged away
        self.assertEqual(suggest(a, b, 0.3, 5)[0], "DIFFERENTIATE")
        self.assertEqual(suggest(a, b, 0.9, 2)[0], "WATCH")                # one or two searches are not a topic
        total = {a: [4, 1000], b: [0, 500]}
        self.assertEqual(pick_keeper(a, b, total, {a: 70.0, b: 50.0}), (b, a))   # 4 vs 0 clicks: rank decides
        total[a][0] = 40
        self.assertEqual(pick_keeper(a, b, total, {a: 70.0, b: 50.0}), (a, b))   # clear click lead wins


if __name__ == "__main__":
    unittest.main()
