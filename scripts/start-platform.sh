#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA_DIR="${ROOT_DIR}/data"
TLS_DIR="${DATA_DIR}/tls"
DB_FILE="${DATA_DIR}/axpert.db"
ENV_FILE="${ROOT_DIR}/.env"
MOSQUITTO_TEMPLATE="${ROOT_DIR}/mosquitto/mosquitto.conf"
MOSQUITTO_DIR="${DATA_DIR}/mosquitto-config"
MOSQUITTO_CONF_FILE="${MOSQUITTO_DIR}/mosquitto.conf"
MOSQUITTO_PASSWD_FILE="${MOSQUITTO_DIR}/passwd"
USB_VENDOR_ID="${USB_VENDOR_ID:-0665}"
USB_PRODUCT_ID="${USB_PRODUCT_ID:-5161}"

log() {
  printf '[lumitrace] %s\n' "$*"
}

fail() {
  printf '[lumitrace] ERROR: %s\n' "$*" >&2
  exit 1
}

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || fail "Missing required command: $1"
}

detect_compose() {
  if docker compose version >/dev/null 2>&1; then
    echo "docker compose"
    return
  fi

  if command -v docker-compose >/dev/null 2>&1; then
    echo "docker-compose"
    return
  fi

  fail "Docker Compose is not installed"
}

random_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 12
    return
  fi

  python3 - <<'PY'
import secrets
print(secrets.token_hex(12))
PY
}

random_pin() {
  python3 - <<'PY'
import secrets
print(f"{secrets.randbelow(1000000):06d}")
PY
}

ensure_env_key() {
  local key="$1"
  local value="$2"
  if grep -q "^${key}=" "${ENV_FILE}" 2>/dev/null; then
    return
  fi
  printf '%s=%s\n' "${key}" "${value}" >>"${ENV_FILE}"
}

set_env_key() {
  local key="$1"
  local value="$2"
  if grep -q "^${key}=" "${ENV_FILE}" 2>/dev/null; then
    python3 - "${ENV_FILE}" "${key}" "${value}" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
key = sys.argv[2]
value = sys.argv[3]
lines = path.read_text().splitlines()
updated = []
replaced = False
for line in lines:
    if line.startswith(f"{key}="):
        updated.append(f"{key}={value}")
        replaced = True
    else:
        updated.append(line)
if not replaced:
    updated.append(f"{key}={value}")
path.write_text("\n".join(updated) + "\n")
PY
    return
  fi
  printf '%s=%s\n' "${key}" "${value}" >>"${ENV_FILE}"
}

env_value() {
  local key="$1"
  grep "^${key}=" "${ENV_FILE}" | tail -n 1 | cut -d'=' -f2-
}

db_mqtt_value() {
  local field="$1"
  if [[ ! -f "${DB_FILE}" ]]; then
    return
  fi
  python3 - "${DB_FILE}" "${field}" <<'PY'
import json
import sqlite3
import sys

db_path = sys.argv[1]
field = sys.argv[2]
conn = sqlite3.connect(db_path)
try:
    row = conn.execute("SELECT value FROM settings WHERE key = 'mqtt_config'").fetchone()
    if not row or not row[0]:
        raise SystemExit(0)
    payload = json.loads(row[0])
    value = payload.get(field)
    if value is None:
        raise SystemExit(0)
    print(value)
finally:
    conn.close()
PY
}

