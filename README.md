# Lumitrace

> **⚠️ DISCLAIMER — PLEASE READ BEFORE USE**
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

Lumitrace is a local inverter monitoring system for Voltronic and EASUN-style hybrid inverters.

It is designed to run on your local Linux machine, talk to the inverter over USB, and give you:

- a local web dashboard with 2-second live updates
- built-in night tariff automation with configurable output and charger priorities, DST-aware scheduling (summer/winter), morning revert, and persistent execution log
- a separate statistics page with daily, weekly, monthly, and yearly filters
- a separate admin page for user management, HTTPS, audit logs, and protected controls
- a separate BMS page for CAN configuration and battery-profile planning
- ready-to-use Voltronic command presets for common inverter changes
- full Home Assistant MQTT discovery for sensors, diagnostics, lifetime energy totals, and optional select controls
- admin-panel management for the MQTT broker username, password, and discovery settings
- Prometheus collection and a pre-provisioned Grafana dashboard for long-term observability
- local user management with roles
- HTTPS support on port `8443`
- historical data and statistics
- Home Assistant integration over MQTT
- protected write actions for inverter settings

## What Is Protected Right Now

Yes, the API already protects inverter setting changes from unauthorized users.

Current protection model:

- all API endpoints require authentication — no anonymous access
- authenticated `viewer` users can only read monitoring data
- only `operator` and `admin` users can access write-command endpoints
- WebSocket live data feed requires an authenticated session
- every write action also requires a second confirmation secret:
  - action PIN, or
  - account password
- unsupported commands are blocked by an allowlist
- admin-only endpoints are separated for:
  - user management
  - TLS management
  - audit access
  - polling interval configuration
  - password and action PIN rotation

## Important Security Notes

The current build is protected for local-network use, but it is not yet fully hardened for public internet exposure.

That means:

- do not expose it directly to the internet yet
- use it only on your LAN for now
- change the bootstrap admin credentials immediately
- leave MQTT command topics disabled unless you want Home Assistant to change inverter settings

## Home Assistant MQTT

Home Assistant support is now built into the backend through MQTT discovery.

The Docker stack now also includes a local Mosquitto broker on port `1883`, so discovery works out of the box on `volmon`.

You can now rotate the MQTT username and password from the Admin page under `System Settings -> Broker & Discovery`.

For the built-in local Mosquitto broker, changing the MQTT username or password from the Admin page saves the new credentials immediately and asks for a stack restart so the broker can reload them cleanly.

What gets published:

- live inverter sensors
- diagnostic entities
- stale and warning binary sensors
- lifetime energy counters for PV, load, grid import, battery charge, and battery discharge
- optional Home Assistant `select` entities for safe inverter settings

Important:

- the backend still owns the USB inverter connection
- Home Assistant talks only to MQTT
- write control from Home Assistant is off by default

### MQTT Environment Variables

These are stored in `/root/volmon-work/.env` and auto-created by `scripts/start-platform.sh`:

```bash
AXPERT_MQTT_ENABLED=true
AXPERT_MQTT_HOST=mosquitto
AXPERT_MQTT_PORT=1883
AXPERT_MQTT_USERNAME=
AXPERT_MQTT_PASSWORD=
AXPERT_MQTT_PREFIX=axpert_platform
AXPERT_MQTT_CLIENT_ID=lumitrace
AXPERT_MQTT_DEVICE_NAME=Lumitrace
AXPERT_MQTT_DISCOVERY_ENABLED=true
AXPERT_MQTT_DISCOVERY_PREFIX=homeassistant
AXPERT_MQTT_ENABLE_COMMANDS=false
```

If you want Home Assistant to be able to change dropdown-backed inverter settings such as battery type or source priority, set:

```bash
AXPERT_MQTT_ENABLE_COMMANDS=true
```

Leave that disabled if you only want monitoring.

Use the same MQTT username and password from `/root/volmon-work/.env` when adding the broker in Home Assistant.

### Home Assistant Pairing

1. Make sure your MQTT broker is already configured in Home Assistant.
2. Set the MQTT variables in `/root/volmon-work/.env`.
3. Restart the stack:

```bash
cd /root/volmon-work
./scripts/start-platform.sh --start
```

4. In Home Assistant, look for the `Lumitrace` device under MQTT-discovered devices.

The discovered entities include live power, voltage, current, battery, inverter mode, warnings, stale state, and total energy counters.

## Grafana And Prometheus

The stack now includes:

- `Prometheus` on port `9090` for time-series collection
- `Grafana` on port `3001` for dashboards

