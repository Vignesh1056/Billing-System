import os
import threading
import webbrowser
from flask import Flask, redirect, url_for, request, send_from_directory, render_template
from flask_login import LoginManager
from datetime import timedelta
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

csrf = CSRFProtect()
limiter = Limiter(key_func=get_remote_address, default_limits=["1000 per day", "200 per hour"])

# Imports moved inside create_app to prevent circular imports

from config import settings
from routes.profile import profile_bp
from routes.generic import generic_bp
from utils.logger import LogManager
from database import Database
from models.company_model import CompanyModel
from utils.rbac import enforce_route_permission

logger = LogManager.get_logger("flask_app")

def create_app():
    app = Flask(__name__)
    
    # Configure Flask Security
    app.config['SECRET_KEY'] = settings.SECRET_KEY
    app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(minutes=30)
    app.config['SESSION_COOKIE_SECURE'] = os.environ.get('FLASK_ENV') == 'production'  # Only True in prod with HTTPS
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    app.config['WTF_CSRF_TIME_LIMIT'] = None  # Disable CSRF token expiry (tokens last for the session)
    
    app.config['UPLOAD_FOLDER'] = os.path.join(app.root_path, 'uploads')
    app.config['MAX_CONTENT_LENGTH'] = 20 * 1024 * 1024  # 20 MB to support invoice PDFs/images
    
    # Initialize extensions
    csrf.init_app(app)
    limiter.init_app(app)
    
    # Ensure upload directory exists
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    
    # Initialize Database Connection Pool
    Database.initialize()
    
    # Setup Flask-Login
    login_manager = LoginManager()
    login_manager.login_view = 'auth.login'
    login_manager.login_message_category = 'warning'
    login_manager.init_app(app)
    app.before_request(enforce_route_permission)
    
    from models.user_model import UserModel
    
    @login_manager.user_loader
    def load_user(user_id):
        # We need a small wrapper class to integrate our existing dict-based 
        # MySQL models with Flask-Login's expected UserMixin interface.
        from routes.auth import User, EmployeeUser, DeveloperUser
        
        if str(user_id).startswith('DEV_'):
            dev_username = str(user_id)[4:]
            if settings.DEV_LOGIN_ENABLED and settings.DEV_USERNAME and dev_username == settings.DEV_USERNAME:
                return DeveloperUser(dev_username)
            return None
        if str(user_id).startswith('EMP_'):
            from models.employee_model import EmployeeModel
            real_id = user_id.replace('EMP_', '')
            emp_data = EmployeeModel.get_employee_by_id_unscoped(real_id)
            if emp_data:
                return EmployeeUser(emp_data)
        else:
            user_data = UserModel.get_user_by_id(user_id)
            if user_data:
                return User(user_data)
        return None

    # Import Blueprints here to avoid circular imports
    from routes.auth import auth_bp
    from routes.dashboard import dashboard_bp
    from routes.billing import billing_bp
    from routes.products import products_bp
    from routes.customers import customers_bp
    from routes.suppliers import suppliers_bp
    from routes.reports import reports_bp
    from routes.settings import settings_bp
    from routes.profile import profile_bp
    from routes.notifications import notifications_bp
    from routes.purchases import purchases_bp
    from routes.categories import categories_bp
    from routes.employees import employee_bp
    from routes.delivery import delivery_bp
    from routes.superadmin import superadmin_bp
    from routes.dev import dev_bp
    from routes.branches import branches_bp
    from Invoice_scanner.controller import invoice_scanner_bp
    
    # Register Blueprints
    app.register_blueprint(auth_bp, url_prefix='/auth')
    app.register_blueprint(dashboard_bp, url_prefix='/dashboard')
    app.register_blueprint(billing_bp, url_prefix='/billing')
    app.register_blueprint(products_bp, url_prefix='/products')
    app.register_blueprint(customers_bp, url_prefix='/customers')
    app.register_blueprint(suppliers_bp, url_prefix='/suppliers')
    app.register_blueprint(reports_bp, url_prefix='/reports')
    app.register_blueprint(settings_bp, url_prefix='/settings')
    app.register_blueprint(profile_bp, url_prefix='/profile')
    app.register_blueprint(generic_bp)
    app.register_blueprint(notifications_bp, url_prefix='/notifications')
    app.register_blueprint(purchases_bp, url_prefix='/purchases')
    app.register_blueprint(categories_bp, url_prefix='/categories')
    app.register_blueprint(employee_bp, url_prefix='/employees')
    app.register_blueprint(delivery_bp, url_prefix='/delivery')
    app.register_blueprint(superadmin_bp, url_prefix='/superadmin')
    app.register_blueprint(dev_bp, url_prefix='/dev')
    app.register_blueprint(branches_bp, url_prefix='/branches')
    app.register_blueprint(invoice_scanner_bp, url_prefix='/invoice-scanner')
    
    @app.route('/')
    def index():
        from flask_login import current_user
        if not current_user.is_authenticated:
            return redirect(url_for('auth.login'))
        from routes.auth import _landing_page
        return redirect(_landing_page())
        
    @app.route('/uploads/<filename>')
    def uploaded_file(filename):
        return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

    @app.context_processor
    def inject_company_settings():
        return dict(company=CompanyModel.get_settings())
        
    @app.context_processor
    def inject_sidebar_menus():
        menus = [
            {
                "name": "Super Admin", "icon": "fas fa-user-shield", "module": "Super Admin", "submenus": [
                    {"name": "Companies", "route": "superadmin.companies", "module": "Admin Management"},
                    {"name": "Admin Management", "route": "superadmin.admins", "module": "Admin Management"},
                    {"name": "Audit Oversight", "route": "superadmin.audit", "module": "System Oversight"},
                    {"name": "Admin Permissions", "route": "dashboard.roles", "module": "Roles & Permissions"}
                ]
            },
            {"name": "Dashboard", "icon": "fas fa-chart-pie", "route": "dashboard.index", "module": "Dashboard", "submenus": []},
            {"name": "POS Billing", "icon": "fas fa-cash-register", "route": "billing.index", "module": "POS Billing", "submenus": []},
            {
                "name": "Inventory & Catalog", "icon": "fas fa-box-open", "module": "Inventory & Catalog", "submenus": [
                    {"name": "Products", "route": "products.index", "module": "Products"},
                    {"name": "Categories", "route": "categories.index", "module": "Categories"},
                    {"name": "Brands", "route": "products.brands", "module": "Brands"},
                    {"name": "Units", "route": "products.units", "module": "Units"},
                    {"name": "Suppliers", "route": "suppliers.index", "module": "Suppliers"},
                    {"name": "Purchases", "route": "purchases.index", "module": "Purchases"},
                    {"name": "Purchase Returns", "route": "purchases.returns", "module": "Purchase Returns"},
                    {"name": "Stock Adjustment", "route": "products.adjustment", "module": "Stock Adjustment"}
                ]
            },
            {
                "name": "Sales & CRM", "icon": "fas fa-chart-line", "module": "Sales & CRM", "submenus": [
                    {"name": "Customers", "route": "customers.index", "module": "Customers"},
                    {"name": "Sales History", "route": "reports.index", "module": "Sales History"},
                    {"name": "Sales Returns", "route": "billing.returns", "module": "Sales Returns"},
                    {"name": "Quotations", "route": "billing.quotations", "module": "Quotations"},
                    {"name": "Credit Sales", "route": "reports.credit_sales", "module": "Credit Sales"}
                ]
            },
            {
                "name": "Delivery & Logistics", "icon": "fas fa-truck", "module": "Delivery & Logistics", "submenus": [
                    {"name": "Delivery Management", "route": "delivery.management", "module": "Delivery & Logistics"},
                    {"name": "Delivery Tracking", "route": "delivery.tracking", "module": "Delivery & Logistics"}
                ]
            },
            {
                "name": "Human Resources", "icon": "fas fa-users", "module": "Human Resources", "submenus": [
                    {"name": "Employee Details", "route": "employees.index", "module": "Employee Details"},
                    {"name": "Attendance", "route": "employees.attendance", "module": "Attendance"},
                    {"name": "Leave Management", "route": "employees.leaves", "module": "Leave Management"},
                    {"name": "Payroll", "route": "employees.payroll", "module": "Payroll"},
                    {"name": "Salary", "route": "employees.salary", "module": "Salary"},
                    {"name": "Login History", "route": "employees.logins", "module": "Login History"},
                    {"name": "Activity Logs", "route": "employees.activity", "module": "Activity Logs"}
                ]
            },
            {
                "name": "Reports",
                "icon": "fas fa-file-invoice",
                "route": "reports.hub",
                "module": "Reports",
                "active_endpoints": [
                    "reports.hub", "reports.dashboard", "reports.sales", "reports.purchases",
                    "reports.stock", "reports.gst", "reports.pnl", "reports.customer",
                    "reports.supplier", "reports.employee", "reports.delivery"
                ],
                "access_modules": [
                    "Dashboard Reports", "Sales Reports", "Purchase Reports", "Stock Reports",
                    "GST Reports", "Profit & Loss", "Customer Reports", "Supplier Reports",
                    "Employee Reports", "Delivery & Logistics"
                ],
                "submenus": []
            },
            {
                "name": "Invoice Scanner", "icon": "fas fa-file-invoice", "route": "invoice_scanner.index", "module": "Invoice Scanner", "submenus": []
            },
            {
                "name": "Security", "icon": "fas fa-shield-alt", "route": "settings.security", "module": "Security", "submenus": []
            },
            {
                "name": "Settings", "icon": "fas fa-cog", "module": "Settings", "submenus": [
                    {"name": "Company Profile", "route": "settings.index", "module": "Company Profile"},
                    {"name": "Branches / Locations", "route": "branches.index", "module": "Company Profile"},
                    {"name": "Invoice Settings", "route": "settings.invoice", "module": "Invoice Settings"},
                    {"name": "GST Settings", "route": "settings.gst", "module": "GST Settings"},
                    {"name": "Payment Gateway", "route": "settings.payment", "module": "Payment Gateway"},
                    {"name": "WhatsApp Settings", "route": "settings.whatsapp", "module": "WhatsApp Settings"},
                    {"name": "Backup & Restore", "route": "dashboard.backup", "module": "Backup & Restore"},
                    {"name": "System Settings", "route": "settings.system", "module": "System Settings"},
                    {"name": "Session Timeout", "route": "settings.session_timeout", "module": "Session Timeout"}
                ]
            }
        ]
        return dict(sidebar_menus=menus)
        
    @app.after_request
    def add_security_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['X-XSS-Protection'] = '1; mode=block'
        response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
        # Only apply no-store to JSON/API responses — applying it to HTML pages
        # causes CSRF token mismatches because the browser can't cache the session-bound page
        if response.content_type and 'application/json' in response.content_type:
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        else:
            response.headers['Cache-Control'] = 'no-cache, must-revalidate'
        return response

    @app.errorhandler(404)
    def not_found_error(error):
        return render_template('404.html'), 404

    @app.errorhandler(403)
    def forbidden_error(error):
        return render_template('403.html'), 403
        
    @app.errorhandler(500)
    def internal_error(e):
        logger.error(f"Internal Server Error: {e}")
        try:
            from models.notification_model import NotificationModel
            NotificationModel.create_for_admins(
                title="System Error",
                message=f"An internal error occurred: {str(e)}",
                type="danger",
                icon="fas fa-exclamation-circle"
            )
        except:
            pass
        return render_template('500.html'), 500

    @app.errorhandler(429)
    def ratelimit_error(e):
        return "429 Too Many Requests. Please slow down.", 429
        
    return app

def open_browser():
    webbrowser.open_new("http://127.0.0.1:5000")

if __name__ == '__main__':
    app = create_app()
    threading.Timer(1.5, open_browser).start()
    app.run(host='127.0.0.1', port=5000, debug=os.environ.get('FLASK_DEBUG') == '1')
