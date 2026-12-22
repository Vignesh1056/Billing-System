# invoice_scanner/llm_extractor.py
# Local-LLM fallback for invoice extraction using Ollama.
#
# Pipeline:
#   extract_text (OCR)  ->  parse_invoice (regex)  ->  is_good_enough?
#       yes -> return as-is  (method="regex")
#       no  -> llm_extract -> ground_check -> merge -> validate
#                          -> return        (method="regex+llm" or "llm")
#
# Configuration (override via environment variables):
#   OLLAMA_URL     default: http://localhost:11434
#   OLLAMA_MODEL   default: qwen2.5:3b-instruct
#   OLLAMA_TIMEOUT default: 120  (seconds)

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import unicodedata
from typing import Any

import requests

from Invoice_scanner.regex_parser import (
    validate, normalize_text, normalize_date, parse_number,
    _to_float, _fmt, _month_number, _AMOUNT_RE, _DATE_VALUE, NA,
)

logger = logging.getLogger(__name__)

# ── Configuration ──────────────────────────────────────────────────────────────
OLLAMA_URL     = os.getenv("OLLAMA_URL",     "http://localhost:11434")
OLLAMA_MODEL   = os.getenv("OLLAMA_MODEL",   "qwen2.5:3b-instruct")
OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "4096"))      # prompt + answer window
OLLAMA_NUM_PREDICT_HEADER = int(os.getenv("OLLAMA_NUM_PREDICT_HEADER", "350"))   # header fields only
OLLAMA_NUM_PREDICT_ITEMS  = int(os.getenv("OLLAMA_NUM_PREDICT_ITEMS",  "1200"))  # header + line items

# Text truncation limits (chars) to keep the prompt within the model's context
_HEAD_CHARS = 6000
_TAIL_CHARS = 2000

# ── JSON schema sent to Ollama via the `format` field ─────────────────────────
_SCHEMA = {
    "type": "object",
    "properties": {
        "vendor_name":     {"type": ["string", "null"]},
        "invoice_number":  {"type": ["string", "null"]},
        "invoice_date":    {"type": ["string", "null"],
                            "description": "YYYY-MM-DD or null"},
        "subtotal":        {"type": ["number", "null"]},
        "tax":             {"type": ["number", "null"]},
        "total":           {"type": ["number", "null"]},
        "currency":        {"type": ["string", "null"]},
        "line_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "quantity":    {"type": ["number", "null"]},
                    "unit_price":  {"type": ["number", "null"]},
                    "amount":      {"type": ["number", "null"]},
                },
            },
        },
    },
    "required": ["vendor_name", "invoice_number", "invoice_date",
                 "subtotal", "tax", "total", "currency", "line_items"],
}

_SYSTEM_PROMPT = (
    "You are an invoice data extraction engine. "
    "Extract the requested fields from the invoice text below. "
    "Rules:\n"
    "- Copy values EXACTLY as written in the text.\n"
    "- Use null when a field is not present — never guess or calculate.\n"
    "- The VENDOR is the party that ISSUED the invoice (seller/supplier), "
    "  NOT the customer or bill-to party.\n"
    "- invoice_date must be in YYYY-MM-DD format or null.\n"
    "- subtotal, tax, total must be plain numbers (no currency symbols).\n"
    "- Ignore customer / bill-to / ship-to details.\n"
    "- Return valid JSON only, no explanation.\n"
    "\n"
    "Field glossary (labels may be English, Dutch, French or German):\n"
    "- invoice_number: Invoice No, Factuur / Factuurnummer, Facture n°, Rechnungsnr. "
    "NOT: Order / Ordernummer, Klant / Klantnummer, PO Number, Account number, "
    "Booking ID (use Booking ID only if no invoice number exists anywhere).\n"
    "- subtotal (before tax): Subtotal, Exclusief BTW, Total HT, Netto, Taxable value.\n"
    "- tax: VAT, BTW, TVA, MwSt, GST (add CGST + SGST together).\n"
    "- total (payable, tax included): Grand Total, Totaal, Total TTC, Total EUR, "
    "Rechnungsbetrag. It must be greater than 0.\n"
    "- Labels and values may sit on different lines (header row, then value row): "
    "match them by column position."
)


# ══════════════════════════════════════════════════════════════════════════════
# is_good_enough
# ══════════════════════════════════════════════════════════════════════════════

