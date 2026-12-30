"""Unit prices (net asset value per unit) that each fund manager publishes, with whatever dividend record sits beside them.

collect() returns {fund: {date: [price, index with dividends or None, all dividends so far or None]}} and a list of problems.
The second and third are the manager's own running figures where it gives them; pipeline/returns.py works them out for the others.
"""
import datetime as dt
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html import unescape

from .cache import ROOT
from .funds import FUNDS
from .http import HEADERS, fetch_text

DAY = [(r"\d{4}-\d\d-\d\d", "%Y-%m-%d"), (r"\d{1,2} [A-Z][a-z]{2}, \d{4}", "%d %b, %Y"), (r"\d{1,2}-[A-Z][a-z]{2,8}-\d\d(?!\d)", "%d-%b-%y"),
       (r"\d{1,2}/\d{1,2}/\d{4}", "%d/%m/%Y"), (r"[A-Z][a-z]+ \d{1,2}, \d{4}", "%B %d, %Y")]


def day(text):
    """The first date in a piece of text, as 2026-12-29, or None."""
    for pattern, form in DAY:
        m = re.search(pattern, text)
        if m:
            found = re.sub(r"([A-Z][a-z]{2})[a-z]+-", r"\1-", m[0])  # 17-July-25 as well as 17-Jul-25
            try:
                return dt.datetime.strptime(found, form).date().isoformat()
            except ValueError:
                continue
    return None


def _rows(html):
    """Every table row as a list of plain cells."""
    clean = lambda cell: re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", cell))).strip()
    return [[clean(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)] for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)]


def _number(text):
    m = re.fullmatch(r"(?:BDT\s*)?(\d{1,3}(?:\.\d+)?)", text.strip())
    return float(m[1]) if m else None


def _table(html, price, total=None, date=0):
    """{date: [price, total]} from the rows of a page whose cell number `date` holds a date and `price` a price."""
    out = {}
    for cells in _rows(html):
        if len(cells) > max(price, total or 0) and day(cells[date]) and _number(cells[price]):
            out[day(cells[date])] = [_number(cells[price]), _number(cells[total]) if total else None]
    return out


def _embedded(url):
    return fetch_text(url, timeout=40).replace('\\"', '"')


VIPB = "https://backend.vipbamc.com/api/consumerApp/public/getNavHistory/"
VIPB_ID = {
    "VIPB Accelerated Income Unit Fund": "cmq73r2hr00027j97weflq222", "VIPB Balanced Fund": "cmq73r2hv00047j97r5qphunb", "VIPB Fixed Income Fund": "cmq73r2hx00057j97vpm690v5",
    "VIPB Growth Fund": "cmq73r2ht00037j97raxzz1vc", "VIPB NLI 1st Unit Fund": "cmq73r2hp00017j97chefgaq0", "VIPB SEBL 1st Unit Fund": "cmq73r2hj00007j9770k87vhz",
}


def vipb(fund, _page):
    out = {}
    for row in sorted(json.loads(fetch_text(VIPB + VIPB_ID[fund] + "?full=1", timeout=45))["data"], key=lambda r: r["date"]):
        out[row["date"][:10]] = [float(row["nav"]), float(row["returnComposite"]) if row.get("returnComposite") else None]
    return out


def edge(_fund, page):
    return _table(fetch_text(page, timeout=40), price=2, total=5)


def ekush(_fund, page):
    return {d: [float(n), float(c)] for d, n, c in re.findall(r'\{"date":"([\d-]{10})T[^"]*","investorReturn":[\d.-]+,"nav":([\d.]+),"compositeNav":([\d.]+)\}', _embedded(page))}


def shanta(_fund, page):
    """The page carries all of the manager's funds, one list after another. This fund's list ends at the price the page shows."""
    html, lists = _embedded(page), [{}]
    for text, price, dividends in re.findall(r'\{"Date":"([^"]+)","Nav":"([\d.]+)","Dividend":"([\d.]*)","performance"', html):
        date = day(text)
        if date and lists[-1] and date < min(max(lists[-1]), "9999") and max(lists[-1])[:4] > date[:4]:
            lists.append({})
        if date:
            lists[-1][date] = [float(price), None, float(dividends or 0)]
    shown = re.search(r'NAV</[^>]+>(?:\s|<[^>]+>)*([\d.]+)', html)
    return next((x for x in lists if x and shown and x[max(x)][0] == float(shown[1])), {})