ensure_env_file() {
  if [[ -f "${ENV_FILE}" ]]; then
    log "Using existing .env file: ${ENV_FILE}"
  else
    local password pin mqtt_password grafana_password
    password="$(random_secret)"
    pin="$(random_pin)"
    mqtt_password="$(random_secret)"
    grafana_password="$(random_secret)"

    cat >"${ENV_FILE}" <<EOF
AXPERT_ALLOW_GUEST_READ=true
AXPERT_BOOTSTRAP_ADMIN_USERNAME=admin
AXPERT_BOOTSTRAP_ADMIN_PASSWORD=${password}
AXPERT_BOOTSTRAP_ADMIN_PIN=${pin}
AXPERT_MQTT_ENABLED=true
AXPERT_MQTT_HOST=mosquitto
AXPERT_MQTT_PORT=1883
AXPERT_MQTT_USERNAME=axpert
AXPERT_MQTT_PASSWORD=${mqtt_password}
AXPERT_MQTT_PREFIX=axpert_platform
AXPERT_MQTT_CLIENT_ID=lumitrace
AXPERT_MQTT_DEVICE_NAME=Lumitrace
AXPERT_MQTT_DISCOVERY_ENABLED=true
AXPERT_MQTT_DISCOVERY_PREFIX=homeassistant
AXPERT_MQTT_ENABLE_COMMANDS=false
GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=${grafana_password}
EOF

    chmod 600 "${ENV_FILE}"
    log "Created .env with bootstrap credentials"
    log "Admin username: admin"
    log "Admin password: ${password}"
    log "Admin action PIN: ${pin}"
    log "Save these now. They are stored in ${ENV_FILE}"
  fi

  ensure_env_key "AXPERT_MQTT_ENABLED" "true"
  ensure_env_key "AXPERT_MQTT_HOST" "mosquitto"
  ensure_env_key "AXPERT_MQTT_PORT" "1883"
  ensure_env_key "AXPERT_MQTT_PREFIX" "axpert_platform"
  ensure_env_key "AXPERT_MQTT_CLIENT_ID" "lumitrace"
  ensure_env_key "AXPERT_MQTT_DEVICE_NAME" "Lumitrace"
  ensure_env_key "AXPERT_MQTT_DISCOVERY_ENABLED" "true"
  ensure_env_key "AXPERT_MQTT_DISCOVERY_PREFIX" "homeassistant"
  ensure_env_key "AXPERT_MQTT_ENABLE_COMMANDS" "false"
  ensure_env_key "AXPERT_MQTT_USERNAME" "axpert"
  if [[ -z "$(env_value AXPERT_MQTT_USERNAME)" ]]; then
    set_env_key "AXPERT_MQTT_USERNAME" "axpert"
  fi
  ensure_env_key "GRAFANA_ADMIN_USER" "admin"
  if [[ -z "$(env_value GRAFANA_ADMIN_PASSWORD)" ]]; then
    set_env_key "GRAFANA_ADMIN_PASSWORD" "$(random_secret)"
  fi
  if [[ -z "$(env_value AXPERT_MQTT_PASSWORD)" ]]; then
    set_env_key "AXPERT_MQTT_PASSWORD" "$(random_secret)"
  fi
}

ensure_mosquitto_password_file() {
  mkdir -p "${MOSQUITTO_DIR}"
  cp "${MOSQUITTO_TEMPLATE}" "${MOSQUITTO_CONF_FILE}"
  local username password
  username="$(db_mqtt_value username)"
  password="$(db_mqtt_value password)"
  if [[ -z "${username}" ]]; then
    username="$(env_value AXPERT_MQTT_USERNAME)"
  fi
  if [[ -z "${password}" ]]; then
    password="$(env_value AXPERT_MQTT_PASSWORD)"
  fi

  if [[ -z "${username}" || -z "${password}" ]]; then
    fail "MQTT credentials are missing in ${ENV_FILE}"
  fi

  log "Writing Mosquitto password file"
  docker run --rm \
    -v "${MOSQUITTO_DIR}:/mosquitto/config" \
    -e MOSQUITTO_USERNAME="${username}" \
    -e MOSQUITTO_PASSWORD="${password}" \
    eclipse-mosquitto:2 \
    sh -c 'rm -f /mosquitto/config/passwd && mosquitto_passwd -b -c /mosquitto/config/passwd "$MOSQUITTO_USERNAME" "$MOSQUITTO_PASSWORD"' >/dev/null
  chmod 644 "${MOSQUITTO_PASSWD_FILE}"
}

