import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from axpert_platform.backend.restore import RestoreCoordinator


class RestoreCoordinatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.data_dir = self.root / "data"
        self.jobs_dir = self.root / "restore-jobs"
        self.backup = self.data_dir / "backups" / "lumitrace-backup-test.zip"
        self.backup.parent.mkdir(parents=True)
        self.backup.write_bytes(b"backup-placeholder")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_status_requires_one_time_capability_token_and_blocks_concurrent_job(self) -> None:
        launches = []
        coordinator = RestoreCoordinator(
            data_dir=self.data_dir,
            jobs_dir=self.jobs_dir,
            launcher=lambda backup, job, data, job_id: launches.append(
                (backup, job, data, job_id)
            ) or "worker-id",
        )

        launched = coordinator.launch(
            backup_path=self.backup,
            backup_id=self.backup.name,
            actor="admin",
        )

        self.assertEqual(len(launches), 1)
        job_id = launched["job"]["job_id"]
        with self.assertRaises(PermissionError):
            coordinator.status(job_id, "wrong-token")
        status = coordinator.status(job_id, launched["status_token"])
        self.assertEqual(status["status"], "queued")
        self.assertNotIn("status_token_sha256", status)
        self.assertNotIn("actor", status)
        with self.assertRaisesRegex(RuntimeError, "already active"):
            coordinator.launch(
                backup_path=self.backup,
                backup_id=self.backup.name,
                actor="admin",
            )

    def test_docker_launcher_uses_current_image_network_and_host_project_mount(self) -> None:
        inspect_payload = [{
            "Image": "sha256:current-lumitrace-image",
            "HostConfig": {"NetworkMode": "lumitrace_default"},
            "Mounts": [
                {"Type": "bind", "Source": "/srv/lumitrace/data", "Destination": "/app/data"},
                {"Type": "bind", "Source": "/srv/lumitrace/restore-jobs", "Destination": "/app/restore-jobs"},
            ],
        }]
        docker = Mock()
        docker.inspect_container.return_value = inspect_payload[0]
        docker.create_container.return_value = "worker-container-id"

        with patch.dict(os.environ, {"HOSTNAME": "lumitrace-container-id"}), patch(
            "axpert_platform.backend.restore.DockerApi", return_value=docker
        ):
            worker_id = RestoreCoordinator._launch_docker_worker(
                Path("/app/data/backups/lumitrace-backup-test.zip"),
                Path("/app/restore-jobs/0123456789abcdef01234567.json"),
                Path("/app/data"),
                "0123456789abcdef01234567",
            )

        self.assertEqual(worker_id, "worker-container-id")
        docker.inspect_container.assert_called_once_with("lumitrace-container-id")
        create = docker.create_container.call_args.kwargs
        self.assertEqual(create["image"], "sha256:current-lumitrace-image")
        self.assertEqual(create["network_mode"], "lumitrace_default")
        self.assertIn("/srv/lumitrace:/restore/project", create["binds"])
        self.assertIn("axpert_platform.backend.restore_worker", create["command"])
        self.assertIn("data/backups/lumitrace-backup-test.zip", create["command"])
        docker.start_container.assert_called_once_with("worker-container-id")


if __name__ == "__main__":
    unittest.main()
