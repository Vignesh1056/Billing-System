# invoice_scanner/controller.py
# Orchestrates: file upload → OCR → regex → LLM fallback → master Excel
#
#   - /extract returns a job_id immediately; OCR + regex + LLM run in ONE background worker
#   - /status/<job_id> returns pending / done / error + result
#   - Uploads saved as uuid4().hex + ext to avoid filename collisions
#   - Master file protected by a FileLock (read-modify-write is atomic across threads/processes)
#   - Amounts written as numbers (empty cell instead of "N/A"), formatted #,##0.00
#   - Excel formula injection prevented (leading = + - @ prefixed with a single quote)
#   - Duplicate check on (vendor_name, invoice_number)
#   - Summary sheet: Method, Needs Review, Other Charges (CESS/TCS/round-off), Warnings
#   - An older master file (fewer columns) is upgraded in place; no header misalignment
#   - PaddleOCR is loaded in the background at start-up (INVOICE_OCR_WARMUP=0 to disable)
#
# DEPLOYMENT NOTE: job state lives in this process's memory. Run ONE worker process
# (e.g. gunicorn -w 1 --threads 4) or move _jobs to Redis/DB, otherwise /status may be
# answered by a process that never saw the job.

import csv
import io
import logging
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import openpyxl
from filelock import FileLock
from flask import Blueprint, jsonify, render_template, request, send_file
from flask_login import login_required
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from werkzeug.utils import secure_filename

from Invoice_scanner.llm_extractor import process_invoice
from Invoice_scanner.ocr_engine import extract_pages, warmup
from Invoice_scanner.regex_parser import normalize_date, parse_invoice, parse_number, split_into_invoices

logger = logging.getLogger(__name__)

# ── Blueprint ──────────────────────────────────────────────────────────────────
invoice_scanner_bp = Blueprint("invoice_scanner", __name__, url_prefix="/invoice-scanner")

TABULAR_EXTENSIONS = {"xlsx", "xlsm", "xls", "csv"}
ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "bmp", "tif", "tiff"} | TABULAR_EXTENSIONS
UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), "..", "invoice")
MASTER_FILE   = os.path.join(os.path.dirname(__file__), "..", "reports", "invoices_master.xlsx")
LOCK_FILE     = MASTER_FILE + ".lock"
LOCK_TIMEOUT  = 60            # seconds to wait for the master-file lock
CUSTOM_ROWS_SHEET = "_Custom Column Rows"

# ── Column definitions (new columns are only ever APPENDED so old files stay valid) ──
SUMMARY_HEADERS = [
    "#", "Source File", "Vendor Name", "Invoice Number", "Invoice Date",
    "Subtotal", "Tax", "Total Amount", "Method", "Needs Review",
    "Other Charges", "Warnings",
]
SUMMARY_WIDTHS  = [5, 30, 28, 22, 16, 14, 12, 16, 14, 14, 16, 60]
SUMMARY_MONEY_COLS = {6, 7, 8, 11}
SUMMARY_CENTER_COLS = {1, 9, 10}

LINEITEMS_HEADERS = ["#", "Source File", "Invoice Number", "Description", "Quantity", "Unit Price", "Amount"]
LINEITEMS_WIDTHS  = [5, 28, 20, 35, 12, 14, 14]
LINEITEMS_MONEY_COLS = {6, 7}
LINEITEMS_CENTER_COLS = {1, 5}

MONEY_FORMAT = "#,##0.00"

# ── Styles ─────────────────────────────────────────────────────────────────────
HEADER_FILL = PatternFill(start_color="1F6AA5", end_color="1F6AA5", fill_type="solid")
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
DATA_FONT   = Font(name="Calibri", size=11)
ALT_FILL    = PatternFill(start_color="EBF3FB", end_color="EBF3FB", fill_type="solid")
THIN_BORDER = Border(
    left=Side(style="thin", color="D0D0D0"), right=Side(style="thin", color="D0D0D0"),
    top=Side(style="thin", color="D0D0D0"),  bottom=Side(style="thin", color="D0D0D0"),
)
CENTER = Alignment(horizontal="center", vertical="center")
LEFT   = Alignment(horizontal="left",   vertical="center")

# ── Background worker (1 thread: one OCR / LLM job at a time on CPU) ──────────
_executor = ThreadPoolExecutor(max_workers=1)

