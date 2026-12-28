import bcrypt
from database import Database
from utils.logger import LogManager
from datetime import datetime
from utils.tenant import scoped_where_sql, stamp_insert_tenant

logger = LogManager.get_logger("employee_model")

class EmployeeModel:
    @staticmethod
    def hash_password(password):
        return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

    @staticmethod
    def verify_password(plain_password, hashed_password):
        if not hashed_password:
            return False
        return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

    @classmethod
    def authenticate(cls, username, password):
        """Authenticates an employee."""
        query = "SELECT * FROM employees WHERE username = %s"
        employee = Database.fetch_one(query, (username,))
        
        if not employee:
            return {"status": "error", "message": "Invalid username or password.", "user": None}
            
        if employee.get('status') != 'Active' or employee.get('login_enabled') != 'Yes':
            return {"status": "error", "message": "Account is disabled or inactive.", "user": None}

        if cls.verify_password(password, employee['password']):
            # We map the employee record to look similar to users for the auth system
            # auth.py expects role_id or role_name, so we alias it.
            employee['role_name'] = employee.get('role', 'Employee')
            return {"status": "success", "message": "Login successful", "user": employee}
        else:
            return {"status": "error", "message": "Invalid username or password.", "user": None}

    @classmethod
    def get_all_employees(cls):
        tc, tp = scoped_where_sql("employees", alias="e", include_branch=True)
        query = f"""
            SELECT e.*, COALESCE(r.role_name, e.role, 'Employee') AS role_name
            FROM employees e
            LEFT JOIN roles r ON r.id = CAST(e.role AS UNSIGNED)
            WHERE 1=1{tc}
            ORDER BY e.id ASC
        """
        return Database.fetch_all(query, tuple(tp))

    @classmethod
    def get_employee_by_id_unscoped(cls, emp_id):
        """Unscoped lookup used by Flask-Login user_loader (avoids recursive current_user access)."""
        query = "SELECT * FROM employees WHERE id = %s"
        return Database.fetch_one(query, (emp_id,))

    @classmethod
    def get_employee_by_id(cls, emp_id):
        tc, tp = scoped_where_sql("employees", include_branch=True)
        query = f"SELECT * FROM employees WHERE id = %s{tc}"
        return Database.fetch_one(query, (emp_id, *tp))
        
    @classmethod
    def get_employee_by_username(cls, username):
        tc, tp = scoped_where_sql("employees")
        query = f"SELECT * FROM employees WHERE username = %s{tc}"
        return Database.fetch_one(query, (username, *tp))

    @classmethod
    def get_next_employee_id(cls, prefix):
        tc, tp = scoped_where_sql("employees")
        query = f"SELECT employee_id FROM employees WHERE employee_id LIKE %s{tc}"
        results = Database.fetch_all(query, (prefix + '-%', *tp))
        max_num = 0
        for row in results:
            emp_id_str = row['employee_id']
            if emp_id_str:
                try:
                    num_part = int(emp_id_str.split('-')[-1])
                    if num_part > max_num:
                        max_num = num_part
                except ValueError:
                    pass
        return f"{prefix}-{(max_num + 1):06d}"

    @classmethod
    def create_employee(cls, employee_id, full_name, username, password, email, phone, role, department, status, login_enabled, address=None, designation=None, salary=None, joining_date=None):
        hashed_pw = cls.hash_password(password) if password else None
        cols = [
            "employee_id", "full_name", "username", "password", "email", "phone", "role",
            "department", "status", "login_enabled", "address", "designation", "salary", "joining_date",
        ]
        vals = [
            employee_id, full_name, username, hashed_pw, email, phone, role,
            department, status, login_enabled, address, designation, salary, joining_date,
        ]
        cols, vals = stamp_insert_tenant("employees", cols, vals, include_branch=True)
        query = f"INSERT INTO employees ({', '.join(f'`{c}`' for c in cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
        try:
            return Database.execute_query(query, tuple(vals))
        except Exception as e:
            logger.error(f"Error creating employee: {e}")
            return None

    @classmethod
    def update_employee(cls, id, employee_id, full_name, username, email, phone, role, department, status, login_enabled, address=None, designation=None, salary=None, joining_date=None):
        existing = cls.get_employee_by_id(id)
        if existing and str(existing.get("role")) != str(role):
            from models.user_model import UserModel
            old_role = existing.get("role")
            if str(old_role).isdigit():
                UserModel.ensure_admin_not_last(old_role, remains_active=False)
        if existing and status != 'Active' and existing.get('status') == 'Active':
            from models.user_model import UserModel
            old_role = existing.get("role")
            if str(old_role).isdigit():
                UserModel.ensure_admin_not_last(old_role, remains_active=False)
        if existing and login_enabled != 'Yes' and existing.get('login_enabled') == 'Yes' and existing.get('status') == 'Active':
            from models.user_model import UserModel
            old_role = existing.get("role")
            if str(old_role).isdigit():
                UserModel.ensure_admin_not_last(old_role, remains_active=False)
        tc, tp = scoped_where_sql("employees", include_branch=True)
        query = f"""
            UPDATE employees SET 
                employee_id = %s, full_name = %s, username = %s, email = %s, 
                phone = %s, role = %s, department = %s, status = %s, login_enabled = %s,
                address = %s, designation = %s, salary = %s, joining_date = %s
            WHERE id = %s{tc}
        """
        try:
            return Database.execute_query(query, (employee_id, full_name, username, email, phone, role, department, status, login_enabled, address, designation, salary, joining_date, id, *tp)) >= 0
        except Exception as e:
            logger.error(f"Error updating employee: {e}")
            return False

    @classmethod
    def update_salary(cls, employee_id, salary):
        tc, tp = scoped_where_sql("employees", include_branch=True)
        query = f"UPDATE employees SET salary = %s WHERE id = %s{tc}"
        try:
            return Database.execute_query(query, (salary, employee_id, *tp)) >= 0
        except Exception as e:
            logger.error(f"Error updating salary for employee {employee_id}: {e}")
            return False

    @classmethod
    def has_hr_records(cls, employee_id):
        query = """
            SELECT
                EXISTS(SELECT 1 FROM attendance WHERE employee_id = %s) OR
                EXISTS(SELECT 1 FROM leaves WHERE employee_id = %s) OR
                EXISTS(SELECT 1 FROM payroll WHERE employee_id = %s)
                AS has_records
        """
        result = Database.fetch_one(query, (employee_id, employee_id, employee_id))
        return result is None or bool(result.get('has_records'))

    @classmethod
    def delete_employee(cls, emp_id):
        existing = cls.get_employee_by_id(emp_id)
        if existing and str(existing.get("role", "")).isdigit():
            from models.user_model import UserModel
            UserModel.ensure_admin_not_last(existing["role"], remains_active=False)
        tc, tp = scoped_where_sql("employees", include_branch=True)
        query = f"UPDATE employees SET status = 'Inactive', login_enabled = 'No' WHERE id = %s{tc}"
        try:
            return Database.execute_query(query, (emp_id, *tp)) >= 0
        except Exception as e:
            logger.error(f"Error deleting employee: {e}")
            return False
