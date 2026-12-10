"""Tests for the Search Console API pulls. A fake session stands in for Google: no network, no google libraries."""
import json
import sys
import tempfile
import types
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from seo_audit import gsc_api as g

TODAY = date(2026, 4, 10)
PROP = "sc-domain:example.com"
PERIODS = {"last_year": (date(2025, 3, 21), date(2025, 4, 7)), "before": (date(2026, 3, 2), date(2026, 3, 19)),
           "after": (date(2026, 3, 21), date(2026, 4, 7)), "queries": (date(2026, 1, 5), date(2026, 4, 6))}
A, B = "https://www.example.com/a", "https://www.example.com/b"


class Resp:
    def __init__(self, status=200, data=None, text=""):
        self.status_code, self._data, self.text = status, data if data is not None else {}, text

    def json(self):
        return self._data


class FakeSession:
    """Answers search-analytics calls by their dimensions and inspections by URL; records every request."""

    def __init__(self, analytics=None, inspections=None, quota_after=None):
        self.calls = []
        self.analytics = analytics or {}          # tuple(dimensions) -> list of rows (or a function of the body)
        self.inspections = inspections or {}      # url -> inspectionResult dict
        self.quota_after = quota_after            # answer 429 once this many inspections were served
        self.served = 0

    def post(self, url, json=None, **kw):
        self.calls.append((url, json))
        if url == g.INSPECT_URL:
            if self.quota_after is not None and self.served >= self.quota_after:
                return Resp(429, {"error": {"message": "Quota exceeded for quota metric"}})
            self.served += 1
            return Resp(200, {"inspectionResult": self.inspections.get(json["inspectionUrl"], {})})
        rows = self.analytics.get(tuple(json["dimensions"]), [])
        rows = rows(json) if callable(rows) else rows
        return Resp(200, {"rows": rows[json["startRow"]:json["startRow"] + json["rowLimit"]]})


def row(*keys, c=1, i=10, ctr=0.1, p=3.5):
    return {"keys": list(keys), "clicks": c, "impressions": i, "ctr": ctr, "position": p}


def indexed():
    return {"indexStatusResult": {
        "verdict": "PASS", "coverageState": "Submitted and indexed", "robotsTxtState": "ALLOWED",
        "indexingState": "INDEXING_ALLOWED", "lastCrawlTime": "2026-04-04T05:22:32.123456789Z",
        "pageFetchState": "SUCCESSFUL", "googleCanonical": A, "userCanonical": A, "sitemap": ["https://www.example.com/sitemap.xml"],
        "referringUrls": ["https://www.example.com/", "https://www.example.com/blog/"], "crawledAs": "MOBILE"}}


