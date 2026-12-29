"""Latest share prices and the DSEX, minute by minute, from the Dhaka Stock Exchange.

Writes site/live.json. It never touches the fund reports, so it can run every few minutes.
"""
import datetime as dt
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor

from .cache import ROOT
from .http import fetch_text

OUT = ROOT / "site" / "live.json"
DATA = ROOT / "site" / "data.json"
PRICES = "https://old.dsebd.org/latest_share_price_scroll_l.php"
HOME = "https://old.dsebd.org/index.php"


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


def read_home(page):
    """Market status, index value and change, and today's path of the index."""
    status = re.search(r"Market Status:\s*(?:<[^>]+>\s*)*([A-Za-z ]+)", page)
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
    return {"open": bool(status and status[1].strip().lower().startswith("open")), "moment": moment,
            "value": round(_num(index[1]), 2), "change": round(_num(index[2]), 2), "minutes": thin}


def refresh():
    with ThreadPoolExecutor(2) as pool:
        prices_page, home_page = pool.map(fetch_text, (PRICES, HOME))
    home = read_home(home_page)
    prices = read_prices(prices_page, home["open"])
    if len(prices) < 200:
        raise ValueError(f"only {len(prices)} prices found; keeping the previous ones")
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
