#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA_DIR="${ROOT_DIR}/data"
TLS_DIR="${DATA_DIR}/tls"
ENV_FILE="${ROOT_DIR}/.env"
MOSQUITTO_DIR="${ROOT_DIR}/mosquitto"
MOSQUITTO_PASSWD_FILE="${MOSQUITTO_DIR}/passwd"
USB_VENDOR_ID="${USB_VENDOR_ID:-0665}"
USB_PRODUCT_ID="${USB_PRODUCT_ID:-5161}"

log() {
  printf '[axpert-platform] %s\n' "$*"
}

fail() {
  printf '[axpert-platform] ERROR: %s\n' "$*" >&2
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

ensure_env_file() {
  if [[ -f "${ENV_FILE}" ]]; then
    log "Using existing .env file: ${ENV_FILE}"
  else
    local password pin
    password="$(random_secret)"
    pin="$(random_pin)"

    cat >"${ENV_FILE}" <<EOF
AXPERT_ALLOW_GUEST_READ=true
AXPERT_BOOTSTRAP_ADMIN_USERNAME=admin
AXPERT_BOOTSTRAP_ADMIN_PASSWORD=${password}
AXPERT_BOOTSTRAP_ADMIN_PIN=${pin}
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
  ensure_env_key "AXPERT_MQTT_CLIENT_ID" "axpert-platform"
  ensure_env_key "AXPERT_MQTT_DEVICE_NAME" "Axpert Platform"
  ensure_env_key "AXPERT_MQTT_DISCOVERY_ENABLED" "true"
  ensure_env_key "AXPERT_MQTT_DISCOVERY_PREFIX" "homeassistant"
  ensure_env_key "AXPERT_MQTT_ENABLE_COMMANDS" "false"
  ensure_env_key "AXPERT_MQTT_USERNAME" "axpert"
  if [[ -z "$(env_value AXPERT_MQTT_PASSWORD)" ]]; then
    set_env_key "AXPERT_MQTT_PASSWORD" "$(random_secret)"
  fi
}

ensure_mosquitto_password_file() {
  mkdir -p "${MOSQUITTO_DIR}"
  local username password
  username="$(env_value AXPERT_MQTT_USERNAME)"
  password="$(env_value AXPERT_MQTT_PASSWORD)"

  if [[ -z "${username}" || -z "${password}" ]]; then
    fail "MQTT credentials are missing in ${ENV_FILE}"
  fi

  if [[ -f "${MOSQUITTO_PASSWD_FILE}" ]]; then
    chmod 644 "${MOSQUITTO_PASSWD_FILE}"
    return
  fi

  log "Creating Mosquitto password file"
  docker run --rm \
    -v "${MOSQUITTO_DIR}:/mosquitto/config" \
    eclipse-mosquitto:2 \
    sh -c "rm -f /mosquitto/config/passwd && mosquitto_passwd -b -c /mosquitto/config/passwd '${username}' '${password}'" >/dev/null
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

  mkdir -p "${DATA_DIR}" "${TLS_DIR}"
  ensure_env_file
  ensure_mosquitto_password_file

  log "Project root: ${ROOT_DIR}"
  show_usb_status

  log "Building and starting containers"
  (
    cd "${ROOT_DIR}"
    ${compose_cmd} up --build -d
  )

  log "Stack started"
  if [[ -f "${TLS_DIR}/server.crt" && -f "${TLS_DIR}/server.key" ]]; then
    log "Dashboard URL: https://localhost:8443"
    log "If you are remote, open: https://<server-ip>:8443"
  else
    log "Dashboard URL: http://localhost:8000"
    log "If you are remote, open: http://<server-ip>:8000"
  fi
  log "MQTT broker: tcp://localhost:1883"
  log "MQTT username: $(env_value AXPERT_MQTT_USERNAME)"
  log "MQTT password: $(env_value AXPERT_MQTT_PASSWORD)"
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
