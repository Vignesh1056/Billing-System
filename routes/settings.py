from flask import Blueprint, render_template, request, flash, redirect, url_for, current_app, jsonify
from flask_login import login_required, current_user
import os
import datetime
import uuid
import subprocess
from database import Database
from models.company_model import CompanyModel
from models.log_model import AuditLogModel
from models.notification_model import NotificationModel
from utils.logger import LogManager
from utils.decorators import permission_required

logger = LogManager.get_logger("settings_route")
settings_bp = Blueprint('settings', __name__)


ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp', 'pdf'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def validate_magic_bytes(file_stream, ext):
    """Verifies the file signature (magic bytes) to prevent malicious uploads."""
    # Read the first 4 bytes for signature check
    header = file_stream.read(4)
    file_stream.seek(0) # Reset stream position
    
    if ext == 'png':
        return header.startswith(b'\x89PNG')
    elif ext in ['jpg', 'jpeg']:
        return header.startswith(b'\xff\xd8')
    elif ext == 'webp':
        return header.startswith(b'RIFF')
    elif ext == 'pdf':
        return header.startswith(b'%PDF')
    return False

@settings_bp.route('/', methods=['GET', 'POST'])
def index():
    if request.method == 'POST':
        # Retrieve form data
        data = {
            'company_name': request.form.get('company_name'),
            'tagline': request.form.get('tagline'),
            'owner_name': request.form.get('owner_name'),
            'timezone': request.form.get('timezone', 'Asia/Kolkata'),
            'store_name': request.form.get('store_name'),
            'gst_number': request.form.get('gst_number'),
            'pan_number': request.form.get('pan_number'),
            'address': request.form.get('address'),
            'city': request.form.get('city'),
            'state': request.form.get('state'),
            'country': request.form.get('country'),
            'pincode': request.form.get('pincode'),
            'phone': request.form.get('phone'),
            'mobile': request.form.get('mobile'),
            'email': request.form.get('email'),
            'website': request.form.get('website'),
            'whatsapp_number': request.form.get('whatsapp_number'),
            'invoice_prefix': request.form.get('invoice_prefix'),
            'employee_prefix': request.form.get('employee_prefix', 'EMP'),
            'invoice_footer': request.form.get('invoice_footer'),
            'currency_symbol': request.form.get('currency_symbol'),
            'currency_name': request.form.get('currency_name'),
            'bank_details': request.form.get('bank_details'),
            'upi_id': request.form.get('upi_id'),
            'social_links': request.form.get('social_links'),
            'invoice_layout': request.form.get('invoice_layout', 'classic'),
            'invoice_font': request.form.get('invoice_font', 'Inter'),
            'invoice_primary_color': request.form.get('invoice_primary_color', '#2563EB'),
            'invoice_paper_size': request.form.get('invoice_paper_size', 'A4'),
            'gst_enabled': 1 if request.form.get('gst_enabled') == 'on' else 0,
            'discount_enabled': 1 if request.form.get('discount_enabled') == 'on' else 0,
            'dark_mode_default': 1 if request.form.get('dark_mode_default') == 'on' else 0,
        }
        
        # Handle payment methods (checkboxes)
        payment_methods = request.form.getlist('payment_methods')
        import json
        data['payment_methods_enabled'] = json.dumps(payment_methods)
        
        # Handle theme colors JSON
        theme_colors = {
            'primary': request.form.get('theme_primary', '#2563EB'),
            'accent': request.form.get('theme_accent', '#F59E0B'),
            'button': request.form.get('theme_button', '#10B981'),
            'sidebar': request.form.get('theme_sidebar', '#1E293B'),
            'navbar': request.form.get('theme_navbar', '#FFFFFF')
        }
        data['theme_colors'] = json.dumps(theme_colors)

        # Handle file uploads and logic first
        try:
            # Handle Logo Upload
            if 'logo_file' in request.files:
                file = request.files['logo_file']
                if file and file.filename != '':
                    if allowed_file(file.filename):
                        ext = file.filename.rsplit('.', 1)[1].lower()
                        if not validate_magic_bytes(file.stream, ext):
                            return jsonify({"success": False, "error": "Invalid file content. Possible spoofing detected."}), 400
                        
                        filename = f"logo_{uuid.uuid4().hex}.{ext}"
                        file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
                        data['logo_path'] = filename
                    else:
                        return jsonify({"success": False, "error": "Invalid logo file type."}), 400
                    
            # Handle Favicon Upload
            if 'favicon_file' in request.files:
                file = request.files['favicon_file']
                if file and file.filename != '':
                    if allowed_file(file.filename):
                        ext = file.filename.rsplit('.', 1)[1].lower()
                        if not validate_magic_bytes(file.stream, ext):
                            return jsonify({"success": False, "error": "Invalid file content. Possible spoofing detected."}), 400
                            
                        filename = f"favicon_{uuid.uuid4().hex}.{ext}"
                        file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
                        data['favicon_path'] = filename
                    else:
                        return jsonify({"success": False, "error": "Invalid favicon file type."}), 400

            # Handle QR Code Upload
            if 'qr_file' in request.files:
                file = request.files['qr_file']
                if file and file.filename != '':
                    if allowed_file(file.filename):
                        ext = file.filename.rsplit('.', 1)[1].lower()
                        if not validate_magic_bytes(file.stream, ext):
                            return jsonify({"success": False, "error": "Invalid file content. Possible spoofing detected."}), 400
                            
                        filename = f"qr_{uuid.uuid4().hex}.{ext}"
                        file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
                        data['qr_code_path'] = filename
                    else:
                        return jsonify({"success": False, "error": "Invalid QR code file type."}), 400

            # Update DB
            success, msg_or_error = CompanyModel.update_settings(data)
            if success:
                AuditLogModel.log_action(current_user.id, current_user.username, "Updated Company Settings")
                return jsonify({
                    "success": True, 
                    "message": "Company Settings Updated Successfully",
                    "data": {
                        "company_name": data.get("company_name", ""),
                        "logo_path": data.get("logo_path", "")
                    }
                })
            else:
                return jsonify({"success": False, "error": "Failed to update company settings."}), 500

        except Exception as e:
            current_app.logger.exception(e)
            return jsonify({
                "success": False,
                "error": "An unexpected error occurred while saving settings."
            }), 500
            
    company = CompanyModel.get_settings()
    return render_template('settings.html', company=company)

