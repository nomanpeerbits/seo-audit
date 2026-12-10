"""Pull Google Search Console data through the official, read-only API and save it as JSON files.

What it writes (into the folder you give it, normally data/gsc/; <date> is today, YYYY-MM-DD):
  daily-<date>.json         clicks and impressions per day, for 16 months (plus a second series for FOCUS_COUNTRY)
  pages-<date>.json         every page, once for each comparison window
  queries-<date>.json       every search phrase, once for each comparison window
  page-queries-<date>.json  the searches behind each page, over the long "queries" window
  checks-<date>.json        "perf": each page's searches before / after the drop; "insp": URL Inspection results
Only these two Google addresses are ever called, and both only read data (nothing is submitted or changed):
  searchAnalytics/query   and   urlInspection/index:inspect

One-time setup, option A: a service account (best for repeat runs, no browser needed)
  1. In the Google Cloud console, create a project (or pick one) and enable "Google Search Console API".
  2. Under IAM > Service Accounts, create a service account, then Keys > Add key > JSON. Save the file somewhere safe,
     outside your git folder.
  3. In Search Console, open Settings > Users and permissions > Add user. Paste the service account's email address
     (it looks like name@project.iam.gserviceaccount.com) and give it "Restricted" access (read only).
  4. Put the path of the JSON file in audit.toml under [gsc] credentials = "...", or set the environment variable
     GOOGLE_APPLICATION_CREDENTIALS to that path.
One-time setup, option B: an OAuth client (you sign in as yourself in the browser, once)
  1. Same project and API as above. Under APIs & Services > Credentials, create an "OAuth client ID" of type
     "Desktop app" and download its JSON file.
  2. Point credentials at that file. The first run opens a browser to sign in; the permission asked for is read-only.
     The sign-in is then saved to <data folder>/gsc-token.json (readable by you only) and refreshed when it runs out.

Needs the packages google-auth, google-auth-oauthlib and requests. They are loaded only when you sign in,
so the rest of the tool works without them.

Limits: URL Inspection allows about 2,000 checks per property per day and 600 per minute. When Google says the quota
is used up, the run stops cleanly, saves what it has, and tells you how many pages are left. Run it again tomorrow:
pages already checked today are skipped, and the rest are continued.
"""
import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from . import site as cfg

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"      # the only permission this tool asks for
ANALYTICS_URL = "https://searchconsole.googleapis.com/webmasters/v3/sites/{prop}/searchAnalytics/query"
INSPECT_URL = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
ROW_LIMIT = 25000                                                   # the most rows Google returns per request
DAILY_BACK_DAYS = 486                                               # about 16 months
SAVE_EVERY = 25                                                     # inspections between saves
MAX_ERRORS_IN_A_ROW = 10                                            # stop if every check fails (wrong property, no access)


class GscError(Exception):
    """A Search Console problem with a plain message for the person running the tool. The command line prints
    str(error) and exits; it needs no traceback."""


class ApiError(GscError):
    def __init__(self, status, message):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


class PropertyAccessError(ApiError):
    """Google answered 403 or 404 to a report: the property name is wrong or the account has no access to it."""

    def __init__(self, status, message, prop):
        GscError.__init__(self, (f"Google would not return data for the property '{prop}' (HTTP {status}: {message}). "
                                 f"Check the property name under [gsc] property in audit.toml (a domain property looks like "
                                 f"sc-domain:example.com, a URL-prefix property like https://www.example.com/), and that "
                                 f"the account you signed in with, or the service account's email address, has been "
                                 f"added as a user of that property in Search Console."))
        self.status = status


class QuotaExceeded(ApiError):
    """Google says today's (or this minute's) quota is used up: stop and try again later."""


