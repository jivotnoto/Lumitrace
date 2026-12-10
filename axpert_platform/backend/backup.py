from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import stat
import tempfile
import threading
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

from .db import Database


BACKUP_FORMAT_VERSION = 1
BACKUP_NAME_RE = re.compile(r"^lumitrace-backup-\d{8}T\d{6}Z-[a-f0-9]{8}\.zip$")
RUNTIME_ENV_PREFIXES = ("AXPERT_", "GRAFANA_", "USB_")
REQUIRED_BACKUP_TABLES = (
    "users",
    "sessions",
    "settings",
    "samples",
    "daily_aggregates",
    "audit_log",
    "alert_events",
)
MAX_BACKUP_FILES = 10_000
MAX_BACKUP_UNCOMPRESSED_BYTES = 8 * 1024 * 1024 * 1024
BACKUP_VALIDATION_DISK_RESERVE_BYTES = 256 * 1024 * 1024


class BackupValidationError(ValueError):
    pass


def validate_backup_archive(
    archive_path: Path,
    *,
    extract_to: Path | None = None,
) -> dict[str, Any]:
    """Validate a Lumitrace ZIP and optionally extract its verified inventory."""
    archive_path = archive_path.absolute()
    if not archive_path.exists() or not archive_path.is_file() or archive_path.is_symlink():
        raise BackupValidationError("Backup must be an existing regular file, not a symlink")
    if extract_to is not None:
        extract_to.mkdir(parents=True, exist_ok=True)

    try:
        with zipfile.ZipFile(archive_path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_BACKUP_FILES:
                raise BackupValidationError("Backup contains too many files")
            names = [info.filename for info in infos]
            if len(names) != len(set(names)):
                raise BackupValidationError("Backup contains duplicate paths")

            info_by_name: dict[str, zipfile.ZipInfo] = {}
            for info in infos:
                name = info.filename
                relative = PurePosixPath(name)
                mode = (info.external_attr >> 16) & 0o170000
                if not name or "\\" in name or relative.is_absolute() or ".." in relative.parts:
                    raise BackupValidationError(f"Unsafe backup path: {name!r}")
                if mode == stat.S_IFLNK:
                    raise BackupValidationError(f"Backup symlinks are not allowed: {name}")
                if not info.is_dir():
                    info_by_name[name] = info

            manifest_info = info_by_name.get("manifest.json")
            if manifest_info is None or manifest_info.file_size > 1024 * 1024:
                raise BackupValidationError("Invalid or missing manifest.json")
            try:
                manifest = json.loads(archive.read(manifest_info))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise BackupValidationError(f"Invalid manifest.json: {exc}") from exc
            if not isinstance(manifest, dict):
                raise BackupValidationError("Backup manifest must be a JSON object")
            if manifest.get("format") != "lumitrace-backup" or manifest.get("format_version") != 1:
                raise BackupValidationError("Unsupported Lumitrace backup format")

            inventory = manifest.get("files")
            if not isinstance(inventory, list) or not inventory:
                raise BackupValidationError("Backup manifest has no file inventory")
            if not all(isinstance(item, dict) for item in inventory):
                raise BackupValidationError("Backup manifest file inventory is malformed")
            inventory_paths = [str(item.get("path") or "") for item in inventory]
            if len(inventory_paths) != len(set(inventory_paths)):
                raise BackupValidationError("Backup manifest contains duplicate file entries")
            expected_archive_paths = set(inventory_paths) | {"manifest.json"}
            if set(info_by_name) != expected_archive_paths:
                unexpected = sorted(set(info_by_name) - expected_archive_paths)
                missing = sorted(expected_archive_paths - set(info_by_name))
                raise BackupValidationError(
                    f"Backup inventory mismatch; unexpected={unexpected}, missing={missing}"
                )

            try:
                declared_total_size = sum(int(item["size_bytes"]) for item in inventory)
            except (KeyError, TypeError, ValueError) as exc:
                raise BackupValidationError("Backup manifest contains invalid file sizes") from exc
            if declared_total_size < 0 or declared_total_size > MAX_BACKUP_UNCOMPRESSED_BYTES:
                raise BackupValidationError("Backup uncompressed size exceeds the safety limit")
            if extract_to is not None:
                free_bytes = shutil.disk_usage(extract_to).free
                if declared_total_size + BACKUP_VALIDATION_DISK_RESERVE_BYTES > free_bytes:
                    raise BackupValidationError("Insufficient free disk space to stage this backup")

            total_size = 0
            for item in inventory:
                relative = PurePosixPath(str(item.get("path") or ""))
                if (
                    not relative.parts
                    or relative.is_absolute()
                    or ".." in relative.parts
                    or "\\" in relative.as_posix()
                ):
                    raise BackupValidationError(f"Unsafe manifest path: {relative}")
                try:
                    expected_size = int(item["size_bytes"])
                    expected_hash = str(item["sha256"]).lower()
                except (KeyError, TypeError, ValueError) as exc:
                    raise BackupValidationError(
                        f"Invalid manifest metadata for {relative}"
                    ) from exc
                if (
                    expected_size < 0
                    or len(expected_hash) != 64
                    or any(character not in "0123456789abcdef" for character in expected_hash)
                ):
                    raise BackupValidationError(f"Invalid manifest metadata for {relative}")
                archive_info = info_by_name.get(relative.as_posix())
                if archive_info is None or archive_info.file_size != expected_size:
                    raise BackupValidationError(f"Size mismatch for {relative}")
                total_size += expected_size
                if total_size > MAX_BACKUP_UNCOMPRESSED_BYTES:
                    raise BackupValidationError("Backup uncompressed size exceeds the safety limit")

                destination: Path | None = None
                if extract_to is not None:
                    destination = extract_to.joinpath(*relative.parts)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                size = 0
                with archive.open(archive_info) as source:
                    target = destination.open("wb") if destination is not None else None
                    try:
                        while chunk := source.read(1024 * 1024):
                            digest.update(chunk)
                            size += len(chunk)
                            if target is not None:
                                target.write(chunk)
                    finally:
                        if target is not None:
                            target.close()
                if size != expected_size or digest.hexdigest() != expected_hash:
                    raise BackupValidationError(f"SHA-256 verification failed for {relative}")
    except zipfile.BadZipFile as exc:
        raise BackupValidationError("Uploaded file is not a valid ZIP archive") from exc

    database_name = str((manifest.get("database") or {}).get("filename") or "")
    if database_name != "database/axpert.db":
        raise BackupValidationError(f"Unexpected database path: {database_name!r}")

    temporary_database: tempfile.TemporaryDirectory[str] | None = None
    if extract_to is None:
        temporary_database = tempfile.TemporaryDirectory(prefix="lumitrace-backup-check-")
        db_path = Path(temporary_database.name) / "axpert.db"
        database_item = next(
            (item for item in manifest["files"] if str(item.get("path")) == database_name),
            None,
        )
        if database_item is None:
            temporary_database.cleanup()
            raise BackupValidationError("Backup database is missing from the manifest inventory")
        database_size = int(database_item["size_bytes"])
        if database_size + BACKUP_VALIDATION_DISK_RESERVE_BYTES > shutil.disk_usage(db_path.parent).free:
            temporary_database.cleanup()
            raise BackupValidationError("Insufficient free disk space to validate the backup database")
        with zipfile.ZipFile(archive_path) as archive, archive.open(database_name) as source:
            with db_path.open("wb") as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)
    else:
        db_path = extract_to / "database" / "axpert.db"

    try:
        with closing(sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise BackupValidationError(f"SQLite integrity check failed: {integrity}")
            actual_tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            missing_tables = sorted(set(REQUIRED_BACKUP_TABLES) - actual_tables)
            if missing_tables:
                raise BackupValidationError(
                    f"SQLite backup is missing required tables: {missing_tables}"
                )
            table_counts = {
                table: int(
                    connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                )
                for table in REQUIRED_BACKUP_TABLES
            }
    finally:
        if temporary_database is not None:
            temporary_database.cleanup()

    return {
        "manifest": manifest,
        "table_counts": table_counts,
        "total_uncompressed_bytes": total_size,
    }


class BackupManager:
    def __init__(
        self,
        *,
        data_dir: Path,
        db: Database,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        self.data_dir = data_dir.resolve()
        self.backup_dir = (self.data_dir / "backups").resolve()
        self.db = db
        self.environment = dict(environment if environment is not None else os.environ)
        self._lock = threading.Lock()
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.backup_dir.chmod(0o700)
        except OSError:
            pass

    def create_backup(
        self,
        *,
        actor: str,
        include_tls: bool = True,
        include_mqtt: bool = True,
        include_runtime_environment: bool = True,
        retention_count: int = 10,
    ) -> dict[str, Any]:
        retention_count = max(1, min(int(retention_count), 50))
        created_at = datetime.now(tz=UTC)
        backup_id = (
            f"lumitrace-backup-{created_at.strftime('%Y%m%dT%H%M%SZ')}-"
            f"{secrets.token_hex(4)}.zip"
        )
        destination = self.backup_dir / backup_id

        with self._lock:
            with tempfile.TemporaryDirectory(prefix=".backup-", dir=self.backup_dir) as temp_name:
                staging = Path(temp_name)
                db_copy = staging / "database" / "axpert.db"
                self.db.backup_to(db_copy)

                settings_export, table_counts = self._database_inventory(db_copy)
                self._write_json(staging / "configuration" / "settings.json", settings_export)

                components = ["database", "settings"]
                if include_tls and self._copy_directory_files(self.data_dir / "tls", staging / "tls"):
                    components.append("tls")
                if include_mqtt and self._copy_directory_files(
                    self.data_dir / "mosquitto-config",
                    staging / "mqtt" / "mosquitto-config",
                ):
                    components.append("mqtt")
                if include_runtime_environment:
                    runtime_environment = {
                        key: value
                        for key, value in sorted(self.environment.items())
                        if key.startswith(RUNTIME_ENV_PREFIXES)
                    }
                    self._write_json(
                        staging / "configuration" / "runtime-environment.json",
                        runtime_environment,
                    )
                    components.append("runtime_environment")

                files = self._file_inventory(staging)
                manifest = {
                    "format": "lumitrace-backup",
                    "format_version": BACKUP_FORMAT_VERSION,
                    "created_at": created_at.isoformat(),
                    "created_by": actor,
                    "contains_secrets": True,
                    "components": components,
                    "database": {
                        "filename": "database/axpert.db",
                        "table_counts": table_counts,
                    },
                    "files": files,
                    "restore_note": (
                        "Use scripts/restore-platform-backup.sh --check before the guarded "
                        "server-side restore. Do not extract this archive over live data."
                    ),
                }
                self._write_json(staging / "manifest.json", manifest)
                self._write_zip(staging, destination)

            try:
                destination.chmod(0o600)
            except OSError:
                pass
            removed = self._enforce_retention(retention_count, keep=destination)

        result = self._describe(destination)
        result["removed_by_retention"] = removed
        return result

    def list_backups(self) -> list[dict[str, Any]]:
        with self._lock:
            archives = sorted(
                self.backup_dir.glob("lumitrace-backup-*.zip"),
                key=lambda path: (path.stat().st_mtime_ns, path.name),
                reverse=True,
            )
            results = []
            for archive in archives:
                if not BACKUP_NAME_RE.fullmatch(archive.name) or not archive.is_file():
                    continue
                try:
                    results.append(self._describe(archive))
                except (OSError, ValueError, zipfile.BadZipFile, json.JSONDecodeError):
                    results.append({
                        "id": archive.name,
                        "filename": archive.name,
                        "size_bytes": archive.stat().st_size,
                        "valid": False,
                        "error": "Archive manifest could not be read",
                    })
            return results

    def import_backup(self, source: Path, *, actor: str) -> dict[str, Any]:
        validation = validate_backup_archive(source)
        created_at = datetime.now(tz=UTC)
        backup_id = (
            f"lumitrace-backup-{created_at.strftime('%Y%m%dT%H%M%SZ')}-"
            f"{secrets.token_hex(4)}.zip"
        )
        destination = self.backup_dir / backup_id
        with self._lock:
            temporary = destination.with_suffix(".zip.tmp")
            try:
                shutil.copy2(source, temporary)
                temporary.replace(destination)
                destination.chmod(0o600)
            finally:
                temporary.unlink(missing_ok=True)
        result = self._describe(destination)
        result["uploaded_by"] = actor
        result["validated_table_counts"] = validation["table_counts"]
        return result

    def validate_backup(self, backup_id: str) -> dict[str, Any]:
        path = self.get_backup_path(backup_id)
        validation = validate_backup_archive(path)
        return {
            **self._describe(path),
            "database_table_counts": validation["table_counts"],
            "total_uncompressed_bytes": validation["total_uncompressed_bytes"],
        }

    def get_backup_path(self, backup_id: str) -> Path:
        return self._validated_path(backup_id, must_exist=True)

    def delete_backup(self, backup_id: str) -> dict[str, Any]:
        with self._lock:
            path = self._validated_path(backup_id, must_exist=True)
            size_bytes = path.stat().st_size
            path.unlink()
        return {"id": backup_id, "size_bytes": size_bytes, "status": "deleted"}

    def _validated_path(self, backup_id: str, *, must_exist: bool) -> Path:
        if not BACKUP_NAME_RE.fullmatch(str(backup_id)):
            raise ValueError("Invalid backup identifier")
        path = (self.backup_dir / backup_id).resolve()
        if path.parent != self.backup_dir:
            raise ValueError("Invalid backup path")
        if must_exist and (not path.is_file() or path.is_symlink()):
            raise FileNotFoundError(backup_id)
        return path

    def _database_inventory(self, db_path: Path) -> tuple[dict[str, Any], dict[str, int]]:
        with closing(sqlite3.connect(db_path)) as connection:
            connection.row_factory = sqlite3.Row
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"SQLite backup integrity check failed: {integrity}")
            settings_rows = connection.execute(
                "SELECT key, value, updated_at FROM settings ORDER BY key"
            ).fetchall()
            settings_export = []
            for row in settings_rows:
                value: Any = row["value"]
                try:
                    value = json.loads(value)
                except (TypeError, json.JSONDecodeError):
                    pass
                settings_export.append({
                    "key": row["key"],
                    "value": value,
                    "updated_at": row["updated_at"],
                })

            table_counts = {
                table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in REQUIRED_BACKUP_TABLES
            }
        return {"settings": settings_export}, table_counts

    def _copy_directory_files(self, source: Path, destination: Path) -> bool:
        if not source.is_dir() or source.is_symlink():
            return False
        copied = False
        for path in sorted(source.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(source)
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            copied = True
        return copied

    def _file_inventory(self, staging: Path) -> list[dict[str, Any]]:
        return [
            {
                "path": path.relative_to(staging).as_posix(),
                "size_bytes": path.stat().st_size,
                "sha256": self._sha256(path),
            }
            for path in sorted(staging.rglob("*"))
            if path.is_file()
        ]

    def _write_zip(self, staging: Path, destination: Path) -> None:
        temporary = destination.with_suffix(".zip.tmp")
        try:
            with zipfile.ZipFile(
                temporary,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
                compresslevel=6,
            ) as archive:
                for path in sorted(staging.rglob("*")):
                    if path.is_file():
                        archive.write(path, path.relative_to(staging).as_posix())
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)

    def _describe(self, archive: Path) -> dict[str, Any]:
        with zipfile.ZipFile(archive) as zip_file:
            manifest = json.loads(zip_file.read("manifest.json"))
        return {
            "id": archive.name,
            "filename": archive.name,
            "created_at": manifest.get("created_at"),
            "created_by": manifest.get("created_by"),
            "format_version": manifest.get("format_version"),
            "components": manifest.get("components", []),
            "database_table_counts": (manifest.get("database") or {}).get("table_counts", {}),
            "contains_secrets": bool(manifest.get("contains_secrets", True)),
            "size_bytes": archive.stat().st_size,
            "sha256": self._sha256(archive),
            "valid": True,
        }

    def _enforce_retention(self, retention_count: int, *, keep: Path) -> list[str]:
        archives = sorted(
            (
                path
                for path in self.backup_dir.glob("lumitrace-backup-*.zip")
                if BACKUP_NAME_RE.fullmatch(path.name) and path.is_file() and not path.is_symlink()
            ),
            key=lambda path: (path.stat().st_mtime_ns, path.name),
            reverse=True,
        )
        archives = [keep, *(archive for archive in archives if archive != keep)]
        removed = []
        for archive in archives[retention_count:]:
            archive.unlink()
            removed.append(archive.name)
        return removed

    @staticmethod
    def _write_json(path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as file_handle:
            for chunk in iter(lambda: file_handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
