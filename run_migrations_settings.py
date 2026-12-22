import mysql.connector
import os
from config import settings

def run_migration():
    try:
        conn = mysql.connector.connect(
            host=settings.DB_HOST,
            user=settings.DB_USER,
            password=settings.DB_PASSWORD,
            database=settings.DB_NAME
        )
        cursor = conn.cursor()
        
        columns_to_add = [
            ("store_name", "VARCHAR(150) NULL"),
            ("pan_number", "VARCHAR(20) NULL"),
            ("city", "VARCHAR(100) NULL"),
            ("state", "VARCHAR(100) NULL"),
            ("country", "VARCHAR(100) NULL"),
            ("pincode", "VARCHAR(20) NULL"),
            ("mobile", "VARCHAR(20) NULL"),
            ("website", "VARCHAR(255) NULL"),
            ("whatsapp_number", "VARCHAR(20) NULL"),
            ("invoice_prefix", "VARCHAR(20) NULL DEFAULT 'INV-'"),
            ("invoice_footer", "TEXT NULL"),
            ("currency_symbol", "VARCHAR(10) NULL DEFAULT '₹'"),
            ("currency_name", "VARCHAR(50) NULL DEFAULT 'INR'"),
            ("bank_details", "TEXT NULL"),
            ("upi_id", "VARCHAR(100) NULL"),
            ("social_links", "TEXT NULL"),
            ("gst_enabled", "TINYINT(1) DEFAULT 1"),
            ("discount_enabled", "TINYINT(1) DEFAULT 1"),
            ("dark_mode_default", "TINYINT(1) DEFAULT 1"),
            ("payment_methods_enabled", "TEXT NULL"),
            ("qr_code_path", "VARCHAR(255) NULL")
        ]
        
        print("Checking company_settings table...")
        
        for col_name, col_def in columns_to_add:
            try:
                # Check if column exists
                cursor.execute(f"SHOW COLUMNS FROM company_settings LIKE '{col_name}'")
                result = cursor.fetchone()
                
                if not result:
                    print(f"Adding column {col_name}...")
                    cursor.execute(f"ALTER TABLE company_settings ADD COLUMN {col_name} {col_def}")
                else:
                    print(f"Column {col_name} already exists. Skipping.")
            except Exception as e:
                print(f"Error processing column {col_name}: {e}")
                
        # Ensure row id=1 exists
        cursor.execute("SELECT id FROM company_settings WHERE id = 1")
        if not cursor.fetchone():
            cursor.execute("INSERT INTO company_settings (id, company_name) VALUES (1, 'My Company')")
            
        conn.commit()
        print("Migration complete.")
        
    except Exception as e:
        print(f"Database connection error: {e}")
    finally:
        if 'cursor' in locals():
            cursor.close()
        if 'conn' in locals() and conn.is_connected():
            conn.close()

if __name__ == "__main__":
    run_migration()