# ---------------------------------------------------------------- sign in
def _credentials_path(credentials=None):
    p = credentials or cfg.GSC_CREDENTIALS or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
    if not p:
        raise SystemExit("No Search Console credentials. Set [gsc] credentials in audit.toml, or the environment "
                         "variable GOOGLE_APPLICATION_CREDENTIALS, to a service-account or OAuth client JSON file. "
                         "See the top of seo_audit/gsc_api.py for the setup steps.")
    path = Path(p).expanduser()
    if not path.is_absolute():
        path = cfg.PROJECT_DIR / path                               # relative paths are relative to audit.toml
    if not path.exists():
        raise SystemExit(f"Credentials file not found: {path}")
    return path


_token_in_use = None          # the saved sign-in file of this run (None for a service account), for error messages


class SignInExpired(GscError):
    pass


def _expired(token=None):
    if token:
        return SignInExpired(f"Sign-in expired or revoked: delete {token} and run again (a browser window will open "
                             f"so you can sign in once more).")
    return SignInExpired("Sign-in failed: Google refused the service-account key. Check that the key has not been "
                         "deleted or disabled in the Google Cloud console, then run again.")


def _save_token(path, creds):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(creds.to_json())
    os.chmod(path, 0o600)


def session(credentials=None, token_path=None):
    """An authorized requests session (read-only scope). Service-account and OAuth client files are both accepted."""
    path = _credentials_path(credentials)
    from google.auth.transport.requests import AuthorizedSession, Request    # loaded here so the rest works without them
    info = json.loads(path.read_text(encoding="utf-8"))
    if info.get("type") == "service_account":
        from google.oauth2 import service_account
        creds = service_account.Credentials.from_service_account_file(str(path), scopes=[SCOPE])
    elif "installed" in info or "web" in info:
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.exceptions import RefreshError
        global _token_in_use
        token = Path(token_path) if token_path else cfg.DATA_DIR / "gsc-token.json"
        _token_in_use = token
        creds = Credentials.from_authorized_user_file(str(token), [SCOPE]) if token.exists() else None
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError as e:
                raise _expired(token) from e
            _save_token(token, creds)
        elif not creds or not creds.valid:
            creds = InstalledAppFlow.from_client_secrets_file(str(path), [SCOPE]).run_local_server(port=0)
            _save_token(token, creds)
    else:
        raise SystemExit(f"{path} is neither a service-account key nor an OAuth client file.")
    return AuthorizedSession(creds)


# ---------------------------------------------------------------- one request
def _message(r):
    try:
        return r.json()["error"]["message"]
    except Exception:
        return (getattr(r, "text", "") or "")[:200]


def _allowed(url):
    return url == INSPECT_URL or (url.startswith("https://searchconsole.googleapis.com/webmasters/v3/sites/")
                                  and url.endswith("/searchAnalytics/query"))


def _post(sess, url, body, retry_429=True, tries=4):
    """POST once, retrying server errors (and, for reports, 429) with a growing wait. Returns the response."""
    if not _allowed(url):
        raise ValueError(f"Refusing to call {url}: only the two read-only Search Console endpoints are allowed")
    for n in range(tries):
        try:
            r = sess.post(url, json=body, timeout=120)
        except OSError:                                             # network blip
            if n == tries - 1:
                raise
            time.sleep(2 ** n)
            continue
        except Exception as e:                                      # the saved sign-in no longer works
            if type(e).__name__ == "RefreshError":
                raise _expired(_token_in_use) from e
            raise
        if (r.status_code >= 500 or (r.status_code == 429 and retry_429)) and n < tries - 1:
            time.sleep(2 ** n)
            continue
        return r
    return r