def is_good_enough(result: dict) -> bool:
    """
    Return True when the regex result is complete and internally consistent.
    The LLM is triggered ONLY by hard problems (missing key field, impossible
    value, or subtotal + tax != total). Soft warnings such as "line items sum
    differs" or "subtotal derived" do NOT trigger it - they stay in `warnings`
    and `needs_review` but do not cost 20-40 s of LLM time.
    """
    for key in ("invoice_number", "invoice_date", "total"):
        if result.get(key) in (NA, "", None):
            logger.debug("is_good_enough=False: missing %s", key)
            return False

    total = _to_float(result.get("total"))
    if total is None or total <= 0:
        logger.debug("is_good_enough=False: total <= 0")
        return False

    date = str(result.get("invoice_date"))
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) and not 1990 <= int(date[:4]) <= 2100:
        logger.debug("is_good_enough=False: implausible year in %s", date)
        return False

    sub = _to_float(result.get("subtotal"))
    tax = _to_float(result.get("tax"))
    other = _to_float(result.get("other_charges")) or 0.0      # CESS + TCS + round off (GST invoices)
    if None not in (sub, tax):
        if abs(sub + tax + other - total) > max(1.0, 0.005 * total):
            logger.debug("is_good_enough=False: subtotal+tax+other=%.2f != total=%.2f",
                         sub + tax + other, total)
            return False

    return True


# ══════════════════════════════════════════════════════════════════════════════
# llm_extract
# ══════════════════════════════════════════════════════════════════════════════

# Same schema without line_items: far fewer tokens to generate (the slow part on CPU)
_SCHEMA_HEADER = {
    **_SCHEMA,
    "properties": {k: v for k, v in _SCHEMA["properties"].items() if k != "line_items"},
    "required": [k for k in _SCHEMA["required"] if k != "line_items"],
}


def _truncate(text: str) -> str:
    """Keep the first HEAD_CHARS and last TAIL_CHARS to stay within context."""
    if len(text) <= _HEAD_CHARS + _TAIL_CHARS:
        return text
    return text[:_HEAD_CHARS] + "\n...[truncated]...\n" + text[-_TAIL_CHARS:]


def llm_extract(text: str, want_items: bool = True) -> dict | None:
    """
    Call Ollama with the invoice text and return a parsed dict, or None on failure.
    Temperature=0 for deterministic output; stream=False for a single response.
    want_items=False asks for the header fields only (vendor, number, date, totals),
    which is much faster on CPU because the model has to write far fewer tokens.
    """
    system = _SYSTEM_PROMPT
    if not want_items:
        system += "\nDo NOT extract line items; return only the header fields."
    payload = {
        "model":  OLLAMA_MODEL,
        "stream": False,
        "options": {
            "temperature": 0,
            "num_ctx":     OLLAMA_NUM_CTX,
            "num_predict": OLLAMA_NUM_PREDICT_ITEMS if want_items else OLLAMA_NUM_PREDICT_HEADER,
        },
        "format": _SCHEMA if want_items else _SCHEMA_HEADER,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user",   "content": _truncate(text)},
        ],
    }

    try:
        resp = requests.post(
            f"{OLLAMA_URL}/api/chat",
            json=payload,
            timeout=OLLAMA_TIMEOUT,
        )
        resp.raise_for_status()
    except requests.exceptions.ConnectionError:
        logger.warning("Ollama not reachable at %s — skipping LLM", OLLAMA_URL)
        return None
    except requests.exceptions.Timeout:
        logger.warning("Ollama timed out after %ds — skipping LLM", OLLAMA_TIMEOUT)
        return None
    except requests.exceptions.RequestException as exc:
        logger.warning("Ollama request failed: %s — skipping LLM", exc)
        return None

    try:
        raw_json = resp.json()["message"]["content"]
        return json.loads(raw_json)
    except (KeyError, json.JSONDecodeError, ValueError) as exc:
        logger.warning("Could not parse Ollama response: %s", exc)
        return None


# ══════════════════════════════════════════════════════════════════════════════
# ground_check  (anti-hallucination)
# ══════════════════════════════════════════════════════════════════════════════

def _digits_only(value: Any) -> str:
    """Strip everything except digits from a value."""
    return re.sub(r"\D", "", str(value))


