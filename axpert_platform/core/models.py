from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now() -> datetime:
    return datetime.now(tz=timezone.utc)


@dataclass(slots=True)
class InverterStaticInfo:
    firmware_version: str = "Unknown"
    model_id: str | None = None
    model_name: str | None = None
    rated_information: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class InverterAlertState:
    warnings: str = ""
    mode: str | None = None
    status_binary: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class InverterSnapshot:
    collected_at: datetime = field(default_factory=utc_now)
    metrics: dict[str, Any] = field(default_factory=dict)
    alerts: InverterAlertState = field(default_factory=InverterAlertState)
    static_info: InverterStaticInfo = field(default_factory=InverterStaticInfo)
    stale: bool = False
    source: str = "usb"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["collected_at"] = self.collected_at.isoformat()
        return payload


@dataclass(slots=True)
class HistoricalSample:
    collected_at: datetime
    metrics: dict[str, Any]
    alerts: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "collected_at": self.collected_at.isoformat(),
            "metrics": self.metrics,
            "alerts": self.alerts,
        }


@dataclass(slots=True)
class CommandRequest:
    command: str
    payload: dict[str, Any] = field(default_factory=dict)
    actor: str | None = None
