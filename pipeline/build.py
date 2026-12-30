"""Update everything: find new reports, read them, check them, and write site/data.json.

Run:  python -m pipeline.build            (full update)
      python -m pipeline.build --offline  (rebuild pages from what is already saved)
      python -m pipeline.build --reread   (read every report again, after changing the reader)
"""
import datetime as dt
import json
import os
import re
import sys

from . import cache, companies, live, market, nav, returns
from .cache import ROOT
from .funds import MANAGER, NAMES, TYPE, TYPE_NOTE
from .logos import logo_for, manager_logo
from .names import codes
from .parse import parse
from .sources import find_reports

HOLDINGS = ROOT / "data" / "holdings.json"  # every accepted report, by quarter then fund
LOG = ROOT / "data" / "last_run.json"
OUT = ROOT / "site" / "data.json"
PRICES = ROOT / "site" / "nav.json"
FIRST = "2026-03-31"       # earliest quarter to collect
ENOUGH = 0.9               # show a new quarter once this share of funds has reported...
# "full" shows live prices and the daily index. "limited" leaves share prices out and keeps only month-end index values.
DSE_DATA = os.environ.get("DSE_DATA", "full")
TOTAL_NOTE = {
    "cost": "This report prints the fund’s grand total at purchase cost only, and the holdings match it. Their market values were checked against the report’s section totals and DSE closing prices.",
    "unread": "The grand total in this report could not be read, so the holdings were checked against its section totals only.",
}
PATIENCE = 75              # ...or this many days after the quarter ended
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def pretty(day, long=False):
    d = dt.date.fromisoformat(day)
    return f"{d.day} {d.strftime('%B') if long else MONTHS[d.month - 1]} {d.year}"


def combine(parsed):
    """Add up lots of the same security. Returns {name: [class, sector, units, cost, value]}."""
    out = {}
    for r in parsed["rows"]:
        item = out.setdefault(r["name"], [r["cls"], r["sector"], None, 0.0, 0.0])
        if r["units"]:
            item[2] = round((item[2] or 0) + r["units"], 4)
        item[3] = round(item[3] + r["cost"], 4)
        item[4] = round(item[4] + r["mv"], 4)
    return {k: v for k, v in out.items() if v[3] > 0.0005 or v[4] > 0.0005 or v[2]}


def problems_in(parsed, before=None):
    """Reasons not to trust a reading. An empty list means it can be published."""
    rows, why = parsed["rows"], []
    listed = [r for r in rows if r["cls"] != "Term Deposit"]
    if len(listed) < 4:
        return [f"only {len(listed)} holdings could be read"]
    cost = sum(r["cost"] for r in listed)
    odd = [r for r in listed if not r["ok"]]
    if sum(r["cost"] for r in odd) > 0.02 * cost or len(odd) > 0.25 * len(listed):
        why.append(f"{len(odd)} rows do not add up: " + ", ".join(r["name"][:30] for r in odd[:4]))
    if not 10 < cost < 50_000:
        why.append(f"total cost of {cost:,.1f} mn is not believable")
    if parsed["unproven"] > 0.03 * cost:
        why.append(f"{parsed['unproven']:,.1f} mn of {cost:,.0f} mn does not match the totals printed in the report")
    if parsed["total"] == "differs":
        why.append("the whole fund does not come to the grand total printed in the report")
    vague = [r for r in listed if r["sure_name"] < 0.6 and r["cost"] > 0.03 * cost]
    if vague:
        why.append("unknown names: " + ", ".join(r["name"][:40] for r in vague[:4]))
    if before:
        old = sum(v[3] for v in before["rows"].values())
        if old and not 0.4 < cost / old < 2.5:
            why.append(f"total cost moved from {old:,.0f} to {cost:,.0f} mn in one quarter")
    return why


