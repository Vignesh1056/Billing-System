from flask import Blueprint, abort, flash, redirect, request, url_for
from flask_login import current_user, login_required
from werkzeug.exceptions import HTTPException

from database import Database
from models.generic_model import GenericModel
from models.log_model import AuditLogModel
from utils.logger import LogManager

logger = LogManager.get_logger("generic_routes")
generic_bp = Blueprint("generic", __name__)

EDITABLE_MODULES = {"products_brands", "products_units", "purchases_returns", "billing_quotations"}


def _safe_actor_id():
    raw = getattr(current_user, "real_id", current_user.get_id())
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _table_columns(table_name):
    rows = Database.fetch_all(f"SHOW COLUMNS FROM `{table_name}`")
    return {r["Field"] for r in rows if "Field" in r}


@generic_bp.route("/generic/add/<module_id>", methods=["POST"])
@login_required
def add_generic(module_id):
    fallback = request.referrer or url_for("dashboard.index")
    try:
        data = request.form.to_dict()
        data.pop("csrf_token", None)
        allowed_modules = EDITABLE_MODULES
        if module_id not in allowed_modules and module_id != "products_adjustment":
            flash("Unknown catalog module.", "danger")
            return redirect(fallback)

        if module_id == "products_adjustment":
            from utils.tenant import scoped_where_sql, stamp_insert_tenant
            product_id_raw = (data.get("product_id") or "").strip()
            product_name = (data.get("product") or "").strip()
            qty_raw = (data.get("qty") or "").strip()
            if not qty_raw:
                raise ValueError("Adjustment quantity is required.")
            quantity = int(qty_raw)
            reason = (data.get("reason") or "").strip()

            ptc, ptp = scoped_where_sql("products")
            product = None
            if product_id_raw.isdigit():
                product = Database.fetch_one(
                    f"SELECT id, name, stock_quantity FROM products WHERE id = %s AND COALESCE(is_active, 1) = 1{ptc} LIMIT 1",
                    (int(product_id_raw), *ptp),
                )
            elif product_name:
                product = Database.fetch_one(
                    f"SELECT id, name, stock_quantity FROM products WHERE LOWER(name) = LOWER(%s) AND COALESCE(is_active, 1) = 1{ptc} LIMIT 1",
                    (product_name, *ptp),
                )
            if not product:
                flash("Product not found. Select a valid product from the list.", "danger")
                return redirect(fallback)
            if quantity == 0:
                flash("Adjustment quantity cannot be zero.", "danger")
                return redirect(fallback)

            cols = _table_columns("stock_adjustments")
            conn = Database.get_connection()
            cursor = conn.cursor()
            try:
                conn.start_transaction()
                cursor.execute(
                    f"SELECT stock_quantity FROM products WHERE id = %s{ptc} FOR UPDATE",
                    (product["id"], *ptp),
                )
                row = cursor.fetchone()
                if not row:
                    raise ValueError("Product not found.")
                current_stock = int(row[0] or 0)
                if current_stock + quantity < 0:
                    raise ValueError(
                        f"Adjustment would make stock negative (current stock: {current_stock})."
                    )

                insert_cols = ["product_id", "adjustment_type", "quantity", "reason"]
                insert_vals = [product["id"], "In" if quantity > 0 else "Out", abs(quantity), reason or None]
                actor_id = _safe_actor_id()
                if "created_by" in cols:
                    insert_cols.append("created_by")
                    insert_vals.append(actor_id)
                if "created_by_type" in cols:
                    insert_cols.append("created_by_type")
                    insert_vals.append("employee" if hasattr(current_user, "real_id") else "user")
                if "approval_status" in cols:
                    insert_cols.append("approval_status")
                    insert_vals.append("Pending")

                insert_cols, insert_vals = stamp_insert_tenant(
                    "stock_adjustments", insert_cols, insert_vals, include_branch=True
                )
                placeholders = ", ".join(["%s"] * len(insert_cols))
                col_sql = ", ".join(f"`{c}`" for c in insert_cols)
                cursor.execute(
                    f"INSERT INTO stock_adjustments ({col_sql}) VALUES ({placeholders})",
                    tuple(insert_vals),
                )
                conn.commit()
                if "approval_status" in cols:
                    flash("Stock adjustment submitted for approval.", "success")
                else:
                    flash("Stock adjustment saved.", "success")
            except ValueError as error:
                conn.rollback()
                flash(str(error), "danger")
            except Exception as error:
                conn.rollback()
                logger.error("Stock adjustment submission failed: %s", error)
                flash(f"Stock adjustment failed: {error}", "danger")
            finally:
                cursor.close()
                conn.close()
            return redirect(fallback)

        if GenericModel.add_record(module_id, data):
            AuditLogModel.log_action(
                _safe_actor_id(), current_user.username,
                f"Added record to {module_id}",
            )
            flash("Record added successfully.", "success")
        else:
            flash("Failed to add record.", "danger")
    except (TypeError, ValueError) as error:
        flash(str(error), "danger")
    except Exception as error:
        logger.error("Error in add_generic: %s", error)
        flash("The record could not be saved.", "danger")
    return redirect(fallback)


