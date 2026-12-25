from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from models.log_model import AuditLogModel
from models.tenant_model import TenantModel
from utils.decorators import permission_required
from utils.logger import LogManager
from utils.tenant import current_company_id

logger = LogManager.get_logger("branches_route")
branches_bp = Blueprint("branches", __name__)


@branches_bp.route("/")
@login_required
@permission_required("Company Profile", "can_view")
def index():
    cid = current_company_id()
    company = TenantModel.get_company_by_id(cid)
    branches = TenantModel.get_branches(cid, active_only=False)
    migrated = TenantModel._has_table("branches")
    return render_template(
        "branches.html",
        company_info=company,
        branches=branches,
        migrated=migrated,
    )


@branches_bp.route("/add", methods=["POST"])
@login_required
@permission_required("Company Profile", "can_edit")
def add():
    cid = current_company_id()
    try:
        branch_id = TenantModel.create_branch(
            company_id=cid,
            branch_name=request.form.get("branch_name", ""),
            branch_code=request.form.get("branch_code", ""),
            city=request.form.get("city", ""),
            state=request.form.get("state", ""),
            address=request.form.get("address", ""),
            phone=request.form.get("phone", ""),
            gst_number=request.form.get("gst_number", ""),
            is_head_office=request.form.get("is_head_office") == "on",
        )
        AuditLogModel.log_action(
            getattr(current_user, "real_id", current_user.id),
            current_user.username,
            f"Added branch '{request.form.get('branch_name', '').strip()}' (ID {branch_id})",
        )
        flash("Branch added successfully.", "success")
    except ValueError as err:
        flash(str(err), "warning")
    except Exception as err:
        logger.error("Failed adding branch: %s", err)
        flash("Could not create branch.", "danger")
    return redirect(url_for("branches.index"))


@branches_bp.route("/<int:branch_id>/edit", methods=["POST"])
@login_required
@permission_required("Company Profile", "can_edit")
def edit(branch_id):
    cid = current_company_id()
    try:
        TenantModel.update_branch(
            branch_id=branch_id,
            company_id=cid,
            branch_name=request.form.get("branch_name", ""),
            city=request.form.get("city", ""),
            state=request.form.get("state", ""),
            address=request.form.get("address", ""),
            phone=request.form.get("phone", ""),
            gst_number=request.form.get("gst_number", ""),
            status=request.form.get("status", "Active"),
            is_head_office=request.form.get("is_head_office") == "on",
        )
        AuditLogModel.log_action(
            getattr(current_user, "real_id", current_user.id),
            current_user.username,
            f"Updated branch ID {branch_id}",
        )
        flash("Branch updated successfully.", "success")
    except ValueError as err:
        flash(str(err), "warning")
    except Exception as err:
        logger.error("Failed updating branch %s: %s", branch_id, err)
        flash("Could not update branch.", "danger")
    return redirect(url_for("branches.index"))
