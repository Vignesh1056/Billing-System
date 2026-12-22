import mysql.connector
from config import settings
from database import Database

def migrate():
    print("Starting Security Database Migration...")
    try:
        conn = mysql.connector.connect(
            host=settings.DB_HOST,
            user=settings.DB_USER,
            password=settings.DB_PASSWORD,
            database=settings.DB_NAME
        )
        cursor = conn.cursor()

        # 1. Alter Users Table
        print("Altering users table...")
        columns_to_add = [
            ("failed_attempts", "INT DEFAULT 0"),
            ("last_attempt_time", "DATETIME DEFAULT NULL"),
            ("lock_expiry", "DATETIME DEFAULT NULL"),
            ("last_login", "DATETIME DEFAULT NULL"),
            ("profile_picture", "VARCHAR(255) DEFAULT NULL")
        ]
        for col, col_def in columns_to_add:
            try:
                cursor.execute(f"ALTER TABLE users ADD COLUMN {col} {col_def}")
                print(f"Added column {col} to users.")
            except mysql.connector.Error as err:
                if err.errno != 1060: # 1060: Duplicate column name
                    raise err

        # 2. Create audit_logs table
        print("Creating audit_logs table...")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INT AUTO_INCREMENT PRIMARY KEY,
                user_id INT NULL,
                username VARCHAR(50) NULL,
                action VARCHAR(255) NOT NULL,
                ip_address VARCHAR(45) NULL,
                browser_info TEXT NULL,
                os_info VARCHAR(100) NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
            )
        """)

        # 3. Ensure Roles Exist
        print("Ensuring enterprise roles exist...")
        roles = ['Admin', 'Manager', 'Cashier', 'Store Keeper', 'Accountant']
        for role in roles:
            # check if exists
            cursor.execute("SELECT id FROM roles WHERE role_name = %s", (role,))
            if not cursor.fetchone():
                cursor.execute("INSERT INTO roles (role_name) VALUES (%s)", (role,))
                print(f"Inserted role: {role}")

        conn.commit()
        print("Migration Completed Successfully!")

    except mysql.connector.Error as err:
        print(f"Error: {err}")
    finally:
        if 'conn' in locals() and conn.is_connected():
            cursor.close()
            conn.close()

if __name__ == "__main__":
    migrate()
