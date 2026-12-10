# Lumitrace

[Български](README_BG.md) · [Changes](CHANGELOG.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

A local dashboard for Voltronic / Axpert-compatible solar inverters. Compare
two PV inputs, track battery discharge peaks and estimate grid costs on your
own server. The backend owns the USB connection. Your browser, Android phone,
Wear OS watch and Home Assistant use its data, not separate inverter drivers.

**Community Edition.** No activation, cloud account or license file required.
The deployment used for development is an Easun SMW 11 kW Twin over USB.
Other models may return different measurements or accept different settings.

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

## Connect other clients

- **Home Assistant:** configure MQTT against the same broker as Lumitrace. The bundled broker listens on port 1883; use the generated MQTT credentials, not the web admin password. Discovery is enabled by default, commands are disabled. See [entity mapping](docs/entity_mapping.md).
- **Android 10+ / Wear OS (API 30+):** use the HTTPS address above. See [build, certificate and PowerShell watch instructions](android-app/README.md). Use signed [release assets](https://github.com/jivotnoto/volmon/releases) when available. Keep the same signing identity for updates.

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
