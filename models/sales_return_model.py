from database import Database
from datetime import datetime

class SalesReturnModel:
    @staticmethod
    def get_all_returns():
        query = """
            SELECT r.*, c.name as customer_name, u.name as cashier_name
            FROM sales_returns r
            LEFT JOIN customers c ON r.customer_id = c.id
            LEFT JOIN users u ON r.created_by = u.id
            ORDER BY r.return_date DESC
        """
        return Database.fetch_all(query)

    @staticmethod
    def get_return_by_id(return_id):
        query = """
            SELECT r.*, c.name as customer_name, u.name as cashier_name
            FROM sales_returns r
            LEFT JOIN customers c ON r.customer_id = c.id
            LEFT JOIN users u ON r.created_by = u.id
            WHERE r.id = %s
        """
        ret = Database.fetch_one(query, (return_id,))
        if ret:
            items_query = """
                SELECT ri.*, p.name as product_name, p.barcode
                FROM sales_return_items ri
                JOIN products p ON ri.product_id = p.id
                WHERE ri.return_id = %s
            """
            ret['items'] = Database.fetch_all(items_query, (return_id,))
        return ret

    @staticmethod
    def create_return(invoice_number, original_sale_id, customer_id, return_items,
                      reason, created_by, created_by_type="user"):
        """
        Creates a pending sales return request. Inventory and balances change on approval.
        return_items = [{'product_id': 1, 'quantity': 2, 'refund_price': 100.00}, ...]
        """
        conn = None
        cursor = None
        try:
            conn = Database.get_connection()
            cursor = conn.cursor()
            conn.start_transaction()
            cursor.execute(
                "SELECT status FROM sales WHERE id = %s FOR UPDATE",
                (original_sale_id,),
            )
            sale = cursor.fetchone()
            if not sale or sale[0] == "Voided":
                raise ValueError("A voided or missing invoice cannot be returned.")

            # Calculate total refund
            total_refund = sum(float(item['quantity']) * float(item['refund_price']) for item in return_items)
            return_number = f"RET-{datetime.now().strftime('%Y%m%d%H%M%S%f')}"

            # Insert into sales_returns
            query_return = """
                INSERT INTO sales_returns
                    (return_number, original_sale_id, invoice_number, customer_id,
                     total_refund, created_by, created_by_type, reason, approval_status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'Pending')
            """
            cursor.execute(
                query_return,
                (
                    return_number, original_sale_id, invoice_number, customer_id,
                    total_refund, created_by, created_by_type, reason,
                ),
            )
            return_id = cursor.lastrowid

            # Insert items and update stock
            for item in return_items:
                qty = int(item['quantity'])
                if qty <= 0:
                    continue

                cursor.execute(
                    "SELECT quantity FROM sale_items WHERE sale_id = %s AND product_id = %s",
                    (original_sale_id, item['product_id'])
                )
                sold_row = cursor.fetchone()
                if not sold_row:
                    raise ValueError("The selected product was not sold on this invoice.")

                cursor.execute(
                    "SELECT COALESCE(SUM(quantity), 0) FROM sales_return_items ri JOIN sales_returns r ON r.id = ri.return_id WHERE r.original_sale_id = %s AND ri.product_id = %s",
                    (original_sale_id, item['product_id'])
                )
                already_returned = int(cursor.fetchone()[0])
                if already_returned + qty > int(sold_row[0]):
                    raise ValueError("Returned quantity exceeds the quantity originally sold.")

                query_item = """
                    INSERT INTO sales_return_items (return_id, product_id, quantity, refund_price, total_refund)
                    VALUES (%s, %s, %s, %s, %s)
                """
                refund_price = float(item['refund_price'])
                cursor.execute(query_item, (return_id, item['product_id'], qty, refund_price, qty * refund_price))

            conn.commit()
            return True, return_id

        except Exception as e:
            if conn:
                conn.rollback()
            return False, str(e)
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()

    @staticmethod
    def approve_return(return_id, approver_id, allow_self_approval=False,
                       approver_type="user"):
        conn = None
        cursor = None
        try:
            conn = Database.get_connection()
            conn.autocommit = False
            cursor = conn.cursor(dictionary=True)
            cursor.execute(
                "SELECT * FROM sales_returns WHERE id = %s FOR UPDATE",
                (return_id,),
            )
            record = cursor.fetchone()
            if not record:
                raise ValueError("Return not found.")
            if record["approval_status"] != "Pending":
                raise ValueError("Only pending returns can be approved.")
            same_creator = (
                str(record.get("created_by")) == str(approver_id)
                and record.get("created_by_type", "user") == approver_type
            )
            if same_creator and not allow_self_approval:
                raise ValueError("A different user must approve this return.")

            cursor.execute(
                "SELECT product_id, quantity FROM sales_return_items WHERE return_id = %s",
                (return_id,),
            )
            items = cursor.fetchall()
            for item in items:
                cursor.execute(
                    "SELECT 1 FROM inventory WHERE product_id = %s FOR UPDATE",
                    (item["product_id"],),
                )
                if not cursor.fetchone():
                    raise ValueError("Inventory record missing for a returned product.")
                cursor.execute(
                    "UPDATE products SET stock_quantity = stock_quantity + %s WHERE id = %s",
                    (item["quantity"], item["product_id"]),
                )
                cursor.execute(
                    "UPDATE inventory SET current_stock = current_stock + %s WHERE product_id = %s",
                    (item["quantity"], item["product_id"]),
                )
                cursor.execute(
                    """
                    INSERT INTO stock_history
                        (product_id, transaction_type, quantity, reason, user_id)
                    VALUES (%s, 'Stock In', %s, %s, %s)
                    """,
                    (
                        item["product_id"], item["quantity"],
                        "Approved sales return #{}".format(return_id), approver_id,
                    ),
                )
            if record.get("customer_id") and float(record["total_refund"]) > 0:
                cursor.execute(
                    """
                    INSERT INTO customer_ledgers
                        (customer_id, transaction_type, amount, reference_sale_id, description)
                    VALUES (%s, 'Credit', %s, %s, %s)
                    """,
                    (
                        record["customer_id"], record["total_refund"],
                        record["original_sale_id"],
                        "Approved refund for Return #{}".format(return_id),
                    ),
                )
                cursor.execute(
                    """
                    UPDATE customers
                    SET balance = GREATEST(balance - %s, 0),
                        outstanding_balance = GREATEST(outstanding_balance - %s, 0)
                    WHERE id = %s
                    """,
                    (
                        record["total_refund"], record["total_refund"],
                        record["customer_id"],
                    ),
                )
            cursor.execute(
                """
                UPDATE sales_returns
                SET approval_status = 'Approved', approved_by = %s,
                    approved_by_type = %s, approved_at = NOW()
                WHERE id = %s
                """,
                (approver_id, approver_type, return_id),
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
