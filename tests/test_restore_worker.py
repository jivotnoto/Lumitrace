import hashlib
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from axpert_platform.backend.auth import hash_secret
from axpert_platform.backend.backup import BackupManager
from axpert_platform.backend.db import Database
from axpert_platform.backend.restore import read_job_status, write_job_status
from axpert_platform.backend import restore_worker


class RestoreWorkerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.project = Path(self.temp_dir.name) / "project"
        self.data_dir = self.project / "data"
        self.data_dir.mkdir(parents=True)
        (self.project / ".env").write_text("KEEP_ENV=current\n", encoding="utf-8")

        current_db = Database(self.data_dir / "axpert.db")
        current_db.initialize()
        current_db.ensure_default_admin(
            "current-admin",
            hash_secret("CurrentPassword123"),
            hash_secret("111111"),
        )
        current_db.set_setting("restore_marker", "current")

        source_data = Path(self.temp_dir.name) / "source-data"
        source_data.mkdir()
        backup_db = Database(source_data / "axpert.db")
        backup_db.initialize()
        backup_db.ensure_default_admin(
            "backup-admin",
            hash_secret("BackupPassword123"),
            hash_secret("222222"),
        )
        backup_admin = backup_db.get_user_by_username("backup-admin")
        self.assertIsNotNone(backup_admin)
        backup_db.create_session(backup_admin["id"])
        backup_db.set_setting("restore_marker", "backup")
        backup_db.store_sample(
            collected_at="2026-08-13T10:00:00+00:00",
            metrics={"pv_total_power": 789},
            alerts={},
            stale=False,
        )
        manager = BackupManager(data_dir=source_data, db=backup_db, environment={})
        backup = manager.create_backup(
            actor="backup-admin",
            include_tls=False,
            include_mqtt=False,
            include_runtime_environment=False,
        )
        target_backups = self.data_dir / "backups"
        target_backups.mkdir()
        self.backup_id = backup["id"]
        shutil.copy2(manager.get_backup_path(self.backup_id), target_backups / self.backup_id)

        jobs_dir = self.project / "restore-jobs"
        jobs_dir.mkdir()
        self.job_path = jobs_dir / "0123456789abcdef01234567.json"
        write_job_status(
            self.job_path,
            {
                "job_id": "0123456789abcdef01234567",
                "status": "queued",
                "phase": "queued",
                "backup_id": self.backup_id,
                "actor": "admin",
                "status_token_sha256": hashlib.sha256(b"status-token").hexdigest(),
            },
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    @staticmethod
    def setting(db_path: Path, key: str) -> str | None:
        with sqlite3.connect(db_path) as connection:
            row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def run_worker(self, *, health_result=True) -> int:
        with (
            patch.object(restore_worker, "existing_containers", return_value=set()),
            patch.object(restore_worker, "stop_stack"),
            patch.object(restore_worker, "start_stack"),
            patch.object(restore_worker, "health_check", side_effect=health_result if isinstance(health_result, list) else None, return_value=health_result if isinstance(health_result, bool) else None),
            patch.object(restore_worker.time, "sleep"),
        ):
            return restore_worker.run(
                self.project,
                Path("data/backups") / self.backup_id,
                Path("restore-jobs") / self.job_path.name,
            )

    def test_worker_restores_verified_database_and_invalidates_sessions(self) -> None:
        result = self.run_worker(health_result=True)

        self.assertEqual(result, 0)
        self.assertEqual(self.setting(self.data_dir / "axpert.db", "restore_marker"), "backup")
        with sqlite3.connect(self.data_dir / "axpert.db") as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM samples").fetchone()[0], 1)
            audit = connection.execute(
                "SELECT actor, action, status, details_json FROM audit_log ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(audit[:3], ("admin", "restore_platform_backup", "success"))
        self.assertEqual(json.loads(audit[3])["backup_id"], self.backup_id)
        self.assertEqual((self.project / ".env").read_text(), "KEEP_ENV=current\n")
        self.assertEqual(read_job_status(self.job_path)["status"], "completed")
        self.assertEqual(len(list((self.project / "restore-emergency").glob("*.tar.gz"))), 1)

    def test_worker_rolls_back_when_restored_service_is_unhealthy(self) -> None:
        result = self.run_worker(health_result=[False, True])

        self.assertEqual(result, 1)
        self.assertEqual(self.setting(self.data_dir / "axpert.db", "restore_marker"), "current")
        self.assertEqual((self.project / ".env").read_text(), "KEEP_ENV=current\n")
        status = read_job_status(self.job_path)
        self.assertEqual(status["status"], "rolled_back")
        failed_dir = self.project / status["failed_data_directory"]
        self.assertEqual(self.setting(failed_dir / "axpert.db", "restore_marker"), "backup")

    def test_worker_validation_failure_does_not_stop_or_change_current_data(self) -> None:
        (self.data_dir / "backups" / self.backup_id).write_bytes(b"invalid-zip")
        with (
            patch.object(restore_worker, "existing_containers") as existing,
            patch.object(restore_worker, "stop_stack") as stop,
            patch.object(restore_worker.time, "sleep"),
        ):
            result = restore_worker.run(
                self.project,
                Path("data/backups") / self.backup_id,
                Path("restore-jobs") / self.job_path.name,
            )

        self.assertEqual(result, 1)
        existing.assert_not_called()
        stop.assert_not_called()
        self.assertEqual(self.setting(self.data_dir / "axpert.db", "restore_marker"), "current")
        status = read_job_status(self.job_path)
        self.assertEqual(status["status"], "failed")
        self.assertIn("before data replacement", status["message"])

    def test_managed_mqtt_credentials_are_regenerated_from_restored_database(self) -> None:
        database = Database(self.data_dir / "axpert.db")
        database.set_setting(
            "mqtt_config",
            {
                "host": "mosquitto",
                "username": "restored-user",
                "password": "restored-secret",
            },
        )

        def create_password_file(command, **kwargs):
            passwd_path = Path(command[-3])
            passwd_path.write_text("restored-user:password-hash\n", encoding="utf-8")
            return type("Result", (), {"stdout": ""})()

        with patch.object(restore_worker.subprocess, "run", side_effect=create_password_file) as run:
            restore_worker.synchronize_managed_mqtt_credentials(self.data_dir)

        command = run.call_args.args[0]
        self.assertEqual(command[:3], ["mosquitto_passwd", "-b", "-c"])
        self.assertEqual(command[-2:], ["restored-user", "restored-secret"])
        self.assertIn("listener_allow_anonymous false", (self.data_dir / "mosquitto-config" / "mosquitto.conf").read_text())
        self.assertEqual((self.data_dir / "mosquitto-config" / "passwd").stat().st_mode & 0o777, 0o644)


if __name__ == "__main__":
    unittest.main()
