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


def read_both(tries=8):
    """The two pages, only once they agree and are up to date.

    Several servers answer for the exchange, and since 29 December 2026 one of them has been stuck on 10 November 2025.
    """
    floor, seen = newest_known(), []
    for attempt in range(tries):
        if attempt:
            time.sleep(1.5)
        with ThreadPoolExecutor(2) as pool:
            prices_page, home_page = pool.map(fetch_exchange, (PRICES, HOME))
        home, stamp = read_home(home_page), re.search(r"Latest Share Price On (\w{3} \d{1,2}, \d{4})", prices_page)
        day = dt.datetime.strptime(stamp[1], "%b %d, %Y").date() if stamp else None
        if day == home["moment"].date() and home["moment"] >= floor:
            return home, prices_page
        seen.append(f"{home['moment']:%d %b %Y %H:%M} with prices of {day}")
    raise ValueError(f"the exchange sent only old or mismatched figures ({'; '.join(sorted(set(seen)))}); keeping the previous ones")


def refresh():
    home, prices_page = read_both()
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
