from utils.decorators import permission_required
from urllib.parse import urlparse
from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from flask_login import UserMixin, login_user, logout_user, login_required, current_user
from app import limiter
from models.user_model import UserModel
from models.employee_model import EmployeeModel
from models.log_model import AuditLogModel
from models.login_history_model import LoginHistoryModel
from utils.logger import LogManager

logger = LogManager.get_logger("auth_route")
auth_bp = Blueprint('auth', __name__)

def _landing_page():
    if getattr(current_user, 'is_developer', False):
        return url_for('dev.console')
    if getattr(current_user, 'is_super_admin', False):
        return url_for('superadmin.admins')
    if current_user.has_permission('Dashboard', 'can_view'):
        return url_for('dashboard.index')
    if current_user.has_permission('Delivery & Logistics', 'can_view'):
        return url_for('delivery.management')
    if current_user.has_permission('POS Billing', 'can_view'):
        return url_for('billing.index')
    if current_user.has_permission('Products', 'can_view'):
        return url_for('products.index')
    return url_for('profile.index')

class User(UserMixin):
    def __init__(self, user_data):
        self.id = str(user_data['id'])
        self.username = user_data['username']
        self.role_id = user_data['role_id']
        self.status = user_data['status']
        self.name = user_data.get('name')
        self.emp_id = user_data.get('emp_id')
        self.role = UserModel.get_role_name(self.role_id)
        self.role_name = self.role
        self.company_id = int(user_data['company_id']) if user_data.get('company_id') else 1
        self.branch_id = int(user_data['branch_id']) if user_data.get('branch_id') else None
        self.role_level = UserModel.get_role_level(self.role_id)
        self.is_super_admin = self.role_level >= UserModel.SUPER_ADMIN_LEVEL
        self.is_developer = False
        self.is_protected_admin = UserModel.is_protected_role(self.role_id)
        self.permissions = UserModel.get_permissions(self.role_id)
        
    def get_id(self):
        return self.id
        
    @property
    def is_active(self):
        return self.status == 'Active'
        
    def has_permission(self, module, action='can_view'):
        mod_perms = self.permissions.get(module)
        if mod_perms:
            return mod_perms.get(action, False)
        return False

class EmployeeUser(UserMixin):
    def __init__(self, emp_data):
        self.id = "EMP_" + str(emp_data['id'])
        self.real_id = emp_data['id']
        self.employee_id = emp_data['employee_id']
        self.username = emp_data['username']
        self.name = emp_data['full_name']
        self.status = emp_data['status']
        self.login_enabled = emp_data['login_enabled']
        
        # Load role and permissions dynamically
        self.role_id = emp_data.get('role')
        if str(self.role_id).isdigit():
            self.role_name = UserModel.get_role_name(self.role_id)
            self.permissions = UserModel.get_permissions(self.role_id)
        else:
            self.role_name = self.role_id if self.role_id else 'Employee'
            self.permissions = {}
            
        self.role = self.role_name
        self.company_id = int(emp_data['company_id']) if emp_data.get('company_id') else 1
        self.branch_id = int(emp_data['branch_id']) if emp_data.get('branch_id') else None
        self.role_level = UserModel.get_role_level(self.role_id) if str(self.role_id).isdigit() else 10
        self.is_super_admin = False
        self.is_developer = False
        self.is_protected_admin = (
            UserModel.is_protected_role(self.role_id)
            if str(self.role_id).isdigit() else False
        )
        
    def get_id(self):
        return self.id
        
    @property
    def is_active(self):
        return self.status == 'Active' and self.login_enabled == 'Yes'
        
    def has_permission(self, module, action='can_view'):
        mod_perms = self.permissions.get(module)
        if mod_perms:
            return mod_perms.get(action, False)
        return False

class DeveloperUser(UserMixin):
    """Isolated diagnostics-only developer session loaded from .env credentials."""

    def __init__(self, username):
        self.id = f"DEV_{username}"
        self.username = username
        self.name = "Developer"
        self.role = "Developer"
        self.role_name = "Developer"
        self.role_level = 100
        self.company_id = None
        self.branch_id = None
        self.status = "Active"
        self.is_developer = True
        self.is_super_admin = False
        self.is_protected_admin = False
        self.permissions = {}

    def get_id(self):
        return self.id

    @property
    def is_active(self):
        return True

    def has_permission(self, module, action='can_view'):
        return False


