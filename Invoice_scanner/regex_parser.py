# invoice_scanner/regex_parser.py
# Rule-based invoice field extraction from (row-structured) OCR text.
#
# Output format is unchanged from the original parser (amounts are strings like
# "1180.00", missing values are "N/A") so controller.py keeps working.
# Two extra keys are added: "warnings" (list[str]) and "needs_review" (bool).

import re
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher

NA = "N/A"

# ══════════════════════════════════════════════════════════════════════════════
# Text normalisation
# ══════════════════════════════════════════════════════════════════════════════

def normalize_text(text):
    """Clean OCR text while preserving line structure."""
    if not text:
        return ""

    text = text.replace("\x0c", "\n").replace("\u00a0", " ")
    text = text.replace("：", ":").replace("﹕", ":")

    # Currency symbols. OCR often reads the rupee sign as '?' before a number.
    text = text.replace("₹", " Rs ")
    text = re.sub(r"(?<![\w?])\?\s*(?=\d)", " Rs ", text)
    text = re.sub(r"([€$£])\s*(?=[\d-])", r"\1 ", text)                 # "€399,00" -> "€ 399,00"
    text = re.sub(r"\b(rs|inr|eur|usd)\.?(?=\d)", r"\1 ", text, flags=re.I)  # "Rs1939" -> "Rs 1939"
    text = re.sub(r"\b([A-Za-z]{1,3})\.(?=\d)", r"\1. ", text)                  # "Ra.22,500.00" -> "Ra. 22,500.00"

    # Common OCR slips in key words (l/1/I confusion)
    text = re.sub(r"\b[l1I|]nv[o0]ice\b", "Invoice", text)
    text = re.sub(r"\bsub\s*tota[l1I]\b", "Subtotal", text, flags=re.I)
    text = re.sub(r"\btota[l1I]\b", "Total", text, flags=re.I)

    # "1,180 .00" / "1,180. 00" -> "1,180.00";  "21 %" -> "21%"
    text = re.sub(r"(\d)\s+\.(\d{2})\b", r"\1.\2", text)
    text = re.sub(r"(\d)\.\s+(\d{2})\b", r"\1.\2", text)
    text = re.sub(r"(\d)\s+%", r"\1%", text)

    text = re.sub(r"[ \t]{3,}", "  ", text)      # keep "  " as column separator
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


# ══════════════════════════════════════════════════════════════════════════════
# Numbers (Indian 1,23,456.00 / US 1,234.56 / European 1.234,56 and 56,02)
# ══════════════════════════════════════════════════════════════════════════════

_AMOUNT_RE = re.compile(r"(?<![\w.,])(?:\d[\d.,]*\d|\d)(?![\w])")
_PERCENT_RE = re.compile(r"[@(]?\s*\d+(?:[.,]\d+)?\s*%\)?")
_AT_RATE_RE = re.compile(r"@\s*\d+(?:[.,]\d+)?")
_DATE_LIKE_RE = re.compile(r"\d{1,4}\s*[./-]\s*\d{1,2}\s*[./-]\s*\d{2,4}")


def parse_number(token):
    """
    Convert an amount token to float, or None if it is not a plausible amount.
    The LAST separator is the decimal one when both '.' and ',' occur; a single
    ',' followed by 1-2 digits is a decimal comma ("56,02"); ',' followed by
    exactly 3 digits (or Indian grouping) is a thousands separator ("1,180").
    """
    if token is None:
        return None
    tok = re.sub(r"(?:/-|=)+$", "", str(token).strip()).strip(".,")
    if not tok or not re.fullmatch(r"\d[\d.,]*", tok):
        return None
    has_dot, has_comma = "." in tok, "," in tok
    try:
        if has_dot and has_comma:
            dec = "." if tok.rfind(".") > tok.rfind(",") else ","
            thou = "," if dec == "." else "."
            whole, frac = tok.rsplit(dec, 1)
            if thou in frac or not frac.isdigit():
                return None
            return float(whole.replace(thou, "") + "." + frac)
        if has_comma:
            if re.fullmatch(r"\d{1,3}(?:,\d{3})+", tok) or re.fullmatch(r"\d{1,2}(?:,\d{2})+,\d{3}", tok):
                return float(tok.replace(",", ""))
            if re.fullmatch(r"\d+,\d{1,2}", tok):
                return float(tok.replace(",", "."))
            return None
        if has_dot:
            if re.fullmatch(r"\d+\.\d{1,3}", tok):
                return float(tok)
            if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", tok):       # 1.234.567
                return float(tok.replace(".", ""))
            return None
        return float(tok)
    except ValueError:
        return None


def _has_decimal(tok):
    return bool(re.search(r"[.,]\d{1,2}$", tok))


def clean_amount(value):
    """Extract and normalise a numeric amount to a '1234.50' string."""
    if value is None:
        return NA
    m = re.search(r"\d[\d.,]*\d|\d", str(value))
    num = parse_number(m.group()) if m else None
    return NA if num is None else f"{num:.2f}"


def find_value(patterns, text):
    """Return the first non-empty captured value."""
    for pattern in patterns:
        match = re.search(pattern, text, re.I | re.M)
        if match and match.group(1).strip():
            return match.group(1).strip()
    return NA


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fmt(num):
    return f"{num:.2f}"


def _cells(line):
    """Split a row into cells at column gaps (2+ spaces)."""
    return [c.strip() for c in re.split(r"\s{2,}", line.strip()) if c.strip()]


