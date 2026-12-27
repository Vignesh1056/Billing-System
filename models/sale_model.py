from database import Database
from models.product_model import ProductModel
from models.customer_model import CustomerModel
from datetime import datetime, timedelta
from utils.tenant import scoped_where_sql, stamp_insert_tenant

class SaleModel:
    """Manages customer sales invoicing, payment integration, stock deduction, and sales stats."""

    @classmethod
    def get_next_invoice_number(cls):
        """Generates sequential invoice numbers using the company-configured prefix."""
        from models.company_model import CompanyModel
        settings = CompanyModel.get_settings()
        prefix = settings.get('invoice_prefix') or 'INV-'
        today = datetime.now().strftime("%Y%m%d")
        pattern = f"{prefix}{today}%"
        tc, tp = scoped_where_sql("sales", include_branch=True)
        res = Database.fetch_one(f"SELECT COUNT(*) as count FROM sales WHERE invoice_number LIKE %s{tc}", (pattern, *tp))
        count = (res['count'] if res else 0) + 1
        return f"{prefix}{today}-{str(count).zfill(3)}"

    @classmethod
    def create_sale(cls, customer_id, subtotal, tax_amount, discount_amount, coupon_code, round_off, grand_total, created_by, items, payment_data, cashier_name=None, created_by_type="user"):
        """
        Creates a sales invoice, registers items, updates stock counts, and inserts payments.
        Uses a transactional commit/rollback database session.
        items: list of dicts {product_id, quantity, purchase_price, selling_price, gst_percent, gst_amount, total_price}
        payment_data: dict {payment_method, cash_amount, upi_amount, credit_card_amount, debit_card_amount, cheque_amount, bank_transfer_amount, total_paid}
        """
        invoice_no = cls.get_next_invoice_number()
        
        conn = None
        cursor = None
        try:
            conn = Database.get_connection()
            conn.autocommit = False
            cursor = conn.cursor()
            
            # 1. Determine payment status
            total_paid = payment_data.get('total_paid', 0)
            if total_paid >= grand_total - 0.01:
                pay_status = 'PAID'
            elif total_paid > 0:
                pay_status = 'PARTIALLY PAID'
            else:
                pay_status = 'UNPAID'
            is_credit_sale = bool(payment_data.get('credit_sale')) and grand_total - total_paid > 0.01
            credit_due_date = datetime.now().date() + timedelta(days=30) if is_credit_sale else None

            # 2. Insert Sales Record (stamped with company_id & branch_id)
            s_cols = [
                "invoice_number", "customer_id", "subtotal", "tax_amount", "discount_amount",
                "coupon_code", "round_off", "grand_total", "created_by", "payment_status",
                "cashier_name", "is_credit_sale", "credit_due_date", "created_by_type",
            ]
            s_vals = [
                invoice_no, customer_id, subtotal, tax_amount, discount_amount,
                coupon_code, round_off, grand_total, created_by, pay_status,
                cashier_name, is_credit_sale, credit_due_date, created_by_type,
            ]
            s_cols, s_vals = stamp_insert_tenant("sales", s_cols, s_vals, include_branch=True)
            sales_query = f"INSERT INTO sales ({', '.join(f'`{c}`' for c in s_cols)}) VALUES ({', '.join(['%s'] * len(s_cols))})"
            cursor.execute(sales_query, tuple(s_vals))
            sale_id = cursor.lastrowid
            
            # 3. Insert items, deduct stock, log history
            for item in items:
                quantity = int(item['quantity'])
                if quantity <= 0:
                    raise ValueError("Quantity must be greater than zero.")

                cursor.execute(
                    "SELECT name, hsn_code, stock_quantity FROM products WHERE id = %s FOR UPDATE",
                    (item['product_id'],)
                )
                prod_row = cursor.fetchone()
                if not prod_row:
                    raise ValueError("One of the selected products no longer exists.")
                available_stock = int(prod_row[2])
                if quantity > available_stock:
                    raise ValueError(f"Not enough stock for '{prod_row[0]}'. Available: {available_stock}.")

                cursor.execute(
                    "SELECT 1 FROM inventory WHERE product_id = %s FOR UPDATE",
                    (item['product_id'],)
                )
                if not cursor.fetchone():
                    raise ValueError(f"Inventory record missing for '{prod_row[0]}'.")

                # Get product name and hsn for denormalized storage
                product_name = prod_row[0] if prod_row else ''
                hsn_code = prod_row[1] if prod_row else ''

                cursor.execute("""
                    INSERT INTO sale_items (sale_id, product_id, product_name, hsn_code, quantity,
                        purchase_price, selling_price, gst_percent, gst_amount, total_price)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (
                    sale_id, item['product_id'], product_name, hsn_code, item['quantity'],
                    item['purchase_price'], item['selling_price'],
                    item['gst_percent'], item['gst_amount'], item['total_price']
                ))
                
                # Deduct stock in products table
                cursor.execute(
                    "UPDATE products SET stock_quantity = stock_quantity - %s WHERE id = %s",
                    (item['quantity'], item['product_id'])
                )
                # Sync inventory table
                cursor.execute(
                    "UPDATE inventory SET current_stock = current_stock - %s WHERE product_id = %s",
                    (item['quantity'], item['product_id'])
                )
                # Log stock transaction (stamped with company_id & branch_id)
                sh_cols, sh_vals = stamp_insert_tenant(
                    "stock_history",
                    ["product_id", "transaction_type", "quantity", "reason", "user_id"],
                    [item['product_id'], 'Stock Out', item['quantity'], f"POS Invoice {invoice_no}", created_by],
                    include_branch=True,
                )
                cursor.execute(
                    f"INSERT INTO stock_history ({', '.join(f'`{c}`' for c in sh_cols)}) VALUES ({', '.join(['%s'] * len(sh_cols))})",
                    tuple(sh_vals),
                )
                
                # Check for low stock — fetch updated qty
                cursor.execute(
                    "SELECT name, stock_quantity, min_stock FROM products WHERE id = %s",
                    (item['product_id'],)
                )
                prod_check = cursor.fetchone()
                if prod_check and prod_check[1] <= prod_check[2]:
                    p_name, p_stock = prod_check[0], prod_check[1]
                    # Insert low-stock notification for each admin (avoid duplicates)
                    cursor.execute(
                        "SELECT id FROM users u JOIN roles r ON u.role_id = r.id WHERE r.is_protected = 1 AND u.status = 'Active'"
                    )
                    admin_rows = cursor.fetchall()
                    for admin_row in admin_rows:
                        admin_id = admin_row[0]
                        notif_title = "Low Stock Alert"
                        notif_msg = f"Product '{p_name}' is low on stock. Remaining: {p_stock}."
                        cursor.execute(
                            "SELECT id FROM notifications WHERE user_id = %s AND title = %s AND message = %s AND is_read = 0",
                            (admin_id, notif_title, notif_msg)
                        )
                        if not cursor.fetchone():
                            cursor.execute(
                                "INSERT INTO notifications (user_id, title, message, type, icon) VALUES (%s, %s, %s, 'warning', 'fas fa-exclamation-triangle')",
                                (admin_id, notif_title, notif_msg)
                            )

            # 4. Create payment entry (stamped with company_id & branch_id)
            credit_card_amount = payment_data.get('credit_card_amount', payment_data.get('card_amount', 0))
            pay_cols = [
                "sale_id", "payment_method", "cash_amount", "upi_amount", "credit_card_amount",
                "debit_card_amount", "cheque_amount", "bank_transfer_amount", "total_paid",
                "cheque_no", "bank_name", "cheque_date", "bank_reference_number",
                "razorpay_order_id", "razorpay_payment_id", "razorpay_signature", "payment_status",
            ]
            pay_vals = [
                sale_id, payment_data.get('payment_method', 'Cash'),
                payment_data.get('cash_amount', 0),
                payment_data.get('upi_amount', 0),
                credit_card_amount,
                payment_data.get('debit_card_amount', 0),
                payment_data.get('cheque_amount', 0),
                payment_data.get('bank_transfer_amount', 0),
                total_paid,
                payment_data.get('cheque_no', None),
                payment_data.get('bank_name', None),
                payment_data.get('cheque_date', None),
                payment_data.get('bank_reference_number', None),
                payment_data.get('razorpay_order_id', None),
                payment_data.get('razorpay_payment_id', None),
                payment_data.get('razorpay_signature', None),
                pay_status,
            ]
            pay_cols, pay_vals = stamp_insert_tenant("payments", pay_cols, pay_vals, include_branch=True)
            cursor.execute(
                f"INSERT INTO payments ({', '.join(f'`{c}`' for c in pay_cols)}) VALUES ({', '.join(['%s'] * len(pay_cols))})",
                tuple(pay_vals),
            )
            
            # 5. If credit / partial payment — update customer outstanding balance
            difference = grand_total - total_paid
            if difference > 0.01 and customer_id:
                cursor.execute(
                    "UPDATE customers SET balance = balance + %s, outstanding_balance = outstanding_balance + %s WHERE id = %s",
                    (difference, difference, customer_id)
                )
                cl_cols, cl_vals = stamp_insert_tenant(
                    "customer_ledgers",
                    ["customer_id", "transaction_type", "amount", "reference_sale_id", "description"],
                    [customer_id, 'Debit', difference, sale_id, "Credit balance for invoice {}".format(invoice_no)],
                    include_branch=True,
                )
                cursor.execute(
                    f"INSERT INTO customer_ledgers ({', '.join(f'`{c}`' for c in cl_cols)}) VALUES ({', '.join(['%s'] * len(cl_cols))})",
                    tuple(cl_vals),
                )
                
            conn.commit()
            return sale_id
            
        except Exception as e:
            if conn:
                conn.rollback()
            raise e
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()

    @staticmethod
    def get_sale_by_id(sale_id):
        """Fetches sales header details within the current company & branch scope."""
        tc, tp = scoped_where_sql("sales", alias="s", include_branch=True)
        query = f"""
            SELECT s.*, c.name as customer_name, c.phone as customer_phone, c.address as customer_address, 
                   c.gst_number as customer_gst, 
                   COALESCE(s.cashier_name, u.name, u.username) as display_cashier_name
            FROM sales s
            LEFT JOIN customers c ON s.customer_id = c.id
            LEFT JOIN users u ON s.created_by = u.id
            WHERE s.id = %s{tc}
        """
        return Database.fetch_one(query, (sale_id, *tp))

    @staticmethod
    def get_sale_by_invoice(invoice_number):
        """Fetches complete sale including items by invoice number within the current company & branch scope."""
        tc, tp = scoped_where_sql("sales", alias="s", include_branch=True)
        query = f"""
            SELECT s.*, c.name as customer_name
            FROM sales s
            LEFT JOIN customers c ON s.customer_id = c.id
            WHERE s.invoice_number = %s{tc}
        """
        sale = Database.fetch_one(query, (invoice_number, *tp))
        if sale:
            sale['items'] = SaleModel.get_sale_items(sale['id'])
        return sale

    @staticmethod
    def get_sale_items(sale_id):
        """Fetches line items of a sales invoice. Uses LEFT JOIN so deleted products don't break invoice print."""
        query = """
            SELECT si.*,
                COALESCE(NULLIF(si.product_name, ''), p.name, 'Deleted Product') as product_name,
                COALESCE(NULLIF(si.hsn_code, ''), p.hsn_code, '') as hsn_code,
                COALESCE(p.is_active, 0) as product_is_active
            FROM sale_items si
            LEFT JOIN products p ON si.product_id = p.id
            WHERE si.sale_id = %s
        """
        return Database.fetch_all(query, (sale_id,))

    @staticmethod
    def get_sale_payment(sale_id):
        """Retrieves payment specifications associated with a sale."""
        query = "SELECT * FROM payments WHERE sale_id = %s"
        return Database.fetch_one(query, (sale_id,))

    @staticmethod
    def void_sale(sale_id, reason, voided_by, voided_by_type="user"):
        reason = (reason or "").strip()
        if not reason:
            raise ValueError("A reason is required to void an invoice.")
        if len(reason) > 2000:
            raise ValueError("The void reason cannot exceed 2000 characters.")
        conn = Database.get_connection()
        cursor = None
        try:
            conn.autocommit = False
            cursor = conn.cursor(dictionary=True)
            tc, tp = scoped_where_sql("sales", include_branch=True)
            cursor.execute(
                f"SELECT id, invoice_number, customer_id, grand_total, status "
                f"FROM sales WHERE id = %s{tc} FOR UPDATE",
                (sale_id, *tp),
            )
            sale = cursor.fetchone()
            if not sale:
                raise ValueError("Invoice not found.")
            if sale["status"] == "Voided":
                raise ValueError("This invoice has already been voided.")
            cursor.execute(
                "SELECT COUNT(*) AS total FROM sales_returns WHERE original_sale_id = %s",
                (sale_id,),
            )
            if int(cursor.fetchone()["total"]) > 0:
                raise ValueError("An invoice with return requests cannot be voided.")
            cursor.execute(
                "SELECT COALESCE(SUM(total_paid), 0) AS total_paid FROM payments "
                "WHERE sale_id = %s AND purchase_id IS NULL "
                "AND UPPER(COALESCE(payment_status, '')) NOT IN "
                "('FAILED', 'CANCELLED', 'VOID', 'REFUNDED')",
                (sale_id,),
            )
            paid = float(cursor.fetchone()["total_paid"] or 0)
            credit_due = max(float(sale["grand_total"]) - paid, 0)
            cursor.execute(
                "SELECT product_id, quantity FROM sale_items WHERE sale_id = %s",
                (sale_id,),
            )
            items = cursor.fetchall()
            for item in items:
                cursor.execute(
                    "SELECT 1 FROM inventory WHERE product_id = %s FOR UPDATE",
                    (item["product_id"],),
                )
                if not cursor.fetchone():
                    raise ValueError("Inventory record missing for an invoice product.")
                cursor.execute(
                    "UPDATE products SET stock_quantity = stock_quantity + %s WHERE id = %s",
                    (item["quantity"], item["product_id"]),
                )
                cursor.execute(
                    "UPDATE inventory SET current_stock = current_stock + %s WHERE product_id = %s",
                    (item["quantity"], item["product_id"]),
                )
                sh_cols, sh_vals = stamp_insert_tenant(
                    "stock_history",
                    ["product_id", "transaction_type", "quantity", "reason", "user_id"],
                    [
                        item["product_id"], 'Stock In', item["quantity"],
                        "Voided invoice {}".format(sale["invoice_number"]), voided_by,
                    ],
                    include_branch=True,
                )
                cursor.execute(
                    f"INSERT INTO stock_history ({', '.join(f'`{c}`' for c in sh_cols)}) VALUES ({', '.join(['%s'] * len(sh_cols))})",
                    tuple(sh_vals),
                )
            if sale.get("customer_id") and credit_due > 0:
                cursor.execute(
                    """
                    UPDATE customers
                    SET balance = GREATEST(balance - %s, 0),
                        outstanding_balance = GREATEST(outstanding_balance - %s, 0)
                    WHERE id = %s
                    """,
                    (credit_due, credit_due, sale["customer_id"]),
                )
                cl_cols, cl_vals = stamp_insert_tenant(
                    "customer_ledgers",
                    ["customer_id", "transaction_type", "amount", "reference_sale_id", "description"],
                    [
                        sale["customer_id"], 'Credit', credit_due, sale_id,
                        "Credit balance reversed for voided invoice {}".format(sale["invoice_number"]),
                    ],
                    include_branch=True,
                )
                cursor.execute(
                    f"INSERT INTO customer_ledgers ({', '.join(f'`{c}`' for c in cl_cols)}) VALUES ({', '.join(['%s'] * len(cl_cols))})",
                    tuple(cl_vals),
                )
            cursor.execute(
                "UPDATE payments SET payment_status = 'VOID' "
                "WHERE sale_id = %s AND purchase_id IS NULL",
                (sale_id,),
            )
            cursor.execute(
                """
                UPDATE sales
                SET status = 'Voided', payment_status = 'VOID',
                    void_reason = %s, voided_by = %s, voided_by_type = %s, voided_at = NOW()
                WHERE id = %s
                """,
                (reason, voided_by, voided_by_type, sale_id),
            )
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise
        finally:
            if cursor:
                cursor.close()
            conn.close()

    @staticmethod
    def get_sales_by_customer(customer_id):
        """Retrieves history for a customer."""
        tc, tp = scoped_where_sql("sales", include_branch=True)
        query = f"SELECT * FROM sales WHERE customer_id = %s AND status <> 'Voided'{tc} ORDER BY sale_date DESC"
        return Database.fetch_all(query, (customer_id, *tp))

    @staticmethod
    def update_whatsapp_status(sale_id, status):
        """No-op kept for compatibility — whatsapp_status is not stored in DB."""
        pass

    @staticmethod
    def get_all_sales(search_term=None, start_date=None, end_date=None, limit=None,
                      created_by=None, created_by_type=None, exclude_voided=False):
        """Retrieves sales entries based on search filters."""
        tc, tp = scoped_where_sql("sales", alias="s", include_branch=True)
        query = f"""
            SELECT s.*, c.name as customer_name, u.username as cashier_name, p.payment_method
            FROM sales s
            LEFT JOIN customers c ON s.customer_id = c.id
            LEFT JOIN users u ON s.created_by = u.id
            LEFT JOIN (
                SELECT sale_id, GROUP_CONCAT(DISTINCT payment_method ORDER BY payment_method SEPARATOR ', ') AS payment_method
                FROM payments
                WHERE sale_id IS NOT NULL AND purchase_id IS NULL
                GROUP BY sale_id
            ) p ON s.id = p.sale_id
            WHERE 1=1{tc}
        """
        params = list(tp)
        if exclude_voided:
            query += " AND s.status <> 'Voided'"
        if created_by is not None:
            query += " AND s.created_by = %s"
            params.append(created_by)
            if created_by_type is not None:
                query += " AND s.created_by_type = %s"
                params.append(created_by_type)
        if search_term:
            query += " AND (s.invoice_number LIKE %s OR c.name LIKE %s OR c.phone LIKE %s OR p.payment_method LIKE %s)"
            pattern = f"%{search_term}%"
            params.extend([pattern, pattern, pattern, pattern])
            
        if start_date and end_date:
            query += " AND DATE(s.sale_date) BETWEEN %s AND %s"
            params.extend([start_date, end_date])
            
        query += " ORDER BY s.sale_date DESC"
        if limit:
            query += " LIMIT %s"
            params.append(limit)
            
        return Database.fetch_all(query, tuple(params))

    @staticmethod
    def get_dashboard_stats():
        """Fetches summary sales and products statistics for dashboard cards."""
        stats = {}
        stc, stp = scoped_where_sql("sales", include_branch=True)
        s_atc, s_atp = scoped_where_sql("sales", alias="s", include_branch=True)
        ptc, ptp = scoped_where_sql("products")
        ctc, ctp = scoped_where_sql("customers")
        
        # Today's Sales
        today_str = datetime.now().strftime("%Y-%m-%d")
        res_today = Database.fetch_one(
            f"SELECT COALESCE(SUM(grand_total), 0) as total FROM sales WHERE status <> 'Voided' AND DATE(sale_date) = %s{stc}",
            (today_str, *stp),
        )
        stats['today_sales'] = res_today['total'] if res_today else 0.0

        # Monthly Sales
        now = datetime.now()
        res_month = Database.fetch_one(
            f"SELECT COALESCE(SUM(grand_total), 0) as total FROM sales WHERE status <> 'Voided' AND YEAR(sale_date) = %s AND MONTH(sale_date) = %s{stc}",
            (now.year, now.month, *stp),
        )
        stats['month_sales'] = res_month['total'] if res_month else 0.0

        # Yearly Sales
        res_year = Database.fetch_one(
            f"SELECT COALESCE(SUM(grand_total), 0) as total FROM sales WHERE status <> 'Voided' AND YEAR(sale_date) = %s{stc}",
            (now.year, *stp),
        )
        stats['year_sales'] = res_year['total'] if res_year else 0.0

        # Total Profit (Calculated as selling price - purchase price)
        profit_res = Database.fetch_one(f"""
            SELECT COALESCE(SUM((si.selling_price - si.purchase_price) * si.quantity), 0) as profit 
            FROM sale_items si
            JOIN sales s ON si.sale_id = s.id AND s.status <> 'Voided'{s_atc}
        """, tuple(s_atp))
        stats['total_profit'] = profit_res['profit'] if profit_res else 0.0

        # Total Products, Customers & Invoices counts
        stats['total_products'] = Database.fetch_one(f"SELECT COUNT(*) as count FROM products WHERE is_active = 1{ptc}", tuple(ptp))['count'] or 0
        stats['total_customers'] = Database.fetch_one(f"SELECT COUNT(*) as count FROM customers WHERE is_active = 1{ctc}", tuple(ctp))['count'] or 0
        stats['total_invoices'] = Database.fetch_one(f"SELECT COUNT(*) as count FROM sales WHERE status <> 'Voided'{stc}", tuple(stp))['count'] or 0
        
        return stats

    @staticmethod
    def get_report_metrics(start_date=None, end_date=None, created_by=None,
                           created_by_type=None):
        """Fetches comprehensive analytical metrics for the Reports dashboard."""
        stc, stp = scoped_where_sql("sales", include_branch=True)
        s_atc, s_atp = scoped_where_sql("sales", alias="s", include_branch=True)
        query_sales = f"SELECT COALESCE(SUM(grand_total), 0) as total_sales, COALESCE(SUM(tax_amount), 0) as total_tax, COALESCE(SUM(discount_amount), 0) as total_discount, COUNT(id) as total_transactions FROM sales WHERE status <> 'Voided'{stc}"
        query_payments = f"SELECT payment_method, COALESCE(SUM(total_paid), 0) as total FROM payments p JOIN sales s ON p.sale_id = s.id WHERE s.status <> 'Voided'{s_atc}"
        params_sales = list(stp)
        params_pay = list(s_atp)
        if created_by is not None:
            query_sales += " AND created_by = %s"
            query_payments += " AND s.created_by = %s"
            params_sales.append(created_by)
            params_pay.append(created_by)
            if created_by_type is not None:
                query_sales += " AND created_by_type = %s"
                query_payments += " AND s.created_by_type = %s"
                params_sales.append(created_by_type)
                params_pay.append(created_by_type)
        
        if start_date and end_date:
            date_filter = " AND DATE(s.sale_date) BETWEEN %s AND %s"
            query_sales += date_filter.replace('s.', '')
            query_payments += date_filter
            params_sales.extend([start_date, end_date])
            params_pay.extend([start_date, end_date])
            
        sales_res = Database.fetch_one(query_sales, tuple(params_sales))
        pay_res = Database.fetch_all(query_payments + " GROUP BY payment_method", tuple(params_pay))
        
        total_sales = float(sales_res['total_sales']) if sales_res else 0.0
        total_tax = float(sales_res['total_tax']) if sales_res else 0.0
        total_discount = float(sales_res['total_discount']) if sales_res else 0.0
        total_transactions = int(sales_res['total_transactions']) if sales_res else 0
        net_sales = total_sales - total_tax
        average_sale = (total_sales / total_transactions) if total_transactions > 0 else 0.0
        
        metrics = {
            'total_sales': total_sales,
            'total_tax': total_tax,
            'total_discount': total_discount,
            'net_sales': net_sales,
            'total_transactions': total_transactions,
            'average_sale': average_sale,
            'cash_sales': 0.0,
            'upi_sales': 0.0,
            'card_sales': 0.0,
            'credit_sales': 0.0
        }
        
        for p in pay_res:
            method = p['payment_method'].lower()
            if 'cash' in method:
                metrics['cash_sales'] += float(p['total'])
            elif 'upi' in method:
                metrics['upi_sales'] += float(p['total'])
            elif 'card' in method:
                metrics['card_sales'] += float(p['total'])
            else:
                metrics['credit_sales'] += float(p['total'])
                
        return metrics

    @staticmethod
    def get_recent_sales(limit=5):
        """Fetches latest sales invoices."""
        tc, tp = scoped_where_sql("sales", alias="s", include_branch=True)
        query = f"""
            SELECT s.*, c.name as customer_name
            FROM sales s
            LEFT JOIN customers c ON s.customer_id = c.id
            WHERE s.status <> 'Voided'{tc}
            ORDER BY s.sale_date DESC
            LIMIT %s
        """
        return Database.fetch_all(query, (*tp, limit))

    @staticmethod
    def get_monthly_sales_chart_data():
        """Fetches monthly sales aggregates for the chart."""
        tc, tp = scoped_where_sql("sales", include_branch=True)
        query = f"""
            SELECT DATE_FORMAT(sale_date, '%b') as month, COALESCE(SUM(grand_total), 0) as total
            FROM sales
            WHERE status <> 'Voided' AND sale_date >= DATE_SUB(NOW(), INTERVAL 6 MONTH){tc}
            GROUP BY DATE_FORMAT(sale_date, '%m'), DATE_FORMAT(sale_date, '%b')
            ORDER BY DATE_FORMAT(sale_date, '%m') ASC
        """
        return Database.fetch_all(query, tuple(tp))

    @staticmethod
    def get_top_selling_products(limit=5):
        """Fetches most popular products sold based on item quantities."""
        tc, tp = scoped_where_sql("sales", alias="s", include_branch=True)
        query = f"""
            SELECT p.name, SUM(si.quantity) as qty_sold, SUM(si.total_price) as total_revenue
            FROM sale_items si
            JOIN products p ON si.product_id = p.id
            JOIN sales s ON s.id = si.sale_id AND s.status <> 'Voided'{tc}
            GROUP BY si.product_id, p.name
            ORDER BY qty_sold DESC
            LIMIT %s
        """
        return Database.fetch_all(query, (*tp, limit))
