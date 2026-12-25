from flask import Blueprint, render_template, flash, redirect, url_for, current_app, jsonify
from flask_login import login_required, current_user
from models.sale_model import SaleModel
from models.product_model import ProductModel
from database import Database
from utils.decorators import permission_required
from utils.logger import LogManager

logger = LogManager.get_logger("dashboard_route")
dashboard_bp = Blueprint('dashboard', __name__)

@dashboard_bp.route('/')
@login_required
def index():
    import json
    stats = SaleModel.get_dashboard_stats()
    low_stock_products = ProductModel.get_low_stock_products()

    metrics = {
        'today_sales':      float(stats.get('today_sales', 0)),
        'monthly_sales':    float(stats.get('month_sales', 0)),
        'yearly_sales':     float(stats.get('year_sales', 0)),
        'total_profit':     float(stats.get('total_profit', 0)),
        'total_customers':  int(stats.get('total_customers', 0)),
        'total_products':   int(stats.get('total_products', 0)),
        'total_invoices':   int(stats.get('total_invoices', 0)),
        'low_stock_items':  len(low_stock_products),
    }

    # Recent transactions (last 5)
    recent_rows = SaleModel.get_recent_sales(limit=5)
    recent = []
    for r in (recent_rows or []):
        recent.append({
            'inv':      r['invoice_number'],
            'customer': r.get('customer_name') or 'Walk-in',
            'amount':   float(r['grand_total']),
            'status':   r.get('payment_status', 'PAID').title(),
            'date':     r['sale_date'].strftime('%d %b, %I:%M %p') if r.get('sale_date') else ''
        })

    # Chart data — monthly revenue (last 12 months)
    monthly_rows = SaleModel.get_monthly_sales_chart_data()
    chart_labels = [r['month'] for r in monthly_rows] if monthly_rows else []
    chart_data   = [float(r['total']) for r in monthly_rows] if monthly_rows else []

    # Payment method breakdown
    pay_metrics = SaleModel.get_report_metrics()
    pay_labels = ['Cash', 'UPI', 'Card', 'Other']
    pay_data   = [
        float(pay_metrics.get('cash_sales', 0)),
        float(pay_metrics.get('upi_sales', 0)),
        float(pay_metrics.get('card_sales', 0)),
        float(pay_metrics.get('credit_sales', 0)),
    ]

    # Top selling products
    top_products = SaleModel.get_top_selling_products(limit=5) or []

    return render_template(
        'dashboard.html',
        metrics=metrics,
        recent=recent,
        chart_labels=json.dumps(chart_labels),
        chart_data=json.dumps(chart_data),
        pay_labels=json.dumps(pay_labels),
        pay_data=json.dumps(pay_data),
        top_products=top_products,
    )

@dashboard_bp.route('/security')
@login_required
@permission_required('Security', 'can_view')
def security():
    # Get Security Metrics
    metrics = {
        'total_users': Database.fetch_one("SELECT COUNT(*) as c FROM users")['c'],
        'locked_accounts': Database.fetch_one("SELECT COUNT(*) as c FROM users WHERE lock_expiry > NOW()")['c'],
        'failed_logins_today': Database.fetch_one("SELECT COUNT(*) as c FROM audit_logs WHERE action LIKE 'Failed login%%' AND DATE(created_at) = CURDATE()")['c'],
        'active_sessions': Database.fetch_one("SELECT COUNT(*) as c FROM users WHERE last_login > DATE_SUB(NOW(), INTERVAL 30 MINUTE)")['c']
    }
    
    locked_users = Database.fetch_all("SELECT id, username, failed_attempts, lock_expiry FROM users WHERE lock_expiry > NOW()")
    recent_audits = Database.fetch_all("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT 50")
    
    return render_template('security_dashboard.html', metrics=metrics, locked_users=locked_users, audits=recent_audits)

@dashboard_bp.route('/unlock_user/<int:user_id>', methods=['POST'])
@login_required
@permission_required('Security', 'can_edit')
def unlock_user(user_id):
    try:
        from models.log_model import AuditLogModel
        from models.user_model import UserModel
        
        target_user = UserModel.get_user_by_id(user_id)
        if not target_user:
            return jsonify({"success": False, "error": "User not found."}), 404
        if UserModel.is_super_admin_role(target_user.get("role_id")) and not getattr(current_user, "is_super_admin", False):
            return jsonify({"success": False, "error": "Insufficient privileges to unlock this account."}), 403
        
        # Unlock the user by clearing lock_expiry and failed attempts
        query = "UPDATE users SET lock_expiry = NULL, failed_attempts = 0 WHERE id = %s"
        Database.execute_query(query, (user_id,))
        
        username = target_user['username']
        
        # Log this administrative action
        AuditLogModel.log_action(current_user.id, current_user.username, f"Unlocked account for {username}")
        
        return jsonify({"success": True, "message": f"User {username} unlocked successfully."})
    except Exception as e:
        logger.error(f"Error unlocking user: {e}")
        return jsonify({"success": False, "error": "Failed to unlock user."}), 500

