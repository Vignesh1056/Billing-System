from decimal import Decimal, InvalidOperation
import re
import uuid

from flask import Blueprint, render_template, request, jsonify, abort, send_file, flash, redirect, url_for
from flask_login import login_required, current_user
from models.sale_model import SaleModel
from models.credit_sales_model import CreditSalesModel
from models.payment_model import PaymentModel
from models.customer_model import CustomerModel
from models.purchase_model import PurchaseModel
from models.product_model import ProductModel
from models.supplier_model import SupplierModel
from models.company_model import CompanyModel
from models.user_model import UserModel
from utils.logger import LogManager
from utils.export import ExportEngine
from utils.costs import for_user
import datetime
import io

logger = LogManager.get_logger("reports_route")
reports_bp = Blueprint('reports', __name__)

from utils.decorators import permission_required

def _own_sales_filter(module):
    if current_user.has_permission(module, "can_view_all"):
        return None
    user_id = getattr(current_user, "real_id", current_user.get_id())
    return (
        int(user_id) if str(user_id).isdigit() else -1,
        "employee" if hasattr(current_user, "real_id") else "user",
    )

@reports_bp.before_request
@login_required
def require_reports_access():
    pass

@reports_bp.route('/')
@login_required
@permission_required('Sales & CRM', 'can_view')
def index():
    # This acts as the Sales History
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
@permission_required('Sales & CRM', 'can_view')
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
@permission_required('Sales & CRM', 'can_edit')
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
@permission_required('Sales & CRM', 'can_view')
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
@permission_required('Sales & CRM', 'can_view')
def credit_payment_receipt(payment_id):
    payment = CreditSalesModel.get_receipt_payment(payment_id)
    if not payment:
        abort(404, description="Payment receipt not found")
    return render_template('credit_payment_receipt.html', payment=payment)

@reports_bp.route('/sales')
@login_required
@permission_required('Reports', 'can_view')
def sales():
    start_date = request.args.get('start_date', '')
    end_date = request.args.get('end_date', '')
    
    scope = _own_sales_filter("Sales Reports")
    metrics = SaleModel.get_report_metrics(
        start_date=start_date, end_date=end_date,
        created_by=scope[0] if scope else None,
        created_by_type=scope[1] if scope else None,
    )
    metrics = for_user(metrics, current_user, "Sales Reports")
    return render_template('reports.html', metrics=metrics, start_date=start_date, end_date=end_date)

@reports_bp.route('/export/excel')
@login_required
@permission_required('Reports', 'can_view')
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
@permission_required('Reports', 'can_view')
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