def _amounts_in_text(text: str) -> set:
    """Every number that appears in the text, parsed (1,180.00 / 1.180,00 / 56,02 all work)."""
    found = set()
    for tok in _AMOUNT_RE.findall(normalize_text(text)):
        val = parse_number(tok)
        if val is not None:
            found.add(round(val, 2))
    return found


def _amount_in_text(value: Any, text: str, _cache: dict = {}) -> bool:
    """Accept a numeric value only if the SAME number appears in the OCR text."""
    try:
        num = round(float(value), 2)
    except (TypeError, ValueError):
        return False
    key = id(text), len(text)
    if key not in _cache:
        _cache.clear()
        _cache[key] = _amounts_in_text(text)
    return num in _cache[key]


def _vendor_in_text(vendor: str, text: str) -> bool:
    """
    Accept vendor name if >= 80% of its characters match a line or fragment
    in the OCR text (difflib ratio).
    """
    if not vendor:
        return False
    vendor_norm = unicodedata.normalize("NFKD", vendor).lower()
    for line in text.splitlines():
        line_norm = unicodedata.normalize("NFKD", line).lower()
        ratio = difflib.SequenceMatcher(None, vendor_norm, line_norm).ratio()
        if ratio >= 0.80:
            return True
        # Also check sub-fragments (vendor may be part of a longer line)
        if vendor_norm in line_norm:
            return True
    return False


def _date_in_text(date_str: str, text: str) -> bool:
    """
    Accept a YYYY-MM-DD date if the text contains that date in ANY format
    ("August 3 , 2014", "03/20/2023", "8-9-2022", "7. Mai 2014", ...).
    Fallback for glued OCR ("August3.2014"): year, day and month (number or name)
    all appear on the same line.
    """
    if not date_str or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
        return False
    for m in re.finditer(_DATE_VALUE, text, re.I):
        if normalize_date(m.group(1)) == date_str:
            return True

    year, month, day = date_str.split("-")
    d, mo = int(day), int(month)
    for line in text.splitlines():
        if year not in line:
            continue
        has_day = re.search(rf"(?<!\d)0?{d}(?!\d)", line.replace(year, " "))
        has_month = (re.search(rf"(?<!\d)0?{mo}(?!\d)", line.replace(year, " "))
                     or any(_month_number(w) == mo for w in re.findall(r"[^\W\d_]{3,12}", line)))
        if has_day and has_month:
            return True

    # Handwritten dates are often read as a single digit run, e.g. 28022024.
    digits = _digits_only(text)
    if year in digits and (str(d) in digits or f"{d:02d}" in digits) \
            and (str(mo) in digits or f"{mo:02d}" in digits):
        return True
    return False


def ground_check(llm_result: dict, text: str, known_total: Any = None,
                 known_other: Any = 0.0) -> tuple[dict, list[str]]:
    """
    Verify every LLM field against the OCR text.
    Fields that cannot be verified are set to None and recorded in warnings.
    known_total / known_other: a total (and CESS+TCS+round-off) already trusted from the
    regex stage, used for the arithmetic check below.
    Returns (verified_dict, warnings).
    """
    verified  = dict(llm_result)
    warnings: list[str] = []

    # Numeric fields
    for field in ("subtotal", "tax", "total"):
        val = llm_result.get(field)
        if val is None:
            continue
        if field == "total" and _to_float(val) is not None and _to_float(val) <= 0:
            warnings.append(f"LLM total '{val}' is not positive — rejected")
            verified[field] = None
        elif not _amount_in_text(val, text):
            # LLM hallucinated this number — reject it
            warnings.append(f"LLM {field} '{val}' not found in text — rejected")
            verified[field] = None

    # Arithmetic grounding: on blurry scans the printed subtotal / tax may be unreadable
    # ("s.125,00000"). If the LLM's subtotal + tax (+ other charges) equals a total that IS
    # grounded, a pair that adds up exactly cannot be a coincidence, so accept both.
    s_raw, x_raw = _to_float(llm_result.get("subtotal")), _to_float(llm_result.get("tax"))
    t_ref = _to_float(verified.get("total")) or _to_float(known_total)
    other = _to_float(known_other) or 0.0
    if (None not in (s_raw, x_raw) and t_ref and t_ref > 0 and s_raw > 0
            and (verified.get("subtotal") is None or verified.get("tax") is None)
            and abs(s_raw + x_raw + other - t_ref) <= max(1.0, 0.002 * t_ref)):
        for field in ("subtotal", "tax"):
            if verified.get(field) is None:
                verified[field] = llm_result[field]
        warnings = [w for w in warnings
                    if not (w.startswith("LLM subtotal '") or w.startswith("LLM tax '"))]
        warnings.append("LLM subtotal/tax accepted because they add up to the total")

    # Invoice number: exact string must appear in text
    inv_no = llm_result.get("invoice_number")
    if inv_no and str(inv_no).strip() not in text:
        warnings.append(f"LLM invoice_number '{inv_no}' not found in text — rejected")
        verified["invoice_number"] = None

    # Vendor name: fuzzy match >= 80%
    vendor = llm_result.get("vendor_name")
    if vendor and not _vendor_in_text(vendor, text):
        warnings.append(f"LLM vendor_name '{vendor}' not found in text — rejected")
        verified["vendor_name"] = None

    # Invoice date: day + month + year must appear near a date pattern
    date_val = llm_result.get("invoice_date")
    if date_val and not _date_in_text(date_val, text):
        warnings.append(f"LLM invoice_date '{date_val}' not found in text — rejected")
        verified["invoice_date"] = None

    # Line items: verify each item's amount
    items_out = []
    for item in llm_result.get("line_items") or []:
        amt = item.get("amount")
        if amt is None or _amount_in_text(amt, text):
            items_out.append(item)
        else:
            warnings.append(
                f"LLM line item amount '{amt}' not found in text — item dropped")
    verified["line_items"] = items_out

    return verified, warnings


