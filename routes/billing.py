from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify
from flask_login import login_required, current_user
from models.product_model import ProductModel
from models.customer_model import CustomerModel
from models.sale_model import SaleModel
from models.payment_model import PaymentModel
from models.notification_model import NotificationModel
from utils.logger import LogManager
from utils.costs import for_user
from utils.decorators import permission_required
import razorpay
import math
from config.settings import RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET
from app import csrf

logger = LogManager.get_logger("billing_route")
billing_bp = Blueprint('billing', __name__)

@billing_bp.route('/')
@login_required
def index():
    customers = CustomerModel.get_all_customers()
    invoice_no = SaleModel.get_next_invoice_number()
    return render_template('billing.html', customers=customers, invoice_no=invoice_no)

@billing_bp.route('/search_product', methods=['GET'])
@login_required
def search_product():
    query = request.args.get('q', '').strip()
    if not query:
        return jsonify([])
        
    products = ProductModel.get_all_products(filters=query)
    
    # We only return products that are in stock
    # For a real POS, maybe we return all and show 'Out of Stock' error, 
    # but for simplicity, we return the data
    return jsonify(for_user(products, current_user, "POS Billing"))

@billing_bp.route('/get_product_by_barcode', methods=['GET'])
@login_required
def get_product_by_barcode():
    barcode = request.args.get('barcode', '').strip()
    if not barcode:
        return jsonify({"success": False, "message": "Barcode is required"})
        
    product = ProductModel.get_product_by_barcode(barcode)
    if product:
        product = for_user(product, current_user, "POS Billing")
        if product['stock_quantity'] > 0:
            return jsonify({"success": True, "product": product})
        else:
            return jsonify({"success": False, "message": "Product is Out of Stock"})
            
    return jsonify({"success": False, "message": "Product not found"})