Prometheus scrapes the backend every `2 seconds` from the `/metrics` endpoint, so Grafana can show live and historical charts without depending only on the app database.

Five pre-provisioned dashboards are included:

1. **Solar Overview — Live** — real-time stat panels for PV total/PV1/PV2, load, grid, battery SOC, temperature; live power-flow and battery trend charts; backend state indicators
2. **Battery Analytics** — SOC gauge, voltage, charge/discharge current and power, SCC/bus voltage, SOC and current trends over time
3. **Energy Totals & History** — lifetime PV/load/grid/battery energy counters, solar coverage and self-sufficiency ratios, daily production/consumption increase charts, stacked power comparison
4. **System Efficiency & Economics** — power factor / load utilization / solar coverage / inverter efficiency gauges, active vs apparent vs reactive power trends, solar coverage ratio over time, energy source mix donut chart, battery round-trip efficiency, temperature-vs-load correlation, SOC-vs-PV overlay
5. **Grid Interaction & Power Quality** — grid voltage/frequency stat panels with threshold coloring, grid online/offline indicator, voltage and frequency stability charts with dashed threshold bands, AC output vs grid voltage/frequency comparison, grid power import bars, stacked power source chart (PV + battery + grid vs load), DC bus voltage, SCC voltage, system health status row (backend / stale / MQTT / warnings / poll success & failures)

All dashboards include navigation links to each other for quick switching.

The built-in Statistics page now also includes direct links to Grafana and Prometheus.

### Grafana Access

Grafana is exposed through the platform backend so it uses the same browser session as the rest of the app. Sign in to the platform first, then open:

```text
http://<server-ip>:8000/grafana/
```

If HTTPS is enabled, use:

```text
https://<server-ip>:8443/grafana/
```

The startup script still creates Grafana admin credentials in `.env` if they are missing:

```bash
GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=<generated>
```

The pre-provisioned dashboards are:

- `Solar Overview — Live`
- `Battery Analytics`
- `Energy Totals & History`
- `System Efficiency & Economics`
- `Grid Interaction & Power Quality`

## Why The Old Startup Failed

The old Docker setup was wrong for this project.

The backend uses `pyusb/libusb`, so the container needs access to:

```text
/dev/bus/usb
```

It does **not** need only `/dev/hidraw0`.

That is why Docker failed with:

```text
error gathering device information while adding custom device "/dev/hidraw0"
```

This is now fixed.

The container also runs with elevated USB device access so it can open and talk to the inverter reliably from inside Docker.

## Easiest Start

On the Linux machine where the inverter is connected:

```bash
cd /root/volmon-work
chmod +x scripts/start-platform.sh
./scripts/start-platform.sh --start
```

## What The Startup Script Does

The script now:

- checks Docker and Docker Compose
- creates `data/` and `data/tls/`
- creates a `.env` file on first run
- generates a random admin password and action PIN on first run
- checks whether the inverter USB device `0665:5161` is visible
- starts the stack with `--start`
- stops the stack with `--stop`
- shows current container state with `--status`

## Update Interval

The backend now defaults to a `2 second` polling interval.

An admin user can change the polling interval from the web interface.

There are now two places to do it:

- the quick selector at the top of the dashboard
- the admin system settings section

Supported range:

- minimum: `1` second
- maximum: `60` seconds

## Dashboard Pages

The web UI now has five main pages:

- `Dashboard`
  live power, battery SOC ring with time-to-empty/full estimate, PV1 + PV2 string monitoring, warnings, system overview, `Automation -> Night Tariff Grid Charging` with persistent execution log
- `Statistics`
  daily / weekly / monthly / yearly totals and grouped history tables
- `Admin`
  users, protected commands, LED status, audit feed, polling interval, TLS / HTTPS
- `BMS`
  battery profile, top-balance template, CAN interface configuration, live battery summary
- `Audit`
  searchable audit log with timestamps, actors, actions, and status

The dashboard is inspired by the Solar Assistant layout style, but built locally for your Voltronic/EASUN setup.

## Latest Improvements (2026-04-21)

### TLS Certificate Import Fix

- fixed `Internal Server Error` when importing TLS certificate and key files
- root cause: response model declared `dict[str, str]` but returned `bool` and `int` values (`restart_required: True`, `https_port: 8443`), causing FastAPI `ResponseValidationError`
- both `tls_generate` and `tls_import` endpoints are now fixed
- added `try/except` error handling — returns HTTP 400 with descriptive message instead of 500
- `import_material()` now strips BOM/whitespace from PEM content, validates non-empty files, and sets `chmod 600` on the private key

### Android File Picker

