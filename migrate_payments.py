import mysql.connector
from database import Database
from utils.logger import LogManager

logger = LogManager.get_logger("migrate_payments")

def run_migration():
    Database.initialize()
    
    queries = [
        """
        CREATE TABLE IF NOT EXISTS customer_ledgers (
            id INT AUTO_INCREMENT PRIMARY KEY,
            customer_id INT NOT NULL,
            transaction_type ENUM('Credit', 'Debit', 'Payment') NOT NULL,
            amount DECIMAL(10,2) NOT NULL,
            reference_sale_id INT NULL,
            description VARCHAR(255) NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE,
            FOREIGN KEY (reference_sale_id) REFERENCES sales(id) ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        """,
        "ALTER TABLE payments ADD COLUMN bank_reference_number VARCHAR(100) DEFAULT NULL;"
    ]
    
    conn = Database.get_connection()
    cursor = conn.cursor()
    
    for query in queries:
        try:
            cursor.execute(query)
            logger.info(f"Executed: {query}")
        except mysql.connector.Error as err:
            if err.errno == 1060: # Duplicate column name
                logger.warning(f"Column already exists, skipping...")
            else:
                logger.error(f"Error executing query: {err}")
    
    conn.commit()
    cursor.close()
    conn.close()
    print("Migration complete!")

if __name__ == '__main__':
    run_migration()
