"""DSEX closing values from the Dhaka Stock Exchange's own market summary archive."""
import datetime as dt
import json
import re

from .cache import ROOT
from .http import fetch_text

FILE = ROOT / "data" / "dsex.json"
CLOSES = ROOT / "data" / "closes.json"
DAY = "https://old.dsebd.org/day_end_archive.php?startDate={0}&endDate={0}&inst=All%20Instrument&archive=data"
URL = "https://old.dsebd.org/market_summary.php?startDate={}&endDate={}&archive=data"


def fetch_days(start, end):
    """{date: close} for every trading day in the range."""
    page = fetch_text(URL.format(start, end), timeout=60)
    text = re.sub(r"\s+", " ", re.sub(r"<script.*?</script>|<[^>]+>", " ", page, flags=re.S))
    out = {}
    for m in re.finditer(r"Market Summary of (\w{3} \d{2}, \d{4}) DSEX Index ([\d,]+\.\d+)", text):
        day = dt.datetime.strptime(m[1], "%b %d, %Y").date().isoformat()
        out[day] = round(float(m[2].replace(",", "")), 2)
    return out


def refresh(today=None, since="2025-12-01"):
    """Add any days we do not have yet. Safe to run every day."""
    today = today or dt.date.today()
    days = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}
    start = dt.date.fromisoformat(max(days) if days else since) - dt.timedelta(days=5 if days else 0)
    while start <= today:
        end = min(start + dt.timedelta(days=92), today)
        days.update(fetch_days(start, end))
        start = end + dt.timedelta(days=1)
    FILE.parent.mkdir(exist_ok=True)
    FILE.write_text(json.dumps(dict(sorted(days.items())), indent=0), encoding="utf-8")
    return days


missed = {}  # quarter-ends whose closing prices could not be fetched in this run, and why; each is tried once per run


def closes_on(day):
    """{code: official closing price} on the last trading day up to the given date. Fetched once and kept.

    Empty when the exchange cannot be read. Callers must then hold share reports, not skip the check.
    """
    saved = json.loads(CLOSES.read_text(encoding="utf-8")) if CLOSES.exists() else {}
    if day not in saved and day not in missed:
        missed[day] = "no closing prices found"
        for back in range(8):
            date = (dt.date.fromisoformat(day) - dt.timedelta(days=back)).isoformat()
            try:
                page = fetch_text(DAY.format(date), timeout=60)
            except Exception as exc:
                missed[day] = str(exc)
                break
            found = {}
            for m in re.finditer(r"displayCompany\.php\?name=([^\"']+)[\"'][^>]*>\s*[^<]*</a>\s*</td>((?:\s*<td[^>]*>[^<]*</td>){6})", page):
                last, _high, _low, _open, close, before = [float(x.replace(",", "") or 0) for x in re.findall(r"<td[^>]*>\s*([\d,.]*)\s*</td>", m[2])]
                if close or last or before:
                    found[m[1].replace("&amp;", "&").strip()] = close or last or before
            if len(found) > 200:
                saved[day] = found
                CLOSES.write_text(json.dumps(saved, indent=0, sort_keys=True), encoding="utf-8")
                del missed[day]
                break
    return saved.get(day, {})


def month_ends(days, year):
    """[(month number, last date, close)] for a year; the current month is its latest close so far."""
    out = {}
    for day, close in sorted(days.items()):
        if day.startswith(str(year)):
            out[int(day[5:7])] = (day, close)
    return [(m, *out[m]) for m in sorted(out)]


if __name__ == "__main__":
    all_days = refresh()
    print(len(all_days), "trading days, latest", max(all_days))
    for month, day, close in month_ends(all_days, max(all_days)[:4]):
        print(month, day, close)
