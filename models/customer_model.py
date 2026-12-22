from database import Database

class CustomerModel:
    """Manages customer listings, CRUD operations, outstanding balances, and purchase logs."""

    @staticmethod
    def create_customer(name, phone, email, address, gst_number, balance=0.00, credit_balance=0.00, outstanding_balance=0.00, reward_points=0, membership_tier='Standard'):
        """Creates a customer record."""
        query = """
            INSERT INTO customers (name, phone, email, address, gst_number, balance, credit_balance, outstanding_balance, reward_points, membership_tier)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        try:
            return Database.execute_query(query, (name, phone, email, address, gst_number, balance, credit_balance, outstanding_balance, reward_points, membership_tier))
        except Exception as e:
            raise e

    @staticmethod
    def update_customer(customer_id, name, phone, email, address, gst_number, balance, credit_balance=0.00, outstanding_balance=0.00, reward_points=0, membership_tier='Standard'):
        """Updates customer contact details and outstanding ledger balances."""
        query = """
            UPDATE customers 
            SET name = %s, phone = %s, email = %s, address = %s, gst_number = %s, balance = %s,
                credit_balance = %s, outstanding_balance = %s, reward_points = %s, membership_tier = %s
            WHERE id = %s
        """
        try:
            return Database.execute_query(query, (name, phone, email, address, gst_number, balance, credit_balance, outstanding_balance, reward_points, membership_tier, customer_id)) >= 0
        except Exception as e:
            raise e

    @staticmethod
    def delete_customer(customer_id):
        """Deactivates a customer while preserving invoice and ledger references."""
        query = "UPDATE customers SET is_active = 0 WHERE id = %s"
        return Database.execute_query(query, (customer_id,)) >= 0

    @staticmethod
    def get_customer_by_id(customer_id):
        """Retrieves details of a customer by ID."""
        query = "SELECT * FROM customers WHERE id = %s"
        return Database.fetch_one(query, (customer_id,))

    @staticmethod
    def get_customer_by_phone(phone):
        """Retrieves customer by phone number (used in billing)."""
        query = "SELECT * FROM customers WHERE phone = %s AND is_active = 1"
        return Database.fetch_one(query, (phone,))

    @staticmethod
    def get_all_customers(search_term=None):
        """Fetches customers filtered by search parameters."""
        query = "SELECT * FROM customers WHERE is_active = 1"
        params = []
        if search_term:
            query += " AND (name LIKE %s OR phone LIKE %s OR email LIKE %s)"
            pattern = f"%{search_term}%"
            params.extend([pattern, pattern, pattern])
        query += " ORDER BY name ASC"
        return Database.fetch_all(query, tuple(params))

    @staticmethod
    def adjust_balance(customer_id, amount):
        """Adds or subtracts outstanding account balances (sales on credit, payments)."""
        query = "UPDATE customers SET balance = balance + %s WHERE id = %s"
        return Database.execute_query(query, (amount, customer_id)) >= 0

    @staticmethod
    def get_purchase_history(customer_id):
        """Gets sales invoices registered to the customer."""
        query = """
            SELECT s.id, s.invoice_number, s.sale_date, s.grand_total, p.payment_method, u.username as cashier
            FROM sales s
            LEFT JOIN payments p ON s.id = p.sale_id
            LEFT JOIN users u ON s.created_by = u.id
            WHERE s.customer_id = %s
            ORDER BY s.sale_date DESC
        """
        return Database.fetch_all(query, (customer_id,))
