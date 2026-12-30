"""What an investor in each fund has earned, with dividends counted as if they were put back into the fund.

A unit price falls by the dividend on the day one is paid, so a price alone understates what a fund has done.
Managers that publish a running figure with dividends (VIPB, EDGE, Ekush) are taken at their word after a check.
For the others every dividend is listed in data/dividends.json with its proof, and the price must fall that day.
A sharp fall that no known dividend explains stops the returns that cover it, until the reason is known.
"""
import bisect
import datetime as dt
import json

from .cache import ROOT
from .funds import MANAGER, NAMES

DIVIDENDS = ROOT / "data" / "dividends.json"
OWN_FIGURE = ("VIPB", "EDGE", "Ekush")
PERIODS = [("1m", 1), ("3m", 3), ("6m", 6), ("1y", 12), ("3y", 36), ("5y", 60)]


def clean(rows):
    """Leave out misprints: a price that jumps away and comes straight back."""
    days, out = sorted(rows), {}
    for i, day in enumerate(days):
        price = rows[day][0]
        if 0 < i < len(days) - 1:
            before, after = rows[days[i - 1]][0], rows[days[i + 1]][0]
            if abs(price / before - 1) > 0.05 and abs(price / after - 1) > 0.05 and abs(after / before - 1) < 0.03:
                continue
        out[day] = rows[day]
    return out


def place(days, prices, dividend, window=45):
    """The day the price fell for a dividend: the steepest fall in the weeks after the date it carries."""
    early = (dt.date.fromisoformat(dividend["on"]) - dt.timedelta(days=0 if dividend.get("exact") else 7)).isoformat()
    first = bisect.bisect_left(days, early)
    last = (dt.date.fromisoformat(dividend["on"]) + dt.timedelta(days=window)).isoformat()
    steps = [i for i in range(max(first, 1), len(days)) if days[i] <= last]
    if dividend.get("exact"):
        return next((i for i in steps if days[i] == dividend["on"]), None)
    return min(steps, key=lambda i: abs(prices[i - 1] - prices[i] - dividend["amount"]) - 1e-6 * i, default=None)


def growth(rows, dividends):
    """({day: value of 100 invested at the start}, [(day, amount)] placed, [dividends that no fall in price confirms])."""
    days, prices = list(rows), [r[0] for r in rows.values()]
    paid, lost = {}, []
    for d in dividends:
        if d["amount"] <= 0:
            continue
        i = place(days, prices, d)
        # after a break of weeks without a price (accounts being closed) the market's own move can hide the fall
        pause = i is not None and (dt.date.fromisoformat(days[i]) - dt.date.fromisoformat(days[i - 1])).days >= 20
        fell = i is not None and (pause or prices[i - 1] - prices[i] > d["amount"] * 0.4 - 0.05 * prices[i - 1])
        if fell:
            paid[i] = paid.get(i, 0) + d["amount"]
        elif d["on"] >= days[0]:
            lost.append(d)
    out, value = {days[0]: 100.0}, 100.0
    for i in range(1, len(days)):
        value *= (prices[i] + paid.get(i, 0)) / prices[i - 1]
        out[days[i]] = value
    return out, [(days[i], a) for i, a in sorted(paid.items())], lost


def own_figure(rows):
    """The manager's running figure as {day: value}, without its one-day slips (a jump in the implied dividend that is undone at once)."""
    days = [d for d in rows if rows[d][1]]
    implied = {b: rows[b][1] / rows[a][1] * rows[a][0] - rows[b][0] for a, b in zip(days, days[1:])}
    keep = {}
    for i, day in enumerate(days):
        here, after = implied.get(day, 0), implied.get(days[i + 1], 0) if i + 1 < len(days) else 0
        if abs(here) > 0.1 and abs(here + after) < 0.06:
            continue
        keep[day] = rows[day][1]
    return keep, [(d, round(v, 2)) for d, v in implied.items() if d in keep and v > 0.07]


