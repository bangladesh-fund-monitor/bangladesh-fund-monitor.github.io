"""Read the holdings table out of a statement.

Each row is accepted because its own arithmetic works: market value minus cost must equal
the gain or loss printed on the same line. Rows that fail are kept but marked unchecked.
"""
import itertools
import math
import re

from .names import GOVT, govt_name, match, tidy

NUMBER = re.compile(r"^[(\-–—]?[\s৳]*\d[\d,]*(?:\.\d*)?\s*\)?%?$|^\(?\.\d+\)?%?$")
DASH = re.compile(r"^[-–—_=.]+$")
SECTIONS = [
    ("skip", r"\b[gc]r?an\w?\s*tota|^total\b|total (investment|cash|net asset|capital)"),
    ("Cash", r"cash (at|in|with|on) |cash available|brokerage account|bank balances?\b"),
    ("Term Deposit", r"term deposit|\bFDR\b|fixed deposit"),
    ("Money", r"money market"),
    ("NonCapital", r"cash and cash equivalent|not related to capital"),
    ("Preference Share", r"^\W*([a-z]\W+)?preference share"),
    ("Mutual Fund", r"mutual funds?\s*(/|\(|cis|$|-|,)|open.?end|close.?end"),
    ("Corporate Bond", r"bond\s*/|debenture|corporate bond\s*$|islamic securit"),
    ("Other", r"other (non.?)?listed (securit|instrument)|other securit"),
    ("Equity", r"shares? of|pre.?ipo|investment in ipo|^\W*[a-z]?\W*ipo\b"),
]


def number(text, whole=False):
    """'(1,234.50)' -> -1234.5; '-' -> 0; text -> None. `whole`: amounts are in plain BDT, so 6.756,595 is 6,756,595."""
    t = text.strip().replace(" ", "").replace("৳", "")
    t = re.sub(r"^(\(?)[COoQD](?=\.\d)", r"\g<1>0", t)  # C.64 -> 0.64
    t = re.sub(r"^[.,'`]+(?=\d{1,3},\d)", "", t)  # a speck on a scan just before the number
    if DASH.match(t):
        return 0.0
    if "." in t and re.match(r"^[(\-–—]?\d{1,3}([.,]\d{3})+\)?$", t) and (whole or "," in t[t.index("."):]):
        t = t.replace(".", ",")
    if not NUMBER.match(t):
        return None
    negative = t.startswith(("(", "-", "–", "—")) or t.endswith(")")
    t = re.sub(r"[()%\-–—]", "", t)
    if re.match(r"^\d{1,3}(,\d{3})*,\d{2}$", t):  # a scan reading the decimal point as a comma
        t = t[:-3] + "." + t[-2:]
    try:
        value = float(t.replace(",", ""))
    except ValueError:
        return None
    return -value if negative else value


