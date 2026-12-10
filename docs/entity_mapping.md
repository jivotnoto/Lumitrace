# Entity Mapping

This project keeps the existing inverter metric coverage from the original Home Assistant integration, but the backend service is now the source of truth and publishes MQTT discovery directly for Home Assistant.

## MQTT Discovery Sensors

| Backend field | HA entity | Notes |
| --- | --- | --- |
| `grid_voltage` | `sensor.axpert_platform_grid_voltage` | Utility or generator input voltage |
| `grid_frequency` | `sensor.axpert_platform_grid_frequency` | Utility or generator frequency |
| `ac_output_voltage` | `sensor.axpert_platform_ac_output_voltage` | Inverter AC output voltage |
| `ac_output_frequency` | `sensor.axpert_platform_ac_output_frequency` | Inverter AC output frequency |
| `ac_output_active_power` | `sensor.axpert_platform_load_power` | Active output load |
| `ac_output_apparent_power` | `sensor.axpert_platform_load_apparent_power` | Apparent output load |
| `output_load_percent` | `sensor.axpert_platform_output_load_percent` | Output load percentage |
| `battery_voltage` | `sensor.axpert_platform_battery_voltage` | Battery pack voltage |
| `battery_capacity` | `sensor.axpert_platform_battery_capacity` | Inverter-reported battery percentage |
| `battery_charging_current` | `sensor.axpert_platform_battery_charge_current` | Charge current |
| `battery_discharge_current` | `sensor.axpert_platform_battery_discharge_current` | Discharge current |
| `pv_input_voltage` | `sensor.axpert_platform_pv_voltage` | PV input voltage |
| `pv_input_current` | `sensor.axpert_platform_pv_current` | PV input current |
| `pv_power` | `sensor.axpert_platform_pv_power` | PV power |
| `grid_power` | `sensor.axpert_platform_grid_power` | Grid import power |
| `grid_current` | `sensor.axpert_platform_grid_current` | Grid current |
| `output_current` | `sensor.axpert_platform_output_current` | Output current |
| `reactive_power` | `sensor.axpert_platform_reactive_power` | Derived reactive power |
| `power_factor` | `sensor.axpert_platform_power_factor` | Output power factor |
| `heat_sink_temperature` | `sensor.axpert_platform_heat_sink_temperature` | Inverter heat sink temperature |
| `battery_cutoff_voltage` | `sensor.axpert_platform_battery_cutoff_voltage` | Rated/configured setting |
| `battery_bulk_voltage` | `sensor.axpert_platform_battery_bulk_voltage` | Rated/configured setting |
| `battery_float_voltage` | `sensor.axpert_platform_battery_float_voltage` | Rated/configured setting |
| `max_ac_charging_current` | `sensor.axpert_platform_max_ac_charging_current` | Rated/configured setting |
| `max_charging_current` | `sensor.axpert_platform_max_charging_current` | Rated/configured setting |
| `mode` | `sensor.axpert_platform_mode` | From `QMOD` |
| `warnings` | `sensor.axpert_platform_warnings` | From `QPIWS` |
| `model_name` | `sensor.axpert_platform_model_name` | Static model string |
| `firmware_version` | `sensor.axpert_platform_firmware_version` | Static firmware string |
| `machine_type` | `sensor.axpert_platform_machine_type` | Inverter type identifier |
| `last_error` | `sensor.axpert_platform_last_error` | Most recent polling error |
| `scan_interval` | `sensor.axpert_platform_scan_interval` | Current backend polling interval |
| `source` | `sensor.axpert_platform_source` | Current backend data source |

## Binary Sensors

| Backend field | HA entity | Notes |
| --- | --- | --- |
| `stale` | `binary_sensor.axpert_platform_data_stale` | `ON` when polling is stale or failing |
| `warning_active` | `binary_sensor.axpert_platform_warning_active` | `ON` when the inverter reports warnings |

## Lifetime Energy Sensors

| Backend field | HA entity | Notes |
| --- | --- | --- |
| `lifetime_pv_produced_kwh` | `sensor.axpert_platform_total_pv_produced` | Total increasing energy counter |
| `lifetime_load_consumed_kwh` | `sensor.axpert_platform_total_load_consumed` | Total increasing energy counter |
| `lifetime_grid_imported_kwh` | `sensor.axpert_platform_total_grid_imported` | Total increasing energy counter |
| `lifetime_battery_charge_kwh` | `sensor.axpert_platform_total_battery_charged` | Total increasing energy counter |
| `lifetime_battery_discharge_kwh` | `sensor.axpert_platform_total_battery_discharged` | Total increasing energy counter |

## Optional MQTT Select Controls

If `AXPERT_MQTT_ENABLE_COMMANDS=true`, Home Assistant also discovers `select` entities for the supported safe setting groups:

- `battery_type`
- `ac_input_range`
- `output_source_priority`
- `charger_source_priority`

These selects publish to backend MQTT command topics and the backend converts the selected label into the correct Voltronic command.

## Safety Notes

- Home Assistant never talks to the inverter over USB directly.
- The backend owns the inverter connection and publishes MQTT state.
- MQTT command topics are disabled by default and should only be enabled when you want Home Assistant control.
