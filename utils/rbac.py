from flask import abort, current_app, redirect, request, url_for
from flask_login import current_user


ROUTE_PERMISSIONS = {
    "index": ("Dashboard", "can_view"),
    "uploaded_file": ("Dashboard", "can_view"),
    "auth.login": None,
    "auth.forgot_password": None,
    "auth.reset_password": None,
    "auth.logout": None,
    "auth.logout_auto": None,
    "auth.keep_alive": None,
    "auth.unlock_user": ("Security", "can_edit"),
    "superadmin.dashboard": ("Super Admin", "can_view"),
    "superadmin.admins": ("Admin Management", "can_view"),
    "superadmin.create_admin": ("Admin Management", "can_add"),
    "superadmin.update_admin": ("Admin Management", "can_edit"),
    "superadmin.toggle_admin_status": ("Admin Management", "can_edit"),
    "superadmin.unlock_admin": ("Admin Management", "can_edit"),
    "superadmin.reset_admin_password": ("Admin Management", "can_edit"),
    "superadmin.companies": ("Admin Management", "can_view"),
    "superadmin.create_company": ("Admin Management", "can_add"),
    "superadmin.update_company": ("Admin Management", "can_edit"),
    "superadmin.audit": ("System Oversight", "can_view"),
    "profile.index": None,
    "profile.update_info": None,
    "profile.update_password": None,
    "profile.upload_picture": None,
    "dashboard.index": ("Dashboard", "can_view"),
    "dashboard.security": ("Security", "can_view"),
    "dashboard.unlock_user": ("Security", "can_edit"),
    "dashboard.roles": ("Roles & Permissions", "can_view"),
    "dashboard.update_roles": ("Roles & Permissions", "can_edit"),
    "dashboard.users": ("Security", "can_view"),
    "dashboard.logins": ("Security", "can_view"),
    "dashboard.sessions": ("Security", "can_view"),
    "dashboard.backup": ("Backup & Restore", "can_view"),
    "billing.index": ("POS Billing", "can_view"),
    "billing.search_product": ("POS Billing", "can_view"),
    "billing.get_product_by_barcode": ("POS Billing", "can_view"),
    "billing.save_bill": ("POS Billing", "can_add"),
    "billing.create_razorpay_order": ("POS Billing", "can_add"),
    "billing.verify_payment": ("POS Billing", "can_add"),
    "billing.search_customer": ("Customers", "can_view"),
    "billing.returns": ("Sales Returns", "can_view"),
    "billing.initiate_return": ("Sales Returns", "can_add"),
    "billing.approve_return": ("Sales Returns", "can_approve"),
    "billing.search_invoice": ("Sales Returns", "can_view"),
    "billing.quotations": ("Quotations", "can_view"),
    "billing.void_sale": ("POS Billing", "can_void"),
    "customers.index": ("Customers", "can_view"),
    "customers.add": ("Customers", "can_add"),
    "customers.edit": ("Customers", "can_edit"),
    "customers.delete": ("Customers", "can_delete"),
    "customers.quick_add": ("Customers", "can_add"),
    "customers.ledger": ("Customers", "can_view"),
    "products.index": ("Products", "can_view"),
    "products.add": ("Products", "can_add"),
    "products.edit": ("Products", "can_edit"),
    "products.delete": ("Products", "can_delete"),
    "products.brands": ("Brands", "can_view"),
    "products.units": ("Units", "can_view"),
    "products.adjustment": ("Stock Adjustment", "can_view"),
    "categories.index": ("Categories", "can_view"),
    "categories.add": ("Categories", "can_add"),
    "categories.edit": ("Categories", "can_edit"),
    "categories.delete": ("Categories", "can_delete"),
    "suppliers.index": ("Suppliers", "can_view"),
    "suppliers.add": ("Suppliers", "can_add"),
    "suppliers.quick_add": ("Suppliers", "can_add"),
    "suppliers.edit": ("Suppliers", "can_edit"),
    "suppliers.delete": ("Suppliers", "can_delete"),
    "purchases.index": ("Purchases", "can_view"),
    "purchases.search_product": ("Purchases", "can_view"),
    "purchases.save_purchase": ("Purchases", "can_add"),
    "purchases.approve_purchase": ("Purchases", "can_approve"),
    "purchases.returns": ("Purchase Returns", "can_view"),
    "employees.index": ("Employee Details", "can_view"),
    "employees.generate_id": ("Employee Details", "can_add"),
    "employees.add_employee": ("Employee Details", "can_add"),
    "employees.get_employee": ("Employee Details", "can_view"),
    "employees.edit_employee": ("Employee Details", "can_edit"),
    "employees.toggle_status": ("Employee Details", "can_edit"),
    "employees.delete_employee": ("Employee Details", "can_edit"),
    "employees.attendance": ("Attendance", "can_view"),
    "employees.add_attendance": ("Attendance", "can_add"),
    "employees.delete_attendance": ("Attendance", "can_delete"),
    "employees.leaves": ("Leave Management", "can_view"),
    "employees.add_leave": ("Leave Management", "can_add"),
    "employees.update_leave_status": ("Leave Management", "can_edit"),
    "employees.delete_leave": ("Leave Management", "can_delete"),
    "employees.payroll": ("Payroll", "can_view"),
    "employees.generate_payroll": ("Payroll", "can_add"),
    "employees.update_payroll_status": ("Payroll", "can_edit"),
    "employees.view_payslip": ("Payroll", "can_view"),
    "employees.salary": ("Salary", "can_view"),
    "employees.update_salary": ("Salary", "can_edit"),
    "employees.logins": ("Login History", "can_view"),
    "employees.activity": ("Activity Logs", "can_view"),
    "delivery.management": ("Delivery & Logistics", "can_view"),
    "delivery.tracking": ("Delivery & Logistics", "can_view"),
    "delivery.add_delivery": ("Delivery & Logistics", "can_add"),
    "delivery.delivery_action": ("Delivery & Logistics", "can_edit"),
    "reports.index": ("Sales History", "can_view"),
    "reports.dashboard": ("Dashboard Reports", "can_view"),
    "reports.delivery": ("Delivery & Logistics", "can_view"),
    "reports.credit_sales": ("Credit Sales", "can_view"),
    "reports.collect_credit_payment": ("Credit Sales", "can_add"),
    "reports.credit_payment_history": ("Credit Sales", "can_view"),
    "reports.credit_payment_receipt": ("Credit Sales", "can_view"),
    "reports.sales": ("Sales Reports", "can_view"),
    "reports.export_excel": ("Sales Reports", "can_view"),
    "reports.export_pdf": ("Sales Reports", "can_view"),
    "reports.print_invoice": ("POS Billing", "can_view"),
    "reports.invoice_pdf": ("POS Billing", "can_view"),
    "reports.purchases": ("Purchase Reports", "can_view"),
    "reports.stock": ("Stock Reports", "can_view"),
    "reports.gst": ("GST Reports", "can_view"),
    "reports.customer": ("Customer Reports", "can_view"),
    "reports.supplier": ("Supplier Reports", "can_view"),
    "reports.employee": ("Employee Reports", "can_view"),
    "reports.pnl": ("Profit & Loss", "can_view"),
    "settings.index": ("Company Profile", "can_view"),
    "branches.index": ("Company Profile", "can_view"),
    "branches.add": ("Company Profile", "can_edit"),
    "branches.edit": ("Company Profile", "can_edit"),
    "settings.backup": ("Backup & Restore", "can_edit"),
    "settings.restore": ("Backup & Restore", "can_edit"),
    "settings.invoice": ("Invoice Settings", "can_view"),
    "settings.gst": ("GST Settings", "can_view"),
    "settings.payment": ("Payment Gateway", "can_view"),
    "settings.whatsapp": ("WhatsApp Settings", "can_view"),
    "settings.email": ("Settings", "can_view"),
    "settings.notifications": ("Settings", "can_view"),
    "settings.appearance": ("Settings", "can_view"),
    "settings.security": ("Security", "can_view"),
    "settings.system": ("System Settings", "can_view"),
    "settings.session_timeout": ("Session Timeout", "can_view"),
    "notifications.get_notifications": ("Dashboard", "can_view"),
    "notifications.mark_read": ("Dashboard", "can_view"),
    "notifications.read_all": ("Dashboard", "can_view"),
    "notifications.clear_all": ("Dashboard", "can_view"),
    "notifications.delete": ("Dashboard", "can_view"),
    "notifications.count": ("Dashboard", "can_view"),
    "notifications.settings": ("Dashboard", "can_edit"),
    "invoice_scanner.index": ("Invoice Scanner", "can_view"),
    "invoice_scanner.extract": ("Purchases", "can_add"),
    "invoice_scanner.status": ("Purchases", "can_view"),
    "invoice_scanner.download": ("Purchases", "can_view"),
    "invoice_scanner.create_custom_column": ("Purchases", "can_edit"),
    "invoice_scanner.save_custom_column_value": ("Purchases", "can_edit"),
    "invoice_scanner.save_manual_row": ("Purchases", "can_edit"),
}

