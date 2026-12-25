import datetime
import json
from collections import defaultdict
from decimal import Decimal

from database import Database
from models.company_model import CompanyModel
from utils.logger import LogManager

logger = LogManager.get_logger("report_model")


# Canonical section registry (order matches sidebar & tabs)
REPORT_SECTIONS = [
    ("dashboard", "Dashboard", "Dashboard Reports", "fas fa-chart-pie"),
    ("sales", "Sales", "Sales Reports", "fas fa-chart-line"),
    ("purchases", "Purchases", "Purchase Reports", "fas fa-shopping-bag"),
    ("stock", "Inventory & Stock", "Stock Reports", "fas fa-boxes"),
    ("gst", "GST", "GST Reports", "fas fa-percent"),
    ("pnl", "Profit & Loss", "Profit & Loss", "fas fa-balance-scale"),
    ("customer", "Customers", "Customer Reports", "fas fa-users"),
    ("supplier", "Suppliers", "Supplier Reports", "fas fa-truck-loading"),
    ("employee", "Employees", "Employee Reports", "fas fa-user-tie"),
    ("delivery", "Delivery", "Delivery & Logistics", "fas fa-truck"),
]

SECTION_META = {
    key: {"key": key, "label": label, "module": module, "icon": icon}
    for key, label, module, icon in REPORT_SECTIONS
}

# Cost/profit keys redacted when user lacks can_view_cost
SENSITIVE_COST_KEYS = {
    "purchase_price", "purchase_cost", "cogs", "stock_value",
    "gross_profit", "net_profit", "profit_margin", "profit",
    "cost", "total_cost", "unit_cost", "amount",
}


def _to_float(value):
    if value is None or value == "":
        return 0.0
    if isinstance(value, Decimal):
        return float(value)
    try:
        num = float(value)
        return 0.0 if (num != num or num in (float("inf"), float("-inf"))) else num
    except (TypeError, ValueError):
        return 0.0


def _to_int(value):
    return int(round(_to_float(value)))


def _round2(value):
    return round(_to_float(value), 2)


def _fmt_date(val):
    if val is None:
        return "—"
    if isinstance(val, datetime.datetime):
        return val.strftime("%Y-%m-%d %H:%M")
    if isinstance(val, datetime.date):
        return val.strftime("%Y-%m-%d")
    return str(val)


def _fmt_month(val):
    if val is None:
        return "Unknown"
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val.strftime("%Y-%m")
    s = str(val)
    return s[:7] if len(s) >= 7 else s


def _gst_state_code(gst_number):
    if not gst_number:
        return None
    s = str(gst_number).strip()
    if len(s) >= 2 and s[:2].isdigit():
        return s[:2]
    return None


def _split_gst(total_tax, company_gst, party_gst):
    """Split total GST into CGST, SGST, IGST using GSTIN 2-digit state codes."""
    tax = _round2(total_tax)
    if tax == 0:
        return 0.0, 0.0, 0.0
    c_code = _gst_state_code(company_gst)
    p_code = _gst_state_code(party_gst)
    if c_code and p_code and c_code != p_code:
        return 0.0, 0.0, tax
    cgst = _round2(tax / 2.0)
    sgst = _round2(tax - cgst)
    return cgst, sgst, 0.0


def _date_clause(col_expr, start_date, end_date):
    clauses = []
    params = []
    if start_date:
        clauses.append(f"DATE({col_expr}) >= %s")
        params.append(start_date)
    if end_date:
        clauses.append(f"DATE({col_expr}) <= %s")
        params.append(end_date)
    return (" AND " + " AND ".join(clauses)) if clauses else "", params


def _safe_search(rows, term):
    if not term:
        return rows
    needle = str(term).strip().lower()
    if not needle:
        return rows
    return [
        r for r in rows
        if any(needle in str(v).lower() for v in r.values() if v is not None)
    ]


def _normalize_payment_bucket(status_val, balance_due):
    s = (status_val or "").strip().upper()
    if balance_due <= 0.01 or s == "PAID":
        return "Paid"
    if s in ("PARTIALLY PAID", "PARTIAL"):
        return "Partial"
    return "Pending"


