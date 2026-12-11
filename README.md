# Lumitrace

> **DISCLAIMER — PLEASE READ BEFORE USE**
>
> This software is **not developed, endorsed, sponsored, or supported by**
> Voltronic Power Technology Corp., EASUN Power, or any other inverter
> manufacturer or original equipment vendor. Trademarks and product names
> belong to their respective owners and are used for identification only.
>
> This software communicates directly with inverter hardware over USB using
> undocumented or reverse-engineered serial protocols. **Incorrect commands,
> improper configuration, or software defects may cause irreversible damage
> to your inverter, batteries, wiring, or connected equipment, and may result
> in fire, electric shock, property damage, personal injury, or death.**
>
> **Use at your own risk.**
>
> 1. This software is provided **"AS IS"**, without warranty of any kind,
>    under the [MIT license](LICENSE). See that file for the full warranty
>    disclaimer and limitation of liability. This notice does not modify
>    the MIT license or exclude any liability that cannot lawfully be excluded.
> 2. Operators are responsible for verifying commands, configuration, and
>    safe operating limits against their hardware, firmware, and installation.
>    Restrict write access to qualified operators. Do not copy settings from
>    another installation or leave unverified changes or automation unattended.
> 3. Do not bypass hardware or battery-management protections, or rely on
>    Lumitrace as a safety system. Stop using control features if readings
>    or behavior are unexpected. This software does not replace professional
>    installation or maintenance. Follow manufacturer instructions and local
>    electrical codes and regulations.
> 4. Use may affect your equipment warranty. Consult the manufacturer before
>    use. To the extent permitted by applicable law, operators are responsible
>    for harm they cause through misuse, negligence, unauthorized changes,
>    or failure to follow safety requirements. To that same extent, operators
>    agree to indemnify the authors and contributors against third-party
>    claims arising from that conduct.
>
> **Tested setup:** Lumitrace was developed and tested over USB with an
> **EASUN iSolar Twin 11 kW (SMW-11 kW)** hybrid inverter running firmware
> **78.11** and **78.91**. This does not imply vendor approval or guarantee
> compatibility with other models or firmware builds.
>
> **If you cannot follow these precautions, do not connect the software to live equipment.**

> **Security warning: private network or VPN only.** Lumitrace has not
> undergone an independent security audit or penetration test and may contain
> undiscovered vulnerabilities. **Do not expose Lumitrace or its supporting
> services to the public internet.** Use a trusted private network, or connect
> through a VPN for remote access. Do not forward the application's ports to
> the internet. See [SECURITY.md](SECURITY.md).

**Maintenance and support.** I maintain Lumitrace in my spare time. Bug
reports and feature requests are welcome as issues, but this repository
does not accept outside pull requests. I decide which changes to implement
and when, depending on my time and priorities. There is no promise of a
reply, fix, new feature, or release date.

**Development disclosure.** The original integration disclosed substantial
AI-generated code. Lumitrace also uses AI-assisted development.

