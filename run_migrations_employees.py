import mysql.connector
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
        
        # 1. Update `users` table to act as employees
        user_columns = [
            ("emp_id", "VARCHAR(20) UNIQUE NULL"),
            ("name", "VARCHAR(100) NULL"),
            ("address", "TEXT NULL"),
            ("joining_date", "DATE NULL")
        ]
        
        print("Checking users table...")
        for col_name, col_def in user_columns:
            try:
                cursor.execute(f"SHOW COLUMNS FROM users LIKE '{col_name}'")
                result = cursor.fetchone()
                if not result:
                    print(f"Adding column {col_name} to users...")
                    cursor.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")
                else:
                    print(f"Column {col_name} already exists in users.")
            except Exception as e:
                print(f"Error processing users column {col_name}: {e}")
                
        # 2. Update `sales` table for tracking
        sale_columns = [
            ("cashier_name", "VARCHAR(100) NULL")
        ]
        
        print("Checking sales table...")
        for col_name, col_def in sale_columns:
            try:
                cursor.execute(f"SHOW COLUMNS FROM sales LIKE '{col_name}'")
                result = cursor.fetchone()
                if not result:
                    print(f"Adding column {col_name} to sales...")
                    cursor.execute(f"ALTER TABLE sales ADD COLUMN {col_name} {col_def}")
                else:
                    print(f"Column {col_name} already exists in sales.")
            except Exception as e:
                print(f"Error processing sales column {col_name}: {e}")

        conn.commit()
        print("Employee Migration complete.")
        
    except Exception as e:
        print(f"Database connection error: {e}")
    finally:
        if 'cursor' in locals():
            cursor.close()
        if 'conn' in locals() and conn.is_connected():
            conn.close()

if __name__ == "__main__":
    run_migration()