def wrong_prices(rows, closes):
    """Holdings whose value per unit is not the official closing price: [(name, printed price, official price)]."""
    out = []
    for name, (cls, _sector, units, _cost, value) in rows.items():
        close = closes.get(codes().get(name, ""))
        if cls == "Equity" and units and close and (value or _cost):
            slack = 0.03 * units * close / 1e6 + 0.008  # rounding, and managers who use an average price
            if abs(value - units * close / 1e6) > slack:
                out.append((name, value * 1e6 / units, close))
    return out


def unpriced(fund, rows, closes):
    """Why a report must wait: it holds shares and there are no closing prices to check them against."""
    if closes or MANAGER.get(fund) == "ICL" or not any(cls == "Equity" for cls, *_ in rows.values()):
        return []
    return ["waiting for the exchange's closing prices, to check each share's value"]


def reorder(rows, closes):
    """Some reports print the right amounts against the wrong shares. Units x closing price shows which belongs where.

    Returns (corrected rows, name of a share whose amount is missing or None) only when every other amount
    finds exactly one home; otherwise None.
    """
    names = [n for n, v in rows.items() if v[0] == "Equity" and v[2]]
    want = {n: rows[n][2] * closes[codes()[n]] / 1e6 for n in names if closes.get(codes().get(n, ""))}
    if len(want) < len(names):
        return None
    pool, home, lost = {n: rows[n][3:5] for n in names}, {}, []
    for name in sorted(names, key=lambda n: -want[n]):
        fits = [k for k, (_cost, value) in pool.items() if abs(value - want[name]) <= 0.012 * want[name] + 0.006]
        if fits:
            home[name] = pool.pop(min(fits, key=lambda k: abs(pool[k][1] - want[name])))
        else:
            lost.append(name)
    if len(lost) > 1 or lost and next(iter(pool.values()))[1] > 0.02:
        return None
    if lost:  # the report leaves this one blank, so it stays blank: units are kept, no amount is made up
        home[lost[0]] = [0, 0]
    fixed = dict(rows)
    for name, (cost, value) in home.items():
        fixed[name] = [*rows[name][:3], cost, value]
    return fixed, lost[0] if lost else None


def sister(name, price, closes):
    """The listed company of the same group whose closing price is exactly the printed one, if there is one."""
    own = codes().get(name, "")
    same = [n for n, c in codes().items() if c != own and c[:4] == own[:4] and closes.get(c) and abs(price / closes[c] - 1) < 0.002]
    return same[0] if len(same) == 1 else None


def quarter_ends(today):
    """Quarter-ends from FIRST up to today."""
    out, year = [], int(FIRST[:4])
    while year <= today.year:
        out += [f"{year}-{e}" for e in ("03-31", "06-30", "09-30", "12-31") if FIRST <= f"{year}-{e}" < today.isoformat()]
        year += 1
    return out


def corrected(saved, today):
    """Once a day, look for reports of the last two quarters that a manager has replaced at the same address. Returns their addresses."""
    try:
        if json.loads(LOG.read_text(encoding="utf-8")).get("compared") == today.isoformat():
            return set()
    except (OSError, ValueError):
        pass
    entries = [e for q in sorted(saved)[-2:] for e in saved[q].values() if e["ok"]]
    marks = cache.replaced({e["url"]: e.get("mark") for e in entries})
    changed = {e["url"] for e in entries if e.get("mark") and marks.get(e["url"], e["mark"]) != e["mark"]}
    for e in entries:  # a changed file keeps its old mark until it is accepted, so it is tried again every day until then
        if e["url"] not in changed:
            e["mark"] = marks.get(e["url"], e.get("mark"))
    return changed