@billing_bp.route('/save_bill', methods=['POST'])
@csrf.exempt
@login_required
def save_bill():
    try:
        data = request.get_json()
        customer_id = data.get('customer_id') or None
        items = data.get('items', [])
        
        if not items:
            return jsonify({"success": False, "message": "Cart is empty"})

        normalized_items = []
        for item in items:
            try:
                quantity = int(item['qty'])
                product = ProductModel.get_product_by_id(item['id'])
            except (KeyError, TypeError, ValueError):
                return jsonify({"success": False, "message": "Invalid cart item"}), 400
            if quantity <= 0 or not product:
                return jsonify({"success": False, "message": "Invalid quantity or product"}), 400
            normalized_item = dict(item)
            normalized_item['qty'] = quantity
            normalized_item['price'] = float(product['selling_price'])
            normalized_item['gst'] = float(product['gst_percent'])
            normalized_items.append(normalized_item)
        items = normalized_items
            
        # Parse advanced checkout fields
        discount_amt = float(data.get('discount_amt', 0.0))
        round_off = float(data.get('round_off', 0.0))
        payments = data.get('payments', {})
        if not isinstance(payments, dict):
            return jsonify({"success": False, "message": "Invalid payment details"}), 400
        credit_sale = data.get('credit_sale') is True or 'Credit Sale' in payments
        payments.pop('Credit Sale', None)
        
        subtotal = sum((float(item['price']) * int(item['qty'])) for item in items)
        
        from models.company_model import CompanyModel
        settings = CompanyModel.get_settings()
        
        tax_amount = 0
        formatted_items = []
        
        for item in items:
            prod_info = ProductModel.get_product_by_id(item['id'])
            p_price = prod_info['purchase_price'] if prod_info else 0
            gst_p = prod_info['gst_percent'] if prod_info else 0
            
            item_sub = float(item['price']) * int(item['qty'])
            ratio = item_sub / subtotal if subtotal > 0 else 0
            item_discount = discount_amt * ratio
            gst_amt = (item_sub - item_discount) * (float(item['gst']) / 100) if settings.get('gst_enabled') else 0
            tax_amount += gst_amt
            
            formatted_items.append({
                'product_id': item['id'],
                'quantity': item['qty'],
                'purchase_price': p_price,
                'selling_price': item['price'],
                'gst_percent': gst_p,
                'gst_amount': gst_amt,
                'total_price': item_sub - item_discount + gst_amt
            })
                
        discounted_subtotal = subtotal - discount_amt
        grand_total = discounted_subtotal + tax_amount + round_off
        
        # Payment extraction
        try:
            cash_amt = float(payments.get('Cash', 0))
            upi_amt = float(payments.get('UPI', 0))
            cc_amt = float(payments.get('Credit Card', 0))
            dc_amt = float(payments.get('Debit Card', 0))
            cheque_amt = float(payments.get('Cheque', 0))
            bt_amt = float(payments.get('Bank Transfer', 0))
        except (TypeError, ValueError):
            return jsonify({"success": False, "message": "Invalid payment amounts"}), 400

        payment_amounts = (cash_amt, upi_amt, cc_amt, dc_amt, cheque_amt, bt_amt)
        if any(not math.isfinite(amount) or amount < 0 for amount in payment_amounts):
            return jsonify({"success": False, "message": "Payment amounts must be valid non-negative numbers"}), 400
        
        total_paid = cash_amt + upi_amt + cc_amt + dc_amt + cheque_amt + bt_amt
        amount_due = grand_total - total_paid
        if not credit_sale and abs(amount_due) > 0.01:
            return jsonify({
                "success": False,
                "message": f"Total paid (₹{total_paid:.2f}) must match the grand total (₹{grand_total:.2f}) unless this is a credit sale."
            }), 400
        if credit_sale and amount_due > 0.01 and not customer_id:
            return jsonify({
                "success": False,
                "message": "Select a customer to record the credit due."
            }), 400
        
        active_methods = [
            method for method, amount in (
                ('Cash', cash_amt),
                ('UPI', upi_amt),
                ('Credit Card', cc_amt),
                ('Debit Card', dc_amt),
                ('Cheque', cheque_amt),
                ('Bank Transfer', bt_amt)
            ) if amount > 0
        ]
        payment_method = 'Multiple' if len(active_methods) > 1 else (active_methods[0] if active_methods else 'Credit Sale')
        
        payment_data = {
            'payment_method': payment_method,
            'cash_amount': cash_amt,
            'upi_amount': upi_amt,
            'credit_card_amount': cc_amt,
            'debit_card_amount': dc_amt,
            'cheque_amount': cheque_amt,
            'bank_transfer_amount': bt_amt,
            'total_paid': total_paid,
            'credit_sale': credit_sale
        }
        
        sale_id = SaleModel.create_sale(
            customer_id=customer_id if customer_id else None,
            subtotal=subtotal,
            tax_amount=tax_amount,
            discount_amount=discount_amt,
            coupon_code=None,
            round_off=round_off,
            grand_total=grand_total,
            created_by=getattr(current_user, 'real_id', current_user.id),
            items=formatted_items,
            payment_data=payment_data,
            cashier_name=current_user.name or current_user.username,
            created_by_type="employee" if hasattr(current_user, "real_id") else "user"
        )
        
        invoice_no = SaleModel.get_sale_by_id(sale_id)['invoice_number']
            
        # Notification for new order/invoice
        NotificationModel.create_for_admins(
            title="Invoice Generated",
            message=f"Invoice {invoice_no} generated for ₹{grand_total:,.2f} via {payment_method}.",
            type="success",
            icon="fas fa-file-invoice-dollar",
            action_url=f"/reports/invoice/{sale_id}"
        )
        # Generate PDF and Send WhatsApp in Background
        if customer_id:
            import threading
            def send_whatsapp_async(sid):
                try:
                    import time
                    time.sleep(1) # Let DB settle
                    sale = SaleModel.get_sale_by_id(sid)
                    if sale and sale.get('customer_phone'):
                        items = SaleModel.get_sale_items(sid)
                        payment = SaleModel.get_sale_payment(sid)
                        from models.company_model import CompanyModel
                        comp = CompanyModel.get_settings()
                        from utils.pdf_generator import PDFInvoiceGenerator
                        pdf_path = PDFInvoiceGenerator.generate_invoice(sale, items, payment if payment else {}, comp)
                        from utils.whatsapp import send_invoice_to_whatsapp
                        send_invoice_to_whatsapp(sale.get('customer_phone'), pdf_path, sid)
                except Exception as e:
                    print(f"Error in WhatsApp async task: {e}")
            
            t = threading.Thread(target=send_whatsapp_async, args=(sale_id,))
            t.start()
            
        return jsonify({
            "success": True, 
            "invoice_no": invoice_no, 
            "sale_id": sale_id, 
            "message": "Bill generated successfully! Invoice is being sent to WhatsApp."
        })
        
    except Exception as e:
        logger.error(f"Error saving bill: {e}")
        return jsonify({"success": False, "message": str(e), "error": str(e)}), 500