@reports_bp.route('/purchases')
@login_required
@permission_required('Reports', 'can_view')
def purchases():
    # 1. Capture Filters
    filters = {
        'date_from': request.args.get('date_from'),
        'date_to': request.args.get('date_to'),
        'supplier_id': request.args.get('supplier_id'),
        'product_id': request.args.get('product_id'),
        'employee_id': request.args.get('employee_id'),
        'payment_status': request.args.get('payment_status'),
        'payment_method': request.args.get('payment_method'),
        'min_amount': request.args.get('min_amount'),
        'max_amount': request.args.get('max_amount'),
        'search': request.args.get('search')
    }
    
    # Remove empty filters
    filters = {k: v for k, v in filters.items() if v}
    
    # 2. Fetch Data
    purchases_list = PurchaseModel.get_all_purchases(filters)
    metrics = PurchaseModel.get_purchase_summary_metrics(filters)
    charts = PurchaseModel.get_purchase_charts_data(filters)
    
    # Calculate footer totals
    footer_totals = {
        'total_bills': len(purchases_list),
        'total_quantity': sum(int(p.get('total_items') or 0) for p in purchases_list),
        'total_gst': sum(float(p.get('tax_amount', 0)) for p in purchases_list),
        'total_discount': sum(float(p.get('discount_amount', 0)) for p in purchases_list),
        'grand_total': sum(float(p.get('grand_total', 0)) for p in purchases_list)
    }
    
    # 3. Handle Exports
    export_type = request.args.get('export')
    if export_type == 'excel':
        output = ExportEngine.generate_purchases_excel(purchases_list)
        return send_file(output, as_attachment=True, download_name=f"Purchase_Report_{datetime.datetime.now().strftime('%Y%m%d')}.xlsx", mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    elif export_type == 'pdf':
        company = CompanyModel.get_settings()
        output = ExportEngine.generate_purchases_pdf(purchases_list, company)
        return send_file(output, as_attachment=True, download_name=f"Purchase_Report_{datetime.datetime.now().strftime('%Y%m%d')}.pdf", mimetype='application/pdf')
    elif export_type == 'csv':
        output = ExportEngine.generate_purchases_csv(purchases_list)
        return send_file(output, as_attachment=True, download_name=f"Purchase_Report_{datetime.datetime.now().strftime('%Y%m%d')}.csv", mimetype='text/csv')
        
    # 4. Data for Dropdowns
    suppliers = SupplierModel.get_all_suppliers()
    users = UserModel.get_all_users()
    
    return render_template(
        'reports_purchases.html',
        purchases=purchases_list,
        metrics=metrics,
        charts=charts,
        suppliers=suppliers,
        users=users,
        filters=filters,
        footer_totals=footer_totals
    )

@reports_bp.route('/stock')
@login_required
@permission_required('Reports', 'can_view')
def stock():
    # 1. Capture Filters
    filters = {
        'category_id': request.args.get('category_id'),
        'status': request.args.get('status'),
        'search': request.args.get('search')
    }
    
    # Remove empty filters
    filters = {k: v for k, v in filters.items() if v}
    
    # 2. Fetch Data
    products_list = ProductModel.get_all_products(filters)
    metrics = ProductModel.get_stock_summary_metrics(filters)
    charts = ProductModel.get_stock_charts_data(filters)
    
    # Calculate footer totals
    footer_totals = {
        'total_items': len(products_list),
        'total_qty': sum(int(p.get('stock_quantity', 0)) for p in products_list),
        'total_value': sum(float(p.get('purchase_price', 0)) * int(p.get('stock_quantity', 0)) for p in products_list)
    }
    
    # 3. Handle Exports
    export_type = request.args.get('export')
    if export_type == 'excel':
        output = ExportEngine.generate_stock_excel(products_list)
        return send_file(output, as_attachment=True, download_name=f"Stock_Report_{datetime.datetime.now().strftime('%Y%m%d')}.xlsx", mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    elif export_type == 'pdf':
        company = CompanyModel.get_settings()
        output = ExportEngine.generate_stock_pdf(products_list, company)
        return send_file(output, as_attachment=True, download_name=f"Stock_Report_{datetime.datetime.now().strftime('%Y%m%d')}.pdf", mimetype='application/pdf')
    elif export_type == 'csv':
        output = ExportEngine.generate_stock_csv(products_list)
        return send_file(output, as_attachment=True, download_name=f"Stock_Report_{datetime.datetime.now().strftime('%Y%m%d')}.csv", mimetype='text/csv')
        
    # 4. Data for Dropdowns
    categories = ProductModel.get_categories()
    
    return render_template(
        'reports_stock.html',
        products=products_list,
        metrics=metrics,
        charts=charts,
        categories=categories,
        filters=filters,
        footer_totals=footer_totals
    )

@reports_bp.route('/gst')
@login_required
@permission_required('Reports', 'can_view')
def gst():
        from models.generic_model import GenericModel
        records = GenericModel.get_all_records('reports_gst')
        return render_template('generic_crud.html', module_title='GST Reports', module_id='reports_gst', fields=[{'name': 'month', 'label': 'Month', 'type': 'text'}, {'name': 'gst_paid', 'label': 'GST Paid', 'type': 'number'}, {'name': 'gst_collected', 'label': 'GST Collected', 'type': 'number'}], records=records)

@reports_bp.route('/customer')
@login_required
@permission_required('Reports', 'can_view')
def customer():
        from models.generic_model import GenericModel
        records = GenericModel.get_all_records('reports_customer')
        return render_template('generic_crud.html', module_title='Customer Reports', module_id='reports_customer', fields=[{'name': 'customer', 'label': 'Customer', 'type': 'text'}, {'name': 'total_sales', 'label': 'Total Sales', 'type': 'number'}], records=records)

@reports_bp.route('/supplier')
@login_required
@permission_required('Reports', 'can_view')
def supplier():
        from models.generic_model import GenericModel
        records = GenericModel.get_all_records('reports_supplier')
        return render_template('generic_crud.html', module_title='Supplier Reports', module_id='reports_supplier', fields=[{'name': 'supplier', 'label': 'Supplier', 'type': 'text'}, {'name': 'total_purchases', 'label': 'Total Purchases', 'type': 'number'}], records=records)

@reports_bp.route('/employee')
@login_required
@permission_required('Reports', 'can_view')
def employee():
        from models.generic_model import GenericModel
        records = GenericModel.get_all_records('reports_employee')
        return render_template('generic_crud.html', module_title='Employee Reports', module_id='reports_employee', fields=[{'name': 'employee', 'label': 'Employee', 'type': 'text'}, {'name': 'performance', 'label': 'Performance Score', 'type': 'number'}], records=records)

@reports_bp.route('/pnl')
@login_required
@permission_required('Reports', 'can_view')
def pnl():
        from models.generic_model import GenericModel
        records = GenericModel.get_all_records('reports_pnl')
        return render_template('generic_crud.html', module_title='Profit & Loss', module_id='reports_pnl', fields=[{'name': 'period', 'label': 'Period', 'type': 'text'}, {'name': 'revenue', 'label': 'Revenue', 'type': 'number'}, {'name': 'expenses', 'label': 'Expenses', 'type': 'number'}, {'name': 'profit', 'label': 'Net Profit', 'type': 'number'}], records=records)
