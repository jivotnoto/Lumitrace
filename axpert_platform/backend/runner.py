from __future__ import annotations

from pathlib import Path

import uvicorn

from .config import settings


def main() -> None:
    tls_cert = settings.tls_dir / "server.crt"
    tls_key = settings.tls_dir / "server.key"
    kwargs = {
        "app": "axpert_platform.backend.main:app",
        "host": settings.host,
        "port": settings.port,
    }
    if tls_cert.exists() and tls_key.exists():
        kwargs["port"] = settings.https_port
        kwargs["ssl_certfile"] = str(tls_cert)
        kwargs["ssl_keyfile"] = str(tls_key)
    uvicorn.run(**kwargs)


if __name__ == "__main__":
    main()