def unexplained(rows, paid, index):
    """Days when the price fell far more than the market with no dividend to explain it: [(day, fall in taka)]."""
    days, market = list(rows), sorted(index)
    if len(days) < 30 or not market:
        return []
    at = lambda day: index[market[max(bisect.bisect_right(market, day) - 1, 0)]]
    known = {d for d, _ in paid}
    moves = [(b, rows[b][0] / rows[a][0] - 1, at(b) / at(a) - 1, rows[a][0]) for a, b in zip(days, days[1:]) if a >= market[0]]
    usual = [(x, y) for d, x, y, _ in moves if d not in known and abs(x) < 0.12]
    spread = sum(y * y for _, y in usual) or 1
    beta = max(0.0, min(1.5, sum(x * y for x, y in usual) / spread))
    left = sorted(abs(x - beta * y) for x, y in usual)
    limit = max(0.022, 5 * left[int(len(left) * 0.7)]) if left else 0.03
    return [(d, round((x - beta * y) * -before, 2)) for d, x, y, before in moves if d not in known and x - beta * y < -limit and x < -0.012]


def stated(fund, rows, day):
    """A dividend that the manager's own second figure implies since the price before `day`, or None.

    Shanta and CWT give all dividends so far; LankaBangla gives growth with dividends, which needs some days to settle.
    """
    before = [d for d in rows if d < day]
    if not before:
        return None
    sums = [d for d in rows if len(rows[d]) > 2 and rows[d][2] is not None]
    old, new = [d for d in sums if d < day], [d for d in sums if d >= day]
    if old and new:
        return round(rows[new[-1]][2] - rows[old[-1]][2], 3)
    if MANAGER[fund] == "LankaBangla":
        a, after = before[-1], [d for d in rows if d >= day and rows[d][1]]
        if rows[a][1] and len(after) >= 5:
            found = [rows[d][1] / rows[a][1] * rows[a][0] / rows[d][0] - 1 for d in after[-3:]]
            if max(found) - min(found) < 0.003:
                return round(found[-1] * rows[day][0] * 20) / 20
    return None


