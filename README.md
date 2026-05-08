# Lumitrace

> **DISCLAIMER — PLEASE READ BEFORE USE**
>
> This software is **not developed, endorsed, sponsored, or supported by** Voltronic Power Technology Corp., EASUN Power, or any other inverter manufacturer or original equipment vendor. All trademarks, product names, and brand names mentioned in this repository are the property of their respective owners and are used solely for identification purposes.
>
> This software communicates directly with inverter hardware over USB using undocumented or reverse-engineered serial protocols. **Incorrect commands, improper configuration, or software defects may cause irreversible damage to your inverter, batteries, wiring, or connected equipment, and may result in fire, electric shock, property damage, personal injury, or death.**
>
> **BY USING THIS SOFTWARE YOU ACKNOWLEDGE AND AGREE THAT:**
>
> 1. You use this software **entirely at your own risk**. The authors and contributors accept **no responsibility or liability** whatsoever for any damage, loss, injury, or death arising from the use, misuse, or inability to use this software.
> 2. This software is provided **"AS IS"**, without warranty of any kind, express or implied, including but not limited to the warranties of merchantability, fitness for a particular purpose, and non-infringement. See the [LICENSE](LICENSE) file for the full terms.
> 3. You are **solely responsible** for verifying that any commands sent to your inverter are correct and safe for your specific hardware model, firmware version, and electrical installation.
> 4. This software **may void your inverter warranty**. Consult your equipment manufacturer before use.
> 5. This software is **not a substitute for professional electrical engineering, installation, or maintenance**. Always follow local electrical codes and regulations.
> 6. You agree to **indemnify and hold harmless** the authors and contributors from any claims, damages, or expenses arising from your use of this software.
>
> **If you do not agree to these terms, do not download, install, or use this software.**

---

## Table of Contents

