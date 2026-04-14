# Axpert Platform

Local-first monitoring platform for Voltronic/Axpert-compatible inverters, starting from the `ha-axpert-inverter` USB/HID implementation and expanding it into:

- a reusable inverter communication core
- a local FastAPI backend
- a responsive HTTPS web dashboard
- Home Assistant MQTT discovery publishing
- an Android 10+ companion shell app

The original Home Assistant custom component is still present in [`custom_components/axpert_inverter`](custom_components/axpert_inverter) as a compatibility/reference harness while the backend-first architecture is being built out.

## Current Layout

- `axpert_platform/core`
  Reusable USB/HID protocol layer, parsing, normalized snapshot models.
- `axpert_platform/backend`
  FastAPI service, polling loop, SQLite persistence, auth/session management, MQTT discovery publishing, TLS management hooks, static web UI.
- `custom_components/axpert_inverter`
  Original upstream Home Assistant integration retained for comparison and incremental migration.
- `android-app`
  Kotlin Android shell app targeting Android 10+ and modern devices.
- `docs/entity_mapping.md`
  Backend-to-Home-Assistant entity mapping and current write-command surface.
- `tests/test_parser.py`
  Parser and normalization tests for the extracted core.

## V1 Architecture

The backend is the only component that should talk to the inverter over USB.

- Inverter <-> `axpert_platform/core`
- `axpert_platform/core` <-> `axpert_platform/backend`
- Browser <-> backend REST/WebSocket/HTTPS
- Android app <-> backend HTTPS
- Home Assistant <-> backend MQTT discovery/state topics

This keeps inverter communication, history, statistics, and authorization in one place.

## What Is Implemented

### Core

- USB/HID transport and protocol extraction from the original integration
- CRC handling and response cleanup
- normalized parsing for `QPIGS`, `QPIRI`, `QMOD`, and firmware/model info
- derived metrics such as PV power, grid power, output current, reactive power, and power factor

### Backend

- FastAPI application entrypoint: `axpert_platform.backend.main:app`
- polling service with stale-data fallback
- SQLite storage for:
  - users
  - sessions
  - raw samples
  - daily aggregates
  - audit log
- guest read-only monitoring support
- role model:
  - `guest`
  - `viewer`
  - `operator`
  - `admin`
- secondary action secret check for privileged inverter commands
- MQTT publishing and Home Assistant discovery scaffolding
- self-signed certificate generation/import hooks for HTTPS

### Web UI

- responsive live dashboard
- websocket-driven live updates
- summary cards and trend chart
- statistics panel
- login/logout
- admin TLS controls
- audit/user views
- privileged control form for allowed commands

### Android

- Kotlin WebView shell app
- Android 10+ minimum support
- self-signed/private CA certificate warning flow

## Quick Start

### Local Python

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn axpert_platform.backend.main:app --host 0.0.0.0 --port 8000
```

### Docker

```bash
docker compose up --build
```

For Linux hosts, expose the inverter device to the container:

```bash
--device /dev/hidraw0:/dev/hidraw0
```

The included `docker-compose.yml` shows the intended device mount for v1.

## Default Local Credentials

The backend bootstraps one local admin account for first-run setup:

- username: `admin`
- password: `admin`
- action PIN: `1234`

Change these immediately before exposing the dashboard beyond your trusted LAN.

## HTTPS Notes

The backend includes certificate management hooks and supports:

- generating a self-signed certificate with `openssl`
- importing your own PEM certificate/key pair

If `openssl` is not installed on the host, self-signed generation will fail until it is available.

## Home Assistant Direction

The current long-term direction is backend-driven MQTT discovery instead of direct Home Assistant USB access. The original custom component is still included while that migration is being completed.

See [docs/entity_mapping.md](docs/entity_mapping.md) for the current metric/entity mapping.

## Test

```bash
python -m unittest tests.test_parser
```

## Notes

- This repository now contains both the legacy HA integration and the new platform scaffolding.
- The `upstream/` folder currently preserves the direct clone of the original source used as the local baseline reference.
- Write-command support is intentionally allowlisted and narrow in the current pass.
