from __future__ import annotations

import json
import re
from itertools import pairwise
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


GRID_IMPORT_TARIFF_CONFIG_KEY = "grid_import_tariffs"
GRID_IMPORT_TARIFF_HISTORY_KEY = "grid_import_tariff_history"
DEFAULT_TARIFF_TIMEZONE = "Europe/Sofia"
BASELINE_EFFECTIVE_FROM = "1970-01-01T00:00:00+00:00"
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_DEFAULT_COLORS = ["#ff8a3d", "#4d8aff", "#14c6b7", "#ff5f7e", "#20d17c", "#ffd166"]


def default_grid_import_tariff_config(timezone_name: str = DEFAULT_TARIFF_TIMEZONE) -> dict[str, Any]:
    return {
        "enabled": True,
        "provider": "custom",
        "currency": "BGN",
        "timezone": timezone_name or DEFAULT_TARIFF_TIMEZONE,
        "vat_included": True,
        "notes": "Manual prices. Update when your ERP tariff changes.",
        "periods": [
            {
                "id": "day",
                "label": "Day tariff",
                "start": "07:00",
                "end": "22:00",
                "price_per_kwh": 0.0,
                "color": "#ff8a3d",
            },
            {
                "id": "night",
                "label": "Night tariff",
                "start": "22:00",
                "end": "07:00",
                "price_per_kwh": 0.0,
                "color": "#4d8aff",
            },
        ],
    }


def load_grid_import_tariff_config(db: Any, fallback_timezone: str = DEFAULT_TARIFF_TIMEZONE) -> dict[str, Any]:
    raw = db.get_setting(GRID_IMPORT_TARIFF_CONFIG_KEY)
    if raw is None:
        return default_grid_import_tariff_config(fallback_timezone)
    try:
        payload = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return default_grid_import_tariff_config(fallback_timezone)
    return normalize_grid_import_tariff_config(payload, fallback_timezone=fallback_timezone)


def load_grid_import_tariff_revisions(
    db: Any,
    fallback_timezone: str = DEFAULT_TARIFF_TIMEZONE,
) -> list[dict[str, Any]]:
    current = load_grid_import_tariff_config(db, fallback_timezone=fallback_timezone)
    raw = db.get_setting(GRID_IMPORT_TARIFF_HISTORY_KEY)
    if raw is None:
        return [{"effective_from": BASELINE_EFFECTIVE_FROM, "config": current}]
    try:
        payload = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return [{"effective_from": BASELINE_EFFECTIVE_FROM, "config": current}]

    source_revisions = payload.get("revisions", []) if isinstance(payload, dict) else payload
    revisions: list[dict[str, Any]] = []
    if isinstance(source_revisions, list):
        for item in source_revisions:
            if not isinstance(item, dict):
                continue
            effective_from = _parse_datetime(item.get("effective_from"))
            if effective_from is None:
                continue
            try:
                config = normalize_grid_import_tariff_config(
                    item.get("config"),
                    fallback_timezone=fallback_timezone,
                )
            except ValueError:
                continue
            revisions.append({"effective_from": effective_from.isoformat(), "config": config})
    if not revisions:
        return [{"effective_from": BASELINE_EFFECTIVE_FROM, "config": current}]
    return sorted(revisions, key=lambda item: str(item["effective_from"]))


def save_grid_import_tariff_config(
    db: Any,
    config: dict[str, Any],
    *,
    effective_from: datetime | None = None,
    fallback_timezone: str = DEFAULT_TARIFF_TIMEZONE,
) -> dict[str, Any]:
    """Save a tariff revision without repricing telemetry from before the change."""
    normalized = normalize_grid_import_tariff_config(config, fallback_timezone=fallback_timezone)
    revisions = load_grid_import_tariff_revisions(db, fallback_timezone=fallback_timezone)
    effective_at = (effective_from or datetime.now(tz=UTC)).astimezone(UTC)
    revisions.append({"effective_from": effective_at.isoformat(), "config": normalized})
    revisions = sorted(revisions, key=lambda item: str(item["effective_from"]))[-512:]
    history = {"version": 1, "revisions": revisions}
    db.set_settings({
        GRID_IMPORT_TARIFF_CONFIG_KEY: normalized,
        GRID_IMPORT_TARIFF_HISTORY_KEY: history,
    })
    return {
        "config": normalized,
        "effective_from": effective_at.isoformat(),
        "revision_count": len(revisions),
    }