def _stacked_value(label_re, text, value_ok=None):
    """
    Handle 'labels in one row, values in the next row' tables:
        Klant  Order  Factuur datum  Factuur  Vervaldatum
        SC001  SC002  8-9-2022       VF100    22-9-2022
    Returns the value under the (whole-cell) label, or None.
    """
    pat = re.compile(rf"(?:{label_re})\s*[:.]?", re.I)
    lines = text.splitlines()
    for i in range(len(lines) - 1):
        head = _cells(lines[i])
        if len(head) < 2:
            continue
        for idx, cell in enumerate(head):
            if pat.fullmatch(cell):
                vals = _cells(lines[i + 1])
                if len(vals) >= len(head) and (value_ok is None or value_ok(vals[idx])):
                    return vals[idx]
    return None


# ══════════════════════════════════════════════════════════════════════════════
# Dates (English / Dutch / French / German month names)
# ══════════════════════════════════════════════════════════════════════════════

_MONTH_PREFIXES = [
    ("janv", 1), ("jan", 1), ("fev", 2), ("feb", 2), ("mrt", 3), ("maa", 3), ("mar", 3),
    ("avr", 4), ("apr", 4), ("mai", 5), ("mei", 5), ("may", 5), ("juin", 6),
    ("jun", 6), ("juil", 7), ("jul", 7), ("aou", 8), ("aug", 8), ("sep", 9),
    ("oct", 10), ("okt", 10), ("nov", 11), ("dec", 12), ("dez", 12),
]
_WORD = r"[^\W\d_]"          # any unicode letter

_DATE_VALUE = (
    r"("
    r"\d{1,4}\s*[./-]\s*\d{1,2}\s*[./-]\s*\d{2,4}"                                   # 12/05/2024, 2024-05-12
    rf"|\d{{1,2}}(?:st|nd|rd|th)?[\s./-]*{_WORD}{{3,12}}\.?[\s.,/-]*\d{{2,4}}"          # 12 May 2024, 7. Mai 2014
    rf"|{_WORD}{{3,12}}\.?\s*\d{{1,2}}(?:st|nd|rd|th)?\s*,?\s*\d{{4}}"                # May 12, 2024 / August 3 , 2014
    r")"
)

_SPECIFIC_DATE_LABELS = (
    r"(?:invoice\s*date|inv\.?\s*date|bill\s*date|date\s+of\s+(?:issue|invoice)|"
    r"issue\s*date|invoice\s*dt\.?|dated|factuur\s*datum|rechnungs\s*datum|"
    r"date\s+de\s+facture|date\s+d[’']?[ée]mission)"
)
_BAD_DATE_CONTEXT = re.compile(
    r"(due|order|delivery|ship|expir|payment|po|valid|vervaldatum|f[äa]llig|limite)\W*$", re.I)


def _month_number(name):
    n = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    if len(n) > 10:
        return None
    for prefix, num in _MONTH_PREFIXES:
        if n.startswith(prefix):
            return num
    return None


