from database import Database
from utils.tenant import scoped_where_sql, stamp_insert_tenant


class SupplierModel:
    """Manages supplier credentials, contact details, and catalog imports."""

    @staticmethod
    def create_supplier(name, contact_person, phone, email, address, gst_number, company_id=None):
        """Creates supplier registry scoped to the current company."""
        cols = ["name", "contact_person", "phone", "email", "address", "gst_number"]
        vals = [name, contact_person, phone, email, address, gst_number]
        cols, vals = stamp_insert_tenant("suppliers", cols, vals, company_id=company_id)
        col_sql = ", ".join(f"`{c}`" for c in cols)
        ph = ", ".join(["%s"] * len(cols))
        return Database.execute_query(f"INSERT INTO suppliers ({col_sql}) VALUES ({ph})", tuple(vals))

    @staticmethod
    def update_supplier(supplier_id, name, contact_person, phone, email, address, gst_number):
        """Updates supplier specifications."""
        tc, tp = scoped_where_sql("suppliers")
        query = f"""
            UPDATE suppliers 
            SET name = %s, contact_person = %s, phone = %s, email = %s, address = %s, gst_number = %s
            WHERE id = %s{tc}
        """
        return Database.execute_query(query, (name, contact_person, phone, email, address, gst_number, supplier_id, *tp)) >= 0

    @staticmethod
    def delete_supplier(supplier_id):
        """Deactivates a supplier while preserving purchase references."""
        tc, tp = scoped_where_sql("suppliers")
        return Database.execute_query(f"UPDATE suppliers SET is_active = 0 WHERE id = %s{tc}", (supplier_id, *tp)) >= 0

    @staticmethod
    def get_supplier_by_id(supplier_id):
        """Fetches supplier data by ID within the current company."""
        tc, tp = scoped_where_sql("suppliers")
        return Database.fetch_one(f"SELECT * FROM suppliers WHERE id = %s{tc}", (supplier_id, *tp))

    @staticmethod
    def get_all_suppliers(search_term=None):
        """Retrieves suppliers filtered by company and search terms."""
        tc, tp = scoped_where_sql("suppliers")
        query = f"SELECT * FROM suppliers WHERE is_active = 1{tc}"
        params = list(tp)
        if search_term:
            query += " AND (name LIKE %s OR contact_person LIKE %s OR phone LIKE %s)"
            pattern = f"%{search_term}%"
            params.extend([pattern, pattern, pattern])
        query += " ORDER BY name ASC"
        return Database.fetch_all(query, tuple(params))

    @staticmethod
    def get_purchase_history(supplier_id):
        """Fetches purchase transactions ledger for the supplier within the current company."""
        tc, tp = scoped_where_sql("purchases", alias="p", include_branch=True)
        query = f"""
            SELECT p.id, p.purchase_number, p.purchase_date, p.grand_total, p.payment_status, u.username as staff
            FROM purchases p
            LEFT JOIN users u ON p.created_by = u.id
            WHERE p.supplier_id = %s{tc}
            ORDER BY p.purchase_date DESC
        """
        return Database.fetch_all(query, (supplier_id, *tp))
