from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from fastapi import (
    Body,
    Cookie,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from axpert_platform.core import AxpertClient, CommandRequest

from .auth import Principal, hash_secret, verify_secret
from .config import settings
from .db import Database
from .mqtt import MqttPublisher
from .poller import PollingService
from .tls import TlsManager


ROLE_ORDER = {"guest": 0, "viewer": 1, "operator": 2, "admin": 3}
WRITE_COMMANDS = {
    "set_ac_input_range": ["PGR00", "PGR01"],
    "set_output_source_priority": ["POP00", "POP01", "POP02"],
    "set_charger_source_priority": ["PCP00", "PCP01", "PCP02", "PCP03"],
    "set_battery_type": ["PBT00", "PBT01", "PBT02"],
}

COMMAND_PRESETS = [
    {"group": "AC Input Range", "label": "Appliance / Generator friendly", "command_name": "set_ac_input_range", "command": "PGR00"},
    {"group": "AC Input Range", "label": "UPS / Tight grid range", "command_name": "set_ac_input_range", "command": "PGR01"},
    {"group": "Output Priority", "label": "Utility first", "command_name": "set_output_source_priority", "command": "POP00"},
    {"group": "Output Priority", "label": "Solar first", "command_name": "set_output_source_priority", "command": "POP01"},
    {"group": "Output Priority", "label": "SBU priority", "command_name": "set_output_source_priority", "command": "POP02"},
    {"group": "Charger Priority", "label": "Utility first", "command_name": "set_charger_source_priority", "command": "PCP00"},
    {"group": "Charger Priority", "label": "Solar first", "command_name": "set_charger_source_priority", "command": "PCP01"},
    {"group": "Charger Priority", "label": "Solar + Utility", "command_name": "set_charger_source_priority", "command": "PCP02"},
    {"group": "Charger Priority", "label": "Solar only", "command_name": "set_charger_source_priority", "command": "PCP03"},
    {"group": "Battery Type", "label": "AGM", "command_name": "set_battery_type", "command": "PBT00"},
    {"group": "Battery Type", "label": "Flooded", "command_name": "set_battery_type", "command": "PBT01"},
    {"group": "Battery Type", "label": "User / Lithium custom", "command_name": "set_battery_type", "command": "PBT02"},
]


@dataclass(slots=True)
class AppState:
    db: Database
    poller: PollingService
    mqtt: MqttPublisher
    tls: TlsManager


settings.ensure_directories()
database = Database(settings.db_path)
database.initialize()
database.ensure_default_admin(
    settings.bootstrap_admin_username,
    hash_secret(settings.bootstrap_admin_password),
    hash_secret(settings.bootstrap_admin_pin),
)
mqtt = MqttPublisher(settings)
saved_scan_interval = database.get_setting("scan_interval")
initial_scan_interval = int(saved_scan_interval) if saved_scan_interval and saved_scan_interval.isdigit() else settings.scan_interval
poller = PollingService(AxpertClient(), database, mqtt, initial_scan_interval)
tls = TlsManager(settings.tls_dir, settings.tls_common_name)

app = FastAPI(title=settings.app_name)
app.mount("/static", StaticFiles(directory=Path(__file__).with_name("static")), name="static")


@app.on_event("startup")
async def startup() -> None:
    mqtt.connect()
    await poller.start()


@app.on_event("shutdown")
async def shutdown() -> None:
    await poller.stop()
    mqtt.disconnect()


def get_state() -> AppState:
    return AppState(db=database, poller=poller, mqtt=mqtt, tls=tls)


def principal_from_request(
    session_token: str | None = Cookie(default=None),
    state: AppState = Depends(get_state),
) -> Principal:
    if session_token:
        user = state.db.get_user_by_token(session_token)
        if user:
            return Principal(username=user["username"], role=user["role"], authenticated=True)
    return Principal(username="guest", role="guest", authenticated=False)


def require_role(minimum_role: str):
    def dependency(principal: Principal = Depends(principal_from_request)) -> Principal:
        if ROLE_ORDER[principal.role] < ROLE_ORDER[minimum_role]:
            raise HTTPException(status_code=403, detail="Insufficient privileges")
        return principal

    return dependency


@app.get("/")
async def root() -> FileResponse:
    return FileResponse(Path(__file__).with_name("static") / "index.html")


@app.get("/statistics")
async def statistics_page() -> FileResponse:
    return FileResponse(Path(__file__).with_name("static") / "statistics.html")


@app.get("/admin")
async def admin_page() -> FileResponse:
    return FileResponse(Path(__file__).with_name("static") / "admin.html")


@app.get("/api/v1/system/status")
async def system_status(state: AppState = Depends(get_state)) -> dict[str, Any]:
    latest = state.db.get_latest_sample()
    return {
        "service": settings.app_name,
        "mqtt_enabled": state.mqtt.enabled,
        "guest_read_enabled": settings.allow_guest_read,
        "scan_interval": state.poller.scan_interval,
        "https_enabled": state.tls.cert_path.exists() and state.tls.key_path.exists(),
        "https_port": settings.https_port,
        "latest_sample": latest,
        "last_error": state.poller.last_error,
    }


def _enforce_guest_read(principal: Principal) -> None:
    if principal.role == "guest" and not settings.allow_guest_read:
        raise HTTPException(status_code=401, detail="Authentication required")


@app.get("/api/v1/inverter/current")
async def inverter_current(principal: Principal = Depends(principal_from_request), state: AppState = Depends(get_state)) -> dict[str, Any]:
    _enforce_guest_read(principal)
    if state.poller.latest_snapshot is None:
        latest = state.db.get_latest_sample()
        if latest is None:
            raise HTTPException(status_code=503, detail="No inverter data available yet")
        return latest
    return state.poller.latest_snapshot


@app.get("/api/v1/inverter/history")
async def inverter_history(hours: int = 24, principal: Principal = Depends(principal_from_request), state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    _enforce_guest_read(principal)
    return state.poller.get_history(hours=hours)


@app.get("/api/v1/inverter/statistics")
async def inverter_statistics(hours: int = 24, principal: Principal = Depends(principal_from_request), state: AppState = Depends(get_state)) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return state.poller.get_statistics(hours=hours)


@app.get("/api/v1/inverter/statistics/view")
async def inverter_statistics_view(
    period: str = "daily",
    points: int = 30,
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    _enforce_guest_read(principal)
    allowed_periods = {"daily", "weekly", "monthly", "yearly"}
    if period not in allowed_periods:
        raise HTTPException(status_code=400, detail="Invalid statistics period")
    return state.poller.get_statistics_view(period=period, points=points)


@app.get("/api/v1/inverter/totals")
async def inverter_totals(hours: int = 24, principal: Principal = Depends(principal_from_request), state: AppState = Depends(get_state)) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return state.poller.get_totals(hours=hours)


@app.get("/api/v1/dashboard/summary")
async def dashboard_summary(principal: Principal = Depends(principal_from_request), state: AppState = Depends(get_state)) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return state.poller.get_dashboard_summary()


@app.get("/api/v1/inverter/command-presets")
async def inverter_command_presets(principal: Principal = Depends(principal_from_request)) -> list[dict[str, str]]:
    _enforce_guest_read(principal)
    return COMMAND_PRESETS


@app.websocket("/ws/live")
async def websocket_live(socket: WebSocket) -> None:
    await socket.accept()
    queue = poller.subscribe()
    try:
        while True:
            payload = await queue.get()
            await socket.send_text(json.dumps(payload))
    except WebSocketDisconnect:
        pass
    finally:
        poller.unsubscribe(queue)


@app.post("/api/v1/auth/login")
async def login(
    response: Response,
    username: str = Form(...),
    password: str = Form(...),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    user = state.db.get_user_by_username(username)
    if not user or not verify_secret(password, user["password_hash"]):
        state.db.record_audit_event(username, "login", "failure", {})
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = state.db.create_session(user["id"])
    response.set_cookie("session_token", token, httponly=True, samesite="lax")
    state.db.record_audit_event(username, "login", "success", {})
    return {"username": user["username"], "role": user["role"]}


@app.post("/api/v1/auth/logout")
async def logout(response: Response, session_token: str | None = Cookie(default=None), state: AppState = Depends(get_state)) -> dict[str, str]:
    if session_token:
        state.db.delete_session(session_token)
    response.delete_cookie("session_token")
    return {"status": "ok"}


@app.get("/api/v1/users/me")
async def users_me(principal: Principal = Depends(principal_from_request)) -> dict[str, Any]:
    return asdict(principal)


@app.get("/api/v1/admin/users")
async def admin_users(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> list[dict[str, Any]]:
    return state.db.list_users()


@app.post("/api/v1/admin/users")
async def admin_create_user(
    username: str = Form(...),
    password: str = Form(...),
    role: str = Form(...),
    action_pin: str | None = Form(default=None),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, str]:
    if role not in ROLE_ORDER or role == "guest":
        raise HTTPException(status_code=400, detail="Invalid role")
    state.db.create_user(username, hash_secret(password), role, hash_secret(action_pin) if action_pin else None)
    state.db.record_audit_event(principal.username, "create_user", "success", {"username": username, "role": role})
    return {"status": "created"}


@app.get("/api/v1/config")
async def get_config(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    return {
        "scan_interval": state.poller.scan_interval,
        "guest_read_enabled": settings.allow_guest_read,
        "https_enabled": state.tls.cert_path.exists() and state.tls.key_path.exists(),
        "https_port": settings.https_port,
    }


@app.put("/api/v1/config/scan-interval")
async def set_scan_interval(
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    scan_interval = int(payload.get("scan_interval", state.poller.scan_interval))
    if scan_interval < 1 or scan_interval > 60:
        raise HTTPException(status_code=400, detail="scan_interval must be between 1 and 60 seconds")
    state.poller.set_scan_interval(scan_interval)
    state.db.set_setting("scan_interval", str(scan_interval))
    state.db.record_audit_event(principal.username, "set_scan_interval", "success", {"scan_interval": scan_interval})
    return {"status": "ok", "scan_interval": scan_interval}


@app.get("/api/v1/admin/audit")
async def admin_audit(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> list[dict[str, Any]]:
    return state.db.list_audit_events()


@app.get("/api/v1/security/tls")
async def tls_status(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    return {
        "cert_path": str(state.tls.cert_path),
        "key_path": str(state.tls.key_path),
        "present": state.tls.cert_path.exists() and state.tls.key_path.exists(),
    }


@app.post("/api/v1/security/tls/generate")
async def tls_generate(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, str]:
    cert_path, key_path = state.tls.ensure_self_signed()
    state.db.record_audit_event(principal.username, "tls_generate", "success", {"cert_path": str(cert_path)})
    return {"cert_path": str(cert_path), "key_path": str(key_path), "restart_required": True, "https_port": settings.https_port}


@app.post("/api/v1/security/tls/import")
async def tls_import(
    cert: UploadFile = File(...),
    key: UploadFile = File(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, str]:
    cert_path, key_path = state.tls.import_material(await cert.read(), await key.read())
    state.db.record_audit_event(principal.username, "tls_import", "success", {"cert_path": str(cert_path)})
    return {"cert_path": str(cert_path), "key_path": str(key_path), "restart_required": True, "https_port": settings.https_port}


@app.post("/api/v1/inverter/commands/{command_name}")
async def inverter_command(
    command_name: str,
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("operator")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    user = state.db.get_user_by_username(principal.username)
    if not user:
        raise HTTPException(status_code=401, detail="Unknown user")
    action_secret = str(payload.get("action_secret", ""))
    if not (verify_secret(action_secret, user.get("action_pin_hash")) or verify_secret(action_secret, user.get("password_hash"))):
        state.db.record_audit_event(principal.username, "command_auth", "failure", {"command": command_name})
        raise HTTPException(status_code=401, detail="Privileged action confirmation failed")

    allowed = WRITE_COMMANDS.get(command_name)
    raw_command = payload.get("command")
    if not allowed or raw_command not in allowed:
        state.db.record_audit_event(principal.username, "command_blocked", "failure", {"command": command_name, "payload": payload})
        raise HTTPException(status_code=400, detail="Unsupported command")

    response = await state.poller.execute_command(CommandRequest(command=raw_command, payload=payload, actor=principal.username))
    return {"status": "ok", "response": response}