# ══════════════════════════════════════════════════════════════════════════════
# merge
# ══════════════════════════════════════════════════════════════════════════════

def _is_valid(value: Any) -> bool:
    """A regex value is considered valid when it is not N/A / None / empty."""
    return value not in (NA, "", None)


def _llm_str(value: Any) -> str | None:
    """Convert an LLM value (may be number or string) to a string amount."""
    if value is None:
        return None
    try:
        return _fmt(float(value))
    except (TypeError, ValueError):
        s = str(value).strip()
        return s if s else None


def merge(regex_result: dict, llm_verified: dict) -> tuple[dict, list[str], list[str]]:
    """
    Merge regex and verified-LLM results.

    Rules (in priority order):
    1. Keep regex value when it is not N/A and passes validation.
    2. Otherwise take the verified LLM value.
    3. If regex and LLM disagree on total or invoice_number, prefer the one
       that makes subtotal + tax == total hold; if neither does, keep regex
       and add a warning.
    4. line_items: use LLM items only when regex found none OR their sum
       disagrees with subtotal/total while LLM items agree.

    Returns (merged_dict, warnings, llm_fields_used).
    """
    merged:     dict      = {}
    warnings:   list[str] = []
    llm_fields: list[str] = []

    # ── scalar fields ──────────────────────────────────────────────────────────
    for field in ("vendor_name", "invoice_number", "invoice_date"):
        regex_val = regex_result.get(field)
        llm_val   = llm_verified.get(field)

        if _is_valid(regex_val):
            # Regex has a value — keep it; LLM must not overwrite
            merged[field] = regex_val
        elif llm_val:
            # Regex missed it, LLM found it
            merged[field] = str(llm_val).strip()
            llm_fields.append(field)
        else:
            merged[field] = NA

    # ── numeric fields with conflict resolution ────────────────────────────────
    for field in ("subtotal", "tax", "total"):
        regex_val = regex_result.get(field)
        llm_val   = _llm_str(llm_verified.get(field))

        if _is_valid(regex_val):
            merged[field] = regex_val
        elif llm_val:
            merged[field] = llm_val
            llm_fields.append(field)
        else:
            merged[field] = NA

    merged["other_charges"] = regex_result.get("other_charges", "0.00")

    # Conflict check on total: if both exist and disagree, pick the one that
    # satisfies subtotal + tax == total; otherwise keep regex.
    r_total = _to_float(regex_result.get("total"))
    l_total = _to_float(_llm_str(llm_verified.get("total")))
    sub     = _to_float(merged.get("subtotal"))
    tax     = _to_float(merged.get("tax"))
    other   = _to_float(merged.get("other_charges")) or 0.0      # CESS + TCS + round off

    if (r_total and l_total and abs(r_total - l_total) > 0.02
            and sub is not None and tax is not None):
        tol = max(1.0, 0.005 * max(r_total, l_total))
        regex_ok = abs(sub + tax + other - r_total) <= tol
        llm_ok   = abs(sub + tax + other - l_total) <= tol
        if llm_ok and not regex_ok:
            # LLM total makes the equation balance — prefer it
            merged["total"] = _fmt(l_total)
            if "total" not in llm_fields:
                llm_fields.append("total")
            warnings.append(
                f"total: LLM value {l_total} preferred over regex {r_total} "
                f"(subtotal+tax+other={sub+tax+other:.2f})")
        elif not regex_ok and not llm_ok:
            warnings.append(
                f"total: regex={r_total} and LLM={l_total} both fail "
                f"subtotal+tax check — keeping regex value")

    # The regex pair may be half right (e.g. subtotal taken from the wrong line). If the merged
    # pair does not add up but the verified LLM pair does, the LLM pair wins: an exact match
    # on the total cannot be a coincidence.
    tot   = _to_float(merged.get("total"))
    l_sub = _to_float(_llm_str(llm_verified.get("subtotal")))
    l_tax = _to_float(_llm_str(llm_verified.get("tax")))
    sub   = _to_float(merged.get("subtotal"))
    tax   = _to_float(merged.get("tax"))
    if tot and tot > 0 and None not in (l_sub, l_tax) and l_sub > 0:
        tol = max(1.0, 0.005 * tot)
        merged_ok = None not in (sub, tax) and abs(sub + tax + other - tot) <= tol
        if not merged_ok and abs(l_sub + l_tax + other - tot) <= tol:
            merged["subtotal"], merged["tax"] = _fmt(l_sub), _fmt(l_tax)
            for f in ("subtotal", "tax"):
                if f not in llm_fields:
                    llm_fields.append(f)
            warnings.append("subtotal/tax: LLM pair preferred (adds up to the total)")

    # Same conflict check for invoice_number (rare but possible)
    r_inv = regex_result.get("invoice_number")
    l_inv = llm_verified.get("invoice_number")
    if (_is_valid(r_inv) and l_inv and str(l_inv).strip() != str(r_inv).strip()):
        warnings.append(
            f"invoice_number: regex='{r_inv}' vs LLM='{l_inv}' — keeping regex value")

    # ── line items ─────────────────────────────────────────────────────────────
    regex_items = regex_result.get("line_items") or []
    llm_items   = llm_verified.get("line_items") or []

    def _items_sum(items):
        return sum(_to_float(i.get("amount")) or 0 for i in items)

    def _items_agree(items, reference):
        if reference is None or not items:
            return False
        s = _items_sum(items)
        return abs(s - reference) <= max(2.0, 0.02 * reference)

    ref = _to_float(merged.get("subtotal")) or _to_float(merged.get("total"))

    if not regex_items and llm_items:
        # Regex found nothing — use LLM items
        merged["line_items"] = _normalise_llm_items(llm_items)
        llm_fields.append("line_items")
    elif regex_items and llm_items and ref is not None:
        regex_agrees = _items_agree(regex_items, ref)
        llm_agrees   = _items_agree(llm_items,   ref)
        if llm_agrees and not regex_agrees:
            # LLM items sum matches subtotal/total; regex items do not
            merged["line_items"] = _normalise_llm_items(llm_items)
            llm_fields.append("line_items")
            warnings.append("line_items: LLM items preferred (sum matches subtotal/total)")
        else:
            merged["line_items"] = regex_items
    else:
        merged["line_items"] = regex_items

    return merged, warnings, llm_fields


