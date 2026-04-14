from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from axpert_platform.core.client import AxpertClient


def main() -> None:
    client = AxpertClient()
    snapshot = client.read_snapshot()
    print(json.dumps(snapshot.to_dict(), indent=2))


if __name__ == "__main__":
    main()
