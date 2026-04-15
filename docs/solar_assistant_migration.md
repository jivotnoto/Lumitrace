# Solar Assistant To Volmon Migration Blueprint

## What I Found In The Solar Assistant Image

The extracted Solar Assistant image is not a simple web app bundle. It is a local monitoring stack built around:

- `influx-bridge.service`
- `influxd.service`
- Grafana provisioning in `/etc/grafana/provisioning`
- a dedicated dashboard bundle in `/etc/grafana/solar-assistant/dashboards/charts.json`

That means Solar Assistant is effectively:

1. a local collector and protocol bridge
2. a time-series database
3. provisioned dashboards on top of that data

The Grafana dashboard bundle shows these major chart groups:

- overview
- battery power
- battery state of charge
- PV voltage
- PV current
- PV power
- battery voltage
- battery current
- battery temperature
- inverter temperature
- grid voltage
- grid frequency
- AC output voltage
- load power
- bus voltage

## What This Means For Volmon

Volmon already has the right first principle:

- one backend owns the inverter USB connection
- clients consume the backend

The main gap versus Solar Assistant is not architecture direction. The gap is telemetry breadth and presentation density.

Solar Assistant uses a metrics-first design. Volmon currently uses:

- `FastAPI`
- `SQLite`
- custom frontend pages

That is fine for local-first operation, but to reach Solar Assistant-level parity, Volmon should continue growing in these areas:

1. broader normalized telemetry coverage
2. better long-range aggregation and charting
3. direct BMS data ingestion from CAN
4. richer configuration import and operator workflows

## Settings Migration Strategy

Directly importing proprietary Solar Assistant runtime data is not the safest first move. A better migration path is:

1. Treat Solar Assistant as a reference source for categories and defaults.
2. Extract its visible settings model into Volmon-native schemas.
3. Map imported values only into supported inverter and BMS fields.
4. Require explicit operator confirmation before writing anything back to the inverter.

## BMS Settings Mapping Plan

Solar Assistant-style BMS support should map into these Volmon fields:

- protocol
- transport
- baud rate
- interface name
- node count
- poll interval
- pack voltage
- pack current
- pack temperature
- cell min and max voltage
- SOC from BMS
- SOH from BMS
- charge and discharge current limits
- charge and discharge voltage limits
- alarms and fault flags

Current Volmon status:

- protocol, transport, baud rate, interface name, node count, and poll interval are already modeled
- direct CAN decode is still pending
- SOC and SOH statistics placeholders already exist in the UI

Recommended next implementation order:

1. add a CAN frame capture layer for the target BMS protocol
2. normalize BMS frames into a single `bms_snapshot`
3. persist BMS snapshots alongside inverter samples
4. feed direct SOC and SOH into the statistics page and dashboard
5. prefer BMS SOC over inverter-estimated battery percentage when available

## Inverter Settings Migration Plan

Solar Assistant-style inverter settings should be represented in Volmon as three layers:

1. `detected current settings`
2. `supported selectable values`
3. `safe write operations`

Volmon already has this pattern started for:

- battery type
- AC input range
- output source priority
- charger source priority

Next fields worth adding in the same dropdown-safe model:

- max AC charging current
- max total charging current
- battery cutoff voltage
- battery bulk voltage
- battery float voltage
- low DC cutoff restart voltage
- back-to-grid voltage
- back-to-battery voltage
- power saving mode
- buzzer alarm enable
- overload bypass mode

Every added field should follow the same rule:

- read current value from the inverter first
- expose only supported values
- protect changes with admin action secret
- audit every write

## Comparison Summary

### Already Strong In Volmon

- local-first architecture
- 2-second live polling
- dedicated dashboard, statistics, admin, and BMS pages
- user roles and protected command flow
- local TLS support
- battery profile templates and balance presets

### Missing Or Behind Solar Assistant

- direct CAN BMS SOC and SOH
- deeper BMS health metrics
- wider inverter settings catalog
- denser telemetry parity for every chart group
- long-range trend polish closer to Grafana-style historical analysis
- import tooling for known settings sets

## Recommended Next Enrichment Steps

1. Implement direct CAN BMS decoding for the actual battery protocol in use.
2. Add a dedicated settings import/export model for battery and inverter profiles.
3. Expand inverter dropdown settings beyond the current four protected options.
4. Add more history panels for:
   - battery current
   - PV voltage/current
   - grid voltage/frequency
   - AC output voltage
   - bus voltage
   - battery and inverter temperatures
5. Add a “configuration diff” view that compares:
   - saved battery profile
   - live inverter settings
   - live BMS limits

## Safe Migration Rule

Volmon should not blindly mirror Solar Assistant config files. It should import only user-visible structured values into its own schema, then let the admin review and apply them.
