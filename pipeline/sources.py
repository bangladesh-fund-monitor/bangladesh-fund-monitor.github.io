"""Find each fund's quarterly portfolio statements on its manager's own website.

find_reports() returns {fund: {"2026-09-30": [url, ...]}}. A fund whose site is down or
has been redesigned is listed in the second return value, so the run can report it.
"""
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from html import unescape

from .funds import FUNDS
from .http import fetch_text

QEND = {3: "03-31", 6: "06-30", 9: "09-30", 12: "12-31"}
MONTH = {"mar": 3, "jun": 6, "sep": 9, "dec": 12}


def period_of(label):
    """Read the quarter-end date out of a file name or link label, or None."""
    text = urllib.parse.unquote(label)
    # Months written as words first. Upload stamps ("19-05-2026-06-31-52-...") only look like dates.
    found = re.findall(r"(?i)(mar|jun|sep|dec)[a-z]*[\s,._\-]*(?:(?:30|31)(?:st|th)?)?[\s,._\-]*(20\d\d)", text)
    if found:
        mon, year = found[-1]
        return f"{year}-{QEND[MONTH[mon.lower()]]}"
    m = re.search(r"(?<![\d\-])(20\d\d)[-_](03|06|09|12)[-_](30|31)(?![\-_]?\d)", text)
    if m:
        return f"{m[1]}-{QEND[int(m[2])]}"
    return None


def _clean(html):
    return unescape(html.replace("\\/", "/").replace("\\u0026", "&").replace('\\"', '"'))


def _strip(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _anchors(html, base, manager):
    """Generic pages: every link to a file, labelled by its own name plus nearby text."""
    out = []
    for m in re.finditer(r'href="([^"]+?\.(?:pdf|xlsx)(?:[^"]*)?)"', html, re.I):
        url = urllib.parse.urljoin(base, m[1])
        inner = _strip(html[m.end(): m.end() + 260].split("</a>")[0].split(">", 1)[-1])
        name = urllib.parse.unquote(url.rsplit("/", 1)[-1])
        if not re.search(r"(?i)portfolio|statement|report|_FS|financial", name):
            # an unhelpful file name ("organized-1.pdf"): use the last dated heading above the link
            above = re.findall(r"([^<>\n]{8,140}20\d\d)[^<>\n]{0,12}<", html[max(0, m.start() - 1500): m.start()])
            inner += " " + above[-1] if above else ""
        out.append((name + " | " + inner, url))
    return out


def _vipb(html, base, manager):
    out = []
    for m in re.finditer(r"/api/download-file\?url=([^&\"]+)&(?:amp;)?filename=([^&\"]+)", html):
        out.append((urllib.parse.unquote(m[2]), urllib.parse.unquote(m[1])))
    return out


def _idlc(html, base, manager):
    return re.findall(r'"title":"([^"]+)","pdf":"([^"]+)"', html)


def _shanta(html, base, manager):
    return [(t, "https://cms.shanta-aml.com/admin/" + d)
            for t, d in re.findall(r'"title":"([^"]+)","document":"([^"]+\.pdf)"', html)]


def _ucb(html, base, manager):
    out = []
    for m in re.finditer(r'"name":"([^"]+)"', html):
        url = re.search(r'"url":"([^"]+\.pdf)"', html[m.end(): m.end() + 900])
        if url:
            out.append((m[1], urllib.parse.urljoin("https://admin.ucbasset.com", url[1])))
    return out


def _investit(html, base, manager):
    pat = r'id:"([0-9a-f\-]{36})",fundId:\d+,category:"portfolio",title:"([^"]+)",periodEnd:"([\d\-]+)"'
    return [(f"{t} {p.replace('-', '_')}", f"https://www.investitaml.com/api/documents/{i}/file")
            for i, t, p in re.findall(pat, html)]


READERS = {"VIPB": _vipb, "IDLC": _idlc, "Shanta": _shanta, "UCB": _ucb, "Investit": _investit}


def _is_portfolio(label):
    text = label.replace("_", " ").replace("-", " ")
    return bool(re.search(r"(?i)portfolio", text)) and not re.search(r"(?i)change|movement", text)


def find_reports():
    pages, problems, found = {}, [], {}

    def load(url):
        try:
            return url, _clean(fetch_text(url))
        except Exception as exc:
            return url, exc

    with ThreadPoolExecutor(8) as pool:
        pages = dict(pool.map(load, sorted({f[3] for f in FUNDS})))

    for name, manager, _type, page, match in FUNDS:
        html = pages[page]
        found[name] = {}
        if isinstance(html, Exception):
            problems.append(f"{name}: could not open {page} ({html})")
            continue
        for label, url in READERS.get(manager, _anchors)(html, page, manager):
            if not _is_portfolio(label + " " + url):
                continue
            if match and not re.search(match, urllib.parse.unquote(label + " " + url), re.I):
                continue
            period = period_of(label) or period_of(url.rsplit("/", 1)[-1])
            if period and url not in found[name].setdefault(period, []):
                found[name][period].append(url)
        if not found[name]:
            problems.append(f"{name}: no portfolio statements found on {page}")
    return found, problems


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    reports, issues = find_reports()
    for fund, periods in reports.items():
        late = {p: len(u) for p, u in sorted(periods.items()) if p >= "2025-12-31"}
        print(f"{fund:45s} total {len(periods):3d}  {late}")
    print("\n".join(issues) or "no problems")
