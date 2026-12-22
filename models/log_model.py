from database import Database

from flask import request
from database import Database

class AuditLogModel:
    """Interacts with the audit_logs table for enterprise audit trail logging."""

    @staticmethod
    def log_action(user_id, username, action):
        """Inserts an audit log entry capturing IP, Browser, OS, Role, and Employee ID."""
        from flask_login import current_user
        
        ip_address = request.remote_addr if request else "Unknown"
        user_agent = request.headers.get('User-Agent') if request else "Unknown"
        
        # Extract Role and Employee ID safely
        role = getattr(current_user, 'role', 'System') if current_user and current_user.is_authenticated else 'System'
        employee_id = getattr(current_user, 'employee_id', None) if current_user and current_user.is_authenticated else None
        
        # Simplified OS parsing based on User-Agent
        os_info = "Unknown"
        if user_agent:
            if "Windows" in user_agent: os_info = "Windows"
            elif "Mac" in user_agent: os_info = "MacOS"
            elif "Linux" in user_agent: os_info = "Linux"
            elif "Android" in user_agent: os_info = "Android"
            elif "iPhone" in user_agent or "iPad" in user_agent: os_info = "iOS"

        query = """
            INSERT INTO audit_logs (user_id, username, action, ip_address, browser_info, os_info)
            VALUES (%s, %s, %s, %s, %s, %s)
        """
        try:
            Database.execute_query(query, (user_id, username, action, ip_address, user_agent, os_info))
            return True
        except Exception as e:
            return False

    @staticmethod
    def get_all_logs(limit=500):
        """Retrieves system logs."""
        query = "SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT %s"
        return Database.fetch_all(query, (limit,))

    @staticmethod
    def clear_logs():
        """Deletes all activity logs."""
        query = "DELETE FROM audit_logs"
        return Database.execute_query(query) >= 0
