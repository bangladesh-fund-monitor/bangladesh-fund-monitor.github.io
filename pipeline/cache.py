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
