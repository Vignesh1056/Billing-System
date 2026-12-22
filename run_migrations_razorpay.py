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
        
        # We need to add columns to the `payments` table
        columns_to_add = [
            ("razorpay_order_id", "VARCHAR(255) NULL"),
            ("razorpay_payment_id", "VARCHAR(255) NULL"),
            ("razorpay_signature", "VARCHAR(255) NULL"),
            ("payment_status", "VARCHAR(50) DEFAULT 'Pending'"),
            ("currency", "VARCHAR(10) DEFAULT 'INR'")
        ]
        
        print("Checking payments table...")
        
        for col_name, col_def in columns_to_add:
            try:
                # Check if column exists
                cursor.execute(f"SHOW COLUMNS FROM payments LIKE '{col_name}'")
                result = cursor.fetchone()
                
                if not result:
                    print(f"Adding column {col_name}...")
                    cursor.execute(f"ALTER TABLE payments ADD COLUMN {col_name} {col_def}")
                else:
                    print(f"Column {col_name} already exists. Skipping.")
            except Exception as e:
                print(f"Error processing column {col_name}: {e}")
                
        conn.commit()
        print("Razorpay Migration complete.")
        
    except Exception as e:
        print(f"Database connection error: {e}")
    finally:
        if 'cursor' in locals():
            cursor.close()
        if 'conn' in locals() and conn.is_connected():
            conn.close()

if __name__ == "__main__":
    run_migration()
