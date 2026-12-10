from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import sqlite3
from contextlib import closing
import ssl
import subprocess
import tarfile
import time
import traceback
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .backup import validate_backup_archive
from .docker_api import DockerApi
from .restore import read_job_status, utc_iso, write_job_status


STOP_ORDER = ("lumitrace", "axpert-grafana", "axpert-prometheus", "axpert-mosquitto")
START_ORDER = ("axpert-mosquitto", "lumitrace", "axpert-prometheus", "axpert-grafana")
RESTORE_DISK_RESERVE_BYTES = 512 * 1024 * 1024
MOSQUITTO_CONF_CONTENT = (
    "persistence true\n"
    "persistence_location /mosquitto/data/\n\n"
    "listener 1883 0.0.0.0\n"
    "listener_allow_anonymous false\n"
    "password_file /mosquitto/config/passwd\n"
)


def update_job(job_path: Path, **changes: Any) -> dict[str, Any]:
    payload = read_job_status(job_path)
    payload.update(changes)
    write_job_status(job_path, payload)
    return payload


def existing_containers() -> set[str]:
    docker = DockerApi()
    return {
        name
        for name in STOP_ORDER
        if docker.inspect_container(name, allow_missing=True) is not None
    }


def stop_stack(containers: set[str]) -> None:
    docker = DockerApi()
    for name in STOP_ORDER:
        if name in containers:
            docker.stop_container(name, timeout_seconds=30)


def start_stack(containers: set[str]) -> None:
    docker = DockerApi()
    for name in START_ORDER:
        if name in containers:
            docker.start_container(name)


def create_emergency_archive(project_root: Path) -> Path:
    emergency_dir = project_root / "restore-emergency"
    emergency_dir.mkdir(parents=True, exist_ok=True)
    emergency_dir.chmod(0o700)
    timestamp = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%S%fZ")
    destination = emergency_dir / f"volmon-pre-web-restore-{timestamp}.tar.gz"
    temporary = destination.with_suffix(".tar.gz.tmp")
    paths = [path for path in (project_root / ".env", project_root / "data") if path.exists()]
    if not paths:
        raise RuntimeError("No current .env or data directory was found to preserve")
    try:
        with tarfile.open(temporary, "w:gz") as archive:
            for path in paths:
                archive.add(path, arcname=path.relative_to(project_root), recursive=True)
        temporary.chmod(0o600)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def ensure_emergency_archive_space(project_root: Path) -> None:
    data_dir = project_root / "data"
    current_size = 0
    if data_dir.is_dir():
        for path in data_dir.rglob("*"):
            if path.is_symlink():
                raise RuntimeError(f"Runtime data contains an unsupported symlink: {path}")
            if path.is_file() and not path.is_symlink():
                current_size += path.stat().st_size
    env_file = project_root / ".env"
    if env_file.is_symlink():
        raise RuntimeError("The host .env must be a regular file, not a symlink")
    if env_file.is_file() and not env_file.is_symlink():
        current_size += env_file.stat().st_size
    free_bytes = shutil.disk_usage(project_root).free
    required_bytes = current_size + RESTORE_DISK_RESERVE_BYTES
    if free_bytes < required_bytes:
        raise RuntimeError(
            "Insufficient free disk space for the emergency archive: "
            f"need at least {required_bytes} bytes, have {free_bytes} bytes"
        )


def restore_optional_tree(source: Path, destination: Path) -> None:
    if not source.is_dir():
        return
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination, dirs_exist_ok=True, copy_function=shutil.copy2)


def synchronize_managed_mqtt_credentials(data_dir: Path) -> None:
    with closing(sqlite3.connect(data_dir / "axpert.db")) as connection:
        row = connection.execute(
            "SELECT value FROM settings WHERE key = 'mqtt_config'"
        ).fetchone()
    if not row or not row[0]:
        return
    try:
        config = json.loads(row[0])
    except (TypeError, json.JSONDecodeError):
        return
    if not isinstance(config, dict) or str(config.get("host") or "").strip() != "mosquitto":
        return
    username = str(config.get("username") or "").strip()
    password = str(config.get("password") or "")
    if not username or not password:
        raise RuntimeError("Restored managed MQTT configuration is missing credentials")
    config_dir = data_dir / "mosquitto-config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "mosquitto.conf").write_text(MOSQUITTO_CONF_CONTENT, encoding="utf-8")
    subprocess.run(
        ["mosquitto_passwd", "-b", "-c", str(config_dir / "passwd"), username, password],
        check=True,
        capture_output=True,
        text=True,
    )
    (config_dir / "passwd").chmod(0o644)


def apply_restore(project_root: Path, staging: Path, actor: str, job_id: str, backup_id: str) -> None:
    data_dir = project_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    temporary_database = data_dir / ".axpert.db.web-restore"
    shutil.copy2(staging / "database" / "axpert.db", temporary_database)
    temporary_database.chmod(0o600)
    with closing(sqlite3.connect(temporary_database)) as connection:
        connection.execute("DELETE FROM sessions")
        now = utc_iso()
        connection.execute(
            "INSERT INTO audit_log(created_at, actor, action, status, details_json) VALUES(?, ?, ?, ?, ?)",
            (
                now,
                actor,
                "restore_platform_backup",
                "success",
                json.dumps({"job_id": job_id, "backup_id": backup_id}),
            ),
        )
        connection.commit()
        checkpoint = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if checkpoint[0] != 0:
            raise RuntimeError("Staged restore WAL checkpoint did not complete")
    os.replace(temporary_database, data_dir / "axpert.db")
    for suffix in ("-wal", "-shm"):
        (data_dir / f"axpert.db{suffix}").unlink(missing_ok=True)

    restore_optional_tree(staging / "tls", data_dir / "tls")
    restore_optional_tree(
        staging / "mqtt" / "mosquitto-config",
        data_dir / "mosquitto-config",
    )
    for key_file in (data_dir / "tls").glob("*.key") if (data_dir / "tls").is_dir() else ():
        key_file.chmod(0o600)
    synchronize_managed_mqtt_credentials(data_dir)


