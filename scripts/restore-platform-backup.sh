#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA_DIR="${ROOT_DIR}/data"
START_SCRIPT="${ROOT_DIR}/scripts/start-platform.sh"
EMERGENCY_ROOT="${LUMITRACE_RESTORE_BACKUP_DIR:-$(dirname "${ROOT_DIR}")/volmon-backups}"
HEALTH_URLS=(
  "${LUMITRACE_HEALTH_URL:-https://127.0.0.1:8443/api/v1/system/status}"
  "http://127.0.0.1:8000/api/v1/system/status"
)

MODE=""
ARCHIVE=""
ASSUME_YES=false
STAGING_DIR=""
EMERGENCY_ARCHIVE=""
STACK_STOPPED=false
RESTORE_STARTED=false

log() {
  printf '[lumitrace-restore] %s\n' "$*"
}

fail() {
  printf '[lumitrace-restore] ERROR: %s\n' "$*" >&2
  exit 1
}

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || fail "Missing required command: $1"
}

usage() {
  cat <<'EOF'
Usage:
  ./scripts/restore-platform-backup.sh --check <backup.zip>
  ./scripts/restore-platform-backup.sh --restore <backup.zip> [--yes]

Options:
  --check     Validate archive paths, SHA-256 hashes, manifest, and SQLite integrity only
  --restore   Validate, create an emergency backup, stop Lumitrace, and restore
  --yes       Skip the interactive confirmation; intended for controlled automation

The restore replaces the active SQLite database with the selected point-in-time copy.
Newer users, settings, statistics, audit events, and samples remain recoverable from the
emergency pre-restore archive printed by this script.
EOF
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --check|--restore)
        [[ -z "${MODE}" ]] || fail "Choose only one mode"
        MODE="$1"
        shift
        [[ $# -gt 0 ]] || fail "Backup path is required"
        ARCHIVE="$1"
        ;;
      --yes)
        ASSUME_YES=true
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        fail "Unknown argument: $1"
        ;;
    esac
    shift
  done
  [[ -n "${MODE}" && -n "${ARCHIVE}" ]] || { usage; exit 1; }
}