def normalize_grid_import_tariff_config(
    payload: dict[str, Any] | None,
    fallback_timezone: str = DEFAULT_TARIFF_TIMEZONE,
) -> dict[str, Any]:
    source = payload if isinstance(payload, dict) else {}
    defaults = default_grid_import_tariff_config(fallback_timezone)
    normalized = {
        "enabled": bool(source.get("enabled", defaults["enabled"])),
        "provider": _short_text(source.get("provider", defaults["provider"]), max_len=80) or "custom",
        "currency": _short_text(source.get("currency", defaults["currency"]), max_len=8).upper() or "BGN",
        "timezone": _short_text(source.get("timezone", defaults["timezone"]), max_len=80) or fallback_timezone,
        "vat_included": bool(source.get("vat_included", defaults["vat_included"])),
        "notes": _short_text(source.get("notes", defaults["notes"]), max_len=240),
    }

    source_periods = source.get("periods")
    if not isinstance(source_periods, list) or not source_periods:
        source_periods = defaults["periods"]

    periods: list[dict[str, Any]] = []
    for index, item in enumerate(source_periods[:8]):
        if not isinstance(item, dict):
            continue
        start = _normalize_time(item.get("start"))
        end = _normalize_time(item.get("end"))
        label = _short_text(item.get("label") or f"Tariff {index + 1}", max_len=48)
        period_id = _slug(item.get("id") or label or f"tariff_{index + 1}")
        price = _normalize_price(item.get("price_per_kwh", 0))
        color = _short_text(item.get("color") or _DEFAULT_COLORS[index % len(_DEFAULT_COLORS)], max_len=24)
        periods.append(
            {
                "id": period_id,
                "label": label,
                "start": start,
                "end": end,
                "price_per_kwh": price,
                "color": color,
            }
        )

    if not periods:
        periods = defaults["periods"]
    _ensure_unique_ids(periods)
    _validate_no_overlaps(periods)
    normalized["periods"] = periods
    return normalized


