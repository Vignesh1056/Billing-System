from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify, current_app
from flask_login import login_required, current_user
import os
import uuid
import qrcode
import barcode
from barcode.writer import ImageWriter
from werkzeug.utils import secure_filename
from models.product_model import ProductModel
from models.notification_model import NotificationModel
from utils.logger import LogManager
from utils.costs import for_user

logger = LogManager.get_logger("products_route")
products_bp = Blueprint('products', __name__)

from utils.decorators import permission_required

def _safe_db_user_id():
    if hasattr(current_user, 'real_id'):
        return None
    try:
        return int(current_user.get_id())
    except (TypeError, ValueError):
        return None


def safe_float(val, default=0.0):
    try: return float(val) if val else default
    except (ValueError, TypeError): return default

def safe_int(val, default=0):
    try:
        parsed = int(val) if val else default
        return parsed if parsed >= 0 else default
    except (ValueError, TypeError):
        return default

def generate_codes(barcode_val, product_name):
    # Generates barcode and qrcode, returns (barcode_filename, qr_filename)
    if not barcode_val:
        barcode_val = str(uuid.uuid4().int)[:12]
        
    bc_filename = f"{barcode_val}.png"
    qr_filename = f"qr_{barcode_val}.png"
    
    bc_path = os.path.join(current_app.root_path, 'static', 'barcodes', bc_filename)
    qr_path = os.path.join(current_app.root_path, 'static', 'qrcodes', qr_filename)
    
    # Generate Barcode (Code128)
    try:
        if not os.path.exists(bc_path):
            CODE128 = barcode.get_barcode_class('code128')
            bc = CODE128(barcode_val, writer=ImageWriter())
            # Save without extension in filename arg, library adds it
            bc.save(os.path.join(current_app.root_path, 'static', 'barcodes', barcode_val))
    except Exception as e:
        logger.error(f"Barcode gen failed: {e}")

    # Generate QR Code
    try:
        if not os.path.exists(qr_path):
            qr = qrcode.QRCode(version=1, box_size=5, border=2)
            qr.add_data(f"Product: {product_name} | Barcode: {barcode_val}")
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            img.save(qr_path)
    except Exception as e:
        logger.error(f"QR gen failed: {e}")
        
    return barcode_val, bc_filename, qr_filename

@products_bp.route('/')
@login_required
def index():
    products = ProductModel.get_all_products()
    products = for_user(products, current_user, "Products")
    categories = ProductModel.get_categories()
    return render_template('products.html', products=products, categories=categories)

@products_bp.route('/add', methods=['POST'])
@login_required
def add():
    name = request.form.get('name')
    if not name or not name.strip():
        flash('Product name is required.', 'danger')
        return redirect(url_for('products.index'))
    barcode_val = request.form.get('barcode', '').strip()
    category_id = request.form.get('category_id') or None
    gst_percent = safe_float(request.form.get('gst_percent', 0.0))
    hsn_code = request.form.get('hsn_code')
    purchase_price = safe_float(request.form.get('purchase_price', 0.0))
    selling_price = safe_float(request.form.get('selling_price', 0.0))
    mrp = safe_float(request.form.get('mrp', 0.0))
    stock_quantity = safe_int(request.form.get('stock_quantity', 0))
    min_stock = safe_int(request.form.get('min_stock', 5))
    unit = request.form.get('unit', 'pcs')
    discount = safe_float(request.form.get('discount', 0.0))
    expiry_date = request.form.get('expiry_date') or None
    if purchase_price < 0 or selling_price < 0 or mrp < 0 or discount < 0:
        flash('Prices and discount cannot be negative.', 'danger')
        return redirect(url_for('products.index'))
    
    # Handle Image Upload
    product_image = None
    if 'product_image' in request.files:
        file = request.files['product_image']
        if file and file.filename != '':
            filename = secure_filename(file.filename)
            unique_filename = f"{uuid.uuid4().hex}_{filename}"
            upload_path = os.path.join(current_app.root_path, 'static', 'uploads', 'products')
            os.makedirs(upload_path, exist_ok=True)
            file.save(os.path.join(upload_path, unique_filename))
            product_image = unique_filename
            
    # Generate QR and Barcode
    barcode_val, _, _ = generate_codes(barcode_val, name)

    try:
        # Changed from add_product to create_product to match model signature
        ProductModel.create_product(
            name=name,
            category_id=category_id,
            barcode=barcode_val,
            gst_percent=gst_percent,
            hsn_code=hsn_code,
            purchase_price=purchase_price,
            selling_price=selling_price,
            mrp=mrp,
            stock_quantity=stock_quantity,
            min_stock=min_stock,
            unit=unit,
            discount=discount,
            expiry_date=expiry_date,
            product_image=product_image,
            user_id=_safe_db_user_id()
        )
        try:
            NotificationModel.create_for_admins(
                title="Product Added",
                message=f"New product '{name}' has been added to the inventory.",
                type="success",
                icon="fas fa-box",
                action_url="/products"
            )
        except Exception as notify_err:
            logger.warning(f"Product add notification skipped: {notify_err}")
        flash('Product added successfully!', 'success')
    except Exception as e:
        logger.error(f"Error adding product: {e}")
        msg = str(e)
        if 'Duplicate entry' in msg and 'barcode' in msg:
            flash(f"Barcode '{barcode_val}' is already used by another product.", 'danger')
        else:
            flash(f'Failed to add product: {msg}', 'danger')

    return redirect(url_for('products.index'))