def settle(saved, index, find):
    """Look for the reason behind each unexplained fall. A dividend is recorded only when the fall in price and the manager agree.

    `find(fund, day, fall, used)` searches the manager's dividend notices. Returns lines for the log.
    """
    book, log = json.loads(DIVIDENDS.read_text(encoding="utf-8")), []
    for fund in NAMES:
        rows, listed = clean(saved.get(fund, {})), book["funds"].setdefault(fund, {"dividends": []})
        if len(rows) < 2 or MANAGER[fund] in OWN_FIGURE:
            continue
        _series, paid, _lost = follow(fund, rows, listed)
        for day, fall in unexplained(rows, paid, index):
            if day <= book["checked"]:
                continue
            amount, proof = stated(fund, rows, day), "the manager's own running figure"
            if not amount or abs(amount - fall) > 0.1 + 0.25 * fall:
                amount, proof = find(fund, day, fall, {d["proof"] for d in listed["dividends"]}) or (None, None)
            if amount:
                listed["dividends"].append({"on": day, "amount": amount, "exact": True, "proof": proof})
                log.append(f"{fund}: dividend of {amount} a unit on {day}, confirmed by {proof}")
    if log:
        DIVIDENDS.write_text(json.dumps(book, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    return log


def back(day, months):
    y, m = divmod(day.year * 12 + day.month - 1 - months, 12)
    for d in range(day.day, 27, -1):
        try:
            return dt.date(y, m + 1, d)
        except ValueError:
            continue
    return dt.date(y, m + 1, min(day.day, 28))


def value_on(series, days, day, slack=12):
    """The value on a day, or on the last day before it that has one (at most `slack` days earlier)."""
    i = bisect.bisect_right(days, day.isoformat()) - 1
    return (days[i], series[days[i]]) if i >= 0 and (day - dt.date.fromisoformat(days[i])).days <= slack else None


def join(rows, dividends, start):
    """Follow the manager's own figure up to `start`, and the listed dividends from there (for a manager whose daily figures wobble)."""
    days = list(rows)
    at = max((d for d in days if d <= start and rows[d][1]), default=days[0])
    ours, paid, lost = growth({d: rows[d] for d in days if d >= at}, [x for x in dividends if x["on"] >= at])
    before = {d: rows[d][1] for d in days if d < at and rows[d][1]}
    scale = (rows[at][1] or 100) / 100
    return {**before, **{d: v * scale for d, v in ours.items()}}, paid, lost


def follow(fund, rows, listed):
    """({day: value with dividends}, [(day, dividend)], [dividends without a fall in price]) for one fund."""
    if MANAGER[fund] in OWN_FIGURE:
        series, paid = own_figure(rows)
        return series, paid, []
    if listed.get("join"):
        return join(rows, listed["dividends"], listed["join"])
    return growth(rows, listed["dividends"])


def measure(series, index, end):
    """{period: [return %, return % of the DSEX, first day]} up to `end`."""
    days, market, out = sorted(series), sorted(index), {}
    last = dt.date.fromisoformat(end)
    starts = [(name, back(last, months)) for name, months in PERIODS] + [("ytd", dt.date(last.year - 1, 12, 31))]
    # before 2025 the index is known once a week, so both sides of a comparison start on a day it is known
    matched = [d for d in days if value_on(index, market, dt.date.fromisoformat(d), 3)]
    for name, start in starts:
        first = value_on(series, matched, start) or value_on(series, days, start)
        if first:
            out[name] = [first, start]
    if days and (last - dt.date.fromisoformat(days[0])).days > 200:
        out["all"] = [(days[0], series[days[0]]), dt.date.fromisoformat(days[0])]
    close = value_on(index, market, last)
    result = {}
    for name, ((day, value), start) in out.items():
        then = value_on(index, market, dt.date.fromisoformat(day), 7)
        result[name] = [round((series[end] / value - 1) * 100, 2), round((close[1] / then[1] - 1) * 100, 2) if then and close else None, day]
    return result


def thin(series, end):
    """Every price of the last three months, one a week for three years, then one every two weeks. Always the last one."""
    out, last = [], dt.date.fromisoformat(end)
    kept = None
    for day in sorted(series):
        date = dt.date.fromisoformat(day)
        age = (last - date).days
        gap = 0 if age <= 92 else 6 if age <= 1100 else 13
        if kept is None or (date - kept).days > gap or day == end:
            out.append(day)
            kept = date
    return out


def build(saved, index, today):
    """What the site shows for every fund: {fund: {"status", "price", "returns", "dividends", "line", ...}}.

    status: "full" (price and returns), "price" (returns are held back or not possible yet), "none" (no price published).
    """
    book = json.loads(DIVIDENDS.read_text(encoding="utf-8"))
    out, log = {}, []
    for fund in NAMES:
        rows, listed = clean(saved.get(fund, {})), book["funds"].get(fund, {"dividends": []})
        if not rows:
            out[fund] = {"status": "none", "note": listed.get("note")}
            continue
        end = max(rows)
        entry = out[fund] = {"status": "price", "price": [end, rows[end][0]], "note": listed.get("note"), "first": min(rows)}
        earlier = [d for d in rows if d < end]
        if earlier:
            entry["before"] = [earlier[-1], rows[earlier[-1]][0]]
        if len(rows) < 2:
            continue
        series, paid, lost = follow(fund, rows, listed)
        end = max(series)
        if (today - dt.date.fromisoformat(end)).days > 21:
            entry["note"] = "The manager has not published a new price for some weeks."
            log.append(f"{fund}: no unit price since {end}")
        odd = [] if MANAGER[fund] in OWN_FIGURE else [(d, fall) for d, fall in unexplained(rows, paid, index) if d > book["checked"]]
        found = measure(series, index, end)
        if lost or odd:  # leave out every period that covers the doubtful day
            doubt = max([d for d, _ in odd] + [x["on"] for x in lost])
            found = {k: v for k, v in found.items() if v[2] >= doubt}
            entry["held"] = doubt
            log.append(f"{fund}: returns that start before {doubt} are held back, because the price fell by {', '.join(f'{f:.2f} on {d}' for d, f in odd) or 'less than a listed dividend'} and no dividend explains it")
        entry["returns"] = found
        entry["dividends"] = [[d, a] for d, a in paid][::-1]
        if found:
            entry["status"] = "full"
            shown = thin(series, end)
            entry["line"] = [shown[0], [(dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days for a, b in zip(shown, shown[1:])], [round(series[d] / series[shown[0]] * 100, 1) for d in shown]]
    return out, log