def repair_totals(merged: dict, text: str) -> list[str]:
    """
    If subtotal + tax != total, try to repair it with a number that is really
    in the OCR text: first subtotal := total - tax, then tax := total - subtotal.
    (coolblue: 593.36 = 717.97 - 124.61 is printed on the invoice.)
    Mutates `merged`; returns warnings describing what was changed.
    """
    sub, tax, tot = (_to_float(merged.get(k)) for k in ("subtotal", "tax", "total"))
    other = _to_float(merged.get("other_charges")) or 0.0
    if tot is None and sub is not None and tax is not None:
        merged["total"] = _fmt(sub + tax + other)
        return [f"total derived as subtotal + tax + other charges ({sub + tax + other:.2f})"]
    if None in (sub, tax, tot) or tot <= 0:
        return []
    if abs(sub + tax + other - tot) <= max(1.0, 0.005 * tot):
        return []

    cand = round(tot - tax - other, 2)
    if cand > 0 and _amount_in_text(cand, text):
        merged["subtotal"] = _fmt(cand)
        return [f"subtotal repaired: {sub:.2f} -> {cand:.2f} (= total - tax, found in text)"]
    cand = round(tot - sub - other, 2)
    if cand >= 0 and _amount_in_text(cand, text):
        merged["tax"] = _fmt(cand)
        return [f"tax repaired: {tax:.2f} -> {cand:.2f} (= total - subtotal, found in text)"]
    return []


