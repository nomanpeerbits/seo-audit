"""The one place that says which website this run audits, read from the project's audit.toml.

Where the settings come from, first match wins:
  1. --config <file> on the command line (the CLI puts it in SEO_AUDIT_CONFIG before anything else loads)
  2. the SEO_AUDIT_CONFIG environment variable
  3. audit.toml in the current folder

Every other module reads the site, the comparison windows, the team names and the topic groups from here, so the code
names no website. See audit.example.toml for every setting, with comments.
"""
import os
import re
import tomllib
from datetime import date, timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
EXAMPLE = Path(__file__).resolve().parent / "audit.example.toml"


def _find():
    p = os.environ.get("SEO_AUDIT_CONFIG")
    if p:
        return Path(p).expanduser().resolve()
    here = Path.cwd() / "audit.toml"
    return here.resolve() if here.exists() else None


CONFIG_PATH = _find()
CONFIGURED = bool(CONFIG_PATH and CONFIG_PATH.exists())
if CONFIG_PATH and not CONFIGURED:
    raise SystemExit(f"Settings file not found: {CONFIG_PATH}")
_cfg = tomllib.loads((CONFIG_PATH if CONFIGURED else EXAMPLE).read_text(encoding="utf-8"))
PROJECT_DIR = CONFIG_PATH.parent if CONFIGURED else Path.cwd()

_site, _per = _cfg.get("site", {}), _cfg.get("periods", {})
_pages, _team, _rep, _gsc = _cfg.get("pages", {}), _cfg.get("team", {}), _cfg.get("report", {}), _cfg.get("gsc", {})

def _stop(msg):
    raise SystemExit(f"{CONFIG_PATH}: {msg}")


if CONFIGURED and not _site.get("url"):
    _stop('[site] url is missing. Set it to the site\'s address, for example url = "https://www.example.com".')
if CONFIGURED and not _per.get("drop_date"):
    _stop('[periods] drop_date is missing. Set it to the day Google traffic started to fall, for example '
          'drop_date = "2026-03-20" (or the day a migration or redesign went live).')
NAME = _site.get("name", "Example")
SITE = _site.get("url", "https://example.com").rstrip("/")
if not re.fullmatch(r"https?://[^/\s]+", SITE):
    _stop(f'[site] url must be the site\'s address only, like "https://www.example.com", not "{SITE}". To audit one '
          "section, keep the address and list the section in [pages] article_prefixes.")
MAIN_HOST = SITE.split("://", 1)[1]
HOST = MAIN_HOST.removeprefix("www.")                      # bare domain, e.g. example.com
ALT_HOST = HOST if MAIN_HOST.startswith("www.") else "www." + HOST   # the other form, must forward to MAIN_HOST
ALT_SITE = "https://" + ALT_HOST
OTHER_HOSTS = list(_site.get("other_hosts", []))            # e.g. staging.example.com: checked by verify-wayback
ROOT_SITEMAP = _site.get("sitemap", SITE + "/sitemap.xml")
BRAND_WORDS = [w.lower() for w in _site.get("brand_words", [HOST.split(".")[0]])]
CONTENT_SECTIONS = set(_pages.get("content_sections", []))

DATA_DIR = (PROJECT_DIR / _cfg.get("data_dir", "data")).resolve()
DB_PATH = DATA_DIR / _cfg.get("db_name", "audit.db")

# ---------------------------------------------------------------- Search Console
GSC_PROPERTY = _gsc.get("property", f"sc-domain:{HOST}")
GSC_CREDENTIALS = _gsc.get("credentials", "")              # service-account or OAuth client JSON; see docs/search-console.md
FOCUS_COUNTRY = _gsc.get("focus_country", "").strip().lower()              # optional 3-letter code (usa, gbr, ind): a second daily series
SEARCH_COUNTRY = _rep.get("search_country", "")            # 'Search Google (US) for ...' in the steps; empty = no country


# ---------------------------------------------------------------- comparison windows
def _d(s):
    return date.fromisoformat(str(s)) if s else None


def _win(key, default):
    v = _per.get(key)
    return (_d(v[0]), _d(v[1])) if v else default


