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

# The Dhaka Stock Exchange's own pages. Read under a plain name that says this is a program, not a browser.
EXCHANGE = "https://old.dse.com.bd/"
READER = {"User-Agent": "market-data-reader/1.0", "Accept-Language": "en"}


def fetch(url, timeout=25, tries=2, headers=HEADERS):
    """Return the raw bytes behind a URL, retrying on failure. Raises if every try fails."""
    url = urllib.parse.quote(unescape(url).strip(), safe=":/?#[]@!$&'()*+,;=%")
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read(MAX_BYTES)
        except Exception as exc:  # network errors are all handled the same way
            last = exc
            if attempt + 1 < tries:
                time.sleep(1 + attempt)
    raise last


def fetch_text(url, **kw):
    return fetch(url, **kw).decode("utf-8", "replace")


def fetch_exchange(path, timeout=30, tries=5):
    """A page of the exchange's site. It sometimes answers "502 Bad Gateway" for a moment, so it gets a few tries."""
    return fetch_text(EXCHANGE + path, timeout=timeout, tries=tries, headers=READER)
