from __future__ import annotations

import http.client
import json
import socket
from pathlib import Path
from typing import Any
from urllib.parse import quote


class DockerApiError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        super().__init__(f"Docker API returned {status}: {message}")


class DockerApi:
    def __init__(
        self,
        socket_path: Path = Path("/var/run/docker.sock"),
        api_version: str = "v1.41",
    ) -> None:
        self.socket_path = socket_path
        self.api_version = api_version

    def request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        expected: tuple[int, ...] = (200,),
    ) -> tuple[int, bytes]:
        body = json.dumps(payload).encode("utf-8") if payload is not None else b""
        request_path = f"/{self.api_version}{path}"
        headers = [
            f"{method} {request_path} HTTP/1.1",
            "Host: docker",
            "Connection: close",
            f"Content-Length: {len(body)}",
        ]
        if payload is not None:
            headers.append("Content-Type: application/json")
        request = ("\r\n".join(headers) + "\r\n\r\n").encode("ascii") + body

        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.settimeout(30)
            client.connect(str(self.socket_path))
            client.sendall(request)
            response = http.client.HTTPResponse(client)
            response.begin()
            response_body = response.read()
            status = response.status
        except OSError as exc:
            raise DockerApiError(503, f"Docker socket unavailable: {exc}") from exc
        finally:
            client.close()

        if status not in expected:
            try:
                message = str(json.loads(response_body.decode("utf-8")).get("message") or "")
            except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                message = response_body.decode("utf-8", errors="replace")
            raise DockerApiError(status, message or "unexpected response")
        return status, response_body

    def inspect_container(self, identifier: str, *, allow_missing: bool = False) -> dict[str, Any] | None:
        try:
            _, body = self.request(
                "GET",
                f"/containers/{quote(identifier, safe='')}/json",
                expected=(200,),
            )
        except DockerApiError as exc:
            if allow_missing and exc.status == 404:
                return None
            raise
        payload = json.loads(body.decode("utf-8"))
        if not isinstance(payload, dict):
            raise DockerApiError(500, "container inspection returned invalid JSON")
        return payload

    def create_container(
        self,
        *,
        name: str,
        image: str,
        command: list[str],
        binds: list[str],
        network_mode: str,
        labels: dict[str, str],
    ) -> str:
        _, body = self.request(
            "POST",
            f"/containers/create?name={quote(name, safe='')}",
            payload={
                "Image": image,
                "Cmd": command,
                "Labels": labels,
                "HostConfig": {
                    "AutoRemove": True,
                    "Binds": binds,
                    "NetworkMode": network_mode,
                },
            },
            expected=(201,),
        )
        payload = json.loads(body.decode("utf-8"))
        container_id = str(payload.get("Id") or "") if isinstance(payload, dict) else ""
        if not container_id:
            raise DockerApiError(500, "container creation returned no ID")
        return container_id

    def start_container(self, identifier: str) -> None:
        self.request(
            "POST",
            f"/containers/{quote(identifier, safe='')}/start",
            expected=(204, 304),
        )

    def stop_container(self, identifier: str, *, timeout_seconds: int = 30) -> None:
        self.request(
            "POST",
            f"/containers/{quote(identifier, safe='')}/stop?t={int(timeout_seconds)}",
            expected=(204, 304),
        )

    def remove_container(self, identifier: str, *, force: bool = False) -> None:
        self.request(
            "DELETE",
            f"/containers/{quote(identifier, safe='')}?force={'true' if force else 'false'}",
            expected=(204, 404),
        )
