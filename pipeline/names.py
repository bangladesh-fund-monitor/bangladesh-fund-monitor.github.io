"""Work out which security a line in a report is talking about, however the manager spells it."""
import difflib
import re
import unicodedata
from functools import lru_cache

from . import companies

# Friendlier display names than the exchange's legal ones.
DISPLAY = {
    "ACMELAB": "ACME Laboratories", "BATBC": "British American Tobacco Bangladesh", "BERGERPBL": "Berger Paints Bangladesh",
    "BEXIMCO": "Bangladesh Export Import Company", "BRACBANK": "BRAC Bank", "BSCPLC": "Bangladesh Submarine Cables",
    "BSRMLTD": "Bangladesh Steel Re-Rolling Mills", "BSRMSTEEL": "BSRM Steels", "CITYBANK": "City Bank", "GP": "Grameenphone",
    "HEIDELBCEM": "Heidelberg Cement Bangladesh", "IBNSINA": "IBN SINA Pharmaceutical Industry", "ITC": "IT Consultants",
    "MALEKSPIN": "Malek Spinning Mills", "MARICO": "Marico Bangladesh", "RECKITTBEN": "Reckitt Benckiser (Bangladesh)",
    "RENATA": "Renata PLC", "ROBI": "Robi Axiata", "SHAHJABANK": "Shahjalal Islami Bank", "SPCL": "Shahjibazar Power",
    "TITASGAS": "Titas Gas Transmission & Distribution", "UCB": "United Commercial Bank", "UPGDCL": "United Power Generation & Distribution",
    "WALTONHIL": "Walton Hi-Tech Industries", "RAKCERAMIC": "RAK Ceramics (Bangladesh)", "SINGERBD": "Singer Bangladesh",
    "UNIQUEHRL": "Unique Hotel & Resorts", "DOREENPWR": "Doreen Power Generations", "LHB": "LafargeHolcim Bangladesh",
    "MJLBD": "MJL Bangladesh", "DELTALIFE": "Delta Life Insurance", "UNITEDINS": "United Insurance", "SILVAPHL": "Silva Pharmaceuticals", "CNATEX": "C&A Textiles", "APSCLBOND": "APSCL Non-Convertible Bond",
}
# Other spellings seen in reports: pattern -> exchange code.
ALIASES = [
    (r"RE[NRM]ATA.{0,12}PR[ECF]F|PREF.{0,12}RENATA", "RENATA_PREF"),
    (r"\bBSRM\s*STEELS?\b|\bBSRMSTEEL\b", "BSRMSTEEL"),
    (r"STEEL\s*RE.?ROLLING|\bBSRM\s*(LTD|LIMITED)\b|\bBSRMLTD\b", "BSRMLTD"),
    (r"LAFARGE", "LHB"), (r"BRITISH\s*AMERICAN\s*TOB", "BATBC"), (r"\bBERGER", "BERGERPBL"), (r"RECKIT", "RECKITTBEN"),
    (r"WALTON", "WALTONHIL"), (r"\bMARICO", "MARICO"), (r"GRAMEEN\s*PHONE|(^|\s)GP\W*$", "GP"), (r"\bROBI\b", "ROBI"),
    (r"SUBMARINE\s*CABLE", "BSCPLC"), (r"SHIPPING\s*CORP", "BSC"), (r"\bIBN\s*SINA", "IBNSINA"), (r"OLYMPIC\s*IND", "OLYMPIC"),
    (r"DUTCH.?BANGLA", "DUTCHBANGL"), (r"SQUARE\s*PHAR|\bSQURPHARMA", "SQURPHARMA"), (r"BEXIMCO\s*PHAR|\bBXPHARMA", "BXPHARMA"),
    (r"GREEN\s*SUKUK|BEXGSUKUK|BEXIMCO.{0,20}SUKUK", "BEXGSUKUK"), (r"APSCL|ASHUGANJ|COUPON\s*BEARING", "APSCLBOND"),
    (r"VANGUARD.{0,12}RUPALI|VAMLRBBF", "VAMLRBBF"), (r"BD\s*FINANCE\s*MUTUAL|VAMLBDMF1", "VAMLBDMF1"),
    (r"CAPM\s*UNIT", "X_CAPM"), (r"EDGE\s*AMC\s*GROWTH", "X_EDGEGF"), (r"EDGE\s*(BANGLADESH|BD)", "X_EDGEBD"),
    (r"EKUSH\s*FIRST", "X_EFUF"), (r"MIDLAND\s*BANK\s*BALANCED", "X_MDBB"), (r"MIDLAND\s*BANK\s*GROWTH", "X_MDBG"),
    (r"SEML\s*LECTURE|LECTURE\s*EQUITY", "X_SEMLLE"), (r"VANGUARD\s*AML\s*GROWTH|VAMLGF", "X_VAMLGF"), (r"TITAS\s*GAS", "TITASGAS"),
    (r"CRAFTSMAN", "X_CRAFT"), (r"WEB\s*COATS", "X_WEB"), (r"LANKA\s*BANGLA\s*SECURITIES", "X_LBSL"),
    (r"HEIDELBERG", "HEIDELBCEM"), (r"STANDARD\s*BANK", "STANDBANKL"),
    (r"FBLSL|FBSL.{0,3}GROWTH|SEMLFBSLGF", "SEMLFBSLGF"), (r"LR\s*GLOBAL|LRGLOBMF1", "LRGLOBMF1"),
]
EXTRA = {  # things the exchange's sector pages do not list
    "RENATA_PREF": ("Renata Pref. Shares", "Preference Share"),
    "VAMLRBBF": ("Vanguard AML Rupali Bank Balanced Fund", "Mutual Fund"),
    "X_CAPM": ("CAPM Unit Fund", "Mutual Fund"),
    "X_EDGEGF": ("EDGE AMC Growth Fund", "Mutual Fund"),
    "X_EDGEBD": ("EDGE Bangladesh Mutual Fund", "Mutual Fund"),
    "X_EFUF": ("Ekush First Unit Fund", "Mutual Fund"),
    "X_MDBB": ("Midland Bank Balanced Fund", "Mutual Fund"),
    "X_MDBG": ("Midland Bank Growth Fund", "Mutual Fund"),
    "X_SEMLLE": ("SEML Lecture Equity Management Fund", "Mutual Fund"),
    "X_VAMLGF": ("Vanguard AML Growth Fund", "Mutual Fund"),
    "X_CRAFT": ("Craftsman Footwear & Accessories", "Equity", "Tannery Industries"),
    "X_WEB": ("Web Coats", "Equity", "Paper & Printing"),
    "X_LBSL": ("LankaBangla Securities", "Equity", "Miscellaneous"),
}
CLASS_OF = {"Mutual Funds": "Mutual Fund", "Corporate Bond": "Corporate Bond", "Debenture": "Corporate Bond"}
STOP = r"\b(PLC|LTD|LIMITED|COMPANY|CO|THE|INC|LLC)\b"
GOVT = re.compile(r"(?i)T.?BOND|T.?BILL|TREASURY|BGTB|G.?SEC\b|GOVT|GOVERNMENT|\bTB\d{1,2}Y|BD09\d{6}|BDS09|\d{2,3}\s*DAYS?\b|SOCIAL\s*IMPACT|SOCIO.?ECONOMIC|IRIDPNFL|RDIRWSP|CIBRR|CDWSP|IJARAH")