@billing_bp.route('/<int:sale_id>/void', methods=['POST'])
@login_required
@permission_required('POS Billing', 'can_void')
def void_sale(sale_id):
    reason = request.form.get('reason', '').strip()
    actor_id = getattr(current_user, 'real_id', current_user.id)
    wants_json = request.is_json or request.form.get('return_to') != 'history'
    try:
        SaleModel.void_sale(
            sale_id, reason, actor_id,
            "employee" if hasattr(current_user, "real_id") else "user",
        )
        from models.log_model import AuditLogModel
        AuditLogModel.log_action(
            current_user.id, current_user.username,
            "Voided invoice #{}: {}".format(sale_id, reason),
        )
        message = "Invoice voided; stock and credit balances reversed."
        if wants_json:
            return jsonify({"success": True, "message": message})
        flash(message, "success")
        return redirect(url_for('reports.index'))
    except ValueError as error:
        if wants_json:
            return jsonify({"success": False, "message": str(error)}), 400
        flash(str(error), "danger")
        return redirect(url_for('reports.index'))
    except Exception as error:
        logger.error("Invoice void failed for %s: %s", sale_id, error)
        if wants_json:
            return jsonify({"success": False, "message": "Invoice could not be voided."}), 500
        flash("Invoice could not be voided.", "danger")
        return redirect(url_for('reports.index'))