_JOB_TTL_SECONDS = 3600       # finished jobs are forgotten after 1 hour
_MAX_JOBS        = 500
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def _set_job(job_id: str, **fields) -> None:
    """Create/update a job record (thread-safe) and prune old finished jobs."""
    now = time.time()
    with _jobs_lock:
        job = _jobs.setdefault(job_id, {"status": "pending", "result": None, "error": None})
        job.update(fields)
        job["_updated"] = now

        finished = [(j["_updated"], k) for k, j in _jobs.items() if j["status"] in ("done", "error")]
        for updated, key in finished:
            if now - updated > _JOB_TTL_SECONDS:
                del _jobs[key]
        if len(_jobs) > _MAX_JOBS:
            for _, key in sorted((j["_updated"], k) for k, j in _jobs.items()
                                 if j["status"] in ("done", "error"))[: len(_jobs) - _MAX_JOBS]:
                del _jobs[key]


def _get_job(job_id: str):
    with _jobs_lock:
        job = _jobs.get(job_id)
        return None if job is None else {k: v for k, v in job.items() if not k.startswith("_")}


def _warmup_ocr() -> None:
    try:
        warmup()
        logger.info("PaddleOCR warmed up")
    except Exception as exc:          # PaddleOCR missing / broken: jobs will report it
        logger.warning("PaddleOCR warm-up failed: %s", exc)


if os.getenv("INVOICE_OCR_WARMUP", "1") == "1":
    _executor.submit(_warmup_ocr)     # queued first, so the first upload does not pay the model load


# ── Small helpers ──────────────────────────────────────────────────────────────

def _allowed(filename: str) -> bool:
    return bool(filename) and "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


_SPREADSHEET_HEADERS = {
    "vendor_name": {"vendor", "vendor name", "supplier", "supplier name", "seller", "merchant"},
    "invoice_number": {
        "invoice", "invoice number", "invoice no", "inv number", "inv no",
        "bill number", "bill no", "receipt no", "document number", "reference number",
    },
    "invoice_date": {"invoice date", "date", "bill date", "billing date", "issue date", "document date"},
    "subtotal": {"subtotal", "sub total", "net amount", "taxable value"},
    "tax": {"tax", "tax amount", "gst", "gst amount", "vat", "vat amount"},
    "total": {
        "total", "total amount", "grand total", "invoice total", "amount due",
        "total payable", "net payable", "gross amount", "payable amount", "amount",
    },
    "other_charges": {"other charges", "cess", "tcs", "round off"},
    "item_description": {"description", "item", "product", "service", "particulars",
                         "product description", "item description"},
    "quantity": {"quantity", "qty"},
    "unit_price": {"unit price", "rate", "price", "price per unit", "unit rate"},
    "item_amount": {"line amount", "line total", "item amount", "extended amount", "extended price"},
}
_SPREADSHEET_HEADER_LOOKUP = {
    alias: field
    for field, aliases in _SPREADSHEET_HEADERS.items()
    for alias in aliases
}


def _normalized_header(value) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _spreadsheet_header(row):
    headers = [_normalized_header(value) for value in row]
    has_description = any(header in _SPREADSHEET_HEADERS["item_description"] for header in headers)
    columns = {}
    for index, header in enumerate(headers):
        field = _SPREADSHEET_HEADER_LOOKUP.get(header)
        if header == "amount":
            field = "item_amount" if has_description else "total"
        if field and field not in columns:
            columns[field] = index

    identifying_fields = {"vendor_name", "invoice_number", "invoice_date", "total", "item_description"}
    if len(identifying_fields.intersection(columns)) < 2:
        return None
    return columns


def _tabular_sheets(file_path: str):
    """Yield worksheet or CSV row iterators for supported tabular formats."""
    extension = os.path.splitext(file_path)[1].lower()
    if extension == ".csv":
        with open(file_path, "rb") as source:
            content = source.read()
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1252")
        try:
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        yield "CSV", csv.reader(io.StringIO(text, newline=""), dialect)
        return

    if extension == ".xls":
        import xlrd

        workbook = xlrd.open_workbook(file_path, on_demand=True)
        try:
            for sheet in workbook.sheets():
                def rows(current_sheet=sheet):
                    for row_index in range(current_sheet.nrows):
                        values = []
                        for cell in current_sheet.row(row_index):
                            if cell.ctype == xlrd.XL_CELL_DATE:
                                values.append(xlrd.xldate_as_datetime(cell.value, workbook.datemode))
                            elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                                values.append(None)
                            else:
                                values.append(cell.value)
                        yield values

                yield sheet.name, rows()
        finally:
            workbook.release_resources()
        return

    workbook = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    try:
        for sheet in workbook.worksheets:
            yield sheet.title, sheet.iter_rows(values_only=True)
    finally:
        workbook.close()


