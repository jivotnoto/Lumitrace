from __future__ import annotations

import shutil
import ssl
import subprocess
from pathlib import Path


class TlsManager:
    def __init__(self, tls_dir: Path, common_name: str):
        self.tls_dir = tls_dir
        self.common_name = common_name
        self.cert_path = tls_dir / "server.crt"
        self.key_path = tls_dir / "server.key"

    def ensure_self_signed(self) -> tuple[Path, Path]:
        if self.cert_path.exists() and self.key_path.exists():
            self.validate_pair(self.cert_path, self.key_path)
            return self.cert_path, self.key_path
        openssl = shutil.which("openssl")
        if not openssl:
            raise RuntimeError("openssl is required to generate a self-signed certificate")
        subprocess.run(
            [
                openssl,
                "req",
                "-x509",
                "-nodes",
                "-newkey",
                "rsa:2048",
                "-keyout",
                str(self.key_path),
                "-out",
                str(self.cert_path),
                "-days",
                "3650",
                "-subj",
                f"/CN={self.common_name}",
            ],
            check=True,
            capture_output=True,
        )
        self.validate_pair(self.cert_path, self.key_path)
        return self.cert_path, self.key_path

    def import_material(self, cert_pem: bytes, key_pem: bytes) -> tuple[Path, Path]:
        # Strip BOM and whitespace that browsers/editors may introduce
        cert_pem = cert_pem.strip()
        key_pem = key_pem.strip()
        if not cert_pem or not key_pem:
            raise ValueError("Certificate and key files must not be empty")
        self.cert_path.write_bytes(cert_pem)
        self.key_path.write_bytes(key_pem)
        self.key_path.chmod(0o600)
        self.validate_pair(self.cert_path, self.key_path)
        return self.cert_path, self.key_path

    def validate_pair(self, cert_path: Path, key_path: Path) -> None:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
