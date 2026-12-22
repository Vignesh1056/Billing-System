# invoice_scanner/ocr_engine.py
# Text extraction for invoices.
#   * Digital PDFs  -> embedded text layer (exact, no OCR needed)
#   * Scanned PDFs / images -> PaddleOCR 2.x
# In both cases words/fragments are regrouped into visual ROWS (by y-coordinate)
# so that "Total ........ 1,180.00" stays on ONE line for the regex parser.
#
# Pin the OCR library in requirements.txt, e.g.:
#     paddleocr==2.7.3
#     paddlepaddle==2.6.2
# (use_gpu / cls / show_log were removed in PaddleOCR 3.x)

import io
import logging
import math
import os
import statistics
import threading

import pymupdf as fitz
import numpy as np
from PIL import Image, ImageOps, ImageSequence

logger = logging.getLogger(__name__)

# ── Tunables ───────────────────────────────────────────────────────────────────
MIN_CONFIDENCE   = 0.50   # drop OCR fragments below this confidence
PDF_RENDER_DPI   = 200    # rasterisation DPI for scanned PDFs
MIN_SIDE_PX      = 1000   # upscale images whose shorter side is smaller than this
MAX_SIDE_PX      = 4000   # downscale images whose longer side is larger than this
MIN_TEXT_WORDS   = 5      # a PDF page with fewer embedded words is treated as scanned
ROW_TOLERANCE    = 0.5    # fragments belong to the same row if |dy| < tol * height
GAP_FACTOR       = 1.0    # horizontal gap > GAP_FACTOR * height  => column break ("  ")

# Set INVOICE_OCR_DEBUG=1 to log the raw extracted text of every document
DEBUG_RAW_TEXT = os.getenv("INVOICE_OCR_DEBUG", "0") == "1"

# ── PaddleOCR (lazy, thread-safe singleton) ───────────────────────────────────
_ocr = None
_ocr_lock = threading.Lock()
_ocr_unavailable = False   # set True once we know PaddleOCR cannot be loaded


def _get_ocr():
    """Create the PaddleOCR engine on first use. Returns None if unavailable."""
    global _ocr, _ocr_unavailable
    if _ocr_unavailable:
        return None
    if _ocr is None:
        with _ocr_lock:
            if _ocr is None and not _ocr_unavailable:
                try:
                    from paddleocr import PaddleOCR
                    _ocr = PaddleOCR(use_angle_cls=True, lang="en",
                                     use_gpu=False, show_log=False)
                except Exception as exc:
                    logger.warning("PaddleOCR unavailable: %s — scanned images will not be OCR'd", exc)
                    _ocr_unavailable = True
    return _ocr


def warmup():
    """Load PaddleOCR now (call once at app start) so the first scan is not slow."""
    _get_ocr()


# ── Row reconstruction ─────────────────────────────────────────────────────────
def _group_into_rows(boxes: list) -> str:
    """
    boxes: list of dicts {text, x0, x1, yc, h}
    Groups boxes with a similar vertical centre into rows, sorts each row
    left-to-right and joins them. Wide horizontal gaps become two spaces
    (column separator), small gaps one space.
    """
    if not boxes:
        return ""

    boxes = sorted(boxes, key=lambda b: b["yc"])
    rows = []
    for b in boxes:
        if rows:
            row = rows[-1]
            row_h = min(row["h"], b["h"]) or 1.0
            if abs(b["yc"] - row["yc"]) < ROW_TOLERANCE * row_h:
                row["items"].append(b)
                n = len(row["items"])
                row["yc"] = (row["yc"] * (n - 1) + b["yc"]) / n
                row["h"] = max(row["h"], b["h"])
                continue
        rows.append({"yc": b["yc"], "h": b["h"], "items": [b]})

    lines = []
    for row in rows:
        items = sorted(row["items"], key=lambda i: i["x0"])
        parts = [items[0]["text"]]
        for prev, cur in zip(items, items[1:]):
            gap = cur["x0"] - prev["x1"]
            sep = "  " if gap > GAP_FACTOR * row["h"] else " "
            parts.append(sep + cur["text"])
        lines.append("".join(parts).strip())
    return "\n".join(line for line in lines if line)


# ── Digital PDF text layer ─────────────────────────────────────────────────────
def _page_text_layer(page) -> str:
    """Return layout-preserving text of a PDF page, or '' if it has no text layer."""
    words = page.get_text("words")  # (x0, y0, x1, y1, word, block, line, wno)
    if len(words) < MIN_TEXT_WORDS:
        return ""
    boxes = []
    for x0, y0, x1, y1, word, *_ in words:
        if not word.strip():
            continue
        boxes.append({"text": word, "x0": x0, "x1": x1,
                      "yc": (y0 + y1) / 2.0, "h": max(y1 - y0, 1.0)})
    return _group_into_rows(boxes)


def _render_page(page) -> np.ndarray:
    """Rasterise a PDF page to a BGR uint8 array (always 3 channels)."""
    pix = page.get_pixmap(dpi=PDF_RENDER_DPI, alpha=False, colorspace=fitz.csRGB)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    return np.ascontiguousarray(img[:, :, ::-1])  # RGB -> BGR


def pdf_to_images(pdf_path: str) -> list:
    """Convert each page of a PDF to a BGR numpy image (kept for compatibility)."""
    doc = fitz.open(pdf_path)
    try:
        return [_render_page(p) for p in doc]
    finally:
        doc.close()


