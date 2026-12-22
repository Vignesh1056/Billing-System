from database import Database

class SupplierModel:
    """Manages supplier credentials, contact details, and catalog imports."""

    @staticmethod
    def create_supplier(name, contact_person, phone, email, address, gst_number):
        """Creates supplier registry."""
        query = """
            INSERT INTO suppliers (name, contact_person, phone, email, address, gst_number)
            VALUES (%s, %s, %s, %s, %s, %s)
        """
        try:
            return Database.execute_query(query, (name, contact_person, phone, email, address, gst_number))
        except Exception as e:
            raise e

    @staticmethod
    def update_supplier(supplier_id, name, contact_person, phone, email, address, gst_number):
        """Updates supplier specifications."""
        query = """
            UPDATE suppliers 
            SET name = %s, contact_person = %s, phone = %s, email = %s, address = %s, gst_number = %s
            WHERE id = %s
        """
        try:
            return Database.execute_query(query, (name, contact_person, phone, email, address, gst_number, supplier_id)) >= 0
        except Exception as e:
            raise e

    @staticmethod
    def delete_supplier(supplier_id):
        """Deactivates a supplier while preserving purchase references."""
        query = "UPDATE suppliers SET is_active = 0 WHERE id = %s"
        return Database.execute_query(query, (supplier_id,)) >= 0

    @staticmethod
    def get_supplier_by_id(supplier_id):
        """Fetches supplier data by ID."""
        query = "SELECT * FROM suppliers WHERE id = %s"
        return Database.fetch_one(query, (supplier_id,))

    @staticmethod
    def get_all_suppliers(search_term=None):
        """Retrieves suppliers filtered by search terms."""
        query = "SELECT * FROM suppliers WHERE is_active = 1"
        params = []
        if search_term:
            query += " AND (name LIKE %s OR contact_person LIKE %s OR phone LIKE %s)"
            pattern = f"%{search_term}%"
            params.extend([pattern, pattern, pattern])
        query += " ORDER BY name ASC"
        return Database.fetch_all(query, tuple(params))

    @staticmethod
    def get_purchase_history(supplier_id):
        """Fetches purchase transactions ledger for the supplier."""
        query = """
            SELECT p.id, p.purchase_number, p.purchase_date, p.grand_total, p.payment_status, u.username as staff
            FROM purchases p
            LEFT JOIN users u ON p.created_by = u.id
            WHERE p.supplier_id = %s
            ORDER BY p.purchase_date DESC
        """
        return Database.fetch_all(query, (supplier_id,))
