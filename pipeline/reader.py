"""Turn any report (text PDF, scanned PDF or Excel) into words with positions on a page.

Everything downstream works on the same shape, so scans and normal files share one parser:
    pages = [[{"x0","y0","x1","y1","t","s"}, ...], ...]   (s = reading confidence, 0 to 1)
"""
import io
import math
import re
import statistics

DPI = 170
_ocr = None


def _engine():
    global _ocr
    if _ocr is None:
        import logging
        logging.disable(logging.WARNING)
        from rapidocr import RapidOCR
        # One thread per process: several multi-threaded engines side by side fight over the same cores.
        _ocr = RapidOCR(params={"Global.use_cls": False, "EngineConfig.onnxruntime.intra_op_num_threads": 1,
                                "EngineConfig.onnxruntime.inter_op_num_threads": 1})
    return _ocr


def _word(x0, y0, x1, y1, text, score=1.0):
    x0, y0, x1, y1 = (round(float(v), 1) for v in (x0, y0, x1, y1))  # plain floats, so they can be saved
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "t": text, "s": round(float(score), 3)}


KEYWORDS = r"(?i)invest|cost|market|total|bank|share|value|fund|bond|cash|limited|plc"


def legible(words):
    """How much a page reads like a statement: real words found, weighted by confidence."""
    if not words:
        return 0.0
    hits = len(re.findall(KEYWORDS, " ".join(w["t"] for w in words)))
    longer = [w for w in words if len(w["t"]) >= 4]
    upright = sum(w["x1"] - w["x0"] > w["y1"] - w["y0"] for w in longer) / max(len(longer), 1)
    return hits * upright ** 3 * sum(w["s"] for w in words) / len(words)


def _scan_page(page, dpi=DPI):
    """Read a scanned page. If it makes no sense (scanned sideways or upside down), turn it and retry."""
    import pymupdf
    best = []
    for turn in (0, 90, 270, 180):
        matrix = pymupdf.Matrix(dpi / 72, dpi / 72).prerotate(turn)
        words = _recognise(page.get_pixmap(matrix=matrix).tobytes("png"))
        if legible(words) > legible(best) or not best:
            best = words
        if len(words) < 12 and turn == 0 or legible(best) >= 8:
            break
    return best


def _recognise(png):
    """Words on one image, straightened using the tilt of the text itself."""
    result = _engine()(png)
    if result.boxes is None:
        return []
    tilts = [math.atan2(b[1][1] - b[0][1], b[1][0] - b[0][0]) for b in result.boxes if b[1][0] - b[0][0] > 60]
    tilt = statistics.median(tilts) if tilts else 0.0
    cos, sin = math.cos(-tilt), math.sin(-tilt)
    words = []
    for box, text, score in zip(result.boxes, result.txts, result.scores):
        xs = [p[0] * cos - p[1] * sin for p in box]
        ys = [p[0] * sin + p[1] * cos for p in box]
        words.append(_word(min(xs), min(ys), max(xs), max(ys), text.strip(), score))
    return words


def _text_page(page):
    zoom = DPI / 72
    words = []
    matrix = page.rotation_matrix
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        import pymupdf
        r = pymupdf.Rect(x0, y0, x1, y1) * matrix
        r.normalize()
        words.append(_word(r.x0 * zoom, r.y0 * zoom, r.x1 * zoom, r.y1 * zoom, text))
    return words


def _sheet_pages(raw):
    import openpyxl
    pages = []
    for sheet in openpyxl.load_workbook(io.BytesIO(raw), data_only=True):
        words = []
        for r, row in enumerate(sheet.iter_rows(values_only=True)):
            for c, value in enumerate(row):
                if value is None or str(value).strip() == "":
                    continue
                text = f"{value:.6f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value).strip()
                words.append(_word(c * 200, r * 30, c * 200 + 180, r * 30 + 20, text))
        pages.append(words)
    return pages


def _usable_text(text):
    """Some scans carry a garbled hidden text layer. Trust text only if it reads like a statement."""
    words = re.search(r"(?i)portfolio|investment", text) and re.search(r"(?i)cost", text) and re.search(r"(?i)market|fair", text)
    figures = re.findall(r"\d{1,3}(?:,\d{3})+|\d+\.\d\d\b", text)
    return bool(words) and len(figures) >= 15


def read(raw, closer=False):
    """Return (kind, pages) where kind is 'text', 'scan' or 'sheet'.

    `closer` ignores any text layer and reads the page image at a higher resolution: a second try for
    reports that failed their checks.
    """
    if raw[:2] == b"PK":
        return "sheet", _sheet_pages(raw)
    if raw[:5] != b"%PDF-":
        raise ValueError(f"not a PDF or Excel file (starts with {raw[:12]!r})")
    import pymupdf
    pymupdf.TOOLS.mupdf_display_errors(False)
    doc = pymupdf.open(stream=raw, filetype="pdf")
    if closer:
        return "scan", [_scan_page(p, 250) for p in doc]
    if _usable_text("\n".join(p.get_text() for p in doc)):
        return "text", [_text_page(p) for p in doc]
    return "scan", [_scan_page(p) for p in doc]
