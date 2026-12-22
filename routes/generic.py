from flask import Blueprint, abort, flash, redirect, request, url_for
from flask_login import current_user, login_required
from werkzeug.exceptions import HTTPException

from database import Database
from models.generic_model import GenericModel
from models.log_model import AuditLogModel
from utils.logger import LogManager

logger = LogManager.get_logger("generic_routes")
generic_bp = Blueprint("generic", __name__)


@generic_bp.route("/generic/add/<module_id>", methods=["POST"])
@login_required
def add_generic(module_id):
    try:
        data = request.form.to_dict()
        allowed_modules = {"products_brands", "products_units", "purchases_returns"}
        if module_id not in allowed_modules and module_id != "products_adjustment":
            flash("Unknown catalog module.", "danger")
            return redirect(request.referrer)

        if module_id == "products_adjustment":
            product_name = data.get("product", "").strip()
            quantity = int(data.get("qty", 0))
            reason = data.get("reason", "").strip()
            product = Database.fetch_one(
                "SELECT id, stock_quantity FROM products WHERE name = %s AND is_active = 1 LIMIT 1",
                (product_name,),
            )
            if not product:
                flash("Product not found.", "danger")
                return redirect(request.referrer)
            if quantity == 0:
                flash("Adjustment quantity cannot be zero.", "danger")
                return redirect(request.referrer)

            conn = Database.get_connection()
            cursor = conn.cursor()
            try:
                conn.start_transaction()
                cursor.execute(
                    "SELECT stock_quantity FROM products WHERE id = %s FOR UPDATE",
                    (product["id"],),
                )
                current_stock = int(cursor.fetchone()[0])
                if current_stock + quantity < 0:
                    raise ValueError("Adjustment would make stock negative.")
                cursor.execute(
                    """
                    INSERT INTO stock_adjustments
                        (product_id, adjustment_type, quantity, reason, created_by,
                         created_by_type, approval_status)
                    VALUES (%s, %s, %s, %s, %s, %s, 'Pending')
                    """,
                    (
                        product["id"], "In" if quantity > 0 else "Out",
                        abs(quantity), reason,
                        getattr(current_user, "real_id", current_user.id),
                        "employee" if hasattr(current_user, "real_id") else "user",
                    ),
                )
                conn.commit()
                flash("Stock adjustment submitted for approval.", "success")
            except Exception as error:
                conn.rollback()
                logger.error("Stock adjustment submission failed: %s", error)
                flash("Stock adjustment failed.", "danger")
            finally:
                cursor.close()
                conn.close()
            return redirect(request.referrer)

        if GenericModel.add_record(module_id, data):
            AuditLogModel.log_action(
                current_user.id, current_user.username,
                "Added record to {}".format(module_id),
            )
            flash("Record added successfully.", "success")
        else:
            flash("Failed to add record.", "danger")
    except (TypeError, ValueError) as error:
        flash(str(error), "danger")
    except Exception as error:
        logger.error("Error in add_generic: %s", error)
        flash("The record could not be saved.", "danger")
    return redirect(request.referrer)


