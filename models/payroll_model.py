from database import Database
from utils.logger import LogManager
from decimal import Decimal, InvalidOperation
from utils.tenant import scoped_where_sql, stamp_insert_tenant

logger = LogManager.get_logger("payroll_model")

class PayrollModel:
    VALID_MONTHS = (
        'January', 'February', 'March', 'April', 'May', 'June',
        'July', 'August', 'September', 'October', 'November', 'December'
    )
    VALID_STATUSES = ('Pending', 'Paid')

    _table_ensured = False

    @classmethod
    def _ensure_table(cls):
        if cls._table_ensured:
            return
        try:
            Database.execute_query("""
                CREATE TABLE IF NOT EXISTS `payroll` (
                    `id` int(11) NOT NULL AUTO_INCREMENT,
                    `employee_id` int(11) NOT NULL,
                    `month` varchar(20) NOT NULL,
                    `year` int(11) NOT NULL,
                    `basic_salary` decimal(10,2) DEFAULT 0.00,
                    `allowances` decimal(10,2) DEFAULT 0.00,
                    `deductions` decimal(10,2) DEFAULT 0.00,
                    `net_salary` decimal(10,2) DEFAULT 0.00,
                    `payment_date` date DEFAULT NULL,
                    `status` varchar(20) DEFAULT 'Pending',
                    `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
                    PRIMARY KEY (`id`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            cls._table_ensured = True
        except Exception as err:
            logger.warning(f"Could not ensure payroll table: {err}")

    @staticmethod
    def get_all_payroll(filters=None):
        PayrollModel._ensure_table()
        tc, tp = scoped_where_sql("payroll", alias="p", include_branch=True)
        query = f"""
            SELECT p.*,
                   p.basic_salary AS base_salary,
                   p.allowances AS bonus,
                   p.payment_date AS processed_date,
                   e.full_name AS employee_name,
                   e.email AS employee_email,
                   e.phone AS employee_phone,
                   COALESCE(r.role_name, e.role, 'Employee') AS role_name
            FROM payroll p
            JOIN employees e ON p.employee_id = e.id
            LEFT JOIN roles r ON r.id = CAST(e.role AS UNSIGNED)
            WHERE 1=1{tc}
        """
        params = list(tp)
        if filters:
            if filters.get('month'):
                query += " AND p.month = %s"
                params.append(filters['month'])
            if filters.get('year'):
                query += " AND p.year = %s"
                params.append(filters['year'])
            if filters.get('status'):
                query += " AND p.status = %s"
                params.append(filters['status'])
            if filters.get('employee_id'):
                query += " AND p.employee_id = %s"
                params.append(filters['employee_id'])
                
        query += " ORDER BY p.year DESC, p.id DESC"
        return Database.fetch_all(query, tuple(params))

    @staticmethod
    def create_payroll_record(employee_id, month, year, base_salary, bonus=0, deductions=0, status='Pending'):
        try:
            PayrollModel._ensure_table()
            employee_id = int(employee_id)
            year = int(year)
            if month not in PayrollModel.VALID_MONTHS:
                return False, "Select a valid payroll month."
            if year < 1900 or year > 9999:
                return False, "Enter a valid payroll year."
            if status not in PayrollModel.VALID_STATUSES:
                return False, "Select a valid payroll status."

            try:
                base_salary = Decimal(str(base_salary)).quantize(Decimal('0.01'))
                bonus = Decimal(str(bonus)).quantize(Decimal('0.01'))
                deductions = Decimal(str(deductions)).quantize(Decimal('0.01'))
            except (InvalidOperation, TypeError, ValueError):
                return False, "Salary, allowances, and deductions must be valid amounts."

            amounts = (base_salary, bonus, deductions)
            if any(not amount.is_finite() or amount < 0 for amount in amounts):
                return False, "Salary, allowances, and deductions cannot be negative."
            if any(amount > Decimal('99999999.99') for amount in amounts):
                return False, "Salary, allowances, and deductions exceed the maximum supported amount."
            net_salary = base_salary + bonus - deductions
            if net_salary < 0:
                return False, "Deductions cannot exceed salary and allowances."
            if net_salary > Decimal('99999999.99'):
                return False, "Net salary exceeds the maximum supported amount."

            if not Database.fetch_one(
                "SELECT id FROM employees WHERE id = %s AND status = 'Active'",
                (employee_id,)
            ):
                return False, "Active employee not found."

            check_query = "SELECT id FROM payroll WHERE employee_id = %s AND month = %s AND year = %s"
            if Database.fetch_one(check_query, (employee_id, month, year)):
                return False, "Payroll already generated for this employee for the selected month and year."
                
            p_cols, p_vals = stamp_insert_tenant(
                "payroll",
                ["employee_id", "month", "year", "basic_salary", "allowances", "deductions", "net_salary", "status"],
                [employee_id, month, year, base_salary, bonus, deductions, net_salary, status],
                include_branch=True,
            )
            Database.execute_query(
                f"INSERT INTO payroll ({', '.join(f'`{c}`' for c in p_cols)}) VALUES ({', '.join(['%s'] * len(p_cols))})",
                tuple(p_vals),
            )
            return True, "Payroll generated successfully."
        except Exception as e:
            logger.error(f"Error creating payroll: {e}")
            msg = str(e)
            if 'Duplicate entry' in msg:
                return False, "Payroll already exists for this employee for the selected month and year."
            return False, f"Internal error while creating payroll: {msg}"

    @staticmethod
    def update_payroll_status(payroll_id, status):
        try:
            if status not in PayrollModel.VALID_STATUSES:
                return False
            if not Database.fetch_one("SELECT id FROM payroll WHERE id = %s", (payroll_id,)):
                return False
            if status == 'Paid':
                query = "UPDATE payroll SET status = %s, payment_date = CURRENT_DATE WHERE id = %s"
            else:
                query = "UPDATE payroll SET status = %s, payment_date = NULL WHERE id = %s"
            return Database.execute_query(query, (status, payroll_id)) >= 0
        except Exception as e:
            logger.error(f"Error updating payroll status: {e}")
            return False

    @staticmethod
    def get_payroll_by_id(payroll_id):
        query = """
            SELECT p.*,
                   p.basic_salary AS base_salary,
                   p.allowances AS bonus,
                   p.payment_date AS processed_date,
                   e.full_name AS employee_name,
                   e.email AS employee_email,
                   e.phone AS employee_phone,
                   COALESCE(r.role_name, e.role, 'Employee') AS role_name
            FROM payroll p
            JOIN employees e ON p.employee_id = e.id
            LEFT JOIN roles r ON r.id = CAST(e.role AS UNSIGNED)
            WHERE p.id = %s
        """
        return Database.fetch_one(query, (payroll_id,))

    @staticmethod
    def get_payroll_summary_metrics(month=None, year=None):
        query = """
            SELECT 
                COUNT(*) as total_processed,
                SUM(CASE WHEN status = 'Paid' THEN net_salary ELSE 0 END) as total_paid,
                SUM(CASE WHEN status = 'Pending' THEN net_salary ELSE 0 END) as total_pending,
                SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) as pending_count
            FROM payroll
            WHERE 1=1
        """
        params = []
        if month:
            query += " AND month = %s"
            params.append(month)
        if year:
            query += " AND year = %s"
            params.append(year)
            
        res = Database.fetch_one(query, tuple(params))
        if res:
            # MySQL SUM returns None if there are no matching rows, replace with 0
            return {
                'total_processed': res.get('total_processed') or 0,
                'total_paid': res.get('total_paid') or 0,
                'total_pending': res.get('total_pending') or 0,
                'pending_count': res.get('pending_count') or 0
            }
        return {
            'total_processed': 0, 'total_paid': 0, 'total_pending': 0, 'pending_count': 0
        }
