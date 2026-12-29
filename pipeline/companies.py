"""Company code, name and sector for every share listed on the Dhaka Stock Exchange.

Refreshed from DSE's own sector pages, so a newly listed share is recognised without edits.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape

from . import live
from .cache import ROOT
from .http import fetch_exchange

FILE = ROOT / "data" / "companies.json"


def refresh():
    index = fetch_exchange("by_industrylisting.php")
    sectors = dict(re.findall(r"companylistbyindustry\.php\?industryno=(\d+)'[^>]*>([^<]+)</a>", index))

    def one(item):
        number, sector = item
        page = fetch_exchange(f"companylistbyindustry.php?industryno={number}")
        rows = re.findall(r"displayCompany\.php\?name=([^\"']+)[\"'][^>]*>\s*([^<]*?)\s*</a>\s*(?:<span>)?\s*\(?([^<()]*)", page)
        return sector.strip(), rows, page

    out = {}
    with ThreadPoolExecutor(4) as pool:
        for sector, rows, _page in pool.map(one, sectors.items()):
            for code, _label, name in rows:
                name = unescape(name).replace("\xa0", " ").strip(" )\r\n\t")
                if len(name) > 3 and not re.match(r"^[\d.,\s\-]+$", name):
                    out[unescape(code).strip()] = {"name": name, "sector": unescape(sector)}
    # One of the exchange's servers sends an old list. So known shares keep their saved entry, and a new one must be trading now.
    saved = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}
    if saved and set(out) - set(saved):
        trading = live.read_prices(live.read_both()[1], True)
        out = {code: entry for code, entry in out.items() if code in trading}
    out = {**out, **saved}
    if len(out) > 200:
        FILE.write_text(json.dumps(out, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    return out


def load():
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else refresh()


if __name__ == "__main__":
    from collections import Counter
    found = refresh()
    print(len(found), "companies")
    print(Counter(v["sector"] for v in found.values()))
    for code in ("BRACBANK", "BSC", "SQURPHARMA", "MARICO", "LHB", "EHL", "ITC", "BATBC"):
        print(code, found.get(code))
