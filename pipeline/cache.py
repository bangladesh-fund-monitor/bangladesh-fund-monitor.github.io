"""Keep each downloaded report, and what was read from it, so nothing is fetched or scanned twice."""
import hashlib
import json
import os
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

from .http import fetch
from .reader import read

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache"


def _key(url):
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def _download(url):
    """Save the file itself. Returns an error message, or None when it worked."""
    CACHE.mkdir(exist_ok=True)
    path = CACHE / (_key(url) + ".bin")
    if path.exists() or (CACHE / (_key(url) + ".json")).exists():
        return None
    try:
        path.write_bytes(fetch(url, timeout=40))
        return None
    except Exception as exc:
        return f"download failed: {exc}"


def mark(url):
    """Fingerprint of the saved copy of a report, or None if it is not here."""
    path = CACHE / (_key(url) + ".bin")
    return hashlib.sha1(path.read_bytes()).hexdigest()[:16] if path.exists() else None


def replaced(marks):
    """Fetch reports again to see whether a manager has put a corrected file at the same address.

    `marks` is {url: fingerprint kept from last time, or None}. Returns {url: fingerprint} for every file that
    could be fetched. A changed file takes the place of the saved copy, so it is read afresh.
    """
    CACHE.mkdir(exist_ok=True)

    def look(url):
        try:
            data = fetch(url, timeout=40)
        except Exception:
            return url, None  # looked at again tomorrow
        mark = hashlib.sha1(data).hexdigest()[:16]
        if marks[url] and mark != marks[url]:
            (CACHE / (_key(url) + ".bin")).write_bytes(data)
            for ending in (".json", "-closer.json"):
                (CACHE / (_key(url) + ending)).unlink(missing_ok=True)
        return url, mark

    with ThreadPoolExecutor(6) as pool:
        return {url: mark for url, mark in pool.map(look, marks) if mark}


def load(url, closer=False):
    """Return {"url", "kind", "pages"} for one report, reading it only the first time."""
    path = CACHE / (_key(url) + ("-closer" if closer else "") + ".json")
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    error = _download(url)
    if error:
        raise RuntimeError(error)
    kind, pages = read((CACHE / (_key(url) + ".bin")).read_bytes(), closer)
    item = {"url": url, "kind": kind, "pages": pages}
    path.write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
    return item


def _try_load(url):
    try:
        load(url)
        return url, None
    except Exception as exc:
        return url, str(exc)


def warm(urls, workers=None):
    """Download all files at once, then read them in a few processes. Returns {url: error}."""
    workers = workers or min(5, os.cpu_count() or 2)
    todo = [u for u in dict.fromkeys(urls) if not (CACHE / (_key(u) + ".json")).exists()]
    if not todo:
        return {}
    with ThreadPoolExecutor(8) as pool:
        errors = {u: e for u, e in zip(todo, pool.map(_download, todo)) if e}
    ready = [u for u in todo if u not in errors]
    if ready:
        with ProcessPoolExecutor(min(workers, len(ready))) as pool:
            errors.update({u: e for u, e in pool.map(_try_load, ready) if e})
    return errors
