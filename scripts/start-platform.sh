#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA_DIR="${ROOT_DIR}/data"
TLS_DIR="${DATA_DIR}/tls"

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

show_hid_status() {
  if compgen -G "/dev/hidraw*" >/dev/null; then
    log "Detected HID devices:"
    ls -l /dev/hidraw*
  else
    log "No /dev/hidraw* devices found right now."
    log "If your inverter is connected, check USB permissions and the host USB device mapping."
  fi
}

main() {
  require_cmd docker
  COMPOSE_CMD="$(detect_compose)"

  mkdir -p "${DATA_DIR}" "${TLS_DIR}"

  log "Project root: ${ROOT_DIR}"
  show_hid_status

  log "Building and starting containers"
  (
    cd "${ROOT_DIR}"
    ${COMPOSE_CMD} up --build -d
  )

  log "Stack started"
  log "Dashboard URL: http://localhost:8000"
  log "Default login: admin / admin"
  log "Default action PIN: 1234"
  log "To follow logs: cd ${ROOT_DIR} && ${COMPOSE_CMD} logs -f"
}

main "$@"
