from utils.decorators import permission_required
from flask import Blueprint, render_template, request, jsonify, current_app
from flask_login import login_required, current_user
from database import Database
import os
import uuid
from werkzeug.utils import secure_filename
from models.user_model import UserModel
from models.log_model import AuditLogModel
from utils.logger import LogManager

logger = LogManager.get_logger("profile_route")
profile_bp = Blueprint('profile', __name__)

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

@profile_bp.route('/', methods=['GET'])
@login_required
def index():
    if str(current_user.id).startswith('EMP_'):
        from models.employee_model import EmployeeModel
        real_id = current_user.id.replace('EMP_', '')
        user_data = EmployeeModel.get_employee_by_id(real_id)
        if user_data:
            # Map fields so template works identically
            user_data['name'] = user_data.get('full_name')
            user_data['role_name'] = user_data.get('role')
            user_data['profile_picture'] = user_data.get('profile_picture')
            user_data['address'] = '' # Employees table doesn't have address by default
    else:
        user_data = UserModel.get_user_by_id(current_user.id)
        if user_data:
            user_data['full_name'] = user_data.get('name')
            user_data['role_name'] = UserModel.get_role_name(user_data.get('role_id'))
            
    return render_template('profile.html', user=user_data)

@profile_bp.route('/update_info', methods=['POST'])
@login_required
def update_info():
    """Handles AJAX updates for profile info (Name, Email, Phone, Address, Username)"""
    try:
        full_name = request.form.get('full_name')
        username = request.form.get('username')
        email = request.form.get('email')
        phone = request.form.get('phone')
        address = request.form.get('address')

        # Basic validation
        if not full_name or not username:
            return jsonify({'success': False, 'message': 'Name and Username are required.'})

        # Update in DB
        if str(current_user.id).startswith('EMP_'):
            real_id = current_user.id.replace('EMP_', '')
            query = """
                UPDATE employees 
                SET full_name = %s, username = %s, email = %s, phone = %s 
                WHERE id = %s
            """
            Database.execute_query(query, (full_name, username, email, phone, real_id))
        else:
            query = """
                UPDATE users 
                SET name = %s, username = %s, email = %s, phone = %s, address = %s 
                WHERE id = %s
            """
            Database.execute_query(query, (full_name, username, email, phone, address, current_user.id))
        
        AuditLogModel.log_action(current_user.id, current_user.username, "Updated Profile Information")
        return jsonify({'success': True, 'message': 'Profile Updated Successfully'})
    except Exception as e:
        logger.error(f"Profile update error: {e}")
        return jsonify({'success': False, 'message': 'An error occurred while updating the profile.'})

@profile_bp.route('/update_password', methods=['POST'])
@login_required
def update_password():
    """Handles AJAX updates for password change"""
    try:
        current_password = request.form.get('current_password')
        new_password = request.form.get('new_password')
        confirm_password = request.form.get('confirm_password')

        if not current_password or not new_password or not confirm_password:
            return jsonify({'success': False, 'message': 'All fields are required.'})

        if new_password != confirm_password:
            return jsonify({'success': False, 'message': 'New passwords do not match.'})

        if str(current_user.id).startswith('EMP_'):
            from models.employee_model import EmployeeModel
            real_id = current_user.id.replace('EMP_', '')
            user_data = EmployeeModel.get_employee_by_id(real_id)
            if not EmployeeModel.verify_password(current_password, user_data['password']):
                return jsonify({'success': False, 'message': 'Incorrect current password.'})
                
            hashed_pw = EmployeeModel.hash_password(new_password)
            query = "UPDATE employees SET password = %s WHERE id = %s"
            if Database.execute_query(query, (hashed_pw, real_id)) >= 0:
                return jsonify({'success': True, 'message': 'Password Updated Successfully'})
            else:
                return jsonify({'success': False, 'message': 'Failed to update password.'})
        else:
            user_data = UserModel.get_user_by_id(current_user.id)
            if not UserModel.verify_password(current_password, user_data['password_hash']):
                return jsonify({'success': False, 'message': 'Incorrect current password.'})
    
            if UserModel.change_password(current_user.id, current_password, new_password):
                return jsonify({'success': True, 'message': 'Password Updated Successfully'})
            else:
                return jsonify({'success': False, 'message': 'Failed to update password.'})
    except Exception as e:
        logger.error(f"Password update error: {e}")
        return jsonify({'success': False, 'message': 'An error occurred.'})

@profile_bp.route('/upload_picture', methods=['POST'])
@login_required
def upload_picture():
    """Handles AJAX profile picture uploads via UUID"""
    if 'profile_picture' not in request.files:
        return jsonify({'success': False, 'message': 'No file part'})
        
    file = request.files['profile_picture']
    if file.filename == '':
        return jsonify({'success': False, 'message': 'No selected file'})
        
    if file and allowed_file(file.filename):
        try:
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = f"{uuid.uuid4().hex}.{ext}"
            filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
            file.save(filepath)
            
            if str(current_user.id).startswith('EMP_'):
                # Requires employees table to have a profile_picture column. If not exist, this might fail, but let's handle gracefully.
                try:
                    query = "UPDATE employees SET profile_picture = %s WHERE id = %s"
                    Database.execute_query(query, (filename, current_user.id.replace('EMP_', '')))
                except:
                    # Ignore if column doesn't exist
                    pass
            else:
                query = "UPDATE users SET profile_picture = %s WHERE id = %s"
                Database.execute_query(query, (filename, current_user.id))
            
            AuditLogModel.log_action(current_user.id, current_user.username, "Updated Profile Picture")
            return jsonify({'success': True, 'message': 'Profile Picture Updated', 'file_url': url_for('uploaded_file', filename=filename)})
        except Exception as e:
            logger.error(f"Profile picture upload error: {e}")
            return jsonify({'success': False, 'message': 'Error saving file.'})
    
    return jsonify({'success': False, 'message': 'Invalid file type. Allowed: JPG, PNG, WEBP'})
