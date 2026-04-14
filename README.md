# Axpert Platform

Axpert Platform is a local monitoring system for Voltronic and EASUN-style inverters.

It does four main things:

- reads the inverter directly over USB/HID
- shows live data in a local web interface
- prepares MQTT data for Home Assistant
- provides an Android app shell for phone access

The old Home Assistant integration is still kept in this repo as a reference, but the new direction is:

- inverter -> backend
- backend -> browser
- backend -> Home Assistant
- backend -> Android app

## What Works Right Now

- shared Python core for USB/HID communication
- FastAPI backend
- local web dashboard
- SQLite storage
- user roles and login scaffolding
- TLS certificate management scaffolding
- MQTT/Home Assistant publishing scaffolding
- Android 10+ shell app project
- parser support tested against a live EASUN/Voltronic clone on `volmon`

## Important Notes

- the backend should be the only thing talking to the inverter over USB
- the current default web port is `8000`
- default bootstrap credentials are:
  - username: `admin`
  - password: `admin`
  - action PIN: `1234`
- change those defaults before using this outside your trusted network

## Easiest Way To Start

On the Linux machine that has the inverter connected:

```bash
cd /root/volmon-work
chmod +x scripts/start-platform.sh
./scripts/start-platform.sh
```

What this script does:

- checks that Docker is installed
- checks whether `/dev/hidraw*` exists
- creates the local `data/` folders
- builds the image
- starts the stack with Docker Compose

After startup, open:

```text
http://<server-ip>:8000
```

If you are on the same machine:

```text
http://localhost:8000
```

## Stop The Stack

```bash
cd /root/volmon-work
docker compose down
```

If your system uses the old standalone Compose binary:

```bash
docker-compose down
```

## Watch Logs

```bash
cd /root/volmon-work
docker compose logs -f
```

## Manual Start Without The Script

```bash
cd /root/volmon-work
mkdir -p data/tls
docker compose up --build -d
```

## Project Layout

- `axpert_platform/core`
  USB/HID protocol, parsing, normalized models
- `axpert_platform/backend`
  API, polling, auth, persistence, web UI, MQTT/TLS scaffolding
- `custom_components/axpert_inverter`
  original upstream Home Assistant integration
- `android-app`
  Android app shell
- `scripts/start-platform.sh`
  easiest startup entrypoint
- `tools/`
  helper scripts for smoke tests and live probing

## Tested So Far

The code was tested against the `volmon` Linux host and a live connected inverter.

Verified:

- the inverter appears on Linux USB as `0665:5161`
- Linux exposes it as `hidraw0`
- parser tests pass
- backend smoke test passes in a Python virtual environment
- live inverter snapshot reads successfully on the target host

## Python Test Commands

Local parser tests:

```bash
python -m unittest tests.test_parser
```

Backend smoke helper:

```bash
python tools/smoke_backend.py
```

Live inverter read helper:

```bash
python tools/read_snapshot.py
```

## Home Assistant

The long-term integration path is backend-driven MQTT discovery.

Current field mapping notes are here:

[`docs/entity_mapping.md`](docs/entity_mapping.md)

## Android App

The Android project is in:

[`android-app`](android-app)

Current target:

- Android 10 and newer
- local HTTPS/web dashboard inside a native shell app

## Legacy Upstream Code

The original upstream Home Assistant code is preserved in this repository for comparison and migration support.