def health_check() -> bool:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    urls = (
        "https://lumitrace:8443/api/v1/system/status",
        "http://lumitrace:8000/api/v1/system/status",
    )
    for _ in range(45):
        for url in urls:
            try:
                with urllib.request.urlopen(url, timeout=3, context=context) as response:
                    if response.status == 200:
                        return True
            except Exception:
                continue
        time.sleep(2)
    return False


def rollback(project_root: Path, emergency_archive: Path, containers: set[str]) -> Path:
    stop_stack(containers)
    data_dir = project_root / "data"
    timestamp = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%S%fZ")
    failed_dir = project_root / f"data.failed-restore-{timestamp}"
    if data_dir.exists():
        os.replace(data_dir, failed_dir)
    with tarfile.open(emergency_archive, "r:gz") as archive:
        members = archive.getmembers()
        for member in members:
            path = Path(member.name)
            if path.is_absolute() or ".." in path.parts or (path.parts and path.parts[0] not in {".env", "data"}):
                raise RuntimeError(f"Unsafe emergency archive member: {member.name}")
            if member.issym() or member.islnk():
                raise RuntimeError(f"Emergency archive links are not allowed: {member.name}")
        archive.extractall(project_root, members=members, filter="data")
    start_stack(containers)
    return failed_dir


def run(project_root: Path, backup: Path, job_path: Path) -> int:
    project_root = project_root.resolve()
    backup = (project_root / backup).absolute()
    job_path = (project_root / job_path).absolute()
    if project_root not in backup.parents or project_root not in job_path.parents:
        raise RuntimeError("Restore paths must remain within the mounted project root")
    payload = read_job_status(job_path)
    job_id = str(payload["job_id"])
    actor = str(payload.get("actor") or "unknown")
    backup_id = str(payload["backup_id"])
    lock_path = job_path.parent / "restore.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    emergency_archive: Path | None = None
    containers: set[str] = set()
    stack_stopped = False
    restore_started = False

    with lock_path.open("a+") as lock_handle:
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            update_job(
                job_path,
                status="failed",
                phase="locked",
                message="Another restore worker is active; production data was not changed.",
                error=str(exc),
                finished_at=utc_iso(),
            )
            return 2

        try:
            update_job(
                job_path,
                status="validating",
                phase="validating",
                message="Validating manifest, hashes, schema, and SQLite integrity.",
                started_at=utc_iso(),
            )
            import tempfile

            with tempfile.TemporaryDirectory(prefix="lumitrace-web-restore-") as temp_name:
                staging = Path(temp_name)
                validation = validate_backup_archive(backup, extract_to=staging)
                ensure_emergency_archive_space(project_root)
                update_job(
                    job_path,
                    status="stopping",
                    phase="stopping",
                    message="Validation passed. The platform will restart now.",
                )
                time.sleep(3)
                containers = existing_containers()
                stop_stack(containers)
                stack_stopped = True
                update_job(
                    job_path,
                    status="preserving",
                    phase="preserving",
                    message="Creating an emergency copy of current data before replacement.",
                )
                emergency_archive = create_emergency_archive(project_root)
                update_job(
                    job_path,
                    status="restoring",
                    phase="restoring",
                    message="Applying the verified backup and invalidating old browser sessions.",
                    emergency_archive=str(emergency_archive.relative_to(project_root)),
                )
                restore_started = True
                apply_restore(project_root, staging, actor, job_id, backup_id)
                update_job(
                    job_path,
                    status="starting",
                    phase="starting",
                    message="Starting Lumitrace and checking service health.",
                )
                start_stack(containers)
                stack_stopped = False
                if not health_check():
                    raise RuntimeError("Restored Lumitrace did not pass its health check")
                update_job(
                    job_path,
                    status="completed",
                    phase="completed",
                    message="Restore completed. Log in with credentials from the backup timestamp.",
                    finished_at=utc_iso(),
                    database_table_counts=validation["table_counts"],
                )
                return 0
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            if restore_started and emergency_archive is not None and emergency_archive.is_file():
                try:
                    failed_dir = rollback(project_root, emergency_archive, containers)
                    if not health_check():
                        raise RuntimeError("Previous installation did not recover its health endpoint")
                    update_job(
                        job_path,
                        status="rolled_back",
                        phase="rolled_back",
                        message="Restore failed; the previous installation was restored automatically.",
                        error=error,
                        failed_data_directory=str(failed_dir.relative_to(project_root)),
                        finished_at=utc_iso(),
                    )
                except Exception as rollback_exc:
                    update_job(
                        job_path,
                        status="rollback_failed",
                        phase="rollback_failed",
                        message="Restore and automatic rollback failed. Use the emergency archive manually.",
                        error=f"{error}; rollback: {type(rollback_exc).__name__}: {rollback_exc}",
                        finished_at=utc_iso(),
                    )
            else:
                if stack_stopped:
                    try:
                        start_stack(containers)
                    except Exception:
                        pass
                update_job(
                    job_path,
                    status="failed",
                    phase="failed",
                    message="Restore failed before data replacement; existing data was preserved.",
                    error=error,
                    finished_at=utc_iso(),
                )
            traceback.print_exc()
            return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Detached Lumitrace web restore worker")
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--backup", required=True, type=Path)
    parser.add_argument("--job", required=True, type=Path)
    arguments = parser.parse_args()
    return run(arguments.project_root, arguments.backup, arguments.job)


if __name__ == "__main__":
    raise SystemExit(main())