GENERIC_MODULE_PERMISSIONS = {
    "products_brands": "Brands",
    "products_units": "Units",
    "products_adjustment": "Stock Adjustment",
    "purchases_returns": "Purchase Returns",
    "customers_ledger": "Customers",
    "billing_quotations": "Quotations",
    "dashboard_backup": "Backup & Restore",
    "settings_invoice": "Invoice Settings",
    "settings_gst": "GST Settings",
    "settings_payment": "Payment Gateway",
    "settings_whatsapp": "WhatsApp Settings",
    "settings_email": "Settings",
    "settings_notifications": "Settings",
    "settings_appearance": "Settings",
    "settings_system": "System Settings",
    "settings_session": "Session Timeout",
    "reports_gst": "GST Reports",
    "reports_customer": "Customer Reports",
    "reports_supplier": "Supplier Reports",
    "reports_employee": "Employee Reports",
    "reports_pnl": "Profit & Loss",
}


def route_permission(endpoint, method=None, view_args=None):
    """Return the named permission required by a routed endpoint."""
    if endpoint == "settings.index" and method == "POST":
        return "Company Profile", "can_edit"
    if endpoint == "settings.security" and method == "POST":
        return "Security", "can_edit"
    if endpoint in ("reports.api_report", "reports.api_export"):
        from models.report_model import SECTION_META
        section = (view_args or {}).get("section")
        meta = SECTION_META.get(section)
        return (meta["module"], "can_view") if meta else None
    if endpoint in ROUTE_PERMISSIONS:
        return ROUTE_PERMISSIONS[endpoint]
    if endpoint in ("generic.add_generic", "generic.edit_generic", "generic.delete_generic", "generic.update_generic_settings"):
        module_id = (view_args or {}).get("module_id")
        module = GENERIC_MODULE_PERMISSIONS.get(module_id)
        if module is None:
            return None
        action = {
            "generic.add_generic": "can_add",
            "generic.edit_generic": "can_edit",
            "generic.delete_generic": "can_delete",
            "generic.update_generic_settings": "can_edit",
        }[endpoint]
        return module, action
    if endpoint == "generic.approve_adjustment":
        return "Stock Adjustment", "can_approve"
    return None