DROP_DATE = _d(_per.get("drop_date")) or date.today() - timedelta(days=21)   # the fallback only serves init / --help
_complete = date.today() - timedelta(days=3)               # Search Console data is complete after about 2-3 days
BEFORE = _win("before", (DROP_DATE - timedelta(days=18), DROP_DATE - timedelta(days=1)))
# The windows never depend on the day you run a command, so a pull and a later build always agree. When the default
# 18 days after the drop are not complete yet, say so instead of quietly using a shorter window.
AFTER = _win("after", (DROP_DATE + timedelta(days=1), DROP_DATE + timedelta(days=18)))
AFTER_INCOMPLETE = CONFIGURED and "after" not in _per and AFTER[1] > _complete
if AFTER[1] < AFTER[0] or BEFORE[1] < BEFORE[0]:
    _stop("[periods] a window ends before it starts. Check before / after (dates are inclusive, YYYY-MM-DD).")
PEAK = _win("peak", None)                                  # optional: the best weeks before the fall
LAST_YEAR = _win("last_year", (AFTER[0] - timedelta(days=364), AFTER[1] - timedelta(days=364)))
QUERIES = _win("queries", (DROP_DATE - timedelta(days=75), AFTER[1]))   # the long window for each page's searches
DAILY_FROM = _d(_per.get("daily_from")) or DROP_DATE - timedelta(days=30)
UPDATE_NAME = _per.get("update_name", "")                  # e.g. "the March 2026 core update"
UPDATE_START = _d(_per.get("update_start")) or DROP_DATE
NEW_SINCE = _d(_pages.get("new_since")) or DROP_DATE - timedelta(days=45)   # newer pages: too early to judge

# Period ids used in the database (gsc_page_metrics.period, gsc_queries.period) and in the files the pulls write.
PERIODS = {"last_year": LAST_YEAR, "peak": PEAK, "before": BEFORE, "after": AFTER, "queries": QUERIES}
PERIODS = {k: v for k, v in PERIODS.items() if v}
NAMES = {"last_year": "Same weeks last year", "peak": "Peak", "before": "Before the drop", "after": "After the drop",
         "queries": "Search window"}


def fmt_day(d, year=True):
    return f"{d.day} {d:%b}" + (f" {d.year}" if year else "")


def span(pid, year=True):
    """'2 Mar–19 Mar 2026' for a period id, or '' when the period is not set."""
    if pid not in PERIODS:
        return ""
    a, b = PERIODS[pid]
    same_year = a.year == b.year
    return f"{fmt_day(a, not same_year)}–{fmt_day(b, year)}" if year else f"{fmt_day(a, False)}–{fmt_day(b, False)}"


def label(pid):
    """'Before the drop (2 Mar–19 Mar)'."""
    return f"{NAMES[pid]} ({span(pid, False)})"


def days(pid):
    a, b = PERIODS[pid]
    return (b - a).days + 1


# ---------------------------------------------------------------- pages, team, report
ARTICLE_PREFIXES = tuple(_pages.get("article_prefixes", ["/blog/"]))
HUB_PATHS = tuple(_pages.get("hub_paths", ["/"] + list(ARTICLE_PREFIXES)))
PAGE_TYPES = [tuple(x) for x in _pages.get("page_types", [[p, "Article"] for p in ARTICLE_PREFIXES])]
SKIP_WRONG_TITLE = tuple(_pages.get("skip_wrong_title", []))
EXCLUDE = [re.compile(p) for p in _pages.get("exclude_patterns", [])]   # addresses left out of the workbook
THIN_WORDS = int(_pages.get("thin_words", 300))

TEAM = {"dev": _team.get("dev", "Developer"), "content": _team.get("content", "Content team"),
        "owner": _team.get("owner", "Site owner (decision)"), "srv": _team.get("srv", "Developer (hosting)")}
DECIDER = _team.get("decider", "The site owner")            # 'The site owner to confirm' in the checklist
CMS = _team.get("cms", "the CMS")                           # 'Shorten the SEO title in the CMS'
REDIRECTS_IN = _team.get("redirects_in", "the server or CDN redirect rules")

TITLE = _rep.get("title") or f"{NAME} ({HOST}): why Google traffic fell, and what to fix"
PREPARED_BY = _rep.get("prepared_by", "")

CLUSTERS = [(c["name"], c.get("intent", ""), list(c.get("patterns", []))) for c in _cfg.get("clusters", [])]


def is_branded(query):
    q = (query or "").lower()
    return any(w in q for w in BRAND_WORDS)


def excluded(url):
    return any(p.search(url or "") for p in EXCLUDE)
