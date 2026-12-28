import datetime
import secrets

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from database import Database
from models.log_model import AuditLogModel
from models.tenant_model import TenantModel
from models.user_model import UserModel
from utils.logger import LogManager

logger = LogManager.get_logger("superadmin_route")
superadmin_bp = Blueprint("superadmin", __name__)


@superadmin_bp.before_request
@login_required
def enforce_super_admin():
    if getattr(current_user, "is_developer", False):
        abort(403)
    if not getattr(current_user, "is_super_admin", False):
        abort(403)


@superadmin_bp.route("/")
def dashboard():
    return redirect(url_for("superadmin.admins"))


@superadmin_bp.route("/admins")
def admins():
    admin_accounts = UserModel.get_admin_accounts() or []
    admin_role = UserModel.get_admin_role()
    companies = TenantModel.get_companies()
    return render_template(
        "superadmin_admins.html",
        admins=admin_accounts,
        admin_role=admin_role,
        companies=companies,
        now=datetime.datetime.now(),
    )


@superadmin_bp.route("/admins/create", methods=["POST"])
def create_admin():
    admin_role = UserModel.get_admin_role()
    if not admin_role:
        flash("Admin role is missing in the database.", "danger")
        return redirect(url_for("superadmin.admins"))

    username = (request.form.get("username") or "").strip()
    name = (request.form.get("name") or "").strip()
    email = (request.form.get("email") or "").strip() or None
    phone = (request.form.get("phone") or "").strip() or None
    password = request.form.get("password") or ""
    company_id_raw = (request.form.get("company_id") or "").strip()
    company_id = int(company_id_raw) if company_id_raw.isdigit() else None

    if len(username) < 3:
        flash("Username must be at least 3 characters.", "danger")
        return redirect(url_for("superadmin.admins"))
    if len(password) < 8:
        flash("Password must be at least 8 characters.", "danger")
        return redirect(url_for("superadmin.admins"))
    from models.employee_model import EmployeeModel
    if UserModel.get_user_by_username(username) or EmployeeModel.get_employee_by_username(username):
        flash(f"Username '{username}' is already taken.", "warning")
        return redirect(url_for("superadmin.admins"))
    if company_id is not None and TenantModel._has_table("companies"):
        if not TenantModel.get_company_by_id(company_id):
            flash("Selected company does not exist.", "danger")
            return redirect(url_for("superadmin.admins"))

    user_id = UserModel.create_user(
        username=username,
        password=password,
        role_id=admin_role["id"],
        email=email,
        phone=phone,
        question="Assigned by Super Admin",
        answer=secrets.token_hex(16),
        company_id=company_id,
    )
    if not user_id:
        flash("Could not create Admin account.", "danger")
        return redirect(url_for("superadmin.admins"))

    if name:
        Database.execute_query("UPDATE users SET name = %s WHERE id = %s", (name, user_id))

    AuditLogModel.log_action(
        current_user.id,
        current_user.username,
        f"Created Admin account '{username}' (ID {user_id})",
        actor_type="super_admin",
    )
    flash(f"Admin account '{username}' created successfully.", "success")
    return redirect(url_for("superadmin.admins"))


@superadmin_bp.route("/admins/<int:admin_id>/update", methods=["POST"])
def update_admin(admin_id):
    name = (request.form.get("name") or "").strip() or None
    email = (request.form.get("email") or "").strip() or None
    phone = (request.form.get("phone") or "").strip() or None
    status = (request.form.get("status") or "Active").strip()

    try:
        target = UserModel.get_user_by_id(admin_id)
        if not target:
            raise ValueError("Admin account not found.")
        UserModel.update_admin_account(admin_id, name, email, phone, status)
        AuditLogModel.log_action(
            current_user.id,
            current_user.username,
            f"Updated Admin '{target['username']}' (status={status})",
            actor_type="super_admin",
        )
        flash(f"Updated Admin account '{target['username']}'.", "success")
    except ValueError as err:
        flash(str(err), "warning")
    except Exception as err:
        logger.error("Failed updating admin %s: %s", admin_id, err)
        flash("Could not update Admin account.", "danger")
    return redirect(url_for("superadmin.admins"))


@superadmin_bp.route("/admins/<int:admin_id>/status", methods=["POST"])
def toggle_admin_status(admin_id):
    new_status = (request.form.get("status") or "").strip()
    if new_status not in ("Active", "Suspended", "Inactive"):
        flash("Invalid status value.", "danger")
        return redirect(url_for("superadmin.admins"))
    try:
        target = UserModel.get_user_by_id(admin_id)
        if not target:
            raise ValueError("Admin account not found.")
        UserModel.update_admin_account(
            admin_id, target.get("name"), target.get("email"), target.get("phone"), new_status
        )
        AuditLogModel.log_action(
            current_user.id,
            current_user.username,
            f"Set Admin '{target['username']}' status to {new_status}",
            actor_type="super_admin",
        )
        flash(f"Admin '{target['username']}' marked as {new_status}.", "success")
    except ValueError as err:
        flash(str(err), "warning")
    except Exception as err:
        logger.error("Failed toggling status for admin %s: %s", admin_id, err)
        flash("Could not update Admin status.", "danger")
    return redirect(url_for("superadmin.admins"))


