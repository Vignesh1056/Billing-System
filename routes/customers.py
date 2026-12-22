from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify
from flask_login import login_required
from models.customer_model import CustomerModel
from models.notification_model import NotificationModel
from utils.logger import LogManager

logger = LogManager.get_logger("customers_route")
customers_bp = Blueprint('customers', __name__)

from utils.decorators import permission_required

@customers_bp.route('/')
@login_required
def index():
    customers = CustomerModel.get_all_customers()
    return render_template('customers.html', customers=customers)

@customers_bp.route('/add', methods=['POST'])
@login_required
def add():
    name = request.form.get('name')
    phone = request.form.get('phone')
    email = request.form.get('email')
    address = request.form.get('address')
    gst_number = request.form.get('gst_number')

    try:
        CustomerModel.create_customer(
            name=name,
            phone=phone,
            email=email,
            address=address,
            gst_number=gst_number
        )
        NotificationModel.create_for_admins(
            title="Customer Added",
            message=f"New customer '{name}' has been added.",
            type="info",
            icon="fas fa-user-plus",
            action_url="/customers"
        )
        flash('Customer added successfully!', 'success')
    except Exception as e:
        logger.error(f"Error adding customer: {e}")
        flash('Failed to add customer. Check for duplicate phone/email.', 'danger')

    return redirect(url_for('customers.index'))

@customers_bp.route('/edit/<int:customer_id>', methods=['POST'])
@login_required
def edit(customer_id):
    name = request.form.get('name')
    phone = request.form.get('phone')
    email = request.form.get('email')
    address = request.form.get('address')
    gst_number = request.form.get('gst_number')

    try:
        existing = CustomerModel.get_customer_by_id(customer_id)
        balance = existing['balance'] if existing else 0.00
        
        CustomerModel.update_customer(
            customer_id=customer_id,
            name=name,
            phone=phone,
            email=email,
            address=address,
            gst_number=gst_number,
            balance=balance
        )
        flash('Customer updated successfully!', 'success')
    except Exception as e:
        logger.error(f"Error updating customer: {e}")
        flash('Failed to update customer.', 'danger')

    return redirect(url_for('customers.index'))

@customers_bp.route('/delete/<int:customer_id>', methods=['POST'])
@login_required
def delete(customer_id):
    try:
        CustomerModel.delete_customer(customer_id)
        return jsonify({"success": True, "message": "Customer deleted successfully."})
    except Exception as e:
        logger.error(f"Error deleting customer: {e}")
        return jsonify({"success": False, "message": "Failed to delete customer."}), 500

@customers_bp.route('/quick_add', methods=['POST'])
@login_required
def quick_add():
    data = request.get_json()
    name = data.get('name')
    phone = data.get('phone')
    email = data.get('email', '')
    address = data.get('address', '')
    gst_number = data.get('gst_number', '')
    
    if not name or not phone:
        return jsonify({'success': False, 'message': 'Name and Mobile Number are required.'})
        
    try:
        from database import Database
        query = 'INSERT INTO customers (name, phone, email, address, gst_number) VALUES (%s, %s, %s, %s, %s)'
        customer_id = Database.execute_query(query, (name, phone, email, address, gst_number))
        return jsonify({'success': True, 'customer': {'id': customer_id, 'name': name, 'phone': phone}})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@customers_bp.route('/ledger')
@login_required
@permission_required('Sales & CRM', 'can_view')
def ledger():
        from models.generic_model import GenericModel
        records = GenericModel.get_all_records('customers_ledger')
        return render_template('generic_crud.html', module_title='Customer Ledger', module_id='customers_ledger', fields=[{'name': 'customer', 'label': 'Customer', 'type': 'text'}, {'name': 'details', 'label': 'Details', 'type': 'textarea'}], records=records)