def _spreadsheet_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _spreadsheet_amount(value):
    if value in (None, "") or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return parse_number(str(value).strip())


def _spreadsheet_date(value) -> str:
    if value in (None, ""):
        return "N/A"
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    raw = _spreadsheet_text(value)
    normalized = normalize_date(raw)
    return normalized if normalized != "N/A" else raw


def _read_tabular_invoices(file_path: str, original_name: str) -> list[dict]:
    """Read invoice rows from the first sheet or CSV with recognizable headers."""
    import_method = "csv" if os.path.splitext(file_path)[1].lower() == ".csv" else "excel"
    for sheet_name, row_iterator in _tabular_sheets(file_path):
        probe = []
        header_row = None
        columns = None
        for row_index, row in enumerate(row_iterator):
            probe.append(row)
            if row_index >= 9:
                break
            candidate = _spreadsheet_header(row)
            if candidate:
                header_row, columns = row_index, candidate
                break
        if columns is None:
            continue

        invoices_by_key = {}
        row_count = 0
        data_rows = list(probe[header_row + 1:])
        data_rows.extend(row_iterator)
        for row_index, row in enumerate(data_rows, header_row + 2):
            values = {
                field: row[index] if index < len(row) else None
                for field, index in columns.items()
            }
            vendor = _spreadsheet_text(values.get("vendor_name"))
            invoice_number = _spreadsheet_text(values.get("invoice_number"))
            invoice_date = _spreadsheet_date(values.get("invoice_date"))
            description = _spreadsheet_text(values.get("item_description"))
            subtotal = _spreadsheet_amount(values.get("subtotal"))
            tax = _spreadsheet_amount(values.get("tax"))
            total = _spreadsheet_amount(values.get("total"))
            other_charges = _spreadsheet_amount(values.get("other_charges"))
            quantity = _spreadsheet_amount(values.get("quantity"))
            unit_price = _spreadsheet_amount(values.get("unit_price"))
            item_amount = _spreadsheet_amount(values.get("item_amount"))

            if not any((vendor, invoice_number, invoice_date != "N/A", description,
                        subtotal is not None, tax is not None, total is not None,
                        other_charges is not None)):
                continue

            row_count += 1
            key = ("invoice", invoice_number.casefold()) if invoice_number else ("row", row_index)
            invoice = invoices_by_key.get(key)
            if invoice is None:
                invoice = {
                    "source_file": original_name,
                    "vendor_name": "N/A",
                    "invoice_number": "N/A",
                    "invoice_date": "N/A",
                    "subtotal": None,
                    "tax": None,
                    "total": None,
                    "other_charges": None,
                    "method": import_method,
                    "needs_review": False,
                    "warnings": [],
                    "line_items": [],
                }
                invoices_by_key[key] = invoice

            for field, value in (
                ("vendor_name", vendor),
                ("invoice_number", invoice_number),
                ("invoice_date", invoice_date if invoice_date != "N/A" else ""),
            ):
                if value and invoice[field] == "N/A":
                    invoice[field] = value
            for field, value in (
                ("subtotal", subtotal),
                ("tax", tax),
                ("total", total),
                ("other_charges", other_charges),
            ):
                if value is not None and invoice[field] is None:
                    invoice[field] = value

            if description:
                invoice["line_items"].append({
                    "description": description,
                    "quantity": quantity,
                    "unit_price": unit_price,
                    "amount": item_amount,
                })

        if row_count == 0:
            raise ValueError(f"No invoice data rows found in worksheet '{sheet_name}'.")

        invoices = list(invoices_by_key.values())
        for invoice in invoices:
            missing = [
                label for field, label in (
                    ("vendor_name", "vendor name"),
                    ("invoice_number", "invoice number"),
                    ("invoice_date", "invoice date"),
                    ("total", "total"),
                )
                if invoice[field] in ("N/A", None, "")
            ]
            invoice["needs_review"] = bool(missing)
            if missing:
                invoice["warnings"] = ["missing " + ", ".join(missing)]
        return invoices

    raise ValueError(
        "No sheet with recognizable invoice columns was found. "
        "Include headers such as Vendor, Invoice Number, Invoice Date, and Total."
    )