def plain(text):
    """Drop accents a scan may add (RENÁTA -> RENATA)."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def squash(text):
    return re.sub(r"[^A-Z0-9]", "", re.sub(STOP, " ", text.upper().replace("&", " AND ")))


@lru_cache(None)
def _index():
    book = {k: v for k, v in companies.load().items() if not v["sector"].startswith("G-SEC")}
    return book, {k: squash(v["name"]) for k, v in book.items()}


def _describe(code):
    if code in EXTRA:
        name, cls, *sector = EXTRA[code]
        return name, cls, sector[0] if sector else None
    book, _ = _index()
    if code not in book:
        return None
    entry = book[code]
    name = DISPLAY.get(code) or re.sub(r"(?i)[\s,]*\b(company limited|co\.? ltd\.?|limited|ltd\.?|plc\.?|company)\s*\.?$", "", entry["name"]).strip(" .,")
    name = re.sub(r"^The (?=\w+ Bank)", "", name)
    cls = CLASS_OF.get(entry["sector"], "Equity")
    sector = "Life Insurance" if re.search(r"(?i)\blife\b", name) and entry["sector"] == "Insurance" else entry["sector"]
    return name, cls, sector if cls == "Equity" else None


# Bank bonds that managers write by initials in one report and in full in the next.
BONDS = [
    (r"(BRAC\s*BANK|\bBBL\b).{0,14}2ND.{0,4}SUB", "BRAC Bank 2nd Subordinated Bond"), (r"BRAC\s*BANK\s*SUB", "BRAC Bank 7Y Subordinated Bond"),
    (r"(CITY\s*BANK|\bCBL\b).{0,8}(SUB|CORP)", "City Bank Subordinated Bond"), (r"(JAMUNA\s*BANK|\bJBL\b).{0,8}(SUB|CORP)", "Jamuna Bank Subordinated Bond"),
    (r"(TRUST\s*BANK|\bTBL\b).{0,8}(SUB|COR)", "Trust Bank Subordinated Bond"), (r"\bLB\b.{0,6}4TH\s*ZERO", "LankaBangla 4th Zero Coupon Bond"),
    (r"LANKABANGLA\s*FINANCE.{0,40}TIER", "LankaBangla Finance Tier-II Subordinated Bond"),
]


def match(text):
    """Return (name, class, sector, certainty 0..1) for a listed security, or None."""
    book, full = _index()
    text = plain(text)
    upper = re.sub(r"\s+", " ", text.upper())
    if not re.search(r"T.?BOND|BGTB|TREASURY", upper):
        for pattern, name in BONDS:
            if re.search(pattern, upper):
                return name, "Corporate Bond", None, 1.0
    if re.search(r"(?i)subordinated|sub\.?\s*bond|perpetual|zero\s*coupon|corporate bond", text):
        flat = squash(text)
        for code, name in full.items():
            if book[code]["sector"] == "Corporate Bond" and (name in flat or code == flat):
                return (*_describe(code), 1.0)
        for pattern, code in ALIASES:
            hit = _describe(code) if re.search(pattern, upper) else None
            if hit and hit[1] == "Corporate Bond":
                return (*hit, 1.0)
        return None
    for pattern, code in ALIASES:
        if re.search(pattern, upper):
            hit = _describe(code)
            if hit:
                return (*hit, 1.0)
    codes = [w.strip(".()*:-") for w in re.split(r"[\s,;/|]+", upper) if re.search(r"[A-Z]", w)]
    if codes and len(codes[-1]) >= 3 and codes[-1] in book:  # an exchange code stands alone or closes the name
        return (*_describe(codes[-1]), 1.0)
    flat = squash(text)
    if len(flat) < 3 or re.search(r"\bFUND\b", upper) and not any(n in flat for n in full.values() if n.endswith("FUND")):
        return None
    inside = [c for c, n in full.items() if len(n) >= 6 and n in flat]
    if inside:
        return (*_describe(max(inside, key=lambda c: len(full[c]))), 1.0)
    best, score = None, 0.0
    for code, name in full.items():
        for candidate in (name, code):
            if abs(len(candidate) - len(flat)) > 6:
                continue
            ratio = difflib.SequenceMatcher(None, candidate, flat).ratio()
            if ratio > score:
                best, score = code, ratio
    if best and score >= 0.86:
        return (*_describe(best), round(score, 2))
    # A shortened name ("Doreen Power") that is the start of exactly one company.
    starts = [c for c, n in full.items() if len(flat) >= 6 and n.startswith(flat) and book[c]["sector"] not in CLASS_OF]
    if len(starts) == 1:
        return (*_describe(starts[0]), 0.9)
    return None


@lru_cache(None)
def _bonds():
    """Government bonds by code and by maturity date, from the exchange's own list."""
    by_code, by_date = {}, {}
    for code, v in companies.load().items():
        if v["sector"].startswith("G-SEC"):
            m = re.match(r"(\d+)Y\s*BGTB\s*(\d\d/\d\d/\d{4})", v["name"])
            if m:
                by_code[code] = by_date[(int(m[1]), m[2])] = f"{int(m[1])}Y T-Bond {m[2]}"
    return by_code, by_date


