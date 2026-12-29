"""Small, polite HTTP helper shared by every source finder."""
import time
import urllib.parse
import urllib.request
from html import unescape

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140 Safari/537.36",
    "Accept-Language": "en",
}
MAX_BYTES = 25_000_000


def fetch(url, timeout=25, tries=2):
    """Return the raw bytes behind a URL, retrying once. Raises on failure."""
    url = urllib.parse.quote(unescape(url).strip(), safe=":/?#[]@!$&'()*+,;=%")
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read(MAX_BYTES)
        except Exception as exc:  # network errors are all handled the same way
            last = exc
            time.sleep(1 + attempt)
    raise last


def fetch_text(url, **kw):
    return fetch(url, **kw).decode("utf-8", "replace")
