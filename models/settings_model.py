from database import Database

class SettingsModel:
    """Manages company settings, visual themes, coupon codes, and system notifications."""

    @staticmethod
    def get_settings():
        """Fetches the company settings (always row ID=1). Seeds a default if empty."""
        query = "SELECT * FROM company_settings WHERE id = 1"
        settings = Database.fetch_one(query)
        if not settings:
            # Seed default settings
            seed_query = """
                INSERT INTO company_settings (id, company_name, logo_path, gst_number, phone, email, address, currency, theme)
                VALUES (1, 'RAM SUBASH BILLING SOFTWARE', 'assets/logo.png', '33AAAAA1111A1Z1', '9988776655', 'sales@ramsubash.com', '123, Main Bazaar Street, Chennai, Tamil Nadu, 600001', '₹', 'Dark')
            """
            Database.execute_query(seed_query)
            settings = Database.fetch_one(query)
        return settings

    @staticmethod
    def update_settings(company_name, logo_path, gst_number, phone, email, address, currency, theme):
        """Updates the company setting variables."""
        # Ensure setting row exists first
        SettingsModel.get_settings()
        query = """
            UPDATE company_settings 
            SET company_name = %s, logo_path = %s, gst_number = %s, phone = %s, email = %s, 
                address = %s, currency = %s, theme = %s
            WHERE id = 1
        """
        params = (company_name, logo_path, gst_number, phone, email, address, currency, theme)
        return Database.execute_query(query, params) >= 0

    @staticmethod
    def update_security_settings(session_timeout, warning_countdown):
        """Updates the security session timeout settings."""
        SettingsModel.get_settings()
        query = """
            UPDATE company_settings
            SET session_timeout = %s, warning_countdown = %s
            WHERE id = 1
        """
        return Database.execute_query(query, (session_timeout, warning_countdown)) >= 0

    # System notifications
    @staticmethod
    def get_unread_notifications():
        """Retrieves unread notifications list."""
        query = "SELECT * FROM notifications WHERE is_read = 0 ORDER BY created_at DESC"
        return Database.fetch_all(query)

    @staticmethod
    def mark_notification_as_read(notif_id):
        """Marks notification read to hide from alerts."""
        query = "UPDATE notifications SET is_read = 1 WHERE id = %s"
        return Database.execute_query(query, (notif_id,)) >= 0

    @staticmethod
    def add_notification(title, message):
        """Creates alert notifications."""
        query = "INSERT INTO notifications (title, message) VALUES (%s, %s)"
        return Database.execute_query(query, (title, message))

    # Coupons
    @staticmethod
    def get_coupons():
        """Fetches active coupons list."""
        query = "SELECT * FROM discounts ORDER BY expiry_date DESC"
        return Database.fetch_all(query)

    @staticmethod
    def get_coupon_by_code(code):
        """Validates a coupon code by searching databases."""
        query = "SELECT * FROM discounts WHERE code = %s AND active = 1 AND expiry_date >= CURDATE()"
        return Database.fetch_one(query, (code,))

    @staticmethod
    def create_coupon(code, discount_type, discount_value, min_purchase, expiry_date):
        """Inserts a discount coupon."""
        query = """
            INSERT INTO discounts (code, discount_type, discount_value, min_purchase, expiry_date)
            VALUES (%s, %s, %s, %s, %s)
        """
        try:
            return Database.execute_query(query, (code.strip().upper(), discount_type, discount_value, min_purchase, expiry_date))
        except Exception as e:
            raise e
            
    @staticmethod
    def delete_coupon(coupon_id):
        """Deletes a discount coupon."""
        query = "DELETE FROM discounts WHERE id = %s"
        return Database.execute_query(query, (coupon_id,)) >= 0
