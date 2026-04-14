from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from axpert_platform.core.protocol import AxpertProtocol


def main() -> None:
    protocol = AxpertProtocol()
    results = {}
    for command in ["QVFW", "QGMN", "QPIRI", "QPIWS", "QMOD", "QPIGS"]:
        try:
            results[command] = protocol.send_command(command)
        except Exception as exc:
            results[command] = f"ERROR: {exc}"
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
