"""Apply or reverse the permission-based RBAC migration."""
import argparse
import json
from datetime import date, datetime
from decimal import Decimal

import mysql.connector
from config import settings


MIGRATION_ID = "permission_rbac_v1"
PERMISSION_FIX_MIGRATION_ID = "permission_rbac_v2"
ROLE_DESCRIPTIONS = {
    "Admin": "Protected system administrator with all configured permissions.",
    "Manager": "Manages day-to-day sales, inventory, purchasing, delivery and reports.",
    "Billing Staff": "Creates sales and customer records and handles assigned billing duties.",
    "Inventory Staff": "Manages products, stock, suppliers and receiving purchases.",
    "Delivery Staff": "Updates only deliveries assigned to them.",
    "Accountant": "Read-only business access with credit-payment operations.",
}
ROLE_NAMES = tuple(ROLE_DESCRIPTIONS)
SIDEBAR_MODULES = (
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
    "Roles & Permissions", "Settings", "Reports", "Inventory & Catalog",
    "Sales & CRM", "Human Resources",
)

MASTER_DATA = {"Products", "Categories", "Customers", "Suppliers"}
COST_MODULES = {
    "POS Billing", "Products", "Purchases", "Dashboard Reports", "Sales Reports",
    "Purchase Reports", "Inventory Reports", "Stock Reports", "GST Reports",
    "Profit & Loss", "Customer Reports", "Supplier Reports", "Reports", "Dashboard",
}


def _grant(perms, module, *actions, **flags):
    entry = perms[module]
    for action in actions:
        entry[action] = True
    entry.update(flags)