@generic_bp.route("/generic/edit/<module_id>/<int:id>", methods=["POST"])
@login_required
def edit_generic(module_id, id):
    fallback = request.referrer or url_for("dashboard.index")
    if module_id not in EDITABLE_MODULES:
        flash("Editing is not supported for this module.", "danger")
        return redirect(fallback)
    try:
        record = GenericModel.get_record(id)
        if not record or record.get("module_name") != module_id:
            flash("Record not found.", "danger")
            return redirect(fallback)

        data = request.form.to_dict()
        data.pop("csrf_token", None)
        merged = dict(record.get("data") or {})
        merged.update(data)
        if GenericModel.update_record(id, merged):
            AuditLogModel.log_action(
                _safe_actor_id(), current_user.username,
                f"Updated record {id} in {module_id}",
            )
            flash("Record updated successfully.", "success")
        else:
            flash("Failed to update record.", "danger")
    except Exception as error:
        logger.error("Error in edit_generic: %s", error)
        flash("The record could not be updated.", "danger")
    return redirect(fallback)


@generic_bp.route(
    "/generic/products_adjustment/<int:adjustment_id>/approve",
    methods=["POST"],
    endpoint="approve_adjustment",
)
@login_required
def approve_adjustment(adjustment_id):
    from utils.tenant import scoped_where_sql, stamp_insert_tenant
    approver_id = _safe_actor_id()
    fallback = request.referrer or url_for("products.adjustment")
    tc, tp = scoped_where_sql("stock_adjustments", include_branch=True)
    ptc, ptp = scoped_where_sql("products")
    itc, itp = scoped_where_sql("inventory", include_branch=True)
    conn = Database.get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        conn.autocommit = False
        cursor.execute(
            f"SELECT * FROM stock_adjustments WHERE id = %s{tc} FOR UPDATE",
            (adjustment_id, *tp),
        )
        adjustment = cursor.fetchone()
        if not adjustment:
            conn.rollback()
            abort(404)
        if adjustment.get("approval_status", "Pending") != "Pending":
            conn.rollback()
            flash("Only pending adjustments can be approved.", "danger")
            return redirect(fallback)
        approver_type = "employee" if hasattr(current_user, "real_id") else "user"
        self_approval = (
            str(adjustment.get("created_by")) == str(approver_id)
            and adjustment.get("created_by_type", "user") == approver_type
        )
        if self_approval and not getattr(current_user, "is_protected_admin", False):
            conn.rollback()
            flash("A different user must approve this adjustment.", "danger")
            return redirect(fallback)

        quantity = int(adjustment["quantity"])
        delta = quantity if adjustment["adjustment_type"] == "In" else -quantity
        cursor.execute(
            f"SELECT stock_quantity FROM products WHERE id = %s{ptc} FOR UPDATE",
            (adjustment["product_id"], *ptp),
        )
        product = cursor.fetchone()
        if not product:
            conn.rollback()
            abort(404)
        if int(product["stock_quantity"]) + delta < 0:
            conn.rollback()
            flash("Adjustment would make stock negative.", "danger")
            return redirect(fallback)

        cursor.execute(
            f"UPDATE products SET stock_quantity = stock_quantity + %s WHERE id = %s{ptc}",
            (delta, adjustment["product_id"], *ptp),
        )
        cursor.execute(
            f"UPDATE inventory SET current_stock = current_stock + %s WHERE product_id = %s{itc}",
            (delta, adjustment["product_id"], *itp),
        )
        sh_cols, sh_vals = stamp_insert_tenant(
            "stock_history",
            ["product_id", "transaction_type", "quantity", "reason", "user_id"],
            [
                adjustment["product_id"], "Stock In" if delta > 0 else "Stock Out",
                quantity, adjustment.get("reason") or "Approved stock adjustment",
                approver_id if not hasattr(current_user, "real_id") else None,
            ],
            include_branch=True,
        )
        cursor.execute(
            f"INSERT INTO stock_history ({', '.join(f'`{c}`' for c in sh_cols)}) VALUES ({', '.join(['%s'] * len(sh_cols))})",
            tuple(sh_vals),
        )
        cols = _table_columns("stock_adjustments")
        if "approval_status" in cols:
            cursor.execute(
                f"""
                UPDATE stock_adjustments
                SET approval_status = 'Approved', approved_by = %s,
                    approved_by_type = %s, approved_at = NOW()
                WHERE id = %s{tc}
                """,
                (approver_id, approver_type, adjustment_id, *tp),
            )
        conn.commit()
        AuditLogModel.log_action(
            approver_id if not hasattr(current_user, "real_id") else None,
            current_user.username,
            f"Approved stock adjustment #{adjustment_id}",
        )
        flash("Stock adjustment approved.", "success")
        return redirect(fallback)
    except HTTPException:
        raise
    except Exception as error:
        conn.rollback()
        logger.error("Stock adjustment approval failed for %s: %s", adjustment_id, error)
        flash("Stock adjustment approval failed.", "danger")
        return redirect(fallback)
    finally:
        cursor.close()
        try:
            conn.autocommit = True
        except Exception:
            pass
        conn.close()


