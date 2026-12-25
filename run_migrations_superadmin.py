"""Idempotent migration for the strict Super Admin + view-only Admin policy.

Policy:
- Super Admin (role_level=90, is_protected=1):
    ONLY Admin Management, Audit Oversight, and Roles & Permissions (for Admin role only).
- Admin (role_level=50, is_protected=1):
    View-only (can_view=1, can_view_all=1, can_view_cost=1) on all business & report modules.
    NO write/add/edit/delete/void/approve flags by default.
    NO access to Roles & Permissions or Super Admin modules.

Usage:
    python run_migrations_superadmin.py
    python run_migrations_superadmin.py --create-superadmin
    python run_migrations_superadmin.py --hash-dev-password
    python run_migrations_superadmin.py --keep-admin-perms
"""

import argparse
import getpass
import os
import sys

import bcrypt
import mysql.connector

from config import settings


# Super Admin ONLY manages Admins, views audit oversight, and edits Admin role permissions.
SUPER_ADMIN_MODULES = {
    "Super Admin": (1, 1, 1, 1, 0, 1, 1, 1),
    "Admin Management": (1, 1, 1, 1, 0, 1, 1, 1),
    "System Oversight": (1, 0, 0, 0, 0, 0, 1, 1),
    "Roles & Permissions": (1, 0, 1, 0, 0, 0, 1, 1),
}

# Default view-only modules for Admin (excludes Roles & Permissions and Super Admin modules).
ADMIN_VIEW_ONLY_MODULES = (
    "Dashboard", "POS Billing", "Products", "Categories", "Brands", "Units",
    "Suppliers", "Purchases", "Purchase Returns", "Stock Adjustment",
    "Customers", "Sales History", "Sales Returns", "Quotations", "Credit Sales",
    "Delivery & Logistics", "Employee Details", "Attendance", "Leave Management",
    "Payroll", "Salary", "Login History", "Activity Logs", "Dashboard Reports",
    "Sales Reports", "Purchase Reports", "Inventory Reports", "Stock Reports",
    "GST Reports", "Profit & Loss", "Customer Reports", "Supplier Reports",
    "Employee Reports", "Invoice Scanner", "Security", "Company Profile",
    "Invoice Settings", "GST Settings", "Payment Gateway", "WhatsApp Settings",
    "Backup & Restore", "System Settings", "Session Timeout",
    "Settings", "Reports", "Inventory & Catalog",
    "Sales & CRM", "Human Resources",
)


def get_columns(cursor, table):
    cursor.execute(f"SHOW COLUMNS FROM `{table}`")
    return {row[0] for row in cursor.fetchall()}


def ensure_column(cursor, table, col_name, definition):
    if col_name not in get_columns(cursor, table):
        cursor.execute(f"ALTER TABLE `{table}` ADD COLUMN `{col_name}` {definition}")
        print(f"Added column `{table}`.`{col_name}`")


