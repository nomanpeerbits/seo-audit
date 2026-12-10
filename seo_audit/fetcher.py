"""Polite HTTP fetching: one shared user agent, retries with backoff on 429/5xx."""
import time
import urllib.error
import urllib.request

USER_AGENT = "Mozilla/5.0 (compatible; seo-audit/1.0)"
RETRY_STATUSES = {429, 500, 502, 503, 504}


class Response:
    def __init__(self, url, status, final_url, headers, body, ms, error=None):
        self.url = url
        self.status = status
        self.final_url = final_url
        self.headers = headers  # dict, lower-case keys
        self.body = body        # bytes
        self.ms = ms
        self.error = error


def fetch(url, timeout=30, retries=3, max_bytes=5_000_000):
    """GET a URL, following redirects. Never raises; errors land in Response.error."""
    delay = 2.0
    for attempt in range(retries + 1):
        start = time.monotonic()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read(max_bytes)
                headers = {k.lower(): v for k, v in r.headers.items()}
                return Response(url, r.status, r.geturl(), headers, body, _ms(start))
        except urllib.error.HTTPError as e:
            headers = {k.lower(): v for k, v in (e.headers or {}).items()}
            if e.code in RETRY_STATUSES and attempt < retries:
                wait = _retry_after(headers) or delay
                time.sleep(wait)
                delay *= 2
                continue
            body = e.read(max_bytes) if hasattr(e, "read") else b""
            return Response(url, e.code, e.geturl() or url, headers, body, _ms(start))
        except Exception as e:  # network error, timeout
            if attempt < retries:
                time.sleep(delay)
                delay *= 2
                continue
            return Response(url, None, url, {}, b"", _ms(start), error=f"{type(e).__name__}: {e}"[:300])


def _ms(start):
    return int((time.monotonic() - start) * 1000)


def _retry_after(headers):
    try:
        return min(float(headers.get("retry-after", "")), 60)
    except ValueError:
        return None
