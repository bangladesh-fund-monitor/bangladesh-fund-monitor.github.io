"""Latest share prices and the DSEX, minute by minute, from the Dhaka Stock Exchange.

Writes site/live.json. It never touches the fund reports, so it can run every few minutes.
"""
import datetime as dt
import json
import re
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html import unescape

from . import market
from .cache import ROOT
from .http import EXCHANGE, READER

OUT = ROOT / "site" / "live.json"
DATA = ROOT / "site" / "data.json"
PRICES = "latest_share_price_scroll_l.php"
HOME = "index.php"


def _num(text):
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return 0.0


def read_prices(page, is_open):
    """{code: [price now, yesterday's close]}"""
    out = {}
    for m in re.finditer(r"displayCompany\.php\?name=([^\"']+)[\"'][^>]*>\s*[^<]*</a>\s*</td>((?:\s*<td[^>]*>[^<]*</td>){6})", page):
        last, _high, _low, close, before, _change = [_num(x) for x in re.findall(r"<td[^>]*>\s*([^<]*?)\s*</td>", m[2])]
        price = (last if is_open else close) or last or before
        if price:
            out[m[1].replace("&amp;", "&").strip()] = [price, before or price]
    return out


def read_ticker(page):
    """{code: [price now, yesterday's close]} from the band of prices on the home page: every share traded so far today."""
    out = {}
    for m in re.finditer(r"displayCompany\.php\?name=([^\"']+)[\"'][^>]*>[^<&]*(?:&nbsp;|\s)+([\d,.]+)(?:&nbsp;|\s)*<img[^>]*>\s*<br\s*/?>\s*(-?[\d,.]+)(?:&nbsp;|\s)+-?[\d,.]+%", page):
        price = _num(m[2])
        if price:
            out[unescape(m[1]).strip()] = [price, round(price - _num(m[3]), 2)]
    return out


def dhaka():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=6)


def trading(moment, now=None):
    """Whether the exchange is open. Worked out from Dhaka time, because the clock behind the site's own label runs 6 hours late."""
    now = now or dhaka()
    return moment.date() == now.date() and dt.time(10, 0) <= now.time() < dt.time(14, 30)


INDEX = re.compile(r"DSE<font[^>]*>X</font>\s*Index</div>\s*<div[^>]*>\s*([\d,.]+)\s*</div>\s*<div[^>]*>\s*(-?[\d,.]+)\s*<")


def read_home(page, now=None):
    """Whether the market is open, index value and change, and today's path of the index."""
    updated = re.search(r"Last update on\s*(\w{3} \d{1,2}, \d{4}) at (\d{1,2}:\d{2}) ([AP]M)", page)
    index = INDEX.search(page)
    block = re.search(r"var index_value_dsbi\s*=(.*?);", page, re.S)
    path = re.findall(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d),([\d.]+)", block[1]) if block else []
    if not (updated and index):
        raise ValueError("the exchange's home page did not have the index where expected")
    moment = dt.datetime.strptime(f"{updated[1]} {updated[2]} {updated[3]}", "%b %d, %Y %I:%M %p")
    # the first reading of the day repeats yesterday's close; keep one point every three minutes after it
    minutes = [[t, round(float(v), 2)] for _, t, v in path if t >= "10:00"]
    thin = minutes[::3] + ([minutes[-1]] if minutes and (len(minutes) - 1) % 3 else [])
    return {"open": trading(moment, now), "moment": moment,
            "value": round(_num(index[1]), 2), "change": round(_num(index[2]), 2), "minutes": thin}


def newest_known(now=None):
    """The oldest page worth having: no older than what this site already shows and, during trading, from the last 25 minutes."""
    index = json.loads(market.FILE.read_text(encoding="utf-8")) if market.FILE.exists() else {}
    seen = [dt.datetime.fromisoformat(max(index))] if index else []
    try:
        seen.append(dt.datetime.fromisoformat(json.loads(OUT.read_text(encoding="utf-8"))["asOf"]))
    except (OSError, ValueError, KeyError):
        pass
    now = now or dhaka()
    if now.weekday() in (6, 0, 1, 2, 3) and dt.time(10, 0) <= now.time() < dt.time(14, 30):
        seen.append(now - dt.timedelta(minutes=25))  # one server stayed on 9:25 through the morning of 30 December 2026
    return max(seen, default=dt.datetime.min)