def calculate_grid_import_cost(
    history: Iterable[dict[str, Any]],
    config: dict[str, Any],
    local_timezone: tzinfo,
    revisions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    normalized = normalize_grid_import_tariff_config(config, fallback_timezone=getattr(local_timezone, "key", DEFAULT_TARIFF_TIMEZONE))
    periods = normalized.get("periods", [])
    tariff_totals = {
        period["id"]: {
            "id": period["id"],
            "label": period["label"],
            "start": period["start"],
            "end": period["end"],
            "price_per_kwh": float(period["price_per_kwh"]),
            "color": period.get("color"),
            "kwh": 0.0,
            "cost": 0.0,
            "saved_kwh": 0.0,
            "savings": 0.0,
            "gross_savings": 0.0,
            "baseline_cost": 0.0,
            "grid_excess_cost": 0.0,
            "min_price_per_kwh": float(period["price_per_kwh"]),
            "max_price_per_kwh": float(period["price_per_kwh"]),
        }
        for period in periods
    }
    summary = {
        "enabled": bool(normalized.get("enabled", True)),
        "provider": normalized.get("provider", "custom"),
        "currency": normalized.get("currency", "BGN"),
        "timezone": normalized.get("timezone", getattr(local_timezone, "key", DEFAULT_TARIFF_TIMEZONE)),
        "total_grid_import_kwh": 0.0,
        "priced_grid_import_kwh": 0.0,
        "unpriced_grid_import_kwh": 0.0,
        "total_cost": 0.0,
        "total_locally_supplied_kwh": 0.0,
        "priced_locally_supplied_kwh": 0.0,
        "unpriced_locally_supplied_kwh": 0.0,
        "estimated_savings": 0.0,
        "estimated_cost_without_local_supply": 0.0,
        "gross_avoided_grid_cost": 0.0,
        "grid_excess_cost": 0.0,
        "priced_load_kwh": 0.0,
        "unpriced_load_kwh": 0.0,
        "accounting_version": 2,
        "tariffs": list(tariff_totals.values()),
    }
    active_revisions = _normalize_revisions(revisions, normalized, local_timezone)
    for previous, current in pairwise(history):
        started = _parse_datetime(previous.get("collected_at"))
        ended = _parse_datetime(current.get("collected_at"))
        if not started or not ended or ended <= started:
            continue
        prev_metrics = previous.get("metrics") or {}
        curr_metrics = current.get("metrics") or {}
        avg_grid_watts = max(
            (float(prev_metrics.get("grid_power", 0) or 0) + float(curr_metrics.get("grid_power", 0) or 0)) / 2.0,
            0.0,
        )
        avg_load_watts = max(
            (float(prev_metrics.get("ac_output_active_power", 0) or 0) + float(curr_metrics.get("ac_output_active_power", 0) or 0)) / 2.0,
            0.0,
        )
        locally_supplied_watts = max(avg_load_watts - avg_grid_watts, 0.0)
        if avg_grid_watts <= 0 and locally_supplied_watts <= 0:
            continue

        for revision_start, revision_end, revision_config in _split_interval_by_revision(started, ended, active_revisions):
            revision_timezone = _timezone_for_config(revision_config, local_timezone)
            revision_periods = revision_config.get("periods", [])
            for segment_start, segment_end, period in _split_interval_by_tariff(
                revision_start,
                revision_end,
                revision_periods,
                revision_timezone,
            ):
                segment_seconds = max((segment_end - segment_start).total_seconds(), 0.0)
                if segment_seconds <= 0:
                    continue
                grid_kwh = avg_grid_watts * (segment_seconds / 3600.0) / 1000.0
                local_kwh = locally_supplied_watts * (segment_seconds / 3600.0) / 1000.0
                load_kwh = avg_load_watts * (segment_seconds / 3600.0) / 1000.0
                excess_kwh = max(avg_grid_watts - avg_load_watts, 0.0) * (segment_seconds / 3600.0) / 1000.0
                summary["total_grid_import_kwh"] += grid_kwh
                summary["total_locally_supplied_kwh"] += local_kwh
                if period is None or not bool(revision_config.get("enabled", True)):
                    summary["unpriced_grid_import_kwh"] += grid_kwh
                    summary["unpriced_locally_supplied_kwh"] += local_kwh
                    summary["unpriced_load_kwh"] += load_kwh
                    continue

                price = float(period.get("price_per_kwh", 0) or 0)
                period_id = str(period["id"])
                item = tariff_totals.setdefault(period_id, _empty_tariff_total(period))
                item.update({
                    "label": period.get("label"),
                    "start": period.get("start"),
                    "end": period.get("end"),
                    "price_per_kwh": price,
                    "color": period.get("color"),
                })
                item["min_price_per_kwh"] = min(float(item.get("min_price_per_kwh", price)), price)
                item["max_price_per_kwh"] = max(float(item.get("max_price_per_kwh", price)), price)
                item["kwh"] += grid_kwh
                item["cost"] += grid_kwh * price
                item["saved_kwh"] += local_kwh
                item["gross_savings"] += local_kwh * price
                item["baseline_cost"] += load_kwh * price
                item["grid_excess_cost"] += excess_kwh * price
                item["savings"] += (load_kwh - grid_kwh) * price
                summary["priced_grid_import_kwh"] += grid_kwh
                summary["priced_locally_supplied_kwh"] += local_kwh
                summary["total_cost"] += grid_kwh * price
                summary["priced_load_kwh"] += load_kwh
                summary["gross_avoided_grid_cost"] += local_kwh * price
                summary["grid_excess_cost"] += excess_kwh * price
                summary["estimated_cost_without_local_supply"] += load_kwh * price

    summary["estimated_savings"] = summary["estimated_cost_without_local_supply"] - summary["total_cost"]
    summary["tariffs"] = list(tariff_totals.values())
    result = _rounded_cost_summary(summary)
    result["load_baseline_cost_priced"] = result["estimated_cost_without_local_supply"]
    result["estimated_savings_priced_only"] = result["estimated_savings"]
    result["pricing_complete"] = not (result["unpriced_grid_import_kwh"] or result["unpriced_load_kwh"])
    if not result["pricing_complete"]:
        result["estimated_savings"] = result["estimated_cost_without_local_supply"] = None
    return result


def tariff_breakdown_for_daily_stats(cost_summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(item["id"]): {
            "id": item["id"],
            "label": item.get("label"),
            "start": item.get("start"),
            "end": item.get("end"),
            "price_per_kwh": item.get("price_per_kwh", 0),
            "color": item.get("color"),
            "kwh": item.get("kwh", 0),
            "cost": item.get("cost", 0),
            "saved_kwh": item.get("saved_kwh", 0),
            # Preserve the legacy stored meaning for rollback compatibility.
            # Net accounting is stored separately in cost_accounting v2.
            "savings": item.get("gross_savings", item.get("savings", 0)),
            "min_price_per_kwh": item.get("min_price_per_kwh", item.get("price_per_kwh", 0)),
            "max_price_per_kwh": item.get("max_price_per_kwh", item.get("price_per_kwh", 0)),
        }
        for item in cost_summary.get("tariffs", [])
    }


def aggregate_tariff_breakdowns(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    totals: dict[str, dict[str, Any]] = {}
    for row in rows:
        breakdown = (row.get("stats") or {}).get("grid_import_tariff_breakdown") or {}
        if not isinstance(breakdown, dict):
            continue
        for key, item in breakdown.items():
            if not isinstance(item, dict):
                continue
            target = totals.setdefault(
                str(key),
                {
                    "id": item.get("id", key),
                    "label": item.get("label", key),
                    "start": item.get("start"),
                    "end": item.get("end"),
                    "price_per_kwh": item.get("price_per_kwh", 0),
                    "color": item.get("color"),
                    "kwh": 0.0,
                    "cost": 0.0,
                    "saved_kwh": 0.0,
                    "savings": 0.0,
                    "gross_savings": 0.0,
                    "baseline_cost": 0.0,
                    "grid_excess_cost": 0.0,
                    "min_price_per_kwh": item.get("min_price_per_kwh", item.get("price_per_kwh", 0)),
                    "max_price_per_kwh": item.get("max_price_per_kwh", item.get("price_per_kwh", 0)),
                    "schedule_ranges": [],
                },
            )
            target["kwh"] += float(item.get("kwh", 0) or 0)
            target["cost"] += float(item.get("cost", 0) or 0)
            target["saved_kwh"] += float(item.get("saved_kwh", 0) or 0)
            target["savings"] += float(item.get("savings", 0) or 0)
            ranges = item.get('schedule_ranges') or [f"{item.get('start')} - {item.get('end')}"]
            target['schedule_ranges'] = sorted(set(target['schedule_ranges']) | set(ranges))
            for field in ("gross_savings", "baseline_cost", "grid_excess_cost"):
                target[field] += float(item.get(field, 0) or 0)
            target["min_price_per_kwh"] = min(
                float(target.get("min_price_per_kwh", item.get("price_per_kwh", 0)) or 0),
                float(item.get("min_price_per_kwh", item.get("price_per_kwh", 0)) or 0),
            )
            target["max_price_per_kwh"] = max(
                float(target.get("max_price_per_kwh", item.get("price_per_kwh", 0)) or 0),
                float(item.get("max_price_per_kwh", item.get("price_per_kwh", 0)) or 0),
            )
    for item in totals.values():
        item["kwh"] = round(float(item["kwh"]), 3)
        item["cost"] = round(float(item["cost"]), 4)
        item["saved_kwh"] = round(float(item["saved_kwh"]), 3)
        item["savings"] = round(float(item["savings"]), 4)
        for field in ("gross_savings", "baseline_cost", "grid_excess_cost"):
            item[field] = round(float(item[field]), 4)
    return totals


def _empty_tariff_total(period: dict[str, Any]) -> dict[str, Any]:
    price = float(period.get("price_per_kwh", 0) or 0)
    return {
        "id": period.get("id"),
        "label": period.get("label"),
        "start": period.get("start"),
        "end": period.get("end"),
        "price_per_kwh": price,
        "color": period.get("color"),
        "kwh": 0.0,
        "cost": 0.0,
        "saved_kwh": 0.0,
        "savings": 0.0,
        "gross_savings": 0.0,
        "baseline_cost": 0.0,
        "grid_excess_cost": 0.0,
        "min_price_per_kwh": price,
        "max_price_per_kwh": price,
    }


def _normalize_revisions(
    revisions: list[dict[str, Any]] | None,
    current_config: dict[str, Any],
    fallback_timezone: tzinfo,
) -> list[dict[str, Any]]:
    if not revisions:
        return [{"effective_from": BASELINE_EFFECTIVE_FROM, "config": current_config}]
    normalized: list[dict[str, Any]] = []
    fallback_name = getattr(fallback_timezone, "key", DEFAULT_TARIFF_TIMEZONE)
    for item in revisions:
        if not isinstance(item, dict):
            continue
        effective_from = _parse_datetime(item.get("effective_from"))
        if effective_from is None:
            continue
        try:
            config = normalize_grid_import_tariff_config(item.get("config"), fallback_timezone=fallback_name)
        except ValueError:
            continue
        normalized.append({"effective_from": effective_from.isoformat(), "config": config})
    return sorted(normalized, key=lambda item: str(item["effective_from"])) or [
        {"effective_from": BASELINE_EFFECTIVE_FROM, "config": current_config}
    ]


def _split_interval_by_revision(
    started: datetime,
    ended: datetime,
    revisions: list[dict[str, Any]],
) -> list[tuple[datetime, datetime, dict[str, Any]]]:
    start_utc = started.astimezone(UTC)
    end_utc = ended.astimezone(UTC)
    boundaries = [start_utc]
    boundaries.extend(
        effective
        for item in revisions
        if (effective := _parse_datetime(item.get("effective_from"))) is not None
        and start_utc < effective < end_utc
    )
    boundaries.append(end_utc)
    boundaries = sorted(set(boundaries))
    segments: list[tuple[datetime, datetime, dict[str, Any]]] = []
    for segment_start, segment_end in zip(boundaries, boundaries[1:]):
        active = revisions[0]["config"]
        for item in revisions:
            effective = _parse_datetime(item.get("effective_from"))
            if effective is not None and effective <= segment_start:
                active = item["config"]
            else:
                break
        segments.append((segment_start, segment_end, active))
    return segments


def _timezone_for_config(config: dict[str, Any], fallback: tzinfo) -> tzinfo:
    timezone_name = str(config.get("timezone") or getattr(fallback, "key", DEFAULT_TARIFF_TIMEZONE))
    try:
        return ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        return fallback


def _split_interval_by_tariff(
    started: datetime,
    ended: datetime,
    periods: list[dict[str, Any]],
    local_timezone: tzinfo,
) -> list[tuple[datetime, datetime, dict[str, Any] | None]]:
    segments: list[tuple[datetime, datetime, dict[str, Any] | None]] = []
    cursor = started.astimezone(UTC)
    end_utc = ended.astimezone(UTC)
    while cursor < end_utc:
        local_cursor = cursor.astimezone(local_timezone)
        period = _active_period(local_cursor, periods)
        next_boundary = _next_boundary(local_cursor, end_utc.astimezone(local_timezone), periods)
        next_utc = min(next_boundary.astimezone(UTC), end_utc)
        if next_utc <= cursor:
            next_utc = end_utc
        segments.append((cursor, next_utc, period))
        cursor = next_utc
    return segments


def _active_period(local_dt: datetime, periods: list[dict[str, Any]]) -> dict[str, Any] | None:
    minute = local_dt.hour * 60 + local_dt.minute
    for period in periods:
        start = _time_to_minute(period["start"])
        end = _time_to_minute(period["end"])
        if start == end:
            return period
        if start < end and start <= minute < end:
            return period
        if start > end and (minute >= start or minute < end):
            return period
    return None


def _next_boundary(local_cursor: datetime, local_end: datetime, periods: list[dict[str, Any]]) -> datetime:
    candidates: list[datetime] = [local_end]
    cursor_date = local_cursor.date()
    for offset in (-1, 0, 1, 2):
        day = cursor_date + timedelta(days=offset)
        for period in periods:
            for time_value in (period["start"], period["end"]):
                boundary = datetime.combine(day, _time_from_string(time_value), tzinfo=local_cursor.tzinfo)
                if local_cursor < boundary < local_end:
                    candidates.append(boundary)
    return min(candidates)


def _validate_no_overlaps(periods: list[dict[str, Any]]) -> None:
    occupied: list[str | None] = [None] * 1440
    for period in periods:
        minutes = _covered_minutes(period["start"], period["end"])
        for minute in minutes:
            if occupied[minute] is not None:
                raise ValueError(f"Tariff periods overlap around {_minute_to_time(minute)}")
            occupied[minute] = str(period["id"])


def _covered_minutes(start_time: str, end_time: str) -> list[int]:
    start = _time_to_minute(start_time)
    end = _time_to_minute(end_time)
    if start == end:
        return list(range(1440))
    if start < end:
        return list(range(start, end))
    return list(range(start, 1440)) + list(range(0, end))


def _rounded_cost_summary(summary: dict[str, Any]) -> dict[str, Any]:
    for key in (
        "total_grid_import_kwh",
        "priced_grid_import_kwh",
        "unpriced_grid_import_kwh",
        "total_locally_supplied_kwh",
        "priced_locally_supplied_kwh",
        "unpriced_locally_supplied_kwh",
        "priced_load_kwh",
        "unpriced_load_kwh",
    ):
        summary[key] = round(float(summary.get(key, 0) or 0), 3)
    for key in ("total_cost", "estimated_savings", "estimated_cost_without_local_supply", "gross_avoided_grid_cost", "grid_excess_cost"):
        summary[key] = round(float(summary.get(key, 0) or 0), 4)
    for item in summary.get("tariffs", []):
        item["kwh"] = round(float(item.get("kwh", 0) or 0), 3)
        item["cost"] = round(float(item.get("cost", 0) or 0), 4)
        item["saved_kwh"] = round(float(item.get("saved_kwh", 0) or 0), 3)
        item["savings"] = round(float(item.get("savings", 0) or 0), 4)
        for field in ("gross_savings", "baseline_cost", "grid_excess_cost"):
            item[field] = round(float(item.get(field, 0) or 0), 4)
    return summary


def _parse_datetime(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _normalize_time(value: Any) -> str:
    text = str(value or "").strip()
    if not _TIME_RE.match(text):
        raise ValueError(f"Invalid tariff time: {text or 'blank'}")
    return text


def _normalize_price(value: Any) -> float:
    try:
        price = float(value)
    except (TypeError, ValueError):
        raise ValueError("Tariff price must be a number")
    if price < 0 or price > 100:
        raise ValueError("Tariff price must be between 0 and 100 per kWh")
    return round(price, 6)


def _time_to_minute(value: str) -> int:
    hour, minute = value.split(":", 1)
    return int(hour) * 60 + int(minute)


def _time_from_string(value: str) -> time:
    hour, minute = value.split(":", 1)
    return time(hour=int(hour), minute=int(minute))


def _minute_to_time(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _short_text(value: Any, max_len: int) -> str:
    return str(value or "").strip()[:max_len]


def _slug(value: Any) -> str:
    text = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(value or "").strip().lower()).strip("_")
    return text[:40] or "tariff"


def _ensure_unique_ids(periods: list[dict[str, Any]]) -> None:
    used: set[str] = set()
    for index, period in enumerate(periods, start=1):
        base = str(period["id"] or f"tariff_{index}")
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}_{suffix}"
            suffix += 1
        used.add(candidate)
        period["id"] = candidate
