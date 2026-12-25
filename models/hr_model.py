from database import Database
from utils.logger import LogManager
from utils.tenant import scoped_where_sql, stamp_insert_tenant

logger = LogManager.get_logger("hr_model")


class HRModel:
    ATTENDANCE_STATUSES = ('Present', 'Absent', 'Half Day', 'On Leave')
    LEAVE_TYPES = ('Annual', 'Sick', 'Personal', 'Unpaid')
    LEAVE_STATUSES = ('Pending', 'Approved', 'Rejected')

    _tables_ensured = False

    @classmethod
    def _ensure_tables(cls):
        if cls._tables_ensured:
            return
        try:
            Database.execute_query("""
                CREATE TABLE IF NOT EXISTS `attendance` (
                    `id` int(11) NOT NULL AUTO_INCREMENT,
                    `employee_id` int(11) NOT NULL,
                    `date` date NOT NULL,
                    `status` varchar(20) DEFAULT 'Present',
                    `check_in` time DEFAULT NULL,
                    `check_out` time DEFAULT NULL,
                    `notes` text DEFAULT NULL,
                    `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
                    PRIMARY KEY (`id`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            Database.execute_query("""
                CREATE TABLE IF NOT EXISTS `leaves` (
                    `id` int(11) NOT NULL AUTO_INCREMENT,
                    `employee_id` int(11) NOT NULL,
                    `leave_type` varchar(50) DEFAULT NULL,
                    `from_date` date NOT NULL,
                    `to_date` date NOT NULL,
                    `reason` text DEFAULT NULL,
                    `status` varchar(20) DEFAULT 'Pending',
                    `approved_by` int(11) DEFAULT NULL,
                    `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
                    PRIMARY KEY (`id`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            cls._tables_ensured = True
        except Exception as err:
            logger.warning(f"Could not ensure HR tables: {err}")

    @staticmethod
    def get_attendance_records():
        HRModel._ensure_tables()
        tc, tp = scoped_where_sql("attendance", alias="a", include_branch=True)
        query = f"""
            SELECT a.*, e.employee_id AS employee_code, e.full_name AS employee_name
            FROM attendance a
            JOIN employees e ON e.id = a.employee_id
            WHERE 1=1{tc}
            ORDER BY a.date DESC, a.id DESC
        """
        return Database.fetch_all(query, tuple(tp))

    @staticmethod
    def create_attendance(employee_id, attendance_date, status, check_in=None, check_out=None, notes=None):
        if status not in HRModel.ATTENDANCE_STATUSES:
            return False, "Select a valid attendance status."
        if check_in and check_out and check_out <= check_in:
            return False, "Check-out must be later than check-in."

        try:
            HRModel._ensure_tables()
            employee = Database.fetch_one(
                "SELECT id FROM employees WHERE id = %s AND status = 'Active'",
                (employee_id,)
            )
            if not employee:
                return False, "Active employee not found."
            existing = Database.fetch_one(
                "SELECT id FROM attendance WHERE employee_id = %s AND date = %s",
                (employee_id, attendance_date)
            )
            if existing:
                return False, "Attendance is already recorded for this employee and date."

            a_cols, a_vals = stamp_insert_tenant(
                "attendance",
                ["employee_id", "date", "status", "check_in", "check_out", "notes"],
                [employee_id, attendance_date, status, check_in or None, check_out or None, notes or None],
                include_branch=True,
            )
            Database.execute_query(
                f"INSERT INTO attendance ({', '.join(f'`{c}`' for c in a_cols)}) VALUES ({', '.join(['%s'] * len(a_cols))})",
                tuple(a_vals),
            )
            return True, "Attendance recorded."
        except Exception as e:
            logger.error(f"Error recording attendance for employee {employee_id}: {e}")
            msg = str(e)
            if 'Duplicate entry' in msg:
                return False, "Attendance is already recorded for this employee and date."
            return False, f"Unable to record attendance: {msg}"

    @staticmethod
    def delete_attendance(record_id):
        try:
            return Database.execute_query("DELETE FROM attendance WHERE id = %s", (record_id,)) > 0
        except Exception as e:
            logger.error(f"Error deleting attendance record {record_id}: {e}")
            return False

    @staticmethod
    def get_leave_records():
        HRModel._ensure_tables()
        tc, tp = scoped_where_sql("leaves", alias="l", include_branch=True)
        query = f"""
            SELECT l.*, e.employee_id AS employee_code, e.full_name AS employee_name
            FROM leaves l
            JOIN employees e ON e.id = l.employee_id
            WHERE 1=1{tc}
            ORDER BY l.created_at DESC, l.id DESC
        """
        return Database.fetch_all(query, tuple(tp))

    @staticmethod
    def create_leave(employee_id, leave_type, from_date, to_date, reason):
        if leave_type not in HRModel.LEAVE_TYPES:
            return False, "Select a leave type."
        if to_date < from_date:
            return False, "The end date must be on or after the start date."
        try:
            HRModel._ensure_tables()
            employee = Database.fetch_one(
                "SELECT id FROM employees WHERE id = %s AND status = 'Active'",
                (employee_id,)
            )
            if not employee:
                return False, "Active employee not found."
            overlapping_leave = Database.fetch_one(
                """
                SELECT id FROM leaves
                WHERE employee_id = %s
                  AND status IN ('Pending', 'Approved')
                  AND from_date <= %s
                  AND to_date >= %s
                LIMIT 1
                """,
                (employee_id, to_date, from_date)
            )
            if overlapping_leave:
                return False, "This leave period overlaps an existing pending or approved request."
            l_cols, l_vals = stamp_insert_tenant(
                "leaves",
                ["employee_id", "leave_type", "from_date", "to_date", "reason", "status"],
                [employee_id, leave_type.strip(), from_date, to_date, reason or None, "Pending"],
                include_branch=True,
            )
            Database.execute_query(
                f"INSERT INTO leaves ({', '.join(f'`{c}`' for c in l_cols)}) VALUES ({', '.join(['%s'] * len(l_cols))})",
                tuple(l_vals),
            )
            return True, "Leave request recorded as pending."
        except Exception as e:
            logger.error(f"Error recording leave for employee {employee_id}: {e}")
            return False, f"Unable to record the leave request: {e}"

    @staticmethod
    def update_leave_status(leave_id, status, approved_by):
        if status not in HRModel.LEAVE_STATUSES[1:]:
            return False
        try:
            record = Database.fetch_one(
                "SELECT id, status FROM leaves WHERE id = %s", (leave_id,)
            )
            if not record or record.get('status') != 'Pending':
                return False
            return Database.execute_query(
                "UPDATE leaves SET status = %s, approved_by = %s WHERE id = %s AND status = 'Pending'",
                (status, approved_by, leave_id)
            ) > 0
        except Exception as e:
            logger.error(f"Error updating leave status for record {leave_id}: {e}")
            return False

    @staticmethod
    def delete_leave(leave_id):
        try:
            return Database.execute_query("DELETE FROM leaves WHERE id = %s", (leave_id,)) > 0
        except Exception as e:
            logger.error(f"Error deleting leave record {leave_id}: {e}")
            return False
