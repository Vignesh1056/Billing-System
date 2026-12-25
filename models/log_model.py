from flask import request
from database import Database


class AuditLogModel:
    """Interacts with the audit_logs table for enterprise audit trail logging."""

    _has_actor_type_cache = None

    @classmethod
    def _has_actor_type(cls):
        if cls._has_actor_type_cache is None:
            try:
                rows = Database.fetch_all("SHOW COLUMNS FROM `audit_logs` LIKE 'actor_type'")
                cls._has_actor_type_cache = bool(rows)
            except Exception:
                cls._has_actor_type_cache = False
        return cls._has_actor_type_cache

    @classmethod
    def _resolve_actor_type(cls, explicit=None):
        if explicit:
            return explicit
        from flask_login import current_user
        if not current_user or not current_user.is_authenticated:
            return "system"
        if getattr(current_user, "is_developer", False):
            return "developer"
        if getattr(current_user, "is_super_admin", False):
            return "super_admin"
        if hasattr(current_user, "real_id"):
            return "employee"
        role_name = (getattr(current_user, "role", "") or "").lower()
        if role_name == "admin":
            return "admin"
        return "user"

    @classmethod
    def log_action(cls, user_id, username, action, actor_type=None):
        """Inserts an audit log entry capturing IP, Browser, OS, and actor type."""
        ip_address = request.remote_addr if request else "Unknown"
        user_agent = request.headers.get("User-Agent") if request else "Unknown"

        os_info = "Unknown"
        if user_agent:
            if "Windows" in user_agent:
                os_info = "Windows"
            elif "Mac" in user_agent:
                os_info = "MacOS"
            elif "Linux" in user_agent:
                os_info = "Linux"
            elif "Android" in user_agent:
                os_info = "Android"
            elif "iPhone" in user_agent or "iPad" in user_agent:
                os_info = "iOS"

        resolved_actor = cls._resolve_actor_type(actor_type)
        # Ensure integer or None for user_id FK safety (developer sessions have no DB user_id)
        safe_user_id = user_id if (user_id is not None and str(user_id).isdigit()) else None

        try:
            if cls._has_actor_type():
                query = """
                    INSERT INTO audit_logs (user_id, username, action, ip_address, browser_info, os_info, actor_type)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """
                Database.execute_query(query, (safe_user_id, username, action, ip_address, user_agent, os_info, resolved_actor))
            else:
                query = """
                    INSERT INTO audit_logs (user_id, username, action, ip_address, browser_info, os_info)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """
                Database.execute_query(query, (safe_user_id, username, action, ip_address, user_agent, os_info))
            return True
        except Exception:
            return False

    @staticmethod
    def get_all_logs(limit=500):
        """Retrieves system logs."""
        query = "SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT %s"
        return Database.fetch_all(query, (limit,))

    @classmethod
    def get_filtered_logs(cls, actor_type=None, username=None, keyword=None, start_date=None, end_date=None, limit=300):
        """Retrieves filtered audit logs for Super Admin oversight."""
        clauses = ["1=1"]
        params = []
        if actor_type and cls._has_actor_type():
            clauses.append("actor_type = %s")
            params.append(actor_type)
        if username:
            clauses.append("username LIKE %s")
            params.append(f"%{username}%")
        if keyword:
            clauses.append("action LIKE %s")
            params.append(f"%{keyword}%")
        if start_date:
            clauses.append("DATE(created_at) >= %s")
            params.append(start_date)
        if end_date:
            clauses.append("DATE(created_at) <= %s")
            params.append(end_date)
        params.append(int(limit))
        query = f"SELECT * FROM audit_logs WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT %s"
        return Database.fetch_all(query, tuple(params))

    @staticmethod
    def clear_logs():
        """Deletes all activity logs."""
        query = "DELETE FROM audit_logs"
        return Database.execute_query(query) >= 0