class Base(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(g.time, "sleep")
        patch.start()
        self.addCleanup(patch.stop)


class QueryTests(Base):
    def test_pagination_stops_at_short_page(self):
        s = FakeSession({("page",): [row(f"https://www.example.com/{n}") for n in range(5)]})
        rows = g.query(s, date(2025, 5, 8), date(2025, 6, 7), ["page"], prop=PROP, row_limit=2)
        self.assertEqual(len(rows), 5)
        self.assertEqual([c[1]["startRow"] for c in s.calls], [0, 2, 4])     # 2, 2, then a short page of 1: stop

    def test_exact_multiple_asks_once_more(self):
        s = FakeSession({("page",): [row("x"), row("y")]})
        self.assertEqual(len(g.query(s, date(2025, 5, 8), date(2025, 5, 9), ["page"], prop=PROP, row_limit=2)), 2)
        self.assertEqual([c[1]["startRow"] for c in s.calls], [0, 2])

    def test_request_body_and_url(self):
        s = FakeSession()
        g.query(s, date(2025, 5, 8), date(2025, 6, 7), ["date"], g._country("usa"), prop=PROP)
        url, body = s.calls[0]
        self.assertEqual(url, "https://searchconsole.googleapis.com/webmasters/v3/sites/sc-domain%3Aexample.com/"
                              "searchAnalytics/query")
        self.assertEqual(body, {"startDate": "2025-05-08", "endDate": "2025-06-07", "dimensions": ["date"],
                                "type": "web", "rowLimit": 25000, "startRow": 0, "dataState": "final",
                                "dimensionFilterGroups": [{"groupType": "and", "filters": [
                                    {"dimension": "country", "operator": "equals", "expression": "usa"}]}]})

    def test_no_filter_key_without_filters(self):
        s = FakeSession()
        g.query(s, date(2025, 5, 8), date(2025, 5, 9), ["page"], prop=PROP)
        self.assertNotIn("dimensionFilterGroups", s.calls[0][1])

    def test_error_response_raises(self):
        class Bad(FakeSession):
            def post(self, url, json=None, **kw):
                return Resp(403, {"error": {"message": "User does not have access"}})
        with self.assertRaisesRegex(g.ApiError, "does not have access"):
            g.query(Bad(), date(2025, 5, 8), date(2025, 5, 9), ["page"], prop=PROP)

    def test_server_error_is_retried(self):
        class Flaky(FakeSession):
            def post(self, url, json=None, **kw):
                self.calls.append((url, json))
                return Resp(503) if len(self.calls) < 3 else Resp(200, {"rows": [row("x")]})
        s = Flaky()
        self.assertEqual(len(g.query(s, date(2025, 5, 8), date(2025, 5, 9), ["page"], prop=PROP)), 1)
        self.assertEqual(len(s.calls), 3)

    def test_other_urls_are_refused(self):
        with self.assertRaises(ValueError):
            g._post(FakeSession(), "https://searchconsole.googleapis.com/webmasters/v3/sites/x/sitemaps/y", {})
        with self.assertRaises(ValueError):
            g._post(FakeSession(), "https://indexing.googleapis.com/v3/urlNotifications:publish", {})


class InspectionFieldTests(unittest.TestCase):
    def test_indexed(self):
        f = g.inspection_fields(indexed())
        self.assertEqual(f["verdict"], "URL is on Google")
        self.assertEqual(f["coverage"], "Page is indexed")
        self.assertEqual(f["last_crawl"], "4 Apr 2026, 05:22:32 UTC")
        self.assertEqual(f["last_crawl_date"], "2026-04-04")
        self.assertEqual((f["crawled_as"], f["crawl_allowed"], f["page_fetch"], f["indexing_allowed"]),
                         ("Googlebot smartphone", "Yes", "Successful", "Yes"))
        self.assertEqual(f["referring_pages"], "https://www.example.com/ https://www.example.com/blog/")
        self.assertEqual((f["user_canonical"], f["google_canonical"]), (A, A))
        self.assertEqual(f["sitemaps"], "https://www.example.com/sitemap.xml")

    def test_partial_has_issues(self):
        f = g.inspection_fields({"indexStatusResult": {"verdict": "PARTIAL", "coverageState": "Indexed, with issues"}})
        self.assertEqual(f["verdict"], "URL is on Google, but has issues")
        self.assertEqual(f["coverage"], "Page is indexed")

    def test_crawled_not_indexed(self):
        f = g.inspection_fields({"indexStatusResult": {
            "verdict": "NEUTRAL", "coverageState": "Crawled - currently not indexed", "robotsTxtState": "ALLOWED",
            "indexingState": "INDEXING_ALLOWED", "lastCrawlTime": "2026-03-12T01:02:03Z", "crawledAs": "DESKTOP",
            "pageFetchState": "SUCCESSFUL"}})
        self.assertEqual(f["verdict"], "URL is not on Google")
        self.assertEqual(f["coverage"], "Page is not indexed: Crawled - currently not indexed")
        self.assertEqual(f["last_crawl"], "12 Mar 2026, 01:02:03 UTC")
        self.assertEqual(f["crawled_as"], "Googlebot desktop")

    def test_unknown_to_google(self):
        f = g.inspection_fields({"indexStatusResult": {"verdict": "NEUTRAL", "coverageState": "URL is unknown to Google"}})
        self.assertEqual(f["verdict"], "URL is unknown to Google")
        self.assertEqual(f["coverage"], "Page is not indexed: URL is unknown to Google")
        self.assertEqual((f["last_crawl"], f["last_crawl_date"], f["crawled_as"], f["crawl_allowed"]), ("", None, "", ""))
        self.assertEqual(f["page_fetch"], "")

    def test_blocked_by_robots_and_meta_tag(self):
        f = g.inspection_fields({"indexStatusResult": {
            "verdict": "NEUTRAL", "coverageState": "Blocked by robots.txt", "robotsTxtState": "DISALLOWED",
            "indexingState": "BLOCKED_BY_META_TAG", "pageFetchState": "BLOCKED_ROBOTS_TXT"}})
        self.assertEqual(f["verdict"], "URL is not on Google")
        self.assertEqual(f["coverage"], "Page is not indexed: Blocked by robots.txt")
        self.assertEqual((f["crawl_allowed"], f["indexing_allowed"], f["page_fetch"]),
                         ("No", "No: blocked by meta tag", "Blocked robots txt"))

    def test_empty_result(self):
        f = g.inspection_fields({})
        self.assertEqual(f["verdict"], "URL is not on Google")
        self.assertEqual(f["coverage"], "Page is not indexed")


class PullAllTests(Base):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "gsc"

    def analytics(self):
        return {("date",): lambda b: [row("2026-03-08", c=5, i=50)] if "dimensionFilterGroups" not in b
                else [row("2026-03-08", c=2, i=20)],
                ("page",): [row(A, c=4, i=40, p=2.0), row(B, c=1, i=9, p=8.0)],
                ("query",): [row("seo audit", c=3, i=30)],
                ("page", "query"): [row(A, "seo audit", c=3, i=30, p=2.5)]}

    def run_all(self, sess, **kw):
        kw.setdefault("log", lambda *a: None)
        kw.setdefault("focus_country", "usa")
        return g.pull_all(sess, self.out, prop=PROP, site_url="https://www.example.com", periods=PERIODS,
                          today=TODAY, **kw)

    def load(self, name):
        return json.loads((self.out / f"{name}-{TODAY}.json").read_text(encoding="utf-8"))

    def test_recent_inspections_from_earlier_days_carry_over(self):
        """A site of over 2,000 pages finishes over several days: yesterday's checks count, old ones do not."""
        from datetime import timedelta
        self.out.mkdir(parents=True)
        done = {"fields": {"verdict": "URL is on Google"}, "at": "2026-04-09T10:00:00Z"}
        (self.out / f"checks-{TODAY - timedelta(days=1)}.json").write_text(json.dumps({"insp": {A: done}}))
        (self.out / f"checks-{TODAY - timedelta(days=9)}.json").write_text(json.dumps({"insp": {B: done}}))
        s = FakeSession(self.analytics(), {A: indexed(), B: indexed()})
        summary = self.run_all(s, inspect_urls=[A, B])
        inspected = [b["inspectionUrl"] for u, b in s.calls if u == g.INSPECT_URL]
        self.assertEqual(inspected, [B])                       # A was checked yesterday; B's check is 9 days old
        self.assertEqual(summary["carried_over"], 1)
        self.assertEqual(self.load("checks")["insp"][A]["at"], "2026-04-09T10:00:00Z")   # keeps its own date

    def test_file_shapes(self):
        s = FakeSession(self.analytics(), {A: indexed(), B: {"indexStatusResult": {"verdict": "NEUTRAL",
                                                                                   "coverageState": "URL is unknown to Google"}}})
        summary = self.run_all(s, inspect_urls=[A, B])

        daily = self.load("daily")
        self.assertEqual(daily["pulled"], "2026-04-10")
        self.assertEqual(daily["property"], PROP)
        self.assertEqual(daily["all"], [{"d": "2026-03-08", "c": 5, "i": 50, "ctr": 0.1, "p": 3.5}])
        self.assertEqual(daily["usa"][0]["c"], 2)
        first = next(b for u, b in s.calls if b["dimensions"] == ["date"])
        self.assertEqual((first["startDate"], first["endDate"]), ("2024-12-10", "2026-04-08"))   # 486 days back, 2 back

        pages = self.load("pages")
        self.assertEqual(set(pages["windows"]), {"last_year", "before", "after"})        # not "queries"
        self.assertEqual(pages["windows"]["before"]["start"], "2026-03-02")
        self.assertEqual(pages["windows"]["before"]["rows"][0], {"u": A, "c": 4, "i": 40, "ctr": 0.1, "p": 2.0})

        queries = self.load("queries")
        self.assertEqual(set(queries["windows"]), {"last_year", "before", "after"})
        self.assertEqual(queries["windows"]["after"]["rows"][0]["q"], "seo audit")

        pq = self.load("page-queries")
        self.assertEqual((pq["site"], pq["period"], pq["start"], pq["end"]),
                         ("https://www.example.com/", "queries", "2026-01-05", "2026-04-06"))
        self.assertEqual(pq["pages"], {A: [{"q": "seo audit", "c": 3, "i": 30, "p": 2.5}]})
        self.assertTrue(any(b["dimensions"] == ["page", "query"] and b["startDate"] == "2026-01-05" for _, b in s.calls))

        checks = self.load("checks")
        self.assertEqual(set(checks["perf"]), {f"{u}|{w}" for u in (A, B) for w in ("before", "after")})
        a_before = checks["perf"][f"{A}|before"]
        self.assertEqual(a_before["totals"], [4, 40, 2.0])
        self.assertEqual(a_before["rows"], [["seo audit", 3, 30, 2.5]])
        self.assertEqual(checks["perf"][f"{B}|after"]["rows"], [])
        self.assertRegex(a_before["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(checks["insp"][A]["fields"]["verdict"], "URL is on Google")
        self.assertEqual(checks["insp"][B]["fields"]["verdict"], "URL is unknown to Google")
        self.assertIn("at", checks["insp"][A])
        self.assertEqual(summary["inspected"], 2)
        self.assertEqual(summary["remaining"], 0)
        self.assertEqual(sorted(summary["files"]), ["checks", "daily", "page-queries", "pages", "queries"])
        self.assertEqual([p.name for p in self.out.glob("*.tmp")], [])

    def test_no_country_series_without_focus_country(self):
        s = FakeSession(self.analytics())
        self.run_all(s, focus_country="")
        self.assertNotIn("usa", self.load("daily"))
        self.assertFalse(any("dimensionFilterGroups" in b for _, b in s.calls))

    def test_only_the_two_endpoints_are_called(self):
        s = FakeSession(self.analytics(), {A: indexed()})
        self.run_all(s, inspect_urls=[A])
        prefix = "https://searchconsole.googleapis.com/webmasters/v3/sites/sc-domain%3Aexample.com/searchAnalytics/query"
        for url, body in s.calls:
            self.assertIn(url, (prefix, g.INSPECT_URL))
            if url == g.INSPECT_URL:
                self.assertEqual(body, {"inspectionUrl": A, "siteUrl": PROP, "languageCode": "en-US"})

    def test_resume_skips_done_and_retries_errors(self):
        s1 = FakeSession(self.analytics(), {A: indexed()})
        self.run_all(s1, inspect_urls=[A])
        checks = self.load("checks")
        checks["insp"][B] = {"err": "HTTP 500: boom", "at": "2026-04-10T10:00:00Z"}
        (self.out / f"checks-{TODAY}.json").write_text(json.dumps(checks))

        s2 = FakeSession(self.analytics(), {A: indexed(), B: indexed(), "https://www.example.com/c": indexed()})
        summary = self.run_all(s2, inspect_urls=[A, B, "https://www.example.com/c"])
        asked = [b["inspectionUrl"] for u, b in s2.calls if u == g.INSPECT_URL]
        self.assertEqual(asked, [B, "https://www.example.com/c"])             # A was done today
        self.assertEqual((summary["inspected"], summary["already_done"]), (2, 1))
        merged = self.load("checks")["insp"]
        self.assertEqual(set(merged), {A, B, "https://www.example.com/c"})
        self.assertNotIn("err", merged[B])
        self.assertEqual(merged[A]["at"], checks["insp"][A]["at"])            # untouched

    def test_quota_stops_cleanly_and_reports_remainder(self):
        urls = [f"https://www.example.com/p{n}" for n in range(6)]
        s = FakeSession(self.analytics(), {u: indexed() for u in urls}, quota_after=2)
        summary = self.run_all(s, inspect_urls=urls)
        self.assertEqual((summary["inspected"], summary["remaining"], summary["stopped"]), (2, 4, "quota"))
        self.assertEqual(len([1 for u, _ in s.calls if u == g.INSPECT_URL]), 3)   # the 429 was not retried
        self.assertEqual(set(self.load("checks")["insp"]), set(urls[:2]))          # saved, no error entries
        # tomorrow's quota: the rest continues from the saved file
        s2 = FakeSession(self.analytics(), {u: indexed() for u in urls})
        summary = self.run_all(s2, inspect_urls=urls)
        self.assertEqual((summary["inspected"], summary["remaining"], summary["stopped"]), (4, 0, None))

    def test_limit(self):
        urls = [f"https://www.example.com/p{n}" for n in range(5)]
        s = FakeSession(self.analytics(), {u: indexed() for u in urls})
        summary = self.run_all(s, inspect_urls=urls, limit=3)
        self.assertEqual((summary["inspected"], summary["remaining"], summary["stopped"]), (3, 2, "limit"))

    def test_saves_every_25_inspections(self):
        urls = [f"https://www.example.com/p{n}" for n in range(30)]
        s = FakeSession(self.analytics(), {u: indexed() for u in urls})
        saves = []
        real = g._write
        with mock.patch.object(g, "_write", side_effect=lambda p, d: (saves.append(len(d.get("insp", {}))), real(p, d))):
            self.run_all(s, inspect_urls=urls)
        self.assertIn(25, saves)                                              # a save after the 25th
        self.assertEqual(saves[-1], 30)

    def test_one_failed_url_is_recorded_and_the_run_continues(self):
        class Picky(FakeSession):
            def post(self, url, json=None, **kw):
                if url == g.INSPECT_URL and json["inspectionUrl"] == B:
                    self.calls.append((url, json))
                    return Resp(400, {"error": {"message": "URL not under property"}})
                return super().post(url, json=json, **kw)
        s = Picky(self.analytics(), {A: indexed(), "https://www.example.com/c": indexed()})
        summary = self.run_all(s, inspect_urls=[A, B, "https://www.example.com/c"])
        insp = self.load("checks")["insp"]
        self.assertIn("URL not under property", insp[B]["err"])
        self.assertIn("fields", insp["https://www.example.com/c"])
        self.assertEqual((summary["inspected"], summary["inspect_errors"]), (3, 1))


class PlainErrorTests(Base):
    """Problems a person can fix come out as a GscError with a plain message (the command line prints it, no traceback)."""

    def test_errors_share_one_base_class(self):
        for cls in (g.ApiError, g.QuotaExceeded, g.PropertyAccessError, g.SignInExpired):
            self.assertTrue(issubclass(cls, g.GscError))

    def _answer(self, status, message):
        class Bad(FakeSession):
            def post(self, url, json=None, **kw):
                return Resp(status, {"error": {"message": message}})
        return Bad()

    def test_403_names_the_property_and_what_to_check(self):
        for status in (403, 404):
            with self.assertRaises(g.GscError) as cm:
                g.query(self._answer(status, "no access"), date(2026, 3, 1), date(2026, 3, 2), ["page"], prop=PROP)
            msg = str(cm.exception)
            self.assertIn(PROP, msg)
            self.assertIn("audit.toml", msg)
            self.assertIn("has been added as a user", msg)
            self.assertIn(str(status), msg)

    def test_other_http_errors_stay_api_errors(self):
        with self.assertRaises(g.ApiError) as cm:
            g.query(self._answer(400, "bad request"), date(2026, 3, 1), date(2026, 3, 2), ["page"], prop=PROP)
        self.assertNotIsInstance(cm.exception, g.PropertyAccessError)

    def test_revoked_token_during_a_request(self):
        class RefreshError(Exception):                     # same class name as google.auth.exceptions.RefreshError
            pass

        class Revoked(FakeSession):
            def post(self, url, json=None, **kw):
                raise RefreshError("invalid_grant")
        with mock.patch.object(g, "_token_in_use", Path("/x/data/gsc-token.json")):
            with self.assertRaises(g.SignInExpired) as cm:
                g.query(Revoked(), date(2026, 3, 1), date(2026, 3, 2), ["page"], prop=PROP)
        self.assertIn("Sign-in expired or revoked: delete /x/data/gsc-token.json and run again", str(cm.exception))

    def test_revoked_token_when_signing_in(self):
        class RefreshError(Exception):
            pass

        class Creds:
            expired, refresh_token, valid = True, "r", False

            def refresh(self, request):
                raise RefreshError("invalid_grant: Token has been expired or revoked.")

        mods = {n: types.ModuleType(n) for n in (
            "google", "google.auth", "google.auth.transport", "google.auth.transport.requests", "google.auth.exceptions",
            "google.oauth2", "google.oauth2.credentials", "google_auth_oauthlib", "google_auth_oauthlib.flow")}
        mods["google.auth.exceptions"].RefreshError = RefreshError
        mods["google.auth.transport.requests"].AuthorizedSession = object
        mods["google.auth.transport.requests"].Request = lambda: None
        mods["google.oauth2.credentials"].Credentials = types.SimpleNamespace(from_authorized_user_file=lambda *a: Creds())
        mods["google_auth_oauthlib.flow"].InstalledAppFlow = object
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(sys.modules, mods), \
                mock.patch.object(g, "_token_in_use", None):
            client, token = Path(d) / "client.json", Path(d) / "gsc-token.json"
            client.write_text('{"installed": {}}')
            token.write_text("{}")
            with self.assertRaises(g.SignInExpired) as cm:
                g.session(credentials=str(client), token_path=token)
        self.assertIn(f"delete {token} and run again", str(cm.exception))


class SignInTests(unittest.TestCase):
    def test_missing_credentials_message(self):
        with mock.patch.object(g.cfg, "GSC_CREDENTIALS", ""), mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(SystemExit, "No Search Console credentials"):
                g.session()

    def test_token_file_is_private(self):
        class Creds:
            def to_json(self):
                return "{}"
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sub" / "gsc-token.json"
            g._save_token(path, Creds())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_scope_is_read_only(self):
        self.assertEqual(g.SCOPE, "https://www.googleapis.com/auth/webmasters.readonly")


if __name__ == "__main__":
    unittest.main()
