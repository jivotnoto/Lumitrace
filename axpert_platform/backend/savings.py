"""Versioned net-bill estimates, separate from preserved legacy daily totals."""
from __future__ import annotations

from typing import Any
import math

NET_SAVINGS_EFFECTIVE_DATE = "2026-11-18"


def valid_accounting(record) -> bool:
    return (isinstance(record, dict) and record.get("version") == 2
            and isinstance(record.get("tariffs"), dict)
            and all(isinstance(record.get(key), (int, float)) and not isinstance(record[key], bool)
                    and math.isfinite(record[key]) and record[key] >= 0
                    for key in ("baseline_cost", "grid_excess_cost", "unpriced_load_kwh")))


def accounting_record(summary: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": 2,
        "baseline_cost": summary["load_baseline_cost_priced"],
        "grid_excess_cost": summary["grid_excess_cost"],
        "priced_load_kwh": summary["priced_load_kwh"],
        "unpriced_load_kwh": summary["unpriced_load_kwh"],
        "tariffs": {str(item["id"]): {key: item.get(key, 0) for key in (
            "baseline_cost", "grid_excess_cost", "gross_savings", "savings",
        )} for item in summary["tariffs"]},
    }


def project_accounting(stats: dict[str, Any], record: dict[str, Any] | None) -> dict[str, Any]:
    result = dict(stats)
    gross = float(stats.get("estimated_savings", 0) or 0)
    result["gross_avoided_grid_cost"] = gross
    known = valid_accounting(record)
    result["savings_days_known"] = int(known)
    result["savings_days_legacy"] = int(not known)
    unpriced = known and (float(stats.get("grid_import_unpriced_kwh", 0) or 0) > 0 or record.get("unpriced_load_kwh", 0) > 0)
    result["savings_days_unpriced"] = int(bool(unpriced))
    result["savings_accounting"] = {"version": 2 if known else 1}
    baseline = float(record["baseline_cost"]) if known else None
    result["estimated_cost_without_local_supply"] = baseline if not unpriced else None
    result["estimated_savings"] = round(baseline - float(stats.get("grid_import_cost", 0) or 0), 4) if known and not unpriced else None
    result["net_savings_new_method_days"] = result["estimated_savings"] if known else 0.0
    result["legacy_gross_savings"] = gross if not known else 0.0
    result["grid_excess_cost"] = record["grid_excess_cost"] if known else None
    result["unpriced_load_kwh"] = record.get("unpriced_load_kwh", 0) if known else 0
    breakdown = {}
    source = stats.get("grid_import_tariff_breakdown") or {}
    for key, item in (source if isinstance(source, dict) else {}).items():
        detail = (record.get("tariffs") or {}).get(str(key), {}) if known else {}
        breakdown[key] = {**item, "gross_savings": item.get("savings", 0),
                          "savings": round(float(detail.get("baseline_cost", 0)) - float(item.get("cost", 0)), 4) if known else None,
                          "baseline_cost": detail.get("baseline_cost", 0), "grid_excess_cost": detail.get("grid_excess_cost", 0)}
    result["grid_import_tariff_breakdown"] = breakdown
    return result


def accounting_coverage(rows) -> dict[str, int]:
    return {field: sum(int((row.get("stats") or {}).get(field, 0)) for row in rows)
            for field in ("savings_days_known", "savings_days_legacy", "savings_days_unpriced")}
