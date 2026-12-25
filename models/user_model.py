import bcrypt
from database import Database
from models.log_model import AuditLogModel
from models.notification_model import NotificationModel
from utils.logger import LogManager
from datetime import datetime, timedelta

logger = LogManager.get_logger("user_model")

class UserModel:
    """Manages system users, authentication, permissions, and security questions."""

    SUPER_ADMIN_LEVEL = 90
    ADMIN_LEVEL = 50
    _has_role_level_cache = None

    @classmethod
    def _has_role_level(cls):
        if cls._has_role_level_cache is None:
            try:
                rows = Database.fetch_all("SHOW COLUMNS FROM `roles` LIKE 'role_level'")
                cls._has_role_level_cache = bool(rows)
            except Exception:
                cls._has_role_level_cache = False
        return cls._has_role_level_cache

    @classmethod
    def get_role_level(cls, role_id):
        if cls._has_role_level():
            row = Database.fetch_one(
                "SELECT role_name, role_level FROM roles WHERE id = %s", (role_id,)
            )
            if row and row.get("role_level") is not None:
                return int(row["role_level"])
        else:
            row = Database.fetch_one("SELECT role_name FROM roles WHERE id = %s", (role_id,))
        name = ((row or {}).get("role_name") or "").strip().lower()
        if name == "super admin":
            return cls.SUPER_ADMIN_LEVEL
        if name == "admin":
            return cls.ADMIN_LEVEL
        if name == "manager":
            return 30
        return 10

    @classmethod
    def is_super_admin_role(cls, role_id):
        return cls.get_role_level(role_id) >= cls.SUPER_ADMIN_LEVEL

    @classmethod
    def is_protected_role(cls, role_id):
        role = Database.fetch_one(
            "SELECT is_protected FROM roles WHERE id = %s", (role_id,)
        )
        return bool(role and role.get("is_protected"))

    @classmethod
    def active_super_admin_count(cls):
        if cls._has_role_level():
            res = Database.fetch_one("""
                SELECT COUNT(*) AS total FROM users u
                JOIN roles r ON r.id = u.role_id
                WHERE r.role_level >= %s AND u.status = 'Active'
            """, (cls.SUPER_ADMIN_LEVEL,))
        else:
            res = Database.fetch_one("""
                SELECT COUNT(*) AS total FROM users u
                JOIN roles r ON r.id = u.role_id
                WHERE LOWER(r.role_name) = 'super admin' AND u.status = 'Active'
            """)
        return int((res or {}).get("total", 0))

    @classmethod
    def ensure_super_admin_not_last(cls, role_id, remains_active=True):
        if cls.is_super_admin_role(role_id) and not remains_active and cls.active_super_admin_count() <= 1:
            raise ValueError("The last active Super Admin cannot be removed or demoted.")

    @classmethod
    def active_admin_count(cls):
        user_count = Database.fetch_one("""
            SELECT COUNT(*) AS total FROM users u
            JOIN roles r ON r.id = u.role_id
            WHERE r.is_protected = 1 AND u.status = 'Active'
        """)
        employee_count = Database.fetch_one("""
            SELECT COUNT(*) AS total FROM employees e
            JOIN roles r ON r.id = CAST(e.role AS UNSIGNED)
            WHERE r.is_protected = 1 AND e.status = 'Active' AND e.login_enabled = 'Yes'
        """)
        return int((user_count or {}).get("total", 0)) + int((employee_count or {}).get("total", 0))

    @classmethod
    def ensure_admin_not_last(cls, role_id, remains_active=True):
        if cls.is_protected_role(role_id) and not remains_active and cls.active_admin_count() <= 1:
            raise ValueError("The last active Admin cannot be removed or demoted.")

    @classmethod
    def get_permissions(cls, role_id):
        """Fetches the RBAC permissions map for a given role_id."""
        query = """
            SELECT module, can_view, can_add, can_edit, can_delete,
                   can_void, can_approve, can_view_all, can_view_cost
            FROM permissions WHERE role_id = %s
        """
        perms = Database.fetch_all(query, (role_id,))
        # Map them by module name for quick lookup
        perm_map = {}
        for p in perms:
            perm_map[p['module']] = {
                'can_view': bool(p['can_view']),
                'can_add': bool(p['can_add']),
                'can_create': bool(p['can_add']),
                'can_edit': bool(p['can_edit']),
                'can_delete': bool(p['can_delete']),
                'can_void': bool(p.get('can_void')),
                'can_approve': bool(p.get('can_approve')),
                'can_view_all': bool(p.get('can_view_all')),
                'can_view_cost': bool(p.get('can_view_cost')),
            }
        return perm_map

    @staticmethod
    def hash_password(password):
        """Hashes a password using bcrypt."""
        salt = bcrypt.gensalt(rounds=12)
        hashed = bcrypt.hashpw(password.encode('utf-8'), salt)
        return hashed.decode('utf-8')

    @classmethod
    def verify_password(cls, password, hashed_pw):
        """Verifies if the password matches the bcrypt hash."""
        try:
            return bcrypt.checkpw(password.encode('utf-8'), hashed_pw.encode('utf-8'))
        except Exception as e:
            logger.error(f"Password verification error: {e}")
            return False

    @classmethod
    def authenticate(cls, username, password):
        """Authenticates a user with brute-force protection and logs activity."""
        query = """
            SELECT u.*, r.role_name 
            FROM users u
            JOIN roles r ON u.role_id = r.id
            WHERE u.username = %s AND u.status = 'Active'
        """
        user = Database.fetch_one(query, (username,))
        
        if not user:
            return {"status": "error", "message": "Invalid username or password.", "user": None}
            
        # Check if account is locked
        if user.get('lock_expiry') and user['lock_expiry'] > datetime.now():
            AuditLogModel.log_action(user['id'], username, "Failed login - Account locked")
            return {"status": "locked", "message": "Too many failed attempts. Try again after 15 minutes.", "user": None}

        if cls.verify_password(password, user['password_hash']):
            # Successful login: Reset counters and update last_login
            update_query = "UPDATE users SET failed_attempts = 0, lock_expiry = NULL, last_login = %s WHERE id = %s"
            Database.execute_query(update_query, (datetime.now(), user['id']))
            AuditLogModel.log_action(user['id'], username, "Logged in successfully")
            return {"status": "success", "message": "Login successful", "user": user}
        else:
            # Failed login: Increment attempts
            attempts = user.get('failed_attempts', 0) + 1
            lock_time = datetime.now() + timedelta(minutes=15) if attempts >= 5 else None
            
            fail_query = "UPDATE users SET failed_attempts = %s, last_attempt_time = %s, lock_expiry = %s WHERE id = %s"
            Database.execute_query(fail_query, (attempts, datetime.now(), lock_time, user['id']))
            
            AuditLogModel.log_action(user['id'], username, f"Failed login attempt ({attempts}/5)")
            
            if attempts >= 5:
                NotificationModel.create_for_admins(
                    title="Account Locked",
                    message=f"User {username} has been locked out after 5 failed login attempts.",
                    type="danger",
                    icon="fas fa-user-lock",
                    action_url="/dashboard/security"
                )
                return {"status": "locked", "message": "Too many failed attempts. Try again after 15 minutes.", "user": None}
            return {"status": "error", "message": "Invalid username or password.", "user": None}

    @classmethod
    def create_user(cls, username, password, role_id, email, phone, question, answer, company_id=None, branch_id=None):
        """Creates a new user with a hashed password (optionally scoped to company/branch)."""
        from utils.tenant import table_has_column
        hashed_pw = cls.hash_password(password)
        cols = ["username", "password_hash", "role_id", "email", "phone", "security_question", "security_answer"]
        vals = [username, hashed_pw, role_id, email, phone, question, answer]
        if company_id is not None and table_has_column("users", "company_id"):
            cols.append("company_id")
            vals.append(int(company_id))
        if branch_id is not None and table_has_column("users", "branch_id"):
            cols.append("branch_id")
            vals.append(int(branch_id))
        query = f"INSERT INTO users ({', '.join(f'`{c}`' for c in cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
        try:
            user_id = Database.execute_query(query, tuple(vals))
            return user_id
        except Exception as e:
            logger.error(f"Error creating user: {e}")
            return None

    @classmethod
    def reset_password(cls, username, question, answer, new_password):
        """Resets the password if the security question matches."""
        # Find user first
        query = "SELECT id, security_question, security_answer FROM users WHERE username = %s"
        user = Database.fetch_one(query, (username,))
        if not user:
            return False, "Username not found."

        # Case-insensitive answer comparison
        if user['security_question'] == question and user['security_answer'].strip().lower() == answer.strip().lower():
            hashed_pw = cls.hash_password(new_password)
            update_query = "UPDATE users SET password_hash = %s WHERE id = %s"
            Database.execute_query(update_query, (hashed_pw, user['id']))
            AuditLogModel.log_action(user['id'], username, "Password reset via security question")
            return True, "Password reset successful."
        return False, "Security question or answer does not match."

    @staticmethod
    def get_all_users():
        """Fetches all users with roles details."""
        query = """
            SELECT u.*, r.role_name
            FROM users u
            JOIN roles r ON u.role_id = r.id
            ORDER BY u.id ASC
        """
        return Database.fetch_all(query)

    @staticmethod
    def get_roles():
        """Fetches all user roles."""
        query = "SELECT * FROM roles"
        return Database.fetch_all(query)

    @staticmethod
    def get_permissions_by_role(role_id):
        """Fetches all module permissions for a specific role."""
        query = """
            SELECT id, role_id, module, can_view, can_add,
                   can_add AS can_create, can_edit, can_delete,
                   can_void, can_approve, can_view_all, can_view_cost
            FROM permissions
            WHERE role_id = %s
        """
        return Database.fetch_all(query, (role_id,))

    @staticmethod
    def update_role_permissions(role_id, permissions_dict, actor_is_super_admin=False):
        """
        Updates permissions for a role.
        - Super Admin role itself is strictly immutable.
        - Admin role (is_protected=1, role_level < 90) may ONLY be edited by Super Admin.
        - Lower roles may only be granted elevated flags (delete/void/approve/view_all/view_cost)
          by Super Admin (or retain already-granted flags).
        """
        role = Database.fetch_one(
            "SELECT role_name, is_protected FROM roles WHERE id = %s", (role_id,)
        )
        if not role:
            raise ValueError("Role does not exist.")

        target_level = UserModel.get_role_level(role_id)
        if target_level >= UserModel.SUPER_ADMIN_LEVEL:
            raise ValueError("Super Admin role permissions are permanently protected.")

        is_admin_role = (
            ((role.get("role_name") or "").strip().lower() == "admin")
            or (UserModel.ADMIN_LEVEL <= target_level < UserModel.SUPER_ADMIN_LEVEL)
        )
        if actor_is_super_admin and not is_admin_role:
            raise ValueError("Super Admin can only edit Admin role permissions.")

        if role.get('is_protected') and not actor_is_super_admin:
            raise ValueError("Only a Super Admin can modify Admin role permissions.")

        if not actor_is_super_admin:
            current_permissions = UserModel.get_permissions(role_id)
            guarded_flags = ("can_void", "can_approve", "can_view_all", "can_view_cost")
            for module, permissions in permissions_dict.items():
                if permissions.get("can_delete"):
                    raise ValueError("Only a Super Admin may grant delete permission.")
                current_module = current_permissions.get(module, {})
                for flag in guarded_flags:
                    if permissions.get(flag) and not current_module.get(flag):
                        raise ValueError(
                            "This role cannot be granted the {} permission for {}.".format(
                                flag, module
                            )
                        )
        conn = Database.get_connection()
        cursor = conn.cursor()
        try:
            conn.start_transaction()
            cursor.execute("DELETE FROM permissions WHERE role_id = %s", (role_id,))
            for module, perms in permissions_dict.items():
                cursor.execute("""
                    INSERT INTO permissions
                        (role_id, module, can_view, can_add, can_edit, can_delete,
                         can_void, can_approve, can_view_all, can_view_cost)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (
                    role_id, module,
                    bool(perms.get('can_view')),
                    bool(perms.get('can_create', perms.get('can_add'))),
                    bool(perms.get('can_edit')),
                    bool(perms.get('can_delete')),
                    bool(perms.get('can_void')),
                    bool(perms.get('can_approve')),
                    bool(perms.get('can_view_all')),
                    bool(perms.get('can_view_cost')),
                ))
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_admin_role():
        """Returns the Admin role row."""
        return Database.fetch_one("SELECT * FROM roles WHERE LOWER(role_name) = 'admin' LIMIT 1")

    @staticmethod
    def get_admin_accounts():
        """Lists all Admin-level accounts (strictly below Super Admin)."""
        from utils.tenant import table_has_column
        from models.tenant_model import TenantModel
        has_company = table_has_column("users", "company_id") and TenantModel._has_table("companies")
        company_select = "u.company_id, c.company_name, " if has_company else "NULL AS company_id, NULL AS company_name, "
        company_join = "LEFT JOIN companies c ON c.id = u.company_id" if has_company else ""
        if UserModel._has_role_level():
            return Database.fetch_all(f"""
                SELECT u.id, u.username, u.name, u.email, u.phone, u.status,
                       u.failed_attempts, u.lock_expiry, u.last_login, u.created_at,
                       {company_select}
                       r.id AS role_id, r.role_name, r.role_level
                FROM users u
                JOIN roles r ON u.role_id = r.id
                {company_join}
                WHERE r.role_level >= %s AND r.role_level < %s
                ORDER BY u.id ASC
            """, (UserModel.ADMIN_LEVEL, UserModel.SUPER_ADMIN_LEVEL))
        return Database.fetch_all(f"""
            SELECT u.id, u.username, u.name, u.email, u.phone, u.status,
                   u.failed_attempts, u.lock_expiry, u.last_login, u.created_at,
                   {company_select}
                   r.id AS role_id, r.role_name
            FROM users u
            JOIN roles r ON u.role_id = r.id
            {company_join}
            WHERE LOWER(r.role_name) = 'admin'
            ORDER BY u.id ASC
        """)

    @classmethod
    def update_admin_account(cls, user_id, name, email, phone, status):
        user = cls.get_user_by_id(user_id)
        if not user:
            raise ValueError("Admin account not found.")
        if cls.is_super_admin_role(user.get("role_id")):
            raise ValueError("Super Admin accounts cannot be edited from Admin management.")
        if status not in ("Active", "Inactive", "Suspended"):
            raise ValueError("Invalid account status.")
        if user.get("status") == "Active" and status != "Active":
            cls.ensure_admin_not_last(user.get("role_id"), remains_active=False)
        Database.execute_query(
            "UPDATE users SET name = %s, email = %s, phone = %s, status = %s WHERE id = %s",
            (name, email, phone, status, user_id),
        )
        return True

    @classmethod
    def reset_user_password_admin(cls, user_id, new_password):
        user = cls.get_user_by_id(user_id)
        if not user:
            raise ValueError("Account not found.")
        if cls.is_super_admin_role(user.get("role_id")):
            raise ValueError("Super Admin passwords cannot be reset from Admin management.")
        if not new_password or len(new_password) < 8:
            raise ValueError("Password must be at least 8 characters long.")
        pw_hash = cls.hash_password(new_password)
        Database.execute_query(
            "UPDATE users SET password_hash = %s, failed_attempts = 0, lock_expiry = NULL WHERE id = %s",
            (pw_hash, user_id),
        )
        return True

    @staticmethod
    def update_user_status(user_id, status):
        """Updates user status (Active/Inactive)."""
        user = Database.fetch_one("SELECT role_id, status FROM users WHERE id = %s", (user_id,))
        if user and user.get("status") == "Active" and status != "Active":
            UserModel.ensure_super_admin_not_last(user.get("role_id"), remains_active=False)
            UserModel.ensure_admin_not_last(user.get("role_id"), remains_active=False)
        query = "UPDATE users SET status = %s WHERE id = %s"
        return Database.execute_query(query, (status, user_id)) >= 0

    @staticmethod
    def delete_user(user_id):
        """Deactivates a user without removing referenced records."""
        user = Database.fetch_one("SELECT role_id, status FROM users WHERE id = %s", (user_id,))
        if user and user.get("status") == "Active":
            UserModel.ensure_super_admin_not_last(user.get("role_id"), remains_active=False)
            UserModel.ensure_admin_not_last(user.get("role_id"), remains_active=False)
        return Database.execute_query(
            "UPDATE users SET status = 'Inactive' WHERE id = %s", (user_id,)
        ) >= 0

    @classmethod
    def change_password(cls, user_id, current_password, new_password):
        """Changes user's password if the current password is correct."""
        query = "SELECT id, username, password_hash FROM users WHERE id = %s"
        user = Database.fetch_one(query, (user_id,))
        if user and cls.verify_password(current_password, user['password_hash']):
            hashed_pw = cls.hash_password(new_password)
            update_query = "UPDATE users SET password_hash = %s WHERE id = %s"
            Database.execute_query(update_query, (hashed_pw, user_id))
            AuditLogModel.log_action(user_id, user['username'], "Changed their password")
            return True
        return False

    @staticmethod
    def get_user_by_username(username):
        """Fetches a user by username."""
        query = "SELECT * FROM users WHERE username = %s"
        return Database.fetch_one(query, (username,))

    @staticmethod
    def get_user_by_id(user_id):
        """Fetches a user by ID."""
        query = "SELECT * FROM users WHERE id = %s"
        return Database.fetch_one(query, (user_id,))

    @staticmethod
    def get_role_name(role_id):
        """Fetches a role name by role ID."""
        query = "SELECT role_name FROM roles WHERE id = %s"
        res = Database.fetch_one(query, (role_id,))
        return res['role_name'] if res else 'Unknown'

    @classmethod
    def get_next_employee_id(cls, prefix):
        """Generates the next sequential employee ID based on the prefix."""
        # Find the max ID starting with this prefix
        query = "SELECT emp_id FROM users WHERE emp_id LIKE %s"
        results = Database.fetch_all(query, (prefix + '-%',))
        
        max_num = 0
        for row in results:
            emp_id = row['emp_id']
            if emp_id:
                try:
                    num_part = int(emp_id.split('-')[-1])
                    if num_part > max_num:
                        max_num = num_part
                except ValueError:
                    pass
                    
        return f"{prefix}-{(max_num + 1):06d}"

    @classmethod
    def create_employee(cls, emp_id, name, mobile, email, address, username, password, role_id, joining_date, department, designation, salary):
        """Creates a new employee (user)."""
        hashed_pw = cls.hash_password(password)
        query = """
            INSERT INTO users (emp_id, name, phone, email, address, username, password_hash, role_id, joining_date, department, designation, salary, security_question, security_answer)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'Default Question', 'Default Answer')
        """
        try:
            return Database.execute_query(query, (emp_id, name, mobile, email, address, username, hashed_pw, role_id, joining_date, department, designation, salary))
        except Exception as e:
            logger.error(f"Error creating employee: {e}")
            return None

    @classmethod
    def update_employee(cls, user_id, emp_id, name, mobile, email, address, username, role_id, joining_date, department, designation, salary):
        """Updates an employee profile."""
        query = """
            UPDATE users SET 
                emp_id = %s, name = %s, phone = %s, email = %s, 
                address = %s, username = %s, role_id = %s, joining_date = %s,
                department = %s, designation = %s, salary = %s
            WHERE id = %s
        """
        existing = cls.get_user_by_id(user_id)
        if existing and str(existing.get("role_id")) != str(role_id):
            cls.ensure_admin_not_last(existing.get("role_id"), remains_active=False)
        try:
            return Database.execute_query(query, (emp_id, name, mobile, email, address, username, role_id, joining_date, department, designation, salary, user_id)) >= 0
        except Exception as e:
            logger.error(f"Error updating employee: {e}")
            return False
