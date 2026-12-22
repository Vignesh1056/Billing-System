from database import Database
from datetime import datetime

class LoginHistoryModel:
    @staticmethod
    def log_login(user_id, employee_name, role):
        query = """
            INSERT INTO employee_login_history (user_id, employee_name, role, login_time)
            VALUES (%s, %s, %s, NOW())
        """
        return Database.execute_query(query, (user_id, employee_name, role))
        
    @staticmethod
    def log_logout(history_id, reason="Manual Logout"):
        query = """
            UPDATE employee_login_history 
            SET logout_time = NOW(), logout_reason = %s
            WHERE id = %s
        """
        return Database.execute_query(query, (reason, history_id)) >= 0

    @staticmethod
    def get_all_history(limit=500):
        query = "SELECT * FROM employee_login_history ORDER BY login_time DESC LIMIT %s"
        return Database.fetch_all(query, (limit,))
