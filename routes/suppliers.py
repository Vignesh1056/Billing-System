from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify
from flask_login import login_required
from models.supplier_model import SupplierModel
from models.notification_model import NotificationModel
from utils.logger import LogManager

logger = LogManager.get_logger("suppliers_route")
suppliers_bp = Blueprint('suppliers', __name__)

from utils.decorators import permission_required

@suppliers_bp.route('/')
@login_required
def index():
    suppliers = SupplierModel.get_all_suppliers()
    return render_template('suppliers.html', suppliers=suppliers)

@suppliers_bp.route('/add', methods=['POST'])
@login_required
def add():
    name = request.form.get('name')
    contact_person = request.form.get('contact_person')
    phone = request.form.get('phone')
    email = request.form.get('email')
    address = request.form.get('address')
    gst_number = request.form.get('gst_number')

    try:
        SupplierModel.create_supplier(
            name=name,
            contact_person=contact_person,
            phone=phone,
            email=email,
            address=address,
            gst_number=gst_number
        )
        NotificationModel.create_for_admins(
            title="Supplier Added",
            message=f"New supplier '{name}' has been added.",
            type="info",
            icon="fas fa-truck",
            action_url="/suppliers"
        )
        flash('Supplier added successfully!', 'success')
    except Exception as e:
        logger.error(f"Error adding supplier: {e}")
        flash('Failed to add supplier. Check for duplicate phone/email.', 'danger')

    return redirect(url_for('suppliers.index'))

@suppliers_bp.route('/quick_add', methods=['POST'])
@login_required
def quick_add():
    data = request.get_json()
    name = data.get('name')
    phone = data.get('phone')
    email = data.get('email', '')
    address = data.get('address', '')
    gstin = data.get('gstin', '')

    if not name or not phone:
        return jsonify({"status": "error", "message": "Name and phone are required"}), 400

    try:
        supplier_id = SupplierModel.create_supplier(
            name=name,
            contact_person='',
            phone=phone,
            email=email,
            address=address,
            gst_number=gstin
        )
        if supplier_id:
            return jsonify({
                "status": "success",
                "supplier": {
                    "id": supplier_id,
                    "name": name,
                    "phone": phone
                }
            })
        else:
            return jsonify({"status": "error", "message": "Failed to add supplier"}), 400
    except Exception as e:
        logger.error(f"Error quick adding supplier: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500

@suppliers_bp.route('/edit/<int:supplier_id>', methods=['POST'])
@login_required
def edit(supplier_id):
    name = request.form.get('name')
    contact_person = request.form.get('contact_person')
    phone = request.form.get('phone')
    email = request.form.get('email')
    address = request.form.get('address')
    gst_number = request.form.get('gst_number')

    try:
        SupplierModel.update_supplier(
            supplier_id=supplier_id,
            name=name,
            contact_person=contact_person,
            phone=phone,
            email=email,
            address=address,
            gst_number=gst_number
        )
        flash('Supplier updated successfully!', 'success')
    except Exception as e:
        logger.error(f"Error updating supplier: {e}")
        flash('Failed to update supplier.', 'danger')

    return redirect(url_for('suppliers.index'))

@suppliers_bp.route('/delete/<int:supplier_id>', methods=['POST'])
@login_required
def delete(supplier_id):
    try:
        SupplierModel.delete_supplier(supplier_id)
        return jsonify({"success": True, "message": "Supplier deleted successfully."})
    except Exception as e:
        logger.error(f"Error deleting supplier: {e}")
        return jsonify({"success": False, "message": "Failed to delete supplier."}), 500
