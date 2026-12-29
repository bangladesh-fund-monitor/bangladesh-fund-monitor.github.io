"""Company code, name and sector for every share listed on the Dhaka Stock Exchange.

Refreshed from DSE's own sector pages, so a newly listed share is recognised without edits.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape

from .cache import ROOT
from .http import fetch_text

FILE = ROOT / "data" / "companies.json"
BASE = "https://old.dsebd.org/"


def refresh():
    index = fetch_text(BASE + "by_industrylisting.php")
    sectors = dict(re.findall(r"companylistbyindustry\.php\?industryno=(\d+)'[^>]*>([^<]+)</a>", index))

    def one(item):
        number, sector = item
        page = fetch_text(f"{BASE}companylistbyindustry.php?industryno={number}")
        rows = re.findall(r"displayCompany\.php\?name=([^\"']+)[\"'][^>]*>\s*([^<]*?)\s*</a>\s*(?:<span>)?\s*\(?([^<()]*)", page)
        return sector.strip(), rows, page

    out = {}
    with ThreadPoolExecutor(4) as pool:
        for sector, rows, _page in pool.map(one, sectors.items()):
            for code, _label, name in rows:
                name = unescape(name).replace("\xa0", " ").strip(" )\r\n\t")
                if len(name) > 3 and not re.match(r"^[\d.,\s\-]+$", name):
                    out[unescape(code).strip()] = {"name": name, "sector": unescape(sector)}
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