class ReportModel:
    """Unified, real-database reporting engine backing cards, charts, tables, and exports."""

    _table_columns_cache = {}

    @classmethod
    def _get_columns(cls, table_name):
        if table_name not in cls._table_columns_cache:
            try:
                rows = Database.fetch_all(f"SHOW COLUMNS FROM `{table_name}`")
                cls._table_columns_cache[table_name] = {r["Field"] for r in rows if "Field" in r}
            except Exception as err:
                logger.warning("Could not inspect columns for %s: %s", table_name, err)
                cls._table_columns_cache[table_name] = set()
        return cls._table_columns_cache[table_name]

    @classmethod
    def _table_exists(cls, table_name):
        return bool(cls._get_columns(table_name))

    @classmethod
    def _has_col(cls, table_name, col_name):
        return col_name in cls._get_columns(table_name)

    @classmethod
    def clear_schema_cache(cls):
        cls._table_columns_cache.clear()

    # ------------------------------------------------------------------
    # Public Dispatcher
    # ------------------------------------------------------------------
    @classmethod
    def get_section_report(
        cls,
        section,
        filters=None,
        user_scope=None,
        delivery_driver_id=None,
        can_view_cost=True,
    ):
        filters = filters or {}
        start_date = (filters.get("start_date") or "").strip() or None
        end_date = (filters.get("end_date") or "").strip() or None
        search = (filters.get("search") or "").strip()
        company_id = filters.get("company_id")
        branch_id = filters.get("branch_id")

        company = CompanyModel.get_settings(company_id=company_id) or {}
        currency = company.get("currency_symbol") or company.get("currency") or "₹"
        company_gst = company.get("gst_number") or ""

        handlers = {
            "dashboard": cls._dashboard_report,
            "sales": cls._sales_report,
            "purchases": cls._purchases_report,
            "stock": cls._stock_report,
            "gst": cls._gst_report,
            "pnl": cls._pnl_report,
            "customer": cls._customer_report,
            "supplier": cls._supplier_report,
            "employee": cls._employee_report,
            "delivery": cls._delivery_report,
        }
        handler = handlers.get(section)
        if not handler:
            raise ValueError(f"Unknown report section: {section}")

        payload = handler(
            start_date=start_date,
            end_date=end_date,
            filters=filters,
            user_scope=user_scope,
            delivery_driver_id=delivery_driver_id,
            company_gst=company_gst,
            currency=currency,
            can_view_cost=can_view_cost,
        )

        # Apply search consistently to subtab rows (preserve totals note)
        if search:
            for sub in payload.get("subtabs", {}).values():
                sub["rows"] = _safe_search(sub.get("rows", []), search)
                sub["total_rows"] = len(sub["rows"])
                sub["footer"] = cls._recompute_footer(sub["columns"], sub["rows"])

        payload.update({
            "section": section,
            "label": SECTION_META[section]["label"],
            "module": SECTION_META[section]["module"],
            "currency": currency,
            "filters": {
                "start_date": start_date or "",
                "end_date": end_date or "",
                "search": search,
                "company_id": company_id,
                "branch_id": branch_id,
            },
            "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        return payload

    @staticmethod
    def _recompute_footer(columns, rows):
        footer = {}
        for col in columns:
            if col.get("sum") and rows:
                key = col["key"]
                total = sum(_to_float(r.get(key)) for r in rows)
                footer[key] = _round2(total) if col.get("type") == "currency" else (
                    _round2(total) if col.get("type") == "number" else _to_int(total)
                )
        return footer

    @classmethod
    def _build_subtab(cls, key, label, columns, rows, footer=None):
        return {
            "key": key,
            "label": label,
            "columns": columns,
            "rows": rows,
            "total_rows": len(rows),
            "footer": footer if footer is not None else cls._recompute_footer(columns, rows),
        }

    # ------------------------------------------------------------------
    # Shared Core Queries (reused across Dashboard, Sales, GST, P&L, CRM)
    # ------------------------------------------------------------------
    @classmethod
    def _tenant_clauses(cls, table_name, alias, filters):
        """Return parameterized company_id / branch_id WHERE fragments when columns exist."""
        filters = filters or {}
        clauses = []
        params = []
        cid = filters.get("company_id")
        bid = filters.get("branch_id")
        prefix = f"{alias}." if alias else ""
        if cid is not None and cls._has_col(table_name, "company_id"):
            clauses.append(f"{prefix}company_id = %s")
            params.append(int(cid))
        if bid is not None and cls._has_col(table_name, "branch_id"):
            clauses.append(f"{prefix}branch_id = %s")
            params.append(int(bid))
        return clauses, params

    @classmethod
    def _fetch_sales_rows(cls, start_date=None, end_date=None, user_scope=None, exclude_voided=True, filters=None):
        where_parts = ["1=1"]
        params = []
        tc, tp = cls._tenant_clauses("sales", "s", filters)
        where_parts.extend(tc)
        params.extend(tp)
        if exclude_voided and cls._has_col("sales", "status"):
            where_parts.append("COALESCE(s.status, 'Active') != 'Voided'")
        if user_scope:
            uid, utype = user_scope
            where_parts.append("s.created_by = %s")
            params.append(uid)
            if cls._has_col("sales", "created_by_type"):
                where_parts.append("COALESCE(s.created_by_type, 'user') = %s")
                params.append(utype)
        dc, dp = _date_clause("s.sale_date", start_date, end_date)
        if dc:
            where_parts.append(dc[5:])  # strip leading ' AND '
            params.extend(dp)

        status_expr = "COALESCE(s.status, 'Active')" if cls._has_col("sales", "status") else "'Active'"
        created_type_expr = "COALESCE(s.created_by_type, 'user')" if cls._has_col("sales", "created_by_type") else "'user'"
        has_emp = cls._table_exists("employees")
        emp_join = "LEFT JOIN employees e ON s.created_by = e.id" if has_emp else ""
        emp_name_expr = (
            f"CASE WHEN {created_type_expr} = 'employee' THEN COALESCE(e.full_name, s.cashier_name, 'Employee') "
            f"ELSE COALESCE(u.name, u.username, s.cashier_name, 'System') END"
            if has_emp else "COALESCE(u.name, u.username, s.cashier_name, 'System')"
        )
        pay_valid = """
            COALESCE((
                SELECT SUM(p.total_paid)
                FROM payments p
                WHERE p.sale_id = s.id
                  AND p.purchase_id IS NULL
                  AND UPPER(COALESCE(p.payment_status, '')) NOT IN ('FAILED', 'CANCELLED', 'VOID', 'REFUNDED')
            ), 0)
        """
        pay_methods = """
            (SELECT GROUP_CONCAT(DISTINCT p.payment_method ORDER BY p.id SEPARATOR ', ')
             FROM payments p
             WHERE p.sale_id = s.id
               AND p.purchase_id IS NULL
               AND UPPER(COALESCE(p.payment_status, '')) NOT IN ('FAILED', 'CANCELLED', 'VOID', 'REFUNDED'))
        """

        query = f"""
            SELECT
                s.id,
                s.invoice_number,
                s.customer_id,
                COALESCE(c.name, 'Walk-in Customer') AS customer_name,
                COALESCE(c.phone, '') AS customer_phone,
                COALESCE(c.gst_number, '') AS customer_gst,
                s.sale_date,
                COALESCE(s.subtotal, 0) AS subtotal,
                COALESCE(s.tax_amount, 0) AS tax_amount,
                COALESCE(s.discount_amount, 0) AS discount_amount,
                COALESCE(s.round_off, 0) AS round_off,
                COALESCE(s.grand_total, 0) AS grand_total,
                COALESCE(s.payment_status, 'UNPAID') AS payment_status,
                COALESCE(s.is_credit_sale, 0) AS is_credit_sale,
                s.credit_due_date,
                {status_expr} AS sale_status,
                {created_type_expr} AS created_by_type,
                s.created_by,
                {emp_name_expr} AS staff_name,
                {pay_valid} AS amount_paid,
                COALESCE({pay_methods}, 'N/A') AS payment_methods
            FROM sales s
            LEFT JOIN customers c ON s.customer_id = c.id
            LEFT JOIN users u ON s.created_by = u.id
            {emp_join}
            WHERE {' AND '.join(where_parts)}
            ORDER BY s.sale_date DESC, s.id DESC
        """
        rows = Database.fetch_all(query, tuple(params))
        for r in rows:
            grand = _round2(r.get("grand_total"))
            paid = _round2(r.get("amount_paid"))
            # Trust PAID status when no payment rows exist on legacy imports
            if paid == 0 and (r.get("payment_status") or "").strip().upper() == "PAID":
                paid = grand
            paid = min(paid, grand) if grand > 0 else 0.0
            bal = _round2(max(grand - paid, 0.0))
            r["grand_total"] = grand
            r["subtotal"] = _round2(r.get("subtotal"))
            r["tax_amount"] = _round2(r.get("tax_amount"))
            r["discount_amount"] = _round2(r.get("discount_amount"))
            r["amount_paid"] = paid
            r["balance_due"] = bal
            r["status_bucket"] = _normalize_payment_bucket(r.get("payment_status"), bal)
        return rows

    @classmethod
    def _fetch_sales_returns(cls, start_date=None, end_date=None, user_scope=None, approved_only=False):
        if not cls._table_exists("sales_returns"):
            return []
        where_parts = ["1=1"]
        params = []
        has_approval = cls._has_col("sales_returns", "approval_status")
        if approved_only and has_approval:
            where_parts.append("COALESCE(r.approval_status, 'Approved') = 'Approved'")
        if user_scope:
            uid, utype = user_scope
            where_parts.append("r.created_by = %s")
            params.append(uid)
            if cls._has_col("sales_returns", "created_by_type"):
                where_parts.append("COALESCE(r.created_by_type, 'user') = %s")
                params.append(utype)
        dc, dp = _date_clause("r.return_date", start_date, end_date)
        if dc:
            where_parts.append(dc[5:])
            params.extend(dp)

        approval_expr = "COALESCE(r.approval_status, 'Approved')" if has_approval else "'Approved'"
        query = f"""
            SELECT
                r.id,
                r.return_number,
                r.invoice_number,
                r.original_sale_id,
                r.customer_id,
                COALESCE(c.name, 'Walk-in Customer') AS customer_name,
                r.return_date,
                COALESCE(r.total_refund, 0) AS total_refund,
                COALESCE(r.reason, '') AS reason,
                {approval_expr} AS approval_status,
                r.created_by
            FROM sales_returns r
            LEFT JOIN customers c ON r.customer_id = c.id
            WHERE {' AND '.join(where_parts)}
            ORDER BY r.return_date DESC, r.id DESC
        """
        return Database.fetch_all(query, tuple(params))

    @classmethod
    def _fetch_sale_items_agg(cls, start_date=None, end_date=None, user_scope=None):
        where_parts = ["1=1"]
        params = []
        if cls._has_col("sales", "status"):
            where_parts.append("COALESCE(s.status, 'Active') != 'Voided'")
        if user_scope:
            uid, utype = user_scope
            where_parts.append("s.created_by = %s")
            params.append(uid)
            if cls._has_col("sales", "created_by_type"):
                where_parts.append("COALESCE(s.created_by_type, 'user') = %s")
                params.append(utype)
        dc, dp = _date_clause("s.sale_date", start_date, end_date)
        if dc:
            where_parts.append(dc[5:])
            params.extend(dp)

        query = f"""
            SELECT
                COALESCE(si.product_id, 0) AS product_id,
                COALESCE(p.name, si.product_name, 'Deleted Product') AS product_name,
                COALESCE(cat.name, 'Uncategorized') AS category_name,
                COALESCE(si.hsn_code, p.hsn_code, '') AS hsn_code,
                SUM(COALESCE(si.quantity, 0)) AS qty_sold,
                SUM(COALESCE(si.quantity, 0) * COALESCE(si.purchase_price, 0)) AS total_cost,
                SUM(COALESCE(si.gst_amount, 0)) AS gst_amount,
                SUM(COALESCE(si.total_price, 0)) AS total_revenue
            FROM sale_items si
            JOIN sales s ON si.sale_id = s.id
            LEFT JOIN products p ON si.product_id = p.id
            LEFT JOIN categories cat ON p.category_id = cat.id
            WHERE {' AND '.join(where_parts)}
            GROUP BY COALESCE(si.product_id, 0), COALESCE(p.name, si.product_name, 'Deleted Product'),
                     COALESCE(cat.name, 'Uncategorized'), COALESCE(si.hsn_code, p.hsn_code, '')
            ORDER BY total_revenue DESC
        """
        return Database.fetch_all(query, tuple(params))

    @classmethod
    def _fetch_purchases_rows(cls, start_date=None, end_date=None, approved_only=True, filters=None):
        where_parts = ["1=1"]
        params = []
        tc, tp = cls._tenant_clauses("purchases", "p", filters)
        where_parts.extend(tc)
        params.extend(tp)
        has_approval = cls._has_col("purchases", "approval_status")
        if approved_only and has_approval:
            where_parts.append("COALESCE(p.approval_status, 'Approved') = 'Approved'")
        dc, dp = _date_clause("p.purchase_date", start_date, end_date)
        if dc:
            where_parts.append(dc[5:])
            params.extend(dp)

        approval_expr = "COALESCE(p.approval_status, 'Approved')" if has_approval else "'Approved'"
        created_type_expr = "COALESCE(p.created_by_type, 'user')" if cls._has_col("purchases", "created_by_type") else "'user'"
        has_emp = cls._table_exists("employees")
        emp_join = "LEFT JOIN employees e ON p.created_by = e.id" if has_emp else ""
        emp_name_expr = (
            f"CASE WHEN {created_type_expr} = 'employee' THEN COALESCE(e.full_name, 'Employee') "
            f"ELSE COALESCE(u.name, u.username, 'System') END"
            if has_emp else "COALESCE(u.name, u.username, 'System')"
        )
        pay_valid = """
            COALESCE((
                SELECT SUM(pay.total_paid)
                FROM payments pay
                WHERE pay.purchase_id = p.id
                  AND UPPER(COALESCE(pay.payment_status, '')) NOT IN ('FAILED', 'CANCELLED', 'VOID', 'REFUNDED')
            ), 0)
        """
        query = f"""
            SELECT
                p.id,
                p.purchase_number,
                p.supplier_id,
                COALESCE(sp.name, 'Unknown Supplier') AS supplier_name,
                COALESCE(sp.phone, '') AS supplier_phone,
                COALESCE(sp.gst_number, '') AS supplier_gst,
                p.purchase_date,
                COALESCE(p.subtotal, 0) AS subtotal,
                COALESCE(p.tax_amount, 0) AS tax_amount,
                COALESCE(p.grand_total, 0) AS grand_total,
                COALESCE(p.payment_status, 'Unpaid') AS payment_status,
                {approval_expr} AS approval_status,
                {created_type_expr} AS created_by_type,
                p.created_by,
                {emp_name_expr} AS staff_name,
                COALESCE((SELECT SUM(pi.quantity) FROM purchase_items pi WHERE pi.purchase_id = p.id), 0) AS total_items,
                {pay_valid} AS amount_paid
            FROM purchases p
            LEFT JOIN suppliers sp ON p.supplier_id = sp.id
            LEFT JOIN users u ON p.created_by = u.id
            {emp_join}
            WHERE {' AND '.join(where_parts)}
            ORDER BY p.purchase_date DESC, p.id DESC
        """
        rows = Database.fetch_all(query, tuple(params))
        for r in rows:
            grand = _round2(r.get("grand_total"))
            paid = _round2(r.get("amount_paid"))
            if paid == 0 and (r.get("payment_status") or "").strip().upper() == "PAID":
                paid = grand
            paid = min(paid, grand) if grand > 0 else 0.0
            bal = _round2(max(grand - paid, 0.0))
            r["subtotal"] = _round2(r.get("subtotal"))
            r["tax_amount"] = _round2(r.get("tax_amount"))
            r["grand_total"] = grand
            r["amount_paid"] = paid
            r["balance_due"] = bal
            r["total_items"] = _to_int(r.get("total_items"))
            r["status_bucket"] = _normalize_payment_bucket(r.get("payment_status"), bal)
        return rows

    @classmethod
    def _fetch_purchase_returns(cls, start_date=None, end_date=None):
        results = []
        if cls._table_exists("purchase_returns"):
            dc, dp = _date_clause("pr.return_date", start_date, end_date)
            query = f"""
                SELECT
                    pr.id,
                    pr.return_number,
                    pr.purchase_id,
                    COALESCE(p.purchase_number, '—') AS purchase_number,
                    COALESCE(sp.name, 'Unknown Supplier') AS supplier_name,
                    pr.return_date,
                    COALESCE(pr.total_refund, 0) AS total_refund,
                    COALESCE(pr.reason, '') AS reason
                FROM purchase_returns pr
                LEFT JOIN purchases p ON pr.purchase_id = p.id
                LEFT JOIN suppliers sp ON pr.supplier_id = sp.id
                WHERE 1=1 {dc}
                ORDER BY pr.return_date DESC, pr.id DESC
            """
            for r in Database.fetch_all(query, tuple(dp)):
                results.append({
                    "return_number": r.get("return_number") or f"PR-{r.get('id')}",
                    "purchase_number": r.get("purchase_number") or "—",
                    "supplier_name": r.get("supplier_name") or "Unknown Supplier",
                    "return_date": _fmt_date(r.get("return_date")),
                    "total_refund": _round2(r.get("total_refund")),
                    "reason": r.get("reason") or "—",
                    "source": "Purchase Returns",
                })
        if cls._table_exists("erp_generic_data"):
            dc, dp = _date_clause("created_at", start_date, end_date)
            rows = Database.fetch_all(
                f"SELECT id, data_json, created_at FROM erp_generic_data WHERE module_name = 'purchases_returns' {dc} ORDER BY created_at DESC",
                tuple(dp),
            )
            for r in rows:
                try:
                    data = json.loads(r.get("data_json") or "{}")
                except (TypeError, ValueError):
                    data = {}
                results.append({
                    "return_number": f"PR-GEN-{r.get('id')}",
                    "purchase_number": data.get("purchase_number") or "—",
                    "supplier_name": data.get("supplier") or "Unknown Supplier",
                    "return_date": _fmt_date(r.get("created_at")),
                    "total_refund": _round2(data.get("amount")),
                    "reason": data.get("reason") or "Manual entry",
                    "source": "Manual",
                })
        return results

    @classmethod
    def _fetch_expenses_rows(cls, start_date=None, end_date=None):
        rows = []
        if cls._table_exists("expenses"):
            dc, dp = _date_clause("e.expense_date", start_date, end_date)
            query = f"""
                SELECT
                    e.id,
                    e.expense_date,
                    COALESCE(ec.name, 'General') AS category_name,
                    COALESCE(e.description, 'Operating Expense') AS description,
                    COALESCE(e.amount, 0) AS amount,
                    'Expense' AS expense_type
                FROM expenses e
                LEFT JOIN expense_categories ec ON e.category_id = ec.id
                WHERE 1=1 {dc}
                ORDER BY e.expense_date DESC, e.id DESC
            """
            for r in Database.fetch_all(query, tuple(dp)):
                rows.append({
                    "date": _fmt_date(r.get("expense_date")),
                    "month": _fmt_month(r.get("expense_date")),
                    "category": r.get("category_name") or "General",
                    "description": r.get("description") or "Operating Expense",
                    "type": "Operating Expense",
                    "amount": _round2(r.get("amount")),
                })
        if cls._table_exists("payroll"):
            dc, dp = _date_clause("COALESCE(pr.payment_date, pr.created_at)", start_date, end_date)
            query = f"""
                SELECT
                    pr.id,
                    COALESCE(pr.payment_date, pr.created_at) AS pay_date,
                    COALESCE(emp.full_name, 'Employee') AS employee_name,
                    pr.month,
                    pr.year,
                    COALESCE(pr.net_salary, 0) AS net_salary
                FROM payroll pr
                LEFT JOIN employees emp ON pr.employee_id = emp.id
                WHERE UPPER(COALESCE(pr.status, '')) = 'PAID' {dc}
                ORDER BY pay_date DESC, pr.id DESC
            """
            for r in Database.fetch_all(query, tuple(dp)):
                rows.append({
                    "date": _fmt_date(r.get("pay_date")),
                    "month": _fmt_month(r.get("pay_date")),
                    "category": "Payroll",
                    "description": f"Salary — {r.get('employee_name')} ({r.get('month')} {r.get('year')})",
                    "type": "Payroll",
                    "amount": _round2(r.get("net_salary")),
                })
        return rows

    @classmethod
    def _fetch_products_rows(cls):
        active_filter = "WHERE COALESCE(p.is_active, 1) = 1" if cls._has_col("products", "is_active") else ""
        query = f"""
            SELECT
                p.id,
                p.name,
                COALESCE(p.barcode, '') AS barcode,
                COALESCE(cat.name, 'Uncategorized') AS category_name,
                COALESCE(p.purchase_price, 0) AS purchase_price,
                COALESCE(p.selling_price, 0) AS selling_price,
                COALESCE(p.gst_percent, 0) AS gst_percent,
                COALESCE(p.stock_quantity, 0) AS stock_quantity,
                COALESCE(p.min_stock, 0) AS min_stock,
                COALESCE(p.unit, 'pcs') AS unit
            FROM products p
            LEFT JOIN categories cat ON p.category_id = cat.id
            {active_filter}
            ORDER BY p.name ASC
        """
        rows = Database.fetch_all(query)
        for r in rows:
            qty = _to_int(r.get("stock_quantity"))
            min_qty = _to_int(r.get("min_stock"))
            pp = _round2(r.get("purchase_price"))
            sp = _round2(r.get("selling_price"))
            r["stock_quantity"] = qty
            r["min_stock"] = min_qty
            r["purchase_price"] = pp
            r["selling_price"] = sp
            r["stock_value"] = _round2(qty * pp)
            r["retail_value"] = _round2(qty * sp)
            if qty <= 0:
                r["stock_status"] = "Out of Stock"
            elif qty <= min_qty:
                r["stock_status"] = "Low Stock"
            else:
                r["stock_status"] = "In Stock"
        return rows

    @classmethod
    def _fetch_stock_movements(cls, start_date=None, end_date=None):
        if not cls._table_exists("stock_history"):
            return []
        dc, dp = _date_clause("sh.transaction_date", start_date, end_date)
        query = f"""
            SELECT
                sh.id,
                sh.transaction_date,
                COALESCE(p.name, 'Deleted Product') AS product_name,
                COALESCE(cat.name, 'Uncategorized') AS category_name,
                COALESCE(sh.transaction_type, 'Adjustment') AS transaction_type,
                COALESCE(sh.quantity, 0) AS quantity,
                COALESCE(sh.reason, '') AS reason,
                COALESCE(u.name, u.username, 'System') AS user_name
            FROM stock_history sh
            LEFT JOIN products p ON sh.product_id = p.id
            LEFT JOIN categories cat ON p.category_id = cat.id
            LEFT JOIN users u ON sh.user_id = u.id
            WHERE 1=1 {dc}
            ORDER BY sh.transaction_date DESC, sh.id DESC
        """
        rows = Database.fetch_all(query, tuple(dp))
        for r in rows:
            t = (r.get("transaction_type") or "").lower()
            qty = _to_int(r.get("quantity"))
            r["quantity"] = abs(qty)
            r["direction"] = "Out" if ("out" in t or "sale" in t or "damage" in t or qty < 0) else "In"
        return rows

    @classmethod
    def _fetch_deliveries_rows(cls, start_date=None, end_date=None, assigned_driver_id=None, filters=None):
        if not cls._table_exists("deliveries"):
            return []
        where_parts = ["1=1"]
        params = []
        tc, tp = cls._tenant_clauses("deliveries", "d", filters)
        where_parts.extend(tc)
        params.extend(tp)
        if assigned_driver_id is not None:
            where_parts.append("d.driver_id = %s")
            params.append(assigned_driver_id)
        dc, dp = _date_clause("COALESCE(d.delivery_date, d.created_at)", start_date, end_date)
        if dc:
            where_parts.append(dc[5:])
            params.extend(dp)
        query = f"""
            SELECT
                d.id,
                d.delivery_number,
                d.invoice_id,
                COALESCE(s.invoice_number, '—') AS invoice_number,
                COALESCE(d.customer_name, '—') AS customer_name,
                COALESCE(d.phone, '') AS phone,
                COALESCE(d.address, '') AS address,
                COALESCE(d.amount, 0) AS amount,
                d.delivery_date,
                d.driver_id,
                COALESCE(e.full_name, 'Unassigned') AS driver_name,
                COALESCE(d.status, 'Pending') AS status,
                COALESCE(d.notes, '') AS notes,
                d.created_at,
                d.completed_at
            FROM deliveries d
            LEFT JOIN sales s ON d.invoice_id = s.id
            LEFT JOIN employees e ON d.driver_id = e.id
            WHERE {' AND '.join(where_parts)}
            ORDER BY d.delivery_date DESC, d.id DESC
        """
        return Database.fetch_all(query, tuple(params))

    # ------------------------------------------------------------------
    # 1. DASHBOARD REPORT
    # ------------------------------------------------------------------
    @classmethod
    def _dashboard_report(cls, start_date, end_date, user_scope, company_gst, currency, can_view_cost, **kwargs):
        sales = cls._fetch_sales_rows(start_date, end_date, user_scope=user_scope, filters=kwargs.get("filters"))
        sales_returns = cls._fetch_sales_returns(start_date, end_date, user_scope=user_scope, approved_only=True)
        purchases = cls._fetch_purchases_rows(start_date, end_date, filters=kwargs.get("filters")) if can_view_cost else []
        purchase_returns = cls._fetch_purchase_returns(start_date, end_date) if can_view_cost else []
        products = cls._fetch_products_rows()
        expenses = cls._fetch_expenses_rows(start_date, end_date) if can_view_cost else []

        gross_sales = _round2(sum(r["grand_total"] for r in sales))
        sales_tax = _round2(sum(r["tax_amount"] for r in sales))
        sales_refunds = _round2(sum(_to_float(r.get("total_refund")) for r in sales_returns))
        sales_revenue_excl_gst = _round2(sum(r["subtotal"] - r["discount_amount"] for r in sales) - sales_refunds)
        sales_paid = _round2(sum(r["amount_paid"] for r in sales))
        sales_outstanding = _round2(sum(r["balance_due"] for r in sales if r["balance_due"] > 0.01))

        gross_purchases = _round2(sum(r["grand_total"] for r in purchases))
        purch_tax = _round2(sum(r["tax_amount"] for r in purchases))
        purch_refunds = _round2(sum(_to_float(r.get("total_refund")) for r in purchase_returns))
        purch_cost_excl_gst = _round2(sum(r["subtotal"] for r in purchases) - purch_refunds)
        purch_paid = _round2(sum(r["amount_paid"] for r in purchases))
        purch_outstanding = _round2(sum(r["balance_due"] for r in purchases if r["balance_due"] > 0.01))

        total_expenses = _round2(sum(r["amount"] for r in expenses))
        gross_profit = _round2(sales_revenue_excl_gst - purch_cost_excl_gst)
        net_profit = _round2(gross_profit - total_expenses)
        profit_margin = _round2((net_profit / sales_revenue_excl_gst) * 100) if sales_revenue_excl_gst > 0 else 0.0

        total_stock_qty = sum(r["stock_quantity"] for r in products)
        total_stock_value = _round2(sum(r["stock_value"] for r in products))
        low_stock_cnt = sum(1 for r in products if r["stock_status"] == "Low Stock")
        out_stock_cnt = sum(1 for r in products if r["stock_status"] == "Out of Stock")

        # Subtabs
        sales_summary_rows = [
            {"metric": "Active Invoices", "count": len(sales), "amount": gross_sales},
            {"metric": "Subtotal (Before GST & Discounts)", "count": len(sales), "amount": _round2(sum(r["subtotal"] for r in sales))},
            {"metric": "Total Discounts", "count": sum(1 for r in sales if r["discount_amount"] > 0), "amount": _round2(sum(r["discount_amount"] for r in sales))},
            {"metric": "GST Collected", "count": len(sales), "amount": sales_tax},
            {"metric": "Approved Sales Returns", "count": len(sales_returns), "amount": sales_refunds},
            {"metric": "Amount Collected", "count": sum(1 for r in sales if r["amount_paid"] > 0), "amount": sales_paid},
            {"metric": "Customer Outstanding", "count": sum(1 for r in sales if r["balance_due"] > 0.01), "amount": sales_outstanding},
        ]
        purchase_summary_rows = [
            {"metric": "Approved Purchase Bills", "count": len(purchases), "amount": gross_purchases},
            {"metric": "Purchase Subtotal (Excl. GST)", "count": len(purchases), "amount": _round2(sum(r["subtotal"] for r in purchases))},
            {"metric": "Input GST", "count": len(purchases), "amount": purch_tax},
            {"metric": "Purchase Returns", "count": len(purchase_returns), "amount": purch_refunds},
            {"metric": "Amount Paid to Suppliers", "count": sum(1 for r in purchases if r["amount_paid"] > 0), "amount": purch_paid},
            {"metric": "Supplier Outstanding", "count": sum(1 for r in purchases if r["balance_due"] > 0.01), "amount": purch_outstanding},
        ] if can_view_cost else []
        stock_summary_rows = [
            {"metric": "Total Active Products", "count": len(products), "value": total_stock_value if can_view_cost else 0.0},
            {"metric": "Total Units in Stock", "count": total_stock_qty, "value": total_stock_value if can_view_cost else 0.0},
            {"metric": "In Stock Products", "count": sum(1 for r in products if r["stock_status"] == "In Stock"), "value": _round2(sum(r["stock_value"] for r in products if r["stock_status"] == "In Stock")) if can_view_cost else 0.0},
            {"metric": "Low Stock Products", "count": low_stock_cnt, "value": _round2(sum(r["stock_value"] for r in products if r["stock_status"] == "Low Stock")) if can_view_cost else 0.0},
            {"metric": "Out of Stock Products", "count": out_stock_cnt, "value": 0.0},
        ]
        pnl_rows = [
            {"line_item": "Net Revenue (Excl. GST, Less Returns)", "amount": sales_revenue_excl_gst},
            {"line_item": "Less: Purchase Cost (Excl. GST, Less Returns)", "amount": purch_cost_excl_gst},
            {"line_item": "Gross Profit", "amount": gross_profit},
            {"line_item": "Less: Operating Expenses & Paid Payroll", "amount": total_expenses},
            {"line_item": "Net Profit", "amount": net_profit},
            {"line_item": "Profit Margin (%)", "amount": profit_margin},
        ] if can_view_cost else []

        outstanding_rows = [
            {
                "type": "Customer Receivable",
                "reference": r["invoice_number"],
                "party": r["customer_name"],
                "date": _fmt_date(r["sale_date"]),
                "total": r["grand_total"],
                "paid": r["amount_paid"],
                "balance_due": r["balance_due"],
                "status": r["status_bucket"],
            }
            for r in sales if r["balance_due"] > 0.01
        ]
        if can_view_cost:
            outstanding_rows.extend([
                {
                    "type": "Supplier Payable",
                    "reference": r["purchase_number"],
                    "party": r["supplier_name"],
                    "date": _fmt_date(r["purchase_date"]),
                    "total": r["grand_total"],
                    "paid": r["amount_paid"],
                    "balance_due": r["balance_due"],
                    "status": r["status_bucket"],
                }
                for r in purchases if r["balance_due"] > 0.01
            ])
        outstanding_rows.sort(key=lambda x: x["balance_due"], reverse=True)

        # Recent activity from audit_logs / activity_logs
        activity_rows = []
        if cls._table_exists("audit_logs"):
            dc, dp = _date_clause("created_at", start_date, end_date)
            for r in Database.fetch_all(
                f"SELECT created_at, COALESCE(username, 'System') AS user, action, COALESCE(ip_address, '—') AS ip FROM audit_logs WHERE 1=1 {dc} ORDER BY created_at DESC LIMIT 100",
                tuple(dp),
            ):
                activity_rows.append({
                    "timestamp": _fmt_date(r.get("created_at")),
                    "user": r.get("user") or "System",
                    "action": r.get("action") or "—",
                    "source": "Audit Log",
                    "ip_address": r.get("ip") or "—",
                })

        cards = [
            {"label": "Gross Sales", "value": gross_sales, "type": "currency", "meta": f"{len(sales)} invoices", "tone": "primary"},
            {"label": "Customer Outstanding", "value": sales_outstanding, "type": "currency", "meta": f"{sum(1 for r in sales if r['balance_due'] > 0.01)} open invoices", "tone": "warning"},
            {"label": "Stock Units", "value": total_stock_qty, "type": "int", "meta": f"{low_stock_cnt} low · {out_stock_cnt} out", "tone": "neutral"},
        ]
        if can_view_cost:
            cards.insert(1, {"label": "Purchases", "value": gross_purchases, "type": "currency", "meta": f"{len(purchases)} bills", "tone": "neutral"})
            cards.insert(2, {"label": "Net Profit", "value": net_profit, "type": "currency", "meta": f"{profit_margin:.1f}% margin", "tone": "success" if net_profit >= 0 else "danger"})
            cards.append({"label": "Stock Value", "value": total_stock_value, "type": "currency", "meta": f"{len(products)} active SKUs", "tone": "primary"})

        # Monthly Revenue vs Purchases vs Expenses chart
        months = sorted({_fmt_month(r["sale_date"]) for r in sales} | {_fmt_month(r["purchase_date"]) for r in purchases} | {r["month"] for r in expenses})
        rev_by_m = defaultdict(float)
        pur_by_m = defaultdict(float)
        exp_by_m = defaultdict(float)
        for r in sales:
            rev_by_m[_fmt_month(r["sale_date"])] += r["subtotal"] - r["discount_amount"]
        for r in purchases:
            pur_by_m[_fmt_month(r["purchase_date"])] += r["subtotal"]
        for r in expenses:
            exp_by_m[r["month"]] += r["amount"]

        charts = [
            {
                "id": "dashOverviewChart",
                "title": "Sales vs Purchases & Expenses (Monthly)" if can_view_cost else "Monthly Sales Trend",
                "type": "bar",
                "format": "currency",
                "labels": months or ["No Data"],
                "datasets": (
                    [
                        {"label": "Revenue (Excl. GST)", "data": [_round2(rev_by_m[m]) for m in months] or [0], "color": "#1d4ed8"},
                        {"label": "Purchases (Excl. GST)", "data": [_round2(pur_by_m[m]) for m in months] or [0], "color": "#b45309"},
                        {"label": "Expenses", "data": [_round2(exp_by_m[m]) for m in months] or [0], "color": "#b91c1c"},
                    ]
                    if can_view_cost
                    else [
                        {"label": "Revenue (Excl. GST)", "data": [_round2(rev_by_m[m]) for m in months] or [0], "color": "#1d4ed8"},
                    ]
                ),
            },
            {
                "id": "dashOutstandingChart",
                "title": "Outstanding Payments Breakdown",
                "type": "doughnut",
                "format": "currency",
                "labels": ["Customer Receivables", "Supplier Payables"] if can_view_cost else ["Collected", "Outstanding"],
                "datasets": [
                    {
                        "label": "Amount",
                        "data": [sales_outstanding, purch_outstanding] if can_view_cost else [sales_paid, sales_outstanding],
                        "colors": ["#1d4ed8", "#b45309"] if can_view_cost else ["#15803d", "#b91c1c"],
                    }
                ],
            },
        ]

        stock_cols = [
            {"key": "metric", "label": "Metric"},
            {"key": "count", "label": "Count", "type": "int", "align": "end"},
        ]
        if can_view_cost:
            stock_cols.append({"key": "value", "label": "Valuation", "type": "currency", "align": "end"})

        subtabs = {
            "sales_summary": cls._build_subtab(
                "sales_summary", "Sales Summary",
                [{"key": "metric", "label": "Metric"}, {"key": "count", "label": "Count", "type": "int", "align": "end"}, {"key": "amount", "label": "Amount", "type": "currency", "align": "end"}],
                sales_summary_rows, footer={},
            ),
            "purchase_summary": cls._build_subtab(
                "purchase_summary", "Purchase Summary",
                [{"key": "metric", "label": "Metric"}, {"key": "count", "label": "Count", "type": "int", "align": "end"}, {"key": "amount", "label": "Amount", "type": "currency", "align": "end"}],
                purchase_summary_rows, footer={},
            ),
            "stock_summary": cls._build_subtab(
                "stock_summary", "Stock Summary", stock_cols, stock_summary_rows, footer={},
            ),
            "pnl_summary": cls._build_subtab(
                "pnl_summary", "Profit & Loss",
                [{"key": "line_item", "label": "Line Item"}, {"key": "amount", "label": "Amount / %", "type": "number", "align": "end"}],
                pnl_rows, footer={},
            ),
            "outstanding": cls._build_subtab(
                "outstanding", "Outstanding Payments",
                [
                    {"key": "type", "label": "Type"},
                    {"key": "reference", "label": "Reference"},
                    {"key": "party", "label": "Party"},
                    {"key": "date", "label": "Date"},
                    {"key": "total", "label": "Total", "type": "currency", "align": "end", "sum": True},
                    {"key": "paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                    {"key": "balance_due", "label": "Balance Due", "type": "currency", "align": "end", "sum": True},
                    {"key": "status", "label": "Status", "type": "badge"},
                ],
                outstanding_rows,
            ),
            "recent_activity": cls._build_subtab(
                "recent_activity", "Recent Activity",
                [
                    {"key": "timestamp", "label": "Date / Time"},
                    {"key": "user", "label": "User"},
                    {"key": "action", "label": "Action"},
                    {"key": "ip_address", "label": "IP Address"},
                ],
                activity_rows, footer={},
            ),
        }
        if not can_view_cost:
            subtabs.pop("purchase_summary", None)
            subtabs.pop("pnl_summary", None)
        return {"summary_cards": cards, "charts": charts, "subtabs": subtabs}

    # ------------------------------------------------------------------
    # 2. SALES REPORT
    # ------------------------------------------------------------------
    @classmethod
    def _sales_report(cls, start_date, end_date, user_scope, can_view_cost, **kwargs):
        sales = cls._fetch_sales_rows(start_date, end_date, user_scope=user_scope, filters=kwargs.get("filters"))
        returns = cls._fetch_sales_returns(start_date, end_date, user_scope=user_scope)
        items_agg = cls._fetch_sale_items_agg(start_date, end_date, user_scope=user_scope)

        total_sales = _round2(sum(r["grand_total"] for r in sales))
        total_tax = _round2(sum(r["tax_amount"] for r in sales))
        total_discount = _round2(sum(r["discount_amount"] for r in sales))
        total_paid = _round2(sum(r["amount_paid"] for r in sales))
        total_pending = _round2(sum(r["balance_due"] for r in sales))
        approved_returns = _round2(sum(_to_float(r.get("total_refund")) for r in returns if (r.get("approval_status") or "").lower() == "approved"))
        avg_sale = _round2(total_sales / len(sales)) if sales else 0.0

        # Daily/monthly aggregation
        monthly = defaultdict(lambda: {"invoices": 0, "subtotal": 0.0, "tax": 0.0, "discount": 0.0, "grand_total": 0.0, "paid": 0.0, "pending": 0.0})
        daily = defaultdict(float)
        by_customer = defaultdict(lambda: {"invoices": 0, "total_sales": 0.0, "amount_paid": 0.0, "balance_due": 0.0})
        by_status = defaultdict(lambda: {"invoices": 0, "grand_total": 0.0, "amount_paid": 0.0, "balance_due": 0.0})
        for r in sales:
            m = _fmt_month(r["sale_date"])
            d = _fmt_date(r["sale_date"])[:10]
            monthly[m]["invoices"] += 1
            monthly[m]["subtotal"] += r["subtotal"]
            monthly[m]["tax"] += r["tax_amount"]
            monthly[m]["discount"] += r["discount_amount"]
            monthly[m]["grand_total"] += r["grand_total"]
            monthly[m]["paid"] += r["amount_paid"]
            monthly[m]["pending"] += r["balance_due"]
            daily[d] += r["grand_total"]

            ck = r["customer_name"]
            by_customer[ck]["invoices"] += 1
            by_customer[ck]["total_sales"] += r["grand_total"]
            by_customer[ck]["amount_paid"] += r["amount_paid"]
            by_customer[ck]["balance_due"] += r["balance_due"]

            sk = r["status_bucket"]
            by_status[sk]["invoices"] += 1
            by_status[sk]["grand_total"] += r["grand_total"]
            by_status[sk]["amount_paid"] += r["amount_paid"]
            by_status[sk]["balance_due"] += r["balance_due"]

        summary_rows = [
            {"period": m, "invoices": v["invoices"], "subtotal": _round2(v["subtotal"]), "discount": _round2(v["discount"]),
             "tax": _round2(v["tax"]), "grand_total": _round2(v["grand_total"]), "paid": _round2(v["paid"]), "pending": _round2(v["pending"])}
            for m, v in sorted(monthly.items())
        ]
        invoice_rows = [
            {
                "invoice_number": r["invoice_number"],
                "date": _fmt_date(r["sale_date"]),
                "customer": r["customer_name"],
                "staff": r["staff_name"],
                "payment_methods": r["payment_methods"],
                "subtotal": r["subtotal"],
                "tax": r["tax_amount"],
                "discount": r["discount_amount"],
                "grand_total": r["grand_total"],
                "paid": r["amount_paid"],
                "balance_due": r["balance_due"],
                "status": r["status_bucket"],
            }
            for r in sales
        ]
        customer_rows = sorted(
            [
                {"customer": k, "invoices": v["invoices"], "total_sales": _round2(v["total_sales"]),
                 "amount_paid": _round2(v["amount_paid"]), "balance_due": _round2(v["balance_due"])}
                for k, v in by_customer.items()
            ],
            key=lambda x: x["total_sales"], reverse=True,
        )
        product_rows = []
        for it in items_agg:
            row = {
                "product": it["product_name"],
                "category": it["category_name"],
                "qty_sold": _to_int(it["qty_sold"]),
                "gst_amount": _round2(it["gst_amount"]),
                "revenue": _round2(it["total_revenue"]),
            }
            if can_view_cost:
                cost = _round2(it["total_cost"])
                row["cost"] = cost
                row["profit"] = _round2(row["revenue"] - row["gst_amount"] - cost)
            product_rows.append(row)

        status_rows = [
            {"status": k, "invoices": v["invoices"], "grand_total": _round2(v["grand_total"]),
             "amount_paid": _round2(v["amount_paid"]), "balance_due": _round2(v["balance_due"])}
            for k, v in sorted(by_status.items())
        ]
        return_rows = [
            {
                "return_number": r["return_number"],
                "invoice_number": r.get("invoice_number") or "—",
                "date": _fmt_date(r.get("return_date")),
                "customer": r.get("customer_name") or "Walk-in Customer",
                "reason": r.get("reason") or "—",
                "status": r.get("approval_status") or "Approved",
                "refund_amount": _round2(r.get("total_refund")),
            }
            for r in returns
        ]

        cards = [
            {"label": "Total Sales", "value": total_sales, "type": "currency", "meta": f"{len(sales)} invoices · avg {avg_sale:,.2f}", "tone": "primary"},
            {"label": "Paid Amount", "value": total_paid, "type": "currency", "meta": "Collected", "tone": "success"},
            {"label": "Pending Balance", "value": total_pending, "type": "currency", "meta": "Receivables", "tone": "warning"},
            {"label": "GST Collected", "value": total_tax, "type": "currency", "meta": f"Discounts: {total_discount:,.2f}", "tone": "neutral"},
            {"label": "Sales Returns", "value": approved_returns, "type": "currency", "meta": f"{len(returns)} return records", "tone": "danger"},
        ]

        # Charts: daily/monthly sales, top products, top customers, paid vs pending
        trend_keys = sorted(daily.keys()) if len(daily) <= 31 and daily else sorted(monthly.keys())
        trend_vals = [_round2(daily[k]) for k in trend_keys] if len(daily) <= 31 and daily else [_round2(monthly[k]["grand_total"]) for k in trend_keys]
        top_prods = product_rows[:8]
        top_custs = customer_rows[:8]

        charts = [
            {
                "id": "salesTrendChart",
                "title": "Daily Sales" if (len(daily) <= 31 and daily) else "Monthly Sales",
                "type": "line",
                "format": "currency",
                "labels": trend_keys or ["No Data"],
                "datasets": [{"label": "Sales", "data": trend_vals or [0], "color": "#1d4ed8"}],
            },
            {
                "id": "salesPaidPendingChart",
                "title": "Paid vs Pending",
                "type": "doughnut",
                "format": "currency",
                "labels": ["Paid", "Pending"],
                "datasets": [{"label": "Amount", "data": [total_paid, total_pending], "colors": ["#15803d", "#b45309"]}],
            },
            {
                "id": "salesTopProductsChart",
                "title": "Top Products by Revenue",
                "type": "bar",
                "horizontal": True,
                "format": "currency",
                "labels": [p["product"] for p in top_prods] or ["No Data"],
                "datasets": [{"label": "Revenue", "data": [p["revenue"] for p in top_prods] or [0], "color": "#1d4ed8"}],
            },
            {
                "id": "salesTopCustomersChart",
                "title": "Top Customers",
                "type": "bar",
                "horizontal": True,
                "format": "currency",
                "labels": [c["customer"] for c in top_custs] or ["No Data"],
                "datasets": [{"label": "Total Sales", "data": [c["total_sales"] for c in top_custs] or [0], "color": "#0369a1"}],
            },
        ]

        prod_cols = [
            {"key": "product", "label": "Product"},
            {"key": "category", "label": "Category"},
            {"key": "qty_sold", "label": "Qty Sold", "type": "int", "align": "end", "sum": True},
            {"key": "gst_amount", "label": "GST", "type": "currency", "align": "end", "sum": True},
            {"key": "revenue", "label": "Revenue", "type": "currency", "align": "end", "sum": True},
        ]
        if can_view_cost:
            prod_cols.extend([
                {"key": "cost", "label": "Cost", "type": "currency", "align": "end", "sum": True},
                {"key": "profit", "label": "Est. Profit", "type": "currency", "align": "end", "sum": True},
            ])

        return {
            "summary_cards": cards,
            "charts": charts,
            "subtabs": {
                "summary": cls._build_subtab(
                    "summary", "Sales Summary",
                    [
                        {"key": "period", "label": "Month"},
                        {"key": "invoices", "label": "Invoices", "type": "int", "align": "end", "sum": True},
                        {"key": "subtotal", "label": "Subtotal", "type": "currency", "align": "end", "sum": True},
                        {"key": "discount", "label": "Discount", "type": "currency", "align": "end", "sum": True},
                        {"key": "tax", "label": "GST", "type": "currency", "align": "end", "sum": True},
                        {"key": "grand_total", "label": "Grand Total", "type": "currency", "align": "end", "sum": True},
                        {"key": "paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "pending", "label": "Pending", "type": "currency", "align": "end", "sum": True},
                    ],
                    summary_rows,
                ),
                "invoices": cls._build_subtab(
                    "invoices", "Invoices",
                    [
                        {"key": "invoice_number", "label": "Invoice"},
                        {"key": "date", "label": "Date"},
                        {"key": "customer", "label": "Customer"},
                        {"key": "staff", "label": "Staff"},
                        {"key": "payment_methods", "label": "Method"},
                        {"key": "subtotal", "label": "Subtotal", "type": "currency", "align": "end", "sum": True},
                        {"key": "tax", "label": "GST", "type": "currency", "align": "end", "sum": True},
                        {"key": "discount", "label": "Discount", "type": "currency", "align": "end", "sum": True},
                        {"key": "grand_total", "label": "Total", "type": "currency", "align": "end", "sum": True},
                        {"key": "paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "balance_due", "label": "Due", "type": "currency", "align": "end", "sum": True},
                        {"key": "status", "label": "Status", "type": "badge"},
                    ],
                    invoice_rows,
                ),
                "customer_sales": cls._build_subtab(
                    "customer_sales", "Customer Sales",
                    [
                        {"key": "customer", "label": "Customer"},
                        {"key": "invoices", "label": "Invoices", "type": "int", "align": "end", "sum": True},
                        {"key": "total_sales", "label": "Total Sales", "type": "currency", "align": "end", "sum": True},
                        {"key": "amount_paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "balance_due", "label": "Pending", "type": "currency", "align": "end", "sum": True},
                    ],
                    customer_rows,
                ),
                "product_sales": cls._build_subtab("product_sales", "Product Sales", prod_cols, product_rows),
                "payment_status": cls._build_subtab(
                    "payment_status", "Payment Status",
                    [
                        {"key": "status", "label": "Status", "type": "badge"},
                        {"key": "invoices", "label": "Invoices", "type": "int", "align": "end", "sum": True},
                        {"key": "grand_total", "label": "Total", "type": "currency", "align": "end", "sum": True},
                        {"key": "amount_paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "balance_due", "label": "Pending", "type": "currency", "align": "end", "sum": True},
                    ],
                    status_rows,
                ),
                "sales_returns": cls._build_subtab(
                    "sales_returns", "Sales Returns",
                    [
                        {"key": "return_number", "label": "Return No"},
                        {"key": "invoice_number", "label": "Invoice"},
                        {"key": "date", "label": "Date"},
                        {"key": "customer", "label": "Customer"},
                        {"key": "reason", "label": "Reason"},
                        {"key": "status", "label": "Approval", "type": "badge"},
                        {"key": "refund_amount", "label": "Refund", "type": "currency", "align": "end", "sum": True},
                    ],
                    return_rows,
                ),
            },
        }

    # ------------------------------------------------------------------
    # 3. PURCHASES REPORT
    # ------------------------------------------------------------------
    @classmethod
    def _purchases_report(cls, start_date, end_date, **kwargs):
        purchases = cls._fetch_purchases_rows(start_date, end_date, approved_only=True, filters=kwargs.get("filters"))
        returns = cls._fetch_purchase_returns(start_date, end_date)

        total_purchases = _round2(sum(r["grand_total"] for r in purchases))
        total_tax = _round2(sum(r["tax_amount"] for r in purchases))
        total_paid = _round2(sum(r["amount_paid"] for r in purchases))
        total_pending = _round2(sum(r["balance_due"] for r in purchases))
        total_returns = _round2(sum(r["total_refund"] for r in returns))

        monthly = defaultdict(lambda: {"bills": 0, "subtotal": 0.0, "tax": 0.0, "grand_total": 0.0, "paid": 0.0, "pending": 0.0})
        by_supplier = defaultdict(lambda: {"bills": 0, "qty": 0, "total_purchases": 0.0, "amount_paid": 0.0, "balance_due": 0.0})
        by_status = defaultdict(lambda: {"bills": 0, "grand_total": 0.0, "amount_paid": 0.0, "balance_due": 0.0})

        for r in purchases:
            m = _fmt_month(r["purchase_date"])
            monthly[m]["bills"] += 1
            monthly[m]["subtotal"] += r["subtotal"]
            monthly[m]["tax"] += r["tax_amount"]
            monthly[m]["grand_total"] += r["grand_total"]
            monthly[m]["paid"] += r["amount_paid"]
            monthly[m]["pending"] += r["balance_due"]

            sp = r["supplier_name"]
            by_supplier[sp]["bills"] += 1
            by_supplier[sp]["qty"] += r["total_items"]
            by_supplier[sp]["total_purchases"] += r["grand_total"]
            by_supplier[sp]["amount_paid"] += r["amount_paid"]
            by_supplier[sp]["balance_due"] += r["balance_due"]

            sk = r["status_bucket"]
            by_status[sk]["bills"] += 1
            by_status[sk]["grand_total"] += r["grand_total"]
            by_status[sk]["amount_paid"] += r["amount_paid"]
            by_status[sk]["balance_due"] += r["balance_due"]

        summary_rows = [
            {"period": m, "bills": v["bills"], "subtotal": _round2(v["subtotal"]), "tax": _round2(v["tax"]),
             "grand_total": _round2(v["grand_total"]), "paid": _round2(v["paid"]), "pending": _round2(v["pending"])}
            for m, v in sorted(monthly.items())
        ]
        supplier_rows = sorted(
            [
                {"supplier": k, "bills": v["bills"], "qty": v["qty"], "total_purchases": _round2(v["total_purchases"]),
                 "amount_paid": _round2(v["amount_paid"]), "balance_due": _round2(v["balance_due"])}
                for k, v in by_supplier.items()
            ],
            key=lambda x: x["total_purchases"], reverse=True,
        )
        invoice_rows = [
            {
                "purchase_number": r["purchase_number"],
                "date": _fmt_date(r["purchase_date"]),
                "supplier": r["supplier_name"],
                "staff": r["staff_name"],
                "items": r["total_items"],
                "subtotal": r["subtotal"],
                "tax": r["tax_amount"],
                "grand_total": r["grand_total"],
                "paid": r["amount_paid"],
                "balance_due": r["balance_due"],
                "status": r["status_bucket"],
            }
            for r in purchases
        ]
        status_rows = [
            {"status": k, "bills": v["bills"], "grand_total": _round2(v["grand_total"]),
             "amount_paid": _round2(v["amount_paid"]), "balance_due": _round2(v["balance_due"])}
            for k, v in sorted(by_status.items())
        ]

        cards = [
            {"label": "Total Purchases", "value": total_purchases, "type": "currency", "meta": f"{len(purchases)} approved bills", "tone": "primary"},
            {"label": "Paid to Suppliers", "value": total_paid, "type": "currency", "meta": "Settled", "tone": "success"},
            {"label": "Pending Payables", "value": total_pending, "type": "currency", "meta": "Due to suppliers", "tone": "warning"},
            {"label": "Input GST", "value": total_tax, "type": "currency", "meta": "Tax on purchases", "tone": "neutral"},
            {"label": "Purchase Returns", "value": total_returns, "type": "currency", "meta": f"{len(returns)} return records", "tone": "danger"},
        ]

        top_sup = supplier_rows[:8]
        months = sorted(monthly.keys())
        charts = [
            {
                "id": "purSupplierChart",
                "title": "Purchases by Supplier",
                "type": "bar",
                "horizontal": True,
                "format": "currency",
                "labels": [s["supplier"] for s in top_sup] or ["No Data"],
                "datasets": [{"label": "Purchases", "data": [s["total_purchases"] for s in top_sup] or [0], "color": "#1d4ed8"}],
            },
            {
                "id": "purMonthlyChart",
                "title": "Monthly Purchases",
                "type": "line",
                "format": "currency",
                "labels": months or ["No Data"],
                "datasets": [{"label": "Purchases", "data": [_round2(monthly[m]["grand_total"]) for m in months] or [0], "color": "#15803d"}],
            },
            {
                "id": "purPaidPendingChart",
                "title": "Paid vs Pending",
                "type": "doughnut",
                "format": "currency",
                "labels": ["Paid", "Pending"],
                "datasets": [{"label": "Amount", "data": [total_paid, total_pending], "colors": ["#15803d", "#b45309"]}],
            },
        ]

        return {
            "summary_cards": cards,
            "charts": charts,
            "subtabs": {
                "summary": cls._build_subtab(
                    "summary", "Purchase Summary",
                    [
                        {"key": "period", "label": "Month"},
                        {"key": "bills", "label": "Bills", "type": "int", "align": "end", "sum": True},
                        {"key": "subtotal", "label": "Subtotal", "type": "currency", "align": "end", "sum": True},
                        {"key": "tax", "label": "GST", "type": "currency", "align": "end", "sum": True},
                        {"key": "grand_total", "label": "Grand Total", "type": "currency", "align": "end", "sum": True},
                        {"key": "paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "pending", "label": "Pending", "type": "currency", "align": "end", "sum": True},
                    ],
                    summary_rows,
                ),
                "supplier_purchases": cls._build_subtab(
                    "supplier_purchases", "Supplier Purchases",
                    [
                        {"key": "supplier", "label": "Supplier"},
                        {"key": "bills", "label": "Bills", "type": "int", "align": "end", "sum": True},
                        {"key": "qty", "label": "Units", "type": "int", "align": "end", "sum": True},
                        {"key": "total_purchases", "label": "Total Purchases", "type": "currency", "align": "end", "sum": True},
                        {"key": "amount_paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "balance_due", "label": "Pending", "type": "currency", "align": "end", "sum": True},
                    ],
                    supplier_rows,
                ),
                "invoices": cls._build_subtab(
                    "invoices", "Purchase Invoices",
                    [
                        {"key": "purchase_number", "label": "PO Number"},
                        {"key": "date", "label": "Date"},
                        {"key": "supplier", "label": "Supplier"},
                        {"key": "staff", "label": "Created By"},
                        {"key": "items", "label": "Qty", "type": "int", "align": "end", "sum": True},
                        {"key": "subtotal", "label": "Subtotal", "type": "currency", "align": "end", "sum": True},
                        {"key": "tax", "label": "GST", "type": "currency", "align": "end", "sum": True},
                        {"key": "grand_total", "label": "Total", "type": "currency", "align": "end", "sum": True},
                        {"key": "paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "balance_due", "label": "Pending", "type": "currency", "align": "end", "sum": True},
                        {"key": "status", "label": "Status", "type": "badge"},
                    ],
                    invoice_rows,
                ),
                "payment_status": cls._build_subtab(
                    "payment_status", "Payment Status",
                    [
                        {"key": "status", "label": "Status", "type": "badge"},
                        {"key": "bills", "label": "Bills", "type": "int", "align": "end", "sum": True},
                        {"key": "grand_total", "label": "Total", "type": "currency", "align": "end", "sum": True},
                        {"key": "amount_paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "balance_due", "label": "Pending", "type": "currency", "align": "end", "sum": True},
                    ],
                    status_rows,
                ),
                "purchase_returns": cls._build_subtab(
                    "purchase_returns", "Purchase Returns",
                    [
                        {"key": "return_number", "label": "Return No"},
                        {"key": "purchase_number", "label": "PO Number"},
                        {"key": "supplier_name", "label": "Supplier"},
                        {"key": "return_date", "label": "Date"},
                        {"key": "reason", "label": "Reason"},
                        {"key": "total_refund", "label": "Refund Amount", "type": "currency", "align": "end", "sum": True},
                    ],
                    returns,
                ),
            },
        }

    # ------------------------------------------------------------------
    # 4. INVENTORY & STOCK REPORT
    # ------------------------------------------------------------------
    @classmethod
    def _stock_report(cls, start_date, end_date, can_view_cost, **kwargs):
        products = cls._fetch_products_rows()
        movements = cls._fetch_stock_movements(start_date, end_date)

        total_qty = sum(r["stock_quantity"] for r in products)
        total_cost_value = _round2(sum(r["stock_value"] for r in products))
        total_retail_value = _round2(sum(r["retail_value"] for r in products))
        low_stock = [r for r in products if r["stock_status"] == "Low Stock"]
        out_stock = [r for r in products if r["stock_status"] == "Out of Stock"]

        stock_in_total = sum(m["quantity"] for m in movements if m["direction"] == "In")
        stock_out_total = sum(m["quantity"] for m in movements if m["direction"] == "Out")
        # Fallback to approved purchases / active sales quantities if stock_history is empty
        if stock_in_total == 0 and stock_out_total == 0:
            dc_p, dp_p = _date_clause("p.purchase_date", start_date, end_date)
            pur_qty_row = Database.fetch_one(
                f"SELECT COALESCE(SUM(pi.quantity), 0) AS qty FROM purchase_items pi JOIN purchases p ON pi.purchase_id = p.id WHERE 1=1 {dc_p}",
                tuple(dp_p),
            )
            dc_s, dp_s = _date_clause("s.sale_date", start_date, end_date)
            sale_qty_row = Database.fetch_one(
                f"SELECT COALESCE(SUM(si.quantity), 0) AS qty FROM sale_items si JOIN sales s ON si.sale_id = s.id WHERE 1=1 {dc_s}",
                tuple(dp_s),
            )
            stock_in_total = _to_int((pur_qty_row or {}).get("qty"))
            stock_out_total = _to_int((sale_qty_row or {}).get("qty"))

        by_cat = defaultdict(lambda: {"products": 0, "qty": 0, "stock_value": 0.0, "retail_value": 0.0, "low_count": 0, "out_count": 0})
        for r in products:
            c = r["category_name"]
            by_cat[c]["products"] += 1
            by_cat[c]["qty"] += r["stock_quantity"]
            by_cat[c]["stock_value"] += r["stock_value"]
            by_cat[c]["retail_value"] += r["retail_value"]
            if r["stock_status"] == "Low Stock":
                by_cat[c]["low_count"] += 1
            elif r["stock_status"] == "Out of Stock":
                by_cat[c]["out_count"] += 1

        category_rows = sorted(
            [
                {
                    "category": k,
                    "products": v["products"],
                    "qty": v["qty"],
                    "low_count": v["low_count"],
                    "out_count": v["out_count"],
                    "stock_value": _round2(v["stock_value"]),
                    "retail_value": _round2(v["retail_value"]),
                }
                for k, v in by_cat.items()
            ],
            key=lambda x: x["qty"], reverse=True,
        )

        # Charts: stock-in vs stock-out, low-stock products, category stock, stock value
        low_top = sorted(low_stock, key=lambda x: x["stock_quantity"])[:8]
        cat_top = category_rows[:8]

        charts = [
            {
                "id": "stockMoveChart",
                "title": "Stock In vs Stock Out",
                "type": "bar",
                "format": "int",
                "labels": ["Stock In", "Stock Out"],
                "datasets": [{"label": "Units", "data": [stock_in_total, stock_out_total], "colors": ["#15803d", "#b91c1c"]}],
            },
            {
                "id": "stockLowChart",
                "title": "Low-Stock Products",
                "type": "bar",
                "horizontal": True,
                "format": "int",
                "labels": [p["name"] for p in low_top] or ["No Low Stock"],
                "datasets": [{"label": "On Hand", "data": [p["stock_quantity"] for p in low_top] or [0], "color": "#b45309"}],
            },
            {
                "id": "stockCategoryChart",
                "title": "Category Stock (Units)",
                "type": "bar",
                "format": "int",
                "labels": [c["category"] for c in cat_top] or ["No Data"],
                "datasets": [{"label": "Units", "data": [c["qty"] for c in cat_top] or [0], "color": "#15803d"}],
            },
        ]
        if can_view_cost:
            charts.append({
                "id": "stockValueChart",
                "title": "Stock Value by Category",
                "type": "doughnut",
                "format": "currency",
                "labels": [c["category"] for c in cat_top] or ["No Data"],
                "datasets": [{"label": "Stock Value", "data": [c["stock_value"] for c in cat_top] or [0], "colors": ["#1d4ed8", "#15803d", "#b45309", "#0369a1", "#475569", "#b91c1c", "#6d28d9", "#0f766e"]}],
            })

        stock_cols = [
            {"key": "name", "label": "Product"},
            {"key": "barcode", "label": "Barcode"},
            {"key": "category_name", "label": "Category"},
            {"key": "stock_quantity", "label": "Stock Qty", "type": "int", "align": "end", "sum": True},
            {"key": "min_stock", "label": "Min Stock", "type": "int", "align": "end"},
            {"key": "unit", "label": "Unit"},
        ]
        if can_view_cost:
            stock_cols.append({"key": "purchase_price", "label": "Cost Price", "type": "currency", "align": "end"})
        stock_cols.append({"key": "selling_price", "label": "Selling Price", "type": "currency", "align": "end"})
        if can_view_cost:
            stock_cols.append({"key": "stock_value", "label": "Stock Value", "type": "currency", "align": "end", "sum": True})
        stock_cols.append({"key": "stock_status", "label": "Status", "type": "badge"})

        val_cols = [
            {"key": "name", "label": "Product"},
            {"key": "category_name", "label": "Category"},
            {"key": "stock_quantity", "label": "Qty", "type": "int", "align": "end", "sum": True},
            {"key": "selling_price", "label": "Selling Price", "type": "currency", "align": "end"},
            {"key": "retail_value", "label": "Retail Value", "type": "currency", "align": "end", "sum": True},
        ]
        if can_view_cost:
            val_cols.insert(3, {"key": "purchase_price", "label": "Cost Price", "type": "currency", "align": "end"})
            val_cols.insert(4, {"key": "stock_value", "label": "Cost Value", "type": "currency", "align": "end", "sum": True})

        cat_cols = [
            {"key": "category", "label": "Category"},
            {"key": "products", "label": "SKUs", "type": "int", "align": "end", "sum": True},
            {"key": "qty", "label": "Total Units", "type": "int", "align": "end", "sum": True},
            {"key": "low_count", "label": "Low Stock", "type": "int", "align": "end", "sum": True},
            {"key": "out_count", "label": "Out of Stock", "type": "int", "align": "end", "sum": True},
            {"key": "retail_value", "label": "Retail Value", "type": "currency", "align": "end", "sum": True},
        ]
        if can_view_cost:
            cat_cols.insert(5, {"key": "stock_value", "label": "Cost Value", "type": "currency", "align": "end", "sum": True})

        cards = [
            {"label": "Total Units", "value": total_qty, "type": "int", "meta": f"{len(products)} active SKUs", "tone": "primary"},
            {"label": "Low Stock", "value": len(low_stock), "type": "int", "meta": "At or below min level", "tone": "warning"},
            {"label": "Out of Stock", "value": len(out_stock), "type": "int", "meta": "Zero quantity", "tone": "danger"},
            {"label": "Stock In / Out", "value": f"{stock_in_total} / {stock_out_total}", "type": "text", "meta": "Selected period units", "tone": "neutral"},
        ]
        if can_view_cost:
            cards.append({"label": "Cost Valuation", "value": total_cost_value, "type": "currency", "meta": f"Retail: {total_retail_value:,.2f}", "tone": "success"})

        move_rows = [
            {
                "date": _fmt_date(m.get("transaction_date")),
                "product": m.get("product_name"),
                "category": m.get("category_name"),
                "type": m.get("transaction_type"),
                "direction": m.get("direction"),
                "quantity": m.get("quantity"),
                "reason": m.get("reason") or "—",
                "user": m.get("user_name"),
            }
            for m in movements
        ]

        return {
            "summary_cards": cards,
            "charts": charts,
            "subtabs": {
                "current_stock": cls._build_subtab("current_stock", "Current Stock", stock_cols, products),
                "stock_movement": cls._build_subtab(
                    "stock_movement", "Stock Movement",
                    [
                        {"key": "date", "label": "Date"},
                        {"key": "product", "label": "Product"},
                        {"key": "category", "label": "Category"},
                        {"key": "type", "label": "Type"},
                        {"key": "direction", "label": "Direction", "type": "badge"},
                        {"key": "quantity", "label": "Qty", "type": "int", "align": "end", "sum": True},
                        {"key": "reason", "label": "Reason"},
                        {"key": "user", "label": "User"},
                    ],
                    move_rows,
                ),
                "low_stock": cls._build_subtab("low_stock", "Low Stock", stock_cols, low_stock),
                "out_of_stock": cls._build_subtab("out_of_stock", "Out of Stock", stock_cols, out_stock),
                "stock_valuation": cls._build_subtab("stock_valuation", "Stock Valuation", val_cols, products),
                "category_stock": cls._build_subtab("category_stock", "Category-wise Stock", cat_cols, category_rows),
            },
        }

    # ------------------------------------------------------------------
    # 5. GST REPORT
    # ------------------------------------------------------------------
    @classmethod
    def _gst_report(cls, start_date, end_date, company_gst, **kwargs):
        sales = cls._fetch_sales_rows(start_date, end_date, filters=kwargs.get("filters"))
        purchases = cls._fetch_purchases_rows(start_date, end_date, approved_only=True, filters=kwargs.get("filters"))

        sales_gst_rows = []
        purch_gst_rows = []
        monthly = defaultdict(lambda: {"sales_taxable": 0.0, "sales_cgst": 0.0, "sales_sgst": 0.0, "sales_igst": 0.0, "purch_taxable": 0.0, "purch_cgst": 0.0, "purch_sgst": 0.0, "purch_igst": 0.0})

        s_cgst_t = s_sgst_t = s_igst_t = s_taxable_t = 0.0
        for r in sales:
            taxable = _round2(r["subtotal"] - r["discount_amount"])
            cgst, sgst, igst = _split_gst(r["tax_amount"], company_gst, r.get("customer_gst"))
            s_taxable_t += taxable
            s_cgst_t += cgst
            s_sgst_t += sgst
            s_igst_t += igst
            m = _fmt_month(r["sale_date"])
            monthly[m]["sales_taxable"] += taxable
            monthly[m]["sales_cgst"] += cgst
            monthly[m]["sales_sgst"] += sgst
            monthly[m]["sales_igst"] += igst
            sales_gst_rows.append({
                "invoice_number": r["invoice_number"],
                "date": _fmt_date(r["sale_date"]),
                "customer": r["customer_name"],
                "gst_number": r.get("customer_gst") or "Unregistered",
                "taxable_value": taxable,
                "cgst": cgst,
                "sgst": sgst,
                "igst": igst,
                "total_gst": _round2(r["tax_amount"]),
                "grand_total": r["grand_total"],
            })

        p_cgst_t = p_sgst_t = p_igst_t = p_taxable_t = 0.0
        for r in purchases:
            taxable = _round2(r["subtotal"])
            cgst, sgst, igst = _split_gst(r["tax_amount"], company_gst, r.get("supplier_gst"))
            p_taxable_t += taxable
            p_cgst_t += cgst
            p_sgst_t += sgst
            p_igst_t += igst
            m = _fmt_month(r["purchase_date"])
            monthly[m]["purch_taxable"] += taxable
            monthly[m]["purch_cgst"] += cgst
            monthly[m]["purch_sgst"] += sgst
            monthly[m]["purch_igst"] += igst
            purch_gst_rows.append({
                "purchase_number": r["purchase_number"],
                "date": _fmt_date(r["purchase_date"]),
                "supplier": r["supplier_name"],
                "gst_number": r.get("supplier_gst") or "Unregistered",
                "taxable_value": taxable,
                "cgst": cgst,
                "sgst": sgst,
                "igst": igst,
                "total_gst": _round2(r["tax_amount"]),
                "grand_total": r["grand_total"],
            })

        output_gst = _round2(s_cgst_t + s_sgst_t + s_igst_t)
        input_gst = _round2(p_cgst_t + p_sgst_t + p_igst_t)
        net_liability = _round2(output_gst - input_gst)

        tax_summary_rows = [
            {"component": "CGST", "output_tax": _round2(s_cgst_t), "input_tax": _round2(p_cgst_t), "net_payable": _round2(s_cgst_t - p_cgst_t)},
            {"component": "SGST", "output_tax": _round2(s_sgst_t), "input_tax": _round2(p_sgst_t), "net_payable": _round2(s_sgst_t - p_sgst_t)},
            {"component": "IGST", "output_tax": _round2(s_igst_t), "input_tax": _round2(p_igst_t), "net_payable": _round2(s_igst_t - p_igst_t)},
        ]
        monthly_rows = []
        for m in sorted(monthly.keys()):
            v = monthly[m]
            out_t = _round2(v["sales_cgst"] + v["sales_sgst"] + v["sales_igst"])
            in_t = _round2(v["purch_cgst"] + v["purch_sgst"] + v["purch_igst"])
            monthly_rows.append({
                "period": m,
                "sales_taxable": _round2(v["sales_taxable"]),
                "output_gst": out_t,
                "purch_taxable": _round2(v["purch_taxable"]),
                "input_gst": in_t,
                "net_gst": _round2(out_t - in_t),
            })

        cards = [
            {"label": "Output GST (Sales)", "value": output_gst, "type": "currency", "meta": f"Taxable: {_round2(s_taxable_t):,.2f}", "tone": "primary"},
            {"label": "Input GST (Purchases)", "value": input_gst, "type": "currency", "meta": f"Taxable: {_round2(p_taxable_t):,.2f}", "tone": "success"},
            {"label": "Net GST Payable", "value": net_liability, "type": "currency", "meta": "Output − Input GST", "tone": "warning" if net_liability >= 0 else "success"},
            {"label": "CGST / SGST / IGST", "value": f"{_round2(s_cgst_t):,.0f} / {_round2(s_sgst_t):,.0f} / {_round2(s_igst_t):,.0f}", "type": "text", "meta": "Output split by GSTIN state code", "tone": "neutral"},
        ]

        months = [r["period"] for r in monthly_rows]
        charts = [
            {
                "id": "gstSplitChart",
                "title": "CGST / SGST / IGST Comparison",
                "type": "bar",
                "format": "currency",
                "labels": ["CGST", "SGST", "IGST"],
                "datasets": [
                    {"label": "Output (Sales)", "data": [_round2(s_cgst_t), _round2(s_sgst_t), _round2(s_igst_t)], "color": "#1d4ed8"},
                    {"label": "Input (Purchases)", "data": [_round2(p_cgst_t), _round2(p_sgst_t), _round2(p_igst_t)], "color": "#15803d"},
                ],
            },
            {
                "id": "gstMonthlyChart",
                "title": "Monthly GST (Output vs Input)",
                "type": "line",
                "format": "currency",
                "labels": months or ["No Data"],
                "datasets": [
                    {"label": "Output GST", "data": [r["output_gst"] for r in monthly_rows] or [0], "color": "#1d4ed8"},
                    {"label": "Input GST", "data": [r["input_gst"] for r in monthly_rows] or [0], "color": "#15803d"},
                    {"label": "Net Payable", "data": [r["net_gst"] for r in monthly_rows] or [0], "color": "#b45309"},
                ],
            },
        ]

        return {
            "summary_cards": cards,
            "charts": charts,
            "subtabs": {
                "sales_gst": cls._build_subtab(
                    "sales_gst", "Sales GST",
                    [
                        {"key": "invoice_number", "label": "Invoice"},
                        {"key": "date", "label": "Date"},
                        {"key": "customer", "label": "Customer"},
                        {"key": "gst_number", "label": "GSTIN"},
                        {"key": "taxable_value", "label": "Taxable Value", "type": "currency", "align": "end", "sum": True},
                        {"key": "cgst", "label": "CGST", "type": "currency", "align": "end", "sum": True},
                        {"key": "sgst", "label": "SGST", "type": "currency", "align": "end", "sum": True},
                        {"key": "igst", "label": "IGST", "type": "currency", "align": "end", "sum": True},
                        {"key": "total_gst", "label": "Total GST", "type": "currency", "align": "end", "sum": True},
                        {"key": "grand_total", "label": "Invoice Total", "type": "currency", "align": "end", "sum": True},
                    ],
                    sales_gst_rows,
                ),
                "purchase_gst": cls._build_subtab(
                    "purchase_gst", "Purchase GST",
                    [
                        {"key": "purchase_number", "label": "PO Number"},
                        {"key": "date", "label": "Date"},
                        {"key": "supplier", "label": "Supplier"},
                        {"key": "gst_number", "label": "GSTIN"},
                        {"key": "taxable_value", "label": "Taxable Value", "type": "currency", "align": "end", "sum": True},
                        {"key": "cgst", "label": "CGST", "type": "currency", "align": "end", "sum": True},
                        {"key": "sgst", "label": "SGST", "type": "currency", "align": "end", "sum": True},
                        {"key": "igst", "label": "IGST", "type": "currency", "align": "end", "sum": True},
                        {"key": "total_gst", "label": "Total GST", "type": "currency", "align": "end", "sum": True},
                        {"key": "grand_total", "label": "Bill Total", "type": "currency", "align": "end", "sum": True},
                    ],
                    purch_gst_rows,
                ),
                "tax_summary": cls._build_subtab(
                    "tax_summary", "Tax Summary",
                    [
                        {"key": "component", "label": "Component"},
                        {"key": "output_tax", "label": "Output Tax (Sales)", "type": "currency", "align": "end", "sum": True},
                        {"key": "input_tax", "label": "Input Tax (Purchases)", "type": "currency", "align": "end", "sum": True},
                        {"key": "net_payable", "label": "Net Payable", "type": "currency", "align": "end", "sum": True},
                    ],
                    tax_summary_rows,
                ),
                "monthly_gst": cls._build_subtab(
                    "monthly_gst", "Monthly GST",
                    [
                        {"key": "period", "label": "Month"},
                        {"key": "sales_taxable", "label": "Sales Taxable", "type": "currency", "align": "end", "sum": True},
                        {"key": "output_gst", "label": "Output GST", "type": "currency", "align": "end", "sum": True},
                        {"key": "purch_taxable", "label": "Purchase Taxable", "type": "currency", "align": "end", "sum": True},
                        {"key": "input_gst", "label": "Input GST", "type": "currency", "align": "end", "sum": True},
                        {"key": "net_gst", "label": "Net GST", "type": "currency", "align": "end", "sum": True},
                    ],
                    monthly_rows,
                ),
            },
        }

    # ------------------------------------------------------------------
    # 6. PROFIT & LOSS REPORT
    # ------------------------------------------------------------------
    @classmethod
    def _pnl_report(cls, start_date, end_date, **kwargs):
        sales = cls._fetch_sales_rows(start_date, end_date, filters=kwargs.get("filters"))
        sales_returns = cls._fetch_sales_returns(start_date, end_date, approved_only=True)
        purchases = cls._fetch_purchases_rows(start_date, end_date, approved_only=True, filters=kwargs.get("filters"))
        purchase_returns = cls._fetch_purchase_returns(start_date, end_date)
        expenses = cls._fetch_expenses_rows(start_date, end_date)

        monthly = defaultdict(lambda: {"revenue": 0.0, "purchase_cost": 0.0, "expenses": 0.0})
        for r in sales:
            monthly[_fmt_month(r["sale_date"])]["revenue"] += r["subtotal"] - r["discount_amount"]
        for r in sales_returns:
            monthly[_fmt_month(r.get("return_date"))]["revenue"] -= _to_float(r.get("total_refund"))
        for r in purchases:
            monthly[_fmt_month(r["purchase_date"])]["purchase_cost"] += r["subtotal"]
        for r in purchase_returns:
            monthly[_fmt_month(r.get("return_date"))]["purchase_cost"] -= _to_float(r.get("total_refund"))
        for r in expenses:
            monthly[r["month"]]["expenses"] += r["amount"]

        revenue_rows = [
            {
                "invoice_number": r["invoice_number"],
                "date": _fmt_date(r["sale_date"]),
                "customer": r["customer_name"],
                "subtotal": r["subtotal"],
                "discount": r["discount_amount"],
                "net_revenue": _round2(r["subtotal"] - r["discount_amount"]),
            }
            for r in sales
        ]
        for ret in sales_returns:
            revenue_rows.append({
                "invoice_number": f"{ret['return_number']} (Return)",
                "date": _fmt_date(ret.get("return_date")),
                "customer": ret.get("customer_name") or "Walk-in Customer",
                "subtotal": -_round2(ret.get("total_refund")),
                "discount": 0.0,
                "net_revenue": -_round2(ret.get("total_refund")),
            })

        purchase_cost_rows = [
            {
                "purchase_number": r["purchase_number"],
                "date": _fmt_date(r["purchase_date"]),
                "supplier": r["supplier_name"],
                "purchase_cost": r["subtotal"],
            }
            for r in purchases
        ]
        for pr in purchase_returns:
            purchase_cost_rows.append({
                "purchase_number": f"{pr['return_number']} (Return)",
                "date": pr["return_date"],
                "supplier": pr["supplier_name"],
                "purchase_cost": -_round2(pr["total_refund"]),
            })

        monthly_pnl = []
        for m in sorted(monthly.keys()):
            rev = _round2(monthly[m]["revenue"])
            pc = _round2(monthly[m]["purchase_cost"])
            exp = _round2(monthly[m]["expenses"])
            gp = _round2(rev - pc)
            np_ = _round2(gp - exp)
            margin = _round2((np_ / rev) * 100) if rev > 0 else 0.0
            monthly_pnl.append({
                "period": m,
                "revenue": rev,
                "purchase_cost": pc,
                "gross_profit": gp,
                "expenses": exp,
                "net_profit": np_,
                "profit_margin": margin,
            })

        total_rev = _round2(sum(r["net_revenue"] for r in revenue_rows))
        total_pc = _round2(sum(r["purchase_cost"] for r in purchase_cost_rows))
        total_exp = _round2(sum(r["amount"] for r in expenses))
        gross_profit = _round2(total_rev - total_pc)
        net_profit = _round2(gross_profit - total_exp)
        profit_margin = _round2((net_profit / total_rev) * 100) if total_rev > 0 else 0.0

        cards = [
            {"label": "Revenue (Excl. GST)", "value": total_rev, "type": "currency", "meta": "Less sales returns", "tone": "primary"},
            {"label": "Purchase Cost", "value": total_pc, "type": "currency", "meta": "Less purchase returns", "tone": "neutral"},
            {"label": "Operating Expenses", "value": total_exp, "type": "currency", "meta": "Expenses + paid payroll", "tone": "warning"},
            {"label": "Gross Profit", "value": gross_profit, "type": "currency", "meta": "Revenue − Purchase cost", "tone": "success" if gross_profit >= 0 else "danger"},
            {"label": "Net Profit", "value": net_profit, "type": "currency", "meta": f"{profit_margin:.2f}% margin", "tone": "success" if net_profit >= 0 else "danger"},
        ]

        months = [r["period"] for r in monthly_pnl]
        charts = [
            {
                "id": "pnlRevExpChart",
                "title": "Revenue vs Purchase Cost & Expenses",
                "type": "bar",
                "format": "currency",
                "labels": months or ["No Data"],
                "datasets": [
                    {"label": "Revenue", "data": [r["revenue"] for r in monthly_pnl] or [0], "color": "#1d4ed8"},
                    {"label": "Purchase Cost", "data": [r["purchase_cost"] for r in monthly_pnl] or [0], "color": "#b45309"},
                    {"label": "Expenses", "data": [r["expenses"] for r in monthly_pnl] or [0], "color": "#b91c1c"},
                ],
            },
            {
                "id": "pnlProfitChart",
                "title": "Monthly Gross vs Net Profit",
                "type": "line",
                "format": "currency",
                "labels": months or ["No Data"],
                "datasets": [
                    {"label": "Gross Profit", "data": [r["gross_profit"] for r in monthly_pnl] or [0], "color": "#0369a1"},
                    {"label": "Net Profit", "data": [r["net_profit"] for r in monthly_pnl] or [0], "color": "#15803d"},
                ],
            },
            {
                "id": "pnlMarginChart",
                "title": "Profit Margin (%)",
                "type": "line",
                "format": "percent",
                "labels": months or ["No Data"],
                "datasets": [{"label": "Margin %", "data": [r["profit_margin"] for r in monthly_pnl] or [0], "color": "#1d4ed8"}],
            },
        ]

        return {
            "summary_cards": cards,
            "charts": charts,
            "subtabs": {
                "revenue": cls._build_subtab(
                    "revenue", "Revenue",
                    [
                        {"key": "invoice_number", "label": "Reference"},
                        {"key": "date", "label": "Date"},
                        {"key": "customer", "label": "Customer"},
                        {"key": "subtotal", "label": "Subtotal", "type": "currency", "align": "end", "sum": True},
                        {"key": "discount", "label": "Discount", "type": "currency", "align": "end", "sum": True},
                        {"key": "net_revenue", "label": "Net Revenue", "type": "currency", "align": "end", "sum": True},
                    ],
                    revenue_rows,
                ),
                "purchase_cost": cls._build_subtab(
                    "purchase_cost", "Purchase Cost",
                    [
                        {"key": "purchase_number", "label": "Reference"},
                        {"key": "date", "label": "Date"},
                        {"key": "supplier", "label": "Supplier"},
                        {"key": "purchase_cost", "label": "Cost (Excl. GST)", "type": "currency", "align": "end", "sum": True},
                    ],
                    purchase_cost_rows,
                ),
                "expenses": cls._build_subtab(
                    "expenses", "Expenses",
                    [
                        {"key": "date", "label": "Date"},
                        {"key": "category", "label": "Category"},
                        {"key": "type", "label": "Type", "type": "badge"},
                        {"key": "description", "label": "Description"},
                        {"key": "amount", "label": "Amount", "type": "currency", "align": "end", "sum": True},
                    ],
                    expenses,
                ),
                "gross_profit": cls._build_subtab(
                    "gross_profit", "Gross Profit",
                    [
                        {"key": "period", "label": "Month"},
                        {"key": "revenue", "label": "Revenue", "type": "currency", "align": "end", "sum": True},
                        {"key": "purchase_cost", "label": "Purchase Cost", "type": "currency", "align": "end", "sum": True},
                        {"key": "gross_profit", "label": "Gross Profit", "type": "currency", "align": "end", "sum": True},
                    ],
                    monthly_pnl,
                ),
                "net_profit": cls._build_subtab(
                    "net_profit", "Net Profit",
                    [
                        {"key": "period", "label": "Month"},
                        {"key": "gross_profit", "label": "Gross Profit", "type": "currency", "align": "end", "sum": True},
                        {"key": "expenses", "label": "Expenses", "type": "currency", "align": "end", "sum": True},
                        {"key": "net_profit", "label": "Net Profit", "type": "currency", "align": "end", "sum": True},
                    ],
                    monthly_pnl,
                ),
                "profit_margin": cls._build_subtab(
                    "profit_margin", "Profit Margin",
                    [
                        {"key": "period", "label": "Month"},
                        {"key": "revenue", "label": "Revenue", "type": "currency", "align": "end", "sum": True},
                        {"key": "net_profit", "label": "Net Profit", "type": "currency", "align": "end", "sum": True},
                        {"key": "profit_margin", "label": "Margin (%)", "type": "percent", "align": "end"},
                    ],
                    monthly_pnl,
                ),
            },
        }

    # ------------------------------------------------------------------
    # 7. CUSTOMERS REPORT
    # ------------------------------------------------------------------
    @classmethod
    def _customer_report(cls, start_date, end_date, **kwargs):
        sales = cls._fetch_sales_rows(start_date, end_date, filters=kwargs.get("filters"))
        dc, dp = _date_clause("p.payment_date", start_date, end_date)
        payments = Database.fetch_all(
            f"""
            SELECT
                p.id,
                p.payment_date,
                COALESCE(s.invoice_number, '—') AS invoice_number,
                COALESCE(c.name, 'Walk-in Customer') AS customer_name,
                COALESCE(p.payment_method, 'Cash') AS payment_method,
                COALESCE(p.payment_status, 'Completed') AS payment_status,
                COALESCE(p.total_paid, 0) AS amount
            FROM payments p
            JOIN sales s ON p.sale_id = s.id
            LEFT JOIN customers c ON s.customer_id = c.id
            WHERE p.purchase_id IS NULL
              AND UPPER(COALESCE(p.payment_status, '')) NOT IN ('FAILED', 'CANCELLED', 'VOID', 'REFUNDED')
              {dc}
            ORDER BY p.payment_date DESC, p.id DESC
            """,
            tuple(dp),
        )

        by_cust = defaultdict(lambda: {"phone": "", "invoices": 0, "total_sales": 0.0, "amount_paid": 0.0, "balance_due": 0.0})
        for r in sales:
            k = r["customer_name"]
            by_cust[k]["phone"] = r["customer_phone"]
            by_cust[k]["invoices"] += 1
            by_cust[k]["total_sales"] += r["grand_total"]
            by_cust[k]["amount_paid"] += r["amount_paid"]
            by_cust[k]["balance_due"] += r["balance_due"]

        cust_sales_rows = sorted(
            [
                {
                    "customer": k, "phone": v["phone"] or "—", "invoices": v["invoices"],
                    "total_sales": _round2(v["total_sales"]), "amount_paid": _round2(v["amount_paid"]),
                    "balance_due": _round2(v["balance_due"]),
                }
                for k, v in by_cust.items()
            ],
            key=lambda x: x["total_sales"], reverse=True,
        )
        outstanding_rows = sorted(
            [r for r in cust_sales_rows if r["balance_due"] > 0.01],
            key=lambda x: x["balance_due"], reverse=True,
        )
        payment_rows = [
            {
                "date": _fmt_date(p.get("payment_date")),
                "customer": p.get("customer_name"),
                "invoice_number": p.get("invoice_number"),
                "method": p.get("payment_method"),
                "status": p.get("payment_status"),
                "amount": _round2(p.get("amount")),
            }
            for p in payments
        ]

        # Unified transaction history from sales + payments
        tx_rows = []
        for r in sales:
            tx_rows.append({
                "date": _fmt_date(r["sale_date"]),
                "customer": r["customer_name"],
                "type": "Invoice",
                "reference": r["invoice_number"],
                "debit": r["grand_total"],
                "credit": 0.0,
            })
        for p in payment_rows:
            tx_rows.append({
                "date": p["date"],
                "customer": p["customer"],
                "type": "Payment",
                "reference": p["invoice_number"],
                "debit": 0.0,
                "credit": p["amount"],
            })
        tx_rows.sort(key=lambda x: x["date"], reverse=True)

        total_sales = _round2(sum(r["total_sales"] for r in cust_sales_rows))
        total_paid = _round2(sum(r["amount_paid"] for r in cust_sales_rows))
        total_due = _round2(sum(r["balance_due"] for r in outstanding_rows))

        cards = [
            {"label": "Active Customers", "value": len(cust_sales_rows), "type": "int", "meta": "With sales in range", "tone": "primary"},
            {"label": "Customer Sales", "value": total_sales, "type": "currency", "meta": f"{len(sales)} invoices", "tone": "neutral"},
            {"label": "Payments Received", "value": total_paid, "type": "currency", "meta": f"{len(payment_rows)} records", "tone": "success"},
            {"label": "Outstanding Balance", "value": total_due, "type": "currency", "meta": f"{len(outstanding_rows)} customers owe", "tone": "warning"},
        ]

        top_c = cust_sales_rows[:8]
        top_due = outstanding_rows[:8]
        charts = [
            {
                "id": "custTopChart",
                "title": "Top Customers by Sales",
                "type": "bar",
                "horizontal": True,
                "format": "currency",
                "labels": [c["customer"] for c in top_c] or ["No Data"],
                "datasets": [{"label": "Sales", "data": [c["total_sales"] for c in top_c] or [0], "color": "#1d4ed8"}],
            },
            {
                "id": "custDueChart",
                "title": "Outstanding Balances by Customer",
                "type": "bar",
                "horizontal": True,
                "format": "currency",
                "labels": [c["customer"] for c in top_due] or ["No Balances"],
                "datasets": [{"label": "Balance Due", "data": [c["balance_due"] for c in top_due] or [0], "color": "#b45309"}],
            },
        ]

        return {
            "summary_cards": cards,
            "charts": charts,
            "subtabs": {
                "customer_sales": cls._build_subtab(
                    "customer_sales", "Customer Sales",
                    [
                        {"key": "customer", "label": "Customer"},
                        {"key": "phone", "label": "Phone"},
                        {"key": "invoices", "label": "Invoices", "type": "int", "align": "end", "sum": True},
                        {"key": "total_sales", "label": "Total Sales", "type": "currency", "align": "end", "sum": True},
                        {"key": "amount_paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "balance_due", "label": "Outstanding", "type": "currency", "align": "end", "sum": True},
                    ],
                    cust_sales_rows,
                ),
                "payments": cls._build_subtab(
                    "payments", "Payments",
                    [
                        {"key": "date", "label": "Date"},
                        {"key": "customer", "label": "Customer"},
                        {"key": "invoice_number", "label": "Invoice"},
                        {"key": "method", "label": "Method"},
                        {"key": "status", "label": "Status", "type": "badge"},
                        {"key": "amount", "label": "Amount", "type": "currency", "align": "end", "sum": True},
                    ],
                    payment_rows,
                ),
                "outstanding": cls._build_subtab(
                    "outstanding", "Outstanding Balance",
                    [
                        {"key": "customer", "label": "Customer"},
                        {"key": "phone", "label": "Phone"},
                        {"key": "invoices", "label": "Invoices", "type": "int", "align": "end", "sum": True},
                        {"key": "total_sales", "label": "Total Billed", "type": "currency", "align": "end", "sum": True},
                        {"key": "amount_paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "balance_due", "label": "Balance Due", "type": "currency", "align": "end", "sum": True},
                    ],
                    outstanding_rows,
                ),
                "transactions": cls._build_subtab(
                    "transactions", "Transaction History",
                    [
                        {"key": "date", "label": "Date"},
                        {"key": "customer", "label": "Customer"},
                        {"key": "type", "label": "Type", "type": "badge"},
                        {"key": "reference", "label": "Reference"},
                        {"key": "debit", "label": "Billed (Dr)", "type": "currency", "align": "end", "sum": True},
                        {"key": "credit", "label": "Paid (Cr)", "type": "currency", "align": "end", "sum": True},
                    ],
                    tx_rows,
                ),
            },
        }

    # ------------------------------------------------------------------
    # 8. SUPPLIERS REPORT
    # ------------------------------------------------------------------
    @classmethod
    def _supplier_report(cls, start_date, end_date, **kwargs):
        purchases = cls._fetch_purchases_rows(start_date, end_date, approved_only=True, filters=kwargs.get("filters"))
        dc, dp = _date_clause("pay.payment_date", start_date, end_date)
        payments = Database.fetch_all(
            f"""
            SELECT
                pay.id,
                pay.payment_date,
                COALESCE(p.purchase_number, '—') AS purchase_number,
                COALESCE(sp.name, 'Unknown Supplier') AS supplier_name,
                COALESCE(pay.payment_method, 'Cash') AS payment_method,
                COALESCE(pay.payment_status, 'Completed') AS payment_status,
                COALESCE(pay.total_paid, 0) AS amount
            FROM payments pay
            JOIN purchases p ON pay.purchase_id = p.id
            LEFT JOIN suppliers sp ON p.supplier_id = sp.id
            WHERE UPPER(COALESCE(pay.payment_status, '')) NOT IN ('FAILED', 'CANCELLED', 'VOID', 'REFUNDED')
              {dc}
            ORDER BY pay.payment_date DESC, pay.id DESC
            """,
            tuple(dp),
        )

        by_sup = defaultdict(lambda: {"phone": "", "bills": 0, "total_purchases": 0.0, "amount_paid": 0.0, "balance_due": 0.0})
        for r in purchases:
            k = r["supplier_name"]
            by_sup[k]["phone"] = r["supplier_phone"]
            by_sup[k]["bills"] += 1
            by_sup[k]["total_purchases"] += r["grand_total"]
            by_sup[k]["amount_paid"] += r["amount_paid"]
            by_sup[k]["balance_due"] += r["balance_due"]

        sup_rows = sorted(
            [
                {
                    "supplier": k, "phone": v["phone"] or "—", "bills": v["bills"],
                    "total_purchases": _round2(v["total_purchases"]), "amount_paid": _round2(v["amount_paid"]),
                    "balance_due": _round2(v["balance_due"]),
                }
                for k, v in by_sup.items()
            ],
            key=lambda x: x["total_purchases"], reverse=True,
        )
        outstanding_rows = sorted([r for r in sup_rows if r["balance_due"] > 0.01], key=lambda x: x["balance_due"], reverse=True)
        payment_rows = [
            {
                "date": _fmt_date(p.get("payment_date")),
                "supplier": p.get("supplier_name"),
                "purchase_number": p.get("purchase_number"),
                "method": p.get("payment_method"),
                "status": p.get("payment_status"),
                "amount": _round2(p.get("amount")),
            }
            for p in payments
        ]
        tx_rows = []
        for r in purchases:
            tx_rows.append({
                "date": _fmt_date(r["purchase_date"]),
                "supplier": r["supplier_name"],
                "type": "Purchase",
                "reference": r["purchase_number"],
                "billed": r["grand_total"],
                "paid": 0.0,
            })
        for p in payment_rows:
            tx_rows.append({
                "date": p["date"],
                "supplier": p["supplier"],
                "type": "Payment",
                "reference": p["purchase_number"],
                "billed": 0.0,
                "paid": p["amount"],
            })
        tx_rows.sort(key=lambda x: x["date"], reverse=True)

        total_pur = _round2(sum(r["total_purchases"] for r in sup_rows))
        total_paid = _round2(sum(r["amount_paid"] for r in sup_rows))
        total_due = _round2(sum(r["balance_due"] for r in outstanding_rows))

        cards = [
            {"label": "Active Suppliers", "value": len(sup_rows), "type": "int", "meta": "With purchases in range", "tone": "primary"},
            {"label": "Total Purchases", "value": total_pur, "type": "currency", "meta": f"{len(purchases)} bills", "tone": "neutral"},
            {"label": "Payments Made", "value": total_paid, "type": "currency", "meta": f"{len(payment_rows)} records", "tone": "success"},
            {"label": "Outstanding Payable", "value": total_due, "type": "currency", "meta": f"{len(outstanding_rows)} suppliers pending", "tone": "warning"},
        ]

        top_s = sup_rows[:8]
        top_due = outstanding_rows[:8]
        charts = [
            {
                "id": "supPurchaseChart",
                "title": "Supplier Purchases",
                "type": "bar",
                "horizontal": True,
                "format": "currency",
                "labels": [s["supplier"] for s in top_s] or ["No Data"],
                "datasets": [{"label": "Purchases", "data": [s["total_purchases"] for s in top_s] or [0], "color": "#1d4ed8"}],
            },
            {
                "id": "supPendingChart",
                "title": "Pending Payments by Supplier",
                "type": "bar",
                "horizontal": True,
                "format": "currency",
                "labels": [s["supplier"] for s in top_due] or ["No Pending"],
                "datasets": [{"label": "Pending", "data": [s["balance_due"] for s in top_due] or [0], "color": "#b45309"}],
            },
        ]

        return {
            "summary_cards": cards,
            "charts": charts,
            "subtabs": {
                "supplier_purchases": cls._build_subtab(
                    "supplier_purchases", "Supplier Purchases",
                    [
                        {"key": "supplier", "label": "Supplier"},
                        {"key": "phone", "label": "Phone"},
                        {"key": "bills", "label": "Bills", "type": "int", "align": "end", "sum": True},
                        {"key": "total_purchases", "label": "Total Purchases", "type": "currency", "align": "end", "sum": True},
                        {"key": "amount_paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "balance_due", "label": "Outstanding", "type": "currency", "align": "end", "sum": True},
                    ],
                    sup_rows,
                ),
                "payments": cls._build_subtab(
                    "payments", "Payments",
                    [
                        {"key": "date", "label": "Date"},
                        {"key": "supplier", "label": "Supplier"},
                        {"key": "purchase_number", "label": "PO Number"},
                        {"key": "method", "label": "Method"},
                        {"key": "status", "label": "Status", "type": "badge"},
                        {"key": "amount", "label": "Amount", "type": "currency", "align": "end", "sum": True},
                    ],
                    payment_rows,
                ),
                "outstanding": cls._build_subtab(
                    "outstanding", "Outstanding Balance",
                    [
                        {"key": "supplier", "label": "Supplier"},
                        {"key": "phone", "label": "Phone"},
                        {"key": "bills", "label": "Bills", "type": "int", "align": "end", "sum": True},
                        {"key": "total_purchases", "label": "Total Billed", "type": "currency", "align": "end", "sum": True},
                        {"key": "amount_paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                        {"key": "balance_due", "label": "Balance Due", "type": "currency", "align": "end", "sum": True},
                    ],
                    outstanding_rows,
                ),
                "transactions": cls._build_subtab(
                    "transactions", "Transaction History",
                    [
                        {"key": "date", "label": "Date"},
                        {"key": "supplier", "label": "Supplier"},
                        {"key": "type", "label": "Type", "type": "badge"},
                        {"key": "reference", "label": "Reference"},
                        {"key": "billed", "label": "Billed", "type": "currency", "align": "end", "sum": True},
                        {"key": "paid", "label": "Paid", "type": "currency", "align": "end", "sum": True},
                    ],
                    tx_rows,
                ),
            },
        }

    # ------------------------------------------------------------------
    # 9. EMPLOYEES REPORT
    # ------------------------------------------------------------------
    @classmethod
    def _employee_report(cls, start_date, end_date, **kwargs):
        sales = cls._fetch_sales_rows(start_date, end_date, filters=kwargs.get("filters"))
        purchases = cls._fetch_purchases_rows(start_date, end_date, approved_only=True, filters=kwargs.get("filters"))
        deliveries = cls._fetch_deliveries_rows(start_date, end_date, filters=kwargs.get("filters"))

        audit_rows = []
        if cls._table_exists("audit_logs"):
            dc, dp = _date_clause("created_at", start_date, end_date)
            for r in Database.fetch_all(
                f"SELECT created_at, COALESCE(username, 'System') AS staff, action, COALESCE(ip_address, '—') AS ip_address FROM audit_logs WHERE 1=1 {dc} ORDER BY created_at DESC LIMIT 250",
                tuple(dp),
            ):
                audit_rows.append({
                    "date": _fmt_date(r.get("created_at")),
                    "staff": r.get("staff") or "System",
                    "action": r.get("action") or "—",
                    "ip_address": r.get("ip_address") or "—",
                })

        sales_by_staff = defaultdict(lambda: {"invoices": 0, "sales_total": 0.0, "collected": 0.0})
        for r in sales:
            k = r["staff_name"]
            sales_by_staff[k]["invoices"] += 1
            sales_by_staff[k]["sales_total"] += r["grand_total"]
            sales_by_staff[k]["collected"] += r["amount_paid"]

        pur_by_staff = defaultdict(lambda: {"bills": 0, "purchase_total": 0.0})
        for r in purchases:
            k = r["staff_name"]
            pur_by_staff[k]["bills"] += 1
            pur_by_staff[k]["purchase_total"] += r["grand_total"]

        del_by_staff = defaultdict(lambda: {"assigned": 0, "delivered": 0, "pending": 0, "failed": 0})
        for d in deliveries:
            k = d.get("driver_name") or "Unassigned"
            del_by_staff[k]["assigned"] += 1
            st = (d.get("status") or "").lower()
            if st == "delivered":
                del_by_staff[k]["delivered"] += 1
            elif st in ("failed", "cancelled", "returned"):
                del_by_staff[k]["failed"] += 1
            else:
                del_by_staff[k]["pending"] += 1

        # Performance summary across all active actors
        all_staff = sorted(set(sales_by_staff.keys()) | set(pur_by_staff.keys()) | set(del_by_staff.keys()))
        perf_rows = []
        for s in all_staff:
            sv = sales_by_staff[s]
            pv = pur_by_staff[s]
            dv = del_by_staff[s]
            score = sv["invoices"] * 2 + pv["bills"] * 2 + dv["delivered"] * 3
            perf_rows.append({
                "staff": s,
                "sales_count": sv["invoices"],
                "sales_value": _round2(sv["sales_total"]),
                "purchase_count": pv["bills"],
                "purchase_value": _round2(pv["purchase_total"]),
                "deliveries_done": dv["delivered"],
                "activity_score": score,
            })
        perf_rows.sort(key=lambda x: (x["activity_score"], x["sales_value"]), reverse=True)

        sales_act_rows = sorted(
            [{"staff": k, "invoices": v["invoices"], "sales_total": _round2(v["sales_total"]), "collected": _round2(v["collected"])}
             for k, v in sales_by_staff.items()],
            key=lambda x: x["sales_total"], reverse=True,
        )
        pur_act_rows = sorted(
            [{"staff": k, "bills": v["bills"], "purchase_total": _round2(v["purchase_total"])}
             for k, v in pur_by_staff.items()],
            key=lambda x: x["purchase_total"], reverse=True,
        )
        del_act_rows = sorted(
            [{"staff": k, **v} for k, v in del_by_staff.items()],
            key=lambda x: x["delivered"], reverse=True,
        )

        total_sales_val = _round2(sum(r["sales_value"] for r in perf_rows))
        total_delivered = sum(r["deliveries_done"] for r in perf_rows)
        cards = [
            {"label": "Active Staff", "value": len(all_staff), "type": "int", "meta": "With activity in range", "tone": "primary"},
            {"label": "Audit Events", "value": len(audit_rows), "type": "int", "meta": "Logged actions", "tone": "neutral"},
            {"label": "Sales Handled", "value": total_sales_val, "type": "currency", "meta": f"{len(sales)} invoices", "tone": "success"},
            {"label": "Deliveries Completed", "value": total_delivered, "type": "int", "meta": f"{len(deliveries)} total deliveries", "tone": "neutral"},
        ]

        top_p = perf_rows[:8]
        charts = [
            {
                "id": "empActivityChart",
                "title": "Employee Activity Breakdown",
                "type": "bar",
                "format": "int",
                "labels": [p["staff"] for p in top_p] or ["No Data"],
                "datasets": [
                    {"label": "Sales", "data": [p["sales_count"] for p in top_p] or [0], "color": "#1d4ed8"},
                    {"label": "Purchases", "data": [p["purchase_count"] for p in top_p] or [0], "color": "#b45309"},
                    {"label": "Deliveries", "data": [p["deliveries_done"] for p in top_p] or [0], "color": "#15803d"},
                ],
            },
            {
                "id": "empPerformanceChart",
                "title": "Performance Score",
                "type": "bar",
                "horizontal": True,
                "format": "int",
                "labels": [p["staff"] for p in top_p] or ["No Data"],
                "datasets": [{"label": "Score", "data": [p["activity_score"] for p in top_p] or [0], "color": "#0369a1"}],
            },
        ]

        return {
            "summary_cards": cards,
            "charts": charts,
            "subtabs": {
                "activity": cls._build_subtab(
                    "activity", "Employee Activity",
                    [
                        {"key": "date", "label": "Date / Time"},
                        {"key": "staff", "label": "Staff"},
                        {"key": "action", "label": "Action"},
                        {"key": "ip_address", "label": "IP Address"},
                    ],
                    audit_rows, footer={},
                ),
                "sales_activity": cls._build_subtab(
                    "sales_activity", "Sales Activity",
                    [
                        {"key": "staff", "label": "Staff"},
                        {"key": "invoices", "label": "Invoices", "type": "int", "align": "end", "sum": True},
                        {"key": "sales_total", "label": "Sales Total", "type": "currency", "align": "end", "sum": True},
                        {"key": "collected", "label": "Collected", "type": "currency", "align": "end", "sum": True},
                    ],
                    sales_act_rows,
                ),
                "purchase_activity": cls._build_subtab(
                    "purchase_activity", "Purchase Activity",
                    [
                        {"key": "staff", "label": "Staff"},
                        {"key": "bills", "label": "Bills", "type": "int", "align": "end", "sum": True},
                        {"key": "purchase_total", "label": "Purchase Total", "type": "currency", "align": "end", "sum": True},
                    ],
                    pur_act_rows,
                ),
                "delivery_activity": cls._build_subtab(
                    "delivery_activity", "Delivery Activity",
                    [
                        {"key": "staff", "label": "Driver"},
                        {"key": "assigned", "label": "Assigned", "type": "int", "align": "end", "sum": True},
                        {"key": "pending", "label": "Active / Pending", "type": "int", "align": "end", "sum": True},
                        {"key": "delivered", "label": "Delivered", "type": "int", "align": "end", "sum": True},
                        {"key": "failed", "label": "Failed / Cancelled", "type": "int", "align": "end", "sum": True},
                    ],
                    del_act_rows,
                ),
                "performance": cls._build_subtab(
                    "performance", "Performance Summary",
                    [
                        {"key": "staff", "label": "Staff"},
                        {"key": "sales_count", "label": "Sales", "type": "int", "align": "end", "sum": True},
                        {"key": "sales_value", "label": "Sales Value", "type": "currency", "align": "end", "sum": True},
                        {"key": "purchase_count", "label": "Purchases", "type": "int", "align": "end", "sum": True},
                        {"key": "purchase_value", "label": "Purchase Value", "type": "currency", "align": "end", "sum": True},
                        {"key": "deliveries_done", "label": "Delivered", "type": "int", "align": "end", "sum": True},
                        {"key": "activity_score", "label": "Score", "type": "int", "align": "end", "sum": True},
                    ],
                    perf_rows,
                ),
            },
        }

    # ------------------------------------------------------------------
    # 10. DELIVERY REPORT
    # ------------------------------------------------------------------
    @classmethod
    def _delivery_report(cls, start_date, end_date, delivery_driver_id, can_view_cost, **kwargs):
        raw = cls._fetch_deliveries_rows(start_date, end_date, assigned_driver_id=delivery_driver_id, filters=kwargs.get("filters"))

        def _fmt_row(d):
            row = {
                "delivery_number": d.get("delivery_number") or "—",
                "invoice_number": d.get("invoice_number") or "—",
                "customer": d.get("customer_name") or "—",
                "phone": d.get("phone") or "—",
                "driver": d.get("driver_name") or "Unassigned",
                "delivery_date": _fmt_date(d.get("delivery_date")),
                "status": d.get("status") or "Pending",
                "notes": d.get("notes") or "—",
            }
            if can_view_cost:
                row["amount"] = _round2(d.get("amount"))
            return row

        pending = [_fmt_row(d) for d in raw if (d.get("status") or "") == "Pending"]
        assigned = [_fmt_row(d) for d in raw if d.get("driver_id") is not None and (d.get("status") or "") in ("Pending", "Assigned", "Out for Delivery")]
        out_for_delivery = [_fmt_row(d) for d in raw if (d.get("status") or "") == "Out for Delivery"]
        delivered = [_fmt_row(d) for d in raw if (d.get("status") or "") == "Delivered"]
        failed = [_fmt_row(d) for d in raw if (d.get("status") or "") in ("Failed", "Cancelled")]
        returned = [_fmt_row(d) for d in raw if (d.get("status") or "") == "Returned"]

        cols = [
            {"key": "delivery_number", "label": "Delivery No"},
            {"key": "invoice_number", "label": "Invoice"},
            {"key": "customer", "label": "Customer"},
            {"key": "phone", "label": "Phone"},
            {"key": "driver", "label": "Driver"},
            {"key": "delivery_date", "label": "Date"},
        ]
        if can_view_cost:
            cols.append({"key": "amount", "label": "Amount", "type": "currency", "align": "end", "sum": True})
        cols.extend([
            {"key": "status", "label": "Status", "type": "badge"},
            {"key": "notes", "label": "Notes"},
        ])

        cards = [
            {"label": "Pending", "value": len(pending), "type": "int", "meta": "Awaiting dispatch", "tone": "warning"},
            {"label": "Assigned", "value": len(assigned), "type": "int", "meta": "Active with driver", "tone": "primary"},
            {"label": "Out for Delivery", "value": len(out_for_delivery), "type": "int", "meta": "In transit", "tone": "neutral"},
            {"label": "Delivered", "value": len(delivered), "type": "int", "meta": "Completed", "tone": "success"},
            {"label": "Failed / Returned", "value": len(failed) + len(returned), "type": "int", "meta": f"{len(failed)} failed/cancelled · {len(returned)} returned", "tone": "danger"},
        ]

        charts = [
            {
                "id": "deliveryStatusChart",
                "title": "Deliveries by Status",
                "type": "bar",
                "format": "int",
                "labels": ["Pending", "Assigned", "Out for Delivery", "Delivered", "Failed / Cancelled", "Returned"],
                "datasets": [{"label": "Deliveries", "data": [len(pending), len(assigned), len(out_for_delivery), len(delivered), len(failed), len(returned)], "color": "#1d4ed8"}],
            },
            {
                "id": "deliveryShareChart",
                "title": "Outcome Share",
                "type": "doughnut",
                "format": "int",
                "labels": ["Pending", "Assigned", "Out for Delivery", "Delivered", "Failed / Cancelled", "Returned"],
                "datasets": [{
                    "label": "Count",
                    "data": [len(pending), len(assigned), len(out_for_delivery), len(delivered), len(failed), len(returned)],
                    "colors": ["#b45309", "#1d4ed8", "#0369a1", "#15803d", "#b91c1c", "#64748b"],
                }],
            },
        ]

        return {
            "summary_cards": cards,
            "charts": charts,
            "subtabs": {
                "pending": cls._build_subtab("pending", "Pending Deliveries", cols, pending),
                "assigned": cls._build_subtab("assigned", "Assigned Deliveries", cols, assigned),
                "out_for_delivery": cls._build_subtab("out_for_delivery", "Out for Delivery", cols, out_for_delivery),
                "delivered": cls._build_subtab("delivered", "Delivered", cols, delivered),
                "failed": cls._build_subtab("failed", "Failed Deliveries", cols, failed),
                "returned": cls._build_subtab("returned", "Returned Deliveries", cols, returned),
            },
        }