@settings_bp.route('/backup', methods=['POST'])
def backup():
    try:
        from config import settings as cfg
        backup_dir = os.path.join(cfg.BASE_DIR, 'backups')
        os.makedirs(backup_dir, exist_ok=True)
        
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"backup_{timestamp}.sql"
        filepath = os.path.join(backup_dir, filename)
        
        # Use mysqldump via subprocess
        # Get DB settings from config
        db_user = cfg.DB_USER
        db_password = cfg.DB_PASSWORD
        db_name = cfg.DB_NAME
        db_host = cfg.DB_HOST
        db_port = str(cfg.DB_PORT)
        
        # Build mysqldump command
        mysqldump_cmd = os.getenv('MYSQLDUMP_PATH', 'mysqldump')
        
        cmd = [mysqldump_cmd, '-h', db_host, '-P', db_port, '-u', db_user, db_name]
        proc_env = os.environ.copy()
        if db_password:
            proc_env['MYSQL_PWD'] = db_password
        
        with open(filepath, 'w') as f:
            process = subprocess.run(cmd, stdout=f, stderr=subprocess.PIPE, text=True, env=proc_env)
            
        if process.returncode != 0:
            logger.error(f"mysqldump failed: {process.stderr}")
            if os.path.exists(filepath):
                os.remove(filepath)
            flash('Failed to create backup: mysqldump execution failed.', 'danger')
            return redirect(url_for('settings.index'))
            
        AuditLogModel.log_action(current_user.id, current_user.username, "Generated Database Backup")
        NotificationModel.create_for_admins(
            title="Backup Completed",
            message=f"Database backup {filename} was successfully generated.",
            type="success",
            icon="fas fa-database",
            action_url="/settings"
        )
        flash(f'Database backup created securely: {filename}', 'success')
        return redirect(url_for('settings.index'))
        
    except Exception as e:
        logger.error(f"Backup error: {e}")
        flash('Failed to create backup.', 'danger')
        return redirect(url_for('settings.index'))

