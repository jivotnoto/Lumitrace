# Dashboard Battery And Trend Display

This note documents the main dashboard battery estimate and live trend display logic.

## Battery Time Estimate

The `State of Charge` card estimates time to empty or time to full from the configured battery profile when available.

Preferred capacity source:

1. `/api/v1/bms/status` `battery_profile.computed.estimated_pack_energy_kwh`
2. `/api/v1/battery/profile` fallback
3. `total_ah * nominal_pack_voltage` fallback when computed energy is unavailable

SOC display preserves decimal percentages when the telemetry source provides them. The USB inverter `QPIGS` value is commonly a whole-percent estimate, but BMS/CAN/Bluetooth sources may provide decimal SOC such as `44.6%`; dashboard, BMS, and statistics views should not round those values away.

The estimate uses net battery flow:

- charging: battery charge power minus discharge power
- discharging: battery discharge power minus charge power

The card shows:

- `Time to Empty` when net discharge is active
- `Time to Full` or `Time to N%` when net charge is active
- `Battery Flow` when power is moving but no reliable runtime estimate can be made
- `Idle` when battery flow is below the active threshold

For Pylon/BMS-managed batteries, SOC thresholds are preferred when reported by `QPIRI`:

- battery cut-off capacity
- battery recharge/back-to-grid capacity
- battery redischarge/back-to-battery capacity

When those are available, the target row switches from `Cutoff / Bulk / Float` voltage values to `Cutoff / Grid / Discharge` percentage values.

## Live Trends

The live trend chart keeps the SVG plot readable by:

- using compact W/kW formatting for legend values
- rendering legend values as small metric cells
- reducing timestamp label density on the x-axis
- increasing chart padding so axis labels do not collide with wattage labels

This keeps live wattage and time labels readable on both desktop and narrow layouts.
