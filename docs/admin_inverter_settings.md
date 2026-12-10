# Admin Inverter Settings

This note documents the protected inverter settings controls in the admin panel.

## Settings Snapshots And History

The admin panel includes a `Snapshots & Restore` section for inverter settings.

It shows:

- saved settings snapshots
- recent settings change history from the audit log
- a detail view for each snapshot
- a restore action protected by admin PIN or password

Taking a snapshot stores the current configured inverter settings that the backend can read from the latest inverter sample, plus feature flags and equalization state. Snapshot restore sends the matching inverter commands back to the device and automatically takes a fresh snapshot before applying the restore.

The admin loader uses independent API requests for each card, so a failure in one endpoint no longer hides the snapshot/history card or the rest of the page.

## Live Battery Parameter Read

Opening **Admin -> Battery Parameters** now sends a fresh read-only `QPIRI` query to the inverter before populating the configured-value cards, dropdowns, and voltage/current fields. The page shows the query timestamp and provides a **Read From Inverter** button for an explicit refresh.

If the USB query fails, the page keeps the last poller/SQLite values visible but labels them as cached and shows the read error. A setting that is not present in the inverter response is shown as **Not reported by inverter** instead of silently selecting the first available dropdown value.

In Pylon/BMS mode, reported bulk, float, and cutoff values remain visible both in the live cards and in their form fields. The form fields are read-only because the battery protocol manages those settings. Numeric forms track the freshly read value and send only editable fields that the admin actually changes.

Extended clone-style `QPIRI` responses also expose back-to-discharge voltage and maximum battery-discharge current. These values are parsed and shown alongside the other voltage/current limits. Max charge and max utility-charge selectors use the current lists queried from `QMCHGCR` and `QMUCHGCR`, with safe model-compatible fallbacks if the option query fails.

## Pylon SOC Threshold Settings

When the inverter battery type is set to Pylon/BMS mode, bulk, float, and voltage cut-off are handled by the battery protocol. The admin panel hides those voltage inputs in Pylon mode and exposes the SOC percentage thresholds instead.

The SOC threshold controls use these inverter commands:

| Admin field | Command | Range |
| --- | --- | --- |
| Back to Grid Capacity | `PBCCnnn` | 5-95% |
| Back to Discharge Capacity | `PBDCnnn` | 10-100% |
| Battery Cut-off Capacity | `PSDCnnn` | 0-90% |

The dropdowns use 5% steps. The selected value is formatted as a three-digit command payload, for example `PBCC020` for 20%.

These settings are included in snapshots and restore when the inverter reports them in `QPIRI`.