@products_bp.route('/edit/<int:product_id>', methods=['POST'])
@login_required
def edit(product_id):
    name = request.form.get('name')
    if not name or not name.strip():
        flash('Product name is required.', 'danger')
        return redirect(url_for('products.index'))
    barcode_val = request.form.get('barcode', '').strip()
    category_id = request.form.get('category_id') or None
    gst_percent = safe_float(request.form.get('gst_percent', 0.0))
    hsn_code = request.form.get('hsn_code')
    if current_user.has_permission('Products', 'can_view_cost'):
        purchase_price = safe_float(request.form.get('purchase_price', 0.0))
    else:
        existing_product = ProductModel.get_product_by_id(product_id)
        if not existing_product:
            flash('Product not found.', 'danger')
            return redirect(url_for('products.index'))
        purchase_price = safe_float(existing_product.get('purchase_price', 0.0))
    selling_price = safe_float(request.form.get('selling_price', 0.0))
    mrp = safe_float(request.form.get('mrp', 0.0))
    stock_quantity = safe_int(request.form.get('stock_quantity', 0))
    min_stock = safe_int(request.form.get('min_stock', 5))
    unit = request.form.get('unit', 'pcs')
    discount = safe_float(request.form.get('discount', 0.0))
    expiry_date = request.form.get('expiry_date') or None
    if purchase_price < 0 or selling_price < 0 or mrp < 0 or discount < 0:
        flash('Prices and discount cannot be negative.', 'danger')
        return redirect(url_for('products.index'))

    # Handle Image Upload
    product_image = None
    if 'product_image' in request.files:
        file = request.files['product_image']
        if file and file.filename != '':
            filename = secure_filename(file.filename)
            unique_filename = f"{uuid.uuid4().hex}_{filename}"
            upload_path = os.path.join(current_app.root_path, 'static', 'uploads', 'products')
            os.makedirs(upload_path, exist_ok=True)
            file.save(os.path.join(upload_path, unique_filename))
            product_image = unique_filename
            
    # If no new image, we should keep old image
    if not product_image:
        old_p = ProductModel.get_product_by_id(product_id)
        product_image = old_p['product_image'] if old_p and 'product_image' in old_p else None
            
    barcode_val, _, _ = generate_codes(barcode_val, name)

    try:
        ProductModel.update_product(
            product_id=product_id,
            name=name,
            category_id=category_id,
            barcode=barcode_val,
            gst_percent=gst_percent,
            hsn_code=hsn_code,
            purchase_price=purchase_price,
            selling_price=selling_price,
            mrp=mrp,
            stock_quantity=stock_quantity,
            min_stock=min_stock,
            unit=unit,
            discount=discount,
            expiry_date=expiry_date,
            product_image=product_image,
            user_id=_safe_db_user_id()
        )
        try:
            NotificationModel.create_for_admins(
                title="Product Updated",
                message=f"Product '{name}' has been updated.",
                type="info",
                icon="fas fa-edit",
                action_url="/products"
            )
        except Exception as notify_err:
            logger.warning(f"Product edit notification skipped: {notify_err}")
        flash('Product updated successfully!', 'success')
    except Exception as e:
        logger.error(f"Error updating product: {e}")
        msg = str(e)
        if 'Duplicate entry' in msg and 'barcode' in msg:
            flash(f"Barcode '{barcode_val}' is already used by another product.", 'danger')
        else:
            flash(f'Failed to update product: {msg}', 'danger')

    return redirect(url_for('products.index'))