def collect(today):
    """Fetch and read whatever is new. Returns (holdings, log lines)."""
    saved = json.loads(HOLDINGS.read_text(encoding="utf-8")) if HOLDINGS.exists() else {}
    reports, log = find_reports()
    changed, wanted = corrected(saved, today), []
    for quarter in quarter_ends(today):
        have = saved.setdefault(quarter, {})
        for fund in NAMES:
            urls = sorted(reports.get(fund, {}).get(quarter, []), key=lambda u: ".xls" not in u.lower())
            known = have.get(fund)
            if known and known["ok"] and "--reread" not in sys.argv:
                # only what is new since it was accepted: a corrected file, at the same address or beside the first one
                fresh = [u for u in urls if u in changed or u not in known.get("seen", urls)]
                known["seen"] = sorted({*known.get("seen", []), *urls})
                wanted += [(quarter, fund, u) for u in fresh]
                continue
            wanted += [(quarter, fund, u) for u in urls]
    errors = cache.warm([u for _, _, u in wanted])
    for quarter, fund, url in wanted:
        have = saved[quarter]
        if have.get(fund, {}).get("ok") and have[fund]["url"] != url and "--reread" not in sys.argv and any(u == have[fund]["url"] for q, f, u in wanted if (q, f) == (quarter, fund)):
            continue  # an earlier copy of the same report was already accepted
        if url in errors:
            log.append(f"{fund} {quarter}: {errors[url]}")
            have.setdefault(fund, {"ok": False, "url": url, "why": [errors[url]]})
            continue
        parsed = parse(cache.load(url))
        if parsed["stated"] and parsed["stated"] != quarter:
            log.append(f"{fund} {quarter}: skipped a file that says it is for {parsed['stated']}")
            continue
        earlier = [q for q in sorted(saved) if q < quarter and saved[q].get(fund, {}).get("ok")]
        before = saved[earlier[-1]][fund] if earlier else None

        def doubts(p):
            found = problems_in(p, before)
            odd = [] if MANAGER[fund] == "ICL" else wrong_prices(combine(p), market.closes_on(quarter))
            return found, len(odd)

        why, odd = doubts(parsed)
        if why or odd > 1:  # look again, more closely, and keep whichever reading holds up better
            try:
                second = parse(cache.load(url, closer=True))
                why2, odd2 = doubts(second)
                if (len(why2), odd2) < (len(why), odd):
                    parsed, why = second, why2
            except Exception as exc:
                log.append(f"{fund} {quarter}: second reading failed: {exc}")
        why = why or unpriced(fund, combine(parsed), market.closes_on(quarter))
        if why and have.get(fund, {}).get("ok"):
            log.append(f"{fund} {quarter}: a newer file did not pass the checks, so the accepted one stays - " + "; ".join(why))
            continue
        have[fund] = {"ok": not why, "url": url, "kind": parsed["kind"], "cash": round(parsed["cash"], 4), "owed": round(parsed["owed"], 4), "rows": combine(parsed),
                      "total": parsed["total"], "mark": cache.mark(url), "seen": sorted(reports.get(fund, {}).get(quarter, []))}
        if why:
            have[fund]["why"] = why
            log.append(f"{fund} {quarter}: held for checking - " + "; ".join(why))
    for quarter, have in saved.items():
        closes = market.closes_on(quarter)
        for fund, entry in have.items():
            if not entry["ok"] or MANAGER.get(fund) == "ICL":  # ICL rounds units to the nearest 10,000
                continue
            odd = wrong_prices(entry["rows"], closes)
            if not odd or entry.get("reordered"):
                continue
            text = "; ".join(f"{n} works out at {p:,.1f} a share, DSE closed at {c:,.1f}" for n, p, c in odd[:4])
            fixed = reorder(entry["rows"], closes) if len(odd) > 1 else None
            twin = sister(odd[0][0], odd[0][1], closes) if len(odd) == 1 else None
            if fixed:
                entry.update(rows=fixed[0], reordered=True)
                entry["note"] = "The manager’s report prints share values against the wrong companies. They were matched to the right ones using units held and the DSE closing price." + (
                    f" No amount printed in the report fits its units of {fixed[1]}, and the report’s own total leaves it out, so it is shown here with units only." if fixed[1] else "")
                log.append(f"{fund} {quarter}: {entry['note']}")
            elif twin and twin not in entry["rows"]:
                row = entry["rows"].pop(odd[0][0])
                entry["rows"][twin] = [row[0], companies.load()[codes()[twin]]["sector"], *row[2:]]
                entry["note"] = f"The report names {odd[0][0]}, but the value per share is exactly the DSE closing price of {twin}, so it is shown as {twin}."
                log.append(f"{fund} {quarter}: {entry['note']}")
            elif len(odd) > 2 and len(odd) > 0.3 * len(entry["rows"]):
                entry.update(ok=False, why=["prices do not match the exchange: " + text])
                log.append(f"{fund} {quarter}: held for checking - {text}")
            else:
                log.append(f"{fund} {quarter}: printed as such by the manager - {text}")
    log += [f"closing prices for {quarter}: {reason}" for quarter, reason in market.missed.items()]
    HOLDINGS.parent.mkdir(exist_ok=True)
    HOLDINGS.write_text(json.dumps(saved, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    return saved, log


def choose_quarters(saved, today):
    """Quarters to show: this data year's, topped up from the year before to at least three."""
    ready = []
    for quarter in sorted(saved):
        done = sum(1 for f in NAMES if saved[quarter].get(f, {}).get("ok"))
        age = (today - dt.date.fromisoformat(quarter)).days
        if done >= ENOUGH * len(NAMES) or (age >= PATIENCE and done >= len(NAMES) / 2):
            ready.append(quarter)
    if not ready:
        return []
    this_year = [q for q in ready if q[:4] == ready[-1][:4]]
    return this_year if len(this_year) >= 3 else ready[-3:]


def dsex_block(days, quarters, today):
    """Month-end closes from the first quarter shown up to the end of the current quarter."""
    ends = {(int(d[:4]), int(d[5:7])): (d, c) for d, c in sorted(days.items())}
    year, month = int(quarters[0][:4]), int(quarters[0][5:7]) - 2
    stop = (today.year, (today.month - 1) // 3 * 3 + 3)
    across = quarters[0][:4] != str(today.year)
    months, bands, newest = [], [], max(days)
    while (year, month) <= stop:
        day, close = ends.get((year, month), (None, None))
        q = (month - 1) // 3 + 1
        end = f"{year}-{('03-31', '06-30', '09-30', '12-31')[q - 1]}"
        final = newest > f"{year}-{month:02d}-31"  # only once a later day is known, so a stalled index is never shown as a month-end
        until = int(day[8:]) if day and (year, month) < (today.year, today.month) else today.day
        months.append({"label": MONTHS[month - 1], "year": year, "close": close, "final": final,
                       "part": 1 if final else round(min(1.0, until / 31), 3), "quarter": pretty(end) if month % 3 == 0 and end in quarters else None})
        if month % 3 == 1:
            bands.append({"label": f"Q{q}" + (f" ’{year % 100:02d}" if across else "") + ("" if end in quarters else " (pending)"), "months": 3})
        year, month = (year, month + 1) if month < 12 else (year + 1, 1)
    at = [days[max(d for d in days if d <= q)] if newest >= q else None for q in quarters]  # None: the index has not been read that far
    start = f"{quarters[0][:4]}-{int(quarters[0][5:7]) - 2:02d}-01"
    limited = DSE_DATA != "full"
    keep = {m[0] for m in ends.values()} | {max(d for d in days if d <= q) for q in quarters} if limited else set(days)
    return {"months": months, "bands": bands, "atQuarter": at, "latest": pretty(max(days)), "monthly": limited, "days": [[d, c] for d, c in sorted(days.items()) if d >= start and d in keep]}


def write_site(saved, days, today):
    quarters = choose_quarters(saved, today)
    if not quarters:
        raise SystemExit("No complete quarter to show yet.")
    across = len({q[:4] for q in quarters}) > 1
    label = lambda q: f"Q{(int(q[5:7]) - 1) // 3 + 1}" + (f" ’{q[2:4]}" if across else "")
    securities, index, rows, funds, code_of = [], {}, [], [], codes()
    closes = market.closes_on(quarters[-1])
    for n, name in enumerate(NAMES):
        seen, cash, owed, source, status, remarks = {}, [], [], [], [], []
        last = None
        for i, quarter in enumerate(quarters):
            entry = saved.get(quarter, {}).get(name)
            good = entry and entry["ok"]
            status.append("read" if good else "check" if entry else "missing")
            source.append(entry["url"] if entry else None)
            remarks.append(" ".join(filter(None, (entry.get("note"), TOTAL_NOTE.get(entry.get("total")) if good else None))) or None if entry else None)
            if not good:  # carry the last good holdings forward (or the next ones back) instead of showing a false sale
                near = [q for q in sorted(saved) if saved[q].get(name, {}).get("ok")]
                before, after = [q for q in near if q < quarter], [q for q in near if q > quarter]
                entry = last or (saved[before[-1]][name] if before else saved[after[0]][name] if after else {"rows": {}, "cash": 0})
            last = entry
            cash.append(entry["cash"])
            owed.append(entry.get("owed", 0))
            for sec, (cls, sector, units, cost, value) in entry["rows"].items():
                k = seen.setdefault(sec, [cls, sector, [None] * len(quarters), [0] * len(quarters), [0] * len(quarters)])
                k[2][i] = None if units is None else (int(units) if units == int(units) else units)
                k[3][i], k[4][i] = cost, value
        funds.append({"name": name, "manager": MANAGER[name], "logo": manager_logo(MANAGER[name]), "type": TYPE[name], "typeNote": TYPE_NOTE.get(name), "cash": cash, "owed": owed, "source": source, "status": status, "notes": remarks})
        for sec, (cls, sector, units, cost, value) in seen.items():
            if sec not in index:
                index[sec] = len(securities)
                securities.append([sec, cls, sector, code_of.get(sec), logo_for(sec, cls, code_of.get(sec)), closes.get(code_of.get(sec, "")) if DSE_DATA == "full" else None])
            rows.append([n, index[sec], units, cost, value])
    data = {"updated": pretty(today.isoformat(), long=True), "live": DSE_DATA == "full",
            "quarters": [{"key": q, "label": label(q), "date": pretty(q)} for q in quarters],
            "funds": funds, "securities": securities, "rows": rows, "dsex": dsex_block(days, quarters, today)}
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    OUT.write_text(text, encoding="utf-8")
    return data


def write_prices(days, today):
    """Write site/nav.json: unit prices, returns and growth lines. Returns notes about anything held back."""
    funds, log = returns.build(nav.load(), days, today)
    shown = returns.thin(days, max(days))
    line = [shown[0], [(dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days for a, b in zip(shown, shown[1:])], [days[d] for d in shown]]
    PRICES.write_text(json.dumps({"funds": funds, "dsex": line if DSE_DATA == "full" else None}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return log


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    today = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=6)).date()  # Dhaka time
    offline, log = "--offline" in sys.argv, []
    if offline:
        saved, days = json.loads(HOLDINGS.read_text(encoding="utf-8")), json.loads(market.FILE.read_text(encoding="utf-8"))
    else:
        for step in (companies.refresh, market.refresh):
            try:
                step()
            except Exception as exc:  # the exchange being down must not stop the fund update
                log.append(f"{step.__module__}: {exc}")
        days = json.loads(market.FILE.read_text(encoding="utf-8"))
        saved, notes = collect(today)
        log += notes
        try:
            log += nav.refresh(today)
            log += returns.settle(nav.load(), days, nav.notice)
        except Exception as exc:  # unit prices must never stop the fund reports
            log.append(f"unit prices: {exc}")
    data = write_site(saved, days, today)
    log += write_prices(days, today)
    if DSE_DATA != "full":
        live.OUT.unlink(missing_ok=True)
    elif not offline:
        try:
            live.refresh()
        except Exception as exc:
            log.append(f"live prices: {exc}")
    shown = [q["key"] for q in data["quarters"]]
    summary = {"date": today.isoformat(), "quarters": shown, "read": {q: sum(1 for f in NAMES if saved[q].get(f, {}).get("ok")) for q in sorted(saved)}, "compared": today.isoformat(),
               "checked": (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=6)).isoformat(timespec="minutes"), "notes": log}
    if not offline:
        LOG.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
