from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify
from flask_login import login_required, current_user
from models.product_model import ProductModel
from models.supplier_model import SupplierModel
from models.purchase_model import PurchaseModel
from models.notification_model import NotificationModel
from utils.logger import LogManager
from app import csrf

logger = LogManager.get_logger("purchases_route")
purchases_bp = Blueprint('purchases', __name__)

from utils.decorators import permission_required

@purchases_bp.route('/')
@login_required
def index():
    suppliers = SupplierModel.get_all_suppliers()
    purchase_no = PurchaseModel.get_next_purchase_number()
    pending_approvals = (
        PurchaseModel.get_pending_approvals()
        if current_user.has_permission("Purchases", "can_approve") else []
    )
    return render_template(
        'purchases.html', suppliers=suppliers, purchase_no=purchase_no,
        pending_approvals=pending_approvals,
    )

@purchases_bp.route('/search_product', methods=['GET'])
@login_required
def search_product():
    query = request.args.get('q', '').strip()
    if not query:
        return jsonify([])
        
    products = ProductModel.get_all_products(filters={'search': query})
    return jsonify(products)

@purchases_bp.route('/save_purchase', methods=['POST'])
@csrf.exempt
@login_required
def save_purchase():
    try:
        data = request.get_json()
        
        supplier_id = data.get('supplier_id')
        payment_status = data.get('payment_status', 'Paid')
        amount_paid = float(data.get('amount_paid', 0))
        items = data.get('items', [])
        
        if not items:
            return jsonify({"success": False, "message": "Cart is empty"})
            
        if not supplier_id:
            return jsonify({"success": False, "message": "Supplier is required"})
            
        subtotal = 0.0
        tax_amount = 0.0
        
        formatted_items = []
        for item in items:
            item_qty = int(item['qty'])
            item_price = float(item['price'])
            item_tax_pct = float(item.get('gst', 0.0))
            if item_qty <= 0:
                return jsonify({"success": False, "message": "Purchase quantity must be greater than zero"}), 400
            if item_price < 0 or item_tax_pct < 0:
                return jsonify({"success": False, "message": "Purchase price or GST cannot be negative"}), 400
            product = ProductModel.get_product_by_id(item['id'])
            if not product:
                return jsonify({"success": False, "message": "One of the selected products does not exist"}), 400
            
            item_sub = item_price * item_qty
            item_tax_amt = item_sub * (item_tax_pct / 100)
            item_total = item_sub + item_tax_amt
            
            subtotal += item_sub
            tax_amount += item_tax_amt
            
            formatted_items.append({
                'product_id': item['id'],
                'quantity': item_qty,
                'purchase_price': item_price,
                'tax_percent': item_tax_pct,
                'tax_amount': item_tax_amt,
                'total_price': item_total
            })
            
        grand_total = subtotal + tax_amount
        if amount_paid < 0:
            return jsonify({"success": False, "message": "Amount paid cannot be negative"}), 400
        if amount_paid >= grand_total:
            payment_status = 'Paid'
        elif amount_paid > 0:
            payment_status = 'Partial'
        else:
            payment_status = 'Unpaid'
        
        purchase_id = PurchaseModel.create_purchase(
            supplier_id=supplier_id,
            subtotal=subtotal,
            tax_amount=tax_amount,
            grand_total=grand_total,
            payment_status=payment_status,
            created_by=getattr(current_user, 'real_id', current_user.id),
            items=formatted_items,
            amount_paid=amount_paid,
            created_by_type="employee" if hasattr(current_user, "real_id") else "user"
        )
        
        purchase_info = PurchaseModel.get_purchase_by_id(purchase_id)
        purchase_no = purchase_info['purchase_number']
            
        NotificationModel.create_for_admins(
            title="Purchase Recorded",
            message=f"Purchase order {purchase_no} recorded for {grand_total:,.2f}.",
            type="success",
            icon="fas fa-boxes",
            action_url="/suppliers"
        )
            
        return jsonify({
            "success": True, "purchase_no": purchase_no, "purchase_id": purchase_id,
            "message": "Purchase saved and awaiting approval before stock is updated.",
        })
        
    except Exception as e:
        logger.error(f"Error saving purchase: {e}")
        return jsonify({"success": False, "message": str(e)}), 500

@purchases_bp.route('/<int:purchase_id>/approve', methods=['POST'])
@login_required
@permission_required('Purchases', 'can_approve')
def approve_purchase(purchase_id):
    try:
        self_approved = PurchaseModel.approve_purchase(
            purchase_id,
            getattr(current_user, 'real_id', current_user.id),
            allow_self_approval=bool(getattr(current_user, 'is_protected_admin', False)),
            approver_type="employee" if hasattr(current_user, "real_id") else "user",
        )
        from models.log_model import AuditLogModel
        logged = AuditLogModel.log_action(
            getattr(current_user, 'real_id', current_user.id), current_user.username,
            "Approved purchase #{}{}".format(
                purchase_id,
                " (self-approved by protected Admin)" if self_approved
                and getattr(current_user, 'is_protected_admin', False) else "",
            ),
        )
        flash(
            "Purchase approved; stock and payment effects applied."
            if logged else
            "Purchase approved, but the audit log could not be written.",
            "success" if logged else "warning",
        )
        return redirect(url_for("purchases.index"))
    except ValueError as error:
        flash(str(error), "danger")
        return redirect(url_for("purchases.index"))
    except Exception as error:
        logger.error("Purchase approval failed for %s: %s", purchase_id, error)
        flash("Purchase approval failed.", "danger")
        return redirect(url_for("purchases.index"))

@purchases_bp.route('/returns')
@login_required
@permission_required('Inventory & Catalog', 'can_view')
def returns():
        from models.generic_model import GenericModel
        records = GenericModel.get_all_records('purchases_returns')
        return render_template('generic_crud.html', module_title='Purchase Returns', module_id='purchases_returns', fields=[{'name': 'supplier', 'label': 'Supplier', 'type': 'text'}, {'name': 'amount', 'label': 'Return Amount', 'type': 'number'}], records=records)