STAMP = re.compile(r"(?:Last update on|Latest Share Price On)\s*(\w{3} \d{1,2}, \d{4}) at (\d{1,2}:\d{2}) ([AP]M)")


def _fetch(path, floor, end, check=None, stop=None):
    """(time printed on the page, the page), or (time, None) when it is older than `floor`.

    The exchange sends pages slowly when it is busy, so an old one is dropped as soon as its date has arrived.
    With `check`, a function that raises when the prices so far belong to another day, the page may also be cut
    short: once the index has come, the chart at its end is waited for only 10 seconds more.
    """
    request = urllib.request.Request(EXCHANGE + path, headers=READER)
    data, moment, soon, cut = b"", None, time.monotonic() + 45, None
    with urllib.request.urlopen(request, timeout=12 if check else 20) as answer:
        while True:
            try:
                part = answer.read1(65536)
            except OSError:
                if not cut:
                    raise
                break
            data += part
            text = data.decode("utf-8", "replace")
            if not moment:
                stamp = STAMP.search(text)
                moment = stamp and dt.datetime.strptime(" ".join(stamp.groups()), "%b %d, %Y %I:%M %p")
                if moment and moment < floor:
                    return moment, None
                if check:
                    check(text)
            if check and moment and not cut and INDEX.search(text):
                cut = time.monotonic() + 10
            if not part or cut and time.monotonic() > cut:
                break
            if stop and stop.is_set():
                raise TimeoutError("no longer needed")
            if time.monotonic() > (end if moment else min(soon, end)):  # a page known to be current is worth waiting for
                raise TimeoutError("the exchange sent the page too slowly")
    if not moment or not cut and b"</html>" not in data.lower():
        raise ValueError("the exchange sent an incomplete page")
    return moment, data.decode("utf-8", "replace")


def _newest(path, floor, end, seen, check=None, stop=None):
    """Ask for a page until one is recent enough, a little less often each time. Returns (time, page), or None when time is up."""
    pause = 1.0
    while time.monotonic() < end and not (stop and stop.is_set()):
        try:
            moment, page = _fetch(path, floor, end, check, stop)
            seen.add(f"{path} of {moment:%d %b %Y %H:%M}")
            if page:
                return moment, page
        except Exception as exc:
            seen.add(f"{path}: {exc}")
        time.sleep(pause)
        pause = min(pause + 1, 6)
    return None


def _race(path, floor, end, seen, check):
    """Two readers ask for the same page, as different servers may answer them. The first good page wins."""
    stop = threading.Event()

    def reader(_n):
        found = None if stop.is_set() else _newest(path, floor, end, seen, check, stop)
        if found:
            stop.set()
        return found

    with ThreadPoolExecutor(2) as pool:
        return max(filter(None, pool.map(reader, range(2))), key=lambda found: found[0], default=None)


def read_both(limit=240):
    """The home page and the price page, only once they are of the same day and not older than what is already known.

    Several servers answer for the exchange and they do not agree: since 29 December 2026 one has been stuck on
    10 November 2025, and in the morning another still has yesterday's page. A good page is kept while the other
    one is asked for again. Gives up after `limit` seconds.
    """
    floor, end, got, seen = newest_known(), time.monotonic() + limit, {}, set()
    while time.monotonic() < end:
        missing = [path for path in (PRICES, HOME) if path not in got]
        with ThreadPoolExecutor(2) as pool:
            got.update({path: found for path, found in zip(missing, pool.map(lambda path: _newest(path, floor, end, seen), missing)) if found})
        if len(got) < 2:
            break
        days = {path: moment.date() for path, (moment, _page) in got.items()}
        if len(set(days.values())) == 1:
            return {**read_home(got[HOME][1]), "moment": min(moment for moment, _page in got.values())}, got[PRICES][1]
        floor = dt.datetime.combine(max(days.values()), dt.time())
        got = {path: found for path, found in got.items() if found[0] >= floor}
    raise ValueError(f"the exchange sent only old or mismatched figures ({'; '.join(sorted(seen)) or 'no answer'}); keeping the previous ones")