def permission_matrix():
    result = {
        role: {
            module: {
                "can_view": False, "can_add": False, "can_edit": False,
                "can_delete": False, "can_void": False, "can_approve": False,
                "can_view_all": False, "can_view_cost": False,
            }
            for module in SIDEBAR_MODULES
        }
        for role in ROLE_NAMES
    }

    # Admin defaults to view-only on business & report modules (Super Admin configures extras).
    for module in SIDEBAR_MODULES:
        if module == "Roles & Permissions":
            continue
        _grant(result["Admin"], module, "can_view", can_view_all=True, can_view_cost=True)

    manager_actions = {
        "Dashboard": ("can_view",),
        "POS Billing": ("can_view", "can_add", "can_edit", "can_delete", "can_void"),
        "Sales Returns": ("can_view", "can_add", "can_edit", "can_delete", "can_approve"),
        "Customers": ("can_view", "can_add", "can_edit", "can_delete"),
        "Quotations": ("can_view", "can_add", "can_edit", "can_delete"),
        "Products": ("can_view", "can_add", "can_edit", "can_delete"),
        "Stock Adjustment": ("can_view", "can_add", "can_edit", "can_delete", "can_approve"),
        "Categories": ("can_view", "can_add", "can_edit", "can_delete"),
        "Brands": ("can_view", "can_add", "can_edit", "can_delete"),
        "Units": ("can_view", "can_add", "can_edit", "can_delete"),
        "Suppliers": ("can_view", "can_add", "can_edit", "can_delete"),
        "Purchases": ("can_view", "can_add", "can_edit", "can_delete", "can_approve"),
        "Purchase Returns": ("can_view", "can_add", "can_edit", "can_delete"),
        "Delivery & Logistics": ("can_view", "can_add", "can_edit", "can_delete"),
        "Sales History": ("can_view",),
        "Sales Reports": ("can_view",),
        "Credit Sales": ("can_view", "can_add", "can_edit", "can_delete"),
        "Dashboard Reports": ("can_view",),
        "Purchase Reports": ("can_view",),
        "Inventory Reports": ("can_view",),
        "Stock Reports": ("can_view",),
        "GST Reports": ("can_view",),
        "Profit & Loss": ("can_view",),
        "Customer Reports": ("can_view",),
        "Supplier Reports": ("can_view",),
        "Employee Reports": ("can_view",),
        "Invoice Scanner": ("can_view", "can_add", "can_edit", "can_delete"),
        "Employee Details": ("can_view", "can_add", "can_edit", "can_delete"),
        "Attendance": ("can_view", "can_add", "can_edit", "can_delete"),
        "Leave Management": ("can_view", "can_add", "can_edit", "can_delete"),
        "Payroll": ("can_view", "can_add", "can_edit", "can_delete"),
        "Salary": ("can_view", "can_add", "can_edit", "can_delete"),
        "Login History": ("can_view",),
        "Activity Logs": ("can_view",),
        "Company Profile": ("can_view", "can_add", "can_edit", "can_delete"),
        "Invoice Settings": ("can_view", "can_edit"),
        "GST Settings": ("can_view", "can_edit"),
        "Payment Gateway": ("can_view", "can_edit"),
        "WhatsApp Settings": ("can_view", "can_edit"),
        "Backup & Restore": ("can_view", "can_edit"),
        "System Settings": ("can_view", "can_edit"),
        "Session Timeout": ("can_view", "can_edit"),
        "Settings": ("can_view", "can_edit"),
        "Security": ("can_view",),
    }
    for module, actions in manager_actions.items():
        _grant(result["Manager"], module, *actions, can_view_all=True,
               can_view_cost=module in COST_MODULES)
    for module in ("Inventory & Catalog", "Sales & CRM", "Reports", "Human Resources"):
        _grant(result["Manager"], module, "can_view", can_view_all=True)

    billing_actions = {
        "POS Billing": ("can_view", "can_add", "can_edit"),
        "Sales Returns": ("can_view", "can_add"),
        "Customers": ("can_view", "can_add", "can_edit"),
        "Products": ("can_view",),
        "Categories": ("can_view",),
        "Brands": ("can_view",),
        "Units": ("can_view",),
        "Delivery & Logistics": ("can_view",),
        "Sales History": ("can_view",),
        "Sales Reports": ("can_view",),
        "Dashboard Reports": ("can_view",),
    }
    for module, actions in billing_actions.items():
        _grant(result["Billing Staff"], module, *actions,
               can_view_all=(module != "Sales Reports"))
    for module in ("Sales & CRM", "Reports"):
        _grant(result["Billing Staff"], module, "can_view", can_view_all=False)
    _grant(result["Billing Staff"], "Inventory & Catalog", "can_view")

    inventory_actions = {
        "Products": ("can_view", "can_add", "can_edit"),
        "Stock Adjustment": ("can_view", "can_add", "can_edit"),
        "Categories": ("can_view", "can_add", "can_edit"),
        "Brands": ("can_view", "can_add", "can_edit"),
        "Units": ("can_view", "can_add", "can_edit"),
        "Suppliers": ("can_view", "can_add", "can_edit"),
        "Purchases": ("can_view", "can_add", "can_edit"),
        "Purchase Returns": ("can_view",),
        "Purchase Reports": ("can_view",),
        "Inventory Reports": ("can_view",),
        "Stock Reports": ("can_view",),
    }
    for module, actions in inventory_actions.items():
        _grant(result["Inventory Staff"], module, *actions, can_view_all=True,
               can_view_cost=module in COST_MODULES)
    _grant(result["Inventory Staff"], "Inventory & Catalog", "can_view", can_view_all=True)

    _grant(result["Delivery Staff"], "Delivery & Logistics", "can_view", "can_edit")

    accountant_modules = (
        "POS Billing", "Sales Returns", "Customers", "Products",
        "Stock Adjustment", "Categories", "Brands", "Units", "Suppliers",
        "Purchases", "Purchase Returns", "Sales History", "Credit Sales",
        "Dashboard Reports", "Sales Reports", "Purchase Reports",
        "Inventory Reports", "Stock Reports", "GST Reports", "Profit & Loss",
        "Customer Reports", "Supplier Reports", "Dashboard",
    )
    for module in accountant_modules:
        actions = ("can_view", "can_add", "can_edit") if module == "Credit Sales" else ("can_view",)
        _grant(result["Accountant"], module, *actions, can_view_all=True,
               can_view_cost=module in COST_MODULES)
    for module in ("Sales & CRM", "Reports", "Inventory & Catalog"):
        _grant(result["Accountant"], module, "can_view", can_view_all=True,
               can_view_cost=module in COST_MODULES)
    _grant(result["Admin"], "Inventory & Catalog", "can_view", can_view_all=True, can_view_cost=True)
    _grant(result["Admin"], "Sales & CRM", "can_view", can_view_all=True, can_view_cost=True)
    _grant(result["Admin"], "Human Resources", "can_view", can_view_all=True, can_view_cost=True)
    _grant(result["Admin"], "Reports", "can_view", can_view_all=True, can_view_cost=True)

    for role in ("Admin", "Manager", "Inventory Staff", "Accountant"):
        for module in SIDEBAR_MODULES:
            result[role][module]["can_view_all"] = True
            result[role][module]["can_view_cost"] = True
    for module in SIDEBAR_MODULES:
        result["Billing Staff"][module]["can_view_all"] = module != "Sales Reports"
        result["Billing Staff"][module]["can_view_cost"] = False
        result["Delivery Staff"][module]["can_view_all"] = False
        result["Delivery Staff"][module]["can_view_cost"] = False
    return result


