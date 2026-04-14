# Entity Mapping

This project keeps the existing inverter metric coverage from the original Home Assistant integration, but moves the source of truth to the backend service.

## Backend Field To Home Assistant Entity

| Backend field | HA entity suggestion | Notes |
| --- | --- | --- |
| `grid_voltage` | `sensor.axpert_grid_voltage` | Voltage from utility/generator input |
| `grid_frequency` | `sensor.axpert_grid_frequency` | Frequency from utility/generator input |
| `ac_output_voltage` | `sensor.axpert_output_voltage` | Inverter AC output |
| `ac_output_frequency` | `sensor.axpert_output_frequency` | Inverter AC output |
| `ac_output_active_power` | `sensor.axpert_load_power` | Current active power draw |
| `ac_output_apparent_power` | `sensor.axpert_load_apparent_power` | Apparent power |
| `output_load_percent` | `sensor.axpert_output_load_percent` | Inverter load percentage |
| `battery_voltage` | `sensor.axpert_battery_voltage` | Battery DC voltage |
| `battery_capacity` | `sensor.axpert_battery_capacity` | Battery state of charge |
| `battery_charging_current` | `sensor.axpert_battery_charge_current` | Charging current |
| `battery_discharge_current` | `sensor.axpert_battery_discharge_current` | Discharge current |
| `pv_input_voltage` | `sensor.axpert_pv_voltage` | Solar input voltage |
| `pv_input_current` | `sensor.axpert_pv_current` | Solar input current |
| `pv_power` | `sensor.axpert_pv_power` | Derived or direct solar power |
| `grid_power` | `sensor.axpert_grid_power` | Derived import power |
| `grid_current` | `sensor.axpert_grid_current` | Derived input current |
| `output_current` | `sensor.axpert_output_current` | Derived output current |
| `reactive_power` | `sensor.axpert_reactive_power` | Derived reactive power |
| `power_factor` | `sensor.axpert_power_factor` | Derived power factor |
| `mode` | `sensor.axpert_mode` | From `QMOD` |
| `warnings` | `sensor.axpert_warnings` | From `QPIWS` |

## Write Command Surface

The backend allowlist for v1 write operations is intentionally narrow:

- `set_ac_input_range`
- `set_output_source_priority`
- `set_charger_source_priority`

All write operations require an authenticated `operator` or `admin` account plus an action PIN or password confirmation.
