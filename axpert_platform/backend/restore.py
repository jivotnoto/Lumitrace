from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from .docker_api import DockerApi


RESTORE_JOB_ID_RE = re.compile(r"^[a-f0-9]{24}$")
ACTIVE_RESTORE_STATES = {"queued", "validating", "stopping", "preserving", "restoring", "starting"}
TERMINAL_RESTORE_STATES = {"completed", "failed", "rolled_back", "rollback_failed"}
RESTORE_JOB_STALE_SECONDS = 6 * 60 * 60


class RestoreAlreadyActiveError(RuntimeError):
    pass


def utc_iso() -> str:
    return datetime.now(tz=UTC).isoformat()


def write_job_status(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    try:
        temporary.chmod(0o600)
    except OSError:
        pass
    temporary.replace(path)


def read_job_status(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FileNotFoundError(path.name) from exc
    if not isinstance(payload, dict):
        raise FileNotFoundError(path.name)
    return payload


def public_job_status(payload: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "job_id",
        "status",
        "phase",
        "message",
        "backup_id",
        "requested_at",
        "started_at",
        "finished_at",
        "emergency_archive",
        "failed_data_directory",
        "error",
    }
    return {key: value for key, value in payload.items() if key in allowed and value is not None}


class RestoreCoordinator:
    def __init__(
        self,
        *,
        data_dir: Path,
        jobs_dir: Path,
        launcher: Callable[[Path, Path, Path, str], str] | None = None,
    ) -> None:
        self.data_dir = data_dir.absolute()
        self.jobs_dir = jobs_dir.absolute()
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.jobs_dir.chmod(0o700)
        except OSError:
            pass
        self._launcher = launcher or self._launch_docker_worker
        self._lock = threading.Lock()

    def active_job(self) -> dict[str, Any] | None:
        for path in sorted(self.jobs_dir.glob("*.json"), reverse=True):
            try:
                payload = read_job_status(path)
            except FileNotFoundError:
                continue
            if payload.get("status") in ACTIVE_RESTORE_STATES:
                try:
                    requested_at = datetime.fromisoformat(str(payload["requested_at"]))
                    age_seconds = (datetime.now(tz=UTC) - requested_at).total_seconds()
                except (KeyError, TypeError, ValueError):
                    age_seconds = 0
                if age_seconds > RESTORE_JOB_STALE_SECONDS:
                    payload.update(
                        {
                            "status": "failed",
                            "phase": "stale",
                            "message": "Restore worker status expired; production state must be checked before retrying.",
                            "error": "Restore job exceeded the six-hour safety timeout",
                            "finished_at": utc_iso(),
                        }
                    )
                    write_job_status(path, payload)
                    continue
                return public_job_status(payload)
        return None

    def launch(self, *, backup_path: Path, backup_id: str, actor: str) -> dict[str, Any]:
        with self._lock:
            active = self.active_job()
            if active is not None:
                raise RestoreAlreadyActiveError(
                    f"Restore job {active.get('job_id')} is already active"
                )

            job_id = secrets.token_hex(12)
            status_token = secrets.token_urlsafe(32)
            job_path = self.jobs_dir / f"{job_id}.json"
            payload = {
                "job_id": job_id,
                "status": "queued",
                "phase": "queued",
                "message": "Restore queued; validating again before shutdown.",
                "backup_id": backup_id,
                "actor": actor,
                "requested_at": utc_iso(),
                "status_token_sha256": hashlib.sha256(status_token.encode("utf-8")).hexdigest(),
            }
            write_job_status(job_path, payload)
            try:
                worker_id = self._launcher(backup_path, job_path, self.data_dir, job_id)
            except Exception:
                payload.update(
                    {
                        "status": "failed",
                        "phase": "launch_failed",
                        "message": "Restore worker could not be started; production data was not changed.",
                        "finished_at": utc_iso(),
                    }
                )
                write_job_status(job_path, payload)
                raise
            return {
                "job": public_job_status(payload),
                "status_token": status_token,
                "worker_id": worker_id,
            }

    def status(self, job_id: str, status_token: str) -> dict[str, Any]:
        if not RESTORE_JOB_ID_RE.fullmatch(job_id):
            raise FileNotFoundError(job_id)
        payload = read_job_status(self.jobs_dir / f"{job_id}.json")
        supplied_hash = hashlib.sha256(status_token.encode("utf-8")).hexdigest()
        expected_hash = str(payload.get("status_token_sha256") or "")
        if not expected_hash or not secrets.compare_digest(supplied_hash, expected_hash):
            raise PermissionError("Invalid restore status token")
        return public_job_status(payload)

    @staticmethod
    def _launch_docker_worker(
        backup_path: Path,
        job_path: Path,
        data_dir: Path,
        job_id: str,
    ) -> str:
        hostname = os.getenv("HOSTNAME", "").strip()
        if not hostname:
            raise RuntimeError("Container hostname is unavailable")
        docker = DockerApi()
        details = docker.inspect_container(hostname)
        if details is None:
            raise RuntimeError("Current Lumitrace container could not be inspected")
        mounts = {
            str(mount.get("Destination")): Path(str(mount.get("Source")))
            for mount in details.get("Mounts", [])
            if mount.get("Type") == "bind"
        }
        host_data_dir = mounts.get(str(data_dir)) or mounts.get("/app/data")
        host_jobs_dir = mounts.get(str(job_path.parent)) or mounts.get("/app/restore-jobs")
        if host_data_dir is None or host_jobs_dir is None:
            raise RuntimeError("Required host data/restore-jobs bind mounts are unavailable")
        project_root = host_data_dir.parent
        if host_jobs_dir.parent != project_root:
            raise RuntimeError("Restore job and data mounts do not share the project root")

        try:
            relative_backup = backup_path.absolute().relative_to(data_dir)
        except ValueError as exc:
            raise RuntimeError("Backup is outside the protected data directory") from exc
        image = str(details.get("Image") or details.get("Config", {}).get("Image") or "")
        network = str(details.get("HostConfig", {}).get("NetworkMode") or "bridge")
        if not image:
            raise RuntimeError("Current Lumitrace image could not be identified")

        command = [
            "python",
            "-m",
            "axpert_platform.backend.restore_worker",
            "--project-root",
            "/restore/project",
            "--backup",
            str(Path("data") / relative_backup),
            "--job",
            str(Path("restore-jobs") / job_path.name),
        ]
        worker_id = docker.create_container(
            name=f"lumitrace-restore-{job_id}",
            image=image,
            command=command,
            binds=[
                f"{project_root}:/restore/project",
                "/var/run/docker.sock:/var/run/docker.sock",
            ],
            network_mode=network,
            labels={"lumitrace.restore-job": job_id},
        )
        try:
            docker.start_container(worker_id)
        except Exception:
            docker.remove_container(worker_id, force=True)
            raise
        return worker_id