def _normalise_llm_items(items: list) -> list:
    """Convert LLM line items (numbers) to the string format used by regex_parser."""
    out = []
    for item in items:
        qty = item.get("quantity")
        up  = item.get("unit_price")
        amt = item.get("amount")
        out.append({
            "description": str(item.get("description") or "").strip(),
            "quantity":    _fmt(float(qty)) if qty is not None else "",
            "unit_price":  _fmt(float(up))  if up  is not None else NA,
            "amount":      _fmt(float(amt)) if amt is not None else NA,
        })
    return out


# ══════════════════════════════════════════════════════════════════════════════
# process_invoice  (main entry point)
# ══════════════════════════════════════════════════════════════════════════════

def process_invoice(text: str, regex_result: dict) -> dict:
    """
    Run the full pipeline on already-extracted OCR text + regex result.

    Returns a dict that satisfies the output contract:
        method        : "regex" | "regex+llm" | "llm"
        needs_review  : bool
        warnings      : list[str]
        llm_fields    : list[str]   (fields that came from the LLM)
        + all invoice fields
    """
    # ── Fast path: regex result is good enough ─────────────────────────────────
    if is_good_enough(regex_result):
        logger.info("Regex result is good enough — skipping LLM")
        return {
            **regex_result,
            "method":     "regex",
            "llm_fields": [],
        }

    logger.info("Regex result needs improvement — calling LLM (%s)", OLLAMA_MODEL)

    # ── LLM extraction ─────────────────────────────────────────────────────────
    regex_items = regex_result.get("line_items") or []
    want_items = (not regex_items) or any("line items sum" in w
                                          for w in (regex_result.get("warnings") or []))
    llm_raw = llm_extract(text, want_items=want_items)

    if llm_raw is None:
        # Ollama is down or timed out — fall back to regex result with a warning
        logger.warning("LLM unavailable — falling back to regex result")
        result = dict(regex_result)
        result.setdefault("warnings", [])
        result["warnings"].append("LLM unavailable — result is regex-only")
        result["needs_review"] = True
        result["method"]       = "regex"
        result["llm_fields"]   = []
        return result

    # ── Ground check (anti-hallucination) ──────────────────────────────────────
    llm_verified, gc_warnings = ground_check(
        llm_raw, text,
        known_total=regex_result.get("total"),
        known_other=regex_result.get("other_charges"))
    if gc_warnings:
        logger.info("ground_check rejected: %s", gc_warnings)

    # ── Merge ──────────────────────────────────────────────────────────────────
    merged, merge_warnings, llm_fields = merge(regex_result, llm_verified)

    # ── Repair inconsistent subtotal / tax using numbers that exist in the text ──
    merge_warnings += repair_totals(merged, text)

    # ── Validate merged result ─────────────────────────────────────────────────
    val_warnings = validate(merged)

    all_warnings = gc_warnings + merge_warnings + val_warnings
    # Review is needed when validation fails, or when regex and LLM DISAGREE and the
    # disagreement could not be resolved by the arithmetic (two independent readers differ).
    unresolved = any(w.startswith("invoice_number: regex=") or w.startswith("total: regex=")
                     for w in merge_warnings)
    needs_review = bool(val_warnings) or unresolved

    # Determine method label
    if llm_fields:
        method = "llm" if not any(_is_valid(regex_result.get(f))
                                  for f in ("invoice_number", "invoice_date", "total")) \
                       else "regex+llm"
    else:
        method = "regex"

    return {
        **merged,
        "method":       method,
        "needs_review": needs_review,
        "warnings":     all_warnings,
        "llm_fields":   llm_fields,
    }
