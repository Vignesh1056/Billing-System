from database import Database
from models.log_model import AuditLogModel
from utils.tenant import scoped_where_sql, stamp_insert_tenant

class ProductModel:
    """Manages products, inventory stock levels, categories, and stock history."""

    @classmethod
    def create_product(cls, name, category_id, barcode, gst_percent, hsn_code, purchase_price, selling_price, mrp, stock_quantity, min_stock, unit='pcs', discount=0.00, expiry_date=None, product_image=None, user_id=None):
        """Creates a product and triggers inventory seeding and logs stock input."""
        p_cols = ["name", "category_id", "barcode", "gst_percent", "hsn_code", "purchase_price", "selling_price", "mrp", "stock_quantity", "min_stock", "unit", "discount", "expiry_date", "product_image"]
        p_vals = [name, category_id, barcode, gst_percent, hsn_code, purchase_price, selling_price, mrp, stock_quantity, min_stock, unit, discount, expiry_date, product_image]
        p_cols, p_vals = stamp_insert_tenant("products", p_cols, p_vals)
        query = f"INSERT INTO products ({', '.join(f'`{c}`' for c in p_cols)}) VALUES ({', '.join(['%s'] * len(p_cols))})"
        params = tuple(p_vals)

        conn = None
        cursor = None
        try:
            conn = Database.get_connection()
            conn.autocommit = False
            cursor = conn.cursor()
            cursor.execute(query, params)
            product_id = cursor.lastrowid
            i_cols, i_vals = stamp_insert_tenant("inventory", ["product_id", "current_stock"], [product_id, stock_quantity], include_branch=True)
            cursor.execute(f"INSERT INTO inventory ({', '.join(f'`{c}`' for c in i_cols)}) VALUES ({', '.join(['%s'] * len(i_cols))})", tuple(i_vals))
            if stock_quantity > 0:
                sh_cols, sh_vals = stamp_insert_tenant("stock_history", ["product_id", "transaction_type", "quantity", "reason", "user_id"], [product_id, "Stock In", stock_quantity, "Initial product load", user_id], include_branch=True)
                cursor.execute(
                    f"INSERT INTO stock_history ({', '.join(f'`{c}`' for c in sh_cols)}) VALUES ({', '.join(['%s'] * len(sh_cols))})",
                    tuple(sh_vals)
                )
            conn.commit()
            if stock_quantity <= min_stock:
                cls.create_low_stock_notification(name, stock_quantity)
            return product_id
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
    def update_product(cls, product_id, name, category_id, barcode, gst_percent, hsn_code, purchase_price, selling_price, mrp, stock_quantity, min_stock, unit='pcs', discount=0.00, expiry_date=None, product_image=None, user_id=None):
        """Updates product information and adjusts inventory levels."""
        # Find current stock
        old_product = cls.get_product_by_id(product_id)
        if not old_product:
            return False

        old_stock = old_product['stock_quantity']
        tc, tp = scoped_where_sql("products")
        query = f"""
            UPDATE products 
            SET name = %s, category_id = %s, barcode = %s, gst_percent = %s, hsn_code = %s, 
                purchase_price = %s, selling_price = %s, mrp = %s, stock_quantity = %s, min_stock = %s,
                unit = %s, discount = %s, expiry_date = %s, product_image = %s
            WHERE id = %s{tc}
        """
        params = (name, category_id, barcode, gst_percent, hsn_code, purchase_price, selling_price, mrp, stock_quantity, min_stock, unit, discount, expiry_date, product_image, product_id, *tp)
        
        try:
            affected = Database.execute_query(query, params)
            
            # Sync with inventory table
            itc, itp = scoped_where_sql("inventory", include_branch=True)
            Database.execute_query(f"UPDATE inventory SET current_stock = %s WHERE product_id = %s{itc}", (stock_quantity, product_id, *itp))
            
            # Log adjustment if stock changed
            diff = stock_quantity - old_stock
            if diff != 0:
                tx_type = "Stock In" if diff > 0 else "Stock Out"
                cls.log_stock_transaction(product_id, tx_type, abs(diff), f"Manual stock adjustment from {old_stock} to {stock_quantity}", user_id)
                
            if stock_quantity <= min_stock:
                cls.create_low_stock_notification(name, stock_quantity)
                
            return True
        except Exception as e:
            raise e

    @staticmethod
    def delete_product(product_id):
        """Deactivates a product without removing invoice or inventory history."""
        tc, tp = scoped_where_sql("products")
        query = f"UPDATE products SET is_active = 0 WHERE id = %s{tc}"
        return Database.execute_query(query, (product_id, *tp)) >= 0

    @staticmethod
    def get_product_by_id(product_id):
        """Fetches product details by ID within the current company."""
        tc, tp = scoped_where_sql("products")
        return Database.fetch_one(f"SELECT * FROM products WHERE id = %s AND is_active = 1{tc}", (product_id, *tp))

    @staticmethod
    def get_product_by_barcode(barcode):
        """Fetches product details by barcode scan within the current company."""
        tc, tp = scoped_where_sql("products")
        return Database.fetch_one(f"SELECT * FROM products WHERE barcode = %s AND is_active = 1{tc}", (barcode, *tp))

    @staticmethod
    def get_all_products(filters=None):
        """Fetches products with category metadata and applies company/branch filters."""
        tc, tp = scoped_where_sql("products", alias="p")
        query = f"""
            SELECT p.*, c.name as category_name
            FROM products p
            LEFT JOIN categories c ON p.category_id = c.id
            WHERE p.is_active = 1{tc}
        """
        params = list(tp)
        if filters:
            if isinstance(filters, dict):
                if filters.get('search'):
                    query += " AND (p.name LIKE %s OR p.barcode LIKE %s OR p.hsn_code LIKE %s OR c.name LIKE %s)"
                    search_pattern = f"%{filters['search']}%"
                    params.extend([search_pattern, search_pattern, search_pattern, search_pattern])
                if filters.get('category_id'):
                    query += " AND p.category_id = %s"
                    params.append(filters['category_id'])
                if filters.get('status'):
                    if filters['status'] == 'In Stock':
                        query += " AND p.stock_quantity > p.min_stock"
                    elif filters['status'] == 'Low Stock':
                        query += " AND p.stock_quantity > 0 AND p.stock_quantity <= p.min_stock"
                    elif filters['status'] == 'Out of Stock':
                        query += " AND p.stock_quantity <= 0"
            else: # Fallback if passed string directly
                query += " AND (p.name LIKE %s OR p.barcode LIKE %s OR p.hsn_code LIKE %s OR c.name LIKE %s)"
                search_pattern = f"%{filters}%"
                params.extend([search_pattern, search_pattern, search_pattern, search_pattern])
                
        query += " ORDER BY p.name ASC"
        return Database.fetch_all(query, tuple(params))

    @staticmethod
    def get_stock_summary_metrics(filters=None):
        """Calculates KPIs based on filtered products."""
        tc, tp = scoped_where_sql("products", alias="p")
        query = f"""
            SELECT 
                COUNT(*) as total_products,
                COALESCE(SUM(p.stock_quantity), 0) as total_stock_qty,
                COALESCE(SUM(p.stock_quantity * p.purchase_price), 0) as total_stock_value,
                SUM(CASE WHEN p.stock_quantity <= 0 THEN 1 ELSE 0 END) as out_of_stock,
                SUM(CASE WHEN p.stock_quantity > 0 AND p.stock_quantity <= p.min_stock THEN 1 ELSE 0 END) as low_stock
            FROM products p
            WHERE p.is_active = 1{tc}
        """
        params = list(tp)
        if filters and isinstance(filters, dict):
            if filters.get('category_id'):
                query += " AND p.category_id = %s"
                params.append(filters['category_id'])
            
        res = Database.fetch_one(query, tuple(params))
        return res if res else {
            'total_products': 0, 'total_stock_qty': 0, 'total_stock_value': 0, 
            'out_of_stock': 0, 'low_stock': 0
        }

    @staticmethod
    def get_stock_charts_data(filters=None):
        """Generates chart data for Stock Reports Dashboard."""
        ptc, ptp = scoped_where_sql("products", alias="p")
        tc, tp = scoped_where_sql("products")
        # 1. Stock Distribution by Category (Qty)
        category_qty_query = f"""
            SELECT COALESCE(c.name, 'Uncategorized') as label, SUM(p.stock_quantity) as value
            FROM products p
            LEFT JOIN categories c ON p.category_id = c.id
            WHERE p.is_active = 1{ptc}
            GROUP BY p.category_id
            ORDER BY value DESC
        """
        
        # 2. Stock Value by Category (Value)
        category_val_query = f"""
            SELECT COALESCE(c.name, 'Uncategorized') as label, SUM(p.stock_quantity * p.purchase_price) as value
            FROM products p
            LEFT JOIN categories c ON p.category_id = c.id
            WHERE p.is_active = 1{ptc}
            GROUP BY p.category_id
            ORDER BY value DESC
        """
        
        # 3. Top 5 Highest Stock Items (Qty)
        top_items_query = f"""
            SELECT name as label, stock_quantity as value
            FROM products
            WHERE is_active = 1{tc}
            ORDER BY stock_quantity DESC
            LIMIT 5
        """
        
        # 4. Low Stock Alerts (Lowest Qty but > 0)
        low_stock_query = f"""
            SELECT name as label, stock_quantity as value
            FROM products
            WHERE is_active = 1 AND stock_quantity > 0 AND stock_quantity <= min_stock{tc}
            ORDER BY stock_quantity ASC
            LIMIT 10
        """
        
        return {
            'category_qty': Database.fetch_all(category_qty_query, tuple(ptp)),
            'category_val': Database.fetch_all(category_val_query, tuple(ptp)),
            'top_items': Database.fetch_all(top_items_query, tuple(tp)),
            'low_stock': Database.fetch_all(low_stock_query, tuple(tp))
        }

    # Categories
    @staticmethod
    def get_categories():
        """Fetches categories catalog within the current company."""
        tc, tp = scoped_where_sql("categories")
        return Database.fetch_all(f"SELECT * FROM categories WHERE is_active = 1{tc} ORDER BY name ASC", tuple(tp))

    @staticmethod
    def add_category(name, description=""):
        """Adds a new category scoped to the current company."""
        cols, vals = stamp_insert_tenant("categories", ["name", "description"], [name, description])
        return Database.execute_query(f"INSERT INTO categories ({', '.join(f'`{c}`' for c in cols)}) VALUES ({', '.join(['%s'] * len(cols))})", tuple(vals))

    @staticmethod
    def update_category(category_id, name, description=""):
        """Updates an existing category within the current company."""
        tc, tp = scoped_where_sql("categories")
        query = f"UPDATE categories SET name = %s, description = %s WHERE id = %s{tc}"
        return Database.execute_query(query, (name, description, category_id, *tp))

    @staticmethod
    def delete_category(category_id):
        """Deletes a category from system within the current company."""
        tc, tp = scoped_where_sql("categories")
        query = f"UPDATE categories SET is_active = 0 WHERE id = %s{tc}"
        return Database.execute_query(query, (category_id, *tp)) >= 0

    # Stock adjustment and transactions
    @staticmethod
    def log_stock_transaction(product_id, transaction_type, quantity, reason, user_id):
        """Inserts a stock transaction log stamped with company & branch."""
        cols, vals = stamp_insert_tenant("stock_history", ["product_id", "transaction_type", "quantity", "reason", "user_id"], [product_id, transaction_type, quantity, reason, user_id], include_branch=True)
        Database.execute_query(f"INSERT INTO stock_history ({', '.join(f'`{c}`' for c in cols)}) VALUES ({', '.join(['%s'] * len(cols))})", tuple(vals))

    @staticmethod
    def create_low_stock_notification(product_name, quantity):
        """Generates low stock dashboard alert notifications."""
        title = "Low Stock Alert"
        message = f"Product '{product_name}' has low stock levels. Current count: {quantity} items remaining."
        
        # Check if identical alert already exists to prevent duplication
        check_query = "SELECT id FROM notifications WHERE title = %s AND message = %s AND is_read = 0"
        exists = Database.fetch_one(check_query, (title, message))
        if not exists:
            query = "INSERT INTO notifications (title, message) VALUES (%s, %s)"
            Database.execute_query(query, (title, message))

    @staticmethod
    def get_low_stock_products():
        """Fetches products that are below their designated minimum threshold."""
        tc, tp = scoped_where_sql("products", alias="p")
        query = f"""
            SELECT p.*, c.name as category_name
            FROM products p
            LEFT JOIN categories c ON p.category_id = c.id
            WHERE p.is_active = 1 AND p.stock_quantity <= p.min_stock{tc}
            ORDER BY p.stock_quantity ASC
        """
        return Database.fetch_all(query, tuple(tp))

    @staticmethod
    def deduct_stock(product_id, qty, user_id=None):
        """Deducts stock on POS sales and logs transaction."""
        query = "UPDATE products SET stock_quantity = stock_quantity - %s WHERE id = %s"
        Database.execute_query(query, (qty, product_id))
        
        # Update inventory table
        Database.execute_query("UPDATE inventory SET current_stock = current_stock - %s WHERE product_id = %s", (qty, product_id))
        
        # Audit log stock history
        ProductModel.log_stock_transaction(product_id, "Stock Out", qty, "POS Sale auto deduction", user_id)

    @staticmethod
    def add_stock(product_id, qty, user_id=None):
        """Adds stock on supplier purchases or adjustment and logs transaction."""
        query = "UPDATE products SET stock_quantity = stock_quantity + %s WHERE id = %s"
        Database.execute_query(query, (qty, product_id))
        
        # Update inventory table
        Database.execute_query("UPDATE inventory SET current_stock = current_stock + %s WHERE product_id = %s", (qty, product_id))
        
        # Audit log stock history
        ProductModel.log_stock_transaction(product_id, "Stock In", qty, "Supplier purchase stock input", user_id)

    # Product Images management
    @staticmethod
    def add_product_image(product_id, image_path, is_primary=True):
        """Saves a product image path reference."""
        if is_primary:
            # Clear other primary tags
            Database.execute_query("UPDATE product_images SET is_primary = FALSE WHERE product_id = %s", (product_id,))
        query = "INSERT INTO product_images (product_id, image_path, is_primary) VALUES (%s, %s, %s)"
        return Database.execute_query(query, (product_id, image_path, is_primary))

    @staticmethod
    def get_product_images(product_id):
        """Retrieves image list for product."""
        query = "SELECT * FROM product_images WHERE product_id = %s"
        return Database.fetch_all(query, (product_id,))
        
    @staticmethod
    def get_stock_history(product_id=None):
        """Fetches transactions audit log for products within the current company & branch."""
        tc, tp = scoped_where_sql("stock_history", alias="sh", include_branch=True)
        query = f"""
            SELECT sh.*, p.name as product_name, u.username
            FROM stock_history sh
            JOIN products p ON sh.product_id = p.id
            LEFT JOIN users u ON sh.user_id = u.id
            WHERE 1=1{tc}
        """
        params = list(tp)
        if product_id:
            query += " AND sh.product_id = %s"
            params.append(product_id)
        query += " ORDER BY sh.transaction_date DESC"
        return Database.fetch_all(query, tuple(params))
