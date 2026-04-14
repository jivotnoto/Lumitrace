from pathlib import Path
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from axpert_platform.backend.main import app


def main() -> None:
    with TestClient(app) as client:
        print("status", client.get("/api/v1/system/status").status_code)
        print("me", client.get("/api/v1/users/me").json())


if __name__ == "__main__":
    main()
