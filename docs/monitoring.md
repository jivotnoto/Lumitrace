# Monitoring and charging

The dashboard battery card shows charging, discharge (battery consumption) and net-flow power in **watts (W)** at every load level, rather than rounding high values to kW. Battery power is estimated from reported voltage x current, for example `53.6 V x 13 A = 696.8 W` (shown as `697 W`). Whole-watt display preserves more detail, but does not increase the inverter's sensor accuracy; its USB battery currents are reported in whole amps. Battery DC power is not the same as total inverter AC load. Historical energy remains in kWh.

**Statistics** opens on **Daily / last 1 day** unless you save another view. Choose your period, count or custom dates, chart metric and series filter, then click **Save Defaults**. **Reset Defaults** returns to one day. These display preferences stay in this browser/device, not your account or server database; custom dates stay exactly as entered. Saving defaults never changes tariffs, charging settings or stored statistics.

**Battery History** is a separate menu/page at `/battery-history`, so Energy Statistics does not load expensive battery-history analysis. It supports day/week/month/year or custom ranges: charged/discharged kWh, inverter SOC range, peak power and exact peak time. Set a minimum discharge power to find high-load periods, then select **View day**. The day inspector loads only on request and offers every recorded reading or 10-second, 1-minute and 5-minute intervals that retain peaks, plus a discharge CSV export. Native days over 20,000 points use 10-second grouping with a notice. Detail depends on retained samples; historical energy and pricing totals are preserved.

The dashboard **Grid Imported** card shows today's total with separate day/night kWh values underneath. The split follows the pricing tariff periods configured in Statistics, including saved tariff revisions. Custom tariff labels are supported; imports outside the configured periods appear as **Unclassified**.

The dashboard's Night Tariff Grid Charging card keeps the current schedule and charging controls visible. Open **Weather forecast settings** to edit forecast rules, **More schedule status** or **Execution log** for detail, and **Help** for explanations. Collapsing a section does not remove its saved settings from the form.

## Apply Charging Current And Grid Status

While signed in as admin, select Night AC Charging Current and press **Apply charging current (no PIN)**. This works during scheduled charging or Charge Now without restarting charging. It sends only the AC/grid current command and saves that current for future night runs after inverter read-back succeeds. Other unsaved settings, priorities, total charging limits and morning recovery are unchanged. Battery/BMS limits still apply; this button does not start charging. Full schedule saves and browser Start/Stop retain PIN protection.

The top grid status card uses fresh grid voltage: green at 90-280 V, red below 50 V, amber outside the normal range, and grey for missing/stale readings. This is a voltage indication, not proof the inverter accepts or consumes grid power.

USB telemetry must pass QPIGS framing and checksum validation. A missing first HID packet can otherwise resemble 9.9 V or 0.0 V; these corrupt responses are retried/discarded, not interpreted as outages. Historical samples already recorded are not rewritten.

## Morning Charging Recovery

Morning revert now runs every day at the configured summer/winter time, even if night charging is disabled or skipped by weather. Existing times and morning priority selections are preserved. Manual Start also arms the next morning deadline; it survives service restarts. Missed mornings catch up during the daytime schedule window, and failed reverts retry every minute. Scheduled night starts have a five-minute grace window, not unrestricted daytime catch-up.

Stop requests SBU (solar, battery, then utility) and solar-only charging. Success requires inverter settings read-back, not just ACK. **BMS/low-battery protection and return-to-battery thresholds can still keep the inverter on grid**; the app does not override those protections. Pending recovery, retries and manual actions appear in the automation panel. A daytime manual Start lasts until its next morning or explicit Stop.


## Forecast decisions

Weather gating is optional. When enabled the next day's forecast informs
the scheduled night trigger, not manual charging. Cloud cover, precipitation
probability or low sunshine can independently allow charging. Check the
configured fallback when a provider is unavailable. The refresh interval,
pre-trigger refresh and location are separate from electricity pricing.
The configured location is sent to the selected service. See
[provider information](../THIRD_PARTY_NOTICES.md).

## Grafana dashboards

| Dashboard | What it shows |
|-----------|---------------|
| **Solar Overview — Live** | PV total/PV1/PV2, load, grid, battery SOC, temperature, live power-flow trends |
| **Battery Analytics** | SOC gauge, voltage, charge/discharge current and power, SCC/bus voltage trends |
| **Energy Totals & History** | Lifetime energy counters, solar coverage/self-sufficiency ratios, daily charts |
| **System Efficiency & Economics** | Power factor, load utilization, inverter efficiency gauges, energy source mix donut, battery round-trip |
| **Grid Interaction & Power Quality** | Grid voltage/frequency stability, online/offline indicator, stacked power sources, system health row |
| **Inverter Thermal & Load** | Heat-sink temperature and load correlation, rolling temperature peaks, firmware over-temperature, and fan-lock history |

In Solar Overview > PV Detail, hover at the same time on PV1 and PV2
to compare voltage, current and production in watts. The lower chart
compares combined PV power to the load. A missing second input does not
mean that a second string is installed or reporting.