@settings_bp.route('/restore', methods=['POST'])
def restore():
    try:
        from config import settings as cfg
        if 'restore_file' not in request.files:
            flash('No file uploaded for restore.', 'danger')
            return redirect(url_for('settings.index'))
            
        file = request.files['restore_file']
        if file.filename == '':
            flash('No selected file.', 'danger')
            return redirect(url_for('settings.index'))
            
        if not file.filename.endswith('.sql'):
            flash('Only .sql files are allowed for restoration.', 'danger')
            return redirect(url_for('settings.index'))
            
        # Save uploaded file temporarily
        temp_dir = os.path.join(cfg.BASE_DIR, 'backups', 'temp')
        os.makedirs(temp_dir, exist_ok=True)
        filepath = os.path.join(temp_dir, f"restore_{uuid.uuid4().hex}.sql")
        file.save(filepath)
        
        # Execute mysql command to restore
        db_user = cfg.DB_USER
        db_password = cfg.DB_PASSWORD
        db_name = cfg.DB_NAME
        db_host = cfg.DB_HOST
        db_port = str(cfg.DB_PORT)
        
        mysql_cmd = os.getenv('MYSQL_PATH', 'mysql')
        cmd = [mysql_cmd, '-h', db_host, '-P', db_port, '-u', db_user, db_name]
        proc_env = os.environ.copy()
        if db_password:
            proc_env['MYSQL_PWD'] = db_password
        
        with open(filepath, 'r') as f:
            process = subprocess.run(cmd, stdin=f, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=proc_env)
            
        # Clean up temp file
        if os.path.exists(filepath):
            os.remove(filepath)
            
        if process.returncode != 0:
            logger.error(f"mysql restore failed: {process.stderr}")
            flash('Failed to restore database: execution failed.', 'danger')
            return redirect(url_for('settings.index'))
            
        AuditLogModel.log_action(current_user.id, current_user.username, "Restored Database Backup")
        flash('Database successfully restored from backup!', 'success')
        return redirect(url_for('settings.index'))
        
    except Exception as e:
        logger.error(f"Restore error: {e}")
        flash('Failed to restore database.', 'danger')
        return redirect(url_for('settings.index'))

@settings_bp.route('/invoice')
@login_required
@permission_required('Settings', 'can_view')
def invoice():
        from models.generic_model import GenericModel
        settings_data = GenericModel.get_settings('settings_invoice')
        return render_template('generic_settings.html', module_title='Invoice Settings', module_id='settings_invoice', fields=[{'name': 'prefix', 'label': 'Invoice Prefix', 'type': 'text'}, {'name': 'terms', 'label': 'Terms & Conditions', 'type': 'textarea'}], settings_data=settings_data)

@settings_bp.route('/gst')
@login_required
@permission_required('Settings', 'can_view')
def gst():
        from models.generic_model import GenericModel
        settings_data = GenericModel.get_settings('settings_gst')
        return render_template('generic_settings.html', module_title='GST Settings', module_id='settings_gst', fields=[{'name': 'gst_no', 'label': 'GST Number', 'type': 'text'}, {'name': 'default_rate', 'label': 'Default Rate (%)', 'type': 'number'}], settings_data=settings_data)

@settings_bp.route('/payment')
@login_required
@permission_required('Settings', 'can_view')
def payment():
        from models.generic_model import GenericModel
        settings_data = GenericModel.get_settings('settings_payment')
        return render_template('generic_settings.html', module_title='Payment Gateway', module_id='settings_payment', fields=[{'name': 'razorpay_key', 'label': 'Razorpay Key ID', 'type': 'text'}, {'name': 'razorpay_secret', 'label': 'Razorpay Secret', 'type': 'text'}], settings_data=settings_data)

