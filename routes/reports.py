from decimal import Decimal, InvalidOperation
import datetime
import re
import uuid

from flask import Blueprint, render_template, request, jsonify, abort, send_file, flash, redirect, url_for
from flask_login import login_required, current_user

from models.sale_model import SaleModel
from models.credit_sales_model import CreditSalesModel
from models.payment_model import PaymentModel
from models.customer_model import CustomerModel
from models.company_model import CompanyModel
from models.report_model import REPORT_SECTIONS, SECTION_META, ReportModel
from utils.logger import LogManager
from utils.export import ExportEngine
from utils.costs import for_user
from utils.decorators import permission_required
from utils.tenant import current_company_id, current_branch_id, resolve_branch_filter
from models.tenant_model import TenantModel

logger = LogManager.get_logger("reports_route")
reports_bp = Blueprint('reports', __name__)


def _own_sales_filter(module):
    if current_user.has_permission(module, "can_view_all"):
        return None
    user_id = getattr(current_user, "real_id", current_user.get_id())
    return (
        int(user_id) if str(user_id).isdigit() else -1,
        "employee" if hasattr(current_user, "real_id") else "user",
    )


def _delivery_driver_scope():
    if current_user.has_permission("Delivery & Logistics", "can_view_all"):
        return None
    driver_id = getattr(current_user, "real_id", None)
    return int(driver_id) if driver_id is not None and str(driver_id).isdigit() else -1


def _authorized_sections():
    allowed = []
    for key, label, module, icon in REPORT_SECTIONS:
        if current_user.has_permission(module, "can_view"):
            allowed.append({
                "key": key,
                "label": label,
                "module": module,
                "icon": icon,
                "url": url_for(f"reports.{key}"),
            })
    return allowed


def _can_view_cost_for(section):
    module = SECTION_META[section]["module"]
    if section == "dashboard":
        return current_user.has_permission("Profit & Loss", "can_view_cost") or current_user.has_permission("Dashboard Reports", "can_view_cost")
    return bool(current_user.has_permission(module, "can_view_cost"))


def _validate_iso_date(value):
    if not value:
        return ""
    value = str(value).strip()
    try:
        datetime.date.fromisoformat(value)
        return value
    except ValueError:
        return ""


def _parse_report_filters():
    start_date = _validate_iso_date(request.args.get("start_date") or request.args.get("date_from") or "")
    end_date = _validate_iso_date(request.args.get("end_date") or request.args.get("date_to") or "")
    search = (request.args.get("search") or "").strip()
    raw_branch = (request.args.get("branch_id") or "").strip()
    effective_branch = resolve_branch_filter(raw_branch if raw_branch.isdigit() else None)
    return {
        "start_date": start_date,
        "end_date": end_date,
        "search": search,
        "company_id": current_company_id(),
        "branch_id": effective_branch,
    }


def _load_section_data(section, filters):
    if section not in SECTION_META:
        abort(404, description="Report section not found")

    module = SECTION_META[section]["module"]
    if not current_user.has_permission(module, "can_view"):
        abort(403)

    user_scope = _own_sales_filter(module) if section in ("sales", "dashboard") else None
    delivery_driver_id = _delivery_driver_scope() if section == "delivery" else None
    can_view_cost = _can_view_cost_for(section)
    # Profit & Loss explicitly requires cost visibility to view financial profit figures
    if section == "pnl" and not can_view_cost:
        # Allow viewing if user has explicit Profit & Loss view permission (admin/manager),
        # otherwise restrict cost data cleanly.
        can_view_cost = bool(current_user.has_permission("Profit & Loss", "can_view"))

    return ReportModel.get_section_report(
        section=section,
        filters=filters,
        user_scope=user_scope,
        delivery_driver_id=delivery_driver_id,
        can_view_cost=can_view_cost,
    )


def _render_report_hub(section):
    module = SECTION_META[section]["module"]
    if not current_user.has_permission(module, "can_view"):
        abort(403)
    filters = _parse_report_filters()
    export_type = (request.args.get("export") or "").strip().lower()
    if export_type in ("csv", "xlsx", "excel", "pdf"):
        return _export_section(section, filters, export_type, request.args.get("subtab"))

    cid = current_company_id()
    assigned_bid = current_branch_id()
    branches = TenantModel.get_branches(cid, active_only=True)
    if assigned_bid is not None:
        branches = [b for b in branches if b["id"] == assigned_bid]

    return render_template(
        "reports_hub.html",
        active_section=section,
        active_meta=SECTION_META[section],
        authorized_sections=_authorized_sections(),
        initial_filters=filters,
        initial_subtab=(request.args.get("subtab") or "").strip(),
        branches=branches,
        branch_locked=assigned_bid is not None,
    )


