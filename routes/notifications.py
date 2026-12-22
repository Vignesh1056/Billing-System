from utils.decorators import permission_required
from flask import Blueprint, jsonify, request
from flask_login import login_required, current_user
from models.notification_model import NotificationModel
from utils.logger import LogManager
from app import csrf

logger = LogManager.get_logger("notifications_route")
notifications_bp = Blueprint('notifications', __name__)

@notifications_bp.route('/get_notifications', methods=['GET'])
@login_required
def get_notifications():
    """AJAX endpoint to fetch unread count and recent notifications."""
    try:
        notifications = NotificationModel.get_user_notifications(current_user.id, limit=10)
        unread_count = NotificationModel.get_unread_count(current_user.id)
        
        # Serialize datetime objects for JSON response
        for notif in notifications:
            if notif.get('created_at'):
                notif['created_at'] = notif['created_at'].strftime('%Y-%m-%d %H:%M:%S')
                
        return jsonify({
            'success': True,
            'unread_count': unread_count,
            'notifications': notifications
        })
    except Exception as e:
        logger.error(f"Error fetching notifications: {e}")
        return jsonify({'success': False, 'message': 'Internal Server Error'}), 500

@notifications_bp.route('/read/<int:notif_id>', methods=['POST'])
@csrf.exempt
@login_required
def mark_read(notif_id):
    """Marks a single notification as read."""
    if NotificationModel.mark_as_read(notif_id, current_user.id):
        return jsonify({'success': True})
    return jsonify({'success': False, 'message': 'Notification not found or access denied.'}), 404

@notifications_bp.route('/read_all', methods=['POST'])
@csrf.exempt
@login_required
def read_all():
    """Marks all notifications as read."""
    if NotificationModel.mark_all_as_read(current_user.id):
        return jsonify({'success': True})
    return jsonify({'success': False, 'message': 'Failed to update.'}), 500

@notifications_bp.route('/clear_all', methods=['POST'])
@csrf.exempt
@login_required
def clear_all():
    """Deletes all notifications for the user."""
    if NotificationModel.clear_all(current_user.id):
        return jsonify({'success': True})
    return jsonify({'success': False, 'message': 'Failed to clear.'}), 500

@notifications_bp.route('/delete/<int:notif_id>', methods=['POST'])
@csrf.exempt
@login_required
def delete(notif_id):
    """Deletes a single notification."""
    query = "DELETE FROM notifications WHERE id = %s AND user_id = %s"
    from database import Database
    if Database.execute_query(query, (notif_id, current_user.id)) > 0:
        return jsonify({'success': True})
    return jsonify({'success': False, 'message': 'Notification not found or access denied.'}), 404

@notifications_bp.route('/count', methods=['GET'])
@login_required
def count():
    """Fetches just the unread count."""
    unread = NotificationModel.get_unread_count(current_user.id)
    return jsonify({'success': True, 'unread_count': unread})

@notifications_bp.route('/settings', methods=['GET', 'POST'])
@login_required
def settings():
    """Placeholder for user notification preferences."""
    return jsonify({'success': True, 'message': 'Notification settings placeholder.'})
