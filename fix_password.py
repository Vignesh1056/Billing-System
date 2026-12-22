import bcrypt
from database import Database

# 1. Generate new hash for 'admin123'
salt = bcrypt.gensalt(rounds=12)
hashed = bcrypt.hashpw(b"admin123", salt).decode('utf-8')

# 2. Connect to database and update admin user
try:
    Database.execute_query("UPDATE users SET password_hash = %s WHERE username = 'admin'", (hashed,))
    print(f"Successfully updated admin password to 'admin123'. Hash: {hashed}")
except Exception as e:
    print(f"Failed to update database: {e}")