[Български](README_BG.md) · [Changes](CHANGELOG.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Support via Revolut](https://revolut.me/alterziev) · [Support via PayPal](https://paypal.me/alterziev)

A local dashboard for Voltronic / Axpert-compatible solar inverters. Compare
two PV inputs, track battery discharge peaks and estimate grid costs on your
own server. The backend owns the USB connection. Your browser, Android phone,
Wear OS watch and Home Assistant use its data, not separate inverter drivers.

**Community Edition.** No activation, cloud account or license file required.
The deployment used for development is an EASUN iSolar Twin 11 kW (SMW-11 kW) over USB.
Other models may return different measurements or accept different settings.

## Screenshots

![Lumitrace live dashboard with PV1 and PV2, grid voltage, battery charge, and daily energy cards](docs/screenshots/dashboard.jpg)

The dashboard shows both PV inputs, live battery and grid readings, and
today's energy totals at a glance. See the [app gallery](docs/screenshots/README.md)
for the Energy Statistics and Battery History views. All screenshots use
synthetic demo data.

## Start on a trusted LAN

Use Linux with Bash, Docker Engine, Compose, Python 3 and direct USB access.
Give the backend exclusive use of the inverter. Do not also run the legacy
Home Assistant USB component. Review [security and network exposure](SECURITY.md)
first: the stack uses privileged host access and the Docker socket. Guest
monitoring and anonymous Grafana viewing are on by default.

From a **fresh checkout** of this repository, in the project directory:

```bash
./scripts/start-platform.sh --start
./scripts/start-platform.sh --status
```

1. On first start the script generates a private `.env` and prints the admin password and action PIN. Keep these private. Do not copy `.env.example` over a working configuration.
2. Open `https://<server-name>:8443`. Verify the generated certificate independently before trusting it. For your own certificate, use Admin > TLS, import the server chain and matching key, then restart. Never upload a CA signing key.
3. Sign in as `admin`, change the password and PIN, and check fresh readings. To disable guest monitoring set `AXPERT_ALLOW_GUEST_READ=false` in `.env` and rerun `--start`. Restrict access to the monitoring ports separately.
4. To stop the stack use `./scripts/start-platform.sh --stop`. Do not remove persistent storage.

## Explore the dashboard

| View | What to look for |
| --- | --- |
| Dashboard | PV1/PV2, grid availability, load, battery watts and daily imports |
| Statistics | Daily to yearly kWh, costs and estimated net savings; save your preferred filters per browser |
| Battery History | Charge and discharge energy, peak times, SOC, high-load periods and CSV export |
| Grafana at `/grafana/` | Compare voltage, current and watts on both MPPT inputs; correlate temperature with load |
| Admin and Audit | Users, HTTPS, MQTT, backup, device settings and action results |
| About | Local credits and notices, release information and an optional manual GitHub check |

[Monitoring and automation](docs/monitoring.md) · [Battery trends](docs/dashboard_battery_trends.md) · [Inverter settings](docs/admin_inverter_settings.md)

### Readings and history

- **Battery:** The dashboard shows charge, discharge, and net battery power in watts, even above 1,000 W. For example, 53.6 V × 13 A displays as 697 W. This estimate uses the inverter's reported current and voltage, not extra sensor precision. Battery DC power is separate from AC load; energy totals remain in kWh.
- **Statistics:** The default view is **Daily / last 1 day**. Pick a period, date range, metric, and series, then select **Save Defaults**. **Reset Defaults** returns to the one-day view. These preferences stay in your browser and never change recorded readings or tariffs.
- **Battery History:** This page loads separately from Statistics. Select a period, set a discharge threshold, and use **View day** to find peak loads and their timestamps. The day view provides native readings or grouped intervals that retain peaks, plus a discharge CSV export. Very large days use 10-second grouping with a notice.
- **Grid:** **Grid Imported** shows today's kWh by pricing period, including custom labels and unclassified imports. The availability badge uses fresh voltage readings; it does not indicate that the inverter is drawing grid power.

Electricity pricing in **Statistics** is independent of night charging.
Price changes apply going forward. Savings compare the estimated cost of
supplying the load from the grid with actual estimated import expense,
including electricity used for charging. Missing telemetry can reduce coverage.

**Check morning recovery settings even when scheduled charging is disabled.**
The service can still issue morning recovery commands. Verify manufacturer
limits before enabling controls. Weather gating sends the selected location
to the configured provider. Local collection does not require the Internet;
forecast requests, optional release checks and Chart.js charts loaded from
a CDN require external access. See [third-party notices](THIRD_PARTY_NOTICES.md).

Use the night charging card's **Help**, **Weather forecast settings**, and
**Execution log** for details without expanding everything at once.
Admins can apply a new AC charging current during a run with
**Apply charging current (no PIN)**. This does not start charging, change
source priorities, or override battery/BMS protection. Full schedule
changes and browser Start/Stop still require confirmation.

## Connect other clients

- **Home Assistant:** configure MQTT against the same broker as Lumitrace. The bundled broker listens on port 1883; use the generated MQTT credentials, not the web admin password. Discovery is enabled by default, commands are disabled. See [entity mapping](docs/entity_mapping.md).
- **Android 10+ / Wear OS (API 30+):** use the HTTPS address above. See [build, certificate and PowerShell watch instructions](android-app/README.md). Use signed [release assets](https://github.com/jivotnoto/volmon/releases) when available. Keep the same signing identity for updates.

For private testing, the [mobile APK preview tag](https://github.com/jivotnoto/volmon/tree/mobile-preview-0.1.3-0.2.2)
has the existing **Android 0.1.3** and **Wear OS 0.2.2** debug-signed builds
for signed-in collaborators. Use the watch APK for the watch, not the phone APK.
See [Install or update the watch from PowerShell](android-app/README.md#install-or-update-the-watch-from-powershell)
for the separate pairing and connection ports, certificate trust, and safe
in-place updates.

## Update without losing history

Use the existing installation directory, branch and remote. First check
`git status` and create and download an **Admin > Backup** archive.
Treat it as confidential. For a full filesystem copy including Grafana,
Prometheus and TLS, schedule downtime outside charging transitions.
Run the following one command at a time. If the archive fails, restart
the existing stack and resolve the backup failure before upgrading.

```bash
umask 077
mkdir -p ../lumitrace-backups
docker compose stop
tar -czf "../lumitrace-backups/site-$(date +%Y%m%d-%H%M%S).tar.gz" .env data
docker compose start
git pull --ff-only
./scripts/start-platform.sh --start
./scripts/start-platform.sh --status
```

Keep `.env` and the **entire** `data/` directory, including SQLite WAL
files. Never copy just a running database, extract a backup over live data,
or reset a divergent branch. A clean public snapshot has a different Git
history; do not pull it into an existing private checkout. Verify login,
HTTPS, fresh readings, history, MQTT and charging schedules after updating.
[Backup validation, restoration and emergency recovery](docs/backup_restore.md).

## Troubleshooting

- **Blank or stale readings:** check USB ownership, device mapping and the last poll time. Inspect `docker compose logs --tail=80 lumitrace` locally. Redact identifying details before sharing.
- **No charts:** check `docker compose ps`, Prometheus collection and browser access to the chart CDN.
- **HTTPS errors:** use a name included in the certificate and verify its expiry and trust chain. Do not disable certificate checks.

## Credits and license

Thank you to [ArnyminerZ and contributors](https://github.com/ArnyminerZ/ha-axpert-inverter)
for the original Home Assistant integration from which Lumitrace was derived.
[Credits and research references](ACKNOWLEDGEMENTS.md) · [MIT license](LICENSE).
Independent project, not endorsed by Easun, Voltronic Power or SolarAssistant.
Software cannot replace hardware protection or qualified electrical work.

## Support Lumitrace

If Lumitrace is useful to you, you can support its development and testing.
Support is optional and does not unlock features, require an account in
Lumitrace, or include paid support.

[Support via Revolut](https://revolut.me/alterziev) · [Support via PayPal](https://paypal.me/alterziev)

[Reporting a reproducible issue or contributing](CONTRIBUTING.md) helps too.
