from database import Database
from models.product_model import ProductModel
from datetime import datetime
from utils.tenant import scoped_where_sql, stamp_insert_tenant

class PurchaseModel:
    """Manages supplier stock purchases, item detail listings, and automated stock intake."""

    @classmethod
    def get_next_purchase_number(cls):
        """Generates sequential purchase order invoice number."""
        today = datetime.now().strftime("%Y%m%d")
        tc, tp = scoped_where_sql("purchases", include_branch=True)
        query = f"SELECT COUNT(*) as count FROM purchases WHERE purchase_number LIKE %s{tc}"
        pattern = f"PO-{today}%"
        res = Database.fetch_one(query, (pattern, *tp))
        count = (res['count'] if res else 0) + 1
        return f"PO-{today}-{str(count).zfill(3)}"

    @classmethod
    def create_purchase(cls, supplier_id, subtotal, tax_amount, grand_total,
                        payment_status, created_by, items, amount_paid=None,
                        created_by_type="user"):
        """
        Creates a purchase transaction within a single atomic database operation.
        Creates a pending purchase request; inventory and payment effects occur on approval.
        items: list of dicts {product_id, quantity, purchase_price, tax_percent, tax_amount, total_price}
        """
        purchase_no = cls.get_next_purchase_number()
        
        # Transaction statements list
        statements = []
        
        # 1. Insert Purchase (stamped with company_id & branch_id)
        paid_amount = float(grand_total if amount_paid is None else amount_paid)
        p_cols = [
            "purchase_number", "supplier_id", "subtotal", "tax_amount", "grand_total",
            "payment_status", "created_by", "created_by_type", "approval_status",
            "approval_amount_paid", "requested_payment_status",
        ]
        p_vals = [
            purchase_no, supplier_id, subtotal, tax_amount, grand_total,
            "Pending Approval", created_by, created_by_type, "Pending",
            paid_amount, payment_status,
        ]
        p_cols, p_vals = stamp_insert_tenant("purchases", p_cols, p_vals, include_branch=True)
        purchase_query = f"INSERT INTO purchases ({', '.join(f'`{c}`' for c in p_cols)}) VALUES ({', '.join(['%s'] * len(p_cols))})"
        purchase_params = tuple(p_vals)
        
        conn = None
        cursor = None
        try:
            conn = Database.get_connection()
            conn.autocommit = False
            cursor = conn.cursor()
            
            # Insert purchase
            cursor.execute(purchase_query, purchase_params)
            purchase_id = cursor.lastrowid
            
            # 2. Insert items and update product stock
            for item in items:
                quantity = int(item['quantity'])
                if quantity <= 0:
                    raise ValueError("Purchase quantity must be greater than zero.")
                cursor.execute("SELECT 1 FROM products WHERE id = %s AND is_active = 1", (item['product_id'],))
                if not cursor.fetchone():
                    raise ValueError("One of the selected products does not exist.")
                cursor.execute("SELECT 1 FROM inventory WHERE product_id = %s", (item['product_id'],))
                if not cursor.fetchone():
                    raise ValueError("Inventory record missing for one of the selected products.")
                item_query = """
                    INSERT INTO purchase_items (purchase_id, product_id, quantity, purchase_price, tax_percent, tax_amount, total_price)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """
                item_params = (
                    purchase_id, item['product_id'], item['quantity'], 
                    item['purchase_price'], item['tax_percent'], item['tax_amount'], item['total_price']
                )
                cursor.execute(item_query, item_params)
                
            conn.commit()
            return purchase_id
            
        except Exception as e:
            if conn:
                conn.rollback()
            raise e
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()

    @classmethod
    def approve_purchase(cls, purchase_id, approver_id, allow_self_approval=False,
                         approver_type="user"):
        conn = None
        cursor = None
        try:
            conn = Database.get_connection()
            conn.autocommit = False
            cursor = conn.cursor(dictionary=True)
            tc, tp = scoped_where_sql("purchases", include_branch=True)
            cursor.execute(
                f"SELECT * FROM purchases WHERE id = %s{tc} FOR UPDATE",
                (purchase_id, *tp),
            )
            purchase = cursor.fetchone()
            if not purchase:
                raise ValueError("Purchase not found.")
            if purchase["approval_status"] != "Pending":
                raise ValueError("Only pending purchases can be approved.")
            same_creator = (
                str(purchase.get("created_by")) == str(approver_id)
                and purchase.get("created_by_type", "user") == approver_type
            )
            if same_creator and not allow_self_approval:
                raise ValueError("A different user must approve this purchase.")
            cursor.execute(
                "SELECT * FROM purchase_items WHERE purchase_id = %s",
                (purchase_id,),
            )
            items = cursor.fetchall()
            for item in items:
                cursor.execute(
                    "SELECT 1 FROM inventory WHERE product_id = %s FOR UPDATE",
                    (item["product_id"],),
                )
                if not cursor.fetchone():
                    raise ValueError("Inventory record missing for a purchased product.")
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
                        "Approved purchase {}".format(purchase["purchase_number"]),
                        approver_id,
                    ],
                    include_branch=True,
                )
                cursor.execute(
                    f"INSERT INTO stock_history ({', '.join(f'`{c}`' for c in sh_cols)}) VALUES ({', '.join(['%s'] * len(sh_cols))})",
                    tuple(sh_vals),
                )
            paid_amount = float(purchase.get("approval_amount_paid") or 0)
            if paid_amount > 0:
                pay_cols, pay_vals = stamp_insert_tenant(
                    "payments",
                    ["purchase_id", "payment_method", "cash_amount", "total_paid"],
                    [purchase_id, 'Cash', paid_amount, paid_amount],
                    include_branch=True,
                )
                cursor.execute(
                    f"INSERT INTO payments ({', '.join(f'`{c}`' for c in pay_cols)}) VALUES ({', '.join(['%s'] * len(pay_cols))})",
                    tuple(pay_vals),
                )
            cursor.execute(
                """
                UPDATE purchases
                SET approval_status = 'Approved', approved_by = %s,
                    approved_by_type = %s, approved_at = NOW(),
                    payment_status = requested_payment_status
                WHERE id = %s
                """,
                (approver_id, approver_type, purchase_id),
            )
            conn.commit()
            return same_creator
        except Exception:
            if conn:
                conn.rollback()
            raise
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()

    @staticmethod
    def get_purchase_by_id(purchase_id):
        """Retrieves specific purchase summary within the current company & branch."""
        tc, tp = scoped_where_sql("purchases", alias="p", include_branch=True)
        query = f"""
            SELECT p.*, s.name as supplier_name, s.phone as supplier_phone, u.username as staff_name
            FROM purchases p
            LEFT JOIN suppliers s ON p.supplier_id = s.id
            LEFT JOIN users u ON p.created_by = u.id
            WHERE p.id = %s{tc}
        """
        return Database.fetch_one(query, (purchase_id, *tp))

    @staticmethod
    def get_pending_approvals():
        from utils.tenant import table_has_column
        tc, tp = scoped_where_sql("purchases", alias="p", include_branch=True)
        ts_col = "p.created_at" if table_has_column("purchases", "created_at") else "p.purchase_date"
        query = f"""
            SELECT p.id, p.purchase_number, p.grand_total, p.created_by,
                   p.created_by_type, p.approval_status, {ts_col} AS created_at,
                   s.name AS supplier_name
            FROM purchases p
            LEFT JOIN suppliers s ON s.id = p.supplier_id
            WHERE p.approval_status = 'Pending'{tc}
            ORDER BY {ts_col} ASC
        """
        return Database.fetch_all(query, tuple(tp))

    @staticmethod
    def get_purchase_items(purchase_id):
        """Retrieves item lines for a purchase invoice."""
        query = """
            SELECT pi.*, p.name as product_name, p.hsn_code
            FROM purchase_items pi
            JOIN products p ON pi.product_id = p.id
            WHERE pi.purchase_id = %s
        """
        return Database.fetch_all(query, (purchase_id,))

    @staticmethod
    def get_all_purchases(filters=None):
        """Retrieves all purchases scoped by company & branch with advanced filters."""
        tc, tp = scoped_where_sql("purchases", alias="p", include_branch=True)
        query = f"""
            SELECT 
                p.*, 
                s.name as supplier_name, 
                s.phone as supplier_phone,
                s.gst_number as supplier_gst,
                u.username as created_by_name,
                u.name as employee_name,
                (SELECT SUM(quantity) FROM purchase_items WHERE purchase_id = p.id) as total_items,
                0.00 as discount_amount
            FROM purchases p
            LEFT JOIN suppliers s ON p.supplier_id = s.id
            LEFT JOIN users u ON p.created_by = u.id
            WHERE 1=1{tc}
        """
        params = list(tp)
        
        if filters:
            if filters.get('date_from'):
                query += " AND DATE(p.purchase_date) >= %s"
                params.append(filters['date_from'])
            if filters.get('date_to'):
                query += " AND DATE(p.purchase_date) <= %s"
                params.append(filters['date_to'])
            if filters.get('supplier_id'):
                query += " AND p.supplier_id = %s"
                params.append(filters['supplier_id'])
            if filters.get('employee_id'):
                query += " AND p.created_by = %s"
                params.append(filters['employee_id'])
            if filters.get('payment_status'):
                query += " AND p.payment_status = %s"
                params.append(filters['payment_status'])
            if filters.get('payment_method'):
                query += " AND EXISTS (SELECT 1 FROM payments pay WHERE pay.purchase_id = p.id AND pay.payment_method = %s)"
                params.append(filters['payment_method'])
            if filters.get('min_amount'):
                query += " AND p.grand_total >= %s"
                params.append(filters['min_amount'])
            if filters.get('max_amount'):
                query += " AND p.grand_total <= %s"
                params.append(filters['max_amount'])
            if filters.get('product_id'):
                query += " AND EXISTS (SELECT 1 FROM purchase_items pi WHERE pi.purchase_id = p.id AND pi.product_id = %s)"
                params.append(filters['product_id'])
            if filters.get('search'):
                search_term = f"%{filters['search']}%"
                query += " AND (p.purchase_number LIKE %s OR s.name LIKE %s OR p.id LIKE %s)"
                params.extend([search_term, search_term, search_term])
                
        query += " ORDER BY p.purchase_date DESC"
        return Database.fetch_all(query, tuple(params))

    @staticmethod
    def get_purchase_summary_metrics(filters=None):
        """Calculates KPIs based on filtered purchases."""
        tc, tp = scoped_where_sql("purchases", alias="p", include_branch=True)
        query = f"""
            SELECT 
                COUNT(*) as total_purchases,
                COALESCE(SUM(p.grand_total), 0) as total_amount,
                COALESCE(SUM(p.tax_amount), 0) as total_gst,
                COUNT(DISTINCT p.supplier_id) as total_suppliers,
                COALESCE(AVG(p.grand_total), 0) as avg_purchase_value,
                SUM(CASE WHEN DATE(p.purchase_date) = CURDATE() THEN 1 ELSE 0 END) as today_purchases,
                SUM(CASE WHEN MONTH(p.purchase_date) = MONTH(CURDATE()) AND YEAR(p.purchase_date) = YEAR(CURDATE()) THEN 1 ELSE 0 END) as month_purchases
            FROM purchases p
            WHERE 1=1{tc}
        """
        params = list(tp)
        if filters:
            if filters.get('date_from'):
                query += " AND DATE(p.purchase_date) >= %s"
                params.append(filters['date_from'])
            if filters.get('date_to'):
                query += " AND DATE(p.purchase_date) <= %s"
                params.append(filters['date_to'])
            if filters.get('supplier_id'):
                query += " AND p.supplier_id = %s"
                params.append(filters['supplier_id'])
        
        res = Database.fetch_one(query, tuple(params))
        return res if res else {
            'total_purchases': 0, 'total_amount': 0, 'total_gst': 0, 
            'total_suppliers': 0, 'avg_purchase_value': 0, 
            'today_purchases': 0, 'month_purchases': 0
        }

    @staticmethod
    def get_purchase_charts_data(filters=None):
        """Generates chart data for Purchase Reports Dashboard."""
        tc, tp = scoped_where_sql("purchases", include_branch=True)
        ptc, ptp = scoped_where_sql("purchases", alias="p", include_branch=True)
        # 1. Monthly Purchases (Last 6 Months)
        monthly_query = f"""
            SELECT DATE_FORMAT(purchase_date, '%b %Y') as label, SUM(grand_total) as value
            FROM purchases
            WHERE purchase_date >= DATE_SUB(CURDATE(), INTERVAL 6 MONTH){tc}
            GROUP BY YEAR(purchase_date), MONTH(purchase_date)
            ORDER BY YEAR(purchase_date), MONTH(purchase_date)
        """
        
        # 2. Supplier Wise Purchases (Top 5)
        supplier_query = f"""
            SELECT COALESCE(s.name, 'Unknown') as label, SUM(p.grand_total) as value
            FROM purchases p
            LEFT JOIN suppliers s ON p.supplier_id = s.id
            WHERE 1=1{ptc}
            GROUP BY p.supplier_id
            ORDER BY value DESC
            LIMIT 5
        """
        
        # 3. GST Paid (Last 6 Months)
        gst_query = f"""
            SELECT DATE_FORMAT(purchase_date, '%b %Y') as label, SUM(tax_amount) as value
            FROM purchases
            WHERE purchase_date >= DATE_SUB(CURDATE(), INTERVAL 6 MONTH){tc}
            GROUP BY YEAR(purchase_date), MONTH(purchase_date)
            ORDER BY YEAR(purchase_date), MONTH(purchase_date)
        """
        
        # 4. Top Purchased Products (Top 5 by Quantity)
        product_query = f"""
            SELECT pr.name as label, SUM(pi.quantity) as value
            FROM purchase_items pi
            JOIN purchases p ON pi.purchase_id = p.id
            JOIN products pr ON pi.product_id = pr.id
            WHERE 1=1{ptc}
            GROUP BY pi.product_id
            ORDER BY value DESC
            LIMIT 5
        """
        
        # 5. Top Suppliers (By Count)
        top_supp_query = f"""
            SELECT COALESCE(s.name, 'Unknown') as label, COUNT(p.id) as value
            FROM purchases p
            LEFT JOIN suppliers s ON p.supplier_id = s.id
            WHERE 1=1{ptc}
            GROUP BY p.supplier_id
            ORDER BY value DESC
            LIMIT 5
        """
        
        return {
            'monthly': Database.fetch_all(monthly_query, tuple(tp)),
            'supplier_wise': Database.fetch_all(supplier_query, tuple(ptp)),
            'gst_paid': Database.fetch_all(gst_query, tuple(tp)),
            'top_products': Database.fetch_all(product_query, tuple(ptp)),
            'top_suppliers': Database.fetch_all(top_supp_query, tuple(ptp))
        }
