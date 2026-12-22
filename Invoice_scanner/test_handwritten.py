"""
Handwritten Invoice OCR Test
Run from the project root with the venv active:
    python Invoice_scanner/test_handwritten.py
"""

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from Invoice_scanner.ocr_engine    import extract_pages
from Invoice_scanner.regex_parser  import parse_invoice, split_into_invoices
from Invoice_scanner.llm_extractor import process_invoice

HANDWRITTEN_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "test_invoices_2", "Handwritten"
)
SUPPORTED_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}

SEP  = "=" * 80
SEP2 = "-" * 80


def _f(val):
    return "N/A" if val in (None, "", "N/A") else str(val)


def _score(r):
    return sum(1 for k in ("vendor_name", "invoice_number", "invoice_date", "total")
               if r.get(k) not in (None, "", "N/A"))


def _fmt_items(items):
    if not items:
        return "    (none)"
    lines = []
    for i, it in enumerate(items, 1):
        desc = str(it.get("description", "?"))[:48]
        lines.append(
            f"    {i}. {desc:<48}  qty={str(it.get('quantity','?')):>6}"
            f"  price={str(it.get('unit_price','?')):>10}"
            f"  amt={str(it.get('amount','?')):>10}"
        )
    return "\n".join(lines)


def run():
    files = sorted(
        f for f in os.listdir(HANDWRITTEN_DIR)
        if os.path.splitext(f)[1].lower() in SUPPORTED_EXT
    )
    if not files:
        print("No image files found in:", HANDWRITTEN_DIR)
        sys.exit(1)

    print(SEP)
    print(f"  HANDWRITTEN INVOICE OCR TEST  --  {len(files)} files")
    print(SEP)

    summary = []

    for fname in files:
        fpath = os.path.join(HANDWRITTEN_DIR, fname)
        print(f"\n{SEP}")
        print(f"  FILE: {fname}")
        print(SEP)

        # ── 1. OCR ────────────────────────────────────────────────────────────
        t0 = time.time()
        try:
            pages    = extract_pages(fpath)
            ocr_text = "\n".join(p for p in pages if p)
            ocr_time = time.time() - t0
        except Exception as exc:
            print(f"  [OCR ERROR] {exc}")
            summary.append({"file": fname, "error": str(exc)})
            continue

        print(f"\n--- RAW OCR OUTPUT  (took {ocr_time:.1f}s, {len(ocr_text)} chars) ---")
        if ocr_text.strip():
            lines = ocr_text.splitlines()
            for line in lines[:60]:
                print(f"  {line}")
            if len(lines) > 60:
                print(f"  ... [{len(lines) - 60} more lines not shown]")
        else:
            print("  [WARNING] OCR returned EMPTY text")

        # ── 2. Regex ──────────────────────────────────────────────────────────
        t1 = time.time()
        texts        = split_into_invoices(pages)
        regex_result = parse_invoice(texts[0] if texts else "")
        regex_time   = time.time() - t1

        print(f"\n--- REGEX EXTRACTION  (took {regex_time:.2f}s) ---")
        print(f"  Vendor      : {_f(regex_result.get('vendor_name'))}")
        print(f"  Invoice No  : {_f(regex_result.get('invoice_number'))}")
        print(f"  Date        : {_f(regex_result.get('invoice_date'))}")
        print(f"  Subtotal    : {_f(regex_result.get('subtotal'))}")
        print(f"  Tax         : {_f(regex_result.get('tax'))}")
        print(f"  Total       : {_f(regex_result.get('total'))}")
        print(f"  Score       : {_score(regex_result)}/4")
        print(f"  NeedsReview : {'YES' if regex_result.get('needs_review') else 'no'}")
        for w in (regex_result.get("warnings") or []):
            print(f"  [!] {w}")
        print(f"  Line Items  : {len(regex_result.get('line_items') or [])}")
        print(_fmt_items(regex_result.get("line_items") or []))

        # ── 3. LLM ────────────────────────────────────────────────────────────
        t2 = time.time()
        llm_result = process_invoice(ocr_text, regex_result)
        llm_time   = time.time() - t2
        method     = llm_result.get("method", "regex")
        llm_used   = method in ("regex+llm", "llm")

        print(f"\n--- LLM / FINAL OUTPUT  (took {llm_time:.1f}s, method={method}) ---")
        print(f"  Vendor      : {_f(llm_result.get('vendor_name'))}")
        print(f"  Invoice No  : {_f(llm_result.get('invoice_number'))}")
        print(f"  Date        : {_f(llm_result.get('invoice_date'))}")
        print(f"  Subtotal    : {_f(llm_result.get('subtotal'))}")
        print(f"  Tax         : {_f(llm_result.get('tax'))}")
        print(f"  Total       : {_f(llm_result.get('total'))}")
        print(f"  Score       : {_score(llm_result)}/4")
        print(f"  NeedsReview : {'YES' if llm_result.get('needs_review') else 'no'}")
        if llm_result.get("llm_fields"):
            print(f"  LLM filled  : {', '.join(llm_result['llm_fields'])}")
        for w in (llm_result.get("warnings") or []):
            print(f"  [!] {w}")
        print(f"  Line Items  : {len(llm_result.get('line_items') or [])}")
        print(_fmt_items(llm_result.get("line_items") or []))

        summary.append({
            "file":         fname,
            "ocr_chars":    len(ocr_text),
            "ocr_time":     ocr_time,
            "regex_score":  _score(regex_result),
            "llm_score":    _score(llm_result),
            "method":       method,
            "llm_used":     llm_used,
            "needs_review": llm_result.get("needs_review", True),
            "regex_items":  len(regex_result.get("line_items") or []),
            "llm_items":    len(llm_result.get("line_items") or []),
            "warnings":     llm_result.get("warnings") or [],
            "error":        None,
        })

    # ── Summary table ──────────────────────────────────────────────────────────
    print(f"\n\n{SEP}")
    print("  PERFORMANCE SUMMARY")
    print(SEP)

    cw = [32, 7, 6, 6, 6, 11, 7, 6, 7]
    hdr = ["File", "OCRchr", "OCRs", "Rgx/4", "LLM/4", "Method", "LLMuse", "Items", "Review"]
    print("  " + "  ".join(h.ljust(w) for h, w in zip(hdr, cw)))
    print("  " + SEP2)

    ok_rows = [r for r in summary if not r.get("error")]
    for r in summary:
        if r.get("error"):
            vals = [r["file"][:30], "ERR", "-", "-", "-", "-", "-", "-", "-"]
        else:
            vals = [
                r["file"][:30],
                str(r["ocr_chars"]),
                f"{r['ocr_time']:.1f}",
                f"{r['regex_score']}/4",
                f"{r['llm_score']}/4",
                r["method"],
                "Yes" if r["llm_used"] else "No",
                str(r["llm_items"]),
                "WARN" if r["needs_review"] else "OK",
            ]
        print("  " + "  ".join(str(v).ljust(w) for v, w in zip(vals, cw)))

    n = len(ok_rows)
    print(f"\n  Files tested     : {len(summary)}")
    print(f"  Errors           : {len(summary) - n}")
    if n:
        avg_r = sum(r["regex_score"] for r in ok_rows) / n
        avg_l = sum(r["llm_score"]   for r in ok_rows) / n
        llm_c = sum(1 for r in ok_rows if r["llm_used"])
        rev_c = sum(1 for r in ok_rows if r["needs_review"])
        print(f"  Avg regex score  : {avg_r:.1f} / 4")
        print(f"  Avg LLM score    : {avg_l:.1f} / 4")
        print(f"  LLM triggered    : {llm_c} / {n}")
        print(f"  Needs review     : {rev_c} / {n}")

    # ── Improvement suggestions ────────────────────────────────────────────────
    print(f"\n{SEP}")
    print("  IMPROVEMENT SUGGESTIONS FOR HANDWRITTEN INVOICES")
    print(SEP)

    low_ocr   = [r["file"] for r in ok_rows if r.get("ocr_chars", 0) < 50]
    low_regex = [r["file"] for r in ok_rows if r.get("regex_score", 0) <= 1]

    if low_ocr:
        print("\n  [!] Files with very low OCR output (<50 chars) -- likely OCR failure:")
        for f in low_ocr:
            print(f"      - {f}")

    if low_regex:
        print("\n  [!] Files where regex found <=1 field -- patterns not matching:")
        for f in low_regex:
            print(f"      - {f}")

    suggestions = [
        (
            "1. Image Preprocessing (biggest impact)",
            [
                "Handwritten text is low-contrast and often skewed. Apply before OCR:",
                "  - Grayscale + adaptive thresholding (cv2.adaptiveThreshold) to binarise ink",
                "  - Deskew: detect skew angle via Hough lines and rotate to correct",
                "  - Denoise: cv2.fastNlMeansDenoising to remove paper grain",
                "  - Upscale to at least 300 DPI equivalent before feeding to PaddleOCR",
            ],
        ),
        (
            "2. Switch to a Handwriting-Specific OCR Model",
            [
                "PaddleOCR's default model is trained on printed text.",
                "  - Use PaddleOCR's PP-OCRv4 handwriting checkpoint (rec_model_dir param)",
                "  - Alternative: Google Cloud Vision API or Azure Read API both have",
                "    dedicated handwriting models with much higher accuracy on cursive text",
            ],
        ),
        (
            "3. Lower OCR Confidence Threshold for Images",
            [
                "Current MIN_CONFIDENCE = 0.50 in ocr_engine.py.",
                "  - Handwriting OCR confidence scores are naturally lower than printed text.",
                "  - Lower to 0.35 for image files so more handwritten fragments are kept",
                "    rather than silently dropped by the confidence filter.",
            ],
        ),
        (
            "4. Stronger LLM Prompting for Handwritten / Noisy OCR",
            [
                "The current system prompt assumes clean printed text.",
                "  - Add to system prompt: 'Text was extracted from a handwritten invoice",
                "    via OCR and may contain character substitutions (0/O, 1/l/I, 5/S).",
                "    Correct obvious OCR errors when extracting fields.'",
                "  - Use a larger model (qwen2.5:7b-instruct) for better reasoning on noisy text.",
            ],
        ),
        (
            "5. Spatial Label-Value Pairing via Bounding Boxes",
            [
                "Handwritten invoices often have printed labels + handwritten values.",
                "  - Use PaddleOCR bounding boxes to separate high-confidence label regions",
                "    from low-confidence value regions and pair them by x/y proximity.",
                "  - More reliable than regex on free-form handwritten layouts.",
            ],
        ),
        (
            "6. Add Regex Patterns for Handwritten Invoice Conventions",
            [
                "Handwritten invoices often skip formal labels ('Invoice No:', 'Date:').",
                "  - Add patterns for bare date formats at the top of the page.",
                "  - Add patterns for totals written as 'Rs. XXXX/-' or 'Total: XXXX only'.",
                "  - Add 'amount in words' extraction as a cross-check for the numeric total.",
            ],
        ),
    ]

    print()
    for title, lines in suggestions:
        print(f"  >> {title}")
        for line in lines:
            print(f"     {line}")
        print()

    print(SEP)
    print("  Test complete.")
    print(SEP)


if __name__ == "__main__":
    run()