show_usb_status() {
  if command -v lsusb >/dev/null 2>&1; then
    local usb_line
    usb_line="$(lsusb | grep -i "${USB_VENDOR_ID}:${USB_PRODUCT_ID}" || true)"
    if [[ -n "${usb_line}" ]]; then
      log "Detected inverter USB device: ${usb_line}"
    else
      log "Did not find USB device ${USB_VENDOR_ID}:${USB_PRODUCT_ID} in lsusb output."
      log "The stack can still start, but live inverter reads will fail until the device is visible."
    fi
  else
    log "lsusb is not installed, skipping USB detection."
  fi

  if compgen -G "/dev/hidraw*" >/dev/null; then
    log "Current HID devices:"
    ls -l /dev/hidraw*
  else
    log "No /dev/hidraw* devices are visible on the host right now."
  fi
}

usage() {
  cat <<'EOF'
Usage:
  ./scripts/start-platform.sh --start
  ./scripts/start-platform.sh --stop
  ./scripts/start-platform.sh --status

Options:
  --start   Build and start the stack
  --stop    Stop the stack
  --status  Show container status
EOF
}

start_stack() {
  require_cmd docker
  require_cmd python3
  local compose_cmd
  compose_cmd="$(detect_compose)"

  mkdir -p "${DATA_DIR}" "${TLS_DIR}" "${DATA_DIR}/prometheus" "${DATA_DIR}/grafana"
  ensure_env_file
  ensure_mosquitto_password_file

  log "Project root: ${ROOT_DIR}"
  show_usb_status

  log "Building and starting containers"
  (
    cd "${ROOT_DIR}"
    ${compose_cmd} up --build --force-recreate -d
  )

  log "Stack started"
  if [[ -f "${TLS_DIR}/server.crt" && -f "${TLS_DIR}/server.key" ]]; then
    log "Dashboard URL: https://localhost:8443"
    log "If you are remote, open: https://<server-ip>:8443"
  else
    log "Dashboard URL: http://localhost:8000"
    log "If you are remote, open: http://<server-ip>:8000"
  fi
  local mqtt_user mqtt_password
  mqtt_user="$(db_mqtt_value username)"
  mqtt_password="$(db_mqtt_value password)"
  if [[ -z "${mqtt_user}" ]]; then
    mqtt_user="$(env_value AXPERT_MQTT_USERNAME)"
  fi
  if [[ -z "${mqtt_password}" ]]; then
    mqtt_password="$(env_value AXPERT_MQTT_PASSWORD)"
  fi
  log "MQTT broker: tcp://localhost:1883"
  log "MQTT username: ${mqtt_user}"
  log "MQTT password: ${mqtt_password}"
  log "Prometheus URL: http://localhost:9090"
  if [[ -f "${TLS_DIR}/server.crt" && -f "${TLS_DIR}/server.key" ]]; then
    log "Grafana URL: https://localhost:8443/grafana/"
  else
    log "Grafana URL: http://localhost:8000/grafana/"
  fi
  log "To follow logs: cd ${ROOT_DIR} && ${compose_cmd} logs -f"
}

stop_stack() {
  require_cmd docker
  local compose_cmd
  compose_cmd="$(detect_compose)"

  log "Stopping containers"
  (
    cd "${ROOT_DIR}"
    ${compose_cmd} down
  )

  log "Stack stopped"
}

status_stack() {
  require_cmd docker
  local compose_cmd
  compose_cmd="$(detect_compose)"

  log "Current container status"
  (
    cd "${ROOT_DIR}"
    ${compose_cmd} ps
  )
}

main() {
  case "${1:-}" in
    --start)
      start_stack
      ;;
    --stop)
      stop_stack
      ;;
    --status)
      status_stack
      ;;
    -h|--help|"")
      usage
      ;;
    *)
      usage
      fail "Unknown option: ${1}"
      ;;
  esac
}

main "$@"