LANKABANGLA = "https://lbamcl.com/api/include/classes/frontend/getnavcomp.php?action=compare"
LANKABANGLA_ID = {"LankaBangla 1st Balanced Unit Fund": 1, "LankaBangla Al-Arafah Shariah Unit Fund": 5, "LB Gratuity Opportunities Fund": 6, "LB Gratuity Wealth Builder Fund": 7}


def lankabangla(fund, _page):
    form = {"fund_name": LANKABANGLA_ID[fund], "from_date": "2016-01-01", "to_date": dt.date.today().isoformat()}
    request = urllib.request.Request(LANKABANGLA, data=urllib.parse.urlencode(form).encode(), headers=HEADERS)
    with urllib.request.urlopen(request, timeout=40) as answer:
        rows = json.loads(answer.read().decode("utf-8", "replace"))["data"]
    # each row: fund, date, launch date, price, first price, DSEX, first DSEX, growth with dividends (%), DSEX growth (%)
    return {r[1]: [float(r[3]), round(100 + float(r[7]), 4)] for r in rows if day(r[1]) and _number(r[3])}


CWT_NAME = {"CWT Emerging Bangladesh First Growth Fund": "Emerging Bangladesh First Growth Fund", "CWT Sadharan Bima Growth Fund": "Sadharan Bima Growth Fund", "CWT Community Bank Shariah Fund": "Community Bank Shariah Fund"}


def cwt(fund, page):
    """Two table styles: newer ones have 7 columns (published, valid, market price...), older ones 6 (valid from-to, published, price...)."""
    out = {}
    for cells in _rows(fetch_text(page, timeout=40)):
        if len(cells) == 6 and fund == "CWT Community Bank Shariah Fund":
            continue  # its page repeats the old table of another CWT fund
        if len(cells) in (6, 7) and day(cells[0]) and day(cells[1]) and _number(cells[2]):
            out.setdefault(day(cells[1] if " to " in cells[0] else cells[0]), [_number(cells[2]), None])
    # the home page states the return since launch at 10 taka: price plus all dividends, over 10
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", unescape(fetch_text("https://www.cwtamc.com/", timeout=40))))
    m = re.search(CWT_NAME[fund] + r".{0,40}?NAV at Market BDT ([\d.]+).{0,160}?NAV Return ([\d.]+)\s*%", text)
    newest = max(out, default=None)
    if m and newest and float(m[1]) == out[newest][0]:
        out[newest].append(round(10 * (1 + float(m[2]) / 100) - float(m[1]), 3))
    return out


ICL_PAGE = {"BCB ICL Growth Fund": "bcb-icl-growth-fund.php", "Esquire ICL Apparel Fund": "esquire-icl-apparel-fund.php", "ICL Balanced Fund": "icl-balanced-fund.php"}


def icl(fund, _page):
    if fund not in ICL_PAGE:
        return {}  # no unit price is published for the ICL INCTL Shariah Fund
    return _table(fetch_text("https://www.impresscapital.com/" + ICL_PAGE[fund], timeout=40), price=1)


def ucb(_fund, _page):
    base = "https://admin.ucbasset.com/api/"
    funds = json.loads(fetch_text(base + "funds", timeout=30))["data"]
    number = next(f["id"] for f in funds if "taqwa" in json.dumps(f).lower() and "taqwa" in json.dumps({k: v for k, v in f["attributes"].items() if isinstance(v, str) and len(v) < 80}).lower())
    out, page, pages = {}, 1, 1
    while page <= pages:
        got = json.loads(fetch_text(f"{base}navs?filters[fund][id][$eq]={number}&pagination[pageSize]=100&pagination[page]={page}&sort=date:asc", timeout=30))
        out.update({r["attributes"]["date"]: [float(r["attributes"]["market_price"]), None] for r in got["data"] if _number(str(r["attributes"]["market_price"]))})
        page, pages = page + 1, got["meta"]["pagination"]["pageCount"]
    return out


def investit(_fund, page):
    return {d: [int(n) / 10_000, None] for d, n in re.findall(r'date:"([\d-]{10})",navMinor:(\d+)', _embedded(page))}


def idlc(fund, _page):
    """The latest price only. The older ones were read once from the manager's search box (see data/nav.json)."""
    name = {"IDLC Asset Management Shariah Fund": "IDLC AM Shariah Fund"}.get(fund, fund)
    m = re.search(r'"productName":"' + re.escape(name) + r'","navDate":"([^"]+)".{0,200}?"navAtFairValue":([\d.]+)', _embedded("https://idlcamc.com/nav"))
    if not m:
        return {}
    moment = dt.datetime.fromisoformat(m[1].replace("Z", "+00:00")) + dt.timedelta(hours=6)  # stored in UTC
    return {moment.date().isoformat(): [float(m[2]), None]}