@generic_bp.route("/generic/delete/<module_id>/<int:id>", methods=["POST"])
@login_required
def delete_generic(module_id, id):
    fallback = request.referrer or url_for("dashboard.index")
    if module_id == "products_adjustment":
        return {"success": False, "message": "Stock adjustments cannot be deleted."}, 405
    try:
        record = GenericModel.get_record(id)
        if not record or record.get("module_name") != module_id:
            flash("Record does not belong to this module.", "danger")
            return redirect(fallback)
        if GenericModel.delete_record(id):
            AuditLogModel.log_action(
                _safe_actor_id(), current_user.username,
                f"Deleted record {id} from {module_id}",
            )
            flash("Record deleted successfully.", "success")
        else:
            flash("Failed to delete record.", "danger")
    except Exception as error:
        logger.error("Error in delete_generic: %s", error)
        flash("The record could not be deleted.", "danger")
    return redirect(fallback)


@generic_bp.route("/generic/settings/<module_id>", methods=["POST"])
@login_required
def update_generic_settings(module_id):
    fallback = request.referrer or url_for("settings.index")
    try:
        data = request.form.to_dict()
        data.pop("csrf_token", None)
        if GenericModel.update_settings(module_id, data):
            flash("Settings updated successfully.", "success")
        else:
            flash("Failed to update settings.", "danger")
    except Exception as error:
        logger.error("Error in update_generic_settings: %s", error)
        flash("Settings could not be updated.", "danger")
    return redirect(fallback)
