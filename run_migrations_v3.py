import mysql.connector
import os
import sys

# Add current dir to path to import config
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from config import settings

def migrate_database():
    try:
        print("Connecting to database...")
        conn = mysql.connector.connect(
            host=settings.DB_HOST,
            user=settings.DB_USER,
            password=settings.DB_PASSWORD,
            database=settings.DB_NAME,
            port=settings.DB_PORT
        )
        cursor = conn.cursor()

        print("1. Updating roles table...")
        roles = [
            'Super Admin',
            'Admin',
            'Manager',
            'Billing Staff',
            'Inventory Staff',
            'Delivery Staff'
        ]
        for role in roles:
            # Check if role exists
            cursor.execute("SELECT id FROM roles WHERE role_name = %s", (role,))
            if not cursor.fetchone():
                print(f"   Inserting role: {role}")
                cursor.execute("INSERT INTO roles (role_name) VALUES (%s)", (role,))
            else:
                print(f"   Role {role} already exists.")

        print("2. Expanding users table for password reset tokens...")
        try:
            cursor.execute("ALTER TABLE users ADD COLUMN reset_token VARCHAR(255) NULL")
            print("   Added reset_token column.")
        except mysql.connector.Error as err:
            if err.errno == 1060:
                print("   Column reset_token already exists.")
            else:
                raise err
                
        try:
            cursor.execute("ALTER TABLE users ADD COLUMN reset_token_expiry DATETIME NULL")
            print("   Added reset_token_expiry column.")
        except mysql.connector.Error as err:
            if err.errno == 1060:
                print("   Column reset_token_expiry already exists.")
            else:
                raise err

        conn.commit()
        print("Migration complete!")

    except Exception as e:
        print(f"Error during migration: {e}")
    finally:
        if 'cursor' in locals() and cursor:
            cursor.close()
        if 'conn' in locals() and conn:
            conn.close()

if __name__ == "__main__":
    migrate_database()
