"""Idempotent migration for Multi-Company + Multi-Branch (Location) database isolation.

Architecture:
- `companies`: one row per company (records link by `company_id`, never fragile company_name strings).
- `branches`: multiple locations/branches per company (`company_id`, `branch_name`, `branch_code`, `city`, `state`, ...).
- Existing tables gain `company_id` (required & backfilled to Company #1) and `branch_id`
  (backfilled to Head Office Branch #1 on branch-scoped tables) with indexes.

Zero data loss: all existing records remain intact and belong to Company #1 / Head Office Branch #1.

Usage:
    python run_migrations_multitenant.py
"""

import re
import mysql.connector
from config import settings


# Tables that get `company_id` (tenant isolation)
COMPANY_SCOPED_TABLES = (
    "company_settings",
    "users",
    "employees",
    "products",
    "categories",
    "brands",
    "units",
    "inventory",
    "stock_history",
    "stock_adjustments",
    "customers",
    "customer_ledgers",
    "suppliers",
    "sales",
    "sales_returns",
    "purchases",
    "purchase_returns",
    "payments",
    "deliveries",
    "expenses",
    "expense_categories",
    "attendance",
    "leaves",
    "payroll",
    "notifications",
    "audit_logs",
    "billing_quotations",
)

# Tables that ALSO get `branch_id` (location-level differentiation inside a company)
BRANCH_SCOPED_TABLES = (
    "users",
    "employees",
    "inventory",
    "stock_history",
    "stock_adjustments",
    "sales",
    "sales_returns",
    "purchases",
    "purchase_returns",
    "payments",
    "deliveries",
    "expenses",
    "attendance",
    "leaves",
    "payroll",
    "audit_logs",
    "billing_quotations",
)


def _slug_code(name, fallback="MAIN"):
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", (name or "").strip()).strip("-").upper()
    return (cleaned[:20] or fallback)


def _table_exists(cursor, table):
    cursor.execute("SHOW TABLES LIKE %s", (table,))
    return bool(cursor.fetchall())


def _get_columns(cursor, table):
    cursor.execute(f"SHOW COLUMNS FROM `{table}`")
    return {row["Field"] for row in cursor.fetchall()}


def _has_index(cursor, table, index_name):
    cursor.execute(f"SHOW INDEX FROM `{table}` WHERE Key_name = %s", (index_name,))
    return bool(cursor.fetchall())


def _ensure_column_and_index(cursor, table, column, col_def, default_value, index_name):
    cols = _get_columns(cursor, table)
    if column not in cols:
        cursor.execute(f"ALTER TABLE `{table}` ADD COLUMN `{column}` {col_def}")
        print(f"  + Added `{table}`.`{column}`")
    if default_value is not None:
        cursor.execute(f"UPDATE `{table}` SET `{column}` = %s WHERE `{column}` IS NULL", (default_value,))
    if not _has_index(cursor, table, index_name):
        cursor.execute(f"ALTER TABLE `{table}` ADD INDEX `{index_name}` (`{column}`)")


