import mysql.connector
from database import Database
from utils.logger import LogManager

logger = LogManager.get_logger("migrate_company_settings")

def run_migration():
    Database.initialize()
    
    queries = [
        "ALTER TABLE company_settings ADD COLUMN tagline VARCHAR(255) DEFAULT '';",
        "ALTER TABLE company_settings ADD COLUMN owner_name VARCHAR(150) DEFAULT '';",
        "ALTER TABLE company_settings ADD COLUMN timezone VARCHAR(50) DEFAULT 'Asia/Kolkata';",
        "ALTER TABLE company_settings ADD COLUMN theme_colors JSON;",
        "ALTER TABLE company_settings ADD COLUMN favicon_path VARCHAR(255);"
    ]
    
    conn = Database.get_connection()
    cursor = conn.cursor()
    
    for query in queries:
        try:
            cursor.execute(query)
            logger.info(f"Executed: {query}")
        except mysql.connector.Error as err:
            if err.errno == 1060: # Duplicate column name
                logger.warning(f"Column already exists, skipping: {query}")
            else:
                logger.error(f"Error executing {query}: {err}")
    
    conn.commit()
    cursor.close()
    conn.close()
    print("Migration complete!")

if __name__ == '__main__':
    run_migration()