def _sanitize(value) -> str:
    """Prevent Excel formula injection by prefixing dangerous leading characters."""
    s = str(value if value is not None else "").strip()
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def _to_float_or_none(value) -> float | None:
    """Convert a string amount to float; return None for N/A / missing."""
    if value in (None, "", "N/A"):
        return None
    try:
        return float(str(value).replace(",", ""))
    except (ValueError, TypeError):
        return None


# ── Routes ─────────────────────────────────────────────────────────────────────

@invoice_scanner_bp.route("/")
@login_required
def index():
    return render_template("invoice_scanner.html")


@invoice_scanner_bp.route("/extract", methods=["POST"])
@login_required
def extract():
    """
    Accept a single file upload.
    Saves the file, submits a background job, and immediately returns a job_id.
    The client polls /status/<job_id> for the result (call once per file for multi-upload;
    the single worker processes them one after another).
    """
    if "file" not in request.files:
        return jsonify({"success": False, "error": "No file uploaded."}), 400

    file = request.files["file"]
    if not file or not _allowed(file.filename):
        return jsonify({"success": False,
                        "error": "Invalid file type. Allowed: PDF, PNG, JPG, BMP, TIFF, CSV, XLS, XLSX, XLSM."}), 400

    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    ext       = file.filename.rsplit(".", 1)[-1].lower()   # from the ORIGINAL name (secure_filename can drop it)
    save_path = os.path.join(UPLOAD_FOLDER, uuid.uuid4().hex + "." + ext)
    file.save(save_path)

    job_id = uuid.uuid4().hex
    _set_job(job_id, status="pending")
    _executor.submit(_run_job, job_id, save_path, secure_filename(file.filename) or file.filename)

    return jsonify({"success": True, "job_id": job_id})


@invoice_scanner_bp.route("/status/<job_id>")
@login_required
def status(job_id: str):
    """Poll endpoint: returns pending / done / error plus the result when done."""
    job = _get_job(job_id)
    if job is None:
        return jsonify({"success": False, "error": "Unknown or expired job id."}), 404
    return jsonify({"success": True, **job})


@invoice_scanner_bp.route("/download")
@login_required
def download():
    with FileLock(LOCK_FILE, timeout=LOCK_TIMEOUT):
        if not os.path.exists(MASTER_FILE):
            return jsonify({"success": False,
                            "error": "No file yet. Extract some invoices first."}), 404
        wb = openpyxl.load_workbook(MASTER_FILE)
        try:
            summary = wb["Invoice Summary"]
            excluded_headers = {"method", "other charges", "warnings"}
            excluded_columns = [
                column
                for column in range(1, summary.max_column + 1)
                if str(summary.cell(1, column).value or "").strip().casefold() in excluded_headers
            ]
            for column in reversed(excluded_columns):
                summary.delete_cols(column)

            workbook_data = io.BytesIO()
            wb.save(workbook_data)
        finally:
            wb.close()
    workbook_data.seek(0)
    return send_file(
        workbook_data,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="invoices_master.xlsx",
    )


@invoice_scanner_bp.route("/custom-columns", methods=["POST"])
@login_required
def create_custom_column():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or "").strip()
    rows = payload.get("rows")
    if not name or len(name) > 50 or name[0] in ("=", "+", "-", "@"):
        return jsonify({"success": False, "error": "Enter a column name of 1-50 safe characters."}), 400
    if not isinstance(rows, list) or not rows:
        return jsonify({"success": False, "error": "Select at least one row for this column."}), 400

    os.makedirs(os.path.dirname(MASTER_FILE), exist_ok=True)
    with FileLock(LOCK_FILE, timeout=LOCK_TIMEOUT):
        wb, ws1 = _load_master_for_edit()
        existing_names = {
            str(ws1.cell(1, col).value or "").strip().casefold()
            for col in range(1, ws1.max_column + 1)
        }
        if name.casefold() in existing_names:
            wb.close()
            return jsonify({"success": False, "error": "A column with that name already exists."}), 409

        selected = []
        seen_client_ids = set()
        for item in rows:
            if not isinstance(item, dict):
                wb.close()
                return jsonify({"success": False, "error": "Invalid selected row data."}), 400
            client_id = str(item.get("client_id") or "")
            if not client_id or client_id in seen_client_ids:
                wb.close()
                return jsonify({"success": False, "error": "Selected rows must have unique identifiers."}), 400
            seen_client_ids.add(client_id)

            master_row = item.get("master_row")
            if master_row is not None:
                try:
                    master_row = int(master_row)
                except (TypeError, ValueError):
                    wb.close()
                    return jsonify({"success": False, "error": "Invalid master row identifier."}), 400
                if master_row < 2 or master_row > ws1.max_row:
                    wb.close()
                    return jsonify({"success": False, "error": "A selected row no longer exists in the master workbook."}), 409
                selected.append((client_id, master_row, None))
            elif item.get("manual") is True and isinstance(item.get("fields"), dict):
                selected.append((client_id, None, item["fields"]))
            else:
                wb.close()
                return jsonify({"success": False, "error": "A selected row is not saved and cannot be identified."}), 400

        column_index = max(ws1.max_column, len(SUMMARY_HEADERS)) + 1
        _write_header_cell(ws1, column_index, name, 22)
        metadata_ws = _ensure_custom_rows_sheet(wb)
        row_ids = {}
        for client_id, master_row, fields in selected:
            if master_row is None:
                master_row = ws1.max_row + 1
                _write_manual_summary_row(ws1, master_row, fields)
            cell = ws1.cell(master_row, column_index)
            cell.font = DATA_FONT
            cell.alignment = LEFT
            cell.border = THIN_BORDER
            metadata_ws.append([name, master_row])
            row_ids[client_id] = master_row

        wb.save(MASTER_FILE)

    return jsonify({"success": True, "name": name, "row_ids": row_ids})