# ---------------------------------------------------------------- search analytics
def query(sess, start, end, dimensions, filters=None, prop=None, delay=0.3, row_limit=ROW_LIMIT):
    """All rows for one report, following the pages of results. Each row: {keys, clicks, impressions, ctr, position}."""
    prop = prop or cfg.GSC_PROPERTY
    url = ANALYTICS_URL.format(prop=quote(prop, safe=""))
    rows, start_row = [], 0
    while True:
        body = {"startDate": str(start), "endDate": str(end), "dimensions": list(dimensions), "type": "web",
                "rowLimit": row_limit, "startRow": start_row, "dataState": "final"}
        if filters:
            body["dimensionFilterGroups"] = [{"groupType": "and", "filters": filters}]
        time.sleep(delay)                                           # be polite: a short pause before every request
        r = _post(sess, url, body)
        if r.status_code in (403, 404):
            raise PropertyAccessError(r.status_code, _message(r), prop)
        if r.status_code != 200:
            raise ApiError(r.status_code, _message(r))
        page = r.json().get("rows", [])
        rows += page
        if len(page) < row_limit:
            return rows
        start_row += len(page)


def _country(code):
    return [{"dimension": "country", "operator": "equals", "expression": code}]


def _m(row):
    return {"c": row.get("clicks", 0), "i": row.get("impressions", 0), "ctr": row.get("ctr"), "p": row.get("position")}


def pull_daily(sess, today, prop=None, country="", delay=0.3):
    start, end = today - timedelta(days=DAILY_BACK_DAYS), today - timedelta(days=2)
    series = lambda filters: [{"d": r["keys"][0], **_m(r)}  # noqa: E731
                              for r in query(sess, start, end, ["date"], filters, prop, delay)]
    out = {"pulled": str(today), "property": prop or cfg.GSC_PROPERTY, "all": series(None)}
    if country:
        out[country] = series(_country(country))
    return out


def pull_windows(sess, dimension, field, periods, today, prop=None, delay=0.3):
    """One report per comparison window (the 'queries' window is kept for the page-by-search pull)."""
    windows = {}
    for pid, (a, b) in periods.items():
        if pid == "queries":
            continue
        rows = query(sess, a, b, [dimension], None, prop, delay)
        windows[pid] = {"start": str(a), "end": str(b), "rows": [{field: r["keys"][0], **_m(r)} for r in rows]}
    return {"pulled": str(today), "windows": windows}


def pull_page_queries(sess, period, today, site_url, prop=None, delay=0.3):
    a, b = period
    pages = {}
    for r in query(sess, a, b, ["page", "query"], None, prop, delay):
        pages.setdefault(r["keys"][0], []).append({"q": r["keys"][1], "c": r.get("clicks", 0),
                                                   "i": r.get("impressions", 0), "p": r.get("position")})
    return {"pulled": str(today), "site": site_url + "/", "period": "queries", "start": str(a), "end": str(b),
            "pages": pages}


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def pull_perf(sess, periods, prop=None, delay=0.3):
    """Each page's searches and totals for the 'before' and 'after' windows, keyed 'page|before' / 'page|after'."""
    out = {}
    for pid in ("before", "after"):
        if pid not in periods:
            continue
        a, b = periods[pid]
        totals = {r["keys"][0]: r for r in query(sess, a, b, ["page"], None, prop, delay)}
        by_page = {}
        for r in query(sess, a, b, ["page", "query"], None, prop, delay):
            by_page.setdefault(r["keys"][0], []).append([r["keys"][1], r.get("clicks", 0), r.get("impressions", 0),
                                                         r.get("position")])
        for url, t in totals.items():
            out[f"{url}|{pid}"] = {"totals": [t.get("clicks", 0), t.get("impressions", 0), t.get("position")],
                                   "rows": by_page.get(url, []), "at": _now()}
    return out


# ---------------------------------------------------------------- URL Inspection
def inspect(sess, url, prop=None):
    """Ask Google about one URL. Returns the 'inspectionResult' part. Raises QuotaExceeded when the quota is used up."""
    r = _post(sess, INSPECT_URL, {"inspectionUrl": url, "siteUrl": prop or cfg.GSC_PROPERTY, "languageCode": "en-US"},
              retry_429=False)
    if r.status_code != 200:
        msg = _message(r)
        if r.status_code == 429 or "quota" in msg.lower():
            raise QuotaExceeded(r.status_code, msg)
        raise ApiError(r.status_code, msg)
    return r.json().get("inspectionResult", {})


