from database import Database
from utils.tenant import scoped_where_sql, stamp_insert_tenant


class CustomerModel:
    """Manages customer listings, CRUD operations, outstanding balances, and purchase logs."""

    @staticmethod
    def create_customer(name, phone, email, address, gst_number, balance=0.00, credit_balance=0.00, outstanding_balance=0.00, reward_points=0, membership_tier='Standard', company_id=None):
        """Creates a customer record scoped to the current company."""
        cols = ["name", "phone", "email", "address", "gst_number", "balance", "credit_balance", "outstanding_balance", "reward_points", "membership_tier"]
        vals = [name, phone, email, address, gst_number, balance, credit_balance, outstanding_balance, reward_points, membership_tier]
        cols, vals = stamp_insert_tenant("customers", cols, vals, company_id=company_id)
        col_sql = ", ".join(f"`{c}`" for c in cols)
        ph = ", ".join(["%s"] * len(cols))
        return Database.execute_query(f"INSERT INTO customers ({col_sql}) VALUES ({ph})", tuple(vals))

    @staticmethod
    def update_customer(customer_id, name, phone, email, address, gst_number, balance, credit_balance=0.00, outstanding_balance=0.00, reward_points=0, membership_tier='Standard'):
        """Updates customer contact details and outstanding ledger balances."""
        tc, tp = scoped_where_sql("customers")
        query = f"""
            UPDATE customers 
            SET name = %s, phone = %s, email = %s, address = %s, gst_number = %s, balance = %s,
                credit_balance = %s, outstanding_balance = %s, reward_points = %s, membership_tier = %s
            WHERE id = %s{tc}
        """
        return Database.execute_query(query, (name, phone, email, address, gst_number, balance, credit_balance, outstanding_balance, reward_points, membership_tier, customer_id, *tp)) >= 0

    @staticmethod
    def delete_customer(customer_id):
        """Deactivates a customer while preserving invoice and ledger references."""
        tc, tp = scoped_where_sql("customers")
        return Database.execute_query(f"UPDATE customers SET is_active = 0 WHERE id = %s{tc}", (customer_id, *tp)) >= 0

    @staticmethod
    def get_customer_by_id(customer_id):
        """Retrieves details of a customer by ID within the current company."""
        tc, tp = scoped_where_sql("customers")
        return Database.fetch_one(f"SELECT * FROM customers WHERE id = %s{tc}", (customer_id, *tp))

    @staticmethod
    def get_customer_by_phone(phone):
        """Retrieves customer by phone number within the current company."""
        tc, tp = scoped_where_sql("customers")
        return Database.fetch_one(f"SELECT * FROM customers WHERE phone = %s AND is_active = 1{tc}", (phone, *tp))

    @staticmethod
    def get_all_customers(search_term=None):
        """Fetches customers filtered by company and search parameters."""
        tc, tp = scoped_where_sql("customers")
        query = f"SELECT * FROM customers WHERE is_active = 1{tc}"
        params = list(tp)
        if search_term:
            query += " AND (name LIKE %s OR phone LIKE %s OR email LIKE %s)"
            pattern = f"%{search_term}%"
            params.extend([pattern, pattern, pattern])
        query += " ORDER BY name ASC"
        return Database.fetch_all(query, tuple(params))

    @staticmethod
    def adjust_balance(customer_id, amount):
        """Adds or subtracts outstanding account balances (sales on credit, payments)."""
        tc, tp = scoped_where_sql("customers")
        return Database.execute_query(f"UPDATE customers SET balance = balance + %s WHERE id = %s{tc}", (amount, customer_id, *tp)) >= 0

    @staticmethod
    def get_purchase_history(customer_id):
        """Gets sales invoices registered to the customer within the current company."""
        tc, tp = scoped_where_sql("sales", alias="s", include_branch=True)
        query = f"""
            SELECT s.id, s.invoice_number, s.sale_date, s.grand_total, p.payment_method, u.username as cashier
            FROM sales s
            LEFT JOIN payments p ON s.id = p.sale_id
            LEFT JOIN users u ON s.created_by = u.id
            WHERE s.customer_id = %s{tc}
            ORDER BY s.sale_date DESC
        """
        return Database.fetch_all(query, (customer_id, *tp))
