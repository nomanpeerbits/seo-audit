"""Loading the live URL Inspection results and the per-page search pulls (no network)."""
import sqlite3
import unittest

from seo_audit import live

class LoadTest(unittest.TestCase):
    def test_is_indexed(self):
        self.assertTrue(live.is_indexed("URL is on Google"))
        self.assertTrue(live.is_indexed("URL is on Google, but has issues"))
        self.assertFalse(live.is_indexed("URL is not on Google"))

    def test_load_api_format(self):
        """Files written by gsc-pull carry plain fields and exact totals, and may use full addresses."""
        import json
        import tempfile
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE gsc_queries (url, period, country, query, clicks, impressions, ctr, position, "
                     "start_date, end_date, fetched_at, PRIMARY KEY (url, period, country, query))")
        url = "https://www.example.com/blog/b/"
        fields = {"verdict": "URL is not on Google", "coverage": "Page is not indexed: Discovered - currently not indexed",
                  "last_crawl": "", "last_crawl_date": None, "crawl_allowed": "Yes"}
        d = {"insp": {url: {"fields": fields, "at": "2026-04-09T12:00:00Z"}, "/blog/c/": {"err": "quota", "at": "x"}},
             "perf": {url + "|after": {"totals": [3, 2500, 12.4], "rows": [["note app", 1, 900, 11.0]], "at": "x"}}}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(d, fh)
        self.assertEqual(live.load_live(conn, fh.name, log=lambda *a: None), (1, 1, 1))
        self.assertEqual(conn.execute("SELECT clicks, impressions, position, exact, period FROM gsc_page_window").fetchone(),
                         (3, 2500, 12.4, 1, "after"))
        row = live.inspected(conn)[url]
        self.assertEqual((row["verdict"], row["last_crawl_date"]), ("URL is not on Google", None))
        self.assertEqual(conn.execute("SELECT query, impressions FROM gsc_queries").fetchone(), ("note app", 900))


if __name__ == "__main__":
    unittest.main()