@invoice_scanner_bp.route("/custom-columns/value", methods=["POST"])
@login_required
def save_custom_column_value():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or "").strip()
    value = str(payload.get("value") or "")
    try:
        master_row = int(payload.get("master_row"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Invalid master row identifier."}), 400
    if not name or len(value) > 10000:
        return jsonify({"success": False, "error": "Invalid column name or value."}), 400

    with FileLock(LOCK_FILE, timeout=LOCK_TIMEOUT):
        if not os.path.exists(MASTER_FILE):
            return jsonify({"success": False, "error": "The master workbook is not available."}), 404
        wb = openpyxl.load_workbook(MASTER_FILE)
        try:
            ws1 = wb["Invoice Summary"]
            if master_row < 2 or master_row > ws1.max_row:
                return jsonify({"success": False, "error": "The selected master row no longer exists."}), 409
            column_index = _custom_column_index(ws1, name)
            if column_index is None:
                return jsonify({"success": False, "error": "The custom column no longer exists."}), 404
            metadata_ws = wb[CUSTOM_ROWS_SHEET] if CUSTOM_ROWS_SHEET in wb.sheetnames else None
            if metadata_ws is None or not _custom_row_is_selected(metadata_ws, name, master_row):
                return jsonify({"success": False, "error": "This row was not selected for the custom column."}), 403
            cell = ws1.cell(master_row, column_index)
            cell.value = _sanitize(value) if value else None
            cell.font = DATA_FONT
            cell.alignment = LEFT
            cell.border = THIN_BORDER
            wb.save(MASTER_FILE)
        finally:
            wb.close()

    return jsonify({"success": True})


@invoice_scanner_bp.route("/manual-row", methods=["POST"])
@login_required
def save_manual_row():
    payload = request.get_json(silent=True) or {}
    fields = payload.get("fields")
    custom_values = payload.get("custom_values") or {}
    if not isinstance(fields, dict) or not isinstance(custom_values, dict):
        return jsonify({"success": False, "error": "Invalid manual row data."}), 400

    master_row_value = payload.get("master_row")
    try:
        master_row = int(master_row_value) if master_row_value is not None else None
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Invalid master row identifier."}), 400

    os.makedirs(os.path.dirname(MASTER_FILE), exist_ok=True)
    with FileLock(LOCK_FILE, timeout=LOCK_TIMEOUT):
        wb, ws1 = _load_master_for_edit()
        if master_row is None:
            master_row = ws1.max_row + 1
        elif (master_row < 2 or master_row > ws1.max_row
              or str(ws1.cell(master_row, 9).value or "").casefold() != "manual"):
            wb.close()
            return jsonify({"success": False, "error": "The manual row no longer exists."}), 409

        _write_manual_summary_row(ws1, master_row, fields)
        for name, value in custom_values.items():
            column_index = _custom_column_index(ws1, str(name))
            if column_index is None:
                wb.close()
                return jsonify({"success": False, "error": f"Custom column '{name}' no longer exists."}), 409
            metadata_ws = wb[CUSTOM_ROWS_SHEET] if CUSTOM_ROWS_SHEET in wb.sheetnames else None
            if metadata_ws is None or not _custom_row_is_selected(metadata_ws, str(name), master_row):
                wb.close()
                return jsonify({"success": False, "error": f"Row was not selected for custom column '{name}'."}), 409
            cell = ws1.cell(master_row, column_index)
            cell.value = _sanitize(str(value)) if value not in (None, "") else None
            cell.font = DATA_FONT
            cell.alignment = LEFT
            cell.border = THIN_BORDER
        wb.save(MASTER_FILE)
        wb.close()

    return jsonify({"success": True, "master_row": master_row})


# ── Background job ─────────────────────────────────────────────────────────────

def _run_job(job_id: str, file_path: str, original_name: str) -> None:
    """
    Runs in the worker thread:
      1. Read structured invoice rows from an Excel workbook, or extract text from PDF/images
      2. Group PDF pages into invoices when a file contains several
      3. For OCR text: regex parse, then LLM fallback only when needed
      4. Append every invoice to the master Excel
    `result` stays the FIRST invoice (backward compatible); `results` has all of them.
    """
    _set_job(job_id, status="running")
    try:
        extension = os.path.splitext(file_path)[1].lower().lstrip(".")
        if extension in TABULAR_EXTENSIONS:
            invoices = _read_tabular_invoices(file_path, original_name)
        else:
            pages = extract_pages(file_path)
            texts = split_into_invoices(pages)
            invoices = []
            for idx, text in enumerate(texts, 1):
                regex_result = parse_invoice(text)
                data = process_invoice(text, regex_result)
                data["source_file"] = original_name if len(texts) == 1 else f"{original_name} (invoice {idx}/{len(texts)})"
                invoices.append(data)

        total = len(invoices)

        added, skipped = _append_to_master(invoices)
        _attach_custom_fields(invoices)
        _set_job(job_id, status="done", result=invoices[0], results=invoices,
                 invoice_count=total, saved=added > 0, saved_count=added,
                 skipped=skipped > 0, skipped_count=skipped, error=None)
        logger.info("Job %s done — invoices=%d added=%d skipped=%d methods=%s",
                    job_id, total, added, skipped, [d.get("method") for d in invoices])
    except Exception as exc:
        logger.exception("Job %s failed: %s", job_id, exc)
        _set_job(job_id, status="error", result=None, error=str(exc))
    finally:
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
        except OSError:
            logger.warning("Could not delete temporary upload %s", file_path)


# ── Master File Logic ──────────────────────────────────────────────────────────

def _get_existing_rows() -> dict[tuple[str, str], int]:
    """Map existing (vendor_name, invoice_number) pairs to their summary row numbers."""
    if not os.path.exists(MASTER_FILE):
        return {}
    wb = openpyxl.load_workbook(MASTER_FILE, read_only=True)
    try:
        ws1 = wb["Invoice Summary"]
        rows = {}
        for row_index, row in enumerate(ws1.iter_rows(min_row=2, values_only=True), start=2):
            vendor = str(row[2] or "").strip().lower()   # col C
            inv_no = str(row[3] or "").strip()           # col D
            if inv_no and inv_no.upper() != "N/A":
                rows.setdefault((vendor, inv_no), row_index)
        return rows
    finally:
        wb.close()


def _load_master_for_edit():
    """Load the master workbook, creating its standard sheets when needed."""
    if os.path.exists(MASTER_FILE):
        wb = openpyxl.load_workbook(MASTER_FILE)
        if "Invoice Summary" not in wb.sheetnames:
            wb.close()
            raise ValueError("The master workbook is missing its Invoice Summary sheet.")
        ws1 = wb["Invoice Summary"]
        _ensure_summary_columns(ws1)
        if "Line Items" not in wb.sheetnames:
            ws2 = wb.create_sheet("Line Items")
            _write_header(ws2, LINEITEMS_HEADERS, LINEITEMS_WIDTHS)
    else:
        wb = openpyxl.Workbook()
        ws1 = wb.active
        ws1.title = "Invoice Summary"
        ws2 = wb.create_sheet("Line Items")
        _write_header(ws1, SUMMARY_HEADERS, SUMMARY_WIDTHS)
        _write_header(ws2, LINEITEMS_HEADERS, LINEITEMS_WIDTHS)
    return wb, ws1


def _custom_column_index(ws, name: str):
    normalized = str(name or "").strip().casefold()
    for column in range(len(SUMMARY_HEADERS) + 1, ws.max_column + 1):
        if str(ws.cell(1, column).value or "").strip().casefold() == normalized:
            return column
    return None


def _ensure_custom_rows_sheet(wb):
    if CUSTOM_ROWS_SHEET in wb.sheetnames:
        ws = wb[CUSTOM_ROWS_SHEET]
    else:
        ws = wb.create_sheet(CUSTOM_ROWS_SHEET)
        ws.sheet_state = "hidden"
    if ws.cell(1, 1).value is None:
        ws.append(["Column Name", "Invoice Summary Row"])
    return ws


def _custom_row_is_selected(ws, name: str, row_index: int) -> bool:
    target_name = name.casefold()
    return any(
        str(row[0] or "").strip().casefold() == target_name and row[1] == row_index
        for row in ws.iter_rows(min_row=2, max_col=2, values_only=True)
    )


def _write_manual_summary_row(ws, row_index: int, fields: dict) -> None:
    source_file = _spreadsheet_text(fields.get("source_file")) or "Manual entry"
    vendor = _spreadsheet_text(fields.get("vendor_name"))
    invoice_number = _spreadsheet_text(fields.get("invoice_number"))
    invoice_date = _spreadsheet_date(fields.get("invoice_date"))
    subtotal = _to_float_or_none(fields.get("subtotal"))
    tax = _to_float_or_none(fields.get("tax"))
    total = _to_float_or_none(fields.get("total"))
    missing = [
        label for value, label in (
            (vendor, "vendor name"),
            (invoice_number, "invoice number"),
            (invoice_date if invoice_date != "N/A" else "", "invoice date"),
            (total, "total"),
        )
        if value in ("", "N/A", None)
    ]
    row_data = [
        row_index - 1,
        _sanitize(source_file),
        _sanitize(vendor),
        _sanitize(invoice_number),
        _sanitize(invoice_date if invoice_date != "N/A" else ""),
        subtotal,
        tax,
        total,
        "manual",
        "Yes" if missing else "No",
        None,
        _sanitize("missing " + ", ".join(missing) if missing else ""),
    ]
    _write_row(ws, row_index, row_data, row_index % 2 == 0,
               SUMMARY_CENTER_COLS, SUMMARY_MONEY_COLS)
    ws.row_dimensions[row_index].height = 20


def _attach_custom_fields(invoices: list[dict]) -> None:
    """Include saved custom-column values in the job response for table rendering."""
    if not invoices or not os.path.exists(MASTER_FILE):
        return
    with FileLock(LOCK_FILE, timeout=LOCK_TIMEOUT):
        wb = openpyxl.load_workbook(MASTER_FILE, read_only=True, data_only=True)
        try:
            ws = wb["Invoice Summary"]
            custom_columns = [
                (column, str(ws.cell(1, column).value))
                for column in range(len(SUMMARY_HEADERS) + 1, ws.max_column + 1)
                if ws.cell(1, column).value not in (None, "")
            ]
            selected_by_row = {}
            if CUSTOM_ROWS_SHEET in wb.sheetnames:
                metadata_ws = wb[CUSTOM_ROWS_SHEET]
                for name, row_index in metadata_ws.iter_rows(min_row=2, max_col=2, values_only=True):
                    if name and row_index:
                        selected_by_row.setdefault(row_index, set()).add(str(name))
            for invoice in invoices:
                row_index = invoice.get("_master_row")
                invoice["custom_fields"] = {
                    name: _spreadsheet_text(ws.cell(row_index, column).value)
                    for column, name in custom_columns
                } if row_index else {}
                invoice["custom_selected"] = sorted(selected_by_row.get(row_index, set()))
        finally:
            wb.close()


def _ensure_summary_columns(ws) -> None:
    """Upgrade a master file created by an older version: add any missing header cells."""
    for idx, (header, width) in enumerate(zip(SUMMARY_HEADERS, SUMMARY_WIDTHS), 1):
        if ws.cell(row=1, column=idx).value is None:
            _write_header_cell(ws, idx, header, width)


def _append_to_master(invoices: list) -> tuple[int, int]:
    """
    Append new invoices to the master Excel file under a file lock.
    Skips duplicates by (vendor_name, invoice_number).
    Returns (added_count, skipped_count).
    """
    os.makedirs(os.path.dirname(MASTER_FILE), exist_ok=True)

    with FileLock(LOCK_FILE, timeout=LOCK_TIMEOUT):
        existing_rows = _get_existing_rows()

        new_invoices, skipped = [], 0
        for inv in invoices:
            inv_no = str(inv.get("invoice_number", "")).strip()
            vendor = str(inv.get("vendor_name",    "")).strip().lower()
            key    = (vendor, inv_no)
            if inv_no and inv_no.upper() != "N/A" and key in existing_rows:
                logger.info("Duplicate skipped: vendor='%s' invoice='%s'", vendor, inv_no)
                inv["_master_row"] = existing_rows[key]
                skipped += 1
            else:
                new_invoices.append(inv)

        if not new_invoices:
            return 0, skipped

        # Load or create workbook
        if os.path.exists(MASTER_FILE):
            wb  = openpyxl.load_workbook(MASTER_FILE)
            ws1 = wb["Invoice Summary"]
            _ensure_summary_columns(ws1)
            ws2 = (wb["Line Items"] if "Line Items" in wb.sheetnames
                   else wb.create_sheet("Line Items"))
            if ws2.max_row == 1 and ws2.cell(1, 1).value is None:
                _write_header(ws2, LINEITEMS_HEADERS, LINEITEMS_WIDTHS)
            next_s  = ws1.max_row + 1
            next_li = ws2.max_row + 1
            s_num   = ws1.max_row
            li_num  = ws2.max_row
        else:
            wb  = openpyxl.Workbook()
            ws1 = wb.active
            ws1.title = "Invoice Summary"
            ws2 = wb.create_sheet("Line Items")
            _write_header(ws1, SUMMARY_HEADERS,   SUMMARY_WIDTHS)
            _write_header(ws2, LINEITEMS_HEADERS, LINEITEMS_WIDTHS)
            next_s = next_li = 2
            s_num  = li_num  = 1

        for inv in new_invoices:
            inv["_master_row"] = next_s
            other = _to_float_or_none(inv.get("other_charges"))
            row_data = [
                s_num,
                _sanitize(inv.get("source_file",    "")),
                _sanitize(inv.get("vendor_name",    "")),
                _sanitize(inv.get("invoice_number", "")),
                _sanitize(inv.get("invoice_date",   "")),
                _to_float_or_none(inv.get("subtotal")),     # float or None (empty cell)
                _to_float_or_none(inv.get("tax")),
                _to_float_or_none(inv.get("total")),
                _sanitize(inv.get("method",         "regex")),
                "Yes" if inv.get("needs_review") else "No",
                other if other else None,                   # CESS + TCS + round off
                _sanitize("; ".join(inv.get("warnings") or [])),
            ]
            _write_row(ws1, next_s, row_data, next_s % 2 == 0,
                       SUMMARY_CENTER_COLS, SUMMARY_MONEY_COLS)
            ws1.row_dimensions[next_s].height = 20
            next_s += 1
            s_num  += 1

            for item in inv.get("line_items") or []:
                li_data = [
                    li_num,
                    _sanitize(inv.get("source_file",    "")),
                    _sanitize(inv.get("invoice_number", "")),
                    _sanitize(item.get("description",   "")),
                    _to_float_or_none(item.get("quantity")),
                    _to_float_or_none(item.get("unit_price")),
                    _to_float_or_none(item.get("amount")),
                ]
                _write_row(ws2, next_li, li_data, next_li % 2 == 0,
                           LINEITEMS_CENTER_COLS, LINEITEMS_MONEY_COLS)
                ws2.row_dimensions[next_li].height = 20
                next_li += 1
                li_num  += 1

        wb.save(MASTER_FILE)
        return len(new_invoices), skipped


# ── Helpers ────────────────────────────────────────────────────────────────────

def _write_header_cell(ws, col_idx: int, header: str, width: float) -> None:
    cell            = ws.cell(row=1, column=col_idx, value=header)
    cell.font       = HEADER_FONT
    cell.fill       = HEADER_FILL
    cell.alignment  = CENTER
    cell.border     = THIN_BORDER
    ws.column_dimensions[get_column_letter(col_idx)].width = width


def _write_header(ws, headers: list, widths: list) -> None:
    for col_idx, (header, width) in enumerate(zip(headers, widths), 1):
        _write_header_cell(ws, col_idx, header, width)
    ws.row_dimensions[1].height = 25


def _write_row(ws, row_idx: int, values: list, use_alt: bool,
               center_cols: set, money_cols: set = frozenset()) -> None:
    fill = ALT_FILL if use_alt else None
    for col_idx, val in enumerate(values, 1):
        cell           = ws.cell(row=row_idx, column=col_idx, value=val)
        cell.font      = DATA_FONT
        cell.alignment = CENTER if col_idx in center_cols else LEFT
        cell.border    = THIN_BORDER
        if col_idx in money_cols and isinstance(val, (int, float)):
            cell.number_format = MONEY_FORMAT
        if fill:
            cell.fill = fill
