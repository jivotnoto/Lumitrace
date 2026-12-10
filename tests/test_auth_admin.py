import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from axpert_platform.backend import main as backend_main
from axpert_platform.backend.automation import NightTariffAutomationService
from axpert_platform.backend.auth import hash_secret
from axpert_platform.backend.backup import BackupManager
from axpert_platform.backend.db import Database
from axpert_platform.backend.restore import RestoreCoordinator


class AuthAdminApiTests(unittest.TestCase):
    def test_statistics_api_can_skip_battery_detail_without_changing_default_contract(self):
        backend_main.poller.get_statistics_view = Mock(return_value={"buckets": []})
        path = "/api/v1/inverter/statistics/view"
        response = self.client.get(path, params={"points": 1, "include_battery_history": "false"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(backend_main.poller.get_statistics_view.call_args.kwargs["include_battery_history"])
        self.assertEqual(self.client.get(path).status_code, 200)
        self.assertTrue(backend_main.poller.get_statistics_view.call_args.kwargs["include_battery_history"])
        self.assertEqual(self.client.get(path, params={"include_battery_history": "invalid"}).status_code, 422)
        backend_main.poller.execute_command.assert_not_awaited()

    def test_battery_history_has_a_separate_page(self):
        response = self.client.get("/battery-history")
        self.assertEqual(response.status_code, 200)
        self.assertIn('id="battery-history-title"', response.text)
        energy = self.client.get("/statistics")
        self.assertNotIn('id="battery-history-title"', energy.text)
        self.assertIn('id="statistics-save-defaults"', energy.text)

    def test_battery_history_is_read_only_and_validates_day_and_threshold(self):
        backend_main.poller.get_battery_day = Mock(return_value={"day": "2026-10-10", "series": []})
        path = "/api/v1/inverter/statistics/battery/day"
        self.assertEqual(self.client.get(path, params={"day": "invalid"}).status_code, 400)
        self.assertEqual(self.client.get(path, params={"day": "2026-10-10", "threshold_w": -1}).status_code, 422)
        self.assertEqual(self.client.get(path, params={"day": "2026-10-10", "resolution_seconds": 7}).status_code, 400)
        response = self.client.get(path, params={"day": "2026-10-10", "threshold_w": 2500})
        self.assertEqual(response.status_code, 200)
        backend_main.poller.get_battery_day.assert_called_once_with("2026-10-10", 2500, 10)
        backend_main.poller.execute_command.assert_not_awaited()

    def test_apply_current_requires_admin_but_not_pin(self):
        url = "/api/v1/automation/night-tariff/apply-current"
        headers = {"X-Charging-Action": "apply-current"}
        self.assertIn(self.client.post(url, json={"current": 80}, headers=headers).status_code, (401, 403))
        for role in ("viewer", "operator"):
            backend_main.database.create_user(role, hash_secret("TestPass123"), role)
            self.login(role, "TestPass123")
            self.assertEqual(self.client.post(url, json={"current": 80}, headers=headers).status_code, 403)
        self.login("admin", "AdminPass123")
        self.assertEqual(self.client.post(url, json={"current": 80}).status_code, 400)
        self.assertEqual(self.client.post(url, json={"current": 80, "enabled": True}, headers=headers).status_code, 400)
        self.assertEqual(self.client.post(url, json={"current": 35}, headers=headers).status_code, 400)
        response = self.client.post(url, json={"current": 80}, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["current"], 80)
        self.assertEqual(backend_main.poller.execute_command.await_count, 1)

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
            "automation": backend_main.automation,
            "mqtt": backend_main.mqtt,
            "tls": backend_main.tls,
            "backup_manager": backend_main.backup_manager,
            "restore_coordinator": backend_main.restore_coordinator,
        }

        backend_main.database = Database(temp_root / "axpert.db")
        backend_main.database.initialize()
        backend_main.database.ensure_default_admin(
            "admin",
            hash_secret("AdminPass123"),
            hash_secret("88888888"),
        )
        backend_main.poller = SimpleNamespace(
            scan_interval=2,
            last_error=None,
            last_storage_error=None,
            _task=None,
            start=AsyncMock(),
            stop=AsyncMock(),
            execute_command=AsyncMock(return_value="ACK"),
            read_rated_information=AsyncMock(return_value={
                "battery_type": "3",
                "battery_cutoff_voltage": 43.2,
                "battery_bulk_voltage": 58.4,
                "battery_float_voltage": 58.4,
                "battery_redischarge_voltage": 53.0,
                "max_ac_charging_current": 20,
                "max_charging_current": 100,
                "max_battery_discharge_current": 130,
                "charger_source_priority": "3",
            }),
            latest_snapshot={
                "source": "usb",
                "metrics": {
                    "battery_voltage": 52.4,
                    "battery_capacity": 34,
                },
                "static_info": {
                    "rated_information": {
                        "battery_type": "2",
                        "max_ac_charging_current": 10,
                    },
                },
            },
        )
        weather = SimpleNamespace(
            evaluate=AsyncMock(return_value={
                "available": True,
                "provider": "wttr.in",
                "location": "Sofia, Bulgaria",
                "resolved_location": "Sofia, Bulgaria",
                "request_url": "https://wttr.in/Sofia%2C%20Bulgaria?format=j1",
                "target_date": "2026-09-22",
                "description": "Cloudy",
                "average_daylight_cloud_percent": 85.0,
                "max_daylight_precipitation_chance_percent": 20.0,
                "sunshine_hours": 5.0,
                "should_charge": True,
                "decision": "charge",
                "reasons": ["daylight cloud cover is high"],
                "source": "live",
            }),
            normalize_location=lambda value: str(value).strip(),
            request_url=lambda value: f"https://wttr.in/{str(value).replace(' ', '%20').replace(',', '%2C')}?format=j1",
            locations=lambda: [{"group": "Regional centre", "label": "Sofia", "value": "Sofia, Bulgaria"}],
        )
        backend_main.automation = NightTariffAutomationService(
            backend_main.database,
            backend_main.poller,
            weather=weather,
        )
        # API authorization tests must not also run wall-clock scheduled commands.
        backend_main.automation.start = AsyncMock()
        backend_main.automation.stop = AsyncMock()
        backend_main.bms_ble = SimpleNamespace(start=AsyncMock(), stop=AsyncMock())
        backend_main.mqtt = SimpleNamespace(
            public_config=Mock(return_value={"mqtt_connected": False}),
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
        backend_main.backup_manager = BackupManager(
            data_dir=temp_root,
            db=backend_main.database,
            environment={"AXPERT_SCAN_INTERVAL": "2"},
        )
        self.restore_launches = []
        backend_main.restore_coordinator = RestoreCoordinator(
            data_dir=temp_root,
            jobs_dir=temp_root / "restore-jobs",
            launcher=lambda backup_path, job_path, data_dir, job_id: self.restore_launches.append(
                (backup_path, job_path, data_dir, job_id)
            ) or "test-worker-id",
        )

        self.client_manager = TestClient(backend_main.app)
        self.client = self.client_manager.__enter__()

    def tearDown(self) -> None:
        self.client_manager.__exit__(None, None, None)
        backend_main.database = self.originals["database"]
        backend_main.poller = self.originals["poller"]
        backend_main.bms_ble = self.originals["bms_ble"]
        backend_main.automation = self.originals["automation"]
        backend_main.mqtt = self.originals["mqtt"]
        backend_main.tls = self.originals["tls"]
        backend_main.backup_manager = self.originals["backup_manager"]
        backend_main.restore_coordinator = self.originals["restore_coordinator"]
        self.temp_dir.cleanup()

    def login(self, username: str, password: str):
        return self.client.post("/api/v1/auth/login", data={"username": username, "password": password})

    def test_wear_controls_require_admin_and_explicit_confirmation_without_pin(self) -> None:
        path = "/api/v1/wear/charging/start"
        response = self.client.post(path, json={"confirm": "start"}, headers={"X-Wear-Confirmation": "confirmed"})
        self.assertIn(response.status_code, (401, 403))
        backend_main.database.create_user("viewer", hash_secret("Viewer123"), "viewer")
        self.login("viewer", "Viewer123")
        self.assertEqual(self.client.post(path, json={"confirm": "start"}, headers={"X-Wear-Confirmation": "confirmed"}).status_code, 403)
        self.login("admin", "AdminPass123")
        self.assertEqual(self.client.post(path, json={"confirm": "start"}).status_code, 400)
        headers = {"X-Wear-Confirmation": "confirmed"}
        self.assertEqual(self.client.post(path, json={"confirm": "stop"}, headers=headers).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/wear/charging/reset", json={"confirm": "reset"}, headers=headers).status_code, 400)
        for action in ("charge-now", "stop-charging"):
            denied = self.client.post(f"/api/v1/automation/night-tariff/{action}", json={"action_secret": "wrong"})
            self.assertEqual(denied.status_code, 401)
        backend_main.poller.execute_command.assert_not_awaited()
        result = self.client.post(path, json={"confirm": "start"}, headers={"X-Wear-Confirmation": "confirmed"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["status"], "success")
        self.assertEqual(backend_main.poller.execute_command.await_count, 3)
        self.assertTrue(all(call.args[0].actor == "admin" for call in backend_main.poller.execute_command.await_args_list))
        stopped = self.client.post("/api/v1/wear/charging/stop", json={"confirm": "stop"}, headers={"X-Wear-Confirmation": "confirmed"})
        self.assertEqual(stopped.status_code, 200)
        self.assertEqual(backend_main.poller.execute_command.await_count, 5)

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

    def test_community_status_and_retired_activation_routes(self):
        self.assertIn("ArnyminerZ", self.client.get("/about").text)
        for document in ("license", "credits", "notices"):
            self.assertEqual(self.client.get("/about/" + document).status_code, 200)
        self.assertEqual(self.client.get("/about/private.md").status_code, 404)
        with patch.object(backend_main.settings, "allow_guest_read", True):
            response = self.client.get("/api/v1/system/status")
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("license", response.json())
        for method, suffix in (("GET", "/status"), ("POST", "/install"), ("DELETE", "")):
            self.assertEqual(self.client.request(method, "/api/v1/license" + suffix).status_code, 404)

    def test_guest_read_guard_honors_config_flag(self) -> None:
        guest = backend_main.Principal(username="guest", role="guest", authenticated=False)
        original = backend_main.settings.allow_guest_read
        try:
            backend_main.settings.allow_guest_read = True
            backend_main._enforce_guest_read(guest)

            backend_main.settings.allow_guest_read = False
            with self.assertRaises(HTTPException):
                backend_main._enforce_guest_read(guest)
        finally:
            backend_main.settings.allow_guest_read = original

    def test_weather_locations_are_read_only_and_preview_requires_admin(self) -> None:
        locations = self.client.get("/api/v1/automation/night-tariff/weather-locations")
        self.assertEqual(locations.status_code, 200)
        self.assertEqual(locations.json()["locations"][0]["value"], "Sofia, Bulgaria")

        denied = self.client.post(
            "/api/v1/automation/night-tariff/weather-check",
            json={"weather_location": "Sofia, Bulgaria"},
        )
        self.assertEqual(denied.status_code, 403)

        self.assertEqual(self.login("admin", "AdminPass123").status_code, 200)
        preview = self.client.post(
            "/api/v1/automation/night-tariff/weather-check",
            json={
                "weather_location": "Sofia, Bulgaria",
                "weather_cloud_threshold_percent": 70,
                "weather_precipitation_threshold_percent": 60,
                "weather_sunshine_threshold_hours": 3,
                "weather_failure_policy": "skip",
            },
        )
        self.assertEqual(preview.status_code, 200)
        self.assertTrue(preview.json()["should_charge"])

    def test_model_056_admin_utility_current_uses_four_digit_payload(self) -> None:
        state = SimpleNamespace(
            poller=SimpleNamespace(latest_snapshot={"static_info": {"model_id": "056"}})
        )
        spec = backend_main.NUMERIC_WRITE_COMMANDS["set_max_utility_charging_current"]

        command = backend_main.format_numeric_write_command(state, spec, 20)

        self.assertEqual(command, "MUCHGC0020")

    def test_battery_settings_endpoint_reads_fresh_qpiri_instead_of_cached_values(self) -> None:
        response = self.client.get("/api/v1/battery/settings/current")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["configured_fresh"])
        self.assertEqual(payload["configured_source"], "inverter_qpiri")
        self.assertEqual(payload["configured"]["battery_type"], "3")
        self.assertEqual(payload["configured"]["max_ac_charging_current"], 20)
        self.assertEqual(payload["configured"]["battery_redischarge_voltage"], 53.0)
        self.assertEqual(payload["configured"]["max_battery_discharge_current"], 130)
        self.assertEqual(payload["live"]["battery_voltage"], 52.4)
        backend_main.poller.read_rated_information.assert_awaited_once()

    def test_battery_settings_endpoint_marks_cached_fallback_when_qpiri_fails(self) -> None:
        backend_main.poller.read_rated_information.side_effect = RuntimeError("USB read failed")

        response = self.client.get("/api/v1/battery/settings/current")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload["configured_fresh"])
        self.assertEqual(payload["configured_source"], "cached_snapshot")
        self.assertEqual(payload["configured"]["battery_type"], "2")
        self.assertEqual(payload["configured"]["max_ac_charging_current"], 10)
        self.assertIn("USB read failed", payload["configured_error"])

    def test_platform_backup_requires_admin_action_secret_for_create_and_download(self) -> None:
        guest_response = self.client.get("/api/v1/admin/backups")
        self.assertEqual(guest_response.status_code, 403)

        self.assertEqual(self.login("admin", "AdminPass123").status_code, 200)
        wrong_secret = self.client.post(
            "/api/v1/admin/backups",
            json={"action_secret": "wrong-secret", "retention_count": 10},
        )
        self.assertEqual(wrong_secret.status_code, 401)

        create_response = self.client.post(
            "/api/v1/admin/backups",
            json={
                "action_secret": "88888888",
                "retention_count": 10,
                "include_tls": False,
                "include_mqtt": False,
                "include_runtime_environment": False,
            },
        )
        self.assertEqual(create_response.status_code, 200)
        backup_id = create_response.json()["backup"]["id"]

        denied_download = self.client.post(
            f"/api/v1/admin/backups/{backup_id}/download",
            json={"action_secret": "wrong-secret"},
        )
        self.assertEqual(denied_download.status_code, 401)
        download = self.client.post(
            f"/api/v1/admin/backups/{backup_id}/download",
            json={"action_secret": "88888888"},
        )
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.headers["content-type"], "application/zip")
        self.assertEqual(download.headers["cache-control"], "no-store, private")
        self.assertTrue(download.content.startswith(b"PK"))

        delete_response = self.client.request(
            "DELETE",
            f"/api/v1/admin/backups/{backup_id}",
            json={"action_secret": "88888888"},
        )
        self.assertEqual(delete_response.status_code, 200)
        self.assertEqual(delete_response.json()["status"], "deleted")

    def test_backup_upload_validates_archive_before_adding_it(self) -> None:
        self.assertEqual(self.login("admin", "AdminPass123").status_code, 200)
        created = backend_main.backup_manager.create_backup(
            actor="admin",
            include_tls=False,
            include_mqtt=False,
            include_runtime_environment=False,
        )
        valid_content = backend_main.backup_manager.get_backup_path(created["id"]).read_bytes()

        denied = self.client.post(
            "/api/v1/admin/backups/upload",
            data={"action_secret": "wrong-secret"},
            files={"backup_file": ("backup.zip", valid_content, "application/zip")},
        )
        self.assertEqual(denied.status_code, 401)

        invalid = self.client.post(
            "/api/v1/admin/backups/upload",
            data={"action_secret": "88888888"},
            files={"backup_file": ("broken.zip", b"not-a-zip", "application/zip")},
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("validation failed", invalid.json()["detail"].lower())

        uploaded = self.client.post(
            "/api/v1/admin/backups/upload",
            data={"action_secret": "88888888"},
            files={"backup_file": ("offsite-copy.zip", valid_content, "application/zip")},
        )
        self.assertEqual(uploaded.status_code, 200)
        payload = uploaded.json()
        self.assertEqual(payload["status"], "uploaded")
        self.assertNotEqual(payload["backup"]["id"], created["id"])
        self.assertTrue(backend_main.backup_manager.get_backup_path(payload["backup"]["id"]).is_file())

    def test_web_restore_requires_exact_confirmation_and_status_token(self) -> None:
        self.assertEqual(self.login("admin", "AdminPass123").status_code, 200)
        created = backend_main.backup_manager.create_backup(
            actor="admin",
            include_tls=False,
            include_mqtt=False,
            include_runtime_environment=False,
        )
        backup_id = created["id"]

        wrong_confirmation = self.client.post(
            f"/api/v1/admin/backups/{backup_id}/restore",
            json={"action_secret": "88888888", "confirmation": "RESTORE"},
        )
        self.assertEqual(wrong_confirmation.status_code, 400)

        denied = self.client.post(
            f"/api/v1/admin/backups/{backup_id}/restore",
            json={
                "action_secret": "wrong-secret",
                "confirmation": f"RESTORE {backup_id}",
            },
        )
        self.assertEqual(denied.status_code, 401)

        launched = self.client.post(
            f"/api/v1/admin/backups/{backup_id}/restore",
            json={
                "action_secret": "88888888",
                "confirmation": f"RESTORE {backup_id}",
            },
        )
        self.assertEqual(launched.status_code, 202)
        self.assertEqual(launched.headers["cache-control"], "no-store, private")
        payload = launched.json()
        self.assertEqual(payload["status"], "queued")
        self.assertEqual(len(self.restore_launches), 1)
        job_id = payload["job"]["job_id"]
        token = payload["status_token"]

        denied_status = self.client.get(
            f"/api/v1/restore-jobs/{job_id}",
            headers={"X-Restore-Status-Token": "wrong-token"},
        )
        self.assertEqual(denied_status.status_code, 403)
        status = self.client.get(
            f"/api/v1/restore-jobs/{job_id}",
            headers={"X-Restore-Status-Token": token},
        )
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["status"], "queued")
        self.assertEqual(status.headers["cache-control"], "no-store, private")


if __name__ == "__main__":
    unittest.main()
