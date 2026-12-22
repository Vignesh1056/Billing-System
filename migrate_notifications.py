from database import Database
from utils.logger import LogManager

logger = LogManager.get_logger("migrate_notifications")

def migrate():
    print("Starting Notifications Database Migration...")
    
    # Create notifications table
    query = """
    CREATE TABLE IF NOT EXISTS notifications (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        title VARCHAR(255) NOT NULL,
        message TEXT NOT NULL,
        type VARCHAR(50) DEFAULT 'info',
        icon VARCHAR(50) DEFAULT 'fas fa-bell',
        is_read BOOLEAN DEFAULT FALSE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        action_url VARCHAR(255) NULL,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    """
    
    try:
        Database.execute_query(query)
        print("Created 'notifications' table successfully.")
    except Exception as e:
        print(f"Error creating 'notifications' table: {e}")
        logger.error(f"Migration error: {e}")

    print("Migration Completed Successfully!")

if __name__ == "__main__":
    Database.initialize()
    migrate()