def read_quick(shown, limit=240):
    """Prices during trading, from the home page alone, on top of the full list read earlier today.

    The exchange is slow when it is busy, and its home page already carries the index and every share traded today.
    A share not traded yet keeps the price it has. Returns the same as a full reading: (home, prices, up/down/same).
    """
    seen, end = set(), time.monotonic() + limit

    def same_day(page, least=5):
        """Yesterday's closes, worked out from the page, must be the ones read this morning."""
        band = read_ticker(page)
        both = [code for code in shown["prices"] if code in band]
        if len(both) >= least and sum(abs(band[c][1] - shown["prices"][c][1]) > 0.011 for c in both) > 0.2 * len(both):
            raise ValueError("prices of another day")
        return band, both

    found = _race(HOME, newest_known(), end, seen, same_day)
    if not found:
        raise ValueError(f"no current home page from the exchange ({'; '.join(sorted(seen))}); keeping the previous prices")
    home, (traded, both) = read_home(found[1]), same_day(found[1])
    if len(both) < 10:
        raise ValueError("too few prices on the exchange's home page; keeping the previous ones")
    if len(home["minutes"]) < 2:  # the page was cut short before its chart: carry on the one already shown
        now = [f"{home['moment']:%H:%M}", home["value"]]
        home["minutes"] = [m for m in shown["dsex"]["minutes"] if m[0] < now[0]] + [now]
    up, down = sum(a > b for a, b in traded.values()), sum(a < b for a, b in traded.values())
    return home, {**shown["prices"], **traded}, [up, down, max(sum(shown["moves"]) - up - down, 0)]


def refresh():
    try:
        shown = json.loads(OUT.read_text(encoding="utf-8"))
        full_today = trading(dt.datetime.fromisoformat(shown["asOf"])) and shown["open"]
    except (OSError, ValueError, KeyError):
        shown, full_today = None, False
    if full_today:
        home, prices, moves = read_quick(shown)
    else:
        home, prices_page = read_both()
        if not home["minutes"] and home["moment"].time() < dt.time(10, 0) and shown:
            return shown, []  # today's page is up but trading has not begun: yesterday's close stays
        prices = read_prices(prices_page, home["open"])
        moves = [sum(a > b for a, b in prices.values()), sum(a < b for a, b in prices.values()), sum(a == b for a, b in prices.values())]
        if len(prices) < 200:
            raise ValueError(f"only {len(prices)} prices found; keeping the previous ones")
        if not home["open"] and home["moment"].time() >= dt.time(14, 30):
            market.keep_closes(home["moment"].date().isoformat(), {code: price for code, (price, _before) in prices.items()})
    held = {s[3] for s in json.loads(DATA.read_text(encoding="utf-8"))["securities"] if s[3]}
    before = home["value"] - home["change"]
    m = home["moment"]
    result = {
        "asOf": m.isoformat(timespec="minutes"), "label": f"{m.day} {m.strftime('%b %Y')}, {m.strftime('%I:%M %p').lstrip('0')}", "open": home["open"],
        "dsex": {"value": home["value"], "change": home["change"], "pct": round(home["change"] / before * 100, 2) if before else 0, "minutes": home["minutes"]},
        "moves": moves,
        "prices": {c: prices[c] for c in sorted(held) if c in prices},
    }
    OUT.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
    return result, sorted(held - set(prices))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    done, missing = refresh()
    print(done["label"], "open" if done["open"] else "closed", done["dsex"]["value"], done["dsex"]["change"], f"{done['dsex']['pct']}%", len(done["dsex"]["minutes"]), "points,",
          len(done["prices"]), "prices, no price for", missing, "| up/down/same", done["moves"])