- fixed file picker not opening when selecting certificate files for upload in the Android app
- added `WebChromeClient` with `onShowFileChooser()` override and `ActivityResultLauncher` for proper `<input type="file">` support
- handles single and multi-file selection, plus cancellation

### Android Test Connection Fix

- fixed "Test Connection" returning 401 because it was hitting an authenticated endpoint
- test connection now hits the root URL which serves the login page (no auth required)
- removed the `isConnectionVerified` initial gate — saved URLs enable login/save buttons immediately

### New Grafana Dashboards

- added **System Efficiency & Economics** dashboard — power factor gauge, load utilization, solar coverage ratio, inverter efficiency, active/apparent/reactive power trends, energy source mix pie chart, battery round-trip efficiency, temperature-vs-load correlation
- added **Grid Interaction & Power Quality** dashboard — grid voltage/frequency stability with threshold bands, grid online/offline indicator, stacked power source chart, DC bus voltage, SCC voltage, full system health status row
- all five dashboards now include navigation links to each other

### Night Tariff Automation (Dashboard)

- added `Night Tariff Grid Charging` section to the Dashboard
- DST-aware scheduling for `Europe/Sofia` (summer/winter time)
- configurable summer and winter trigger times
- configurable night output source priority and charger source priority (POP/PCP)
- configurable morning revert output and charger priorities
- disabling the automation automatically reverts to Solar first (POP01 + PCP03)
- persistent execution log with ACK/NAK status per command (survives page refresh)
- current configuration status display with human-readable labels (e.g. "Utility First (POP00)")
- save confirmation auto-hides after 8 seconds

### Statistics

- added `1 day` option in the daily filter
- `Daily` period now defaults to `1 day`

## UX Improvements (2026-04-20)

### Dual PV String Support

- QPIGS2 command is polled alongside QPIGS for inverters with two PV input strings
- PV1 and PV2 voltage, current, and power are tracked separately
- `pv_total_power` combines both strings for accurate energy accounting
- retry logic (up to 3 attempts) handles USB HID frame-drop on QPIGS2
- grid power formula uses total PV to avoid false grid readings

### Dashboard

- PV1 and PV2 current cards added to the summary grid
- battery panel shows time-to-empty (discharging) or time-to-full (charging) estimate
- system overview shows human-readable labels for output priority, charger priority, AC input range, and machine type
- all API endpoints require authentication — no anonymous access
- light theme fully supported with proper card and panel backgrounds

### Admin

- LED status card shows enable/disable, effect (Breathing / Solid / Right Scrolling), color preset, and RGB swatches
- battery type dropdown includes all supported types (AGM, Flooded, User, Pylon, Weco, Soltaro, BAK, LG Resu, BYD)
- LED reads are recorded in the audit log

### Android App

- hardware back button navigates within WebView history before exiting

### Grafana

- overview dashboard tracks PV Total, PV1, and PV2 power separately
- energy-history dashboard uses `pv_total_power` for accurate solar production

## Earlier UX Improvements (2026-04-17)

### Android App

- when the app returns from background/minimized state, the WebView now reloads so live data resumes instead of staying stale
- mobile readability was improved with better WebView viewport/zoom behavior and a more compact top control strip
- certificate warning and session behavior remain unchanged (still explicit and local-network safe)

### Web Dashboard + Statistics

- dashboard cards and field boxes were compacted for easier reading on laptop/mobile screens
- battery panel now includes battery charge and discharge power in watts (computed fallback when direct power metric is not provided)
- alert popup panel was tuned for small screens (bounded height + scroll + better positioning)
- live trend graph now has visible grid lines and quick filters for history window and flow group
- statistics page now includes energy-series filtering (all, solar/load, battery-only, grid-only)
- added built-in theme switcher with seven modes:
  - Automatic (system-based)
  - Dark
  - White
  - Cool Neon
  - Ember (warm amber/orange)
  - Forest (green-tinted)
  - Midnight (deep blue)
- added integrated solar-themed artwork for a cleaner, modern visual style

## Deployment Safety (Do Not Reset Data)

When syncing/updating on `volmon`, preserve production data by default:

- do **not** delete or recreate the SQLite database that stores users/credentials
- do **not** wipe or rotate historical solar statistics data unless explicitly requested
- normal code/static-file updates should be deployed without destructive DB operations

## Battery And BMS

You can now store:

- battery total Ah
- cell count
- chemistry
- top-balance and bottom-balance cell voltage targets
- pack float, absorb, and cutoff targets
- max charge and discharge current
- battery notes and commissioning notes

The BMS page stores transport communication settings such as:

- interface name like `can0`
- baud rate
- Bluetooth adapter/address selection
- protocol label
- node count
- poll interval

