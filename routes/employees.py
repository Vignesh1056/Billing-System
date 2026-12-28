from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify, send_file
from flask_login import login_required, current_user
from models.user_model import UserModel
from models.log_model import AuditLogModel
from models.payroll_model import PayrollModel
from models.hr_model import HRModel
from models.company_model import CompanyModel
from utils.export import ExportEngine
from utils.logger import LogManager
from utils.decorators import permission_required
from decimal import Decimal, InvalidOperation
import datetime

from models.employee_model import EmployeeModel

logger = LogManager.get_logger("employee_route")
employee_bp = Blueprint('employees', __name__)

def _parse_date(value, label):
    try:
        return datetime.datetime.strptime(value, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a valid date.")

def _parse_amount(value, label):
    try:
        amount = Decimal(str(value)).quantize(Decimal('0.01'))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{label} must be a valid amount.")
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{label} cannot be negative.")
    if amount > Decimal('99999999.99'):
        raise ValueError(f"{label} is above the maximum supported amount.")
    return amount

def _is_privileged_role(role_id):
    if not role_id or not str(role_id).isdigit():
        return False
    rid = int(role_id)
    if UserModel.is_super_admin_role(rid) or UserModel.is_protected_role(rid):
        return True
    role_name = (UserModel.get_role_name(rid) or '').strip().lower()
    return role_name in ('admin', 'super admin')


def _assignable_employee_roles():
    """Returns only non-admin operational roles assignable via HR Employee Management."""
    allowed = []
    for role in UserModel.get_roles() or []:
        if _is_privileged_role(role.get('id')):
            continue
        name = (role.get('role_name') or '').strip().lower()
        if name in ('admin', 'super admin'):
            continue
        allowed.append(role)
    return allowed


@employee_bp.route('/')
@login_required
@permission_required('Employee Details', 'can_view')
def index():
    employees = EmployeeModel.get_all_employees()
    roles = _assignable_employee_roles()
    
    return render_template('employees.html', employees=employees, roles=roles)

@employee_bp.route('/generate_id', methods=['GET'])
@login_required
@permission_required('Employee Details', 'can_add')
def generate_id():
    try:
        from models.company_model import CompanyModel
        settings = CompanyModel.get_settings()
        prefix = settings.get('employee_prefix', 'EMP')
        next_id = EmployeeModel.get_next_employee_id(prefix)
        return jsonify({"success": True, "next_id": next_id})
    except Exception as e:
        logger.error(f"Error generating employee ID: {e}")
        return jsonify({"success": False, "error": str(e)}), 500

@employee_bp.route('/add', methods=['POST'])
@login_required
@permission_required('Employee Details', 'can_add')
def add_employee():
    try:
        data = request.form
        name = data.get('name')
        mobile = data.get('phone')
        email = data.get('email')
        address = data.get('address')
        username = (data.get('username') or '').strip()
        password = data.get('password')
        role_id = data.get('role_id')
        joining_date = data.get('joining_date')
        salary = _parse_amount(data.get('salary') or '0', 'Salary')
        
        login_enabled = 'Yes' if data.get('login_enabled') == 'on' else 'No'
        status = data.get('status', 'Active')

        if _is_privileged_role(role_id):
            flash("Admin and Super Admin accounts can only be created by a Super Admin.", "danger")
            return redirect(url_for('employees.index'))
        
        if username and (EmployeeModel.get_employee_by_username(username) or UserModel.get_user_by_username(username)):
            flash(f"Username {username} already exists.", "danger")
            return redirect(url_for('employees.index'))
            
        from models.company_model import CompanyModel
        settings = CompanyModel.get_settings()
        prefix = settings.get('employee_prefix', 'EMP')
        emp_id = EmployeeModel.get_next_employee_id(prefix)
        
        success = EmployeeModel.create_employee(
            employee_id=emp_id,
            full_name=name,
            username=username,
            password=password,
            email=email,
            phone=mobile,
            role=role_id,
            department=data.get('department', 'General'),
            status=status,
            login_enabled=login_enabled,
            address=address,
            designation=data.get('designation'),
            salary=salary,
            joining_date=joining_date if joining_date else None
        )
        
        if success:
            AuditLogModel.log_action(current_user.id, current_user.username, f"Added employee {name} ({emp_id})")
            flash(f"Employee {emp_id} created successfully!", "success")
        else:
            flash("Failed to add employee. Please ensure ID is unique or try again.", "danger")
            
    except ValueError as e:
        flash(str(e), "danger")
    except Exception as e:
        logger.error(f"Error adding employee: {e}")
        flash("An unexpected error occurred.", "danger")
        
    return redirect(url_for('employees.index'))

@employee_bp.route('/get/<int:id>', methods=['GET'])
@login_required
@permission_required('Employee Details', 'can_view')
def get_employee(id):
    emp = EmployeeModel.get_employee_by_id(id)
    if emp:
        return jsonify({"success": True, "employee": emp})
    return jsonify({"success": False, "message": "Employee not found."})

@employee_bp.route('/edit/<int:id>', methods=['POST'])
@login_required
@permission_required('Employee Details', 'can_edit')
def edit_employee(id):
    try:
        data = request.form
        emp_id = data.get('emp_id')
        name = data.get('name')
        mobile = data.get('phone')
        email = data.get('email')
        username = (data.get('username') or '').strip()
        role_id = data.get('role_id')
        department = data.get('department', 'General')
        status = data.get('status', 'Active')
        login_enabled = 'Yes' if data.get('login_enabled') == 'on' else 'No'
        address = data.get('address')
        designation = data.get('designation')
        salary = _parse_amount(data.get('salary') or '0', 'Salary')
        joining_date = data.get('joining_date')
        
        target = EmployeeModel.get_employee_by_id(id)
        if not target:
            flash("Employee not found.", "danger")
            return redirect(url_for('employees.index'))

        if _is_privileged_role(role_id) or _is_privileged_role(target.get('role')):
            flash("Admin and Super Admin accounts can only be managed by a Super Admin.", "danger")
            return redirect(url_for('employees.index'))

        if username and username != (target.get('username') or ''):
            if EmployeeModel.get_employee_by_username(username) or UserModel.get_user_by_username(username):
                flash(f"Username {username} already exists.", "danger")
                return redirect(url_for('employees.index'))
            
        success = EmployeeModel.update_employee(
            id, emp_id, name, username, email, mobile, role_id, department, status, login_enabled,
            address, designation, salary, joining_date if joining_date else None
        )
        
        if success:
            AuditLogModel.log_action(current_user.id, current_user.username, f"Updated employee {name} ({emp_id})")
            flash("Employee updated successfully!", "success")
        else:
            flash("Failed to update employee.", "danger")
            
    except ValueError as e:
        flash(str(e), "danger")
    except Exception as e:
        logger.error(f"Error updating employee: {e}")
        flash("An unexpected error occurred.", "danger")
        
    return redirect(url_for('employees.index'))

@employee_bp.route('/toggle_status/<int:id>', methods=['POST'])
@login_required
@permission_required('Employee Details', 'can_edit')
def toggle_status(id):
    try:
        if hasattr(current_user, 'real_id') and str(id) == str(current_user.real_id):
            return jsonify({"success": False, "message": "You cannot deactivate your own account."})
        if str(id) == str(current_user.id):
            return jsonify({"success": False, "message": "You cannot deactivate your own account."})
            
        target = EmployeeModel.get_employee_by_id(id)
        if not target:
            return jsonify({"success": False, "message": "Employee not found."})
            
        new_status = 'Inactive' if target['status'] == 'Active' else 'Active'
        success = EmployeeModel.update_employee(
            id,
            target['employee_id'], target['full_name'], target['username'],
            target['email'], target['phone'], target['role'], target['department'],
            new_status, target['login_enabled'],
            target.get('address'), target.get('designation'),
            target.get('salary'), target.get('joining_date')
        )
        
        if success:
            AuditLogModel.log_action(current_user.id, current_user.username, f"Changed status of employee {target['username']} to {new_status}")
            return jsonify({"success": True, "message": f"Employee marked as {new_status}."})
        else:
            return jsonify({"success": False, "message": "Failed to update status."})
            
    except Exception as e:
        logger.error(f"Error toggling employee status: {e}")
        return jsonify({"success": False, "message": str(e)}), 500

@employee_bp.route('/delete/<int:id>', methods=['DELETE'])
@login_required
@permission_required('Employee Details', 'can_edit')
def delete_employee(id):
    try:
        if hasattr(current_user, 'real_id') and str(id) == str(current_user.real_id):
            return jsonify({"success": False, "message": "You cannot delete your own account."})
            
        target = EmployeeModel.get_employee_by_id(id)
        if not target:
            return jsonify({"success": False, "message": "Employee not found."})
        success = EmployeeModel.delete_employee(id)
        
        if success:
            AuditLogModel.log_action(current_user.id, current_user.username, f"Deleted employee {target['username']}")
            return jsonify({"success": True, "message": "Employee deactivated successfully."})
        else:
            return jsonify({"success": False, "message": "Failed to delete employee."})
            
    except Exception as e:
        logger.error(f"Error deleting employee: {e}")
        return jsonify({"success": False, "message": str(e)}), 500

@employee_bp.route('/attendance')
@login_required
@permission_required('Human Resources', 'can_view')
def attendance():
    employees = [employee for employee in EmployeeModel.get_all_employees() if employee.get('status') == 'Active']
    return render_template(
        'hr_attendance.html',
        records=HRModel.get_attendance_records(),
        employees=employees,
        today=datetime.date.today().isoformat()
    )

@employee_bp.route('/attendance/add', methods=['POST'])
@login_required
@permission_required('Human Resources', 'can_add')
def add_attendance():
    try:
        employee_id = int(request.form.get('employee_id', ''))
        attendance_date = _parse_date(request.form.get('date'), 'Attendance date')
        status = request.form.get('status', '')
        check_in = request.form.get('check_in') or None
        check_out = request.form.get('check_out') or None
        for label, value in (('Check-in', check_in), ('Check-out', check_out)):
            if value:
                try:
                    datetime.datetime.strptime(value, '%H:%M')
                except ValueError:
                    raise ValueError(f"{label} must be a valid time.")
        success, message = HRModel.create_attendance(
            employee_id, attendance_date, status, check_in, check_out, request.form.get('notes', '').strip()
        )
        flash(message, 'success' if success else 'danger')
    except (ValueError, TypeError) as e:
        flash(str(e), 'danger')
    except Exception:
        logger.exception("Unexpected error recording attendance")
        flash("Unable to record attendance.", "danger")
    return redirect(url_for('employees.attendance'))

@employee_bp.route('/attendance/<int:id>/delete', methods=['POST'])
@login_required
@permission_required('Human Resources', 'can_delete')
def delete_attendance(id):
    if HRModel.delete_attendance(id):
        flash("Attendance record deleted.", "success")
    else:
        flash("Attendance record was not found or could not be deleted.", "danger")
    return redirect(url_for('employees.attendance'))

@employee_bp.route('/leaves')
@login_required
@permission_required('Human Resources', 'can_view')
def leaves():
    employees = [employee for employee in EmployeeModel.get_all_employees() if employee.get('status') == 'Active']
    return render_template(
        'hr_leaves.html',
        records=HRModel.get_leave_records(),
        employees=employees
    )

@employee_bp.route('/leaves/add', methods=['POST'])
@login_required
@permission_required('Human Resources', 'can_add')
def add_leave():
    try:
        employee_id = int(request.form.get('employee_id', ''))
        from_date = _parse_date(request.form.get('from_date'), 'Start date')
        to_date = _parse_date(request.form.get('to_date'), 'End date')
        success, message = HRModel.create_leave(
            employee_id,
            request.form.get('leave_type', ''),
            from_date,
            to_date,
            request.form.get('reason', '').strip()
        )
        flash(message, 'success' if success else 'danger')
    except (ValueError, TypeError) as e:
        flash(str(e), 'danger')
    except Exception:
        logger.exception("Unexpected error recording leave")
        flash("Unable to record the leave request.", "danger")
    return redirect(url_for('employees.leaves'))

@employee_bp.route('/leaves/<int:id>/status', methods=['POST'])
@login_required
@permission_required('Human Resources', 'can_edit')
def update_leave_status(id):
    status = request.form.get('status')
    try:
        approver_id = int(getattr(current_user, 'real_id', current_user.id))
    except (TypeError, ValueError):
        flash("Unable to identify the approving user.", "danger")
        return redirect(url_for('employees.leaves'))
    if HRModel.update_leave_status(id, status, approver_id):
        AuditLogModel.log_action(
            current_user.id, current_user.username, f"Set leave request {id} to {status}"
        )
        flash(f"Leave request {status.lower()}.", "success")
    else:
        flash("Leave request was not found or could not be updated.", "danger")
    return redirect(url_for('employees.leaves'))

@employee_bp.route('/leaves/<int:id>/delete', methods=['POST'])
@login_required
@permission_required('Human Resources', 'can_delete')
def delete_leave(id):
    if HRModel.delete_leave(id):
        flash("Leave request deleted.", "success")
    else:
        flash("Leave request was not found or could not be deleted.", "danger")
    return redirect(url_for('employees.leaves'))

@employee_bp.route('/payroll')
@login_required
@permission_required('Human Resources', 'can_view')
def payroll():
    filters = {
        'month': request.args.get('month'),
        'year': request.args.get('year'),
        'status': request.args.get('status')
    }
    filters = {k: v for k, v in filters.items() if v}
    if filters.get('month') not in PayrollModel.VALID_MONTHS:
        filters.pop('month', None)
    if filters.get('status') not in PayrollModel.VALID_STATUSES:
        filters.pop('status', None)
    if filters.get('year'):
        try:
            filters['year'] = str(int(filters['year']))
            if int(filters['year']) < 1900 or int(filters['year']) > 9999:
                filters.pop('year')
        except ValueError:
            filters.pop('year')
    
    payroll_records = PayrollModel.get_all_payroll(filters)
    metrics = PayrollModel.get_payroll_summary_metrics(filters.get('month'), filters.get('year'))
    employees = [employee for employee in EmployeeModel.get_all_employees() if employee.get('status') == 'Active']
    
    current_year = datetime.date.today().year
    return render_template(
        'hr_payroll.html',
        payroll=payroll_records,
        metrics=metrics,
        employees=employees,
        filters=filters,
        years=range(current_year - 5, current_year + 2),
        current_year=current_year,
        current_month=datetime.date.today().strftime('%B')
    )

@employee_bp.route('/payroll/generate', methods=['POST'])
@login_required
@permission_required('Human Resources', 'can_add')
def generate_payroll():
    try:
        data = request.form
        employee_id = int(data.get('employee_id', ''))
        month = data.get('month')
        year = int(data.get('year', ''))
        base_salary = _parse_amount(data.get('base_salary'), 'Base salary')
        bonus = _parse_amount(data.get('bonus', 0), 'Allowances')
        deductions = _parse_amount(data.get('deductions', 0), 'Deductions')
        
        success, msg = PayrollModel.create_payroll_record(
            employee_id, month, year, base_salary, bonus, deductions
        )
        if success:
            AuditLogModel.log_action(
                current_user.id,
                current_user.username,
                f"Generated payroll for employee {employee_id}, {month} {year}"
            )
            flash(msg, 'success')
        else:
            flash(msg, 'danger')
    except (ValueError, TypeError) as e:
        flash(str(e), 'danger')
    except Exception:
        logger.exception("Unexpected error generating payroll")
        flash("Unable to generate payroll.", 'danger')
    return redirect(url_for('employees.payroll'))

@employee_bp.route('/payroll/status/<int:id>', methods=['POST'])
@login_required
@permission_required('Human Resources', 'can_edit')
def update_payroll_status(id):
    try:
        status = request.form.get('status')
        if status not in PayrollModel.VALID_STATUSES:
            flash("Invalid payroll status.", 'danger')
            return redirect(url_for('employees.payroll'))
        if PayrollModel.update_payroll_status(id, status):
            AuditLogModel.log_action(
                current_user.id, current_user.username, f"Updated payroll record {id} to {status}"
            )
            flash("Payroll status updated successfully", 'success')
        else:
            flash("Failed to update payroll status", 'danger')
    except Exception:
        logger.exception("Unexpected error updating payroll status")
        flash("Unable to update payroll status.", 'danger')
    return redirect(url_for('employees.payroll'))

@employee_bp.route('/payroll/payslip/<int:id>')
@login_required
@permission_required('Human Resources', 'can_view')
def view_payslip(id):
    record = PayrollModel.get_payroll_by_id(id)
    if not record:
        flash("Payslip not found.", 'danger')
        return redirect(url_for('employees.payroll'))
        
    company = CompanyModel.get_settings()
    
    # Check if PDF export requested
    if request.args.get('export') == 'pdf':
        output = ExportEngine.generate_payslip_pdf(record, company)
        return send_file(output, as_attachment=True, download_name=f"Payslip_{record['employee_name']}_{record['month']}_{record['year']}.pdf", mimetype='application/pdf')
        
    return render_template(
        'payslip_print.html', record=record, company=company, now=datetime.datetime.now()
    )

@employee_bp.route('/salary')
@login_required
@permission_required('Human Resources', 'can_view')
def salary():
    return render_template('hr_salary.html', employees=EmployeeModel.get_all_employees())

@employee_bp.route('/salary/<int:id>', methods=['POST'])
@login_required
@permission_required('Human Resources', 'can_edit')
def update_salary(id):
    try:
        salary_amount = _parse_amount(request.form.get('salary'), 'Salary')
        if not EmployeeModel.get_employee_by_id(id):
            flash("Employee not found.", "danger")
        elif EmployeeModel.update_salary(id, salary_amount):
            AuditLogModel.log_action(
                current_user.id, current_user.username, f"Updated salary for employee {id}"
            )
            flash("Salary updated.", "success")
        else:
            flash("Salary could not be updated.", "danger")
    except ValueError as e:
        flash(str(e), "danger")
    except Exception:
        logger.exception("Unexpected error updating employee salary")
        flash("Unable to update salary.", "danger")
    return redirect(url_for('employees.salary'))

@employee_bp.route('/logins')
@login_required
@permission_required('Human Resources', 'can_view')
def logins():
    from models.login_history_model import LoginHistoryModel
    history = LoginHistoryModel.get_all_history()
    return render_template('login_history.html', history=history)

@employee_bp.route('/activity')
@login_required
@permission_required('Human Resources', 'can_view')
def activity():
    from models.log_model import AuditLogModel
    logs = AuditLogModel.get_all_logs()
    return render_template('activity_logs.html', logs=logs)
