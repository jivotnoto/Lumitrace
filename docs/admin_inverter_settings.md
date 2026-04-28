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