@products_bp.route('/delete/<int:product_id>', methods=['POST'])
@login_required
def delete(product_id):
    try:
        ProductModel.delete_product(product_id)
        NotificationModel.create_for_admins(
            title="Product Deleted",
            message=f"A product (ID: {product_id}) was deleted.",
            type="danger",
            icon="fas fa-trash-alt",
            action_url="/products"
        )
        return jsonify({"success": True, "message": "Product deleted successfully."})
    except Exception as e:
        logger.error(f"Error deleting product: {e}")
        return jsonify({"success": False, "message": "Failed to delete product."}), 500

@products_bp.route('/brands')
@login_required
@permission_required('Brands', 'can_view')
def brands():
        from models.generic_model import GenericModel
        records = GenericModel.get_all_records('products_brands')
        return render_template('generic_crud.html', module_title='Product Brands', module_id='products_brands', fields=[{'name': 'name', 'label': 'Brand Name', 'type': 'text'}], records=records)

@products_bp.route('/units')
@login_required
@permission_required('Units', 'can_view')
def units():
        from models.generic_model import GenericModel
        records = GenericModel.get_all_records('products_units')
        return render_template('generic_crud.html', module_title='Product Units', module_id='products_units', fields=[{'name': 'name', 'label': 'Unit Name', 'type': 'text'}, {'name': 'abbr', 'label': 'Abbreviation', 'type': 'text'}], records=records)

@products_bp.route('/adjustment')
@login_required
@permission_required('Stock Adjustment', 'can_view')
def adjustment():
        from database import Database
        from utils.tenant import scoped_where_sql
        cols_rows = Database.fetch_all("SHOW COLUMNS FROM `stock_adjustments`")
        cols = {r['Field'] for r in cols_rows if 'Field' in r}
        status_expr = "COALESCE(sa.approval_status, 'Approved')" if 'approval_status' in cols else "'Approved'"
        tc, tp = scoped_where_sql("stock_adjustments", alias="sa", include_branch=True)
        rows = Database.fetch_all(f"""
            SELECT sa.id, COALESCE(p.name, 'Deleted Product') AS product_name, sa.adjustment_type, sa.quantity,
                   sa.reason, {status_expr} AS approval_status
            FROM stock_adjustments sa
            LEFT JOIN products p ON p.id = sa.product_id
            WHERE 1=1{tc}
            ORDER BY sa.created_at DESC
        """, tuple(tp))
        records = [{
            'id': row['id'],
            'data': {
                'product': row['product_name'],
                'qty': f"{'-' if row['adjustment_type'] == 'Out' else '+'}{row['quantity']}",
                'reason': row['reason'] or '',
                'status': row['approval_status'],
            }
        } for row in rows]
        products_list = ProductModel.get_all_products()
        return render_template(
            'generic_crud.html',
            module_title='Stock Adjustment',
            module_id='products_adjustment',
            fields=[
                {'name': 'product', 'label': 'Product', 'type': 'text'},
                {'name': 'qty', 'label': 'Adjustment Qty (+ or -)', 'type': 'number'},
                {'name': 'reason', 'label': 'Reason', 'type': 'text'},
                {'name': 'status', 'label': 'Approval Status', 'type': 'text'}
            ],
            records=records,
            products_list=products_list
        )