def _export_section(section, filters, export_format, subtab_key=None):
    payload = _load_section_data(section, filters)
    subtabs = payload.get("subtabs", {})
    if not subtabs:
        abort(404, description="No report data available to export")
    if not subtab_key or subtab_key not in subtabs:
        subtab_key = next(iter(subtabs.keys()))
    subtab = subtabs[subtab_key]
    title = f"{payload['label']} Report — {subtab['label']}"
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    safe_name = f"{section}_{subtab_key}_{stamp}"

    fmt = "xlsx" if export_format == "excel" else export_format
    if fmt == "csv":
        buf = ExportEngine.generate_report_csv(title, subtab, generated_at=payload["generated_at"])
        return send_file(buf, as_attachment=True, download_name=f"{safe_name}.csv", mimetype="text/csv")
    if fmt == "xlsx":
        buf = ExportEngine.generate_report_excel(title, subtab, generated_at=payload["generated_at"])
        return send_file(
            buf,
            as_attachment=True,
            download_name=f"{safe_name}.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    if fmt == "pdf":
        company = CompanyModel.get_settings()
        buf = ExportEngine.generate_report_pdf(title, subtab, company=company, generated_at=payload["generated_at"])
        return send_file(buf, as_attachment=True, download_name=f"{safe_name}.pdf", mimetype="application/pdf")
    return jsonify({"success": False, "error": "Unsupported export format."}), 400


@reports_bp.before_request
@login_required
def require_reports_access():
    pass


# ------------------------------------------------------------------
# Existing Sales History & Credit Sales Routes (preserved intact)
# ------------------------------------------------------------------
@reports_bp.route('/')
@login_required
@permission_required('Sales History', 'can_view')
def index():
    search_term = request.args.get('search', '')
    start_date = request.args.get('start_date', '')
    end_date = request.args.get('end_date', '')

    scope = _own_sales_filter("Sales History")
    sales = SaleModel.get_all_sales(
        search_term=search_term, start_date=start_date, end_date=end_date,
        created_by=scope[0] if scope else None,
        created_by_type=scope[1] if scope else None,
    )
    return render_template('sales_history.html', sales=sales, search_term=search_term, start_date=start_date, end_date=end_date)


@reports_bp.route('/credit-sales')
@login_required
@permission_required('Credit Sales', 'can_view')
def credit_sales():
    filters = {
        'search': request.args.get('search', '').strip(),
        'start_date': request.args.get('start_date', ''),
        'end_date': request.args.get('end_date', ''),
        'payment_status': request.args.get('payment_status', '').upper(),
        'overdue': request.args.get('overdue') == '1'
    }
    summary = CreditSalesModel.get_summary()
    credit_sales_data = CreditSalesModel.get_credit_sales(
        search=filters['search'],
        start_date=filters['start_date'],
        end_date=filters['end_date'],
        payment_status=filters['payment_status'],
        overdue=filters['overdue']
    )
    return render_template(
        'credit_sales.html',
        summary=summary,
        credit_sales=credit_sales_data,
        filters=filters,
        today=datetime.date.today()
    )


@reports_bp.route('/credit-sales/<int:sale_id>/collect', methods=['GET', 'POST'])
@login_required
@permission_required('Credit Sales', 'can_add')
def collect_credit_payment(sale_id):
    if request.method == 'POST':
        idempotency_key = request.form.get('idempotency_key', '')
        payment_method = request.form.get('payment_method', '')
        try:
            amount = Decimal(request.form.get('amount', ''))
            rounded_amount = amount.quantize(Decimal('0.01'))
        except (InvalidOperation, ValueError):
            flash("Enter a valid payment amount.", "danger")
            return redirect(url_for('reports.collect_credit_payment', sale_id=sale_id))

        if (not amount.is_finite() or amount <= 0 or amount != rounded_amount
                or not re.fullmatch(r'[0-9a-f]{32}', idempotency_key)):
            flash("Enter a positive amount with up to two decimal places.", "danger")
            return redirect(url_for('reports.collect_credit_payment', sale_id=sale_id))

        try:
            success, result = CreditSalesModel.collect_payment(
                sale_id, rounded_amount, payment_method, idempotency_key
            )
        except Exception as error:
            logger.error(f"Could not collect payment for credit sale {sale_id}: {error}")
            flash("Payment could not be saved. Please try again.", "danger")
            return redirect(url_for('reports.credit_sales'))

        if success:
            flash("Payment collected successfully.", "success")
            return redirect(url_for('reports.credit_payment_history', sale_id=sale_id))
        flash(result, "warning")
        if "already submitted" in result:
            return redirect(url_for('reports.credit_payment_history', sale_id=sale_id))
        return redirect(url_for('reports.collect_credit_payment', sale_id=sale_id))

    invoice = CreditSalesModel.get_credit_invoice(sale_id, outstanding_only=True)
    if not invoice:
        abort(404, description="Outstanding credit invoice not found")
    return render_template(
        'credit_payment_form.html',
        invoice=invoice,
        idempotency_key=uuid.uuid4().hex
    )


@reports_bp.route('/credit-sales/<int:sale_id>/payments')
@login_required
@permission_required('Credit Sales', 'can_view')
def credit_payment_history(sale_id):
    invoice, payments = CreditSalesModel.get_payment_history(sale_id)
    if not invoice:
        abort(404, description="Credit invoice not found")
    return render_template(
        'credit_payment_history.html',
        invoice=invoice,
        payments=payments
    )


@reports_bp.route('/credit-sales/payments/<int:payment_id>/receipt')
@login_required
@permission_required('Credit Sales', 'can_view')
def credit_payment_receipt(payment_id):
    payment = CreditSalesModel.get_receipt_payment(payment_id)
    if not payment:
        abort(404, description="Payment receipt not found")
    return render_template('credit_payment_receipt.html', payment=payment)


@reports_bp.route('/export/excel')
@login_required
@permission_required('Sales Reports', 'can_view')
def export_excel():
    search_term = request.args.get('search', '')
    start_date = request.args.get('start_date', '')
    end_date = request.args.get('end_date', '')

    scope = _own_sales_filter("Sales Reports")
    sales = SaleModel.get_all_sales(
        search_term=search_term, start_date=start_date, end_date=end_date,
        created_by=scope[0] if scope else None,
        created_by_type=scope[1] if scope else None,
        exclude_voided=True,
    )
    sales = for_user(sales, current_user, "Sales Reports")
    buffer = ExportEngine.generate_sales_excel(sales)

    return send_file(
        buffer,
        as_attachment=True,
        download_name=f'Sales_Report_{datetime.datetime.now().strftime("%Y%m%d")}.xlsx',
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )


@reports_bp.route('/export/pdf')
@login_required
@permission_required('Sales Reports', 'can_view')
def export_pdf():
    search_term = request.args.get('search', '')
    start_date = request.args.get('start_date', '')
    end_date = request.args.get('end_date', '')

    scope = _own_sales_filter("Sales Reports")
    sales = SaleModel.get_all_sales(
        search_term=search_term, start_date=start_date, end_date=end_date,
        created_by=scope[0] if scope else None,
        created_by_type=scope[1] if scope else None,
        exclude_voided=True,
    )
    sales = for_user(sales, current_user, "Sales Reports")
    buffer = ExportEngine.generate_sales_pdf(sales)

    return send_file(
        buffer,
        as_attachment=True,
        download_name=f'Sales_Report_{datetime.datetime.now().strftime("%Y%m%d")}.pdf',
        mimetype='application/pdf'
    )


@reports_bp.route('/invoice/print/<int:sale_id>')
@login_required
def print_invoice(sale_id):
    sale = SaleModel.get_sale_by_id(sale_id)
    if not sale:
        abort(404, description="Invoice not found")

    items = for_user(SaleModel.get_sale_items(sale_id), current_user, "POS Billing")
    customer = None
    if sale.get('customer_id'):
        customer = CustomerModel.get_customer_by_id(sale['customer_id'])

    payments = PaymentModel.get_payments_by_sale(sale_id)
    company = CompanyModel.get_settings()
    return render_template('invoice_print.html', sale=sale, items=items, customer=customer, payments=payments, company=company)


@reports_bp.route('/invoice/pdf/<int:sale_id>')
@login_required
def invoice_pdf(sale_id):
    sale = SaleModel.get_sale_by_id(sale_id)
    if not sale:
        abort(404, description="Invoice not found")
    items = for_user(SaleModel.get_sale_items(sale_id), current_user, "POS Billing")
    payment = SaleModel.get_sale_payment(sale_id) or {}
    company = CompanyModel.get_settings()
    from utils.pdf_generator import PDFInvoiceGenerator
    pdf_path = PDFInvoiceGenerator.generate_invoice(sale, items, payment, company)
    if not pdf_path:
        abort(500, description="Could not generate invoice PDF")
    return send_file(pdf_path, mimetype='application/pdf', as_attachment=False)


# ------------------------------------------------------------------
# Unified Real-Database Report Hub Pages
# ------------------------------------------------------------------
@reports_bp.route('/hub')
@login_required
def hub():
    sections = _authorized_sections()
    if not sections:
        abort(403)
    return redirect(sections[0]["url"])


@reports_bp.route('/dashboard')
@login_required
@permission_required('Dashboard Reports', 'can_view')
def dashboard():
    return _render_report_hub('dashboard')


@reports_bp.route('/sales')
@login_required
@permission_required('Sales Reports', 'can_view')
def sales():
    return _render_report_hub('sales')


@reports_bp.route('/purchases')
@login_required
@permission_required('Purchase Reports', 'can_view')
def purchases():
    return _render_report_hub('purchases')


@reports_bp.route('/stock')
@login_required
@permission_required('Stock Reports', 'can_view')
def stock():
    return _render_report_hub('stock')


@reports_bp.route('/gst')
@login_required
@permission_required('GST Reports', 'can_view')
def gst():
    return _render_report_hub('gst')


@reports_bp.route('/pnl')
@login_required
@permission_required('Profit & Loss', 'can_view')
def pnl():
    return _render_report_hub('pnl')


@reports_bp.route('/customer')
@login_required
@permission_required('Customer Reports', 'can_view')
def customer():
    return _render_report_hub('customer')


@reports_bp.route('/supplier')
@login_required
@permission_required('Supplier Reports', 'can_view')
def supplier():
    return _render_report_hub('supplier')


@reports_bp.route('/employee')
@login_required
@permission_required('Employee Reports', 'can_view')
def employee():
    return _render_report_hub('employee')


@reports_bp.route('/delivery')
@login_required
@permission_required('Delivery & Logistics', 'can_view')
def delivery():
    return _render_report_hub('delivery')


# ------------------------------------------------------------------
# Unified JSON Data & Export APIs (RBAC-enforced per section)
# ------------------------------------------------------------------
@reports_bp.route('/api/<section>')
@login_required
def api_report(section):
    if section not in SECTION_META:
        return jsonify({"success": False, "error": "Unknown report section."}), 404
    module = SECTION_META[section]["module"]
    if not current_user.has_permission(module, "can_view"):
        return jsonify({"success": False, "error": "You do not have permission to view this report."}), 403

    filters = _parse_report_filters()
    try:
        data = _load_section_data(section, filters)
        return jsonify({"success": True, **data})
    except Exception as err:
        logger.exception("Failed generating report '%s': %s", section, err)
        return jsonify({"success": False, "error": "Failed to load report data. Please try again."}), 500


@reports_bp.route('/api/<section>/export')
@login_required
def api_export(section):
    if section not in SECTION_META:
        return jsonify({"success": False, "error": "Unknown report section."}), 404
    module = SECTION_META[section]["module"]
    if not current_user.has_permission(module, "can_view"):
        return jsonify({"success": False, "error": "You do not have permission to export this report."}), 403

    filters = _parse_report_filters()
    export_format = (request.args.get("format") or "csv").strip().lower()
    subtab_key = (request.args.get("subtab") or "").strip() or None
    try:
        return _export_section(section, filters, export_format, subtab_key)
    except Exception as err:
        logger.exception("Failed exporting report '%s': %s", section, err)
        return jsonify({"success": False, "error": "Export failed. Please try again."}), 500