@superadmin_bp.route("/admins/<int:admin_id>/unlock", methods=["POST"])
def unlock_admin(admin_id):
    target = UserModel.get_user_by_id(admin_id)
    if not target or UserModel.is_super_admin_role(target.get("role_id")):
        flash("Admin account not found.", "warning")
        return redirect(url_for("superadmin.admins"))

    Database.execute_query(
        "UPDATE users SET failed_attempts = 0, lock_expiry = NULL WHERE id = %s",
        (admin_id,),
    )
    AuditLogModel.log_action(
        current_user.id,
        current_user.username,
        f"Unlocked Admin account '{target['username']}'",
        actor_type="super_admin",
    )
    flash(f"Unlocked '{target['username']}'.", "success")
    return redirect(url_for("superadmin.admins"))


@superadmin_bp.route("/admins/<int:admin_id>/reset-password", methods=["POST"])
def reset_admin_password(admin_id):
    new_password = request.form.get("new_password") or ""
    try:
        target = UserModel.get_user_by_id(admin_id)
        if not target:
            raise ValueError("Admin account not found.")
        UserModel.reset_user_password_admin(admin_id, new_password)
        AuditLogModel.log_action(
            current_user.id,
            current_user.username,
            f"Reset password for Admin '{target['username']}'",
            actor_type="super_admin",
        )
        flash(f"Password reset for '{target['username']}'.", "success")
    except ValueError as err:
        flash(str(err), "warning")
    except Exception as err:
        logger.error("Failed resetting admin password %s: %s", admin_id, err)
        flash("Could not reset password.", "danger")
    return redirect(url_for("superadmin.admins"))


@superadmin_bp.route("/companies")
def companies():
    migrated = TenantModel._has_table("companies") and TenantModel._has_table("branches")
    company_rows = TenantModel.get_companies_with_counts() if migrated else []
    stats = {
        "total_companies": len(company_rows),
        "active_companies": sum(1 for c in company_rows if c.get("status") == "Active"),
        "total_branches": sum(int(c.get("branch_count") or 0) for c in company_rows),
        "total_admins": sum(int(c.get("admin_count") or 0) for c in company_rows),
    }
    return render_template(
        "superadmin_companies.html",
        companies=company_rows,
        stats=stats,
        migrated=migrated,
    )


@superadmin_bp.route("/companies/create", methods=["POST"])
def create_company():
    if not (TenantModel._has_table("companies") and TenantModel._has_table("branches")):
        flash("Run run_migrations_multitenant.py first to enable multi-company management.", "warning")
        return redirect(url_for("superadmin.companies"))

    try:
        company_id, hq_branch_id, admin_user_id = TenantModel.onboard_company(
            company_name=request.form.get("company_name"),
            company_code=request.form.get("company_code"),
            gst_number=request.form.get("gst_number"),
            phone=request.form.get("phone"),
            email=request.form.get("email"),
            hq_branch_name=request.form.get("hq_branch_name") or "Head Office",
            city=request.form.get("city"),
            state=request.form.get("state"),
            address=request.form.get("address"),
            admin_username=request.form.get("admin_username"),
            admin_name=request.form.get("admin_name"),
            admin_email=request.form.get("admin_email"),
            admin_phone=request.form.get("admin_phone"),
            admin_password=request.form.get("admin_password"),
        )
        cname = (request.form.get("company_name") or "").strip()
        msg = f"Onboarded company '{cname}' (ID {company_id}, HQ branch {hq_branch_id}"
        if admin_user_id:
            msg += f", Admin user ID {admin_user_id}"
        msg += ")"
        AuditLogModel.log_action(current_user.id, current_user.username, msg, actor_type="super_admin")
        flash(f"Company '{cname}' created successfully.", "success")
    except ValueError as err:
        flash(str(err), "warning")
    except Exception as err:
        logger.error("Failed onboarding company: %s", err)
        flash("Could not create company. Please check logs for details.", "danger")
    return redirect(url_for("superadmin.companies"))


@superadmin_bp.route("/companies/<int:company_id>/update", methods=["POST"])
def update_company(company_id):
    if not TenantModel._has_table("companies"):
        flash("Multi-company tables are not migrated yet.", "warning")
        return redirect(url_for("superadmin.companies"))
    try:
        TenantModel.update_company(
            company_id=company_id,
            company_name=request.form.get("company_name"),
            gst_number=request.form.get("gst_number"),
            phone=request.form.get("phone"),
            email=request.form.get("email"),
            status=(request.form.get("status") or "Active").strip(),
        )
        cname = (request.form.get("company_name") or "").strip()
        AuditLogModel.log_action(
            current_user.id,
            current_user.username,
            f"Updated company '{cname}' (ID {company_id}, status={request.form.get('status') or 'Active'})",
            actor_type="super_admin",
        )
        flash(f"Updated company '{cname}'.", "success")
    except ValueError as err:
        flash(str(err), "warning")
    except Exception as err:
        logger.error("Failed updating company %s: %s", company_id, err)
        flash("Could not update company.", "danger")
    return redirect(url_for("superadmin.companies"))


@superadmin_bp.route("/audit")
def audit():
    filters = {
        "actor_type": (request.args.get("actor_type") or "").strip(),
        "username": (request.args.get("username") or "").strip(),
        "keyword": (request.args.get("keyword") or "").strip(),
        "start_date": (request.args.get("start_date") or "").strip(),
        "end_date": (request.args.get("end_date") or "").strip(),
    }
    logs = AuditLogModel.get_filtered_logs(
        actor_type=filters["actor_type"] or None,
        username=filters["username"] or None,
        keyword=filters["keyword"] or None,
        start_date=filters["start_date"] or None,
        end_date=filters["end_date"] or None,
        limit=300,
    )
    return render_template("superadmin_audit.html", logs=logs, filters=filters)
