# Lumitrace Backup Restore

Platform backup ZIP files contain the SQLite database, including users, password/PIN hashes,
settings, raw samples, statistics, audit history, and alerts. Depending on the selected backup
options, they can also contain TLS private keys, MQTT credentials, and a runtime
environment export. Store every archive as a secret. Community Edition
validates older archives but ignores any retired activation file. New
platform ZIPs omit that file. Emergency copies still preserve the full tree.

## Restore From The Admin Web Interface

Open **Admin -> Backup** and use one of these paths:

1. For a backup already shown in the table, click **Restore**.
2. For an archive stored on another computer, use **Upload & Validate Backup**, then select the newly verified archive.
3. Enter the admin PIN/password and type the exact confirmation shown by the form: `RESTORE <filename>`.
4. Confirm the final browser warning and keep the page open while the restore progress is shown.

Upload does not restore or replace data. It streams the ZIP into protected `data/backups/` storage
with a configured size limit and accepts it only after safe-path, manifest, size, SHA-256, schema,
and SQLite checks pass. Restore repeats all checks in a detached Docker worker, verifies there is
enough free disk space for the emergency archive, then stops the platform. A random status token
is kept only in browser session storage and sent in a request header, not in URLs or audit logs.

During restore, the browser may briefly report that the connection is interrupted. This is normal
while the Lumitrace container is stopped and started. On success, all old browser sessions are
invalidated, so log in with the admin credentials that existed when the selected backup was made.
If the health check fails, the worker restores the pre-restore emergency archive automatically.
The standard `docker-compose.yml` mounts the protected `restore-jobs/` status directory and Docker
socket required by this worker; `scripts/start-platform.sh --start` creates the directory with mode
`0700`.

## Validate Without Changing Data

Run this from the Lumitrace project directory on the server:

```bash
cd ~/lumitrace
./scripts/restore-platform-backup.sh --check \
  data/backups/lumitrace-backup-YYYYMMDDTHHMMSSZ-xxxxxxxx.zip
```

The check verifies safe ZIP paths, the manifest inventory, file sizes and SHA-256 hashes, the
required database schema, and `PRAGMA integrity_check`. It does not stop containers or modify
runtime files.

## Restore A Point-In-Time Backup

```bash
cd ~/lumitrace
./scripts/restore-platform-backup.sh --restore \
  data/backups/lumitrace-backup-YYYYMMDDTHHMMSSZ-xxxxxxxx.zip
```

Type `RESTORE` when prompted. The script then:

1. Fully validates and stages the backup before stopping Lumitrace.
2. Stops the Compose stack cleanly.
3. Creates a timestamped emergency archive of the current `.env` and complete `data/` tree under `../volmon-backups/` by default. Web restores use the host `restore-emergency/` directory.
4. Invalidates restored browser sessions, atomically replaces `data/axpert.db`, and restores selected TLS and MQTT files that exist in the ZIP.
5. Preserves the host `.env` and existing bulk Grafana/Prometheus storage.
6. Starts the stack and checks the HTTPS/HTTP health endpoint.
7. Automatically restores the emergency archive if applying or starting the restored state fails.

The restored users, passwords/PINs, settings, samples, statistics, audit history, and alerts are
those from the backup timestamp. Newer data is not silently deleted: it remains in the emergency
pre-restore archive. Keep that archive until the restored installation is fully verified.

`configuration/runtime-environment.json` remains inside the ZIP as a recovery reference but is
not written into the host `.env`. This prevents an older backup from silently replacing current
bootstrap, MQTT, Grafana, or USB environment values. On startup, the managed local Mosquitto
password file is regenerated from the restored database MQTT settings, with the preserved `.env`
used only as the existing fallback.

## Verify After Restore

```bash
./scripts/start-platform.sh --status
curl -kfsS https://127.0.0.1:8443/api/v1/system/status
```

Log in with the admin credentials that existed when the backup was created. Check current
telemetry, users, MQTT, HTTPS, automation, history, and Statistics before removing any emergency
archive. Never manually unzip a platform backup over a running `data/` directory, and never use
`docker compose down -v` for this operation.
