import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from axpert_platform.backend.auth import hash_secret
from axpert_platform.backend.backup import BackupManager
from axpert_platform.backend.db import Database


@unittest.skipUnless(shutil.which("bash"), "restore script tests require bash")
class RestoreScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.source_data = self.root / "source-data"
        self.source_data.mkdir()
        self.source_db = Database(self.source_data / "axpert.db")
        self.source_db.initialize()
        self.source_db.ensure_default_admin(
            "backup-admin",
            hash_secret("BackupPass123"),
            hash_secret("222222"),
        )
        source_admin = self.source_db.get_user_by_username("backup-admin")
        self.assertIsNotNone(source_admin)
        self.source_db.create_session(source_admin["id"], lifetime_hours=24)
        self.source_db.set_setting("restore_test_marker", "backup-state")
        self.source_db.store_sample(
            collected_at="2026-08-13T10:00:00+00:00",
            metrics={"pv_total_power": 4321},
            alerts={},
            stale=False,
        )
        (self.source_data / "tls").mkdir()
        (self.source_data / "tls" / "server.crt").write_text(
            "backup-certificate", encoding="utf-8"
        )
        (self.source_data / "tls" / "server.key").write_text(
            "backup-private-key", encoding="utf-8"
        )
        (self.source_data / "license.json").write_text(
            '{"license":"backup-license"}', encoding="utf-8"
        )
        manager = BackupManager(data_dir=self.source_data, db=self.source_db, environment={})
        backup = manager.create_backup(actor="backup-admin", include_mqtt=False)
        self.backup_path = manager.get_backup_path(backup["id"])

        self.target = self.root / "target"
        scripts_dir = self.target / "scripts"
        scripts_dir.mkdir(parents=True)
        source_script = Path(__file__).resolve().parents[1] / "scripts" / "restore-platform-backup.sh"
        self.restore_script = scripts_dir / "restore-platform-backup.sh"
        shutil.copy2(source_script, self.restore_script)
        self.restore_script.chmod(0o755)
        self.start_log = self.target / "start-actions.log"
        start_script = scripts_dir / "start-platform.sh"
        start_script.write_text(
            """#!/usr/bin/env bash
set -eu
root="$(cd "$(dirname "$0")/.." && pwd)"
echo "$1" >> "${root}/start-actions.log"
if [[ "$1" == "--start" && "${LUMITRACE_TEST_FAIL_FIRST_START:-false}" == "true" && ! -f "${root}/failed-once" ]]; then
  touch "${root}/failed-once"
  exit 1
fi
""",
            encoding="utf-8",
        )
        start_script.chmod(0o755)

        self.target_data = self.target / "data"
        self.target_data.mkdir()
        target_db = Database(self.target_data / "axpert.db")
        target_db.initialize()
        target_db.ensure_default_admin(
            "current-admin",
            hash_secret("CurrentPass123"),
            hash_secret("111111"),
        )
        target_db.set_setting("restore_test_marker", "current-state")
        (self.target / ".env").write_text(
            "AXPERT_BOOTSTRAP_ADMIN_PASSWORD=keep-current-env\n", encoding="utf-8"
        )
        (self.target_data / "tls").mkdir()
        (self.target_data / "tls" / "server.crt").write_text(
            "current-certificate", encoding="utf-8"
        )
        self.emergency_dir = self.root / "emergency"

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _run(
        self,
        *arguments: str,
        fail_first_start: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment.update(
            {
                "LUMITRACE_RESTORE_BACKUP_DIR": str(self.emergency_dir),
                "LUMITRACE_SKIP_HEALTH_CHECK": "true",
                "LUMITRACE_TEST_FAIL_FIRST_START": str(fail_first_start).lower(),
            }
        )
        return subprocess.run(
            ["bash", str(self.restore_script), *arguments],
            cwd=self.target,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def _setting(db_path: Path, key: str) -> str | None:
        with sqlite3.connect(db_path) as connection:
            row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def test_legacy_license_is_validated_but_not_installed(self):
        with zipfile.ZipFile(self.backup_path) as source:
            files = {name: source.read(name) for name in source.namelist()}
        manifest = json.loads(files["manifest.json"])
        name = "license/license.json"
        payload = b'{"license":"legacy"}'
        manifest["files"].append({"path": name, "size_bytes": len(payload),
                                  "sha256": hashlib.sha256(payload).hexdigest()})
        manifest["components"].append("license")
        files["manifest.json"] = json.dumps(manifest).encode()
        files[name] = payload
        with zipfile.ZipFile(self.backup_path, "w") as archive:
            for path, content in files.items():
                archive.writestr(path, content)
        existing = self.target / "data" / "license.json"
        existing.write_text("untouched")
        result = self._run("--restore", str(self.backup_path), "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(existing.read_text(), "untouched")

    def test_check_is_read_only_and_restore_preserves_current_state_for_rollback(self) -> None:
        check = self._run("--check", str(self.backup_path))
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn("No production files were changed", check.stdout)
        self.assertEqual(
            self._setting(self.target_data / "axpert.db", "restore_test_marker"),
            "current-state",
        )
        self.assertFalse(self.start_log.exists())

        restore = self._run("--restore", str(self.backup_path), "--yes")
        self.assertEqual(restore.returncode, 0, restore.stderr)
        self.assertIn("Restore completed successfully", restore.stdout)
        self.assertEqual(
            self._setting(self.target_data / "axpert.db", "restore_test_marker"),
            "backup-state",
        )
        with sqlite3.connect(self.target_data / "axpert.db") as connection:
            users = [row[0] for row in connection.execute("SELECT username FROM users")]
            sample_count = connection.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
            session_count = connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        self.assertEqual(users, ["backup-admin"])
        self.assertEqual(sample_count, 1)
        self.assertEqual(session_count, 0)
        self.assertEqual(
            (self.target / ".env").read_text(encoding="utf-8"),
            "AXPERT_BOOTSTRAP_ADMIN_PASSWORD=keep-current-env\n",
        )
        self.assertEqual(
            (self.target_data / "tls" / "server.crt").read_text(encoding="utf-8"),
            "backup-certificate",
        )
        self.assertEqual(self.start_log.read_text(encoding="utf-8").splitlines(), ["--stop", "--start"])

        emergency_archives = list(self.emergency_dir.glob("volmon-pre-restore-*.tar.gz"))
        self.assertEqual(len(emergency_archives), 1)
        extracted = self.root / "emergency-extracted"
        extracted.mkdir()
        with tarfile.open(emergency_archives[0], "r:gz") as archive:
            for member_name in (".env", "data/axpert.db"):
                member = archive.getmember(member_name)
                source = archive.extractfile(member)
                self.assertIsNotNone(source)
                destination = extracted / member_name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(source.read())
        self.assertEqual(
            self._setting(extracted / "data" / "axpert.db", "restore_test_marker"),
            "current-state",
        )
        self.assertEqual(
            (extracted / ".env").read_text(encoding="utf-8"),
            "AXPERT_BOOTSTRAP_ADMIN_PASSWORD=keep-current-env\n",
        )

    def test_check_rejects_archive_path_traversal(self) -> None:
        unsafe = self.root / "unsafe.zip"
        with zipfile.ZipFile(unsafe, "w") as archive:
            archive.writestr("../outside.txt", "must-not-extract")
            archive.writestr("manifest.json", "{}")

        result = self._run("--check", str(unsafe))

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unsafe archive path", result.stderr)
        self.assertFalse((self.root / "outside.txt").exists())

    def test_check_rejects_symlink_backup(self) -> None:
        linked_backup = self.root / "linked-backup.zip"
        try:
            linked_backup.symlink_to(self.backup_path)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")

        result = self._run("--check", str(linked_backup))

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a symlink", result.stderr)

    def test_failed_start_rolls_back_current_database_and_environment(self) -> None:
        result = self._run(
            "--restore",
            str(self.backup_path),
            "--yes",
            fail_first_start=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("rolling back automatically", result.stdout)
        self.assertIn("Previous state restored", result.stdout)
        self.assertEqual(
            self._setting(self.target_data / "axpert.db", "restore_test_marker"),
            "current-state",
        )
        self.assertEqual(
            (self.target / ".env").read_text(encoding="utf-8"),
            "AXPERT_BOOTSTRAP_ADMIN_PASSWORD=keep-current-env\n",
        )
        failed_data = list(self.target.glob("data.failed-restore-*"))
        self.assertEqual(len(failed_data), 1)
        self.assertEqual(
            self._setting(failed_data[0] / "axpert.db", "restore_test_marker"),
            "backup-state",
        )
        self.assertEqual(
            self.start_log.read_text(encoding="utf-8").splitlines(),
            ["--stop", "--start", "--stop", "--start"],
        )


if __name__ == "__main__":
    unittest.main()