# Names as printed beside these codes in the fund reports, and in Bangladesh Bank's list of outstanding sukuk.
SUKUK_ISIN = {"BDS093302072": "IRIDPNFL Socio-Economic Sukuk", "BDS093303072": "CIBRR-1 Socio-Economic Sukuk", "BDS093202072": "RDIRWSP Socio-Economic Sukuk",
              "BDS092901051": "CDWSP Social Impact Sukuk", "BDS092701051": "IRIDP-3 Social Impact Sukuk"}


def govt_name(text):
    """One consistent name per treasury bond or bill, whichever way the manager wrote it."""
    t = re.sub(r"\s+", " ", text.upper()).replace("O", "0") if re.search(r"TB\s?\d", text.upper()) else re.sub(r"\s+", " ", text.upper())
    by_code, by_date = _bonds()
    m = re.search(r"TB\s?(\d{1,2})Y(\d{4})", t)
    if m:
        code = f"TB{int(m[1])}Y{m[2]}"
        return by_code.get(code) or f"{int(m[1])}Y T-Bond ({m[2][:2]}/20{m[2][2:]})"
    isin = re.search(r"\b(BDS?0?9\d{8,9})\b", t)
    date = re.search(r"(\d{2})[/\-.](\d{2})[/\-.](20\d{2})", t)
    sukuk = re.search(r"\bBDS09\d{7,8}\b", t)
    if sukuk and sukuk[0] in SUKUK_ISIN:
        return SUKUK_ISIN[sukuk[0]]
    if re.search(r"SUKUK|SOCI|IJARAH|BDS09", t):
        for key, label in (("IRIDPNFL", "IRIDPNFL Socio-Economic Sukuk"), ("RDIRWSP", "RDIRWSP Socio-Economic Sukuk"), ("CIBRR", "CIBRR Socio-Economic Sukuk"),
                           ("CDWSP", "CDWSP Social Impact Sukuk"), ("IRIDP", "IRIDP-3 Social Impact Sukuk")):
            if key in t:
                part = re.search(key + r".?(\d)\b", t)
                return label.replace(key, f"{key}-{part[1]}") if part and key == "CIBRR" else label
        return f"Government Sukuk {sukuk[0]}" if sukuk else "Government Sukuk"
    if re.search(r"BILL|\bD(AYS?)?\b|\d+\s*DAY", t):
        days = re.search(r"\b(14|28|91|182|364)\s*-?\s*D", t) or re.search(r"\b(91|182|364)\b", t)
        label = f"{days[1]}-day T-Bill" if days else "T-Bill"
        return f"{label} {date[1]}/{date[2]}/{date[3]}" if date else f"{label} ({isin[1]})" if isin else label
    tenor = re.search(r"\b0?(\d{1,2})\s*-?\s*Y(EARS?|R)?\b", t)
    if tenor and date:
        return by_date.get((int(tenor[1]), f"{date[1]}/{date[2]}/{date[3]}")) or f"{int(tenor[1])}Y T-Bond {date[1]}/{date[2]}/{date[3]}"
    if re.search(r"CIBRR.?1", t):
        return "CIBRR-1 Socio-Economic Sukuk"
    if isin and isin[1].startswith("BD09") and len(isin[1]) == 12:
        years, end = int(isin[1][9:11]), isin[1][4:6]
        same = sorted({n for (y, d), n in by_date.items() if y == years and d.endswith("20" + end)})
        return same[0] if len(same) == 1 else f"{years}Y T-Bond 20{end} ({isin[1]})"
    return re.sub(r"\s+", " ", text).strip(" -*.") or "Treasury bond"


def tidy(text):
    text = re.sub(r"^\W*\d{1,2}\s*[.)]?\s+(?=[A-Za-z(])", "", text.strip())
    text = re.sub(r"(?i)[\s,]*\b(limited|ltd\.?|plc\.?)\s*$", "", text)
    return re.sub(r"\s+", " ", text).strip(" -*.,:|")


@lru_cache(None)
def codes():
    """{display name: exchange code} for every listed share and fund, used to attach live prices."""
    book, _ = _index()
    out = {}
    for code in book:
        out.setdefault(_describe(code)[0], code)
    return out
