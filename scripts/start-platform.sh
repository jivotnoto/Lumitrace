#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA_DIR="${ROOT_DIR}/data"
TLS_DIR="${DATA_DIR}/tls"
ENV_FILE="${ROOT_DIR}/.env"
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

ensure_env_file() {
  if [[ -f "${ENV_FILE}" ]]; then
    log "Using existing .env file: ${ENV_FILE}"
    return
  fi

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

main() {
  require_cmd docker
  require_cmd python3
  COMPOSE_CMD="$(detect_compose)"

  mkdir -p "${DATA_DIR}" "${TLS_DIR}"
  ensure_env_file

  log "Project root: ${ROOT_DIR}"
  show_usb_status

  log "Building and starting containers"
  (
    cd "${ROOT_DIR}"
    ${COMPOSE_CMD} up --build -d
  )

  log "Stack started"
  log "Dashboard URL: http://localhost:8000"
  log "If you are remote, open: http://<server-ip>:8000"
  log "To follow logs: cd ${ROOT_DIR} && ${COMPOSE_CMD} logs -f"
}

main "$@"