def connect():
    return mysql.connector.connect(
        host=settings.DB_HOST, user=settings.DB_USER,
        password=settings.DB_PASSWORD, port=settings.DB_PORT,
        database=settings.DB_NAME,
    )


def rows(cursor, query, params=()):
    cursor.execute(query, params)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def serializable(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, Decimal):
        return str(value)
    return value


def get_columns(cursor, table):
    cursor.execute("SHOW COLUMNS FROM `{}`".format(table))
    return {row[0] for row in cursor.fetchall()}


def backup_state(cursor):
    role_rows = rows(cursor, "SELECT * FROM roles")
    roles_by_id = {int(role["id"]): role["role_name"] for role in role_rows}
    target_ids = {role_id for role_id, name in roles_by_id.items() if name in ROLE_NAMES}
    old_unmapped = []
    for role_id, role_name in roles_by_id.items():
        if role_name in ("Staff", "Super Admin") and role_id not in target_ids:
            if role_name == "Super Admin":
                cursor.execute("SELECT username AS name FROM users WHERE role_id = %s", (role_id,))
                old_unmapped.extend((role_name, row[0]) for row in cursor.fetchall())
                cursor.execute(
                    "SELECT username AS name FROM employees "
                    "WHERE role = %s OR LOWER(role) = 'super admin'",
                    (str(role_id),),
                )
                old_unmapped.extend((role_name, row[0]) for row in cursor.fetchall())
            else:
                cursor.execute(
                    "SELECT username AS name FROM employees "
                    "WHERE (role = %s OR LOWER(role) = 'staff') "
                    "AND LOWER(username) <> 'tony' AND LOWER(full_name) <> 'tony'",
                    (str(role_id),),
                )
                old_unmapped.extend((role_name, row[0]) for row in cursor.fetchall())
                cursor.execute("SELECT username AS name FROM users WHERE role_id = %s", (role_id,))
                old_unmapped.extend((role_name, row[0]) for row in cursor.fetchall())
    if old_unmapped:
        labels = ", ".join("{}:{}".format(role, name) for role, name in old_unmapped)
        raise RuntimeError("Unmapped Staff/Super Admin users need a decision: " + labels)

    tony_rows = rows(
        cursor,
        "SELECT * FROM employees WHERE LOWER(username) = 'tony' OR LOWER(full_name) = 'tony'",
    )
    if len(tony_rows) != 1:
        raise RuntimeError("Expected exactly one Tony employee record; found {}.".format(len(tony_rows)))
    tony = tony_rows[0]
    entities = {
        "roles": role_rows,
        "permissions": rows(cursor, "SELECT * FROM permissions"),
        "users": rows(cursor, "SELECT id, role_id FROM users"),
        "employee_roles": rows(cursor, "SELECT id, role FROM employees"),
        "tony": tony,
        "tony_relations": {},
    }
    cursor.execute("SHOW TABLES")
    table_names = {row[0] for row in cursor.fetchall()}
    for table, key in (("attendance", "employee_id"), ("leaves", "employee_id"),
                       ("payroll", "employee_id"), ("deliveries", "driver_id")):
        if table in table_names:
            entities["tony_relations"][table] = rows(
                cursor, "SELECT * FROM `{}` WHERE `{}` = %s".format(table, key),
                (tony["id"],),
            )
    entities["roles_by_id"] = {str(role_id): name for role_id, name in roles_by_id.items()}
    return entities