@billing_bp.route('/create_razorpay_order', methods=['POST'])
@csrf.exempt
@login_required
def create_razorpay_order():
    try:
        data = request.get_json()
        amount_to_pay = float(data.get('amount_to_pay', 0))
        
        if amount_to_pay <= 0:
            return jsonify({"success": False, "message": "Invalid amount for Razorpay checkout"}), 400
            
        amount_in_paise = int(amount_to_pay * 100)
        
        from models.company_model import CompanyModel
        settings = CompanyModel.get_settings()
        
        if not RAZORPAY_KEY_ID or not RAZORPAY_KEY_SECRET:
            return jsonify({"success": False, "error": "Razorpay keys are not configured"}), 500
            
        import razorpay
        client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))
        
        order_data = {
            "amount": amount_in_paise,
            "currency": "INR",
            "receipt": f"receipt_{current_user.id}_{int(__import__('time').time())}"
        }
        
        order = client.order.create(data=order_data)
        
        return jsonify({
            "success": True,
            "order_id": order['id'],
            "amount": amount_in_paise,
            "key": RAZORPAY_KEY_ID,
            "company_name": settings.get('company_name', 'Billing System')
        })
        
    except razorpay.errors.BadRequestError as e:
        logger.error(f"Razorpay Order Creation Failed: {str(e)}")
        return jsonify({"success": False, "error": f"Payment Gateway Error: {str(e)}"}), 400
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@billing_bp.route('/verify_payment', methods=['POST'])
@csrf.exempt
@login_required
def verify_payment():
    try:
        data = request.get_json()
        razorpay_payment_id = data.get('razorpay_payment_id')
        razorpay_order_id = data.get('razorpay_order_id')
        razorpay_signature = data.get('razorpay_signature')
        bill_data = data.get('bill_data')
        
        if not razorpay_payment_id or not razorpay_signature:
            return jsonify({"success": False, "error": "Invalid payment details"}), 400
            
        import razorpay
        client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))
        try:
            client.utility.verify_payment_signature({
                'razorpay_order_id': razorpay_order_id,
                'razorpay_payment_id': razorpay_payment_id,
                'razorpay_signature': razorpay_signature
            })
        except razorpay.errors.SignatureVerificationError as e:
            logger.error(f"Razorpay Signature Verification Failed: {str(e)}")
            return jsonify({"success": False, "error": "Signature Verification Failed"}), 400

        # Signature Verified. Save the sale exactly like save_bill
        customer_id = bill_data.get('customer_id') or None
        items = bill_data.get('items', [])
        normalized_items = []
        for item in items:
            try:
                quantity = int(item['qty'])
                product = ProductModel.get_product_by_id(item['id'])
            except (KeyError, TypeError, ValueError):
                return jsonify({"success": False, "error": "Invalid cart item"}), 400
            if quantity <= 0 or not product:
                return jsonify({"success": False, "error": "Invalid quantity or product"}), 400
            normalized_item = dict(item)
            normalized_item['qty'] = quantity
            normalized_item['price'] = float(product['selling_price'])
            normalized_item['gst'] = float(product['gst_percent'])
            normalized_items.append(normalized_item)
        items = normalized_items
        discount_amt = float(bill_data.get('discount_amt', 0.0))
        round_off = float(bill_data.get('round_off', 0.0))
        payments = bill_data.get('payments', {})
        if not isinstance(payments, dict):
            return jsonify({"success": False, "message": "Invalid payment details"}), 400
        credit_sale = bill_data.get('credit_sale') is True or 'Credit Sale' in payments
        payments.pop('Credit Sale', None)
        
        subtotal = sum((float(item['price']) * int(item['qty'])) for item in items)
        from models.company_model import CompanyModel
        settings = CompanyModel.get_settings()
        
        tax_amount = 0
        formatted_items = []
        for item in items:
            prod_info = ProductModel.get_product_by_id(item['id'])
            p_price = prod_info['purchase_price'] if prod_info else 0
            gst_p = prod_info['gst_percent'] if prod_info else 0
            
            item_sub = float(item['price']) * int(item['qty'])
            ratio = item_sub / subtotal if subtotal > 0 else 0
            item_discount = discount_amt * ratio
            gst_amt = (item_sub - item_discount) * (float(item['gst']) / 100) if settings.get('gst_enabled') else 0
            tax_amount += gst_amt
            
            formatted_items.append({
                'product_id': item['id'],
                'quantity': item['qty'],
                'purchase_price': p_price,
                'selling_price': item['price'],
                'gst_percent': gst_p,
                'gst_amount': gst_amt,
                'total_price': item_sub - item_discount + gst_amt
            })
                
        discounted_subtotal = subtotal - discount_amt
        grand_total = discounted_subtotal + tax_amount + round_off
        
        try:
            cash_amt = float(payments.get('Cash', 0))
            upi_amt = float(payments.get('UPI', 0))
            cc_amt = float(payments.get('Credit Card', 0))
            dc_amt = float(payments.get('Debit Card', 0))
            cheque_amt = float(payments.get('Cheque', 0))
            bt_amt = float(payments.get('Bank Transfer', 0))
        except (TypeError, ValueError):
            return jsonify({"success": False, "message": "Invalid payment amounts"}), 400

        payment_amounts = (cash_amt, upi_amt, cc_amt, dc_amt, cheque_amt, bt_amt)
        if any(not math.isfinite(amount) or amount < 0 for amount in payment_amounts):
            return jsonify({"success": False, "message": "Payment amounts must be valid non-negative numbers"}), 400

        digital_amount = upi_amt + cc_amt + dc_amt
        try:
            razorpay_order = client.order.fetch(razorpay_order_id)
            ordered_amount = int(razorpay_order.get('amount', 0)) / 100
            if abs(ordered_amount - digital_amount) > 0.01:
                return jsonify({"success": False, "error": "Payment amount does not match the selected digital payment total"}), 400
        except Exception as e:
            logger.error(f"Could not verify Razorpay order amount: {e}")
            return jsonify({"success": False, "error": "Could not verify payment order"}), 400

        total_paid = sum(payment_amounts)
        amount_due = grand_total - total_paid
        if not credit_sale and abs(amount_due) > 0.01:
            return jsonify({
                "success": False,
                "message": f"Total paid (₹{total_paid:.2f}) must match the grand total (₹{grand_total:.2f}) unless this is a credit sale."
            }), 400
        if credit_sale and amount_due > 0.01 and not customer_id:
            return jsonify({
                "success": False,
                "message": "Select a customer to record the credit due."
            }), 400

        active_methods = [
            method for method, amount in (
                ('Cash', cash_amt),
                ('UPI', upi_amt),
                ('Credit Card', cc_amt),
                ('Debit Card', dc_amt),
                ('Cheque', cheque_amt),
                ('Bank Transfer', bt_amt)
            ) if amount > 0
        ]
        payment_method = 'Multiple' if len(active_methods) > 1 else (
            'Razorpay' if digital_amount > 0 else
            (active_methods[0] if active_methods else 'Credit Sale')
        )
        
        payment_data = {
            'payment_method': payment_method,
            'cash_amount': cash_amt,
            'upi_amount': upi_amt,
            'credit_card_amount': cc_amt,
            'debit_card_amount': dc_amt,
            'cheque_amount': cheque_amt,
            'bank_transfer_amount': bt_amt,
            'total_paid': total_paid,
            'credit_sale': credit_sale,
            'cheque_no': bill_data.get('cheque_no'),
            'bank_name': bill_data.get('bank_name'),
            'cheque_date': bill_data.get('cheque_date'),
            'bank_reference_number': bill_data.get('bank_reference_number'),
            'razorpay_order_id': razorpay_order_id,
            'razorpay_payment_id': razorpay_payment_id,
            'razorpay_signature': razorpay_signature,
            'payment_status': 'Captured'
        }
        
        sale_id = SaleModel.create_sale(
            customer_id=customer_id if customer_id else None,
            subtotal=subtotal,
            tax_amount=tax_amount,
            discount_amount=discount_amt,
            coupon_code=None,
            round_off=round_off,
            grand_total=grand_total,
            created_by=getattr(current_user, 'real_id', current_user.id),
            items=formatted_items,
            payment_data=payment_data,
            cashier_name=current_user.name or current_user.username,
            created_by_type="employee" if hasattr(current_user, "real_id") else "user"
        )
        
        invoice_no = SaleModel.get_sale_by_id(sale_id)['invoice_number']
        
        NotificationModel.create_for_admins(
            title="Invoice Generated via Razorpay",
            message=f"Invoice {invoice_no} generated for ₹{grand_total:,.2f} via {payment_method}.",
            type="success",
            icon="fas fa-file-invoice-dollar",
            action_url=f"/reports/invoice/{sale_id}"
        )
        
        # Send WhatsApp
        if customer_id:
            import threading
            from utils.whatsapp import send_invoice_to_whatsapp
            def send_wa(sid, cid):
                customer = CustomerModel.get_customer_by_id(cid)
                if customer and customer.get('phone'):
                    pdf_path = f"/invoices/{invoice_no}.pdf"
                    send_invoice_to_whatsapp(customer['phone'], pdf_path, sid)
            
            t = threading.Thread(target=send_wa, args=(sale_id, customer_id))
            t.start()
            
        return jsonify({
            "success": True, 
            "invoice_no": invoice_no, 
            "sale_id": sale_id, 
            "message": "Payment verified and bill saved securely!"
        })
        
    except Exception as e:
        logger.error(f"Error saving bill: {e}")
        return jsonify({"success": False, "message": str(e), "error": str(e)}), 500