@dashboard_bp.route('/roles')
@login_required
@permission_required('Roles & Permissions', 'can_view')
def roles():
    from models.user_model import UserModel
    all_roles = UserModel.get_roles()
    actor_is_sa = bool(getattr(current_user, 'is_super_admin', False))
    if actor_is_sa:
        # Super Admin manages only the Admin role's permissions.
        all_roles = [
            r for r in all_roles
            if UserModel.ADMIN_LEVEL <= UserModel.get_role_level(r['id']) < UserModel.SUPER_ADMIN_LEVEL
        ]
    
    roles_data = []
    for r in all_roles:
        level = UserModel.get_role_level(r['id'])
        is_locked = (level >= UserModel.SUPER_ADMIN_LEVEL) or (bool(r.get('is_protected')) and not actor_is_sa)
        perms = UserModel.get_permissions_by_role(r['id'])
        roles_data.append({
            'role': r,
            'role_level': level,
            'is_locked': is_locked,
            'permissions': {p['module']: p for p in perms}
        })
        
    return render_template('roles.html', roles_data=roles_data)

@dashboard_bp.route('/roles/update', methods=['GET', 'POST'])
@login_required
@permission_required('Security', 'can_edit')
def update_roles():
    from flask import request
    from models.user_model import UserModel
    
    if request.method == 'GET':
        return redirect(url_for('dashboard.roles'))
    
    role_id = request.form.get('role_id')
    if not role_id:
        flash("Invalid Role ID", "danger")
        return redirect(url_for('dashboard.roles'))
        
    # The form will send inputs like permissions[Dashboard][can_view] = '1'
    # Wait, flask request.form is flat. It's better to structure the HTML form as:
    # name="mod_Dashboard_view", name="mod_Dashboard_create", etc.
    
    # We define the available modules to loop over
    modules = [
        'Dashboard', 'POS Billing', 'Products', 'Categories', 'Brands', 'Units',
        'Suppliers', 'Purchases', 'Purchase Returns', 'Stock Adjustment',
        'Customers', 'Sales History', 'Sales Returns', 'Quotations', 'Credit Sales',
        'Delivery & Logistics', 'Employee Details', 'Attendance', 'Leave Management',
        'Payroll', 'Salary', 'Login History', 'Activity Logs', 'Dashboard Reports',
        'Sales Reports', 'Purchase Reports', 'Inventory Reports', 'Stock Reports',
        'GST Reports', 'Profit & Loss', 'Customer Reports', 'Supplier Reports',
        'Employee Reports', 'Invoice Scanner', 'Security', 'Company Profile',
        'Invoice Settings', 'GST Settings', 'Payment Gateway', 'WhatsApp Settings',
        'Backup & Restore', 'System Settings', 'Session Timeout',
        'Roles & Permissions', 'Settings', 'Reports', 'Inventory & Catalog',
        'Sales & CRM', 'Human Resources',
    ]
    
    permissions_dict = {}
    for mod in modules:
        # e.g., name="Dashboard_view"
        can_view = 1 if request.form.get(f'{mod}_view') else 0
        can_create = 1 if request.form.get(f'{mod}_create') else 0
        can_edit = 1 if request.form.get(f'{mod}_edit') else 0
        can_delete = 1 if request.form.get(f'{mod}_delete') else 0
        can_void = 1 if request.form.get(f'{mod}_void') else 0
        can_approve = 1 if request.form.get(f'{mod}_approve') else 0
        can_view_all = 1 if request.form.get(f'{mod}_view_all') else 0
        can_view_cost = 1 if request.form.get(f'{mod}_view_cost') else 0
        
        # Only save if at least view is granted
        if any((can_view, can_create, can_edit, can_delete, can_void, can_approve,
                can_view_all, can_view_cost)):
            permissions_dict[mod] = {
                'can_view': can_view,
                'can_create': can_create,
                'can_edit': can_edit,
                'can_delete': can_delete,
                'can_void': can_void,
                'can_approve': can_approve,
                'can_view_all': can_view_all,
                'can_view_cost': can_view_cost,
            }
            
    try:
        actor_is_sa = bool(getattr(current_user, 'is_super_admin', False))
        UserModel.update_role_permissions(role_id, permissions_dict, actor_is_super_admin=actor_is_sa)
    except ValueError as e:
        current_app.logger.warning("Role permission update rejected: %s", e)
        flash(str(e), "danger")
        return redirect(url_for('dashboard.roles'))
    except Exception as e:
        current_app.logger.error("Role permission update failed: %s", e)
        flash("Permissions could not be updated.", "danger")
        return redirect(url_for('dashboard.roles'))
    
    from models.log_model import AuditLogModel
    AuditLogModel.log_action(current_user.id, current_user.username, f"Updated permissions for Role ID {role_id}")
    flash(f"Permissions updated successfully for Role ID {role_id}", "success")
    return redirect(url_for('dashboard.roles'))

@dashboard_bp.route('/users')
@login_required
@permission_required('Security', 'can_view')
def users():
    return redirect(url_for('employees.index'))

@dashboard_bp.route('/logins')
@login_required
@permission_required('Security', 'can_view')
def logins():
    return redirect(url_for('employees.logins'))

@dashboard_bp.route('/sessions')
@login_required
@permission_required('Security', 'can_view')
def sessions():
    return redirect(url_for('employees.activity'))

@dashboard_bp.route('/backup')
@login_required
@permission_required('Security', 'can_view')
def backup():
        from models.generic_model import GenericModel
        settings_data = GenericModel.get_settings('dashboard_backup')
        return render_template('generic_settings.html', module_title='Backup & Restore', module_id='dashboard_backup', fields=[{'name': 'backup_frequency', 'label': 'Backup Frequency', 'type': 'text'}, {'name': 'auto_backup', 'label': 'Auto Backup', 'type': 'text'}], settings_data=settings_data)