validate_and_extract() {
  python3 - "${ARCHIVE}" "${STAGING_DIR}" <<'PY'
from __future__ import annotations

import hashlib
import json
import sqlite3
import stat
import sys
import zipfile
from pathlib import Path, PurePosixPath

archive_path = Path(sys.argv[1]).expanduser()
staging = Path(sys.argv[2]).resolve()
if not archive_path.exists() or not archive_path.is_file() or archive_path.is_symlink():
    raise SystemExit("Backup must be an existing regular file, not a symlink")

with zipfile.ZipFile(archive_path) as archive:
    infos = archive.infolist()
    names = [info.filename for info in infos]
    if len(names) != len(set(names)):
        raise SystemExit("Archive contains duplicate paths")
    for info in infos:
        name = info.filename
        path = PurePosixPath(name)
        mode = (info.external_attr >> 16) & 0o170000
        if not name or "\\" in name or path.is_absolute() or ".." in path.parts:
            raise SystemExit(f"Unsafe archive path: {name!r}")
        if mode == stat.S_IFLNK:
            raise SystemExit(f"Archive symlinks are not allowed: {name}")

    try:
        manifest = json.loads(archive.read("manifest.json"))
    except (KeyError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Invalid or missing manifest.json: {exc}") from exc
    if manifest.get("format") != "lumitrace-backup" or manifest.get("format_version") != 1:
        raise SystemExit("Unsupported Lumitrace backup format")

    inventory = manifest.get("files")
    if not isinstance(inventory, list) or not inventory:
        raise SystemExit("Backup manifest has no file inventory")
    if not all(isinstance(item, dict) for item in inventory):
        raise SystemExit("Backup manifest file inventory is malformed")
    inventory_paths = [str(item.get("path") or "") for item in inventory]
    if len(inventory_paths) != len(set(inventory_paths)):
        raise SystemExit("Backup manifest contains duplicate file entries")
    allowed_paths = set(inventory_paths) | {"manifest.json"}
    archive_files = {info.filename for info in infos if not info.is_dir()}
    if archive_files != allowed_paths:
        unexpected = sorted(archive_files - allowed_paths)
        missing = sorted(allowed_paths - archive_files)
        raise SystemExit(f"Archive inventory mismatch; unexpected={unexpected}, missing={missing}")

    for item in inventory:
        relative = PurePosixPath(str(item["path"]))
        if relative.is_absolute() or ".." in relative.parts:
            raise SystemExit(f"Unsafe manifest path: {relative}")
        try:
            expected_size = int(item["size_bytes"])
            expected_hash = str(item["sha256"])
        except (KeyError, TypeError, ValueError) as exc:
            raise SystemExit(f"Invalid manifest metadata for {relative}") from exc
        if expected_size < 0 or len(expected_hash) != 64 or any(
            char not in "0123456789abcdef" for char in expected_hash.lower()
        ):
            raise SystemExit(f"Invalid manifest metadata for {relative}")
        destination = staging.joinpath(*relative.parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        with archive.open(relative.as_posix()) as source, destination.open("wb") as target:
            while chunk := source.read(1024 * 1024):
                target.write(chunk)
                digest.update(chunk)
                size += len(chunk)
        if size != expected_size:
            raise SystemExit(f"Size mismatch for {relative}")
        if digest.hexdigest() != expected_hash.lower():
            raise SystemExit(f"SHA-256 mismatch for {relative}")

    (staging / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )

db_name = str((manifest.get("database") or {}).get("filename") or "")
if db_name != "database/axpert.db":
    raise SystemExit(f"Unexpected database path: {db_name!r}")
db_path = staging / "database" / "axpert.db"
with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as connection:
    integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise SystemExit(f"SQLite integrity check failed: {integrity}")
    required_tables = {
        "users", "sessions", "settings", "samples", "daily_aggregates", "audit_log", "alert_events"
    }
    actual_tables = {
        row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    missing_tables = sorted(required_tables - actual_tables)
    if missing_tables:
        raise SystemExit(f"SQLite backup is missing required tables: {missing_tables}")
    table_counts = {
        table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        for table in sorted(required_tables)
    }

print(f"Created: {manifest.get('created_at', 'unknown')}")
print(f"Created by: {manifest.get('created_by', 'unknown')}")
print(f"Components: {', '.join(manifest.get('components') or [])}")
print("Database rows: " + ", ".join(f"{key}={value}" for key, value in table_counts.items()))
print("Validation: manifest, paths, SHA-256 inventory, schema, and SQLite integrity are valid")
PY
}

create_emergency_backup() {
  mkdir -p "${EMERGENCY_ROOT}"
  chmod 700 "${EMERGENCY_ROOT}" 2>/dev/null || true
  local timestamp temporary
  timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
  EMERGENCY_ARCHIVE="${EMERGENCY_ROOT}/volmon-pre-restore-${timestamp}.tar.gz"
  temporary="${EMERGENCY_ARCHIVE}.tmp"
  local paths=()
  [[ -f "${ROOT_DIR}/.env" ]] && paths+=(".env")
  [[ -d "${DATA_DIR}" ]] && paths+=("data")
  [[ ${#paths[@]} -gt 0 ]] || fail "No current .env or data directory was found to preserve"
  tar -czf "${temporary}" -C "${ROOT_DIR}" "${paths[@]}"
  chmod 600 "${temporary}"
  mv "${temporary}" "${EMERGENCY_ARCHIVE}"
  log "Emergency pre-restore archive: ${EMERGENCY_ARCHIVE}"
  log "Emergency archive SHA-256: $(sha256sum "${EMERGENCY_ARCHIVE}" | awk '{print $1}')"
}

restore_tree_if_present() {
  local source="$1"
  local destination="$2"
  if [[ -d "${source}" ]]; then
    mkdir -p "${destination}"
    cp -a "${source}/." "${destination}/"
  fi
}

apply_restore() {
  mkdir -p "${DATA_DIR}"
  install -m 600 "${STAGING_DIR}/database/axpert.db" "${DATA_DIR}/.axpert.db.restore"
  python3 - "${DATA_DIR}/.axpert.db.restore" <<'PY'
import sqlite3
import sys
from contextlib import closing

with closing(sqlite3.connect(sys.argv[1])) as connection:
    connection.execute("DELETE FROM sessions")
    connection.commit()
    checkpoint = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    if checkpoint[0] != 0:
        raise SystemExit("Staged restore WAL checkpoint did not complete")
PY
  mv -f "${DATA_DIR}/.axpert.db.restore" "${DATA_DIR}/axpert.db"
  rm -f "${DATA_DIR}/axpert.db-wal" "${DATA_DIR}/axpert.db-shm"

  restore_tree_if_present "${STAGING_DIR}/tls" "${DATA_DIR}/tls"
  restore_tree_if_present "${STAGING_DIR}/mqtt/mosquitto-config" "${DATA_DIR}/mosquitto-config"
  find "${DATA_DIR}/tls" -maxdepth 1 -type f -name '*.key' -exec chmod 600 {} + 2>/dev/null || true
  sync
  log "Restored browser sessions invalidated; users must log in again"
}

health_check() {
  if [[ "${LUMITRACE_SKIP_HEALTH_CHECK:-false}" == "true" ]]; then
    log "Health check skipped by LUMITRACE_SKIP_HEALTH_CHECK=true"
    return
  fi
  require_cmd curl
  local attempt url status
  for attempt in $(seq 1 30); do
    for url in "${HEALTH_URLS[@]}"; do
      status="$(curl -kfsS -o /dev/null -w '%{http_code}' --max-time 3 "${url}" 2>/dev/null || true)"
      if [[ "${status}" == "200" ]]; then
        log "Health check passed: ${url}"
        return
      fi
    done
    sleep 2
  done
  return 1
}

rollback_after_error() {
  local exit_code=$?
  trap - ERR
  set +e
  if [[ "${RESTORE_STARTED}" == "true" && -f "${EMERGENCY_ARCHIVE}" ]]; then
    log "Restore failed; preserving failed state and rolling back automatically"
    "${START_SCRIPT}" --stop >/dev/null 2>&1 || true
    local failed_dir="${ROOT_DIR}/data.failed-restore-$(date -u +%Y%m%dT%H%M%SZ)"
    if [[ -d "${DATA_DIR}" ]]; then
      mv "${DATA_DIR}" "${failed_dir}"
      log "Failed restored data retained at: ${failed_dir}"
    fi
    tar -xzf "${EMERGENCY_ARCHIVE}" -C "${ROOT_DIR}"
    "${START_SCRIPT}" --start || true
    log "Previous state restored from: ${EMERGENCY_ARCHIVE}"
  elif [[ "${STACK_STOPPED}" == "true" ]]; then
    "${START_SCRIPT}" --start || true
  fi
  exit "${exit_code}"
}

main() {
  parse_args "$@"
  require_cmd python3
  ARCHIVE="$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).expanduser().absolute())' "${ARCHIVE}")"
  STAGING_DIR="$(mktemp -d "${TMPDIR:-/tmp}/lumitrace-restore.XXXXXX")"
  trap 'rm -rf -- "${STAGING_DIR}"' EXIT

  log "Validating backup without changing production data: ${ARCHIVE}"
  validate_and_extract
  if [[ "${MODE}" == "--check" ]]; then
    log "Check complete. No production files were changed."
    exit 0
  fi

  require_cmd tar
  require_cmd sha256sum
  require_cmd install
  [[ -x "${START_SCRIPT}" ]] || fail "Start script is missing or not executable: ${START_SCRIPT}"

  if [[ "${ASSUME_YES}" != "true" ]]; then
    printf '\nThis will replace active users, settings, statistics, and audit data with:\n  %s\n' "${ARCHIVE}"
    printf 'Type RESTORE to continue: '
    read -r confirmation
    [[ "${confirmation}" == "RESTORE" ]] || fail "Restore cancelled"
  fi

  trap rollback_after_error ERR
  log "Stopping Lumitrace before preserving and replacing runtime files"
  "${START_SCRIPT}" --stop
  STACK_STOPPED=true
  create_emergency_backup
  RESTORE_STARTED=true
  apply_restore
  log "Starting Lumitrace with restored data"
  "${START_SCRIPT}" --start
  health_check
  RESTORE_STARTED=false
  STACK_STOPPED=false
  trap - ERR

  log "Restore completed successfully"
  log "The host .env and bulk Grafana/Prometheus storage were preserved, not imported from the ZIP."
  log "Keep the emergency archive until users, settings, history, and statistics are verified."
}

main "$@"