def _make_date(y, m, d):
    y = int(y)
    if y < 100:
        y += 2000
    try:
        return datetime(y, int(m), int(d)).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def normalize_date(value):
    """Convert common invoice date formats into YYYY-MM-DD (dd/mm tried before mm/dd)."""
    if not value or value == NA:
        return NA

    v = value.strip()
    v = re.sub(r"(\d)(?:st|nd|rd|th)\b", r"\1", v, flags=re.I)

    # Textual month: "12 May 2024", "7. Mai 2014", "19 april 2014", "May 12, 2024", "August 3 , 2014"
    m = re.fullmatch(rf"(\d{{1,2}})[\s./\-]*({_WORD}{{3,12}})\.?[\s.,/\-]*(\d{{2,4}})", v)
    if m and _month_number(m.group(2)):
        out = _make_date(m.group(3), _month_number(m.group(2)), m.group(1))
        if out:
            return out
    m = re.fullmatch(rf"({_WORD}{{3,12}})\.?\s*(\d{{1,2}})\s*,?\s*(\d{{4}})", v)
    if m and _month_number(m.group(1)):
        out = _make_date(m.group(3), _month_number(m.group(1)), m.group(2))
        if out:
            return out

    # Numeric
    if not re.search(r"[A-Za-z]", v):
        v = re.sub(r"\s*([./-])\s*", r"\1", v)
    formats = [
        "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y",
        "%d/%m/%y", "%d-%m-%y", "%d.%m.%y",
        "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d",
        "%m/%d/%Y", "%m-%d-%Y",   # US order, only reached if the day/month swap above fails
    ]
    for fmt in formats:
        try:
            return datetime.strptime(v, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return value


def extract_date(text):
    """Find the invoice date; years outside 1990-2100 are treated as OCR garbage."""
    out = _extract_date_raw(text)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", out) and not 1990 <= int(out[:4]) <= 2100:
        return NA
    return out


def _extract_date_raw(text):
    """Find the invoice date, preferring explicitly labelled invoice/bill dates."""
    # 1. Explicit labels (invoice date, bill date, Factuurdatum, Rechnungsdatum, ...)
    m = re.search(_SPECIFIC_DATE_LABELS + r"\s*[:\-.]?\s*" + _DATE_VALUE, text, re.I)
    if m:
        return normalize_date(m.group(1))

    # 2. "labels in one row, values in the next" tables
    val = _stacked_value(r"invoice\s*date|factuur\s*datum|bill\s*date|date|datum|rechnungs\s*datum",
                         text, value_ok=lambda v: re.fullmatch(_DATE_VALUE, v, re.I) is not None)
    if val:
        return normalize_date(val)

    # 3. Plain "Date"/"Datum", but never Due/Order/Delivery date
    for m in re.finditer(r"\b(?:date|datum)\b\s*[:\-.]?\s*" + _DATE_VALUE, text, re.I):
        before = text[max(0, m.start() - 14):m.start()]
        if _BAD_DATE_CONTEXT.search(before):
            continue
        return normalize_date(m.group(1))

    # 4. French style: "Facture n°123 du 02 Juillet 2015"
    m = re.search(r"\bfacture\s*n[°º]?\s*\S+\s+du\s+" + _DATE_VALUE, text, re.I)
    if m:
        return normalize_date(m.group(1))

    # 5. First parseable date near the top of the document
    for line in text.splitlines()[:25]:
        if re.search(r"due|order|ship|deliver|expir|valid|vervaldatum|f[äa]llig|limite", line, re.I):
            continue
        m = re.search(_DATE_VALUE, line, re.I)
        if m:
            parsed = normalize_date(m.group(1))
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", parsed):
                return parsed
    return NA


# ══════════════════════════════════════════════════════════════════════════════
# Labelled amounts (subtotal / tax / total)
# ══════════════════════════════════════════════════════════════════════════════

_NUMBER_WORDS = re.compile(
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|"
    r"thousand|lakhs?|lacs?|crores?|million|rupees|paise|only)\b", re.I)
_UNIT_WORDS = re.compile(
    r"\b(?:mts?|pmt|kgs?|qtls?|tonnes?|tons?|nos|pcs?|units?|ltrs?|sets?|boxes|box|bags?)\b", re.I)


def _pick_amount(rest, require_decimal=False):
    """
    Choose the amount on the remainder of a label line.
    %-rates, '@ 9' and dates are ignored. If another WORD follows the first number
    ("Exclusief BTW  € 593,36  Subtotaal  € 717,97") the line is cut there, so we
    return the amount belonging to THIS label. Otherwise the right-most number wins.
    """
    rest = _PERCENT_RE.sub(" ", rest)
    rest = _AT_RATE_RE.sub(" ", rest)
    rest = _DATE_LIKE_RE.sub(" ", rest)
    rest = _UNIT_WORDS.sub(" ", rest)
    first = _AMOUNT_RE.search(rest)
    if not first:
        return None
    if len(_NUMBER_WORDS.findall(rest[:first.start()])) >= 2:
        return None          # "Total GST: Nine Thousand Five Hundred ... Paise  TCS  2185.76" -> amount is in words
    word = re.search(rf"{_WORD}{{3,}}", rest[first.end():])
    if word:
        rest = rest[:first.end() + word.start()]
    toks = [t for t in _AMOUNT_RE.findall(rest) if parse_number(t) is not None]
    if require_decimal:
        toks = [t for t in toks if _has_decimal(t)]
    return toks[-1] if toks else None


def _label_amounts(label, text, require_decimal=False):
    """All amounts on lines that START with `label` (regex string)."""
    results = []
    seen_lines = set()
    lines = text.splitlines()
    mid = label.startswith("@")
    label = label.lstrip("@")
    _end = r"(?![^\W\d_])"          # label must not be followed by another letter
    pattern = re.compile(rf"(?:^|\s)\W*(?:{label}){_end}(.*)$" if mid else rf"^\W*(?:{label}){_end}(.*)$", re.I)

    for idx, line in enumerate(lines):
        m = pattern.search(line)
        if not m:
            continue
        rest = m.group(1)
        tok = _pick_amount(rest, require_decimal)

        if tok is None and not re.search(r"\d", rest) and idx + 1 < len(lines):
            nxt = lines[idx + 1].strip()
            if re.fullmatch(r"(?:rs\.?|inr|eur|usd|[€$£])?\s*\d[\d.,]*", nxt, re.I):
                tok = _pick_amount(nxt, require_decimal)

        if tok is None:
            continue
        key = line.strip().lower()          # ignore exact duplicate lines (repeated summaries)
        if key in seen_lines:
            continue
        seen_lines.add(key)
        val = parse_number(tok)
        if val is not None:
            results.append(val)
    return results


def extract_labeled_amount(labels, text, require_decimal=False, allow_zero=True, max_for=()):
    """
    Try each label in priority order; for the first label that yields amounts
    return the LAST one (totals sit at the bottom of the invoice). Labels listed
    in `max_for` return the LARGEST match instead (generic "Total" lines: the
    grand total is bigger than any tax / quantity total).
    """
    for label in labels:
        vals = _label_amounts(label, text, require_decimal)
        if not allow_zero:
            vals = [v for v in vals if v > 0]
        if vals:
            return _fmt(max(vals) if label in max_for else vals[-1])
    return NA


def extract_tax(text):
    """Total tax AMOUNT (never a percentage). Sums multiple GST slabs."""
    # 1. An explicit total-tax line wins
    explicit = extract_labeled_amount([
        r"total\s*tax(?:\s*amount)?",
        r"total\s*gst",
        r"total\s*vat",
        r"total\s*tva",
        r"tax\s*amount",
        r"gst\s*amount",
        r"vat\s*amount",
    ], text, require_decimal=True)
    if explicit != NA:
        return explicit

    # 2. CGST + SGST (summed across slabs) or IGST (summed across slabs)
    pre = r"(?:add\W*)?(?:output\s*(?:tax\s*)?)?"
    cgst = (_label_amounts(pre + r"c\.?\s*g\.?\s*s\.?\s*t", text, require_decimal=True)
            + _label_amounts(r"@central\s*tax", text, require_decimal=True))
    sgst = (_label_amounts(pre + r"s\.?\s*g\.?\s*s\.?\s*t", text, require_decimal=True)
            + _label_amounts(r"@state\s*/?\s*(?:ut\s*)?tax", text, require_decimal=True))
    igst = _label_amounts(pre + r"(?:i\.?\s*g\.?\s*s\.?\s*t|integrated\s*tax)", text, require_decimal=True)
    utgst = _label_amounts(pre + r"u\.?\s*t\.?\s*g\.?\s*s\.?\s*t", text, require_decimal=True)

    if cgst and sgst:
        return _fmt(sum(cgst) + sum(sgst))
    if igst:
        return _fmt(sum(igst))
    if cgst and utgst:
        return _fmt(sum(cgst) + sum(utgst))

    # 3. Generic single-tax invoices (VAT / Sales Tax / GST / BTW / TVA / MwSt)
    return extract_labeled_amount([
        r"(?:vat|sales\s*tax|gst|tax|btw|tva|mwst|ust|mehrwertsteuer)"
        r"(?!\s*(?:invoice|id|no|number|reg|registration|nummer))",
    ], text, require_decimal=True)


def _signed_label_amounts(label, text):
    """Like _label_amounts but keeps a leading minus sign (round off  -0.18)."""
    out, seen = [], set()
    pattern = re.compile(rf"(?:^|\s)\W*(?:{label})(?![^\W\d_])(.*)$", re.I)
    for line in text.splitlines():
        m = pattern.search(line)
        if not m or line.strip().lower() in seen:
            continue
        rest = _PERCENT_RE.sub(" ", m.group(1))
        nums = [n for n in _AMOUNT_RE.finditer(rest) if _has_decimal(n.group())]
        if not nums:
            continue
        val = parse_number(nums[-1].group())
        if val is None:
            continue
        seen.add(line.strip().lower())
        out.append(-val if rest[:nums[-1].start()].rstrip().endswith("-") else val)
    return out


def extract_other_charges(text):
    """
    CESS + TCS + round-off. Indian invoices add these on top of subtotal + GST, so
    total = subtotal + tax + other_charges.
    """
    total = 0.0
    for label in (r"@(?:output\s*)?(?:compensation\s*)?cess(?:\s*\(?pmt\)?)?", r"@tcs"):
        total += sum(_label_amounts(label, text, require_decimal=True))
    total += sum(_signed_label_amounts(r"round\s*-?\s*off", text))
    return round(total, 2)


_TAX_LINE = re.compile(
    r"^\W*(?:add\W*)?(?:output\s*(?:tax\s*)?)?(?:c\.?\s*g\.?\s*s\.?\s*t|s\.?\s*g\.?\s*s\.?\s*t|"
    r"i\.?\s*g\.?\s*s\.?\s*t|central\s*tax|state\s*/?\s*(?:ut\s*)?tax)(?![^\W\d_])", re.I)


def _pre_tax_total(text, grand_total):
    """The last 'Total <amount>' line printed BEFORE the first CGST/SGST/IGST line."""
    lines = text.splitlines()
    first_tax = next((i for i, l in enumerate(lines) if _TAX_LINE.match(l)), None)
    if first_tax is None:
        return None
    for line in reversed(lines[:first_tax]):
        m = re.match(r"^\W*total(?![^\W\d_])(.*)$", line, re.I)
        if m:
            tok = _pick_amount(m.group(1))
            val = parse_number(tok) if tok else None
            if val and (grand_total is None or val < grand_total):
                return val
    return None


def extract_totals_row(text):
    """
    'Total  <net>  <tax>  <gross>' rows (Flipkart, Free, many EU invoices):
    returns (subtotal, tax, total) as floats when net + tax == gross, else None.
    Only lines that START with a total label are considered; the last one wins.
    """
    found = None
    for line in text.splitlines():
        if not re.match(r"^\W*(?:total|totaal|sous-?total)\b", line, re.I):
            continue
        line = _PERCENT_RE.sub(" ", line)
        nums = [parse_number(t) for t in _AMOUNT_RE.findall(line) if _has_decimal(t)]
        nums = [n for n in nums if n is not None]
        if len(nums) == 3 and nums[2] > 0 and abs(nums[0] + nums[1] - nums[2]) <= 0.02:
            found = tuple(nums)
    return found


# ══════════════════════════════════════════════════════════════════════════════
# Line items
# ══════════════════════════════════════════════════════════════════════════════

_UNITS = {
    "pcs", "pc", "nos", "no", "no.", "kg", "kgs", "g", "gm", "gms", "ltr", "ltrs",
    "l", "ml", "box", "boxes", "set", "sets", "each", "ea", "unit", "units", "mtr",
    "mtrs", "m", "pkt", "pack", "dz", "doz", "bag", "bags", "btl",
    "mt", "mts", "pmt", "qtl", "qtls", "ton", "tons", "tonne", "tonnes", "sqm", "sqft", "rmt", "cft",
}
_CURRENCY_TOKENS = {"rs", "rs.", "inr", "usd", "eur", "euro", "$", "€", "£", "@"}
_PCT_TOKEN = re.compile(r"^\d+(?:[.,]\d+)?%$")
_QTY_UNIT_TOKEN = re.compile(
    r"^(\d+(?:\.\d+)?)(?:" + "|".join(sorted(_UNITS - {"no."}, key=len, reverse=True)) + r")$", re.I)

_TABLE_HEADER_WORDS = re.compile(
    r"\b(description|particulars|item|product|qty|quantity|rate|price|amount|hsn|sac|"
    r"artikel|aantal|prijs|omschrijving|bedrag|d[ée]signation|nombre|montant|p\.u\.|"
    r"beschreibung|menge|zeilenbetrag|pos\.?)\b", re.I)
_TABLE_END = re.compile(
    r"^\W*(sub\s*-?\s*total|subtotaal|total|totaal|grand\s+total|exclusief\s+btw|amount\s+in\s+words|"
    r"tax\s+summary|hsn\s*/?\s*sac\s+summary|c\.?gst|s\.?gst|i\.?gst|round\s*off|terms|bank\s+details|"
    r"somme|gesamt|summe|zwischensumme|output|add\W)", re.I)
_SKIP_START = re.compile(
    r"^\W*(sub\s*-?\s*total|subtotaal|total|totaal|grand|tax|c\.?gst|s\.?gst|i\.?gst|u\.?t\.?gst|gst|vat|"
    r"btw|tva|mwst|discount|round|amount|balance|paid|cash|change|invoice|bill|date|datum|gstin|pan|cin|"
    r"phone|ph|tel|mob|email|ship|due|description|particulars|item\s+(?:description|name|code)|qty|rate|"
    r"hsn|sac|sl\b|s\.?\s*no|page|place|state|a/c|account|ifsc|bank|upi|e-?way|irn|ack|payment|"
    r"artikel|aantal|prijs|omschrijving|bedrag|exclusief|inclusief|montant|somme|rechnung|factuur|facture|"
    r"iban|bic|kvk|siret|swift|output|compensation|cess|tcs|add\W|less\b|central|state/ut)", re.I)


def _is_num(tok):
    return bool(re.fullmatch(r"\d[\d.,]*", tok)) and parse_number(tok) is not None


def _num(tok):
    return parse_number(tok)


def _split_tail(line):
    """
    Split a line into (description tokens, numeric tail tokens).
    The tail is the maximal run of numbers / percentages / units / currency
    marks at the END of the line.
    """
    tokens = line.split()
    tail = []
    while tokens:
        t = tokens[-1]
        tl = t.lower()
        if _is_num(t) or _PCT_TOKEN.match(t) or _QTY_UNIT_TOKEN.match(t):
            tail.append(tokens.pop())
        elif tl in _UNITS or tl in _CURRENCY_TOKENS:
            tail.append(tokens.pop())
        else:
            break
    tail.reverse()
    return tokens, tail


def _match_pair(cand, amount):
    """Find qty, rate in `cand` with qty * rate ~= amount (qty comes first)."""
    tol = max(1.0, 0.01 * amount)
    for j in range(len(cand) - 1, -1, -1):
        for i in range(j - 1, -1, -1):
            if cand[i] > 0 and abs(cand[i] * cand[j] - amount) <= tol:
                q, r = cand[i], cand[j]
                if r == 1.0 and q != 1.0:                        # 49.99 x 1 -> 1 x 49.99
                    q, r = r, q
                return q, r
    return None


def _resolve_columns(nums, raw=None):
    """
    nums: floats (percentages already removed), amount is the LAST value.
    raw : the matching source tokens (used to repair OCR-merged decimals).
    Returns (qty, unit_price, amount); amount is None when the row looks implausible.
    """
    amount = nums[-1]
    cand = nums[:-1]
    if not cand:
        return None, None, amount

    pair = _match_pair(cand, amount)
    if pair:
        return pair[0], pair[1], amount

    # OCR sometimes drops the decimal comma: "399,00" -> "39900". Try /100 repairs.
    if raw:
        for k, tok in enumerate(raw[:-1]):
            if re.fullmatch(r"\d{4,}", tok):
                fixed = list(cand)
                fixed[k] = fixed[k] / 100.0
                pair = _match_pair(fixed, amount)
                if pair:
                    return pair[0], pair[1], amount

    if len(cand) >= 2:                         # qty, rate, [discount/tax cols], amount
        qty, rate = cand[0], cand[1]
    else:                                      # exactly one number besides the amount
        only = cand[0]
        tol = max(1.0, 0.01 * amount)
        if abs(only - amount) <= tol or only != int(only) or only >= 1000:
            qty, rate = None, only             # looks like a rate
        else:
            qty, rate = only, (amount / only if only else None)   # looks like a quantity

    # Sanity: a unit price cannot exceed the line amount when qty >= 1
    if rate is not None and rate > amount * 1.05 and (qty is None or qty >= 1):
        return None, None, None
    return qty, rate, amount


def _fmt_qty(q):
    return "" if q is None else f"{q:g}"


def extract_line_items(text):
    """
    Extract invoice line items.
    * Restricts parsing to the table (header row .. totals row) when a header is found
    * Reads the numeric columns from the right and uses qty x rate = amount
      to decide which number is which, so HSN / GST% / discount columns do not break it
    """
    lines = text.splitlines()

    # Locate the table region
    start, end = 0, len(lines)
    for i, line in enumerate(lines):
        if len(set(w.lower() for w in _TABLE_HEADER_WORDS.findall(line))) >= 2:
            start = i + 1
            for j in range(start, len(lines)):
                if _TABLE_END.match(lines[j]):
                    end = j
                    break
            break

    items = []
    for line in lines[start:end]:
        if not line.strip() or _SKIP_START.match(line):
            continue

        desc_tokens, tail = _split_tail(line.strip())
        if not desc_tokens or not tail:
            continue

        # numeric columns in left-to-right order ("2kg" -> 2; %, units, currency ignored)
        cols = []   # (token, value)
        for t in tail:
            m = _QTY_UNIT_TOKEN.match(t)
            if _is_num(t):
                cols.append((t, _num(t)))
            elif m:
                cols.append((t, float(m.group(1))))
        if len(cols) < 2:
            continue
        values = [t for t, _ in cols]

        # Drop a leading HSN/SAC code (4-8 digit integer) when there are enough columns
        if len(cols) >= 3 and re.fullmatch(r"\d{4,8}", cols[0][0]):
            cols = cols[1:]
        nums = [v for _, v in cols]
        raw = [t for t, _ in cols]

        desc = " ".join(desc_tokens).strip(" :-|")
        qty_hint = None
        pq = re.match(r"^\d{1,3}[.)]?\s+(\d{1,3})\s+(?=[A-Za-z])", desc)   # "1  1  Small Business..." = pos, qty
        if pq:
            qty_hint = float(pq.group(1))
            desc = desc[pq.end():]
        else:
            desc = re.sub(r"^\d{1,3}[.)]?\s+(?=[A-Za-z])", "", desc)       # serial number
        desc = re.sub(r"\s+\d{4,8}$", "", desc)                      # trailing HSN in text part
        if len(desc) < 3 or not re.search(r"[A-Za-z]", desc):
            continue
        if _DATE_LIKE_RE.search(line) and len(nums) < 3:
            continue
        # The amount column normally has decimals; avoid treating "Phone 98765 43210" as an item
        if not _has_decimal(values[-1]) and len(nums) < 3:
            continue

        if (len(nums) == 3 and all(_has_decimal(t) for t in raw)
                and abs(nums[0] + nums[1] - nums[2]) <= 0.02):
            continue                      # "Abonnements  24.99  5.00  29.99" = net / tax / gross summary

        qty, rate, amount = _resolve_columns(nums, raw)
        if amount is None or amount <= 0:
            continue
        if qty is None and qty_hint is not None:
            qty = qty_hint

        items.append({
            "description": desc,
            "quantity": _fmt_qty(qty),
            "unit_price": _fmt(rate) if rate is not None else NA,
            "amount": _fmt(amount),
        })
    return items


# ══════════════════════════════════════════════════════════════════════════════
# Vendor / invoice number
# ══════════════════════════════════════════════════════════════════════════════

_COMPANY_SUFFIX = re.compile(
    r"\b(pvt|private|ltd|limited|llp|inc|corp|co\.?|company|gmbh|ag|b\.?v\.?|n\.?v\.?|s\.?a\.?r\.?l|sas|"
    r"s\.?a\.?|enterprises?|traders?|stores?|industries|solutions|technologies|services|agency|agencies|"
    r"associates|exports?|mart|hotel|restaurant|pharma|medicals?)\.?(?=\W|$)", re.I)
_NOT_VENDOR_LINE = re.compile(
    r"invoice|receipt|gstin|gst\s*no|gst\s*reg|\bpan\b|\bdate\b|\bdatum\b|phone|\bph\b|\btel\b|mobile|"
    r"\bmob\b|e-?mail|@|www\.|http|original|duplicate|triplicate|\bcopy\b|kopie|bill\s+of\s+supply|"
    r"cash\s*memo|bill\s*to|ship\s*to|buyer|customer|\bpage\b|\bseite\b|\bpo\s*box|attn|account|"
    r"hotel\s+details|check\s+in|guest|\bsummary\b|factuur|facture|rechnung|kundennr|klant|adres|address|"
    r"^\W*to\b|^\W*m/s\b|e-?invoice|\birn\b|e-?way|debit\s+memo|\.(?:com|net|org|in|de|nl|fr|io)\b|\border\b|\btotal|\bqty\b|description|please|thank|\bvat\b|\bbtw\b|\btva\b|^\W*tax\b", re.I)
_INVOICE_WORDS = re.compile(r"\b(invoice|receipt|factuur|facture|rechnung|bill)\b\.?", re.I)
_GENERIC_WORDS = {"tax", "copy", "original", "duplicate", "bill", "the", "and"}
_GENERIC_DOMAIN_LABELS = {"www", "mail", "info", "example", "gmail", "yahoo", "outlook", "hotmail",
                          "contact", "support", "com", "net", "org", "co", "in", "de", "nl", "fr",
                          "uk", "io", "http", "https", "email", "fake"}


def _clean_vendor(value):
    value = re.split(r"\s{2,}", value.strip())[0]            # cut at column gap
    value = re.sub(r"\s*(?:GSTIN|GST\s*No|PAN|Ph|Phone|Mob|Email)\b.*$", "", value, flags=re.I)
    value = value.strip(" :-|,")
    if not re.search(r"(?:\b[A-Za-z]\.[A-Za-z]|\b(?:ltd|inc|co|corp|pvt|llp))\.$", value, re.I):
        value = value.rstrip(".")
    return value


def _norm_alnum(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _domain_names(text):
    """Company-ish names hidden in URLs / e-mail domains: 'www.azure-interior.com' -> 'azureinterior'."""
    names = set()
    hosts = re.findall(r"@([\w-]+(?:\.[\w-]+)+)", text)
    hosts += re.findall(r"(?:https?://|www\.)([\w-]+(?:\.[\w-]+)+)", text, re.I)
    hosts += re.findall(r"\b((?:[a-z0-9-]+\.)+(?:com|net|org|in|de|nl|fr|co\.uk|io))\b", text, re.I)
    for host in hosts:
        for label in host.lower().split("."):
            n = _norm_alnum(label)
            if len(n) >= 5 and label not in _GENERIC_DOMAIN_LABELS:
                names.add(n)
    return names


def _vendor_candidates(text, max_lines=12):
    cands = []
    lines = [l.strip() for l in text.splitlines() if l.strip()][:max_lines]
    for pos, line in enumerate(lines):
        if pos > 0 and re.search(r"bill(?:ed)?\s*to|ship(?:ped)?\s*to|sold\s*to|customer", line, re.I):
            break
        for cell in re.split(r"\s{2,}| - |\s\|\s", line):
            cand = _clean_vendor(cell)
            if not cand:
                continue
            if (_INVOICE_WORDS.search(cand) and not re.search(r"[\d:]", cand)):
                stripped = _clean_vendor(_INVOICE_WORDS.sub(" ", cand))        # "Amazon Web Services Invoice"
                if (len(re.findall(rf"{_WORD}", stripped)) >= 4
                        and stripped.lower() not in _GENERIC_WORDS):
                    cand = stripped
            if (len(cand) >= 3
                    and len(cand.split()) <= 7
                    and re.search(rf"{_WORD}{{3,}}", cand)
                    and not _NOT_VENDOR_LINE.search(cand)
                    and sum(c.isdigit() for c in cand) <= len(cand) // 3
                    and cand not in cands):
                cands.append(cand)
    return cands


def extract_vendor(text):
    # 1. Labelled vendor (label must start the line, so "Date from: ..." is ignored)
    m = re.search(
        r"^\W*(?:(?:seller|vendor|supplier|company|firm)\s*name|seller|vendor|supplier|billed\s+by|bill\s+from|sold\s+by|from)"
        r"\b\s*[:\-]\s*(.+)$", text, re.I | re.M)
    if m:
        cand = _clean_vendor(m.group(1))
        if len(cand) >= 3 and re.search(r"[A-Za-z]{2,}", cand):
            return cand

    m = re.search(r"^\W*sold\s*by\s*[:\-]?\s*(\S.*)$", text, re.I | re.M)
    if m:
        cand = _clean_vendor(m.group(1))
        if len(cand) >= 3 and re.search(r"[A-Za-z]{2,}", cand):
            return cand

    # 1b. Signature block: "For, VASUKI GLOBAL INDUSTRIES LIMITED" (always the issuing company)
    for line in text.splitlines():
        for cell in re.split(r"\s{2,}", line.strip()):
            m = re.match(r"^for\W+(\S.+)$", cell.strip(), re.I)
            if m:
                cand = _clean_vendor(m.group(1))
                if (len(cand.split()) >= 2 and _COMPANY_SUFFIX.search(cand)
                        and not _NOT_VENDOR_LINE.search(cand)):
                    return cand

    # 2. Payee: "All payments to be made in favor of <Company>"
    m = re.search(r"(?:in\s+favou?r\s+of|payable\s+to|titulaire\s+du\s+compte|account\s+holder|kontoinhaber|cheques?\s+(?:to|in\s+favou?r\s+of))\s*[:\-]?\s*(.+)",
                  text, re.I)
    if m:
        cand = _clean_vendor(m.group(1))
        if len(cand) >= 3 and re.search(r"[A-Za-z]{3,}", cand) and not _NOT_VENDOR_LINE.search(cand):
            return cand

    # 3. Header block heuristics
    cands = _vendor_candidates(text)
    if not cands:
        return NA

    # 3a. A candidate that matches the company's own web/e-mail domain is the strongest signal
    domains = _domain_names(text)
    for cand in cands:
        n = _norm_alnum(cand)
        for d in domains:
            if (len(d) >= 5 and d in n) or (len(n) >= 5 and n in d) or SequenceMatcher(None, n, d).ratio() >= 0.85:
                return cand

    # 3b. A candidate that looks like a company name (Ltd, Pvt, GmbH, B.V., ...)
    for cand in cands[:6]:
        if _COMPANY_SUFFIX.search(cand) and cand[0].isupper():      # not a tagline like "fictional company"
            return cand
    return cands[0]


def extract_invoice_number(text):
    # the token must contain at least one digit (so "Invoice No: Date" is not captured)
    token = r"(?=[A-Z0-9/_\-]*\d)([A-Z0-9][A-Z0-9/_\-]*)"
    labels = r"(?:inv(?:oice)?|factuur|facture|rechnung(?:s)?)\.?"
    number_word = r"(?:nummer|num[ée]ro|number|num|nr|no|n[°º]|id|#)(?![A-Za-z])\.?"
    sep = r"[\s:#.\-]*"

    def has_digit(v):
        return bool(re.search(r"\d", v)) and len(v) >= 3

    # 1. explicit invoice labels
    value = find_value([
        rf"\b{labels}\s*{number_word}{sep}{token}",
        rf"\binvoice\s*[:#]{sep}{token}",
    ], text)
    if value != NA:
        return value.strip("-/_.")

    # 2. labels in one row, values in the next row (Tally / GST layouts)
    val = _stacked_value(
        r"(?:inv(?:oice)?|factuur|facture|rechnung)\s*(?:no|nr|nummer|number|num)?\.?", text, has_digit)
    if val:
        return val.strip("-/_.#: ")

    # 3. other labels - but never an E-way bill number
    value = find_value([
        rf"(?<!way)(?<!way\s)\b(?:bill|receipt|memo|ref(?:erence)?)\s*{number_word}{sep}{token}",
        rf"\bdocument\s*(?:no\.?|number|#|:){sep}{token}",
    ], text)
    if value != NA:
        return value.strip("-/_.")

    # 4. "Invoice INV/2023/03/0008"
    m = re.search(rf"\binvoice\s+(?=[A-Z0-9/_\-]{{4,}})(?=[A-Z0-9/_\-]*\d){token}", text, re.I)
    if m:
        return m.group(1).strip("-/_.")

    # 5. Receipts without an invoice number: fall back to the booking / order reference
    value = find_value([rf"\bbooking\s*(?:id|no|number)\b{sep}{token}"], text)
    if value == NA:
        value = _stacked_value(r"booking\s*(?:id|no|number)", text, has_digit) or NA
    return value.strip("-/_.#: ") if value != NA else NA


# ══════════════════════════════════════════════════════════════════════════════
# Validation
# ══════════════════════════════════════════════════════════════════════════════

def validate(data):
    """Return a list of warning strings; an empty list means the result looks consistent."""
    warnings = []
    for key, label in (("invoice_number", "invoice number"),
                       ("invoice_date", "invoice date"),
                       ("total", "total")):
        if data.get(key) in (NA, "", None):
            warnings.append(f"missing {label}")

    sub, tax, total = (_to_float(data.get(k)) for k in ("subtotal", "tax", "total"))
    other = _to_float(data.get("other_charges")) or 0.0       # CESS + TCS + round off
    if None not in (sub, tax, total):
        if abs(sub + tax + other - total) > max(1.0, 0.005 * total):
            extra = f" + other charges ({other:.2f})" if other else ""
            warnings.append(f"subtotal + tax{extra} ({sub + tax + other:.2f}) != total ({total:.2f})")

    items = data.get("line_items") or []
    if items and sub is not None:
        items_sum = sum(_to_float(i["amount"]) or 0 for i in items)
        if (abs(items_sum - sub) > max(2.0, 0.02 * sub)
                and (total is None or abs(items_sum - total) > max(2.0, 0.02 * total))):
            warnings.append(f"line items sum ({items_sum:.2f}) != subtotal ({sub:.2f})")
    return warnings


# ══════════════════════════════════════════════════════════════════════════════
# Main entry point
# ══════════════════════════════════════════════════════════════════════════════

def _same_invoice_no(a, b):
    a, b = re.sub(r"[^A-Z0-9]", "", a.upper()), re.sub(r"[^A-Z0-9]", "", b.upper())
    return bool(a and b) and (a == b or a in b or b in a)


def split_into_invoices(pages):
    """
    pages: list of page texts (one string per PDF page / image).
    Returns a list of texts, ONE PER INVOICE. A page starts a new invoice only when it
    carries its OWN invoice number that differs from the current invoice's number.
    Continuation pages (page 2 of the same invoice, e-Way bill printouts, T&C pages)
    have the same number or none, and are appended to the current invoice.
    """
    groups, current, current_no = [], None, None
    for page in pages:
        if not page or not page.strip():
            continue
        number = extract_invoice_number(normalize_text(page))
        if (current is not None and number != NA and current_no is not None
                and not _same_invoice_no(number, current_no)):
            groups.append(current)
            current, current_no = page, number
            continue
        current = page if current is None else current + "\n" + page
        if current_no is None and number != NA:
            current_no = number
    if current is not None:
        groups.append(current)
    return groups or [""]


_ATTACHMENT_START = re.compile(
    r"^\W*(?:e-?\s*way\s*bill\W*(?:e-?\s*way\s*bill\W*)?|1\.\s*e-?\s*way\s*bill\s+details.*)$", re.I)


def strip_attachments(text):
    """
    GST invoices often carry an e-Way bill printout as page 2 that repeats every
    tax / cess figure. Cut the text at that heading so nothing is counted twice.
    """
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if i >= 5 and _ATTACHMENT_START.match(line.strip()):
            return "\n".join(lines[:i])
    return text


def parse_invoice(text):
    """Extract structured invoice information from OCR text."""
    text = strip_attachments(normalize_text(text))
    warnings = []

    vendor_name = extract_vendor(text)
    invoice_number = extract_invoice_number(text)
    invoice_date = extract_date(text)

    subtotal = extract_labeled_amount([
        r"@sub\s*-?\s*total",
        r"total\s*(?:amount\s*)?before\s*tax",
        r"amount\s*before\s*(?:gst|tax|vat)",
        r"exclusief\s*btw",
        r"subtotaal",
        r"total\s*h\.?t\.?",
        r"montant\s*h\.?t\.?",
        r"price\s*net",
        r"zwischensumme",
        r"netto(?:betrag|summe)?",
        r"@(?:total\s*)?taxable\s*(?:value|amount)",
        r"assessable\s*value",
        r"net\s*amount",
    ], text)

    tax = extract_tax(text)
    other = extract_other_charges(text)

    # Total: final payable amount first; avoid "Total Qty", "Total Amount Before Tax", etc.
    generic_total = (r"tota(?:a?l)(?!\s*(?:qty|quantity|items?|tax|gst|cgst|sgst|igst|vat|discount|"
                     r"taxable|in\s+words|\(in\s+words|amount\s+before|savings|h\.?t\b))")
    total = extract_labeled_amount([
        r"grand\s*total",
        r"invoice\s*total",
        r"net\s*total",
        r"total\s*payable",
        r"net\s*payable",
        r"amount\s*payable",
        r"total\s*amount\s*(?:due|payable)",
        r"total\s*ttc",
        r"total\s*for\s*this\s*invoice",
        r"@factuur\s*totaal(?:\s*eur)?",
        r"somme\s*[àa]\s*payer",
        r"montant\s*[àa]\s*payer",
        r"(?:rechnungs|gesamt)(?:betrag|summe)",
        r"endbetrag",
        r"total\s*amount(?!\s*(?:before|excl|without|in\s+words|\(in\s+words))",
        generic_total,
        r"@totaa?l(?!\s*(?:qty|quantity|items?|tax|btw|h\.?t\b))",
        r"balance\s*due",
        r"amount\s*due",
    ], text, allow_zero=False, max_for=(generic_total,))

    items = extract_line_items(text)

    # "Total  <net>  <tax>  <gross>" rows fill whatever is still missing
    row = extract_totals_row(text)
    if row:
        if subtotal == NA:
            subtotal = _fmt(row[0])
        if tax == NA:
            tax = _fmt(row[1])
        if total == NA:
            total = _fmt(row[2])

    s, t, g = _to_float(subtotal), _to_float(tax), _to_float(total)
    tol = max(1.0, 0.005 * (g or 0))

    # Subtotal still missing: the 'Total' printed before the tax block, else the line-item sum
    # (accepted only when it reconciles with tax + other charges and the grand total)
    if s is None and g is not None:
        pre = _pre_tax_total(text, g)
        items_sum = sum(_to_float(i["amount"]) or 0 for i in items)
        if pre:
            subtotal = _fmt(pre)
        elif items and t is not None and abs(items_sum + t + other - g) <= tol:
            subtotal = _fmt(items_sum)
        s = _to_float(subtotal)

    # Derive a missing figure from the other two (flagged so it can be reviewed)
    if t is None and s is not None and g is not None and g - s - other >= 0:
        tax = _fmt(g - s - other)
        if g - s - other > 0.5:
            warnings.append("tax derived as total - subtotal - other charges")
    elif s is None and t is not None and g is not None and g - t - other >= 0:
        subtotal = _fmt(g - t - other)
        warnings.append("subtotal derived as total - tax - other charges")
    elif g is None and s is not None and t is not None:
        total = _fmt(s + t + other)
        warnings.append("total derived as subtotal + tax + other charges")

    data = {
        "vendor_name": vendor_name,
        "invoice_number": invoice_number,
        "invoice_date": invoice_date,
        "subtotal": subtotal,
        "tax": tax,
        "total": total,
        "other_charges": _fmt(other),
        "line_items": items,
    }

    warnings.extend(validate(data))
    data["warnings"] = warnings
    data["needs_review"] = bool(warnings)
    return data