def hash_password(password):
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def run_migration(create_superadmin=False, keep_admin_perms=False):
    conn = mysql.connector.connect(
        host=settings.DB_HOST,
        user=settings.DB_USER,
        password=settings.DB_PASSWORD,
        port=settings.DB_PORT,
        database=settings.DB_NAME,
    )
    cursor = conn.cursor()
    try:
        ensure_column(cursor, "roles", "role_level", "INT NOT NULL DEFAULT 10")
        ensure_column(cursor, "roles", "is_protected", "TINYINT(1) NOT NULL DEFAULT 0")
        ensure_column(cursor, "audit_logs", "actor_type", "VARCHAR(30) NOT NULL DEFAULT 'user'")

        # Ensure baseline hierarchy levels on existing roles
        cursor.execute("UPDATE roles SET role_level = 50 WHERE LOWER(role_name) = 'admin'")
        cursor.execute("UPDATE roles SET role_level = 30 WHERE LOWER(role_name) = 'manager'")
        cursor.execute(
            "UPDATE roles SET role_level = 10 WHERE LOWER(role_name) NOT IN ('admin', 'manager', 'super admin')"
        )

        # Seed / update Super Admin role (strictly Admin Management + Audit + Admin Permissions)
        cursor.execute("SELECT id FROM roles WHERE LOWER(role_name) = 'super admin'")
        row = cursor.fetchone()
        if row:
            sa_role_id = row[0]
            cursor.execute(
                "UPDATE roles SET role_level = 90, is_protected = 1, "
                "description = %s WHERE id = %s",
                ("Adds/removes Admins, views audit oversight, and manages Admin role permissions.", sa_role_id),
            )
        else:
            cursor.execute(
                "INSERT INTO roles (role_name, description, is_protected, role_level) "
                "VALUES (%s, %s, 1, 90)",
                ("Super Admin", "Adds/removes Admins, views audit oversight, and manages Admin role permissions."),
            )
            sa_role_id = cursor.lastrowid
            print(f"Created 'Super Admin' role (ID {sa_role_id}).")

        cursor.execute("DELETE FROM permissions WHERE role_id = %s", (sa_role_id,))
        for module, flags in SUPER_ADMIN_MODULES.items():
            cursor.execute(
                """
                INSERT INTO permissions
                    (role_id, module, can_view, can_add, can_edit, can_delete,
                     can_void, can_approve, can_view_all, can_view_cost)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (sa_role_id, module, *flags),
            )
        print(f"Synced {len(SUPER_ADMIN_MODULES)} permissions for Super Admin.")

        # Set default Admin role to view-only on business & report modules
        if not keep_admin_perms:
            cursor.execute("SELECT id FROM roles WHERE LOWER(role_name) = 'admin' LIMIT 1")
            admin_row = cursor.fetchone()
            if admin_row:
                admin_role_id = admin_row[0]
                cursor.execute(
                    "UPDATE roles SET description = %s WHERE id = %s",
                    ("View-only access on business & report modules (configurable by Super Admin).", admin_role_id),
                )
                cursor.execute("DELETE FROM permissions WHERE role_id = %s", (admin_role_id,))
                for module in ADMIN_VIEW_ONLY_MODULES:
                    cursor.execute(
                        """
                        INSERT INTO permissions
                            (role_id, module, can_view, can_add, can_edit, can_delete,
                             can_void, can_approve, can_view_all, can_view_cost)
                        VALUES (%s, %s, 1, 0, 0, 0, 0, 0, 1, 1)
                        """,
                        (admin_role_id, module),
                    )
                print(f"Reset Admin role (ID {admin_role_id}) to view-only across {len(ADMIN_VIEW_ONLY_MODULES)} modules.")
            else:
                print("WARNING: 'Admin' role not found — skipped Admin permission update.")
        else:
            print("Skipped Admin permission reset (--keep-admin-perms).")

        if create_superadmin:
            username = os.getenv("SUPERADMIN_USERNAME", "").strip() or input("Super Admin username: ").strip()
            password = os.getenv("SUPERADMIN_PASSWORD", "") or getpass.getpass("Super Admin password (min 10 chars): ")
            email = os.getenv("SUPERADMIN_EMAIL", "").strip() or input("Super Admin email (optional): ").strip() or None
            if len(username) < 3:
                raise ValueError("Username must be at least 3 characters.")
            if len(password) < 10:
                raise ValueError("Password must be at least 10 characters.")

            cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
            if cursor.fetchone():
                print(f"User '{username}' already exists — skipping creation.")
            else:
                pw_hash = hash_password(password)
                cursor.execute(
                    """
                    INSERT INTO users (username, password_hash, role_id, status, email, name)
                    VALUES (%s, %s, %s, 'Active', %s, %s)
                    """,
                    (username, pw_hash, sa_role_id, email, "Super Admin"),
                )
                print(f"Created Super Admin account '{username}'.")

        conn.commit()
        print("Migration completed successfully.")
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--create-superadmin", action="store_true", help="Interactively create a Super Admin account")
    parser.add_argument("--hash-dev-password", action="store_true", help="Generate a bcrypt hash for DEV_PASSWORD_HASH")
    parser.add_argument("--keep-admin-perms", action="store_true", help="Keep existing Admin role permissions instead of resetting to view-only")
    args = parser.parse_args()

    if args.hash_dev_password:
        pw = getpass.getpass("Developer password (min 12 chars): ")
        confirm = getpass.getpass("Confirm password: ")
        if pw != confirm:
            print("Passwords do not match.", file=sys.stderr)
            sys.exit(1)
        if len(pw) < 12:
            print("Developer password should be at least 12 characters.", file=sys.stderr)
            sys.exit(1)
        print("\nAdd to your .env file:")
        print(f"DEV_PASSWORD_HASH={hash_password(pw)}")
        return

    run_migration(create_superadmin=args.create_superadmin, keep_admin_perms=args.keep_admin_perms)


if __name__ == "__main__":
    main()
