"""Latest share prices and the DSEX, minute by minute, from the Dhaka Stock Exchange.

Writes site/live.json. It never touches the fund reports, so it can run every few minutes.
"""
import datetime as dt
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from . import market
from .cache import ROOT
from .http import fetch_exchange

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


def trading(moment, now=None):
    """Whether the exchange is open. Worked out from Dhaka time, because the clock behind the site's own label runs 6 hours late."""
    now = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=6)
    return moment.date() == now.date() and dt.time(10, 0) <= now.time() < dt.time(14, 30)


def read_home(page, now=None):
    """Whether the market is open, index value and change, and today's path of the index."""
    updated = re.search(r"Last update on\s*(\w{3} \d{1,2}, \d{4}) at (\d{1,2}:\d{2}) ([AP]M)", page)
    index = re.search(r"DSE<font[^>]*>X</font>\s*Index</div>\s*<div[^>]*>\s*([\d,.]+)\s*</div>\s*<div[^>]*>\s*(-?[\d,.]+)", page)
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


def newest_known():
    """The latest moment this site already has figures for."""
    index = json.loads(market.FILE.read_text(encoding="utf-8")) if market.FILE.exists() else {}
    seen = [dt.datetime.fromisoformat(max(index))] if index else []
    try:
        seen.append(dt.datetime.fromisoformat(json.loads(OUT.read_text(encoding="utf-8"))["asOf"]))
    except (OSError, ValueError, KeyError):
        pass
    return max(seen, default=dt.datetime.min)


def _page(path):
    try:
        return fetch_exchange(path)
    except Exception:
        return None  # another try follows


def read_both(tries=12):
    """The newest home page and price page, only once they are of the same day and not older than what is already known.

    Several servers answer for the exchange and they do not agree: since 29 December 2026 one has been stuck on
    10 November 2025, and in the morning another still has yesterday's page. So the newest of each kind is kept
    while asking again, until two of them belong together.
    """
    floor, home, prices, seen = newest_known(), None, None, set()
    fits = lambda: home and prices and home["moment"].date() == prices[0].date() and min(home["moment"], prices[0]) >= floor
    for attempt in range(tries):
        if attempt:
            time.sleep(1.5)
        with ThreadPoolExecutor(2) as pool:
            prices_page, home_page = pool.map(_page, (PRICES, HOME))
        if home_page:
            new = read_home(home_page)
            seen.add(f"index of {new['moment']:%d %b %Y %H:%M}")
            home = max(home or new, new, key=lambda h: h["moment"])
        stamp = re.search(r"Latest Share Price On (\w{3} \d{1,2}, \d{4}) at (\d{1,2}:\d{2}) ([AP]M)", prices_page or "")
        if stamp:
            when = dt.datetime.strptime(" ".join(stamp.groups()), "%b %d, %Y %I:%M %p")
            seen.add(f"prices of {when:%d %b %Y %H:%M}")
            prices = max(prices or (when, prices_page), (when, prices_page), key=lambda p: p[0])
        if fits() and abs(home["moment"] - prices[0]) <= dt.timedelta(minutes=10):
            break
    if not fits():
        raise ValueError(f"the exchange sent only old or mismatched figures ({'; '.join(sorted(seen)) or 'no answer'}); keeping the previous ones")
    return {**home, "moment": min(home["moment"], prices[0])}, prices[1]


def refresh():
    home, prices_page = read_both()
    if not home["minutes"] and home["moment"].time() < dt.time(10, 0) and OUT.exists():
        return json.loads(OUT.read_text(encoding="utf-8")), []  # today's page is up but trading has not begun: yesterday's close stays
    prices = read_prices(prices_page, home["open"])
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
        "moves": [sum(a > b for a, b in prices.values()), sum(a < b for a, b in prices.values()), sum(a == b for a, b in prices.values())],
        "prices": {c: prices[c] for c in sorted(held) if c in prices},
    }
    OUT.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
    return result, sorted(held - set(prices))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    done, missing = refresh()
    print(done["label"], "open" if done["open"] else "closed", done["dsex"]["value"], done["dsex"]["change"], f"{done['dsex']['pct']}%", len(done["dsex"]["minutes"]), "points,",
          len(done["prices"]), "prices, no price for", missing, "| up/down/same", done["moves"])