Important:

- the BMS page is real and usable for configuration and planning now
- current live battery values still come from inverter polling
- direct BMS frame decoding is not implemented yet in this build
- host-side Bluetooth LE discovery is available for selecting a candidate battery device
- when Bluetooth transport is selected, the backend now attempts live BLE polling and exposes decoded battery voltage/current/SOC when supported
- current BLE decoding support targets standard battery-level characteristics and initial JBD basic-info response parsing

### Bluetooth Host Requirements

For Bluetooth scanning from the backend container:

- host Linux must expose a working BlueZ adapter (for example `hci0`)
- Docker must allow backend access to `/var/run/dbus` and network capabilities
- scans are initiated from the BMS page and run on the host adapter, not on the Android app

## Ready-To-Use Commands

The control page includes ready-to-use presets for common Voltronic commands.

Current presets include:

- AC input range
  - `PGR00`
  - `PGR01`
- output source priority
  - `POP00`
  - `POP01`
  - `POP02`
- charger source priority
  - `PCP00`
  - `PCP01`
  - `PCP02`
  - `PCP03`
- battery type
  - `PBT00` — AGM
  - `PBT01` — Flooded
  - `PBT02` — User / Lithium custom
  - `PBT03` — Pylon
  - `PBT04` — Weco
  - `PBT05` — Soltaro
  - `PBT06` — BAK
  - `PBT07` — LG Resu
  - `PBT08` — BYD

These are exposed as quick buttons in the dashboard and can still be sent manually with the raw command field.

## First-Run Credentials

On the first run, the script creates `.env` automatically and prints:

- admin username
- admin password
- admin action PIN

They are also saved in:

```bash
/root/volmon-work/.env
```

If `.env` already exists, the script will keep using it.

## Open The Dashboard

From another machine on your LAN:

```text
http://<server-ip>:8000
```

From the local machine:

```text
http://localhost:8000
```

If TLS certificates have been generated or imported and the stack has been restarted, HTTPS is served on:

```text
https://<server-ip>:8443
```

The Docker stack maps both:

- `8000` for HTTP
- `8443` for HTTPS

Important:

- generating or importing certificates prepares HTTPS material
- the application must be restarted once so the HTTPS listener comes up on `8443`
- after restart, use `https://<server-ip>:8443`

## Change Password Or PIN

The Admin page now includes an account security card where a signed-in user can:

- change the login password
- change the action PIN
- rotate both in one step

You can authenticate that change using your current password or your current action PIN.

## Stop The Stack

```bash
cd /root/volmon-work
./scripts/start-platform.sh --stop
```

## Show Status

```bash
cd /root/volmon-work
./scripts/start-platform.sh --status
```

## Watch Logs

```bash
cd /root/volmon-work
docker compose logs -f
```

## Current Project Layout

- `axpert_platform/core`
  USB communication, protocol handling, parsing
- `axpert_platform/backend`
  API, polling, storage, auth, MQTT, TLS, web UI
- `custom_components/axpert_inverter`
  original upstream Home Assistant integration kept for reference
- `android-app`
  Android shell app project
- `scripts/start-platform.sh`
  recommended startup entrypoint
- `tools/`
  testing and live-debug helpers

## What Has Been Tested

Tested on your `volmon` host with the real inverter connected.

Verified:

- USB device is visible as `0665:5161`
- Linux exposes the inverter through the HID/USB stack
- parser tests pass
- backend smoke test passes in a Python virtual environment
- live snapshot read works against the actual inverter
- Dockerized live polling works from inside the container

## Useful Commands

Parser tests:

```bash
python -m unittest tests.test_parser
```

Backend smoke test:

```bash
python tools/smoke_backend.py
```

Live inverter snapshot:

```bash
python tools/read_snapshot.py
```

## Home Assistant

The long-term direction is backend-driven MQTT discovery.

Current field mapping notes:

[`docs/entity_mapping.md`](docs/entity_mapping.md)

## Solar Assistant Reference

I also added a migration and parity note based on the extracted Solar Assistant image:

[`docs/solar_assistant_migration.md`](docs/solar_assistant_migration.md)

## Android App

A pre-built APK is included in the repository root:

[`Lumitrace.apk`](Lumitrace.apk)

The Android source project lives in:

[`android-app`](android-app)

Current target:

- Android 10 and newer
- local HTTPS/web dashboard access from phone
- dedicated in-app server settings screen
- test connection works without authentication
- file picker support for certificate upload
- durable WebView session cookies with manual "Clear Session" control
- hardware back button navigates within WebView before exiting app