@generic_bp.route(
    "/generic/products_adjustment/<int:adjustment_id>/approve",
    methods=["POST"],
    endpoint="approve_adjustment",
)
@login_required
def approve_adjustment(adjustment_id):
    approver_id = getattr(current_user, "real_id", current_user.id)
    conn = Database.get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        conn.autocommit = False
        cursor.execute(
            "SELECT * FROM stock_adjustments WHERE id = %s FOR UPDATE",
            (adjustment_id,),
        )
        adjustment = cursor.fetchone()
        if not adjustment:
            conn.rollback()
            abort(404)
        if adjustment.get("approval_status") != "Pending":
            conn.rollback()
            flash("Only pending adjustments can be approved.", "danger")
            return redirect(request.referrer or url_for("products.adjustment"))
        approver_type = "employee" if hasattr(current_user, "real_id") else "user"
        self_approval = (
            str(adjustment.get("created_by")) == str(approver_id)
            and adjustment.get("created_by_type", "user") == approver_type
        )
        if self_approval and not getattr(current_user, "is_protected_admin", False):
            conn.rollback()
            flash("A different user must approve this adjustment.", "danger")
            return redirect(request.referrer or url_for("products.adjustment"))

        quantity = int(adjustment["quantity"])
        delta = quantity if adjustment["adjustment_type"] == "In" else -quantity
        cursor.execute(
            "SELECT stock_quantity FROM products WHERE id = %s FOR UPDATE",
            (adjustment["product_id"],),
        )
        product = cursor.fetchone()
        if not product:
            conn.rollback()
            abort(404)
        if int(product["stock_quantity"]) + delta < 0:
            conn.rollback()
            flash("Adjustment would make stock negative.", "danger")
            return redirect(request.referrer or url_for("products.adjustment"))

        cursor.execute(
            "UPDATE products SET stock_quantity = stock_quantity + %s WHERE id = %s",
            (delta, adjustment["product_id"]),
        )
        cursor.execute(
            "UPDATE inventory SET current_stock = current_stock + %s WHERE product_id = %s",
            (delta, adjustment["product_id"]),
        )
        cursor.execute(
            """
            INSERT INTO stock_history
                (product_id, transaction_type, quantity, reason, user_id)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                adjustment["product_id"], "Stock In" if delta > 0 else "Stock Out",
                quantity, adjustment.get("reason") or "Approved stock adjustment",
                approver_id,
            ),
        )
        cursor.execute(
            """
            UPDATE stock_adjustments
            SET approval_status = 'Approved', approved_by = %s,
                approved_by_type = %s, approved_at = NOW()
            WHERE id = %s
            """,
            (approver_id, approver_type, adjustment_id),
        )
        conn.commit()
        logged = AuditLogModel.log_action(
            approver_id, current_user.username,
            "Approved stock adjustment #{}{}".format(
                adjustment_id,
                " (self-approved by protected Admin)" if
                self_approval and getattr(current_user, "is_protected_admin", False) else "",
            ),
        )
        flash(
            "Stock adjustment approved."
            if logged else
            "Stock adjustment approved, but the audit log could not be written.",
            "success" if logged else "warning",
        )
        return redirect(request.referrer or url_for("products.adjustment"))
    except HTTPException:
        raise
    except Exception as error:
        conn.rollback()
        logger.error("Stock adjustment approval failed for %s: %s", adjustment_id, error)
        flash("Stock adjustment approval failed.", "danger")
        return redirect(request.referrer or url_for("products.adjustment"))
    finally:
        cursor.close()
        conn.close()


@generic_bp.route("/generic/delete/<module_id>/<int:id>", methods=["POST"])
@login_required
def delete_generic(module_id, id):
    if module_id == "products_adjustment":
        return {"success": False, "message": "Stock adjustments cannot be deleted."}, 405
    try:
        record = GenericModel.get_record(id)
        if not record or record.get("module_name") != module_id:
            flash("Record does not belong to this module.", "danger")
            return redirect(request.referrer)
        if GenericModel.delete_record(id):
            AuditLogModel.log_action(
                current_user.id, current_user.username,
                "Deleted record {} from {}".format(id, module_id),
            )
            flash("Record deleted successfully.", "success")
        else:
            flash("Failed to delete record.", "danger")
    except Exception as error:
        logger.error("Error in delete_generic: %s", error)
        flash("The record could not be deleted.", "danger")
    return redirect(request.referrer)


@generic_bp.route("/generic/settings/<module_id>", methods=["POST"])
@login_required
def update_generic_settings(module_id):
    try:
        data = request.form.to_dict()
        if GenericModel.update_settings(module_id, data):
            flash("Settings updated successfully.", "success")
        else:
            flash("Failed to update settings.", "danger")
    except Exception as error:
        logger.error("Error in update_generic_settings: %s", error)
        flash("Settings could not be updated.", "danger")
    return redirect(request.referrer)