def enforce_route_permission():
    endpoint = request.endpoint
    if endpoint == "static" or request.path == "/favicon.ico":
        return None
    if endpoint == "uploaded_file" and request.method == "GET":
        # Allow public branding assets (company logo/favicon) on the login page
        # without redirecting unauthenticated requests back to /auth/login.
        filename = (request.view_args or {}).get("filename", "")
        if filename.startswith(("logo_", "favicon_")) and ".." not in filename and "/" not in filename and "\\" not in filename:
            return None
    if endpoint in ("dev.login", "dev.logout", "dev.console"):
        return None
    if current_user.is_authenticated and getattr(current_user, "is_developer", False):
        # Strictly isolate developer diagnostics sessions to /dev/* routes.
        if endpoint == "auth.logout":
            return redirect(url_for("dev.logout"))
        if request.method == "GET" and not request.path.startswith("/reports/api/"):
            return redirect(url_for("dev.console"))
        abort(403)
    if endpoint in ("auth.login", "auth.forgot_password", "auth.reset_password"):
        return None
    if current_user.is_authenticated and getattr(current_user, "is_super_admin", False):
        allowed_sa_endpoints = {
            "index", "uploaded_file", "auth.logout", "auth.logout_auto", "auth.keep_alive",
            "profile.index", "profile.update_info", "profile.update_password",
            "profile.upload_picture", "dashboard.roles", "dashboard.update_roles",
        }
        if endpoint == "index":
            return redirect(url_for("superadmin.admins"))
        if endpoint and (endpoint.startswith("superadmin.") or endpoint in allowed_sa_endpoints):
            return None
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.path.startswith("/reports/api/") or request.path.startswith("/notifications/"):
            from flask import jsonify
            return jsonify({"success": False, "message": "Super Admin only accesses Admin Management, Audit Oversight, and Admin Permissions."}), 403
        abort(403)
    if endpoint and endpoint.startswith("superadmin."):
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login", next=request.url))
        if not getattr(current_user, "is_super_admin", False):
            abort(403)
        return None
    if endpoint in (
        "index", "auth.logout", "auth.logout_auto", "auth.keep_alive",
        "profile.index", "profile.update_info", "profile.update_password",
        "profile.upload_picture", "reports.hub",
    ):
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login", next=request.url))
        return None
    policy = route_permission(endpoint, request.method, request.view_args)
    if policy is None:
        if not current_user.is_authenticated:
            if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.path.startswith(("/notifications/", "/reports/api/")):
                from flask import jsonify
                return jsonify({"success": False, "message": "Authentication required."}), 401
            return redirect(url_for("auth.login", next=request.url))
        abort(403)
    if not current_user.is_authenticated:
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.path.startswith(("/notifications/", "/reports/api/")):
            from flask import jsonify
            return jsonify({"success": False, "message": "Authentication required."}), 401
        return redirect(url_for("auth.login", next=request.url))
    module, action = policy
    if not current_user.has_permission(module, action):
        if endpoint == "dashboard.index" and request.method == "GET":
            from routes.auth import _landing_page
            return redirect(_landing_page())
        current_app.logger.warning(
            "Permission denied for user %s on %s (%s)",
            current_user.get_id(),
            endpoint,
            module,
        )
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest" or endpoint in ("purchases.save_purchase", "billing.save_bill", "products.delete"):
            from flask import jsonify
            return jsonify({"success": False, "message": f"Permission denied ({module}: {action})."}), 403
        abort(403)
    return None