def shahjalal(_fund, _page):
    """Only the latest price is published, in a notice on the home page."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", unescape(fetch_text("https://shahjalalasset.com/", timeout=40))))
    m = re.search(r"(\d{4}-\d\d-\d\d) The Latest NAV of .SAML Income Unit Fund.{0,120}?NAV \(Mkt\) \( ?([\d.]+) Per Unit", text)
    return {m[1]: [float(m[2]), None]} if m else {}


READERS = {"VIPB": vipb, "EDGE": edge, "Ekush": ekush, "Shanta": shanta, "LankaBangla": lankabangla, "CWT": cwt, "ICL": icl, "UCB": ucb, "Investit": investit, "IDLC": idlc, "Shahjalal": shahjalal}


def collect():
    """({fund: {date: [price, index, ...]}}, problems). One manager's site being down does not stop the others."""
    def one(entry):
        name, manager, _type, page, _match = entry
        try:
            return name, READERS[manager](name, page), None
        except Exception as exc:
            return name, {}, f"{name}: unit prices could not be read ({exc})"

    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(one, FUNDS))
    return {name: dict(sorted(rows.items())) for name, rows, _ in found if rows}, [problem for *_, problem in found if problem]


NOTICES = {"IDLC": "https://idlcamc.com/nav", "Shahjalal": "https://shahjalalasset.com/saml_income_unit_fund", "LankaBangla": "https://lbamcl.com/investor-relations/"}
NOTICE_NAME = {"IDLC Growth Fund": r"IDLC Growth", "IDLC Balanced Fund": r"IDLC Balanced", "IDLC Asset Management Shariah Fund": r"Shariah|IAMSF", "SAML Income Unit Fund": r"Dividend",
               "LankaBangla 1st Balanced Unit Fund": r"LB1stBUF", "LankaBangla Al-Arafah Shariah Unit Fund": r"LBA?ASUF", "LB Gratuity Opportunities Fund": r"LBGOF", "LB Gratuity Wealth Builder Fund": r"LBG?WBF"}


def notice(fund, date, fall, used):
    """(dividend per unit, address of the notice) from a new dividend notice that fits a fall in the price, or None."""
    from . import cache
    from .parse import lines, straighten
    manager = next(f[1] for f in FUNDS if f[0] == fund)
    if manager not in NOTICES:
        return None
    html = _embedded(NOTICES[manager])
    links = {urllib.parse.urljoin(NOTICES[manager], u) for u in re.findall(r"""["'(]([^"'()<>]+?\.pdf)""", html) if re.search("(?i)divid", u)}
    years = {date[:4], str(int(date[:4]) - 1)}
    for link in sorted(links, reverse=True):
        name = urllib.parse.unquote(link.rsplit("/", 1)[-1])
        if link in used or not re.search("(?i)" + NOTICE_NAME[fund], name) or not any(y in name for y in years):
            continue
        item = cache.load(link)
        text = "\n".join(r["text"] for page in item["pages"] for r in lines(straighten(page) if item["kind"] == "scan" else page))
        rates = {float(x) / 10 for x in re.findall(r"(\d{1,2}(?:\.\d+)?)\s*%", text)}  # units have a face value of 10 taka
        fits = [r for r in rates if r > 0 and abs(r - fall) <= 0.1 + 0.25 * fall]
        if len(fits) == 1:
            return round(fits[0], 4), link
    return None


SAVED = ROOT / "data" / "nav.json"


def load():
    return json.loads(SAVED.read_text(encoding="utf-8")) if SAVED.exists() else {}


def save(prices):
    text = ",\n".join(json.dumps(name) + ": " + json.dumps(rows, separators=(",", ":")) for name, rows in sorted(prices.items()))
    SAVED.write_text("{\n" + text + "\n}\n", encoding="utf-8", newline="\n")


def refresh(today):
    """Add what the managers publish now to what is saved. A price far from the last one is refused as a misprint. Returns the problems."""
    prices = load()
    found, problems = collect()
    for fund, rows in found.items():
        kept = prices.setdefault(fund, {})
        known = {d: v[0] for d, v in kept.items()}
        for date, value in rows.items():
            if date > today.isoformat():
                continue
            last = max((d for d in known if d < date), default=None)
            if last and date not in known and abs(value[0] / known[last] - 1) > 0.4:
                problems.append(f"{fund}: refused a unit price of {value[0]} on {date}, as the one before was {known[last]}")
                continue
            kept[date], known[date] = value, value[0]
        prices[fund] = dict(sorted(kept.items()))
    save(prices)
    return problems