- [What Is Lumitrace](#what-is-lumitrace)
- [Quick Start (Step by Step)](#quick-start-step-by-step)
  - [What You Need](#what-you-need)
  - [Step 1 — Install Docker](#step-1--install-docker)
  - [Step 2 — Connect Your Inverter](#step-2--connect-your-inverter)
  - [Step 3 — Download Lumitrace](#step-3--download-lumitrace)
  - [Step 4 — Start Everything](#step-4--start-everything)
  - [Step 5 — Open the Dashboard](#step-5--open-the-dashboard)
  - [Step 6 — Install the Android App](#step-6--install-the-android-app)
- [Stopping and Restarting](#stopping-and-restarting)
- [Android App](#android-app)
- [Dashboard Pages](#dashboard-pages)
- [Grafana Dashboards](#grafana-and-prometheus)
- [Home Assistant MQTT](#home-assistant-mqtt)
- [Security Model](#security-model)
- [Night Tariff Automation](#night-tariff-automation)
- [Licensing](#licensing)
- [HTTPS / TLS](#https--tls)
- [Battery and BMS](#battery-and-bms)
- [Ready-To-Use Commands](#ready-to-use-commands)
- [Project Layout](#current-project-layout)
- [Changelog](#changelog)

---

## What Is Lumitrace

Lumitrace is a local inverter monitoring system for **Voltronic** and **EASUN**-style hybrid inverters.

It runs on a Linux machine connected to your inverter over USB and gives you:

- a **live web dashboard** with 2-second updates
- **night tariff automation** (DST-aware, configurable priorities)
- **statistics** with daily, weekly, monthly, and yearly history
- **5 Grafana dashboards** for long-term analytics
- **Home Assistant integration** via MQTT auto-discovery
- **Android app** with home screen widget
- **user management** with roles and protected write actions
- **HTTPS** support

---

## Quick Start (Step by Step)

### What You Need

| Item | Details |
|------|---------|
| **Linux machine** | Ubuntu 20.04+, Debian 11+, Raspberry Pi OS, or any Linux with Docker support. A small PC, mini-PC, or Raspberry Pi 4+ works great. |
| **Inverter** | Any Voltronic/EASUN hybrid inverter with a USB port (USB HID device ID `0665:5161`). |
| **USB cable** | Standard USB-A to USB-B cable (the same type used for printers). Connect the inverter's USB port to your Linux machine. |
| **Network** | Your Linux machine and your phone/laptop must be on the same local network (Wi-Fi or Ethernet). |
| **Docker** | Docker Engine and Docker Compose must be installed (see Step 1). |

> **You do NOT need to install Python, Node.js, or any programming language.** Docker handles everything inside containers.

### Step 1 — Install Docker

If Docker is already installed, skip this step. Otherwise:

```bash
# Install Docker (works on Ubuntu, Debian, Raspberry Pi OS)
curl -fsSL https://get.docker.com | sh

# Let your user run Docker without sudo (log out and back in after this)
sudo usermod -aG docker $USER
```

Verify it works:

```bash
docker --version
docker compose version
```

You should see version numbers, not errors.

### Step 2 — Connect Your Inverter

1. Plug the USB cable from your inverter into the Linux machine.
2. Verify it is detected:

```bash
lsusb | grep 0665
```

You should see something like:

```
Bus 001 Device 004: ID 0665:5161 Cypress Semiconductor USB to Serial
```

If you see nothing, check the cable and inverter USB port.

### Step 3 — Download Lumitrace

```bash
cd ~
git clone <your-repo-url> volmon-work
cd volmon-work
```

Or if you received the project as a ZIP file:

```bash
cd ~
unzip lumitrace.zip -d volmon-work
cd volmon-work
```

### Step 4 — Start Everything

```bash
chmod +x scripts/start-platform.sh
./scripts/start-platform.sh --start
```

**What happens automatically on first run:**

- Creates a `.env` file with a random admin password and PIN
- Prints your login credentials to the terminal — **write them down!**
- Builds the Docker containers (takes 2–5 minutes the first time)
- Starts 4 services: Lumitrace, Mosquitto (MQTT), Prometheus, Grafana

If you miss the credentials, find them in:

```bash
cat ~/volmon-work/.env
```

Look for these lines:

```
AXPERT_BOOTSTRAP_ADMIN_USERNAME=admin
AXPERT_BOOTSTRAP_ADMIN_PASSWORD=<your-password>
AXPERT_BOOTSTRAP_ADMIN_PIN=<your-pin>
```

### Step 5 — Open the Dashboard

From any device on your network, open a browser and go to:

```
http://<your-linux-ip>:8000
```

For example: `http://192.168.1.50:8000`

> **Don't know your Linux machine's IP?** Run `hostname -I` on the Linux machine.

Log in with:

- **Username:** `admin`
- **Password:** the password from `.env` (Step 4)

You should see the live dashboard with real-time inverter data.

### Step 6 — Install the Android App (Optional)

A pre-built APK is included in the repository:

[`Lumitrace.apk`](Lumitrace.apk)

1. Transfer the APK to your phone (USB, email, or file share)
2. Open it and tap **Install** (you may need to allow "Install from unknown sources")
3. Open the app — it will ask for your server URL
4. Enter: `http://<your-linux-ip>:8000` (or `https://<your-linux-ip>:8443` if HTTPS is enabled)
5. Tap **Test Connection** — it should report success
6. Enter your username and password, tap **Test Login** — it should report success
7. Tap **Save**

The app also has a **home screen widget** that shows PV power, load, battery SOC, and grid power at a glance. Long-press your home screen → Widgets → Lumitrace.

---

## Stopping and Restarting

**Stop:**

```bash
cd ~/volmon-work
./scripts/start-platform.sh --stop
```

**Restart (after config change):**

```bash
cd ~/volmon-work
./scripts/start-platform.sh --start
```

**Check status:**

```bash
cd ~/volmon-work
./scripts/start-platform.sh --status
```

**View logs:**

```bash
cd ~/volmon-work
docker compose logs -f
```

---

## Android App

A pre-built APK is included in the repository root:

[`Lumitrace.apk`](Lumitrace.apk)

The Android source project lives in [`android-app`](android-app).

Features:

- Android 10 and newer
- Local HTTP/HTTPS dashboard access from phone
- Dedicated server settings screen with connection test
- File picker support for TLS certificate upload
- Auto-login with saved credentials
- Home screen widget (PV power, load, battery SOC, grid power)
- Durable WebView session cookies with manual "Clear Session" control
- Hardware back button navigates within WebView before exiting app

---

## Dashboard Pages

The web UI has five pages:

| Page | What it shows |
|------|---------------|
| **Dashboard** | Live power, battery SOC ring with time-to-empty/full estimate, PV1 + PV2 monitoring, warnings, system overview, night tariff automation |
| **Statistics** | Daily / weekly / monthly / yearly energy totals and grouped history tables |
| **Admin** | User management, protected commands, LED status, audit feed, polling interval, TLS / HTTPS |
| **BMS** | Battery profile, top-balance template, CAN interface configuration, live battery summary |
| **Audit** | Searchable log with timestamps, actors, actions, and status |

The dashboard is inspired by the Solar Assistant layout style, but built locally for your Voltronic/EASUN setup.

The web UI uses a compact density profile so cards, charts, tables, forms, and navigation stay readable without taking over the whole screen.
Dashboard energy total cards show today's totals since local midnight, not a rolling 24-hour window.

---

## Grafana And Prometheus

The stack includes **Prometheus** (port `9090`) for time-series collection and **Grafana** (port `3001`) for dashboards. Prometheus scrapes the backend every 2 seconds.

Five pre-provisioned dashboards are included:

| Dashboard | What it shows |
|-----------|---------------|
| **Solar Overview — Live** | PV total/PV1/PV2, load, grid, battery SOC, temperature, live power-flow trends |
| **Battery Analytics** | SOC gauge, voltage, charge/discharge current and power, SCC/bus voltage trends |
| **Energy Totals & History** | Lifetime energy counters, solar coverage/self-sufficiency ratios, daily charts |
| **System Efficiency & Economics** | Power factor, load utilization, inverter efficiency gauges, energy source mix donut, battery round-trip |
| **Grid Interaction & Power Quality** | Grid voltage/frequency stability, online/offline indicator, stacked power sources, system health row |

All dashboards have navigation links between them.

### Accessing Grafana

Grafana is accessible through the platform (same session). Sign in first, then open:

```
http://<your-linux-ip>:8000/grafana/
```

Or with HTTPS:

```
https://<your-linux-ip>:8443/grafana/
```

The startup script creates Grafana admin credentials in `.env` if missing:

```bash
GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=<generated>
```

---

## Home Assistant MQTT

Home Assistant integration is built in via MQTT auto-discovery. A local Mosquitto broker runs on port `1883` inside the Docker stack.

**What gets published:**

- Live inverter sensors (power, voltage, current, temperature)
- Diagnostic entities (mode, firmware)
- Binary sensors (stale data, warnings)
- Lifetime energy counters (PV, load, grid, battery charge/discharge)
- Optional `select` entities for inverter settings

### Quick Setup

1. In Home Assistant, add an MQTT integration pointing to your Linux machine's IP on port `1883`.
2. The `Lumitrace` device will appear automatically.

### MQTT Configuration

Settings are in `~/volmon-work/.env` (auto-created on first run):

```bash
AXPERT_MQTT_ENABLED=true
AXPERT_MQTT_HOST=mosquitto
AXPERT_MQTT_PORT=1883
AXPERT_MQTT_USERNAME=axpert
AXPERT_MQTT_PASSWORD=<generated>
AXPERT_MQTT_PREFIX=axpert_platform
AXPERT_MQTT_CLIENT_ID=lumitrace
AXPERT_MQTT_DEVICE_NAME=Lumitrace
AXPERT_MQTT_DISCOVERY_ENABLED=true
AXPERT_MQTT_DISCOVERY_PREFIX=homeassistant
AXPERT_MQTT_ENABLE_COMMANDS=false
```

`scripts/start-platform.sh --start` creates missing MQTT credentials and rewrites `data/mosquitto-config/passwd` from the saved Admin MQTT settings or `.env` on every start. This keeps the backend client and local Mosquitto broker in sync after credential changes.

Set `AXPERT_MQTT_ENABLE_COMMANDS=true` if you want Home Assistant to change inverter settings. Leave `false` for monitoring only.

You can also change MQTT credentials from the web Admin page under `System Settings → Broker & Discovery`.

---

## Security Model

All endpoints require authentication. No anonymous access.

| Role | Can do |
|------|--------|
| **viewer** | Read monitoring data only |
| **operator** | Read + send inverter commands (requires PIN/password confirmation) |
| **admin** | Everything + user management, TLS, audit, polling config |

**Important:**

- Change the default admin password immediately after first login
- Do not expose the system directly to the internet — use it on your LAN only
- Every write action requires a second confirmation (PIN or password)
- Unsupported commands are blocked by an allowlist

---

## Night Tariff Automation

Located on the Dashboard page under `Automation → Night Tariff Grid Charging`.

Features:

- DST-aware scheduling for `Europe/Sofia` (summer/winter time)
- Configurable summer and winter trigger times
- Configurable output source priority (POP) and charger source priority (PCP) for night and morning
- Configurable night-only AC charging current selector (10-150A, MUCHGC in 10A steps)
- Automatic revert to Solar Battery Utility output + Solar only charging (POP02 + PCP03) when disabled
- Morning revert does not change AC charging current; the selected night value remains in effect until you change it
- Persistent execution log with ACK/NAK status per command

---

## Licensing

Lumitrace includes optional Ed25519 digital licence verification for project-issued licence files.

- Licences are cryptographically signed — they cannot be forged, modified, or transferred without detection
- The backend contains **only the public key** for verification
- Licence generation is handled by a separate private repository ([volmon-licensing](https://gitea.localdomain:3333/madh/volmon-licensing))
- Users can upload a `.json` licence file via **Admin → Licence → Install Licence**
- A licence is **not required** for normal local operation. The dashboard, API, MQTT publishing, and Home Assistant discovery continue to work when no licence is installed.
- The repository source code permissions are governed by the [LICENSE](LICENSE) file.

### Licence Types

| Type | Purpose |
|------|--------|
| `personal` | Single user, 1 inverter |
| `community` | Shared setup, multiple inverters |
| `contributor` | Project contributors |

### Licence Status

The current licence status is visible on:
- The Admin page (Licence section)
- `GET /api/v1/license/status`
- System status response (`license` field)

---

## HTTPS / TLS

You can enable HTTPS from the Admin page:

1. **Generate a self-signed certificate** — click "Generate" in the TLS section
2. **Or import your own** — upload `.crt` and `.key` files
3. **Restart the stack** — `./scripts/start-platform.sh --start`
4. Access via: `https://<your-linux-ip>:8443`

Both HTTP (`8000`) and HTTPS (`8443`) ports are mapped by Docker.

---

## Update Interval

The default polling interval is **2 seconds**. An admin can change it from:

- The quick selector at the top of the dashboard
- The admin system settings section

Range: 1–60 seconds.

---

## Battery And BMS

The BMS page lets you store battery configuration:

- Battery total Ah, cell count, chemistry
- Top/bottom balance voltage targets
- Pack float, absorb, and cutoff targets
- Max charge and discharge current
- CAN interface settings (interface name, baud rate, protocol)
- Bluetooth LE device discovery for battery monitoring

> Direct BMS frame decoding is not yet implemented. Current battery values come from inverter polling.

### Bluetooth Host Requirements

For Bluetooth scanning from the backend container:

- Host Linux must expose a working BlueZ adapter (e.g. `hci0`)
- Docker must allow backend access to `/var/run/dbus` and network capabilities
- Scans are initiated from the BMS page and run on the host adapter

---

## Ready-To-Use Commands

The Admin page includes quick buttons for common Voltronic commands:

| Category | Commands |
|----------|----------|
| AC input range | `PGR00`, `PGR01` |
| Output source priority | `POP00` (Utility Solar Battery), `POP01` (Solar Utility Battery), `POP02` (Solar Battery Utility) |
| Charger source priority | `PCP00`, `PCP01`, `PCP02`, `PCP03` |
| Battery type | `PBT00`–`PBT08` (AGM, Flooded, User, Pylon, Weco, Soltaro, BAK, LG Resu, BYD) |

A raw command field is also available for manual commands.

---

## First-Run Credentials

On the first run, `scripts/start-platform.sh` creates `.env` with:

- Admin username
- Random admin password
- Random action PIN

They are printed to the terminal and saved in `~/volmon-work/.env`.

---

## Change Password Or PIN

From the Admin page → Account Security card:

- Change login password
- Change action PIN
- Rotate both at once

Authenticate the change using your current password or PIN.

---

## Current Project Layout

```
axpert_platform/core      — USB communication, protocol handling, parsing
axpert_platform/backend   — API, polling, storage, auth, MQTT, TLS, licensing, web UI
android-app               — Android app source (Kotlin)
grafana/dashboards        — Pre-provisioned Grafana dashboard JSON files
prometheus                — Prometheus scrape configuration
mosquitto                 — Mosquitto broker configuration
scripts/start-platform.sh — Recommended startup entrypoint
tools/                    — Testing and live-debug helpers
docs/                     — Entity mapping and migration notes
Lumitrace.apk             — Pre-built Android app
```

---

## Useful Commands

```bash
# Parser tests
python -m unittest tests.test_parser

# Backend smoke test
python tools/smoke_backend.py

# Live inverter snapshot
python tools/read_snapshot.py
```

---

## Deployment Safety

When updating code on a running system:

- Do **not** delete or recreate the SQLite database (stores users and solar statistics)
- Do **not** wipe historical data unless explicitly intended
- Normal code updates are safe — rebuild and restart

---

## Reference Docs

- [Entity Mapping](docs/entity_mapping.md)
- [Solar Assistant Migration](docs/solar_assistant_migration.md)

---

## Changelog

### 2026-05-09

**Night Tariff Automation**

- Added `Night AC Charging Current` selector to Dashboard automation form (`10A` to `150A`)
- Night trigger now also sends `MUCHGCxxx` using the selected value
- Added backend validation for range (`10-150`) and `10A` step increments
- AC charging current is intentionally not modified during morning revert
- Added unit tests covering command behavior and validation

### 2026-04-23

**Dashboard Daily Totals**

- Dashboard energy totals now reset at local midnight using the configured automation timezone, defaulting to `Europe/Sofia`
- Main dashboard total cards now read `Today since 00:00` instead of `Last 24 hours`
- The rolling `hours=24` totals API remains available for callers that explicitly need a moving window

**Compact Web UI**

- Reduced the default web UI density so fonts, cards, panels, charts, buttons, forms, and tables use less screen space
- Tightened dashboard, statistics, admin, BMS, and audit page spacing for a less overwhelming layout
- Kept the same visual theme and page structure while making the interface easier to scan on desktop and mobile

### 2026-04-21

**TLS Certificate Import Fix**

- Fixed `Internal Server Error` when importing TLS certificate and key files
- Root cause: response model declared `dict[str, str]` but returned `bool` and `int` values, causing FastAPI `ResponseValidationError`
- Both `tls_generate` and `tls_import` endpoints fixed
- Added `try/except` error handling — returns HTTP 400 with descriptive message instead of 500
- `import_material()` now strips BOM/whitespace from PEM content, validates non-empty files, sets `chmod 600` on private key

**Android Fixes**

- Fixed file picker not opening when selecting certificate files for upload
- Added `WebChromeClient` with `onShowFileChooser()` and `ActivityResultLauncher` for `<input type="file">` support
- Fixed "Test Connection" returning 401 — now hits root URL (no auth required)
- Removed `isConnectionVerified` initial gate — saved URLs enable buttons immediately

**New Grafana Dashboards**

- Added **System Efficiency & Economics** dashboard — power factor gauge, load utilization, solar coverage, inverter efficiency, active/apparent/reactive power trends, energy source mix donut, battery round-trip efficiency
- Added **Grid Interaction & Power Quality** dashboard — voltage/frequency stability with threshold bands, grid online/offline indicator, stacked power source chart, DC bus voltage, system health status row
- All five dashboards now include navigation links to each other

**Night Tariff Automation**

- Added `Night Tariff Grid Charging` section to Dashboard
- DST-aware scheduling for `Europe/Sofia` (summer/winter)
- Configurable trigger times, output/charger priorities
- Morning revert with configurable priorities
- Persistent execution log with ACK/NAK per command
- Auto-revert to Solar Battery Utility output + Solar only charging (POP02 + PCP03) when disabled

**Statistics**

- Added `1 day` option in the daily filter
- Daily period now defaults to `1 day`

### 2026-04-20

**Dual PV String Support**

- QPIGS2 command polled alongside QPIGS for inverters with two PV inputs
- PV1 and PV2 tracked separately; `pv_total_power` combines both
- Retry logic (up to 3) handles USB HID frame-drop on QPIGS2

**Dashboard**

- PV1/PV2 current cards, battery time-to-empty/full estimates
- Human-readable labels for priorities, AC input range, machine type
- Light theme fully supported

**Admin**

- LED status card with effect/color info
- Battery type dropdown with all supported types

**Android**

- Hardware back button navigates WebView history before exiting

**Grafana**

- Overview dashboard tracks PV Total, PV1, PV2 separately
- Energy history uses `pv_total_power` for accurate solar production

### 2026-04-17

**Android**

- WebView reloads on resume so live data is always fresh
- Better mobile viewport/zoom behavior

**Web Dashboard**

- Compact cards for laptop/mobile screens
- Battery charge/discharge power in watts
- Live trend graph with grid lines and quick filters
- Energy-series filtering (all, solar/load, battery-only, grid-only)
- Theme switcher with 7 modes (Auto, Dark, White, Cool Neon, Ember, Forest, Midnight)
- Solar-themed artwork for modern visual style

### 2026-04-22

**Live Trend Chart Enhancements**

- Added Y-axis watt scale labels (0 / 25% / 50% / 75% / max with k formatting)
- Added X-axis time labels (HH:MM from `collected_at`)
- Added "W" unit indicator at top-left of chart
- Added legend below chart with live watt values that update every poll cycle
- Added battery charge power series (`battery_charge_power`) alongside existing discharge
- "Battery only" filter now shows both charge and discharge
- New `--batt-charge` CSS colour across all 7 themes

**Licensing Module**

- Ed25519 digital licence verification integrated into backend
- Public-key-only verification — private key and generator in separate `volmon-licensing` repository
- New `license.py` module with `LicenseManager` class
- Admin UI: licence status display, file upload for installation, licence removal
- API endpoints: `GET /api/v1/license/status`, `POST /api/v1/license/install`, `DELETE /api/v1/license`
- Licence status included in system status response
- Missing licences are informational only and do not block runtime access

**Prometheus Metrics Endpoint**

- Added `GET /metrics` endpoint for Prometheus scraping
- Fixed `AppMetrics` initialisation and `PollingService` constructor

**Android**

- Fixed SSL certificate trust for user-installed CAs (home CA now trusted without prompt)
- Added `network_security_config.xml` trusting both system and user certificate stores
- Fixed widget lifecycle: switched from `thread{}` in `onUpdate()` to `goAsync()` in `onReceive()`
- Widget SSL now uses proper system+user trust store instead of trust-all