@billing_bp.route('/search_customer', methods=['GET'])
@login_required
def search_customer():
    query = request.args.get('q', '').strip()
    if len(query) < 2:
        return jsonify([])
        
    try:
        from database import Database
        from utils.tenant import scoped_where_sql
        tc, tp = scoped_where_sql("customers")
        sql = f"SELECT id, name, phone, email, address FROM customers WHERE (name LIKE %s OR phone LIKE %s){tc} LIMIT 10"
        params = (f"%{query}%", f"%{query}%", *tp)
        results = Database.fetch_all(sql, params)
        return jsonify(results)
    except Exception as e:
        logger.error(f"Error searching customer: {e}")
        return jsonify([])

@billing_bp.route('/returns')
@login_required
@permission_required('Sales Returns', 'can_view')
def returns():
    from models.sales_return_model import SalesReturnModel
    returns_data = SalesReturnModel.get_all_returns()
    return render_template('sales_returns.html', returns=returns_data)

@billing_bp.route('/returns/initiate', methods=['GET', 'POST'])
@login_required
@permission_required('Sales Returns', 'can_add')
def initiate_return():
    from models.sales_return_model import SalesReturnModel
    if request.method == 'POST':
        invoice_number = request.form.get('invoice_number')
        original_sale_id = request.form.get('original_sale_id')
        customer_id = request.form.get('customer_id') or None
        reason = request.form.get('reason')

        from models.sale_model import SaleModel
        original_sale = SaleModel.get_sale_by_invoice(invoice_number)
        if not original_sale or str(original_sale['id']) != str(original_sale_id):
            flash("The invoice and original sale do not match.", "danger")
            return redirect(url_for('billing.initiate_return'))
        
        # Parse return items from form
        # Form structure: item_id[], return_qty[], refund_price[]
        product_ids = request.form.getlist('product_id[]')
        return_qtys = request.form.getlist('return_qty[]')
        refund_prices = request.form.getlist('refund_price[]')
        
        if not (len(product_ids) == len(return_qtys) == len(refund_prices)):
            flash("The return items are invalid. Please fetch the invoice again.", "danger")
            return redirect(url_for('billing.initiate_return'))

        return_items = []
        try:
            for product_id, return_qty, refund_price in zip(product_ids, return_qtys, refund_prices):
                qty = int(return_qty) if return_qty else 0
                if qty > 0:
                    product_id = int(product_id)
                    refund_price = float(refund_price)
                    if product_id <= 0 or refund_price < 0:
                        raise ValueError("Invalid product or refund price.")
                    return_items.append({
                        'product_id': product_id,
                        'quantity': qty,
                        'refund_price': refund_price
                    })
        except (TypeError, ValueError):
            flash("The return items are invalid. Please fetch the invoice again.", "danger")
            return redirect(url_for('billing.initiate_return'))
                
        if not return_items:
            flash("Please select at least one item to return.", "danger")
            return redirect(url_for('billing.initiate_return'))
            
        success, msg = SalesReturnModel.create_return(
            invoice_number, original_sale_id, customer_id, return_items, reason,
            getattr(current_user, 'real_id', current_user.id),
            created_by_type="employee" if hasattr(current_user, "real_id") else "user"
        )
        
        if success:
            from models.log_model import AuditLogModel
            AuditLogModel.log_action(current_user.id, current_user.username, f"Processed Sales Return #{msg} for Invoice {invoice_number}")
            flash(f"Return request submitted for approval. Return ID: #{msg}", "success")
            return redirect(url_for('billing.returns'))
        else:
            flash(f"Failed to process return: {msg}", "danger")
            return redirect(url_for('billing.initiate_return'))
            
    from database import Database
    from utils.tenant import scoped_where_sql
    tc, tp = scoped_where_sql("sales", alias="s", include_branch=True)
    recent_invoices = Database.fetch_all(f"""
        SELECT s.invoice_number, s.grand_total, COALESCE(c.name, 'Walk-in') AS customer_name
        FROM sales s
        LEFT JOIN customers c ON c.id = s.customer_id
        WHERE UPPER(COALESCE(s.status, '')) NOT IN ('VOIDED', 'VOID', 'CANCELLED'){tc}
        ORDER BY s.sale_date DESC, s.id DESC
        LIMIT 50
    """, tuple(tp))
    return render_template('sales_return_form.html', recent_invoices=recent_invoices)

