import mysql.connector
import os
import bcrypt

try:
    conn = mysql.connector.connect(
        host="127.0.0.1",
        user="root",
        password=""
    )
    cursor = conn.cursor()

    # CREATE NEW DATABASE TO AVOID CORRUPTED FOLDERS
    cursor.execute("DROP DATABASE IF EXISTS billing_system_db_v2")
    cursor.execute("CREATE DATABASE billing_system_db_v2")
    cursor.execute("USE billing_system_db_v2")

    sql_file = os.path.join("database", "billing_system_db.sql")
    with open(sql_file, "r", encoding="utf-8") as f:
        sql_script = f.read()

    # Replace the database name in the script if it exists
    sql_script = sql_script.replace("USE billing_system_db;", "")
    sql_script = sql_script.replace("CREATE DATABASE IF NOT EXISTS billing_system_db;", "")

    # Replace the password hash
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(b"admin123", salt).decode('utf-8')
    sql_script = sql_script.replace(
        "'$2b$12$K.z890F0B1W0cCYzYm7CgO77e8U3G3tKz8mY9jD0tLq1Xn.1fG/O.'",
        f"'{hashed}'"
    )

    statements = sql_script.split(';')
    for statement in statements:
        if statement.strip():
            cursor.execute(statement)

    conn.commit()
    cursor.close()
    conn.close()
    print("Database imported successfully with the correct admin password!")

except Exception as e:
    print(f"Error importing database: {e}")