@settings_bp.route('/whatsapp')
@login_required
@permission_required('Settings', 'can_view')
def whatsapp():
        from models.generic_model import GenericModel
        settings_data = GenericModel.get_settings('settings_whatsapp')
        return render_template('generic_settings.html', module_title='WhatsApp Integration', module_id='settings_whatsapp', fields=[{'name': 'api_key', 'label': 'API Key', 'type': 'text'}, {'name': 'phone_id', 'label': 'Phone Number ID', 'type': 'text'}], settings_data=settings_data)

@settings_bp.route('/email')
@login_required
@permission_required('Settings', 'can_view')
def email():
        from models.generic_model import GenericModel
        settings_data = GenericModel.get_settings('settings_email')
        return render_template('generic_settings.html', module_title='Email Settings', module_id='settings_email', fields=[{'name': 'smtp_host', 'label': 'SMTP Host', 'type': 'text'}, {'name': 'smtp_user', 'label': 'SMTP User', 'type': 'text'}], settings_data=settings_data)

@settings_bp.route('/notifications')
@login_required
@permission_required('Settings', 'can_view')
def notifications():
        from models.generic_model import GenericModel
        settings_data = GenericModel.get_settings('settings_notifications')
        return render_template('generic_settings.html', module_title='Notification Settings', module_id='settings_notifications', fields=[{'name': 'email_notif', 'label': 'Email Notifications', 'type': 'text'}, {'name': 'sms_notif', 'label': 'SMS Notifications', 'type': 'text'}], settings_data=settings_data)

@settings_bp.route('/appearance')
@login_required
@permission_required('Settings', 'can_view')
def appearance():
        from models.generic_model import GenericModel
        settings_data = GenericModel.get_settings('settings_appearance')
        return render_template('generic_settings.html', module_title='Appearance', module_id='settings_appearance', fields=[{'name': 'theme', 'label': 'Primary Theme Color', 'type': 'text'}, {'name': 'logo', 'label': 'Logo URL', 'type': 'text'}], settings_data=settings_data)

@settings_bp.route('/security', methods=['GET', 'POST'])
@login_required
@permission_required('Settings', 'can_view')
def security():
    from models.settings_model import SettingsModel
    if request.method == 'POST':
        # Check permission to edit
        if not current_user.has_permission('Settings', 'can_edit'):
            flash("You don't have permission to modify settings", "danger")
            return redirect(url_for('settings.security'))
            
        session_timeout = int(request.form.get('session_timeout', 15))
        warning_countdown = int(request.form.get('warning_countdown', 60))
        
        if SettingsModel.update_security_settings(session_timeout, warning_countdown):
            AuditLogModel.log_action(current_user.id, current_user.username, f"Updated Security Settings: Timeout {session_timeout}m, Warning {warning_countdown}s")
            flash("Security Settings updated successfully!", "success")
        else:
            flash("Failed to update security settings.", "danger")
            
        return redirect(url_for('settings.security'))
        
    settings = SettingsModel.get_settings()
    return render_template('security_settings.html', settings=settings)


@settings_bp.route('/system')
@login_required
@permission_required('Settings', 'can_view')
def system():
    from models.generic_model import GenericModel
    settings_data = GenericModel.get_settings('settings_system')
    return render_template('generic_settings.html', module_title='System Settings', module_id='settings_system', fields=[{'name': 'sys_url', 'label': 'System URL', 'type': 'text'}], settings_data=settings_data)

@settings_bp.route('/session_timeout')
@login_required
@permission_required('Settings', 'can_view')
def session_timeout():
    from models.generic_model import GenericModel
    settings_data = GenericModel.get_settings('settings_session')
    return render_template('generic_settings.html', module_title='Session Timeout', module_id='settings_session', fields=[{'name': 'timeout', 'label': 'Timeout (Minutes)', 'type': 'number'}], settings_data=settings_data)