# ── Image loading / preprocessing ──────────────────────────────────────────────
def _preprocess(img: np.ndarray) -> np.ndarray:
    """Resize extreme images: small phone thumbnails up, huge scans down."""
    import cv2

    h, w = img.shape[:2]
    short, long_ = min(h, w), max(h, w)
    scale = 1.0
    if short < MIN_SIDE_PX:
        scale = MIN_SIDE_PX / short
    if long_ * scale > MAX_SIDE_PX:
        scale = MAX_SIDE_PX / long_
    if abs(scale - 1.0) > 0.05:
        interp = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=interp)
    return img


def load_images(file_path: str) -> list:
    """
    Load an image file as a list of BGR arrays (one per frame, so multi-page TIFFs
    work). Uses PIL so EXIF orientation is honoured and non-ASCII paths work.
    """
    try:
        with open(file_path, "rb") as fh:
            data = fh.read()
        pil = Image.open(io.BytesIO(data))
        frames = []
        for frame in ImageSequence.Iterator(pil):
            frame = ImageOps.exif_transpose(frame).convert("RGB")
            frames.append(np.ascontiguousarray(np.array(frame)[:, :, ::-1]))
    except Exception as exc:
        raise ValueError(f"Could not read image file: {file_path} ({exc})")
    if not frames:
        raise ValueError(f"Could not read image file: {file_path}")
    return frames


# ── PaddleOCR ──────────────────────────────────────────────────────────────────
def _polys_to_boxes(items, min_conf: float = MIN_CONFIDENCE) -> list:
    """
    items: [(quad, text, confidence)] where quad = 4 points (TL, TR, BR, BL).
    Returns boxes {text, x0, x1, yc, h} in a DESKEWED coordinate system: the page
    tilt is estimated from the median slope of the text boxes and removed, so the two
    ends of one printed line get the same y even on a page scanned at a few degrees.
    """
    kept = [(q, t.strip(), c) for q, t, c in items if t and t.strip() and c >= min_conf]
    if not kept:
        return []

    # page skew = median slope of the top edge of wide (line-like) boxes
    angles = []
    for q, _, _ in kept:
        w = math.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1])
        h = math.hypot(q[3][0] - q[0][0], q[3][1] - q[0][1])
        if w > 2 * max(h, 1.0):
            angles.append(math.atan2(q[1][1] - q[0][1], q[1][0] - q[0][0]))
    theta = statistics.median(angles) if len(angles) >= 3 else 0.0
    if abs(theta) < math.radians(0.3) or abs(theta) > math.radians(15):
        theta = 0.0
    cos_t, sin_t = math.cos(theta), math.sin(theta)

    def rot(p):                     # rotate by -theta so text baselines become horizontal
        return (p[0] * cos_t + p[1] * sin_t, -p[0] * sin_t + p[1] * cos_t)

    boxes = []
    for q, text, _ in kept:
        left = rot(((q[0][0] + q[3][0]) / 2.0, (q[0][1] + q[3][1]) / 2.0))     # left-middle
        right = rot(((q[1][0] + q[2][0]) / 2.0, (q[1][1] + q[2][1]) / 2.0))    # right-middle
        boxes.append({
            "text": text,
            "x0": left[0], "x1": right[0],
            "yc": (left[1] + right[1]) / 2.0,
            "h": max(math.hypot(q[3][0] - q[0][0], q[3][1] - q[0][1]), 1.0),
        })
    return boxes


def extract_text_from_image(image: np.ndarray, min_conf: float = MIN_CONFIDENCE) -> str:
    """
    Run PaddleOCR on a numpy image. Returns empty string if PaddleOCR is unavailable.
    """
    ocr = _get_ocr()
    if ocr is None:
        logger.warning("PaddleOCR not available — cannot OCR this image/scanned page")
        return ""
    image = _preprocess(image)
    result = ocr.ocr(image, cls=True)
    if not result or not result[0]:
        return ""

    items = []
    for line in result[0]:
        # PaddleOCR 2.x: line = [bbox(4 points), (text, confidence)]
        try:
            bbox, (text, conf) = line[0], line[1]
            items.append((bbox, text, float(conf)))
        except (IndexError, TypeError, ValueError):
            continue
    return _group_into_rows(_polys_to_boxes(items, min_conf))


# ── Public entry point ─────────────────────────────────────────────────────────
def extract_pages(file_path: str) -> list:
    """
    Accepts a PDF or image file and returns ONE TEXT PER PAGE (one visual row per line).
    PDFs: pages with an embedded text layer are read directly; scanned pages
    are rasterised and OCR'd. Use regex_parser.split_into_invoices() to group the
    pages into invoices when a file may contain more than one.
    """
    ext = file_path.rsplit(".", 1)[-1].lower()
    pages = []

    if ext == "pdf":
        doc = fitz.open(file_path)
        try:
            for idx, page in enumerate(doc):
                text = _page_text_layer(page)
                if text:
                    logger.debug("Page %d: using embedded text layer", idx + 1)
                else:
                    logger.debug("Page %d: no text layer, running OCR", idx + 1)
                    text = extract_text_from_image(_render_page(page))
                pages.append(text)
        finally:
            doc.close()
    else:
        for img in load_images(file_path):
            pages.append(extract_text_from_image(img))

    if DEBUG_RAW_TEXT:
        logger.warning("RAW OCR TEXT for %s:\n%s", os.path.basename(file_path),
                       "\n".join(p for p in pages if p))
    return pages


def extract_text(file_path: str) -> str:
    """Full text of the file (all pages joined). Kept for backward compatibility."""
    return "\n".join(p for p in extract_pages(file_path) if p)