def straighten(words):
    """Remove any tilt left in a scan by finding the slope at which the words fall into the sharpest rows.

    Without this a page tilted by half a degree can pair a name with the figures of the next row.
    """
    if len(words) < 30:
        return words
    points = [((w["x0"] + w["x1"]) / 2, (w["y0"] + w["y1"]) / 2) for w in words]
    heights = sorted(w["y1"] - w["y0"] for w in words)
    size = max(heights[len(heights) // 2] / 4, 2)

    def sharpness(slope):
        rows = {}
        for x, y in points:
            at = (y - slope * x) / size
            low = math.floor(at)
            rows[low] = rows.get(low, 0) + 1 - (at - low)
            rows[low + 1] = rows.get(low + 1, 0) + at - low
        return sum(v * v for v in rows.values())

    best = max((k / 1000 for k in range(-40, 41)), key=lambda k: (round(sharpness(k), 3), -abs(k)))
    best = max((best + k / 5000 for k in range(-6, 7)), key=lambda k: (round(sharpness(k), 3), -abs(k)))
    if sharpness(best) < sharpness(0) * 1.02:
        return words
    out = []
    for w in words:
        shift = best * (w["x0"] + w["x1"]) / 2
        out.append(dict(w, y0=w["y0"] - shift, y1=w["y1"] - shift))
    return out


def lines(words):
    """Group words into rows by linking each word to its nearest neighbour on the right.

    Following neighbours, rather than one fixed height, keeps rows whole on warped scans.
    """
    words = sorted(words, key=lambda w: w["x0"])
    after, taken = {}, {}
    pairs = []
    for i, a in enumerate(words):
        for j in range(i + 1, len(words)):
            b = words[j]
            if b["x0"] < a["x1"] - 6:
                continue
            shared = min(a["y1"], b["y1"]) - max(a["y0"], b["y0"])
            small = max(min(a["y1"] - a["y0"], b["y1"] - b["y0"]), 1)
            if shared > 0.45 * small:
                pairs.append((max(b["x0"] - a["x1"], 0) * (1.6 - min(shared / small, 1)), i, j))
    for _, i, j in sorted(pairs):
        if i not in after and j not in taken:
            after[i], taken[j] = j, i
    rows = []
    for i in range(len(words)):
        if i in taken:
            continue
        chain, k = [words[i]], i
        while k in after:
            k = after[k]
            chain.append(words[k])
        rows.append({"y": sum(w["y0"] + w["y1"] for w in chain) / 2 / len(chain), "h": max(max(w["y1"] - w["y0"] for w in chain), 8),
                     "w": chain, "text": " ".join(w["t"] for w in chain)})
    return sorted(rows, key=lambda r: r["y"])


def split_row(row, whole=False):
    """Return (name text, numbers after the name, lowest reading confidence)."""
    parts = []
    for w in row["w"]:
        bits = w["t"].split()
        if len(bits) > 1 and all(number(b, whole) is not None for b in bits):
            parts += [(b, w) for b in bits]
        else:
            parts.append((w["t"], w))
    last = max((i for i, (t, _) in enumerate(parts) if re.search(r"[A-Za-z]{2}|\d[/\-]\d\d[/\-]\d|N/A", t) and number(t, whole) is None), default=-1)
    first = next((i for i, (t, _) in enumerate(parts) if re.search(r"[A-Za-z]{2}", t)), 0)
    name = " ".join(t for t, _ in parts[first: last + 1])
    after = parts[last + 1:]
    # a number is a percentage if it carries the sign itself or the sign was read as the next word
    tail = [(number(t, whole), "%" in t or (i + 1 < len(after) and after[i + 1][0].strip() == "%"), w) for i, (t, w) in enumerate(after)]
    tail = [x for x in tail if x[0] is not None]
    return name, tail, min((w["s"] for w in row["w"]), default=1.0)


def money(tail, tol, scale=1.0):
    """Find cost, market value and gain such that market - cost = gain. Returns indexes or None.

    Some reports also print a price per unit; a cost that equals units x price is the surest choice.
    """
    v = [x[0] for x in tail]
    best = None
    for i in range(len(v)):
        if v[i] <= 0 or tail[i][1]:
            continue
        for j in range(i + 1, min(i + 4, len(v))):
            if v[j] < 0 or tail[j][1]:
                continue
            for k in range(j + 1, min(j + 3, len(v))):
                if tail[k][1] and v[k] != 0:
                    continue
                slack = max(tol, 0)
                if abs(v[j] - v[i] - v[k]) <= slack or abs(abs(v[j] - v[i]) - abs(v[k])) <= slack:
                    exact = abs(v[j] - v[i] - v[k])
                    units = v[0] if i and v[0] > 0 else 0
                    each = v[i] * (1e6 if scale == 1 else 1) / units if units else 0
                    priced = any(x > 0 and n not in (0, i) and abs(each - x) < x * 0.01 for n, x in enumerate(v)) if each else False
                    rank = (priced, v[i], -(j - i), -(k - j), -exact)
                    if best is None or rank > best[0]:
                        best = (rank, i, j)
    return best and best[1:]


def repair(tail, scale):
    """Rebuild a row with one misread or missing figure from the others on it.

    The printed percentage says which rebuilt version is right. Returns options [(cost, value)], best first.
    """
    plain = [x[0] for x in tail if not x[1]]
    percent = next((x[0] for x in tail if x[1]), None)
    if percent is None or len(plain) < 3:
        return []
    options = []
    body = plain[1:] if plain[0] > 0 and plain[0] == int(plain[0]) else plain
    if len(body) >= 3:
        c, m, d = body[-3:] if len(body) == 3 else body[:3]
        options = [(m - d, m, d), (c, c + d, d), (c, m, m - c)]
    elif len(body) == 2:
        x, d = body
        options = [(x - d, x, d), (x, x + d, d)]
    unit = 0.006 if scale == 1 else 1
    good = []
    for c, m, d in options:
        if c > 0 and m >= 0:
            off = abs(d / c * 100 - percent)
            if off <= unit / c * 100 + 0.12:
                good.append((off, c, m))
    return [(c, m) for _, c, m in sorted(good)]


def scale_of(all_text, rows):
    """1 when amounts are already in million BDT, 1e-6 when they are in plain BDT."""
    if re.search(r"(?i)(bdt|tk\.?|taka|figures?|amount)?\s*\(?in (bdt )?(million|mn)", all_text):
        return 1.0
    big = [abs(x[0]) for r in rows for x in split_row(r)[1]]
    return 1e-6 if sum(b > 200_000 for b in big) > len(big) * 0.08 else 1.0


def classify(raw, section):
    """Return (name, class, sector, certainty)."""
    if (GOVT.search(raw) or re.search(r"(?i)CIBRR", raw)) and not re.search(r"(?i)subordinated|perpetual|beximco", raw):
        name = govt_name(raw)
        vague = name in ("Government Sukuk", "T-Bill", "Treasury bond") or not re.search(r"\d", raw)
        return name, "Govt Securities", None, 0.6 if vague else 1.0
    hit = match(raw)
    if hit:
        name, cls, sector, sure = hit
        if section in ("Corporate Bond", "Money") and cls == "Equity":
            return tidy(raw), "Corporate Bond", None, 0.8
        return hit
    name = tidy(raw)
    if re.search(r"(?i)bond|sukuk|debenture", raw) or section == "Corporate Bond":
        return name, "Corporate Bond", None, 0.9
    if re.search(r"(?i)\bpref", raw):
        return name, "Preference Share", None, 0.9
    if re.search(r"(?i)\bfund\b", raw) or section == "Mutual Fund":
        return name, "Mutual Fund", None, 0.9
    if section == "Money":
        return name, "Govt Securities", None, 0.7
    return name, "Equity", "Other", 0.5


def parse(item):
    rows = [dict(r, page=n) for n, page in enumerate(item["pages"]) for r in lines(straighten(page) if item["kind"] == "scan" else page)]
    text = "\n".join(r["text"] for r in rows)
    scale = scale_of(text, rows)
    whole = scale != 1
    tol = 2.5 if whole else 0.021
    if item["kind"] == "sheet":
        tol = 1.0
    section, holdings, notes, totals = None, [], [], []  # nothing counts until the first heading
    cash_total, loose, singles, cash_ok, owed = 0.0, [], [], None, 0.0

    def is_heading(r):
        name, tail, _ = split_row(r, whole)
        real = [x for x in tail if x[0]]
        return name if not real else None

    for n, row in enumerate(rows):
        name, tail, sure = split_row(row, whole)
        flat = re.sub(r"\s+", " ", row["text"]).strip()
        if re.search(r"(?i)\bas (at|on|of)\b.*20\d\d|^\W*(date|name of)\b|\bpage \d+ of", flat):
            continue
        values = [x for x in tail if x[0]]
        if re.search(r"(?i)\baccounts? receivable", flat):
            owed += max((x[0] for x in values if not x[1]), default=0.0)  # some managers count this in the fund's total
            continue
        subtotal = re.search(r"(?i)\bsu[bh6].{0,2}\s*tota", flat)
        kind = next((k for k, pat in SECTIONS if re.search("(?i)" + pat, flat)), None)
        if kind and kind != "skip" and not subtotal and len(tail) >= 4 and money(tail, tol, scale):
            kind = None  # a real holding whose name happens to contain a heading's words
        if kind and kind != "skip" and subtotal and not values:
            section = kind  # a heading that landed on the same line as an empty sub-total above it
            continue
        if kind and not subtotal and (len(values) == 0 or kind == "skip" or (kind in ("Cash", "NonCapital") and section != "Cash")):
            if kind == "skip":
                _verify(holdings, [abs(x[0]) * scale for x in values if not x[1]], grand=True)
                if re.search(r"(?i)total investment|total cash and", flat):
                    if section == "Cash":
                        cash_total, loose = cash_total + sum(loose), []
                    section = "AfterCash"
                if re.search(r"(?i)total cash and", flat) and values:
                    # deposits + money market + cash must equal this line; use it to settle a doubtful cash figure
                    other = sum(h["cost"] for h in holdings if h["section"] in ("Term Deposit", "Money")) / scale
                    printed = [abs(x[0]) for x in values if not x[1]]
                    slack = (0.012 + 0.003 * len(singles)) / (1 if scale == 1 else scale)
                    # the first figure is cost; a line counted twice shows up as exactly one entry too many
                    want = printed[0] - other if printed else -1
                    doubled = want >= -slack and any(one and abs(cash_total - want - one) <= slack for one in singles)
                    if printed and abs(want - cash_total) > slack and doubled:
                        cash_total = max(want, 0.0)
                    cash_ok = any(abs(w - cash_total) <= slack for w in [v - other for v in printed] + printed)
                pair = money(tail, tol, scale)
                if pair:
                    totals.append((flat, tail[pair[0]][0] * scale, tail[pair[1]][0] * scale))
                continue
            if not (kind == "Corporate Bond" and match(flat) and values):
                section = kind
                if not values:
                    continue
        if subtotal or re.match(r"(?i)^\W*total", flat):
            printed = [abs(x[0]) for x in values if not x[1]]
            if section == "Cash":
                cash_total += max(printed) if printed else sum(loose)
                loose = []
                section = "AfterCash"
            elif subtotal and printed:
                _choose(holdings, section, [v * scale for v in printed])
            if section == "Term Deposit" and subtotal and printed:
                _settle(holdings, printed, scale)
            if section not in ("Cash", "AfterCash"):
                _verify(holdings, [v * scale for v in printed], grand=False)
            continue
        if section is None:
            if re.search(r"(?i)investments? in capital market|listed", flat):
                section = "Equity"
            continue
        if section == "Cash":
            amounts = [x[0] for x in tail if not x[1] and x[0] and x[0] >= 0]
            amounts = [a for a in amounts if a * scale < 5000]  # leaves out account numbers
            if amounts and not (len(loose) > 1 and not re.search(r"[A-Za-z]{2}", flat) and abs(max(amounts) - sum(loose)) <= 0.006 * len(loose) / (1 if scale == 1 else scale)):
                singles.append(max(amounts))
                loose.append(max(amounts))  # unless it is the sub-total itself, printed a little above its label
            continue
        if section in ("NonCapital", "AfterCash") or len(values) == 0:
            continue
        if section == "Term Deposit":
            amounts = [x[0] for x in tail if not x[1] and x[0] and 0.3 <= x[0] * scale < 5000]
            if amounts:
                near = _neighbours(rows, n, is_heading)
                paid, due = _paid_and_due(amounts)
                holdings.append(dict(raw=_deposit(name + " " + " ".join(near[0])), section=section, units=None, cost=paid * scale, mv=paid * scale, due=due * scale, ok=True, sure=sure, name=None))
            continue
        pair = money(tail, tol, scale)
        ok, options = bool(pair), []
        if not pair:
            options = repair(tail, scale)
            plain = [i for i, x in enumerate(tail) if not x[1]]
            if len(plain) < 2 or not name and len(plain) < 3:
                continue
            if section == "Money":
                pair = (plain[-2], plain[-1])  # count, cost, value: these tables print no gain column
            else:
                pair = (plain[1], plain[2]) if len(plain) >= 3 else (plain[0], plain[1])
        if re.match(r"(?i)^\W*(market )?securities \W*(non-?)?listed|^\W*\(?(non-?\s*)?listed\)?\W*$", name):
            continue  # second line of "Grand Total of Capital / Market Securities (Listed)"
        i, j = pair
        before = [x[0] for x in tail[:i] if x[0] and not x[1]]
        if not re.search(r"[A-Za-z]{2}", name) and len(before) > 1 and before[0] < 200 and before[0] == int(before[0]):
            before = before[1:]  # the serial number of a row whose name sits on another line
        units = before[0] if before else None
        if units and units != int(units) and units < 1000 and re.search(r"(?<![\d.,])%d\.\d{3}(?![\d.])" % int(units), row["text"]) and section != "Mutual Fund":
            units = round(units * 1000)  # a scan reading 32,327 as 32.327
        counted = re.search(r"\s(\d{1,6})\s+\S{1,2}-[A-Z][a-z]{2}-\d\d\W*$", name)
        if units is None and counted:
            units = float(counted[1])  # the number of instruments, printed before the maturity date
        near = _neighbours(rows, n, is_heading)
        cost, value = tail[i][0], tail[j][0]
        if options:
            (cost, value), ok = options[0], True
        holdings.append(dict(raw=name, near=near, section=section, units=units, cost=cost * scale, mv=value * scale, ok=ok, sure=sure, name=None,
                             options=[(c * scale, m * scale) for c, m in options]))
    counts = [h["units"] for h in holdings if h["units"] and h["section"] != "Money"]
    if counts and sum(u < 50 and round(u, 2) == round(u, 6) for u in counts) >= 0.9 * len(counts) and any(u != int(u) for u in counts):
        for h in holdings:  # units printed in millions to two decimals; 0.00 means "too small to show"
            if h["section"] != "Money":
                h["units"] = round(h["units"] * 1e6) or None if h["units"] else None
    out = []
    for h in holdings:
        if h["section"] == "Term Deposit":
            out.append(dict(h, name=h["raw"], cls="Term Deposit", sector=None, sure_name=1.0))
            continue
        options = [h["raw"]] + ([" ".join(filter(None, [a, h["raw"], b])) for a, b in h["near"]] if h.get("near") else [])
        picks = [(classify(o, h["section"]), o) for o in options if re.search(r"[A-Za-z]{2}", o)]
        if not picks and h["section"] == "Money":
            out.append(dict(h, name="Money market instrument (not named in the report)", cls="Govt Securities", sector=None, sure_name=0.9))
            continue
        if not picks:
            notes.append(f"row without a name: cost {h['cost']:.2f}")
            continue
        (name, cls, sector, sure_name), raw = max(picks, key=lambda p: (p[0][3], -options.index(p[1])))
        out.append(dict(h, raw=raw, name=name, cls=cls, sector=sector, sure_name=sure_name))
    cash_total += sum(loose)
    for h in out:
        h["ok"] = h["ok"] or h.get("proven", False)
    unproven = sum(h["cost"] for h in out if not h.get("proven"))
    total = _whole_fund(out, (cash_total + owed) * scale, _closing(rows, whole, scale))
    stated = re.search(r"(?i)\b(?:as at|as on|as of|at|on|ended)\b[^\n]{0,24}?(mar|jun|sep|dec)[a-z]*[\s,.\-]*(?:30|31)?(?:st|th)?[\s,.\-]*(20\d\d)", "\n".join(r["text"] for r in rows[:14]))
    stated = f"{stated[2]}-{({'mar': '03-31', 'jun': '06-30', 'sep': '09-30', 'dec': '12-31'})[stated[1].lower()]}" if stated else None
    return {"stated": stated, "rows": out, "cash": cash_total * scale, "owed": owed * scale, "total": total, "scale": scale, "totals": totals, "unproven": unproven, "cash_ok": cash_ok, "notes": notes, "kind": item["kind"]}


def _paid_and_due(amounts):
    """(amount deposited, value with interest) of a deposit row; the same twice when only one is printed.

    Some reports go on with a gain column, so the pair is found by its size: the two are never far apart.
    """
    for a, b in reversed(list(zip(amounts, amounts[1:]))):
        if b and 0.7 < a / b < 1.4:
            return min(a, b), max(a, b)
    return amounts[-1], amounts[-1]


def _closing(rows, whole, scale):
    """The figures on the line that totals the whole fund: "Total Investment" or "Total Asset"."""
    out = []
    for r in rows:
        if re.search(r"(?i)\btotal\s*(invest?m|assets?\b)", r["text"]) and not re.search(r"(?i)% of|net asset|related|capital market", r["text"]):
            # word by word, because a signature beside the total can be read as text after the figures
            found = [number(w, whole) for cell in r["w"] for w in cell["t"].split() if "%" not in w]
            out += [abs(v) * scale for v in found if v]
    return out


def _whole_fund(rows, rest, printed):
    """Compare everything read with the report's own total for the whole fund. Returns what agreed:

    "value" (market value), "cost" (the report totals only cost), "differs", or "unread" when no such total could be read.

    Managers count fixed deposits either at the amount deposited or with the interest earned. The report's own
    total says which, and the deposits are valued the same way here. Without such a total they stay at the amount deposited.
    """
    slack = 0.02 + 0.003 * len(rows)
    gap = lambda amount: min((abs(amount - p) for p in printed), default=math.inf)
    deposits = [h for h in rows if h["section"] == "Term Deposit"]
    value, cost = (sum(h[k] for h in rows) + rest for k in ("mv", "cost"))
    interest = sum(h["due"] - h["cost"] for h in deposits)
    if interest > 0.005 and gap(value + interest) <= slack and gap(value + interest) < gap(value):
        for h in deposits:
            h["mv"] = h["due"]
        value += interest
    return "value" if gap(value) <= slack else "cost" if gap(cost) <= slack else "differs" if printed else "unread"


def _verify(holdings, printed, grand):
    """Mark rows as proven when they add up to a total the report prints below them.

    Checks the rows since the last sub-total, since the last grand total, and all rows so far.
    A dropped or misread row breaks the sum, so its whole block stays unproven.
    """
    groups = [[h for h in holdings if not h.get("sub")], [h for h in holdings if not h.get("grand")],
              [h for h in holdings if h["section"] not in ("Term Deposit", "Money")], holdings]
    for group in groups:
        slack = 0.012 + 0.006 * len(group)
        if not group:
            continue
        cost, value = (any(abs(v - p) <= slack for p in printed) if v else False for v in (sum(h["cost"] for h in group), sum(h["mv"] for h in group)))
        # both totals must fit; one is enough only when every row already balances by itself
        if (cost and value) or ((cost or value) and all(h["ok"] for h in group)):
            for h in group:
                h["proven"] = True
    for h in holdings:
        h["sub"] = True
        if grand:
            h["grand"] = True


def _choose(holdings, section, printed):
    """Where a row could be repaired in more than one way, keep the way that fits the printed sub-total."""
    block = [h for h in holdings if h["section"] == section]
    unsure = [h for h in block if len(h.get("options", [])) > 1][:5]
    if not unsure:
        return
    def gap():
        # one of the two printed sums may itself be misread, so a miss only counts up to a point
        return sum(min(0.5, min(abs(sum(h[k] for h in block) - v) for v in printed)) for k in ("cost", "mv"))
    best = None
    for combo in itertools.product(*[h["options"] for h in unsure]):
        for h, (c, m) in zip(unsure, combo):
            h["cost"], h["mv"] = c, m
        if best is None or gap() < best[0] - 1e-9:
            best = (gap(), combo)
    for h, (c, m) in zip(unsure, best[1]):
        h["cost"], h["mv"] = c, m


def _settle(holdings, printed, scale):
    """Correct rounding on several small deposits using the sub-total printed under them."""
    rows = [h for h in holdings if h["section"] == "Term Deposit"]
    got = sum(h["cost"] for h in rows)
    want = next((v * scale for v in printed if rows and abs(v * scale - got) <= 0.01 * len(rows) + 0.005), None)
    if want is not None and len({h["raw"] for h in rows}) == 1:
        rows[-1]["cost"] += want - got
        rows[-1]["mv"] = rows[-1]["cost"]
        got = sum(h["due"] for h in rows)
        rows[-1]["due"] += next((v * scale - got for v in printed if abs(v * scale - got) <= 0.01 * len(rows) + 0.005), 0.0)


def _deposit(text):
    text = re.sub(r"(?i)\b(january|february|march|april|may|june|july|august|september|october|november|december)\b", " ", text)
    if re.search(r"(?i)ceylon", text):
        return "Term deposit - Commercial Bank of Ceylon"
    bank = re.search(r"(?i)([A-Z][A-Za-z\-&.]*(?:\s+(?!Bank|Finance)[A-Z][A-Za-z\-&.]*){0,3}\s+(?:Islami\s+Bank|Bank|Finance)(?:\s+Bangladesh)?|\bMTB\b|Commercial Bank of Ceylon)", re.sub(r"(?i)\b\d{1,2}[-/ ][A-Z]{3}[-/ ]\d{2,4}|\d+", " ", text))
    return "Term deposit - " + (re.sub(r"\s+", " ", bank[1]).strip() if bank else "bank not named")


def _neighbours(rows, n, is_heading):
    """Text-only lines just above and below: names that wrap onto another line. Nearest first."""
    def text_at(k):
        if 0 <= k < len(rows) and rows[k]["page"] == rows[n]["page"]:
            away = abs(rows[k]["y"] - rows[n]["y"])
            name = is_heading(rows[k]) if away < rows[n]["h"] * 2.4 else None
            if name and not any(re.search("(?i)" + p, rows[k]["text"]) for _, p in SECTIONS) and not re.search(r"(?i)\bsu[bh6].{0,2}\s*tota|appreciation|cost value", rows[k]["text"]):
                return name, away
        return "", 1e9
    (above, up), (below, down) = text_at(n - 1), text_at(n + 1)
    if up > down * 1.6:
        above = ""  # belongs to the row before
    elif down > up * 1.6:
        below = ""  # belongs to the row after
    return [(above, below), (above, ""), ("", below)]
