import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi.testclient import TestClient

from axpert_platform.backend import main as backend_main
from axpert_platform.backend.auth import hash_secret
from axpert_platform.backend.db import Database


class AuthAdminApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        temp_root = Path(self.temp_dir.name)
        cert_path = temp_root / "tls" / "server.crt"
        key_path = temp_root / "tls" / "server.key"
        cert_path.parent.mkdir(parents=True, exist_ok=True)

        self.originals = {
            "database": backend_main.database,
            "poller": backend_main.poller,
            "bms_ble": backend_main.bms_ble,
            "mqtt": backend_main.mqtt,
            "tls": backend_main.tls,
        }

        backend_main.database = Database(temp_root / "axpert.db")
        backend_main.database.initialize()
        backend_main.database.ensure_default_admin(
            "admin",
            hash_secret("AdminPass123"),
            hash_secret("88888888"),
        )
        backend_main.poller = SimpleNamespace(
            start=AsyncMock(),
            stop=AsyncMock(),
            execute_command=AsyncMock(return_value="ACK"),
        )
        backend_main.bms_ble = SimpleNamespace(start=AsyncMock(), stop=AsyncMock())
        backend_main.mqtt = SimpleNamespace(
            reconfigure=Mock(),
            client=None,
            enabled=False,
            connect=Mock(),
            disconnect=Mock(),
        )
        backend_main.tls = SimpleNamespace(
            ensure_self_signed=Mock(return_value=(cert_path, key_path)),
            cert_path=cert_path,
            key_path=key_path,
        )

        self.client_manager = TestClient(backend_main.app)
        self.client = self.client_manager.__enter__()

    def tearDown(self) -> None:
        self.client_manager.__exit__(None, None, None)
        backend_main.database = self.originals["database"]
        backend_main.poller = self.originals["poller"]
        backend_main.bms_ble = self.originals["bms_ble"]
        backend_main.mqtt = self.originals["mqtt"]
        backend_main.tls = self.originals["tls"]
        self.temp_dir.cleanup()

    def login(self, username: str, password: str):
        return self.client.post("/api/v1/auth/login", data={"username": username, "password": password})

    def test_admin_create_user_duplicate_returns_conflict(self) -> None:
        login_response = self.login("admin", "AdminPass123")
        self.assertEqual(login_response.status_code, 200)

        create_response = self.client.post(
            "/api/v1/admin/users",
            data={
                "username": "operator_user",
                "password": "Operator123",
                "role": "operator",
                "action_pin": "88888888",
            },
        )
        self.assertEqual(create_response.status_code, 200)
        self.assertEqual(create_response.json(), {"status": "created"})

        duplicate_response = self.client.post(
            "/api/v1/admin/users",
            data={
                "username": "operator_user",
                "password": "Operator123",
                "role": "operator",
                "action_pin": "88888888",
            },
        )
        self.assertEqual(duplicate_response.status_code, 409)
        self.assertEqual(duplicate_response.json(), {"detail": "Username already exists"})

    def test_account_secret_update_uses_new_password_field(self) -> None:
        login_response = self.login("admin", "AdminPass123")
        self.assertEqual(login_response.status_code, 200)

        update_response = self.client.put(
            "/api/v1/account/secrets",
            json={
                "current_secret": "AdminPass123",
                "new_password": "NewAdminPass456",
            },
        )
        self.assertEqual(update_response.status_code, 200)
        self.assertEqual(
            update_response.json(),
            {"status": "updated", "password_changed": True, "action_pin_changed": False},
        )

        logout_response = self.client.post("/api/v1/auth/logout")
        self.assertEqual(logout_response.status_code, 200)

        old_password_response = self.login("admin", "AdminPass123")
        self.assertEqual(old_password_response.status_code, 401)

        new_password_response = self.login("admin", "NewAdminPass456")
        self.assertEqual(new_password_response.status_code, 200)
        self.assertEqual(new_password_response.json()["role"], "admin")


if __name__ == "__main__":
    unittest.main()