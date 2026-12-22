import mysql.connector
from config.settings import DB_HOST, DB_USER, DB_PASSWORD, DB_NAME, DB_PORT

def migrate():
    print("Starting DB Migration for Enterprise Features...")
    try:
        conn = mysql.connector.connect(
            host=DB_HOST,
            user=DB_USER,
            password=DB_PASSWORD,
            port=DB_PORT,
            database=DB_NAME
        )
        cursor = conn.cursor()

        # 1. Create company_settings table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS company_settings (
                id INT AUTO_INCREMENT PRIMARY KEY,
                company_name VARCHAR(255) DEFAULT 'RAM SUBASH Enterprise',
                store_name VARCHAR(255) DEFAULT 'Main Store',
                logo_path VARCHAR(255) DEFAULT NULL,
                gst_number VARCHAR(100) DEFAULT '',
                pan_number VARCHAR(50) DEFAULT '',
                address TEXT,
                city VARCHAR(100) DEFAULT '',
                state VARCHAR(100) DEFAULT '',
                country VARCHAR(100) DEFAULT 'India',
                pincode VARCHAR(20) DEFAULT '',
                phone VARCHAR(50) DEFAULT '',
                mobile VARCHAR(50) DEFAULT '',
                email VARCHAR(255) DEFAULT '',
                website VARCHAR(255) DEFAULT '',
                invoice_prefix VARCHAR(50) DEFAULT 'INV-',
                invoice_footer TEXT,
                currency_symbol VARCHAR(10) DEFAULT '₹',
                currency_name VARCHAR(50) DEFAULT 'INR',
                bank_details TEXT,
                upi_id VARCHAR(100) DEFAULT '',
                qr_code_path VARCHAR(255) DEFAULT NULL,
                social_links TEXT,
                whatsapp_number VARCHAR(50) DEFAULT '',
                gst_enabled TINYINT(1) DEFAULT 1,
                discount_enabled TINYINT(1) DEFAULT 1,
                dark_mode_default TINYINT(1) DEFAULT 0,
                payment_methods_enabled TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            )
        """)

        # Insert default settings if empty
        cursor.execute("SELECT COUNT(*) FROM company_settings")
        if cursor.fetchone()[0] == 0:
            cursor.execute("""
                INSERT INTO company_settings (company_name, email, phone) 
                VALUES ('RAM SUBASH Enterprise', 'admin@ramsubash.com', '+91 9876543210')
            """)

        # 2. Create payments table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                id INT AUTO_INCREMENT PRIMARY KEY,
                sale_id INT NOT NULL,
                amount DECIMAL(15,2) NOT NULL,
                payment_mode VARCHAR(50) NOT NULL,
                status VARCHAR(50) DEFAULT 'Completed',
                transaction_id VARCHAR(255) DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (sale_id) REFERENCES sales(id) ON DELETE CASCADE
            )
        """)

        # 3. Alter products table to add unit and discount
        try:
            cursor.execute("ALTER TABLE products ADD COLUMN unit VARCHAR(50) DEFAULT 'pcs'")
        except mysql.connector.Error as err:
            if err.errno == 1060: # Duplicate column name
                pass
            else:
                raise err
                
        try:
            cursor.execute("ALTER TABLE products ADD COLUMN discount DECIMAL(10,2) DEFAULT 0.00")
        except mysql.connector.Error as err:
            if err.errno == 1060: # Duplicate column name
                pass
            else:
                raise err

        # Alter payments table for Cheque info
        for col, col_def in [('cheque_no', 'VARCHAR(50) DEFAULT NULL'), ('bank_name', 'VARCHAR(100) DEFAULT NULL'), ('cheque_date', 'DATE DEFAULT NULL')]:
            try:
                cursor.execute(f"ALTER TABLE payments ADD COLUMN {col} {col_def}")
            except mysql.connector.Error as err:
                if err.errno != 1060: raise err

        # Create discount_settings table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS discount_settings (
                id INT AUTO_INCREMENT PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                discount_type VARCHAR(50) NOT NULL,
                discount_value DECIMAL(10,2) NOT NULL,
                is_active TINYINT(1) DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Alter customers table for ERP features
        for col, col_def in [
            ('credit_balance', 'DECIMAL(15,2) DEFAULT 0.00'), 
            ('outstanding_balance', 'DECIMAL(15,2) DEFAULT 0.00'), 
            ('reward_points', 'INT DEFAULT 0'),
            ('membership_tier', "VARCHAR(50) DEFAULT 'Standard'")
        ]:
            try:
                cursor.execute(f"ALTER TABLE customers ADD COLUMN {col} {col_def}")
            except mysql.connector.Error as err:
                if err.errno != 1060: raise err

        # Alter products table for ERP features
        for col, col_def in [
            ('expiry_date', 'DATE DEFAULT NULL'), 
            ('product_image', 'VARCHAR(255) DEFAULT NULL')
        ]:
            try:
                cursor.execute(f"ALTER TABLE products ADD COLUMN {col} {col_def}")
            except mysql.connector.Error as err:
                if err.errno != 1060: raise err

        conn.commit()
        print("Migration Completed Successfully!")

    except mysql.connector.Error as e:
        print(f"Migration Failed: {e}")
        if 'conn' in locals():
            conn.rollback()
    finally:
        if 'cursor' in locals():
            cursor.close()
        if 'conn' in locals():
            conn.close()

if __name__ == "__main__":
    migrate()