def _words(state):
    """'BLOCKED_BY_META_TAG' -> 'blocked by meta tag'; unspecified states give ''."""
    return "" if not state or state.endswith("UNSPECIFIED") else state.replace("_", " ").lower()


def _crawl_time(s):
    if not s:
        return "", None
    s = re.sub(r"(\.\d{6})\d+", r"\1", s.replace("Z", "+00:00"))    # nanoseconds -> microseconds
    try:
        d = datetime.fromisoformat(s).astimezone(timezone.utc)
    except ValueError:
        return s, None
    return f"{d.day} {d:%b %Y, %H:%M:%S} UTC", d.date().isoformat()


def inspection_fields(result):
    """Turn Google's answer into the wording the old web-page check used (verdict, coverage, last crawl, ...)."""
    st = (result or {}).get("indexStatusResult", {})
    verdict, cov = st.get("verdict", ""), st.get("coverageState", "")
    if verdict == "PASS":
        v = "URL is on Google"
    elif verdict == "PARTIAL":
        v = "URL is on Google, but has issues"
    elif cov == "URL is unknown to Google":
        v = "URL is unknown to Google"
    else:
        v = "URL is not on Google"
    on_google = v.startswith("URL is on Google")
    last_crawl, last_day = _crawl_time(st.get("lastCrawlTime"))
    fetch, idx = st.get("pageFetchState", ""), st.get("indexingState", "")
    return {
        "verdict": v,
        "coverage": "Page is indexed" if on_google else "Page is not indexed" + (f": {cov}" if cov else ""),
        "last_crawl": last_crawl, "last_crawl_date": last_day,
        "crawled_as": {"MOBILE": "Googlebot smartphone", "DESKTOP": "Googlebot desktop"}.get(st.get("crawledAs"), ""),
        "crawl_allowed": {"ALLOWED": "Yes", "DISALLOWED": "No"}.get(st.get("robotsTxtState"), ""),
        "page_fetch": "Successful" if fetch == "SUCCESSFUL" else _words(fetch).capitalize(),
        "indexing_allowed": "Yes" if idx == "INDEXING_ALLOWED" else (f"No: {_words(idx)}" if _words(idx) else ""),
        "user_canonical": st.get("userCanonical", ""), "google_canonical": st.get("googleCanonical", ""),
        "referring_pages": " ".join(st.get("referringUrls", []) or []), "sitemaps": " ".join(st.get("sitemap", []) or []),
    }


def run_inspections(sess, urls, insp, save, limit=None, prop=None, delay=1.0, log=print):
    """Inspect URLs not yet done (insp is updated in place; save() is called every 25 checks and at the end)."""
    urls = list(dict.fromkeys(urls))
    todo = [u for u in urls if u not in insp or "err" in insp[u]]
    done = errors = in_a_row = 0
    stopped = None
    for url in todo:
        if limit is not None and done >= limit:
            stopped = "limit"
            break
        if done:
            time.sleep(delay)
        try:
            insp[url] = {"fields": inspection_fields(inspect(sess, url, prop)), "at": _now()}
            in_a_row = 0
        except QuotaExceeded as e:
            stopped = "quota"
            log(f"  Inspection quota reached ({e}). Saving; run again tomorrow to continue.")
            break
        except Exception as e:                                       # one bad URL must not stop the run
            insp[url] = {"err": str(e), "at": _now()}
            errors += 1
            in_a_row += 1
            if in_a_row >= MAX_ERRORS_IN_A_ROW:
                stopped = "errors"
                done += 1
                log(f"  {in_a_row} inspections failed in a row (last: {e}). Stopping: check access to the property.")
                break
        done += 1
        if done % SAVE_EVERY == 0:
            save()
            log(f"  {done} / {len(todo)} inspected")
    save()
    return {"done": done, "errors": errors, "skipped": len(urls) - len(todo), "remaining": len(todo) - done,
            "stopped": stopped}


