import re
from database import Database
from utils.logger import LogManager

logger = LogManager.get_logger("tenant_model")


def _slug_code(name, fallback="MAIN"):
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", (name or "").strip()).strip("-").upper()
    return cleaned[:24] or fallback


class TenantModel:
    """Manages companies (tenants) and their branches/locations."""

    _tables_cache = {}

    @classmethod
    def _has_table(cls, table_name):
        if table_name not in cls._tables_cache:
            try:
                rows = Database.fetch_all("SHOW TABLES LIKE %s", (table_name,))
                cls._tables_cache[table_name] = bool(rows)
            except Exception:
                cls._tables_cache[table_name] = False
        return cls._tables_cache[table_name]

    @classmethod
    def clear_cache(cls):
        cls._tables_cache.clear()

    # ------------------------------------------------------------------
    # Companies
    # ------------------------------------------------------------------
    @classmethod
    def get_companies(cls):
        if not cls._has_table("companies"):
            return []
        return Database.fetch_all("SELECT * FROM companies ORDER BY id ASC")

    @classmethod
    def get_companies_with_counts(cls):
        """Lists companies with HQ branch name, branch count, and Admin/user counts."""
        if not cls._has_table("companies"):
            return []
        from utils.tenant import table_has_column
        has_user_company = table_has_column("users", "company_id")
        admin_col = """
            (SELECT COUNT(*) FROM users u
             JOIN roles r ON r.id = u.role_id
             WHERE u.company_id = c.id AND LOWER(r.role_name) = 'admin' AND u.status = 'Active')
        """ if has_user_company else "0"
        user_col = "(SELECT COUNT(*) FROM users u WHERE u.company_id = c.id AND u.status = 'Active')" if has_user_company else "0"
        return Database.fetch_all(f"""
            SELECT c.*,
                   (SELECT b.branch_name FROM branches b
                    WHERE b.company_id = c.id AND b.is_head_office = 1
                    ORDER BY b.id ASC LIMIT 1) AS hq_branch_name,
                   (SELECT COUNT(*) FROM branches b WHERE b.company_id = c.id) AS branch_count,
                   {admin_col} AS admin_count,
                   {user_col} AS user_count
            FROM companies c
            ORDER BY c.id ASC
        """)

    @classmethod
    def get_company_by_id(cls, company_id):
        if not cls._has_table("companies") or not company_id:
            return None
        return Database.fetch_one("SELECT * FROM companies WHERE id = %s", (company_id,))

    @classmethod
    def active_company_count(cls):
        if not cls._has_table("companies"):
            return 0
        row = Database.fetch_one("SELECT COUNT(*) AS total FROM companies WHERE status = 'Active'")
        return int((row or {}).get("total", 0))

    @classmethod
    def onboard_company(
        cls,
        company_name,
        company_code=None,
        gst_number=None,
        phone=None,
        email=None,
        hq_branch_name="Head Office",
        city=None,
        state=None,
        address=None,
        admin_username=None,
        admin_name=None,
        admin_email=None,
        admin_phone=None,
        admin_password=None,
    ):
        """
        Atomically creates a new company, its Head Office branch, a default
        company_settings row (if migrated), and optionally an initial Admin user.
        Returns (company_id, hq_branch_id, admin_user_id).
        """
        import secrets
        from models.user_model import UserModel
        from utils.tenant import table_has_column

        name = (company_name or "").strip()
        if not name:
            raise ValueError("Company name is required.")
        code = _slug_code(company_code or name, "COMP")
        existing = Database.fetch_one(
            "SELECT id FROM companies WHERE LOWER(company_name) = LOWER(%s) OR company_code = %s",
            (name, code),
        )
        if existing:
            raise ValueError(f"Company '{name}' (or code '{code}') already exists.")

        create_admin = bool((admin_username or "").strip())
        admin_role = None
        if create_admin:
            admin_username = admin_username.strip()
            if len(admin_username) < 3:
                raise ValueError("Admin username must be at least 3 characters.")
            if not admin_password or len(admin_password) < 8:
                raise ValueError("Admin password must be at least 8 characters.")
            if UserModel.get_user_by_username(admin_username):
                raise ValueError(f"Admin username '{admin_username}' is already taken.")
            admin_role = UserModel.get_admin_role()
            if not admin_role:
                raise ValueError("Admin role is missing in the database.")

        has_settings_company = table_has_column("company_settings", "company_id")
        has_user_company = table_has_column("users", "company_id")
        has_user_branch = table_has_column("users", "branch_id")
        pw_hash = UserModel.hash_password(admin_password) if create_admin else None

        conn = Database.get_connection()
        cursor = conn.cursor()
        try:
            conn.autocommit = False
            cursor.execute(
                """
                INSERT INTO companies (company_code, company_name, gst_number, phone, email, status)
                VALUES (%s, %s, %s, %s, %s, 'Active')
                """,
                (code, name, gst_number or None, phone or None, email or None),
            )
            company_id = cursor.lastrowid

            hq_name = (hq_branch_name or "Head Office").strip()
            hq_code = _slug_code(hq_name, "HQ")
            cursor.execute(
                """
                INSERT INTO branches
                    (company_id, branch_code, branch_name, city, state, address, phone, gst_number, is_head_office, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1, 'Active')
                """,
                (company_id, hq_code, hq_name, city or None, state or None, address or None, phone or None, gst_number or None),
            )
            hq_branch_id = cursor.lastrowid

            if has_settings_company:
                s_cols = ["company_id", "company_name", "store_name"]
                s_vals = [company_id, name, hq_name]
                for col, val in (
                    ("gst_number", gst_number or None),
                    ("phone", phone or None),
                    ("email", email or None),
                    ("city", city or None),
                    ("state", state or None),
                    ("address", address or None),
                    ("invoice_prefix", f"{code[:4]}-"),
                    ("employee_prefix", "EMP"),
                    ("currency_symbol", "₹"),
                ):
                    if table_has_column("company_settings", col):
                        s_cols.append(col)
                        s_vals.append(val)
                cursor.execute(
                    f"INSERT INTO company_settings ({', '.join(f'`{c}`' for c in s_cols)}) VALUES ({', '.join(['%s'] * len(s_cols))})",
                    tuple(s_vals),
                )

            admin_user_id = None
            if create_admin:
                u_cols = ["username", "password_hash", "role_id", "email", "phone", "security_question", "security_answer", "status"]
                u_vals = [
                    admin_username,
                    pw_hash,
                    admin_role["id"],
                    (admin_email or email or None),
                    (admin_phone or phone or None),
                    "Assigned by Super Admin",
                    secrets.token_hex(16),
                    "Active",
                ]
                if admin_name:
                    u_cols.append("name")
                    u_vals.append(admin_name.strip())
                if has_user_company:
                    u_cols.append("company_id")
                    u_vals.append(company_id)
                if has_user_branch:
                    u_cols.append("branch_id")
                    u_vals.append(None)  # All-branch access across this company
                cursor.execute(
                    f"INSERT INTO users ({', '.join(f'`{c}`' for c in u_cols)}) VALUES ({', '.join(['%s'] * len(u_cols))})",
                    tuple(u_vals),
                )
                admin_user_id = cursor.lastrowid

            conn.commit()
            return company_id, hq_branch_id, admin_user_id
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            try:
                conn.autocommit = True
            except Exception:
                pass
            conn.close()

    @classmethod
    def update_company(cls, company_id, company_name, gst_number=None, phone=None, email=None, status="Active"):
        existing = cls.get_company_by_id(company_id)
        if not existing:
            raise ValueError("Company not found.")
        name = (company_name or "").strip()
        if not name:
            raise ValueError("Company name is required.")
        if status not in ("Active", "Inactive"):
            raise ValueError("Invalid company status.")
        if existing.get("status") == "Active" and status != "Active" and cls.active_company_count() <= 1:
            raise ValueError("The last active company cannot be deactivated.")
        dup = Database.fetch_one(
            "SELECT id FROM companies WHERE LOWER(company_name) = LOWER(%s) AND id != %s",
            (name, int(company_id)),
        )
        if dup:
            raise ValueError(f"Another company named '{name}' already exists.")
        Database.execute_query(
            """
            UPDATE companies
            SET company_name = %s, gst_number = %s, phone = %s, email = %s, status = %s
            WHERE id = %s
            """,
            (name, gst_number or None, phone or None, email or None, status, int(company_id)),
        )
        return True

    @classmethod
    def create_company(cls, company_name, company_code=None, gst_number=None, phone=None, email=None, hq_branch_name="Head Office", city=None, state=None):
        name = (company_name or "").strip()
        if not name:
            raise ValueError("Company name is required.")
        code = _slug_code(company_code or name, "COMP")
        existing = Database.fetch_one(
            "SELECT id FROM companies WHERE LOWER(company_name) = LOWER(%s) OR company_code = %s",
            (name, code),
        )
        if existing:
            raise ValueError(f"Company '{name}' (or code '{code}') already exists.")

        conn = Database.get_connection()
        cursor = conn.cursor()
        try:
            conn.autocommit = False
            cursor.execute(
                """
                INSERT INTO companies (company_code, company_name, gst_number, phone, email, status)
                VALUES (%s, %s, %s, %s, %s, 'Active')
                """,
                (code, name, gst_number or None, phone or None, email or None),
            )
            company_id = cursor.lastrowid
            hq_code = _slug_code(hq_branch_name, "HQ")
            cursor.execute(
                """
                INSERT INTO branches
                    (company_id, branch_code, branch_name, city, state, phone, gst_number, is_head_office, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 1, 'Active')
                """,
                (company_id, hq_code, (hq_branch_name or "Head Office").strip(), city or None, state or None, phone or None, gst_number or None),
            )
            hq_branch_id = cursor.lastrowid
            conn.commit()
            return company_id, hq_branch_id
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            try:
                conn.autocommit = True
            except Exception:
                pass
            conn.close()

    # ------------------------------------------------------------------
    # Branches (Locations inside a Company)
    # ------------------------------------------------------------------
    @classmethod
    def get_branches(cls, company_id, active_only=False):
        if not cls._has_table("branches") or not company_id:
            return []
        where = "WHERE company_id = %s"
        params = [int(company_id)]
        if active_only:
            where += " AND status = 'Active'"
        return Database.fetch_all(
            f"SELECT * FROM branches {where} ORDER BY is_head_office DESC, branch_name ASC",
            tuple(params),
        )

    @classmethod
    def get_branch_by_id(cls, branch_id, company_id=None):
        if not cls._has_table("branches") or not branch_id:
            return None
        if company_id is not None:
            return Database.fetch_one(
                "SELECT * FROM branches WHERE id = %s AND company_id = %s",
                (int(branch_id), int(company_id)),
            )
        return Database.fetch_one("SELECT * FROM branches WHERE id = %s", (int(branch_id),))

    @classmethod
    def create_branch(cls, company_id, branch_name, branch_code=None, city=None, state=None, address=None, phone=None, gst_number=None, is_head_office=False):
        name = (branch_name or "").strip()
        if not name:
            raise ValueError("Branch name is required.")
        code = _slug_code(branch_code or city or name, "BR")
        dup = Database.fetch_one(
            "SELECT id FROM branches WHERE company_id = %s AND branch_code = %s",
            (int(company_id), code),
        )
        if dup:
            raise ValueError(f"Branch code '{code}' already exists in this company.")

        if is_head_office:
            Database.execute_query(
                "UPDATE branches SET is_head_office = 0 WHERE company_id = %s",
                (int(company_id),),
            )
        return Database.execute_query(
            """
            INSERT INTO branches
                (company_id, branch_code, branch_name, city, state, address, phone, gst_number, is_head_office, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'Active')
            """,
            (
                int(company_id), code, name, city or None, state or None,
                address or None, phone or None, gst_number or None,
                1 if is_head_office else 0,
            ),
        )

    @classmethod
    def update_branch(cls, branch_id, company_id, branch_name, city=None, state=None, address=None, phone=None, gst_number=None, status="Active", is_head_office=False):
        existing = cls.get_branch_by_id(branch_id, company_id)
        if not existing:
            raise ValueError("Branch not found for this company.")
        name = (branch_name or "").strip()
        if not name:
            raise ValueError("Branch name is required.")
        if status not in ("Active", "Inactive"):
            raise ValueError("Invalid branch status.")
        if existing.get("is_head_office") and status != "Active":
            raise ValueError("The head office branch cannot be deactivated.")

        if is_head_office:
            Database.execute_query(
                "UPDATE branches SET is_head_office = 0 WHERE company_id = %s AND id != %s",
                (int(company_id), int(branch_id)),
            )
        Database.execute_query(
            """
            UPDATE branches
            SET branch_name = %s, city = %s, state = %s, address = %s,
                phone = %s, gst_number = %s, status = %s, is_head_office = %s
            WHERE id = %s AND company_id = %s
            """,
            (
                name, city or None, state or None, address or None,
                phone or None, gst_number or None, status,
                1 if is_head_office else 0,
                int(branch_id), int(company_id),
            ),
        )
        return True
