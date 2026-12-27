"""Idempotent migration for Delivery Management (`deliveries` table).

Creates `deliveries` if missing and safely upgrades legacy tables by adding
any missing columns (`invoice_id`, `customer_id`, `driver_id`, `delivery_proof`,
timestamps, notes), indexes, and foreign keys without losing existing rows.
"""

import mysql.connector

from config import settings


CREATE_DELIVERIES_TABLE = """
CREATE TABLE IF NOT EXISTS `deliveries` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `delivery_number` varchar(30) NOT NULL,
  `invoice_id` int(11) DEFAULT NULL,
  `customer_id` int(11) DEFAULT NULL,
  `customer_name` varchar(150) NOT NULL,
  `phone` varchar(20) DEFAULT NULL,
  `address` text NOT NULL,
  `amount` decimal(10,2) NOT NULL DEFAULT 0.00,
  `delivery_date` date NOT NULL,
  `driver_id` int(11) DEFAULT NULL,
  `status` varchar(30) NOT NULL DEFAULT 'Pending',
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `dispatched_at` datetime DEFAULT NULL,
  `out_for_delivery_at` datetime DEFAULT NULL,
  `completed_at` datetime DEFAULT NULL,
  `notes` text DEFAULT NULL,
  `delivery_proof` text DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `delivery_number` (`delivery_number`),
  KEY `delivery_status_date` (`status`, `delivery_date`),
  KEY `invoice_id` (`invoice_id`),
  KEY `customer_id` (`customer_id`),
  KEY `driver_id` (`driver_id`),
  CONSTRAINT `deliveries_invoice_fk` FOREIGN KEY (`invoice_id`) REFERENCES `sales` (`id`) ON DELETE SET NULL,
  CONSTRAINT `deliveries_customer_fk` FOREIGN KEY (`customer_id`) REFERENCES `customers` (`id`) ON DELETE SET NULL,
  CONSTRAINT `deliveries_driver_fk` FOREIGN KEY (`driver_id`) REFERENCES `employees` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""

REQUIRED_COLUMNS = (
    ("invoice_id", "int(11) DEFAULT NULL"),
    ("customer_id", "int(11) DEFAULT NULL"),
    ("phone", "varchar(20) DEFAULT NULL"),
    ("amount", "decimal(10,2) NOT NULL DEFAULT 0.00"),
    ("driver_id", "int(11) DEFAULT NULL"),
    ("status", "varchar(30) NOT NULL DEFAULT 'Pending'"),
    ("created_at", "timestamp NOT NULL DEFAULT current_timestamp()"),
    ("dispatched_at", "datetime DEFAULT NULL"),
    ("out_for_delivery_at", "datetime DEFAULT NULL"),
    ("completed_at", "datetime DEFAULT NULL"),
    ("notes", "text DEFAULT NULL"),
    ("delivery_proof", "text DEFAULT NULL"),
)

REQUIRED_INDEXES = (
    ("delivery_status_date", "ADD INDEX `delivery_status_date` (`status`, `delivery_date`)"),
    ("invoice_id", "ADD INDEX `invoice_id` (`invoice_id`)"),
    ("customer_id", "ADD INDEX `customer_id` (`customer_id`)"),
    ("driver_id", "ADD INDEX `driver_id` (`driver_id`)"),
)

REQUIRED_FOREIGN_KEYS = (
    ("deliveries_invoice_fk", "sales", "FOREIGN KEY (`invoice_id`) REFERENCES `sales` (`id`) ON DELETE SET NULL"),
    ("deliveries_customer_fk", "customers", "FOREIGN KEY (`customer_id`) REFERENCES `customers` (`id`) ON DELETE SET NULL"),
    ("deliveries_driver_fk", "employees", "FOREIGN KEY (`driver_id`) REFERENCES `employees` (`id`) ON DELETE SET NULL"),
)


def _table_exists(cursor, table):
    cursor.execute("SHOW TABLES LIKE %s", (table,))
    return bool(cursor.fetchall())


def _get_columns(cursor, table):
    cursor.execute(f"SHOW COLUMNS FROM `{table}`")
    return {row["Field"] for row in cursor.fetchall()}


def _has_index(cursor, table, index_name):
    cursor.execute(f"SHOW INDEX FROM `{table}` WHERE Key_name = %s", (index_name,))
    return bool(cursor.fetchall())


def _has_foreign_key(cursor, table, constraint_name):
    cursor.execute(
        """
        SELECT CONSTRAINT_NAME
        FROM information_schema.TABLE_CONSTRAINTS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
          AND CONSTRAINT_TYPE = 'FOREIGN KEY'
          AND CONSTRAINT_NAME = %s
        """,
        (table, constraint_name),
    )
    return bool(cursor.fetchall())


def run_migration():
    connection = None
    cursor = None
    try:
        connection = mysql.connector.connect(
            host=settings.DB_HOST,
            user=settings.DB_USER,
            password=settings.DB_PASSWORD,
            port=settings.DB_PORT,
            database=settings.DB_NAME,
        )
        cursor = connection.cursor(dictionary=True)
        cursor.execute(CREATE_DELIVERIES_TABLE)

        # Upgrade any legacy deliveries table with missing columns
        existing_cols = _get_columns(cursor, "deliveries")
        for col_name, col_def in REQUIRED_COLUMNS:
            if col_name not in existing_cols:
                cursor.execute(f"ALTER TABLE `deliveries` ADD COLUMN `{col_name}` {col_def}")
                print(f"  + Added `deliveries`.`{col_name}`")

        # Ensure required indexes exist
        for idx_name, alter_clause in REQUIRED_INDEXES:
            if not _has_index(cursor, "deliveries", idx_name):
                cursor.execute(f"ALTER TABLE `deliveries` {alter_clause}")
                print(f"  + Added index `{idx_name}`")

        # Ensure unique index on delivery_number if missing
        cursor.execute(
            "SHOW INDEX FROM `deliveries` WHERE Column_name = 'delivery_number' AND Non_unique = 0"
        )
        if not cursor.fetchall():
            try:
                cursor.execute(
                    "ALTER TABLE `deliveries` ADD UNIQUE KEY `delivery_number` (`delivery_number`)"
                )
                print("  + Added unique index `delivery_number`")
            except mysql.connector.Error as err:
                print(f"  ! Skipped unique index `delivery_number`: {err}")

        # Ensure foreign keys exist (skip safely if referenced table is absent or legacy data conflicts)
        for fk_name, ref_table, fk_sql in REQUIRED_FOREIGN_KEYS:
            if not _table_exists(cursor, ref_table):
                continue
            if not _has_foreign_key(cursor, "deliveries", fk_name):
                try:
                    cursor.execute(f"ALTER TABLE `deliveries` ADD CONSTRAINT `{fk_name}` {fk_sql}")
                    print(f"  + Added foreign key `{fk_name}`")
                except mysql.connector.Error as err:
                    print(f"  ! Skipped foreign key `{fk_name}`: {err}")

        connection.commit()
        print("Delivery migration complete.")
    except Exception as error:
        if connection:
            connection.rollback()
        print(f"Delivery migration failed: {error}")
        raise
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


if __name__ == "__main__":
    run_migration()
