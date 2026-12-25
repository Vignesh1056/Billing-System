import unittest
from unittest.mock import MagicMock, patch

import bcrypt

from models.user_model import UserModel
from routes.auth import DeveloperUser
from routes.dev import _verify_dev_credentials
from utils.rbac import route_permission


class PrivilegedAccessTests(unittest.TestCase):
    def test_super_admin_role_cannot_be_edited_even_by_super_admin(self):
        with patch("models.user_model.Database.fetch_one", return_value={"role_name": "Super Admin", "is_protected": 1}), \
             patch.object(UserModel, "get_role_level", return_value=90):
            with self.assertRaisesRegex(ValueError, "permanently protected"):
                UserModel.update_role_permissions(1, {}, actor_is_super_admin=True)

    def test_admin_cannot_edit_admin_role_permissions(self):
        with patch("models.user_model.Database.fetch_one", return_value={"role_name": "Admin", "is_protected": 1}), \
             patch.object(UserModel, "get_role_level", return_value=50):
            with self.assertRaisesRegex(ValueError, "Only a Super Admin"):
                UserModel.update_role_permissions(2, {}, actor_is_super_admin=False)

    def test_super_admin_cannot_edit_non_admin_role_permissions(self):
        with patch("models.user_model.Database.fetch_one", return_value={"role_name": "Manager", "is_protected": 0}), \
             patch.object(UserModel, "get_role_level", return_value=30):
            with self.assertRaisesRegex(ValueError, "only edit Admin role"):
                UserModel.update_role_permissions(3, {}, actor_is_super_admin=True)

    def test_super_admin_can_edit_admin_role_permissions(self):
        fake_cursor = MagicMock()
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cursor

        with patch("models.user_model.Database.fetch_one", return_value={"role_name": "Admin", "is_protected": 1}), \
             patch.object(UserModel, "get_role_level", return_value=50), \
             patch("models.user_model.Database.get_connection", return_value=fake_conn):
            ok = UserModel.update_role_permissions(
                2,
                {"Products": {"can_view": 1, "can_delete": 1}},
                actor_is_super_admin=True,
            )
        self.assertTrue(ok)
        self.assertTrue(fake_conn.commit.called)

    def test_last_super_admin_cannot_be_deactivated(self):
        with patch("models.user_model.Database.fetch_one", return_value={"role_id": 1, "status": "Active"}), \
             patch.object(UserModel, "is_super_admin_role", return_value=True), \
             patch.object(UserModel, "active_super_admin_count", return_value=1):
            with self.assertRaisesRegex(ValueError, "last active Super Admin"):
                UserModel.update_user_status(99, "Inactive")

    def test_admin_management_rejects_super_admin_target(self):
        with patch.object(UserModel, "get_user_by_id", return_value={"id": 1, "role_id": 9, "status": "Active"}), \
             patch.object(UserModel, "is_super_admin_role", return_value=True):
            with self.assertRaisesRegex(ValueError, "Super Admin accounts cannot"):
                UserModel.update_admin_account(1, "X", "x@y.com", "123", "Suspended")
            with self.assertRaisesRegex(ValueError, "Super Admin passwords cannot"):
                UserModel.reset_user_password_admin(1, "StrongPass123!")

    def test_developer_user_has_no_business_permissions(self):
        dev = DeveloperUser("dev_ops")
        self.assertTrue(dev.is_developer)
        self.assertFalse(dev.is_super_admin)
        self.assertFalse(dev.has_permission("Dashboard", "can_view"))
        self.assertFalse(dev.has_permission("Super Admin", "can_view"))
        self.assertEqual(dev.get_id(), "DEV_dev_ops")

    def test_verify_dev_credentials_uses_bcrypt(self):
        pw = "SuperStrongDevPass!99"
        pw_hash = bcrypt.hashpw(pw.encode("utf-8"), bcrypt.gensalt(rounds=4)).decode("utf-8")
        with patch("routes.dev.settings.DEV_USERNAME", "dev_ops"), \
             patch("routes.dev.settings.DEV_PASSWORD_HASH", pw_hash):
            self.assertTrue(_verify_dev_credentials("dev_ops", pw))
            self.assertFalse(_verify_dev_credentials("dev_ops", "wrong"))
            self.assertFalse(_verify_dev_credentials("other", pw))

    def test_superadmin_routes_registered_in_rbac(self):
        self.assertEqual(route_permission("superadmin.dashboard"), ("Super Admin", "can_view"))
        self.assertEqual(route_permission("superadmin.admins"), ("Admin Management", "can_view"))
        self.assertEqual(route_permission("superadmin.create_admin"), ("Admin Management", "can_add"))
        self.assertEqual(route_permission("superadmin.audit"), ("System Oversight", "can_view"))

    def test_dev_routes_disabled_returns_404(self):
        import flask
        from routes.dev import dev_bp

        test_app = flask.Flask(__name__)
        test_app.secret_key = "test"
        test_app.register_blueprint(dev_bp, url_prefix="/dev")
        with patch("routes.dev.settings.DEV_LOGIN_ENABLED", False):
            client = test_app.test_client()
            resp = client.get("/dev/login")
            self.assertEqual(resp.status_code, 404)


if __name__ == "__main__":
    unittest.main()