def run_migration():
    conn = mysql.connector.connect(
        host=settings.DB_HOST,
        user=settings.DB_USER,
        password=settings.DB_PASSWORD,
        port=settings.DB_PORT,
        database=settings.DB_NAME,
    )
    cursor = conn.cursor(dictionary=True)
    try:
        # 1. Create `companies` master table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS `companies` (
                `id` INT NOT NULL AUTO_INCREMENT,
                `company_code` VARCHAR(32) NOT NULL,
                `company_name` VARCHAR(150) NOT NULL,
                `gst_number` VARCHAR(20) DEFAULT NULL,
                `phone` VARCHAR(30) DEFAULT NULL,
                `email` VARCHAR(120) DEFAULT NULL,
                `status` VARCHAR(20) NOT NULL DEFAULT 'Active',
                `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                PRIMARY KEY (`id`),
                UNIQUE KEY `uq_companies_code` (`company_code`),
                UNIQUE KEY `uq_companies_name` (`company_name`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        # 2. Create `branches` table (locations under a company)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS `branches` (
                `id` INT NOT NULL AUTO_INCREMENT,
                `company_id` INT NOT NULL,
                `branch_code` VARCHAR(32) NOT NULL,
                `branch_name` VARCHAR(150) NOT NULL,
                `city` VARCHAR(100) DEFAULT NULL,
                `state` VARCHAR(100) DEFAULT NULL,
                `address` TEXT DEFAULT NULL,
                `phone` VARCHAR(30) DEFAULT NULL,
                `gst_number` VARCHAR(20) DEFAULT NULL,
                `is_head_office` TINYINT(1) NOT NULL DEFAULT 0,
                `status` VARCHAR(20) NOT NULL DEFAULT 'Active',
                `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                PRIMARY KEY (`id`),
                UNIQUE KEY `uq_company_branch_code` (`company_id`, `branch_code`),
                KEY `idx_branches_company` (`company_id`),
                CONSTRAINT `fk_branches_company` FOREIGN KEY (`company_id`) REFERENCES `companies` (`id`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        # 3. Seed default Company #1 from existing company_settings
        cs = {}
        if _table_exists(cursor, "company_settings"):
            cursor.execute("SELECT * FROM `company_settings` ORDER BY id ASC LIMIT 1")
            rows = cursor.fetchall()
            cs = rows[0] if rows else {}

        default_company_name = (cs.get("company_name") or "Primary Company").strip()
        default_company_code = _slug_code(default_company_name, "COMP-1")
        cursor.execute("SELECT id FROM `companies` ORDER BY id ASC LIMIT 1")
        comp_rows = cursor.fetchall()
        comp_row = comp_rows[0] if comp_rows else None
        if comp_row:
            default_company_id = comp_row["id"]
        else:
            cursor.execute(
                """
                INSERT INTO `companies` (company_code, company_name, gst_number, phone, email, status)
                VALUES (%s, %s, %s, %s, %s, 'Active')
                """,
                (
                    default_company_code,
                    default_company_name,
                    cs.get("gst_number") or None,
                    cs.get("phone") or None,
                    cs.get("email") or None,
                ),
            )
            default_company_id = cursor.lastrowid
            print(f"Created default company '{default_company_name}' (ID {default_company_id}).")

        # 4. Seed default Head Office Branch #1
        cursor.execute(
            "SELECT id FROM `branches` WHERE company_id = %s ORDER BY is_head_office DESC, id ASC LIMIT 1",
            (default_company_id,),
        )
        branch_rows = cursor.fetchall()
        branch_row = branch_rows[0] if branch_rows else None
        if branch_row:
            default_branch_id = branch_row["id"]
        else:
            branch_name = (cs.get("store_name") or "Head Office").strip()
            branch_code = _slug_code(branch_name, "HQ")
            cursor.execute(
                """
                INSERT INTO `branches`
                    (company_id, branch_code, branch_name, city, state, address, phone, gst_number, is_head_office, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1, 'Active')
                """,
                (
                    default_company_id,
                    branch_code,
                    branch_name,
                    cs.get("city") or None,
                    cs.get("state") or None,
                    cs.get("address") or None,
                    cs.get("phone") or None,
                    cs.get("gst_number") or None,
                ),
            )
            default_branch_id = cursor.lastrowid
            print(f"Created default branch '{branch_name}' (ID {default_branch_id}) for company {default_company_id}.")

        # 5. Add company_id & backfill across all company-scoped tables
        print("\nUpdating company-scoped tables:")
        for table in COMPANY_SCOPED_TABLES:
            if not _table_exists(cursor, table):
                continue
            _ensure_column_and_index(
                cursor, table, "company_id",
                f"INT NULL DEFAULT {default_company_id}",
                default_company_id,
                f"idx_{table}_company_id",
            )

        # 6. Add branch_id & backfill across all branch-scoped tables
        # Note: users stay NULL only when explicitly assigned as all-branch users later;
        # existing records are safely attached to Head Office Branch #1.
        print("\nUpdating branch-scoped tables:")
        for table in BRANCH_SCOPED_TABLES:
            if not _table_exists(cursor, table):
                continue
            backfill = None if table == "users" else default_branch_id
            _ensure_column_and_index(
                cursor, table, "branch_id",
                "INT NULL",
                backfill,
                f"idx_{table}_branch_id",
            )

        # 7. Composite (company_id, branch_id) index on high-volume transactional tables
        for table in ("sales", "purchases", "inventory", "stock_history", "payments", "deliveries", "expenses"):
            if not _table_exists(cursor, table):
                continue
            idx_name = f"idx_{table}_company_branch"
            if not _has_index(cursor, table, idx_name):
                cursor.execute(f"ALTER TABLE `{table}` ADD INDEX `{idx_name}` (`company_id`, `branch_id`)")

        conn.commit()
        print("\nMulti-company & multi-branch migration completed successfully.")
        print(f"Default Company ID: {default_company_id} | Default Branch ID: {default_branch_id}")
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    run_migration()