def create_backup(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS rbac_migration_backups (
            migration_id VARCHAR(100) PRIMARY KEY,
            status VARCHAR(20) NOT NULL,
            payload LONGTEXT NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("SELECT status, payload FROM rbac_migration_backups WHERE migration_id = %s",
                   (MIGRATION_ID,))
    existing = cursor.fetchone()
    if existing:
        return existing[0], json.loads(existing[1])
    payload = backup_state(cursor)
    encoded = json.dumps(payload, default=serializable)
    cursor.execute(
        "INSERT INTO rbac_migration_backups (migration_id, status, payload) VALUES (%s, %s, %s)",
        (MIGRATION_ID, "started", encoded),
    )
    return "started", payload


def ensure_column(cursor, table, definition):
    column = definition.split()[0].strip("`")
    if column not in get_columns(cursor, table):
        cursor.execute("ALTER TABLE `{}` ADD COLUMN {}".format(table, definition))


def ensure_schema(cursor):
    ensure_column(cursor, "roles", "`is_protected` TINYINT(1) NOT NULL DEFAULT 0")
    for name in ("can_void", "can_approve", "can_view_all", "can_view_cost"):
        ensure_column(cursor, "permissions", "`{}` TINYINT(1) NOT NULL DEFAULT 0".format(name))
    ensure_column(cursor, "sales", "`status` VARCHAR(20) NOT NULL DEFAULT 'Active'")
    ensure_column(cursor, "sales", "`void_reason` TEXT NULL")
    ensure_column(cursor, "sales", "`voided_by` INT NULL")
    ensure_column(cursor, "sales", "`voided_at` DATETIME NULL")
    ensure_column(cursor, "sales", "`created_by_type` VARCHAR(20) NOT NULL DEFAULT 'user'")
    ensure_column(cursor, "sales", "`voided_by_type` VARCHAR(20) NULL")
    ensure_column(cursor, "deliveries", "`delivery_proof` TEXT NULL")
    for table in ("products", "categories", "customers", "suppliers"):
        ensure_column(cursor, table, "`is_active` TINYINT(1) NOT NULL DEFAULT 1")
    for table in ("sales_returns", "purchases", "stock_adjustments"):
        ensure_column(cursor, table, "`approval_status` VARCHAR(20) NOT NULL DEFAULT 'Approved'")
        ensure_column(cursor, table, "`approved_by` INT NULL")
        ensure_column(cursor, table, "`approved_at` DATETIME NULL")
        ensure_column(cursor, table, "`created_by_type` VARCHAR(20) NOT NULL DEFAULT 'user'")
        ensure_column(cursor, table, "`approved_by_type` VARCHAR(20) NULL")
    ensure_column(cursor, "purchases", "`approval_amount_paid` DECIMAL(10,2) NOT NULL DEFAULT 0")
    ensure_column(cursor, "purchases", "`requested_payment_status` VARCHAR(20) NOT NULL DEFAULT 'Unpaid'")


def apply_role_changes(cursor, payload):
    role_ids = {row["role_name"]: int(row["id"]) for row in payload["roles"]}
    for name in ROLE_NAMES:
        if name not in role_ids:
            cursor.execute(
                "INSERT INTO roles (role_name, description, is_protected) VALUES (%s, %s, %s)",
                (name, ROLE_DESCRIPTIONS[name], name == "Admin"),
            )
            role_ids[name] = cursor.lastrowid
    # Resolve legacy role assignments before removing any old role rows.
    old_ids = {int(key): name for key, name in payload["roles_by_id"].items()}
    mapping = {"Cashier": "Billing Staff", "Store Keeper": "Inventory Staff"}
    for old_id, name in old_ids.items():
        if name in mapping:
            cursor.execute("UPDATE users SET role_id = %s WHERE role_id = %s",
                           (role_ids[mapping[name]], old_id))
            cursor.execute("UPDATE employees SET role = %s WHERE role = %s",
                           (str(role_ids[mapping[name]]), str(old_id)))
        elif name in ("Staff", "Super Admin"):
            if name == "Staff":
                cursor.execute(
                    "DELETE FROM employees WHERE LOWER(username) = 'tony' AND role = %s",
                    (str(old_id),),
                )
    # Normalize employee roles that still store role names instead of IDs.
    for old_role, new_role in mapping.items():
        cursor.execute(
            "UPDATE employees SET role = %s WHERE LOWER(role) = LOWER(%s)",
            (str(role_ids[new_role]), old_role),
        )
    for name in ROLE_NAMES:
        cursor.execute(
            "UPDATE employees SET role = %s WHERE LOWER(role) = LOWER(%s)",
            (str(role_ids[name]), name),
        )
    cursor.execute("DELETE FROM roles WHERE role_name NOT IN ({})".format(
        ", ".join(["%s"] * len(ROLE_NAMES))), ROLE_NAMES)
    cursor.execute("UPDATE roles SET is_protected = 0")
    cursor.execute("UPDATE roles SET is_protected = 1 WHERE role_name = 'Admin'")
    cursor.execute("""
        SELECT
            (SELECT COUNT(*) FROM users u JOIN roles r ON r.id = u.role_id
             WHERE r.is_protected = 1 AND u.status = 'Active')
            +
            (SELECT COUNT(*) FROM employees e JOIN roles r ON r.id = CAST(e.role AS UNSIGNED)
             WHERE r.is_protected = 1 AND e.status = 'Active' AND e.login_enabled = 'Yes')
    """)
    if int(cursor.fetchone()[0]) < 1:
        raise RuntimeError("Migration would leave the system without an active Admin.")

    matrix = permission_matrix()
    cursor.execute("DELETE FROM permissions")
    for role, modules in matrix.items():
        for module, perms in modules.items():
            cursor.execute("""
                INSERT INTO permissions
                    (role_id, module, can_view, can_add, can_edit, can_delete,
                     can_void, can_approve, can_view_all, can_view_cost)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                role_ids[role], module,
                int(perms["can_view"]), int(perms["can_add"]),
                int(perms["can_edit"]), int(perms["can_delete"]),
                int(perms["can_void"]), int(perms["can_approve"]),
                int(perms["can_view_all"]), int(perms["can_view_cost"]),
            ))


def apply_permission_fix(cursor):
    cursor.execute(
        "SELECT status FROM rbac_migration_backups WHERE migration_id = %s",
        (PERMISSION_FIX_MIGRATION_ID,),
    )
    existing = cursor.fetchone()
    if existing:
        if existing[0] == "applied":
            return
        raise RuntimeError(
            "Permission correction migration is already recorded as {}.".format(existing[0])
        )

    previous = rows(
        cursor,
        "SELECT role_id, module, can_delete FROM permissions "
        "WHERE module = %s AND can_delete = 1",
        ("Security",),
    )
    cursor.execute(
        "INSERT INTO rbac_migration_backups (migration_id, status, payload) "
        "VALUES (%s, 'started', %s)",
        (PERMISSION_FIX_MIGRATION_ID, json.dumps(previous, default=serializable)),
    )
    cursor.execute(
        "UPDATE permissions SET can_delete = 0 WHERE module = %s AND can_delete = 1",
        ("Security",),
    )
    cursor.execute(
        "UPDATE rbac_migration_backups SET status = 'applied' WHERE migration_id = %s",
        (PERMISSION_FIX_MIGRATION_ID,),
    )


def rollback_permission_fix(cursor):
    cursor.execute(
        "SELECT status, payload FROM rbac_migration_backups WHERE migration_id = %s",
        (PERMISSION_FIX_MIGRATION_ID,),
    )
    record = cursor.fetchone()
    if not record or record[0] == "rolled_back":
        return
    if record[0] != "applied":
        raise RuntimeError("Permission correction migration is not in an applied state.")
    for permission in json.loads(record[1]):
        cursor.execute(
            "SELECT 1 FROM permissions WHERE role_id = %s AND module = %s",
            (permission["role_id"], permission["module"]),
        )
        if not cursor.fetchone():
            raise RuntimeError(
                "Cannot reverse permission correction: the saved permission row is missing."
            )
        cursor.execute(
            "UPDATE permissions SET can_delete = %s WHERE role_id = %s AND module = %s",
            (permission["can_delete"], permission["role_id"], permission["module"]),
        )
    cursor.execute(
        "UPDATE rbac_migration_backups SET status = 'rolled_back' WHERE migration_id = %s",
        (PERMISSION_FIX_MIGRATION_ID,),
    )


def apply():
    connection = connect()
    cursor = connection.cursor()
    try:
        status, payload = create_backup(cursor)
        connection.commit()
        if status == "applied":
            apply_permission_fix(cursor)
            connection.commit()
            print("RBAC migration is already applied.")
            return
        if status == "rolled_back":
            raise RuntimeError("This migration was already rolled back; create a new migration version.")
        # This user is explicitly being removed; the saved snapshot retains their HR history for rollback.
        ensure_schema(cursor)
        tony_id = payload["tony"]["id"]
        for table in ("attendance", "leaves", "payroll"):
            cursor.execute("DELETE FROM `{}` WHERE employee_id = %s".format(table), (tony_id,))
        cursor.execute("DELETE FROM employees WHERE id = %s", (tony_id,))
        apply_role_changes(cursor, payload)
        cursor.execute(
            "UPDATE rbac_migration_backups SET status = 'applied' WHERE migration_id = %s",
            (MIGRATION_ID,),
        )
        apply_permission_fix(cursor)
        connection.commit()
        print("RBAC migration applied; Tony and associated HR records are restorable from the migration backup.")
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


def _assert_rollback_safe(cursor, payload):
    original_user_ids = {int(row["id"]) for row in payload["users"]}
    original_employee_ids = {int(row["id"]) for row in payload["employee_roles"]}
    cursor.execute("SELECT id, role_name FROM roles")
    role_ids = {row[0]: row[1] for row in cursor.fetchall()}
    original_role_ids = {int(row["id"]) for row in payload["roles"]}
    migration_role_ids = {role_id for role_id, name in role_ids.items() if name in ROLE_NAMES}
    for role_id in migration_role_ids:
        cursor.execute("SELECT id FROM users WHERE role_id = %s", (role_id,))
        if any(row[0] not in original_user_ids for row in cursor.fetchall()):
            raise RuntimeError("Rollback refused: a user created after migration is assigned to a target role.")
        cursor.execute("SELECT id FROM employees WHERE role = %s", (str(role_id),))
        if any(row[0] not in original_employee_ids for row in cursor.fetchall()):
            raise RuntimeError("Rollback refused: an employee created after migration is assigned to a target role.")


def rollback():
    connection = connect()
    cursor = connection.cursor()
    try:
        cursor.execute("SELECT status, payload FROM rbac_migration_backups WHERE migration_id = %s",
                       (MIGRATION_ID,))
        record = cursor.fetchone()
        if not record or record[0] != "applied":
            raise RuntimeError("The RBAC migration is not in an applied state.")
        payload = json.loads(record[1])
        _assert_rollback_safe(cursor, payload)
        rollback_permission_fix(cursor)

        cursor.execute("SET FOREIGN_KEY_CHECKS = 0")
        cursor.execute("DELETE FROM permissions")
        cursor.execute("DELETE FROM roles")
        for role in payload["roles"]:
            cols = list(role)
            placeholders = ", ".join(["%s"] * len(cols))
            cursor.execute(
                "INSERT INTO roles ({}) VALUES ({})".format(
                    ", ".join("`{}`".format(col) for col in cols), placeholders
                ),
                tuple(role[col] for col in cols),
            )
        for user in payload["users"]:
            cursor.execute("UPDATE users SET role_id = %s WHERE id = %s",
                           (user["role_id"], user["id"]))
        for employee in payload["employee_roles"]:
            if int(employee["id"]) != int(payload["tony"]["id"]):
                cursor.execute("UPDATE employees SET role = %s WHERE id = %s",
                               (employee["role"], employee["id"]))

        tony = payload["tony"]
        columns = list(tony)
        cursor.execute(
            "INSERT INTO employees ({}) VALUES ({})".format(
                ", ".join("`{}`".format(col) for col in columns),
                ", ".join(["%s"] * len(columns)),
            ),
            tuple(tony[col] for col in columns),
        )
        for table, records in payload["tony_relations"].items():
            for record in records:
                if table == "deliveries":
                    cursor.execute(
                        "UPDATE deliveries SET driver_id = %s WHERE id = %s",
                        (tony["id"], record["id"]),
                    )
                    continue
                cols = list(record)
                cursor.execute(
                    "INSERT INTO `{}` ({}) VALUES ({})".format(
                        table, ", ".join("`{}`".format(col) for col in cols),
                        ", ".join(["%s"] * len(cols)),
                    ),
                    tuple(record[col] for col in cols),
                )
        for perm in payload["permissions"]:
            cols = list(perm)
            cursor.execute(
                "INSERT INTO permissions ({}) VALUES ({})".format(
                    ", ".join("`{}`".format(col) for col in cols),
                    ", ".join(["%s"] * len(cols)),
                ),
                tuple(perm[col] for col in cols),
            )

        for table, columns in (
            ("sales", (
                "status", "void_reason", "voided_by", "voided_at",
                "created_by_type", "voided_by_type",
            )),
            ("deliveries", ("delivery_proof",)),
            ("products", ("is_active",)),
            ("categories", ("is_active",)),
            ("customers", ("is_active",)),
            ("suppliers", ("is_active",)),
            ("sales_returns", (
                "approval_status", "approved_by", "approved_at",
                "created_by_type", "approved_by_type",
            )),
            ("purchases", (
                "approval_status", "approved_by", "approved_at",
                "created_by_type", "approved_by_type",
                "approval_amount_paid", "requested_payment_status",
            )),
            ("stock_adjustments", (
                "approval_status", "approved_by", "approved_at",
                "created_by_type", "approved_by_type",
            )),
            ("permissions", ("can_void", "can_approve", "can_view_all", "can_view_cost")),
            ("roles", ("is_protected",)),
        ):
            present = get_columns(cursor, table)
            for column in columns:
                if column in present:
                    cursor.execute("ALTER TABLE `{}` DROP COLUMN `{}`".format(table, column))
        cursor.execute(
            "UPDATE rbac_migration_backups SET status = 'rolled_back' WHERE migration_id = %s",
            (MIGRATION_ID,),
        )
        cursor.execute("SET FOREIGN_KEY_CHECKS = 1")
        connection.commit()
        print("RBAC migration rolled back, including Tony and his related records.")
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("up", "down"))
    action = parser.parse_args().action
    if action == "up":
        apply()
    else:
        rollback()


if __name__ == "__main__":
    main()
