import unittest
from unittest.mock import MagicMock, patch

from models.customer_model import CustomerModel
from models.employee_model import EmployeeModel
from models.product_model import ProductModel
from models.report_model import ReportModel
from models.sale_model import SaleModel
from models.supplier_model import SupplierModel
from models.tenant_model import TenantModel, _slug_code
from utils.rbac import route_permission
from utils.tenant import (
    clear_tenant_cache,
    resolve_branch_filter,
    resolve_write_branch_id,
    scoped_where_sql,
    stamp_insert_tenant,
    table_has_column,
    tenant_where_clause,
)


class MultiTenantTests(unittest.TestCase):
    def setUp(self):
        clear_tenant_cache()
        ReportModel.clear_schema_cache()
    def test_slug_code_normalizes_names(self):
        self.assertEqual(_slug_code("Chennai Main Branch!"), "CHENNAI-MAIN-BRANCH")
        self.assertEqual(_slug_code("   ", "HQ"), "HQ")

    def test_tenant_where_clause_company_and_branch(self):
        sql, params = tenant_where_clause("s", company_id=2, branch_id=5, has_company_col=True, has_branch_col=True)
        self.assertEqual(sql, " AND s.company_id = %s AND s.branch_id = %s")
        self.assertEqual(params, [2, 5])

        sql2, params2 = tenant_where_clause("p", company_id=2, branch_id=5, has_company_col=True, has_branch_col=False)
        self.assertEqual(sql2, " AND p.company_id = %s")
        self.assertEqual(params2, [2])

    def test_branch_assigned_user_is_locked_to_own_branch(self):
        mock_user = MagicMock(is_authenticated=True, company_id=3, branch_id=7)
        with patch("utils.tenant.current_user", mock_user):
            # Even if user asks for branch 99, locked to branch 7
            self.assertEqual(resolve_branch_filter(99), 7)
            self.assertEqual(resolve_write_branch_id(99, default_branch_id=1), 7)

    def test_all_branch_user_can_filter_or_view_all(self):
        mock_user = MagicMock(is_authenticated=True, company_id=3, branch_id=None)
        with patch("utils.tenant.current_user", mock_user):
            self.assertEqual(resolve_branch_filter(12), 12)
            self.assertIsNone(resolve_branch_filter(None))
            self.assertEqual(resolve_write_branch_id(12, default_branch_id=1), 12)
            self.assertEqual(resolve_write_branch_id(None, default_branch_id=1), 1)

    def test_head_office_cannot_be_deactivated(self):
        with patch.object(TenantModel, "get_branch_by_id", return_value={"id": 1, "is_head_office": 1}):
            with self.assertRaisesRegex(ValueError, "head office branch cannot be deactivated"):
                TenantModel.update_branch(1, 1, "Main HQ", status="Inactive")

    def test_create_branch_rejects_blank_name(self):
        with self.assertRaisesRegex(ValueError, "Branch name is required"):
            TenantModel.create_branch(1, "   ")

    def test_report_tenant_clauses_skip_missing_columns(self):
        ReportModel.clear_schema_cache()
        with patch.object(ReportModel, "_has_col", side_effect=lambda t, c: c == "company_id"):
            clauses, params = ReportModel._tenant_clauses("sales", "s", {"company_id": 4, "branch_id": 9})
        self.assertEqual(clauses, ["s.company_id = %s"])
        self.assertEqual(params, [4])

    def test_branch_routes_registered_in_rbac(self):
        self.assertEqual(route_permission("branches.index"), ("Company Profile", "can_view"))
        self.assertEqual(route_permission("branches.add"), ("Company Profile", "can_edit"))
        self.assertEqual(route_permission("branches.edit"), ("Company Profile", "can_edit"))

    def test_table_has_column_caches_schema(self):
        with patch("database.Database.fetch_all", return_value=[{"Field": "id"}, {"Field": "company_id"}]) as mock_fetch:
            self.assertTrue(table_has_column("sales", "company_id"))
            self.assertFalse(table_has_column("sales", "branch_id"))
            # Cached on second call
            self.assertTrue(table_has_column("sales", "company_id"))
            self.assertEqual(mock_fetch.call_count, 1)

    def test_scoped_where_sql_with_and_without_branch(self):
        mock_user = MagicMock(is_authenticated=True, company_id=4, branch_id=9)
        with patch("utils.tenant.current_user", mock_user), \
                patch("utils.tenant.table_has_column", side_effect=lambda t, c: c in ("company_id", "branch_id")):
            sql, params = scoped_where_sql("sales", alias="s", include_branch=True)
            self.assertEqual(sql, " AND s.company_id = %s AND s.branch_id = %s")
            self.assertEqual(params, [4, 9])

            sql_nob, params_nob = scoped_where_sql("customers", alias="c", include_branch=False)
            self.assertEqual(sql_nob, " AND c.company_id = %s")
            self.assertEqual(params_nob, [4])

    def test_scoped_where_sql_noop_pre_migration(self):
        with patch("utils.tenant.table_has_column", return_value=False):
            sql, params = scoped_where_sql("sales", alias="s", include_branch=True)
            self.assertEqual(sql, "")
            self.assertEqual(params, [])

    def test_stamp_insert_tenant_adds_ids_without_duplicating(self):
        mock_user = MagicMock(is_authenticated=True, company_id=2, branch_id=5)
        with patch("utils.tenant.current_user", mock_user), \
                patch("utils.tenant.table_has_column", side_effect=lambda t, c: c in ("company_id", "branch_id")), \
                patch("utils.tenant.default_branch_id_for_company", return_value=1):
            cols, vals = stamp_insert_tenant("sales", ["invoice_number"], ["INV-1"], include_branch=True)
            self.assertEqual(cols, ["invoice_number", "company_id", "branch_id"])
            self.assertEqual(vals, ["INV-1", 2, 5])

            # Does not duplicate already-present columns
            cols2, vals2 = stamp_insert_tenant("sales", ["invoice_number", "company_id"], ["INV-1", 99], include_branch=False)
            self.assertEqual(cols2, ["invoice_number", "company_id"])
            self.assertEqual(vals2, ["INV-1", 99])

    def test_customer_and_product_reads_are_company_scoped(self):
        mock_user = MagicMock(is_authenticated=True, company_id=3, branch_id=None)
        with patch("utils.tenant.current_user", mock_user), \
                patch("utils.tenant.table_has_column", side_effect=lambda t, c: c == "company_id"), \
                patch("database.Database.fetch_all", return_value=[]) as mock_fetch:
            CustomerModel.get_all_customers()
            self.assertIn("company_id = %s", mock_fetch.call_args.args[0])
            self.assertEqual(mock_fetch.call_args.args[1], (3,))

            ProductModel.get_all_products()
            self.assertIn("p.company_id = %s", mock_fetch.call_args.args[0])
            self.assertEqual(mock_fetch.call_args.args[1], (3,))

    def test_supplier_create_stamps_company_id(self):
        mock_user = MagicMock(is_authenticated=True, company_id=6, branch_id=None)
        with patch("utils.tenant.current_user", mock_user), \
                patch("utils.tenant.table_has_column", side_effect=lambda t, c: c == "company_id"), \
                patch("database.Database.execute_query", return_value=10) as mock_exec:
            SupplierModel.create_supplier("Acme", "John", "9999999999", "a@b.com", "Addr", "GST123")
            self.assertIn("`company_id`", mock_exec.call_args.args[0])
            self.assertEqual(mock_exec.call_args.args[1][-1], 6)

    def test_sale_and_employee_queries_are_branch_scoped(self):
        mock_user = MagicMock(is_authenticated=True, company_id=2, branch_id=8)
        with patch("utils.tenant.current_user", mock_user), \
                patch("utils.tenant.table_has_column", side_effect=lambda t, c: c in ("company_id", "branch_id")), \
                patch("database.Database.fetch_all", return_value=[]) as mock_fetch:
            SaleModel.get_all_sales()
            self.assertIn("s.company_id = %s AND s.branch_id = %s", mock_fetch.call_args.args[0])
            self.assertEqual(mock_fetch.call_args.args[1], (2, 8))

            EmployeeModel.get_all_employees()
            self.assertIn("e.company_id = %s AND e.branch_id = %s", mock_fetch.call_args.args[0])
            self.assertEqual(mock_fetch.call_args.args[1], (2, 8))

    def test_superadmin_company_routes_registered_in_rbac(self):
        self.assertEqual(route_permission("superadmin.companies"), ("Admin Management", "can_view"))
        self.assertEqual(route_permission("superadmin.create_company"), ("Admin Management", "can_add"))
        self.assertEqual(route_permission("superadmin.update_company"), ("Admin Management", "can_edit"))

    def test_onboard_company_validates_inputs(self):
        with self.assertRaisesRegex(ValueError, "Company name is required"):
            TenantModel.onboard_company("   ")

        with patch("database.Database.fetch_one", return_value={"id": 1}):
            with self.assertRaisesRegex(ValueError, "already exists"):
                TenantModel.onboard_company("Existing Co")

        with patch("database.Database.fetch_one", return_value=None):
            with self.assertRaisesRegex(ValueError, "at least 3 characters"):
                TenantModel.onboard_company("New Co", admin_username="ab", admin_password="password123")
            with self.assertRaisesRegex(ValueError, "at least 8 characters"):
                TenantModel.onboard_company("New Co", admin_username="new_admin", admin_password="short")

    def test_onboard_company_creates_company_hq_settings_and_admin(self):
        fake_cursor = MagicMock()
        fake_cursor.lastrowid = None
        last_ids = iter([2, 10, 99, 50])
        def set_lastrowid(*args, **kwargs):
            fake_cursor.lastrowid = next(last_ids)
        fake_cursor.execute.side_effect = set_lastrowid
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cursor

        with patch("database.Database.fetch_one", return_value=None), \
                patch("database.Database.get_connection", return_value=fake_conn), \
                patch("models.user_model.UserModel.get_user_by_username", return_value=None), \
                patch("models.user_model.UserModel.get_admin_role", return_value={"id": 2, "role_name": "Admin"}), \
                patch("models.user_model.UserModel.hash_password", return_value="hashed"), \
                patch("utils.tenant.table_has_column", return_value=True):
            cid, hq_id, admin_id = TenantModel.onboard_company(
                company_name="Apex Retail",
                hq_branch_name="Apex HQ",
                admin_username="apex_admin",
                admin_name="Apex Owner",
                admin_password="strongpassword",
            )
        self.assertEqual((cid, hq_id, admin_id), (2, 10, 50))
        self.assertTrue(fake_conn.commit.called)
        self.assertEqual(fake_cursor.execute.call_count, 4)

    def test_update_company_blocks_deactivating_last_active(self):
        with patch.object(TenantModel, "get_company_by_id", return_value={"id": 1, "status": "Active"}), \
                patch.object(TenantModel, "active_company_count", return_value=1):
            with self.assertRaisesRegex(ValueError, "last active company cannot be deactivated"):
                TenantModel.update_company(1, "Sakthi Billing Software", status="Inactive")


if __name__ == "__main__":
    unittest.main()
