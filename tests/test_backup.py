import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from axpert_platform.backend.auth import hash_secret
from axpert_platform.backend.backup import (
    BackupManager,
    BackupValidationError,
    validate_backup_archive,
)
from axpert_platform.backend.db import Database


class BackupManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.data_dir = self.root / "data"
        self.data_dir.mkdir(parents=True)
        self.db = Database(self.data_dir / "axpert.db")
        self.db.initialize()
        self.db.ensure_default_admin("admin", hash_secret("AdminPass123"), hash_secret("88888888"))
        self.db.set_setting("mqtt_config", {"host": "mosquitto", "password": "mqtt-secret"})
        self.db.store_sample(
            collected_at="2026-08-13T10:00:00+00:00",
            metrics={"pv_total_power": 1234},
            alerts={},
            stale=False,
        )
        (self.data_dir / "tls").mkdir(parents=True)
        (self.data_dir / "tls" / "server.crt").write_text("certificate")
        (self.data_dir / "tls" / "server.key").write_text("private-key")
        (self.data_dir / "mosquitto-config").mkdir(parents=True)
        (self.data_dir / "mosquitto-config" / "passwd").write_text("axpert:password-hash")
        (self.data_dir / "license.json").write_text('{"license":"test"}')
        self.manager = BackupManager(
            data_dir=self.data_dir,
            db=self.db,
            environment={
                "AXPERT_SCAN_INTERVAL": "2",
                "GRAFANA_ADMIN_PASSWORD": "grafana-secret",
                "UNRELATED_SECRET": "must-not-be-exported",
            },
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_create_backup_contains_consistent_database_config_and_manifest(self) -> None:
        backup = self.manager.create_backup(actor="admin", retention_count=10)

        self.assertTrue(backup["valid"])
        self.assertEqual(backup["database_table_counts"]["samples"], 1)
        self.assertEqual(backup["database_table_counts"]["users"], 1)
        self.assertEqual(len(backup["sha256"]), 64)
        archive_path = self.manager.get_backup_path(backup["id"])

        with zipfile.ZipFile(archive_path) as archive:
            names = set(archive.namelist())
            self.assertIn("manifest.json", names)
            self.assertIn("database/axpert.db", names)
            self.assertIn("configuration/settings.json", names)
            self.assertIn("configuration/runtime-environment.json", names)
            self.assertIn("tls/server.key", names)
            self.assertIn("mqtt/mosquitto-config/passwd", names)
            self.assertNotIn("license/license.json", names)
            self.assertFalse(any(name.startswith("backups/") for name in names))

            manifest = json.loads(archive.read("manifest.json"))
            self.assertTrue(manifest["contains_secrets"])
            self.assertEqual(manifest["database"]["table_counts"]["samples"], 1)
            runtime = json.loads(archive.read("configuration/runtime-environment.json"))
            self.assertEqual(runtime["AXPERT_SCAN_INTERVAL"], "2")
            self.assertEqual(runtime["GRAFANA_ADMIN_PASSWORD"], "grafana-secret")
            self.assertNotIn("UNRELATED_SECRET", runtime)

            extracted_db = self.root / "restored.db"
            extracted_db.write_bytes(archive.read("database/axpert.db"))
        with sqlite3.connect(extracted_db) as connection:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM samples").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0], 1)

    def test_optional_components_can_be_excluded(self) -> None:
        backup = self.manager.create_backup(
            actor="admin",
            include_tls=False,
            include_mqtt=False,
            include_runtime_environment=False,
        )
        with zipfile.ZipFile(self.manager.get_backup_path(backup["id"])) as archive:
            names = set(archive.namelist())
        self.assertFalse(any(name.startswith("tls/") for name in names))
        self.assertFalse(any(name.startswith("mqtt/") for name in names))
        self.assertFalse(any(name.startswith("license/") for name in names))
        self.assertNotIn("configuration/runtime-environment.json", names)

    def test_retention_delete_and_path_validation(self) -> None:
        first = self.manager.create_backup(actor="admin", retention_count=2)
        self.manager.create_backup(actor="admin", retention_count=2)
        latest = self.manager.create_backup(actor="admin", retention_count=2)

        listed = self.manager.list_backups()
        self.assertEqual(len(listed), 2)
        self.assertFalse((self.manager.backup_dir / first["id"]).exists())
        deleted = self.manager.delete_backup(latest["id"])
        self.assertEqual(deleted["status"], "deleted")
        with self.assertRaises(ValueError):
            self.manager.get_backup_path("../../axpert.db")

    def test_validation_rejects_tampered_inventory_hash(self) -> None:
        backup = self.manager.create_backup(actor="admin")
        original = self.manager.get_backup_path(backup["id"])
        tampered = self.root / "tampered.zip"
        with zipfile.ZipFile(original) as source, zipfile.ZipFile(tampered, "w") as target:
            for info in source.infolist():
                content = source.read(info.filename)
                if info.filename == "configuration/settings.json":
                    content += b"\n"
                target.writestr(info, content)

        with self.assertRaisesRegex(BackupValidationError, "Size mismatch|SHA-256"):
            validate_backup_archive(tampered)

    def test_validation_extracts_only_verified_archive(self) -> None:
        backup = self.manager.create_backup(actor="admin")
        extracted = self.root / "verified-extract"

        validation = validate_backup_archive(
            self.manager.get_backup_path(backup["id"]),
            extract_to=extracted,
        )

        self.assertEqual(validation["table_counts"]["samples"], 1)
        self.assertTrue((extracted / "database" / "axpert.db").is_file())
        self.assertEqual((extracted / "tls" / "server.key").read_text(), "private-key")


if __name__ == "__main__":
    unittest.main()