# ---------------------------------------------------------------- everything
def _write(path, data):
    """Write to a temporary file, then rename, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


REUSE_DAYS = 3      # an inspection this recent still counts, so a site of over 2,000 pages finishes over several days


def _carry_over(out_dir, today, insp, days):
    """Copy successful inspections from the checks files of the last `days` days into today's, unless today has them.
    Each keeps its own "at" time, so the workbook still says when every page was checked."""
    n = 0
    for f in sorted(Path(out_dir).glob("checks-*.json"), reverse=True):
        try:
            day = date.fromisoformat(f.stem.removeprefix("checks-"))
        except ValueError:
            continue
        if day >= today or (today - day).days > days:
            continue
        for url, r in json.loads(f.read_text(encoding="utf-8")).get("insp", {}).items():
            if url not in insp and r.get("fields") and not r.get("err"):
                insp[url] = r
                n += 1
    return n


def pull_all(sess, out_dir, inspect_urls=(), limit=None, log=print, *, prop=None, site_url=None, periods=None,
             focus_country=None, today=None, delay=0.3, inspect_delay=1.0, reuse_days=REUSE_DAYS):
    """Run every pull and write the five files. Settings default to site.py; pass them to override (tests do).
    Returns a summary: row counts per file and how many inspections were done / are left."""
    out_dir, today = Path(out_dir), today or date.today()
    prop = prop or cfg.GSC_PROPERTY
    site_url = site_url or cfg.SITE
    periods = cfg.PERIODS if periods is None else periods
    country = cfg.FOCUS_COUNTRY if focus_country is None else focus_country
    f = lambda name: out_dir / f"{name}-{today}.json"  # noqa: E731
    summary = {"files": {}}

    log("Pulling daily totals...")
    d = pull_daily(sess, today, prop, country, delay)
    _write(f("daily"), d)
    summary["daily"] = len(d["all"])
    log("Pulling pages for each window...")
    p = pull_windows(sess, "page", "u", periods, today, prop, delay)
    _write(f("pages"), p)
    summary["pages"] = sum(len(w["rows"]) for w in p["windows"].values())
    log("Pulling search phrases for each window...")
    q = pull_windows(sess, "query", "q", periods, today, prop, delay)
    _write(f("queries"), q)
    summary["queries"] = sum(len(w["rows"]) for w in q["windows"].values())
    if "queries" in periods:
        log("Pulling the searches behind each page...")
        pq = pull_page_queries(sess, periods["queries"], today, site_url, prop, delay)
        _write(f("page-queries"), pq)
        summary["page_queries"] = len(pq["pages"])

    path = f("checks")                                              # resume: keep what today's file already holds
    checks = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    checks.update({"pulled": str(today), "property": prop})
    checks.setdefault("perf", {}).update(pull_perf(sess, periods, prop, delay))
    insp = checks.setdefault("insp", {})
    carried = _carry_over(out_dir, today, insp, reuse_days)       # big sites: inspections from the last few days count
    save = lambda: _write(path, checks)  # noqa: E731
    save()
    summary["perf"] = len(checks["perf"])
    if inspect_urls:
        log(f"Inspecting {len(set(inspect_urls))} URLs (about 2,000 a day are allowed)...")
        res = run_inspections(sess, inspect_urls, insp, save, limit, prop, inspect_delay, log)
        summary.update({"inspected": res["done"], "inspect_errors": res["errors"], "already_done": res["skipped"],
                        "remaining": res["remaining"], "stopped": res["stopped"]})
    summary["inspections_saved"] = len(insp)
    summary["carried_over"] = carried
    summary["files"] = {n: str(f(n)) for n in ("daily", "pages", "queries", "page-queries", "checks") if f(n).exists()}
    return summary
