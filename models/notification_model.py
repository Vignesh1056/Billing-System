from database import Database
from utils.logger import LogManager
import datetime

logger = LogManager.get_logger("notification_model")

class NotificationModel:
    """Manages system notifications for users."""

    @staticmethod
    def create(user_id, title, message, type='info', icon='fas fa-bell', action_url=None):
        """Creates a new notification for a specific user."""
        query = """
            INSERT INTO notifications (user_id, title, message, type, icon, action_url)
            VALUES (%s, %s, %s, %s, %s, %s)
        """
        try:
            Database.execute_query(query, (user_id, title, message, type, icon, action_url))
            return True
        except Exception as e:
            logger.error(f"Error creating notification: {e}")
            return False

    @staticmethod
    def create_for_role(role_id, title, message, type='info', icon='fas fa-bell', action_url=None):
        """Creates a notification for all users with a specific role."""
        query = "SELECT u.id FROM users u WHERE u.role_id = %s AND u.status = 'Active'"
        users = Database.fetch_all(query, (role_id,))
        
        success = True
        for u in users:
            if not NotificationModel.create(u['id'], title, message, type, icon, action_url):
                success = False
        return success

    @staticmethod
    def create_for_admins(title, message, type='info', icon='fas fa-bell', action_url=None):
        """Creates a notification for users assigned the protected system role."""
        admins = Database.fetch_all("""
            SELECT u.id FROM users u
            JOIN roles r ON r.id = u.role_id
            WHERE r.is_protected = 1 AND u.status = 'Active'
        """)
        return all(
            NotificationModel.create(user["id"], title, message, type, icon, action_url)
            for user in admins
        )

    @staticmethod
    def get_user_notifications(user_id, limit=20):
        """Retrieves notifications for a user, ordered by newest first."""
        query = "SELECT * FROM notifications WHERE user_id = %s ORDER BY created_at DESC LIMIT %s"
        return Database.fetch_all(query, (user_id, limit))

    @staticmethod
    def get_unread_count(user_id):
        """Gets the total number of unread notifications for a user."""
        query = "SELECT COUNT(*) as count FROM notifications WHERE user_id = %s AND is_read = FALSE"
        result = Database.fetch_one(query, (user_id,))
        return result['count'] if result else 0

    @staticmethod
    def mark_as_read(notification_id, user_id):
        """Marks a specific notification as read."""
        query = "UPDATE notifications SET is_read = TRUE WHERE id = %s AND user_id = %s"
        return Database.execute_query(query, (notification_id, user_id)) > 0

    @staticmethod
    def mark_all_as_read(user_id):
        """Marks all notifications as read for a user."""
        query = "UPDATE notifications SET is_read = TRUE WHERE user_id = %s"
        return Database.execute_query(query, (user_id,)) >= 0

    @staticmethod
    def clear_all(user_id):
        """Deletes all notifications for a user."""
        query = "DELETE FROM notifications WHERE user_id = %s"
        return Database.execute_query(query, (user_id,)) >= 0