@auth_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit("5 per minute")
def login():
    if current_user.is_authenticated:
        return redirect(_landing_page())

    login_type = request.args.get('login_type', 'Administrator')
    if login_type not in ('Administrator', 'Employee'):
        login_type = 'Administrator'
        
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        remember = True if request.form.get('remember') else False
        login_type = request.form.get('login_type', 'Administrator')
        if login_type not in ('Administrator', 'Employee'):
            login_type = 'Administrator'
        
        if login_type == 'Employee':
            auth_result = EmployeeModel.authenticate(username, password)
            if auth_result['status'] == 'success':
                user_obj = EmployeeUser(auth_result['user'])
                
                # Secure Session Rotation
                session.clear() 
                
                login_user(user_obj, remember=remember)
                session['role'] = user_obj.role
                
                history_id = LoginHistoryModel.log_login(user_obj.real_id, user_obj.name or user_obj.username, user_obj.role)
                session['history_id'] = history_id
                
                AuditLogModel.log_action(user_obj.real_id, username, "Employee logged in successfully")
                
                flash(f"Welcome back, {user_obj.name}!", "success")
                return redirect(_landing_page())
            else:
                if auth_result['status'] == 'locked':
                    flash(auth_result['message'], "danger")
                else:
                    flash(auth_result['message'], "danger")
                return redirect(url_for('auth.login', login_type='Employee'))
        else:
            # UserModel.authenticate handles brute force, locking, and audit logs internally
            auth_result = UserModel.authenticate(username, password)
            
            if auth_result['status'] == 'success':
                user_obj = User(auth_result['user'])
                
                # Secure Session Rotation
                session.clear() # Prevent session fixation
                
                login_user(user_obj, remember=remember)
                session['role'] = user_obj.role
                logger.info(f"User {username} logged in successfully.")
                
                # Log history
                history_id = LoginHistoryModel.log_login(int(user_obj.id), user_obj.name or user_obj.username, user_obj.role)
                if history_id:
                    session['history_id'] = history_id
                

                next_page = request.args.get('next', '')
                parsed_next = urlparse(next_page)
                if next_page and not parsed_next.scheme and not parsed_next.netloc and next_page.startswith('/') and not next_page.startswith('//'):
                    return redirect(next_page)
                return redirect(_landing_page())
                
            elif auth_result['status'] == 'locked':
                flash(auth_result['message'], 'danger')
            else:
                flash(auth_result['message'], 'danger')
            
    return render_template('login.html', login_type=login_type)

@auth_bp.route('/logout')
@login_required
def logout():
    AuditLogModel.log_action(current_user.id, current_user.username, "Logged out from Web Portal")
    if 'history_id' in session:
        LoginHistoryModel.log_logout(session['history_id'], "Manual Logout")
    logout_user()
    session.clear()
    flash("You have successfully logged out.", "success")
    return redirect(url_for('auth.login'))

@auth_bp.route('/logout_auto', methods=['GET', 'POST'])
@login_required
def logout_auto():
    AuditLogModel.log_action(current_user.id, current_user.username, "Auto Logout due to inactivity")
    if 'history_id' in session:
        LoginHistoryModel.log_logout(session['history_id'], "Auto Logout")
    logout_user()
    session.clear()
    flash("Session Expired. You have been logged out due to inactivity.", "danger")
    return redirect(url_for('auth.login'))

@auth_bp.route('/keep_alive', methods=['POST'])
@login_required
def keep_alive():
    # Extends the session expiration implicitly because session is accessed/modified
    session.modified = True
    return {"status": "success"}

@auth_bp.route('/unlock/<int:user_id>', methods=['POST'])
@login_required
def unlock_user(user_id):
    if not current_user.has_permission('Security', 'can_edit'):
        return {"status": "error", "message": "Access denied"}, 403
        
    from database import Database
    query = "UPDATE users SET failed_attempts = 0, lock_expiry = NULL WHERE id = %s"
    Database.execute_query(query, (user_id,))
    
    AuditLogModel.log_action(current_user.id, current_user.username, f"Manually unlocked user ID: {user_id}")
    return {"status": "success", "message": "User unlocked"}

@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
@limiter.limit("5 per minute")
def forgot_password():
    if request.method == 'POST':
        # Simple placeholder for forgot password logic.
        # It relies on UserModel generating a token and sending email.
        # For now we'll just flash a message.
        flash("Password reset instructions have been sent to your email.", "info")
        return redirect(url_for('auth.login'))
    return render_template('forgot_password.html')

@auth_bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    # Placeholder for reset password with token logic
    return "Reset password logic here"