@billing_bp.route('/returns/<int:return_id>/approve', methods=['POST'])
@login_required
@permission_required('Sales Returns', 'can_approve')
def approve_return(return_id):
    from models.sales_return_model import SalesReturnModel
    actor_id = getattr(current_user, 'real_id', current_user.id)
    try:
        self_approved = SalesReturnModel.approve_return(
            return_id, actor_id,
            allow_self_approval=bool(getattr(current_user, 'is_protected_admin', False)),
            approver_type="employee" if hasattr(current_user, "real_id") else "user",
        )
        from models.log_model import AuditLogModel
        logged = AuditLogModel.log_action(
            actor_id, current_user.username,
            "Approved sales return #{}{}".format(
                return_id,
                " (self-approved by protected Admin)" if self_approved
                and getattr(current_user, 'is_protected_admin', False) else "",
            ),
        )
        flash(
            "Return approved and inventory/customer balances updated."
            if logged else
            "Return approved, but the audit log could not be written.",
            "success" if logged else "warning",
        )
    except ValueError as error:
        flash(str(error), "danger")
    except Exception as error:
        logger.error("Return approval failed for %s: %s", return_id, error)
        flash("Return approval failed.", "danger")
    return redirect(url_for('billing.returns'))

@billing_bp.route('/returns/search_invoice', methods=['GET'])
@login_required
@permission_required('Sales Returns', 'can_view')
def search_invoice():
    invoice_number = request.args.get('invoice_number', '').strip()
    if not invoice_number:
        return jsonify({"success": False, "message": "Invoice number required"})
        
    sale = SaleModel.get_sale_by_invoice(invoice_number)
    if not sale:
        return jsonify({"success": False, "message": "Invoice not found"})
    sale = for_user(sale, current_user, "Sales Returns")
    return jsonify({
        "success": True,
        "sale": sale
    })
@billing_bp.route('/quotations')
@login_required
@permission_required('Sales & CRM', 'can_view')
def quotations():
        from models.generic_model import GenericModel
        records = GenericModel.get_all_records('billing_quotations')
        return render_template('generic_crud.html', module_title='Quotations', module_id='billing_quotations', fields=[{'name': 'quote_no', 'label': 'Quote #', 'type': 'text'}, {'name': 'customer', 'label': 'Customer', 'type': 'text'}, {'name': 'amount', 'label': 'Amount', 'type': 'number'}], records=records)
